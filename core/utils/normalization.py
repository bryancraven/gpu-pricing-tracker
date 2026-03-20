#!/usr/bin/env python3
"""
Price Normalization Utilities for GPU Pricing Tracker

This module provides standardized price calculations and normalization functions
to ensure consistent handling of per-GPU vs total instance pricing across all collectors.

Key functions:
- normalize_price_fields: Computes price_total_usd and price_per_gpu_usd
- get_per_gpu_price_sql: Standard SQL formula for per-GPU calculations
- standardize_price_record: Full record normalization with validation
"""

import logging
from typing import Dict, Any, Optional, Union, List
from datetime import datetime

logger = logging.getLogger(__name__)

# Standard per-GPU calculation formula used across the system
PER_GPU_PRICE_SQL = """
CASE 
    WHEN price_type='per_gpu' THEN price 
    WHEN gpu_count > 0 THEN price / gpu_count 
    ELSE price 
END
"""

# Standard total instance calculation formula
TOTAL_INSTANCE_PRICE_SQL = """
CASE 
    WHEN price_type='total_instance' THEN price 
    WHEN gpu_count > 0 THEN price * gpu_count 
    ELSE price 
END
"""

def normalize_price_fields(record: Dict[str, Any]) -> Dict[str, Any]:
    """
    Normalize price fields in a pricing record.
    
    Computes and adds:
    - price_total_usd: Total instance price in USD
    - price_per_gpu_usd: Per-GPU price in USD
    - Validates and sets canonical price_type
    
    Args:
        record: Pricing record dictionary with price, gpu_count, price_type fields
        
    Returns:
        Updated record with normalized price fields
        
    Raises:
        ValueError: If required fields are missing or invalid
    """
    # Validate required fields
    required_fields = ['price', 'gpu_count', 'currency']
    for field in required_fields:
        if field not in record:
            raise ValueError(f"Missing required field: {field}")
    
    price = record['price']
    gpu_count = record.get('gpu_count', 1)
    currency = record.get('currency', 'USD')
    price_type = record.get('price_type', 'total_instance')
    
    # Validate inputs
    if not isinstance(price, (int, float)) or price <= 0:
        raise ValueError(f"Invalid price: {price}")
    
    if not isinstance(gpu_count, (int, float)) or gpu_count <= 0:
        raise ValueError(f"Invalid GPU count: {gpu_count}")
    
    # Convert to USD if needed (basic implementation)
    price_usd = convert_to_usd(price, currency)
    
    # Calculate normalized prices based on price_type
    if price_type == 'per_gpu':
        price_per_gpu_usd = price_usd
        price_total_usd = price_usd * gpu_count
    elif price_type == 'total_instance':
        price_total_usd = price_usd
        price_per_gpu_usd = price_usd / gpu_count if gpu_count > 0 else price_usd
    else:
        # Default to total_instance if unknown
        logger.warning(f"Unknown price_type '{price_type}', defaulting to total_instance")
        price_type = 'total_instance'
        price_total_usd = price_usd
        price_per_gpu_usd = price_usd / gpu_count if gpu_count > 0 else price_usd
    
    # Update record with computed fields
    record.update({
        'price_type': price_type,
        'price_usd': price_usd,  # Keep original normalized price
        'price_total_usd': price_total_usd,
        'price_per_gpu_usd': price_per_gpu_usd,
        'currency': 'USD'  # After conversion
    })
    
    return record

def get_per_gpu_price_sql() -> str:
    """
    Returns the standard SQL formula for calculating per-GPU price.
    
    This formula should be used consistently across all database queries
    and reports that need per-GPU pricing calculations.
    
    Returns:
        SQL expression string for per-GPU price calculation
    """
    return PER_GPU_PRICE_SQL.strip()

def get_total_instance_price_sql() -> str:
    """
    Returns the standard SQL formula for calculating total instance price.
    
    Returns:
        SQL expression string for total instance price calculation
    """
    return TOTAL_INSTANCE_PRICE_SQL.strip()

def convert_to_usd(price: float, currency: str) -> float:
    """
    Convert price from given currency to USD.
    
    Currently supports basic conversion. In the future, this could
    integrate with real-time exchange rate APIs.
    
    Args:
        price: Price amount
        currency: Source currency code (USD, EUR, GBP, etc.)
        
    Returns:
        Price converted to USD
    """
    # For now, assume most providers quote in USD
    if currency.upper() == 'USD':
        return price
    
    # Basic conversion rates (could be enhanced with live rates)
    conversion_rates = {
        'EUR': 1.10,  # 1 EUR = 1.10 USD (approximate)
        'GBP': 1.25,  # 1 GBP = 1.25 USD (approximate)  
        'CAD': 0.74,  # 1 CAD = 0.74 USD (approximate)
        'JPY': 0.0067,  # 1 JPY = 0.0067 USD (approximate)
    }
    
    rate = conversion_rates.get(currency.upper())
    if rate:
        converted = price * rate
        logger.debug(f"Converted {price} {currency} to {converted:.4f} USD")
        return converted
    else:
        logger.warning(f"Unknown currency '{currency}', treating as USD")
        return price

