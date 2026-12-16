"""Database initialization and catalog operations across storage backends."""

import asyncio
import math
import sqlite3
from contextlib import closing
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pandas as pd
import pytest
from astropy import units as u
from astropy.coordinates import SkyCoord
from psycopg import AsyncConnection, IntegrityError
from psycopg.conninfo import make_conninfo
from pydantic import ValidationError

from lightcurvedb.cli.setup import setup_database
from lightcurvedb.config import Settings
from lightcurvedb.models import Cutout
from lightcurvedb.models.exceptions import (
    CandidateReviewConflictError,
    CatalogConflict,
    CatalogNotFound,
)
from lightcurvedb.models.mapcat import (
    AtomicMap,
    AtomicMapCoadd,
    CoaddMapToCoadd,
    DepthOneMap,
    PointingResidual,
    SkyCoverage,
    TimeDomainProcessing,
    TODDepthOne,
    TODToMap,
)
from lightcurvedb.models.pointing import (
    PointingModelStats,
    PolynomialCoefficients,
    PolynomialPointingModel,
)
from lightcurvedb.models.review import CandidateDecisionCommand
from lightcurvedb.models.source import Source, SourceProperties
from lightcurvedb.models.source_catalog import (
    AstroqueryService,
    EphemerisPoint,
    SolarSystemObject,
)
from lightcurvedb.models.unassigned_source import UnassignedSource
from lightcurvedb.storage.parquet.maps import PandasMapStorage
from lightcurvedb.storage.parquet.source import PandasSourceStorage

catalog_backends = pytest.mark.parametrize(
    ("backend", "conflict"),
    [
        ("parquet", CatalogConflict),
        ("sqlite", sqlite3.IntegrityError),
        ("postgres", IntegrityError),
        ("timescale", IntegrityError),
    ],
    indirect=["backend"],
)


@pytest.fixture(autouse=True)
def setup_test_data():
    """Each example starts with an empty database."""


async def test_parquet_source_uses_configured_file(tmp_path):
    path = tmp_path / "observing-targets.parquet"
    sources = PandasSourceStorage(path)
    await sources.setup()
    target = Source(ra=42, dec=-13, flux_mjy=12.5, monitored=True, pointing=False)
    await sources.create(target)
    reopened = PandasSourceStorage(path)
    assert await reopened.fixed_sources(source_id=target.source_id) == [target]
    frame = pd.read_parquet(path)
    assert frame.index.name == "source_id"
    row = frame.loc[str(target.source_id)]
    assert (row.flux_mjy, row.monitored, row.pointing) == (12.5, True, False)
    assert not (tmp_path / "sources.parquet").exists()


async def test_parquet_nullable_flux_and_metadata(tmp_path):
    sources = PandasSourceStorage(tmp_path / "sources.parquet")
    await sources.setup()
    measured = Source(ra=42, dec=-13, flux_mjy=float("nan"))
    missing = Source(ra=42, dec=-13)
    await sources.create_batch([measured, missing])
    assert math.isnan((await sources.get(measured.source_id)).flux_mjy)
    assert (await sources.get(missing.source_id)).flux_mjy is None

    invalid = measured.model_copy(
        update={"properties": SourceProperties(median_flux={"i1_90": float("nan")})}
    )
    with pytest.raises(ValueError):
        await sources.update(invalid)
    assert (await sources.get(measured.source_id)).properties is None


