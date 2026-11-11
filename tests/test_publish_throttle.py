from __future__ import annotations

from pathlib import Path

import pytest

from pipeline.wordpress.cache_purge import purge_cache
from pipeline.wordpress.client import WordPressClient, WordPressError
from pipeline.wordpress.config import WordPressSettings
from pipeline.wordpress.preview_check import PreviewChecker
from pipeline.wordpress.prewarm import prewarm_wordpress_post
from pipeline.wordpress.public_media import PublicMediaVerifier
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
        public_media_check_enabled=False,
        wordpress_prewarm_enabled=False,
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


class _MediaResp:
    status_code = 429
    content = b"rate limited"
    headers = {"Content-Type": "text/html"}


def test_public_media_verifier_stops_on_429(tmp_path):
    settings = _settings(
        tmp_path,
        public_media_check_enabled=True,
        public_media_check_initial_delay_seconds=0,
        public_media_check_attempts=5,
        public_media_check_retry_sleep_seconds=1,
        public_media_check_jitter_seconds=0,
        public_media_check_stop_on_429=True,
    )

    class Session:
        calls = 0

        def get(self, *args, **kwargs):
            self.calls += 1
            return _MediaResp()

    session = Session()
    sleeps = []
    verifier = PublicMediaVerifier(settings, session=session, sleep_fn=sleeps.append)

    result = verifier.wait_for_image("https://wp.example.test/uploads/x.jpg")

    assert result.status_code == 429
    assert result.error == "http_429"
    assert session.calls == 1
    assert sleeps == []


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


def test_preview_check_reports_unavailable_og_image(tmp_path, monkeypatch):
    settings = _settings(tmp_path, facebook_preview_check_enabled=True)

    class Verifier:
        def wait_for_image(self, url, *, purpose="media", user_agent=None):
            assert url == "https://wp.example.test/x.jpg"
            assert purpose == "facebook_og_image"
            return type(
                "Result",
                (),
                {
                    "ok": False,
                    "status_code": 429,
                    "content_type": "text/html",
                    "error": "rate_limited",
                },
            )()

    checker = PreviewChecker(settings, sleep_fn=lambda s: None, media_verifier=Verifier())

    class FakeResponse:
        status_code = 200
        text = '<meta property="og:image" content="https://wp.example.test/x.jpg">'

    monkeypatch.setattr(
        "pipeline.wordpress.preview_check.requests.get",
        lambda *a, **k: FakeResponse(),
    )

    status = checker.check("https://wp.example.test/p/", purged=False)

    assert status == "bad_og_image"


# --- Permalink prewarm ---------------------------------------------------


class _FakeResponse:
    def __init__(self, status_code: int, text: str = ""):
        self.status_code = status_code
        self.text = text


class _FakeSession:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls: list[dict] = []

    def get(self, url, *, headers=None, timeout=None, allow_redirects=None):
        self.calls.append(
            {
                "url": url,
                "headers": headers,
                "timeout": timeout,
                "allow_redirects": allow_redirects,
            }
        )
        return self.responses.pop(0)


_OG_HTML = (
    '<html><head>'
    '<meta property="og:image" content="https://holasaltamedia.cc/og/example.jpg">'
    '</head><body>ok</body></html>'
)


def test_prewarm_disabled_makes_no_requests(tmp_path):
    settings = _settings(tmp_path, wordpress_prewarm_enabled=False)
    session = _FakeSession([])

    result = prewarm_wordpress_post(
        settings,
        "https://wp.example.test/p/",
        session=session,
        sleep_fn=lambda s: None,
    )

    assert result.status == "disabled"
    assert session.calls == []


def test_prewarm_succeeds_with_og_image(tmp_path):
    settings = _settings(tmp_path, wordpress_prewarm_enabled=True)
    session = _FakeSession([_FakeResponse(200, _OG_HTML)])

    result = prewarm_wordpress_post(
        settings,
        "https://wp.example.test/p/",
        session=session,
        sleep_fn=lambda s: None,
    )

    assert result.status == "success"
    assert result.status_code == 200
    assert session.calls[0]["headers"]["User-Agent"] == settings.wordpress_prewarm_user_agent
    assert session.calls[0]["allow_redirects"] is True


def test_prewarm_succeeds_with_expected_og_image_present(tmp_path):
    settings = _settings(tmp_path, wordpress_prewarm_enabled=True)
    session = _FakeSession([_FakeResponse(200, _OG_HTML)])

    result = prewarm_wordpress_post(
        settings,
        "https://wp.example.test/p/",
        expected_og_image_url="https://holasaltamedia.cc/og/example.jpg",
        session=session,
        sleep_fn=lambda s: None,
    )

    assert result.status == "success"
    assert result.contains_expected_og is True


