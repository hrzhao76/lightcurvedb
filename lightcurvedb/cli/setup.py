"""
Create the database tables if they do not exist.
"""

import asyncio

from loguru import logger

from lightcurvedb.config import Settings, get_backend


async def setup_database(settings: Settings | None = None, **backend_options):
    """Create every table and index in the configured database."""
    if settings is None:
        settings = Settings()

    logger.info(f"Setting up database with backend: {settings.backend_type}")
    async with get_backend(settings, initialize=False, **backend_options) as backend:
        await backend.setup()


def main():
    asyncio.run(setup_database())
