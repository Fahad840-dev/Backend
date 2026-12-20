
from app.core.local_database import get_connection

connection = get_connection()

connection.executescript("""

CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    email TEXT NOT NULL COLLATE NOCASE UNIQUE,
    password_hash TEXT,
    is_verified INTEGER DEFAULT 0,
    is_active INTEGER DEFAULT 1,
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS profiles (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL UNIQUE,
    full_name TEXT NOT NULL,
    phone TEXT,
    role TEXT NOT NULL DEFAULT 'pending'
        CHECK(role IN (
            'pending', 'ev_owner', 'mechanic',
            'partner', 'staff', 'manager',
            'owner', 'admin'
        )),
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY(user_id)
        REFERENCES users(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS user_sessions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    token_hash TEXT NOT NULL UNIQUE,
    expires_at DATETIME NOT NULL,
    revoked_at DATETIME,
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY(user_id)
        REFERENCES users(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS email_verifications (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    otp_hash TEXT NOT NULL,
    expires_at DATETIME NOT NULL,
    attempts INTEGER DEFAULT 0,
    used_at DATETIME,
    FOREIGN KEY(user_id)
        REFERENCES users(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS password_reset_tokens (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    token_hash TEXT NOT NULL,
    expires_at DATETIME NOT NULL,
    attempts INTEGER DEFAULT 0,
    used_at DATETIME,
    FOREIGN KEY(user_id)
        REFERENCES users(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS oauth_accounts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    provider TEXT NOT NULL,
    provider_user_id TEXT NOT NULL,
    UNIQUE(provider, provider_user_id),
    FOREIGN KEY(user_id)
        REFERENCES users(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS login_attempts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    email TEXT NOT NULL COLLATE NOCASE,
    is_successful INTEGER NOT NULL,
    attempted_at DATETIME DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS ev_vehicles (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    model_name TEXT NOT NULL,
    year INTEGER,
    plate_number TEXT,
    battery_soh INTEGER NOT NULL DEFAULT 96
        CHECK(battery_soh BETWEEN 1 AND 100),
    range_km INTEGER NOT NULL DEFAULT 410
        CHECK(range_km >= 1),
    location TEXT NOT NULL DEFAULT 'Lahore',
    image_key TEXT NOT NULL DEFAULT 'byd-atto-3'
        CHECK(image_key IN (
            'byd-atto-3', 'mg-zs-ev', 'deepal-s07', 'byd-seal',
            'crown', 'crown-pro', 'eev-s1', 'eev-s2', 'eev-genz'
        )),
    color_hex TEXT NOT NULL DEFAULT '#ef4444',
    photo_data TEXT,
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY(user_id)
        REFERENCES users(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS service_issues (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    vehicle_id INTEGER,
    title TEXT NOT NULL,
    category TEXT NOT NULL DEFAULT 'general'
        CHECK(category IN (
            'battery', 'brakes', 'tires', 'charging',
            'wiring', 'cooling', 'software', 'general'
        )),
    description TEXT NOT NULL,
    offer_pkr INTEGER
        CHECK(offer_pkr IS NULL OR offer_pkr >= 0),
    location TEXT NOT NULL DEFAULT 'Lahore',
    status TEXT NOT NULL DEFAULT 'open'
        CHECK(status IN ('open', 'bidding', 'assigned', 'resolved', 'cancelled')),
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY(user_id)
        REFERENCES users(id) ON DELETE CASCADE,
    FOREIGN KEY(vehicle_id)
        REFERENCES ev_vehicles(id) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS emergency_requests (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    vehicle_id INTEGER,
    emergency_type TEXT NOT NULL DEFAULT 'breakdown'
        CHECK(emergency_type IN (
            'breakdown', 'dead_battery', 'flat_tire',
            'accident', 'charging_fault', 'other'
        )),
    notes TEXT,
    latitude REAL NOT NULL
        CHECK(latitude BETWEEN -90 AND 90),
    longitude REAL NOT NULL
        CHECK(longitude BETWEEN -180 AND 180),
    accuracy_meters REAL
        CHECK(accuracy_meters IS NULL OR accuracy_meters >= 0),
    contact_phone TEXT,
    status TEXT NOT NULL DEFAULT 'active'
        CHECK(status IN ('active', 'dispatched', 'resolved', 'cancelled')),
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    updated_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY(user_id)
        REFERENCES users(id) ON DELETE CASCADE,
    FOREIGN KEY(vehicle_id)
        REFERENCES ev_vehicles(id) ON DELETE SET NULL
);

""")

