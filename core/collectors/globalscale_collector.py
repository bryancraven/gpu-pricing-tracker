#!/usr/bin/env python3
"""
Global Scale GPU Pricing Collector
Collects GPU pricing data from global-scale.io (French Tier 2 cloud provider)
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

class GlobalScaleCollector:
    """
    Global Scale pricing collector for GPU instances
    French cloud provider with B200/H200/H100 and consumer GPU support
    """

    def __init__(self):
        self.provider = "globalscale"
        self.base_url = "https://global-scale.io"
        self.pricing_url = f"{self.base_url}/pricing/"
        self.session = requests.Session()
        self.session.headers.update({
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
            'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8',
            'Accept-Language': 'en-US,en;q=0.5',
            'Accept-Encoding': 'gzip, deflate',
            'DNT': '1',
            'Connection': 'keep-alive'
        })

        # GPU configurations based on website analysis
        self.gpu_configs = {
            'B200_SXM': {
                'gpu_memory': '192GB',
                'typical_count': 8,
                'vram': '192GB'
            },
            'H200_SXM': {
                'gpu_memory': '141GB',
                'typical_count': 8,
                'vram': '141GB'
            },
            'H100_SXM': {
                'gpu_memory': '80GB',
                'typical_count': 8,
                'vram': '80GB'
            },
            'H100_PCIE': {
                'gpu_memory': '80GB',
                'typical_count': 8,
                'vram': '80GB'
            },
            'A100_80GB': {
                'gpu_memory': '80GB',
                'typical_count': 8,
                'vram': '80GB'
            },
            'L40S': {
                'gpu_memory': '48GB',
                'typical_count': 8,
                'vram': '48GB'
            },
            'RTX_5090': {
                'gpu_memory': '24GB',
                'typical_count': 4,
                'vram': '24GB'
            },
            'RTX_4090': {
                'gpu_memory': '24GB',
                'typical_count': 4,
                'vram': '24GB'
            }
        }

    def collect_pricing_data(self) -> List[Dict[str, Any]]:
        """
        Collect Global Scale GPU pricing data
        Returns list of pricing records
        """
        logger.info(f"Starting {self.provider} pricing collection")
        pricing_data = []

        try:
            # Get pricing page
            response = self.session.get(self.pricing_url, timeout=30)
            response.raise_for_status()

            soup = BeautifulSoup(response.text, 'html.parser')

            # Extract GPU pricing from table
            pricing_data.extend(self._extract_gpu_pricing(soup))

            if not pricing_data:
                logger.warning("No pricing data found - Global Scale page structure may have changed")

            logger.info(f"Collected {len(pricing_data)} pricing records from {self.provider}")
            return pricing_data

        except Exception as e:
            logger.error(f"Error collecting {self.provider} pricing: {str(e)}")
            return []

    def _extract_gpu_pricing(self, soup: BeautifulSoup) -> List[Dict[str, Any]]:
        """Extract GPU pricing from Global Scale pricing page"""
        pricing_records = []

        try:
            # Find the pricing table
            tables = soup.find_all('table')

            for table in tables:
                table_text = table.get_text()
                # Check if this table contains GPU pricing
                if any(gpu in table_text for gpu in ['B200', 'H200', 'H100', 'A100', 'L40', 'RTX']):
                    pricing_records.extend(self._parse_pricing_table(table))
                    if pricing_records:  # Found data, stop
                        break

        except Exception as e:
            logger.error(f"Error extracting GPU pricing: {str(e)}")

        return pricing_records

    def _parse_pricing_table(self, table) -> List[Dict[str, Any]]:
        """Parse pricing table for GPU instances"""
        pricing_records = []

        try:
            rows = table.find_all('tr')

            # Get header row to identify columns
            header_row = rows[0] if rows else None
            column_mapping = {}

            if header_row:
                headers = header_row.find_all(['th', 'td'])
                for idx, header in enumerate(headers):
                    header_text = header.get_text(strip=True).lower()
                    if 'gpu' in header_text and 'model' in header_text:
                        column_mapping['model'] = idx
                    elif 'vram' in header_text or 'memory' in header_text:
                        column_mapping['vram'] = idx
                    elif 'pricing per hour' in header_text or 'on-demand' in header_text:
                        column_mapping['on_demand'] = idx
                    elif 'reservation' in header_text or 'reserved' in header_text:
                        column_mapping['reserved'] = idx

            # Parse data rows
            for row in rows[1:]:  # Skip header
                cells = row.find_all(['td', 'th'])
                if len(cells) < 2:
                    continue

                # Extract GPU model
                model_text = cells[column_mapping.get('model', 0)].get_text(strip=True)

                # Detect GPU type
                gpu_type = self._detect_gpu_type(model_text)
                if not gpu_type:
                    continue

                # Extract VRAM (optional, for validation)
                vram = None
                if 'vram' in column_mapping and column_mapping['vram'] < len(cells):
                    vram = cells[column_mapping['vram']].get_text(strip=True)

                # Get GPU configuration
                gpu_config = self.gpu_configs.get(gpu_type)
                if not gpu_config:
                    logger.warning(f"Unknown GPU type: {gpu_type}")
                    continue

                gpu_count = gpu_config['typical_count']
                gpu_memory = gpu_config['gpu_memory']

                # Extract on-demand pricing
                if 'on_demand' in column_mapping:
                    on_demand_cell = cells[column_mapping['on_demand']]
                    on_demand_price = self._extract_price(on_demand_cell.get_text(strip=True))

                    if on_demand_price:
                        record = self._create_record(
                            gpu_type=gpu_type,
                            gpu_count=gpu_count,
                            gpu_memory=gpu_memory,
                            price_per_gpu=on_demand_price,
                            pricing_model='on_demand',
                            contract_length=None
                        )
                        if self.validate_pricing_record(record):
                            pricing_records.append(record)
                            logger.info(f"Found {gpu_type} on-demand: ${on_demand_price}/GPU/hr")

                # Extract reserved pricing
                if 'reserved' in column_mapping:
                    reserved_cell = cells[column_mapping['reserved']]
                    reserved_text = reserved_cell.get_text(strip=True)

                    # Handle "Starts from" pricing
                    reserved_price = self._extract_price(reserved_text)

                    if reserved_price:
                        record = self._create_record(
                            gpu_type=gpu_type,
                            gpu_count=gpu_count,
                            gpu_memory=gpu_memory,
                            price_per_gpu=reserved_price,
                            pricing_model='reserved',
                            contract_length='starting_from'
                        )
                        if self.validate_pricing_record(record):
                            pricing_records.append(record)
                            logger.info(f"Found {gpu_type} reserved: ${reserved_price}/GPU/hr (starts from)")

        except Exception as e:
            logger.error(f"Error parsing pricing table: {str(e)}")

        return pricing_records

    def _detect_gpu_type(self, model_text: str) -> Optional[str]:
        """Detect GPU type from model text"""
        text_upper = model_text.upper()

        # Check in priority order
        if 'B200' in text_upper and 'SXM' in text_upper:
            return 'B200_SXM'
        elif 'H200' in text_upper and 'SXM' in text_upper:
            return 'H200_SXM'
        elif 'H100' in text_upper:
            if 'PCIE' in text_upper or 'PCIe' in model_text:
                return 'H100_PCIE'
            elif 'SXM' in text_upper:
                return 'H100_SXM'
            else:
                return 'H100_SXM'  # Default to SXM
        elif 'A100' in text_upper:
            return 'A100_80GB'
        elif 'L40S' in text_upper or 'L40 S' in model_text:
            return 'L40S'
        elif 'RTX 5090' in model_text or 'RTX5090' in text_upper:
            return 'RTX_5090'
        elif 'RTX 4090' in model_text or 'RTX4090' in text_upper:
            return 'RTX_4090'

        return None

    def _extract_price(self, price_text: str) -> Optional[float]:
        """Extract price from text, handling various formats"""
        # Handle "–" or empty cells (reserved-only GPUs)
        if not price_text or price_text.strip() in ['–', '—', '-', 'N/A', 'Contact']:
            return None

        # Remove "Starts from" text
        price_text = price_text.replace('Starts from', '').strip()

        # Extract price with $ sign
        price_match = re.search(r'\$\s*(\d+\.?\d*)', price_text)
        if price_match:
            try:
                return float(price_match.group(1))
            except ValueError:
                pass

        # Try without $ sign
        price_match = re.search(r'(\d+\.?\d+)', price_text)
        if price_match:
            try:
                return float(price_match.group(1))
            except ValueError:
                pass

        return None

    def _create_record(self, gpu_type: str, gpu_count: int, gpu_memory: str,
                      price_per_gpu: float, pricing_model: str,
                      contract_length: Optional[str]) -> Dict[str, Any]:
        """Create a standardized pricing record"""
        # Global Scale shows per-GPU prices, multiply by gpu_count for total instance price
        total_price = price_per_gpu * gpu_count

        instance_type = f"{gpu_type.lower()}-{gpu_count}x"

        record = {
            'provider': self.provider,
            'instance_type': instance_type,
            'region': 'france',
            'availability_zone': None,
            'pricing_model': pricing_model,
            'contract_length': contract_length,
            'price': total_price,
            'price_type': 'total_instance',  # Total instance price after multiplying by gpu_count
            'currency': 'USD',
            'unit': 'hour',
            'gpu_type': gpu_type,
            'gpu_count': gpu_count,
            'gpu_memory': gpu_memory,
            'snapshot_date': datetime.now().isoformat()
        }

        return record

    def validate_pricing_record(self, record: Dict[str, Any]) -> bool:
        """Validate pricing record has required fields and reasonable values"""
        required_fields = ['provider', 'instance_type', 'region', 'pricing_model',
                          'price', 'gpu_type', 'gpu_count']

        for field in required_fields:
            if field not in record or record[field] is None:
                logger.debug(f"Missing required field: {field}")
                return False

        # Validate price is reasonable
        if not isinstance(record['price'], (int, float)) or record['price'] <= 0:
            logger.debug(f"Invalid price: {record['price']}")
            return False

        # Check per-GPU price is in reasonable range ($0.25 - $12.00)
        # Lower threshold for consumer GPUs (RTX series)
        gpu_count = record.get('gpu_count', 1)
        per_gpu_price = record['price'] / max(gpu_count, 1)

        if per_gpu_price < 0.25:
            logger.warning(f"Per-GPU price too low: ${per_gpu_price:.2f}/GPU")
            return False

        if per_gpu_price > 12.00:
            logger.warning(f"Per-GPU price too high: ${per_gpu_price:.2f}/GPU (max $12/GPU)")
            return False

        return True


def collect_globalscale_pricing() -> List[Dict[str, Any]]:
    """Main entry point for Global Scale pricing collection"""
    collector = GlobalScaleCollector()
    return collector.collect_pricing_data()


if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO,
        format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
    )

    pricing_data = collect_globalscale_pricing()
    print(f"\n{'='*60}")
    print(f"Collected {len(pricing_data)} Global Scale pricing records")
    print(f"{'='*60}\n")

    for record in pricing_data:
        gpu_count = record['gpu_count']
        total_price = record['price']
        per_gpu_price = total_price / gpu_count
        print(f"  {record['instance_type']:20s} | "
              f"${per_gpu_price:6.2f}/GPU/hr × {gpu_count} = "
              f"${total_price:7.2f}/hr | "
              f"{record['pricing_model']}")
