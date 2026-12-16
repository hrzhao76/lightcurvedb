"""
Provider for lightcurves from pandas data stores.
"""

from __future__ import annotations

import datetime
from typing import Literal, overload
from uuid import UUID

import pandas as pd

from lightcurvedb.models.lightcurves import (
    BinnedFrequencyLightcurve,
    BinnedInstrumentLightcurve,
    FrequencyLightcurve,
    InstrumentLightcurve,
    SourceLightcurveBinnedFrequency,
    SourceLightcurveBinnedInstrument,
    SourceLightcurveFrequency,
    SourceLightcurveInstrument,
)
from lightcurvedb.storage.parquet.flux import measurements_frame
from lightcurvedb.storage.prototype.flux import ProvidesFluxMeasurementStorage
from lightcurvedb.storage.prototype.lightcurves import ProvidesLightcurves


class PandasLightcurves(ProvidesLightcurves):
    """
    Provides lightcurves from indexed observation dataframes.
    """

    def __init__(self, flux_storage: ProvidesFluxMeasurementStorage):
        self.flux_storage = flux_storage

    async def setup(self) -> None:
        """
        Set up the instrument storage system (e.g. create the tables).
        """
        return None

    def _normalize_times(self, values: list) -> list[datetime.datetime]:
        times: list[datetime.datetime] = []
        for value in values:
            if isinstance(value, pd.Timestamp):
                dt = value.to_pydatetime()
            else:
                dt = value
            if isinstance(dt, datetime.datetime) and dt.tzinfo is None:
                dt = dt.replace(tzinfo=datetime.timezone.utc)
            times.append(dt)
        return times

    def _bin_freq(self, binning_strategy: Literal["1 day", "7 days", "30 days"]) -> str:
        return {
            "1 day": "1D",
            "7 days": "7D",
            "30 days": "30D",
        }[binning_strategy]

    def _rolling_binned_table(self, subset: pd.DataFrame, freq: str) -> pd.DataFrame:
        subset = subset[(subset["flags"] & ~subset["flag_overrides"]) == 0]
        if subset.empty:
            return subset

        subset = subset.copy()
        subset["time"] = pd.to_datetime(subset["time"], utc=True)
        subset = subset.sort_values("time").set_index("time")

        rolling = subset.rolling(window=freq, min_periods=1, center=True)

        def rolling_flux_err(values: pd.Series) -> float | None:
            cleaned = pd.Series(values).dropna()
            if cleaned.empty:
                return None
            return float((cleaned.pow(2).sum() ** 0.5) / len(cleaned))

        aggregated = pd.DataFrame(
            {
                "ra": rolling["ra"].mean(),
                "dec": rolling["dec"].mean(),
                "flux": rolling["flux"].mean(),
                "flux_err": rolling["flux_err"].apply(rolling_flux_err, raw=False),
            }
        ).reset_index()

        return aggregated

    async def get_instrument_lightcurve(
        self, source_id: UUID, module: str, frequency: int, limit: int = 1000000
    ) -> InstrumentLightcurve:
        """
        Get a lightcurve for a specific source, module, and frequency.
        """
        rows = await self.flux_storage.get_all_for_source(source_id)
        return self.instrument_lightcurve(
            measurements_frame(rows), source_id, module, frequency, limit
        )

    def instrument_lightcurve(
        self,
        table: pd.DataFrame,
        source_id: UUID,
        module: str,
        frequency: int,
        limit: int,
    ) -> InstrumentLightcurve:
        """Build an unbinned curve from the observations for one source."""
        filtered = table[
            (table["module"] == module) & (table["frequency"] == frequency)
        ].sort_values("time")

        if limit is not None:
            filtered = filtered.head(limit)

        return InstrumentLightcurve(
            source_id=source_id,
            module=module,
            frequency=frequency,
            measurement_id=filtered.index.values,
            time=pd.to_datetime(filtered.time, utc=True),
            ra=filtered.ra,
            dec=filtered.dec,
            flux=filtered.flux,
            flux_err=filtered.flux_err,
            extra=filtered.extra,
            flags=filtered["flags"].tolist(),
            flag_overrides=filtered["flag_overrides"].tolist(),
            assignment=filtered["assignment"].tolist(),
        )

    async def get_frequency_lightcurve(
        self, source_id: UUID, frequency: int, limit: int = 1000000
    ) -> FrequencyLightcurve:
        """
        Get a lightcurve for a specific source and frequency, for all modules.
        """
        rows = await self.flux_storage.get_all_for_source(source_id)
        return self.frequency_lightcurve(
            measurements_frame(rows), source_id, frequency, limit
        )

    def frequency_lightcurve(
        self, table: pd.DataFrame, source_id: UUID, frequency: int, limit: int
    ) -> FrequencyLightcurve:
        """Build an unbinned frequency curve across the source's modules."""
        filtered = table[table["frequency"] == frequency].sort_values("time")

        if limit is not None:
            filtered = filtered.head(limit)

        if filtered.empty:
            return FrequencyLightcurve(
                frequency=frequency,
                source_id=source_id,
            )

        return FrequencyLightcurve(
            source_id=source_id,
            frequency=frequency,
            measurement_id=filtered.index.values,
            time=pd.to_datetime(filtered.time, utc=True),
            module=filtered.module,
            ra=filtered.ra,
            dec=filtered.dec,
            flux=filtered.flux,
            flux_err=filtered.flux_err,
            extra=filtered.extra,
            flags=filtered["flags"].tolist(),
            flag_overrides=filtered["flag_overrides"].tolist(),
            assignment=filtered["assignment"].tolist(),
        )

    async def get_binned_instrument_lightcurve(
        self,
        source_id: UUID,
        module: str,
        frequency: int,
        binning_strategy: Literal["1 day", "7 days", "30 days"],
        start_time: datetime.datetime,
        end_time: datetime.datetime,
        limit: int = 1000000,
    ) -> BinnedInstrumentLightcurve:
        """
        Get a binned lightcurve for a specific source, module, and frequency.
        """
        rows = await self.flux_storage.get_all_for_source(source_id)
        return self.binned_instrument_lightcurve(
            measurements_frame(rows),
            source_id,
            module,
            frequency,
            binning_strategy,
            start_time,
            end_time,
            limit,
        )

    def binned_instrument_lightcurve(
        self,
        table: pd.DataFrame,
        source_id: UUID,
        module: str,
        frequency: int,
        binning_strategy: Literal["1 day", "7 days", "30 days"],
        start_time: datetime.datetime,
        end_time: datetime.datetime,
        limit: int,
    ) -> BinnedInstrumentLightcurve:
        """Bin observations for a single module and frequency over the requested window."""
        subset = table[
            (table["module"] == module)
            & (table["frequency"] == frequency)
            & (table["time"] >= pd.to_datetime(start_time, utc=True))
            & (table["time"] < pd.to_datetime(end_time, utc=True))
        ]

        if subset.empty:
            return BinnedInstrumentLightcurve(
                source_id=source_id,
                module=module,
                frequency=frequency,
                binning_strategy=binning_strategy,
                start_time=start_time,
                end_time=end_time,
            )

        freq = self._bin_freq(binning_strategy)
        rolled = self._rolling_binned_table(subset, freq)

        if rolled.empty:
            return BinnedInstrumentLightcurve(
                source_id=source_id,
                module=module,
                frequency=frequency,
                time=[],
                ra=[],
                dec=[],
                flux=[],
                flux_err=[],
                binning_strategy=binning_strategy,
                start_time=start_time,
                end_time=end_time,
            )

        if limit is not None:
            rolled = rolled.head(limit)

        flux_err = [
            None if pd.isna(value) else float(value) for value in rolled["flux_err"]
        ]

        return BinnedInstrumentLightcurve(
            source_id=source_id,
            module=module,
            frequency=frequency,
            time=self._normalize_times(rolled["time"].tolist()),
            ra=rolled["ra"].astype(float).tolist(),
            dec=rolled["dec"].astype(float).tolist(),
            flux=rolled["flux"].astype(float).tolist(),
            flux_err=flux_err,
            binning_strategy=binning_strategy,
            start_time=start_time,
            end_time=end_time,
        )

    async def get_binned_frequency_lightcurve(
        self,
        source_id: UUID,
        frequency: int,
        binning_strategy: Literal["1 day", "7 days", "30 days"],
        start_time: datetime.datetime,
        end_time: datetime.datetime,
        limit: int = 1000000,
    ) -> BinnedFrequencyLightcurve:
        """
        Get a binned lightcurve for a specific source and frequency, for all modules.
        """
        rows = await self.flux_storage.get_all_for_source(source_id)
        return self.binned_frequency_lightcurve(
            measurements_frame(rows),
            source_id,
            frequency,
            binning_strategy,
            start_time,
            end_time,
            limit,
        )

    def binned_frequency_lightcurve(
        self,
        table: pd.DataFrame,
        source_id: UUID,
        frequency: int,
        binning_strategy: Literal["1 day", "7 days", "30 days"],
        start_time: datetime.datetime,
        end_time: datetime.datetime,
        limit: int,
    ) -> BinnedFrequencyLightcurve:
        """Bin observations across modules for one frequency and time window."""
        subset = table[
            (table["frequency"] == frequency)
            & (table["time"] >= pd.to_datetime(start_time, utc=True))
            & (table["time"] < pd.to_datetime(end_time, utc=True))
        ]

        if subset.empty:
            return BinnedFrequencyLightcurve(
                source_id=source_id,
                frequency=frequency,
                time=[],
                ra=[],
                dec=[],
                flux=[],
                flux_err=[],
                binning_strategy=binning_strategy,
                start_time=start_time,
                end_time=end_time,
            )

        freq = self._bin_freq(binning_strategy)
        rolled = self._rolling_binned_table(subset, freq)

        if rolled.empty:
            return BinnedFrequencyLightcurve(
                source_id=source_id,
                frequency=frequency,
                time=[],
                ra=[],
                dec=[],
                flux=[],
                flux_err=[],
                binning_strategy=binning_strategy,
                start_time=start_time,
                end_time=end_time,
            )

        if limit is not None:
            rolled = rolled.head(limit)

        flux_err = [
            None if pd.isna(value) else float(value) for value in rolled["flux_err"]
        ]

        return BinnedFrequencyLightcurve(
            source_id=source_id,
            frequency=frequency,
            time=self._normalize_times(rolled["time"].tolist()),
            ra=rolled["ra"].astype(float).tolist(),
            dec=rolled["dec"].astype(float).tolist(),
            flux=rolled["flux"].astype(float).tolist(),
            flux_err=flux_err,
            binning_strategy=binning_strategy,
            start_time=start_time,
            end_time=end_time,
        )

    async def get_frequencies_for_source(self, source_id: UUID) -> list[int]:
        """
        Get all frequencies for a given source.
        """
        rows = await self.flux_storage.get_all_for_source(source_id)
        return sorted({row.frequency for row in rows})

    async def get_module_frequency_pairs_for_source(
        self, source_id: UUID
    ) -> list[tuple[str, int]]:
        """
        Get all modules for a given source.
        """
        rows = await self.flux_storage.get_all_for_source(source_id)
        return self.module_frequency_pairs(measurements_frame(rows))

    @staticmethod
    def module_frequency_pairs(table: pd.DataFrame) -> list[tuple[str, int]]:
        """List module and frequency pairs in order of increasing observation count."""
        if table.empty:
            return []

        pairs = (
            table[["module", "frequency"]]
            .value_counts(ascending=True)
            .reset_index(name="count")
        )

        return [(row.module, row.frequency) for _, row in pairs.iterrows()]

    @overload
    async def get_source_lightcurve(
        self,
        source_id: UUID,
        selection_strategy: Literal["frequency"],
        limit: int = 1000000,
    ) -> SourceLightcurveFrequency: ...

    @overload
    async def get_source_lightcurve(
        self,
        source_id: UUID,
        selection_strategy: Literal["instrument"],
        limit: int = 1000000,
    ) -> SourceLightcurveInstrument: ...

    async def get_source_lightcurve(
        self,
        source_id: UUID,
        selection_strategy: Literal["frequency", "instrument"],
        limit: int = 1000000,
    ) -> SourceLightcurveInstrument | SourceLightcurveFrequency:
        """
        Get a lightcurve for a specific source, with the given strategy and binning.
        """
        rows = await self.flux_storage.get_all_for_source(source_id)
        table = measurements_frame(rows)
        if selection_strategy == "frequency":
            return SourceLightcurveFrequency(
                source_id=source_id,
                selection_strategy="frequency",
                binning_strategy="none",
                lightcurves={
                    frequency: self.frequency_lightcurve(
                        table, source_id, frequency, limit
                    )
                    for frequency in sorted({row.frequency for row in rows})
                },
            )
        if selection_strategy == "instrument":
            return SourceLightcurveInstrument(
                source_id=source_id,
                selection_strategy="instrument",
                binning_strategy="none",
                lightcurves={
                    f"{module} {frequency}": self.instrument_lightcurve(
                        table, source_id, module, frequency, limit
                    )
                    for module, frequency in self.module_frequency_pairs(table)
                },
            )

        raise ValueError(f"Invalid strategy: {selection_strategy}")

    @overload
    async def get_binned_source_lightcurve(
        self,
        source_id: UUID,
        selection_strategy: Literal["frequency"],
        binning_strategy: Literal["1 day", "7 days", "30 days"],
        start_time: datetime.datetime,
        end_time: datetime.datetime,
        limit: int = 1000000,
    ) -> SourceLightcurveBinnedFrequency: ...

    @overload
    async def get_binned_source_lightcurve(
        self,
        source_id: UUID,
        selection_strategy: Literal["instrument"],
        binning_strategy: Literal["1 day", "7 days", "30 days"],
        start_time: datetime.datetime,
        end_time: datetime.datetime,
        limit: int = 1000000,
    ) -> SourceLightcurveBinnedInstrument: ...

    async def get_binned_source_lightcurve(
        self,
        source_id: UUID,
        selection_strategy: Literal["frequency", "instrument"],
        binning_strategy: Literal["1 day", "7 days", "30 days"],
        start_time: datetime.datetime,
        end_time: datetime.datetime,
        limit: int = 1000000,
    ) -> SourceLightcurveBinnedFrequency | SourceLightcurveBinnedInstrument:
        """
        Get a binned lightcurve for a specific source, with the given strategy and binning.
        """
        rows = await self.flux_storage.get_all_for_source(source_id)
        table = measurements_frame(rows)
        if selection_strategy == "frequency":
            return SourceLightcurveBinnedFrequency(
                source_id=source_id,
                selection_strategy="frequency",
                binning_strategy=binning_strategy,
                start_time=start_time,
                end_time=end_time,
                lightcurves={
                    frequency: self.binned_frequency_lightcurve(
                        table,
                        source_id,
                        frequency,
                        binning_strategy,
                        start_time,
                        end_time,
                        limit,
                    )
                    for frequency in sorted({row.frequency for row in rows})
                },
            )
        if selection_strategy == "instrument":
            return SourceLightcurveBinnedInstrument(
                source_id=source_id,
                selection_strategy="instrument",
                binning_strategy=binning_strategy,
                start_time=start_time,
                end_time=end_time,
                lightcurves={
                    f"{module} {frequency}": self.binned_instrument_lightcurve(
                        table,
                        source_id,
                        module,
                        frequency,
                        binning_strategy,
                        start_time,
                        end_time,
                        limit,
                    )
                    for module, frequency in self.module_frequency_pairs(table)
                },
            )

        raise ValueError(f"Invalid strategy: {selection_strategy}")
