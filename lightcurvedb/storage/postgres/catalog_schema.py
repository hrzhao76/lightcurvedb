"""PostgreSQL and TimescaleDB definitions for catalog tables and their indexes."""

from lightcurvedb.storage.postgres.schema import SOURCES_TABLE

SOURCE_CATALOG = (
    SOURCES_TABLE
    + """
CREATE TABLE IF NOT EXISTS solarsystem_objects (
    sso_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name TEXT NOT NULL,
    mpc_id BIGINT,
    monitored BOOLEAN NOT NULL DEFAULT FALSE,
    pointing BOOLEAN NOT NULL DEFAULT FALSE,
    UNIQUE (name),
    UNIQUE (mpc_id)
);

CREATE TABLE IF NOT EXISTS moving_sources (
    ephem_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    sso_id UUID NOT NULL,
    time TIMESTAMPTZ NOT NULL,
    ra_deg DOUBLE PRECISION NOT NULL,
    dec_deg DOUBLE PRECISION NOT NULL,
    flux_mjy DOUBLE PRECISION,
    FOREIGN KEY (sso_id) REFERENCES solarsystem_objects(sso_id) ON DELETE CASCADE,
    CHECK (ra_deg >= 0 AND ra_deg < 360),
    CHECK (dec_deg BETWEEN -90 AND 90)
);
CREATE INDEX IF NOT EXISTS idx_moving_sources_sso_id_time
    ON moving_sources (sso_id, time);
CREATE INDEX IF NOT EXISTS idx_moving_sources_time
    ON moving_sources (time);

CREATE TABLE IF NOT EXISTS astroquery_services (
    service_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name TEXT NOT NULL,
    config JSONB NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_astroquery_services_name
    ON astroquery_services (name);
"""
)

