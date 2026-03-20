# Excluded Collectors Verification Report

**Date**: January 9, 2026
**Purpose**: Verify which excluded collectors could function 100% accurately without fallback data

## Summary

Verified 7 collectors currently excluded from analysis using MCP browser tools to compare collector code against live website data.

| Collector | Can Function 100%? | Live Test Result | Status |
|-----------|-------------------|------------------|--------|
| **SFCompute** | YES | 27 records, H100 $1.35/GPU/hr | WORKING - excluded correctly (low prices skew averages) |
| **Sesterce** | YES | 25 records, B200/H200/H100 | WORKING - collector functional |
| **TogetherAI** | YES | 12 records, H100 $2.20-2.99/hr | WORKING - matches website |
| **Baseten** | PARTIAL | Only 2 records (T4, A10G) | Parser needs update - missing H100, B200, A100, L4 |
| **Paperspace** | REDUNDANT | N/A | DISABLED - acquired by DigitalOcean, DO collector covers it |
| **PrimeIntellect** | NO | N/A | UNFIXABLE - marketplace, no public pricing |
| **IBM Cloud** | NO | N/A | UNFIXABLE - enterprise sales only |

---

## Detailed Findings

### 1. SFCompute - WORKING

**Website**: https://sfcompute.com/prices
**Exclusion Reason**: Extremely low prices ($1.35-1.70/GPU/hr H100) skew market averages

**Live Pricing (verified Jan 9, 2026):**
- H100: $1.35-1.70/GPU/hr depending on duration/cluster size
- Pricing table shows 8/16/32/64/128/256 GPU configurations
- Durations: 1 hour, 1 day, 1 week, 1 month

**Test Result**: 27 records collected successfully. Prices match website.

**Conclusion**: Collector works correctly. Exclusion is appropriate (low prices would skew market averages).

---

### 2. Sesterce - WORKING

**Website**: https://cloud.sesterce.com
**Exclusion Reason**: Data quality concerns

**Live Pricing (verified Jan 9, 2026):**
- B300: $5.67/GPU/hr (288GB) - NEW GPU type
- B200: $4.61/GPU/hr (192GB), 8x=$36.92/h
- H200: $2.48/GPU/hr (141GB), 8x=$19.80/h
- H100: $2.09/GPU/hr (80GB), 8x=$17.16/h
- A100_80G: $1.32/GPU/hr
- L40S: $0.81/GPU/hr
- RTX5090: $0.71/GPU/hr - NEW GPU type
- 25+ GPU types total

**Test Result**: 25 records collected. B200, H200, H100 all captured correctly.

**Conclusion**: Collector works correctly. May want to re-evaluate exclusion reason - data quality appears fine.

---

### 3. TogetherAI - WORKING

**Website**: https://www.together.ai/pricing
**Exclusion Reason**: Data quality concerns

**Live Pricing (verified Jan 9, 2026):**

*Instant Clusters (self-service):*
- H100 SXM: $2.20-2.99/GPU/hr (weekly/daily/hourly)
- H200: $3.15-3.79/GPU/hr
- B200: $4.50-5.50/GPU/hr

*Reserved Clusters:*
- H100: from $1.75/GPU/hr
- H200: from $2.09/GPU/hr
- A100: from $1.30/GPU/hr

*Dedicated Endpoints:*
- H200: $4.99/hr
- H100: $3.36/hr
- A100 SXM 80GB: $2.56/hr
- L40S: $2.10/hr

**Test Result**: 12 records collected. H100_SXM $2.20-2.99/hr matches website perfectly.

**Conclusion**: Collector works correctly.

---

### 4. Baseten - PARTIAL

**Website**: https://www.baseten.co/pricing/
**Exclusion Reason**: Was marked as 100% hardcoded fallback data

**Live Pricing (verified Jan 9, 2026):**
- T4: $0.63/hr (16 GiB)
- L4: $0.85/hr (24 GiB)
- A10G: $1.21/hr (24 GiB)
- A100: $4.00/hr (80 GiB)
- H100 MIG: $3.75/hr (40 GiB)
- H100: $6.50/hr (80 GiB)
- B200: $9.98/hr (180 GiB)

