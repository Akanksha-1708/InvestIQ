import logging
import sys

from app.core.config import get_settings

def setup_logging()->logging.Logger:
    """Configure structured application logging."""
    settings=get_settings()
    level=getattr(logging,settings.log_level.upper(),logging.INFO)

    logging.basicConfig(
        level=level,
        format="%(asctime)s|%(levelname)-8s|%(name)s|%(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
        handlers=[logging.StreamHandler(sys.stdout)],
        force=True,
    )
    return logging.getLogger("investiq")

logger=setup_logging()
