#!/usr/bin/env python3
"""
Seeweb.it GPU Pricing Collector - Fixed version
European provider with EUR pricing and H100 configurations
Fixed to prevent duplicate records
"""

import requests
import logging
import re
import time
from typing import List, Dict, Any, Optional, Set
from datetime import datetime
from bs4 import BeautifulSoup

logger = logging.getLogger(__name__)

class SeewebCollector:
    """
    Seeweb.it pricing collector for GPU instances
    Fixed to prevent duplicate records
    """
    
    def __init__(self):
        self.provider = "seeweb"
        self.base_url = "https://www.seeweb.it"
        self.pricing_url = f"{self.base_url}/prodotti/cloud-server-gpu"
        self.session = requests.Session()
        self.session.headers.update({
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36',
            'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8',
            'Accept-Language': 'en-US,en;q=0.9,it;q=0.8',
        })
        
        # EUR to USD conversion (approximate)
        self.eur_to_usd = 1.08

    def collect_pricing_data(self) -> List[Dict[str, Any]]:
        """Collect Seeweb.it GPU pricing data"""
        logger.info(f"Starting {self.provider} pricing collection")
        pricing_data = []
        
        try:
            # Get GPU pricing page with increased timeout and retry logic
            max_retries = 3
            timeout = 90  # Increased from 60 to 90 seconds for slow response
            
            for attempt in range(max_retries):
                try:
                    response = self.session.get(self.pricing_url, timeout=timeout)
                    response.raise_for_status()
                    break
                except (requests.Timeout, requests.ConnectionError) as e:
                    if attempt < max_retries - 1:
                        wait_time = 2 ** attempt  # Exponential backoff: 1, 2, 4 seconds
                        logger.warning(f"Seeweb request attempt {attempt + 1} failed, retrying in {wait_time}s: {e}")
                        time.sleep(wait_time)
                    else:
                        raise
            
            soup = BeautifulSoup(response.text, 'html.parser')
            
            # Extract unique GPU pricing from page
            pricing_data = self._extract_unique_gpu_pricing(soup)
            
            # If no data found from scraping, use known pricing
            if not pricing_data:
                logger.info("No pricing data found from scraping - using known Seeweb pricing")
                pricing_data = self._get_known_pricing()
            
            logger.info(f"Collected {len(pricing_data)} pricing records from {self.provider}")
            return pricing_data
            
        except Exception as e:
            logger.error(f"Error collecting {self.provider} pricing: {str(e)}")
            # Return known pricing as fallback
            return self._get_known_pricing()

    def _extract_unique_gpu_pricing(self, soup: BeautifulSoup) -> List[Dict[str, Any]]:
        """Extract unique GPU pricing from Seeweb page"""
        # Track unique combinations to avoid duplicates
        seen_combinations = set()
        pricing_records = []
        
        try:
            # Look for price elements (common patterns)
            # Note: European format uses comma as decimal separator
            price_patterns = [
                (r'€\s*(\d+[.,]\d*)', 'EUR'),
                (r'(\d+[.,]\d*)\s*€', 'EUR'),
                (r'>(\d+[.,]\d+)<', 'EUR'),  # Prices in HTML tags like >1,60<
                (r'(\d+,\d+)', 'EUR'),  # European format with comma
                (r'\$\s*(\d+[.,]\d*)', 'USD'),
                (r'(\d+[.,]\d*)\s*USD', 'USD')
            ]
            
            # Find all text containing GPU names
            gpu_texts = soup.find_all(text=re.compile(r'H100|H200|MI300X|A100|L40S|RTX|L4|A30', re.I))
            
            for text in gpu_texts:
                if not isinstance(text, str):
                    continue
                    
                # Get parent element containing this text
                parent = text.parent
                if not parent:
                    continue
                    
                # Look for prices in the parent and nearby elements
                search_area = parent.parent if parent.parent else parent
                area_text = search_area.get_text() if search_area else text
                
                for pattern, currency in price_patterns:
                    matches = re.findall(pattern, area_text, re.IGNORECASE)
                    for match in matches:
                        try:
                            # Convert European decimal format
                            price_str = match.replace(',', '.')
                            price = float(price_str)
                            
                            # Skip unrealistic prices
                            if price < 0.5 or price > 50:
                                continue
                            
                            # Determine GPU type from context
                            gpu_type = None
                            instance_type = None
                            
                            area_upper = area_text.upper()
                            if 'MI300X' in area_upper:
                                gpu_type = 'MI300X'
                                instance_type = 'MI300X-192GB'
                            elif 'H200' in area_upper:
                                gpu_type = 'H200'
                                instance_type = 'H200-141GB'
                            elif 'H100' in area_upper:
                                gpu_type = 'H100_SXM'
                                instance_type = 'H100-SXM-80GB'
                            elif 'A100' in area_upper:
                                gpu_type = 'A100'
                                instance_type = 'A100-80GB'
                            elif 'L40S' in area_upper:
                                gpu_type = 'L40S'
                                instance_type = 'L40S-48GB'
                            elif 'L4' in area_upper and 'L40' not in area_upper:
                                gpu_type = 'L4'
                                instance_type = 'L4-24GB'
                            elif 'RTX' in area_upper and 'A6000' in area_upper:
                                gpu_type = 'RTX_A6000'
                                instance_type = 'RTX-A6000-48GB'
                            elif 'RTX' in area_upper and '6000' in area_upper:
                                gpu_type = 'RTX_6000'
                                instance_type = 'Quadro-RTX-6000'
                            elif 'A30' in area_upper:
                                gpu_type = 'A30'
                                instance_type = 'A30-24GB'
                            
                            if not gpu_type:
                                continue
                            
                            # Convert to USD if needed
                            price_usd = price if currency == 'USD' else price * self.eur_to_usd
                            
                            # Create unique key to avoid duplicates
                            key = f"{instance_type}|{price_usd:.2f}|it-milan"
                            
                            if key not in seen_combinations:
                                seen_combinations.add(key)
                                
                                record = {
                                    'provider': self.provider,
                                    'instance_type': instance_type,
                                    'region': 'it-milan',
                                    'availability_zone': None,
                                    'pricing_model': 'on_demand',
                                    'contract_length': None,
                                    'price': price,
                        'price_type': 'total_instance',
                                    'currency': currency,
                                    'price_usd': price_usd,
                                    'unit': 'hour',
                                    'gpu_type': gpu_type,
                                    'gpu_count': 1,
                                    'gpu_memory': '80GB',
                                    'snapshot_date': datetime.now().isoformat()
                                }
                                
                                pricing_records.append(record)
                                
                        except ValueError:
                            continue
            
            # Also check pricing tables
            tables = soup.find_all('table')
            for table in tables:
                table_text = table.get_text().upper()
                if 'H100' in table_text or 'GPU' in table_text:
                    # Process each row
                    for row in table.find_all('tr'):
                        row_text = row.get_text()
                        for pattern, currency in price_patterns:
                            matches = re.findall(pattern, row_text, re.IGNORECASE)
                            for match in matches[:1]:  # Only take first price in row
                                try:
                                    price_str = match.replace(',', '.')
                                    price = float(price_str)
                                    
                                    if price < 0.5 or price > 50:
                                        continue
                                    
                                    price_usd = price if currency == 'USD' else price * self.eur_to_usd
                                    
                                    # Determine instance type from row
                                    instance_type = 'H100-SXM-80GB'
                                    gpu_type = 'H100_SXM'
                                    
                                    if 'pcie' in row_text.lower():
                                        instance_type = 'H100-PCIe-80GB'
                                        gpu_type = 'H100_PCIe'
                                    
                                    key = f"{instance_type}|{price_usd:.2f}|it-milan"
                                    
                                    if key not in seen_combinations:
                                        seen_combinations.add(key)
                                        
                                        record = {
                                            'provider': self.provider,
                                            'instance_type': instance_type,
                                            'region': 'it-milan',
                                            'availability_zone': None,
                                            'pricing_model': 'on_demand',
                                            'contract_length': None,
                                            'price': price,
                        'price_type': 'total_instance',
                                            'currency': currency,
                                            'price_usd': price_usd,
                                            'unit': 'hour',
                                            'gpu_type': gpu_type,
                                            'gpu_count': 1,
                                            'gpu_memory': '80GB',
                                            'snapshot_date': datetime.now().isoformat()
                                        }
                                        
                                        pricing_records.append(record)
                                        
                                except ValueError:
                                    continue
                                    
        except Exception as e:
            logger.error(f"Error extracting GPU pricing: {str(e)}")
        
        return pricing_records

    def _get_known_pricing(self) -> List[Dict[str, Any]]:
        """Return known Seeweb pricing as fallback - Updated Jan 9, 2026
        Prices verified via MCP Chromium against live website (seeweb.it/prodotti/cloud-server-gpu)
        """
        # GPU configs with EUR prices from website
        gpu_configs = [
            # High-end GPUs
            {'instance_type': 'MI300X-192GB', 'gpu_type': 'MI300X', 'gpu_memory': '192GB', 'price_eur': 2.35},
            {'instance_type': 'H200-141GB', 'gpu_type': 'H200', 'gpu_memory': '141GB', 'price_eur': 2.60},
            {'instance_type': 'H100-SXM-80GB', 'gpu_type': 'H100_SXM', 'gpu_memory': '80GB', 'price_eur': 2.35},  # Updated from €3.25
            {'instance_type': 'H100-PCIe-80GB', 'gpu_type': 'H100_PCIe', 'gpu_memory': '80GB', 'price_eur': 1.89},  # Updated from €2.85
            # Mid-tier GPUs
            {'instance_type': 'RTX-PRO-6000-96GB', 'gpu_type': 'RTX_PRO_6000', 'gpu_memory': '96GB', 'price_eur': 1.25},
            {'instance_type': 'A100-80GB', 'gpu_type': 'A100', 'gpu_memory': '80GB', 'price_eur': 0.99},
            {'instance_type': 'L40S-48GB', 'gpu_type': 'L40S', 'gpu_memory': '48GB', 'price_eur': 0.85},
            {'instance_type': 'RTX-A6000-48GB', 'gpu_type': 'RTX_A6000', 'gpu_memory': '48GB', 'price_eur': 0.74},
            # Entry-tier GPUs
            {'instance_type': 'L4-24GB', 'gpu_type': 'L4', 'gpu_memory': '24GB', 'price_eur': 0.38},
            {'instance_type': 'A30-24GB', 'gpu_type': 'A30', 'gpu_memory': '24GB', 'price_eur': 0.29},
        ]

        known_pricing = []
        for config in gpu_configs:
            record = {
                'provider': self.provider,
                'instance_type': config['instance_type'],
                'region': 'it-milan',
                'availability_zone': None,
                'pricing_model': 'on_demand',
                'contract_length': None,
                'price': config['price_eur'],
                'price_type': 'total_instance',
                'currency': 'EUR',
                'price_usd': config['price_eur'] * self.eur_to_usd,
                'unit': 'hour',
                'gpu_type': config['gpu_type'],
                'gpu_count': 1,
                'gpu_memory': config['gpu_memory'],
                'snapshot_date': datetime.now().isoformat()
            }
            known_pricing.append(record)

        return known_pricing

def collect_seeweb_pricing() -> List[Dict[str, Any]]:
    """Main entry point for Seeweb pricing collection"""
    collector = SeewebCollector()
    return collector.collect_pricing_data()

if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    pricing_data = collect_seeweb_pricing()
    print(f"Collected {len(pricing_data)} Seeweb pricing records")
    for record in pricing_data:
        price_display = f"€{record['price']:.2f}" if record['currency'] == 'EUR' else f"${record['price']:.2f}"
        print(f"  {record['instance_type']} ({record['region']}): {price_display}/hr (${record['price_usd']:.2f} USD)")