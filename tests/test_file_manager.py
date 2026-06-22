import json

from utils import file_manager


def test_save_json_retries_temporary_permission_error(monkeypatch, tmp_path):
    state_path = tmp_path / "state.json"
    original_replace = file_manager.os.replace
    calls = {"replace": 0}

    def flaky_replace(source, target):
        calls["replace"] += 1
        if calls["replace"] == 1:
            raise PermissionError(5, "Acceso denegado", target)
        return original_replace(source, target)

    monkeypatch.setenv("JSON_SAVE_RETRIES", "2")
    monkeypatch.setenv("JSON_SAVE_RETRY_DELAY_SECONDS", "0")
    monkeypatch.setattr(file_manager.os, "replace", flaky_replace)

    file_manager.save_json(str(state_path), {"ok": True})

    assert calls["replace"] == 2
    assert json.loads(state_path.read_text(encoding="utf-8")) == {"ok": True}
