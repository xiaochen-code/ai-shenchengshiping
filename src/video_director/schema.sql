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
    status TEXT NOT NULL,
    current_stage TEXT NOT NULL,
    external_task_id TEXT,
    video_url TEXT,
    error_code TEXT,
    error_message TEXT,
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
