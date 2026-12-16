"""Astronomy client for LightServe reads and LightGest writes."""

import astropy.units as u
import httpx

from lightcurvedb.models.exceptions import CatalogConflict, CatalogNotFound
from socat.client.core import ClientBase
from socat.core.generator import SourceGenerator
from socat.database import AstroqueryService, RegisteredMovingSource, SolarSystemObject
from socat.database.sources import FixedSourceRow, utc_datetime


def sky_bounds(lower_left, upper_right):
    """Convert an inclusive ICRS sky box to degrees, retaining RA wraparound."""
    return {
        "ra_min": lower_left.ra.deg,
        "dec_min": lower_left.dec.deg,
        "ra_max": upper_right.ra.deg,
        "dec_max": upper_right.dec.deg,
    }


def time_bounds(t_min, t_max):
    """Serialize the ends of an inclusive ephemeris window in UTC."""
    return {
        "t_min": utc_datetime(t_min).isoformat(),
        "t_max": utc_datetime(t_max).isoformat(),
    }


def fixed_fields(position, flux, flags, fields):
    data = {key: value for key, value in fields.items() if value is not None}
    if position is not None:
        data.update(ra=position.ra.deg, dec=position.dec.deg)
    if flux is not None:
        data["flux_mjy"] = flux.to_value(u.mJy)
    if flags:
        data.update(
            {key: bool(flags[key]) for key in ("monitored", "pointing") if key in flags}
        )
    return data


def ephem_fields(sso_id, name, MPC_id, position, time, flux):
    data = {}
    if sso_id is not None:
        data["sso_id"] = str(sso_id)
    if name is not None:
        data["name"] = name
    if MPC_id is not None:
        data["mpc_id"] = MPC_id
    if position is not None:
        data.update(ra_deg=position.ra.deg, dec_deg=position.dec.deg)
    if time is not None:
        data["time"] = utc_datetime(time).isoformat()
    if flux is not None:
        data["flux_mjy"] = flux.to_value(u.mJy)
    return data