def standardize_price_record(record: Dict[str, Any]) -> Dict[str, Any]:
    """
    Perform complete price record standardization including:
    - Price field normalization
    - Unit standardization  
    - Field validation
    - Missing field defaults
    
    Args:
        record: Raw pricing record from collector
        
    Returns:
        Fully standardized pricing record
        
    Raises:
        ValueError: If record cannot be standardized
    """
    # Set defaults for missing fields
    defaults = {
        'currency': 'USD',
        'unit': 'hour',
        'price_type': 'total_instance',
        'snapshot_date': datetime.now().isoformat(),
        'availability_zone': None,
        'contract_length': None,
        'gpu_memory': None,
        'vcpu_count': None,
        'ram_gb': None,
        'storage_gb': None,
        'network_performance': None
    }
    
    # Apply defaults for missing fields
    for key, default_value in defaults.items():
        if key not in record or record[key] is None:
            record[key] = default_value
    
    # Validate required fields
    required_fields = [
        'provider', 'instance_type', 'region', 'pricing_model',
        'price', 'gpu_type', 'gpu_count'
    ]
    
    for field in required_fields:
        if field not in record or record[field] is None:
            raise ValueError(f"Missing required field: {field}")
    
    # Normalize pricing fields
    record = normalize_price_fields(record)
    
    # Standardize unit field
    record['unit'] = standardize_unit(record.get('unit', 'hour'))
    
    # Validate price ranges
    validate_price_ranges(record)
    
    # Normalize pricing model
    record['pricing_model'] = normalize_pricing_model(record['pricing_model'])
    
    return record

def standardize_unit(unit: str) -> str:
    """
    Standardize pricing unit naming.
    
    Args:
        unit: Raw unit string
        
    Returns:
        Standardized unit string
    """
    unit = unit.lower().strip()
    
    # Standard mappings
    unit_mappings = {
        'hour': 'hour',
        'hr': 'hour',
        'h': 'hour',
        '1 hour': 'hour',
        'per hour': 'hour',
        '/hour': 'hour',
        '/hr': 'hour',
        'minute': 'minute',
        'min': 'minute',
        'second': 'second',
        'sec': 'second',
        'gpu hour': 'gpu_hour',
        'gpu-hour': 'gpu_hour',
        'chip hour': 'chip_hour',
        'chip-hour': 'chip_hour'
    }
    
    return unit_mappings.get(unit, 'hour')  # Default to hour

def normalize_pricing_model(pricing_model: str) -> str:
    """
    Normalize pricing model naming for consistency.
    
    Args:
        pricing_model: Raw pricing model string
        
    Returns:
        Standardized pricing model string
    """
    model = pricing_model.lower().strip()
    
    # Standard mappings
    mappings = {
        'on-demand': 'on_demand',
        'ondemand': 'on_demand',
        'on demand': 'on_demand',
        'spot': 'spot',
        'preemptible': 'spot',  # GCP terminology
        'reserved': 'reserved_1yr',
        'reserved-1yr': 'reserved_1yr',
        'reserved-3yr': 'reserved_3yr',
        '1yr': 'reserved_1yr',
        '3yr': 'reserved_3yr',
        '6month': '6_month',
        '6-month': '6_month',
        '2year': '2_year',
        '2-year': '2_year',
        'prepaid': 'reserved_1yr',
        'contract': 'reserved_1yr',
        'monthly': 'monthly',
        'hourly': 'on_demand',
        'pay-as-you-go': 'on_demand'
    }
    
    return mappings.get(model, model)

