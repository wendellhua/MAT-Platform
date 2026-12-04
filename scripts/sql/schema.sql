-- =============================================================================
-- MAT-Platform Database Schema (v1.0 · Based on PRD v4.3 & Design Phase 3)
-- Target: SQLite 3 (WAL mode) with strict PostgreSQL portability
-- Runtime PRAGMAs (applied by SQLAlchemy connection pool on connect):
--   PRAGMA journal_mode = WAL;
--   PRAGMA busy_timeout = 5000;
--   PRAGMA synchronous = NORMAL;
-- =============================================================================

-- -----------------------------------------------------------------------------
-- Domain 1: Auth & Projects (2 tables)
-- -----------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS users (
    id VARCHAR(36) PRIMARY KEY,
    username VARCHAR(64) NOT NULL,
    password_hash VARCHAR(255) NOT NULL,
    is_active BOOLEAN NOT NULL DEFAULT 1,
    last_login_at DATETIME NULL,
    created_at DATETIME NOT NULL,
    updated_at DATETIME NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS uk_users_username ON users (username);

CREATE TABLE IF NOT EXISTS projects (
    id VARCHAR(36) PRIMARY KEY,
    name VARCHAR(128) NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    settings_json JSON NOT NULL DEFAULT '{}',
    created_at DATETIME NOT NULL,
    updated_at DATETIME NOT NULL,
    deleted_at DATETIME NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS uk_projects_name ON projects (name) WHERE deleted_at IS NULL;
CREATE INDEX IF NOT EXISTS idx_projects_deleted_at ON projects (deleted_at);

-- -----------------------------------------------------------------------------
-- Domain 2: Global Shared Infrastructure & Device Pool (2 tables, no project_id)
-- -----------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS workers (
    id VARCHAR(36) PRIMARY KEY,
    name VARCHAR(128) NOT NULL,
    host VARCHAR(255) NOT NULL,
    status VARCHAR(16) NOT NULL DEFAULT 'OFFLINE',
    version VARCHAR(32) NOT NULL DEFAULT '',
    adb_version VARCHAR(64) NOT NULL DEFAULT '',
    vision_max_concurrency INTEGER NOT NULL DEFAULT 2,
    last_heartbeat_at DATETIME NULL,
    created_at DATETIME NOT NULL,
    updated_at DATETIME NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS uk_workers_name ON workers (name);
CREATE INDEX IF NOT EXISTS idx_workers_status ON workers (status);

CREATE TABLE IF NOT EXISTS devices (
    id VARCHAR(36) PRIMARY KEY,
    worker_id VARCHAR(36) NOT NULL,
    serial VARCHAR(128) NOT NULL,
    platform VARCHAR(16) NOT NULL DEFAULT 'ANDROID',
    driver_type VARCHAR(32) NOT NULL DEFAULT 'ANDROID_U2',
    connection_type VARCHAR(16) NOT NULL DEFAULT 'USB',
    model VARCHAR(128) NOT NULL DEFAULT '',
    os_version VARCHAR(64) NOT NULL DEFAULT '',
    api_level INTEGER NULL,
    resolution VARCHAR(32) NOT NULL DEFAULT '',
    abi VARCHAR(64) NOT NULL DEFAULT '',
    battery INTEGER NULL,
    status VARCHAR(16) NOT NULL DEFAULT 'OFFLINE',
    status_reason TEXT NOT NULL DEFAULT '',
    capabilities_json JSON NOT NULL DEFAULT '[]',
    hardware_json JSON NOT NULL DEFAULT '{}',
    tags_json JSON NOT NULL DEFAULT '[]',
    current_ime VARCHAR(128) NOT NULL DEFAULT '',
    original_ime VARCHAR(128) NOT NULL DEFAULT '',
    locked_by VARCHAR(128) NULL,
    lease_expires_at DATETIME NULL,
    last_seen_at DATETIME NULL,
    created_at DATETIME NOT NULL,
    updated_at DATETIME NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS uk_devices_worker_serial ON devices (worker_id, serial);
CREATE INDEX IF NOT EXISTS idx_devices_status_platform ON devices (platform, status);
CREATE INDEX IF NOT EXISTS idx_devices_lease ON devices (lease_expires_at);

-- -----------------------------------------------------------------------------
-- Domain 3: Apps & Test Assets (9 tables, project-scoped)
-- -----------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS apps (
    id VARCHAR(36) PRIMARY KEY,
    project_id VARCHAR(36) NOT NULL,
    platform VARCHAR(16) NOT NULL DEFAULT 'ANDROID',
    app_id VARCHAR(191) NOT NULL,
    name VARCHAR(128) NOT NULL,
    icon_path VARCHAR(512) NOT NULL DEFAULT '',
    created_at DATETIME NOT NULL,
    updated_at DATETIME NOT NULL,
    deleted_at DATETIME NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS uk_apps_project_plat_appid ON apps (project_id, platform, app_id) WHERE deleted_at IS NULL;
CREATE INDEX IF NOT EXISTS idx_apps_project ON apps (project_id, deleted_at);

CREATE TABLE IF NOT EXISTS app_packages (
    id VARCHAR(36) PRIMARY KEY,
    project_id VARCHAR(36) NOT NULL,
    app_pk VARCHAR(36) NOT NULL,
    version_name VARCHAR(64) NOT NULL,
    version_code INTEGER NOT NULL DEFAULT 0,
    sha256 VARCHAR(64) NOT NULL,
    file_size_bytes INTEGER NOT NULL DEFAULT 0,
    file_path VARCHAR(512) NOT NULL,
    source VARCHAR(16) NOT NULL DEFAULT 'UPLOAD',
    source_url TEXT NOT NULL DEFAULT '',
    meta_json JSON NOT NULL DEFAULT '{}',
    created_at DATETIME NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS uk_app_packages_app_sha ON app_packages (app_pk, sha256);
CREATE INDEX IF NOT EXISTS idx_app_packages_project ON app_packages (project_id, created_at);

CREATE TABLE IF NOT EXISTS datasets (
    id VARCHAR(36) PRIMARY KEY,
    project_id VARCHAR(36) NOT NULL,
    name VARCHAR(128) NOT NULL,
    columns_json JSON NOT NULL DEFAULT '[]',
    rows_json JSON NOT NULL DEFAULT '[]',
    row_count INTEGER NOT NULL DEFAULT 0,
    created_at DATETIME NOT NULL,
    updated_at DATETIME NOT NULL,
    deleted_at DATETIME NULL
);
CREATE INDEX IF NOT EXISTS idx_datasets_project ON datasets (project_id, deleted_at);

CREATE TABLE IF NOT EXISTS test_cases (
    id VARCHAR(36) PRIMARY KEY,
    project_id VARCHAR(36) NOT NULL,
    case_key VARCHAR(64) NOT NULL,
    platform VARCHAR(16) NOT NULL DEFAULT 'ANDROID',
    app_id_str VARCHAR(191) NOT NULL DEFAULT '',
    title VARCHAR(255) NOT NULL,
    priority VARCHAR(8) NOT NULL DEFAULT 'P1',
    tags_json JSON NOT NULL DEFAULT '[]',
    status VARCHAR(16) NOT NULL DEFAULT 'DRAFT',
    dataset_id VARCHAR(36) NULL,
    current_version INTEGER NOT NULL DEFAULT 1,
    created_at DATETIME NOT NULL,
    updated_at DATETIME NOT NULL,
    deleted_at DATETIME NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS uk_test_cases_project_key ON test_cases (project_id, case_key) WHERE deleted_at IS NULL;
CREATE INDEX IF NOT EXISTS idx_test_cases_project_status ON test_cases (project_id, status, deleted_at);

CREATE TABLE IF NOT EXISTS case_versions (
    id VARCHAR(36) PRIMARY KEY,
    case_id VARCHAR(36) NOT NULL,
    version INTEGER NOT NULL,
    dsl_json JSON NOT NULL,
    change_note VARCHAR(255) NOT NULL DEFAULT '',
    source_type VARCHAR(24) NOT NULL DEFAULT 'MANUAL',
    created_at DATETIME NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS uk_case_versions_case_ver ON case_versions (case_id, version);

CREATE TABLE IF NOT EXISTS case_assets (
    id VARCHAR(36) PRIMARY KEY,
    case_id VARCHAR(36) NOT NULL,
    case_version_id VARCHAR(36) NULL,
    asset_name VARCHAR(128) NOT NULL,
    file_path VARCHAR(512) NOT NULL,
    sha256 VARCHAR(64) NOT NULL,
    recorded_bounds_json JSON NULL,
    created_at DATETIME NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_case_assets_case ON case_assets (case_id);
CREATE UNIQUE INDEX IF NOT EXISTS uk_case_assets_ver_name ON case_assets (case_version_id, asset_name) WHERE case_version_id IS NOT NULL;

CREATE TABLE IF NOT EXISTS suites (
    id VARCHAR(36) PRIMARY KEY,
    project_id VARCHAR(36) NOT NULL,
    name VARCHAR(128) NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    case_ids_json JSON NOT NULL DEFAULT '[]',
    variables_json JSON NOT NULL DEFAULT '{}',
    setup_case_id VARCHAR(36) NULL,
    fail_strategy VARCHAR(16) NOT NULL DEFAULT 'CONTINUE',
    created_at DATETIME NOT NULL,
    updated_at DATETIME NOT NULL,
    deleted_at DATETIME NULL
);
CREATE INDEX IF NOT EXISTS idx_suites_project ON suites (project_id, deleted_at);

CREATE TABLE IF NOT EXISTS accounts (
    id VARCHAR(36) PRIMARY KEY,
    project_id VARCHAR(36) NOT NULL,
    alias VARCHAR(64) NOT NULL,
    username VARCHAR(128) NOT NULL,
    secret_encrypted TEXT NOT NULL,
    extra_encrypted TEXT NOT NULL DEFAULT '',
    tags_json JSON NOT NULL DEFAULT '[]',
    occupied_by_task_run_id VARCHAR(36) NULL,
    occupied_at DATETIME NULL,
    created_at DATETIME NOT NULL,
    updated_at DATETIME NOT NULL,
    deleted_at DATETIME NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS uk_accounts_project_alias ON accounts (project_id, alias) WHERE deleted_at IS NULL;
CREATE INDEX IF NOT EXISTS idx_accounts_project_occ ON accounts (project_id, occupied_by_task_run_id, deleted_at);

CREATE TABLE IF NOT EXISTS env_credentials (
    id VARCHAR(36) PRIMARY KEY,
    project_id VARCHAR(36) NOT NULL,
    name VARCHAR(128) NOT NULL,
    whitelist_account VARCHAR(128) NOT NULL,
    fixed_captcha_encrypted TEXT NOT NULL DEFAULT '',
    note TEXT NOT NULL DEFAULT '',
    created_at DATETIME NOT NULL,
    updated_at DATETIME NOT NULL,
    deleted_at DATETIME NULL
);
CREATE INDEX IF NOT EXISTS idx_env_credentials_project ON env_credentials (project_id, deleted_at);

-- -----------------------------------------------------------------------------
-- Domain 4: Tasks, Execution, Schedules & CI Tokens (6 tables)
-- -----------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS tasks (
    id VARCHAR(36) PRIMARY KEY,
    project_id VARCHAR(36) NOT NULL,
    name VARCHAR(191) NOT NULL,
    type VARCHAR(16) NOT NULL DEFAULT 'REGRESSION',
    source_type VARCHAR(16) NOT NULL DEFAULT 'REPO',
    package_id VARCHAR(36) NULL,
    installed_app_id VARCHAR(191) NOT NULL DEFAULT '',
    installed_activity VARCHAR(255) NOT NULL DEFAULT '',
    install_strategy VARCHAR(24) NOT NULL DEFAULT 'CLEAN_INSTALL',
    grant_permissions BOOLEAN NOT NULL DEFAULT 1,
    suite_id VARCHAR(36) NULL,
    case_ids_json JSON NOT NULL DEFAULT '[]',
    env_credential_id VARCHAR(36) NULL,
    explore_config_json JSON NULL,
    options_json JSON NOT NULL DEFAULT '{}',
    status VARCHAR(16) NOT NULL DEFAULT 'PENDING',
    stats_json JSON NOT NULL DEFAULT '{}',
    summary_json JSON NULL,
    ai_calls INTEGER NOT NULL DEFAULT 0,
    token_total INTEGER NOT NULL DEFAULT 0,
    cost_total REAL NOT NULL DEFAULT 0.0,
    trigger_type VARCHAR(16) NOT NULL DEFAULT 'MANUAL',
    schedule_id VARCHAR(36) NULL,
    callback_url TEXT NOT NULL DEFAULT '',
    created_by VARCHAR(36) NULL,
    started_at DATETIME NULL,
    finished_at DATETIME NULL,
    created_at DATETIME NOT NULL,
    updated_at DATETIME NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_tasks_project_created ON tasks (project_id, created_at);
CREATE INDEX IF NOT EXISTS idx_tasks_project_type_status ON tasks (project_id, type, status);
CREATE INDEX IF NOT EXISTS idx_tasks_package ON tasks (package_id);

CREATE TABLE IF NOT EXISTS task_runs (
    id VARCHAR(36) PRIMARY KEY,
    task_id VARCHAR(36) NOT NULL,
    device_id VARCHAR(36) NOT NULL,
    status VARCHAR(16) NOT NULL DEFAULT 'PENDING',
    status_reason TEXT NOT NULL DEFAULT '',
    suite_setup_status VARCHAR(16) NULL,
    log_file_path VARCHAR(512) NOT NULL DEFAULT '',
    time_offset_ms INTEGER NOT NULL DEFAULT 0,
    enqueued_at DATETIME NOT NULL,
    started_at DATETIME NULL,
    finished_at DATETIME NULL,
    created_at DATETIME NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_task_runs_task ON task_runs (task_id);
CREATE INDEX IF NOT EXISTS idx_task_runs_device_status ON task_runs (device_id, status);

CREATE TABLE IF NOT EXISTS case_runs (
    id VARCHAR(36) PRIMARY KEY,
    task_id VARCHAR(36) NOT NULL,
    task_run_id VARCHAR(36) NOT NULL,
    device_id VARCHAR(36) NOT NULL,
    case_id VARCHAR(36) NOT NULL,
    case_version INTEGER NOT NULL,
    is_suite_setup BOOLEAN NOT NULL DEFAULT 0,
    data_row_index INTEGER NULL,
    data_row_json JSON NULL,
    status VARCHAR(16) NOT NULL DEFAULT 'QUEUED',
    is_flaky BOOLEAN NOT NULL DEFAULT 0,
    retry_of_case_run_id VARCHAR(36) NULL,
    category VARCHAR(24) NOT NULL DEFAULT '',
    category_source VARCHAR(16) NOT NULL DEFAULT 'RULE',
    category_history_json JSON NOT NULL DEFAULT '[]',
    ai_conclusion TEXT NOT NULL DEFAULT '',
    ai_suggestion TEXT NOT NULL DEFAULT '',
    review_status VARCHAR(16) NOT NULL DEFAULT 'NONE',
    reviewed_at DATETIME NULL,
    cancelled_at_step_id VARCHAR(64) NULL,
    hierarchy_archive_path VARCHAR(512) NOT NULL DEFAULT '',
    duration_ms INTEGER NULL,
    started_at DATETIME NULL,
    finished_at DATETIME NULL,
    created_at DATETIME NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_case_runs_task_status ON case_runs (task_id, status);
CREATE INDEX IF NOT EXISTS idx_case_runs_taskrun ON case_runs (task_run_id);
CREATE INDEX IF NOT EXISTS idx_case_runs_matrix ON case_runs (task_id, case_id, device_id, data_row_index);
CREATE INDEX IF NOT EXISTS idx_case_runs_review ON case_runs (review_status);

CREATE TABLE IF NOT EXISTS step_runs (
    id VARCHAR(36) PRIMARY KEY,
    case_run_id VARCHAR(36) NOT NULL,
    step_order INTEGER NOT NULL,
    step_id VARCHAR(64) NOT NULL,
    action VARCHAR(32) NOT NULL,
    desc_text VARCHAR(255) NOT NULL DEFAULT '',
    locator_tier VARCHAR(16) NOT NULL DEFAULT '',
    locator_used VARCHAR(512) NOT NULL DEFAULT '',
    locator_attempts_json JSON NOT NULL DEFAULT '[]',
    status VARCHAR(16) NOT NULL,
    warnings_json JSON NOT NULL DEFAULT '[]',
    screenshot_before_path VARCHAR(512) NOT NULL DEFAULT '',
    screenshot_after_path VARCHAR(512) NOT NULL DEFAULT '',
    som_image_path VARCHAR(512) NOT NULL DEFAULT '',
    hierarchy_path VARCHAR(512) NOT NULL DEFAULT '',
    tap_point_json JSON NULL,
    vision_queue_ms INTEGER NOT NULL DEFAULT 0,
    l1_signals_json JSON NOT NULL DEFAULT '[]',
    heal_suggestion_json JSON NULL,
    ai_assert_result_json JSON NULL,
    ai_call_ids_json JSON NOT NULL DEFAULT '[]',
    duration_ms INTEGER NOT NULL DEFAULT 0,
    started_at DATETIME NOT NULL,
    ended_at DATETIME NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS uk_step_runs_caserun_order ON step_runs (case_run_id, step_order);
CREATE INDEX IF NOT EXISTS idx_step_runs_started ON step_runs (started_at);

CREATE TABLE IF NOT EXISTS schedules (
    id VARCHAR(36) PRIMARY KEY,
    project_id VARCHAR(36) NOT NULL,
    name VARCHAR(128) NOT NULL,
    cron_expr VARCHAR(64) NOT NULL,
    timezone VARCHAR(64) NOT NULL DEFAULT 'Asia/Shanghai',
    task_template_json JSON NOT NULL,
    is_enabled BOOLEAN NOT NULL DEFAULT 1,
    next_run_at DATETIME NULL,
    last_run_at DATETIME NULL,
    last_task_id VARCHAR(36) NULL,
    created_at DATETIME NOT NULL,
    updated_at DATETIME NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_schedules_project_enabled ON schedules (project_id, is_enabled);

CREATE TABLE IF NOT EXISTS api_tokens (
    id VARCHAR(36) PRIMARY KEY,
    project_id VARCHAR(36) NOT NULL,
    name VARCHAR(128) NOT NULL,
    token_prefix VARCHAR(24) NOT NULL,
    token_hash VARCHAR(128) NOT NULL,
    is_revoked BOOLEAN NOT NULL DEFAULT 0,
    revoked_at DATETIME NULL,
    last_used_at DATETIME NULL,
    created_by VARCHAR(36) NULL,
    created_at DATETIME NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS uk_api_tokens_hash ON api_tokens (token_hash);
CREATE INDEX IF NOT EXISTS idx_api_tokens_project ON api_tokens (project_id, is_revoked);

-- -----------------------------------------------------------------------------
-- Domain 5: Bugs & Ignore Rules (3 tables)
-- -----------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS bugs (
    id VARCHAR(36) PRIMARY KEY,
    project_id VARCHAR(36) NOT NULL,
    app_id_str VARCHAR(191) NOT NULL DEFAULT '',
    type VARCHAR(32) NOT NULL,
    severity VARCHAR(8) NOT NULL,
    fingerprint VARCHAR(255) NOT NULL,
    title VARCHAR(255) NOT NULL,
    status VARCHAR(24) NOT NULL DEFAULT 'PENDING',
    occurrence_count INTEGER NOT NULL DEFAULT 1,
    is_retain_forever BOOLEAN NOT NULL DEFAULT 0,
    first_seen_at DATETIME NOT NULL,
    last_seen_at DATETIME NOT NULL,
    created_at DATETIME NOT NULL,
    updated_at DATETIME NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS uk_bugs_project_fp ON bugs (project_id, fingerprint);
CREATE INDEX IF NOT EXISTS idx_bugs_project_filter ON bugs (project_id, severity, status, type);
CREATE INDEX IF NOT EXISTS idx_bugs_last_seen ON bugs (project_id, last_seen_at);

CREATE TABLE IF NOT EXISTS bug_occurrences (
    id VARCHAR(36) PRIMARY KEY,
    bug_id VARCHAR(36) NOT NULL,
    task_id VARCHAR(36) NOT NULL,
    task_run_id VARCHAR(36) NOT NULL,
    case_run_id VARCHAR(36) NULL,
    step_run_id VARCHAR(36) NULL,
    device_snapshot_json JSON NOT NULL DEFAULT '{}',
    package_snapshot_json JSON NOT NULL DEFAULT '{}',
    evidence_json JSON NOT NULL DEFAULT '{}',
    occurred_at DATETIME NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_bug_occ_bug ON bug_occurrences (bug_id, occurred_at);
CREATE INDEX IF NOT EXISTS idx_bug_occ_task ON bug_occurrences (task_id);

CREATE TABLE IF NOT EXISTS ignore_rules (
    id VARCHAR(36) PRIMARY KEY,
    project_id VARCHAR(36) NOT NULL,
    rule_type VARCHAR(32) NOT NULL,
    pattern VARCHAR(255) NOT NULL,
    page_fingerprint VARCHAR(128) NOT NULL DEFAULT '',
    source_bug_id VARCHAR(36) NULL,
    is_enabled BOOLEAN NOT NULL DEFAULT 1,
    created_at DATETIME NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_ignore_rules_project ON ignore_rules (project_id, is_enabled, rule_type);

-- -----------------------------------------------------------------------------
-- Domain 6: Continuous Exploration & Case Drafts (5 tables)
-- -----------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS explorations (
    id VARCHAR(36) PRIMARY KEY,
    project_id VARCHAR(36) NOT NULL,
    task_id VARCHAR(36) NOT NULL,
    task_run_id VARCHAR(36) NULL,
    device_id VARCHAR(36) NOT NULL,
    app_id_str VARCHAR(191) NOT NULL,
    name VARCHAR(191) NOT NULL,
    test_intent TEXT NOT NULL DEFAULT '',
    config_json JSON NOT NULL DEFAULT '{}',
    status VARCHAR(24) NOT NULL DEFAULT 'PENDING',
    takeover_reason TEXT NOT NULL DEFAULT '',
    pages_covered INTEGER NOT NULL DEFAULT 0,
    steps_executed INTEGER NOT NULL DEFAULT 0,
    llm_calls INTEGER NOT NULL DEFAULT 0,
    token_used INTEGER NOT NULL DEFAULT 0,
    bugs_found INTEGER NOT NULL DEFAULT 0,
    started_at DATETIME NULL,
    finished_at DATETIME NULL,
    created_at DATETIME NOT NULL,
    updated_at DATETIME NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS uk_explorations_task ON explorations (task_id);
CREATE INDEX IF NOT EXISTS idx_explorations_project_status ON explorations (project_id, status);

CREATE TABLE IF NOT EXISTS page_nodes (
    id VARCHAR(36) PRIMARY KEY,
    exploration_id VARCHAR(36) NOT NULL,
    activity VARCHAR(255) NOT NULL DEFAULT '',
    structure_simhash VARCHAR(32) NOT NULL,
    exact_hash VARCHAR(32) NOT NULL DEFAULT '',
    nav_title VARCHAR(128) NOT NULL DEFAULT '',
    bottom_tab VARCHAR(64) NOT NULL DEFAULT '',
    page_name VARCHAR(128) NOT NULL DEFAULT '',
    page_summary TEXT NOT NULL DEFAULT '',
    thumbnail_path VARCHAR(512) NOT NULL DEFAULT '',
    control_plan_json JSON NOT NULL DEFAULT '[]',
    controls_total INTEGER NOT NULL DEFAULT 0,
    controls_tried INTEGER NOT NULL DEFAULT 0,
    is_guard_skipped BOOLEAN NOT NULL DEFAULT 0,
    skip_reason TEXT NOT NULL DEFAULT '',
    is_unreachable BOOLEAN NOT NULL DEFAULT 0,
    merged_into_node_id VARCHAR(36) NULL,
    pos_x REAL NOT NULL DEFAULT 0.0,
    pos_y REAL NOT NULL DEFAULT 0.0,
    created_at DATETIME NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_page_nodes_exp ON page_nodes (exploration_id);
CREATE INDEX IF NOT EXISTS idx_page_nodes_exp_act_hash ON page_nodes (exploration_id, activity, structure_simhash);

CREATE TABLE IF NOT EXISTS page_fingerprint_aliases (
    id VARCHAR(36) PRIMARY KEY,
    project_id VARCHAR(36) NOT NULL,
    app_id_str VARCHAR(191) NOT NULL,
    canonical_key VARCHAR(255) NOT NULL,
    alias_key VARCHAR(255) NOT NULL,
    created_at DATETIME NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS uk_fp_alias_app_alias ON page_fingerprint_aliases (project_id, app_id_str, alias_key);

CREATE TABLE IF NOT EXISTS page_edges (
    id VARCHAR(36) PRIMARY KEY,
    exploration_id VARCHAR(36) NOT NULL,
    from_node_id VARCHAR(36) NOT NULL,
    to_node_id VARCHAR(36) NOT NULL,
    action_label VARCHAR(128) NOT NULL,
    dsl_step_json JSON NOT NULL,
    is_effective BOOLEAN NOT NULL DEFAULT 1,
    is_reliable BOOLEAN NOT NULL DEFAULT 1,
    hit_count INTEGER NOT NULL DEFAULT 1,
    created_at DATETIME NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_page_edges_exp_from ON page_edges (exploration_id, from_node_id);

CREATE TABLE IF NOT EXISTS case_drafts (
    id VARCHAR(36) PRIMARY KEY,
    project_id VARCHAR(36) NOT NULL,
    exploration_id VARCHAR(36) NULL,
    title VARCHAR(255) NOT NULL,
    source_path_json JSON NOT NULL DEFAULT '[]',
    dsl_json JSON NOT NULL,
    assert_count INTEGER NOT NULL DEFAULT 0,
    status VARCHAR(16) NOT NULL DEFAULT 'DRAFT',
    adopted_case_id VARCHAR(36) NULL,
    last_trial_status VARCHAR(16) NULL,
    last_trial_result_json JSON NULL,
    created_at DATETIME NOT NULL,
    updated_at DATETIME NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_case_drafts_project_status ON case_drafts (project_id, status);
CREATE INDEX IF NOT EXISTS idx_case_drafts_exp ON case_drafts (exploration_id);

-- -----------------------------------------------------------------------------
-- Domain 7: Global AI Providers, Routing, Call Logs, Reports & Notify (7 tables)
-- -----------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS model_providers (
    id VARCHAR(36) PRIMARY KEY,
    project_id VARCHAR(36) NULL,
    name VARCHAR(128) NOT NULL,
    provider_type VARCHAR(32) NOT NULL DEFAULT 'OPENAI_COMPAT',
    base_url VARCHAR(512) NOT NULL,
    api_key_encrypted TEXT NOT NULL DEFAULT '',
    model_name VARCHAR(128) NOT NULL,
    supports_vision BOOLEAN NOT NULL DEFAULT 1,
    is_local BOOLEAN NOT NULL DEFAULT 0,
    coord_mode VARCHAR(24) NOT NULL DEFAULT 'normalized_1000',
    input_price_per_1k REAL NOT NULL DEFAULT 0.0,
    output_price_per_1k REAL NOT NULL DEFAULT 0.0,
    is_coord_verified BOOLEAN NOT NULL DEFAULT 0,
    is_enabled BOOLEAN NOT NULL DEFAULT 1,
    last_check_ok BOOLEAN NULL,
    last_latency_ms INTEGER NULL,
    created_at DATETIME NOT NULL,
    updated_at DATETIME NOT NULL,
    deleted_at DATETIME NULL
);
CREATE INDEX IF NOT EXISTS idx_model_providers_local_enabled ON model_providers (is_local, is_enabled, deleted_at);
CREATE INDEX IF NOT EXISTS idx_model_providers_project ON model_providers (project_id, deleted_at);

CREATE TABLE IF NOT EXISTS agent_configs (
    id VARCHAR(36) PRIMARY KEY,
    project_id VARCHAR(36) NULL,
    agent_name VARCHAR(32) NOT NULL,
    primary_model_id VARCHAR(36) NOT NULL,
    backup_model_id VARCHAR(36) NULL,
    temperature REAL NOT NULL DEFAULT 0.0,
    max_tokens INTEGER NOT NULL DEFAULT 4096,
    updated_at DATETIME NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS uk_agent_configs_proj_name ON agent_configs (project_id, agent_name);

CREATE TABLE IF NOT EXISTS model_call_logs (
    id VARCHAR(36) PRIMARY KEY,
    project_id VARCHAR(36) NOT NULL,
    task_id VARCHAR(36) NULL,
    case_run_id VARCHAR(36) NULL,
    step_run_id VARCHAR(36) NULL,
    exploration_id VARCHAR(36) NULL,
    agent_name VARCHAR(32) NOT NULL,
    model_provider_id VARCHAR(36) NOT NULL,
    model_name VARCHAR(128) NOT NULL,
    is_failover BOOLEAN NOT NULL DEFAULT 0,
    image_count INTEGER NOT NULL DEFAULT 0,
    input_tokens INTEGER NOT NULL DEFAULT 0,
    output_tokens INTEGER NOT NULL DEFAULT 0,
    latency_ms INTEGER NOT NULL DEFAULT 0,
    cost_amount REAL NOT NULL DEFAULT 0.0,
    status VARCHAR(16) NOT NULL DEFAULT 'SUCCESS',
    error_message TEXT NOT NULL DEFAULT '',
    created_at DATETIME NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_model_calls_project_time ON model_call_logs (project_id, created_at);
CREATE INDEX IF NOT EXISTS idx_model_calls_task ON model_call_logs (task_id);
CREATE INDEX IF NOT EXISTS idx_model_calls_agent ON model_call_logs (project_id, agent_name);

CREATE TABLE IF NOT EXISTS prompt_versions (
    id VARCHAR(36) PRIMARY KEY,
    agent_name VARCHAR(32) NOT NULL,
    version VARCHAR(32) NOT NULL,
    template_path VARCHAR(255) NOT NULL,
    golden_pass_rate REAL NULL,
    is_active BOOLEAN NOT NULL DEFAULT 0,
    notes TEXT NOT NULL DEFAULT '',
    created_at DATETIME NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS uk_prompt_versions_agent_ver ON prompt_versions (agent_name, version);

CREATE TABLE IF NOT EXISTS reports (
    id VARCHAR(36) PRIMARY KEY,
    project_id VARCHAR(36) NOT NULL,
    task_id VARCHAR(36) NOT NULL,
    version INTEGER NOT NULL DEFAULT 1,
    generation_note VARCHAR(255) NOT NULL DEFAULT '',
    pass_rate REAL NULL,
    score INTEGER NULL,
    risk_level VARCHAR(8) NOT NULL,
    stats_snapshot_json JSON NOT NULL DEFAULT '{}',
    summary_json_path VARCHAR(512) NOT NULL DEFAULT '',
    html_path VARCHAR(512) NOT NULL DEFAULT '',
    md_path VARCHAR(512) NOT NULL DEFAULT '',
    is_retain_forever BOOLEAN NOT NULL DEFAULT 1,
    created_at DATETIME NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS uk_reports_task_ver ON reports (task_id, version);
CREATE INDEX IF NOT EXISTS idx_reports_project_created ON reports (project_id, created_at);

CREATE TABLE IF NOT EXISTS notify_rules (
    id VARCHAR(36) PRIMARY KEY,
    project_id VARCHAR(36) NOT NULL,
    name VARCHAR(128) NOT NULL,
    channel_type VARCHAR(16) NOT NULL,
    target_summary VARCHAR(255) NOT NULL,
    config_encrypted TEXT NOT NULL,
    triggers_json JSON NOT NULL DEFAULT '[]',
    threshold_pass_rate REAL NULL DEFAULT 0.90,
    is_enabled BOOLEAN NOT NULL DEFAULT 1,
    created_at DATETIME NOT NULL,
    updated_at DATETIME NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_notify_rules_project_enabled ON notify_rules (project_id, is_enabled);

CREATE TABLE IF NOT EXISTS notify_logs (
    id VARCHAR(36) PRIMARY KEY,
    project_id VARCHAR(36) NOT NULL,
    notify_rule_id VARCHAR(36) NOT NULL,
    task_id VARCHAR(36) NULL,
    bug_id VARCHAR(36) NULL,
    trigger_event VARCHAR(32) NOT NULL,
    status VARCHAR(16) NOT NULL DEFAULT 'PENDING',
    retry_count INTEGER NOT NULL DEFAULT 0,
    next_retry_at DATETIME NULL,
    response_detail TEXT NOT NULL DEFAULT '',
    sent_at DATETIME NULL,
    created_at DATETIME NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_notify_logs_project_time ON notify_logs (project_id, created_at);
CREATE INDEX IF NOT EXISTS idx_notify_logs_retry ON notify_logs (status, next_retry_at);
CREATE INDEX IF NOT EXISTS idx_notify_logs_p0_dedup ON notify_logs (task_id, bug_id, trigger_event);

-- -----------------------------------------------------------------------------
-- Domain 10: Full-Lifecycle Structured Execution Logs (1 table)
-- -----------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS execution_logs (
    id VARCHAR(36) PRIMARY KEY,
    project_id VARCHAR(36) NULL,
    module VARCHAR(32) NOT NULL,
    level VARCHAR(16) NOT NULL DEFAULT 'INFO',
    source VARCHAR(16) NOT NULL DEFAULT 'SERVER',
    event_code VARCHAR(64) NOT NULL,
    message TEXT NOT NULL,
    detail_json JSON NOT NULL DEFAULT '{}',
    task_id VARCHAR(36) NULL,
    task_run_id VARCHAR(36) NULL,
    case_run_id VARCHAR(36) NULL,
    step_run_id VARCHAR(36) NULL,
    exploration_id VARCHAR(36) NULL,
    bug_id VARCHAR(36) NULL,
    device_id VARCHAR(36) NULL,
    created_at DATETIME NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_exec_logs_task ON execution_logs (task_id, created_at);
CREATE INDEX IF NOT EXISTS idx_exec_logs_caserun ON execution_logs (case_run_id, created_at);
CREATE INDEX IF NOT EXISTS idx_exec_logs_exploration ON execution_logs (exploration_id, created_at);
CREATE INDEX IF NOT EXISTS idx_exec_logs_bug ON execution_logs (bug_id, created_at);
CREATE INDEX IF NOT EXISTS idx_exec_logs_device ON execution_logs (device_id, created_at);
CREATE INDEX IF NOT EXISTS idx_exec_logs_proj_mod ON execution_logs (project_id, module, level, created_at);
