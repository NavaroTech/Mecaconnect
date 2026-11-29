CREATE EXTENSION IF NOT EXISTS postgis;

CREATE TABLE IF NOT EXISTS users (
    id SERIAL PRIMARY KEY,
    full_name VARCHAR(150) NOT NULL,
    phone VARCHAR(30) UNIQUE NOT NULL,
    email VARCHAR(150) UNIQUE,
    password_hash TEXT NOT NULL,
    role VARCHAR(20) NOT NULL CHECK (role IN ('driver', 'mechanic', 'admin')),
    is_active BOOLEAN DEFAULT TRUE,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS drivers (
    user_id INT PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    address VARCHAR(255),
    total_requests INT DEFAULT 0,
    total_spent_gnf BIGINT DEFAULT 0
);

CREATE TABLE IF NOT EXISTS mechanics (
    user_id INT PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    business_name VARCHAR(150),
    license_number VARCHAR(100),
    is_verified BOOLEAN DEFAULT FALSE,
    is_available BOOLEAN DEFAULT FALSE,
    latitude DOUBLE PRECISION,
    longitude DOUBLE PRECISION,
    location GEOGRAPHY(Point, 4326),
    rating_avg NUMERIC(3,2) DEFAULT 0.00,
    rating_count INT DEFAULT 0,
    balance_gnf BIGINT DEFAULT 0,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_mechanics_location ON mechanics USING GIST (location);

CREATE TABLE IF NOT EXISTS specialties (
    id SERIAL PRIMARY KEY,
    name VARCHAR(100) UNIQUE NOT NULL
);

INSERT INTO specialties (name) VALUES
    ('Mécanique générale'),
    ('Moteur'),
    ('Électricité automobile'),
    ('Diagnostic électronique'),
    ('Pneumatique'),
    ('Freinage'),
    ('Climatisation'),
    ('Boîte de vitesses'),
    ('Carrosserie')
ON CONFLICT (name) DO NOTHING;

CREATE TABLE IF NOT EXISTS mechanic_specialties (
    mechanic_id INT REFERENCES mechanics(user_id) ON DELETE CASCADE,
    specialty_id INT REFERENCES specialties(id) ON DELETE CASCADE,
    PRIMARY KEY (mechanic_id, specialty_id)
);

CREATE TABLE IF NOT EXISTS vehicles (
    id SERIAL PRIMARY KEY,
    driver_id INT NOT NULL REFERENCES drivers(user_id) ON DELETE CASCADE,
    vehicle_type VARCHAR(80) NOT NULL,
    brand VARCHAR(80) NOT NULL,
    model VARCHAR(80) NOT NULL,
    license_plate VARCHAR(40) NOT NULL,
    year INT
);

CREATE TABLE IF NOT EXISTS breakdown_requests (
    id SERIAL PRIMARY KEY,
    driver_id INT NOT NULL REFERENCES drivers(user_id) ON DELETE CASCADE,
    vehicle_id INT REFERENCES vehicles(id) ON DELETE SET NULL,
    vehicle_type VARCHAR(80) NOT NULL,
    brand VARCHAR(80) NOT NULL,
    model VARCHAR(80) NOT NULL,
    license_plate VARCHAR(40) NOT NULL,
    breakdown_type VARCHAR(100) NOT NULL,
    description TEXT NOT NULL,
    photo_url TEXT,
    latitude DOUBLE PRECISION NOT NULL,
    longitude DOUBLE PRECISION NOT NULL,
    location GEOGRAPHY(Point, 4326) NOT NULL,
    phone VARCHAR(30) NOT NULL,
    urgency_level VARCHAR(20) NOT NULL CHECK (urgency_level IN ('faible', 'moyen', 'urgent', 'critique')),
    status VARCHAR(30) NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending', 'searching', 'assigned', 'in_progress', 'completed', 'cancelled')),
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS interventions (
    id SERIAL PRIMARY KEY,
    request_id INT NOT NULL REFERENCES breakdown_requests(id) ON DELETE CASCADE,
    mechanic_id INT NOT NULL REFERENCES mechanics(user_id),
    status VARCHAR(30) NOT NULL DEFAULT 'proposed'
        CHECK (status IN ('proposed', 'accepted', 'refused', 'timeout', 'en_route', 'on_site', 'completed', 'cancelled')),
    proposed_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    responded_at TIMESTAMP,
    started_at TIMESTAMP,
    completed_at TIMESTAMP
);

CREATE TABLE IF NOT EXISTS payments (
    id SERIAL PRIMARY KEY,
    intervention_id INT UNIQUE NOT NULL REFERENCES interventions(id) ON DELETE CASCADE,
    amount_gnf BIGINT NOT NULL CHECK (amount_gnf >= 0),
    commission_rate NUMERIC(5,2) NOT NULL DEFAULT 10.00,
    commission_gnf BIGINT NOT NULL CHECK (commission_gnf >= 0),
    mechanic_earning_gnf BIGINT NOT NULL CHECK (mechanic_earning_gnf >= 0),
    payment_method VARCHAR(30) NOT NULL CHECK (payment_method IN ('cash', 'mobile_money', 'card')),
    payment_status VARCHAR(20) NOT NULL DEFAULT 'pending'
        CHECK (payment_status IN ('pending', 'paid', 'refunded', 'failed')),
    external_reference VARCHAR(150),
    paid_at TIMESTAMP
);

CREATE TABLE IF NOT EXISTS reviews (
    id SERIAL PRIMARY KEY,
    intervention_id INT UNIQUE NOT NULL REFERENCES interventions(id) ON DELETE CASCADE,
    driver_id INT NOT NULL REFERENCES drivers(user_id),
    mechanic_id INT NOT NULL REFERENCES mechanics(user_id),
    rating INT NOT NULL CHECK (rating BETWEEN 1 AND 5),
    comment TEXT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS complaints (
    id SERIAL PRIMARY KEY,
    user_id INT NOT NULL REFERENCES users(id),
    intervention_id INT REFERENCES interventions(id),
    subject VARCHAR(150) NOT NULL,
    message TEXT NOT NULL,
    status VARCHAR(20) NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'in_review', 'resolved')),
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS notifications (
    id SERIAL PRIMARY KEY,
    user_id INT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    title VARCHAR(150) NOT NULL,
    message TEXT NOT NULL,
    is_read BOOLEAN DEFAULT FALSE,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS platform_settings (
    key VARCHAR(100) PRIMARY KEY,
    value VARCHAR(255) NOT NULL,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

INSERT INTO platform_settings (key, value) VALUES ('commission_rate_percent', '10')
ON CONFLICT (key) DO NOTHING;