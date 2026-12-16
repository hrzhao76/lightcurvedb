import numpy as np
from astropy import units as u
from astropy.coordinates import ICRS
from astropy.time import Time
from astropy.units import Quantity
from scipy.interpolate import make_interp_spline

from ..database import RegisteredFixedSource, RegisteredMovingSource, SolarSystemObject


class SourceGenerator:
    """
    Class which provides a consistent interface to both fixed sources and SSOs.
    It also provides a consistent initialization interface for both types of sources.
    This means an end user can do source_gen = SourceGenerator(source, ephems) and then source_gen.at_time(t) to get the position and flux of the source at time t regardless of whether the source is fixed or an SSO.

    Attributes
    ----------
    source : RegisteredFixedSource | SolarSystemObject
        The source for which this is a generator.
    t_min : Time
        Minimum time for which this generator can be used. For fixed sources
        this is 1970-01-01. For solar system objects it is the earliest
        supplied ephemeris point.
    t_max : Time
        Maximum time for which this generator can be used. For fixed sources
        this is 2100-01-01. For solar system objects it is the latest
        supplied ephemeris point.
    do_flux : bool
        Whether to return a flux density. This requires a flux for a fixed
        source or a flux at every supplied ephemeris point for a moving source.
        Otherwise `at_time` returns None for the flux.
    ra_unit : Unit
        Unit of right ascension for this source. Set based on the units of the source provided.
    dec_unit : Unit
        Unit of declination for this source. Set based on the units of the source provided.
    flux_unit : Unit | None
        Unit of flux for this source. Set based on the units of the source provided if do_flux is True, otherwise set to None.
    interp : function
        Interpolation function for this source.
    """

    def __init__(
        self,
        source: RegisteredFixedSource | SolarSystemObject,
        ephems: list[RegisteredMovingSource] | None = None,
    ):
        """
        Initialize a SourceGenerator for a given source and ephemeris points.
        Importantly functionality changes based on whether the sources is a fixed source or SSO.

        Parameters
        ----------
        source : RegisteredFixedSource | SolarSystemObject
            The source for which to initialize the generator.
        ephems : list[RegisteredMovingSource] | None
            The ephemeris points for the source. Required if source is a SolarSystemObject, ignored if source is a RegisteredFixedSource.

        Raises
        ------
        ValueError
            If source is a SolarSystemObject and ephems is not provided.
        """

        self.source = source
        if ephems is None:
            if isinstance(source, SolarSystemObject):
                raise ValueError(
                    "Error: ephems must be provided for SolarSystemObject sources"
                )
            self.t_min = Time("1970-01-01T00:00:00.00")
            self.t_max = Time("2100-01-01T00:00:00.00")
            self._init_interp_fixed()
        else:
            if not ephems:
                raise ValueError("At least one ephemeris point is required")
            ephems = sorted(ephems, key=lambda point: point.time)
            self.t_min = ephems[0].time
            self.t_max = ephems[-1].time
            self._init_interp_sso(ephems=ephems)

    def _init_interp_fixed(self):
        """
        Initialize interpolation function for fixed source.
        """
        self.ra_unit = self.source.position.ra.unit
        self.dec_unit = self.source.position.dec.unit
        self.do_flux = self.source.flux is not None
        self.flux_unit = self.source.flux.unit if self.do_flux else None
        self.interp = lambda _: (
            (
                self.source.position.ra.value,
                self.source.position.dec.value,
                self.source.flux.value,
            )
            if self.do_flux
            else (
                self.source.position.ra.value,
                self.source.position.dec.value,
            )
        )

    def _init_interp_sso(self, *, ephems: list[RegisteredMovingSource]):
        """
        Initialize interpolation function for solar system object source.

        Parameters
        ----------
        ephems : list[RegisteredMovingSource]
            List of ephemeris points for the solar system object. Must be provided to initialize interpolation for solar system objects.
        """

        self.ra_unit = u.deg
        self.dec_unit = u.deg
        self.do_flux = all(point.flux is not None for point in ephems)
        self.flux_unit = ephems[0].flux.unit if self.do_flux else None
        ra = np.unwrap([point.position.ra.deg for point in ephems], period=360)
        values = [ra, [point.position.dec.deg for point in ephems]]
        if self.do_flux:
            values.append([point.flux.to_value(self.flux_unit) for point in ephems])
        times = [point.time.unix for point in ephems]
        self.interp = make_interp_spline(
            times, np.column_stack(values), k=min(1, len(times) - 1)
        )

    def at_time(self, t: Time) -> tuple[ICRS, Quantity | None]:
        """
        Get the ra/dec/flux of the source at the requested time.

        Parameters
        ----------
        t : Time
            Time to get ra/dec/flux at

        Returns
        -------
        (position, flux) : tuple[ICRS, Quantity]
            Interpolated ra/dec/flux in the same units as self.source

        Raises
        ------
        ValueError
            If t is outside t bounds.
        """
        if t < self.t_min or self.t_max < t:
            raise ValueError(
                f"Error, requested t={t} outside initialized bounds {self.t_min}-{self.t_max}"
            )

        if self.do_flux:
            ra, dec, flux = self.interp(t.unix)
            flux = flux * self.flux_unit
        else:
            ra, dec = self.interp(t.unix)
            flux = None
        position = ICRS(ra=ra * self.ra_unit, dec=dec * self.dec_unit)

        return (position, flux)
