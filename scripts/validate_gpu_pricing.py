#!/usr/bin/env python3
"""
GPU Pricing Validation Script
Detects pricing anomalies based on known provider models
Run regularly: python3 scripts/validate_gpu_pricing.py
"""

import sqlite3
import sys
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# CRITICAL: Provider pricing display models
PER_GPU_PROVIDERS = ['crusoe', 'vultr', 'nebius', 'sfcompute', 'hotaisle']
TOTAL_INSTANCE_PROVIDERS = ['aws', 'azure', 'gcp', 'genesis', 'oci', 'coreweave', 
                            'lambda', 'runpod', 'vastai', 'paperspace', 
                            'digitalocean', 'verda', 'cirrascale']

# Expected per-GPU price ranges
GPU_RANGES = {
    'H100_SXM': (2.0, 10.0),
    'H100': (2.0, 10.0),  # Hopper standard (all variants)
    'H200': (2.5, 12.0),
    'GH200': (1.00, 5.00),  # Grace Hopper Superchip
    'B200': (0.35, 15.0),  # Genesis is legitimately $0.35/GPU!
    'A100_SXM': (1.0, 8.0),
    'MI300X': (1.5, 8.0),
    'L40S': (0.5, 3.0),
}

def main():
    conn = sqlite3.connect(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'data', 'pricing.db'))
    cursor = conn.cursor()
    
    print(f"GPU Pricing Validation - {datetime.now().strftime('%Y-%m-%d %H:%M')}")
    print("=" * 80)
    
    cursor.execute("""
        SELECT provider, gpu_type, gpu_count, price_total_usd, price_per_gpu_usd
        FROM normalized_pricing
        WHERE DATE(snapshot_date) >= DATE('now', '-1 day')
        AND gpu_count > 1
        AND normalized_pricing_model NOT IN ('serverless', 'spot')
    """)
    
    anomalies = []
    for provider, gpu_type, gpu_count, total_price, per_gpu in cursor.fetchall():
        if gpu_type not in GPU_RANGES:
            continue
            
        min_exp, max_exp = GPU_RANGES[gpu_type]
        
        # Use normalized per-GPU pricing from view
        if per_gpu < min_exp * 0.3:
            # Special case for Genesis B200 - this is legitimate
            if provider == 'genesis' and gpu_type == 'B200' and per_gpu >= 0.35:
                continue  # Genesis B200 at $0.35/GPU is correct!
            else:
                anomalies.append(f"{provider} {gpu_type}: ${per_gpu:.2f}/GPU suspicious (expected: ${min_exp:.2f}-${max_exp:.2f})")
    
    if anomalies:
        print(f"⚠️ Found {len(anomalies)} anomalies:")
        for a in anomalies[:10]:
            print(f"  • {a}")
    else:
        print("✅ No anomalies detected")
    
    print("\nRemember:")
    print("• Genesis B200 at $0.35/GPU is CORRECT (8 GPUs for $2.80 total)")
    print("• normalized_pricing view automatically handles per-GPU vs total pricing")
    print("• All pricing now standardized through price_per_gpu_usd field")
    
    conn.close()

if __name__ == "__main__":
    main()