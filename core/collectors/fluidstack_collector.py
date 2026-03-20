#!/usr/bin/env python3
"""
Fluidstack GPU Pricing Collector
Distributed computing provider with competitive H100/H200 pricing
"""

import requests
import logging
import re
from typing import List, Dict, Any, Optional
from datetime import datetime
import time
from bs4 import BeautifulSoup
from core.pricing_models import PricingModel
# Note: normalize_gpu_type function removed - using direct strings

logger = logging.getLogger(__name__)

class FluidstackCollector:
    """
    Fluidstack pricing collector for GPU instances
    Distributed computing provider with competitive pricing and global distribution
    """
    
    def __init__(self):
        self.provider = "fluidstack"
        self.base_url = "https://www.fluidstack.io"
        self.pricing_url = f"{self.base_url}/resources/pricing"  # Updated Dec 2025 - moved from /pricing
        self.session = requests.Session()
        self.session.headers.update({
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
            'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8',
            'Accept-Language': 'en-US,en;q=0.5',
            'Accept-Encoding': 'gzip, deflate',
            'DNT': '1',
            'Connection': 'keep-alive'
        })
        
        # GPU configurations - Updated Jan 9, 2026
        # Prices verified via MCP Chromium against live website
        self.gpu_configs = {
            'H100_SXM': {
                'gpu_memory': '80GB',
                'gpu_count': 1,
                'expected_price': 2.10  # Per-GPU hourly rate from website
            },
            'H200_SXM': {
                'gpu_memory': '141GB',
                'gpu_count': 1,
                'expected_price': 2.30  # Per-GPU hourly rate from website
            },
            'A100_SXM': {
                'gpu_memory': '80GB',
                'gpu_count': 1,
                'expected_price': 1.30  # Per-GPU hourly rate from website
            }
        }

    def collect_pricing_data(self) -> List[Dict[str, Any]]:
        """
        Collect Fluidstack GPU pricing data
        Returns list of pricing records
        """
        logger.info(f"Starting {self.provider} pricing collection")
        pricing_data = []
        
        try:
            # Get pricing page
            response = self.session.get(self.pricing_url, timeout=30)
            response.raise_for_status()
            
            soup = BeautifulSoup(response.text, 'html.parser')

            # Extract GPU pricing
            raw_data = self._extract_gpu_pricing(soup)

            # Deduplicate by (instance_type, pricing_model, price)
            seen = set()
            for record in raw_data:
                key = (record['instance_type'], record['pricing_model'], record['price'])
                if key not in seen:
                    pricing_data.append(record)
                    seen.add(key)

            # If no data found through scraping, log it
            if not pricing_data:
                logger.info("No pricing data found - Fluidstack page structure may have changed")

            logger.info(f"Collected {len(pricing_data)} unique pricing records from {self.provider}")
            return pricing_data
            
        except Exception as e:
            logger.error(f"Error collecting {self.provider} pricing: {str(e)}")
            # Return empty list if collection fails
            return []

    def _extract_gpu_pricing(self, soup: BeautifulSoup) -> List[Dict[str, Any]]:
        """Extract GPU pricing from Fluidstack pricing page - Updated Jan 9, 2026"""
        pricing_records = []

        try:
            # Get the full page text and parse line by line
            page_text = soup.get_text(separator='\n')
            lines = page_text.split('\n')

            # GPU type mapping
            gpu_map = {
                'H200 SXM': 'H200_SXM',
                'H100 SXM': 'H100_SXM',
                'A100 80GB SXM': 'A100_SXM',
                'A100 SXM': 'A100_SXM',
                'B200 SXM': 'B200_SXM',
                'GB200 NVL72': 'GB200'
            }

            # Look for GPU lines followed by price lines
            i = 0
            while i < len(lines):
                line = lines[i].strip()

                # Check if this line contains a GPU type
                matched_gpu = None
                for gpu_name, gpu_type in gpu_map.items():
                    if gpu_name in line:
                        matched_gpu = gpu_type
                        break

                if matched_gpu:
                    # Look at next few lines for price
                    # Price format: "$X.XX" on one line, "/ GPU / H" on next
                    for j in range(1, 4):
                        if i + j >= len(lines):
                            break
                        next_line = lines[i + j].strip()

                        # Check for "On Request" pricing
                        if 'On Request' in next_line or next_line == 'Request':
                            logger.debug(f"Skipping {matched_gpu} - On Request pricing")
                            break

                        # Look for price pattern: $X.XX on its own line
                        price_match = re.match(r'^\$(\d+\.\d+)$', next_line)
                        if price_match:
                            # Check if next line confirms this is per-GPU pricing
                            if i + j + 1 < len(lines):
                                unit_line = lines[i + j + 1].strip()
                                if '/ GPU' in unit_line or '/GPU' in unit_line:
                                    price = float(price_match.group(1))

                                    # Create record
                                    gpu_config = self.gpu_configs.get(matched_gpu, {'gpu_memory': '80GB', 'gpu_count': 1})
                                    record = {
                                        'provider': self.provider,
                                        'instance_type': matched_gpu.lower().replace('_', '-'),
                                        'region': 'us-east',
                                        'availability_zone': None,
                                        'pricing_model': 'on_demand',
                                        'contract_length': None,
                                        'price': price,
                                        'price_type': 'per_gpu',
                                        'currency': 'USD',
                                        'unit': 'hour',
                                        'gpu_type': matched_gpu,
                                        'gpu_count': 1,
                                        'gpu_memory': gpu_config.get('gpu_memory', '80GB'),
                                        'snapshot_date': datetime.now().isoformat()
                                    }

                                    if self.validate_pricing_record(record):
                                        pricing_records.append(record)
                                        logger.info(f"Extracted Fluidstack {matched_gpu}: ${price:.2f}/GPU/hr")
                                    break
                i += 1

        except Exception as e:
            logger.error(f"Error extracting GPU pricing: {str(e)}")

        return pricing_records

    def _parse_pricing_section(self, section) -> List[Dict[str, Any]]:
        """Parse pricing section for GPU instances"""
        pricing_records = []
        
        try:
            section_text = section.get_text()
            
            # Detect GPU type
            gpu_type = None
            # Check against normalized GPU types
            for normalized_gpu in self.gpu_configs.keys():
                # Also check common variations
                gpu_variations = [
                    normalized_gpu,
                    normalized_gpu.replace('_', ' '),
                    normalized_gpu.replace('_', ''),
                ]
                for variation in gpu_variations:
                    if variation.lower() in section_text.lower().replace(' ', ''):
                        gpu_type = normalized_gpu
                        break
                if gpu_type:
                    break
                    
            if not gpu_type:
                # Try alternative detection
                if 'h100' in section_text.lower():
                    gpu_type = 'H100_SXM'
                elif 'h200' in section_text.lower():
                    gpu_type = 'H200_SXM'
                elif 'a100' in section_text.lower():
                    gpu_type = 'A100_SXM'
                    
            if not gpu_type:
                return pricing_records
                
            # Extract prices
            price_matches = re.findall(r'\$(\d+\.?\d*)', section_text)
            
            for price_str in price_matches:
                try:
                    price = float(price_str)
                    
                    # Determine pricing model based on context
                    pricing_model = 'on_demand'  # Default
                    contract_length = None
                    
                    section_lower = section_text.lower()
                    if 'spot' in section_lower:
                        pricing_model = 'spot'
                    elif 'reserved' in section_lower or 'commit' in section_lower:
                        pricing_model = 'reserved_1yr'
                        contract_length = 'reserved_1yr'
                    elif 'preemptible' in section_lower:
                        pricing_model = 'spot'
                        
                    # Determine region from context
                    region = 'us-east'  # Default
                    if 'us-west' in section_lower or 'west' in section_lower:
                        region = 'us-west'
                    elif 'europe' in section_lower or 'eu' in section_lower:
                        region = 'eu-west'
                    elif 'asia' in section_lower or 'pacific' in section_lower:
                        region = 'asia-pacific'
                        
                    # Determine instance name
                    instance_name = gpu_type.lower().replace('_', '-')
                    if pricing_model == 'spot':
                        instance_name += '-spot'
                    elif 'standard' in section_lower:
                        instance_name += '-standard'
                        
                    record = {
                        'provider': self.provider,
                        'instance_type': instance_name,
                        'region': region,
                        'availability_zone': None,
                        'pricing_model': pricing_model,
                        'contract_length': contract_length,
                        'price': price,
                        'price_type': 'total_instance',
                        'currency': 'USD',
                        'unit': 'hour',
                        'gpu_type': gpu_type,
                        'gpu_count': 1,
                        'gpu_memory': self.gpu_configs[gpu_type]['gpu_memory'],
                        'snapshot_date': datetime.now().isoformat()
                    }
                    
                    if self.validate_pricing_record(record):
                        pricing_records.append(record)
                        
                except ValueError:
                    continue
                    
        except Exception as e:
            logger.error(f"Error parsing pricing section: {str(e)}")
            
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
                
                # Detect GPU type
                gpu_type = None
                for gpu_name in self.gpu_configs.keys():
                    gpu_key = gpu_name.replace('_', '')
                    if gpu_key.lower() in row_text.lower().replace(' ', ''):
                        gpu_type = gpu_name
                        break
                        
                if not gpu_type:
                    continue
                    
                # Extract price
                price_match = re.search(r'\$(\d+\.?\d*)', row_text)
                if not price_match:
                    continue
                    
                try:
                    price = float(price_match.group(1))
                    
                    # Determine pricing model from row context
                    pricing_model = 'on_demand'
                    if 'spot' in row_text.lower():
                        pricing_model = 'spot'
                    elif 'reserved' in row_text.lower():
                        pricing_model = 'reserved'
                        
                    # Determine region
                    region = 'us-east'
                    if 'west' in row_text.lower():
                        region = 'us-west'
                    elif 'europe' in row_text.lower():
                        region = 'eu-west'
                        
                    instance_name = gpu_type.lower().replace('_', '-')
                    if pricing_model == 'spot':
                        instance_name += '-spot'
                        
                    record = {
                        'provider': self.provider,
                        'instance_type': instance_name,
                        'region': region,
                        'availability_zone': None,
                        'pricing_model': pricing_model,
                        'contract_length': None,
                        'price': price,
                        'price_type': 'total_instance',
                        'currency': 'USD',
                        'unit': 'hour',
                        'gpu_type': gpu_type,
                        'gpu_count': 1,
                        'gpu_memory': self.gpu_configs[gpu_type]['gpu_memory'],
                        'snapshot_date': datetime.now().isoformat()
                    }
                    
                    if self.validate_pricing_record(record):
                        pricing_records.append(record)
                        
                except ValueError:
                    continue
                    
        except Exception as e:
            logger.error(f"Error parsing pricing table: {str(e)}")
            
        return pricing_records

    # Removed _generate_known_pricing method - no longer using hardcoded fallback data

    def validate_pricing_record(self, record: Dict[str, Any]) -> bool:
        """Validate pricing record has required fields"""
        required_fields = ['provider', 'instance_type', 'region', 'pricing_model', 'price', 'gpu_type']
        
        for field in required_fields:
            if field not in record or record[field] is None:
                return False
                
        # Validate price is reasonable
        if not isinstance(record['price'], (int, float)) or record['price'] <= 0:
            return False
            
        # Validate price is in reasonable range
        if record['price'] > 15:  # $15/hour is high for distributed provider
            return False
            
        return True

def collect_fluidstack_pricing() -> List[Dict[str, Any]]:
    """Main entry point for Fluidstack pricing collection"""
    collector = FluidstackCollector()
    return collector.collect_pricing_data()

if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    pricing_data = collect_fluidstack_pricing()
    print(f"Collected {len(pricing_data)} Fluidstack pricing records")
    for record in pricing_data:
        print(f"  {record['instance_type']} ({record['region']}): ${record['price']}/hr ({record['pricing_model']})")