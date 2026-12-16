"""SQLite definitions for catalog tables and their indexes."""

SOURCE_CATALOG = """
CREATE TABLE IF NOT EXISTS sources (
    source_id TEXT PRIMARY KEY NOT NULL,
    socat_id TEXT,
    name TEXT,
    ra REAL,
    dec REAL,
    flux_mjy REAL,
    monitored BOOLEAN NOT NULL DEFAULT FALSE,
    pointing BOOLEAN NOT NULL DEFAULT FALSE,
    variable BOOLEAN NOT NULL DEFAULT FALSE,
    extra TEXT,
    properties TEXT,
    is_unassigned BOOLEAN NOT NULL DEFAULT FALSE,
    status TEXT CHECK (status IN ('unmatched', 'merged', 'external_match', 'novel', 'noise')),
    first_seen TEXT, last_seen TEXT, version INTEGER CHECK (version > 0),
    reviewed_by TEXT, reviewed_at TEXT, review_metadata TEXT, candidate_extra TEXT,
    UNIQUE (socat_id),
    CHECK (status IS NULL OR (ra IS NOT NULL AND dec IS NOT NULL)),
    CHECK (ra BETWEEN -180 AND 180),
    CHECK (dec BETWEEN -90 AND 90)
);
CREATE INDEX IF NOT EXISTS idx_sources_name
    ON sources (name);
CREATE INDEX IF NOT EXISTS idx_sources_ra_dec
    ON sources (ra, dec);
CREATE INDEX IF NOT EXISTS idx_sources_review_status
    ON sources (status, last_seen) WHERE status IS NOT NULL;

CREATE TABLE IF NOT EXISTS solarsystem_objects (
    sso_id TEXT PRIMARY KEY NOT NULL,
    name TEXT NOT NULL,
    mpc_id INTEGER,
    monitored BOOLEAN NOT NULL DEFAULT FALSE,
    pointing BOOLEAN NOT NULL DEFAULT FALSE,
    UNIQUE (name),
    UNIQUE (mpc_id)
);

CREATE TABLE IF NOT EXISTS moving_sources (
    ephem_id TEXT PRIMARY KEY NOT NULL,
    sso_id TEXT NOT NULL,
    time TEXT NOT NULL,
    ra_deg REAL NOT NULL,
    dec_deg REAL NOT NULL,
    flux_mjy REAL,
    FOREIGN KEY (sso_id) REFERENCES solarsystem_objects(sso_id) ON DELETE CASCADE,
    CHECK (ra_deg >= 0 AND ra_deg < 360),
    CHECK (dec_deg BETWEEN -90 AND 90)
);
CREATE INDEX IF NOT EXISTS idx_moving_sources_sso_id_time
    ON moving_sources (sso_id, time);
CREATE INDEX IF NOT EXISTS idx_moving_sources_time
    ON moving_sources (time);

CREATE TABLE IF NOT EXISTS astroquery_services (
    service_id TEXT PRIMARY KEY NOT NULL,
    name TEXT NOT NULL,
    config TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_astroquery_services_name
    ON astroquery_services (name);
"""

