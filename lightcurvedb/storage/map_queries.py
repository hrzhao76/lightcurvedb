"""Shared read queries for map records, sky coverage and input observations."""

import json
from abc import ABC, abstractmethod
from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import Any, overload
from uuid import UUID

from astropy.coordinates import ICRS
from pydantic import TypeAdapter

from lightcurvedb.models.exceptions import CatalogNotFound
from lightcurvedb.models.mapcat import (
    MAP_TABLES,
    DepthOneCoadd,
    DepthOneMap,
    MapRecord,
    PipelineInformation,
    PlanetMap,
    PointingResidual,
    TODDepthOne,
    dec_to_index,
    ra_to_index,
)
from lightcurvedb.storage.prototype.maps import MapInterval, TimeBinning

JSON_FIELDS: dict[type[MapRecord], set[str]] = {
    DepthOneMap: {"notes"},
    PlanetMap: {"proc", "detnum", "detid"},
    PointingResidual: {"residual_model", "residual_stats"},
    PipelineInformation: {"preprocess_info"},
}


def map_values(record: MapRecord) -> dict[str, Any]:
    """Prepare a map for storage, converting structured fields to JSON values."""
    values = dict(record)
    json_fields = JSON_FIELDS.get(type(record))
    if json_fields:
        values.update(record.model_dump(mode="json", include=json_fields))

    return values


