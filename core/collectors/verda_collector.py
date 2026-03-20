#!/usr/bin/env python3
"""
Verda GPU pricing collector - Synchronous version
Scrapes live pricing data from Verda website (formerly DataCrunch, rebranded Dec 2025)

Website structure (as of Jan 2026):
- 6-column tables: GPU model, Instance name, CPU, RAM, VRAM, Pay As You Go Price
- GPU count extracted from GPU model column (e.g., "8xB300 SXM6" → 8 GPUs)
- "Pricing per GPU" section below each table shows all 5 pricing models:
  - Pay As You Go (on_demand)
  - Spot
  - 1 month (monthly_contract, -2%)
  - 1 year (reserved_1yr, -8%)
  - 2 years (reserved_2yr, -25%)
"""

import os
import sys
import logging
import requests
from datetime import datetime
from typing import List, Dict, Any, Optional
from bs4 import BeautifulSoup
import re

# Add paths for imports
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
# (removed: parent repo path no longer needed)


class VerdaCollector:
    """Verda pricing collector - synchronous web scraping only"""

    def __init__(self):
        self.logger = logging.getLogger(__name__)
        self.provider_name = "verda"
        self.base_url = "https://verda.com"

        # Only need products page - it contains all GPU types
        self.pricing_url = "https://verda.com/products"

        # GPU types we care about (HBM GPUs + others)
        self.target_gpu_types = {"B300", "B200", "H200", "H100", "A100", "L40S", "V100"}

        # Pricing model mapping from website labels to our standard labels
        self.pricing_model_map = {
            'Pay As You Go': 'on_demand',
            'Spot': 'spot',
            '1 month': 'monthly_contract',
            '1 year': 'reserved_1yr',
            '2 years': '2_year'
        }

        self.headers = {
            'User-Agent': 'Mozilla/5.0 (X11; Linux aarch64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36'
        }

    def collect_pricing_data(self) -> List[Dict[str, Any]]:
        """Main collection method - scrapes pricing from Verda website"""
        self.logger.info("Starting Verda pricing collection")

        all_records = []

        try:
            self.logger.info(f"Scraping Verda pricing from {self.pricing_url}")

            response = requests.get(self.pricing_url, headers=self.headers, timeout=30)
            response.raise_for_status()

            soup = BeautifulSoup(response.content, 'html.parser')

            # First, extract per-GPU prices for each GPU type from "Pricing per GPU" sections
            gpu_pricing = self._extract_per_gpu_pricing(soup)
            self.logger.info(f"Extracted per-GPU pricing for {len(gpu_pricing)} GPU types")

            # Then parse tables to get instance configurations
            tables = soup.find_all('table')
            self.logger.info(f"Found {len(tables)} tables on page")

            for table in tables:
                records = self._parse_table(table, gpu_pricing)
                all_records.extend(records)

        except Exception as e:
            self.logger.error(f"Failed to scrape {self.pricing_url}: {e}")

        self.logger.info(f"Verda collection complete: {len(all_records)} total records")
        return all_records

    def _extract_per_gpu_pricing(self, soup) -> Dict[str, Dict[str, float]]:
        """
        Extract per-GPU pricing from the "Pricing per GPU" sections.
        Returns dict like: {'B300': {'on_demand': 4.95, 'spot': 1.24, ...}, ...}
        """
        gpu_pricing = {}

        # Get page text to parse pricing sections
        page_text = soup.get_text()

        # Pattern to match "Pricing per GPU" sections with 5 prices
        # Format: "Pricing per GPU $X.XX/h Pay As You Go $X.XX/h Spot $X.XX/h -2% 1 month $X.XX/h -8% 1 year $X.XX/h -25% 2 years"
        pricing_pattern = r'Pricing per GPU\s*\$([0-9.]+)/h\s*Pay As You Go\s*\$([0-9.]+)/h\s*Spot\s*\$([0-9.]+)/h\s*-?\d*%?\s*1 month\s*\$([0-9.]+)/h\s*-?\d*%?\s*1 year\s*\$([0-9.]+)/h\s*-?\d*%?\s*2 years'

        # GPU section headers in order they appear on page
        gpu_sections = [
            ('B300', r'B300 virtual machines'),
            ('B200', r'B200 virtual machines'),
            ('H200', r'H200 virtual machines'),
            ('H100', r'H100 virtual machines'),
            ('A100', r'A100 virtual machines'),
            ('L40S', r'L40S virtual machines'),
            ('V100', r'V100 virtual machines'),
        ]

        # Find each GPU section and extract pricing
        for gpu_type, section_header in gpu_sections:
            # Find the start of this GPU section
            section_match = re.search(section_header, page_text, re.IGNORECASE)
            if not section_match:
                continue

            # Get text from this section onwards
            section_text = page_text[section_match.start():]

            # Find the first "Pricing per GPU" in this section
            pricing_match = re.search(pricing_pattern, section_text, re.DOTALL)
            if pricing_match:
                gpu_pricing[gpu_type] = {
                    'on_demand': float(pricing_match.group(1)),
                    'spot': float(pricing_match.group(2)),
                    'monthly_contract': float(pricing_match.group(3)),
                    'reserved_1yr': float(pricing_match.group(4)),
                    '2_year': float(pricing_match.group(5))
                }
                self.logger.info(f"  {gpu_type}: on_demand=${pricing_match.group(1)}, spot=${pricing_match.group(2)}, 1mo=${pricing_match.group(3)}, 1yr=${pricing_match.group(4)}, 2yr=${pricing_match.group(5)}")

        return gpu_pricing

    def _parse_table(self, table, gpu_pricing: Dict[str, Dict[str, float]]) -> List[Dict[str, Any]]:
        """Parse a single pricing table and create records for all 5 pricing models."""
        records = []

        rows = table.find_all('tr')
        if len(rows) < 2:
            return records

        # Check header to identify table type
        header_row = rows[0]
        header_cells = header_row.find_all(['td', 'th'])
        if len(header_cells) < 6:
            return records

        # Skip CPU-only tables (5 columns)
        header_text = ' '.join(cell.get_text(strip=True) for cell in header_cells)
        if 'GPU model' not in header_text:
            return records

        # Process data rows
        for row in rows[1:]:
            cells = row.find_all(['td', 'th'])
            if len(cells) < 6:
                continue

            try:
                # Column layout: GPU model, Instance name, CPU, RAM, VRAM, Pay As You Go Price
                gpu_model_raw = cells[0].get_text(strip=True)
                instance_name = cells[1].get_text(strip=True)
                vcpu_count = cells[2].get_text(strip=True)
                ram_gb = cells[3].get_text(strip=True)
                vram_gb = cells[4].get_text(strip=True)
                # Note: We ignore the table price and use per-GPU pricing × gpu_count instead

                # Extract GPU count and type from GPU model (e.g., "8xB300 SXM6" → 8, "B300")
                gpu_count, gpu_type = self._parse_gpu_model(gpu_model_raw)

                if not gpu_type:
                    continue

                # Skip non-target GPU types
                if gpu_type not in self.target_gpu_types:
                    self.logger.debug(f"Skipping non-target GPU type: {gpu_type}")
                    continue

                # Get per-GPU pricing for this GPU type
                if gpu_type not in gpu_pricing:
                    self.logger.warning(f"No per-GPU pricing found for {gpu_type}, skipping")
                    continue

                per_gpu_prices = gpu_pricing[gpu_type]

                # Parse numeric values
                try:
                    vcpu = int(vcpu_count) if vcpu_count.isdigit() else None
                except:
                    vcpu = None

                try:
                    ram = int(ram_gb) if ram_gb.isdigit() else None
                except:
                    ram = None

                # Create a record for EACH pricing model
                for pricing_model, per_gpu_price in per_gpu_prices.items():
                    # Calculate total instance price = per_gpu_price × gpu_count
                    total_price = round(per_gpu_price * gpu_count, 2)

                    record = {
                        "provider": "verda",
                        "instance_type": instance_name,
                        "alias": f"Verda {instance_name}",
                        "region": "europe-north",
                        "availability_zone": None,
                        "pricing_model": pricing_model,
                        "price": total_price,
                        "price_type": "total_instance",
                        "unit": "1 Hour",
                        "gpu_type": gpu_type,
                        "gpu_count": gpu_count,
                        "gpu_memory": f"{vram_gb}GB" if vram_gb else None,
                        "vcpu_count": vcpu,
                        "ram_gb": ram,
                        "storage_gb": None,
                        "network_performance": "High",
                        "effective_date": None,
                        "snapshot_date": datetime.now().strftime('%Y-%m-%d')
                    }
                    records.append(record)

                self.logger.info(f"Added {gpu_type} {gpu_count}x: {instance_name} - 5 pricing models")

            except Exception as e:
                self.logger.warning(f"Error parsing row: {e}")
                continue

        return records

    def _parse_gpu_model(self, gpu_model_raw: str) -> tuple:
        """
        Parse GPU model string to extract count and type.
        Examples:
            "8xB300 SXM6" → (8, "B300")
            "1xH200 SXM5" → (1, "H200")
            "8xTesla V100" → (8, "V100")
        """
        # First extract count
        count_match = re.match(r'(\d+)x', gpu_model_raw)
        if not count_match:
            return None, None

        count = int(count_match.group(1))
        rest = gpu_model_raw[len(count_match.group(0)):]  # Everything after "Nx"

        # Check for known GPU types in the remaining text
        # Order matters - check more specific patterns first
        for gpu_type in ['B300', 'B200', 'H200', 'H100', 'A100', 'L40S', 'V100']:
            if gpu_type in rest.upper():
                return count, gpu_type

        # Fallback: try to extract GPU type from first word (e.g., "B300" from "B300 SXM6")
        first_word_match = re.match(r'([A-Z0-9]+)', rest)
        if first_word_match:
            gpu_type = first_word_match.group(1)
            if gpu_type in self.target_gpu_types:
                return count, gpu_type

        return None, None

    def _parse_price(self, price_text: str) -> Optional[float]:
        """Parse price from text like '$39.60/h'"""
        try:
            # Remove $ and /h
            clean = price_text.replace('$', '').replace('/h', '').replace(',', '').strip()
            return float(clean)
        except:
            return None

    def get_provider_info(self) -> Dict[str, Any]:
        """Get provider information"""
        return {
            "name": "verda",
            "display_name": "Verda",
            "website": "https://verda.com",
            "gpu_types": ["B300", "B200", "H200", "H100", "A100", "L40S", "V100"],
            "pricing_models": ["on_demand", "spot", "monthly_contract", "reserved_1yr", "2_year"],
            "regions": ["europe-north"],
            "specialties": ["Nordic data centers", "Green energy", "Latest NVIDIA GPUs"],
            "last_updated": datetime.now().isoformat()
        }