MAP_CATALOG = """
CREATE TABLE IF NOT EXISTS depth_one_maps (
    map_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    map_name TEXT NOT NULL,
    map_path TEXT,
    ivar_path TEXT,
    rho_path TEXT,
    kappa_path TEXT,
    flux_path TEXT,
    snr_path TEXT,
    start_time_path TEXT,
    mean_time_path TEXT,
    end_time_path TEXT,
    tube_slot TEXT NOT NULL,
    frequency TEXT NOT NULL,
    ctime TIMESTAMPTZ NOT NULL,
    start_time TIMESTAMPTZ NOT NULL,
    stop_time TIMESTAMPTZ NOT NULL,
    notes JSONB,
    UNIQUE (map_name),
    UNIQUE (map_path)
);
CREATE INDEX IF NOT EXISTS idx_depth_one_maps_tube_slot
    ON depth_one_maps (tube_slot);
CREATE INDEX IF NOT EXISTS idx_depth_one_maps_frequency
    ON depth_one_maps (frequency);
CREATE INDEX IF NOT EXISTS idx_depth_one_maps_ctime
    ON depth_one_maps (ctime);
CREATE INDEX IF NOT EXISTS idx_depth_one_maps_start_time
    ON depth_one_maps (start_time);
CREATE INDEX IF NOT EXISTS idx_depth_one_maps_stop_time
    ON depth_one_maps (stop_time);

CREATE TABLE IF NOT EXISTS depth_one_coadds (
    coadd_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    coadd_name TEXT NOT NULL,
    coadd_type TEXT NOT NULL,
    map_path TEXT NOT NULL,
    ivar_path TEXT,
    rho_path TEXT,
    kappa_path TEXT,
    start_time_path TEXT,
    mean_time_path TEXT,
    end_time_path TEXT,
    frequency TEXT NOT NULL,
    ctime TIMESTAMPTZ NOT NULL,
    start_time TIMESTAMPTZ NOT NULL,
    stop_time TIMESTAMPTZ NOT NULL
);

CREATE TABLE IF NOT EXISTS tod_depth_one (
    tod_id BIGSERIAL PRIMARY KEY,
    obs_id TEXT NOT NULL,
    pwv DOUBLE PRECISION,
    ctime TIMESTAMPTZ NOT NULL,
    start_time TIMESTAMPTZ,
    stop_time TIMESTAMPTZ,
    nsamples BIGINT,
    telescope TEXT NOT NULL,
    telescope_flavor TEXT,
    tube_slot TEXT NOT NULL,
    tube_flavor TEXT,
    frequency TEXT NOT NULL,
    scan_type TEXT,
    subtype TEXT,
    wafer_count BIGINT,
    duration DOUBLE PRECISION,
    az_center DOUBLE PRECISION,
    az_throw DOUBLE PRECISION,
    el_center DOUBLE PRECISION,
    el_throw DOUBLE PRECISION,
    roll_center DOUBLE PRECISION,
    roll_throw DOUBLE PRECISION,
    wafer_slots_list TEXT,
    stream_ids_list TEXT
);
CREATE INDEX IF NOT EXISTS idx_tod_depth_one_pwv
    ON tod_depth_one (pwv);
CREATE INDEX IF NOT EXISTS idx_tod_depth_one_ctime
    ON tod_depth_one (ctime);
CREATE INDEX IF NOT EXISTS idx_tod_depth_one_start_time
    ON tod_depth_one (start_time);
CREATE INDEX IF NOT EXISTS idx_tod_depth_one_stop_time
    ON tod_depth_one (stop_time);
CREATE INDEX IF NOT EXISTS idx_tod_depth_one_telescope
    ON tod_depth_one (telescope);
CREATE INDEX IF NOT EXISTS idx_tod_depth_one_frequency
    ON tod_depth_one (frequency);
CREATE INDEX IF NOT EXISTS idx_tod_depth_one_wafer_count
    ON tod_depth_one (wafer_count);

CREATE TABLE IF NOT EXISTS atomic_maps (
    atomic_map_id BIGSERIAL PRIMARY KEY,
    obs_id TEXT NOT NULL,
    telescope TEXT NOT NULL,
    freq_channel TEXT NOT NULL,
    wafer TEXT NOT NULL,
    ctime TIMESTAMPTZ NOT NULL,
    split_label TEXT NOT NULL,
    map_path TEXT,
    ivar_path TEXT,
    valid BOOLEAN,
    split_detail TEXT,
    prefix_path TEXT,
    elevation DOUBLE PRECISION,
    azimuth DOUBLE PRECISION,
    pwv DOUBLE PRECISION,
    dpwv DOUBLE PRECISION,
    total_weight_qu DOUBLE PRECISION,
    mean_weight_qu DOUBLE PRECISION,
    median_weight_qu DOUBLE PRECISION,
    leakage_avg DOUBLE PRECISION,
    noise_avg DOUBLE PRECISION,
    ampl_2f_avg DOUBLE PRECISION,
    gain_avg DOUBLE PRECISION,
    tau_avg DOUBLE PRECISION,
    f_hwp DOUBLE PRECISION,
    roll_angle DOUBLE PRECISION,
    scan_speed DOUBLE PRECISION,
    scan_acc DOUBLE PRECISION,
    sun_distance DOUBLE PRECISION,
    ambient_temperature DOUBLE PRECISION,
    uv DOUBLE PRECISION,
    ra_center DOUBLE PRECISION,
    dec_center DOUBLE PRECISION,
    number_dets BIGINT,
    moon_distance DOUBLE PRECISION,
    wind_speed DOUBLE PRECISION,
    wind_direction DOUBLE PRECISION,
    rqu_avg DOUBLE PRECISION
);

CREATE TABLE IF NOT EXISTS atomic_map_coadds (
    coadd_id BIGSERIAL PRIMARY KEY,
    coadd_name TEXT NOT NULL,
    prefix_path TEXT NOT NULL,
    platform TEXT NOT NULL,
    "interval" TEXT NOT NULL,
    start_time TIMESTAMPTZ NOT NULL,
    stop_time TIMESTAMPTZ NOT NULL,
    freq_channel TEXT NOT NULL,
    geom_file_path TEXT NOT NULL,
    split_label TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS planet_map (
    obs_id TEXT NOT NULL,
    telescope TEXT NOT NULL,
    freq_channel TEXT NOT NULL,
    wafer TEXT NOT NULL,
    source TEXT NOT NULL,
    ctime TIMESTAMPTZ NOT NULL,
    hit_path TEXT,
    map_path TEXT,
    weight_path TEXT,
    weighted_map_path TEXT,
    elevation DOUBLE PRECISION,
    duration DOUBLE PRECISION,
    azimuth DOUBLE PRECISION,
    pwv DOUBLE PRECISION,
    pwv_std DOUBLE PRECISION,
    pwv_p2p DOUBLE PRECISION,
    pwv_apex DOUBLE PRECISION,
    pwv_apex_std DOUBLE PRECISION,
    pwv_apex_p2p DOUBLE PRECISION,
    f_hwp DOUBLE PRECISION,
    roll_angle DOUBLE PRECISION,
    scan_speed DOUBLE PRECISION,
    scan_acc DOUBLE PRECISION,
    sun_distance DOUBLE PRECISION,
    moon_distance DOUBLE PRECISION,
    wind_speed DOUBLE PRECISION,
    wind_direction DOUBLE PRECISION,
    ambient_temperature DOUBLE PRECISION,
    uv DOUBLE PRECISION,
    detnum_before_fitselection BIGINT,
    total_detnum BIGINT,
    recenter BOOLEAN,
    yc DOUBLE PRECISION,
    xc DOUBLE PRECISION,
    "Tmap_variance" DOUBLE PRECISION,
    "Qmap_variance" DOUBLE PRECISION,
    "Umap_variance" DOUBLE PRECISION,
    proc JSONB,
    detnum JSONB,
    detid JSONB,
    PRIMARY KEY (obs_id, telescope, freq_channel, wafer, source)
);

CREATE TABLE IF NOT EXISTS planet_map_fits (
    obs_id TEXT NOT NULL,
    telescope TEXT NOT NULL,
    freq_channel TEXT NOT NULL,
    wafer TEXT NOT NULL,
    source TEXT NOT NULL,
    peak DOUBLE PRECISION,
    amplitude DOUBLE PRECISION,
    xo DOUBLE PRECISION,
    yo DOUBLE PRECISION,
    sigmax DOUBLE PRECISION,
    sigmay DOUBLE PRECISION,
    theta DOUBLE PRECISION,
    redchit DOUBLE PRECISION,
    mq DOUBLE PRECISION,
    d0q DOUBLE PRECISION,
    d1q DOUBLE PRECISION,
    sigmaq DOUBLE PRECISION,
    redchiq DOUBLE PRECISION,
    mu DOUBLE PRECISION,
    d0u DOUBLE PRECISION,
    d1u DOUBLE PRECISION,
    sigmau DOUBLE PRECISION,
    redchiu DOUBLE PRECISION,
    PRIMARY KEY (obs_id, telescope, freq_channel, wafer, source),
    FOREIGN KEY (obs_id, telescope, freq_channel, wafer, source) REFERENCES planet_map(obs_id, telescope, freq_channel, wafer, source) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS planet_todfit (
    obs_id TEXT NOT NULL,
    telescope TEXT NOT NULL,
    freq_channel TEXT NOT NULL,
    wafer TEXT NOT NULL,
    source TEXT NOT NULL,
    detid TEXT NOT NULL,
    ctime TIMESTAMPTZ NOT NULL,
    amplitude DOUBLE PRECISION,
    xo DOUBLE PRECISION,
    yo DOUBLE PRECISION,
    sigmax DOUBLE PRECISION,
    sigmay DOUBLE PRECISION,
    theta DOUBLE PRECISION,
    defla DOUBLE PRECISION,
    deflp DOUBLE PRECISION,
    amplitude_err DOUBLE PRECISION,
    xo_err DOUBLE PRECISION,
    yo_err DOUBLE PRECISION,
    sigmax_err DOUBLE PRECISION,
    sigmay_err DOUBLE PRECISION,
    theta_err DOUBLE PRECISION,
    defla_err DOUBLE PRECISION,
    deflp_err DOUBLE PRECISION,
    chisq DOUBLE PRECISION,
    dof BIGINT,
    xi DOUBLE PRECISION,
    eta DOUBLE PRECISION,
    gamma DOUBLE PRECISION,
    PRIMARY KEY (obs_id, telescope, freq_channel, wafer, source, detid)
);

CREATE TABLE IF NOT EXISTS time_domain_processing (
    processing_status_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    map_id UUID,
    coadd_id UUID,
    processing_start TIMESTAMPTZ,
    processing_end TIMESTAMPTZ,
    processing_status TEXT NOT NULL,
    FOREIGN KEY (map_id) REFERENCES depth_one_maps(map_id) ON DELETE CASCADE,
    FOREIGN KEY (coadd_id) REFERENCES depth_one_coadds(coadd_id) ON DELETE CASCADE,
    UNIQUE (map_id),
    UNIQUE (coadd_id),
    CHECK ((map_id IS NULL) <> (coadd_id IS NULL))
);
CREATE INDEX IF NOT EXISTS idx_time_domain_processing_processing_status
    ON time_domain_processing (processing_status);

CREATE TABLE IF NOT EXISTS depth_one_pointing_residuals (
    pointing_residual_id BIGSERIAL PRIMARY KEY,
    map_id UUID NOT NULL,
    residual_model JSONB NOT NULL,
    residual_stats JSONB,
    FOREIGN KEY (map_id) REFERENCES depth_one_maps(map_id) ON DELETE CASCADE,
    UNIQUE (map_id)
);

CREATE TABLE IF NOT EXISTS pipeline_information (
    pipeline_information_id BIGSERIAL PRIMARY KEY,
    map_id UUID NOT NULL,
    sotodlib_version TEXT NOT NULL,
    map_maker TEXT NOT NULL,
    preprocess_info JSONB NOT NULL,
    FOREIGN KEY (map_id) REFERENCES depth_one_maps(map_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS depth_one_sky_coverage (
    map_id UUID NOT NULL,
    x BIGINT NOT NULL,
    y BIGINT NOT NULL,
    PRIMARY KEY (map_id, x, y),
    FOREIGN KEY (map_id) REFERENCES depth_one_maps(map_id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_depth_one_sky_coverage_x
    ON depth_one_sky_coverage (x);
CREATE INDEX IF NOT EXISTS idx_depth_one_sky_coverage_y
    ON depth_one_sky_coverage (y);

CREATE TABLE IF NOT EXISTS link_depth_one_map_to_coadd (
    map_id UUID NOT NULL,
    coadd_id UUID NOT NULL,
    PRIMARY KEY (map_id, coadd_id),
    FOREIGN KEY (map_id) REFERENCES depth_one_maps(map_id) ON DELETE CASCADE,
    FOREIGN KEY (coadd_id) REFERENCES depth_one_coadds(coadd_id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_link_depth_one_map_to_coadd_coadd_id
    ON link_depth_one_map_to_coadd (coadd_id);

CREATE TABLE IF NOT EXISTS link_tod_to_depth_one_map (
    tod_id BIGINT NOT NULL,
    map_id UUID NOT NULL,
    PRIMARY KEY (tod_id, map_id),
    FOREIGN KEY (tod_id) REFERENCES tod_depth_one(tod_id) ON DELETE CASCADE,
    FOREIGN KEY (map_id) REFERENCES depth_one_maps(map_id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_link_tod_to_depth_one_map_map_id
    ON link_tod_to_depth_one_map (map_id);

CREATE TABLE IF NOT EXISTS link_atomic_map_to_coadd (
    atomic_map_id BIGINT NOT NULL,
    coadd_id BIGINT NOT NULL,
    PRIMARY KEY (atomic_map_id, coadd_id),
    FOREIGN KEY (atomic_map_id) REFERENCES atomic_maps(atomic_map_id) ON DELETE CASCADE,
    FOREIGN KEY (coadd_id) REFERENCES atomic_map_coadds(coadd_id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_link_atomic_map_to_coadd_coadd_id
    ON link_atomic_map_to_coadd (coadd_id);

CREATE TABLE IF NOT EXISTS link_coadd_map_to_coadd (
    parent_coadd_id BIGINT NOT NULL,
    child_coadd_id BIGINT NOT NULL,
    PRIMARY KEY (parent_coadd_id, child_coadd_id),
    FOREIGN KEY (parent_coadd_id) REFERENCES atomic_map_coadds(coadd_id) ON DELETE CASCADE,
    FOREIGN KEY (child_coadd_id) REFERENCES atomic_map_coadds(coadd_id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_link_coadd_map_to_coadd_child_coadd_id
    ON link_coadd_map_to_coadd (child_coadd_id);
"""