async def test_parquet_unclassified_cutouts_keep_their_source(tmp_path):
    now = datetime.now(UTC)
    catalog = Source(ra=1, dec=2)
    candidate = UnassignedSource(
        source_id=uuid4(), ra=1, dec=2, first_seen=now, last_seen=now
    )
    settings = Settings(backend_type="parquet", parquet_base_path=tmp_path)
    async with settings.backend as backend:
        await backend.sources.create(catalog)
        await backend.unassigned_sources.create(candidate)
        for source_id, code in [
            (catalog.source_id, 65536),
            (candidate.source_id, -65534),
        ]:
            cutout = Cutout(
                measurement_id=uuid4(),
                source_id=source_id,
                assignment=code,
                frequency=90,
                module="i1",
                time=now,
                data=[[1.0]],
                units="mJy",
            )
            await backend.cutouts.create(cutout)
            stored = pd.read_parquet(tmp_path / "cutouts" / f"{source_id}.parquet")
            assert stored.at[str(cutout.measurement_id), "assignment"] == code
            for unassigned in [False, True]:
                cutouts = await backend.cutouts.retrieve_cutouts_for_source(
                    source_id, unassigned=unassigned
                )
                assert cutouts == []

        with pytest.raises(CatalogConflict):
            await backend.sources.delete(catalog.source_id)
        with pytest.raises(CandidateReviewConflictError):
            await backend.unassigned_sources.delete(candidate.source_id)


async def test_parquet_solar_system_observation_identities(tmp_path):
    sources = PandasSourceStorage(tmp_path / "sources.parquet")
    await sources.setup()
    ceres = await sources.create_sso(SolarSystemObject(name="Ceres"))
    catalog_id = uuid4()
    native = Source(
        source_id=ceres.sso_id, socat_id=catalog_id, ra=34, dec=7, monitored=True
    )
    alias = Source(
        source_id=UUID(int=1), socat_id=ceres.sso_id, ra=12, dec=-6, flux_mjy=2.5
    )
    unrelated = Source(ra=1, dec=2)
    await sources.create_batch([alias, unrelated, native])
    assert await sources.get_by_socat_id(ceres.sso_id) == native
    assert await sources.get_by_socat_id(catalog_id) == native

    await sources.delete_sso(ceres.sso_id)
    for source in (native, alias):
        target = await sources.get(source.source_id)
        assert target == source.model_copy(update={"ra": None, "dec": None})
    assert await sources.get(unrelated.source_id) == unrelated


async def test_delete_sso_preserves_candidate_coordinates(backend):
    sources = backend.sources
    obj = await sources.create_sso(SolarSystemObject(name="Ceres"))
    now = datetime.now(UTC)
    candidate = UnassignedSource(
        source_id=obj.sso_id, ra=34, dec=7, first_seen=now, last_seen=now
    )
    await backend.unassigned_sources.create(candidate)
    await backend.unassigned_sources.decide(
        CandidateDecisionCommand(
            source_id=candidate.source_id,
            outcome="novel",
            novel_name="Reviewed target",
            expected_version=1,
            reviewer="test-reviewer",
        )
    )
    alias = Source(socat_id=obj.sso_id, ra=12, dec=-6)
    await sources.create(alias)

    await sources.delete_sso(obj.sso_id)

    review = await backend.unassigned_sources.get(candidate.source_id)
    assert (review.ra, review.dec) == (candidate.ra, candidate.dec)
    target = await sources.get(alias.source_id)
    assert (target.ra, target.dec) == (None, None)

    await sources.delete(alias.source_id)
    await backend.unassigned_sources.delete(candidate.source_id)
    await sources.delete(candidate.source_id)


async def test_parquet_invalid_source_leaves_stored_targets_intact(tmp_path):
    sources = PandasSourceStorage(tmp_path / "sources.parquet")
    await sources.setup()
    original = Source(ra=1, dec=2)
    await sources.create(original)
    invalid = original.model_copy(update={"dec": 95})
    with pytest.raises(ValidationError):
        await sources.update(invalid)

    invalid.source_id = uuid4()
    with pytest.raises(ValidationError):
        await sources.create_batch([Source(ra=3, dec=4), invalid])
    assert await sources.get_all() == [original]


