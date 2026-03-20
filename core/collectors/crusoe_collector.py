#!/usr/bin/env python3
"""
Crusoe Cloud GPU Pricing Collector
Collects GPU pricing data from Crusoe Cloud including H100/H200 SXM and MI300X with spot pricing
"""

import logging
import re
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

import requests
from bs4 import BeautifulSoup

from core.pricing_models import PricingModel

logger = logging.getLogger(__name__)

class CrusoeCollector:
    """
    Crusoe Cloud pricing collector for GPU instances
    Clean energy GPU provider with H100/H200 SXM, MI300X and spot pricing support
    """
    
    def __init__(self):
        self.provider = "crusoe"
        self.base_url = "https://crusoe.ai"
        self.pricing_url = f"{self.base_url}/cloud/pricing"
        self.session = requests.Session()
        self.session.headers.update({
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
            'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8',
            'Accept-Language': 'en-US,en;q=0.5',
            'Accept-Encoding': 'gzip, deflate',
            'DNT': '1',
            'Connection': 'keep-alive'
        })

        self._snapshot_path = Path(__file__).resolve().parents[2] / "logs" / "crusoe_last_response.html"
        
        # GPU configurations from website data
        self.gpu_configs = {
            'GB200': {
                'gpu_memory': '186GB',
                'typical_count': 8
            },
            'B200': {
                'gpu_memory': '180GB',
                'typical_count': 8
            },
            'H200_SXM': {
                'gpu_memory': '141GB',
                'typical_count': 8
            },
            'H100_SXM': {
                'gpu_memory': '80GB',
                'typical_count': 8
            },
            'A100_80GB_SXM': {
                'gpu_memory': '80GB',
                'typical_count': 8
            },
            'A100_80GB_PCIE': {
                'gpu_memory': '80GB',
                'typical_count': 8
            },
            'A100_40GB_PCIE': {
                'gpu_memory': '40GB',
                'typical_count': 8
            },
            'L40S': {
                'gpu_memory': '48GB',
                'typical_count': 8
            },
            'A40': {
                'gpu_memory': '48GB',
                'typical_count': 8
            },
            'MI355X': {
                'gpu_memory': '288GB',
                'typical_count': 8
            },
            'MI300X': {
                'gpu_memory': '192GB',
                'typical_count': 8
            }
        }
        
        # Known pricing from CSV
        self.known_pricing = {
            'H100_SXM': {
                'on_demand': 3.90,
                'reserved_1yr': 2.93,
                'spot': None  # Variable
            },
            'H200_SXM': {
                'on_demand': 4.29,
                'reserved_1yr': 3.22,
                'spot': None
            },
            'MI300X': {
                'on_demand': 3.45,
                'reserved_1yr': 2.59,
                'spot': 0.95  # Current spot price from CSV
            }
        }

    def collect_pricing_data(self) -> List[Dict[str, Any]]:
        """
        Collect Crusoe Cloud GPU pricing data
        Returns list of pricing records
        """
        logger.info(f"Starting {self.provider} pricing collection")
        pricing_data = []

        try:
            # Get pricing page
            response = self.session.get(self.pricing_url, timeout=30)
            status = response.status_code
            logger.debug(f"{self.provider} HTTP {status} received in {response.elapsed.total_seconds():.2f}s")
            response.raise_for_status()

            soup = BeautifulSoup(response.text, 'html.parser')

            # Primary method: Extract from HTML card layout (Dec 2025 structure)
            pricing_data.extend(self._extract_from_html_cards(soup))

            # Fallback: Try JavaScript pricingData object (pre-Nov 2025 structure)
            if not pricing_data:
                pricing_data.extend(self._extract_from_javascript(response.text))

            # Final fallback: Try table parsing
            if not pricing_data:
                tables = soup.find_all('table')
                for table in tables:
                    table_text = table.get_text()
                    if any(gpu in table_text for gpu in ['H100', 'H200', 'MI300X', 'A100']):
                        pricing_data.extend(self._parse_pricing_table(table))
                        if pricing_data:
                            break

            if not pricing_data:
                snippet = self._first_snippet(response.text)
                logger.warning(
                    "No pricing data found - Crusoe page structure may have changed. "
                    f"HTML snippet: {snippet}"
                )
                self._write_debug_snapshot(response.text)

            # If no data found through scraping, log it
            if not pricing_data:
                logger.info("No Crusoe pricing records extracted")
            else:
                logger.info(f"Collected {len(pricing_data)} pricing records from {self.provider}")
            return pricing_data

        except requests.RequestException as e:
            status = getattr(getattr(e, "response", None), "status_code", "unknown")
            logger.error(
                f"HTTP error collecting {self.provider} pricing (status={status}): {e}",
                exc_info=True
            )
            if getattr(e, "response", None) is not None:
                self._write_debug_snapshot(e.response.text)
        except Exception as e:
            logger.error(f"Error collecting {self.provider} pricing: {str(e)}", exc_info=True)
            # Return empty list if collection fails
        return []

    def _extract_from_html_cards(self, soup: BeautifulSoup) -> List[Dict[str, Any]]:
        """
        Extract GPU pricing from HTML card layout (Dec 2025 structure).

        Structure:
        - div.pricing_gpu-item = card container
        - h4.pricing-item-heading = GPU name (e.g., "NVIDIA H100")
        - div.pricing-tag.is-dark = Memory (e.g., "80GB")
        - div.pricing-tag (no is-dark) = Interface (e.g., "HGX", "SXM", "PCIe")
        - First div.pricing-rich = On-demand price
        - Second div.pricing-rich = Spot price
        - "Contact sales" = price not available
        """
        pricing_records = []

        try:
            # Find all GPU pricing cards
            gpu_items = soup.find_all('div', class_='pricing_gpu-item')
            logger.debug(f"Found {len(gpu_items)} pricing_gpu-item elements")

            for item in gpu_items:
                # Skip non-GPU items (LLM API pricing, storage, etc.)
                # GPU items don't have 'is-1-m' or 'is-4' modifier classes
                item_classes = item.get('class', [])
                if 'is-1-m' in item_classes or 'is-4' in item_classes:
                    continue

                # Get GPU heading
                heading = item.find('h4', class_='pricing-item-heading')
                if not heading:
                    continue

                gpu_name = heading.get_text(strip=True)

                # Check if this is a known GPU type
                gpu_type = self._identify_gpu_from_name(gpu_name)
                if not gpu_type:
                    logger.debug(f"Skipping non-GPU item: {gpu_name}")
                    continue

                # Get memory and interface from tags
                tags = item.find_all('div', class_='pricing-tag')
                memory = None
                interface = None

                for tag in tags:
                    tag_text = tag.get_text(strip=True)
                    tag_classes = tag.get('class', [])

                    if 'is-dark' in tag_classes:
                        memory = tag_text  # e.g., "80GB", "141GB"
                    else:
                        interface = tag_text  # e.g., "HGX", "SXM", "PCIe"

                # Refine GPU type based on memory/interface for A100 variants
                gpu_type = self._refine_gpu_type(gpu_type, memory, interface)

                # Get prices from pricing-rich divs
                price_divs = item.find_all('div', class_='pricing-rich')
                prices = []

                for pd in price_divs:
                    price_text = pd.get_text(strip=True)
                    if 'contact' in price_text.lower():
                        prices.append(None)  # Contact sales = no price
                    else:
                        # Extract price value (e.g., "$3.90/GPU-hr" -> 3.90)
                        price_match = re.search(r'\$(\d+\.?\d*)', price_text)
                        if price_match:
                            prices.append(float(price_match.group(1)))
                        else:
                            prices.append(None)

                # First price = on-demand, second price = spot
                on_demand_price = prices[0] if len(prices) > 0 else None
                spot_price = prices[1] if len(prices) > 1 else None

                # Get GPU count from config or default
                gpu_count = self.gpu_configs.get(gpu_type, {}).get('typical_count', 8)
                gpu_memory = memory or self.gpu_configs.get(gpu_type, {}).get('gpu_memory', 'N/A')

                # Create records for available prices
                for pricing_model, per_gpu_price in [('on_demand', on_demand_price), ('spot', spot_price)]:
                    if per_gpu_price is None or per_gpu_price <= 0:
                        continue

                    # Crusoe shows per-GPU pricing, multiply by gpu_count for total
                    total_price = per_gpu_price * gpu_count
                    instance_type = f"{gpu_type.lower()}-{gpu_count}x"

                    record = {
                        'provider': self.provider,
                        'instance_type': instance_type,
                        'region': 'global',
                        'availability_zone': None,
                        'pricing_model': pricing_model,
                        'contract_length': None,
                        'price': total_price,
                        'price_type': 'total_instance',
                        'currency': 'USD',
                        'unit': 'hour',
                        'gpu_type': gpu_type,
                        'gpu_count': gpu_count,
                        'gpu_memory': gpu_memory,
                        'snapshot_date': datetime.now().isoformat()
                    }

                    if self.validate_pricing_record(record):
                        pricing_records.append(record)
                        logger.debug(
                            f"HTML card parser: {gpu_type} {pricing_model} "
                            f"${per_gpu_price}/GPU ({gpu_count}x = ${total_price})"
                        )

            if pricing_records:
                logger.info(f"HTML card parser extracted {len(pricing_records)} Crusoe pricing records")

        except Exception as e:
            logger.error(f"Error in HTML card parser: {e}", exc_info=True)

        return pricing_records

    def _identify_gpu_from_name(self, name: str) -> Optional[str]:
        """Identify if a name refers to a GPU and return base type."""
        name_upper = name.upper()

        # Check for known GPU patterns
        if 'GB200' in name_upper:
            return 'GB200'
        elif 'B200' in name_upper:
            return 'B200'
        elif 'H200' in name_upper:
            return 'H200_SXM'
        elif 'H100' in name_upper:
            return 'H100_SXM'
        elif 'MI355' in name_upper:
            return 'MI355X'
        elif 'MI300' in name_upper:
            return 'MI300X'
        elif 'A100' in name_upper:
            return 'A100'  # Will be refined by memory/interface
        elif 'L40S' in name_upper:
            return 'L40S'
        elif 'A40' in name_upper:
            return 'A40'
        elif 'A10' in name_upper and 'A100' not in name_upper:
            return 'A10'

        return None

    def _refine_gpu_type(self, base_type: str, memory: Optional[str], interface: Optional[str]) -> str:
        """Refine GPU type based on memory and interface info."""
        if base_type != 'A100':
            return base_type

        # A100 has multiple variants: 80GB SXM, 80GB PCIe, 40GB PCIe
        memory_str = (memory or '').upper()
        interface_str = (interface or '').upper()

        if 'SXM' in interface_str:
            return 'A100_80GB_SXM'
        elif 'PCIE' in interface_str or 'PCI' in interface_str:
            if '40' in memory_str:
                return 'A100_40GB_PCIE'
            else:
                return 'A100_80GB_PCIE'

        # Default to 80GB SXM if interface unclear
        return 'A100_80GB_SXM'

    def _extract_from_javascript(self, html_text: str) -> List[Dict[str, Any]]:
        """
        Extract GPU pricing from JavaScript pricingData object in page source.
        This is the most reliable method as it captures all pricing models including spot.
        Uses regex extraction instead of JSON parsing due to trailing commas in JavaScript.
        """
        pricing_records = []

        try:
            # Find the start of pricingData
            start_pattern = r'const\s+pricingData\s*=\s*\{'
            start_match = re.search(start_pattern, html_text)

            if not start_match:
                logger.debug("No JavaScript pricingData object found")
                return pricing_records

            # Find the matching closing brace by counting braces
            start_pos = start_match.end() - 1  # Position of opening '{'
            brace_count = 0
            end_pos = start_pos

            for i in range(start_pos, len(html_text)):
                if html_text[i] == '{':
                    brace_count += 1
                elif html_text[i] == '}':
                    brace_count -= 1
                    if brace_count == 0:
                        end_pos = i + 1
                        break

            pricing_data_str = html_text[start_match.start():end_pos]

            # Extract GPU array from pricingData
            gpu_array_pattern = r'gpu:\s*\[([\s\S]+?)\n\s*\]'
            gpu_array_match = re.search(gpu_array_pattern, pricing_data_str)

            if not gpu_array_match:
                logger.debug("No GPU array found in pricingData")
                return pricing_records

            gpu_array_str = gpu_array_match.group(1)

            # Extract each GPU entry by counting braces
            gpu_entries = []
            brace_count = 0
            current_entry = ""
            in_entry = False

            for char in gpu_array_str:
                if char == '{':
                    if brace_count == 0:
                        in_entry = True
                        current_entry = ""
                    brace_count += 1

                if in_entry:
                    current_entry += char

                if char == '}':
                    brace_count -= 1
                    if brace_count == 0 and in_entry:
                        gpu_entries.append(current_entry)
                        in_entry = False

            for gpu_entry_str in gpu_entries:
                try:
                    # Extract fields
                    label_match = re.search(r'label:\s*"([^"]+)"', gpu_entry_str)
                    if not label_match:
                        continue
                    gpu_label = label_match.group(1)

                    # Extract info block
                    info_match = re.search(r'info:\s*\{([^}]+)\}', gpu_entry_str)
                    gpu_info = {}
                    if info_match:
                        info_str = info_match.group(1)
                        memory_match = re.search(r'memory:\s*"([^"]+)"', info_str)
                        type_match = re.search(r'type:\s*"([^"]+)"', info_str)
                        if memory_match:
                            gpu_info['memory'] = memory_match.group(1)
                        if type_match:
                            gpu_info['type'] = type_match.group(1)

                    # Extract prices block
                    prices_match = re.search(r'prices:\s*\{([^}]+)\}', gpu_entry_str)
                    if not prices_match:
                        continue

                    prices_str = prices_match.group(1)
                    prices = {}
                    for price_match in re.finditer(r'(\w+):\s*([\d.]+)', prices_str):
                        price_key = price_match.group(1)
                        price_val = float(price_match.group(2))
                        prices[price_key] = price_val

                    # Extract numOfGpus
                    num_gpus_match = re.search(r'numOfGpus:\s*\[[^\]]*value:\s*(\d+)', gpu_entry_str)
                    gpu_count = int(num_gpus_match.group(1)) if num_gpus_match else 8

                    # Map label to our GPU type naming
                    gpu_type = self._map_gpu_label(gpu_label, gpu_info)
                    if not gpu_type:
                        continue

                    gpu_memory = gpu_info.get('memory', 'N/A')

                    # Create records for each pricing model
                    pricing_models_map = {
                        'oneDay': ('on_demand', None),
                        'spot': ('spot', None),
                        'sixMonth': ('reserved', '6mo'),
                        'oneYear': ('reserved', '1yr'),
                        'threeYear': ('reserved', '3yr'),
                    }

                    for price_key, (pricing_model, contract_length) in pricing_models_map.items():
                        if price_key not in prices:
                            continue

                        per_gpu_price = prices[price_key]
                        if per_gpu_price <= 0:
                            continue

                        # Crusoe shows per-GPU pricing, multiply by gpu_count for total
                        total_price = per_gpu_price * gpu_count
                        instance_type = f"{gpu_type.lower()}-{gpu_count}x"

                        record = {
                            'provider': self.provider,
                            'instance_type': instance_type,
                            'region': 'global',
                            'availability_zone': None,
                            'pricing_model': pricing_model,
                            'contract_length': contract_length,
                            'price': total_price,
                            'price_type': 'total_instance',
                            'currency': 'USD',
                            'unit': 'hour',
                            'gpu_type': gpu_type,
                            'gpu_count': gpu_count,
                            'gpu_memory': gpu_memory,
                            'snapshot_date': datetime.now().isoformat()
                        }

                        if self.validate_pricing_record(record):
                            pricing_records.append(record)
                            logger.debug(f"JS parser: {gpu_type} {pricing_model} ${per_gpu_price}/GPU ({gpu_count}x = ${total_price})")

                except Exception as e:
                    logger.debug(f"Error parsing GPU entry: {e}")
                    continue

            if pricing_records:
                logger.info(f"JavaScript parser extracted {len(pricing_records)} Crusoe pricing records")

        except Exception as e:
            logger.error(f"Error extracting from JavaScript: {e}")

        return pricing_records

    def _map_gpu_label(self, label: str, info: dict) -> Optional[str]:
        """Map Crusoe's GPU labels to our standardized GPU types"""
        label_upper = label.upper()

        if 'MI300X' in label_upper:
            return 'MI300X'
        elif 'MI355X' in label_upper:
            return 'MI355X'
        elif 'H200' in label_upper:
            return 'H200_SXM'
        elif 'H100' in label_upper:
            return 'H100_SXM'
        elif 'B200' in label_upper:
            return 'B200'
        elif 'GB200' in label_upper:
            return 'GB200'
        elif 'A100' in label_upper:
            # Distinguish by interface type
            interface = info.get('type', '').upper()
            memory = info.get('memory', '').upper()

            if 'SXM' in interface:
                return 'A100_80GB_SXM'
            elif 'PCIE' in interface or 'PCIe' in interface:
                if '80' in memory:
                    return 'A100_80GB_PCIE'
                elif '40' in memory:
                    return 'A100_40GB_PCIE'
                return 'A100_PCIE'
            return 'A100'
        elif 'L40S' in label_upper:
            return 'L40S'
        elif 'A40' in label_upper:
            return 'A40'
        elif 'A10' in label_upper:
            return 'A10'

        logger.debug(f"Unknown GPU label: {label}")
        return None

    def _extract_gpu_pricing(self, soup: BeautifulSoup) -> List[Dict[str, Any]]:
        """Extract GPU pricing from Crusoe pricing page"""
        pricing_records = []
        
        try:
            # Look for pricing tables - they might not have "GPU Pricing" text
            tables = soup.find_all('table')
            for table in tables:
                table_text = table.get_text()
                # Check if this table contains GPU models we're looking for
                if any(gpu in table_text for gpu in ['H100', 'H200', 'MI300X', 'A100', 'A40', 'L40S']):
                    pricing_records.extend(self._parse_pricing_table(table))
                    if pricing_records:  # If we found data, stop
                        break

            if not pricing_records:
                flex_records = self._parse_flexible_layout(soup)
                if flex_records:
                    logger.info(f"Found {len(flex_records)} Crusoe records using flexible layout parser")
                    pricing_records.extend(flex_records)
                    
        except Exception as e:
            logger.error(f"Error extracting GPU pricing: {str(e)}")
            
        return pricing_records

    def _parse_pricing_section(self, section) -> List[Dict[str, Any]]:
        """Parse pricing section for GPU instances"""
        pricing_records = []
        
        try:
            section_text = section.get_text()
            
            # Detect GPU type
            gpu_type = None
            for gpu_name in self.gpu_configs.keys():
                if gpu_name.replace('_', '') in section_text.replace(' ', '').upper():
                    gpu_type = gpu_name
                    break
                    
            if not gpu_type:
                return pricing_records
                
            # Extract prices
            price_matches = re.findall(r'\$(\d+\.?\d*)', section_text)
            
            for price_str in price_matches:
                try:
                    price = float(price_str)
                    
                    # Determine pricing model based on context
                    pricing_model = 'on_demand'
                    contract_length = None
                    
                    section_lower = section_text.lower()
                    if 'spot' in section_lower or 'current spot' in section_lower:
                        pricing_model = 'spot'
                    elif 'reserve' in section_lower or '1 yr' in section_lower or '1 year' in section_lower:
                        pricing_model = PricingModel.normalize('reserved')  # This will become 'reserved_1yr'
                        contract_length = '1yr'
                        
                    gpu_count = self.gpu_configs[gpu_type]['typical_count']
                    instance_type = f"{gpu_type.lower()}-{gpu_count}x"
                    
                    # Crusoe website shows per-GPU prices, need to multiply by gpu_count for total instance price
                    total_price = price * gpu_count
                    
                    record = {
                        'provider': self.provider,
                        'instance_type': instance_type,
                        'region': 'global',
                        'availability_zone': None,
                        'pricing_model': pricing_model,
                        'contract_length': contract_length,
                        'price': total_price,
                        'price_type': 'total_instance',
                        'currency': 'USD',
                        'unit': 'hour',
                        'gpu_type': gpu_type,
                        'gpu_count': gpu_count,
                        'gpu_memory': self.gpu_configs[gpu_type]['gpu_memory'],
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
            
            # Get header row to identify pricing columns
            header_row = rows[0] if rows else None
            pricing_columns = {}
            
            if header_row:
                headers = header_row.find_all(['th', 'td'])
                for idx, header in enumerate(headers):
                    header_text = header.get_text(strip=True).lower()
                    if 'on-demand' in header_text or 'on demand' in header_text:
                        pricing_columns['on_demand'] = idx
                    elif 'spot' in header_text:
                        pricing_columns['spot'] = idx
                    elif '6-month' in header_text or '6 month' in header_text:
                        pricing_columns['reserved_6mo'] = idx
                    elif '1-year' in header_text or '1 year' in header_text:
                        pricing_columns['reserved_1yr'] = idx
                    elif '3-year' in header_text or '3 year' in header_text:
                        pricing_columns['reserved_3yr'] = idx
            
            # Parse data rows
            for row in rows[1:]:  # Skip header row
                cells = row.find_all(['td', 'th'])
                if len(cells) < 2:
                    continue
                
                # Extract GPU info from first cell - try divs first, then fallback to text
                first_cell = cells[0]
                first_cell_text = first_cell.get_text(strip=True)
                divs = first_cell.find_all('div')
                
                gpu_model = ""
                gpu_memory = ""
                gpu_interface = ""
                
                if len(divs) >= 5:
                    # divs[1] = GPU model (e.g., "NVIDIA H200")
                    # divs[3] = Memory (e.g., "141GB")
                    # divs[4] = Interface (e.g., "SXM")
                    gpu_model = divs[1].get_text(strip=True) if len(divs) > 1 else ""
                    gpu_memory = divs[3].get_text(strip=True) if len(divs) > 3 else ""
                    gpu_interface = divs[4].get_text(strip=True) if len(divs) > 4 else ""
                
                # If divs didn't work, use the full text
                if not gpu_model:
                    gpu_model = first_cell_text
                
                # Detect GPU type from the text content
                gpu_type = None
                text_upper = first_cell_text.upper()
                
                if 'H200' in text_upper:
                    gpu_type = 'H200_SXM'
                elif 'H100' in text_upper:
                    gpu_type = 'H100_SXM'
                elif 'MI300X' in text_upper:
                    gpu_type = 'MI300X'
                elif 'A100' in text_upper:
                    if '80GB' in text_upper or '80 GB' in text_upper:
                        if 'SXM' in text_upper:
                            gpu_type = 'A100_80GB_SXM'
                        else:
                            gpu_type = 'A100_80GB_PCIE'
                    elif '40GB' in text_upper or '40 GB' in text_upper:
                        gpu_type = 'A100_40GB_PCIE'
                elif 'L40S' in text_upper:
                    gpu_type = 'L40S'
                elif 'A40' in text_upper:
                    gpu_type = 'A40'
                
                if not gpu_type:
                    continue
                
                # Extract prices for each pricing model
                for pricing_model, col_idx in pricing_columns.items():
                    if col_idx < len(cells):
                        price_text = cells[col_idx].get_text(strip=True)
                        
                        # Skip "Contact Sales" entries
                        if 'contact' in price_text.lower():
                            continue
                        
                        # Extract price
                        price_match = re.search(r'\$(\d+\.?\d*)', price_text)
                        if price_match:
                            try:
                                price = float(price_match.group(1))
                                
                                # Determine actual pricing model and contract length
                                if 'spot' in pricing_model:
                                    model = 'spot'
                                    contract_length = None
                                elif 'reserved' in pricing_model:
                                    model = 'reserved'
                                    if '6mo' in pricing_model:
                                        contract_length = '6mo'
                                    elif '1yr' in pricing_model:
                                        contract_length = '1yr'
                                    elif '3yr' in pricing_model:
                                        contract_length = '3yr'
                                    else:
                                        contract_length = None
                                else:
                                    model = 'on_demand'
                                    contract_length = None
                                
                                # Get GPU count from config or default
                                if gpu_type in self.gpu_configs:
                                    gpu_count = self.gpu_configs[gpu_type]['typical_count']
                                    gpu_memory_str = self.gpu_configs[gpu_type]['gpu_memory']
                                else:
                                    gpu_count = 1  # Default
                                    gpu_memory_str = gpu_memory
                                
                                instance_type = f"{gpu_type.lower()}-{gpu_count}x"
                                
                                # Crusoe website shows per-GPU prices, need to multiply by gpu_count for total instance price
                                total_price = price * gpu_count
                                
                                record = {
                                    'provider': self.provider,
                                    'instance_type': instance_type,
                                    'region': 'global',
                                    'availability_zone': None,
                                    'pricing_model': model,
                                    'contract_length': contract_length,
                                    'price': total_price,
                        'price_type': 'total_instance',
                                    'currency': 'USD',
                                    'unit': 'hour',
                                    'gpu_type': gpu_type,
                                    'gpu_count': gpu_count,
                                    'gpu_memory': gpu_memory_str,
                                    'snapshot_date': datetime.now().isoformat()
                                }
                                
                                if self.validate_pricing_record(record):
                                    pricing_records.append(record)
                                    
                            except ValueError:
                                continue
                    
        except Exception as e:
            logger.error(f"Error parsing pricing table: {str(e)}")
            
        return pricing_records

    # Removed _generate_known_pricing method - no longer using hardcoded fallback data

    def _parse_flexible_layout(self, soup: BeautifulSoup) -> List[Dict[str, Any]]:
        """
        Fallback parser for card-based or text-heavy layouts without explicit tables.
        Scans nearby text around GPU model mentions to infer pricing.
        """
        pricing_records: List[Dict[str, Any]] = []
        try:
            page_text = soup.get_text(separator=" ", strip=True)
            if not page_text:
                return pricing_records

            normalized_text = re.sub(r'\s+', ' ', page_text)

            alias_map: Dict[str, List[str]] = {
                'H200_SXM': ['H200 SXM', 'NVIDIA H200', 'H200'],
                'H100_SXM': ['H100 SXM', 'NVIDIA H100', 'H100'],
                'MI300X': ['MI300X', 'AMD MI300X', 'MI300 X'],
                'A100_80GB_SXM': ['A100 80GB SXM', 'A100 80GB'],
                'A100_80GB_PCIE': ['A100 80GB PCI-E', 'A100 80GB PCIE'],
                'A100_40GB_PCIE': ['A100 40GB', 'A100 40GB PCIE'],
                'L40S': ['L40S', 'L40 S'],
                'A40': ['A40'],
            }

            seen_keys = set()

            for gpu_type, aliases in alias_map.items():
                for alias in aliases:
                    alias_pattern = re.escape(alias)
                    for match in re.finditer(alias_pattern, normalized_text, re.IGNORECASE):
                        start = max(match.start() - 200, 0)
                        end = min(match.end() + 200, len(normalized_text))
                        window = normalized_text[start:end]
                        window_lower = window.lower()

                        for price_match in re.finditer(r'\$\s*(\d+\.?\d*)', window):
                            try:
                                price_val = float(price_match.group(1))
                            except ValueError:
                                continue

                            if price_val <= 0:
                                continue

                            price_context_start = max(price_match.start() - 60, 0)
                            price_context_end = min(price_match.end() + 60, len(window))
                            price_context = window_lower[price_context_start:price_context_end]

                            pricing_model, contract_length = self._infer_pricing_model(price_context)

                            key = (gpu_type, pricing_model, contract_length, price_val)
                            if key in seen_keys:
                                continue

                            gpu_config = self.gpu_configs.get(gpu_type, {'typical_count': 1, 'gpu_memory': None})
                            gpu_count = gpu_config.get('typical_count', 1)
                            gpu_memory_str = gpu_config.get('gpu_memory')

                            instance_type = f"{gpu_type.lower()}-{gpu_count}x"
                            total_price = price_val * gpu_count  # Crusoe prices are per GPU in marketing material

                            record = {
                                'provider': self.provider,
                                'instance_type': instance_type,
                                'region': 'global',
                                'availability_zone': None,
                                'pricing_model': pricing_model,
                                'contract_length': contract_length,
                                'price': total_price,
                                'price_type': 'total_instance',
                                'currency': 'USD',
                                'unit': 'hour',
                                'gpu_type': gpu_type,
                                'gpu_count': gpu_count,
                                'gpu_memory': gpu_memory_str,
                                'snapshot_date': datetime.now().isoformat()
                            }

                            if self.validate_pricing_record(record):
                                pricing_records.append(record)
                                seen_keys.add(key)
                                logger.info(
                                    f"Flexible parser captured {gpu_type} ({pricing_model}) @ ${price_val}/GPU"
                                )

        except Exception as exc:
            logger.error(f"Flexible Crusoe parsing failed: {exc}", exc_info=True)

        return pricing_records

    def _infer_pricing_model(self, context: str) -> tuple[str, Optional[str]]:
        """
        Infer pricing model and contract length from surrounding text.
        """
        ctx = context.lower()

        if 'spot' in ctx or 'preemptible' in ctx:
            return PricingModel.normalize('spot'), None

        if 'on-demand' in ctx or 'on demand' in ctx or 'pay as you go' in ctx:
            return PricingModel.normalize('on_demand'), None

        if any(token in ctx for token in ['3 year', '36 month', '3yr', '36-month']):
            return 'reserved', '3yr'

        if any(token in ctx for token in ['2 year', '24 month', '2yr', '24-month']):
            return 'reserved', '2yr'

        if any(token in ctx for token in ['6 month', '6-month', '6month']):
            return 'reserved', '6mo'

        if 'reserved' in ctx or 'commit' in ctx or any(token in ctx for token in ['1 year', '12 month', '12-month', '1yr']):
            return 'reserved', '1yr'

        return PricingModel.normalize('on_demand'), None

    def _first_snippet(self, html: Optional[str], length: int = 400) -> str:
        if not html:
            return "(empty response)"
        snippet = re.sub(r'\s+', ' ', html).strip()
        return snippet[:length] + ("…" if len(snippet) > length else "")

    def _write_debug_snapshot(self, html: Optional[str]) -> None:
        if not html:
            return
        try:
            self._snapshot_path.parent.mkdir(parents=True, exist_ok=True)
            # Restrict snapshot size to avoid huge files
            sanitized_html = html[:200_000]
            self._snapshot_path.write_text(sanitized_html, encoding="utf-8")
            logger.info(f"Crusoe response snapshot written to {self._snapshot_path}")
        except Exception as exc:
            logger.error(f"Unable to write Crusoe snapshot: {exc}")

    def validate_pricing_record(self, record: Dict[str, Any]) -> bool:
        """Validate pricing record has required fields"""
        required_fields = ['provider', 'instance_type', 'region', 'pricing_model', 'price', 'gpu_type']
        
        for field in required_fields:
            if field not in record or record[field] is None:
                return False
                
        # Validate price is reasonable
        if not isinstance(record['price'], (int, float)) or record['price'] <= 0:
            return False
            
        # Validate price is in reasonable range
        if record['price'] > 50:  # Too high for per-GPU hour
            return False
            
        return True

def collect_crusoe_pricing() -> List[Dict[str, Any]]:
    """Main entry point for Crusoe Cloud pricing collection"""
    collector = CrusoeCollector()
    return collector.collect_pricing_data()

if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    pricing_data = collect_crusoe_pricing()
    print(f"Collected {len(pricing_data)} Crusoe Cloud pricing records")
    for record in pricing_data:
        print(f"  {record['instance_type']}: ${record['price']}/hr ({record['pricing_model']})")
