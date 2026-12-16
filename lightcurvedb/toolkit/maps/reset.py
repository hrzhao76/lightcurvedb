"""
Reset processing statuses for depth-one maps and coadds.
"""

import argparse as ap
from datetime import timezone
from typing import cast
from uuid import UUID

from lightcurvedb.client.sync import StorageClient
from lightcurvedb.config import Settings as DatabaseSettings
from lightcurvedb.models.mapcat import (
    DepthOneMap,
    PointingResidual,
    TimeDomainProcessing,
)
from lightcurvedb.storage.prototype.maps import ProvidesMapStorage

VALID_STATUSES = ["failed", "completed", "permafail"]

HELP_TEXT = """Reset processing statuses for depth-one maps and coadds.
Removing a map's status (the default) also deletes its pointing residual.
Statuses can be set to 'failed', 'completed', or 'permafail'
(which tells the pipeline not to retry the map due to a pathological failure),
 or removed entirely by not specifying a target status.

Entries to reset can be filtered by map ID, coadd ID, time range (using the
map's ctime), and/or current processing status. --start-time/--end-time only
filter map-linked entries using the depth-one map's ctime.
"""

USAGE = """Examples:

  Reset all processing statuses to 'failed':

    mapcatreset --status failed

  Remove processing status entries for specific map IDs:

    mapcatreset --map-id 3fa85f64-5717-4562-b3fc-2c963f66afa6

  Reset entries with status 'running' to 'failed' in a time range:

    mapcatreset --status failed --from-status running \\
        --start-time 1755000000 --end-time 1756000000

  Mark a specific map as 'permafail' (will not be retried by the pipeline):

    mapcatreset --status permafail --map-id 3fa85f64-5717-4562-b3fc-2c963f66afa6

  Mark a specific coadd as 'permafail':

    mapcatreset --status permafail --coadd-id 9c858901-8a57-4791-81fe-4c455b0c9c78
"""


def core(catalog: StorageClient, args: ap.Namespace) -> None:
    """Reset matching processing statuses and remove their pointing fits on deletion.

    Parameters
    ----------
    catalog : StorageClient
        Client for the backend containing processing status and pointing residuals.
    args : argparse.Namespace
        Parsed map, coadd, time, and status filters and the target status.
    """
    catalog.call(reset_statuses, catalog.backend.maps, args)


async def reset_statuses(storage: ProvidesMapStorage, args: ap.Namespace) -> None:
    """Reset the selected maps or coadds with their associated pointing data."""

    filters = {"processing_status": args.from_status} if args.from_status else {}
    entries = cast(
        list[TimeDomainProcessing], await storage.find(TimeDomainProcessing, **filters)
    )
    if args.map_id:
        entries = [entry for entry in entries if entry.map_id in args.map_id]
    if args.coadd_id:
        entries = [entry for entry in entries if entry.coadd_id in args.coadd_id]
    if args.start_time is not None or args.end_time is not None:
        map_ids = set()
        for dmap in cast(list[DepthOneMap], await storage.find(DepthOneMap)):
            ctime = dmap.ctime
            if ctime.tzinfo is None:
                ctime = ctime.replace(tzinfo=timezone.utc)
            timestamp = ctime.timestamp()
            if args.start_time is not None and timestamp < args.start_time:
                continue
            if args.end_time is not None and timestamp > args.end_time:
                continue
            map_ids.add(dmap.map_id)
        entries = [entry for entry in entries if entry.map_id in map_ids]

    for entry in entries:
        if args.status is not None:
            entry.processing_status = args.status
            await storage.update(entry)
            continue
        if entry.map_id is not None:
            fits = cast(
                list[PointingResidual],
                await storage.find(PointingResidual, map_id=entry.map_id),
            )
            for fit in fits:
                await storage.delete(
                    PointingResidual, pointing_residual_id=fit.pointing_residual_id
                )
        await storage.delete(
            TimeDomainProcessing, processing_status_id=entry.processing_status_id
        )


def main():
    parser = ap.ArgumentParser(
        prog="mapcatreset",
        usage=USAGE,
        description=HELP_TEXT,
        formatter_class=ap.RawDescriptionHelpFormatter,
    )

    parser.add_argument(
        "-s",
        "--status",
        type=str,
        choices=VALID_STATUSES,
        default=None,
        help=(
            f"New status to set. Options: {', '.join(VALID_STATUSES)}. "
            "If not provided, matching processing status entries are removed."
        ),
    )

    parser.add_argument(
        "-m",
        "--map-id",
        type=UUID,
        nargs="+",
        default=None,
        help="Only reset entries for these map IDs.",
    )

    parser.add_argument(
        "-c",
        "--coadd-id",
        type=UUID,
        nargs="+",
        default=None,
        help="Only reset entries for these coadd IDs.",
    )

    parser.add_argument(
        "--start-time",
        type=float,
        default=None,
        help=(
            "Only reset entries for maps whose ctime is >= START_TIME (unix timestamp)."
        ),
    )

    parser.add_argument(
        "--end-time",
        type=float,
        default=None,
        help=(
            "Only reset entries for maps whose ctime is <= END_TIME (unix timestamp)."
        ),
    )

    parser.add_argument(
        "--from-status",
        type=str,
        default=None,
        help="Only reset entries that currently have this processing status.",
    )

    args = parser.parse_args()

    with StorageClient(DatabaseSettings()) as client:
        core(client, args)
