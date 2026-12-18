"""Where the market data caches are, and what day it is in Brazil."""

import os
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo


def default_cache_dir():
    """$XDG_CACHE_HOME/luiza-reports, or ~/.cache/luiza-reports. Evaluated on every call."""
    base = os.environ.get("XDG_CACHE_HOME")
    return (Path(base) if base and os.path.isabs(base) else Path.home() / ".cache") / "luiza-reports"


def today():
    return datetime.now(ZoneInfo("America/Sao_Paulo")).date()
