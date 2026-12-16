-- Enable required extensions
CREATE EXTENSION IF NOT EXISTS vector;
CREATE EXTENSION IF NOT EXISTS pg_trgm;
CREATE EXTENSION IF NOT EXISTS "uuid-ossp";

-- 1. Exhibitors Directory
CREATE TABLE IF NOT EXISTS exhibitors (
    exhibitor_id SERIAL PRIMARY KEY,
    company_name VARCHAR(255) NOT NULL,
    brand_aliases TEXT,
    stall_number VARCHAR(50) NOT NULL,
    hall_zone VARCHAR(100) NOT NULL,
    category VARCHAR(100) NOT NULL CHECK (
        category IN (
            'Automotive/EV',
            'Electronics/IoT',
            'Hydrogen/Clean Energy',
            'Manufacturing',
            'Robotics/AI',
            'Student Motorsports',
            'Food & Amenities'
        )
    ),
    product_highlights TEXT,
    contact_person VARCHAR(150),
    contact_email VARCHAR(150),
    website_url VARCHAR(255),
    updated_at TIMESTAMPTZ DEFAULT NOW(),
    UNIQUE (company_name, stall_number)
);

CREATE INDEX IF NOT EXISTS idx_exhibitors_name_trgm ON exhibitors USING GIN (company_name gin_trgm_ops);
CREATE INDEX IF NOT EXISTS idx_exhibitors_aliases_trgm ON exhibitors USING GIN (brand_aliases gin_trgm_ops);
CREATE INDEX IF NOT EXISTS idx_exhibitors_category ON exhibitors (category);

-- 2. Event & Go-Kart Championship Schedules
CREATE TABLE IF NOT EXISTS schedules (
    schedule_id SERIAL PRIMARY KEY,
    event_code VARCHAR(50) UNIQUE NOT NULL,
    event_date DATE NOT NULL,
    start_time TIME NOT NULL,
    end_time TIME NOT NULL,
    title VARCHAR(255) NOT NULL,
    track VARCHAR(100) NOT NULL,
    venue_stage VARCHAR(150) NOT NULL,
    speakers TEXT,
    description TEXT,
    updated_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_schedules_date ON schedules (event_date);
CREATE INDEX IF NOT EXISTS idx_schedules_track ON schedules (track);

-- 3. Visitors & Pass Verification
CREATE TABLE IF NOT EXISTS visitors (
    visitor_id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    pass_code VARCHAR(50) UNIQUE NOT NULL,
    full_name VARCHAR(200) NOT NULL,
    phone_e164 VARCHAR(20) UNIQUE NOT NULL,
    email VARCHAR(200),
    organization VARCHAR(200),
    pass_tier VARCHAR(50) NOT NULL CHECK (
        pass_tier IN ('General Visitor', 'Business Delegate', 'VIP', 'Exhibitor', 'Student', 'Media')
    ),
    pass_status VARCHAR(30) NOT NULL DEFAULT 'Active' CHECK (
        pass_status IN ('Active', 'Pending Payment', 'Revoked', 'Checked-In')
    ),
    valid_dates VARCHAR(100) DEFAULT '2027-01-26 to 2027-01-30',
    checked_in_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_visitors_phone ON visitors (phone_e164);
CREATE INDEX IF NOT EXISTS idx_visitors_pass_code ON visitors (pass_code);

-- 4. FAQs & Venue Knowledge Base (Hybrid Vector + Full-Text Search, 768-dim Gemini Embeddings)
CREATE TABLE IF NOT EXISTS faqs_embeddings (
    chunk_id SERIAL PRIMARY KEY,
    source_doc VARCHAR(150) NOT NULL,
    topic_category VARCHAR(100) NOT NULL,
    chunk_text TEXT NOT NULL,
    fts_tokens TSVECTOR GENERATED ALWAYS AS (to_tsvector('english', chunk_text)) STORED,
    embedding VECTOR(768) NOT NULL,
    metadata JSONB DEFAULT '{}'::JSONB,
    updated_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_faqs_embedding_hnsw ON faqs_embeddings USING hnsw (embedding vector_cosine_ops);
CREATE INDEX IF NOT EXISTS idx_faqs_fts_gin ON faqs_embeddings USING GIN (fts_tokens);

-- 5. Real-Time Chat Analytics & Ground Escalation Logs
CREATE TABLE IF NOT EXISTS chat_analytics_logs (
    log_id BIGSERIAL PRIMARY KEY,
    session_id VARCHAR(100) NOT NULL,
    channel VARCHAR(20) NOT NULL CHECK (channel IN ('whatsapp', 'web')),
    user_identifier VARCHAR(100),
    detected_language VARCHAR(30),
    user_query TEXT NOT NULL,
    bot_response TEXT NOT NULL,
    tools_invoked TEXT[],
    intent_category VARCHAR(100),
    latency_ms INTEGER NOT NULL,
    is_escalated BOOLEAN DEFAULT FALSE,
    escalation_urgency VARCHAR(20) CHECK (escalation_urgency IN ('LOW', 'MEDIUM', 'HIGH', 'CRITICAL', NULL)),
    escalation_status VARCHAR(30) DEFAULT 'N/A' CHECK (
        escalation_status IN ('N/A', 'OPEN', 'ACKNOWLEDGED', 'RESOLVED')
    ),
    escalation_notes TEXT,
    created_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_analytics_created_at ON chat_analytics_logs (created_at);
CREATE INDEX IF NOT EXISTS idx_analytics_intent ON chat_analytics_logs (intent_category);
CREATE INDEX IF NOT EXISTS idx_analytics_escalated ON chat_analytics_logs (is_escalated, escalation_status);