def test_prewarm_does_not_require_og_when_expected_url_missing(tmp_path):
    settings = _settings(tmp_path, wordpress_prewarm_enabled=True)
    session = _FakeSession([_FakeResponse(200, _OG_HTML)])

    result = prewarm_wordpress_post(
        settings,
        "https://wp.example.test/p/",
        expected_og_image_url=None,
        session=session,
        sleep_fn=lambda s: None,
    )

    assert result.status == "success"
    assert result.contains_expected_og is None


def test_prewarm_retries_with_backoff_on_429_then_succeeds(tmp_path):
    settings = _settings(
        tmp_path,
        wordpress_prewarm_enabled=True,
        wordpress_prewarm_max_attempts=3,
        wordpress_prewarm_backoff_seconds=(15.0, 30.0, 60.0),
    )
    session = _FakeSession(
        [_FakeResponse(429), _FakeResponse(200, _OG_HTML)]
    )
    sleeps: list[float] = []

    result = prewarm_wordpress_post(
        settings,
        "https://wp.example.test/p/",
        session=session,
        sleep_fn=sleeps.append,
    )

    assert result.status == "success"
    assert len(session.calls) == 2
    assert sleeps == [15.0]


def test_prewarm_retries_on_empty_html(tmp_path):
    settings = _settings(
        tmp_path,
        wordpress_prewarm_enabled=True,
        wordpress_prewarm_max_attempts=2,
        wordpress_prewarm_backoff_seconds=(15.0,),
    )
    session = _FakeSession([_FakeResponse(200, ""), _FakeResponse(200, _OG_HTML)])
    sleeps: list[float] = []

    result = prewarm_wordpress_post(
        settings,
        "https://wp.example.test/p/",
        session=session,
        sleep_fn=sleeps.append,
    )

    assert result.status == "success"
    assert sleeps == [15.0]


def test_prewarm_exhausts_retries_without_raising(tmp_path):
    settings = _settings(
        tmp_path,
        wordpress_prewarm_enabled=True,
        wordpress_prewarm_max_attempts=3,
        wordpress_prewarm_backoff_seconds=(15.0, 30.0),
    )
    session = _FakeSession(
        [_FakeResponse(429), _FakeResponse(429), _FakeResponse(429)]
    )
    sleeps: list[float] = []

    result = prewarm_wordpress_post(
        settings,
        "https://wp.example.test/p/",
        session=session,
        sleep_fn=sleeps.append,
    )

    assert result.status == "rate_limited"
    assert result.attempts == 3
    assert len(session.calls) == 3
    assert sleeps == [15.0, 30.0]


def test_prewarm_validates_r2_og_image_when_expected_url_given(tmp_path):
    settings = _settings(
        tmp_path,
        wordpress_prewarm_enabled=True,
        wordpress_prewarm_max_attempts=1,
    )
    html_without_expected = (
        '<html><head>'
        '<meta property="og:image" content="https://wp.example.test/old.jpg">'
        '</head></html>'
    )
    session = _FakeSession([_FakeResponse(200, html_without_expected)])

    result = prewarm_wordpress_post(
        settings,
        "https://wp.example.test/p/",
        expected_og_image_url="https://holasaltamedia.cc/og/example.jpg",
        session=session,
        sleep_fn=lambda s: None,
    )

    assert result.status == "og_validation_failed"
    assert result.contains_expected_og is False


def test_prewarm_env_vars_control_enable_timeout_attempts_and_delays(tmp_path, monkeypatch):
    monkeypatch.setenv("ENABLE_WORDPRESS_PREWARM", "false")
    monkeypatch.setenv("WORDPRESS_PREWARM_TIMEOUT_SECONDS", "7")
    monkeypatch.setenv("WORDPRESS_PREWARM_MAX_ATTEMPTS", "5")
    monkeypatch.setenv("WORDPRESS_PREWARM_BACKOFF_SECONDS", "1,2,3")
    monkeypatch.setenv("WP_BASE_URL", "https://wp.example.test")
    monkeypatch.setenv("WP_USERNAME", "api-user")
    monkeypatch.setenv("WP_APP_PASSWORD", "app-password")

    from pipeline.wordpress.config import load_wordpress_settings

    settings = load_wordpress_settings()

    assert settings.wordpress_prewarm_enabled is False
    assert settings.wordpress_prewarm_timeout_seconds == 7
    assert settings.wordpress_prewarm_max_attempts == 5
    assert settings.wordpress_prewarm_backoff_seconds == (1.0, 2.0, 3.0)
