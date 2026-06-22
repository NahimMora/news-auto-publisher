from types import SimpleNamespace

from pipeline import publish_web


def test_off_target_exits_successfully():
    assert publish_web.main(["--target", "off"]) == 0


def test_wix_target_keeps_rollback(monkeypatch):
    calls = []

    def fake_run(command, **kwargs):
        calls.append((command, kwargs))
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(publish_web.subprocess, "run", fake_run)

    assert publish_web.main(["--target", "wix", "--limit", "1", "--keep-input"]) == 0
    command, kwargs = calls[0]
    assert command[-1].endswith("wix/posts_draw_wix.py") or command[-1].endswith("wix\\posts_draw_wix.py")
    assert kwargs["env"]["WEB_PUBLISH_LIMIT"] == "1"
    assert kwargs["env"]["WEB_PUBLISH_KEEP_INPUT"] == "1"
