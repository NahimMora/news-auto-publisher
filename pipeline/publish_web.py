"""Dispatch the configured web target without coupling supervisors to a provider."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path


ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

try:
    from dotenv import load_dotenv
except Exception:
    load_dotenv = None

from pipeline.wordpress.publisher import WordPressPublisher, check_wordpress


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="HolaSalta web publisher dispatcher")
    parser.add_argument("--target", choices=("wordpress", "wix", "off"))
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--keep-input", action="store_true")
    parser.add_argument("--check-wp", action="store_true")
    return parser


def main(argv: list[str] | None = None) -> int:
    if load_dotenv is not None:
        load_dotenv(ROOT_DIR / ".env")
    args = _parser().parse_args(argv)

    if args.check_wp:
        result = check_wordpress()
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0 if result["ok"] else 1

    target = (
        args.target
        or os.getenv("WEB_PUBLISH_TARGET", "wordpress").strip().lower()
        or "wordpress"
    )
    if target == "off":
        print("Publicacion web desactivada por WEB_PUBLISH_TARGET=off.")
        return 0
    if target == "wix":
        env = os.environ.copy()
        if args.limit is not None:
            env["WEB_PUBLISH_LIMIT"] = str(max(0, args.limit))
        if args.keep_input:
            env["WEB_PUBLISH_KEEP_INPUT"] = "1"
        completed = subprocess.run(
            [sys.executable, str(ROOT_DIR / "wix" / "posts_draw_wix.py")],
            cwd=str(ROOT_DIR / "wix"),
            env=env,
            check=False,
        )
        return completed.returncode
    if target != "wordpress":
        print(f"WEB_PUBLISH_TARGET invalido: {target}", file=sys.stderr)
        return 2

    try:
        summary = WordPressPublisher().publish_pending(
            limit=max(0, args.limit) if args.limit is not None else None,
            keep_input=args.keep_input,
        )
    except Exception as exc:
        print(f"Error iniciando publicador WordPress: {exc}", file=sys.stderr)
        return 1

    print(json.dumps(summary.as_dict(), ensure_ascii=False, indent=2))
    return 0 if summary.failed == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
