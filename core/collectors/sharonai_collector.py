#!/usr/bin/env python3
"""
SharonAI GPU Pricing Collector
Collects GPU pricing data from sharonai.com (Tier 2 cloud provider)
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

class SharonAICollector:
    """
    SharonAI pricing collector for GPU instances
    Tier 2 cloud provider with H100 NVL, H200, L40s, A40, and AMD MI300X
    """

    def __init__(self):
        self.provider = "sharonai"
        self.base_url = "https://sharonai.com"
        self.pricing_url = f"{self.base_url}/cloud-pricing/"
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
            'H100_NVL': {
                'gpu_memory': '94GB',
                'typical_count': 1,  # NVL typically single GPU
                'vram': '94GB'
            },
            'H200': {
                'gpu_memory': '141GB',
                'typical_count': 8,
                'vram': '141GB'
            },
            'H100_SXM': {
                'gpu_memory': '80GB',
                'typical_count': 8,
                'vram': '80GB'
            },
            'L40S': {
                'gpu_memory': '48GB',
                'typical_count': 8,
                'vram': '48GB'
            },
            'A40': {
                'gpu_memory': '48GB',
                'typical_count': 8,
                'vram': '48GB'
            },
            'MI300X': {
                'gpu_memory': '192GB',
                'typical_count': 8,
                'vram': '192GB'
            }
        }

    def collect_pricing_data(self) -> List[Dict[str, Any]]:
        """
        Collect SharonAI GPU pricing data
        Returns list of pricing records
        """
        logger.info(f"Starting {self.provider} pricing collection")
        pricing_data = []

        try:
            # Get pricing page
            response = self.session.get(self.pricing_url, timeout=30)
            response.raise_for_status()

            soup = BeautifulSoup(response.text, 'html.parser')

            # Extract GPU pricing from page content
            pricing_data.extend(self._extract_gpu_pricing(soup))

            if not pricing_data:
                logger.warning("No pricing data found - SharonAI page structure may have changed")

            logger.info(f"Collected {len(pricing_data)} pricing records from {self.provider}")
            return pricing_data

        except Exception as e:
            logger.error(f"Error collecting {self.provider} pricing: {str(e)}")
            return []

    def _extract_gpu_pricing(self, soup: BeautifulSoup) -> List[Dict[str, Any]]:
        """Extract GPU pricing from SharonAI pricing page"""
        pricing_records = []

        try:
            # Strategy 1: Look for traditional HTML tables
            tables = soup.find_all('table')
            if tables:
                for table in tables:
                    table_text = table.get_text()
                    # Check if this table contains GPU pricing
                    if any(gpu in table_text.upper() for gpu in ['H100', 'H200', 'L40', 'A40', 'MI300']):
                        pricing_records.extend(self._parse_pricing_table(table))
                        if pricing_records:  # Found data, stop
                            return pricing_records

            # Strategy 2: Look for Elementor grid/flex containers
            pricing_records.extend(self._parse_elementor_grid(soup))
            if pricing_records:
                return pricing_records

            # Strategy 3: Parse structured text content
            pricing_records.extend(self._parse_text_content(soup))

        except Exception as e:
            logger.error(f"Error extracting GPU pricing: {str(e)}")

        return pricing_records

    def _parse_pricing_table(self, table) -> List[Dict[str, Any]]:
        """Parse traditional HTML table for GPU instances"""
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
                    if 'gpu' in header_text and ('type' in header_text or 'model' in header_text):
                        column_mapping['model'] = idx
                    elif 'starting' in header_text or 'price' in header_text:
                        column_mapping['price'] = idx
                    elif 'memory' in header_text or 'vram' in header_text:
                        column_mapping['memory'] = idx

            # Parse data rows
            for row in rows[1:]:  # Skip header
                cells = row.find_all(['td', 'th'])
                if len(cells) < 2:
                    continue

                # Extract GPU model
                model_idx = column_mapping.get('model', 0)
                if model_idx < len(cells):
                    model_text = cells[model_idx].get_text(strip=True)
                    gpu_type = self._detect_gpu_type(model_text)

                    if gpu_type:
                        # Extract price
                        price_idx = column_mapping.get('price', 1)
                        if price_idx < len(cells):
                            price_text = cells[price_idx].get_text(strip=True)
                            per_gpu_price = self._extract_price(price_text)

                            if per_gpu_price:
                                record = self._create_record_for_gpu(gpu_type, per_gpu_price)
                                if record and self.validate_pricing_record(record):
                                    pricing_records.append(record)
                                    logger.info(f"Found {gpu_type}: ${per_gpu_price}/GPU/hr")

        except Exception as e:
            logger.error(f"Error parsing pricing table: {str(e)}")

        return pricing_records

    def _parse_elementor_grid(self, soup: BeautifulSoup) -> List[Dict[str, Any]]:
        """Parse Elementor grid/flex layout for GPU pricing"""
        pricing_records = []

        try:
            # Look for heading elements containing GPU model names
            headings = soup.find_all(['h1', 'h2', 'h3', 'h4', 'h5', 'h6'])

            for heading in headings:
                heading_text = heading.get_text(strip=True)
                gpu_type = self._detect_gpu_type(heading_text)

                if gpu_type:
                    # Look for price in nearby elements
                    # Check siblings and parent containers
                    container = heading.find_parent(['div', 'section', 'article'])
                    if container:
                        container_text = container.get_text()
                        per_gpu_price = self._extract_price(container_text)

                        if per_gpu_price:
                            record = self._create_record_for_gpu(gpu_type, per_gpu_price)
                            if record and self.validate_pricing_record(record):
                                pricing_records.append(record)
                                logger.info(f"Found {gpu_type}: ${per_gpu_price}/GPU/hr")

        except Exception as e:
            logger.error(f"Error parsing Elementor grid: {str(e)}")

        return pricing_records

    def _parse_text_content(self, soup: BeautifulSoup) -> List[Dict[str, Any]]:
        """Parse general text content for GPU pricing information"""
        pricing_records = []

        try:
            # Get all text content
            page_text = soup.get_text()

            # Look for all price patterns in the page first
            # Pattern: GPU name followed by price within reasonable distance
            gpu_patterns = {
                'H100_NVL': [r'H100[\s\-_]*NVL', r'NVIDIA[\s]+H100[\s]+NVL'],
                'L40S': [r'L40[Ss]', r'L40[\s]+[Ss]', r'NVIDIA[\s]+L40s'],
                'H200': [r'H200', r'NVIDIA[\s]+H200'],
                'A40': [r'(?<!RT)A40(?!\d)', r'NVIDIA[\s]+A40'],  # Avoid matching RTA40 or A400
                'MI300X': [r'MI300[Xx]', r'MI300[\s]+[Xx]', r'AMD[\s]+MI300X']
            }

            for gpu_type, patterns in gpu_patterns.items():
                found = False
                for pattern in patterns:
                    # Look for GPU name followed by price within next 200 characters
                    search_pattern = rf'({pattern})(.{{0,200}}?\$\s*(\d+\.?\d*))'

                    match = re.search(search_pattern, page_text, re.IGNORECASE | re.DOTALL)
                    if match:
                        try:
                            per_gpu_price = float(match.group(3))

                            # Validate price is reasonable ($0.25-$12.00 range)
                            if 0.25 <= per_gpu_price <= 12.00:
                                record = self._create_record_for_gpu(gpu_type, per_gpu_price)
                                if record and self.validate_pricing_record(record):
                                    pricing_records.append(record)
                                    logger.info(f"Found {gpu_type}: ${per_gpu_price}/GPU/hr (text content)")
                                    found = True
                                    break
                        except (ValueError, IndexError):
                            continue

                # If not found with first strategy, try reverse pattern (price before GPU name)
                if not found:
                    for pattern in patterns:
                        search_pattern = rf'\$\s*(\d+\.?\d*)(.{{0,200}}?{pattern})'
                        match = re.search(search_pattern, page_text, re.IGNORECASE | re.DOTALL)
                        if match:
                            try:
                                per_gpu_price = float(match.group(1))

                                if 0.25 <= per_gpu_price <= 12.00:
                                    record = self._create_record_for_gpu(gpu_type, per_gpu_price)
                                    if record and self.validate_pricing_record(record):
                                        pricing_records.append(record)
                                        logger.info(f"Found {gpu_type}: ${per_gpu_price}/GPU/hr (reverse pattern)")
                                        break
                            except (ValueError, IndexError):
                                continue

        except Exception as e:
            logger.error(f"Error parsing text content: {str(e)}")

        return pricing_records

    def _detect_gpu_type(self, text: str) -> Optional[str]:
        """Detect GPU type from text"""
        text_upper = text.upper()

        # Check in priority order
        if 'H100' in text_upper and 'NVL' in text_upper:
            return 'H100_NVL'
        elif 'H200' in text_upper:
            return 'H200'
        elif 'H100' in text_upper:
            return 'H100_SXM'  # Default H100 to SXM
        elif 'L40S' in text_upper or 'L40 S' in text:
            return 'L40S'
        elif 'A40' in text_upper and 'A400' not in text_upper:  # Avoid false positive
            return 'A40'
        elif 'MI300X' in text_upper or 'MI300 X' in text or 'MI 300X' in text:
            return 'MI300X'

        return None

    def _extract_price(self, price_text: str) -> Optional[float]:
        """Extract price from text, handling various formats"""
        # Handle "–" or empty cells
        if not price_text or price_text.strip() in ['–', '—', '-', 'N/A', 'Contact', 'Get in touch']:
            return None

        # Remove common text prefixes
        price_text = re.sub(r'(starting at|starts from|from|price:)', '', price_text, flags=re.IGNORECASE)
        price_text = price_text.strip()

        # Extract price with $ sign - match $X.XX pattern
        price_match = re.search(r'\$\s*(\d+\.?\d*)', price_text)
        if price_match:
            try:
                return float(price_match.group(1))
            except ValueError:
                pass

        # Try without $ sign
        price_match = re.search(r'(\d+\.\d+)', price_text)
        if price_match:
            try:
                return float(price_match.group(1))
            except ValueError:
                pass

        return None

    def _create_record_for_gpu(self, gpu_type: str, per_gpu_price: float) -> Optional[Dict[str, Any]]:
        """Create pricing records for a GPU type with typical configurations"""
        gpu_config = self.gpu_configs.get(gpu_type)
        if not gpu_config:
            logger.warning(f"Unknown GPU type: {gpu_type}")
            return None

        # For SharonAI, create single record with typical GPU count
        # (Can expand to multiple configs if website shows them)
        gpu_count = gpu_config['typical_count']
        gpu_memory = gpu_config['gpu_memory']

        # SharonAI shows per-GPU prices, multiply by gpu_count for total instance price
        total_price = per_gpu_price * gpu_count

        instance_type = f"{gpu_type.lower()}-{gpu_count}x"

        record = {
            'provider': self.provider,
            'instance_type': instance_type,
            'region': 'us-central',  # Default region, update if website specifies
            'availability_zone': None,
            'pricing_model': 'on_demand',  # Default, update if reserved pricing found
            'contract_length': None,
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
        gpu_count = record.get('gpu_count', 1)
        per_gpu_price = record['price'] / max(gpu_count, 1)

        if per_gpu_price < 0.25:
            logger.warning(f"Per-GPU price too low: ${per_gpu_price:.2f}/GPU")
            return False

        if per_gpu_price > 12.00:
            logger.warning(f"Per-GPU price too high: ${per_gpu_price:.2f}/GPU (max $12/GPU)")
            return False

        return True


def collect_sharonai_pricing() -> List[Dict[str, Any]]:
    """Main entry point for SharonAI pricing collection"""
    collector = SharonAICollector()
    return collector.collect_pricing_data()


if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO,
        format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
    )

    pricing_data = collect_sharonai_pricing()
    print(f"\n{'='*60}")
    print(f"Collected {len(pricing_data)} SharonAI pricing records")
    print(f"{'='*60}\n")

    for record in pricing_data:
        gpu_count = record['gpu_count']
        total_price = record['price']
        per_gpu_price = total_price / gpu_count
        print(f"  {record['instance_type']:20s} | "
              f"${per_gpu_price:6.2f}/GPU/hr × {gpu_count} = "
              f"${total_price:7.2f}/hr | "
              f"{record['pricing_model']}")
