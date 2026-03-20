-- Standard Per-GPU Price Calculation Examples
-- These SQL queries demonstrate the standard formula for per-GPU pricing

-- Get per-GPU prices for all records
SELECT 
    provider,
    instance_type,
    region,
    gpu_type,
    gpu_count,
    price as original_price,
    price_type,
    CASE 
        WHEN price_type='per_gpu' THEN price 
        WHEN gpu_count > 0 THEN price / gpu_count 
        ELSE price 
    END as price_per_gpu_usd
FROM pricing_history 
ORDER BY price_per_gpu_usd;

-- Get total instance prices for all records  
SELECT 
    provider,
    instance_type,
    region,
    gpu_type,
    gpu_count,
    price as original_price,
    price_type,
    CASE 
        WHEN price_type='total_instance' THEN price 
        WHEN gpu_count > 0 THEN price * gpu_count 
        ELSE price 
    END as price_total_usd
FROM pricing_history 
ORDER BY price_total_usd;

-- Compare providers by per-GPU pricing for H100
SELECT 
    provider,
    instance_type,
    region,
    pricing_model,
    gpu_count,
    price as original_price,
    price_type,
    CASE 
        WHEN price_type='per_gpu' THEN price 
        WHEN gpu_count > 0 THEN price / gpu_count 
        ELSE price 
    END as price_per_gpu_usd,
    CASE 
        WHEN price_type='total_instance' THEN price 
        WHEN gpu_count > 0 THEN price * gpu_count 
        ELSE price 
    END as price_total_usd
FROM pricing_history 
WHERE gpu_type LIKE '%H100%'
    AND pricing_model = 'on_demand'
ORDER BY price_per_gpu_usd ASC;

-- Find arbitrage opportunities (same GPU type, different per-GPU prices)
SELECT 
    a.provider as provider_a,
    a.instance_type as instance_a,
    a.region as region_a,
    CASE 
        WHEN a.price_type='per_gpu' THEN a.price 
        WHEN a.gpu_count > 0 THEN a.price / a.gpu_count 
        ELSE a.price 
    END as price_a_per_gpu,
    b.provider as provider_b,
    b.instance_type as instance_b,
    b.region as region_b,
    CASE 
        WHEN b.price_type='per_gpu' THEN b.price 
        WHEN b.gpu_count > 0 THEN b.price / b.gpu_count 
        ELSE b.price 
    END as price_b_per_gpu,
    ROUND(
        ((CASE WHEN b.price_type='per_gpu' THEN b.price WHEN b.gpu_count > 0 THEN b.price / b.gpu_count ELSE b.price END) - 
         (CASE WHEN a.price_type='per_gpu' THEN a.price WHEN a.gpu_count > 0 THEN a.price / a.gpu_count ELSE a.price END)) / 
        (CASE WHEN a.price_type='per_gpu' THEN a.price WHEN a.gpu_count > 0 THEN a.price / a.gpu_count ELSE a.price END) * 100, 2
    ) as price_diff_percent
FROM pricing_history a
JOIN pricing_history b ON a.gpu_type = b.gpu_type 
    AND a.pricing_model = b.pricing_model
    AND a.provider != b.provider
WHERE a.gpu_type LIKE '%H100%'
    AND a.pricing_model = 'on_demand'
    AND CASE WHEN a.price_type='per_gpu' THEN a.price WHEN a.gpu_count > 0 THEN a.price / a.gpu_count ELSE a.price END > 0
    AND CASE WHEN b.price_type='per_gpu' THEN b.price WHEN b.gpu_count > 0 THEN b.price / b.gpu_count ELSE b.price END > 0
    AND ABS(
        (CASE WHEN b.price_type='per_gpu' THEN b.price WHEN b.gpu_count > 0 THEN b.price / b.gpu_count ELSE b.price END) - 
        (CASE WHEN a.price_type='per_gpu' THEN a.price WHEN a.gpu_count > 0 THEN a.price / a.gpu_count ELSE a.price END)
    ) > 1.0  -- Difference > $1/hour per GPU
ORDER BY price_diff_percent DESC;

-- Provider statistics with normalized pricing
SELECT 
    provider,
    COUNT(*) as total_instances,
    COUNT(DISTINCT gpu_type) as gpu_types_offered,
    MIN(CASE WHEN price_type='per_gpu' THEN price WHEN gpu_count > 0 THEN price / gpu_count ELSE price END) as min_per_gpu_price,
    MAX(CASE WHEN price_type='per_gpu' THEN price WHEN gpu_count > 0 THEN price / gpu_count ELSE price END) as max_per_gpu_price,
    AVG(CASE WHEN price_type='per_gpu' THEN price WHEN gpu_count > 0 THEN price / gpu_count ELSE price END) as avg_per_gpu_price,
    MIN(CASE WHEN price_type='total_instance' THEN price WHEN gpu_count > 0 THEN price * gpu_count ELSE price END) as min_total_price,
    MAX(CASE WHEN price_type='total_instance' THEN price WHEN gpu_count > 0 THEN price * gpu_count ELSE price END) as max_total_price,
    AVG(CASE WHEN price_type='total_instance' THEN price WHEN gpu_count > 0 THEN price * gpu_count ELSE price END) as avg_total_price
FROM pricing_history 
WHERE pricing_model = 'on_demand'
    AND gpu_count > 0
GROUP BY provider
ORDER BY avg_per_gpu_price ASC;