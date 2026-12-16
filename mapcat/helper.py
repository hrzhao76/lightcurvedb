"""Compatibility imports for lightcurvedb.toolkit.maps.settings."""

from lightcurvedb.cli.setup import main as migrate
from lightcurvedb.toolkit.maps.settings import (
    Settings,
    settings,
)

__all__ = ["Settings", "settings", "migrate"]
