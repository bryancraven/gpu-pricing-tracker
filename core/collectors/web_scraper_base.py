#!/usr/bin/env python3
"""
Advanced web scraping framework using Crawl4AI for GPU pricing data collection
Optimized for Raspberry Pi with intelligent resource management and validation
"""

import asyncio
import os
import sys
import logging
import time
import json
from datetime import datetime, timedelta
from typing import Dict, List, Any, Optional, Union
from dataclasses import dataclass
import re

# Add paths for local imports
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
# (removed: parent repo path no longer needed)

try:
    from crawl4ai import AsyncWebCrawler, LLMConfig
    from crawl4ai.extraction_strategy import LLMExtractionStrategy, JsonCssExtractionStrategy
    from crawl4ai.chunking_strategy import RegexChunking
    CRAWL4AI_AVAILABLE = True
except ImportError as e:
    CRAWL4AI_AVAILABLE = False
    print(f"Warning: Crawl4AI not available: {e}")

try:
    import requests
    from bs4 import BeautifulSoup
    FALLBACK_AVAILABLE = True
except ImportError:
    FALLBACK_AVAILABLE = False

@dataclass
class ScrapingConfig:
    """Configuration for provider-specific scraping"""
    provider_name: str
    base_url: str
    pricing_url: str
    extraction_strategy: str  # 'llm', 'css', 'hybrid'
    css_selectors: Dict[str, str] = None
    llm_schema: Dict[str, str] = None
    rate_limit_delay: int = 5  # seconds between requests
    timeout: int = 30
    retry_attempts: int = 3
    javascript_required: bool = True
    wait_for_selector: str = None
    scroll_behavior: str = "auto"  # auto, manual, none

@dataclass 
class PricingRecord:
    """Standardized pricing record structure"""
    provider: str
    instance_type: str
    alias: str
    region: str
    availability_zone: Optional[str]
    pricing_model: str
    price: float
    unit: str
    gpu_type: Optional[str]
    gpu_count: Optional[int]
    gpu_memory: Optional[str]
    vcpu_count: Optional[int]
    ram_gb: Optional[int]
    storage_gb: Optional[int]
    network_performance: Optional[str]
    effective_date: Optional[str]
    snapshot_date: str
    confidence_score: float = 1.0
    validation_notes: List[str] = None

class DataValidator:
    """Advanced data validation and quality assurance"""
    
    def __init__(self):
        self.logger = logging.getLogger(__name__)
        
        # Price validation thresholds
        self.min_gpu_price = 0.10  # $0.10/hour minimum
        self.max_gpu_price = 500.0  # $500/hour maximum
        
        # Known GPU types and their typical specs
        self.gpu_specs = {
            "H100": {"memory_gb": [80, 141], "typical_price_range": [2.0, 10.0]},
            "H200": {"memory_gb": [141], "typical_price_range": [3.0, 12.0]},
            "A100": {"memory_gb": [40, 80], "typical_price_range": [1.0, 6.0]},
            "V100": {"memory_gb": [16, 32], "typical_price_range": [0.5, 3.0]},
            "T4": {"memory_gb": [16], "typical_price_range": [0.1, 1.0]},
            "MI300X": {"memory_gb": [192], "typical_price_range": [2.0, 8.0]}
        }
    
    def validate_pricing_record(self, record: PricingRecord) -> Dict[str, Any]:
        """Comprehensive validation of a pricing record"""
        validation_result = {
            "is_valid": True,
            "confidence_score": 1.0,
            "warnings": [],
            "errors": []
        }
        
        # Basic field validation
        if not record.price or record.price <= 0:
            validation_result["errors"].append("Invalid price: must be positive number")
            validation_result["is_valid"] = False
        
        # Price range validation
        if record.price < self.min_gpu_price:
            validation_result["warnings"].append(f"Price unusually low: ${record.price}/hour")
            validation_result["confidence_score"] *= 0.7
        elif record.price > self.max_gpu_price:
            validation_result["warnings"].append(f"Price unusually high: ${record.price}/hour")
            validation_result["confidence_score"] *= 0.6
        
        # GPU type validation
        if record.gpu_type and record.gpu_type in self.gpu_specs:
            spec = self.gpu_specs[record.gpu_type]
            price_range = spec["typical_price_range"]
            
            if not (price_range[0] <= record.price <= price_range[1] * 3):  # Allow 3x typical for spot/premium
                validation_result["warnings"].append(
                    f"Price outside typical range for {record.gpu_type}: ${record.price}/hour"
                )
                validation_result["confidence_score"] *= 0.8
        
        # Instance type validation
        if not record.instance_type or len(record.instance_type.strip()) == 0:
            validation_result["errors"].append("Missing instance_type")
            validation_result["is_valid"] = False
        
        # Provider validation
        if not record.provider or len(record.provider.strip()) == 0:
            validation_result["errors"].append("Missing provider")
            validation_result["is_valid"] = False
        
        # Region validation
        if not record.region or len(record.region.strip()) == 0:
            validation_result["warnings"].append("Missing region information")
            validation_result["confidence_score"] *= 0.9
        
        # Update record confidence score
        record.confidence_score = validation_result["confidence_score"]
        record.validation_notes = validation_result["warnings"] + validation_result["errors"]
        
        return validation_result

