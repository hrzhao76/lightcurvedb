"""Compatibility imports for lightcurvedb.toolkit.sources.jplparquet."""

from lightcurvedb.toolkit.sources.jplparquet import (
    build_mock_database,
    ingest_jpl_parquet_file,
    main,
)

__all__ = ["build_mock_database", "ingest_jpl_parquet_file", "main"]


if __name__ == "__main__":
    main()
