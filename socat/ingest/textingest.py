"""Compatibility imports for lightcurvedb.toolkit.sources.textingest."""

from lightcurvedb.toolkit.sources.textingest import (
    ingest_text_file,
    main,
)

__all__ = ["ingest_text_file", "main"]


if __name__ == "__main__":
    main()
