from __future__ import annotations

from pathlib import Path

import pytest

from pipeline.wordpress.cache_purge import purge_cache
from pipeline.wordpress.client import WordPressClient, WordPressError
from pipeline.wordpress.config import WordPressSettings
from pipeline.wordpress.preview_check import PreviewChecker
from pipeline.wordpress.publish_throttle import PublishThrottle


def _settings(tmp_path: Path, **overrides) -> WordPressSettings:
    base = dict(
        root_dir=tmp_path,
        base_url="https://wp.example.test",
        username="api-user",
        app_password="app-password",
        default_author_id=3,
        request_timeout=30,
        request_retries=1,
        retry_sleep=0,
        request_delay=0,
        media_cache_path=tmp_path / "data" / "media.sqlite3",
        media_dir=tmp_path / "data" / "wordpress_media",
        max_image_width=1400,
        max_image_filesize_kb=250,
        jpeg_quality=82,
        normalize_images=True,
    )
    base.update(overrides)
    return WordPressSettings(**base)


class _FakeSleep:
    def __init__(self):
        self.calls: list[float] = []

    def __call__(self, seconds: float) -> None:
        self.calls.append(seconds)


# --- PublishThrottle ---------------------------------------------------


def test_throttle_disabled_does_not_sleep(tmp_path):
    settings = _settings(tmp_path, publish_throttle_enabled=False)
    sleep = _FakeSleep()
    throttle = PublishThrottle(settings, sleep_fn=sleep, random_fn=lambda a, b: a)

    throttle.record_success()
    throttle.wait_before_next(has_more_pending=True, is_automated=True)

    assert sleep.calls == []


def test_throttle_enabled_sleeps_within_range(tmp_path):
    settings = _settings(
        tmp_path,
        publish_throttle_enabled=True,
        publish_batch_pause_enabled=False,
        publish_delay_min_seconds=5,
        publish_delay_max_seconds=10,
    )
    sleep = _FakeSleep()
    throttle = PublishThrottle(settings, sleep_fn=sleep, random_fn=lambda a, b: (a + b) / 2)

    throttle.record_success()
    throttle.wait_before_next(has_more_pending=True, is_automated=True)

    assert sleep.calls == [7.5]


def test_batch_pause_triggers_every_n_successes(tmp_path):
    settings = _settings(
        tmp_path,
        publish_throttle_enabled=True,
        publish_batch_pause_enabled=True,
        publish_batch_size=2,
        publish_batch_pause_seconds=99,
        publish_delay_min_seconds=1,
        publish_delay_max_seconds=1,
    )
    sleep = _FakeSleep()
    throttle = PublishThrottle(settings, sleep_fn=sleep, random_fn=lambda a, b: 1)

    throttle.record_success()
    throttle.wait_before_next(has_more_pending=True, is_automated=True)
    throttle.record_success()
    throttle.wait_before_next(has_more_pending=True, is_automated=True)

    assert sleep.calls == [1, 99]


def test_failures_do_not_count_toward_batch_pause(tmp_path):
    settings = _settings(
        tmp_path,
        publish_throttle_enabled=True,
        publish_batch_pause_enabled=True,
        publish_batch_size=2,
        publish_batch_pause_seconds=99,
    )
    sleep = _FakeSleep()
    throttle = PublishThrottle(settings, sleep_fn=sleep, random_fn=lambda a, b: 1)

    # Only one success recorded even though wait_before_next is called twice
    throttle.record_success()
    throttle.wait_before_next(has_more_pending=True, is_automated=True)
    throttle.wait_before_next(has_more_pending=True, is_automated=True)

    assert 99 not in sleep.calls


def test_throttle_skips_manual_publish_when_configured(tmp_path):
    settings = _settings(tmp_path, publish_throttle_only_automated=True)
    sleep = _FakeSleep()
    throttle = PublishThrottle(settings, sleep_fn=sleep, random_fn=lambda a, b: a)

    throttle.record_success()
    throttle.wait_before_next(has_more_pending=True, is_automated=False)

    assert sleep.calls == []


def test_throttle_skips_when_queue_empty(tmp_path):
    settings = _settings(tmp_path)
    sleep = _FakeSleep()
    throttle = PublishThrottle(settings, sleep_fn=sleep, random_fn=lambda a, b: a)

    throttle.record_success()
    throttle.wait_before_next(has_more_pending=False, is_automated=True)

    assert sleep.calls == []


# --- 429 backoff (centralized in WordPressClient.request) --------------


class _Resp:
    def __init__(self, status_code, payload=None):
        self.status_code = status_code
        self.content = b"{}"
        self._payload = payload or {}

    def json(self):
        return self._payload


def test_429_backoff_retries_then_succeeds(tmp_path, monkeypatch):
    settings = _settings(
        tmp_path,
        publish_backoff_on_429_enabled=True,
        publish_429_max_retries=1,
        publish_429_backoff_seconds=1,
        publish_429_backoff_jitter_seconds=0,
        request_retries=0,
    )
    client = WordPressClient(settings)
    sleeps = []
    monkeypatch.setattr("pipeline.wordpress.client.time.sleep", lambda s: sleeps.append(s))

    responses = [_Resp(429), _Resp(200, {"ok": True})]

    def fake_request(method, url, timeout=None, **kwargs):
        return responses.pop(0)

    monkeypatch.setattr(client.session, "request", fake_request)

    result = client.request("GET", "https://wp.example.test/x")

    assert result == {"ok": True}
    assert len(sleeps) == 1


