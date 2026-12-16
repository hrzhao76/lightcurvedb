from datetime import UTC, datetime
from uuid import uuid4

import pytest

from lightcurvedb.models.flags import MeasurementFlags, PhotometryAssignment
from lightcurvedb.models.flux import FluxMeasurement
from lightcurvedb.models.lightcurves import FrequencyLightcurve, InstrumentLightcurve


@pytest.fixture(autouse=True)
def setup_test_data():
    """These model tests do not need the database fixture."""


def test_flux_tuple_preserves_column_order():
    columns = {
        "measurement_id": uuid4(),
        "frequency": 90,
        "module": "i1",
        "source_id": uuid4(),
        "time": datetime(2026, 1, 1, tzinfo=UTC),
        "ra": 1.0,
        "dec": 2.0,
        "ra_uncertainty": 0.1,
        "dec_uncertainty": 0.2,
        "flux": 3.0,
        "flux_err": 0.3,
        "extra": {"flags": ["simulation"]},
        "flags": 5,
        "flag_overrides": 4,
        "assignment": 2,
    }
    measurement = FluxMeasurement(**columns)
    assert tuple(FluxMeasurement.model_fields) == tuple(columns)
    assert measurement.model_dump_tuple() == tuple(columns.values())


@pytest.mark.parametrize("code", [-65534, 65536])
def test_assignment_preserves_unclassified_codes(code):
    assert MeasurementFlags(assignment=code).assignment == code


@pytest.mark.parametrize(
    ("flags", "overrides", "flagged"),
    [
        (0, 0xFFFFFFFF, False),
        (0x80000001, 0x80000000, True),
        (0x80000001, 1, True),
        (0xFFFFFFFF, 0xFFFFFFFF, False),
    ],
)
def test_only_matching_override_bits_suppress_flags(flags, overrides, flagged):
    masks = MeasurementFlags(flags=flags, flag_overrides=overrides)
    assert masks.flagged is flagged


@pytest.mark.parametrize(
    ("model", "module"),
    [(FrequencyLightcurve, ["i1"]), (InstrumentLightcurve, "i1")],
)
def test_lightcurve_measurement_retains_masks_and_labels(model, module):
    curve = model(
        source_id=uuid4(),
        frequency=90,
        module=module,
        measurement_id=[uuid4()],
        time=["2026-01-01T00:00:00Z"],
        ra=[1.0],
        dec=[2.0],
        flux=[3.0],
        flux_err=[0.1],
        flags=[0x80000001],
        flag_overrides=[1],
        assignment=[2],
        extra=[{"flags": ["simulation"]}],
    )
    (measurement,) = curve
    assert measurement.extra.flags == ["simulation"]
    assert (measurement.flags, measurement.flag_overrides) == (0x80000001, 1)
    assert measurement.flagged
    assert measurement.assignment == PhotometryAssignment.ASSIGNED


@pytest.mark.parametrize(
    ("model", "module"), [(FrequencyLightcurve, []), (InstrumentLightcurve, "i1")]
)
def test_empty_lightcurve_accepts_default_masks(model, module):
    curve = model(source_id=uuid4(), frequency=90, module=module)
    assert curve.flags == curve.flag_overrides == []
