PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL UNIQUE COLLATE NOCASE,
    display_name TEXT NOT NULL,
    password_hash TEXT NOT NULL,
    is_active INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1)),
    can_change_results INTEGER NOT NULL DEFAULT 0 CHECK (can_change_results IN (0, 1)),
    must_change_password INTEGER NOT NULL DEFAULT 1 CHECK (must_change_password IN (0, 1)),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS user_roles (
    user_id INTEGER NOT NULL REFERENCES users(id),
    role TEXT NOT NULL CHECK (role IN ('admin', 'tester', 'viewer')),
    PRIMARY KEY (user_id, role)
);

CREATE TABLE IF NOT EXISTS groups (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE COLLATE NOCASE,
    main_tester_id INTEGER NOT NULL REFERENCES users(id),
    double_control INTEGER NOT NULL DEFAULT 0 CHECK (double_control IN (0, 1)),
    archived_at TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS group_deputies (
    group_id INTEGER NOT NULL REFERENCES groups(id) ON DELETE CASCADE,
    user_id INTEGER NOT NULL REFERENCES users(id),
    PRIMARY KEY (group_id, user_id)
);

CREATE TABLE IF NOT EXISTS scenarios (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    group_id INTEGER NOT NULL REFERENCES groups(id),
    name TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    steps TEXT NOT NULL,
    expected_result TEXT NOT NULL,
    archived_at TEXT,
    created_by INTEGER NOT NULL REFERENCES users(id),
    created_at TEXT NOT NULL,
    UNIQUE (group_id, name)
);

CREATE TABLE IF NOT EXISTS versions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    number TEXT NOT NULL UNIQUE CHECK (number GLOB '[0-9][0-9][0-9]'),
    kind TEXT NOT NULL CHECK (kind IN ('main', 'incremental')),
    parent_version_id INTEGER REFERENCES versions(id),
    status TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'deployed', 'rejected', 'withdrawn')),
    created_at TEXT NOT NULL,
    deadline TEXT NOT NULL,
    deployed_at TEXT,
    approver_name TEXT,
    approval_date TEXT,
    CHECK (
        (kind = 'main' AND parent_version_id IS NULL)
        OR (kind = 'incremental' AND parent_version_id IS NOT NULL)
    )
);

CREATE INDEX IF NOT EXISTS idx_versions_parent ON versions(parent_version_id);

CREATE TABLE IF NOT EXISTS version_scenarios (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    version_id INTEGER NOT NULL REFERENCES versions(id) ON DELETE CASCADE,
    scenario_id INTEGER NOT NULL REFERENCES scenarios(id),
    double_control INTEGER NOT NULL DEFAULT 0 CHECK (double_control IN (0, 1)),
    blocker_override INTEGER CHECK (blocker_override IN (0, 1)),
    blocker_overridden_by INTEGER REFERENCES users(id),
    blocker_overridden_at TEXT,
    created_at TEXT NOT NULL,
    UNIQUE (version_id, scenario_id)
);

CREATE TABLE IF NOT EXISTS test_assignments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    version_scenario_id INTEGER NOT NULL REFERENCES version_scenarios(id) ON DELETE CASCADE,
    slot TEXT NOT NULL CHECK (slot IN ('single', 'primary', 'secondary')),
    tester_id INTEGER REFERENCES users(id),
    ad_hoc INTEGER NOT NULL DEFAULT 0 CHECK (ad_hoc IN (0, 1)),
    created_at TEXT NOT NULL,
    UNIQUE (version_scenario_id, slot)
);

CREATE TABLE IF NOT EXISTS test_results (
    assignment_id INTEGER PRIMARY KEY REFERENCES test_assignments(id) ON DELETE CASCADE,
    result TEXT NOT NULL CHECK (result IN ('success', 'failed', 'untestable')),
    note TEXT NOT NULL DEFAULT '',
    helpdesk_url TEXT NOT NULL DEFAULT '',
    is_blocker INTEGER NOT NULL DEFAULT 0 CHECK (is_blocker IN (0, 1)),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS result_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    assignment_id INTEGER NOT NULL REFERENCES test_assignments(id),
    changed_by INTEGER NOT NULL REFERENCES users(id),
    changed_at TEXT NOT NULL,
    old_result TEXT NOT NULL,
    new_result TEXT NOT NULL,
    old_note TEXT NOT NULL,
    new_note TEXT NOT NULL,
    old_helpdesk_url TEXT NOT NULL,
    new_helpdesk_url TEXT NOT NULL,
    old_is_blocker INTEGER NOT NULL,
    new_is_blocker INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS attachments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    assignment_id INTEGER NOT NULL REFERENCES test_assignments(id) ON DELETE CASCADE,
    original_name TEXT NOT NULL,
    stored_name TEXT NOT NULL UNIQUE,
    content_type TEXT NOT NULL,
    size_bytes INTEGER NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS result_resolutions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    version_scenario_id INTEGER NOT NULL REFERENCES version_scenarios(id) ON DELETE CASCADE,
    decided_by INTEGER NOT NULL REFERENCES users(id),
    decided_at TEXT NOT NULL,
    final_result TEXT NOT NULL CHECK (final_result IN ('success', 'failed', 'untestable')),
    final_note TEXT NOT NULL DEFAULT '',
    final_is_blocker INTEGER NOT NULL DEFAULT 0 CHECK (final_is_blocker IN (0, 1)),
    primary_result TEXT NOT NULL,
    secondary_result TEXT NOT NULL,
    active INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0, 1))
);

CREATE UNIQUE INDEX IF NOT EXISTS idx_one_active_resolution
ON result_resolutions(version_scenario_id) WHERE active = 1;

CREATE TABLE IF NOT EXISTS blocker_override_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    version_scenario_id INTEGER NOT NULL REFERENCES version_scenarios(id) ON DELETE CASCADE,
    old_value INTEGER,
    new_value INTEGER,
    changed_by INTEGER NOT NULL REFERENCES users(id),
    changed_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_scopes_version ON version_scenarios(version_id);
CREATE INDEX IF NOT EXISTS idx_assignments_scope ON test_assignments(version_scenario_id);
CREATE INDEX IF NOT EXISTS idx_history_assignment ON result_history(assignment_id);