CREATE_TABLE = """
CREATE TABLE IF NOT EXISTS mechanic_requests (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    owner_id INTEGER NOT NULL,
    mechanic_id INTEGER NOT NULL,
    vehicle_name TEXT NOT NULL,
    problem_description TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending'
        CHECK(status IN (
            'pending',
            'accepted',
            'declined',
            'in_progress',
            'completed'
        )),
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    updated_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY(owner_id) REFERENCES users(id),
    FOREIGN KEY(mechanic_id) REFERENCES users(id)
);
"""

connection.executescript(CREATE_TABLE)

# ==========================================
# PARTNER MATCHING SYSTEM TABLES
# ==========================================

connection.executescript("""

CREATE TABLE IF NOT EXISTS partner_garages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    owner_user_id INTEGER NOT NULL UNIQUE,
    garage_name TEXT NOT NULL,
    description TEXT,
    phone TEXT NOT NULL,
    address TEXT NOT NULL,
    location TEXT NOT NULL,
    latitude REAL,
    longitude REAL,
    is_available INTEGER NOT NULL DEFAULT 1
        CHECK(is_available IN (0, 1)),
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    updated_at DATETIME DEFAULT CURRENT_TIMESTAMP,

    FOREIGN KEY(owner_user_id)
        REFERENCES users(id) ON DELETE CASCADE
);


CREATE TABLE IF NOT EXISTS partner_garage_services (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    garage_id INTEGER NOT NULL,
    category TEXT NOT NULL
        CHECK(category IN (
            'battery', 'brakes', 'tires', 'charging',
            'wiring', 'cooling', 'software', 'general'
        )),

    UNIQUE(garage_id, category),

    FOREIGN KEY(garage_id)
        REFERENCES partner_garages(id) ON DELETE CASCADE
);


CREATE TABLE IF NOT EXISTS partner_requests (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    issue_id INTEGER NOT NULL,
    garage_id INTEGER NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending'
        CHECK(status IN (
            'pending',
            'accepted',
            'declined',
            'in_progress',
            'completed'
        )),
    match_score REAL DEFAULT 0,
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    updated_at DATETIME DEFAULT CURRENT_TIMESTAMP,

    UNIQUE(issue_id, garage_id),

    FOREIGN KEY(issue_id)
        REFERENCES service_issues(id) ON DELETE CASCADE,

    FOREIGN KEY(garage_id)
        REFERENCES partner_garages(id) ON DELETE CASCADE
);


CREATE INDEX IF NOT EXISTS idx_partner_requests_garage
ON partner_requests(garage_id, status);

CREATE INDEX IF NOT EXISTS idx_partner_requests_issue
ON partner_requests(issue_id);

CREATE INDEX IF NOT EXISTS idx_partner_garage_location
ON partner_garages(location);

""")
columns = {
    row["name"]
    for row in connection.execute(
        "PRAGMA table_info(partner_requests)"
    ).fetchall()
}

if "partner_latitude" not in columns:
    connection.execute(
        "ALTER TABLE partner_requests ADD COLUMN partner_latitude REAL"
    )

if "partner_longitude" not in columns:
    connection.execute(
        "ALTER TABLE partner_requests ADD COLUMN partner_longitude REAL"
    )
connection.commit()
connection.close()

print("SUCCESS: Authentication, EV garage, service issue, and emergency tables ready.")
