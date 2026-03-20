#!/usr/bin/env python3
"""
ionstream.ai GPU Pricing Collector
Emerging GPU provider with "starting at" pricing model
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

class IonstreamCollector:
    """
    ionstream.ai pricing collector for GPU instances
    Emerging provider with "starting at" pricing models and competitive rates
    """
    
    def __init__(self):
        self.provider = "ionstream"
        self.base_url = "https://ionstream.ai"
        # Updated URLs based on actual website structure (Jan 9, 2026)
        # NOTE: MI300X URLs removed - no public hourly pricing (purchase/lease only)
        self.pricing_urls = [
            f"{self.base_url}/",  # Main page has pricing info
            f"{self.base_url}/solutions/nvidia-b200/",  # B200 specific page
            f"{self.base_url}/solutions/hosted-h200/",  # H200 specific page
            f"{self.base_url}/solutions/hosted-l40s/",  # L40S specific page
            f"{self.base_url}/products/nvidia-b200-system/",  # B200 product page
            f"{self.base_url}/products/nvidia-h200-system/",  # H200 product page
            f"{self.base_url}/products/nvidia-l40s-system/"  # L40S product page
        ]
        self.session = requests.Session()
        self.session.headers.update({
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
            'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8',
            'Accept-Language': 'en-US,en;q=0.5',
            'Accept-Encoding': 'gzip, deflate',
            'DNT': '1',
            'Connection': 'keep-alive'
        })
        
        # GPU configurations from ionstream.ai website - Updated Jan 9, 2026
        # Prices verified via MCP Chromium against live website
        self.gpu_configs = {
            'B200': {
                'variants': [
                    {'name': 'B200', 'pricing_model': 'starting_at', 'price': 2.55}  # Updated from $2.51
                ],
                'price_type': 'total_instance',
                'gpu_memory': '192GB',
                'gpu_count': 1,
                'architecture': 'Blackwell'
            },
            'H200_SXM': {
                'variants': [
                    {'name': 'H200 SXM', 'pricing_model': 'starting_at', 'price': 2.06}  # Updated from $2.49
                ],
                'price_type': 'total_instance',
                'gpu_memory': '141GB',
                'gpu_count': 1,
                'architecture': 'Hopper'
            },
            'L40S': {
                'variants': [
                    {'name': 'L40S', 'pricing_model': 'starting_at', 'price': 1.00}  # Updated from $1.19
                ],
                'price_type': 'total_instance',
                'gpu_memory': '48GB',
                'gpu_count': 1,
                'architecture': 'Ada'
            }
            # NOTE: MI300X removed - website shows "Available to Purchase or Lease"
            # with "Get Pricing" button, no public hourly rate available
        }

    def collect_pricing_data(self) -> List[Dict[str, Any]]:
        """
        Collect ionstream.ai GPU pricing data
        Returns list of pricing records
        """
        logger.info(f"Starting {self.provider} pricing collection")
        pricing_data = []
        
        try:
            # Get pricing from multiple solution pages
            for url in self.pricing_urls:
                try:
                    response = self.session.get(url, timeout=30)
                    response.raise_for_status()
                    
                    soup = BeautifulSoup(response.text, 'html.parser')
                    
                    # Extract GPU pricing from this page
                    page_pricing = self._extract_gpu_pricing(soup, url)
                    pricing_data.extend(page_pricing)
                    
                except Exception as e:
                    logger.warning(f"Failed to get pricing from {url}: {e}")
                    continue
            
            # Deduplicate pricing data based on key fields
            unique_records = {}
            for record in pricing_data:
                # Create a unique key based on instance type, pricing model, and price
                key = (
                    record['instance_type'],
                    record['pricing_model'],
                    record['price'],
                    record['gpu_type'],
                    record['region']
                )
                
                # Only keep the first occurrence of each unique combination
                if key not in unique_records:
                    unique_records[key] = record
            
            # Convert back to list
            deduplicated_data = list(unique_records.values())
            
            # Ionstream doesn't publish pricing publicly
            # Their solution pages require contact for quotes
            if not deduplicated_data:
                logger.info("No pricing data found - ionstream requires contact for public quotes")
            
            logger.info(f"Collected {len(deduplicated_data)} unique pricing records from {self.provider} (deduplicated from {len(pricing_data)})")
            return deduplicated_data
            
        except Exception as e:
            logger.error(f"Error collecting {self.provider} pricing: {str(e)}")
            # Return empty list if collection fails
            return []

    def _extract_gpu_pricing(self, soup: BeautifulSoup, url: str = None) -> List[Dict[str, Any]]:
        """Extract GPU pricing from ionstream.ai pricing page"""
        pricing_records = []
        
        try:
            # Method 1: Look for individual solution items (most accurate)
            solution_items = soup.find_all('div', class_='our-solutions-item')
            if solution_items:
                logger.info(f"Found {len(solution_items)} solution items")
                for item in solution_items:
                    record = self._parse_solution_item(item)
                    if record:
                        pricing_records.append(record)
            
            # Method 2: If no solution items found, try pricing tables
            if not pricing_records:
                tables = soup.find_all('table')
                for table in tables:
                    table_text = table.get_text().upper()
                    if any(gpu in table_text for gpu in ['B200', 'H200', 'L40S', 'MI300X', 'GPU']):
                        pricing_records.extend(self._parse_pricing_table(table))
            
            # Method 3: If still no records, fall back to section parsing (less accurate)
            if not pricing_records:
                price_sections = soup.find_all(['div', 'section'], class_=re.compile('price|pricing|gpu|plan|tier'))
                # Only parse sections that are small enough to likely contain single GPU
                for section in price_sections:
                    section_text = section.get_text()
                    if len(section_text) < 500:  # Small sections are more likely to be single-GPU
                        pricing_records.extend(self._parse_pricing_section(section))
                    
        except Exception as e:
            logger.error(f"Error extracting GPU pricing: {str(e)}")
            
        return pricing_records
    
    def _parse_solution_item(self, item) -> Optional[Dict[str, Any]]:
        """Parse a single solution item container for GPU and pricing"""
        try:
            # Get GPU name from title
            title_elem = item.find(['h2', 'h3'], class_=re.compile('title'))
            if not title_elem:
                return None
                
            gpu_name = title_elem.get_text(strip=True)
            
            # Determine GPU type from name
            # NOTE: MI300X removed - no public hourly pricing available
            gpu_type = None
            if 'B200' in gpu_name.upper():
                gpu_type = 'B200'
            elif 'H200' in gpu_name.upper():
                gpu_type = 'H200_SXM'
            elif 'L40S' in gpu_name.upper():
                gpu_type = 'L40S'
            else:
                return None
                
            # Get pricing from pricing div within this item
            pricing_elem = item.find('div', class_=re.compile('pricing'))
            if not pricing_elem:
                return None
                
            price_text = pricing_elem.get_text(strip=True)
            
            # Extract price
            price_match = re.search(r'\$(\d+\.?\d*)', price_text)
            if not price_match:
                return None
                
            price = float(price_match.group(1))
            
            # Determine pricing model
            pricing_model = 'on_demand'
            if 'starting at' in price_text.lower() or 'from' in price_text.lower():
                pricing_model = 'starting_at'
                
            # Get GPU config
            gpu_config = self.gpu_configs.get(gpu_type, {})
            
            # Build record
            record = {
                'provider': self.provider,
                'instance_type': gpu_type.lower().replace('_', '-'),
                'region': 'us-central',
                'availability_zone': None,
                'pricing_model': pricing_model,
                'contract_length': None,
                'price': price,
                        'price_type': 'total_instance',
                'currency': 'USD',
                'unit': 'hour',
                'gpu_type': gpu_type,
                'gpu_count': gpu_config.get('gpu_count', 1),
                'gpu_memory': gpu_config.get('gpu_memory', 'Unknown'),
                'snapshot_date': datetime.now().isoformat()
            }
            
            if self.validate_pricing_record(record):
                return record
                
        except Exception as e:
            logger.error(f"Error parsing solution item: {str(e)}")
            
        return None

    def _parse_pricing_section(self, section) -> List[Dict[str, Any]]:
        """Parse pricing section for GPU instances"""
        pricing_records = []
        
        try:
            section_text = section.get_text()
            
            # Detect GPU type
            gpu_type = None
            for gpu_name in self.gpu_configs.keys():
                gpu_key = gpu_name.replace('_', '')
                if gpu_key.lower() in section_text.lower().replace(' ', ''):
                    gpu_type = gpu_name
                    break
                    
            if not gpu_type:
                # Try alternative detection
                # NOTE: MI300X removed - no public hourly pricing available
                if 'h200' in section_text.lower():
                    gpu_type = 'H200_SXM'
                elif 'b200' in section_text.lower():
                    gpu_type = 'B200'
                elif 'l40s' in section_text.lower():
                    gpu_type = 'L40S'
                    
            if not gpu_type:
                return pricing_records
                
            # Extract prices - look for "starting at" patterns
            price_patterns = [
                r'starting\s+at\s+\$(\d+\.?\d*)',
                r'from\s+\$(\d+\.?\d*)',
                r'\$(\d+\.?\d*)\s*\/\s*hour',
                r'\$(\d+\.?\d*)\s*\/hr',
                r'\$(\d+\.?\d*)'
            ]
            
            for pattern in price_patterns:
                matches = re.findall(pattern, section_text, re.IGNORECASE)
                for match in matches:
                    try:
                        price = float(match)
                        
                        # Determine pricing model based on context
                        pricing_model = 'on_demand'  # Default
                        
                        section_lower = section_text.lower()
                        if 'starting at' in section_lower or 'from' in section_lower:
                            pricing_model = 'starting_at'
                        elif 'spot' in section_lower:
                            pricing_model = 'spot'
                        elif 'reserved' in section_lower:
                            pricing_model = PricingModel.normalize('reserved')  # This will become 'reserved_1yr'
                            
                        # Determine instance name
                        instance_name = gpu_type.lower().replace('_', '-')
                        
                        if 'basic' in section_lower:
                            instance_name += '-basic'
                        elif 'premium' in section_lower:
                            instance_name += '-premium'
                        elif 'pro' in section_lower:
                            instance_name += '-pro'
                            
                        # Safely get GPU config
                        gpu_config = self.gpu_configs.get(gpu_type, {})
                        if not gpu_config:
                            logger.warning(f"GPU type {gpu_type} not found in configs")
                            continue
                            
                        record = {
                            'provider': self.provider,
                            'instance_type': instance_name,
                            'region': 'us-central',  # ionstream typical region
                            'availability_zone': None,
                            'pricing_model': pricing_model,
                            'contract_length': None,
                            'price': price,
                        'price_type': 'total_instance',
                            'currency': 'USD',
                            'unit': 'hour',
                            'gpu_type': gpu_type,
                            'gpu_count': 1,
                            'gpu_memory': gpu_config.get('gpu_memory', 'Unknown'),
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
                    
                    # Determine pricing model from context
                    pricing_model = 'on_demand'
                    if 'starting' in row_text.lower():
                        pricing_model = 'starting_at'
                    elif 'spot' in row_text.lower():
                        pricing_model = 'spot'
                        
                    instance_name = gpu_type.lower().replace('_', '-')
                    
                    # Safely get GPU config
                    gpu_config = self.gpu_configs.get(gpu_type, {})
                    if not gpu_config:
                        logger.warning(f"GPU type {gpu_type} not found in configs")
                        continue
                        
                    record = {
                        'provider': self.provider,
                        'instance_type': instance_name,
                        'region': 'us-central',
                        'availability_zone': None,
                        'pricing_model': pricing_model,
                        'contract_length': None,
                        'price': price,
                        'price_type': 'total_instance',
                        'currency': 'USD',
                        'unit': 'hour',
                        'gpu_type': gpu_type,
                        'gpu_count': 1,
                        'gpu_memory': gpu_config.get('gpu_memory', 'Unknown'),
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
        if record['price'] > 15:  # $15/hour is high for emerging provider
            return False
            
        return True

def collect_ionstream_pricing() -> List[Dict[str, Any]]:
    """Main entry point for ionstream.ai pricing collection"""
    collector = IonstreamCollector()
    return collector.collect_pricing_data()

if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    pricing_data = collect_ionstream_pricing()
    print(f"Collected {len(pricing_data)} ionstream.ai pricing records")
    for record in pricing_data:
        print(f"  {record['instance_type']}: ${record['price']}/hr ({record['pricing_model']})")