async def test_parquet_rejects_missing_catalog_fields(tmp_path):
    sources = PandasSourceStorage(tmp_path / "sources.parquet")
    await sources.setup()
    obj = SolarSystemObject(name="Ceres")
    service = AstroqueryService(name="VizieR", config={})
    with pytest.raises(ValidationError):
        await sources.create_sso(obj.model_copy(update={"name": None}))
    with pytest.raises(ValidationError):
        await sources.create_service(service.model_copy(update={"config": None}))
    assert await sources.find_ssos() == []
    assert await sources.find_services() == []


async def test_parquet_source_bounds_include_edges_and_wrap(tmp_path):
    sources = PandasSourceStorage(tmp_path / "sources.parquet")
    await sources.setup()
    west = Source(source_id=UUID(int=3), ra=-170, dec=-5)
    east = Source(source_id=UUID(int=2), ra=170, dec=5)
    center = Source(source_id=UUID(int=1), ra=0, dec=0)
    await sources.create_batch(
        [west, east, center, Source(ra=175, dec=6), Source(ra=None, dec=None)]
    )
    wrapped = await sources.get_in_bounds(170, -170, -5, 5)
    assert wrapped == [east, west]
    bounded = await sources.get_in_bounds(-170, 0, -5, 0)
    assert bounded == [center, west]


async def test_parquet_maps_use_configured_file(tmp_path):
    path = tmp_path / "observations" / "scans.parquet"
    maps = PandasMapStorage(path)
    await maps.setup()
    start = datetime(2025, 2, 1, tzinfo=UTC)
    scan = DepthOneMap(
        map_name="polar-scan",
        tube_slot="i1",
        frequency="f090",
        ctime=start,
        start_time=start,
        stop_time=start,
    )
    await maps.create(scan)
    tile = SkyCoverage(map_id=scan.map_id, x=35, y=17)
    await maps.create(tile)
    reopened = PandasMapStorage(path)
    assert await reopened.maps_by_coverage(SkyCoord(359, 87, unit="deg").icrs) == [scan]
    assert path.is_file()
    assert not path.with_name("depth_one_maps.parquet").exists()
    tiles = pd.read_parquet(path.with_name("depth_one_sky_coverage.parquet"))
    assert tiles.to_dict("records") == [tile.model_dump(mode="json")]


async def test_parquet_rejects_invalid_processing_target_before_write(tmp_path):
    maps = PandasMapStorage(tmp_path / "maps.parquet")
    await maps.setup()
    status = TimeDomainProcessing(map_id=uuid4(), processing_status="pending")
    status.map_id = None
    with pytest.raises(ValidationError):
        await maps.create(status)
    assert await maps.find(TimeDomainProcessing) == []


@pytest.mark.parametrize("name", ["tod_depth_one.parquet", "TOD_DEPTH_ONE.parquet"])
def test_parquet_map_file_cannot_replace_a_related_table(tmp_path, name):
    with pytest.raises(ValueError, match="another catalog table"):
        PandasMapStorage(tmp_path / name)
    assert not any(tmp_path.iterdir())


@pytest.mark.parametrize("entry", ["lightcurvedb", "socat", "mapcat"])
@pytest.mark.parametrize("engine", ["sqlite", "parquet"])
async def test_setup_database_creates_observation_and_catalog_storage(
    tmp_path, monkeypatch, engine, entry
):
    database = tmp_path / "catalog.sqlite"
    monkeypatch.setenv("LIGHTCURVEDB_BACKEND_TYPE", engine)
    monkeypatch.setenv("LIGHTCURVEDB_SQLITE_PATH", str(database))
    monkeypatch.setenv("LIGHTCURVEDB_PARQUET_BASE_PATH", str(tmp_path))
    if entry == "socat":
        from socat.client.db import Client

        Client().storage.close()
    elif entry == "mapcat":
        from lightcurvedb.toolkit.maps.settings import Settings

        Settings().client.close()
    else:
        await setup_database()

    if engine == "sqlite":
        with closing(sqlite3.connect(database)) as db:
            tables = {
                name
                for (name,) in db.execute(
                    "SELECT name FROM sqlite_schema WHERE type='table'"
                )
            }
        assert "flux_measurements" in tables
    else:
        tables = {path.stem for path in tmp_path.glob("*.parquet")}
        assert (tmp_path / "fluxes").is_dir()
    assert {"sources", "moving_sources", "depth_one_maps"} <= tables


