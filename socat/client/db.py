"""SOCat client backed by LightcurveDB catalog storage."""

from typing import Literal
from uuid import UUID

import astropy.units as u
import uuid7
from astropy.coordinates import ICRS
from astropy.time import Time
from astropy.units import Quantity

from lightcurvedb.client.sync import StorageClient
from lightcurvedb.config import Settings
from lightcurvedb.models.exceptions import CatalogNotFound
from lightcurvedb.models.source import Source, signed_ra
from lightcurvedb.models.source_catalog import AstroqueryService as ServiceRecord
from lightcurvedb.models.source_catalog import SolarSystemObject as SSORecord
from socat.astroquery import query_service
from socat.core.generator import SourceGenerator
from socat.database import (
    AstroqueryService,
    RegisteredFixedSource,
    RegisteredMovingSource,
    SolarSystemObject,
)
from socat.database.sources import FixedSourceRow, utc_datetime
from socat.settings import catalog_settings

from .core import ClientBase


def position_fields(position: ICRS | None, flux: Quantity | None) -> dict:
    fields = {}
    if position is not None:
        fields.update(ra_deg=float(position.ra.deg), dec_deg=float(position.dec.deg))
    if flux is not None:
        fields["flux_mjy"] = float(flux.to_value(u.mJy))
    return fields


def bounds_in_degrees(lower_left: ICRS, upper_right: ICRS) -> tuple[float, ...]:
    return (
        lower_left.ra.deg,
        upper_right.ra.deg,
        lower_left.dec.deg,
        upper_right.dec.deg,
    )


