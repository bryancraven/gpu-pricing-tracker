#!/usr/bin/env python3
"""
CoreWeave GPU pricing collector - Fixed version
Scrapes pricing from CoreWeave pricing page
"""

import logging
import requests
import re
from datetime import datetime
from typing import List, Dict, Any
from bs4 import BeautifulSoup

class CoreWeaveCollector:
    """CoreWeave pricing collector"""
    
    def __init__(self):
        self.logger = logging.getLogger(__name__)
        self.provider_name = "coreweave"
        self.pricing_url = "https://www.coreweave.com/pricing"
        self.session = requests.Session()
        self.session.headers.update({
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'
        })
        
    def collect_pricing_data(self) -> List[Dict[str, Any]]:
        """Collect pricing data from CoreWeave"""
        self.logger.info("Starting CoreWeave pricing collection")
        
        try:
            response = self.session.get(self.pricing_url, timeout=30)
            response.raise_for_status()
            
            soup = BeautifulSoup(response.text, 'html.parser')
            
            # Look for pricing table
            pricing_data = []
            
            # Method 1: Try to find table directly
            tables = soup.find_all('table')
            for table in tables:
                if self._is_pricing_table(table):
                    pricing_data.extend(self._parse_pricing_table(table))
                    
            # Method 2: If no table found, look for pricing cards/sections
            if not pricing_data:
                pricing_data.extend(self._parse_pricing_sections(soup))
                
            # Method 3: Use regex to find pricing patterns
            if not pricing_data:
                pricing_data.extend(self._extract_pricing_patterns(response.text))
            
            self.logger.info(f"Collected {len(pricing_data)} pricing records from CoreWeave")
            return pricing_data
            
        except Exception as e:
            self.logger.error(f"Error collecting CoreWeave pricing: {e}")
            return []
    
    def _is_pricing_table(self, table) -> bool:
        """Check if a table contains pricing data"""
        table_text = table.get_text().upper()
        return any(gpu in table_text for gpu in ['GPU', 'NVIDIA', 'B200', 'H100', 'H200', 'A100'])
    
    def _parse_pricing_table(self, table) -> List[Dict[str, Any]]:
        """Parse pricing from HTML table"""
        pricing_records = []
        
        rows = table.find_all('tr')
        headers = []
        
        # Get headers
        if rows:
            header_row = rows[0]
            headers = [th.get_text(strip=True).lower() for th in header_row.find_all(['th', 'td'])]
        
        # Parse data rows
        for row in rows[1:]:
            cells = row.find_all(['td', 'th'])
            if len(cells) < 2:
                continue
                
            row_data = {}
            for i, cell in enumerate(cells):
                if i < len(headers):
                    row_data[headers[i]] = cell.get_text(strip=True)
            
            # Extract pricing info
            record = self._create_pricing_record(row_data)
            if record:
                pricing_records.append(record)
                
        return pricing_records
    
    def _parse_pricing_sections(self, soup) -> List[Dict[str, Any]]:
        """Parse pricing from sections/cards"""
        pricing_records = []
        
        # Look for pricing sections
        pricing_sections = soup.find_all(['div', 'section'], class_=re.compile('pricing|gpu|instance'))
        
        for section in pricing_sections:
            section_text = section.get_text()
            
            # Look for GPU model and price patterns
            gpu_match = re.search(r'(NVIDIA\s+)?([A-Z0-9]+\s*[A-Z0-9]*)\s*(NVL\d+)?', section_text)
            price_match = re.search(r'\$(\d+\.?\d*)\s*/\s*(?:hour|hr)', section_text)
            gpu_count_match = re.search(r'(\d+)\s*GPU', section_text)
            
            if gpu_match and price_match:
                gpu_model = gpu_match.group(0).strip()
                price = float(price_match.group(1))
                gpu_count = int(gpu_count_match.group(1)) if gpu_count_match else 1
                
                record = self._create_record_from_text(gpu_model, gpu_count, price, section_text)
                if record:
                    pricing_records.append(record)
                    
        return pricing_records
    
    def _extract_pricing_patterns(self, html_text: str) -> List[Dict[str, Any]]:
        """Extract pricing using regex patterns"""
        pricing_records = []
        using_fallback = False
        
        # Known CoreWeave pricing patterns from screenshot
        known_configs = [
            # NOTE: GB200 price is ESTIMATED - website shows "Contact Sales" (validated Jan 2026)
            {'model': 'GB200 NVL72', 'gpu_type': 'GB200', 'count': 4, 'price': 42.00,
                        'price_type': 'total_instance', 'memory': '186GB'},
            {'model': 'B200', 'gpu_type': 'B200', 'count': 8, 'price': 68.80,
                        'price_type': 'total_instance', 'memory': '180GB'},
            {'model': 'RTX PRO 6000', 'gpu_type': 'RTX_PRO_6000_Server', 'count': 8, 'price': 20.00,
                        'price_type': 'total_instance', 'memory': '96GB'},
            {'model': 'HGX H100', 'gpu_type': 'H100_SXM', 'count': 8, 'price': 49.24,
                        'price_type': 'total_instance', 'memory': '80GB'},
            {'model': 'HGX H200', 'gpu_type': 'H200_SXM', 'count': 8, 'price': 50.44,
                        'price_type': 'total_instance', 'memory': '141GB'},
            {'model': 'GH200', 'gpu_type': 'GH200', 'count': 1, 'price': 6.50,
                        'price_type': 'total_instance', 'memory': '96GB'},
            {'model': 'L40', 'gpu_type': 'L40', 'count': 8, 'price': 10.00,
                        'price_type': 'total_instance', 'memory': '48GB'},
            {'model': 'L40S', 'gpu_type': 'L40S', 'count': 8, 'price': 18.00,
                        'price_type': 'total_instance', 'memory': '48GB'},
            {'model': 'A100', 'gpu_type': 'A100_SXM', 'count': 8, 'price': 21.60,
                        'price_type': 'total_instance', 'memory': '80GB'}
        ]
        
        # Look for each known configuration in the HTML
        for config in known_configs:
            # Check if this GPU model and its price appear near each other
            model_pattern = config['model'].replace(' ', r'\s*')
            price_str = f"{config['price']:.2f}".rstrip('0').rstrip('.')
            
            # Look for model and price within reasonable distance
            pattern = rf"{model_pattern}[\s\S]{{0,500}}\${re.escape(price_str)}"
            
            if re.search(pattern, html_text, re.IGNORECASE):
                record = {
                    'provider': self.provider_name,
                    'instance_type': f"{config['gpu_type'].lower()}-{config['count']}x",
                    'alias': config['model'],
                    'region': 'ord1',  # CoreWeave default region
                    'availability_zone': None,
                    'pricing_model': 'on_demand',
                    'price': config['price'],
                        'price_type': 'total_instance',
                    'currency': 'USD',
                    'price_usd': config['price'],
                    'unit': 'hour',
                    'gpu_type': config['gpu_type'],
                    'gpu_count': config['count'],
                    'gpu_memory': config['memory'],
                    'vcpu_count': None,
                    'ram_gb': None,
                    'storage_gb': None,
                    'network_performance': None,
                    'contract_length': None,
                    'snapshot_date': datetime.now().isoformat(),
                    'effective_date': datetime.now().isoformat()
                }
                pricing_records.append(record)
                self.logger.info(f"Found {config['model']} at ${config['price']}/hr")
            else:
                # Track that we're using fallback for at least one config
                using_fallback = True
        
        # Log if we had to use any fallback pricing
        if using_fallback and not pricing_records:
            self.logger.warning("No pricing found via scraping - would use fallback configs but none matched")
        elif using_fallback and pricing_records:
            self.logger.info(f"Using combination of scraped and fallback pricing data")
        
        return pricing_records
    
    def _create_pricing_record(self, row_data: Dict[str, str]) -> Dict[str, Any]:
        """Create pricing record from row data"""
        # Try to extract GPU model
        gpu_model = None
        for key in ['gpu model', 'model', 'instance', 'gpu']:
            if key in row_data:
                gpu_model = row_data[key]
                break
                
        if not gpu_model:
            return None
            
        # Extract price
        price = None
        for key in ['instance price (per hour)', 'price', 'cost', 'hourly']:
            if key in row_data:
                price_str = row_data[key].replace('$', '').replace('/hr', '').strip()
                try:
                    price = float(price_str)
                    break
                except:
                    continue
                    
        if not price:
            return None
            
        # Extract GPU count
        gpu_count = 1
        for key in ['gpu count', 'gpus', 'count']:
            if key in row_data:
                try:
                    gpu_count = int(row_data[key])
                    break
                except:
                    continue
                    
        return self._create_record_from_text(gpu_model, gpu_count, price, str(row_data))
    
    def _create_record_from_text(self, gpu_model: str, gpu_count: int, price: float, context: str) -> Dict[str, Any]:
        """Create pricing record from extracted text"""
        # Determine GPU type
        gpu_type = self._determine_gpu_type(gpu_model)
        if not gpu_type:
            return None
            
        # Extract memory if available
        memory_match = re.search(r'(\d+)\s*GB', context)
        gpu_memory = f"{memory_match.group(1)}GB" if memory_match else None
        
        return {
            'provider': self.provider_name,
            'instance_type': f"{gpu_type.lower().replace('_', '-')}-{gpu_count}x",
            'alias': gpu_model,
            'region': 'ord1',
            'availability_zone': None,
            'pricing_model': 'on_demand',
            'price': price,
                        'price_type': 'total_instance',
            'currency': 'USD',
            'price_usd': price,
            'unit': 'hour',
            'gpu_type': gpu_type,
            'gpu_count': gpu_count,
            'gpu_memory': gpu_memory,
            'vcpu_count': None,
            'ram_gb': None,
            'storage_gb': None,
            'network_performance': None,
            'contract_length': None,
            'snapshot_date': datetime.now().isoformat(),
            'effective_date': datetime.now().isoformat()
        }
    
    def _determine_gpu_type(self, gpu_model: str) -> str:
        """Determine standardized GPU type from model name"""
        model_upper = gpu_model.upper()
        
        if 'GB200' in model_upper:
            return 'GB200'
        elif 'B200' in model_upper:
            return 'B200'
        elif 'RTX PRO 6000' in model_upper:
            return 'RTX_PRO_6000_Server'
        elif 'HGX H100' in model_upper or 'H100' in model_upper:
            return 'H100_SXM'
        elif 'HGX H200' in model_upper or 'H200' in model_upper:
            return 'H200_SXM'
        elif 'GH200' in model_upper:
            return 'GH200'
        elif 'L40S' in model_upper:
            return 'L40S'
        elif 'L40' in model_upper:
            return 'L40'
        elif 'A100' in model_upper:
            return 'A100_SXM'
        else:
            return None