class MapQueries(ABC):
    """
    Query the map catalog using the storage backend's SQL parameter marker.

    Each provider implements `read_rows` to bind the parameters and return rows
    keyed by column name. Table and primary-key names come from `MAP_TABLES`.
    """

    marker: str

    @abstractmethod
    async def read_rows(
        self, statement: str, parameters: Sequence[object]
    ) -> list[dict[str, Any]]:
        """Execute the query with parameters in placeholder order and return its rows."""

    @staticmethod
    def record_fields(model: type[MapRecord], row: Mapping[str, Any]) -> dict[str, Any]:
        """Copy a row and decode any structured model fields stored as JSON text."""
        fields = dict(row)
        for name in JSON_FIELDS.get(model, ()):
            if isinstance(fields[name], str):
                fields[name] = json.loads(fields[name])

        return fields

    @classmethod
    def record(cls, model: type[MapRecord], row: Mapping[str, Any]) -> MapRecord:
        """Construct the requested catalog record from a stored row."""
        return model.model_validate(cls.record_fields(model, row))

    async def find(self, model: type[MapRecord], **filters: object) -> list[MapRecord]:
        """
        List records of the given model in primary-key order.

        Each filter matches one model field by equality. A value of `None`
        matches SQL NULL. Unknown field names raise ValueError.
        """

        table, keys = MAP_TABLES[model]
        predicates = []
        parameters = []

        for name, value in filters.items():
            if name not in model.model_fields:
                raise ValueError(f"Unknown column {name!r} on {table}")
            if value is None:
                predicates.append(f'"{name}" IS NULL')
                continue

            adapter = TypeAdapter(model.model_fields[name].rebuild_annotation())
            value = adapter.validate_python(value)
            if name in JSON_FIELDS.get(model, ()):
                value = adapter.dump_python(value, mode="json")

            predicates.append(f'"{name}" = {self.marker}')
            parameters.append(value)

        where = "WHERE " + " AND ".join(predicates) if predicates else ""
        query = f"""
            SELECT * FROM "{table}"
            {where}
            ORDER BY {", ".join(keys)}
        """

        rows = await self.read_rows(query, parameters)
        return [self.record(model, row) for row in rows]

    async def get(self, model: type[MapRecord], **key: UUID | int | str) -> MapRecord:
        """
        Look up a map catalog record by its complete primary key.

        Raises
        ------
        ValueError
            If the supplied fields differ from the model's primary key.
        KeyError
            If the primary key does not identify a stored record.
        """

        _, primary_key = MAP_TABLES[model]
        if set(key) != set(primary_key):
            raise ValueError(f"Supply the primary key {primary_key}")

        rows = await self.find(model, **key)
        if not rows:
            raise KeyError(key)

        return rows[0]

    async def coadd_tube_slots(self, coadd_id: UUID) -> list[str]:
        """List distinct optics tube slots from a coadd's input maps, in slot order."""
        query = f"""
            SELECT DISTINCT tube_slot
            FROM depth_one_maps
            JOIN link_depth_one_map_to_coadd USING (map_id)
            WHERE coadd_id = {self.marker}
            ORDER BY tube_slot
        """

        rows = await self.read_rows(query, (coadd_id,))
        return [row["tube_slot"] for row in rows]

    async def map_time_range(self) -> tuple[datetime, datetime] | None:
        """Return the earliest start and latest stop across depth-one maps, or None if empty."""
        query = """
            SELECT MIN(start_time) AS start_time, MAX(stop_time) AS stop_time
            FROM depth_one_maps
        """

        (row,) = await self.read_rows(query, ())
        if row["start_time"] is None:
            return None

        return TypeAdapter(tuple[datetime, datetime]).validate_python(
            (row["start_time"], row["stop_time"])
        )

    async def map_intervals(
        self,
        *,
        frequencies: Sequence[str],
        tube_slots: Sequence[str],
        start: datetime | None = None,
        end: datetime | None = None,
    ) -> list[MapInterval]:
        """
        List depth-one observation intervals in start-time and map-ID order.

        Parameters
        ----------
        frequencies, tube_slots : sequence of str
            Include maps matching any listed frequency and any listed tube slot.
            An empty sequence for either filter yields no intervals.
        start, end : datetime, optional
            Inclusive lower and exclusive upper limits on the map start time.
        """

        if not frequencies or not tube_slots:
            return []

        predicates = []
        parameters: list[object] = []

        for name, values in (("frequency", frequencies), ("tube_slot", tube_slots)):
            markers = ", ".join([self.marker] * len(values))
            predicates.append(f"{name} IN ({markers})")
            parameters.extend(values)

        if start is not None:
            predicates.append(f"start_time >= {self.marker}")
            parameters.append(start)
        if end is not None:
            predicates.append(f"start_time < {self.marker}")
            parameters.append(end)

        query = f"""
            SELECT map_id, frequency, start_time, stop_time
            FROM depth_one_maps
            WHERE {" AND ".join(predicates)}
            ORDER BY start_time, map_id
        """

        rows = await self.read_rows(query, parameters)
        return [MapInterval.model_validate(row) for row in rows]

    async def observations_for_map(self, map_id: UUID) -> list[TODDepthOne]:
        """
        List a depth-one map's input observations in TOD ID order.

        A registered map with no linked observations yields an empty list.
        An unknown map ID raises CatalogNotFound.
        """

        query = f"""
            SELECT tod.*
            FROM depth_one_maps AS maps
            LEFT JOIN link_tod_to_depth_one_map USING (map_id)
            LEFT JOIN tod_depth_one AS tod USING (tod_id)
            WHERE maps.map_id = {self.marker}
            ORDER BY tod.tod_id
        """

        rows = await self.read_rows(query, (map_id,))
        if not rows:
            raise CatalogNotFound(f"No depth-one map with ID {map_id}")

        return [
            TODDepthOne.model_validate(row) for row in rows if row["tod_id"] is not None
        ]

    async def maps_by_observations(
        self, obs_ids: Sequence[str]
    ) -> tuple[dict[str, list[DepthOneMap]], list[str]]:
        """
        Find the depth-one maps made from each requested observation.

        Returns
        -------
        dict of str to list of DepthOneMap
            Linked maps grouped by observation ID, in map ID order within each group.
        list of str
            Registered observations without maps, in the order supplied.

        Raises
        ------
        CatalogNotFound
            If an observation ID has no entry in the time-ordered data catalog.
        """

        if not obs_ids:
            return {}, []

        markers = ", ".join([self.marker] * len(obs_ids))
        query = f"""
            SELECT DISTINCT tod.obs_id, maps.*
            FROM tod_depth_one AS tod
            LEFT JOIN link_tod_to_depth_one_map USING (tod_id)
            LEFT JOIN depth_one_maps AS maps USING (map_id)
            WHERE tod.obs_id IN ({markers})
            ORDER BY tod.obs_id, maps.map_id
        """

        rows = await self.read_rows(query, obs_ids)

        by_observation: dict[str, list[DepthOneMap]] = {}
        for row in rows:
            fields = self.record_fields(DepthOneMap, row)
            maps = by_observation.setdefault(fields.pop("obs_id"), [])
            if fields["map_id"] is not None:
                maps.append(DepthOneMap.model_validate(fields))

        unlinked = []
        for obs_id in obs_ids:
            if obs_id not in by_observation:
                raise CatalogNotFound(f"No TODs with obs ID {obs_id} found.")
            if not by_observation[obs_id]:
                unlinked.append(obs_id)

        linked = {obs_id: maps for obs_id, maps in by_observation.items() if maps}
        return linked, unlinked

    @overload
    async def maps_by_coverage(self, position: ICRS) -> list[DepthOneMap]: ...

    @overload
    async def maps_by_coverage(
        self, position: list[ICRS]
    ) -> list[list[DepthOneMap]]: ...

    async def maps_by_coverage(
        self, position: ICRS | list[ICRS]
    ) -> list[DepthOneMap] | list[list[DepthOneMap]]:
        """
        Find maps registered in the ten-degree ICRS tile containing each position.

        A single position returns its maps in map ID order. A list returns one
        such list per input, preserving repeated positions and empty matches.
        """

        points = position if isinstance(position, list) else [position]
        if not points:
            return []

        tiles = [
            (ra_to_index(point.ra.deg), dec_to_index(point.dec.deg)) for point in points
        ]
        by_tile: dict[tuple[int, int], list[DepthOneMap]] = {tile: [] for tile in tiles}

        pairs = ", ".join([f"({self.marker}, {self.marker})"] * len(by_tile))
        query = f"""
            SELECT coverage.x, coverage.y, maps.*
            FROM depth_one_sky_coverage AS coverage
            JOIN depth_one_maps AS maps USING (map_id)
            WHERE (coverage.x, coverage.y) IN (VALUES {pairs})
            ORDER BY maps.map_id
        """

        parameters = [coordinate for tile in by_tile for coordinate in tile]
        rows = await self.read_rows(query, parameters)

        for row in rows:
            fields = self.record_fields(DepthOneMap, row)
            tile = (fields.pop("x"), fields.pop("y"))
            by_tile[tile].append(DepthOneMap.model_validate(fields))

        if isinstance(position, list):
            return [by_tile[tile] for tile in tiles]
        return by_tile[tiles[0]]

    async def select_maps(
        self,
        model: type[DepthOneMap | DepthOneCoadd],
        *,
        frequency: str | None = None,
        tube_slot: str | None = None,
        coadd_type: str | None = None,
        ids: Sequence[UUID] = (),
        start: datetime | None = None,
        end: datetime | None = None,
        time_binning: TimeBinning = "left-bound",
        tiles: Sequence[tuple[int, int]] = (),
    ) -> list[DepthOneMap | DepthOneCoadd]:
        """
        Select depth-one maps or coadds in start-time and primary-key order.

        Parameters
        ----------
        model : type of DepthOneMap or DepthOneCoadd
            Catalog to search.
        frequency, tube_slot, coadd_type : str, optional
            Match a frequency channel, a map's optics tube slot or a coadd's type.
        ids : sequence of UUID, optional
            Restrict the result to these map or coadd IDs when supplied.
        start, end : datetime, optional
            Inclusive lower and exclusive upper time bounds. Either may be omitted.
        time_binning : {"left-bound", "right-bound", "restrictive", "loose"}
            For left-bound, compare the observation start to both bounds.
            For right-bound, compare the stop. Restrictive requires the start
            at or after the lower bound and the stop before the upper bound.
            Loose requires the stop at or after the lower bound and the start
            before the upper bound.
        tiles : sequence of (int, int), optional
            Restrict maps to those covering any of the supplied (RA, Dec) tile
            indices. Each tile spans ten degrees on each axis.

        Raises
        ------
        ValueError
            If the model or time binning is unsupported, or a filter belongs
            to the other catalog.
        """

        if model not in (DepthOneMap, DepthOneCoadd):
            raise ValueError("Select DepthOneMap or DepthOneCoadd")
        if model is DepthOneCoadd and (tube_slot or tiles):
            raise ValueError("Tube and sky tile filters require a depth-one map")
        if model is DepthOneMap and coadd_type:
            raise ValueError("Coadd type requires a depth-one coadd")

        time_columns = {
            "restrictive": ("start_time", "stop_time"),
            "loose": ("stop_time", "start_time"),
            "left-bound": ("start_time", "start_time"),
            "right-bound": ("stop_time", "stop_time"),
        }
        if time_binning not in time_columns:
            raise ValueError(f"Unknown time_binning {time_binning!r}")
        lower_column, upper_column = time_columns[time_binning]

        table, (key,) = MAP_TABLES[model]
        predicates = []
        parameters: list[object] = []

        for name, value in (
            ("frequency", frequency),
            ("tube_slot", tube_slot),
            ("coadd_type", coadd_type),
        ):
            if value:
                predicates.append(f"{name} = {self.marker}")
                parameters.append(value)

        if start is not None:
            predicates.append(f"{lower_column} >= {self.marker}")
            parameters.append(start)
        if end is not None:
            predicates.append(f"{upper_column} < {self.marker}")
            parameters.append(end)

        if ids:
            markers = ", ".join([self.marker] * len(ids))
            predicates.append(f"{key} IN ({markers})")
            parameters.extend(ids)

        if tiles:
            pairs = ", ".join([f"({self.marker}, {self.marker})"] * len(tiles))
            predicates.append(f"""map_id IN (
                SELECT map_id FROM depth_one_sky_coverage
                WHERE (x, y) IN (VALUES {pairs})
            )""")
            parameters.extend(int(index) for tile in tiles for index in tile)

        where = "WHERE " + " AND ".join(predicates) if predicates else ""
        query = f"""
            SELECT * FROM {table}
            {where}
            ORDER BY start_time, {key}
        """

        rows = await self.read_rows(query, parameters)
        return [model.model_validate(self.record_fields(model, row)) for row in rows]
