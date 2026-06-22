"""Throttle between batch publications: jitter delay + periodic batch pause.

Exists to avoid bursts against Hostinger/LiteSpeed when publishing 50-60
notes/day in a single run. Disabled entirely has zero effect on a single
manual publish.
"""

from __future__ import annotations

import logging
import random
import time

from .config import WordPressSettings

logger = logging.getLogger(__name__)


class PublishThrottle:
    def __init__(self, settings: WordPressSettings, *, sleep_fn=time.sleep, random_fn=random.uniform):
        self.settings = settings
        self._sleep = sleep_fn
        self._random = random_fn
        self._success_count = 0
        if settings.publish_throttle_enabled:
            logger.info("Publish throttle enabled")
        else:
            logger.info("Publish throttle disabled")

    def record_success(self) -> None:
        self._success_count += 1

    def wait_before_next(self, *, has_more_pending: bool, is_automated: bool) -> None:
        if not self.settings.publish_throttle_enabled:
            return
        if self.settings.publish_throttle_only_automated and not is_automated:
            logger.info("Publish throttle skipped for manual publish")
            return
        if not has_more_pending:
            logger.info("Publish throttle skipped because queue is empty")
            return

        if (
            self.settings.publish_batch_pause_enabled
            and self._success_count > 0
            and self.settings.publish_batch_size > 0
            and self._success_count % self.settings.publish_batch_size == 0
        ):
            pause_seconds = self.settings.publish_batch_pause_seconds
            logger.info(
                "Batch pause after %d successful publishes: waiting %.0f seconds",
                self._success_count,
                pause_seconds,
            )
            self._sleep(pause_seconds)
            return

        delay = self._random(
            self.settings.publish_delay_min_seconds,
            self.settings.publish_delay_max_seconds,
        )
        logger.info("Waiting %.1f seconds before next publish", delay)
        self._sleep(delay)
