"""
Initialize the configured LightcurveDB database.
"""


def migrate():
    """
    Create the lightcurve, source and map tables or Parquet files.
    """
    import asyncio

    from lightcurvedb.cli.setup import setup_database
    from socat.settings import catalog_settings

    settings, url = catalog_settings()
    options = {"conninfo": url} if url and settings.backend_type == "postgres" else {}
    asyncio.run(setup_database(settings, **options))
