#!/usr/bin/env python3
"""
Enhanced Web Scraper with Fixed Crawl4AI Integration
Resolves ForwardRef issues and implements robust new instance detection
"""

import asyncio
import os
import sys
import logging
import time
import json
from datetime import datetime
from typing import Dict, List, Any, Optional
from dataclasses import dataclass
import re

# Add paths for local imports
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
# (removed: parent repo path no longer needed)

try:
    from crawl4ai import AsyncWebCrawler
    from crawl4ai.extraction_strategy import LLMExtractionStrategy, JsonCssExtractionStrategy
    from crawl4ai.chunking_strategy import RegexChunking
    
    # Try to import LLMConfig from the correct location (Crawl4AI 0.6.3+)
    try:
        from crawl4ai.async_configs import LLMConfig
        CRAWL4AI_NEW_API = True
    except ImportError:
        # Fallback for older versions
        CRAWL4AI_NEW_API = False
    
    CRAWL4AI_AVAILABLE = True
except ImportError as e:
    CRAWL4AI_AVAILABLE = False
    CRAWL4AI_NEW_API = False
    print(f"Warning: Crawl4AI not available: {e}")

try:
    import requests
    from bs4 import BeautifulSoup
    FALLBACK_AVAILABLE = True
except ImportError:
    FALLBACK_AVAILABLE = False

from .web_scraper_base import PricingRecord, ScrapingConfig, pricing_record_to_dict

