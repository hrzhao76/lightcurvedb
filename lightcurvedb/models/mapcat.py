"""Map products, observing metadata, and the relations between them."""

from datetime import datetime
from typing import Any, Self
from uuid import UUID

import numpy as np
from pydantic import BaseModel, Field, model_validator
from uuid_extensions import uuid7

from lightcurvedb.models.pointing import PointingModel, PointingModelStats


class MapRecord(BaseModel, extra="forbid"):
    """A row in the map catalog."""


class DepthOneMap(MapRecord):
    """A depth-one map.

    Attributes
    ----------
    map_id : UUID
        Unique map identifier, internal to SO.
    map_name : str
        Name of the depth-one map.
    map_path, ivar_path : str or None
        Non-localized paths to the intensity and inverse-variance maps.
    rho_path, kappa_path : str or None
        Non-localized paths to the matched-filter rho and kappa maps.
    flux_path, snr_path : str or None
        Non-localized paths to the flux and signal-to-noise maps.
    start_time_path, end_time_path : str or None
        Paths to maps of the earliest and latest observation time of each pixel.
    mean_time_path : str or None
        Path to the mean observation time map. Use this field when only
        one time map is available.
    tube_slot : str
        Optics tube used for the map.
    frequency : str
        Frequency channel of the map.
    ctime, start_time, stop_time : datetime
        Mean, start, and stop times of the map observation, recorded as
        datetimes from the map's Unix timestamps.
    notes : dict or None
        Additional information about the depth-one map, stored as JSON.

    Processing status, pointing residuals, pipeline information, and sky
    coverage patches refer to this map by ``map_id``. TODToMap links its input
    observations and DepthOneToCoadd links the coadds that contain it.
    """

    map_id: UUID = Field(default_factory=uuid7)
    map_name: str
    map_path: str | None = None
    ivar_path: str | None = None
    rho_path: str | None = None
    kappa_path: str | None = None
    flux_path: str | None = None
    snr_path: str | None = None
    start_time_path: str | None = None
    mean_time_path: str | None = None
    end_time_path: str | None = None
    tube_slot: str
    frequency: str
    ctime: datetime
    start_time: datetime
    stop_time: datetime
    notes: dict[str, Any] | None = None

    @property
    def coverage_path(self) -> str:
        """Return a map path for coverage checking.

        The intensity map is preferred. If it is unavailable, use the rho
        map, then the flux map.

        Raises
        ------
        ValueError
            If no coverage-compatible map path is available.
        """
        for path in (self.map_path, self.rho_path, self.flux_path):
            if path is not None:
                return path
        raise ValueError(f"No coverage map available for {self.map_name}")


class DepthOneCoadd(MapRecord):
    """A coadd of multiple depth-one maps.

    DepthOneToCoadd records the many-to-many relationship with input maps.
    TimeDomainProcessing tracks processing of this coadd by ``coadd_id``.
    """

    coadd_id: UUID = Field(default_factory=uuid7)
    coadd_name: str
    coadd_type: str
    map_path: str
    ivar_path: str | None = None
    rho_path: str | None = None
    kappa_path: str | None = None
    start_time_path: str | None = None
    mean_time_path: str | None = None
    end_time_path: str | None = None
    frequency: str
    ctime: datetime
    start_time: datetime
    stop_time: datetime


