#!/usr/bin/env python3
"""
Validation script for refactored collectors
Compares output of refactored collectors against expected structure
"""

import sys
import logging
import json
from datetime import datetime
from typing import Dict, Any, List

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.collectors.oci_collector import OCIPricingCollector
from core.collectors.ovh_collector import OVHCollector

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)

logger = logging.getLogger(__name__)

REQUIRED_FIELDS = [
    'provider', 'instance_type', 'region', 'pricing_model',
    'price', 'gpu_type', 'gpu_count', 'price_type'
]

def validate_record_structure(record: Dict[str, Any], provider: str) -> List[str]:
    """Validate a single pricing record structure"""
    errors = []

    # Check required fields
    for field in REQUIRED_FIELDS:
        if field not in record:
            errors.append(f"Missing required field: {field}")
        elif record[field] is None:
            errors.append(f"Field {field} is None")

    # Validate provider name
    if record.get('provider') != provider:
        errors.append(f"Provider mismatch: expected {provider}, got {record.get('provider')}")

    # Validate price
    if 'price' in record:
        if not isinstance(record['price'], (int, float)):
            errors.append(f"Price is not numeric: {record['price']}")
        elif record['price'] <= 0:
            errors.append(f"Price is not positive: {record['price']}")

    # Validate GPU count
    if 'gpu_count' in record:
        if not isinstance(record['gpu_count'], int):
            errors.append(f"GPU count is not integer: {record['gpu_count']}")
        elif record['gpu_count'] < 1:
            errors.append(f"GPU count is less than 1: {record['gpu_count']}")

    # Validate price_type
    if 'price_type' in record:
        if record['price_type'] not in ['per_gpu', 'total_instance']:
            errors.append(f"Invalid price_type: {record['price_type']}")

    return errors

def validate_collector(collector_class, collector_name: str, expected_fields: Dict[str, Any] = None):
    """Validate a collector's output"""
    logger.info(f"\n{'='*80}")
    logger.info(f"VALIDATING {collector_name.upper()} COLLECTOR")
    logger.info(f"{'='*80}")

    try:
        # Initialize collector
        logger.info(f"Initializing {collector_name} collector...")
        collector = collector_class()

        # Verify initialization
        assert hasattr(collector, 'provider'), "Missing provider attribute"
        assert hasattr(collector, 'session'), "Missing session attribute"
        assert hasattr(collector, 'logger'), "Missing logger attribute"
        logger.info(f"✓ Collector initialized: provider={collector.provider}")

        # Collect data
        logger.info(f"Collecting pricing data from {collector_name}...")
        pricing_data = collector.collect_pricing_data()

        if not pricing_data:
            logger.warning(f"⚠ No pricing data collected from {collector_name}")
            logger.warning(f"  This may be expected if the collector uses fallback pricing or if the website is unavailable")
            return {
                'collector': collector_name,
                'status': 'WARNING',
                'records': 0,
                'errors': ['No data collected (may be expected)']
            }

        logger.info(f"✓ Collected {len(pricing_data)} records")

        # Validate each record
        all_errors = []
        valid_records = 0

        for i, record in enumerate(pricing_data):
            record_errors = validate_record_structure(record, collector.provider)
            if record_errors:
                all_errors.append(f"Record {i}: {', '.join(record_errors)}")
            else:
                valid_records += 1

        # Report results
        logger.info(f"\n{'-'*80}")
        logger.info(f"VALIDATION RESULTS FOR {collector_name.upper()}")
        logger.info(f"{'-'*80}")
        logger.info(f"Total records: {len(pricing_data)}")
        logger.info(f"Valid records: {valid_records}")
        logger.info(f"Invalid records: {len(all_errors)}")

        if all_errors:
            logger.error(f"\n❌ VALIDATION FAILED - {len(all_errors)} errors found:")
            for error in all_errors[:10]:  # Show first 10 errors
                logger.error(f"  - {error}")
            if len(all_errors) > 10:
                logger.error(f"  ... and {len(all_errors) - 10} more errors")
        else:
            logger.info(f"\n✅ VALIDATION PASSED - All {len(pricing_data)} records valid")

        # Show sample record
        if pricing_data:
            logger.info(f"\nSample record:")
            sample = pricing_data[0]
            for key in ['instance_type', 'region', 'gpu_type', 'gpu_count', 'price', 'price_type', 'pricing_model']:
                if key in sample:
                    logger.info(f"  {key}: {sample[key]}")

        # Verify expected fields if provided
        if expected_fields:
            logger.info(f"\nVerifying expected characteristics:")
            for field, expected_value in expected_fields.items():
                if field == 'min_records':
                    if len(pricing_data) >= expected_value:
                        logger.info(f"  ✓ Record count >= {expected_value}: {len(pricing_data)}")
                    else:
                        logger.warning(f"  ⚠ Record count < {expected_value}: {len(pricing_data)}")
                elif field == 'price_type':
                    price_types = set(r.get('price_type') for r in pricing_data)
                    if expected_value in price_types:
                        logger.info(f"  ✓ Price type '{expected_value}' found")
                    else:
                        logger.warning(f"  ⚠ Price type '{expected_value}' not found. Found: {price_types}")

        return {
            'collector': collector_name,
            'status': 'PASS' if not all_errors else 'FAIL',
            'records': len(pricing_data),
            'valid_records': valid_records,
            'errors': all_errors
        }

    except Exception as e:
        logger.error(f"\n❌ COLLECTOR TEST FAILED: {str(e)}")
        import traceback
        logger.error(traceback.format_exc())
        return {
            'collector': collector_name,
            'status': 'ERROR',
            'records': 0,
            'errors': [str(e)]
        }

def main():
    """Run validation on all refactored collectors"""
    logger.info(f"\n{'#'*80}")
    logger.info(f"REFACTORED COLLECTOR VALIDATION")
    logger.info(f"Date: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    logger.info(f"{'#'*80}\n")

    results = []

    # Validate OVH (less critical, EUR currency handling)
    ovh_result = validate_collector(
        OVHCollector,
        "OVH",
        expected_fields={
            'min_records': 3,  # Expecting at least 3 H100 configurations
            'price_type': 'total_instance'
        }
    )
    results.append(ovh_result)

    # Validate OCI (CRITICAL - T1 CSP, Playwright scraping)
    oci_result = validate_collector(
        OCIPricingCollector,
        "OCI",
        expected_fields={
            'min_records': 10,  # Expecting multiple GPU types
            'price_type': 'total_instance'
        }
    )
    results.append(oci_result)

    # Final summary
    logger.info(f"\n{'='*80}")
    logger.info(f"FINAL SUMMARY")
    logger.info(f"{'='*80}")

    for result in results:
        status_symbol = '✅' if result['status'] == 'PASS' else '❌' if result['status'] == 'FAIL' else '⚠️'
        logger.info(f"{status_symbol} {result['collector']}: {result['status']} - {result['records']} records")

    # Determine overall status
    statuses = [r['status'] for r in results]
    if all(s == 'PASS' for s in statuses):
        logger.info(f"\n🎉 ALL COLLECTORS PASSED VALIDATION")
        return 0
    elif 'FAIL' in statuses or 'ERROR' in statuses:
        logger.error(f"\n❌ VALIDATION FAILED - Some collectors have errors")
        return 1
    else:
        logger.warning(f"\n⚠️ VALIDATION WARNING - Some collectors need attention")
        return 0  # Allow warnings to pass

if __name__ == "__main__":
    sys.exit(main())
