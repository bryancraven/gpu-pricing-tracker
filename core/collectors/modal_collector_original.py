#!/usr/bin/env python3
"""
Modal GPU Pricing Collector - FIXED VERSION
Serverless GPU platform with per-second billing and modern instances
"""

import requests
import logging
import re
from typing import List, Dict, Any, Optional
from datetime import datetime
import time
from bs4 import BeautifulSoup
from core.pricing_models import PricingModel

logger = logging.getLogger(__name__)

class ModalCollector:
    """
    Modal pricing collector for GPU instances
    Serverless GPU platform with per-second billing and modern GPU configurations
    """
    
    def __init__(self):
        self.provider = "modal"
        self.base_url = "https://modal.com"
        self.pricing_url = f"{self.base_url}/pricing"
        self.session = requests.Session()
        self.session.headers.update({
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
            'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8',
            'Accept-Language': 'en-US,en;q=0.5',
            'Accept-Encoding': 'gzip, deflate',
            'DNT': '1',
            'Connection': 'keep-alive'
        })
        
        # Exact price-to-GPU mapping from Modal's pricing page (per second)
        # This ensures we correctly identify GPU types based on their prices
        self.price_to_gpu_per_sec = {
            0.001736: ('B200', '180GB'),
            0.001261: ('H200', '141GB'),
            0.001097: ('H100_SXM', '80GB'),
            0.000694: ('A100_SXM_80GB', '80GB'),
            0.000583: ('A100_SXM_40GB', '40GB'),
            0.000542: ('L40S', '48GB'),
            0.000306: ('A10', '24GB'),
            0.000222: ('L4', '24GB'),
            0.000164: ('T4', '16GB')
        }
        
        # Create hourly price mapping for convenience
        self.price_to_gpu_per_hour = {}
        for per_sec, (gpu_type, memory) in self.price_to_gpu_per_sec.items():
            per_hour = round(per_sec * 3600, 2)
            self.price_to_gpu_per_hour[per_hour] = (gpu_type, memory)

    def _convert_to_hourly_rate(self, price: float, pricing_model: str, unit_context: str = "") -> Dict[str, Any]:
        """
        Convert pricing to standardized hourly rate
        Returns dict with converted price and billing metadata
        """
        conversion_info = {
            'original_price': price,
            'converted_price': price,
            'pricing_model': pricing_model,
            'billing_unit': 'hour',
            'conversion_factor': 1.0
        }
        
        # Convert per-second pricing to per-hour
        if pricing_model == 'serverless' or 'per_second' in pricing_model or '/sec' in unit_context.lower():
            conversion_info['converted_price'] = price * 3600  # 3600 seconds in an hour
            conversion_info['billing_unit'] = 'hour'
            conversion_info['conversion_factor'] = 3600.0
            conversion_info['pricing_model'] = 'serverless'
            logger.debug(f"Converted ${price}/sec to ${conversion_info['converted_price']}/hr (3600x multiplier)")
        
        return conversion_info

    def _find_gpu_by_price(self, price: float, is_per_second: bool = True) -> Optional[tuple]:
        """
        Identify GPU type based on the exact price
        Returns (gpu_type, memory) tuple or None
        """
        if is_per_second:
            # Check per-second prices
            for known_price, gpu_info in self.price_to_gpu_per_sec.items():
                if abs(price - known_price) < 0.000001:  # Allow tiny floating point difference
                    return gpu_info
        else:
            # Check hourly prices
            hourly_price = round(price, 2)
            if hourly_price in self.price_to_gpu_per_hour:
                return self.price_to_gpu_per_hour[hourly_price]
        
        return None

    def _deduplicate_pricing_records(self, records: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """
        Remove duplicate pricing records based on instance_type, pricing_model, and price
        """
        seen = set()
        deduplicated = []
        
        for record in records:
            # Create a unique key for this record
            key = (
                record.get('instance_type'),
                record.get('pricing_model'),
                record.get('region'),
                round(record.get('price', 0), 2)  # Round price to avoid floating point precision issues
            )
            
            if key not in seen:
                seen.add(key)
                deduplicated.append(record)
            else:
                logger.debug(f"Skipping duplicate record: {record.get('instance_type')} at ${record.get('price', 0):.2f}/hr")
        
        return deduplicated

    def collect_pricing_data(self) -> List[Dict[str, Any]]:
        """
        Collect Modal GPU pricing data
        Returns list of pricing records
        """
        logger.info(f"Starting {self.provider} pricing collection")
        pricing_data = []
        
        try:
            # Try to scrape live pricing
            response = self.session.get(self.pricing_url, timeout=30)
            response.raise_for_status()
            
            soup = BeautifulSoup(response.content, 'html.parser')
            pricing_data = self._extract_gpu_pricing(soup)
            
            # Deduplicate records
            pricing_data = self._deduplicate_pricing_records(pricing_data)
            
            logger.info(f"Collected {len(pricing_data)} pricing records from {self.provider}")
            return pricing_data
            
        except Exception as e:
            logger.error(f"Error collecting {self.provider} pricing: {str(e)}")
            # Return empty list if collection fails
            return []

    def _extract_gpu_pricing(self, soup: BeautifulSoup) -> List[Dict[str, Any]]:
        """Extract GPU pricing from Modal pricing page"""
        pricing_records = []
        
        try:
            # Look for pricing sections containing GPU prices
            # Modal lists prices in a structured format with "Nvidia B200", etc.
            
            # Find all text containing prices - look for raw prices first
            # Modal shows prices as just "$0.001736" without the "/sec" immediately after
            price_pattern = re.compile(r'\$(\d+\.\d+)')
            
            # Search for pricing elements
            for element in soup.find_all(text=price_pattern):
                parent = element.parent
                if not parent:
                    continue
                
                # Get the full text context
                context_text = parent.get_text()
                
                # Extract all prices from this context
                matches = price_pattern.findall(context_text)
                for match in matches:
                    try:
                        price_per_sec = float(match)
                        
                        # Identify GPU type based on price
                        gpu_info = self._find_gpu_by_price(price_per_sec, is_per_second=True)
                        
                        if gpu_info:
                            gpu_type, gpu_memory = gpu_info
                            
                            # Convert to hourly rate
                            conversion_info = self._convert_to_hourly_rate(
                                price_per_sec, 
                                'serverless', 
                                '/sec'
                            )
                            
                            # Create instance name
                            instance_name = gpu_type.lower().replace('_', '-') + '-serverless'
                            
                            record = {
                                'provider': self.provider,
                                'instance_type': instance_name,
                                'region': 'us-central',  # Modal typical region
                                'availability_zone': None,
                                'pricing_model': 'serverless',
                                'contract_length': None,
                                'price': conversion_info['converted_price'],
                                'price_type': 'total_instance',
                                'currency': 'USD',
                                'unit': 'hour',
                                'gpu_type': gpu_type,
                                'gpu_count': 1,
                                'gpu_memory': gpu_memory,
                                'snapshot_date': datetime.now().isoformat(),
                                # Store billing metadata for transparency
                                'original_price': conversion_info['original_price'],
                                'conversion_factor': conversion_info['conversion_factor'],
                                'original_unit': '/sec'
                            }
                            
                            if self.validate_pricing_record(record):
                                pricing_records.append(record)
                                logger.debug(f"Found {gpu_type}: ${price_per_sec}/sec = ${record['price']:.2f}/hr")
                        else:
                            logger.debug(f"Unknown price ${price_per_sec}/sec - skipping")
                            
                    except ValueError as e:
                        logger.debug(f"Error parsing price: {e}")
                        continue
            
            # Also look for any pricing tables
            tables = soup.find_all('table')
            for table in tables:
                pricing_records.extend(self._parse_pricing_table(table))
                    
        except Exception as e:
            logger.error(f"Error extracting GPU pricing: {str(e)}")
            
        return pricing_records

    def _parse_pricing_table(self, table) -> List[Dict[str, Any]]:
        """Parse pricing table for GPU instances"""
        pricing_records = []
        
        try:
            rows = table.find_all('tr')
            
            for row in rows:
                cells = row.find_all(['td', 'th'])
                if len(cells) < 2:
                    continue
                    
                row_text = ' '.join([cell.get_text().strip() for cell in cells])
                
                # Look for price patterns
                price_match = re.search(r'\$(\d+\.?\d*)\s*(?:/\s*sec|per\s*second)', row_text)
                if not price_match:
                    continue
                    
                try:
                    price_per_sec = float(price_match.group(1))
                    
                    # Identify GPU type based on price
                    gpu_info = self._find_gpu_by_price(price_per_sec, is_per_second=True)
                    
                    if gpu_info:
                        gpu_type, gpu_memory = gpu_info
                        
                        # Convert to hourly rate
                        conversion_info = self._convert_to_hourly_rate(
                            price_per_sec,
                            'serverless',
                            '/sec'
                        )
                        
                        instance_name = gpu_type.lower().replace('_', '-') + '-serverless'
                        
                        record = {
                            'provider': self.provider,
                            'instance_type': instance_name,
                            'region': 'us-central',
                            'availability_zone': None,
                            'pricing_model': 'serverless',
                            'contract_length': None,
                            'price': conversion_info['converted_price'],
                            'price_type': 'total_instance',
                            'currency': 'USD',
                            'unit': 'hour',
                            'gpu_type': gpu_type,
                            'gpu_count': 1,
                            'gpu_memory': gpu_memory,
                            'snapshot_date': datetime.now().isoformat(),
                            'original_price': conversion_info['original_price'],
                            'conversion_factor': conversion_info['conversion_factor'],
                            'original_unit': '/sec'
                        }
                        
                        if self.validate_pricing_record(record):
                            pricing_records.append(record)
                            logger.debug(f"Found {gpu_type} in table: ${price_per_sec}/sec = ${record['price']:.2f}/hr")
                        
                except ValueError:
                    continue
                    
        except Exception as e:
            logger.error(f"Error parsing pricing table: {str(e)}")
            
        return pricing_records

    def validate_pricing_record(self, record: Dict[str, Any]) -> bool:
        """Validate pricing record has required fields and reasonable pricing"""
        required_fields = ['provider', 'instance_type', 'region', 'pricing_model', 'price', 'gpu_type']
        
        for field in required_fields:
            if field not in record or record[field] is None:
                return False
                
        # Validate price is reasonable
        if not isinstance(record['price'], (int, float)) or record['price'] <= 0:
            logger.warning(f"Invalid price for {record.get('instance_type', 'unknown')}: {record.get('price')}")
            return False
        
        # All prices are now standardized to per-hour, validate accordingly
        price = record['price']
        
        # Reasonable bounds for GPU pricing per hour based on Modal's actual pricing
        # T4 is $0.59/hr (cheapest), B200 is $6.25/hr (most expensive)
        if price < 0.5:  # Less than $0.50/hour is too low
            logger.warning(f"Price too low for {record.get('instance_type', 'unknown')}: ${price}/hr")
            return False
        elif price > 10:  # More than $10/hour is very high for Modal
            logger.warning(f"Price too high for {record.get('instance_type', 'unknown')}: ${price}/hr")
            return False
            
        return True

def collect_modal_pricing() -> List[Dict[str, Any]]:
    """Main entry point for Modal pricing collection"""
    collector = ModalCollector()
    return collector.collect_pricing_data()

if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    pricing_data = collect_modal_pricing()
    print(f"Collected {len(pricing_data)} Modal pricing records")
    for record in pricing_data:
        original_info = ""
        if 'original_price' in record and 'original_unit' in record:
            if record.get('conversion_factor', 1.0) > 1:
                original_info = f" (converted from ${record['original_price']}{record['original_unit']})"
        print(f"  {record['instance_type']}: ${record['price']:.2f}/hr ({record['pricing_model']}){original_info}")