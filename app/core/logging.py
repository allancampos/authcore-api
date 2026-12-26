"""How log lines look."""

import logging


def configure_logging() -> None:
    """Give our logs and Uvicorn's one format, with the time, on the standard error stream.

    Containers do not write log files. The platform collects what the process prints.
    """
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
    )
    # Uvicorn prints in its own format, without the time. Without its handlers, its messages
    # travel up to the root logger configured above.
    for name in ("uvicorn", "uvicorn.access"):
        logger = logging.getLogger(name)
        logger.handlers.clear()
        logger.propagate = True