class TODDepthOne(MapRecord):
    """Time-ordered data (TOD) used in making depth-one maps.

    Attributes
    ----------
    tod_id : int or None
        Unique TOD identifier, internal to SO. Assigned on insertion.
    obs_id : str
        SO observation ID of the TOD.
    pwv : float or None
        Precipitable water vapor at the time of observation.
    ctime : datetime
        Mean Unix time of the observation, represented as a datetime.
    start_time, stop_time : datetime or None
        Start and end times of the observation.
    nsamples : int or None
        Number of samples in the observation.
    telescope : str
        Telescope making the observation.
    telescope_flavor : str or None
        LF, MF, or UHF telescope designation for a SAT.
    tube_slot : str
        Optics tube for a LAT observation.
    tube_flavor : str or None
        LF, MF, or UHF designation of the LAT tube.
    frequency : str
        Observing frequency channel.
    scan_type, subtype : str or None
        Type and subtype of scan.
    wafer_count : int or None
        Number of working wafers for the scan.
    duration : float or None
        Duration of the scan in seconds.
    az_center, az_throw : float or None
        Azimuth center and throw of the scan.
    el_center, el_throw : float or None
        Elevation center and throw of the scan.
    roll_center, roll_throw : float or None
        Roll center and throw of the scan.
    wafer_slots_list, stream_ids_list : str or None
        Live wafer slots and stream IDs for the scan.

    TODToMap links a TOD to each depth-one map that uses it.
    """

    tod_id: int | None = None
    obs_id: str
    pwv: float | None = None
    ctime: datetime
    start_time: datetime | None = None
    stop_time: datetime | None = None
    nsamples: int | None = None
    telescope: str
    telescope_flavor: str | None = None
    tube_slot: str
    tube_flavor: str | None = None
    frequency: str
    scan_type: str | None = None
    subtype: str | None = None
    wafer_count: int | None = None
    duration: float | None = None
    az_center: float | None = None
    az_throw: float | None = None
    el_center: float | None = None
    el_throw: float | None = None
    roll_center: float | None = None
    roll_throw: float | None = None
    wafer_slots_list: str | None = None
    stream_ids_list: str | None = None


class AtomicMap(MapRecord):
    """An atomic map with observing conditions and detector statistics.

    AtomicMapToCoadd links this map to the atomic coadds that use it.
    """

    atomic_map_id: int | None = None
    obs_id: str
    telescope: str
    freq_channel: str
    wafer: str
    ctime: datetime
    split_label: str
    map_path: str | None = None
    ivar_path: str | None = None
    valid: bool | None = None
    split_detail: str | None = None
    prefix_path: str | None = None
    elevation: float | None = None
    azimuth: float | None = None
    pwv: float | None = None
    dpwv: float | None = None
    total_weight_qu: float | None = None
    mean_weight_qu: float | None = None
    median_weight_qu: float | None = None
    leakage_avg: float | None = None
    noise_avg: float | None = None
    ampl_2f_avg: float | None = None
    gain_avg: float | None = None
    tau_avg: float | None = None
    f_hwp: float | None = None
    roll_angle: float | None = None
    scan_speed: float | None = None
    scan_acc: float | None = None
    sun_distance: float | None = None
    ambient_temperature: float | None = None
    uv: float | None = None
    ra_center: float | None = None
    dec_center: float | None = None
    number_dets: int | None = None
    moon_distance: float | None = None
    wind_speed: float | None = None
    wind_direction: float | None = None
    rqu_avg: float | None = None


class AtomicMapCoadd(MapRecord):
    """A coadd of atomic maps or other atomic coadds.

    AtomicMapToCoadd identifies the input atomic maps. CoaddMapToCoadd
    identifies the input child coadds and the parent coadds that use this one.
    """

    coadd_id: int | None = None
    coadd_name: str
    prefix_path: str
    platform: str
    interval: str
    start_time: datetime
    stop_time: datetime
    freq_channel: str
    geom_file_path: str
    split_label: str


class PlanetObservation(MapRecord):
    """Identity shared by a planet map and its fit results.

    Attributes
    ----------
    obs_id : str
        Observation ID.
    telescope : str
        Telescope making the observation.
    freq_channel : str
        Frequency band of the map.
    wafer : str
        Wafer slot.
    source : str
        Observed source, for example Jupiter.
    """

    obs_id: str
    telescope: str
    freq_channel: str
    wafer: str
    source: str


