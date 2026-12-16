"""
TimescaleDB implementation of FluxMeasurementStorage protocol.
"""

import json
from uuid import UUID

from lightcurvedb.models.flags import PhotometryAssignment
from lightcurvedb.models.flux import FluxMeasurement
from lightcurvedb.storage.postgres.flux import PostgresFluxMeasurementStorage
from lightcurvedb.storage.timescale.schema import FLUX_INDEXES, FLUX_MEASUREMENTS_TABLE


class TimescaleFluxMeasurementStorage(PostgresFluxMeasurementStorage):
    """
    TimescaleDB flux measurement storage with array aggregations.
    """

    async def setup(self) -> None:
        await self.setup_schema(FLUX_MEASUREMENTS_TABLE, FLUX_INDEXES)

    async def create(self, measurement: FluxMeasurement) -> UUID:
        """
        Insert a detection or upsert forced photometry under its existing exposure ID.
        """
        conflict = "ON CONFLICT (measurement_id, time) DO NOTHING"
        if measurement.assignment == PhotometryAssignment.FORCED:
            conflict = f"""
                ON CONFLICT (time, frequency, module, source_id)
                    WHERE assignment = {PhotometryAssignment.FORCED} DO UPDATE
                SET ra = EXCLUDED.ra,
                    dec = EXCLUDED.dec,
                    ra_uncertainty = EXCLUDED.ra_uncertainty,
                    dec_uncertainty = EXCLUDED.dec_uncertainty,
                    flux = EXCLUDED.flux,
                    flux_err = EXCLUDED.flux_err,
                    extra = EXCLUDED.extra,
                    flags = EXCLUDED.flags,
                    flag_overrides = EXCLUDED.flag_overrides
            """

        query = f"""
            INSERT INTO flux_measurements (
                measurement_id, frequency, module, source_id, time, ra, dec,
                ra_uncertainty, dec_uncertainty,
                flux, flux_err, extra, flags, flag_overrides, assignment
            )
            VALUES (
                %(measurement_id)s, %(frequency)s, %(module)s, %(source_id)s, %(time)s,
                %(ra)s, %(dec)s, %(ra_uncertainty)s, %(dec_uncertainty)s,
                %(flux)s, %(flux_err)s, %(extra)s, %(flags)s, %(flag_overrides)s,
                %(assignment)s
            )
            {conflict}
            RETURNING measurement_id
        """

        with self.tracer.start_as_current_span("create_flux_measurement") as span:
            span.set_attribute("flux.num_measurements", 1)

            params = measurement.model_dump()

            if params["extra"] is not None:
                params["extra"] = json.dumps(params["extra"])

            async with self.cursor() as cur:
                await cur.execute(query, params)
                row = await cur.fetchone()
                if row is None:
                    raise ValueError(
                        f"Detection {measurement.measurement_id} already exists "
                        f"at {measurement.time}"
                    )
                return row[0]
