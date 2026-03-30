-- GPU Pricing Database Schema
-- Optimized for Raspberry Pi SQLite performance

-- Pricing history table - stores all price data points
CREATE TABLE pricing_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    provider TEXT NOT NULL,                    -- aws, gcp, azure, lambda, etc.
    instance_type TEXT NOT NULL,               -- p5.48xlarge, a3-megagpu-8g, etc.
    alias TEXT,                                -- friendly name for instance
    region TEXT NOT NULL,                      -- us-east-1, europe-west1, etc.
    availability_zone TEXT,                    -- specific AZ if applicable
    pricing_model TEXT NOT NULL,               -- spot, on_demand, reserved, monthly, per_second, clustered
    contract_length TEXT,                      -- 1yr, 2yr, 3yr, 6month, weekly, etc.
    price REAL NOT NULL,                       -- price per hour
    price_type TEXT NOT NULL DEFAULT 'total_instance', -- total_instance or per_gpu
    currency TEXT NOT NULL DEFAULT 'USD',      -- USD, EUR, etc.
    price_usd REAL,                            -- normalized price in USD
    unit TEXT NOT NULL DEFAULT '1 Hour',       -- pricing unit (hour, gpu_hour, chip_hour, second)
    gpu_type TEXT,                             -- H100, H200, MI300X, etc.
    gpu_count REAL,                            -- number of GPUs (supports fractional MIG: 0.5, 1, 8)
    gpu_memory TEXT,                           -- GPU memory (80GB, 141GB)
    vcpu_count INTEGER,                        -- virtual CPU count
    ram_gb INTEGER,                            -- system RAM in GB
    storage_gb INTEGER,                        -- local storage in GB
    network_performance TEXT,                  -- network tier
    effective_date TEXT,                       -- when price became effective
    snapshot_date TEXT NOT NULL,               -- when we collected this data
    collected_at TIMESTAMP,                    -- service-side insert time
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(provider, instance_type, region, availability_zone, pricing_model, contract_length, snapshot_date)
);

-- Price alerts table - tracks triggered alerts
CREATE TABLE price_alerts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    instance_type TEXT NOT NULL,
    region TEXT,
    provider TEXT,
    alert_type TEXT NOT NULL,                  -- price_drop, new_instance, arbitrage
    threshold_value REAL,
    current_value REAL NOT NULL,
    previous_value REAL,
    change_percentage REAL,
    alert_message TEXT NOT NULL,
    email_sent BOOLEAN DEFAULT FALSE,
    triggered_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    resolved_at TIMESTAMP,
    status TEXT DEFAULT 'active'               -- active, resolved, suppressed
);

-- Provider registry - tracks which providers we monitor
CREATE TABLE providers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT UNIQUE NOT NULL,                 -- aws, gcp, azure
    display_name TEXT NOT NULL,                -- Amazon Web Services
    api_type TEXT NOT NULL,                    -- api, scraping, hybrid
    base_url TEXT,                             -- base API URL
    rate_limit INTEGER DEFAULT 100,            -- requests per hour
    last_successful_collection TIMESTAMP,
    last_failed_collection TIMESTAMP,
    consecutive_failures INTEGER DEFAULT 0,
    status TEXT DEFAULT 'active',              -- active, disabled, error
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- Instance catalog - discovered instance types and their specs
CREATE TABLE instance_catalog (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    provider TEXT NOT NULL,
    instance_type TEXT NOT NULL,
    family TEXT,                               -- p5, a3, nd-series
    gpu_type TEXT,
    gpu_count REAL,
    gpu_memory TEXT,
    vcpu_count INTEGER,
    ram_gb INTEGER,
    storage_gb INTEGER,
    network_performance TEXT,
    launch_date TEXT,
    deprecation_date TEXT,
    status TEXT DEFAULT 'active',              -- active, deprecated, beta
    last_seen TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(provider, instance_type)
);

