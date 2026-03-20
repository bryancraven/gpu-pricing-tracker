#!/usr/bin/env python3
"""
Together.ai GPU Cluster Pricing Collector
Focuses on instant clusters and reserved clusters (not API inference pricing)
"""

import requests
import logging
import re
from typing import List, Dict, Any, Optional
from datetime import datetime
from bs4 import BeautifulSoup

logger = logging.getLogger(__name__)


class TogetherAICollector:
    """
    Together.ai pricing collector for GPU clusters
    Tracks instant clusters (self-service) and reserved clusters (dedicated capacity)
    """

    def __init__(self):
        self.provider = "togetherai"
        self.base_url = "https://www.together.ai"
        self.pricing_url = f"{self.base_url}/pricing"
        self.session = requests.Session()
        self.session.headers.update({
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36',
            'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8',
            'Accept-Language': 'en-US,en;q=0.5',
            'Accept-Encoding': 'gzip, deflate',
            'DNT': '1',
            'Connection': 'keep-alive'
        })

    def collect_pricing_data(self) -> List[Dict[str, Any]]:
        """
        Collect Together.ai GPU cluster pricing data
        """
        logger.info(f"Starting {self.provider} pricing collection")
        pricing_data = []

        try:
            response = self.session.get(self.pricing_url, timeout=30)
            response.raise_for_status()

            soup = BeautifulSoup(response.text, 'html.parser')

            # Together.ai uses dynamic tables with all data, parse all pricing tables
            pricing_data = self._extract_all_pricing(soup)

            logger.info(f"Collected {len(pricing_data)} total pricing records from {self.provider}")
            return pricing_data

        except Exception as e:
            logger.error(f"Error collecting {self.provider} pricing: {str(e)}", exc_info=True)
            return []

    def _extract_all_pricing(self, soup: BeautifulSoup) -> List[Dict[str, Any]]:
        """
        Extract all GPU cluster pricing from tables
        Together.ai uses dynamic filtering, so parse all tables and identify cluster types
        """
        pricing_records = []
        seen_records = set()

        try:
            # Find all tables on the pricing page
            all_tables = soup.find_all('table')
            logger.info(f"Found {len(all_tables)} tables on pricing page")

            for table_idx, table in enumerate(all_tables):
                logger.debug(f"Processing table {table_idx + 1}")

                rows = table.find_all('tr')
                if len(rows) < 1:
                    continue

                # Analyze first row to see if it contains GPU data
                first_row = rows[0]
                first_cells = first_row.find_all(['td', 'th'])

                if len(first_cells) < 2:
                    continue

                first_row_text = [cell.get_text(strip=True) for cell in first_cells]
                logger.info(f"Table {table_idx + 1} first row: {first_row_text}")

                # Check if first cell contains GPU names (NVIDIA, H100, H200, B200, etc.)
                first_cell_lower = first_row_text[0].lower()
                is_gpu_table = any(keyword in first_cell_lower for keyword in [
                    'nvidia', 'h100', 'h200', 'b200', 'a100', 'gb200', 'hgx'
                ])

                # Skip fine-tuning tables (e.g., "1x H200 141GB")
                if 'x ' in first_cell_lower and 'gb' in first_cell_lower:
                    logger.debug(f"Skipping table {table_idx + 1} - fine-tuning table, not cluster pricing")
                    continue

                if not is_gpu_table:
                    logger.debug(f"Skipping table {table_idx + 1} - not a GPU table")
                    continue

                # Determine table type by analyzing row structure
                # Instant: [GPU Name] | $price | $price | $price (3-4 prices)
                # Reserved: [GPU Name] | [Memory] | $price or "Contact"
                price_cells = first_row_text[1:]

                # Count how many cells have prices
                price_count = sum(1 for cell in price_cells if '$' in cell)
                has_memory_column = any('gb' in cell.lower() and 'hbm' in cell.lower() for cell in price_cells)
                has_contact = any('contact' in cell.lower() for cell in price_cells)

                is_instant_table = (price_count >= 3)  # 3 pricing tiers
                is_reserved_table = (price_count <= 1 or has_memory_column or has_contact)

                logger.info(f"Table {table_idx + 1}: GPU table, prices={price_count}, instant={is_instant_table}, reserved={is_reserved_table}")

                # Process all rows (no header row in these tables!)
                for row in rows:
                    cells = row.find_all(['td', 'th'])
                    if len(cells) < 2:
                        continue

                    # Extract GPU type
                    gpu_text = cells[0].get_text(strip=True)
                    gpu_info = self._parse_gpu_type(gpu_text)

                    if not gpu_info:
                        logger.debug(f"Could not parse GPU from: {gpu_text}")
                        continue

                    # Parse pricing based on table type
                    if is_instant_table and len(cells) >= 4:
                        # Instant clusters: 3 pricing tiers
                        # Format: [GPU] | [$weekly] | [$daily] | [$hourly]
                        pricing_tiers = [
                            {'cell': cells[1], 'model': 'weekly_contract', 'suffix': 'instant-weekly'},
                            {'cell': cells[2], 'model': 'daily_contract', 'suffix': 'instant-daily'},
                            {'cell': cells[3], 'model': 'on_demand', 'suffix': 'instant'},
                        ]

                        for tier in pricing_tiers:
                            price = self._extract_price(tier['cell'].get_text(strip=True))
                            if price and price > 0:
                                record_key = (gpu_info['gpu_type'], tier['model'], price)
                                if record_key not in seen_records:
                                    seen_records.add(record_key)
                                    record = self._create_pricing_record(
                                        gpu_info=gpu_info,
                                        pricing_model=tier['model'],
                                        price=price,
                                        instance_suffix=tier['suffix']
                                    )
                                    if self.validate_pricing_record(record):
                                        pricing_records.append(record)
                                        logger.info(f"Added: {gpu_info['gpu_type']} {tier['model']} ${price}/hr")

                    elif is_reserved_table:
                        # Reserved clusters: [GPU] | [Memory] | $price or "Contact"
                        # Price is in last column
                        price_cell = cells[-1].get_text(strip=True)

                        if 'contact' in price_cell.lower() or 'quote' in price_cell.lower():
                            logger.info(f"Skipping {gpu_info['gpu_type']} reserved - contact for quote")
                            continue

                        price = self._extract_price(price_cell)
                        if price and price > 0:
                            record_key = (gpu_info['gpu_type'], 'reserved', price)
                            if record_key not in seen_records:
                                seen_records.add(record_key)
                                record = self._create_pricing_record(
                                    gpu_info=gpu_info,
                                    pricing_model='reserved',
                                    price=price,
                                    instance_suffix='reserved'
                                )
                                if self.validate_pricing_record(record):
                                    pricing_records.append(record)
                                    logger.info(f"Added: {gpu_info['gpu_type']} reserved ${price}/hr")

        except Exception as e:
            logger.error(f"Error extracting pricing: {str(e)}", exc_info=True)

        return pricing_records


    def _parse_gpu_type(self, gpu_text: str) -> Optional[Dict[str, Any]]:
        """
        Parse GPU type from text like "NVIDIA HGX H200" or "NVIDIA H100"
        Returns dict with gpu_type, gpu_memory, architecture
        """
        gpu_text_upper = gpu_text.upper()

        # GB200 NVL72
        if 'GB200' in gpu_text_upper and 'NVL72' in gpu_text_upper:
            return {
                'gpu_type': 'GB200_NVL72',
                'gpu_memory': '384GB',
                'architecture': 'Blackwell'
            }

        # B200
        if 'B200' in gpu_text_upper:
            return {
                'gpu_type': 'B200',
                'gpu_memory': '192GB',
                'architecture': 'Blackwell'
            }

        # H200
        if 'H200' in gpu_text_upper:
            return {
                'gpu_type': 'H200',
                'gpu_memory': '141GB',
                'architecture': 'Hopper'
            }

        # H100 (SXM assumed for clusters)
        if 'H100' in gpu_text_upper:
            return {
                'gpu_type': 'H100_SXM',
                'gpu_memory': '80GB',
                'architecture': 'Hopper'
            }

        # A100
        if 'A100' in gpu_text_upper:
            return {
                'gpu_type': 'A100',
                'gpu_memory': '80GB',
                'architecture': 'Ampere'
            }

        return None

    def _extract_price(self, price_text: str) -> Optional[float]:
        """
        Extract price from text like "$3.79/hour" or "$2.09"
        """
        try:
            # Remove common formatting
            price_text = price_text.replace(',', '').strip()

            # Match $X.XX patterns
            match = re.search(r'\$\s*(\d+\.?\d*)', price_text)
            if match:
                return float(match.group(1))
        except Exception as e:
            logger.debug(f"Could not extract price from '{price_text}': {e}")

        return None

    def _create_pricing_record(
        self,
        gpu_info: Dict[str, Any],
        pricing_model: str,
        price: float,
        instance_suffix: str
    ) -> Dict[str, Any]:
        """
        Create a standardized pricing record
        """
        # Generate instance type name
        gpu_type_clean = gpu_info['gpu_type'].lower().replace('_', '-')
        instance_type = f"{gpu_type_clean}-{instance_suffix}"

        return {
            'provider': self.provider,
            'instance_type': instance_type,
            'region': 'us-central',  # Together.ai doesn't specify regions publicly
            'availability_zone': None,
            'pricing_model': pricing_model,
            'price': price,
            'price_type': 'per_gpu',  # Together.ai prices are per GPU
            'currency': 'USD',
            'unit': 'hour',
            'gpu_type': gpu_info['gpu_type'],
            'gpu_count': 1,
            'gpu_memory': gpu_info['gpu_memory'],
            'snapshot_date': datetime.now().isoformat()
        }

    def validate_pricing_record(self, record: Dict[str, Any]) -> bool:
        """
        Validate pricing record has required fields and reasonable values
        """
        required_fields = ['provider', 'instance_type', 'region', 'pricing_model', 'price', 'gpu_type', 'price_type']

        for field in required_fields:
            if field not in record or record[field] is None:
                logger.warning(f"Missing required field: {field}")
                return False

        # Validate price is reasonable
        if not isinstance(record['price'], (int, float)) or record['price'] <= 0:
            logger.warning(f"Invalid price: {record['price']}")
            return False

        # Sanity check: Together.ai GPU cluster prices should be $0.50-$10.00/GPU/hr
        if record['price'] < 0.5 or record['price'] > 10.0:
            logger.warning(f"Price out of expected range: ${record['price']}/hr")
            return False

        return True


