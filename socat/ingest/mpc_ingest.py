"""Compatibility imports for lightcurvedb.toolkit.sources.mpc_ingest."""

from lightcurvedb.toolkit.sources.mpc_ingest import (
    build_mock_database,
    ingest_mpc_parquet_file,
    main,
)

__all__ = ["build_mock_database", "ingest_mpc_parquet_file", "main"]


if __name__ == "__main__":
    main()
