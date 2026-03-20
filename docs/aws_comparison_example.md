# AWS Pricing Comparison Example

## How AWS Reserved Pricing Comparisons Will Appear in Reports

### Email Report Example

```
GPU Pricing Comparison Report
=============================
Date: August 7, 2025

Comparison Heuristic: AWS No Upfront pricing (no capital commitment required)
────────────────────────────────────────────────────────────────────────────

H100 SXM 8x GPU Instances (1-Year Reserved/Contract)
─────────────────────────────────────────────────────
Provider          Price/Hour    Per-GPU/Hour   vs AWS*     Notes
---------         ----------    ------------   --------    -----
AWS (us-east-1)   $42.50        $5.31          Baseline    *No Upfront option
CoreWeave         $39.20        $4.90          -7.8%       Fixed contract
Lambda Labs       $38.40        $4.80          -9.6%       Reserved capacity
Crusoe            $31.20        $3.90          -26.6%      1yr commitment

* AWS comparison uses No Upfront pricing (no capital commitment required)
  Other options: Partial Upfront ($35.20/hr), All Upfront ($32.80/hr)

────────────────────────────────────────────────────────────────────────────

H100 SXM 8x GPU Instances (3-Year Reserved/Contract)  
─────────────────────────────────────────────────────
Provider          Price/Hour    Per-GPU/Hour   vs AWS*     Notes
---------         ----------    ------------   --------    -----
AWS (us-east-1)   $36.80        $4.60          Baseline    *No Upfront option
CoreWeave         $31.20        $3.90          -15.2%      3yr contract
Crusoe            $23.44        $2.93          -36.3%      3yr commitment

* AWS comparison uses No Upfront pricing (no capital commitment required)
  Other options: Partial Upfront ($26.40/hr), All Upfront ($22.80/hr)
```

### Analysis Report Example

```
Cloud GPU Pricing Analysis
==========================

Methodology
-----------
For fair comparisons between AWS and other cloud providers, we use the following 
heuristics for AWS reserved instance pricing:

• PRIMARY HEURISTIC: No Upfront Payment
  - Rationale: Provides apples-to-apples comparison without capital requirements
  - Used for: Standard price comparisons, TCO analysis without upfront capital

• ALTERNATIVE HEURISTICS (available on request):
  - Best Value: Uses lowest effective hourly rate (typically All Upfront)
  - Weighted Average: Average across all payment options
  - Most Common: No Upfront for 1yr, Partial Upfront for 3yr

Key Findings
------------
When comparing AWS reserved pricing with competitors:

1. Using "No Upfront" heuristic (default):
   - AWS is 15-30% more expensive than specialized GPU clouds
   - Reflects true cost without capital commitment

2. Using "Best Value" heuristic (All Upfront):
   - AWS becomes competitive, within 5-10% of alternatives
   - Requires significant upfront capital investment

3. Regional Variations:
   - AWS reserved prices vary 20-40% across regions
   - Comparison uses primary region (us-east-1) unless specified

Data Quality Note
-----------------
AWS reserved instance pricing includes multiple payment options per instance:
- No Upfront: Highest hourly rate, no capital required
- Partial Upfront: ~20-30% lower hourly rate, moderate capital
- All Upfront: ~30-45% lower hourly rate, full capital upfront

All comparisons clearly indicate which payment option is used for transparency.
```

### Database Query Example

```sql
-- Get comparable AWS prices using No Upfront heuristic
SELECT 
    instance_type,
    region,
    contract_length,
    price as hourly_rate,
    payment_option,
    ROUND(price / gpu_count, 2) as per_gpu_rate
FROM pricing_history
WHERE provider = 'aws'
    AND pricing_model = 'reserved'
    AND payment_option = 'no_upfront'  -- Heuristic: No capital commitment
    AND created_at >= datetime('now', '-1 day')
ORDER BY instance_type, contract_length, region;

-- Note: For different heuristics, change payment_option filter:
-- 'no_upfront' -> No capital required (highest rate)
-- 'partial_upfront' -> Moderate capital (medium rate)  
-- 'all_upfront' -> Full capital upfront (lowest rate)
```

### API Response Example

```json
{
  "comparison": {
    "gpu_type": "H100_SXM",
    "gpu_count": 8,
    "contract_length": "1_year",
    "providers": {
      "aws": {
        "price": 42.50,
        "per_gpu": 5.31,
        "payment_option": "no_upfront",
        "heuristic_note": "No Upfront pricing (no capital commitment)",
        "alternative_prices": {
          "partial_upfront": 35.20,
          "all_upfront": 32.80
        }
      },
      "coreweave": {
        "price": 39.20,
        "per_gpu": 4.90,
        "vs_aws_percent": -7.8,
        "vs_aws_note": "7.8% cheaper than AWS No Upfront"
      }
    },
    "comparison_metadata": {
      "heuristic": "no_upfront",
      "heuristic_description": "AWS No Upfront pricing used for comparison",
      "rationale": "Provides fair comparison without capital requirements"
    }
  }
}
```

## Implementation Notes

1. **Default Behavior**: All comparisons use "No Upfront" unless specified
2. **Transparency**: Every comparison notes which heuristic is used
3. **Flexibility**: Can switch heuristics based on analysis needs
4. **Historical Data**: Old data without payment_option marked as "unknown"
5. **Future Updates**: Can add more heuristics as needed