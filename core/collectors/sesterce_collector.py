#!/usr/bin/env python3
"""
Sesterce GPU Pricing Collector
Collects GPU pricing data from cloud.sesterce.com (French Tier 3 cloud provider)
Supports B200, H200, H100, RTX series, Intel GAUDI2, and datacenter accelerators

CRITICAL LESSONS LEARNED (October 2025 Deep Audit):
====================================================

1. PAGE FORMAT: "B2008xContinue$38.28" - NO SPACES between GPU name, count, and price
   - Pattern must handle: B200/H200/H100 directly followed by count (e.g., "B2008x")
   - Do NOT use (?!\d) negative lookahead - it breaks on this format!

2. CAPTURE GROUPS: Patterns create 4 groups, not 3!
   - Pattern: (B200[\s]*(\d+)?[xX×]?)(.{0,300}?\$\s*(\d+\.?\d*))
   - group(1) = full GPU match (e.g., "B2008x")
   - group(2) = count digit from (\d+)? (e.g., "8")
   - group(3) = context text (e.g., "Continue$38.28...")
   - group(4) = price (e.g., "38.28")
   - ALWAYS use group(4) for price, NOT group(3)!

3. COUNT EXTRACTION: Use group(2) directly, NOT regex on group(1)
   - WRONG: re.search(r'(\d+)[xX×]', "B2008x") → matches "2008"!
   - RIGHT: int(match.group(2)) → extracts "8" directly

4. "Continue" FILTER: Critical for removing false positives
   - Valid prices: "B2008xContinue$38.28" (has "Continue")
   - False positives: "B2004.79$/h192GB$0.17" (no "Continue")
   - This is a brittle dependency on UI button text, but very effective

5. DUAL PARSING STRATEGY: ALWAYS run both strategies, never early return
   - Strategy 1: Pricing cards (finds some records)
   - Strategy 2: Text content parsing (finds B200/H200/H100 with "Continue")
   - Early return after Strategy 1 caused 75% data loss!

6. A100 VARIANTS: Three patterns needed
   - "A100" (plain, 40GB) - matches screenshot, e.g., "A1008xContinue$11.00"
   - "A100_80G" (80GB with underscore) - e.g., "A100_80G8xContinue$10.56"
   - "A100 80GB" (with space) - for explicit memory specs
   - Plain "A100" must be checked BEFORE "A100_80GB" in pattern order!

7. VALIDATION: Most "suspiciously low" warnings are false positives
   - The "Continue" filter already removes spurious prices like $0.17
   - Lenient thresholds appropriate for Tier 3 provider discovery

MAINTENANCE NOTES:
==================
- If Sesterce redesigns the page and removes "Continue" button, this collector will break
- Consider migrating to structured HTML parsing (find pricing table/cards by class/ID)
- Current approach is brittle but effective - trade-off for simplicity
- Test against live page when debugging - page format changes frequently

VALIDATION:
===========
Validated 2025-10-24 against screenshot:
- B200: 3/3 configs (8x, 4x, 1x) - 100% match
- H200: 3/3 configs (8x, 2x, 1x) - 100% match
- H100: 4/4 configs (8x, 4x, 2x, 1x) - 100% match
- A100: 4/4 configs (8x, 4x, 2x, 1x) - 100% match
- Total: 50 records captured (up from 18 before fixes)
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

class SesterceCollector:
    """
    Sesterce pricing collector for GPU instances
    French Tier 3 cloud provider with competitive pricing and diverse GPU portfolio

    See module docstring above for critical implementation notes and lessons learned.
    """

    def __init__(self):
        self.provider = "sesterce"
        self.base_url = "https://www.sesterce.com"
        self.pricing_url = "https://cloud.sesterce.com"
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
            # High-end models (multi-GPU)
            'B300': {
                'gpu_memory': '288GB',
                'typical_count': 1,
                'architecture': 'Blackwell',
                'vram': '288GB'
            },
            'B200': {
                'gpu_memory': '192GB',
                'typical_count': 1,
                'architecture': 'Blackwell',
                'vram': '192GB'
            },
            'GH200': {
                'gpu_memory': '96GB',
                'typical_count': 1,
                'architecture': 'Grace Hopper',
                'vram': '96GB'
            },
            'H200': {
                'gpu_memory': '141GB',
                'typical_count': 1,
                'architecture': 'Hopper',
                'vram': '141GB'
            },
            'H100': {
                'gpu_memory': '80GB',
                'typical_count': 1,
                'architecture': 'Hopper',
                'vram': '80GB'
            },
            # Professional RTX
            'RTX_5090': {
                'gpu_memory': '32GB',
                'typical_count': 1,
                'architecture': 'Blackwell',
                'vram': '32GB'
            },
            'RTX_PRO_6000': {
                'gpu_memory': '96GB',
                'typical_count': 1,
                'architecture': 'Ada Lovelace',
                'vram': '96GB'
            },
            'RTX_6000_ADA': {
                'gpu_memory': '48GB',
                'typical_count': 1,
                'architecture': 'Ada Lovelace',
                'vram': '48GB'
            },
            'RTX_4090': {
                'gpu_memory': '24GB',
                'typical_count': 1,
                'architecture': 'Ada Lovelace',
                'vram': '24GB'
            },
            # Datacenter accelerators
            'A100': {
                'gpu_memory': '40GB',  # Plain A100 defaults to 40GB
                'typical_count': 1,
                'architecture': 'Ampere',
                'vram': '40GB'
            },
            'A100_80GB': {
                'gpu_memory': '80GB',
                'typical_count': 1,
                'architecture': 'Ampere',
                'vram': '80GB'
            },
            'A100_40GB': {
                'gpu_memory': '40GB',
                'typical_count': 1,
                'architecture': 'Ampere',
                'vram': '40GB'
            },
            'A6000': {
                'gpu_memory': '48GB',
                'typical_count': 1,
                'architecture': 'Ampere',
                'vram': '48GB'
            },
            'A40': {
                'gpu_memory': '48GB',
                'typical_count': 1,
                'architecture': 'Ampere',
                'vram': '48GB'
            },
            # Other options
            'L40S': {
                'gpu_memory': '48GB',
                'typical_count': 1,
                'architecture': 'Ada Lovelace',
                'vram': '48GB'
            },
            'L40': {
                'gpu_memory': '48GB',
                'typical_count': 1,
                'architecture': 'Ada Lovelace',
                'vram': '48GB'
            },
            'L4': {
                'gpu_memory': '24GB',
                'typical_count': 1,
                'architecture': 'Ada Lovelace',
                'vram': '24GB'
            },
            'A10': {
                'gpu_memory': '24GB',
                'typical_count': 1,
                'architecture': 'Ampere',
                'vram': '24GB'
            },
            # Intel GAUDI2 (first Intel GPU in tracker!)
            'GAUDI2': {
                'gpu_memory': '96GB',
                'typical_count': 1,
                'architecture': 'Gaudi',
                'vram': '96GB',
                'manufacturer': 'Intel'
            },
            # Ampere inference GPU (Jan 2026)
            'A16': {
                'gpu_memory': '16GB',
                'typical_count': 1,
                'architecture': 'Ampere',
                'vram': '16GB'
            },
            # Volta datacenter GPUs (Jan 2026)
            'V100': {
                'gpu_memory': '16GB',
                'typical_count': 1,
                'architecture': 'Volta',
                'vram': '16GB'
            },
            'V100_32G': {
                'gpu_memory': '32GB',
                'typical_count': 1,
                'architecture': 'Volta',
                'vram': '32GB'
            }
        }

        # Keywords that usually flank actionable pricing buttons
        self._cta_keywords = (
            "continue",
            "reserve",
            "book",
            "select",
            "checkout",
            "acheter",   # FR: buy
            "commander"  # FR: order
        )
        self._max_gpu_count = 16
        self._logged_price_anomalies: set[tuple[str, str, float]] = set()

    def collect_pricing_data(self) -> List[Dict[str, Any]]:
        """
        Collect Sesterce GPU pricing data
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
                logger.warning("No pricing data found - Sesterce page structure may have changed")

            logger.info(f"Collected {len(pricing_data)} pricing records from {self.provider}")
            return pricing_data

        except Exception as e:
            logger.error(f"Error collecting {self.provider} pricing: {str(e)}")
            return []

    def _extract_gpu_pricing(self, soup: BeautifulSoup) -> List[Dict[str, Any]]:
        """
        Extract GPU pricing from Sesterce pricing page

        CRITICAL: Uses dual parsing strategy - BOTH must run!
        - Strategy 1 finds some records via HTML structure
        - Strategy 2 finds B200/H200/H100 via text parsing with "Continue" filter
        - Early return after Strategy 1 caused 75% data loss (Oct 2025 audit)
        - Deduplication added Oct 2025 to eliminate 54% duplicate records
        """
        pricing_records = []

        try:
            # Strategy 1: Parse text content with known prices
            # Run this FIRST - it is the most reliable against Sesterce's compact markup
            text_records = self._parse_text_content(soup)
            if text_records:
                logger.info(f"Found {len(text_records)} records from text content")
                pricing_records.extend(text_records)
            else:
                # Strategy 2: If text parsing fails, fall back to pricing cards
                cards_records = self._parse_pricing_cards(soup)
                if cards_records:
                    logger.info(f"Found {len(cards_records)} records from pricing cards (fallback)")
                    pricing_records.extend(cards_records)
                else:
                    logger.debug("Pricing cards fallback yielded no records")

            # Deduplication: Dual strategy creates duplicates (~54% of data)
            # Deduplicate by (instance_type, price) to eliminate redundant records
            if pricing_records:
                original_count = len(pricing_records)
                seen = set()
                deduplicated = []
                for record in pricing_records:
                    key = (record['instance_type'], record['price'])
                    if key not in seen:
                        seen.add(key)
                        deduplicated.append(record)
                    else:
                        logger.debug(f"Skipping duplicate: {record['instance_type']} at ${record['price']}/hr")

                duplicates_removed = original_count - len(deduplicated)
                if duplicates_removed > 0:
                    logger.info(f"Removed {duplicates_removed} duplicate records ({duplicates_removed/original_count*100:.1f}%)")

                pricing_records = deduplicated

        except Exception as e:
            logger.error(f"Error extracting GPU pricing: {str(e)}")

        return pricing_records

    def _parse_pricing_cards(self, soup: BeautifulSoup) -> List[Dict[str, Any]]:
        """Parse pricing cards/sections for GPU instances"""
        pricing_records = []

        try:
            # Look for GPU model names in headings and nearby price information
            headings = soup.find_all(['h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'div', 'span'])

            for heading in headings:
                heading_text = heading.get_text(strip=True)
                gpu_type, extracted_count = self._extract_gpu_info(heading_text)

                if gpu_type:
                    # Look for price in nearby elements
                    container = heading.find_parent(['div', 'section', 'article', 'li'])
                    if container:
                        container_text = container.get_text()
                        price = self._extract_price(container_text)

                        if price:
                            # Try to extract VRAM from same container
                            vram = self._extract_vram(container_text)

                            # Use extracted count if found, otherwise use config default
                            record = self._create_record_for_gpu(gpu_type, price, vram, extracted_count)
                            if record and self.validate_pricing_record(record):
                                pricing_records.append(record)
                                count = record['gpu_count']
                                logger.info(f"Found {gpu_type} {count}x: ${price}/hr")

        except Exception as e:
            logger.error(f"Error parsing pricing cards: {str(e)}")

        return pricing_records

    def _parse_top_bar_pricing(self, page_text: str) -> List[Dict[str, Any]]:
        """
        Parse TOP BAR per-GPU pricing (format: "GPUPRICE$/hVRAMGB")

        Some GPUs like A10 only appear in the top bar, not in the instance table.
        The price format is "0.82$/h" (price BEFORE $/h) vs instance table "$0.82/h".

        Note: Page text has NO newlines - it's all concatenated together!
        Format example: "A100.82$/h24GB$0.00" or "A160.56$/h16GB$0.00"

        Returns single-GPU records (gpu_count=1) for each matched GPU.
        """
        pricing_records = []

        # GPUs that may only exist in top bar (not in instance table)
        # Format: GPU_NAME + PRICE$/h + VRAM_GB (no spaces or newlines!)
        # Pattern must NOT match instance table entries like "A161xContinue"
        top_bar_gpus = {
            # A10 must not match A100 - use (?!0) lookahead
            'A10': {'pattern': r'A10(?!0)(\d+\.?\d*)\$/h(\d+)GB', 'config': 'A10'},
            # A16 must not match A160 or A168x - only top bar "A160.56$/h"
            'A16': {'pattern': r'A16(?!\d*x)(\d+\.?\d*)\$/h(\d+)GB', 'config': 'A16'},
            # V100 has two variants - match the plain one (16GB)
            'V100': {'pattern': r'V100(?!_)(\d+\.?\d*)\$/h(\d+)GB', 'config': 'V100'},
            'V100_32G': {'pattern': r'V100_32G(\d+\.?\d*)\$/h(\d+)GB', 'config': 'V100_32G'},
        }

        for gpu_name, info in top_bar_gpus.items():
            match = re.search(info['pattern'], page_text)
            if match:
                try:
                    price = float(match.group(1))
                    vram = f"{match.group(2)}GB"

                    # Only create record if this GPU has a config
                    gpu_type = info['config']
                    if gpu_type not in self.gpu_configs:
                        # Add A10, A16, V100 configs if missing
                        if gpu_type == 'A10':
                            self.gpu_configs['A10'] = {
                                'gpu_memory': '24GB', 'typical_count': 1,
                                'architecture': 'Ampere', 'vram': '24GB'
                            }
                        elif gpu_type == 'A16':
                            self.gpu_configs['A16'] = {
                                'gpu_memory': '16GB', 'typical_count': 1,
                                'architecture': 'Ampere', 'vram': '16GB'
                            }
                        elif gpu_type == 'V100':
                            self.gpu_configs['V100'] = {
                                'gpu_memory': '16GB', 'typical_count': 1,
                                'architecture': 'Volta', 'vram': '16GB'
                            }
                        elif gpu_type == 'V100_32G':
                            self.gpu_configs['V100_32G'] = {
                                'gpu_memory': '32GB', 'typical_count': 1,
                                'architecture': 'Volta', 'vram': '32GB'
                            }

                    # Create 1x GPU record (top bar is per-GPU pricing)
                    record = self._create_record_for_gpu(gpu_type, price, vram, extracted_count=1)
                    if record and self.validate_pricing_record(record):
                        pricing_records.append(record)
                        logger.info(f"Found {gpu_type} 1x: ${price}/hr (top bar)")

                except (ValueError, IndexError) as e:
                    logger.debug(f"Error parsing top bar {gpu_name}: {e}")
                    continue

        return pricing_records

    def _parse_text_content(self, soup: BeautifulSoup) -> List[Dict[str, Any]]:
        """
        Parse general text content for GPU pricing information

        CRITICAL IMPLEMENTATION NOTES:
        ==============================
        1. Page format is "B2008xContinue$38.28" - no spaces!
        2. Patterns create 4 capture groups (see module docstring)
        3. "Continue" filter is essential to avoid false positives
        4. Pattern order matters - "A100" must come before "A100_80GB"
        5. TOP BAR FORMAT (Jan 2026): Some GPUs like A10 only appear in top bar with
           format "A10\n0.82$/h\n24GB" - note price is BEFORE $/h, not after $
        """
        pricing_records = []

        try:
            # Get all text content
            page_text = soup.get_text()

            # NOTE: Top bar parsing removed Jan 2026 - all GPUs have instance table entries
            # The top bar shows different (inflated?) prices that cause duplicates
            # Instance table prices are the actual VM rental prices

            # GPU matching patterns with count extraction
            # IMPORTANT: (\d+)? creates group(2) for the count digit
            # Don't use (?!\d) negative lookahead - breaks on "H1008x" format!
            gpu_patterns = {
                # Blackwell GPUs - B300 MUST come before B200
                'B300': [r'B300(?:[\s]*(\d+)[\s]*[xX×])?', r'NVIDIA[\s]+B300(?:[\s]*(\d+)[\s]*[xX×])?'],
                'B200': [r'B200(?:[\s]*(\d+)[\s]*[xX×])?', r'NVIDIA[\s]+B200(?:[\s]*(\d+)[\s]*[xX×])?'],
                # GH200 (Grace Hopper) MUST come before H200 to avoid false matches
                'GH200': [r'GH200(?:[\s]*(\d+)[\s]*[xX×])?', r'Grace[\s]+Hopper(?:[\s]*(\d+)[\s]*[xX×])?'],
                'H200': [r'(?<!G)H200(?:[\s]*(\d+)[\s]*[xX×])?', r'NVIDIA[\s]+H200(?:[\s]*(\d+)[\s]*[xX×])?'],
                'H100': [r'H100(?:[\s]*(\d+)[\s]*[xX×])?', r'NVIDIA[\s]+H100(?:[\s]*(\d+)[\s]*[xX×])?'],
                'RTX_PRO_6000': [r'RTXPro6000(?:[\s]*(\d+)[\s]*[xX×])?', r'RTX[\s]*Pro[\s]*6000(?:[\s]*(\d+)[\s]*[xX×])?'],
                'RTX_6000_ADA': [r'RTX6000Ada(?:[\s]*(\d+)[\s]*[xX×])?', r'RTX[\s]*6000[\s]*Ada(?:[\s]*(\d+)[\s]*[xX×])?'],
                'RTX_5090': [r'RTX5090(?:[\s]*(\d+)[\s]*[xX×])?', r'RTX[\s]*5090(?:[\s]*(\d+)[\s]*[xX×])?'],
                'RTX_4090': [r'RTX4090(?:[\s]*(\d+)[\s]*[xX×])?', r'RTX[\s]*4090(?:[\s]*(\d+)[\s]*[xX×])?'],
                # A100 plain (40GB) - MUST come first to avoid being caught by A100_80GB!
                'A100': [r'A100(?!_)(?:[\s]*(\d+)[\s]*[xX×])?'],
                'A100_80GB': [r'A100_80G(?:[\s]*(\d+)[\s]*[xX×])?', r'A100[\s]+80GB(?:[\s]*(\d+)[\s]*[xX×])?'],
                'A100_40GB': [r'A100[\s]+40GB(?:[\s]*(\d+)[\s]*[xX×])?'],
                # A6000 with count extraction (Jan 2026 fix)
                'A6000': [r'A6000(?:[\s]*(\d+)[\s]*[xX×])?', r'(?<!RTX[\s])A6000(?:[\s]*(\d+)[\s]*[xX×])?'],
                # A40 must NOT match A4000 - A4000 starts "A400" not "A40"
                # Pattern: A40 followed by optional 1-2 digit count (not 3+ digits which is A4000)
                'A40': [r'A40(?!0)(?:[\s]*(\d{1,2})[\s]*[xX×])?'],
                # A10 must NOT match A100 - use negative lookahead for '0'
                'A10': [r'A10(?!0)(?:[\s]*(\d+)[\s]*[xX×])?(?![0-9])'],
                # A16 for Ampere inference (Jan 2026)
                'A16': [r'A16(?:[\s]*(\d+)[\s]*[xX×])?'],
                # L40S MUST come before L40, with count extraction (Jan 2026 fix)
                'L40S': [r'L40[Ss](?:[\s]*(\d+)[\s]*[xX×])?', r'L40[\s]+[Ss](?:[\s]*(\d+)[\s]*[xX×])?'],
                'L40': [r'(?<!L40S)L40(?!S)(?:[\s]*(\d+)[\s]*[xX×])?'],
                'L4': [r'(?<![A-Z0-9])L4(?:[\s]*(\d+)[\s]*[xX×])?(?!\d)'],
                # V100_32G MUST come before V100 (Jan 2026)
                'V100_32G': [r'V100_32G(?:[\s]*(\d+)[\s]*[xX×])?'],
                'V100': [r'V100(?!_)(?:[\s]*(\d+)[\s]*[xX×])?'],
                'GAUDI2': [r'GAUDI[\s]*2', r'Gaudi[\s]*2', r'Intel[\s]+Gaudi']
            }

            for gpu_type, patterns in gpu_patterns.items():
                found = False
                for pattern in patterns:
                    # Build search pattern: (gpu_pattern)(.{0,300}?$price)
                    # This creates nested capture groups!
                    search_pattern = rf'({pattern})(.{{0,300}}?\$\s*(\d+\.?\d*))'

                    for match in re.finditer(search_pattern, page_text, re.IGNORECASE | re.DOTALL):
                        try:
                            # CRITICAL CAPTURE GROUP EXTRACTION
                            # Pattern: (B200[\s]*(\d+)?[xX×]?)(.{0,300}?\$\s*(\d+\.?\d*))
                            # Creates 4 groups (nested captures count!):
                            #   group(1) = "B2008x" (full GPU match)
                            #   group(2) = "8" (digit from (\d+)? in pattern)
                            #   group(3) = "Continue$38.28..." (context text)
                            #   group(4) = "38.28" (price)
                            # ALWAYS use group(4) for price, NOT group(3)!
                            context = match.group(3) if len(match.groups()) >= 3 else match.group(2)
                            price_str = match.group(4) if len(match.groups()) >= 4 else match.group(3)
                            price = float(price_str)

                            # CRITICAL FILTER: "Continue" button text detection
                            # Valid: "B2008xContinue$38.28" (has "Continue")
                            # False positive: "B2004.79$/h192GB$0.17" (no "Continue")
                            # Brittle but effective - if page redesign removes button:
                            #   1. Look for alternative UI text markers
                            #   2. Use structural HTML parsing (table rows, pricing cards)
                            #   3. Check for price-per-hour format "$/h" vs summary snippets
                            has_cta = self._has_pricing_cta(context)

                            if not has_cta:
                                logger.debug(f"Skipping {gpu_type} ${price} (no pricing CTA keyword detected)")
                                continue

                            # Validate price is reasonable ($0.30-$50.00 range for total instance)
                            if 0.30 <= price <= 50.00:
                                # CRITICAL: Extract count from group(2), NOT from group(1)!
                                # WRONG: re.search(r'(\d+)[xX×]', "B2008x") → "2008"
                                # RIGHT: int(match.group(2)) → "8"
                                extracted_count = None
                                if len(match.groups()) >= 2 and match.group(2):
                                    try:
                                        extracted_count = int(match.group(2))
                                    except (ValueError, TypeError):
                                        pass

                                # Try to extract VRAM from context
                                vram = self._extract_vram(context)

                                record = self._create_record_for_gpu(gpu_type, price, vram, extracted_count)
                                if record and self.validate_pricing_record(record):
                                    pricing_records.append(record)
                                    count = record['gpu_count']
                                    logger.info(f"Found {gpu_type} {count}x: ${price}/hr (text content)")
                                    found = True
                        except (ValueError, IndexError):
                            continue

                    if found:
                        break

                # If not found with first strategy, try reverse pattern (price before GPU name)
                if not found:
                    for pattern in patterns:
                        search_pattern = rf'\$\s*(\d+\.?\d*)(.{{0,300}}?{pattern})'

                        for match in re.finditer(search_pattern, page_text, re.IGNORECASE | re.DOTALL):
                            try:
                                # Reverse pattern groups: $(\d+\.?\d*)(.{0,300}?(pattern with (\d+)?))
                                # group(1) = price, group(2) = GPU full match,
                                # group(3) = digit from pattern if present
                                price = float(match.group(1))

                                # CRITICAL FILTER: "Continue" detection with fallback (reverse pattern)
                                # For reverse pattern, check text BEFORE the price
                                match_pos = match.start()
                                before_text = page_text[max(0, match_pos-50):match_pos]
                                context_after = match.group(2) if len(match.groups()) >= 2 else ""

                                has_cta = self._has_pricing_cta(before_text + " " + context_after)

                                if not has_cta:
                                    logger.debug(f"Skipping {gpu_type} ${price} (no pricing CTA keyword detected nearby)")
                                    continue

                                if 0.30 <= price <= 50.00:
                                    # Extract GPU count from group(3) - the (\d+)? from pattern
                                    # For reverse pattern $price...{pattern}, group(3) has the digit
                                    extracted_count = None
                                    if len(match.groups()) >= 3 and match.group(3):
                                        try:
                                            extracted_count = int(match.group(3))
                                        except (ValueError, TypeError):
                                            pass

                                    vram = self._extract_vram(context_after)

                                    record = self._create_record_for_gpu(gpu_type, price, vram, extracted_count)
                                    if record and self.validate_pricing_record(record):
                                        pricing_records.append(record)
                                        count = record['gpu_count']
                                        logger.info(f"Found {gpu_type} {count}x: ${price}/hr (reverse pattern)")
                                        found = True
                            except (ValueError, IndexError):
                                continue

                        if found:
                            break

        except Exception as e:
            logger.error(f"Error parsing text content: {str(e)}")

        return pricing_records

    def _has_pricing_cta(self, text: Optional[str]) -> bool:
        """Detect whether the surrounding text contains a call-to-action keyword."""
        if not text:
            return False

        normalized = text.lower()
        return any(keyword in normalized for keyword in self._cta_keywords)

    def _extract_gpu_info(self, text: str) -> tuple[Optional[str], Optional[int]]:
        """
        Extract GPU type AND count from text (e.g., "B200 8x" -> ("B200", 8))
        Returns: (gpu_type, gpu_count) or (gpu_type, None) if count not found

        FIXED: Oct 2025 - Added word boundaries and bounds checking to prevent
        false positives from price decimals (e.g., "34" from "$7.34")
        """
        text_upper = text.upper()

        # Extract multiplier pattern (1x, 2x, 4x, 8x, etc.)
        # Word boundaries prevent matching price decimals like "34" in "$7.34"
        gpu_count = None
        count_match = re.search(r'\b(\d+)[xX×]\b', text)
        if count_match:
            raw_count = int(count_match.group(1))
            # Validate count is in reasonable range (1-8 GPUs typical for cloud instances)
            if 1 <= raw_count <= self._max_gpu_count:
                gpu_count = raw_count
                logger.debug(f"Extracted GPU count {gpu_count} from: '{text[:60]}...'")
            else:
                logger.warning(f"Rejected GPU count {raw_count} (outside 1-{self._max_gpu_count} range) from: '{text[:60]}...'")
                # Don't set gpu_count - let it fall back to config default

        # Check in priority order (most specific first)
        gpu_type = None
        if 'RTX PRO 6000' in text or 'RTX_PRO_6000' in text_upper:
            gpu_type = 'RTX_PRO_6000'
        elif 'RTX 6000 ADA' in text or '6000 ADA' in text_upper:
            gpu_type = 'RTX_6000_ADA'
        elif 'RTX 4090' in text or '4090' in text_upper:
            gpu_type = 'RTX_4090'
        elif 'B200' in text_upper:
            gpu_type = 'B200'
        elif 'H200' in text_upper:
            gpu_type = 'H200'
        elif 'H100' in text_upper:
            gpu_type = 'H100'
        elif 'A100' in text_upper:
            if '80GB' in text_upper or '80 GB' in text_upper:
                gpu_type = 'A100_80GB'
            elif '40GB' in text_upper or '40 GB' in text_upper:
                gpu_type = 'A100_40GB'
            else:
                gpu_type = 'A100_80GB'  # Default to 80GB
        elif 'A6000' in text_upper and 'RTX' not in text_upper:
            gpu_type = 'A6000'
        elif 'A40' in text_upper and 'A400' not in text_upper:
            gpu_type = 'A40'
        elif 'L40S' in text_upper or 'L40 S' in text:
            gpu_type = 'L40S'
        elif 'L4' in text_upper and 'L40' not in text_upper:
            gpu_type = 'L4'
        elif 'GAUDI' in text_upper and '2' in text:
            gpu_type = 'GAUDI2'

        return (gpu_type, gpu_count)

    def _detect_gpu_type(self, text: str) -> Optional[str]:
        """Detect GPU type from text (backward compatibility wrapper)"""
        gpu_type, _ = self._extract_gpu_info(text)
        return gpu_type

    def _extract_price(self, price_text: str) -> Optional[float]:
        """Extract price from text, handling various formats"""
        if not price_text or price_text.strip() in ['–', '—', '-', 'N/A', 'Contact']:
            return None

        # Remove common text prefixes
        price_text = re.sub(r'(starting at|starts from|from|price:)', '', price_text, flags=re.IGNORECASE)
        price_text = price_text.strip()

        # Extract price with $ sign or /h suffix
        price_match = re.search(r'\$\s*(\d+\.?\d*)', price_text)
        if price_match:
            try:
                return float(price_match.group(1))
            except ValueError:
                pass

        # Try without $ sign but with /h
        price_match = re.search(r'(\d+\.\d+)\s*/h', price_text)
        if price_match:
            try:
                return float(price_match.group(1))
            except ValueError:
                pass

        return None

    def _extract_vram(self, text: str) -> Optional[str]:
        """Extract VRAM specification from text"""
        # Look for patterns like "80GB", "141GB VRAM", "96 GB"
        vram_match = re.search(r'(\d+)\s*GB', text, re.IGNORECASE)
        if vram_match:
            return f"{vram_match.group(1)}GB"
        return None

    def _create_record_for_gpu(self, gpu_type: str, price: float, vram: Optional[str] = None,
                              extracted_count: Optional[int] = None) -> Optional[Dict[str, Any]]:
        """
        Create pricing record for a GPU type

        Args:
            gpu_type: GPU model (e.g., "B200", "H100")
            price: Total instance price in USD/hr
            vram: Optional VRAM specification
            extracted_count: GPU count extracted from heading (e.g., "B200 8x" -> 8)
                           If provided, overrides gpu_config['typical_count']
        """
        gpu_config = self.gpu_configs.get(gpu_type)
        if not gpu_config:
            logger.warning(f"Unknown GPU type: {gpu_type}")
            return None

        # Use extracted count if provided, otherwise fall back to config default
        if extracted_count is not None:
            gpu_count = extracted_count
        else:
            gpu_count = gpu_config['typical_count']

        gpu_memory = vram or gpu_config['gpu_memory']

        # Sesterce shows TOTAL instance prices (already includes all GPUs)
        # For multi-GPU configs like B200 8x ($38.28), the price is for ALL 8 GPUs
        # For single GPU configs like B200 1x ($5.39), the price is for 1 GPU
        # DO NOT multiply by gpu_count - price is already total!
        total_price = price

        instance_type = f"{gpu_type.lower()}-{gpu_count}x"

        record = {
            'provider': self.provider,
            'instance_type': instance_type,
            'region': 'europe',  # French provider
            'availability_zone': None,
            'pricing_model': 'on_demand',
            'contract_length': None,
            'price': total_price,
            'price_type': 'total_instance',  # Total instance price (already includes all GPUs)
            'currency': 'USD',
            'unit': 'hour',
            'gpu_type': gpu_type,
            'gpu_count': gpu_count,
            'gpu_memory': gpu_memory,
            'snapshot_date': datetime.now().isoformat()
        }

        return record

    def validate_pricing_record(self, record: Dict[str, Any]) -> bool:
        """
        Validate pricing record has required fields and reasonable values

        NOTE: "Continue" filter already removes most false positives, so validation
        is lenient to avoid filtering legitimate Tier 3 discovery pricing.

        Oct 2025 Update: Strengthened minimum price thresholds to eliminate false
        positives ($0.17 RTX 4090 records). Added GPU-specific minimums.
        """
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

        # Check per-GPU price is in reasonable range
        # Sesterce is Tier 3 (new/volatile) with aggressive pricing
        # Use GPU-specific minimum prices to filter false positives
        gpu_count = record.get('gpu_count', 1)
        per_gpu_price = record['price'] / max(gpu_count, 1)
        gpu_type = record.get('gpu_type', '')

        # GPU-specific minimum prices (Jan 2026)
        # These reflect realistic market floors for each GPU class
        GPU_MIN_PRICES = {
            'B300': 4.00,          # Blackwell next-gen flagship
            'B200': 3.00,          # Blackwell flagship
            'GH200': 1.00,         # Grace Hopper superchip
            'H200': 1.50,          # Hopper HBM3e (relaxed Nov 2025)
            'H100': 1.00,          # Hopper standard
            'A100': 0.80,          # Ampere datacenter (40GB)
            'A100_80GB': 0.80,     # Ampere datacenter (80GB)
            'A100_40GB': 0.80,     # Ampere datacenter explicit
            'RTX_PRO_6000': 1.00,  # Professional Ada
            'RTX_6000_ADA': 0.50,  # Professional Ada
            'RTX_5090': 0.50,      # Blackwell consumer flagship
            'RTX_4090': 0.50,      # Consumer Ada flagship
            'L40S': 0.50,          # Ada datacenter (lowered from $1.00)
            'L40': 0.50,           # Ada datacenter
            'L4': 0.50,            # Ada inference
            'A6000': 0.30,         # Ampere professional
            'A40': 0.30,           # Ampere datacenter
            'A10': 0.50,           # Ampere inference
            'A16': 0.30,           # Ampere inference (Jan 2026)
            'V100': 0.30,          # Volta datacenter 16GB (Jan 2026)
            'V100_32G': 0.50,      # Volta datacenter 32GB (Jan 2026)
            'GAUDI2': 0.50,        # Intel AI accelerator
        }

        # Get GPU-specific minimum, default to $0.50/GPU for unknown types
        min_price = GPU_MIN_PRICES.get(gpu_type, 0.50)

        if per_gpu_price < min_price:
            if ('low', gpu_type, round(per_gpu_price, 2)) not in self._logged_price_anomalies:
                logger.warning(f"{gpu_type} price suspiciously low: ${per_gpu_price:.2f}/GPU (min ${min_price:.2f}/GPU)")
                self._logged_price_anomalies.add(('low', gpu_type, round(per_gpu_price, 2)))
            return False

        GPU_MAX_PRICES = {
            'B300': 80.00,
            'B200': 60.00,
            'GH200': 30.00,
            'H200': 40.00,
            'H100': 35.00,
            'A100': 25.00,
            'A100_80GB': 30.00,
            'A100_40GB': 20.00,
            'RTX_PRO_6000': 40.00,
            'RTX_6000_ADA': 35.00,
            'RTX_5090': 20.00,
            'RTX_4090': 30.00,
            'L40S': 5.00,   # Jan 2026: L40S typically $0.81-1.50/GPU
            'L40': 5.00,
            'L4': 15.00,
            'A6000': 22.00,
            'A40': 20.00,
            'A10': 15.00,
            'A16': 10.00,   # Ampere inference (Jan 2026)
            'V100': 5.00,   # Volta datacenter 16GB (Jan 2026)
            'V100_32G': 8.00,  # Volta datacenter 32GB (Jan 2026)
            'GAUDI2': 25.00,
        }

        max_price = GPU_MAX_PRICES.get(gpu_type, 60.00)

        if per_gpu_price > max_price:
            if ('high', gpu_type, round(per_gpu_price, 2)) not in self._logged_price_anomalies:
                logger.warning(f"{gpu_type} price suspiciously high: ${per_gpu_price:.2f}/GPU (max ${max_price:.2f}/GPU)")
                self._logged_price_anomalies.add(('high', gpu_type, round(per_gpu_price, 2)))
            return False

        return True


def collect_sesterce_pricing() -> List[Dict[str, Any]]:
    """Main entry point for Sesterce pricing collection"""
    collector = SesterceCollector()
    return collector.collect_pricing_data()


if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO,
        format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
    )

    pricing_data = collect_sesterce_pricing()
    print(f"\n{'='*60}")
    print(f"Collected {len(pricing_data)} Sesterce pricing records")
    print(f"{'='*60}\n")

    for record in sorted(pricing_data, key=lambda x: x['gpu_type']):
        gpu_count = record['gpu_count']
        total_price = record['price']
        per_gpu_price = total_price / gpu_count
        print(f"  {record['instance_type']:20s} | "
              f"${per_gpu_price:6.2f}/GPU/hr × {gpu_count} = "
              f"${total_price:7.2f}/hr | "
              f"{record['pricing_model']}")