def collect_togetherai_pricing() -> List[Dict[str, Any]]:
    """Main entry point for Together.ai pricing collection"""
    collector = TogetherAICollector()
    return collector.collect_pricing_data()


if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO,
        format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
    )

    print("=" * 80)
    print("Together.ai GPU Cluster Pricing Collector - Test Run")
    print("=" * 80)
    print()

    pricing_data = collect_togetherai_pricing()

    print(f"\n{'=' * 80}")
    print(f"COLLECTION SUMMARY")
    print(f"{'=' * 80}")
    print(f"Total records collected: {len(pricing_data)}")
    print()

    if pricing_data:
        # Group by pricing model
        by_model = {}
        for record in pricing_data:
            model = record['pricing_model']
            if model not in by_model:
                by_model[model] = []
            by_model[model].append(record)

        print(f"Breakdown by pricing model:")
        for model, records in sorted(by_model.items()):
            print(f"  {model:20} {len(records):3} records")

        print(f"\n{'=' * 80}")
        print(f"COMPLETE PRICING DATA")
        print(f"{'=' * 80}\n")

        # Sort by pricing model, then GPU type
        sorted_data = sorted(
            pricing_data,
            key=lambda x: (x['pricing_model'], x['gpu_type'], x['price'])
        )

        for i, record in enumerate(sorted_data, 1):
            print(f"Record {i}:")
            print(f"  Provider:        {record['provider']}")
            print(f"  Instance Type:   {record['instance_type']}")
            print(f"  GPU Type:        {record['gpu_type']}")
            print(f"  GPU Count:       {record['gpu_count']}")
            print(f"  GPU Memory:      {record['gpu_memory']}")
            print(f"  Pricing Model:   {record['pricing_model']}")
            print(f"  Price:           ${record['price']:.2f}/{record['unit']}")
            print(f"  Price Type:      {record['price_type']}")
            print(f"  Region:          {record['region']}")
            print(f"  Snapshot Date:   {record['snapshot_date']}")
            print()
    else:
        print("❌ No pricing data collected. Check logs for errors.")