class PlanetMap(PlanetObservation):
    """A planet map, its observing conditions, and its detector selection.

    Attributes
    ----------
    ctime : datetime
        Unix time of the map, represented as a datetime.
    hit_path, map_path, weight_path, weighted_map_path : str or None
        Paths to the hit map, planet map, weight, and weighted map.
    elevation, azimuth : float or None
        Elevation and azimuth of the telescope.
    pwv, pwv_std, pwv_p2p : float or None
        Mean, standard deviation, and peak-to-peak precipitable water vapor.
    pwv_apex, pwv_apex_std, pwv_apex_p2p : float or None
        Corresponding precipitable water vapor measurements from APEX.
    f_hwp : float or None
        Half-wave plate rotation frequency.
    roll_angle : float or None
        Roll angle.
    scan_speed, scan_acc : float or None
        Scan speed in deg/s and scan acceleration in deg/s².
    sun_distance, moon_distance : float or None
        Distance to the Sun and Moon.
    wind_speed, wind_direction : float or None
        Wind speed and direction.
    ambient_temperature, uv : float or None
        Ambient temperature and UV index.
    detnum_before_fitselection, total_detnum : int or None
        Number of detectors before fit selection and total number of detectors.
    recenter : bool or None
        Recenter flag.
    yc, xc : float or None
        Center of the map in the y and x directions.
    Tmap_variance, Qmap_variance, Umap_variance : float or None
        Variances of the T, Q, and U maps with signals in pW.
    proc : dict, list, or None
        Preprocessing step names.
    detnum : list[int] or None
        Number of detectors at each preprocessing step.
    detid : list[str] or None
        Detector IDs.

    PlanetMapFit uses the same observation, telescope, frequency channel,
    wafer, and source to identify the fit for this map.
    """

    ctime: datetime
    hit_path: str | None = None
    map_path: str | None = None
    weight_path: str | None = None
    weighted_map_path: str | None = None
    elevation: float | None = None
    duration: float | None = None
    azimuth: float | None = None
    pwv: float | None = None
    pwv_std: float | None = None
    pwv_p2p: float | None = None
    pwv_apex: float | None = None
    pwv_apex_std: float | None = None
    pwv_apex_p2p: float | None = None
    f_hwp: float | None = None
    roll_angle: float | None = None
    scan_speed: float | None = None
    scan_acc: float | None = None
    sun_distance: float | None = None
    moon_distance: float | None = None
    wind_speed: float | None = None
    wind_direction: float | None = None
    ambient_temperature: float | None = None
    uv: float | None = None
    detnum_before_fitselection: int | None = None
    total_detnum: int | None = None
    recenter: bool | None = None
    yc: float | None = None
    xc: float | None = None
    Tmap_variance: float | None = None
    Qmap_variance: float | None = None
    Umap_variance: float | None = None
    proc: dict[str, Any] | list[Any] | None = None
    detnum: list[int] | None = None
    detid: list[str] | None = None


class PlanetMapFit(PlanetObservation):
    """Main-beam and leakage-beam fit results for a planet map.

    ``peak`` through ``redchit`` describe the main-beam fit to the T map.
    ``mq`` through ``redchiq`` describe the leakage-beam fit to Q, and
    ``mu`` through ``redchiu`` the leakage-beam fit to U. The five fields
    inherited from PlanetObservation identify the corresponding PlanetMap.
    """

    peak: float | None = None
    amplitude: float | None = None
    xo: float | None = None
    yo: float | None = None
    sigmax: float | None = None
    sigmay: float | None = None
    theta: float | None = None
    redchit: float | None = None
    mq: float | None = None
    d0q: float | None = None
    d1q: float | None = None
    sigmaq: float | None = None
    redchiq: float | None = None
    mu: float | None = None
    d0u: float | None = None
    d1u: float | None = None
    sigmau: float | None = None
    redchiu: float | None = None


