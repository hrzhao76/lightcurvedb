"""
Ingest MPC ephemeris parquet files into SOCat.
"""

import argparse as ap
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


def ingest_mpc_parquet_file(
    client: ClientBase,
    filename: Path,
    downsample: int = 1,
) -> tuple[list[int], list[int]]:
    """
    Ingest an MPC parquet file into SOCat.

    Parameters
    ----------
    client : ClientBase
        SOCat client that will hold both the SSO entries and the time-dependent ephemeris positions.
    filename : Path
        Path to the MPC parquet file.
    downsample : int
        Downsample factor for the input ephem (e.g., 10 means keep every 10th row).

    Returns
    -------
    tuple[list[int], list[int]]
        Number of SSOs created and number of ephemeris points created at each index in the array.

    Raises
    ------
    ValueError
        If required columns are missing or a position has no valid identity.
    """

    data = pd.read_parquet(filename, dtype_backend="pyarrow")
    required_columns = {
        "encke_id",
        "designation",
        "time_utc",
        "skycoord.ra",
        "skycoord.dec",
        "delta",
    }
    missing_columns = required_columns.difference(data.columns)
    if missing_columns:
        raise ValueError(
            f"Missing required columns in {filename}: {sorted(missing_columns)}"
        )

    number_of_ssos = []
    number_of_ephems = []

    encke_ids = data["encke_id"]
    identifiers = (
        encke_ids.astype(object)
        .where(encke_ids.notna(), data["designation"])
        .map(normalize_designation)
    )
    for ssos, (identifier, rows) in enumerate(
        data.groupby(identifiers, sort=False), start=1
    ):
        mpc_id, name = _parse_designation(identifier)
        sso = client.create_sso(name=name, MPC_id=mpc_id, flags={"monitored": True})

        number_of_ssos.append(ssos)
        ephems = 0

        for _, row in tqdm(
            rows[::downsample].iterrows(),
            desc=f"Ingesting {identifier}",
            total=len(rows[::downsample]),
        ):
            unix_time = Time(row["time_utc"], format="isot", scale="utc")

            client.create_ephem(
                sso_id=sso.sso_id,
                MPC_id=mpc_id,
                name=name,
                time=unix_time,
                position=ICRS(
                    ra=float(row["skycoord.ra"]) * u.deg,
                    dec=float(row["skycoord.dec"]) * u.deg,
                ),
            )

            ephems += 1
        number_of_ephems.append(ephems)

    return number_of_ssos, number_of_ephems


def build_mock_database(filename: Path, downsample: int = 1) -> dict:
    """Build a serializable mock database from an MPC parquet file.

    Parameters
    ----------
    filename : Path
        Path to the MPC parquet file.
    downsample : int, optional
        Downsample factor the input parquet file, by default 1

    Returns
    -------
    dict
        Dictionary containing the mock database.
    """

    client = MockClient()
    number_of_ssos, number_of_ephems = ingest_mpc_parquet_file(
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


def main() -> None:  # pragma: no cover
    """Ingest an MPC parquet file into the configured database or a mock export."""

    parser = ap.ArgumentParser(
        prog="socat-mpc-parquet",
        description="Ingest an MPC ephemeris parquet file into SOCat",
    )

    parser.add_argument(
        "-f",
        "--file",
        type=Path,
        help="Input parquet file from MPC",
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
        ssos, points = ingest_mpc_parquet_file(catalog, args.file, args.downsample)
        if settings.client_type == "pickle":
            with settings.pickle_path.open("wb") as handle:
                pickle.dump(catalog, handle)

    print(
        f"Ingested {len(ssos)} solar system objects and {sum(points)} ephemeris points"
    )


if __name__ == "__main__":  # pragma: no cover
    main()
