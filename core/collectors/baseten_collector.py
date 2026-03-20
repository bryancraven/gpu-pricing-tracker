#!/usr/bin/env python3
"""
Baseten GPU Pricing Collector
Extracts dedicated deployment pricing from HTML tables

Features:
- Parses HTML table format (website redesigned Jan 2026)
- Per-minute pricing converted to per-hour
- No hardcoded fallback data - live scraping only

Rewritten: Jan 10, 2026 - Website changed from embedded JSON to HTML tables
"""

import requests
import logging
import re
import time
import random
from typing import List, Dict, Any, Optional
from datetime import datetime
from bs4 import BeautifulSoup

logger = logging.getLogger(__name__)


class BasetenCollector:
    """
    Baseten pricing collector for GPU instances
    Dedicated Deployments - pay for compute down to the minute

    Website format (Jan 2026):
    - HTML table with GPU Instances section
    - Per-minute pricing displayed (convert to per-hour)
    - GPU types: T4, L4, A10G, A100, H100 MIG, H100, B200
    """

    def __init__(self):
        self.provider = "baseten"
        self.base_url = "https://www.baseten.co"
        self.pricing_url = f"{self.base_url}/pricing/"

        # GPU type normalization mapping
        self.gpu_type_map = {
            'T4': 'T4',
            'L4': 'L4',
            'A10G': 'A10G',
            'A100': 'A100',
            'H100 MIG': 'H100_MIG',
            'H100': 'H100',
            'B200': 'B200',
        }

        # GPU memory from VRAM specs on website
        self.gpu_memory_map = {
            'T4': '16GB',
            'L4': '24GB',
            'A10G': '24GB',
            'A100': '80GB',
            'H100_MIG': '40GB',
            'H100': '80GB',
            'B200': '180GB',
        }

    def _get_session(self) -> requests.Session:
        """Create a fresh session with randomized headers"""
        session = requests.Session()

        # Rotate user agents
        user_agents = [
            'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
            'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
            'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
            'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Safari/605.1.15',
        ]

        session.headers.update({
            'User-Agent': random.choice(user_agents),
            'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8',
            'Accept-Language': 'en-US,en;q=0.9',
            'Accept-Encoding': 'gzip, deflate, br',
            'DNT': '1',
            'Connection': 'keep-alive',
            'Upgrade-Insecure-Requests': '1',
            'Sec-Fetch-Dest': 'document',
            'Sec-Fetch-Mode': 'navigate',
            'Sec-Fetch-Site': 'none',
            'Sec-Fetch-User': '?1',
            'Cache-Control': 'max-age=0',
        })

        return session

    def _fetch_page(self) -> Optional[str]:
        """
        Fetch pricing page with simple retry
        Returns HTML content or None if fetch fails
        """
        max_retries = 3

        for attempt in range(max_retries):
            try:
                if attempt > 0:
                    delay = 2 * (attempt + 1)
                    logger.info(f"Retry {attempt}/{max_retries} after {delay}s delay")
                    time.sleep(delay)

                session = self._get_session()
                response = session.get(self.pricing_url, timeout=30)
                response.raise_for_status()

                html = response.text

                # Verify we got a reasonable page
                if len(html) < 10000:
                    logger.warning(f"Page too small ({len(html)} bytes)")
                    continue

                # Check for pricing section markers
                if 'Dedicated Deployments' not in html and 'GPU Instances' not in html:
                    logger.warning("Page missing pricing section markers")
                    continue

                logger.info(f"Successfully fetched page ({len(html)} bytes)")
                return html

            except requests.exceptions.RequestException as e:
                logger.warning(f"Request error on attempt {attempt + 1}: {e}")
                continue

        logger.error(f"Failed to fetch pricing page after {max_retries} attempts")
        return None

    def collect_pricing_data(self) -> List[Dict[str, Any]]:
        """
        Collect Baseten GPU pricing data

        Strategy:
        1. Fetch HTML page with retry
        2. Parse HTML tables for GPU pricing
        3. Convert per-minute to per-hour
        """
        logger.info(f"Starting {self.provider} pricing collection")

        # Fetch page
        html = self._fetch_page()

        if html is None:
            logger.error(f"Failed to fetch {self.provider} pricing page")
            return []

        # Extract pricing from HTML tables
        pricing_data = self._extract_from_html_tables(html)

        if pricing_data:
            logger.info(f"Collected {len(pricing_data)} pricing records from {self.provider}")
        else:
            logger.warning(f"No pricing data extracted from {self.provider}")

        return pricing_data

    def _extract_from_html_tables(self, html: str) -> List[Dict[str, Any]]:
        """
        Extract GPU pricing from HTML tables (new website format Jan 2026)

        Website structure:
        - "Dedicated Deployments" section has GPU pricing table
        - Each row: GPU name | VRAM | Price per minute
        - Need to convert per-minute to per-hour (* 60)
        """
        pricing_records = []
        seen_gpus = set()  # Dedupe by GPU name

        try:
            soup = BeautifulSoup(html, 'html.parser')

            # Find all tables on the page
            tables = soup.find_all('table')
            logger.debug(f"Found {len(tables)} tables on page")

            for table in tables:
                # Look for GPU-related content in table
                table_text = table.get_text()

                # Check if this table has GPU pricing indicators
                has_gpu_content = any(gpu in table_text for gpu in ['T4', 'L4', 'A10G', 'A100', 'H100', 'B200'])
                has_price_content = '$' in table_text or '/min' in table_text or 'minute' in table_text.lower()

                if not (has_gpu_content and has_price_content):
                    continue

                logger.debug("Found GPU pricing table")

                # Parse table rows
                rows = table.find_all('tr')
                for row in rows:
                    cells = row.find_all(['td', 'th'])
                    if len(cells) < 2:
                        continue

                    # Extract text from cells
                    cell_texts = [cell.get_text(strip=True) for cell in cells]

                    # Find GPU name in cells
                    gpu_name = None
                    price_per_min = None
                    vram = None

                    for i, text in enumerate(cell_texts):
                        # Check for GPU name
                        for known_gpu in self.gpu_type_map.keys():
                            if known_gpu in text and known_gpu not in text.replace(known_gpu, ''):
                                # Exact or close match
                                if text == known_gpu or text.startswith(known_gpu):
                                    gpu_name = known_gpu
                                    break

                        # Check for price (e.g., "$0.01052" or "$0.01052/min")
                        price_match = re.search(r'\$?([\d.]+)(?:/min)?', text)
                        if price_match and '.' in price_match.group(1):
                            potential_price = float(price_match.group(1))
                            # Per-minute prices are typically < $1 for GPUs
                            if 0.001 < potential_price < 1.0:
                                price_per_min = potential_price

                        # Check for VRAM (e.g., "16 GiB" or "80GB")
                        vram_match = re.search(r'(\d+)\s*(?:GiB|GB)', text, re.IGNORECASE)
                        if vram_match:
                            vram = f"{vram_match.group(1)}GB"

                    # If we found a GPU and price, create record
                    if gpu_name and price_per_min:
                        # Skip if already seen
                        if gpu_name in seen_gpus:
                            continue
                        seen_gpus.add(gpu_name)

                        # Convert per-minute to per-hour
                        price_per_hour = price_per_min * 60

                        # Normalize GPU type
                        gpu_type = self.gpu_type_map.get(gpu_name, gpu_name)

                        # Get VRAM from parsed or fallback
                        if not vram:
                            vram = self.gpu_memory_map.get(gpu_type, 'Unknown')

                        # Create instance type name
                        instance_type = f"baseten-{gpu_name.lower().replace(' ', '-')}"

                        record = {
                            'provider': self.provider,
                            'instance_type': instance_type,
                            'region': 'us-central',
                            'availability_zone': None,
                            'pricing_model': 'on_demand',
                            'contract_length': None,
                            'price': round(price_per_hour, 2),
                            'price_type': 'per_gpu',
                            'currency': 'USD',
                            'unit': 'hour',
                            'gpu_type': gpu_type,
                            'gpu_count': 1,
                            'gpu_memory': vram,
                            'snapshot_date': datetime.now().strftime('%Y-%m-%d')
                        }

                        if self._validate_record(record):
                            pricing_records.append(record)
                            logger.info(f"Extracted: {gpu_name} ${price_per_hour:.2f}/hr (from ${price_per_min}/min)")

            # If table parsing didn't work, try alternative div-based extraction
            if not pricing_records:
                logger.info("Table parsing found no results, trying div-based extraction")
                pricing_records = self._extract_from_divs(soup)

        except Exception as e:
            logger.error(f"Error extracting pricing from HTML: {str(e)}")
            import traceback
            logger.debug(traceback.format_exc())

        return pricing_records

    def _extract_from_divs(self, soup: BeautifulSoup) -> List[Dict[str, Any]]:
        """
        Alternative extraction method using div elements
        Some websites use divs styled as tables
        """
        pricing_records = []
        seen_gpus = set()

        try:
            # Look for pricing-related containers
            # Common patterns: pricing cards, grid items, list items
            all_text = soup.get_text()

            # Extract GPU pricing using regex patterns on full page text
            # Pattern: GPU_NAME followed by price like $0.01052/min
            # Process in specific order to ensure "H100 MIG" is found before "H100"
            gpu_order = ['T4', 'L4', 'A10G', 'A100', 'H100 MIG', 'H100', 'B200']

            for gpu_name in gpu_order:
                gpu_type = self.gpu_type_map.get(gpu_name)
                if not gpu_type:
                    continue

                # Look for pattern: "GPU_NAME ... $X.XXXXX/min" or "$X.XXXXX ... /min"
                # For H100, use negative lookahead to not match "H100 MIG"
                escaped_name = re.escape(gpu_name)
                if gpu_name == 'H100':
                    # Match H100 but NOT H100 MIG
                    patterns = [
                        rf'H100(?! MIG)[^$]*\$(\d+\.\d+)(?:/min|per minute)',
                        rf'H100(?! MIG)[^$]*\$(\d+\.\d+)',
                    ]
                else:
                    patterns = [
                        rf'{escaped_name}[^$]*\$(\d+\.\d+)(?:/min|per minute)',
                        rf'{escaped_name}[^$]*\$(\d+\.\d+)',
                    ]

                for pattern in patterns:
                    match = re.search(pattern, all_text, re.IGNORECASE)
                    if match:
                        price_str = match.group(1)
                        try:
                            price_per_min = float(price_str)
                            # Validate it looks like per-minute pricing (< $1)
                            if price_per_min < 1.0 and gpu_name not in seen_gpus:
                                seen_gpus.add(gpu_name)
                                price_per_hour = price_per_min * 60

                                instance_type = f"baseten-{gpu_name.lower().replace(' ', '-')}"

                                record = {
                                    'provider': self.provider,
                                    'instance_type': instance_type,
                                    'region': 'us-central',
                                    'availability_zone': None,
                                    'pricing_model': 'on_demand',
                                    'contract_length': None,
                                    'price': round(price_per_hour, 2),
                                    'price_type': 'per_gpu',
                                    'currency': 'USD',
                                    'unit': 'hour',
                                    'gpu_type': gpu_type,
                                    'gpu_count': 1,
                                    'gpu_memory': self.gpu_memory_map.get(gpu_type, 'Unknown'),
                                    'snapshot_date': datetime.now().strftime('%Y-%m-%d')
                                }

                                if self._validate_record(record):
                                    pricing_records.append(record)
                                    logger.info(f"Extracted (div): {gpu_name} ${price_per_hour:.2f}/hr")
                                break
                        except ValueError:
                            continue

        except Exception as e:
            logger.error(f"Error in div extraction: {str(e)}")

        return pricing_records

    def _validate_record(self, record: Dict[str, Any]) -> bool:
        """Validate pricing record has required fields and reasonable values"""
        required_fields = ['provider', 'instance_type', 'region', 'pricing_model', 'price', 'gpu_type']

        for field in required_fields:
            if field not in record or record[field] is None:
                logger.warning(f"Missing required field: {field}")
                return False

        # Validate price is reasonable (Baseten: $0.50 - $15.00/hr after conversion)
        if not isinstance(record['price'], (int, float)) or record['price'] <= 0:
            logger.warning(f"Invalid price: {record['price']}")
            return False

        if record['price'] < 0.50 or record['price'] > 15.0:
            logger.warning(f"Price out of expected range: ${record['price']}/hr")
            return False

        return True


def collect_baseten_pricing() -> List[Dict[str, Any]]:
    """Main entry point for Baseten pricing collection"""
    collector = BasetenCollector()
    return collector.collect_pricing_data()


if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO,
        format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
    )

    print("=" * 70)
    print("Baseten GPU Pricing Collector - Test Run")
    print("=" * 70)
    print()

    pricing_data = collect_baseten_pricing()

    print(f"\n{'=' * 70}")
    print(f"COLLECTION SUMMARY")
    print(f"{'=' * 70}")
    print(f"Total records collected: {len(pricing_data)}")
    print()

    if pricing_data:
        print(f"{'GPU Type':<12} {'Instance':<25} {'Price/Hr':>10} {'Memory':>10}")
        print("-" * 60)

        for record in sorted(pricing_data, key=lambda x: x['price']):
            print(f"{record['gpu_type']:<12} {record['instance_type']:<25} ${record['price']:>8.2f} {record['gpu_memory']:>10}")
    else:
        print("No pricing data collected.")
        print("This may be due to rate limiting or website changes - try again later.")
