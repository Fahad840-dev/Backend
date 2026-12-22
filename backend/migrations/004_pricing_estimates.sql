CREATE TABLE IF NOT EXISTS provider_profiles (
    user_id BIGINT PRIMARY KEY REFERENCES users(id),
    base_latitude DOUBLE PRECISION,
    base_longitude DOUBLE PRECISION,
    service_radius_km DOUBLE PRECISION NOT NULL DEFAULT 50.0,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS provider_pricing (
    id BIGSERIAL PRIMARY KEY,
    provider_user_id BIGINT NOT NULL REFERENCES users(id),
    category TEXT NOT NULL,
    service_price_pkr INTEGER NOT NULL DEFAULT 0,
    per_km_rate_pkr INTEGER NOT NULL DEFAULT 0,
    minimum_travel_fee_pkr INTEGER NOT NULL DEFAULT 0,
    version INT NOT NULL DEFAULT 1,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE(provider_user_id, category)
);

CREATE TABLE IF NOT EXISTS estimates (
    id BIGSERIAL PRIMARY KEY,
    job_type TEXT CHECK (job_type IN ('mechanic', 'partner')),
    job_id BIGINT,
    owner_id BIGINT NOT NULL REFERENCES users(id),
    provider_id BIGINT NOT NULL REFERENCES users(id),
    category TEXT NOT NULL,
    version INT NOT NULL DEFAULT 1,
    parent_estimate_id BIGINT REFERENCES estimates(id),
    status TEXT CHECK (status IN ('pending', 'awaiting_service_price', 'approved', 'rejected', 'superseded')) NOT NULL DEFAULT 'pending',
    distance_km DOUBLE PRECISION,
    travel_charge_pkr INTEGER NOT NULL DEFAULT 0,
    service_charge_pkr INTEGER,
    total_pkr INTEGER,
    approved_amount_pkr INTEGER,
    approved_at TIMESTAMPTZ,
    revision_reason TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS estimate_items (
    id BIGSERIAL PRIMARY KEY,
    estimate_id BIGINT NOT NULL REFERENCES estimates(id),
    item_type TEXT CHECK (item_type IN ('travel', 'service', 'additional')) NOT NULL,
    label TEXT NOT NULL,
    estimated_amount_pkr INTEGER NOT NULL,
    final_amount_pkr INTEGER,
    difference_reason TEXT
);

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_name='mechanic_requests' AND column_name='category') THEN
        ALTER TABLE mechanic_requests ADD COLUMN category TEXT NOT NULL DEFAULT 'general';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_name='mechanic_requests' AND column_name='vehicle_id') THEN
        ALTER TABLE mechanic_requests ADD COLUMN vehicle_id BIGINT REFERENCES ev_vehicles(id) ON DELETE SET NULL;
    END IF;
    IF NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_name='mechanic_requests' AND column_name='estimate_id') THEN
        ALTER TABLE mechanic_requests ADD COLUMN estimate_id BIGINT REFERENCES estimates(id);
    END IF;
END $$;
