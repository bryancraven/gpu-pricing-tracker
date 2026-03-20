#!/usr/bin/env python3
"""
Cirrascale GPU Pricing Collector
Scrapes real pricing from https://www.cirrascale.com/pricing
Supports multiple contract terms: Annual, Monthly, 3-Month, 6-Month
"""

import requests
import logging
import re
from typing import List, Dict, Any, Optional
from datetime import datetime
from bs4 import BeautifulSoup

logger = logging.getLogger(__name__)


class CirrascaleCollector:
    """
    Cirrascale pricing collector - scrapes live pricing from website

    Pricing structure:
    - All prices are monthly totals (per server per month)
    - Per-GPU-hour equivalents are displayed on the website
    - Contract terms: Annual (1yr), Monthly, 3-Month, 6-Month
    """

    def __init__(self):
        self.provider = "cirrascale"
        self.base_url = "https://www.cirrascale.com"
        self.pricing_url = f"{self.base_url}/pricing"
        self.session = requests.Session()
        self.session.headers.update({
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
            'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8',
            'Accept-Language': 'en-US,en;q=0.5',
            'Accept-Encoding': 'gzip, deflate, br',
            'DNT': '1',
            'Connection': 'keep-alive',
            'Cache-Control': 'no-cache'
        })

        # Map contract term text to pricing_model
        self.term_mapping = {
            'annual term': 'reserved_1yr',
            'monthly term': 'monthly_contract',
            '3-month term': '3_month',
            '6-month term': '6_month',
        }

        # GPU type normalization for our database
        self.gpu_type_mapping = {
            'b200': 'B200',
            'h200': 'H200_SXM',
            'h100': 'H100_SXM',
            'a100': 'A100',
            'mi300x': 'MI300X',
            'mi250': 'MI250',
            'rtx a6000': 'RTX_A6000',
            'rtx a5000': 'RTX_A5000',
            'rtx a4000': 'RTX_A4000',
            'rtx pro 6000': 'RTX_PRO_6000',
            'ai 100 ultra': 'QUALCOMM_AI100',
            'ai 100 pro': 'QUALCOMM_AI100',
        }

    def collect_pricing_data(self) -> List[Dict[str, Any]]:
        """
        Collect Cirrascale GPU pricing data by scraping the website
        Returns list of pricing records
        """
        logger.info(f"Starting {self.provider} pricing collection from {self.pricing_url}")

        try:
            response = self.session.get(self.pricing_url, timeout=30)
            response.raise_for_status()

            soup = BeautifulSoup(response.text, 'html.parser')
            pricing_data = self._parse_pricing_page(soup)

            if not pricing_data:
                logger.warning(f"No pricing data extracted from {self.provider}")
                return []

            # Validate all records
            validated = [r for r in pricing_data if self.validate_pricing_record(r)]
            logger.info(f"Collected {len(validated)} valid pricing records from {self.provider} (scraped {len(pricing_data)} total)")

            return validated

        except requests.RequestException as e:
            logger.error(f"Failed to fetch {self.provider} pricing page: {e}")
            return []
        except Exception as e:
            logger.error(f"Error parsing {self.provider} pricing: {e}")
            return []

    def _parse_pricing_page(self, soup: BeautifulSoup) -> List[Dict[str, Any]]:
        """
        Parse the pricing page HTML to extract all GPU pricing
        """
        pricing_records = []
        seen_keys = set()  # For deduplication

        # Find all plan sections
        plan_sections = soup.find_all('div', class_='plan')
        logger.debug(f"Found {len(plan_sections)} plan sections")

        for plan in plan_sections:
            # Look for GPU configuration in plan-trigger__text--secondary
            trigger = plan.find('div', class_='plan-trigger__text--secondary')
            if not trigger:
                continue

            config_text = trigger.get_text(strip=True)
            logger.debug(f"Processing config: {config_text}")

            # Parse GPU count and type from config text (e.g., "8X NVIDIA B200")
            gpu_info = self._parse_gpu_config(config_text)
            if not gpu_info:
                continue

            gpu_type, gpu_count, is_clustered = gpu_info

            # Find pricing options within this plan
            plan_options = plan.find('div', class_='plan-options')
            if not plan_options:
                continue

            options = plan_options.find_all('div', class_='option')

            for option in options:
                record = self._parse_pricing_option(option, gpu_type, gpu_count, config_text, is_clustered)
                if record:
                    # Deduplicate by (instance_type, pricing_model, price)
                    key = (record['instance_type'], record['pricing_model'], record['price'])
                    if key not in seen_keys:
                        seen_keys.add(key)
                        pricing_records.append(record)
                    else:
                        logger.debug(f"Skipping duplicate: {record['instance_type']} {record['pricing_model']}")

        return pricing_records

    def _parse_gpu_config(self, config_text: str) -> Optional[tuple]:
        """
        Parse GPU configuration text to extract GPU type and count
        Returns: (gpu_type, gpu_count, is_clustered) or None
        """
        # Normalize text: fix UTF-8 mis-decoded non-breaking spaces and other chars
        # Common pattern: Â\xa0 is a mis-decoded UTF-8 non-breaking space
        config_text = config_text.replace('Â\xa0', ' ')
        config_text = config_text.replace('Â', '')
        config_text = config_text.replace('\xa0', ' ')
        config_text = config_text.replace('\u00a0', ' ')
        # Normalize multiple spaces
        config_text = ' '.join(config_text.split())
        config_lower = config_text.lower()

        # Check for clustered configuration
        is_clustered = 'cluster' in config_lower or '16+' in config_lower

        # Extract GPU count (e.g., "8X", "4X")
        count_match = re.search(r'(\d+)[xX]', config_text)
        gpu_count = int(count_match.group(1)) if count_match else 8

        # Determine GPU type
        gpu_type = None

        if 'b200' in config_lower:
            gpu_type = 'B200'
        elif 'h200' in config_lower:
            gpu_type = 'H200_SXM'
        elif 'h100' in config_lower:
            gpu_type = 'H100_SXM'
        elif 'mi300x' in config_lower:
            gpu_type = 'MI300X'
        elif 'mi250' in config_lower:
            gpu_type = 'MI250'
        elif 'a100' in config_lower:
            # Distinguish 40GB vs 80GB
            if '40gb' in config_lower or '40 gb' in config_lower:
                gpu_type = 'A100_40GB'
            else:
                gpu_type = 'A100'  # Default to 80GB
        elif 'rtx pro 6000' in config_lower or 'rtx6000' in config_lower.replace(' ', ''):
            if 'blackwell' in config_lower or 'bse' in config_lower:
                gpu_type = 'RTX_PRO_6000_BSE'
            else:
                gpu_type = 'RTX_PRO_6000'
        elif 'rtx a6000' in config_lower or 'a6000' in config_lower:
            gpu_type = 'RTX_A6000'
        elif 'rtx a5000' in config_lower or 'a5000' in config_lower:
            gpu_type = 'RTX_A5000'
        elif 'rtx a4000' in config_lower or 'a4000' in config_lower:
            gpu_type = 'RTX_A4000'
        elif 'ai 100' in config_lower or 'ai100' in config_lower:
            # Skip Qualcomm AI accelerators - not GPUs we track
            return None

        if not gpu_type:
            logger.debug(f"Could not determine GPU type from: {config_text}")
            return None

        return (gpu_type, gpu_count, is_clustered)

    def _parse_pricing_option(self, option_div, gpu_type: str, gpu_count: int,
                              config_text: str, is_clustered: bool) -> Optional[Dict[str, Any]]:
        """
        Parse a single pricing option div to extract pricing details
        """
        # Get price text
        price_div = option_div.find('div', class_='option__price')
        if not price_div:
            return None

        price_text = price_div.get_text(strip=True)

        # Skip "Contact Us" or special pricing
        if 'contact' in price_text.lower() or not '$' in price_text:
            return None

        # Handle "As low as $X.XX" format (for clustered pricing)
        if 'as low as' in price_text.lower():
            # Extract per-GPU-hour price directly
            match = re.search(r'\$([0-9,.]+)', price_text)
            if match:
                per_gpu_hour = float(match.group(1).replace(',', ''))
                return self._create_record(
                    gpu_type=gpu_type,
                    gpu_count=gpu_count,
                    per_gpu_hour=per_gpu_hour,
                    pricing_model='clustered',
                    config_text=config_text,
                    is_clustered=True
                )
            return None

        # Get term (Annual, Monthly, 3-Month, 6-Month)
        term_div = option_div.find('div', class_='option__duration')
        if not term_div:
            return None

        term_text = term_div.get_text(strip=True).lower()
        pricing_model = self.term_mapping.get(term_text, 'monthly_contract')

        # Get per-GPU-hour equivalent if available
        hr_div = option_div.find('div', class_='option__duration__hr')
        per_gpu_hour = None

        if hr_div:
            hr_text = hr_div.get_text(strip=True)
            # Extract price from "$X.XX/GPUhr" format
            match = re.search(r'\$([0-9,.]+)/GPU', hr_text, re.IGNORECASE)
            if match:
                per_gpu_hour = float(match.group(1).replace(',', ''))

        # If no per-GPU-hour found, calculate from monthly price
        if per_gpu_hour is None:
            # Extract monthly price
            match = re.search(r'\$([0-9,]+)', price_text)
            if match:
                monthly_price = float(match.group(1).replace(',', ''))
                # Calculate per-GPU-hour: monthly_price / (730 hours/month) / gpu_count
                per_gpu_hour = monthly_price / 730 / gpu_count

        if per_gpu_hour is None:
            return None

        return self._create_record(
            gpu_type=gpu_type,
            gpu_count=gpu_count,
            per_gpu_hour=per_gpu_hour,
            pricing_model=pricing_model,
            config_text=config_text,
            is_clustered=is_clustered
        )

    def _create_record(self, gpu_type: str, gpu_count: int, per_gpu_hour: float,
                       pricing_model: str, config_text: str, is_clustered: bool) -> Dict[str, Any]:
        """
        Create a standardized pricing record
        """
        # Build instance name
        if is_clustered:
            instance_name = f"{gpu_type.lower()}-{gpu_count}x-clustered"
        else:
            instance_name = f"{gpu_type.lower()}-{gpu_count}x"

        # Clean up instance name
        instance_name = instance_name.replace('_', '-').lower()

        # Determine GPU memory based on type
        gpu_memory = self._get_gpu_memory(gpu_type)

        record = {
            'provider': self.provider,
            'instance_type': instance_name,
            'region': 'us-west',  # Cirrascale is US-based
            'availability_zone': None,
            'pricing_model': pricing_model,
            'contract_length': self._get_contract_length(pricing_model),
            'price': round(per_gpu_hour, 4),  # Per-GPU-hour price
            'price_type': 'per_gpu',  # Store as per-GPU price
            'currency': 'USD',
            'unit': 'hour',
            'gpu_type': gpu_type,
            'gpu_count': gpu_count,
            'gpu_memory': gpu_memory,
            'snapshot_date': datetime.now().isoformat()
        }

        logger.debug(f"Created record: {instance_name} @ ${per_gpu_hour:.2f}/GPU/hr ({pricing_model})")
        return record

    def _get_gpu_memory(self, gpu_type: str) -> str:
        """Get GPU memory for a given GPU type"""
        memory_map = {
            'B200': '192GB',
            'H200_SXM': '141GB',
            'H100_SXM': '80GB',
            'A100': '80GB',
            'A100_40GB': '40GB',
            'MI300X': '192GB',
            'MI250': '128GB',
            'RTX_A6000': '48GB',
            'RTX_A5000': '24GB',
            'RTX_A4000': '16GB',
            'RTX_PRO_6000': '48GB',
            'RTX_PRO_6000_BSE': '96GB',
        }
        return memory_map.get(gpu_type, 'Unknown')

    def _get_contract_length(self, pricing_model: str) -> str:
        """Get contract length description for pricing model"""
        length_map = {
            'reserved_1yr': '12 months',
            'monthly_contract': '1 month',
            '3_month': '3 months',
            '6_month': '6 months',
            'clustered': 'monthly (16+ node minimum)',
        }
        return length_map.get(pricing_model, 'monthly')

    def validate_pricing_record(self, record: Dict[str, Any]) -> bool:
        """Validate pricing record has required fields and reasonable values"""
        required_fields = ['provider', 'instance_type', 'region', 'pricing_model', 'price', 'gpu_type']

        for field in required_fields:
            if field not in record or record[field] is None:
                logger.warning(f"Missing required field: {field}")
                return False

        # Validate price is a positive number
        if not isinstance(record['price'], (int, float)) or record['price'] <= 0:
            logger.warning(f"Invalid price: {record['price']}")
            return False

        # Validate price is in reasonable per-GPU-hour range
        # Cirrascale prices range from ~$0.27/GPU/hr (RTX A4000) to ~$6.00/GPU/hr (B200)
        if record['price'] < 0.10 or record['price'] > 10.0:
            logger.warning(f"Price out of range: ${record['price']}/GPU/hr for {record['instance_type']}")
            return False

        return True


def collect_cirrascale_pricing() -> List[Dict[str, Any]]:
    """Main entry point for Cirrascale pricing collection"""
    collector = CirrascaleCollector()
    return collector.collect_pricing_data()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
    pricing_data = collect_cirrascale_pricing()

    print(f"\nCollected {len(pricing_data)} Cirrascale pricing records\n")

    # Group by GPU type for display
    by_gpu = {}
    for record in pricing_data:
        gpu = record['gpu_type']
        if gpu not in by_gpu:
            by_gpu[gpu] = []
        by_gpu[gpu].append(record)

    for gpu_type in sorted(by_gpu.keys()):
        print(f"\n{gpu_type}:")
        for record in sorted(by_gpu[gpu_type], key=lambda x: (x['instance_type'], x['pricing_model'])):
            print(f"  {record['instance_type']:30} {record['pricing_model']:20} ${record['price']:.2f}/GPU/hr")
