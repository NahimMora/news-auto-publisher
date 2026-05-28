import importlib.util
import json
import uuid
from pathlib import Path


def _load_facebook_token_manager(monkeypatch):
    root_dir = Path(__file__).resolve().parents[1]
    module_path = root_dir / "meta" / "facebook_token_manager.py"

    monkeypatch.setenv("FB_APP_ID", "app-id")
    monkeypatch.setenv("FB_APP_SECRET", "app-secret")
    monkeypatch.setenv("FB_LONG_LIVED_USER_TOKEN", "long-lived-token")
    monkeypatch.setenv("FB_PAGES", "page-1")
    monkeypatch.setenv("GITHUB_REPO", "owner/repo")
    monkeypatch.setenv("GITHUB_PATH", "fb_tokens.json")
    monkeypatch.setenv("GITHUB_PAT", "github-pat")

    module_name = f"facebook_token_manager_test_{uuid.uuid4().hex}"
    spec = importlib.util.spec_from_file_location(module_name, module_path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def test_load_tokens_falls_back_to_local_cache(monkeypatch, tmp_path):
    module = _load_facebook_token_manager(monkeypatch)
    module.LOCAL_CACHE_PATH = str(tmp_path / "fb_tokens.local.json")

    cached = {"page-1": {"access_token": "local-token", "expires_at": 9999999999}}
    Path(module.LOCAL_CACHE_PATH).write_text(
        json.dumps(cached, ensure_ascii=False),
        encoding="utf-8",
    )

    monkeypatch.setattr(
        module,
        "github_get_file",
        lambda *args, **kwargs: (_ for _ in ()).throw(Exception("github down")),
    )

    tokens, sha = module.load_tokens()

    assert tokens == cached
    assert sha is None


def test_save_tokens_keeps_local_cache_when_github_put_fails(monkeypatch, tmp_path):
    module = _load_facebook_token_manager(monkeypatch)
    module.LOCAL_CACHE_PATH = str(tmp_path / "fb_tokens.local.json")

    monkeypatch.setattr(
        module,
        "github_put_file",
        lambda *args, **kwargs: (_ for _ in ()).throw(Exception("github down")),
    )

    tokens = {"page-1": {"access_token": "fresh-token", "expires_at": 9999999999}}
    sha = module.save_tokens(tokens, None)

    assert sha is None
    saved = json.loads(Path(module.LOCAL_CACHE_PATH).read_text(encoding="utf-8"))
    assert saved == tokens