def test_429_backoff_does_not_exceed_max_retries(tmp_path, monkeypatch):
    settings = _settings(
        tmp_path,
        publish_backoff_on_429_enabled=True,
        publish_429_max_retries=1,
        publish_429_backoff_seconds=0,
        publish_429_backoff_jitter_seconds=0,
        request_retries=0,
    )
    client = WordPressClient(settings)
    monkeypatch.setattr("pipeline.wordpress.client.time.sleep", lambda s: None)

    call_count = {"n": 0}

    def fake_request(method, url, timeout=None, **kwargs):
        call_count["n"] += 1
        return _Resp(429)

    monkeypatch.setattr(client.session, "request", fake_request)

    with pytest.raises(WordPressError):
        client.request("GET", "https://wp.example.test/x")

    # initial attempt + 1 retry = 2 calls, never loops forever
    assert call_count["n"] == 2


# --- cache purge ---------------------------------------------------------


def test_purge_disabled_does_not_call_endpoint(tmp_path, monkeypatch):
    settings = _settings(tmp_path, post_publish_cache_purge_enabled=False)
    called = []
    monkeypatch.setattr(
        "pipeline.wordpress.cache_purge.requests.post",
        lambda *a, **k: called.append(1),
    )

    result = purge_cache(settings, post_id=1, source_id="s1", post_url="https://wp.example.test/p/")

    assert result.status == "disabled"
    assert called == []


def test_purge_enabled_without_endpoint_does_not_crash(tmp_path):
    settings = _settings(
        tmp_path,
        post_publish_cache_purge_enabled=True,
        post_publish_cache_purge_endpoint="",
    )

    result = purge_cache(settings, post_id=1, source_id="s1", post_url="https://wp.example.test/p/")

    assert result.status == "missing_endpoint"


def test_purge_enabled_with_endpoint_sends_post_url(tmp_path, monkeypatch):
    settings = _settings(
        tmp_path,
        post_publish_cache_purge_enabled=True,
        post_publish_cache_purge_endpoint="https://wp.example.test/wp-json/holasalta/v1/purge-cache",
    )
    captured = {}

    class FakeResponse:
        status_code = 200

    def fake_post(url, json=None, headers=None, timeout=None):
        captured["url"] = url
        captured["json"] = json
        captured["headers"] = headers
        return FakeResponse()

    monkeypatch.setattr("pipeline.wordpress.cache_purge.requests.post", fake_post)

    result = purge_cache(
        settings, post_id=1, source_id="s1", post_url="https://wp.example.test/p/"
    )

    assert result.status == "succeeded"
    assert "https://wp.example.test/p/" in captured["json"]["urls"]


def test_purge_request_error_does_not_break_publication(tmp_path, monkeypatch):
    settings = _settings(
        tmp_path,
        post_publish_cache_purge_enabled=True,
        post_publish_cache_purge_endpoint="https://wp.example.test/purge",
    )

    import requests as requests_module

    def fake_post(*a, **k):
        raise requests_module.ConnectionError("boom")

    monkeypatch.setattr("pipeline.wordpress.cache_purge.requests.post", fake_post)

    result = purge_cache(
        settings, post_id=1, source_id="s1", post_url="https://wp.example.test/p/"
    )

    assert result.status == "request_failed"


# --- preview check ---------------------------------------------------------


def test_preview_check_disabled_makes_no_requests(tmp_path, monkeypatch):
    settings = _settings(tmp_path, facebook_preview_check_enabled=False)
    checker = PreviewChecker(settings, sleep_fn=lambda s: None)
    called = []
    monkeypatch.setattr(
        "pipeline.wordpress.preview_check.requests.get",
        lambda *a, **k: called.append(1),
    )

    status = checker.check("https://wp.example.test/p/", purged=False)

    assert status == "disabled"
    assert called == []


def test_preview_check_respects_max_per_run(tmp_path, monkeypatch):
    settings = _settings(
        tmp_path,
        facebook_preview_check_enabled=True,
        facebook_preview_check_max_per_run=1,
        facebook_preview_check_after_purge_delay_seconds=0,
    )
    checker = PreviewChecker(settings, sleep_fn=lambda s: None)

    class FakeResponse:
        status_code = 200
        text = '<meta property="og:image" content="https://wp.example.test/x.jpg">'

    monkeypatch.setattr(
        "pipeline.wordpress.preview_check.requests.get",
        lambda *a, **k: FakeResponse(),
    )

    first = checker.check("https://wp.example.test/p1/", purged=False)
    second = checker.check("https://wp.example.test/p2/", purged=False)

    assert first == "ok"
    assert second == "skipped_max_per_run"


def test_preview_check_429_does_not_retry(tmp_path, monkeypatch):
    settings = _settings(tmp_path, facebook_preview_check_enabled=True)
    checker = PreviewChecker(settings, sleep_fn=lambda s: None)
    calls = []

    class FakeResponse:
        status_code = 429
        text = ""

    def fake_get(*a, **k):
        calls.append(1)
        return FakeResponse()

    monkeypatch.setattr("pipeline.wordpress.preview_check.requests.get", fake_get)

    status = checker.check("https://wp.example.test/p/", purged=False)

    assert status == "rate_limited"
    assert len(calls) == 1
