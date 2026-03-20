#!/usr/bin/env python3
"""
Genesis Cloud GPU Pricing Collector
European GPU cloud provider with transparent H100/H200/B200 pricing
"""

import requests
import logging
import re
from typing import List, Dict, Any, Optional
from datetime import datetime
import time
from bs4 import BeautifulSoup

logger = logging.getLogger(__name__)

class GenesisCollector:
    """
    Genesis Cloud pricing collector for GPU instances
    European provider with H100, H200, B200 and GB200 offerings
    """
    
    def __init__(self):
        self.provider = "genesis"
        self.base_url = "https://www.genesiscloud.com"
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
        
        # GPU configurations from Genesis Cloud pricing page (updated Dec 2024)
        self.gpu_configs = {
            'H100': {
                'variants': [
                    {'name': 'HGX-H100', 'price': 1.60,
                        'price_type': 'total_instance', 'gpu_count': 8, 'pricing_model': 'starting_at'}
                ],
                'gpu_memory': '80GB',
                'architecture': 'Hopper',
                'regions': ['no-oslo', 'fr-paris', 'es-madrid', 'fi-helsinki', 'us-east', 'ca-central']
            },
            'H200': {
                'variants': [
                    {'name': 'HGX-H200', 'price': 2.80,
                        'price_type': 'total_instance', 'gpu_count': 8, 'pricing_model': 'on_demand'}
                ],
                'gpu_memory': '141GB',
                'architecture': 'Hopper',
                'regions': ['fr-paris', 'es-madrid', 'fi-helsinki', 'us-east', 'ca-central']
            },
            'B200': {
                'variants': [
                    {'name': 'HGX-B200', 'price': 2.80,  # Per-GPU price (total will be 8 * 2.80 = 22.40)
                        'price_type': 'total_instance', 'gpu_count': 8, 'pricing_model': 'starting_at'}
                ],
                'gpu_memory': '180GB',
                'architecture': 'Blackwell',
                'regions': ['no-oslo']
            },
            'A5000': {
                'variants': [
                    {'name': 'A5000', 'price': 0.25,
                        'price_type': 'total_instance', 'gpu_count': 1, 'pricing_model': 'on_demand'}
                ],
                'gpu_memory': '24GB',
                'architecture': 'Ampere',
                'regions': ['no-oslo', 'fr-paris', 'es-madrid', 'fi-helsinki', 'us-east', 'ca-central']
            },
            'RTX3090': {
                'variants': [
                    {'name': 'RTX-3090', 'price': 0.20,
                        'price_type': 'total_instance', 'gpu_count': 1, 'pricing_model': 'on_demand'}
                ],
                'gpu_memory': '24GB',
                'architecture': 'Ampere',
                'regions': ['no-oslo', 'fr-paris', 'es-madrid', 'fi-helsinki']
            },
            'RTX3080': {
                'variants': [
                    {'name': 'RTX-3080', 'price': 0.15,
                        'price_type': 'total_instance', 'gpu_count': 1, 'pricing_model': 'on_demand'}
                ],
                'gpu_memory': '10GB',
                'architecture': 'Ampere',
                'regions': ['no-oslo', 'fr-paris', 'es-madrid', 'fi-helsinki']
            }
        }

    def collect_pricing_data(self) -> List[Dict[str, Any]]:
        """
        Collect Genesis Cloud GPU pricing data
        Returns list of pricing records
        """
        logger.info(f"Starting {self.provider} pricing collection")
        pricing_data = []
        
        try:
            # Get pricing page
            response = self.session.get(self.pricing_url, timeout=30)
            response.raise_for_status()
            
            soup = BeautifulSoup(response.text, 'html.parser')
            
            # Extract GPU pricing from page
            page_pricing = self._extract_gpu_pricing(soup)
            pricing_data.extend(page_pricing)
            
            # If no data found through scraping, use configured pricing
            if not pricing_data:
                logger.info("No pricing data found via scraping - using configured pricing data")
                pricing_data = self._generate_configured_pricing()
            else:
                logger.info(f"Successfully scraped {len(pricing_data)} pricing records from website")
            
            logger.info(f"Collected {len(pricing_data)} pricing records from {self.provider}")
            return pricing_data
            
        except Exception as e:
            logger.error(f"Error collecting {self.provider} pricing: {str(e)}")
            logger.info("Using configured pricing data as fallback")
            # Return configured pricing as fallback
            return self._generate_configured_pricing()

    def _extract_gpu_pricing(self, soup: BeautifulSoup) -> List[Dict[str, Any]]:
        """Extract GPU pricing from Genesis Cloud pricing page"""
        pricing_records = []
        
        try:
            # Look for the specific pricing structure Genesis uses
            pricing_items = soup.find_all('div', class_='pricing-two-price-item')
            
            for item in pricing_items:
                # Extract GPU name
                title_elem = item.find('div', class_='pricing-two-price-title')
                if not title_elem:
                    continue
                    
                title = title_elem.get_text().strip()
                
                # Extract price
                price_elem = item.find('div', class_='pricing-two-price-text')
                if not price_elem:
                    continue
                    
                price_text = price_elem.get_text().strip()
                
                # Parse the price (format: "$ 2.80/h" or "RFQ")
                if 'RFQ' in price_text.upper():
                    continue  # Skip request for quote items
                    
                price_match = re.search(r'\$?\s*(\d+\.?\d*)', price_text)
                if not price_match:
                    continue
                    
                scraped_price = float(price_match.group(1))  # This is per-GPU price from website
                
                # Determine GPU type from title
                gpu_type = None
                gpu_count = 8  # Default for HGX systems
                instance_type = None
                
                title_upper = title.upper()
                if 'B200' in title_upper:
                    gpu_type = 'B200'
                    instance_type = 'hgx-b200'
                elif 'H200' in title_upper:
                    gpu_type = 'H200'
                    instance_type = 'hgx-h200'
                elif 'H100' in title_upper:
                    gpu_type = 'H100'
                    instance_type = 'hgx-h100'
                elif 'RTX 4090' in title_upper or '4090' in title_upper:
                    gpu_type = 'RTX4090'
                    instance_type = 'rtx-4090'
                    gpu_count = 1
                elif 'RTX 3090' in title_upper or '3090' in title_upper:
                    gpu_type = 'RTX3090'
                    instance_type = 'rtx-3090'
                    gpu_count = 1
                elif 'RTX 3080' in title_upper or '3080' in title_upper:
                    gpu_type = 'RTX3080'
                    instance_type = 'rtx-3080'
                    gpu_count = 1
                elif 'RTX' in title_upper:
                    # Generic RTX handling
                    logger.debug(f"Found RTX GPU but couldn't parse specific model: {title}")
                    continue
                else:
                    continue  # Skip unknown GPU types
                
                # Extract description for regions
                content_elem = item.find('p', class_='pricing-two-price-content')
                regions = ['us-east']  # Default region
                
                if content_elem:
                    content = content_elem.get_text()
                    # Extract regions from description
                    if 'Norway' in content:
                        regions.append('no-oslo')
                    if 'France' in content:
                        regions.append('fr-paris')
                    if 'Spain' in content:
                        regions.append('es-madrid')
                    if 'Finland' in content:
                        regions.append('fi-helsinki')
                    if 'USA' in content or 'United States' in content:
                        if 'us-east' not in regions:
                            regions.append('us-east')
                    if 'Canada' in content:
                        regions.append('ca-central')
                    if 'Great Britain' in content or 'UK' in content:
                        regions.append('gb-london')
                    if 'Netherlands' in content:
                        regions.append('nl-amsterdam')
                
                # Create records for each region
                for region in regions:
                    # Genesis shows per-GPU pricing
                    # Multiply by gpu_count to get total instance price
                    total_price = scraped_price * gpu_count
                    
                    record = {
                        'provider': self.provider,
                        'instance_type': instance_type,
                        'region': region,
                        'pricing_model': 'on_demand',
                        'price': total_price,
                        'price_type': 'total_instance',
                        'currency': 'USD',
                        'unit': 'hour',
                        'gpu_type': gpu_type,
                        'gpu_count': gpu_count,
                        'snapshot_date': datetime.now().isoformat()
                    }
                    
                    if self.validate_pricing_record(record):
                        pricing_records.append(record)
                        logger.debug(f"Scraped {gpu_type} at ${scraped_price:.2f}/GPU (${total_price:.2f} total) in {region}")
                    
        except Exception as e:
            logger.error(f"Error extracting GPU pricing: {str(e)}")
            
        return pricing_records

    # NOTE: These old parsing methods are kept for reference but not used
    # The new _extract_gpu_pricing method handles all scraping
    def _parse_pricing_section_OLD(self, section) -> List[Dict[str, Any]]:
        """Parse pricing section for GPU instances"""
        pricing_records = []
        
        try:
            section_text = section.get_text()
            
            # Extract prices
            price_patterns = [
                r'\$(\d+\.?\d*)\s*\/\s*hour',
                r'\$(\d+\.?\d*)\s*\/hr',
                r'\$(\d+\.?\d*)\s*per\s*hour',
                r'(\d+\.?\d*)\s*$/hour'
            ]
            
            # Detect GPU type
            gpu_type = None
            if 'H200' in section_text.upper():
                gpu_type = 'H200'
            elif 'H100' in section_text.upper():
                gpu_type = 'H100'
            elif 'B200' in section_text.upper():
                gpu_type = 'B200'
            elif 'A5000' in section_text.upper():
                gpu_type = 'A5000'
            elif 'RTX 3090' in section_text.upper() or 'RTX3090' in section_text.upper():
                gpu_type = 'RTX3090'
            elif 'RTX 3080' in section_text.upper() or 'RTX3080' in section_text.upper():
                gpu_type = 'RTX3080'
                
            if not gpu_type:
                return pricing_records
                
            for pattern in price_patterns:
                matches = re.findall(pattern, section_text, re.IGNORECASE)
                for match in matches:
                    try:
                        price = float(match)
                        
                        # Determine pricing model
                        pricing_model = 'on_demand'
                        if 'starting' in section_text.lower():
                            pricing_model = 'starting_at'
                            
                        # Get GPU config
                        config = self.gpu_configs.get(gpu_type, {})
                        variant = config.get('variants', [{}])[0]
                        gpu_count = variant.get('gpu_count', 1)
                        
                        # IMPORTANT: Genesis shows per-GPU pricing
                        # Website states: "Prices are indicated per GPU component per hour"
                        # For HGX instances (8 GPUs), multiply by gpu_count to get total instance price
                        total_price = price * gpu_count
                        logger.info(f"Genesis {gpu_type}: ${price}/GPU × {gpu_count} = ${total_price} total")
                        
                        record = {
                            'provider': self.provider,
                            'instance_type': variant.get('name', gpu_type).lower(),
                            'region': 'eu-north',  # Primary Genesis region
                            'availability_zone': None,
                            'pricing_model': pricing_model,
                            'contract_length': None,
                            'price': total_price,
                        'price_type': 'total_instance',  # Store total instance price
                            'currency': 'USD',
                            'unit': 'hour',
                            'gpu_type': gpu_type,
                            'gpu_count': gpu_count,
                            'gpu_memory': config.get('gpu_memory', '80GB'),
                            'snapshot_date': datetime.now().isoformat()
                        }
                        
                        if self.validate_pricing_record(record):
                            pricing_records.append(record)
                            
                    except ValueError:
                        continue
                        
        except Exception as e:
            logger.error(f"Error parsing pricing section: {str(e)}")
            
        return pricing_records

    def _parse_pricing_table_OLD(self, table) -> List[Dict[str, Any]]:
        """Parse pricing table for GPU instances"""
        pricing_records = []
        
        try:
            rows = table.find_all('tr')
            
            for row in rows:
                cells = row.find_all(['td', 'th'])
                if len(cells) < 2:
                    continue
                    
                row_text = ' '.join([cell.get_text().strip() for cell in cells])
                
                # Check for GPU mentions
                gpu_type = None
                if 'H200' in row_text.upper():
                    gpu_type = 'H200'
                elif 'H100' in row_text.upper():
                    gpu_type = 'H100'
                elif 'B200' in row_text.upper():
                    gpu_type = 'B200'
                elif 'A5000' in row_text.upper():
                    gpu_type = 'A5000'
                elif 'RTX 3090' in row_text.upper():
                    gpu_type = 'RTX3090'
                elif 'RTX 3080' in row_text.upper():
                    gpu_type = 'RTX3080'
                    
                if not gpu_type:
                    continue
                    
                # Extract price
                price_match = re.search(r'\$?(\d+\.?\d*)', row_text)
                if not price_match:
                    continue
                    
                try:
                    per_gpu_price = float(price_match.group(1))
                    
                    # Get GPU config
                    config = self.gpu_configs.get(gpu_type, {})
                    variant = config.get('variants', [{}])[0]
                    gpu_count = variant.get('gpu_count', 1)
                    
                    # IMPORTANT: Genesis shows per-GPU pricing
                    total_price = per_gpu_price * gpu_count
                    logger.info(f"Genesis {gpu_type} from table: ${per_gpu_price}/GPU × {gpu_count} = ${total_price} total")
                    
                    record = {
                        'provider': self.provider,
                        'instance_type': variant.get('name', gpu_type).lower(),
                        'region': 'eu-north',
                        'availability_zone': None,
                        'pricing_model': 'on_demand',
                        'contract_length': None,
                        'price': total_price,
                        'price_type': 'total_instance',  # Store total instance price
                        'currency': 'USD',
                        'unit': 'hour',
                        'gpu_type': gpu_type,
                        'gpu_count': gpu_count,
                        'gpu_memory': config.get('gpu_memory', '80GB'),
                        'snapshot_date': datetime.now().isoformat()
                    }
                    
                    if self.validate_pricing_record(record):
                        pricing_records.append(record)
                        
                except ValueError:
                    continue
                    
        except Exception as e:
            logger.error(f"Error parsing pricing table: {str(e)}")
            
        return pricing_records

    def _generate_configured_pricing(self) -> List[Dict[str, Any]]:
        """Generate pricing records from configured GPU data"""
        pricing_records = []
        
        for gpu_type, config in self.gpu_configs.items():
            for variant in config.get('variants', []):
                # Create a record for each region
                for region in config.get('regions', ['eu-north']):
                    gpu_count = variant.get('gpu_count', 1)
                    configured_price = variant.get('price', 0)
                    
                    # Price is per-GPU, multiply by gpu_count
                    total_price = configured_price * gpu_count
                    
                    record = {
                        'provider': self.provider,
                        'instance_type': variant.get('name', gpu_type).lower(),
                        'region': region,
                        'availability_zone': None,
                        'pricing_model': variant.get('pricing_model', 'on_demand'),
                        'contract_length': None,
                        'price': total_price,
                        'price_type': 'total_instance',  # Store total instance price
                        'currency': 'USD',
                        'unit': 'hour',
                        'gpu_type': gpu_type,
                        'gpu_count': gpu_count,
                        'gpu_memory': config.get('gpu_memory', '80GB'),
                        'snapshot_date': datetime.now().isoformat()
                    }
                    
                    if self.validate_pricing_record(record):
                        pricing_records.append(record)
                        
        return pricing_records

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
        if record['price'] > 25:  # $25/hour is very high
            return False
            
        return True

def collect_genesis_pricing() -> List[Dict[str, Any]]:
    """Main entry point for Genesis Cloud pricing collection"""
    collector = GenesisCollector()
    return collector.collect_pricing_data()

if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    pricing_data = collect_genesis_pricing()
    print(f"Collected {len(pricing_data)} Genesis Cloud pricing records")
    for record in pricing_data:
        print(f"  {record['instance_type']}: ${record['price']}/hr ({record['gpu_count']}x {record['gpu_type']})")