class Client(ClientBase):
    """Access fixed sources, solar-system ephemerides, and registered services."""

    def __init__(
        self,
        *,
        db_url: str | None = None,
        settings: Settings | None = None,
        storage: StorageClient | None = None,
    ):
        if storage is None:
            if settings is None:
                settings, db_url = catalog_settings(db_url)
            options = (
                {"conninfo": db_url}
                if db_url and settings.backend_type in ("postgres", "timescale")
                else {}
            )
            storage = StorageClient(settings, **options)
        self.storage = storage
        self.sources = storage.backend.sources

    def create_source(
        self,
        *,
        position: ICRS,
        name: str | None = None,
        flux: Quantity | None = None,
        flags: dict | None = None,
        source_id: UUID | None = None,
        variable: bool = False,
        extra: dict | None = None,
        properties: dict | None = None,
    ) -> RegisteredFixedSource:
        flags = flags or {}
        row = FixedSourceRow(
            source_id=source_id or uuid7.create(),
            name=name,
            **position_fields(position, flux),
            variable=variable,
            extra=extra,
            properties=properties,
            monitored=flags.get("monitored", False),
            pointing=flags.get("pointing", False),
        )
        self.storage.call(
            self.sources.create,
            Source(
                **row.model_dump(exclude={"ra_deg", "dec_deg"}),
                ra=row.ra_deg,
                dec=row.dec_deg,
            ),
        )
        return row.to_model()

    def create_name(
        self, *, name: str, astroquery_service: str
    ) -> RegisteredFixedSource:
        """Resolve an object name and register its coordinates.

        Parameters
        ----------
        name : str
            Name of the source to resolve.
        astroquery_service : str
            Name of the Astroquery service to query.

        Returns
        -------
        RegisteredFixedSource
            Source registered with the returned ICRS position, name and optional
            flux density in mJy.

        Raises
        ------
        ValueError
            If the service returns no object.
        """
        table = query_service(astroquery_service, "query_object", name)
        if not len(table):
            raise ValueError(f"No results found for {name} in {astroquery_service}.")
        position = ICRS(ra=table["ra"].quantity[0], dec=table["dec"].quantity[0])
        flux = table["flux"].quantity[0] if "flux" in table.colnames else None
        return self.create_source(position=position, name=name, flux=flux)

    def get_box_fixed(
        self, *, lower_left: ICRS, upper_right: ICRS
    ) -> list[RegisteredFixedSource]:
        bounds = bounds_in_degrees(lower_left, upper_right)
        rows = self.storage.call(self.sources.fixed_sources, bounds=bounds)
        return [
            FixedSourceRow.from_row(row.model_dump(exclude_unset=True)).to_model()
            for row in rows
        ]

    def get_source(self, *, source_id: UUID) -> RegisteredFixedSource:
        """Retrieve one fixed source.

        Raises
        ------
        CatalogNotFound
            If the identifier is absent.
        """
        rows = self.storage.call(self.sources.fixed_sources, source_id=source_id)
        if not rows:
            raise CatalogNotFound(f"Source with ID {source_id} not found")
        return FixedSourceRow.from_row(
            rows[0].model_dump(exclude_unset=True)
        ).to_model()

    def update_source(
        self,
        *,
        source_id: UUID,
        position: ICRS | None = None,
        name: str | None = None,
        flux: Quantity | None = None,
        flags: dict | None = None,
        variable: bool | None = None,
        extra: dict | None = None,
        properties: dict | None = None,
    ) -> RegisteredFixedSource:
        fields = {
            "name": name,
            **position_fields(position, flux),
            "variable": variable,
            "extra": extra,
            "properties": properties,
        }
        if flags:
            fields.update(
                {
                    key: bool(flags[key])
                    for key in ("monitored", "pointing")
                    if key in flags
                }
            )
        if position is not None:
            fields["ra"] = signed_ra(fields.pop("ra_deg"))
            fields["dec"] = fields.pop("dec_deg")
        changes = {key: value for key, value in fields.items() if value is not None}
        row = self.storage.call(self.sources.update_fixed, source_id, changes)
        return FixedSourceRow.from_row(row.model_dump(exclude_unset=True)).to_model()

    def delete_source(self, *, source_id: UUID, missing_ok: bool = True) -> None:
        self.storage.call(self.sources.delete_fixed, source_id, missing_ok)

    def create_service(self, *, name: str, config: dict) -> AstroqueryService:
        service = self.storage.call(
            self.sources.create_service, ServiceRecord(name=name, config=config)
        )
        return AstroqueryService.from_row(service.model_dump())

    def get_service(self, *, service_id: UUID) -> AstroqueryService:
        rows = self.storage.call(self.sources.find_services, service_id=service_id)
        if not rows:
            raise CatalogNotFound(f"No service with ID {service_id}")
        return AstroqueryService.from_row(rows[0].model_dump())

    def get_service_name(self, *, name: str) -> list[AstroqueryService]:
        rows = self.storage.call(self.sources.find_services, name=name)
        if not rows:
            raise CatalogNotFound(f"No service named {name}")
        return [AstroqueryService.from_row(row.model_dump()) for row in rows]

    def get_all_services(self) -> list[AstroqueryService]:
        rows = self.storage.call(self.sources.find_services)
        return [AstroqueryService.from_row(row.model_dump()) for row in rows]

    def update_service(
        self, *, service_id: UUID, name: str | None = None, config: dict | None = None
    ) -> AstroqueryService:
        fields = {"name": name, "config": config}
        changes = {key: value for key, value in fields.items() if value is not None}
        row = self.storage.call(self.sources.update_service, service_id, changes)
        return AstroqueryService.from_row(row.model_dump())

    def delete_service(self, *, service_id: UUID, missing_ok: bool = True) -> None:
        self.storage.call(self.sources.delete_service, service_id, missing_ok)

    def create_sso(
        self, *, name: str, MPC_id: int | None, flags: dict | None = None
    ) -> SolarSystemObject:
        flags = flags or {}
        sso = self.storage.call(
            self.sources.create_sso,
            SSORecord(
                name=name,
                mpc_id=MPC_id,
                monitored=bool(flags.get("monitored")),
                pointing=bool(flags.get("pointing")),
            ),
        )
        return SolarSystemObject.from_row(sso.model_dump())

    def get_sso(self, *, sso_id: UUID) -> SolarSystemObject:
        rows = self.storage.call(self.sources.find_ssos, sso_id=sso_id)
        if not rows:
            raise CatalogNotFound(f"No solar system object with ID {sso_id}")
        return SolarSystemObject.from_row(rows[0].model_dump())

    def get_sso_name(self, *, name: str) -> list[SolarSystemObject]:
        rows = self.storage.call(self.sources.find_ssos, name=name)
        if not rows:
            raise CatalogNotFound(f"No solar system object named {name}")
        return [SolarSystemObject.from_row(row.model_dump()) for row in rows]

    def get_sso_MPC_id(self, *, MPC_id: int) -> list[SolarSystemObject]:
        rows = self.storage.call(self.sources.find_ssos, mpc_id=MPC_id)
        if not rows:
            raise CatalogNotFound(f"No solar system object with MPC ID {MPC_id}")
        return [SolarSystemObject.from_row(row.model_dump()) for row in rows]

    def update_sso(
        self, *, sso_id: UUID, name: str | None = None, MPC_id: int | None = None
    ) -> SolarSystemObject:
        changes = {
            key: value
            for key, value in (("name", name), ("mpc_id", MPC_id))
            if value is not None
        }
        row = self.storage.call(self.sources.update_sso, sso_id, changes)
        return SolarSystemObject.from_row(row.model_dump())

    def delete_sso(self, *, sso_id: UUID, missing_ok: bool = True) -> None:
        self.storage.call(self.sources.delete_sso, sso_id, missing_ok)

    def write_ephem(
        self, ephem_id: UUID | None, fields: dict, name: str | None, MPC_id: int | None
    ) -> RegisteredMovingSource:
        """Check the parent's name and MPC number before committing a point.

        Raises
        ------
        CatalogNotFound
            If the target point or parent does not exist.
        ValueError
            If the supplied identifiers refer to a different object.
        """
        row = self.storage.call(
            self.sources.save_ephemeris,
            fields,
            existing_id=ephem_id,
            name=name,
            mpc_id=MPC_id,
        )
        return RegisteredMovingSource.from_row(row.model_dump())

    def create_ephem(
        self,
        *,
        sso_id: UUID,
        MPC_id: int | None,
        name: str,
        time: Time,
        position: ICRS,
        flux: Quantity | None = None,
    ) -> RegisteredMovingSource:
        fields = position_fields(position, flux)
        fields.update(sso_id=sso_id, time=utc_datetime(time))
        return self.write_ephem(None, fields, name, MPC_id)

    def get_ephem(self, *, ephem_id: UUID) -> RegisteredMovingSource:
        rows = self.storage.call(self.sources.points, ephem_id=ephem_id)
        return RegisteredMovingSource.from_row(rows[0].model_dump())

    def get_ephem_by_sso_id(self, *, sso_id: UUID) -> list[RegisteredMovingSource]:
        rows = self.storage.call(self.sources.points, sso_id=sso_id)
        return [RegisteredMovingSource.from_row(row.model_dump()) for row in rows]

    def get_ephem_points(
        self, *, sso_id: UUID, t_min: Time, t_max: Time
    ) -> list[RegisteredMovingSource]:
        rows = self.storage.call(
            self.sources.points,
            sso_id=sso_id,
            start=utc_datetime(t_min),
            end=utc_datetime(t_max),
        )
        return [RegisteredMovingSource.from_row(row.model_dump()) for row in rows]

    def update_ephem(
        self,
        *,
        ephem_id: UUID,
        sso_id: UUID | None = None,
        MPC_id: int | None = None,
        name: str | None = None,
        time: Time | None = None,
        position: ICRS | None = None,
        flux: Quantity | None = None,
    ) -> RegisteredMovingSource:
        """Update one ephemeris point, validating the parent object when supplied.

        Raises
        ------
        ValueError
            If no change is supplied or the identifiers disagree.
        """
        fields = position_fields(position, flux)
        if sso_id is not None:
            fields["sso_id"] = sso_id
        if time is not None:
            fields["time"] = utc_datetime(time)
        if not fields and name is None and MPC_id is None:
            raise ValueError(
                "At least one field must be provided to update the ephemeris point"
            )
        return self.write_ephem(ephem_id, fields, name, MPC_id)

    def delete_ephem(self, *, ephem_id: UUID, missing_ok: bool = True) -> None:
        self.storage.call(self.sources.delete_ephemeris, ephem_id, missing_ok)

    def get_box_sso(
        self, *, lower_left: ICRS, upper_right: ICRS, t_min: Time, t_max: Time
    ) -> list[SolarSystemObject]:
        bounds = bounds_in_degrees(lower_left, upper_right)
        rows = self.storage.call(
            self.sources.moving_objects,
            utc_datetime(t_min),
            utc_datetime(t_max),
            bounds=bounds,
        )
        return [SolarSystemObject.from_row(row.model_dump()) for row in rows]

    def get_source_generator(
        self,
        source: RegisteredFixedSource | SolarSystemObject,
        t_min: Time,
        t_max: Time,
    ) -> SourceGenerator:
        """
        SourceGenerator factory method.

        Parameters
        ----------
        source : RegisteredFixedSource | SolarSystemObject
            The source to generate for.
        t_min : Time
            The minimum time to generate for.
        t_max : Time
            The maximum time to generate for.

        Returns
        -------
        SourceGenerator
            A SourceGenerator for the given source and time range.
        """
        ephems = None
        if isinstance(source, SolarSystemObject):
            ephems = self.get_ephem_points(
                sso_id=source.sso_id, t_min=t_min, t_max=t_max
            )
        return SourceGenerator(source=source, ephems=ephems)

    def get_box(
        self, *, lower_left: ICRS, upper_right: ICRS, t_min: Time, t_max: Time
    ) -> list[SourceGenerator]:
        fixed = self.get_box_fixed(lower_left=lower_left, upper_right=upper_right)
        moving = self.get_box_sso(
            lower_left=lower_left, upper_right=upper_right, t_min=t_min, t_max=t_max
        )
        return [self.get_source_generator(s, t_min, t_max) for s in [*fixed, *moving]]

    def flagged_source_records(
        self, flag: Literal["monitored", "pointing"], t_min: Time, t_max: Time
    ) -> list[RegisteredFixedSource | SolarSystemObject]:
        """Find flagged objects with positions during the requested interval.

        Raises
        ------
        ValueError
            If the requested flag is unknown.
        """
        fixed = self.storage.call(self.sources.fixed_sources, flag=flag)
        moving = self.storage.call(
            self.sources.moving_objects,
            utc_datetime(t_min),
            utc_datetime(t_max),
            flag=flag,
        )
        sources = [
            FixedSourceRow.from_row(row.model_dump(exclude_unset=True)).to_model()
            for row in fixed
        ]
        return [
            *sources,
            *(SolarSystemObject.from_row(row.model_dump()) for row in moving),
        ]

    def flagged_sources(self, flag, t_min: Time, t_max: Time) -> list[SourceGenerator]:
        return [
            self.get_source_generator(s, t_min, t_max)
            for s in self.flagged_source_records(flag, t_min, t_max)
        ]

    def get_monitored_sources(
        self, *, t_min: Time, t_max: Time
    ) -> list[SourceGenerator]:
        return self.flagged_sources("monitored", t_min, t_max)

    def get_pointing_sources(
        self, *, t_min: Time, t_max: Time
    ) -> list[SourceGenerator]:
        return self.flagged_sources("pointing", t_min, t_max)


# Existing client imports share the same implementation.
AstorqueryClient = Client
EphemClient = Client
SolarSystemClient = Client