-- System metadata for tracking service state
CREATE TABLE system_metadata (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    key TEXT UNIQUE NOT NULL,
    value TEXT NOT NULL,
    description TEXT,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- Market opportunities - calculated arbitrage and optimization opportunities
CREATE TABLE market_opportunities (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    opportunity_type TEXT NOT NULL,            -- arbitrage, spot_savings, new_region
    instance_type TEXT NOT NULL,
    provider_a TEXT,
    region_a TEXT,
    price_a REAL,
    provider_b TEXT,
    region_b TEXT,
    price_b REAL,
    savings_amount REAL,
    savings_percentage REAL,
    confidence_score REAL DEFAULT 1.0,
    expires_at TIMESTAMP,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- Performance indexes for efficient querying
CREATE INDEX idx_pricing_provider_instance ON pricing_history(provider, instance_type);
CREATE INDEX idx_pricing_snapshot_date ON pricing_history(snapshot_date);
CREATE INDEX idx_pricing_collected_at ON pricing_history(collected_at);
CREATE INDEX idx_pricing_region ON pricing_history(region);
CREATE INDEX idx_pricing_model ON pricing_history(pricing_model);
CREATE INDEX idx_pricing_gpu_type ON pricing_history(gpu_type);
CREATE INDEX idx_alerts_status ON price_alerts(status);
CREATE INDEX idx_alerts_triggered ON price_alerts(triggered_at);
CREATE INDEX idx_opportunities_type ON market_opportunities(opportunity_type);
CREATE INDEX idx_opportunities_created ON market_opportunities(created_at);
CREATE INDEX idx_catalog_provider ON instance_catalog(provider);
CREATE INDEX idx_catalog_status ON instance_catalog(status);

-- Initial system metadata
INSERT INTO system_metadata (key, value, description) VALUES 
    ('schema_version', '1.0', 'Database schema version'),
    ('last_full_collection', '', 'Timestamp of last complete price collection'),
    ('collection_interval_hours', '4', 'Hours between price collections'),
    ('alert_email', 'admin@example.com', 'Email address for alerts'),
    ('service_status', 'initializing', 'Current service status');

-- Initial provider registry - All 30 providers currently in use
INSERT INTO providers (name, display_name, api_type, base_url) VALUES 
    -- Phase 1: Major cloud providers (API-based)
    ('aws', 'Amazon Web Services', 'api', 'https://pricing.us-east-1.amazonaws.com/'),
    ('azure', 'Microsoft Azure', 'api', 'https://prices.azure.com/api/retail/prices'),
    ('gcp', 'Google Cloud Platform', 'api', 'https://cloudbilling.googleapis.com/v1/'),
    ('oci', 'Oracle Cloud Infrastructure', 'api', 'https://www.oracle.com/cloud/price-list/'),
    
    -- Phase 2: Tier 2 GPU cloud providers (web scraping + API) 
    ('lambda_labs', 'Lambda Labs', 'hybrid', 'https://cloud.lambdalabs.com/api/v1/'),
    ('coreweave', 'CoreWeave', 'scraping', 'https://www.coreweave.com/pricing'),
    ('runpod', 'RunPod', 'api', 'https://api.runpod.io/'),
    ('paperspace', 'Paperspace', 'api', 'https://api.paperspace.io/'),
    ('vastai', 'Vast.ai', 'api', 'https://console.vast.ai/api/v0/'),
    ('datacrunch', 'DataCrunch', 'scraping', 'https://datacrunch.io/pricing'),
    ('sfcompute', 'SF Compute', 'scraping', 'https://www.sfcompute.com/pricing'),
    ('nebius', 'Nebius', 'scraping', 'https://nebius.ai/pricing'),
    ('primeintellect', 'Prime Intellect', 'scraping', 'https://www.primeintellect.ai/pricing'),
    
    -- Phase 4: CSV alignment providers (complete set)
    ('vultr', 'VULTR', 'scraping', 'https://www.vultr.com/pricing/'),
    ('digitalocean', 'Digital Ocean', 'api', 'https://api.digitalocean.com/v2/'),
    ('crusoe', 'Crusoe Cloud', 'scraping', 'https://crusoe.ai/cloud/pricing'),
    ('scaleway', 'Scaleway', 'api', 'https://api.scaleway.com/'),
    ('ovh', 'OVH Cloud', 'scraping', 'https://www.ovhcloud.com/en/public-cloud/prices/'),
    ('cirrascale', 'Cirrascale', 'scraping', 'https://www.cirrascale.com/pricing'),
    ('hotaisle', 'HotAisle', 'scraping', 'https://hotaisle.xyz/pricing/'),
    ('baseten', 'Baseten', 'api', 'https://api.baseten.co/'),
    ('seeweb', 'Seeweb.it', 'scraping', 'https://www.seeweb.it/en/products/cloud-server-gpu'),
    ('ionstream', 'ionstream.ai', 'scraping', 'https://www.ionstream.ai/'),
    ('fluidstack', 'Fluidstack', 'api', 'https://api.fluidstack.io/'),
    ('modal', 'Modal', 'api', 'https://modal.com/pricing'),
    ('hyperbolic', 'Hyperbolic', 'scraping', 'https://app.hyperbolic.xyz/pricing'),
    ('genesis', 'Genesis Cloud', 'scraping', 'https://www.genesiscloud.com/pricing'),
    ('voltagepark', 'VoltagePark', 'scraping', 'https://www.voltagepark.com/pricing'),
    ('jarvislabs', 'JarvisLabs', 'scraping', 'https://jarvislabs.ai/pricing'),
    ('oblivus', 'Oblivus', 'scraping', 'https://oblivus.com/pricing');

-- Normalized pricing view for consistent per-GPU calculations
-- This view provides standardized price_per_gpu_usd and price_total_usd fields
DROP VIEW IF EXISTS normalized_pricing;
CREATE VIEW normalized_pricing AS
SELECT 
    *,
    -- Get USD price: use price_usd if available, otherwise price for USD currency
    CASE
        WHEN price_usd IS NOT NULL THEN price_usd
        WHEN currency = 'USD' OR currency IS NULL THEN price
        ELSE NULL  -- For non-USD without price_usd conversion
    END as effective_price_usd,
    
    -- Compute price_per_gpu_usd based on price_type using effective USD price
    CASE 
        WHEN price_type = 'per_gpu' THEN
            CASE
                WHEN price_usd IS NOT NULL THEN price_usd
                WHEN currency = 'USD' OR currency IS NULL THEN price
                ELSE NULL
            END
        WHEN gpu_count > 0 THEN
            CASE
                WHEN price_usd IS NOT NULL THEN price_usd / gpu_count
                WHEN currency = 'USD' OR currency IS NULL THEN price / gpu_count
                ELSE NULL
            END
        ELSE
            CASE
                WHEN price_usd IS NOT NULL THEN price_usd
                WHEN currency = 'USD' OR currency IS NULL THEN price
                ELSE NULL
            END
    END as price_per_gpu_usd,
    
    -- Compute price_total_usd based on price_type using effective USD price
    CASE
        WHEN price_type = 'per_gpu' THEN
            CASE
                WHEN price_usd IS NOT NULL THEN price_usd * COALESCE(gpu_count, 1)
                WHEN currency = 'USD' OR currency IS NULL THEN price * COALESCE(gpu_count, 1)
                ELSE NULL
            END
        ELSE
            CASE
                WHEN price_usd IS NOT NULL THEN price_usd
                WHEN currency = 'USD' OR currency IS NULL THEN price
                ELSE NULL
            END
    END as price_total_usd,
    
    -- Determine if this is a reserved/contract pricing
    CASE
        WHEN pricing_model IN ('reserved_1yr', 'reserved_3yr', '3_month', '6_month', '2_year',
                               'reserved', 'capacity_block', 'commitment',
                               'reserved_no_upfront_1yr', 'reserved_no_upfront_3yr',
                               'reserved_partial_upfront_1yr', 'reserved_partial_upfront_3yr',
                               'reserved_all_upfront_1yr', 'reserved_all_upfront_3yr',
                               'cud_1yr', 'cud_3yr', 'sud_1yr', 'sud_3yr',
                               '3_year', 'monthly_contract', 'weekly_contract', 'daily_contract',
                               -- Legacy values (will be migrated)
                               'reserved_3mo', 'reserved_6mo', 'reserved_2yr',
                               'contract_6mo', 'reserved_commitment') THEN 1
        ELSE 0
    END as is_reserved,
    
    -- Normalize pricing model names (maps legacy values to standard)
    CASE
        WHEN pricing_model IN ('on_demand', 'on-demand') THEN 'on_demand'
        WHEN pricing_model IN ('spot', 'spot_instance', 'interruptible') THEN 'spot'
        WHEN pricing_model IN ('reserved_1yr', 'reserved-1yr', '1_year', 'reserved_commitment') THEN 'reserved_1yr'
        WHEN pricing_model IN ('reserved_3yr', 'reserved-3yr', '3_year') THEN 'reserved_3yr'
        WHEN pricing_model IN ('capacity_block', 'capacity_blocks') THEN 'capacity_block'
        WHEN pricing_model IN ('3_month', 'reserved_3mo') THEN '3_month'
        WHEN pricing_model IN ('6_month', '6-month', 'reserved_6mo', 'contract_6mo') THEN '6_month'
        WHEN pricing_model IN ('2_year', '2-year', 'reserved_2yr') THEN '2_year'
        WHEN pricing_model IN ('3_year', '3-year') THEN '3_year'
        -- AWS reserved variations keep their specific names for clarity
        WHEN pricing_model LIKE 'reserved_%upfront%' THEN pricing_model
        -- GCP commitment models
        WHEN pricing_model LIKE 'cud_%' OR pricing_model LIKE 'sud_%' THEN pricing_model
        ELSE pricing_model
    END as normalized_pricing_model,
    
    -- Add date fields for better time series analysis
    DATE(created_at) as collected_at_date,
    DATE(snapshot_date) as snapshot_date_only
FROM pricing_history;