@pytest.mark.parametrize("engine", ["postgres", "timescale"])
async def test_concurrent_setup_on_empty_schema(engine, request):
    database = request.getfixturevalue(f"{engine}_database")
    settings = Settings(
        backend_type=engine,
        postgres_host=database.get_container_host_ip(),
        postgres_port=database.get_exposed_port(5432),
        postgres_db="test_lightcurvedb",
    )
    async with await AsyncConnection.connect(settings.database_url) as conn:
        await conn.execute("CREATE SCHEMA concurrent_setup")
    url = make_conninfo(
        settings.database_url, options="-csearch_path=concurrent_setup,public"
    )
    await asyncio.gather(*(setup_database(settings, conninfo=url) for _ in range(4)))
    async with await AsyncConnection.connect(url) as conn:
        tables = await conn.execute(
            "SELECT tablename FROM pg_tables WHERE schemaname = 'concurrent_setup'"
        )
        assert {"flux_measurements", "sources", "moving_sources", "depth_one_maps"} <= {
            name for (name,) in await tables.fetchall()
        }


@catalog_backends
async def test_catalog_observation_and_ephemeris(backend, conflict):
    observed = datetime.fromisoformat("2025-06-15T23:12:34.456789-04:00")
    observation = DepthOneMap(
        map_name="ceres-scan",
        tube_slot="i1",
        frequency="f090",
        ctime=observed,
        start_time=observed,
        stop_time=observed + timedelta(minutes=5),
        notes={"quality": {"flags": ["clear"], "usable": True}},
    )
    maps = backend.maps
    await maps.create(observation)
    tile = SkyCoverage(map_id=observation.map_id, x=4, y=2)
    await maps.create(tile)
    assert await maps.get(DepthOneMap, map_id=tile.map_id) == observation
    assert await maps.find(SkyCoverage, map_id=tile.map_id) == [tile]

    coefficient = PolynomialCoefficients(
        coeffs={"x^0y^0": 0.25}, labels={"x": "ra", "y": "dec"}, poly_order=0
    )
    await maps.create(
        PointingResidual(
            map_id=observation.map_id,
            residual_model=PolynomialPointingModel(
                poly_order=0,
                ra_model_coefficients=coefficient,
                dec_model_coefficients=coefficient,
            ),
            residual_stats=PointingModelStats(mean_ra_offset=15 * u.arcmin),
        ),
    )
    (fit,) = await maps.find(PointingResidual, map_id=observation.map_id)
    corrected = fit.residual_model.predict(SkyCoord(5 * u.deg, 1 * u.deg))
    assert (corrected.ra.deg, corrected.dec.deg) == pytest.approx((4.75, 0.75))
    assert fit.residual_stats.mean_ra_offset.to_value(u.arcmin) == pytest.approx(15)

    sources = backend.sources
    ceres = SolarSystemObject(name="Ceres", mpc_id=1)
    await sources.create_sso(ceres)
    with pytest.raises(conflict):
        await sources.create_sso(ceres)
    position = EphemerisPoint(
        sso_id=ceres.sso_id, time=observed, ra_deg=42.0, dec_deg=-13.0, flux_mjy=0.0
    )
    stored = await sources.save_ephemeris(position.model_dump())
    assert stored.ephem_id == position.ephem_id
    assert await sources.points(
        sso_id=ceres.sso_id, start=observed.astimezone(UTC), end=observed
    ) == [stored]

    await maps.delete(DepthOneMap, map_id=tile.map_id)
    assert await maps.find(SkyCoverage, map_id=tile.map_id) == []
    await sources.delete_sso(ceres.sso_id)
    assert await sources.points(sso_id=ceres.sso_id) == []


