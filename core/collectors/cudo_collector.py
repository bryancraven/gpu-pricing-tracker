"""
CUDO Compute GPU pricing collector.
Collects GPU pricing from CUDO Compute pricing page via web scraping.

Website structure (verified Jan 2026):
- HTML table with TR elements for each GPU
- Columns: GPU model | Specs | On-demand cost | Committed cost | Actions
- Price format: "from $X.XX/hr"
"""

import logging
import re
import requests
from typing import Dict, List, Optional
from datetime import datetime
from bs4 import BeautifulSoup
from .base_collector import BaseCollector

logger = logging.getLogger(__name__)


class CUDOCollector(BaseCollector):
    """Collector for CUDO Compute GPU pricing."""

    def __init__(self):
        """Initialize CUDO collector."""
        super().__init__("cudo")
        self.base_url = "https://www.cudocompute.com"
        self.pricing_url = f"{self.base_url}/pricing"
        self.logger = logging.getLogger(f"{__name__}.cudo")
        self.session = requests.Session()
        self.session.headers.update({
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
            'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8',
            'Accept-Language': 'en-US,en;q=0.5',
        })
        self.logger.info("Initialized CUDO Compute collector")

    def collect_pricing_data(self) -> List[Dict]:
        """Collect GPU pricing from CUDO Compute.

        Returns:
            List of pricing dictionaries
        """
        prices = []
        snapshot_date = datetime.now().strftime('%Y-%m-%d')

        self.logger.info(f"Starting CUDO Compute pricing collection from {self.pricing_url}")

        try:
            response = self.session.get(self.pricing_url, timeout=30)
            response.raise_for_status()

            soup = BeautifulSoup(response.text, 'html.parser')
            prices = self._extract_gpu_pricing(soup, snapshot_date)

            self.logger.info(f"Successfully collected {len(prices)} GPU prices from CUDO Compute")

            # Log breakdown by GPU type
            gpu_counts = {}
            for price in prices:
                gpu_type = price['gpu_type']
                gpu_counts[gpu_type] = gpu_counts.get(gpu_type, 0) + 1

            self.logger.info("Collection breakdown by GPU type:")
            for gpu_type, count in sorted(gpu_counts.items()):
                self.logger.info(f"  - {gpu_type}: {count} configurations")

        except Exception as e:
            self.logger.error(f"Error collecting CUDO Compute prices: {e}", exc_info=True)
            return []

        return prices

    def _extract_gpu_pricing(self, soup: BeautifulSoup, snapshot_date: str) -> List[Dict]:
        """Extract GPU pricing from the pricing page.

        Website structure:
        - Table rows (TR elements) contain GPU pricing
        - Each row has: GPU name, specs, on-demand price, committed price
        - Price format: "from $X.XX/hr"
        """
        pricing_records = []

        try:
            # Find all table rows
            rows = soup.find_all('tr')
            self.logger.info(f"Found {len(rows)} table rows")

            for row in rows:
                row_text = row.get_text()

                # Skip rows without GPU-related content
                if not self._is_gpu_row(row_text):
                    continue

                # Extract GPU info from the row
                result = self._parse_gpu_row(row, row_text, snapshot_date)
                if result:
                    # Result can be a single record or a list of records
                    if isinstance(result, list):
                        pricing_records.extend(result)
                    else:
                        pricing_records.append(result)

            self.logger.info(f"Extracted {len(pricing_records)} pricing records")

        except Exception as e:
            self.logger.error(f"Error extracting GPU pricing: {e}", exc_info=True)

        return pricing_records

    def _is_gpu_row(self, row_text: str) -> bool:
        """Check if a row contains GPU pricing data."""
        gpu_keywords = ['H100', 'A100', 'L40S', 'A800', 'RTX', 'A40', 'V100', 'T4', 'L4', 'MI300', 'MI250']
        row_upper = row_text.upper()
        return any(kw.upper() in row_upper for kw in gpu_keywords) and '$' in row_text

    def _parse_gpu_row(self, row, row_text: str, snapshot_date: str) -> Optional[Dict]:
        """Parse a GPU row and extract pricing information."""
        try:
            cells = row.find_all(['td', 'th'])
            if len(cells) < 2:
                return None

            # Extract GPU model from first significant cell
            gpu_model = None
            gpu_memory = None

            for cell in cells:
                cell_text = cell.get_text(strip=True)
                # Look for GPU model patterns
                gpu_match = re.search(
                    r'(H100\s*(?:SXM|PCIe)?|H200|A100\s*(?:SXM|PCIe)?|L40S?|A800\s*(?:SXM|PCIe)?|'
                    r'RTX\s*(?:A6000|A5000|A4000|4000\s*SFF)?(?:\s*Ada)?|A40|V100|T4|L4|MI300X?|MI250)',
                    cell_text, re.IGNORECASE
                )
                if gpu_match and not gpu_model:
                    gpu_model = gpu_match.group(1).strip()

                # Look for memory specs
                mem_match = re.search(r'(\d+)\s*GB\s*(HBM2e?|GDDR6)?', cell_text, re.IGNORECASE)
                if mem_match and not gpu_memory:
                    gpu_memory = f"{mem_match.group(1)}GB"

            if not gpu_model:
                return None

            # Normalize GPU type
            gpu_type = self._normalize_gpu_type(gpu_model)
            if not gpu_type:
                return None

            # Extract prices - look for "from $X.XX/hr" patterns
            prices_found = re.findall(r'(?:from\s*)?\$(\d+\.?\d*)\s*/\s*hr', row_text, re.IGNORECASE)

            if not prices_found:
                return None

            # First price is on-demand, second is committed (if exists)
            on_demand_price = float(prices_found[0])
            committed_price = float(prices_found[1]) if len(prices_found) > 1 else None

            # Create instance type name
            instance_name = gpu_type.lower().replace(' ', '-').replace('_', '-')

            records = []

            # Add on-demand record
            record = {
                'provider': 'cudo',
                'instance_type': instance_name,
                'region': 'global',
                'price': on_demand_price,
                'currency': 'USD',
                'pricing_model': 'on_demand',
                'gpu_type': gpu_type,
                'gpu_count': 1,
                'gpu_memory': gpu_memory or self._get_default_memory(gpu_type),
                'price_type': 'per_gpu',
                'source_url': self.pricing_url,
                'snapshot_date': snapshot_date,
            }

            self.logger.debug(f"Extracted: {gpu_type} on_demand @ ${on_demand_price}/hr")

            # Return on-demand record
            # If committed price exists and is different, add a separate call to create that record
            if committed_price and committed_price != on_demand_price:
                # We'll add committed as a separate record
                committed_record = record.copy()
                committed_record['pricing_model'] = 'reserved_1yr'
                committed_record['price'] = committed_price
                committed_record['instance_type'] = f"{instance_name}-committed"
                self.logger.debug(f"Extracted: {gpu_type} committed @ ${committed_price}/hr")

                # Return both records - we'll handle this in the main extraction
                return [record, committed_record]

            return record

        except Exception as e:
            self.logger.debug(f"Error parsing GPU row: {e}")
            return None

    def _normalize_gpu_type(self, gpu_model: str) -> Optional[str]:
        """Normalize GPU type name."""
        gpu_upper = gpu_model.upper().strip()

        # H100 variants
        if 'H100' in gpu_upper:
            if 'SXM' in gpu_upper:
                return 'H100_SXM'
            if 'PCIE' in gpu_upper:
                return 'H100_PCIe'
            return 'H100'

        # H200
        if 'H200' in gpu_upper:
            return 'H200'

        # A100 variants
        if 'A100' in gpu_upper:
            if 'SXM' in gpu_upper:
                return 'A100_SXM'
            if 'PCIE' in gpu_upper:
                return 'A100_PCIe'
            return 'A100'

        # A800
        if 'A800' in gpu_upper:
            return 'A800'

        # L40S
        if 'L40S' in gpu_upper:
            return 'L40S'
        if 'L40' in gpu_upper:
            return 'L40'

        # L4
        if 'L4' in gpu_upper and 'L40' not in gpu_upper:
            return 'L4'

        # RTX variants
        if 'RTX' in gpu_upper:
            if 'A6000' in gpu_upper:
                return 'RTX_A6000'
            if 'A5000' in gpu_upper:
                return 'RTX_A5000'
            if 'A4000' in gpu_upper:
                return 'RTX_A4000'
            if '4000' in gpu_upper and 'SFF' in gpu_upper:
                return 'RTX_4000_SFF'

        # A40
        if gpu_upper == 'A40' or gpu_upper.startswith('A40 '):
            return 'A40'

        # V100
        if 'V100' in gpu_upper:
            return 'V100'

        # T4
        if gpu_upper == 'T4' or gpu_upper.startswith('T4 '):
            return 'T4'

        # AMD GPUs
        if 'MI300X' in gpu_upper:
            return 'MI300X'
        if 'MI300' in gpu_upper:
            return 'MI300'
        if 'MI250' in gpu_upper:
            return 'MI250'

        return None

    def _get_default_memory(self, gpu_type: str) -> str:
        """Get default memory for known GPU types."""
        memory_map = {
            'H100': '80GB',
            'H100_SXM': '80GB',
            'H100_PCIe': '80GB',
            'H200': '141GB',
            'A100': '80GB',
            'A100_SXM': '80GB',
            'A100_PCIe': '80GB',
            'A800': '80GB',
            'L40S': '48GB',
            'L40': '48GB',
            'L4': '24GB',
            'RTX_A6000': '48GB',
            'RTX_A5000': '24GB',
            'RTX_A4000': '16GB',
            'RTX_4000_SFF': '20GB',
            'A40': '48GB',
            'V100': '32GB',
            'T4': '16GB',
            'MI300X': '192GB',
            'MI300': '192GB',
            'MI250': '128GB',
        }
        return memory_map.get(gpu_type, '80GB')
