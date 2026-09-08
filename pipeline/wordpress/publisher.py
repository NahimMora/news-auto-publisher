"""WordPress web publisher and social-queue handoff."""

from __future__ import annotations

import logging
import os
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from utils.file_manager import load_json, save_json
from utils.instagram_queue import (
    load_instagram_queue,
    save_instagram_queue,
    upsert_instagram_item,
)
from utils.logging_setup import configure_logger
from utils.pipeline_resume import mark_stage_done
from utils.social_queue import (
    bootstrap_social_queue,
    is_valid_social_post,
    load_social_queue,
    save_social_queue,
    upsert_social_post,
)
from utils.url_normalization import canonicalize_url_for_key, normalize_text_for_key

from .cache_purge import purge_cache
from .client import DUPLICATE_SOURCE_CODE, WordPressClient, WordPressError
from .config import WordPressSettings, load_wordpress_settings
from .image_manager import FeaturedImageManager, FeaturedMediaResult
from .media_cache import MediaCache
from .post_adapter import WordPressPostAdapter
from .preview_check import PreviewChecker
from .prewarm import prewarm_wordpress_post
from .publish_throttle import PublishThrottle
from .r2_og_image import R2OgImageManager, remove_social_og_meta


@dataclass(frozen=True)
class PublishResult:
    source_id: str
    outcome: str
    wp_post_id: int | None = None
    wordpress_post_url: str | None = None
    featured_media_id: int | None = None
    social_og_image_url: str | None = None
    error: str | None = None


@dataclass(frozen=True)
class PublishSummary:
    processed: int
    created: int
    existing: int
    failed: int
    skipped: int
    results: tuple[PublishResult, ...]

    def as_dict(self) -> dict[str, Any]:
        payload = asdict(self)
        payload["results"] = [asdict(item) for item in self.results]
        return payload


