import importlib.util
import json
import os
import uuid
from pathlib import Path


def _load_wix_token_manager(monkeypatch):
    root_dir = Path(__file__).resolve().parents[1]
    module_path = root_dir / "wix" / "token_manager.py"

    monkeypatch.setenv("WIX_CLIENT_ID", "client-id")
    monkeypatch.setenv("WIX_CLIENT_SECRET", "client-secret")
    monkeypatch.setenv("WIX_INSTANCE_ID", "instance-id")
    monkeypatch.setenv("WIX_SCOPE", "scope")
    monkeypatch.setenv("GITHUB_REPO", "owner/repo")
    monkeypatch.setenv("GITHUB_PAT", "github-pat")

    module_name = f"wix_token_manager_test_{uuid.uuid4().hex}"
    spec = importlib.util.spec_from_file_location(module_name, module_path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def test_load_token_falls_back_to_local_cache(monkeypatch, tmp_path):
    module = _load_wix_token_manager(monkeypatch)
    module.LOCAL_CACHE_PATH = str(tmp_path / "wix_token.local.json")

    cached = {"access_token": "local-token", "expires_at": 9999999999}
    Path(module.LOCAL_CACHE_PATH).write_text(
        json.dumps(cached, ensure_ascii=False),
        encoding="utf-8",
    )

    monkeypatch.setattr(
        module,
        "github_get_file",
        lambda *args, **kwargs: (_ for _ in ()).throw(Exception("github down")),
    )

    token_data, sha = module.load_token()

    assert token_data == cached
    assert sha is None


def test_save_token_keeps_local_cache_when_github_put_fails(monkeypatch, tmp_path):
    module = _load_wix_token_manager(monkeypatch)
    module.LOCAL_CACHE_PATH = str(tmp_path / "wix_token.local.json")

    monkeypatch.setattr(
        module,
        "github_put_file",
        lambda *args, **kwargs: (_ for _ in ()).throw(Exception("github down")),
    )

    token_data = {"access_token": "fresh-token", "expires_at": 9999999999}
    sha = module.save_token(token_data, None)

    assert sha is None
    saved = json.loads(Path(module.LOCAL_CACHE_PATH).read_text(encoding="utf-8"))
    assert saved == token_data