class Client(ClientBase):
    """Read from LightServe and write to LightGest, optionally behind one gateway."""

    def __init__(
        self,
        hostname: str,
        *,
        ingest_hostname: str | None = None,
        bearer_token: str | None = None,
        transport=None,
    ):
        self.base_url = hostname.rstrip("/") + "/"
        self.ingest_url = (ingest_hostname or hostname).rstrip("/") + "/"
        self.headers = (
            {"Authorization": f"Bearer {bearer_token}"} if bearer_token else {}
        )
        self.transport = transport

    def request(self, method, path, *, body=None, params=None):
        url = self.base_url if method == "GET" else self.ingest_url
        with httpx.Client(transport=self.transport, timeout=30) as client:
            response = client.request(
                method, url + path, params=params, json=body, headers=self.headers
            )
        if response.status_code == 404:
            raise CatalogNotFound(response.json()["detail"])
        if response.status_code == 409:
            raise CatalogConflict(response.json()["detail"])
        response.raise_for_status()
        if response.content:
            return response.json()

    def create_source(
        self, *, position, flux=None, flags=None, source_id=None, **fields
    ):
        data = fixed_fields(position, flux, flags, fields)
        data.setdefault("name", None)
        if source_id is not None:
            data["source_id"] = str(source_id)
        data["source_id"] = self.request("PUT", "sources/", body=data)
        return FixedSourceRow.from_row(data).to_model()

    def create_name(self, *, name, astroquery_service):
        params = {"name": name, "astroquery_service": astroquery_service}
        row = self.request("POST", "sources/resolve", params=params)
        return FixedSourceRow.from_row(row).to_model()

    def get_source(self, *, source_id):
        row = self.request("GET", f"sources/{source_id}", params={"fixed_only": True})
        return FixedSourceRow.from_row(row).to_model()

    def get_box_fixed(self, *, lower_left, upper_right):
        rows = self.request(
            "GET", "sources/box", params=sky_bounds(lower_left, upper_right)
        )
        return [FixedSourceRow.from_row(row).to_model() for row in rows]

    def update_source(
        self, *, source_id, position=None, flux=None, flags=None, **fields
    ):
        data = fixed_fields(position, flux, flags, fields)
        row = self.request("PATCH", f"sources/{source_id}", body=data)
        return FixedSourceRow.from_row(row).to_model()

    def delete_source(self, *, source_id):
        self.request("DELETE", f"sources/{source_id}", params={"fixed_only": True})

    def create_sso(self, *, name, MPC_id=None, flags=None):
        body = {"name": name, "mpc_id": MPC_id, **(flags or {})}
        row = self.request("PUT", "solar-system-objects/", body=body)
        return SolarSystemObject.from_row(row)

    def get_sso(self, *, sso_id):
        return SolarSystemObject.from_row(
            self.request("GET", f"solar-system-objects/{sso_id}")
        )

    def get_sso_name(self, *, name):
        rows = self.request("GET", "solar-system-objects/", params={"name": name})
        return [SolarSystemObject.from_row(row) for row in rows]

    def get_sso_MPC_id(self, *, MPC_id):
        rows = self.request("GET", "solar-system-objects/", params={"mpc_id": MPC_id})
        return [SolarSystemObject.from_row(row) for row in rows]

    def update_sso(self, *, sso_id, name=None, MPC_id=None):
        data = {
            k: v for k, v in {"name": name, "mpc_id": MPC_id}.items() if v is not None
        }
        row = self.request("PATCH", f"solar-system-objects/{sso_id}", body=data)
        return SolarSystemObject.from_row(row)

    def delete_sso(self, *, sso_id):
        self.request("DELETE", f"solar-system-objects/{sso_id}")

    def create_ephem(self, *, sso_id, MPC_id, name, position, time, flux=None):
        data = ephem_fields(sso_id, name, MPC_id, position, time, flux)
        return RegisteredMovingSource.from_row(
            self.request("PUT", "ephemerides/", body=data)
        )

    def get_ephem(self, *, ephem_id):
        return RegisteredMovingSource.from_row(
            self.request("GET", f"ephemerides/{ephem_id}")
        )

    def get_ephem_points(self, *, sso_id, t_min, t_max):
        rows = self.request(
            "GET",
            f"solar-system-objects/{sso_id}/ephemerides",
            params=time_bounds(t_min, t_max),
        )
        return [RegisteredMovingSource.from_row(row) for row in rows]

    def get_ephem_by_sso_id(self, *, sso_id):
        rows = self.request("GET", f"solar-system-objects/{sso_id}/ephemerides")
        return [RegisteredMovingSource.from_row(row) for row in rows]

    def update_ephem(
        self,
        *,
        ephem_id,
        sso_id=None,
        MPC_id=None,
        name=None,
        position=None,
        time=None,
        flux=None,
    ):
        data = ephem_fields(sso_id, name, MPC_id, position, time, flux)
        row = self.request("PATCH", f"ephemerides/{ephem_id}", body=data)
        return RegisteredMovingSource.from_row(row)

    def delete_ephem(self, *, ephem_id):
        self.request("DELETE", f"ephemerides/{ephem_id}")

    def get_box_sso(self, *, lower_left, upper_right, t_min, t_max):
        params = sky_bounds(lower_left, upper_right) | time_bounds(t_min, t_max)
        rows = self.request("GET", "solar-system-objects/box", params=params)
        return [SolarSystemObject.from_row(row) for row in rows]

    def get_source_generator(self, source, t_min, t_max):
        points = None
        if isinstance(source, SolarSystemObject):
            points = self.get_ephem_points(
                sso_id=source.sso_id, t_min=t_min, t_max=t_max
            )
        return SourceGenerator(source=source, ephems=points)

    def get_box(self, *, lower_left, upper_right, t_min, t_max):
        bounds = {"lower_left": lower_left, "upper_right": upper_right}
        fixed = self.get_box_fixed(**bounds)
        moving = self.get_box_sso(**bounds, t_min=t_min, t_max=t_max)
        return [self.get_source_generator(s, t_min, t_max) for s in [*fixed, *moving]]

    def flagged_sources(self, flag, t_min, t_max):
        rows = self.request(
            "GET", f"sources/flagged/{flag}", params=time_bounds(t_min, t_max)
        )
        sources = [
            SolarSystemObject.from_row(row)
            if "sso_id" in row
            else FixedSourceRow.from_row(row).to_model()
            for row in rows
        ]
        return [self.get_source_generator(source, t_min, t_max) for source in sources]

    def get_monitored_sources(self, *, t_min, t_max):
        return self.flagged_sources("monitored", t_min, t_max)

    def get_pointing_sources(self, *, t_min, t_max):
        return self.flagged_sources("pointing", t_min, t_max)

    def create_service(self, *, name, config):
        row = self.request(
            "PUT", "astroquery-services/", body={"name": name, "config": config}
        )
        return AstroqueryService.from_row(row)

    def get_service(self, *, service_id):
        return AstroqueryService.from_row(
            self.request("GET", f"astroquery-services/{service_id}")
        )

    def get_service_name(self, *, name):
        rows = self.request("GET", "astroquery-services/", params={"name": name})
        return [AstroqueryService.from_row(row) for row in rows]

    def get_all_services(self):
        return [
            AstroqueryService.from_row(row)
            for row in self.request("GET", "astroquery-services/")
        ]

    def update_service(self, *, service_id, name=None, config=None):
        data = {
            k: v for k, v in {"name": name, "config": config}.items() if v is not None
        }
        row = self.request("PATCH", f"astroquery-services/{service_id}", body=data)
        return AstroqueryService.from_row(row)

    def delete_service(self, *, service_id):
        self.request("DELETE", f"astroquery-services/{service_id}")
