"""
Analysis of flux measurements and lightcurves.
"""

import asyncio
from collections import defaultdict
from datetime import datetime
from uuid import UUID

from opentelemetry import metrics, trace
from psycopg.rows import class_row

from lightcurvedb.models.statistics import SourceStatistics
from lightcurvedb.storage.postgres.flux import PostgresFluxMeasurementStorage
from lightcurvedb.storage.postgres.lightcurves import PostgresLightcurveProvider
from lightcurvedb.storage.postgres.schema import CATALOG_OBSERVATIONS
from lightcurvedb.storage.prototype.analysis import ProvidesAnalysis


class PostgresAnalysisProvider(ProvidesAnalysis):
    async def setup(self) -> None:
        pass

    def __init__(
        self,
        flux_storage: PostgresFluxMeasurementStorage,
        lightcurve_provider: PostgresLightcurveProvider,
        tracer: trace.Tracer | None = None,
        meter: metrics.Meter | None = None,
    ):
        self.flux_storage = flux_storage
        self.lightcurve_provider = lightcurve_provider
        self.tracer = tracer or trace.get_tracer(
            "lightcurvedb-postgres-analysis-provider"
        )
        self.meter = meter or metrics.get_meter(
            "lightcurvedb-postgres-analysis-provider"
        )

    async def get_source_statistics_for_frequency_and_module(
        self,
        source_id: UUID,
        module: str,
        frequency: int,
        start_time: datetime | None = None,
        end_time: datetime | None = None,
    ) -> SourceStatistics:
        """
        Get statistics for a given source for a specific frequency and module.
        Supports "module = 'all'" to get statistics across all modules for the
        given frequency.
        """
        where_clauses = [
            "source_id = %(source_id)s",
            CATALOG_OBSERVATIONS,
            "frequency = %(frequency)s",
        ]
        params: dict[str, int | str | datetime | UUID] = {
            "source_id": source_id,
            "frequency": frequency,
        }

        if start_time is not None:
            where_clauses.append("time >= %(start_time)s")
            params["start_time"] = start_time
        if end_time is not None:
            where_clauses.append("time <= %(end_time)s")
            params["end_time"] = end_time
        if module != "all":
            where_clauses.append("module = %(module)s")
            params["module"] = module

        module_col = "%(module)s" if module != "all" else "'all'"
        query = f"""
            SELECT
                %(source_id)s as source_id,
                {module_col} as module,
                %(frequency)s as frequency,
                COUNT(*) as measurement_count,
                MIN(flux) as min_flux,
                MAX(flux) as max_flux,
                AVG(flux) as mean_flux,
                STDDEV(flux) as stddev_flux,
                PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY flux) as median_flux,
                SUM(flux / NULLIF(POWER(flux_err, 2), 0)) /
                    NULLIF(SUM(1.0 / NULLIF(POWER(flux_err, 2), 0)), 0)
                    AS weighted_mean_flux,
                1.0 / SQRT(NULLIF(SUM(1.0 / NULLIF(POWER(flux_err, 2), 0)), 0))
                    AS weighted_error_on_mean_flux,
                MIN(time) as start_time,
                MAX(time) as end_time
            FROM flux_measurements
            WHERE {" AND ".join(where_clauses)}
        """

        with self.tracer.start_as_current_span(
            "get_source_statistics_for_frequency_and_module",
            attributes={
                "source_id": str(source_id),
                "module": module,
                "frequency": frequency,
                "start_time": start_time,
                "end_time": end_time,
            },
        ) as span:
            async with self.flux_storage.cursor(
                row_factory=class_row(SourceStatistics)
            ) as cur:
                await cur.execute(query, params)
                row = await cur.fetchone()
                if row is None:
                    span.set_status(trace.Status(trace.StatusCode.ERROR))
                    raise ValueError(f"No statistics found for source {source_id}")
                span.set_status(trace.Status(trace.StatusCode.OK))
            return row

    async def get_source_statistics_for_frequency(
        self,
        source_id: UUID,
        frequency: int,
        start_time: datetime | None = None,
        end_time: datetime | None = None,
    ) -> SourceStatistics:
        """
        Get source statistics for a given frequency.
        """

        return await self.get_source_statistics_for_frequency_and_module(
            source_id=source_id,
            module="all",
            frequency=frequency,
            start_time=start_time,
            end_time=end_time,
        )

    async def get_source_statistics(
        self,
        source_id: UUID,
        collate_modules: bool = False,
        start_time: datetime | None = None,
        end_time: datetime | None = None,
    ) -> dict[str, SourceStatistics]:
        """
        Get source statistics across all frequencies and modules.
        """

        with self.tracer.start_as_current_span(
            "get_source_statistics",
            attributes={
                "source_id": str(source_id),
                "collate_modules": collate_modules,
                "start_time": start_time,
                "end_time": end_time,
            },
        ) as span:
            module_frequency_pairs = (
                await self.lightcurve_provider.get_module_frequency_pairs_for_source(
                    source_id=source_id
                )
            )

            if collate_modules:
                unique_frequencies = set(pair[1] for pair in module_frequency_pairs)
                module_frequency_pairs = [("all", freq) for freq in unique_frequencies]

            statistics = await asyncio.gather(
                *[
                    self.get_source_statistics_for_frequency_and_module(
                        source_id=source_id,
                        module=module,
                        frequency=frequency,
                        start_time=start_time,
                        end_time=end_time,
                    )
                    for module, frequency in module_frequency_pairs
                ]
            )
            span.set_attribute("lcs:num_statistics", len(statistics))

            if collate_modules:
                return {str(stats.frequency): stats for stats in statistics}

            else:
                return {
                    f"{stats.module}_{stats.frequency}": stats for stats in statistics
                }

    async def get_median_flux_for_all_sources(self) -> dict[UUID, dict[str, float]]:
        """
        Get the median flux for every source, grouped by module and frequency
        (keyed as f"{module}_{frequency}", matching
        get_source_statistics_for_frequency_and_module's non-collated key
        format), in a single aggregate query (avoids one query per source).

        Based on the last 30 days to avoid sorting over the entire table, which would
        scale poorly as data accumulates. This mirrors the "current month" semantics
        used by TimescaleAnalysisProvider's continuous-aggregate version, which is
        grouped by module for the same reason its other monthly aggregates are.

        Note that in both implementations, a source with no measurements in the last
        30 days would report no median_flux.
        """
        query = f"""
            SELECT
                source_id,
                module,
                frequency,
                PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY flux) as median_flux
            FROM flux_measurements
            WHERE time >= now() - interval '30 days'
              AND {CATALOG_OBSERVATIONS}
            GROUP BY source_id, module, frequency
        """

        with self.tracer.start_as_current_span("get_median_flux_for_all_sources"):
            async with self.flux_storage.cursor() as cur:
                await cur.execute(query)
                rows = await cur.fetchall()

        result: dict[UUID, dict[str, float]] = defaultdict(dict)
        for source_id, module, frequency, median_flux in rows:
            result[source_id][f"{module}_{frequency}"] = median_flux

        return dict(result)
