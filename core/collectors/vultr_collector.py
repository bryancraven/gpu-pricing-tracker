#!/usr/bin/env python3
"""
VULTR GPU Pricing Collector
Collects GPU pricing data from VULTR Cloud including:
- On-demand pricing for NVIDIA GPUs (H100, L40S, GH200, A100)
- Preemptible/spot pricing for AMD GPUs (MI300X, MI325X, MI355X)
- Prepaid contract pricing for all GPUs

Fixed Dec 15, 2025: Proper extraction of on-demand, spot, and contract pricing
"""

import requests
import logging
import re
from typing import List, Dict, Any, Optional
from datetime import datetime
from bs4 import BeautifulSoup

logger = logging.getLogger(__name__)


class VultrCollector:
    """
    VULTR pricing collector for GPU instances
    Critical provider for MI325X (latest AMD GPUs) and competitive H100/B200 pricing
    """

    def __init__(self):
        self.provider = "vultr"
        self.base_url = "https://www.vultr.com"
        self.pricing_url = f"{self.base_url}/pricing/"
        self.bare_metal_url = f"{self.base_url}/products/bare-metal/"
        self.session = requests.Session()
        self.session.headers.update({
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
            'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8',
            'Accept-Language': 'en-US,en;q=0.5',
            'Accept-Encoding': 'gzip, deflate',
            'DNT': '1',
            'Connection': 'keep-alive'
        })

        # GPU configurations with expected pricing types
        # NVIDIA GPUs show on-demand pricing in tables
        # AMD GPUs show preemptible (spot) pricing in tables
        self.gpu_configs = {
            # NVIDIA GPUs - on-demand pricing
            'NVIDIA HGX H100': {'gpu_type': 'H100_SXM', 'pricing_model': 'on_demand', 'gpu_count': 8, 'memory': '80GB'},
            'NVIDIA L40S': {'gpu_type': 'L40S', 'pricing_model': 'on_demand', 'gpu_count': 8, 'memory': '48GB'},
            'NVIDIA GH200': {'gpu_type': 'GH200', 'pricing_model': 'on_demand', 'gpu_count': 8, 'memory': '96GB'},
            'NVIDIA HGX A100': {'gpu_type': 'A100_SXM', 'pricing_model': 'on_demand', 'gpu_count': 8, 'memory': '80GB'},
            'NVIDIA A100 PCIe': {'gpu_type': 'A100_PCIe', 'pricing_model': 'on_demand', 'gpu_count': 8, 'memory': '80GB'},
            'NVIDIA HGX B200': {'gpu_type': 'B200_SXM', 'pricing_model': 'on_demand', 'gpu_count': 8, 'memory': '192GB'},
            # AMD GPUs - preemptible (spot) pricing
            'AMD MI355X': {'gpu_type': 'MI355X', 'pricing_model': 'spot', 'gpu_count': 8, 'memory': '288GB'},
            'AMD MI325X': {'gpu_type': 'MI325X', 'pricing_model': 'spot', 'gpu_count': 8, 'memory': '256GB'},
            'AMD MI300X': {'gpu_type': 'MI300X', 'pricing_model': 'spot', 'gpu_count': 8, 'memory': '192GB'},
        }

        # Contract term mappings
        self.contract_terms = {
            '48-month': '4_year',
            '48 month': '4_year',
            '36-month': 'reserved_3yr',
            '36 month': 'reserved_3yr',
            '24-month': '2_year',
            '24 month': '2_year',
            '12-month': 'reserved_1yr',
            '12 month': 'reserved_1yr',
        }

    def collect_pricing_data(self) -> List[Dict[str, Any]]:
        """
        Collect VULTR GPU pricing data
        Returns list of pricing records
        """
        logger.info(f"Starting {self.provider} pricing collection")
        pricing_data = []

        try:
            response = self.session.get(self.pricing_url, timeout=30)
            response.raise_for_status()

            soup = BeautifulSoup(response.text, 'html.parser')
            page_text = soup.get_text(separator=' ', strip=True)

            # Extract pricing for each GPU configuration
            for gpu_name, config in self.gpu_configs.items():
                records = self._extract_gpu_pricing(soup, page_text, gpu_name, config)
                pricing_data.extend(records)

            # Also get bare metal contract pricing
            bare_metal_records = self._extract_bare_metal_pricing()

            # Merge, avoiding duplicates (prefer table prices over bare metal)
            seen_keys = set()
            for record in pricing_data:
                key = (record['gpu_type'], record['pricing_model'])
                seen_keys.add(key)

            for record in bare_metal_records:
                key = (record['gpu_type'], record['pricing_model'])
                if key not in seen_keys:
                    pricing_data.append(record)
                    seen_keys.add(key)

            logger.info(f"Collected {len(pricing_data)} unique pricing records from {self.provider}")
            return pricing_data

        except Exception as e:
            logger.error(f"Error collecting {self.provider} pricing: {str(e)}")
            return []

    def _extract_gpu_pricing(self, soup: BeautifulSoup, page_text: str,
                            gpu_name: str, config: Dict) -> List[Dict[str, Any]]:
        """Extract pricing for a specific GPU from the pricing page"""
        records = []
        gpu_type = config['gpu_type']
        pricing_model = config['pricing_model']
        gpu_count = config['gpu_count']
        memory = config['memory']

        try:
            # Find the exact header for this GPU
            # Look for h3 tags containing the GPU name
            gpu_headers = soup.find_all(['h3', 'h2'])
            target_header = None

            for header in gpu_headers:
                header_text = header.get_text(strip=True)
                if gpu_name.lower() in header_text.lower():
                    target_header = header
                    break

            if not target_header:
                return records

            # Find the immediate parent subsection
            parent = target_header.parent
            for _ in range(5):  # Don't go too far up
                if parent is None:
                    break
                if parent.name in ['div', 'section'] and parent.get('class'):
                    classes = ' '.join(parent.get('class', []))
                    if 'pricing__subsection' in classes:
                        break
                parent = parent.parent

            if parent is None:
                return records

            section_text = parent.get_text(separator=' ', strip=True)

            # Verify this section actually mentions our GPU
            if gpu_name.lower() not in section_text.lower():
                return records

            # 1. Extract table pricing (on-demand or preemptible)
            # Look for pricing table within this specific section
            pricing_table = parent.find('div', class_=re.compile('pt__body'))
            if pricing_table:
                price_cells = pricing_table.find_all('div', class_=re.compile('pt__cell.*price'))
            else:
                price_cells = parent.find_all('div', class_=re.compile('pt__cell.*price'))

            for cell in price_cells:
                cell_text = cell.get_text(strip=True)
                # Match patterns like $2.990/GPU/hr - text after get_text() strips tags
                # Format is "$2.990/GPU/hr" after BeautifulSoup strips the <strong> tags
                price_match = re.search(r'\$(\d+\.\d+)/GPU/hr', cell_text)
                if price_match:
                    price_per_gpu = float(price_match.group(1))
                    total_price = price_per_gpu * gpu_count

                    record = self._create_record(
                        gpu_type=gpu_type,
                        pricing_model=pricing_model,
                        price=total_price,
                        gpu_count=gpu_count,
                        memory=memory,
                        price_per_gpu=price_per_gpu
                    )

                    if self.validate_pricing_record(record):
                        records.append(record)
                        logger.info(f"Found {gpu_type} {pricing_model} pricing: ${price_per_gpu}/GPU/hr (${total_price:.2f}/instance)")
                        break  # Only take first table price

            # 2. Extract prepaid/contract pricing from description
            # Pattern: "36-month prepaid pricing starts at $X.XXX/GPU/hr"
            # Also: "24-month prepaid pricing for AMD MI300X GPUs starts at $1.850/GPU/hr"
            prepaid_patterns = [
                r'(\d+)-month prepaid pricing[^$]*\$(\d+\.?\d*)/GPU/hr',
                r'(\d+)-month prepaid pricing for[^$]*starts at \$(\d+\.?\d*)/GPU/hr',
            ]

            for pattern in prepaid_patterns:
                prepaid_match = re.search(pattern, section_text, re.IGNORECASE)
                if prepaid_match:
                    months = prepaid_match.group(1)
                    price_per_gpu = float(prepaid_match.group(2))
                    total_price = price_per_gpu * gpu_count

                    # Map contract term
                    contract_key = f'{months}-month'
                    contract_model = self.contract_terms.get(contract_key, f'reserved_{months}month')

                    record = self._create_record(
                        gpu_type=gpu_type,
                        pricing_model=contract_model,
                        price=total_price,
                        gpu_count=gpu_count,
                        memory=memory,
                        price_per_gpu=price_per_gpu,
                        contract_length=f'{months}_months'
                    )

                    if self.validate_pricing_record(record):
                        records.append(record)
                        logger.info(f"Found {gpu_type} contract pricing: ${price_per_gpu}/GPU/hr ({months}-month)")
                    break  # Only take first contract price

        except Exception as e:
            logger.error(f"Error extracting {gpu_name} pricing: {str(e)}")

        return records

    def _extract_bare_metal_pricing(self) -> List[Dict[str, Any]]:
        """Extract GPU pricing from Vultr bare metal page (contract pricing)"""
        pricing_records = []

        try:
            response = self.session.get(self.bare_metal_url, timeout=30)
            response.raise_for_status()

            soup = BeautifulSoup(response.text, 'html.parser')

            # GPU mapping for bare metal page
            gpu_mapping = {
                'H100': ('H100_SXM', 8, '80GB'),
                'HGX H100': ('H100_SXM', 8, '80GB'),
                'MI300X': ('MI300X', 8, '192GB'),
                'MI325X': ('MI325X', 8, '256GB'),
                'GH200': ('GH200', 8, '96GB'),
                'B200': ('B200_SXM', 8, '192GB'),
                'L40S': ('L40S', 8, '48GB'),
                'A100': ('A100_SXM', 8, '80GB'),
                'HGX A100': ('A100_SXM', 8, '80GB'),
            }

            # Find GPU mentions and their prices
            for gpu_name, (gpu_type, gpu_count, memory) in gpu_mapping.items():
                # Find sections containing this GPU
                gpu_mentions = soup.find_all(string=re.compile(f'{gpu_name}', re.IGNORECASE))

                for mention in gpu_mentions:
                    # Navigate up to find the containing card
                    parent = mention.parent
                    card = None

                    for _ in range(10):
                        if parent is None:
                            break
                        if parent.name in ['div', 'article', 'section']:
                            text = parent.get_text(separator=' ', strip=True)
                            # Check if this contains "Starting from" pricing
                            if 'Starting from' in text and '$' in text and gpu_name in text:
                                card = parent
                                break
                        parent = parent.parent

                    if card:
                        card_text = card.get_text(separator=' ', strip=True)

                        # Extract the starting price
                        price_match = re.search(r'Starting from \$(\d+\.?\d*)\s*/GPU/hour', card_text)
                        if price_match:
                            price_per_gpu = float(price_match.group(1))
                            total_price = price_per_gpu * gpu_count

                            # This is contract/reserved pricing
                            record = self._create_record(
                                gpu_type=gpu_type,
                                pricing_model='reserved_1yr',  # Bare metal "starting from" is typically 1yr minimum
                                price=total_price,
                                gpu_count=gpu_count,
                                memory=memory,
                                price_per_gpu=price_per_gpu,
                                contract_length='12_months'
                            )

                            if self.validate_pricing_record(record):
                                pricing_records.append(record)
                                logger.info(f"Found {gpu_type} bare metal contract pricing: ${price_per_gpu}/GPU/hr")
                                break  # Only take first price for this GPU

        except Exception as e:
            logger.error(f"Error extracting bare metal pricing: {str(e)}")

        return pricing_records

    def _create_record(self, gpu_type: str, pricing_model: str, price: float,
                      gpu_count: int, memory: str, price_per_gpu: float = None,
                      contract_length: str = None) -> Dict[str, Any]:
        """Create a standardized pricing record"""
        return {
            'provider': self.provider,
            'instance_type': f"{gpu_type}x{gpu_count}",
            'region': 'global',
            'availability_zone': None,
            'pricing_model': pricing_model,
            'contract_length': contract_length,
            'price': price,
            'price_type': 'total_instance',
            'currency': 'USD',
            'unit': 'hour',
            'gpu_type': gpu_type,
            'gpu_count': gpu_count,
            'gpu_memory': memory,
            'snapshot_date': datetime.now().isoformat()
        }

    def validate_pricing_record(self, record: Dict[str, Any]) -> bool:
        """Validate pricing record has required fields and reasonable values"""
        required_fields = ['provider', 'instance_type', 'region', 'pricing_model', 'price', 'gpu_type']

        for field in required_fields:
            if field not in record or record[field] is None:
                return False

        # Validate price is reasonable
        # For 8-GPU instances, total should be between $4 and $400/hr
        price = record.get('price', 0)
        gpu_count = record.get('gpu_count', 8)

        if not isinstance(price, (int, float)) or price <= 0:
            return False

        # Per-GPU price should be between $0.50 and $50
        per_gpu = price / gpu_count
        if per_gpu < 0.5 or per_gpu > 50:
            return False

        return True


def collect_vultr_pricing() -> List[Dict[str, Any]]:
    """Main entry point for VULTR pricing collection"""
    collector = VultrCollector()
    return collector.collect_pricing_data()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    pricing_data = collect_vultr_pricing()
    print(f"\nCollected {len(pricing_data)} VULTR pricing records:")
    for record in pricing_data:
        per_gpu = record['price'] / record['gpu_count']
        print(f"  {record['gpu_type']:12} | {record['pricing_model']:15} | ${per_gpu:.2f}/GPU | ${record['price']:.2f}/instance")
