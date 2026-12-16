"""
Ingest JPL ephemeris parquet files into SOCat.
"""

import pickle
from pathlib import Path

import pandas as pd
from astropy import units as u
from astropy.coordinates import ICRS
from astropy.time import Time
from tqdm import tqdm

from socat.client.core import ClientBase
from socat.client.mock import Client as MockClient
from socat.client.settings import SOCatClientSettings

from .utils import _parse_designation, normalize_designation


def ingest_jpl_parquet_file(
    client: ClientBase,
    filename: Path,
    downsample: int = 1,
    *,
    monitored: bool = True,
) -> tuple[int, int]:
    """
    Ingest a JPL Horizons parquet file into SOCat.

    Parameters
    ----------
    client : ClientBase
        SOCat client that will hold both the SSO entries and the time-dependent ephemeris positions.
    filename : Path
        Path to the JPL parquet file.
    downsample : int
        Downsample factor for the input ephem (e.g., 10 means keep every 10th row).
    monitored : bool
        Mark imported objects for monitoring.

    Returns
    -------
    tuple[int, int]
        Number of SSOs created and number of ephemeris points created.

    Raises
    ------
    ValueError
        If required columns are missing or a designation is invalid.
    """
    data = pd.read_parquet(filename, dtype_backend="pyarrow")
    required_columns = {"designation", "julian_day", "ra_deg", "dec_deg"}
    missing_columns = required_columns.difference(data.columns)
    if missing_columns:
        raise ValueError(
            f"Missing required columns in {filename}: {sorted(missing_columns)}"
        )

    number_of_ssos = 0
    number_of_ephems = 0

    designations = data["designation"].map(normalize_designation)
    for designation, rows in data.groupby(designations, sort=False):
        mpc_id, name = _parse_designation(designation)
        sso = client.create_sso(
            name=name, MPC_id=mpc_id, flags={"monitored": monitored}
        )
        number_of_ssos += 1

        for _, row in tqdm(
            rows[::downsample].iterrows(),
            desc=f"Ingesting {designation}",
            total=len(rows[::downsample]),
        ):
            flux = None  # Default flux if not provided
            if "flux_mJy" in row.index and pd.notna(row["flux_mJy"]):
                flux = row["flux_mJy"] * u.mJy

            unix_time = Time(row["julian_day"], format="jd")

            client.create_ephem(
                sso_id=sso.sso_id,
                MPC_id=mpc_id,
                name=name,
                time=unix_time,
                position=ICRS(
                    ra=float(row["ra_deg"]) * u.deg,
                    dec=float(row["dec_deg"]) * u.deg,
                ),
                flux=flux,
            )
            number_of_ephems += 1

    return number_of_ssos, number_of_ephems


def build_mock_database(filename: Path, downsample: int = 1) -> dict:
    """Build a serializable mock database from a JPL parquet file."""
    settings = SOCatClientSettings()
    client = (
        settings.client
        if settings.client_type == "pickle" and settings.pickle_path is not None
        else MockClient()
    )

    number_of_ssos, number_of_ephems = ingest_jpl_parquet_file(
        client,
        filename=filename,
        downsample=int(downsample),
    )

    return {
        "solar_system": client.sso,
        "ephem": client.ephem,
        "meta": {
            "source_file": str(filename),
            "number_of_ssos": number_of_ssos,
            "number_of_ephems": number_of_ephems,
        },
    }


def main():  # pragma: no cover
    import argparse as ap

    parser = ap.ArgumentParser(
        prog="socat-jpl-parqet",
        description="Ingest a JPL ephemeris parquet file into SOCat",
    )

    parser.add_argument(
        "-f",
        "--file",
        type=Path,
        help="Input parquet file downloaded from JPL Horizons",
        required=True,
    )

    parser.add_argument(
        "-d",
        "--downsample",
        type=int,
        help="Downsample factor for the input parquet file (e.g., 10 means keep every 10th row)",
        default=1,
    )

    parser.add_argument(
        "-o",
        "--output",
        type=Path,
        help="File to serialize the mock database as a pickle",
        required=False,
        default=None,
    )

    args = parser.parse_args()

    settings = SOCatClientSettings()
    if args.output is not None:
        database = build_mock_database(args.file, args.downsample)
        ssos = database["meta"]["number_of_ssos"]
        points = database["meta"]["number_of_ephems"]
        with args.output.open("wb") as handle:
            pickle.dump(database, handle)
    else:
        if settings.client_type == "pickle" and settings.pickle_path is None:
            parser.error(
                "Supply --output, configure a pickle path, or select the db client"
            )
        catalog = settings.client
        ssos, points = ingest_jpl_parquet_file(catalog, args.file, args.downsample)
        if settings.client_type == "pickle":
            with settings.pickle_path.open("wb") as handle:
                pickle.dump(catalog, handle)

    print(f"Ingested {ssos} solar system objects and {points} ephemeris points")


if __name__ == "__main__":  # pragma: no cover
    main()