class PlanetTodFit(PlanetObservation):
    """Beam fit to a single detector's time-ordered planet observation.

    Attributes
    ----------
    detid : str
        Detector ID.
    ctime : datetime
        Unix start time of the map, represented as a datetime.
    amplitude : float or None
        Amplitude of the planet signal normalized by solid angle, in degrees.
    xo, yo : float or None
        Offsets of the planet signal along x and y, in degrees.
    sigmax, sigmay : float or None
        Gaussian widths of the planet signal along x and y, in degrees.
    theta : float or None
        Angle of the elliptical Gaussian, in degrees.
    defla, deflp : float or None
        Deflection amplitude and phase, in radians.
    amplitude_err, xo_err, yo_err, sigmax_err, sigmay_err : float or None
        Errors on amplitude, position offsets, and widths, respectively.
    theta_err, defla_err, deflp_err : float or None
        Errors on the Gaussian angle, deflection amplitude, and deflection phase.
    chisq, dof : float, int, or None
        Chi-square and degrees of freedom of the fit.
    xi, eta, gamma : float or None
        Detector xi and eta positions and gamma angle in focal-plane coordinates,
        in radians.
    """

    detid: str
    ctime: datetime
    amplitude: float | None = None
    xo: float | None = None
    yo: float | None = None
    sigmax: float | None = None
    sigmay: float | None = None
    theta: float | None = None
    defla: float | None = None
    deflp: float | None = None
    amplitude_err: float | None = None
    xo_err: float | None = None
    yo_err: float | None = None
    sigmax_err: float | None = None
    sigmay_err: float | None = None
    theta_err: float | None = None
    defla_err: float | None = None
    deflp_err: float | None = None
    chisq: float | None = None
    dof: int | None = None
    xi: float | None = None
    eta: float | None = None
    gamma: float | None = None


class TimeDomainProcessing(MapRecord):
    """Processing state of one depth-one map or coadd.

    Attributes
    ----------
    processing_status_id : UUID
        Internal ID of the processing status, independent of the tracked map or coadd.
    map_id, coadd_id : UUID or None
        Identifier of the tracked depth-one map or coadd. Exactly one is set.
    processing_start : datetime or None
        Time processing started. None until processing starts.
    processing_end : datetime or None
        Time processing ended. None until processing ends.
    processing_status : str
        Status of processing.
    """

    processing_status_id: UUID = Field(default_factory=uuid7)
    map_id: UUID | None = None
    coadd_id: UUID | None = None
    processing_start: datetime | None = None
    processing_end: datetime | None = None
    processing_status: str

    @model_validator(mode="after")
    def validate_target(self) -> Self:
        if (self.map_id is None) == (self.coadd_id is None):
            raise ValueError("Set exactly one of map_id and coadd_id")
        return self


class PointingResidual(MapRecord):
    """Pointing error for a depth-one map.

    Comparing measured point-source positions to their known positions gives
    the pointing residuals.

    Attributes
    ----------
    map_id : UUID
        Internal ID of the depth-one map.
    residual_model : ConstantPointingModel or PolynomialPointingModel
        The fitted correction from measured to known sky positions.
    residual_stats : PointingModelStats or None
        Statistics such as the mean and standard deviation of RA and Dec offsets.
    """

    pointing_residual_id: int | None = None
    map_id: UUID
    residual_model: PointingModel
    residual_stats: PointingModelStats | None = None


class PipelineInformation(MapRecord):
    """Processing information for a depth-one map.

    Attributes
    ----------
    pipeline_information_id : int or None
        Internal ID of the pipeline information record.
    map_id : UUID
        ID of the depth-one map being tracked.
    sotodlib_version : str
        Version of sotodlib used to make the map.
    map_maker : str
        Mapmaker used to make the map.
    preprocess_info : dict
        Additional preprocessing information stored as JSON.
    """

    pipeline_information_id: int | None = None
    map_id: UUID
    sotodlib_version: str
    map_maker: str
    preprocess_info: dict[str, Any]


