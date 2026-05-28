import logging
import os
from logging.handlers import RotatingFileHandler


def configure_logger(
    name,
    log_path,
    *,
    level=logging.INFO,
    max_bytes=2_000_000,
    backup_count=3,
    stream=None,
    fmt="%(asctime)s [%(levelname)s] %(message)s",
):
    os.makedirs(os.path.dirname(log_path), exist_ok=True)

    logger = logging.getLogger(name)
    if getattr(logger, "_scrapping_logger_configured", False):
        return logger

    logger.setLevel(level)
    logger.propagate = False

    for handler in list(logger.handlers):
        logger.removeHandler(handler)
        try:
            handler.close()
        except Exception:
            pass

    formatter = logging.Formatter(fmt)

    file_handler = RotatingFileHandler(
        log_path,
        maxBytes=max_bytes,
        backupCount=backup_count,
        encoding="utf-8",
    )
    file_handler.setFormatter(formatter)
    logger.addHandler(file_handler)

    stream_handler = logging.StreamHandler(stream) if stream is not None else logging.StreamHandler()
    stream_handler.setFormatter(formatter)
    logger.addHandler(stream_handler)

    logger._scrapping_logger_configured = True
    return logger
