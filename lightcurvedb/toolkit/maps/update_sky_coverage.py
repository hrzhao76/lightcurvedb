from __future__ import annotations

import argparse
from collections.abc import Iterator
from pathlib import Path
from typing import TYPE_CHECKING, cast

import numpy as np
from tqdm import tqdm

from lightcurvedb.client.sync import StorageClient
from lightcurvedb.config import Settings as DatabaseSettings
from lightcurvedb.models.mapcat import DepthOneMap, SkyCoverage, tile_floor
from lightcurvedb.models.mapcat import dec_to_index as dec_to_index
from lightcurvedb.models.mapcat import ra_to_index as ra_to_index
from lightcurvedb.storage.prototype.maps import ProvidesMapStorage
from lightcurvedb.toolkit.maps.settings import settings

if TYPE_CHECKING:
    from pixell import enmap


def resolve_tmap(d1table: DepthOneMap, *, relative_to: Path | None = None) -> Path:
    """
    Resolve the local path to a tmap from a d1 table.

    Parameters
    ----------
    d1table : DepthOneMap
        The depth one map table to resolve the tmap for
    relative_to : Path, optional
        Base directory used when ingesting the map. Defaults to the configured
        depth_one_parent.

    Returns
    -------
    path : Path
        The local path to the tmap for the depth one map

    Raises
    ------
    ValueError
        If the map has no mean time path.
    """
    if d1table.mean_time_path is None:
        raise ValueError(f"No mean time map available for {d1table.map_name}")
    parent = settings.depth_one_parent if relative_to is None else Path(relative_to)
    return parent / d1table.mean_time_path


def index_to_skybox(ra_idx: int, dec_idx: int) -> np.ndarray:
    """
    Convert a sky coverage tile index to a sky box in radians

    Parameters
    ----------
    ra_idx : int
        The RA index of the sky coverage tile
    dec_idx : int
        The Dec index of the sky coverage tile

    Returns
    -------
    skybox : np.ndarray
        A 2x2 array containing the corners of the sky box in radians, in the format [[dec_min, ra_max], [dec_max, ra_min]]
    """
    ra_min = ra_idx * 10
    ra_max = ra_min + 10
    dec_min = (dec_idx - 9) * 10
    dec_max = dec_min + 10

    return np.array(
        [
            [np.deg2rad(dec_min), np.deg2rad(ra_max)],
            [np.deg2rad(dec_max), np.deg2rad(ra_min)],
        ]
    )


def _observed_pixel_coordinates(
    tmap: enmap.ndmap,
) -> Iterator[tuple[np.ndarray, np.ndarray]]:
    """Yield observed pixel rows and columns, processing 128 rows at a time.

    A pixel is observed if any component has a finite, nonzero value.
    Returned row numbers refer to the full map, not the current block.
    """
    for first_row in range(0, tmap.shape[-2], 128):
        block = np.asarray(tmap[..., first_row : first_row + 128, :])
        observed = np.isfinite(block) & (block != 0)
        component_axes = tuple(range(observed.ndim - 2))
        if component_axes:
            observed = np.any(observed, axis=component_axes)

        rows, columns = np.nonzero(observed)
        if rows.size:
            yield rows + first_row, columns


def _separable_car_axes(
    tmap: enmap.ndmap,
) -> tuple[np.ndarray, np.ndarray] | None:
    """Cache Dec per row and RA per column for unrotated equatorial CAR maps.

    Each sky tile is a rectangle of rows and columns for these maps, even
    when either pixel axis is reversed. Return None for other geometries.
    """
    wcs = tmap.wcs.wcs
    if list(wcs.ctype) != ["RA---CAR", "DEC--CAR"] or wcs.crval[1] != 0:
        return None

    # Off-diagonal matrix terms mix rows and columns, preventing this shortcut.
    pixel_matrix = wcs.get_pc()
    if not np.all(pixel_matrix == np.diag(np.diag(pixel_matrix))):
        return None

    nrows, ncolumns = tmap.shape[-2:]
    dec_by_row = np.rad2deg(
        tmap.pix2sky([np.arange(nrows), np.zeros(nrows)], safe=False)[0]
    )
    ra_by_column = np.rad2deg(
        tmap.pix2sky([np.zeros(ncolumns), np.arange(ncolumns)], safe=False)[1]
    )
    return dec_by_row, ra_by_column


def _sky_coordinates_to_tiles(
    dec_degrees: np.ndarray,
    ra_degrees: np.ndarray,
) -> tuple[np.ndarray, np.ndarray]:
    """Convert valid celestial coordinates into RA and Dec tile indices.

    RA wraps around the sky. Dec is offset by 90 degrees to index from the
    south pole; clipping keeps the north pole in the final tile. Boundary
    rounding uses the same tolerance as the scalar coordinate helpers.
    """
    valid = (
        np.isfinite(ra_degrees) & np.isfinite(dec_degrees) & (np.abs(dec_degrees) <= 90)
    )
    ra_tiles = tile_floor((ra_degrees[valid] % 360) / 10).astype(int) % 36
    dec_tiles = np.clip(tile_floor((dec_degrees[valid] + 90) / 10).astype(int), 0, 17)
    return ra_tiles, dec_tiles


def _coverage_for_nonseparable_wcs(tmap: enmap.ndmap) -> list[tuple[int, int]]:
    """Handle projections where a sky tile is not a pixel-axis rectangle."""
    covered_tiles = np.zeros((36, 18), dtype=bool)
    for rows, columns in _observed_pixel_coordinates(tmap):
        dec_degrees, ra_degrees = np.rad2deg(tmap.pix2sky([rows, columns], safe=False))
        ra_tiles, dec_tiles = _sky_coordinates_to_tiles(dec_degrees, ra_degrees)
        covered_tiles[ra_tiles, dec_tiles] = True

    ra_tiles, dec_tiles = np.nonzero(covered_tiles)
    return [(int(ra), int(dec)) for ra, dec in zip(ra_tiles, dec_tiles)]