async def test_map_json_metadata_round_trip(backend):
    observed = datetime.fromisoformat("2025-06-15T23:12:34.456789-04:00")
    scan_id = uuid4()
    record = DepthOneMap(
        map_name="metadata-scan",
        tube_slot="i1",
        frequency="f090",
        ctime=observed,
        start_time=observed,
        stop_time=observed,
        notes={"samples": [float("nan"), observed, scan_id]},
    )
    expected = record.model_copy(
        update={"notes": {"samples": [None, observed.isoformat(), str(scan_id)]}}
    )
    maps = backend.maps
    assert await maps.create(record) == expected
    assert await maps.find(DepthOneMap, notes=record.notes) == [expected]

    record.notes = {"quality": {"bounds": [float("-inf"), 1.5, float("inf")]}}
    expected.notes = {"quality": {"bounds": [None, 1.5, None]}}
    assert await maps.update(record) == expected
    assert await maps.get(DepthOneMap, map_id=record.map_id) == expected
    await maps.delete(DepthOneMap, map_id=record.map_id)


async def test_map_time_range_and_intervals(backend):
    maps = backend.maps
    assert await maps.map_time_range() is None
    start = datetime.fromisoformat("2025-02-01T20:00:00-04:00")
    hour = timedelta(hours=1)
    records = [
        DepthOneMap(
            map_name=name,
            frequency=band,
            tube_slot=tube,
            start_time=start + offset * hour,
            stop_time=start + (offset + 1) * hour,
            ctime=start + offset * hour,
        )
        for name, band, tube, offset in (
            ("late", "f150", "i3", 2),
            ("other-tube", "f150", "i6", 1),
            ("early", "f090", "i1", 0),
            ("other-band", "f220", "i1", 1),
            ("at-bound", "f090", "i1", 3),
        )
    ]
    for record in records:
        await maps.create(record)
    assert await maps.map_time_range() == (start, start + 4 * hour)
    intervals = await maps.map_intervals(
        frequencies=["f090", "f150"],
        tube_slots=["i1", "i3"],
        start=start.astimezone(UTC),
        end=start + 3 * hour,
    )
    assert [(i.map_id, i.frequency, i.start_time, i.stop_time) for i in intervals] == [
        (r.map_id, r.frequency, r.start_time, r.stop_time)
        for r in (records[2], records[0])
    ]
    for record in records:
        await maps.delete(DepthOneMap, map_id=record.map_id)


@catalog_backends
async def test_map_discovery_and_input_observations(backend, conflict):
    catalog = backend.maps
    start = datetime(2025, 2, 1, tzinfo=UTC)
    record = DepthOneMap(
        map_name="polar-scan",
        tube_slot="i1",
        frequency="f090",
        start_time=start,
        stop_time=start,
        ctime=start,
    )
    await catalog.create(record)
    assert await catalog.observations_for_map(record.map_id) == []
    unlinked, first, second = [
        await catalog.create(
            TODDepthOne(
                obs_id=name,
                telescope="lat",
                tube_slot="i1",
                frequency="f090",
                ctime=start,
            ),
        )
        for name in ("no-pixels", "polar-a", "polar-b")
    ]
    for tod in (second, first):
        await catalog.create(
            TODToMap(tod_id=tod.tod_id, map_id=record.map_id),
        )
    assert await catalog.observations_for_map(record.map_id) == [first, second]
    observations, missing = await catalog.maps_by_observations(
        [unlinked.obs_id, first.obs_id, second.obs_id]
    )
    assert observations == {first.obs_id: [record], second.obs_id: [record]}
    assert missing == [unlinked.obs_id]
    with pytest.raises(CatalogNotFound):
        await catalog.maps_by_observations(["unknown-observation"])
    with pytest.raises(CatalogNotFound):
        await catalog.observations_for_map(uuid4())

    tile = SkyCoverage(map_id=record.map_id, x=35, y=17)
    await catalog.create(tile)
    with pytest.raises(conflict):
        await catalog.create(tile)
    with pytest.raises(conflict):
        await catalog.create(tile.model_copy(update={"map_id": uuid4()}))
    hit, miss = SkyCoord([359, 1], [87, 0], unit="deg").icrs
    assert await catalog.maps_by_coverage(hit) == [record]
    assert await catalog.maps_by_coverage([miss, hit, hit]) == [[], [record], [record]]
    await catalog.delete(DepthOneMap, map_id=record.map_id)
    for tod in (unlinked, first, second):
        await catalog.delete(TODDepthOne, tod_id=tod.tod_id)


