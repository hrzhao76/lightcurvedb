"""Compatibility imports for lightcurvedb.toolkit.sources.bulk_sqlite."""

from lightcurvedb.toolkit.sources.bulk_sqlite import (
    PARTIAL_BUILD_ID,
    build,
    collect_sso_designations,
    create_schema,
    load_ephemerides,
    load_fixed_sources,
    load_solar_system_objects,
    main,
    partial_database,
    row_group_designation,
)

__all__ = [
    "PARTIAL_BUILD_ID",
    "build",
    "collect_sso_designations",
    "create_schema",
    "load_ephemerides",
    "load_fixed_sources",
    "load_solar_system_objects",
    "main",
    "partial_database",
    "row_group_designation",
]


if __name__ == "__main__":
    main()
