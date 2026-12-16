"""
PostgreSQL schema for Flux Measurement Table
"""

from lightcurvedb.models.flags import (
    CATALOG_ASSIGNMENTS,
    REVIEW_ASSIGNMENTS,
    PhotometryAssignment,
)

SOURCES_TABLE = """
CREATE TABLE IF NOT EXISTS sources (
    source_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    socat_id UUID UNIQUE,
    name TEXT,
    ra DOUBLE PRECISION CHECK (ra IS NULL OR (ra >= -180 AND ra <= 180)),
    dec DOUBLE PRECISION CHECK (dec IS NULL OR (dec >= -90 AND dec <= 90)),
    flux_mjy DOUBLE PRECISION,
    monitored BOOLEAN NOT NULL DEFAULT FALSE,
    pointing BOOLEAN NOT NULL DEFAULT FALSE,
    variable BOOLEAN NOT NULL DEFAULT FALSE,
    extra JSONB,
    properties JSONB,
    is_unassigned BOOLEAN NOT NULL DEFAULT FALSE,
    first_seen TIMESTAMPTZ,
    last_seen TIMESTAMPTZ,
    status TEXT CHECK (status IN ('unmatched', 'merged', 'external_match', 'novel', 'noise')),
    version INTEGER CHECK (version > 0),
    reviewed_by TEXT,
    reviewed_at TIMESTAMPTZ,
    review_metadata JSONB,
    candidate_extra JSONB,
    CHECK (status IS NULL OR (ra IS NOT NULL AND dec IS NOT NULL))
);

CREATE INDEX IF NOT EXISTS idx_sources_name ON sources (name);
CREATE INDEX IF NOT EXISTS idx_sources_socat_id ON sources (socat_id);
CREATE INDEX IF NOT EXISTS idx_sources_position ON sources (ra, dec) WHERE ra IS NOT NULL AND dec IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_sources_review_status ON sources (status, last_seen DESC) WHERE status IS NOT NULL;
"""

INSTRUMENTS_TABLE = """
CREATE TABLE IF NOT EXISTS instruments (
    frequency INTEGER NOT NULL,
    module TEXT NOT NULL,
    telescope TEXT NOT NULL,
    instrument TEXT NOT NULL,
    details JSONB,
    PRIMARY KEY (frequency, module)
);
"""


OBSERVATION_ASSIGNMENT = (
    f"assignment BIGINT NOT NULL DEFAULT {PhotometryAssignment.FORCED}"
)

CATALOG_OBSERVATIONS = f"assignment IN {tuple(map(int, CATALOG_ASSIGNMENTS))}"
REVIEW_OBSERVATIONS = f"assignment IN {tuple(map(int, REVIEW_ASSIGNMENTS))}"

FLUX_MEASUREMENTS_TABLE = f"""
CREATE TABLE IF NOT EXISTS flux_measurements (
    measurement_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),

    frequency INTEGER NOT NULL,
    module TEXT NOT NULL,

    source_id UUID NOT NULL REFERENCES sources(source_id),
    {OBSERVATION_ASSIGNMENT},

    time TIMESTAMPTZ NOT NULL,

    ra REAL NOT NULL CHECK (ra >= -180 AND ra <= 180),
    dec REAL NOT NULL CHECK (dec >= -90 AND dec <= 90),
    ra_uncertainty REAL,
    dec_uncertainty REAL,
    
    flux REAL NOT NULL,
    flux_err REAL,
    flags BIGINT NOT NULL DEFAULT 0,
    flag_overrides BIGINT NOT NULL DEFAULT 0,
    extra JSONB,

    FOREIGN KEY (frequency, module) REFERENCES instruments(frequency, module)
)
"""

FLUX_INDEXES = """
CREATE INDEX IF NOT EXISTS idx_flux_source_id
    ON flux_measurements (source_id);

CREATE INDEX IF NOT EXISTS idx_flux_time
    ON flux_measurements (time DESC);
"""

CUTOUT_SCHEMA = f"""
CREATE TABLE IF NOT EXISTS cutouts (
    measurement_id UUID PRIMARY KEY REFERENCES flux_measurements(measurement_id),

    source_id UUID REFERENCES sources(source_id),
    {OBSERVATION_ASSIGNMENT},

    frequency INTEGER NOT NULL,
    module TEXT NOT NULL,

    data real[][] NOT NULL,
    time TIMESTAMPTZ NOT NULL,
    units TEXT NOT NULL,
    flags BIGINT NOT NULL DEFAULT 0,
    flag_overrides BIGINT NOT NULL DEFAULT 0,

    FOREIGN KEY (frequency, module) REFERENCES instruments(frequency, module)
)
"""

CUTOUT_INDEXES = """
CREATE INDEX IF NOT EXISTS idx_cutouts_measurement_id
    ON cutouts (measurement_id);

CREATE INDEX IF NOT EXISTS idx_cutouts_source ON cutouts (source_id);
"""
