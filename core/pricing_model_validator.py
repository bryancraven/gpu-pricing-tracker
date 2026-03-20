#!/usr/bin/env python3
"""
Pricing Model Validator - Ensures new data conforms to standardized pricing models
"""

import logging
from typing import List, Dict, Any, Optional

logger = logging.getLogger(__name__)

class PricingModelValidator:
    """Validates and standardizes pricing model data before database insertion"""
    
    # Standard pricing models
    STANDARD_PRICING_MODELS = {
        'on_demand', 'spot', 'reserved_1yr', 'reserved_3yr', 'reserved_5yr', 'serverless',
        # AWS reserved variations with purchase options
        'reserved_no_upfront_1yr', 'reserved_partial_upfront_1yr', 'reserved_all_upfront_1yr',
        'reserved_no_upfront_3yr', 'reserved_partial_upfront_3yr', 'reserved_all_upfront_3yr',
        # Commitment-based models
        '3_month', '6_month', '2_year', '3_year', '4_year',
        # GCP commitment models
        'cud_1yr', 'cud_3yr', 'sud_1yr', 'sud_3yr',
        # AWS Capacity Blocks and special
        'capacity_block', 'clustered', 'promotional',
        # Contract-based models
        'monthly_contract', 'weekly_contract', 'daily_contract',
    }
    
    # Supported currencies (expanded for international providers)
    SUPPORTED_CURRENCIES = {'USD', 'EUR', 'GBP', 'JPY', 'CAD'}

    # Exchange rates (should be updated periodically)
    # Rates synced with config/pricing_config.py
    EXCHANGE_RATES = {
        'USD': 1.0,
        'EUR': 1.08,   # EUR to USD
        'GBP': 1.27,   # GBP to USD
        'JPY': 0.0068, # JPY to USD
        'CAD': 0.74    # CAD to USD
    }
    
    # Pricing model mappings for normalization
    PRICING_MODEL_MAPPINGS = {
        # AWS variations - preserve purchase options
        # Note: We now preserve AWS purchase options to avoid duplicate pricing
        # 'reserved_no_upfront': 'reserved_no_upfront_1yr',
        # 'reserved_partial_upfront': 'reserved_partial_upfront_1yr',
        # 'reserved_all_upfront': 'reserved_all_upfront_1yr',
        'reserved': 'reserved_1yr',

        # Common variations
        'monthly': 'on_demand',
        'hourly': 'on_demand',
        'starting_at': 'on_demand',
        'commitment': 'reserved_1yr',
        'per_second': 'serverless',
        'pay_as_you_go': 'on_demand',
        'dedicated': 'on_demand',

        # Legacy non-standard values → standard
        'interruptible': 'spot',
        'reserved_3mo': '3_month',
        'reserved_6mo': '6_month',
        'reserved_2yr': '2_year',
        'reserved_48month': '4_year',
        'contract_6mo': '6_month',
        'reserved_commitment': 'reserved_1yr',

        # Already standard models
        'on_demand': 'on_demand',
        'spot': 'spot',
        'serverless': 'serverless'
    }
    
    # Contract length mappings
    CONTRACT_LENGTH_MAPPINGS = {
        '1_year': '1yr',
        '1-year': '1yr',
        '12_months': '1yr',
        '12months': '1yr',
        'one_year': '1yr',
        
        '3_years': '3yr',
        '3-years': '3yr',
        '36_months': '3yr',
        '36months': '3yr',
        'three_years': '3yr',
        
        '4_years': '4yr',
        '4-years': '4yr',
        '48_months': '4yr',
        '48months': '4yr',
        'four_years': '4yr',

        '5_years': '5yr',
        '5-years': '5yr',
        '60_months': '5yr',
        '60months': '5yr',
        'five_years': '5yr',
        
        'monthly': '1mo',
        '1_month': '1mo',
        '6_months': '6mo',
        '6months': '6mo',
        '6mo': '6mo',
        '3_months': '3mo',
        '3months': '3mo',
        '3mo': '3mo',
        '2_years': '2yr',
        '2-years': '2yr',
        '24_months': '2yr',
        '24months': '2yr',
        'hourly': 'hourly',
        'daily': 'daily',
        'weekly': 'weekly'
    }
    
    def __init__(self):
        self.validation_errors = []
        self.validation_warnings = []
        self.records_processed = 0
        self.records_modified = 0
    
    def validate_and_standardize_record(self, record: Dict[str, Any]) -> Dict[str, Any]:
        """
        Validate and standardize a single pricing record
        
        Args:
            record: Raw pricing record dictionary
            
        Returns:
            Standardized pricing record
            
        Raises:
            ValueError: If record has critical validation errors
        """
        self.records_processed += 1
        original_record = record.copy()
        standardized_record = record.copy()
        modified = False
        
        # 1. Validate and standardize pricing model
        pricing_model = record.get('pricing_model', '').strip().lower()
        if not pricing_model:
            self.validation_errors.append(f"Record {self.records_processed}: Missing pricing_model")
            raise ValueError("Missing pricing_model")
        
        # Map to standard pricing model
        if pricing_model in self.PRICING_MODEL_MAPPINGS:
            standard_model = self.PRICING_MODEL_MAPPINGS[pricing_model]
            if standard_model != pricing_model:
                standardized_record['pricing_model'] = standard_model
                modified = True
                logger.debug(f"Mapped pricing_model '{pricing_model}' to '{standard_model}'")
        elif pricing_model not in self.STANDARD_PRICING_MODELS:
            self.validation_warnings.append(
                f"Record {self.records_processed}: Unknown pricing_model '{pricing_model}'"
            )
            # Keep original if we don't know how to map it
            standardized_record['pricing_model'] = pricing_model
        
        # 2. Handle reserved instance contract lengths
        if standardized_record['pricing_model'].startswith('reserved'):
            contract_length = (record.get('contract_length') or '').strip().lower()
            
            if contract_length:
                # Standardize contract length format
                if contract_length in self.CONTRACT_LENGTH_MAPPINGS:
                    standard_length = self.CONTRACT_LENGTH_MAPPINGS[contract_length]
                    if standard_length != contract_length:
                        standardized_record['contract_length'] = standard_length
                        modified = True
                        logger.debug(f"Mapped contract_length '{contract_length}' to '{standard_length}'")
                
                # Update pricing model based on contract length
                # Only update generic 'reserved' - don't overwrite already-specified terms
                current_model = standardized_record['pricing_model']
                if current_model == 'reserved':  # Only update generic 'reserved'
                    final_contract = standardized_record.get('contract_length', contract_length)
                    if final_contract in ['3yr', '36_months', '36months']:
                        standardized_record['pricing_model'] = 'reserved_3yr'
                        modified = True
                    elif final_contract in ['5yr', '60_months', '60months']:
                        standardized_record['pricing_model'] = 'reserved_5yr'
                        modified = True
                    elif final_contract in ['2yr', '24_months', '24months']:
                        standardized_record['pricing_model'] = '2_year'
                        modified = True
                    elif final_contract in ['6mo', '6_months', '6months']:
                        standardized_record['pricing_model'] = '6_month'
                        modified = True
                    elif final_contract in ['3mo', '3_months', '3months']:
                        standardized_record['pricing_model'] = '3_month'
                        modified = True
                    elif final_contract in ['1yr', '12_months', '12months', '1_year']:
                        standardized_record['pricing_model'] = 'reserved_1yr'
                        modified = True
            else:
                # Default missing contract length to 1yr for reserved instances
                # Only set if it's a generic reserved model (not already specifying term)
                current_model = standardized_record['pricing_model']
                if current_model == 'reserved':
                    # Only generic 'reserved' gets defaulted to 1yr
                    standardized_record['contract_length'] = '1yr'
                    standardized_record['pricing_model'] = 'reserved_1yr'
                    modified = True
                    self.validation_warnings.append(
                        f"Record {self.records_processed}: Set default contract_length '1yr' for generic reserved instance"
                )
        
        # 3. Validate and standardize currency
        currency = record.get('currency', 'USD').strip().upper()
        if currency not in self.SUPPORTED_CURRENCIES:
            self.validation_warnings.append(
                f"Record {self.records_processed}: Unsupported currency '{currency}', defaulting to USD"
            )
            currency = 'USD'
            standardized_record['currency'] = currency
            modified = True
        
        # 4. Calculate price_usd
        price = record.get('price')
        if price is None or price <= 0:
            self.validation_errors.append(f"Record {self.records_processed}: Invalid price: {price}")
            raise ValueError(f"Invalid price: {price}")
        
        # Convert to USD if necessary
        if currency == 'USD':
            price_usd = price
        else:
            exchange_rate = self.EXCHANGE_RATES.get(currency, 1.0)
            price_usd = price * exchange_rate
            logger.debug(f"Converted {currency} {price} to USD {price_usd} (rate: {exchange_rate})")
        
        standardized_record['price_usd'] = round(price_usd, 6)
        if 'price_usd' not in record or record.get('price_usd') != price_usd:
            modified = True
        
        # 5. Validate required fields
        required_fields = ['provider', 'instance_type', 'region']
        for field in required_fields:
            if not record.get(field):
                self.validation_errors.append(f"Record {self.records_processed}: Missing required field '{field}'")
                raise ValueError(f"Missing required field '{field}'")
        
        # 6. Set default unit if missing
        if not record.get('unit'):
            standardized_record['unit'] = '1 Hour'
            modified = True
        
        # 7. Ensure snapshot_date is in correct format
        snapshot_date = record.get('snapshot_date')
        if snapshot_date and 'T' in snapshot_date:
            # Convert timestamp to date-only format
            standardized_record['snapshot_date'] = snapshot_date.split('T')[0]
            modified = True
        
        if modified:
            self.records_modified += 1
        
        return standardized_record
    
    def validate_batch(self, records: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """
        Validate and standardize a batch of pricing records
        
        Args:
            records: List of raw pricing records
            
        Returns:
            List of standardized pricing records
        """
        standardized_records = []
        
        for i, record in enumerate(records):
            try:
                standardized_record = self.validate_and_standardize_record(record)
                standardized_records.append(standardized_record)
            except ValueError as e:
                logger.error(f"Failed to validate record {i + 1}: {e}")
                # Skip invalid records
                continue
        
        return standardized_records
    
    def get_validation_summary(self) -> Dict[str, Any]:
        """Get summary of validation results"""
        return {
            'records_processed': self.records_processed,
            'records_modified': self.records_modified,
            'modification_rate': self.records_modified / self.records_processed * 100 if self.records_processed > 0 else 0,
            'validation_errors': self.validation_errors,
            'validation_warnings': self.validation_warnings,
            'error_count': len(self.validation_errors),
            'warning_count': len(self.validation_warnings)
        }
    
    def reset_counters(self):
        """Reset validation counters and messages"""
        self.validation_errors = []
        self.validation_warnings = []
        self.records_processed = 0
        self.records_modified = 0
    
    @staticmethod
    def is_standard_pricing_model(pricing_model: str) -> bool:
        """Check if a pricing model is already standardized"""
        return pricing_model in PricingModelValidator.STANDARD_PRICING_MODELS
    
    @staticmethod
    def get_standard_pricing_models() -> set:
        """Get set of standard pricing models"""
        return PricingModelValidator.STANDARD_PRICING_MODELS.copy()
    
    @staticmethod
    def suggest_pricing_model(pricing_model: str) -> Optional[str]:
        """Suggest a standard pricing model for a given input"""
        pricing_model = pricing_model.strip().lower()
        return PricingModelValidator.PRICING_MODEL_MAPPINGS.get(pricing_model)

# Convenience function for use in collectors
def validate_pricing_data(records: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """
    Convenience function to validate pricing data
    
    Args:
        records: List of pricing records to validate
        
    Returns:
        List of validated and standardized records
    """
    validator = PricingModelValidator()
    standardized_records = validator.validate_batch(records)
    
    summary = validator.get_validation_summary()
    if summary['error_count'] > 0:
        logger.warning(f"Validation found {summary['error_count']} errors and {summary['warning_count']} warnings")
    
    logger.info(f"Validated {summary['records_processed']} records, modified {summary['records_modified']} ({summary['modification_rate']:.1f}%)")
    
    return standardized_records