class AdvancedWebScraper:
    """Advanced web scraper using Crawl4AI with fallback capabilities"""
    
    def __init__(self):
        self.logger = logging.getLogger(__name__)
        self.validator = DataValidator()
        self.session_stats = {
            "requests_made": 0,
            "successful_scrapes": 0,
            "failed_scrapes": 0,
            "validation_failures": 0,
            "total_records": 0
        }
        
        # Resource optimization for Raspberry Pi
        self.crawler_config = {
            "headless": True,
            "browser_type": "chromium",
            "viewport_size": {"width": 1280, "height": 720},
            "user_agent": "Mozilla/5.0 (X11; Linux aarch64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
            "max_concurrent": 1,  # Conservative for Raspberry Pi
            "timeout": 30000,
            "ignore_https_errors": True
        }
        
        # Initialize OpenAI API key for LLM extraction
        self.openai_api_key = self._get_openai_key()
    
    def _get_openai_key(self) -> str:
        """Get OpenAI API key from auth.md"""
        auth_file = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "auth.md")
        if os.path.exists(auth_file):
            with open(auth_file, 'r') as f:
                content = f.read()
                for line in content.split('\n'):
                    if 'openai_key' in line and '=' in line:
                        return line.split('=')[1].strip().strip('"')
        return None
    
    async def scrape_provider(self, config: ScrapingConfig) -> List[PricingRecord]:
        """Main scraping method with multiple extraction strategies"""
        self.logger.info(f"Starting scrape for {config.provider_name} using {config.extraction_strategy} strategy")
        
        if not CRAWL4AI_AVAILABLE and config.javascript_required:
            self.logger.warning(f"Crawl4AI not available for {config.provider_name}, falling back to requests")
            return await self._fallback_scrape(config)
        
        try:
            async with AsyncWebCrawler(**self.crawler_config) as crawler:
                # Prepare extraction strategy
                extraction_strategy = self._get_extraction_strategy(config)
                self.logger.info(f"Using extraction strategy for {config.provider_name}: {type(extraction_strategy).__name__ if extraction_strategy else 'None'}")
                
                # Configure crawling parameters
                crawl_params = {
                    "url": config.pricing_url,
                    "extraction_strategy": extraction_strategy,
                    "bypass_cache": True,
                    "timeout": config.timeout * 1000,
                    "wait_for": config.wait_for_selector,
                    "scroll_behavior": config.scroll_behavior
                }
                
                # Execute crawl
                result = await crawler.arun(**crawl_params)
                self.logger.info(f"Crawl result for {config.provider_name}: success={result.success}, extracted_content type={type(result.extracted_content)}, markdown_length={len(result.markdown) if result.markdown else 0}")
                
                self.session_stats["requests_made"] += 1
                
                if result.success:
                    self.session_stats["successful_scrapes"] += 1
                    return await self._process_crawl_result(result, config)
                else:
                    self.session_stats["failed_scrapes"] += 1
                    self.logger.error(f"Crawl failed for {config.provider_name}: {result.error_message}")
                    if hasattr(result, 'error_details'):
                        self.logger.debug(f"Crawl error details for {config.provider_name}: {result.error_details}")
                    return []
                    
        except Exception as e:
            self.session_stats["failed_scrapes"] += 1
            self.logger.error(f"Scraping error for {config.provider_name}: {e}")
            return await self._fallback_scrape(config)
    
    def _get_extraction_strategy(self, config: ScrapingConfig):
        """Get appropriate extraction strategy based on config"""
        
        if config.extraction_strategy == "llm" and self.openai_api_key:
            # FIXED: Crawl4AI v0.6.3 LLM extraction is broken, skip it entirely
            # We'll use direct OpenAI extraction in _process_crawl_result instead
            self.logger.debug(f"Skipping broken Crawl4AI LLM extraction for {config.provider_name} - will use direct OpenAI nano model")
            return None
        
        elif config.extraction_strategy == "css" and config.css_selectors:
            # CSS selector-based extraction for structured data
            return JsonCssExtractionStrategy(config.css_selectors)
        
        else:
            # No extraction strategy needed - will use direct OpenAI or text parsing
            return None
    
    def _get_default_pricing_schema(self) -> Dict:
        """Default schema for LLM extraction"""
        return {
            "type": "object",
            "properties": {
                "instances": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "instance_type": {"type": "string", "description": "Name/identifier of the instance"},
                            "gpu_type": {"type": "string", "description": "GPU model (H100, A100, etc.)"},
                            "gpu_count": {"type": "integer", "description": "Number of GPUs"},
                            "gpu_memory": {"type": "string", "description": "GPU memory per card"},
                            "vcpu_count": {"type": "integer", "description": "Number of vCPUs"},
                            "ram_gb": {"type": "integer", "description": "System RAM in GB"},
                            "hourly_price": {"type": "number", "description": "Price per hour in USD"},
                            "pricing_model": {"type": "string", "description": "on_demand, spot, reserved"},
                            "region": {"type": "string", "description": "Geographic region"},
                            "availability": {"type": "string", "description": "Available, Unavailable, Limited"}
                        },
                        "required": ["instance_type", "hourly_price"]
                    }
                }
            }
        }
    
    async def _process_crawl_result(self, result, config: ScrapingConfig) -> List[PricingRecord]:
        """Process crawl result and convert to standardized format"""
        records = []
        
        try:
            extracted_data = None
            
            # SKIP BROKEN CRAWL4AI LLM: Go directly to OpenAI extraction for LLM strategy
            # Crawl4AI v0.6.3 has confirmed bug where LLM extraction always returns None
            if config.extraction_strategy == "llm" and self.openai_api_key:
                self.logger.info(f"Using direct OpenAI gpt-4.1-nano-2025-04-14 extraction for {config.provider_name} (bypassing broken Crawl4AI LLM)")
                extracted_data = await self._openai_direct_extraction(result.markdown, config)
            else:
                # Check if Crawl4AI returned any LLM content (shouldn't happen due to bug, but just in case)
                if config.extraction_strategy == "llm" and result.extracted_content:
                    try:
                        if isinstance(result.extracted_content, dict):
                            extracted_data = result.extracted_content
                            self.logger.info(f"Unexpectedly got Crawl4AI LLM extraction for {config.provider_name}")
                        else:
                            # Parse JSON string
                            import json
                            extracted_data = json.loads(result.extracted_content)
                            self.logger.info(f"Unexpectedly got Crawl4AI LLM extraction (parsed JSON) for {config.provider_name}")
                    except (json.JSONDecodeError, TypeError) as e:
                        self.logger.warning(f"LLM extraction JSON parse failed for {config.provider_name}: {e}")
                        extracted_data = None
            
            # Final fallback to enhanced text parsing
            if not extracted_data:
                self.logger.info(f"Using enhanced text parsing for {config.provider_name}")
                extracted_data = self._parse_text_content(result.markdown, config)
            
            # Process extracted data
            if isinstance(extracted_data, dict):
                # Handle both "instances" and "gpu_instances" keys
                instances_key = "instances" if "instances" in extracted_data else "gpu_instances" if "gpu_instances" in extracted_data else None
                
                if instances_key and extracted_data[instances_key]:
                    for instance_data in extracted_data[instances_key]:
                        record = self._create_pricing_record(instance_data, config)
                        if record:
                            validation = self.validator.validate_pricing_record(record)
                            if validation["is_valid"]:
                                records.append(record)
                                self.session_stats["total_records"] += 1
                            else:
                                self.session_stats["validation_failures"] += 1
                                self.logger.warning(f"Validation failed for {record.instance_type}: {validation['errors']}")
                else:
                    self.logger.warning(f"No pricing instances found in extracted data for {config.provider_name}")
            
            self.logger.info(f"Processed {len(records)} valid records from {config.provider_name}")
            return records
            
        except Exception as e:
            self.logger.error(f"Error processing crawl result for {config.provider_name}: {e}")
            # Last resort: try basic text parsing on markdown
            try:
                self.logger.info(f"Attempting last resort text parsing for {config.provider_name}")
                extracted_data = self._parse_text_content(result.markdown, config)
                if extracted_data and "instances" in extracted_data:
                    for instance_data in extracted_data["instances"]:
                        record = self._create_pricing_record(instance_data, config)
                        if record:
                            records.append(record)
                self.logger.info(f"Last resort parsing found {len(records)} records for {config.provider_name}")
            except Exception as e2:
                self.logger.error(f"Last resort parsing also failed for {config.provider_name}: {e2}")
            
            return records
    
    async def _openai_direct_extraction(self, markdown_content: str, config: ScrapingConfig) -> dict:
        """Direct OpenAI extraction with intelligent structured parsing"""
        client = None
        try:
            import json
            import openai
            import re

            # Initialize OpenAI client with async context manager
            client = openai.AsyncOpenAI(api_key=self.openai_api_key)

            # Use provider-specific schema if available, otherwise use default
            schema = config.llm_schema or self._get_default_pricing_schema()

            # Convert schema to a more readable format for the LLM
            schema_description = self._schema_to_description(schema)

            # Create provider-specific extraction prompt
            extraction_prompt = f"""You are extracting GPU instance pricing data from {config.provider_name} webpage.

CRITICAL: Return ONLY valid JSON. No explanations, no code blocks, no markdown.

Extract all GPU instances with this exact structure:
{{
    "instances": [
        {{
            "instance_type": "descriptive name (e.g., '1x_h100_80gb', 'rtx_4090_24gb')",
            "gpu_type": "GPU model (H100, H200, A100, RTX 4090, etc.)",
            "gpu_count": number_of_gpus,
            "gpu_memory": "memory per GPU with unit (e.g., '80GB', '24GB')",
            "hourly_price": price_per_hour_in_usd,
            "pricing_model": "on_demand, spot, or reserved",
            "vcpu_count": number_of_vcpus_or_null,
            "ram_gb": system_ram_in_gb_or_null,
            "region": "region_name_or_global"
        }}
    ]
}}

Important extraction rules:
- Extract ALL pricing tiers (on-demand, spot, reserved) if available
- Use actual GPU names (H100, H200, A100, RTX 4090, etc.)
- Convert prices to hourly USD if shown as monthly/weekly
- Include GPU memory (40GB, 80GB, etc.) in gpu_memory field
- Set pricing_model accurately (on_demand/spot/reserved)

Webpage content:
{markdown_content[:12000]}"""  # Increased limit for better context

            # Call OpenAI API with structured extraction
            response = await client.chat.completions.create(
                model="gpt-4.1-nano-2025-04-14",
                messages=[
                    {"role": "system", "content": "You are a precise data extraction expert. Always return valid JSON only."},
                    {"role": "user", "content": extraction_prompt}
                ],
                max_tokens=2000,  # Increased for more complete extraction
                temperature=0.0   # Zero temperature for consistent extraction
            )

            # Parse response with robust error handling
            content = response.choices[0].message.content.strip()
            self.logger.info(f"OpenAI response for {config.provider_name}: {content[:500]}...")

            # Enhanced JSON extraction with multiple fallback strategies
            extracted_data = self._parse_llm_response(content, config.provider_name)

            if extracted_data:
                # Validate and enhance extracted data
                if isinstance(extracted_data, dict) and "instances" in extracted_data:
                    instances = extracted_data["instances"]
                    self.logger.info(f"OpenAI extracted {len(instances)} raw instances for {config.provider_name}")
                    validated_instances = []

                    for idx, instance in enumerate(instances):
                        if self._validate_instance_data(instance):
                            # Enhance instance data with intelligent defaults
                            enhanced_instance = self._enhance_instance_data(instance, config.provider_name)
                            validated_instances.append(enhanced_instance)
                            self.logger.debug(f"  Instance {idx+1} validated: {instance.get('instance_type')} @ ${instance.get('hourly_price')}/hr")
                        else:
                            self.logger.warning(f"  Instance {idx+1} failed validation: {instance}")

                    if validated_instances:
                        self.logger.info(f"Direct OpenAI extraction successful for {config.provider_name}: {len(validated_instances)} instances")
                        return {"instances": validated_instances}
                    else:
                        self.logger.warning(f"No valid instances after validation for {config.provider_name} (got {len(instances)} raw instances)")
                        return None
                else:
                    self.logger.warning(f"Unexpected data structure from OpenAI for {config.provider_name}: {type(extracted_data)}")
                    return None
            else:
                self.logger.warning(f"Failed to parse OpenAI response for {config.provider_name}: {content[:200]}")
                return None

        except Exception as e:
            self.logger.error(f"Direct OpenAI extraction failed for {config.provider_name}: {e}")
            import traceback
            self.logger.debug(f"Traceback: {traceback.format_exc()}")
            return None
        finally:
            # CRITICAL: Close the async client to prevent event loop errors
            if client is not None:
                try:
                    await client.close()
                    self.logger.debug(f"OpenAI client closed for {config.provider_name}")
                except Exception as close_error:
                    self.logger.warning(f"Error closing OpenAI client for {config.provider_name}: {close_error}")
    
    def _parse_llm_response(self, content: str, provider_name: str) -> dict:
        """Robust JSON parsing with multiple fallback strategies"""
        import json
        import re
        
        # Strategy 1: Direct JSON parsing
        try:
            if content.startswith('{'):
                return json.loads(content)
        except json.JSONDecodeError:
            pass
        
        # Strategy 2: Extract from code blocks
        try:
            if '```json' in content:
                json_start = content.find('```json') + 7
                json_end = content.find('```', json_start)
                if json_end > json_start:
                    json_content = content[json_start:json_end].strip()
                    return json.loads(json_content)
            elif '```' in content:
                # Handle generic code blocks
                json_start = content.find('```') + 3
                json_end = content.find('```', json_start)
                if json_end > json_start:
                    json_content = content[json_start:json_end].strip()
                    return json.loads(json_content)
        except json.JSONDecodeError:
            pass
        
        # Strategy 3: Find JSON object boundaries
        try:
            json_start = content.find('{')
            if json_start >= 0:
                # Find matching closing brace
                brace_count = 0
                json_end = json_start
                for i, char in enumerate(content[json_start:], json_start):
                    if char == '{':
                        brace_count += 1
                    elif char == '}':
                        brace_count -= 1
                        if brace_count == 0:
                            json_end = i + 1
                            break
                
                if json_end > json_start:
                    json_content = content[json_start:json_end]
                    return json.loads(json_content)
        except json.JSONDecodeError:
            pass
        
        # Strategy 4: Clean up common JSON issues and retry
        try:
            # Remove common issues
            cleaned_content = content
            # Fix unterminated strings by removing incomplete lines
            lines = cleaned_content.split('\n')
            cleaned_lines = []
            for line in lines:
                if line.strip() and not line.strip().endswith(','):
                    # Check if line has unmatched quotes
                    quote_count = line.count('"')
                    if quote_count % 2 == 0:  # Even number of quotes is good
                        cleaned_lines.append(line)
                elif line.strip().endswith(','):
                    cleaned_lines.append(line)
            
            cleaned_content = '\n'.join(cleaned_lines)
            
            # Try parsing cleaned content
            json_start = cleaned_content.find('{')
            json_end = cleaned_content.rfind('}') + 1
            if json_end > json_start:
                json_content = cleaned_content[json_start:json_end]
                return json.loads(json_content)
        except json.JSONDecodeError:
            pass
        
        self.logger.warning(f"All JSON parsing strategies failed for {provider_name}")
        return None
    
    def _validate_instance_data(self, instance: dict) -> bool:
        """Validate that instance data has required fields"""
        required_fields = ['instance_type', 'hourly_price']
        
        for field in required_fields:
            if field not in instance or not instance[field]:
                return False
        
        # Validate price is a valid number
        try:
            price = float(instance['hourly_price'])
            if price <= 0:
                return False
        except (ValueError, TypeError):
            return False
        
        return True
    
    def _enhance_instance_data(self, instance: dict, provider_name: str) -> dict:
        """Enhance instance data with intelligent defaults and cleanup"""
        enhanced = instance.copy()
        
        # Ensure all required fields exist
        enhanced.setdefault('gpu_count', 1)
        enhanced.setdefault('pricing_model', 'on_demand')
        enhanced.setdefault('region', 'global')
        
        # Clean up GPU type
        if 'gpu_type' in enhanced and enhanced['gpu_type']:
            gpu_type = enhanced['gpu_type'].strip()
            # Remove common prefixes
            gpu_type = gpu_type.replace('NVIDIA ', '').replace('Tesla ', '').replace('GeForce ', '')
            enhanced['gpu_type'] = gpu_type
        
        # Standardize instance type naming
        if 'instance_type' in enhanced:
            instance_type = str(enhanced['instance_type']).strip()
            # Clean up instance type
            instance_type = instance_type.lower().replace(' ', '_').replace('-', '_')
            enhanced['instance_type'] = instance_type
        
        # Convert pricing to float
        if 'hourly_price' in enhanced:
            try:
                enhanced['hourly_price'] = float(enhanced['hourly_price'])
            except (ValueError, TypeError):
                enhanced['hourly_price'] = 0.0
        
        # Convert numeric fields
        for field in ['gpu_count', 'vcpu_count', 'ram_gb']:
            if field in enhanced and enhanced[field] is not None:
                try:
                    enhanced[field] = int(enhanced[field])
                except (ValueError, TypeError):
                    enhanced[field] = None
        
        return enhanced
    
    def _schema_to_description(self, schema: dict) -> str:
        """Convert JSON schema to human-readable description for LLM"""
        if not schema or 'properties' not in schema:
            return "Standard pricing data structure"
        
        descriptions = []
        if 'instances' in schema['properties']:
            instance_props = schema['properties']['instances'].get('items', {}).get('properties', {})
            for field, details in instance_props.items():
                desc = details.get('description', field)
                descriptions.append(f"- {field}: {desc}")
        
        return "\n".join(descriptions)
    
    def _create_pricing_record(self, data: Dict, config: ScrapingConfig) -> Optional[PricingRecord]:
        """Create PricingRecord from extracted data with intelligent field mapping"""
        try:
            # Intelligent field mapping to handle various data sources
            instance_type = data.get("instance_type", "").strip()
            if not instance_type:
                instance_type = f"{config.provider_name}_{data.get('gpu_type', 'unknown').lower()}"
            
            # Extract price from multiple possible fields
            price = 0.0
            for price_field in ["hourly_price", "price", "on_demand_price", "spot_price"]:
                if data.get(price_field):
                    try:
                        price = float(data[price_field])
                        break
                    except (ValueError, TypeError):
                        continue
            
            # Map GPU memory field variations
            gpu_memory = (data.get("gpu_memory") or 
                         data.get("gpu_memory_gb") or 
                         data.get("memory_per_gpu"))
            
            # Map RAM field variations  
            ram_gb = data.get("ram_gb") or data.get("memory_gb") or data.get("system_memory_gb")
            
            # Map vCPU field variations
            vcpu_count = (data.get("vcpu_count") or 
                         data.get("vcpus") or 
                         data.get("cpu_count"))
            
            # Determine pricing model intelligently
            pricing_model = data.get("pricing_model", "on_demand").lower()
            if "spot" in str(data.get("instance_type", "")).lower():
                pricing_model = "spot"
            elif "reserved" in str(data.get("instance_type", "")).lower():
                pricing_model = "reserved"
            
            # Create alias with more context
            alias = instance_type
            if data.get("gpu_type"):
                alias = f"{config.provider_name.title()} {data['gpu_type']}"
                if data.get("gpu_count", 1) > 1:
                    alias += f" x{data['gpu_count']}"
            
            return PricingRecord(
                provider=config.provider_name,
                instance_type=instance_type,
                alias=alias,
                region=data.get("region", "global"),
                availability_zone=data.get("availability_zone"),
                pricing_model=pricing_model,
                price=price,
                unit="1 Hour",
                gpu_type=data.get("gpu_type"),
                gpu_count=data.get("gpu_count", 1),
                gpu_memory=gpu_memory,
                vcpu_count=vcpu_count,
                ram_gb=ram_gb,
                storage_gb=data.get("storage_gb"),
                network_performance=data.get("network_performance"),
                effective_date=data.get("effective_date"),
                snapshot_date=datetime.now().strftime('%Y-%m-%d'),
                validation_notes=[]
            )
        except Exception as e:
            self.logger.error(f"Error creating pricing record from data {data}: {e}")
            return None
    
    def _parse_text_content(self, content: str, config: ScrapingConfig) -> Dict:
        """Parse text content when JSON extraction fails"""
        instances = []
        
        # Enhanced patterns for better extraction including CoreWeave format
        patterns = {
            "price_per_gpu": r'\$(\d+\.?\d*)\s*/\s*GPU\s*/\s*hr',
            "price_hourly": r'\$(\d+\.?\d*)\s*(?:/hr|/hour|per hour|\n/\s*hour)',  # Include newline variants
            "coreweave_price": r'\$(\d+\.?\d*)\s*\n/\s*hour',  # CoreWeave specific format
            "gpu_price_direct": r'(H100|H200|A100|V100|T4|A40|A10|A6000|RTX\s*\d+|GB200|B200)\s*[\$:]\s*\$?(\d+\.?\d*)',
            "price_gpu_direct": r'\$(\d+\.?\d*)\s*(H100|H200|A100|V100|T4|A40|A10|A6000|RTX\s*\d+|GB200|B200)',
            "gpu": r'(NVIDIA\s+)?(H100|H200|A100|V100|T4|MI300X|A10|A40|A6000|A5000|RTX\s*\d+|GH200|Tesla\s+V100|GB200|B200)',
            "gpu_count": r'(\d+)x\s*(NVIDIA\s+)?(H100|H200|A100|V100|T4|A10|A40|A6000|GB200|B200)',
            "vram": r'(\d+)\s*GB',
            "instance": r'([a-zA-Z0-9\-\.]+\.(small|medium|large|xlarge|[0-9]+xlarge))',
            "gpu_line_context": r'(H100|H200|A100|V100|T4|A40|A10|A6000|GB200|B200).*?\$(\d+\.?\d*)',  # GPU followed by price in same context
            "price_line_context": r'\$(\d+\.?\d*).*?(H100|H200|A100|V100|T4|A40|A10|A6000|GB200|B200)'   # Price followed by GPU in same context
        }
        
        lines = content.split('\n')
        
        # Look for table-like structure (Lambda Labs style)
        for i, line in enumerate(lines):
            line = line.strip()
            if not line:
                continue
            
            # Look for "On-demand" instances
            if 'on-demand' in line.lower() and ('gpu' in line.lower() or 'nvidia' in line.lower()):
                try:
                    # Extract GPU count and type
                    gpu_count = 1
                    gpu_type = None
                    
                    gpu_count_match = re.search(patterns["gpu_count"], line, re.IGNORECASE)
                    if gpu_count_match:
                        gpu_count = int(gpu_count_match.group(1))
                        gpu_type = gpu_count_match.group(3)
                    else:
                        gpu_match = re.search(patterns["gpu"], line, re.IGNORECASE)
                        if gpu_match:
                            gpu_type = gpu_match.group(2) or gpu_match.group(1)
                    
                    # Clean up GPU type
                    if gpu_type:
                        gpu_type = gpu_type.strip().replace('NVIDIA ', '').replace('Tesla ', '')
                    
                    # Look for pricing in this line or nearby lines
                    price = None
                    search_lines = [line] + lines[i+1:i+6]  # Look ahead a few lines
                    
                    for search_line in search_lines:
                        # Try per-GPU pricing first
                        price_match = re.search(patterns["price_per_gpu"], search_line, re.IGNORECASE)
                        if price_match:
                            price = float(price_match.group(1))
                            break
                        
                        # Fall back to regular hourly pricing
                        price_match = re.search(patterns["price_hourly"], search_line, re.IGNORECASE)
                        if price_match:
                            price = float(price_match.group(1))
                            break
                    
                    if price and gpu_type:
                        # Create instance name
                        instance_name = f"{gpu_count}x_{gpu_type.replace(' ', '_').lower()}"
                        
                        # Extract VRAM if available
                        vram_match = re.search(patterns["vram"], line, re.IGNORECASE)
                        gpu_memory = f"{vram_match.group(1)}GB" if vram_match else None
                        
                        instances.append({
                            "instance_type": instance_name,
                            "hourly_price": price * gpu_count,  # Total instance price
                            "gpu_type": gpu_type,
                            "gpu_count": gpu_count,
                            "gpu_memory": gpu_memory,
                            "pricing_model": "on_demand"
                        })
                        
                except (ValueError, AttributeError) as e:
                    self.logger.debug(f"Error parsing line '{line}': {e}")
                    continue
        
        # Enhanced fallback for CoreWeave and other providers
        if not instances:
            full_content = '\n'.join(lines)
            
            # Pattern 1: CoreWeave specific format "$X.XX\n/ hour"
            coreweave_matches = re.findall(patterns["coreweave_price"], full_content, re.IGNORECASE)
            if coreweave_matches:
                # Look for GPU types in surrounding context
                for price_str in coreweave_matches:
                    try:
                        price = float(price_str)
                        
                        # Find the context around this price
                        price_pattern = re.escape(f"${price_str}") + r'\s*\n/\s*hour'
                        match = re.search(price_pattern, full_content, re.IGNORECASE)
                        if match:
                            start = max(0, match.start() - 200)
                            end = min(len(full_content), match.end() + 200)
                            context = full_content[start:end]
                            
                            # Look for GPU type in context
                            gpu_match = re.search(patterns["gpu"], context, re.IGNORECASE)
                            if gpu_match:
                                gpu_type = gpu_match.group(2) or gpu_match.group(1)
                                gpu_type = gpu_type.replace('NVIDIA ', '').replace('Tesla ', '').strip()
                                
                                instances.append({
                                    "instance_type": f"1x_{gpu_type.lower().replace(' ', '_')}",
                                    "hourly_price": price,
                                    "gpu_type": gpu_type,
                                    "gpu_count": 1,
                                    "pricing_model": "on_demand"
                                })
                            else:
                                # Generic instance if no GPU type found
                                instances.append({
                                    "instance_type": f"gpu_instance_{len(instances)}",
                                    "hourly_price": price,
                                    "gpu_type": "Unknown",
                                    "gpu_count": 1,
                                    "pricing_model": "on_demand"
                                })
                    except ValueError:
                        continue
            
            # Pattern 2: GPU followed by price in same line/context
            if not instances:
                gpu_price_matches = re.findall(patterns["gpu_line_context"], full_content, re.IGNORECASE)
                for gpu_type, price_str in gpu_price_matches:
                    try:
                        price = float(price_str)
                        gpu_type = gpu_type.replace('NVIDIA ', '').replace('Tesla ', '').strip()
                        instances.append({
                            "instance_type": f"1x_{gpu_type.lower().replace(' ', '_')}",
                            "hourly_price": price,
                            "gpu_type": gpu_type,
                            "gpu_count": 1,
                            "pricing_model": "on_demand"
                        })
                    except ValueError:
                        continue
            
            # Pattern 3: Price followed by GPU in same line/context
            if not instances:
                price_gpu_matches = re.findall(patterns["price_line_context"], full_content, re.IGNORECASE)
                for price_str, gpu_type in price_gpu_matches:
                    try:
                        price = float(price_str)
                        gpu_type = gpu_type.replace('NVIDIA ', '').replace('Tesla ', '').strip()
                        instances.append({
                            "instance_type": f"1x_{gpu_type.lower().replace(' ', '_')}",
                            "hourly_price": price,
                            "gpu_type": gpu_type,
                            "gpu_count": 1,
                            "pricing_model": "on_demand"
                        })
                    except ValueError:
                        continue
            
            # Pattern 3: Line-by-line traditional parsing (original fallback)
            if not instances:
                for line in lines:
                    line = line.strip()
                    if not line:
                        continue
                        
                    # Extract any price
                    price_match = re.search(patterns["price_hourly"], line, re.IGNORECASE)
                    if price_match:
                        try:
                            price = float(price_match.group(1))
                            
                            # Extract GPU type
                            gpu_match = re.search(patterns["gpu"], line, re.IGNORECASE)
                            gpu_type = gpu_match.group(2) if gpu_match else "Unknown"
                            
                            # Extract instance type
                            instance_match = re.search(patterns["instance"], line, re.IGNORECASE)
                            instance_type = instance_match.group(1) if instance_match else f"extracted_{len(instances)}"
                            
                            instances.append({
                                "instance_type": instance_type,
                                "hourly_price": price,
                                "gpu_type": gpu_type,
                                "pricing_model": "on_demand"
                            })
                        except ValueError:
                            continue
        
        return {"instances": instances}
    
    async def _fallback_scrape(self, config: ScrapingConfig) -> List[PricingRecord]:
        """Fallback scraping using requests + BeautifulSoup"""
        if not FALLBACK_AVAILABLE:
            self.logger.error("No fallback scraping available")
            return []
        
        try:
            self.logger.info(f"Using fallback scraping for {config.provider_name}")
            
            headers = {
                'User-Agent': 'Mozilla/5.0 (X11; Linux aarch64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36'
            }
            
            response = requests.get(config.pricing_url, headers=headers, timeout=config.timeout)
            response.raise_for_status()
            
            soup = BeautifulSoup(response.content, 'html.parser')
            
            # Basic text extraction and parsing
            text_content = soup.get_text()
            extracted_data = self._parse_text_content(text_content, config)
            
            records = []
            if "instances" in extracted_data:
                for instance_data in extracted_data["instances"]:
                    record = self._create_pricing_record(instance_data, config)
                    if record:
                        validation = self.validator.validate_pricing_record(record)
                        if validation["is_valid"]:
                            records.append(record)
            
            self.logger.info(f"Fallback scraping collected {len(records)} records from {config.provider_name}")
            return records
            
        except Exception as e:
            self.logger.error(f"Fallback scraping failed for {config.provider_name}: {e}")
            return []
    
    def get_session_stats(self) -> Dict[str, Any]:
        """Get scraping session statistics"""
        return {
            **self.session_stats,
            "success_rate": (self.session_stats["successful_scrapes"] / max(1, self.session_stats["requests_made"])) * 100,
            "validation_rate": ((self.session_stats["total_records"] - self.session_stats["validation_failures"]) / max(1, self.session_stats["total_records"])) * 100
        }

# Helper function to convert PricingRecord to database format
def pricing_record_to_dict(record: PricingRecord) -> Dict[str, Any]:
    """Convert PricingRecord to dictionary for database insertion"""
    return {
        "provider": record.provider,
        "instance_type": record.instance_type,
        "alias": record.alias,
        "region": record.region,
        "availability_zone": record.availability_zone,
        "pricing_model": record.pricing_model,
        "price": record.price,
        "unit": record.unit,
        "gpu_type": record.gpu_type,
        "gpu_count": record.gpu_count,
        "gpu_memory": record.gpu_memory,
        "vcpu_count": record.vcpu_count,
        "ram_gb": record.ram_gb,
        "storage_gb": record.storage_gb,
        "network_performance": record.network_performance,
        "effective_date": record.effective_date,
        "snapshot_date": record.snapshot_date
    }