def validate_price_ranges(record: Dict[str, Any]) -> None:
    """
    Validate that prices are within reasonable ranges.
    
    Args:
        record: Pricing record to validate
        
    Raises:
        ValueError: If prices are outside reasonable ranges
    """
    price_total = record.get('price_total_usd', 0)
    price_per_gpu = record.get('price_per_gpu_usd', 0)
    gpu_count = record.get('gpu_count', 1)
    
    # Maximum thresholds (per hour)
    MAX_TOTAL_PRICE = 500.0  # $500/hour total instance
    MAX_PER_GPU_PRICE = 100.0  # $100/hour per GPU
    MIN_PRICE = 0.001  # $0.001/hour minimum
    
    # Validate total price
    if price_total > MAX_TOTAL_PRICE:
        raise ValueError(
            f"Total price ${price_total:.2f}/hour exceeds maximum ${MAX_TOTAL_PRICE}/hour"
        )
    
    if price_total < MIN_PRICE:
        raise ValueError(
            f"Total price ${price_total:.6f}/hour below minimum ${MIN_PRICE}/hour"
        )
    
    # Validate per-GPU price
    if price_per_gpu > MAX_PER_GPU_PRICE:
        raise ValueError(
            f"Per-GPU price ${price_per_gpu:.2f}/hour exceeds maximum ${MAX_PER_GPU_PRICE}/hour"
        )
    
    if price_per_gpu < MIN_PRICE:
        raise ValueError(
            f"Per-GPU price ${price_per_gpu:.6f}/hour below minimum ${MIN_PRICE}/hour"
        )
    
    # Sanity check: total should equal per_gpu * count (within tolerance)
    expected_total = price_per_gpu * gpu_count
    tolerance = 0.01  # 1% tolerance for rounding
    
    if abs(price_total - expected_total) > (expected_total * tolerance):
        logger.warning(
            f"Price calculation mismatch: total=${price_total:.4f}, "
            f"per_gpu=${price_per_gpu:.4f} * {gpu_count} = ${expected_total:.4f}"
        )

def create_pricing_summary(records: List[Dict[str, Any]]) -> Dict[str, Any]:
    """
    Create a summary of pricing data for reporting.
    
    Args:
        records: List of normalized pricing records
        
    Returns:
        Summary statistics dictionary
    """
    if not records:
        return {
            'total_records': 0,
            'providers': [],
            'gpu_types': [],
            'price_range': {'min': 0, 'max': 0, 'avg': 0}
        }
    
    providers = set()
    gpu_types = set()
    total_prices = []
    per_gpu_prices = []
    
    for record in records:
        providers.add(record.get('provider'))
        gpu_types.add(record.get('gpu_type'))
        
        if 'price_total_usd' in record:
            total_prices.append(record['price_total_usd'])
        if 'price_per_gpu_usd' in record:
            per_gpu_prices.append(record['price_per_gpu_usd'])
    
    return {
        'total_records': len(records),
        'providers': sorted(list(providers)),
        'gpu_types': sorted(list(gpu_types)),
        'total_price_range': {
            'min': min(total_prices) if total_prices else 0,
            'max': max(total_prices) if total_prices else 0,
            'avg': sum(total_prices) / len(total_prices) if total_prices else 0
        },
        'per_gpu_price_range': {
            'min': min(per_gpu_prices) if per_gpu_prices else 0,
            'max': max(per_gpu_prices) if per_gpu_prices else 0,
            'avg': sum(per_gpu_prices) / len(per_gpu_prices) if per_gpu_prices else 0
        }
    }

# Example usage and testing functions
def test_normalization():
    """Test the normalization functions with sample data."""
    
    # Test per-GPU pricing (Crusoe style)
    per_gpu_record = {
        'provider': 'crusoe',
        'instance_type': 'h100-8x',
        'region': 'us-east1-a',
        'pricing_model': 'on_demand',
        'price': 2.50,  # $2.50 per GPU
        'gpu_type': 'H100_SXM',
        'gpu_count': 8,
        'currency': 'USD',
        'price_type': 'per_gpu'
    }
    
    # Test total instance pricing (AWS style)
    total_instance_record = {
        'provider': 'aws',
        'instance_type': 'p5.48xlarge',
        'region': 'us-east-1',
        'pricing_model': 'on_demand',
        'price': 98.32,  # $98.32 total instance
        'gpu_type': 'H100_SXM',
        'gpu_count': 8,
        'currency': 'USD',
        'price_type': 'total_instance'
    }
    
    print("Testing per-GPU pricing normalization:")
    normalized_per_gpu = normalize_price_fields(per_gpu_record.copy())
    print(f"  Original: ${per_gpu_record['price']}/GPU * {per_gpu_record['gpu_count']} GPUs")
    print(f"  Total: ${normalized_per_gpu['price_total_usd']:.2f}/hour")
    print(f"  Per-GPU: ${normalized_per_gpu['price_per_gpu_usd']:.2f}/hour")
    
    print("\nTesting total instance pricing normalization:")
    normalized_total = normalize_price_fields(total_instance_record.copy())
    print(f"  Original: ${total_instance_record['price']}/instance with {total_instance_record['gpu_count']} GPUs")
    print(f"  Total: ${normalized_total['price_total_usd']:.2f}/hour")
    print(f"  Per-GPU: ${normalized_total['price_per_gpu_usd']:.2f}/hour")
    
    print(f"\nStandard per-GPU SQL formula:\n{get_per_gpu_price_sql()}")
    print(f"\nStandard total instance SQL formula:\n{get_total_instance_price_sql()}")

if __name__ == "__main__":
    test_normalization()