def get_sky_coverage(tmap: enmap.ndmap) -> list[tuple[int, int]]:
    """Return sorted 10-degree tiles containing finite, nonzero pixel centers.

    For unrotated equatorial CAR maps, including ACT, loop over RA and Dec
    tiles and check their pixel rectangles. Select rows and columns by their
    WCS coordinates rather than submap rounding or assumed axis directions.
    Leading component axes are combined: any observed component marks a pixel.
    Other projections use a pixel-coordinate fallback.

    Parameters
    ----------
    tmap : enmap.ndmap
        Coverage map with celestial WCS and at least two spatial axes.

    Returns
    -------
    list
        Unique (RA, Dec) tile indices, with 0 <= RA < 36 and 0 <= Dec < 18.

    Raises
    ------
    ValueError
        If the map has fewer than two axes.
    """
    if tmap.ndim < 2:
        raise ValueError("Coverage maps must have at least two spatial axes")

    coordinate_axes = _separable_car_axes(tmap)
    if coordinate_axes is None:
        return _coverage_for_nonseparable_wcs(tmap)
    dec_by_row, ra_by_column = coordinate_axes

    # Assign pixel centers to tiles. Modulo wraps RA without rotating the sky.
    valid_ra = np.isfinite(ra_by_column)
    valid_dec = np.isfinite(dec_by_row) & (np.abs(dec_by_row) <= 90)
    column_tiles = np.full(ra_by_column.shape, -1, dtype=int)
    row_tiles = np.full(dec_by_row.shape, -1, dtype=int)
    column_tiles[valid_ra] = (
        tile_floor((ra_by_column[valid_ra] % 360) / 10).astype(int) % 36
    )
    row_tiles[valid_dec] = np.clip(
        tile_floor((dec_by_row[valid_dec] + 90) / 10).astype(int), 0, 17
    )

    tiles = []
    for ra_idx in np.unique(column_tiles[valid_ra]):
        columns = np.flatnonzero(column_tiles == ra_idx)
        for dec_idx in np.unique(row_tiles[valid_dec]):
            rows = np.flatnonzero(row_tiles == dec_idx)
            submap = np.asarray(tmap[..., rows[:, None], columns])
            if np.any(np.isfinite(submap) & (submap != 0)):
                tiles.append((int(ra_idx), int(dec_idx)))

    return tiles


def coverage_from_depthone(
    d1table: DepthOneMap, *, relative_to: Path | None = None
) -> list[SkyCoverage]:
    """
    Get the list of sky coverage tiles that cover a given depth one map

    Parameters
    ----------
    d1table : DepthOneMap
        The depth one map to get the sky coverage for
    relative_to : Path, optional
        Base directory used when ingesting the map. Defaults to the configured
        depth_one_parent.

    Returns
    -------
    tiles : list[SkyCoverage]
        A list of sky coverage tiles that cover the map
    """
    from pixell import enmap

    tmap_path = resolve_tmap(d1table, relative_to=relative_to)
    tmap = enmap.read_map(str(tmap_path))

    coverage_tiles = get_sky_coverage(tmap)

    return [
        SkyCoverage(x=tile[0], y=tile[1], map_id=d1table.map_id)
        for tile in coverage_tiles
    ]


async def update_coverage(
    storage: ProvidesMapStorage,
    *,
    replace: bool,
    relative_to: Path | None,
    progress: bool,
) -> None:
    """Write the observed tiles derived from each registered map's time map."""

    records = cast(list[DepthOneMap], await storage.find(DepthOneMap))
    for dmap in tqdm(records, disable=not progress, desc="Updating sky coverage"):
        previous = await storage.find(SkyCoverage, map_id=dmap.map_id)
        if previous and not replace:
            continue
        tiles = coverage_from_depthone(dmap, relative_to=relative_to)
        for tile in previous:
            await storage.delete(SkyCoverage, **tile.model_dump())
        for tile in tiles:
            await storage.create(tile)


def core(
    catalog: StorageClient,
    *,
    replace: bool = False,
    relative_to: Path | None = None,
    progress: bool = False,
) -> None:
    """Compute sky tiles for each depth-one map that has no coverage entries.

    Parameters
    ----------
    catalog : StorageClient
        Client for the backend in which to store the sky coverage tiles.
    replace : bool, optional
        Recompute and replace existing coverage as well.
    relative_to : Path, optional
        Base directory used when ingesting the maps. Defaults to the configured
        depth_one_parent.
    progress : bool, optional
        Show a progress bar for processing maps.
    """
    catalog.call(
        update_coverage,
        catalog.backend.maps,
        replace=replace,
        relative_to=relative_to,
        progress=progress,
    )


def main():
    parser = argparse.ArgumentParser(
        description="Generate sky coverage from time maps."
    )
    parser.add_argument(
        "--replace", action="store_true", help="Recompute and replace existing coverage"
    )
    parser.add_argument(
        "--relative-to", type=Path, help="Base directory used for ACT ingestion"
    )
    parser.add_argument(
        "--progress", action="store_true", help="Show progress bar for processing maps"
    )
    args = parser.parse_args()
    with StorageClient(DatabaseSettings()) as client:
        core(
            client,
            replace=args.replace,
            relative_to=args.relative_to,
            progress=args.progress,
        )