@pytest.mark.parametrize("x,y", [(-1, 0), (36, 0), (0, -1), (0, 18)])
def test_sky_coverage_indices(x, y):
    with pytest.raises(ValidationError):
        SkyCoverage(map_id=uuid4(), x=x, y=y)


async def test_map_selection_by_tile_and_time_window(backend):
    start = datetime(2025, 4, 2, tzinfo=UTC)
    record = DepthOneMap(
        map_name="nightly-scan",
        tube_slot="i1",
        frequency="f090",
        ctime=start,
        start_time=start,
        stop_time=start + timedelta(minutes=1),
    )
    tile = SkyCoverage(map_id=record.map_id, x=0, y=0)

    maps = backend.maps
    await maps.create(record)
    await maps.create(tile)
    selection = dict(
        ids=[record.map_id], tiles=[(0, 0)], start=start, end=record.stop_time
    )
    assert await maps.select_maps(DepthOneMap, **selection) == [record]
    assert not await maps.select_maps(
        DepthOneMap, time_binning="restrictive", **selection
    )
    await maps.delete(DepthOneMap, map_id=record.map_id)


@catalog_backends
async def test_generated_map_identifier_after_explicit_import(backend, conflict):
    catalog = backend.maps
    observation = AtomicMap(
        obs_id="split-observation",
        telescope="lat",
        freq_channel="f090",
        wafer="ws0",
        ctime=datetime(2025, 2, 1, tzinfo=UTC),
        split_label="full",
    )
    for identifier in (1, 10, 3):
        record = observation.model_copy(update={"atomic_map_id": identifier})
        imported = await catalog.create(record)
        assert imported.atomic_map_id == identifier
    with pytest.raises(conflict):
        await catalog.create(imported)
    generated = await catalog.create(observation)
    assert generated.atomic_map_id > 10
    assert (
        await catalog.get(AtomicMap, atomic_map_id=generated.atomic_map_id) == generated
    )


async def test_parquet_coadd_links_in_both_directions(tmp_path):
    maps = PandasMapStorage(tmp_path / "scans.parquet")
    await maps.setup()

    start = datetime(2025, 2, 1, tzinfo=UTC)
    coadd = AtomicMapCoadd(
        coadd_name="nightly",
        prefix_path="night",
        platform="lat",
        interval="night",
        start_time=start,
        stop_time=start + timedelta(hours=1),
        freq_channel="f090",
        geom_file_path="night/geometry.fits",
        split_label="full",
    )
    first = 2**53 + 1
    middle, last = first + 1, first + 2
    for coadd_id in (first, middle, last):
        await maps.create(coadd.model_copy(update={"coadd_id": coadd_id}))

    await maps.create(CoaddMapToCoadd(parent_coadd_id=first, child_coadd_id=middle))
    await maps.create(CoaddMapToCoadd(parent_coadd_id=middle, child_coadd_id=last))
    direct = CoaddMapToCoadd(parent_coadd_id=first, child_coadd_id=last)
    await maps.create(direct)

    await maps.delete(AtomicMapCoadd, coadd_id=middle)
    assert await maps.find(CoaddMapToCoadd) == [direct]
