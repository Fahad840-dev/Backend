CREATE TABLE IF NOT EXISTS tracking_sessions (
    id BIGSERIAL PRIMARY KEY,
    job_type TEXT CHECK (job_type IN ('mechanic', 'partner', 'roadside')),
    job_id BIGINT NOT NULL,
    owner_id BIGINT NOT NULL REFERENCES users(id),
    provider_id BIGINT NOT NULL REFERENCES users(id),
    destination_lat DOUBLE PRECISION,
    destination_lng DOUBLE PRECISION,
    destination_accuracy_m DOUBLE PRECISION,
    current_lat DOUBLE PRECISION,
    current_lng DOUBLE PRECISION,
    accuracy_m DOUBLE PRECISION,
    status TEXT CHECK (status IN ('assigned', 'en_route', 'arrived', 'completed', 'cancelled')) DEFAULT 'assigned',
    started_at TIMESTAMPTZ,
    arrived_at TIMESTAMPTZ,
    stopped_at TIMESTAMPTZ,
    last_update_at TIMESTAMPTZ,
    eta_seconds INT,
    distance_km DOUBLE PRECISION,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE(job_type, job_id, provider_id)
);

CREATE TABLE IF NOT EXISTS route_cache (
    cache_key TEXT PRIMARY KEY,
    provider TEXT,
    distance_km DOUBLE PRECISION,
    duration_seconds INT,
    origin_lat DOUBLE PRECISION,
    origin_lng DOUBLE PRECISION,
    dest_lat DOUBLE PRECISION,
    dest_lng DOUBLE PRECISION,
    expires_at TIMESTAMPTZ NOT NULL
);

CREATE TABLE IF NOT EXISTS map_usage_daily (
    day DATE PRIMARY KEY,
    route_requests INT NOT NULL DEFAULT 0,
    fallback_requests INT NOT NULL DEFAULT 0
);

DO $$ 
BEGIN
    IF NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_name='emergency_requests' AND column_name='assigned_partner_id') THEN
        ALTER TABLE emergency_requests ADD COLUMN assigned_partner_id BIGINT REFERENCES users(id);
    END IF;
    IF NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_name='emergency_requests' AND column_name='assigned_at') THEN
        ALTER TABLE emergency_requests ADD COLUMN assigned_at TIMESTAMPTZ;
    END IF;
    IF NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_name='emergency_requests' AND column_name='is_urgent') THEN
        ALTER TABLE emergency_requests ADD COLUMN is_urgent BOOLEAN NOT NULL DEFAULT TRUE;
    END IF;

    IF NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_name='mechanic_requests' AND column_name='category') THEN
        ALTER TABLE mechanic_requests ADD COLUMN category TEXT NOT NULL DEFAULT 'general';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_name='mechanic_requests' AND column_name='vehicle_id') THEN
        ALTER TABLE mechanic_requests ADD COLUMN vehicle_id BIGINT REFERENCES ev_vehicles(id) ON DELETE SET NULL;
    END IF;
END $$;
