#!/usr/bin/env python3
"""
AWS EC2 Capacity Blocks Pricing Scraper
Scrapes pricing data from https://aws.amazon.com/ec2/capacityblocks/pricing/
"""

import requests
import logging
from typing import List, Dict, Any
from datetime import datetime
from bs4 import BeautifulSoup
import json
import re


class AWSCapacityBlocksScraper:
    def __init__(self):
        self.logger = logging.getLogger(__name__)
        self.url = "https://aws.amazon.com/ec2/capacityblocks/pricing/"

        # GPU mappings for capacity blocks instances
        self.gpu_mappings = {
            # P6e UltraServers
            "u-p6e-gb200x72": {"gpu_type": "GB200", "gpu_count": 72, "gpu_memory": "13400GB"},
            "u-p6e-gb200x36": {"gpu_type": "GB200", "gpu_count": 36, "gpu_memory": "6700GB"},
            # P6 instances
            "p6-b200.48xlarge": {"gpu_type": "B200", "gpu_count": 8, "gpu_memory": "1440GB"},
            "p6-b300.48xlarge": {"gpu_type": "B300", "gpu_count": 8, "gpu_memory": "2100GB"},
            # P5 instances
            "p5.48xlarge": {"gpu_type": "H100_SXM", "gpu_count": 8, "gpu_memory": "80GB"},
            "p5.4xlarge": {"gpu_type": "H100_SXM", "gpu_count": 1, "gpu_memory": "80GB"},
            "p5e.48xlarge": {"gpu_type": "H200_SXM", "gpu_count": 8, "gpu_memory": "141GB"},
            "p5en.48xlarge": {"gpu_type": "H200_SXM", "gpu_count": 8, "gpu_memory": "141GB"},
            # P4 instances
            "p4d.24xlarge": {"gpu_type": "A100_SXM", "gpu_count": 8, "gpu_memory": "40GB"},
            "p4de.24xlarge": {"gpu_type": "A100_SXM", "gpu_count": 8, "gpu_memory": "80GB"},
            # Trainium instances
            "trn1.32xlarge": {"gpu_type": "Trainium_v1", "gpu_count": 16, "gpu_memory": "32GB"},
            "trn2.48xlarge": {"gpu_type": "Trainium_v2", "gpu_count": 16, "gpu_memory": "96GB"},
        }

    def scrape_capacity_blocks_pricing(self) -> List[Dict[str, Any]]:
        """Scrape EC2 Capacity Blocks pricing from AWS website"""
        self.logger.info(f"Scraping AWS Capacity Blocks pricing from {self.url}")

        pricing_data = []

        try:
            # Fetch the webpage with appropriate headers
            headers = {
                'User-Agent': 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36',
                'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8',
                'Accept-Language': 'en-US,en;q=0.9',
            }

            response = requests.get(self.url, headers=headers, timeout=30)
            response.raise_for_status()

            soup = BeautifulSoup(response.content, 'html.parser')

            # Find all script tags with JSON data (AWS embeds pricing in JSON)
            script_tags = soup.find_all('script', type='application/json')

            for script in script_tags:
                try:
                    json_data = json.loads(script.string)

                    # Look for pricing table data
                    if self._is_pricing_table_data(json_data):
                        extracted_data = self._extract_pricing_from_json(json_data)
                        pricing_data.extend(extracted_data)

                except (json.JSONDecodeError, AttributeError) as e:
                    continue

            # If JSON parsing didn't work, try HTML table parsing
            if not pricing_data:
                self.logger.info("JSON parsing failed, attempting HTML table parsing")
                pricing_data = self._parse_pricing_tables_from_html(soup)

            if len(pricing_data) == 0:
                self.logger.warning("Scraped 0 Capacity Blocks pricing records - this may indicate a scraping failure")
            else:
                self.logger.info(f"Scraped {len(pricing_data)} Capacity Blocks pricing records")
            return pricing_data

        except requests.RequestException as e:
            self.logger.error(f"Failed to fetch Capacity Blocks pricing page: {e}")
            return []
        except Exception as e:
            self.logger.error(f"Unexpected error scraping Capacity Blocks pricing: {e}")
            return []

    def _is_pricing_table_data(self, json_data: Any) -> bool:
        """Check if JSON contains pricing table data"""
        if not isinstance(json_data, dict):
            return False

        # Look for common AWS pricing table structures
        indicators = ['rows', 'columns', 'data', 'pricing', 'instanceType', 'region']

        # Check if any indicators exist in the JSON
        json_str = json.dumps(json_data).lower()
        return any(indicator in json_str for indicator in indicators)

    def _extract_pricing_from_json(self, json_data: dict) -> List[Dict[str, Any]]:
        """Extract pricing data from JSON structure"""
        pricing_records = []

        try:
            # AWS pricing tables typically have a structure like:
            # {"props": {"pageProps": {"data": [...]}}}
            # or direct array of pricing rows

            # Try to find the data array
            data_array = self._find_data_array(json_data)

            if not data_array:
                return []

            for row in data_array:
                if not isinstance(row, dict):
                    continue

                # Extract instance type, region, and price
                instance_type = self._extract_instance_type(row)
                region = self._extract_region(row)
                price = self._extract_price(row)

                if instance_type and region and price:
                    gpu_specs = self.gpu_mappings.get(instance_type, {})

                    if not gpu_specs:
                        self.logger.debug(f"No GPU mapping for {instance_type}, skipping")
                        continue

                    pricing_record = {
                        "provider": "aws",
                        "instance_type": instance_type,
                        "alias": f"{instance_type}-capacity-block",
                        "region": self._normalize_region(region),
                        "availability_zone": None,
                        "pricing_model": "capacity_block",
                        "price": price,
                        "price_type": "total_instance",
                        "unit": "1 Hour",
                        "gpu_type": gpu_specs.get("gpu_type"),
                        "gpu_count": gpu_specs.get("gpu_count"),
                        "gpu_memory": gpu_specs.get("gpu_memory"),
                        "vcpu_count": None,
                        "ram_gb": None,
                        "storage_gb": None,
                        "network_performance": None,
                        "effective_date": None,
                        "snapshot_date": datetime.now().strftime('%Y-%m-%d')
                    }

                    pricing_records.append(pricing_record)

        except Exception as e:
            self.logger.warning(f"Error extracting pricing from JSON: {e}")

        return pricing_records

    def _find_data_array(self, data: Any, depth: int = 0) -> List[Any]:
        """Recursively search for pricing data array in JSON structure"""
        if depth > 10:  # Prevent infinite recursion
            return None

        if isinstance(data, list):
            # Check if this looks like a pricing data array
            if data and isinstance(data[0], dict):
                first_item = data[0]
                # Look for pricing-related keys
                if any(key in str(first_item).lower() for key in ['instance', 'price', 'region', 'rate']):
                    return data

        if isinstance(data, dict):
            for value in data.values():
                result = self._find_data_array(value, depth + 1)
                if result:
                    return result

        return None

    def _extract_instance_type(self, row: dict) -> str:
        """Extract instance type from row data"""
        # Try various possible keys
        for key in ['instanceType', 'instance_type', 'instance', 'type', 'ultraserverType']:
            if key in row:
                value = row[key]
                if isinstance(value, str):
                    return value.strip()

        # Search in nested structures
        for value in row.values():
            if isinstance(value, str) and ('p5' in value.lower() or 'p6' in value.lower() or 'p4' in value.lower() or 'trn' in value.lower()):
                return value.strip()

        return None

    def _extract_region(self, row: dict) -> str:
        """Extract region from row data"""
        for key in ['region', 'location', 'availabilityZone', 'regionName']:
            if key in row:
                value = row[key]
                if isinstance(value, str):
                    return value.strip()

        return None

    def _extract_price(self, row: dict) -> float:
        """Extract price from row data"""
        # Try various possible keys
        for key in ['price', 'rate', 'hourlyRate', 'effectiveHourlyRate', 'pricePerHour']:
            if key in row:
                value = row[key]
                try:
                    # Handle different price formats
                    if isinstance(value, (int, float)):
                        return float(value)
                    elif isinstance(value, str):
                        # Remove currency symbols and extract number
                        price_str = re.sub(r'[^\d.]', '', value)
                        return float(price_str)
                except (ValueError, TypeError):
                    continue

        # Search nested structures for price data
        for value in row.values():
            if isinstance(value, dict):
                nested_price = self._extract_price(value)
                if nested_price:
                    return nested_price

        return None

    def _parse_pricing_tables_from_html(self, soup: BeautifulSoup) -> List[Dict[str, Any]]:
        """Parse pricing tables directly from HTML as fallback"""
        pricing_records = []

        try:
            # Find all tables
            tables = soup.find_all('table')

            for table in tables:
                # First check if this is a pricing table by looking at headers
                header_row = table.find('tr')
                if not header_row:
                    continue

                headers = [th.get_text(strip=True).lower() for th in header_row.find_all(['th', 'td'])]

                # Identify which column contains the per-instance price
                # Headers like: ["Instance Type", "Region", "Effective Hourly Rate per instance (per accelerator)", "Accelerator type"]
                # or: ["UltraServer Type", "Region", "Effective Hourly Rate PER ULTRASERVER (PER ACCELERATOR)", "ACCELERATOR"]
                per_instance_col = None
                per_accelerator_col = None

                for i, header in enumerate(headers):
                    # Look for columns with "rate" or "price" in the header
                    if 'rate' in header or 'price' in header:
                        if ('per instance' in header or 'per ultraserver' in header):
                            per_instance_col = i
                        elif 'per accelerator' in header and per_instance_col is None:
                            per_accelerator_col = i

                # If we have table headers, process data rows
                rows = table.find_all('tr')[1:]  # Skip header

                for row in rows:
                    cells = row.find_all(['td', 'th'])

                    if len(cells) < 2:
                        continue

                    try:
                        instance_type = cells[0].get_text(strip=True)
                        region = cells[1].get_text(strip=True) if len(cells) > 1 else None

                        # Extract price from the appropriate column
                        price = None

                        if per_instance_col and len(cells) > per_instance_col:
                            price_text = cells[per_instance_col].get_text(strip=True)
                            # Handle two formats:
                            # 1. "$74.88 USD ($9.36 USD per accelerator)" - extract $74.88
                            # 2. "$761.904 ($10.582 USD)" - extract $761.904
                            # The first price is always the per-instance/per-ultraserver price

                            # Extract all prices from the text
                            all_prices = re.findall(r'\$?([\d,]+\.?\d+)', price_text)
                            if all_prices:
                                # First price is per-instance
                                price = float(all_prices[0].replace(',', ''))
                                self.logger.debug(f"{instance_type}: Extracted price ${price} from '{price_text}'")
                            else:
                                price = self._parse_price_from_text(price_text)
                                self.logger.debug(f"{instance_type}: Fallback parse price ${price} from '{price_text}'")

                        # If we only have per-accelerator pricing, calculate total
                        if not price and per_accelerator_col and len(cells) > per_accelerator_col:
                            price_text = cells[per_accelerator_col].get_text(strip=True)
                            per_accel_price = self._parse_price_from_text(price_text)

                            if per_accel_price:
                                gpu_specs = self.gpu_mappings.get(instance_type, {})
                                if gpu_specs and 'gpu_count' in gpu_specs:
                                    price = per_accel_price * gpu_specs['gpu_count']

                        if instance_type and region and price and price > 0:
                            gpu_specs = self.gpu_mappings.get(instance_type, {})

                            if not gpu_specs:
                                self.logger.debug(f"No GPU mapping for {instance_type}, skipping")
                                continue

                            pricing_record = {
                                "provider": "aws",
                                "instance_type": instance_type,
                                "alias": f"{instance_type}-capacity-block",
                                "region": self._normalize_region(region),
                                "availability_zone": None,
                                "pricing_model": "capacity_block",
                                "price": price,
                                "price_type": "total_instance",
                                "unit": "1 Hour",
                                "gpu_type": gpu_specs.get("gpu_type"),
                                "gpu_count": gpu_specs.get("gpu_count"),
                                "gpu_memory": gpu_specs.get("gpu_memory"),
                                "vcpu_count": None,
                                "ram_gb": None,
                                "storage_gb": None,
                                "network_performance": None,
                                "effective_date": None,
                                "snapshot_date": datetime.now().strftime('%Y-%m-%d')
                            }

                            pricing_records.append(pricing_record)
                            self.logger.debug(f"Extracted: {instance_type} in {region}: ${price:.2f}/hr")

                    except (IndexError, ValueError) as e:
                        self.logger.debug(f"Error parsing row: {e}")
                        continue

        except Exception as e:
            self.logger.error(f"Error parsing HTML tables: {e}")

        return pricing_records

    def _parse_price_from_text(self, text: str) -> float:
        """Parse price from text string"""
        try:
            # Handle formats like "$74.88 USD" or "31.464 USD"
            # Remove "USD" first, then extract numbers with decimal
            text = text.replace('USD', '').strip()

            # Match price patterns: $123.45 or 123.45
            price_match = re.search(r'\$?([\d,]+\.?\d*)', text)
            if price_match:
                price_str = price_match.group(1).replace(',', '')
                return float(price_str)
        except (ValueError, TypeError, AttributeError):
            pass

        return None

    def _normalize_region(self, region: str) -> str:
        """Normalize region name to AWS region code"""
        # Common region mappings
        region_mappings = {
            'US East (Ohio)': 'us-east-2',
            'US East (N. Virginia)': 'us-east-1',
            'US West (Oregon)': 'us-west-2',
            'Europe (Ireland)': 'eu-west-1',
            'Europe (Frankfurt)': 'eu-central-1',
            'Asia Pacific (Tokyo)': 'ap-northeast-1',
            'Asia Pacific (Singapore)': 'ap-southeast-1',
            'Asia Pacific (Sydney)': 'ap-southeast-2',
            'Dallas Local Zone (US East N. Virginia)': 'us-east-1-dfw-1',
        }

        # Check exact match first
        if region in region_mappings:
            return region_mappings[region]

        # Try to find partial match
        for region_name, region_code in region_mappings.items():
            if region_name.lower() in region.lower():
                return region_code

        # Return as-is if no mapping found
        return region


def scrape_aws_capacity_blocks() -> List[Dict[str, Any]]:
    """Main entry point for AWS Capacity Blocks scraping"""
    scraper = AWSCapacityBlocksScraper()
    return scraper.scrape_capacity_blocks_pricing()


if __name__ == "__main__":
    logging.basicConfig(level=logging.DEBUG, format='%(levelname)s:%(name)s:%(message)s')
    pricing_data = scrape_aws_capacity_blocks()
    print(f"\nScraped {len(pricing_data)} Capacity Blocks pricing records\n")

    # Show all unique instance types
    by_instance = {}
    for record in pricing_data:
        key = record['instance_type']
        if key not in by_instance:
            by_instance[key] = []
        by_instance[key].append(record)

    for instance_type in sorted(by_instance.keys()):
        records = by_instance[instance_type]
        print(f"\n{instance_type} ({records[0]['gpu_count']}x {records[0]['gpu_type']}):")
        for record in records[:3]:  # Show first 3 regions
            print(f"  {record['region']}: ${record['price']:.2f}/hr")
        if len(records) > 3:
            print(f"  ... and {len(records) - 3} more regions")