MAP_CATALOG = """
CREATE TABLE IF NOT EXISTS depth_one_maps (
    map_id TEXT PRIMARY KEY NOT NULL,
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
    ctime TEXT NOT NULL,
    start_time TEXT NOT NULL,
    stop_time TEXT NOT NULL,
    notes TEXT,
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
    coadd_id TEXT PRIMARY KEY NOT NULL,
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
    ctime TEXT NOT NULL,
    start_time TEXT NOT NULL,
    stop_time TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS tod_depth_one (
    tod_id INTEGER PRIMARY KEY,
    obs_id TEXT NOT NULL,
    pwv REAL,
    ctime TEXT NOT NULL,
    start_time TEXT,
    stop_time TEXT,
    nsamples INTEGER,
    telescope TEXT NOT NULL,
    telescope_flavor TEXT,
    tube_slot TEXT NOT NULL,
    tube_flavor TEXT,
    frequency TEXT NOT NULL,
    scan_type TEXT,
    subtype TEXT,
    wafer_count INTEGER,
    duration REAL,
    az_center REAL,
    az_throw REAL,
    el_center REAL,
    el_throw REAL,
    roll_center REAL,
    roll_throw REAL,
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
    atomic_map_id INTEGER PRIMARY KEY,
    obs_id TEXT NOT NULL,
    telescope TEXT NOT NULL,
    freq_channel TEXT NOT NULL,
    wafer TEXT NOT NULL,
    ctime TEXT NOT NULL,
    split_label TEXT NOT NULL,
    map_path TEXT,
    ivar_path TEXT,
    valid BOOLEAN,
    split_detail TEXT,
    prefix_path TEXT,
    elevation REAL,
    azimuth REAL,
    pwv REAL,
    dpwv REAL,
    total_weight_qu REAL,
    mean_weight_qu REAL,
    median_weight_qu REAL,
    leakage_avg REAL,
    noise_avg REAL,
    ampl_2f_avg REAL,
    gain_avg REAL,
    tau_avg REAL,
    f_hwp REAL,
    roll_angle REAL,
    scan_speed REAL,
    scan_acc REAL,
    sun_distance REAL,
    ambient_temperature REAL,
    uv REAL,
    ra_center REAL,
    dec_center REAL,
    number_dets INTEGER,
    moon_distance REAL,
    wind_speed REAL,
    wind_direction REAL,
    rqu_avg REAL
);

CREATE TABLE IF NOT EXISTS atomic_map_coadds (
    coadd_id INTEGER PRIMARY KEY,
    coadd_name TEXT NOT NULL,
    prefix_path TEXT NOT NULL,
    platform TEXT NOT NULL,
    "interval" TEXT NOT NULL,
    start_time TEXT NOT NULL,
    stop_time TEXT NOT NULL,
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
    ctime TEXT NOT NULL,
    hit_path TEXT,
    map_path TEXT,
    weight_path TEXT,
    weighted_map_path TEXT,
    elevation REAL,
    duration REAL,
    azimuth REAL,
    pwv REAL,
    pwv_std REAL,
    pwv_p2p REAL,
    pwv_apex REAL,
    pwv_apex_std REAL,
    pwv_apex_p2p REAL,
    f_hwp REAL,
    roll_angle REAL,
    scan_speed REAL,
    scan_acc REAL,
    sun_distance REAL,
    moon_distance REAL,
    wind_speed REAL,
    wind_direction REAL,
    ambient_temperature REAL,
    uv REAL,
    detnum_before_fitselection INTEGER,
    total_detnum INTEGER,
    recenter BOOLEAN,
    yc REAL,
    xc REAL,
    "Tmap_variance" REAL,
    "Qmap_variance" REAL,
    "Umap_variance" REAL,
    proc TEXT,
    detnum TEXT,
    detid TEXT,
    PRIMARY KEY (obs_id, telescope, freq_channel, wafer, source)
);

CREATE TABLE IF NOT EXISTS planet_map_fits (
    obs_id TEXT NOT NULL,
    telescope TEXT NOT NULL,
    freq_channel TEXT NOT NULL,
    wafer TEXT NOT NULL,
    source TEXT NOT NULL,
    peak REAL,
    amplitude REAL,
    xo REAL,
    yo REAL,
    sigmax REAL,
    sigmay REAL,
    theta REAL,
    redchit REAL,
    mq REAL,
    d0q REAL,
    d1q REAL,
    sigmaq REAL,
    redchiq REAL,
    mu REAL,
    d0u REAL,
    d1u REAL,
    sigmau REAL,
    redchiu REAL,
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
    ctime TEXT NOT NULL,
    amplitude REAL,
    xo REAL,
    yo REAL,
    sigmax REAL,
    sigmay REAL,
    theta REAL,
    defla REAL,
    deflp REAL,
    amplitude_err REAL,
    xo_err REAL,
    yo_err REAL,
    sigmax_err REAL,
    sigmay_err REAL,
    theta_err REAL,
    defla_err REAL,
    deflp_err REAL,
    chisq REAL,
    dof INTEGER,
    xi REAL,
    eta REAL,
    gamma REAL,
    PRIMARY KEY (obs_id, telescope, freq_channel, wafer, source, detid)
);

CREATE TABLE IF NOT EXISTS time_domain_processing (
    processing_status_id TEXT PRIMARY KEY NOT NULL,
    map_id TEXT,
    coadd_id TEXT,
    processing_start TEXT,
    processing_end TEXT,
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
    pointing_residual_id INTEGER PRIMARY KEY,
    map_id TEXT NOT NULL,
    residual_model TEXT NOT NULL,
    residual_stats TEXT,
    FOREIGN KEY (map_id) REFERENCES depth_one_maps(map_id) ON DELETE CASCADE,
    UNIQUE (map_id)
);

CREATE TABLE IF NOT EXISTS pipeline_information (
    pipeline_information_id INTEGER PRIMARY KEY,
    map_id TEXT NOT NULL,
    sotodlib_version TEXT NOT NULL,
    map_maker TEXT NOT NULL,
    preprocess_info TEXT NOT NULL,
    FOREIGN KEY (map_id) REFERENCES depth_one_maps(map_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS depth_one_sky_coverage (
    map_id TEXT NOT NULL,
    x INTEGER NOT NULL,
    y INTEGER NOT NULL,
    PRIMARY KEY (map_id, x, y),
    FOREIGN KEY (map_id) REFERENCES depth_one_maps(map_id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_depth_one_sky_coverage_x
    ON depth_one_sky_coverage (x);
CREATE INDEX IF NOT EXISTS idx_depth_one_sky_coverage_y
    ON depth_one_sky_coverage (y);

CREATE TABLE IF NOT EXISTS link_depth_one_map_to_coadd (
    map_id TEXT NOT NULL,
    coadd_id TEXT NOT NULL,
    PRIMARY KEY (map_id, coadd_id),
    FOREIGN KEY (map_id) REFERENCES depth_one_maps(map_id) ON DELETE CASCADE,
    FOREIGN KEY (coadd_id) REFERENCES depth_one_coadds(coadd_id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_link_depth_one_map_to_coadd_coadd_id
    ON link_depth_one_map_to_coadd (coadd_id);

CREATE TABLE IF NOT EXISTS link_tod_to_depth_one_map (
    tod_id INTEGER NOT NULL,
    map_id TEXT NOT NULL,
    PRIMARY KEY (tod_id, map_id),
    FOREIGN KEY (tod_id) REFERENCES tod_depth_one(tod_id) ON DELETE CASCADE,
    FOREIGN KEY (map_id) REFERENCES depth_one_maps(map_id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_link_tod_to_depth_one_map_map_id
    ON link_tod_to_depth_one_map (map_id);

CREATE TABLE IF NOT EXISTS link_atomic_map_to_coadd (
    atomic_map_id INTEGER NOT NULL,
    coadd_id INTEGER NOT NULL,
    PRIMARY KEY (atomic_map_id, coadd_id),
    FOREIGN KEY (atomic_map_id) REFERENCES atomic_maps(atomic_map_id) ON DELETE CASCADE,
    FOREIGN KEY (coadd_id) REFERENCES atomic_map_coadds(coadd_id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_link_atomic_map_to_coadd_coadd_id
    ON link_atomic_map_to_coadd (coadd_id);

CREATE TABLE IF NOT EXISTS link_coadd_map_to_coadd (
    parent_coadd_id INTEGER NOT NULL,
    child_coadd_id INTEGER NOT NULL,
    PRIMARY KEY (parent_coadd_id, child_coadd_id),
    FOREIGN KEY (parent_coadd_id) REFERENCES atomic_map_coadds(coadd_id) ON DELETE CASCADE,
    FOREIGN KEY (child_coadd_id) REFERENCES atomic_map_coadds(coadd_id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_link_coadd_map_to_coadd_child_coadd_id
    ON link_coadd_map_to_coadd (child_coadd_id);
"""