class FixedWebScraper:
    """Enhanced web scraper with fixed Crawl4AI integration and new instance detection"""
    
    def __init__(self):
        self.logger = logging.getLogger(__name__)
        self.anthropic_api_key = self._get_anthropic_key()
        
        # Enhanced GPU type detection patterns
        self.gpu_patterns = {
            'nvidia_h_series': r'(H100|H200|GH200)',
            'nvidia_a_series': r'(A100|A10|A40|A6000|A5000|A4000)', 
            'nvidia_v_series': r'(V100)',
            'nvidia_t_series': r'(T4)',
            'nvidia_rtx_current': r'(RTX\s*(?:409[0-9]|40[8-9][0-9]|41[0-9][0-9]|50[0-9][0-9]|60[0-9][0-9]))',  # RTX 4080+ and 5000/6000 series
            'nvidia_rtx_legacy': r'(RTX\s*(?:20[0-9][0-9]|30[0-9][0-9]|[2-3][0-9][0-9][0-9]))',  # RTX 2000/3000 series
            'amd_mi_series': r'(MI300X|MI250X|MI210|MI100)',
            'intel_gpu': r'(Xe|Arc\s*A[0-9]+)',
            'new_unknown': r'([A-Z]+[0-9]+[A-Z]*)'  # Catch potential new GPU types
        }
        
        # Instance type patterns for different providers
        self.instance_patterns = {
            'aws': r'[a-z][0-9]*\.[0-9]*x?[a-z]+',
            'azure': r'Standard_N[A-Z]*[0-9]+',
            'gcp': r'[a-z]+-[a-z]+-[0-9]+',
            'lambda_labs': r'[0-9]+x[_-][a-z0-9]+',
            'runpod': r'[A-Z0-9]+-[0-9]+GB',
            'vast': r'[0-9]+x[A-Z0-9]+',
            'generic': r'[a-zA-Z0-9\-_\.]+\.(small|medium|large|xlarge|[0-9]+xlarge)'
        }
        
        # Price extraction patterns
        self.price_patterns = {
            'dollar_per_hour': r'\$([0-9]+\.?[0-9]*)\s*(?:/hr|/hour|per hour)',
            'dollar_gpu_hour': r'\$([0-9]+\.?[0-9]*)\s*/\s*GPU\s*/\s*hr',
            'gpu_price_direct': r'(H100|H200|A100|V100|T4|A40|A10|A6000|RTX\s*\d+)[\s:$]*\$?([0-9]+\.?[0-9]*)',
            'price_table': r'([0-9]+\.?[0-9]*)\s*\$?\s*(?:/hr|/hour)',
            'credits_hour': r'([0-9]+\.?[0-9]*)\s*credits?\s*/\s*hour'
        }
    
    def _get_anthropic_key(self) -> Optional[str]:
        """Get Anthropic API key from environment or auth.md"""
        key = os.environ.get("ANTHROPIC_API_KEY", "")
        if key:
            return key
        auth_file = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "auth.md")
        if os.path.exists(auth_file):
            with open(auth_file, 'r') as f:
                content = f.read()
                for line in content.split('\n'):
                    if 'ANTHROPIC_API_KEY' in line and '=' in line:
                        key = line.split('=')[1].strip().strip('"')
                        if key and len(key) > 10:
                            return key
        return None
    
    async def scrape_provider_with_detection(self, config: ScrapingConfig) -> List[Dict[str, Any]]:
        """Scrape provider with enhanced new instance detection"""
        
        if not CRAWL4AI_AVAILABLE:
            self.logger.warning("Crawl4AI not available, using fallback")
            return await self._fallback_scrape_with_detection(config)
        
        try:
            # Use a simpler, working approach without LLMConfig
            async with AsyncWebCrawler(
                headless=True,
                browser_type="chromium",
                viewport_size={"width": 1280, "height": 720}
            ) as crawler:
                
                # First try LLM extraction if API key available
                if self.anthropic_api_key and config.extraction_strategy == "llm":
                    try:
                        # Use correct Crawl4AI 0.6.3+ API to avoid ForwardRef errors
                        if CRAWL4AI_NEW_API:
                            # New API with proper LLMConfig import
                            llm_config = LLMConfig(
                                provider="anthropic",
                                api_token=self.anthropic_api_key
                            )
                            
                            extraction_strategy = LLMExtractionStrategy(
                                llm_config=llm_config,
                                schema=config.llm_schema or self._get_enhanced_detection_schema(),
                                extraction_type="schema",
                                instruction="Extract ALL GPU instances and pricing information from this page, including any new or unknown GPU types"
                            )
                        else:
                            # Fallback for older versions
                            extraction_strategy = LLMExtractionStrategy(
                                provider="anthropic",
                                api_token=self.anthropic_api_key,
                                schema=config.llm_schema or self._get_enhanced_detection_schema(),
                                extraction_type="schema",
                                instruction="Extract ALL GPU instances and pricing information from this page, including any new or unknown GPU types"
                            )
                        
                        result = await crawler.arun(
                            url=config.pricing_url,
                            extraction_strategy=extraction_strategy,
                            bypass_cache=True,
                            timeout=config.timeout * 1000,
                            wait_for=config.wait_for_selector,
                            scroll_behavior=config.scroll_behavior
                        )
                        
                        if result.success and result.extracted_content:
                            records = await self._process_llm_result(result, config)
                            if records:
                                self.logger.info(f"LLM extraction successful for {config.provider_name}: {len(records)} records")
                                return records
                        
                    except Exception as e:
                        self.logger.warning(f"LLM extraction failed for {config.provider_name}: {e}")
                        # Fall through to enhanced scraping
                
                # Enhanced content scraping with new instance detection
                result = await crawler.arun(
                    url=config.pricing_url,
                    bypass_cache=True,
                    timeout=config.timeout * 1000,
                    wait_for=config.wait_for_selector,
                    scroll_behavior=config.scroll_behavior
                )
                
                if result.success:
                    return await self._enhanced_content_analysis(result.cleaned_html, config)
                else:
                    self.logger.error(f"Crawl failed for {config.provider_name}: {result.error_message}")
                    return await self._fallback_scrape_with_detection(config)
                    
        except Exception as e:
            self.logger.error(f"Enhanced scraping error for {config.provider_name}: {e}")
            return await self._fallback_scrape_with_detection(config)
    
    async def _process_llm_result(self, result, config: ScrapingConfig) -> List[Dict[str, Any]]:
        """Process LLM extraction result"""
        records = []
        
        try:
            if isinstance(result.extracted_content, str):
                try:
                    extracted_data = json.loads(result.extracted_content)
                except json.JSONDecodeError:
                    # Try to parse as text
                    extracted_data = await self._enhanced_content_analysis(result.extracted_content, config)
                    return extracted_data
            else:
                extracted_data = result.extracted_content
            
            if isinstance(extracted_data, dict) and "instances" in extracted_data:
                for instance_data in extracted_data["instances"]:
                    record_dict = self._create_enhanced_record(instance_data, config)
                    if record_dict:
                        records.append(record_dict)
            
            return records
            
        except Exception as e:
            self.logger.error(f"Error processing LLM result: {e}")
            return []
    
    async def _enhanced_content_analysis(self, content: str, config: ScrapingConfig) -> List[Dict[str, Any]]:
        """Enhanced content analysis with new instance detection"""
        records = []
        
        # Detect all GPU types in content
        detected_gpus = self._detect_all_gpu_types(content)
        detected_instances = self._detect_instance_types(content, config.provider_name)
        detected_prices = self._detect_all_prices(content)
        
        self.logger.info(f"Detection results for {config.provider_name}:")
        self.logger.info(f"  GPUs found: {len(detected_gpus)} - {list(detected_gpus.keys())}")
        self.logger.info(f"  Instances found: {len(detected_instances)}")
        self.logger.info(f"  Prices found: {len(detected_prices)}")
        
        # Enhanced matching algorithm
        records.extend(self._smart_price_matching(detected_gpus, detected_instances, detected_prices, config))
        
        # Table-based extraction
        records.extend(self._extract_from_tables(content, config))
        
        # Line-by-line context analysis
        records.extend(self._extract_from_context(content, config))
        
        # Remove duplicates
        unique_records = self._deduplicate_records(records)
        
        self.logger.info(f"Enhanced analysis complete for {config.provider_name}: {len(unique_records)} unique records")
        return unique_records
    
    def _detect_all_gpu_types(self, content: str) -> Dict[str, List[Dict]]:
        """Detect all GPU types including new/unknown ones"""
        detected = {}
        
        for gpu_category, pattern in self.gpu_patterns.items():
            matches = re.finditer(pattern, content, re.IGNORECASE)
            for match in matches:
                gpu_type = match.group(1).strip().upper()
                if gpu_type not in detected:
                    detected[gpu_type] = []
                
                # Get surrounding context
                start = max(0, match.start() - 100)
                end = min(len(content), match.end() + 100)
                context = content[start:end]
                
                detected[gpu_type].append({
                    'category': gpu_category,
                    'position': match.start(),
                    'context': context,
                    'confidence': self._calculate_gpu_confidence(gpu_type, context)
                })
        
        return detected
    
    def _detect_instance_types(self, content: str, provider: str) -> List[Dict]:
        """Detect instance types based on provider patterns"""
        instances = []
        
        # Try provider-specific pattern first
        pattern = self.instance_patterns.get(provider, self.instance_patterns['generic'])
        
        matches = re.finditer(pattern, content, re.IGNORECASE)
        for match in matches:
            instance_type = match.group(0).strip()
            
            # Get surrounding context
            start = max(0, match.start() - 50)
            end = min(len(content), match.end() + 50)
            context = content[start:end]
            
            instances.append({
                'instance_type': instance_type,
                'position': match.start(),
                'context': context,
                'confidence': self._calculate_instance_confidence(instance_type, provider)
            })
        
        return instances
    
    def _detect_all_prices(self, content: str) -> List[Dict]:
        """Detect all price mentions"""
        prices = []
        
        for price_type, pattern in self.price_patterns.items():
            matches = re.finditer(pattern, content, re.IGNORECASE)
            for match in matches:
                try:
                    price_value = float(match.group(1))
                    
                    # Get surrounding context
                    start = max(0, match.start() - 50)
                    end = min(len(content), match.end() + 50)
                    context = content[start:end]
                    
                    prices.append({
                        'price': price_value,
                        'type': price_type,
                        'position': match.start(),
                        'context': context,
                        'confidence': self._calculate_price_confidence(price_value, price_type, context)
                    })
                except ValueError:
                    continue
        
        return prices
    
    def _smart_price_matching(self, gpus: Dict, instances: List, prices: List, config: ScrapingConfig) -> List[Dict]:
        """Smart algorithm to match GPUs, instances, and prices"""
        records = []
        
        for gpu_type, gpu_matches in gpus.items():
            for gpu_match in gpu_matches:
                # Find closest price (within 200 characters)
                closest_price = None
                min_distance = float('inf')
                
                for price in prices:
                    distance = abs(gpu_match['position'] - price['position'])
                    if distance < 200 and distance < min_distance:
                        min_distance = distance
                        closest_price = price
                
                if closest_price and closest_price['price'] > 0.01:  # Reasonable price threshold
                    # Try to find matching instance type
                    closest_instance = None
                    min_inst_distance = float('inf')
                    
                    for instance in instances:
                        distance = abs(gpu_match['position'] - instance['position'])
                        if distance < 100 and distance < min_inst_distance:
                            min_inst_distance = distance
                            closest_instance = instance
                    
                    record = {
                        'provider': config.provider_name,
                        'instance_type': closest_instance['instance_type'] if closest_instance else f"{gpu_type}-unknown",
                        'gpu_type': gpu_type,
                        'price': closest_price['price'],
                        'pricing_model': 'on_demand',
                        'region': 'global',
                        'unit': '1 Hour',
                        'snapshot_date': datetime.now().strftime('%Y-%m-%d'),
                        'confidence_score': min(gpu_match['confidence'], closest_price['confidence']),
                        'detection_method': 'smart_matching'
                    }
                    
                    records.append(record)
        
        return records
    
    def _extract_from_tables(self, content: str, config: ScrapingConfig) -> List[Dict]:
        """Extract from HTML tables"""
        records = []
        
        try:
            soup = BeautifulSoup(content, 'html.parser')
            tables = soup.find_all('table')
            
            for table in tables:
                rows = table.find_all('tr')
                headers = []
                
                # Get headers
                if rows:
                    header_row = rows[0]
                    headers = [th.get_text().strip().lower() for th in header_row.find_all(['th', 'td'])]
                
                # Process data rows
                for row in rows[1:]:
                    cells = [td.get_text().strip() for td in row.find_all(['td', 'th'])]
                    if len(cells) >= 2:
                        record = self._extract_record_from_row(cells, headers, config)
                        if record:
                            records.append(record)
        
        except Exception as e:
            self.logger.debug(f"Table extraction error: {e}")
        
        return records
    
    def _extract_from_context(self, content: str, config: ScrapingConfig) -> List[Dict]:
        """Extract from line-by-line context analysis"""
        records = []
        lines = content.split('\n')
        
        for i, line in enumerate(lines):
            line = line.strip()
            if not line or len(line) < 10:
                continue
            
            # Look for lines with both GPU and price information
            gpu_match = None
            price_match = None
            
            for gpu_pattern in self.gpu_patterns.values():
                match = re.search(gpu_pattern, line, re.IGNORECASE)
                if match:
                    gpu_match = match.group(1).upper()
                    break
            
            for price_pattern in self.price_patterns.values():
                match = re.search(price_pattern, line, re.IGNORECASE)
                if match:
                    try:
                        price_match = float(match.group(1))
                        break
                    except ValueError:
                        continue
            
            if gpu_match and price_match and price_match > 0.01:
                record = {
                    'provider': config.provider_name,
                    'instance_type': f"{gpu_match.lower()}-{i}",
                    'gpu_type': gpu_match,
                    'price': price_match,
                    'pricing_model': 'on_demand',
                    'region': 'global',
                    'unit': '1 Hour',
                    'snapshot_date': datetime.now().strftime('%Y-%m-%d'),
                    'confidence_score': 0.8,
                    'detection_method': 'context_analysis'
                }
                records.append(record)
        
        return records
    
    def _calculate_gpu_confidence(self, gpu_type: str, context: str) -> float:
        """Calculate confidence score for GPU detection"""
        confidence = 0.7  # Base confidence
        
        # Higher confidence for known GPU types
        if gpu_type in ['H100', 'H200', 'A100', 'V100']:
            confidence += 0.2
        
        # Context clues
        if any(word in context.lower() for word in ['nvidia', 'gpu', 'accelerator', 'compute']):
            confidence += 0.1
        
        return min(confidence, 1.0)
    
    def _calculate_instance_confidence(self, instance_type: str, provider: str) -> float:
        """Calculate confidence score for instance type detection"""
        confidence = 0.6  # Base confidence
        
        # Provider-specific validation
        if provider == 'aws' and re.match(r'[a-z][0-9]*\.[0-9]*x?[a-z]+', instance_type):
            confidence += 0.3
        elif provider == 'azure' and 'Standard_' in instance_type:
            confidence += 0.3
        elif provider == 'lambda_labs' and re.match(r'[0-9]+x[_-][a-z0-9]+', instance_type):
            confidence += 0.3
        
        return min(confidence, 1.0)
    
    def _calculate_price_confidence(self, price: float, price_type: str, context: str) -> float:
        """Calculate confidence score for price detection"""
        confidence = 0.6  # Base confidence
        
        # Reasonable price ranges
        if 0.1 <= price <= 100:
            confidence += 0.2
        elif price > 100:
            confidence -= 0.1
        
        # Price type bonus
        if price_type in ['dollar_per_hour', 'dollar_gpu_hour']:
            confidence += 0.2
        
        return min(confidence, 1.0)
    
    def _deduplicate_records(self, records: List[Dict]) -> List[Dict]:
        """Remove duplicate records"""
        seen = set()
        unique = []
        
        for record in records:
            key = (record['provider'], record['instance_type'], record['gpu_type'], record['price'])
            if key not in seen:
                seen.add(key)
                unique.append(record)
        
        return unique
    
    def _extract_record_from_row(self, cells: List[str], headers: List[str], config: ScrapingConfig) -> Optional[Dict]:
        """Extract record from table row"""
        if len(cells) < 2:
            return None
        
        # Try to find GPU type and price in cells
        gpu_type = None
        price = None
        instance_type = None
        
        for cell in cells:
            # Check for GPU type
            for pattern in self.gpu_patterns.values():
                match = re.search(pattern, cell, re.IGNORECASE)
                if match:
                    gpu_type = match.group(1).upper()
                    break
            
            # Check for price
            for pattern in self.price_patterns.values():
                match = re.search(pattern, cell, re.IGNORECASE)
                if match:
                    try:
                        price = float(match.group(1))
                        break
                    except ValueError:
                        continue
            
            # Check for instance type
            instance_pattern = self.instance_patterns.get(config.provider_name, self.instance_patterns['generic'])
            match = re.search(instance_pattern, cell, re.IGNORECASE)
            if match:
                instance_type = match.group(0)
        
        if gpu_type and price and price > 0.01:
            return {
                'provider': config.provider_name,
                'instance_type': instance_type or f"{gpu_type.lower()}-table",
                'gpu_type': gpu_type,
                'price': price,
                'pricing_model': 'on_demand',
                'region': 'global',
                'unit': '1 Hour',
                'snapshot_date': datetime.now().strftime('%Y-%m-%d'),
                'confidence_score': 0.7,
                'detection_method': 'table_extraction'
            }
        
        return None
    
    async def _fallback_scrape_with_detection(self, config: ScrapingConfig) -> List[Dict]:
        """Fallback scraping with enhanced detection"""
        if not FALLBACK_AVAILABLE:
            return []
        
        try:
            response = requests.get(config.pricing_url, timeout=config.timeout)
            response.raise_for_status()
            
            return await self._enhanced_content_analysis(response.text, config)
            
        except Exception as e:
            self.logger.error(f"Fallback scraping failed for {config.provider_name}: {e}")
            return []
    
    def _create_enhanced_record(self, data: Dict, config: ScrapingConfig) -> Optional[Dict]:
        """Create enhanced pricing record"""
        try:
            return {
                'provider': config.provider_name,
                'instance_type': data.get('instance_type', '').strip(),
                'alias': data.get('instance_type', '').strip(),
                'region': data.get('region', 'global'),
                'availability_zone': data.get('availability_zone'),
                'pricing_model': data.get('pricing_model', 'on_demand'),
                'price': float(data.get('hourly_price', 0)),
                'unit': '1 Hour',
                'gpu_type': data.get('gpu_type'),
                'gpu_count': data.get('gpu_count'),
                'gpu_memory': data.get('gpu_memory'),
                'vcpu_count': data.get('vcpu_count'),
                'ram_gb': data.get('ram_gb'),
                'storage_gb': data.get('storage_gb'),
                'network_performance': data.get('network_performance'),
                'effective_date': data.get('effective_date'),
                'snapshot_date': datetime.now().strftime('%Y-%m-%d'),
                'confidence_score': data.get('confidence_score', 0.8)
            }
        except Exception as e:
            self.logger.error(f"Error creating enhanced record: {e}")
            return None
    
    def _get_enhanced_detection_schema(self) -> Dict:
        """Enhanced schema for new instance detection"""
        return {
            "type": "object",
            "properties": {
                "instances": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "instance_type": {
                                "type": "string",
                                "description": "Instance name or identifier (e.g., p5.48xlarge, 8xH100, A100-80GB)"
                            },
                            "gpu_type": {
                                "type": "string",
                                "description": "GPU model including new/unknown types (H100, H200, A100, RTX5090, etc.)"
                            },
                            "gpu_count": {
                                "type": "integer",
                                "description": "Number of GPUs"
                            },
                            "gpu_memory": {
                                "type": "string",
                                "description": "GPU memory per card (80GB, 141GB, etc.)"
                            },
                            "hourly_price": {
                                "type": "number",
                                "description": "Price per hour in USD"
                            },
                            "pricing_model": {
                                "type": "string",
                                "description": "on_demand, spot, reserved, etc."
                            },
                            "region": {
                                "type": "string",
                                "description": "Geographic region or availability zone"
                            },
                            "availability": {
                                "type": "string",
                                "description": "Available, Unavailable, Limited, Coming Soon, etc."
                            },
                            "vcpu_count": {
                                "type": "integer",
                                "description": "Number of vCPUs"
                            },
                            "ram_gb": {
                                "type": "integer",
                                "description": "System RAM in GB"
                            },
                            "is_new_instance": {
                                "type": "boolean",
                                "description": "True if this appears to be a new or recently announced instance type"
                            },
                            "special_features": {
                                "type": "string",
                                "description": "Any special features mentioned (NVLink, InfiniBand, etc.)"
                            }
                        },
                        "required": ["instance_type", "hourly_price"]
                    }
                },
                "metadata": {
                    "type": "object",
                    "properties": {
                        "total_instances_found": {
                            "type": "integer",
                            "description": "Total number of instances detected"
                        },
                        "new_instances_detected": {
                            "type": "integer",
                            "description": "Number of instances that appear to be new"
                        },
                        "gpu_types_found": {
                            "type": "array",
                            "items": {"type": "string"},
                            "description": "List of all GPU types found on the page"
                        }
                    }
                }
            },
            "required": ["instances"]
        }