def ra_to_index(ra: float) -> int:
    """
    Convert an ra in degrees to a sky coverage tile index

    Parameters
    ----------
    ra : float
        The ra in degrees to convert

    Returns
    -------
    idx : int
        The sky coverage tile index corresponding to the input ra

    Raises
    ------
    ValueError
        If RA is not finite.
    """
    if not np.isfinite(ra):
        raise ValueError("RA must be finite")
    return int(tile_floor((ra % 360) / 10)) % 36


def dec_to_index(dec: float) -> int:
    """
    Convert a dec in degrees to a sky coverage tile index

    Parameters
    ----------
    dec : float
        The dec in degrees to convert

    Returns
    -------
    idx : int
        The sky coverage tile index corresponding to the input dec

    Raises
    ------
    ValueError
        If Dec is nonfinite or outside [-90, 90].
    """
    if not np.isfinite(dec) or not -90 <= dec <= 90:
        raise ValueError("Dec must be between -90 and 90 degrees")
    return min(int(tile_floor((dec + 90) / 10)), 17)


def tile_floor(values):
    """Stabilize exact tile boundaries against FITS WCS floating-point noise."""
    nearest = np.rint(values)
    return np.floor(np.where(np.abs(values - nearest) < 1e-10, nearest, values))


class SkyCoverage(MapRecord):
    """A 10 × 10 degree CAR patch with nonzero overlap with a depth-one map.

    Attributes
    ----------
    map_id : UUID
        ID of the depth-one map. Together with x and y this identifies the patch
        for this map.
    x : int
        RA tile index, 0 through 35. Tile 0 runs from 0 to 10 degrees RA.
    y : int
        Dec tile index, 0 through 17. Tile 0 runs from −90 to −80 degrees Dec.
    """

    map_id: UUID
    x: int = Field(ge=0, lt=36)
    y: int = Field(ge=0, lt=18)


class DepthOneToCoadd(MapRecord):
    """Link for the many-to-many relationship between depth-one maps and coadds."""

    map_id: UUID
    coadd_id: UUID


class TODToMap(MapRecord):
    """Link for the many-to-many relationship between TODs and depth-one maps."""

    tod_id: int
    map_id: UUID


class AtomicMapToCoadd(MapRecord):
    """Link for the many-to-many relationship between atomic maps and coadds."""

    atomic_map_id: int
    coadd_id: int


class CoaddMapToCoadd(MapRecord):
    """Link for the many-to-many relationship between coadds and their child coadds."""

    parent_coadd_id: int
    child_coadd_id: int


PLANET_KEY = ("obs_id", "telescope", "freq_channel", "wafer", "source")

MAP_TABLES: dict[type[MapRecord], tuple[str, tuple[str, ...]]] = {
    DepthOneMap: ("depth_one_maps", ("map_id",)),
    DepthOneCoadd: ("depth_one_coadds", ("coadd_id",)),
    TODDepthOne: ("tod_depth_one", ("tod_id",)),
    AtomicMap: ("atomic_maps", ("atomic_map_id",)),
    AtomicMapCoadd: ("atomic_map_coadds", ("coadd_id",)),
    PlanetMap: ("planet_map", PLANET_KEY),
    PlanetMapFit: ("planet_map_fits", PLANET_KEY),
    PlanetTodFit: ("planet_todfit", (*PLANET_KEY, "detid")),
    TimeDomainProcessing: ("time_domain_processing", ("processing_status_id",)),
    PointingResidual: ("depth_one_pointing_residuals", ("pointing_residual_id",)),
    PipelineInformation: ("pipeline_information", ("pipeline_information_id",)),
    SkyCoverage: ("depth_one_sky_coverage", ("map_id", "x", "y")),
    DepthOneToCoadd: ("link_depth_one_map_to_coadd", ("map_id", "coadd_id")),
    TODToMap: ("link_tod_to_depth_one_map", ("tod_id", "map_id")),
    AtomicMapToCoadd: ("link_atomic_map_to_coadd", ("atomic_map_id", "coadd_id")),
    CoaddMapToCoadd: ("link_coadd_map_to_coadd", ("parent_coadd_id", "child_coadd_id")),
}
