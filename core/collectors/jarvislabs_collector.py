#!/usr/bin/env python3
"""
Jarvislabs.ai GPU Pricing Collector
Leading GPU cloud provider with competitive H100/H200 pricing

Note: JarvisLabs pricing page requires JavaScript rendering, so we use
known pricing data as a fallback when web scraping fails.
Last updated: 2025-07-23
"""

import requests
import logging
import re
from typing import List, Dict, Any, Optional
from datetime import datetime
import time
from bs4 import BeautifulSoup

logger = logging.getLogger(__name__)

class JarvislabsCollector:
    """
    Jarvislabs.ai pricing collector for GPU instances
    Known for cheapest H200 single-GPU access and competitive H100 pricing
    """
    
    def __init__(self):
        self.provider = "jarvislabs"
        self.base_url = "https://jarvislabs.ai"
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
        
        # GPU configurations from research - Jarvislabs known pricing
        self.gpu_configs = {
            'H200': {
                'variants': [
                    {'name': 'H200-Single', 'price': 3.80,
                        'price_type': 'total_instance', 'gpu_count': 1, 'pricing_model': 'on_demand'},
                    {'name': 'H200-Multi', 'price': 3.72,
                        'price_type': 'total_instance', 'gpu_count': 8, 'pricing_model': 'on_demand'}
                ],
                'gpu_memory': '141GB',
                'architecture': 'Hopper',
                'regions': ['us-west', 'us-east']
            },
            'H100': {
                'variants': [
                    {'name': 'H100-Single', 'price': 2.99,
                        'price_type': 'total_instance', 'gpu_count': 1, 'pricing_model': 'on_demand'},
                    {'name': 'H100-Multi', 'price': 3.25,
                        'price_type': 'total_instance', 'gpu_count': 8, 'pricing_model': 'on_demand'}
                ],
                'gpu_memory': '80GB',
                'architecture': 'Hopper',
                'regions': ['us-west', 'us-east']
            },
            'A100': {
                'variants': [
                    {'name': 'A100-40GB', 'price': 1.89,
                        'price_type': 'total_instance', 'gpu_count': 1, 'pricing_model': 'on_demand'},
                    {'name': 'A100-80GB', 'price': 2.19,
                        'price_type': 'total_instance', 'gpu_count': 1, 'pricing_model': 'on_demand'}
                ],
                'gpu_memory': '80GB',
                'architecture': 'Ampere',
                'regions': ['us-west', 'us-east']
            }
        }

    def collect_pricing_data(self) -> List[Dict[str, Any]]:
        """
        Collect Jarvislabs.ai GPU pricing data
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
            
            # If no data found through scraping, use known pricing data
            if not pricing_data:
                logger.info("No pricing data found via scraping - using known JarvisLabs pricing")
                pricing_data = self._get_known_pricing()
            
            logger.info(f"Collected {len(pricing_data)} pricing records from {self.provider}")
            return pricing_data
            
        except Exception as e:
            logger.error(f"Error collecting {self.provider} pricing: {str(e)}")
            # Return known pricing as fallback
            return self._get_known_pricing()

    def _extract_gpu_pricing(self, soup: BeautifulSoup) -> List[Dict[str, Any]]:
        """Extract GPU pricing from Jarvislabs pricing page

        Website structure (verified Jan 2026):
        - Two HTML tables with pricing data
        - Table 1 (Managed Workbench): GPU Type | Generation | VRAM | RAM | vCPUs | $/hour
        - Table 2 (Bare-Metal VMs): GPU Type | Number of GPUs | Generation | RAM | VRAM | vCPUs | $/hour
        """
        pricing_records = []

        try:
            tables = soup.find_all('table')
            logger.info(f"Found {len(tables)} tables on JarvisLabs pricing page")

            for table_idx, table in enumerate(tables):
                # Get headers
                header_row = table.find('tr')
                if not header_row:
                    continue

                headers = [th.get_text(strip=True).lower() for th in header_row.find_all(['th', 'td'])]

                # Check if this is a pricing table (must have GPU Type and price column)
                if 'gpu type' not in headers and 'gpu' not in headers:
                    continue
                if '$/hour' not in headers and '$/hr' not in headers and 'price' not in headers:
                    continue

                logger.info(f"Table {table_idx}: Headers = {headers}")

                # Find column indices
                gpu_col = next((i for i, h in enumerate(headers) if 'gpu type' in h or h == 'gpu'), None)
                price_col = next((i for i, h in enumerate(headers) if '$/hour' in h or '$/hr' in h or h == 'price'), None)
                vram_col = next((i for i, h in enumerate(headers) if 'vram' in h), None)
                ram_col = next((i for i, h in enumerate(headers) if h == 'ram'), None)
                vcpu_col = next((i for i, h in enumerate(headers) if 'vcpu' in h or 'cpu' in h), None)
                gpu_count_col = next((i for i, h in enumerate(headers) if 'number of gpus' in h or 'gpu count' in h), None)

                if gpu_col is None or price_col is None:
                    continue

                # Parse data rows
                rows = table.find_all('tr')[1:]  # Skip header row
                for row in rows:
                    cells = row.find_all(['td', 'th'])
                    if len(cells) <= max(gpu_col, price_col):
                        continue

                    gpu_text = cells[gpu_col].get_text(strip=True)
                    price_text = cells[price_col].get_text(strip=True)

                    # Extract price value
                    price_match = re.search(r'\$?(\d+\.?\d*)', price_text)
                    if not price_match:
                        continue

                    price = float(price_match.group(1))
                    if price <= 0 or price > 50:  # Multi-GPU configs can be $30+/hr
                        continue

                    # Determine GPU type and normalize
                    gpu_type = self._normalize_gpu_type(gpu_text)
                    if not gpu_type:
                        continue

                    # Extract VRAM
                    vram = None
                    if vram_col is not None and vram_col < len(cells):
                        vram_text = cells[vram_col].get_text(strip=True)
                        vram_match = re.search(r'(\d+)\s*GB', vram_text, re.IGNORECASE)
                        if vram_match:
                            vram = f"{vram_match.group(1)}GB"

                    # Extract RAM
                    ram_gb = None
                    if ram_col is not None and ram_col < len(cells):
                        ram_text = cells[ram_col].get_text(strip=True)
                        ram_match = re.search(r'(\d+)', ram_text)
                        if ram_match:
                            ram_gb = float(ram_match.group(1))

                    # Extract vCPUs
                    vcpus = None
                    if vcpu_col is not None and vcpu_col < len(cells):
                        vcpu_text = cells[vcpu_col].get_text(strip=True)
                        vcpu_match = re.search(r'(\d+)', vcpu_text)
                        if vcpu_match:
                            vcpus = int(vcpu_match.group(1))

                    # Determine GPU count (default 1 for single-GPU table)
                    gpu_count = 1
                    if gpu_count_col is not None and gpu_count_col < len(cells):
                        count_text = cells[gpu_count_col].get_text(strip=True)
                        count_match = re.search(r'(\d+)', count_text)
                        if count_match:
                            gpu_count = int(count_match.group(1))

                    # Create instance type name
                    instance_name = gpu_type.lower().replace(' ', '-')
                    if gpu_count > 1:
                        instance_name = f"{instance_name}-{gpu_count}x"

                    record = {
                        'provider': self.provider,
                        'instance_type': instance_name,
                        'region': 'us-west',
                        'availability_zone': None,
                        'pricing_model': 'on_demand',
                        'contract_length': None,
                        'price': price,
                        'price_type': 'total_instance',
                        'currency': 'USD',
                        'unit': 'hour',
                        'gpu_type': gpu_type,
                        'gpu_count': gpu_count,
                        'gpu_memory': vram or self._get_default_vram(gpu_type),
                        'vcpu_count': vcpus,
                        'ram_gb': ram_gb,
                        'snapshot_date': datetime.now().isoformat()
                    }

                    logger.debug(f"Extracted: {gpu_type} {gpu_count}x @ ${price}/hr")
                    pricing_records.append(record)

            logger.info(f"Extracted {len(pricing_records)} pricing records from tables")

        except Exception as e:
            logger.error(f"Error extracting GPU pricing: {str(e)}", exc_info=True)

        return pricing_records

    def _normalize_gpu_type(self, gpu_text: str) -> Optional[str]:
        """Normalize GPU type from table text"""
        gpu_upper = gpu_text.upper()

        # High-end GPUs
        if 'H200' in gpu_upper:
            if 'SXM' in gpu_upper:
                return 'H200_SXM'
            return 'H200'
        if 'H100' in gpu_upper:
            if 'SXM' in gpu_upper:
                return 'H100_SXM'
            return 'H100'
        if 'A100' in gpu_upper:
            return 'A100'

        # Professional GPUs
        if 'A6000' in gpu_upper:
            return 'A6000'
        if 'A5000' in gpu_upper:
            return 'A5000'
        if 'RTX6000' in gpu_upper or 'RTX 6000' in gpu_upper:
            return 'RTX6000_Ada'
        if 'RTX5000' in gpu_upper or 'RTX 5000' in gpu_upper:
            return 'RTX5000'
        if 'RTX4090' in gpu_upper or 'RTX 4090' in gpu_upper:
            return 'RTX_4090'

        # Consumer/older GPUs
        if 'V100' in gpu_upper:
            return 'V100'
        if 'T4' in gpu_upper:
            return 'T4'
        if 'L4' in gpu_upper:
            return 'L4'

        return None

    def _get_default_vram(self, gpu_type: str) -> str:
        """Get default VRAM for known GPU types"""
        vram_map = {
            'H200': '141GB',
            'H200_SXM': '141GB',
            'H100': '80GB',
            'H100_SXM': '80GB',
            'A100': '80GB',
            'A6000': '48GB',
            'A5000': '24GB',
            'RTX6000_Ada': '48GB',
            'RTX5000': '16GB',
            'RTX_4090': '24GB',
            'V100': '32GB',
            'T4': '16GB',
            'L4': '24GB',
        }
        return vram_map.get(gpu_type, '80GB')

    def _parse_pricing_section(self, section) -> List[Dict[str, Any]]:
        """Parse pricing section for GPU instances"""
        pricing_records = []
        
        try:
            section_text = section.get_text()
            
            # Extract prices - look for dollar amounts
            price_patterns = [
                r'\$(\d+\.?\d*)\s*\/\s*hour',
                r'\$(\d+\.?\d*)\s*\/hr',
                r'\$(\d+\.?\d*)\s*per\s*hour',
                r'\$(\d+\.?\d*)'
            ]
            
            # Detect GPU type
            gpu_type = None
            if 'H200' in section_text.upper():
                gpu_type = 'H200'
            elif 'H100' in section_text.upper():
                gpu_type = 'H100'
            elif 'A100' in section_text.upper():
                gpu_type = 'A100'
                
            if not gpu_type:
                return pricing_records
                
            for pattern in price_patterns:
                matches = re.findall(pattern, section_text, re.IGNORECASE)
                for match in matches:
                    try:
                        price = float(match)
                        
                        # Determine GPU count and instance name
                        gpu_count = 1
                        instance_name = f"{gpu_type.lower()}-single"
                        
                        if any(word in section_text.lower() for word in ['8x', 'multi', 'cluster']):
                            gpu_count = 8
                            instance_name = f"{gpu_type.lower()}-multi"
                            
                        # Get GPU config
                        config = self.gpu_configs.get(gpu_type, {})
                        
                        record = {
                            'provider': self.provider,
                            'instance_type': instance_name,
                            'region': 'us-west',
                            'availability_zone': None,
                            'pricing_model': 'on_demand',
                            'contract_length': None,
                            'price': price,
                        'price_type': 'total_instance',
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
                
                # Check for GPU mentions
                gpu_type = None
                if 'H200' in row_text.upper():
                    gpu_type = 'H200'
                elif 'H100' in row_text.upper():
                    gpu_type = 'H100'
                elif 'A100' in row_text.upper():
                    gpu_type = 'A100'
                    
                if not gpu_type:
                    continue
                    
                # Extract price
                price_match = re.search(r'\$(\d+\.?\d*)', row_text)
                if not price_match:
                    continue
                    
                try:
                    price = float(price_match.group(1))
                    
                    # Determine instance details
                    gpu_count = 1
                    if any(word in row_text.lower() for word in ['8x', 'multi', 'cluster']):
                        gpu_count = 8
                        
                    instance_name = f"{gpu_type.lower()}-{'multi' if gpu_count > 1 else 'single'}"
                    config = self.gpu_configs.get(gpu_type, {})
                    
                    record = {
                        'provider': self.provider,
                        'instance_type': instance_name,
                        'region': 'us-west',
                        'availability_zone': None,
                        'pricing_model': 'on_demand',
                        'contract_length': None,
                        'price': price,
                        'price_type': 'total_instance',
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

    def _get_known_pricing(self) -> List[Dict[str, Any]]:
        """
        Return known JarvisLabs pricing data
        Based on screenshot data from 2025-07-23
        """
        pricing_records = []
        snapshot_date = datetime.now().isoformat()
        
        # Pricing data from screenshot
        gpu_instances = [
            {
                'instance_type': 'h200-sxm',
                'gpu_type': 'H200 SXM',
                'gpu_count': 1,
                'gpu_memory': '141GB',
                'architecture': 'Hopper',
                'price': 3.80,
                        'price_type': 'total_instance',
                'vram': '141GB',
                'ram': '200GB',
                'vcpus': 16
            },
            {
                'instance_type': 'h100-sxm',
                'gpu_type': 'H100 SXM',
                'gpu_count': 1,
                'gpu_memory': '80GB',
                'architecture': 'Hopper',
                'price': 2.99,
                        'price_type': 'total_instance',
                'vram': '80GB',
                'ram': '200GB',
                'vcpus': 16
            },
            {
                'instance_type': 'rtx5000',
                'gpu_type': 'RTX5000',
                'gpu_count': 1,
                'gpu_memory': '16GB',
                'architecture': 'Quadro',
                'price': 0.39,
                        'price_type': 'total_instance',
                'vram': '16GB',
                'ram': '32GB',
                'vcpus': 7
            },
            {
                'instance_type': 'a5000',
                'gpu_type': 'A5000',
                'gpu_count': 1,
                'gpu_memory': '24GB',
                'architecture': 'Ampere',
                'price': 0.49,
                        'price_type': 'total_instance',
                'vram': '24GB',
                'ram': '64GB',
                'vcpus': 32
            },
            {
                'instance_type': 'a6000',
                'gpu_type': 'A6000',
                'gpu_count': 1,
                'gpu_memory': '48GB',
                'architecture': 'Ampere',
                'price': 0.79,
                        'price_type': 'total_instance',
                'vram': '48GB',
                'ram': '32GB',
                'vcpus': 7
            },
            {
                'instance_type': 'rtx6000-ada',
                'gpu_type': 'RTX6000 Ada',
                'gpu_count': 1,
                'gpu_memory': '48GB',
                'architecture': 'Ada',
                'price': 0.99,
                        'price_type': 'total_instance',
                'vram': '48GB',
                'ram': '128GB',
                'vcpus': 32
            },
            {
                'instance_type': 'a100',
                'gpu_type': 'A100',
                'gpu_count': 1,
                'gpu_memory': '40GB',
                'architecture': 'Ampere',
                'price': 1.29,
                        'price_type': 'total_instance',
                'vram': '40GB',
                'ram': '32GB',
                'vcpus': 7
            }
        ]
        
        # Create pricing records for each instance
        for instance in gpu_instances:
            record = {
                'provider': self.provider,
                'instance_type': instance['instance_type'],
                'region': 'us-west',
                'availability_zone': None,
                'pricing_model': 'on_demand',
                'contract_length': None,
                'price': instance['price'],
                        'price_type': 'total_instance',
                'currency': 'USD',
                'unit': 'hour',
                'gpu_type': instance['gpu_type'],
                'gpu_count': instance['gpu_count'],
                'gpu_memory': instance['gpu_memory'],
                'vcpu_count': instance.get('vcpus'),
                'ram_gb': float(instance['ram'].replace('GB', '')) if instance.get('ram') else None,
                'snapshot_date': snapshot_date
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
            
        # Validate price is in reasonable range for Jarvislabs
        if record['price'] > 50:  # Multi-GPU configs can be $30+/hr
            return False
            
        return True

def collect_jarvislabs_pricing() -> List[Dict[str, Any]]:
    """Main entry point for Jarvislabs pricing collection"""
    collector = JarvislabsCollector()
    return collector.collect_pricing_data()

if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    pricing_data = collect_jarvislabs_pricing()
    print(f"Collected {len(pricing_data)} Jarvislabs pricing records")
    for record in pricing_data:
        print(f"  {record['instance_type']}: ${record['price']}/hr ({record['gpu_count']}x {record['gpu_type']})")