class WordPressPublisher:
    def __init__(
        self,
        settings: WordPressSettings | None = None,
        *,
        client: WordPressClient | None = None,
        logger: logging.Logger | None = None,
        sleep_fn=time.sleep,
    ):
        self._sleep = sleep_fn
        self.settings = settings or load_wordpress_settings()
        self.client = client or WordPressClient(self.settings)
        self.cache = MediaCache(self.settings.media_cache_path)
        self.adapter = WordPressPostAdapter(self.settings, openai_client=_openai_client())
        self.images = FeaturedImageManager(self.settings, self.client, self.cache)
        self.r2_og_images = R2OgImageManager(self.settings)
        self.throttle = PublishThrottle(self.settings)
        self.preview_checker = PreviewChecker(self.settings)
        self.data_dir = self.settings.root_dir / "data"
        self.resume_path = self.data_dir / "pipeline_resume_state.json"
        self.social_history_path = self.data_dir / "noticias_facebook.json"
        self.social_queue_path = self.data_dir / "noticias_sociales_pendientes.json"
        self.instagram_queue_path = self.data_dir / "noticias_instagram_queue.json"
        self.logger = logger or configure_logger(
            __name__,
            str(self.settings.root_dir / "logs" / "wordpress_publisher.log"),
        )

    def require_ready(self) -> dict[str, Any]:
        missing = self.settings.missing_credentials()
        if missing:
            raise RuntimeError(
                "Faltan variables WordPress requeridas: " + ", ".join(missing)
            )
        support = self.client.get_pipeline_support()
        checks = _pipeline_support_checks(support)
        failed = [name for name, ok in checks.items() if not ok]
        if failed:
            raise RuntimeError(
                "El endpoint pipeline-support no confirma: " + ", ".join(failed)
            )
        return support

    def publish_pending(
        self,
        *,
        limit: int | None = None,
        keep_input: bool = False,
    ) -> PublishSummary:
        self.require_ready()
        files = sorted(
            self.data_dir.glob("nuevas_noticias_*.json"),
            key=lambda path: (path.stat().st_mtime, path.name),
            reverse=True,
        )
        social_history = _load_list(self.social_history_path)
        social_queue = bootstrap_social_queue(
            str(self.social_queue_path),
            str(self.social_history_path),
        )
        instagram_queue = load_instagram_queue(str(self.instagram_queue_path))

        processed = created = existing = failed = skipped = 0
        results: list[PublishResult] = []
        limit_reached = False

        for file_index, input_path in enumerate(files):
            items = _load_list(input_path)
            if not items:
                if not keep_input:
                    _remove_file(input_path, self.logger)
                continue

            terminal_in_file = 0
            for item_index, news in enumerate(items):
                if limit is not None and processed >= limit:
                    limit_reached = True
                    break

                title = str(news.get("titulo") or news.get("source_title") or "").strip()
                if _is_placeholder_title(title):
                    skipped += 1
                    terminal_in_file += 1
                    self.logger.warning("Noticia omitida por titulo invalido: %r", title)
                    continue

                processed += 1
                result = self._publish_one(news)
                results.append(result)
                if result.outcome == "created":
                    created += 1
                elif result.outcome == "existing":
                    existing += 1
                elif result.outcome == "skipped":
                    skipped += 1
                else:
                    failed += 1
                    if _is_public_media_rate_limit(result):
                        limit_reached = True
                        self.logger.warning(
                            "[Batch paused] source_id=%s reason=public_media_rate_limited error=%s",
                            result.source_id,
                            result.error,
                        )
                        break
                    continue

                is_success = result.outcome in ("created", "existing")
                if is_success:
                    self._post_publish_hooks(result)

                terminal_in_file += 1
                try:
                    publication, instagram_item = self._build_queue_items(news, result)
                    social_history = upsert_social_post(social_history, publication)
                    save_json(str(self.social_history_path), social_history)

                    social_queue = upsert_social_post(social_queue, publication)
                    save_social_queue(str(self.social_queue_path), social_queue)

                    instagram_queue = upsert_instagram_item(instagram_queue, instagram_item)
                    save_instagram_queue(str(self.instagram_queue_path), instagram_queue)

                    resume_item = _resume_item(news, result.source_id)
                    mark_stage_done(
                        str(self.resume_path),
                        resume_item,
                        "social_history_synced",
                        {"wordpress_post_url": result.wordpress_post_url},
                    )
                    mark_stage_done(
                        str(self.resume_path),
                        resume_item,
                        "social_queued",
                        {"wordpress_post_url": result.wordpress_post_url},
                    )
                    mark_stage_done(
                        str(self.resume_path),
                        resume_item,
                        "instagram_queued",
                        {"wordpress_post_url": result.wordpress_post_url},
                    )
                except Exception as exc:
                    failed += 1
                    terminal_in_file -= 1
                    self.logger.exception(
                        "[Queue failed] source_id=%s error=%s",
                        result.source_id,
                        exc,
                    )

                if is_success:
                    self.throttle.record_success()
                    has_more_pending = (
                        item_index < len(items) - 1 or file_index < len(files) - 1
                    )
                    self.throttle.wait_before_next(
                        has_more_pending=has_more_pending,
                        is_automated=True,
                    )

            if (
                not keep_input
                and not limit_reached
                and terminal_in_file == len(items)
            ):
                _remove_file(input_path, self.logger)

            if limit_reached:
                break

        return PublishSummary(
            processed=processed,
            created=created,
            existing=existing,
            failed=failed,
            skipped=skipped,
            results=tuple(results),
        )

    def _publish_one(self, news: dict) -> PublishResult:
        source_id = self.adapter.source_id(news)
        title = str(news.get("titulo") or news.get("source_title") or "").strip()
        self.logger.info("[Entry start] source_id=%s title=%s", source_id, title)

        try:
            matches = self.client.find_posts_by_source_id(source_id)
            if len(matches) > 1:
                raise RuntimeError(
                    f"WordPress devolvio multiples posts para _source_id={source_id}"
                )
            if matches:
                return self._existing_result(news, source_id, matches[0])
        except Exception as exc:
            self.logger.error("[Lookup failed] source_id=%s error=%s", source_id, exc)
            return PublishResult(source_id=source_id, outcome="failed", error=str(exc))

        image_result = self.images.prepare_and_upload(news, title=title)
        if image_result.error:
            self.logger.warning(
                "[Featured failed] source_id=%s status=%s error=%s",
                source_id,
                image_result.status,
                image_result.error,
            )
            if image_result.status in {"unavailable", "rate_limited", "invalid", "failed"}:
                return PublishResult(
                    source_id=source_id,
                    outcome="failed",
                    featured_media_id=image_result.media_id,
                    error=image_result.error,
                )
        else:
            self.logger.info(
                "[Featured] source_id=%s status=%s media_id=%s",
                source_id,
                image_result.status,
                image_result.media_id,
            )

        social_og_image_url = self._prepare_social_og_image(news, title, source_id, image_result)

        payload = self.adapter.build_payload(
            news,
            featured_media_id=image_result.media_id,
            social_og_image_url=social_og_image_url,
        )
        try:
            post = self.client.create_post(payload)
            return self._record_success(
                news,
                source_id,
                post,
                image_result,
                "created",
                social_og_image_url=social_og_image_url,
            )
        except WordPressError as exc:
            if social_og_image_url and _is_social_og_meta_rejection(exc):
                self.logger.warning(
                    "[Social OG meta rejected] source_id=%s; reintentando sin meta OG error=%s",
                    source_id,
                    exc,
                )
                try:
                    post = self.client.create_post(remove_social_og_meta(payload))
                    return self._record_success(
                        news,
                        source_id,
                        post,
                        image_result,
                        "created",
                        social_og_image_url=None,
                    )
                except WordPressError as retry_exc:
                    exc = retry_exc
            if exc.status_code == 409 and exc.code == DUPLICATE_SOURCE_CODE:
                self.logger.warning(
                    "[Post conflict] source_id=%s; reconciliando",
                    source_id,
                )
                try:
                    matches = self.client.find_posts_by_source_id(source_id)
                    if len(matches) == 1:
                        return self._existing_result(news, source_id, matches[0])
                except Exception as recovery_exc:
                    exc = WordPressError(
                        str(recovery_exc),
                        payload=getattr(recovery_exc, "payload", None),
                    )
            self.logger.error("[Post failed] source_id=%s error=%s", source_id, exc)
            return PublishResult(
                source_id=source_id,
                outcome="failed",
                featured_media_id=image_result.media_id,
                error=str(exc),
            )
        except Exception as exc:
            self.logger.exception("[Post failed] source_id=%s error=%s", source_id, exc)
            return PublishResult(
                source_id=source_id,
                outcome="failed",
                featured_media_id=image_result.media_id,
                error=str(exc),
            )

    def _post_publish_hooks(self, result: PublishResult) -> None:
        if not result.wordpress_post_url:
            return
        try:
            purge_result = purge_cache(
                self.settings,
                post_id=result.wp_post_id or 0,
                source_id=result.source_id,
                post_url=result.wordpress_post_url,
                home_url=self.settings.base_url,
            )
        except Exception as exc:
            self.logger.warning("[Cache purge failed] source_id=%s error=%s", result.source_id, exc)
            purge_result = None

        try:
            prewarm_result = prewarm_wordpress_post(
                self.settings,
                result.wordpress_post_url,
                expected_og_image_url=result.social_og_image_url,
                post_id=result.wp_post_id,
                sleep_fn=self._sleep,
            )
        except Exception as exc:
            self.logger.warning(
                "[Prewarm failed] source_id=%s error=%s", result.source_id, exc
            )
            prewarm_result = None

        if (
            prewarm_result
            and prewarm_result.status == "success"
            and self.settings.wordpress_prewarm_initial_delay_seconds
        ):
            self._sleep(self.settings.wordpress_prewarm_initial_delay_seconds)

        try:
            self.preview_checker.check(
                result.wordpress_post_url,
                purged=bool(purge_result and purge_result.status == "succeeded"),
            )
        except Exception as exc:
            self.logger.warning(
                "[Preview check failed] source_id=%s error=%s", result.source_id, exc
            )

    def _existing_result(
        self,
        news: dict,
        source_id: str,
        post: dict[str, Any],
    ) -> PublishResult:
        meta = post.get("meta") if isinstance(post.get("meta"), dict) else {}
        image_result = FeaturedMediaResult(
            status="existing",
            media_id=int(post.get("featured_media") or 0) or None,
        )
        return self._record_success(
            news,
            source_id,
            post,
            image_result,
            "existing",
            social_og_image_url=_social_og_url_from_meta(meta),
        )

    def _record_success(
        self,
        news: dict,
        source_id: str,
        post: dict[str, Any],
        image_result: FeaturedMediaResult,
        outcome: str,
        social_og_image_url: str | None = None,
    ) -> PublishResult:
        post_id = int(post["id"])
        link = self.client.normalize_public_link(post.get("link"))
        if not link:
            raise RuntimeError(f"WordPress no devolvio link para post {post_id}")
        result = PublishResult(
            source_id=source_id,
            outcome=outcome,
            wp_post_id=post_id,
            wordpress_post_url=link,
            featured_media_id=(
                image_result.media_id
                or int(post.get("featured_media") or 0)
                or None
            ),
            social_og_image_url=social_og_image_url,
        )
        mark_stage_done(
            str(self.resume_path),
            _resume_item(news, source_id),
            "wordpress_published",
            {
                "source_id": source_id,
                "wp_post_id": result.wp_post_id,
                "wordpress_post_url": result.wordpress_post_url,
                "featured_media_id": result.featured_media_id,
                "social_og_image_url": result.social_og_image_url,
                "status": outcome,
            },
        )
        self.logger.info(
            "[Post %s] source_id=%s wp_id=%s url=%s featured_media=%s social_og_image=%s",
            outcome,
            source_id,
            post_id,
            link,
            result.featured_media_id,
            result.social_og_image_url,
        )
        return result

    def _prepare_social_og_image(
        self,
        news: dict,
        title: str,
        source_id: str,
        image_result: FeaturedMediaResult,
    ) -> str | None:
        if not self.settings.enable_r2_og_image:
            self.logger.info("ENABLE_R2_OG_IMAGE inactive; using current WordPress OG behavior")
            return None

        fallback_url = _https_url(image_result.media_url)
        r2_result = self.r2_og_images.prepare_and_upload(
            news,
            title=title,
            source_id=source_id,
        )
        if r2_result.status == "uploaded" and r2_result.public_url:
            return r2_result.public_url

        if fallback_url:
            self.logger.warning(
                "[Social OG fallback] source_id=%s fallback_featured_image=%s r2_status=%s error=%s",
                source_id,
                fallback_url,
                r2_result.status,
                r2_result.error,
            )
            return fallback_url

        self.logger.warning(
            "[Social OG fallback missing] source_id=%s r2_status=%s error=%s",
            source_id,
            r2_result.status,
            r2_result.error,
        )
        return None

    @staticmethod
    def _build_queue_items(
        news: dict,
        result: PublishResult,
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        title = str(news.get("titulo") or news.get("source_title") or "").strip()
        source_url = canonicalize_url_for_key(
            news.get("source_url")
            or news.get("canonical_url")
            or news.get("url")
            or news.get("link")
        )
        link = str(result.wordpress_post_url or "")
        publication = {
            "content": f"{title}\n\nNoticia: {link}",
            "link": link,
            "source_url": source_url,
            "source_title": title,
            "source_id": result.source_id,
            "wordpress_post_url": link,
        }
        if result.social_og_image_url:
            publication["social_og_image_url"] = result.social_og_image_url
        if not is_valid_social_post(publication):
            raise ValueError(f"Publicacion social invalida para {result.source_id}")

        instagram_item = dict(news)
        instagram_item["source_url"] = source_url
        instagram_item["source_title"] = title
        instagram_item["source_id"] = result.source_id
        instagram_item["link"] = link
        instagram_item["wordpress_post_url"] = link
        if result.social_og_image_url:
            instagram_item["social_og_image_url"] = result.social_og_image_url
        return publication, instagram_item


def check_wordpress(
    settings: WordPressSettings | None = None,
    *,
    client: WordPressClient | None = None,
) -> dict[str, Any]:
    settings = settings or load_wordpress_settings()
    result: dict[str, Any] = {
        "ok": False,
        "base_url": settings.base_url,
        "checks": {},
        "errors": [],
    }
    missing = settings.missing_credentials()
    if missing:
        result["errors"].append(
            "Faltan variables requeridas: " + ", ".join(missing)
        )
        return result

    client = client or WordPressClient(settings)

    def run_check(name: str, operation):
        try:
            value = operation()
            result["checks"][name] = {"ok": True, "value": value}
            return value
        except Exception as exc:
            result["checks"][name] = {"ok": False, "error": str(exc)}
            result["errors"].append(f"{name}: {exc}")
            return None

    run_check("wp_api", lambda: bool(client.get_api_index()))
    user = run_check("credentials", client.get_current_user)
    support = run_check("pipeline_support", client.get_pipeline_support)

    for name, ok in _pipeline_support_checks(support or {}).items():
        result["checks"][name] = {"ok": ok}
        if not ok:
            result["errors"].append(f"{name}: no confirmado")

    categories = run_check("categories", client.get_categories) or []
    found_categories = {int(item["id"]): item.get("name") for item in categories if item.get("id")}
    required_categories = {3, 4, 7}
    categories_ok = required_categories.issubset(found_categories)
    result["checks"]["required_categories"] = {
        "ok": categories_ok,
        "value": found_categories,
    }
    if not categories_ok:
        result["errors"].append(
            f"required_categories: faltan {sorted(required_categories - set(found_categories))}"
        )

    author = run_check(
        "default_author",
        lambda: client.get_user(settings.default_author_id),
    )
    author_ok = bool(author and int(author.get("id") or 0) == settings.default_author_id)
    result["checks"]["default_author"]["ok"] = author_ok
    if not author_ok:
        result["errors"].append(
            f"default_author: no existe ID {settings.default_author_id}"
        )

    capabilities = user.get("capabilities", {}) if isinstance(user, dict) else {}
    post_permission = bool(
        capabilities.get("publish_posts")
        or capabilities.get("edit_others_posts")
        or capabilities.get("manage_options")
    )
    media_permission = bool(
        capabilities.get("upload_files")
        or capabilities.get("manage_options")
    )
    result["checks"]["create_posts_permission"] = {"ok": post_permission}
    result["checks"]["upload_media_permission"] = {"ok": media_permission}
    if not post_permission:
        result["errors"].append("create_posts_permission: permiso no confirmado")
    if not media_permission:
        result["errors"].append("upload_media_permission: permiso no confirmado")

    result["ok"] = not result["errors"]
    return result


def _pipeline_support_checks(payload: dict[str, Any]) -> dict[str, bool]:
    fields = payload.get("fields") if isinstance(payload.get("fields"), dict) else {}
    features = payload.get("features") if isinstance(payload.get("features"), dict) else {}
    source_field = fields.get("_source_id") if isinstance(fields.get("_source_id"), dict) else {}
    return {
        "source_id_meta_registered": bool(
            payload.get("source_id_meta_registered")
            or (
                source_field.get("registered")
                and source_field.get("show_in_rest")
            )
        ),
        "pipeline_source_id_filter_enabled": bool(
            payload.get("pipeline_source_id_filter_enabled")
            or features.get("pipeline_source_id_filter_enabled")
            or features.get("pipeline_source_id_filter")
        ),
        "duplicate_guard_enabled": bool(
            payload.get("duplicate_guard_enabled")
            or features.get("duplicate_guard_enabled")
            or features.get("pipeline_duplicate_source_id_guard")
        ),
    }


def _load_list(path: Path) -> list[dict[str, Any]]:
    data = load_json(str(path), default=[])
    return data if isinstance(data, list) else []


def _remove_file(path: Path, logger: logging.Logger) -> None:
    try:
        path.unlink()
        logger.info("Archivo de entrada completado y eliminado: %s", path)
    except FileNotFoundError:
        return
    except OSError as exc:
        logger.warning("No se pudo eliminar %s: %s", path, exc)


def _resume_item(news: dict, source_id: str) -> dict[str, Any]:
    source_url = canonicalize_url_for_key(
        news.get("source_url")
        or news.get("canonical_url")
        or news.get("url")
        or news.get("link")
    )
    return {
        "source_url": source_url,
        "source_title": news.get("titulo") or news.get("source_title") or "",
        "source_id": source_id,
    }


def _is_placeholder_title(value: str) -> bool:
    return normalize_text_for_key(value) in {"", "sin titulo", "sin tÃ­tulo"}


def _is_public_media_rate_limit(result: PublishResult) -> bool:
    error = str(result.error or "").lower()
    return (
        "featured_media_rate_limited" in error
        or "temporary_media_rate_limited" in error
        or "status=429" in error
        or "http_429" in error
    )


def _is_social_og_meta_rejection(exc: WordPressError) -> bool:
    payload = str(getattr(exc, "payload", "") or "").lower()
    message = str(exc).lower()
    text = payload + " " + message
    return (
        exc.status_code == 400
        and "meta" in text
        and (
            "rank_math" in text
            or "_holasalta_social_og" in text
            or "rest_invalid_param" in text
        )
    )


def _social_og_url_from_meta(meta: dict[str, Any]) -> str | None:
    return _https_url(
        meta.get("_holasalta_social_og_image_url")
        or meta.get("rank_math_facebook_image")
        or meta.get("rank_math_twitter_image")
    )


def _https_url(value: Any) -> str | None:
    url = str(value or "").strip()
    parsed = urlparse(url)
    if parsed.scheme == "https" and parsed.netloc:
        return url
    return None


def _openai_client():
    if not os.getenv("GEMINI_API_KEY"):
        return None
    try:
        import openai

        openai.api_key = os.getenv("GEMINI_API_KEY")
        openai.base_url = "https://generativelanguage.googleapis.com/v1beta/openai/"
        return openai
    except Exception:
        return None
