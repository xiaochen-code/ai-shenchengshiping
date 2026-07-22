CREATE TABLE IF NOT EXISTS product_families (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    name_normalized TEXT NOT NULL,
    brand TEXT NOT NULL DEFAULT '',
    brand_normalized TEXT NOT NULL DEFAULT '',
    shared_notes TEXT NOT NULL DEFAULT '',
    shared_selling_points_json TEXT NOT NULL DEFAULT '[]',
    shared_forbidden_claims_json TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE(name_normalized, brand_normalized)
);

CREATE TABLE IF NOT EXISTS products (
    id TEXT PRIMARY KEY,
    family_id TEXT REFERENCES product_families(id),
    name TEXT NOT NULL,
    sku TEXT,
    sku_normalized TEXT,
    model_number TEXT NOT NULL DEFAULT '',
    color TEXT NOT NULL DEFAULT '',
    variant_attributes_json TEXT NOT NULL DEFAULT '{}',
    index_status TEXT NOT NULL DEFAULT 'pending',
    dimension_length REAL,
    dimension_width REAL,
    dimension_height REAL,
    dimension_unit TEXT,
    dimension_profile TEXT NOT NULL DEFAULT 'standard',
    dimension_labels_json TEXT NOT NULL DEFAULT '["\u957f","\u5bbd","\u9ad8"]',
    dimension_notes TEXT NOT NULL DEFAULT '',
    archived_at TEXT,
    user_notes TEXT NOT NULL DEFAULT '',
    analysis_json TEXT,
    analysis_status TEXT NOT NULL DEFAULT 'draft',
    confirmed_at TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS product_aliases (
    id TEXT PRIMARY KEY,
    product_id TEXT NOT NULL REFERENCES products(id),
    alias TEXT NOT NULL,
    alias_normalized TEXT NOT NULL UNIQUE,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS product_images (
    id TEXT PRIMARY KEY,
    product_id TEXT NOT NULL REFERENCES products(id),
    relative_path TEXT NOT NULL,
    sort_order INTEGER NOT NULL,
    mime_type TEXT NOT NULL,
    width INTEGER NOT NULL,
    height INTEGER NOT NULL,
    size_bytes INTEGER NOT NULL,
    sha256 TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS runs (
    id TEXT PRIMARY KEY,
    product_id TEXT NOT NULL REFERENCES products(id),
    product_snapshot_json TEXT NOT NULL,
    creative_request TEXT NOT NULL DEFAULT '',
    character_prompt TEXT NOT NULL DEFAULT '',
    fixed_scene_prompt TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL,
    current_stage TEXT NOT NULL,
    external_task_id TEXT,
    video_url TEXT,
    error_code TEXT,
    error_message TEXT,
    edit_later_at TEXT,
    created_at TEXT NOT NULL,
    completed_at TEXT
);

CREATE TABLE IF NOT EXISTS stages (
    id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL REFERENCES runs(id),
    stage_name TEXT NOT NULL,
    status TEXT NOT NULL,
    attempt_count INTEGER NOT NULL DEFAULT 0,
    not_before_at TEXT,
    lease_owner TEXT,
    lease_expires_at TEXT,
    error_code TEXT,
    error_message TEXT,
    UNIQUE(run_id, stage_name)
);

CREATE TABLE IF NOT EXISTS artifacts (
    id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL REFERENCES runs(id),
    stage_name TEXT NOT NULL,
    artifact_type TEXT NOT NULL,
    relative_path TEXT NOT NULL,
    mime_type TEXT NOT NULL,
    size_bytes INTEGER NOT NULL,
    sha256 TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE(run_id, artifact_type)
);

CREATE TABLE IF NOT EXISTS api_attempts (
    id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL REFERENCES runs(id),
    stage_name TEXT NOT NULL,
    provider TEXT NOT NULL,
    operation TEXT NOT NULL,
    request_fingerprint TEXT NOT NULL,
    status TEXT NOT NULL,
    external_task_id TEXT,
    error_code TEXT,
    error_message TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE(run_id, operation, request_fingerprint)
);

CREATE INDEX IF NOT EXISTS idx_stages_claim
ON stages(status, not_before_at, lease_expires_at);

CREATE TABLE IF NOT EXISTS batches (
    id TEXT PRIMARY KEY,
    source_name TEXT NOT NULL,
    source_sha256 TEXT NOT NULL,
    import_type TEXT NOT NULL,
    status TEXT NOT NULL,
    total_items INTEGER NOT NULL DEFAULT 0,
    matched_auto_count INTEGER NOT NULL DEFAULT 0,
    review_required_count INTEGER NOT NULL DEFAULT 0,
    unmatched_count INTEGER NOT NULL DEFAULT 0,
    invalid_count INTEGER NOT NULL DEFAULT 0,
    estimated_cost_per_item REAL NOT NULL DEFAULT 0,
    estimated_total_cost REAL NOT NULL DEFAULT 0,
    budget_limit REAL,
    concurrency_limit INTEGER NOT NULL DEFAULT 2,
    consecutive_failure_count INTEGER NOT NULL DEFAULT 0,
    auto_paused_at TEXT,
    auto_pause_reason TEXT,
    quick_start_key TEXT,
    quick_request_sha256 TEXT,
    last_scheduled_at TEXT,
    started_at TEXT,
    paused_at TEXT,
    completed_at TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS batch_items (
    id TEXT PRIMARY KEY,
    batch_id TEXT NOT NULL REFERENCES batches(id),
    source_locator TEXT NOT NULL,
    source_excerpt TEXT NOT NULL,
    raw_fields_json TEXT NOT NULL,
    normalized_json TEXT NOT NULL,
    content_sha256 TEXT NOT NULL,
    parse_status TEXT NOT NULL,
    match_status TEXT NOT NULL,
    product_id TEXT REFERENCES products(id),
    candidates_json TEXT NOT NULL DEFAULT '[]',
    match_score REAL,
    match_reason TEXT,
    reviewed_by TEXT,
    review_reason TEXT,
    reviewed_at TEXT,
    selected INTEGER NOT NULL DEFAULT 0,
    generation_status TEXT NOT NULL DEFAULT 'not_started',
    run_id TEXT UNIQUE REFERENCES runs(id),
    generation_error_code TEXT,
    generation_error_message TEXT,
    terminal_counted_at TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE(batch_id, source_locator, content_sha256)
);

CREATE INDEX IF NOT EXISTS idx_batch_items_status
ON batch_items(batch_id, match_status);

CREATE INDEX IF NOT EXISTS idx_batch_items_product
ON batch_items(product_id);

CREATE TABLE IF NOT EXISTS product_analysis_jobs (
    id TEXT PRIMARY KEY,
    product_id TEXT NOT NULL REFERENCES products(id),
    status TEXT NOT NULL,
    error_message TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_product_analysis_jobs_status
ON product_analysis_jobs(status, created_at);

CREATE TABLE IF NOT EXISTS prompt_presets (
    id TEXT PRIMARY KEY,
    kind TEXT NOT NULL,
    label TEXT NOT NULL,
    value TEXT NOT NULL,
    value_sha256 TEXT NOT NULL,
    created_at TEXT NOT NULL,
    last_used_at TEXT NOT NULL,
    deleted_at TEXT
);

CREATE UNIQUE INDEX IF NOT EXISTS ux_prompt_presets_active_kind_value_sha256
ON prompt_presets(kind, value_sha256) WHERE deleted_at IS NULL;