**Test Result**: Only 2 records collected (T4 @ $0.63/hr, A10G @ $1.21/hr). Missing H100, B200, A100, L4.

**Conclusion**: Collector partially works but embedded JSON parser is not extracting all GPU types. Would need parser update for full coverage.

---

### 5. Paperspace - DISABLED (Redundant)

**Website**: https://www.paperspace.com/pricing
**Status**: DISABLED as of Jan 9, 2026

**Findings:**
- Paperspace was acquired by DigitalOcean
- Old Paperspace URLs redirect to DigitalOcean
- Old docs (docs.paperspace.com) return 404
- Collector targets old infrastructure (A100-80GB, A6000, V100, etc.)

**DigitalOcean collector already exists and is working:**
- `digitalocean` collector: ENABLED, INCLUDED in analysis
- GPUs: H100, H200, MI300X, MI325X
- Fixed Dec 15, 2025, re-verified Jan 8, 2026

**DigitalOcean GPU Pricing (live Jan 9, 2026):**
- H100: $3.39/GPU/hr on-demand, $1.99 reserved
- H200: $3.44/GPU/hr on-demand
- MI300X: $1.99/GPU/hr on-demand, $1.49 reserved
- MI325X: $1.69/GPU/hr reserved
- L40S: $1.57/GPU/hr

**Conclusion**: Paperspace collector is redundant. DigitalOcean collector covers this provider. Disabled in `config/collector_status.py`.

---

### 6. PrimeIntellect - UNFIXABLE

**Website**: https://www.primeintellect.ai
**Exclusion Reason**: Volatile pricing data ($0.25 to $2.40 H100 spot)

**Findings:**
- PrimeIntellect is a GPU marketplace/aggregator
- "Compare GPU prices and availability across all clouds"
- "Get quotes from 50+ datacenters within 24 hours"
- No public pricing - requires login to see dynamic prices
- Prices vary based on supply/demand across providers

**Conclusion**: CANNOT FIX - no public pricing to scrape. The volatile pricing is inherent to their marketplace model.

---

### 7. IBM Cloud - UNFIXABLE

**Website**: https://cloud.ibm.com/catalog
**Exclusion Reason**: 100% hardcoded data

**Findings:**
- IBM Cloud offers GPUs: H200, A100, L40s, Intel Gaudi 3, AMD MI300X
- NO public pricing on website
- "Contact sales" for pricing
- Enterprise custom pricing model
- Collector code (lines 43-152) returns only hardcoded configs, zero HTTP requests

**Conclusion**: CANNOT FIX - IBM does not publish GPU pricing publicly. Would require API access or enterprise agreement.

---

## Changes Made

1. **Disabled Paperspace collector** in `config/collector_status.py`
   - Status: ENABLED → DISABLED
   - Reason: Redundant - acquired by DigitalOcean, DO collector already covers this provider

---

## Recommendations

### Collectors That Work (keep excluded for stated reasons):
1. **SFCompute** - Works, excluded correctly (low prices skew averages)
2. **Sesterce** - Works, consider re-evaluating exclusion reason
3. **TogetherAI** - Works, consider re-evaluating exclusion reason

### Collectors That Need Work (low priority since excluded):
4. **Baseten** - Parser needs update to capture all GPU types

### Collectors That Cannot Be Fixed:
5. **PrimeIntellect** - Marketplace with no public pricing
6. **IBM Cloud** - Enterprise sales only, no public pricing

### Collectors Disabled:
7. **Paperspace** - Redundant, covered by DigitalOcean collector

---

## Verification Commands

```bash
# Test individual collectors
cd /opt/gpu-pricing-tracker
source /opt/gpu-pricing-tracker/venv/bin/activate

# Test SFCompute
python3 -c "from core.collectors.sfcompute_collector import SFComputeCollector; c = SFComputeCollector(); print(c.collect_pricing_data())"

# Test Sesterce
python3 -c "from core.collectors.sesterce_collector import collect_sesterce_pricing; print(collect_sesterce_pricing())"

# Test TogetherAI
python3 -c "from core.collectors.togetherai_collector import collect_togetherai_pricing; print(collect_togetherai_pricing())"

# Test Baseten
python3 -c "from core.collectors.baseten_collector import collect_baseten_pricing; print(collect_baseten_pricing())"
```
