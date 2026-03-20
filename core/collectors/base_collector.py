#!/usr/bin/env python3
"""
Base collector class for GPU pricing collectors
Provides common functionality to reduce code duplication
"""

import logging
import requests
import time
import random
from typing import List, Dict, Any, Optional
from datetime import datetime
from abc import ABC, abstractmethod
from urllib.parse import urljoin, urlparse
from core.pricing_models import PricingModel

logger = logging.getLogger(__name__)

class BaseCollector(ABC):
    """
    Abstract base class for all GPU pricing collectors
    Provides common functionality and enforces consistent interface
    """
    
    def __init__(self, provider_name: str):
        """Initialize base collector with common attributes"""
        self.provider = provider_name
        self.session = self._create_session()
        self.logger = logging.getLogger(f"{__name__}.{provider_name}")
        
    def _create_session(self) -> requests.Session:
        """Create HTTP session with common headers"""
        session = requests.Session()
        session.headers.update({
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
            'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8',
            'Accept-Language': 'en-US,en;q=0.5',
            'Accept-Encoding': 'gzip, deflate',
            'DNT': '1',
            'Connection': 'keep-alive',
            'Upgrade-Insecure-Requests': '1'
        })
        return session
    
    @abstractmethod
    def collect_pricing_data(self) -> List[Dict[str, Any]]:
        """
        Collect pricing data from the provider
        Must be implemented by each collector
        """
        pass
    
    def validate_pricing_record(self, record: Dict[str, Any]) -> bool:
        """
        Validate a pricing record has required fields and reasonable values
        Can be overridden by specific collectors for custom validation
        """
        # Required fields for all records
        required_fields = [
            'provider', 'instance_type', 'region', 'pricing_model', 
            'price', 'gpu_type', 'gpu_count'
        ]
        
        # Check required fields
        for field in required_fields:
            if field not in record or record[field] is None:
                self.logger.debug(f"Missing required field: {field}")
                return False
        
        # Validate price is reasonable
        price = record.get('price', 0)
        if not isinstance(price, (int, float)) or price <= 0:
            self.logger.debug(f"Invalid price: {price}")
            return False
        
        # Check maximum price threshold using per-GPU validation
        price_type = record.get('price_type', 'total_instance')
        if price_type == 'per_gpu':
            per_gpu_price = price
        else:
            per_gpu_price = price / max(record.get('gpu_count', 1), 1)
        
        # Set reasonable per-GPU maximum ($50/GPU for high-end like H100)
        max_per_gpu = 50.0
        if per_gpu_price > max_per_gpu:
            self.logger.warning(f"Price ${per_gpu_price:.2f}/GPU exceeds maximum ${max_per_gpu}/GPU threshold (total: ${price}/hour)")
            return False
        
        # Validate GPU count
        gpu_count = record.get('gpu_count', 0)
        if not isinstance(gpu_count, int) or gpu_count < 0:
            self.logger.debug(f"Invalid GPU count: {gpu_count}")
            return False
        
        return True
    
    def create_pricing_record(self, **kwargs) -> Dict[str, Any]:
        """
        Create a standardized pricing record with defaults
        Ensures consistent structure across all collectors
        """
        # Set defaults
        defaults = {
            'provider': self.provider,
            'availability_zone': None,
            'contract_length': None,
            'currency': 'USD',
            'unit': 'hour',
            'snapshot_date': datetime.now().isoformat(),
            'price_type': 'total_instance'  # Default, can be overridden
        }
        
        # Merge with provided values
        record = {**defaults, **kwargs}
        
        # Ensure required fields are present
        if 'instance_type' not in record:
            raise ValueError("instance_type is required")
        if 'region' not in record:
            raise ValueError("region is required")
        if 'pricing_model' not in record:
            raise ValueError("pricing_model is required")
        if 'price' not in record:
            raise ValueError("price is required")
        if 'gpu_type' not in record:
            raise ValueError("gpu_type is required")
        if 'gpu_count' not in record:
            raise ValueError("gpu_count is required")
        
        # Apply price normalization
        try:
            from core.utils.normalization import normalize_price_fields
            record = normalize_price_fields(record)
        except ImportError:
            self.logger.warning("Price normalization not available")
        
        return record
    
    def normalize_gpu_type(self, gpu_type: str) -> str:
        """
        Normalize GPU type naming for consistency
        Uses the GPU normalizer utility
        """
        try:
            from core.utils.gpu_normalizer import GPUNormalizer
            normalizer = GPUNormalizer()
            return normalizer.normalize(gpu_type)
        except ImportError:
            # Fallback to basic normalization
            return gpu_type.upper().replace(' ', '_').replace('-', '_')
    
    def normalize_pricing_model(self, model: str) -> str:
        """
        Normalize pricing model naming for consistency using standardized PricingModel.normalize
        """
        return PricingModel.normalize(model)
    
    def calculate_total_price(self, per_gpu_price: float, gpu_count: int, 
                            price_type: str = 'total_instance') -> float:
        """
        Calculate total instance price based on pricing type
        
        Args:
            per_gpu_price: Price per GPU
            gpu_count: Number of GPUs
            price_type: 'per_gpu' or 'total_instance'
        
        Returns:
            Total instance price
        """
        if price_type == 'per_gpu':
            return per_gpu_price * gpu_count
        else:
            # Already total instance price
            return per_gpu_price
    
    def log_collection_stats(self, records_count: int, elapsed_time: float, expected_min: int = 0):
        """
        Log collection statistics with optional baseline validation

        Args:
            records_count: Number of records collected
            elapsed_time: Collection time in seconds
            expected_min: Expected minimum record count (0 = no validation)
        """
        if records_count == 0:
            self.logger.warning(
                f"No data collected from {self.provider} - expected at least {expected_min if expected_min > 0 else 'some'} records. "
                f"This may indicate a collection failure."
            )
        elif expected_min > 0 and records_count < expected_min * 0.5:
            # Warn if less than 50% of expected minimum
            self.logger.warning(
                f"Low record count from {self.provider}: {records_count} records "
                f"(expected minimum: {expected_min}). Collection may be degraded."
            )
        elif records_count > 0:
            self.logger.info(
                f"Collected {records_count} records from {self.provider} "
                f"in {elapsed_time:.1f}s"
            )
    
    def handle_collection_error(self, error: Exception, context: str = "") -> List[Dict[str, Any]]:
        """
        Handle collection errors consistently
        Can be overridden for custom error handling

        Args:
            error: The exception that occurred
            context: Additional context about where the error occurred
        """
        error_msg = f"Error collecting {self.provider} pricing"
        if context:
            error_msg += f" ({context})"
        error_msg += f": {str(error)}"

        self.logger.error(error_msg)
        return []  # Return empty list on error
    
    def fetch_with_retry(self, url: str, max_retries: int = 3, 
                        backoff_factor: float = 1.0, timeout: int = 30,
                        **kwargs) -> Optional[requests.Response]:
        """
        Fetch URL with exponential backoff retry logic
        
        Args:
            url: URL to fetch
            max_retries: Maximum number of retry attempts
            backoff_factor: Multiplier for exponential backoff
            timeout: Request timeout in seconds
            **kwargs: Additional arguments for requests.get()
            
        Returns:
            Response object or None if all retries failed
        """
        for attempt in range(max_retries + 1):
            try:
                response = self.session.get(url, timeout=timeout, **kwargs)
                response.raise_for_status()
                return response
                
            except requests.exceptions.RequestException as e:
                if attempt == max_retries:
                    self.logger.error(f"Failed to fetch {url} after {max_retries + 1} attempts: {str(e)}")
                    return None
                
                # Calculate exponential backoff with jitter
                delay = backoff_factor * (2 ** attempt) + random.uniform(0, 1)
                self.logger.warning(
                    f"Attempt {attempt + 1} failed for {url}, retrying in {delay:.1f}s: {str(e)}"
                )
                time.sleep(delay)
        
        return None
    
    def rate_limit(self, requests_per_second: float = 1.0):
        """
        Apply rate limiting between requests
        
        Args:
            requests_per_second: Maximum requests per second
        """
        if hasattr(self, '_last_request_time'):
            min_interval = 1.0 / requests_per_second
            elapsed = time.time() - self._last_request_time
            if elapsed < min_interval:
                sleep_time = min_interval - elapsed
                time.sleep(sleep_time)
        
        self._last_request_time = time.time()
    
    def extract_number_from_text(self, text: str, pattern: str = None) -> Optional[float]:
        """
        Extract numerical value from text using regex patterns
        
        Args:
            text: Text to search
            pattern: Custom regex pattern (optional)
            
        Returns:
            Extracted number or None if not found
        """
        import re
        
        if pattern:
            patterns = [pattern]
        else:
            # Common number extraction patterns
            patterns = [
                r'\$([\d,]+(?:\.\d{1,4})?)',  # $123.45 or $1,234.56
                r'([\d,]+(?:\.\d{1,4}))\s*(?:USD|\$)',  # 123.45 USD
                r'([\d,]+(?:\.\d{1,4}))\s*/\s*(?:hour|hr|h)',  # 123.45/hour
                r'([\d,]+(?:\.\d{1,4}))',  # Any decimal number
            ]
        
        for pattern in patterns:
            match = re.search(pattern, text, re.IGNORECASE)
            if match:
                try:
                    # Remove commas and convert to float
                    number_str = match.group(1).replace(',', '')
                    return float(number_str)
                except (ValueError, IndexError):
                    continue
        
        return None
    
    def parse_gpu_count_from_name(self, instance_name: str) -> int:
        """
        Extract GPU count from instance type name
        
        Args:
            instance_name: Instance type name (e.g., 'h100-8x', 'p5.48xlarge')
            
        Returns:
            Number of GPUs detected
        """
        import re
        
        # Common patterns for GPU count in instance names
        patterns = [
            r'(\d+)x',  # 8x, 4x, etc.
            r'x(\d+)',  # x8, x4, etc.  
            r'-(\d+)gpu',  # -8gpu, -4gpu
            r'gpu(\d+)',  # gpu8, gpu4
            r'\.(\d+)xl',  # .48xlarge -> extract 48, may need mapping
        ]
        
        for pattern in patterns:
            match = re.search(pattern, instance_name.lower())
            if match:
                count = int(match.group(1))
                # Handle AWS xlarge mappings
                if '.xlarge' in instance_name.lower():
                    # AWS specific mappings
                    xlarge_gpu_mapping = {
                        48: 8,  # p5.48xlarge = 8 GPUs
                        24: 4,  # p4d.24xlarge = 8 GPUs
                        12: 4,  # p3.16xlarge = 8 GPUs
                        8: 1,   # g4dn.8xlarge = 1 GPU
                        4: 1,   # g4dn.4xlarge = 1 GPU
                        2: 1,   # g4dn.2xlarge = 1 GPU
                    }
                    return xlarge_gpu_mapping.get(count, 1)
                return count
        
        # Default to 1 if no pattern matches
        return 1
    
    def clean_price_text(self, text: str) -> str:
        """
        Clean price text by removing common formatting and units
        
        Args:
            text: Raw price text
            
        Returns:
            Cleaned text suitable for number extraction
        """
        import re
        
        # Remove common prefixes/suffixes
        text = re.sub(r'starting\s+(?:at|from)\s*', '', text, flags=re.IGNORECASE)
        text = re.sub(r'\s*(?:/hour|/hr|per\s+hour|hourly)\s*', '', text, flags=re.IGNORECASE)
        text = re.sub(r'\s*(?:/month|monthly)\s*', '', text, flags=re.IGNORECASE)
        text = re.sub(r'\s*(?:USD|dollars?)\s*', '', text, flags=re.IGNORECASE)
        
        # Clean up whitespace
        text = re.sub(r'\s+', ' ', text).strip()
        
        return text
    
    def build_absolute_url(self, base_url: str, relative_url: str) -> str:
        """
        Build absolute URL from base and relative URLs
        
        Args:
            base_url: Base URL
            relative_url: Relative URL or path
            
        Returns:
            Absolute URL
        """
        return urljoin(base_url, relative_url)

class WebScraperCollector(BaseCollector):
    """
    Base class for web scraping collectors
    Provides BeautifulSoup integration and common scraping patterns
    """
    
    def __init__(self, provider_name: str, base_url: str):
        super().__init__(provider_name)
        self.base_url = base_url
        
    def fetch_page(self, url: str, timeout: int = 30, max_retries: int = 3):
        """Fetch and parse a web page with retry logic"""
        try:
            from bs4 import BeautifulSoup
            response = self.fetch_with_retry(url, max_retries=max_retries, timeout=timeout)
            if response:
                return BeautifulSoup(response.text, 'html.parser')
            return None
        except Exception as e:
            self.logger.error(f"Error parsing page {url}: {str(e)}")
            return None
    
    def fetch_json_page(self, url: str, timeout: int = 30, max_retries: int = 3):
        """Fetch and parse a JSON response with retry logic"""
        try:
            response = self.fetch_with_retry(url, max_retries=max_retries, timeout=timeout)
            if response:
                return response.json()
            return None
        except Exception as e:
            self.logger.error(f"Error parsing JSON from {url}: {str(e)}")
            return None
    
    def find_price_elements(self, soup, price_selectors: List[str]) -> List:
        """
        Find price elements using multiple CSS selectors
        
        Args:
            soup: BeautifulSoup object
            price_selectors: List of CSS selectors to try
            
        Returns:
            List of matching elements
        """
        for selector in price_selectors:
            elements = soup.select(selector)
            if elements:
                return elements
        return []
    
    def extract_table_data(self, soup, table_selector: str) -> List[Dict[str, str]]:
        """
        Extract data from HTML table
        
        Args:
            soup: BeautifulSoup object
            table_selector: CSS selector for the table
            
        Returns:
            List of dictionaries with table data
        """
        table = soup.select_one(table_selector)
        if not table:
            return []
        
        rows = []
        headers = []
        
        # Extract headers
        header_row = table.select_one('thead tr, tr:first-child')
        if header_row:
            headers = [th.get_text().strip() for th in header_row.select('th, td')]
        
        # Extract data rows
        data_rows = table.select('tbody tr, tr')[1:] if headers else table.select('tr')
        
        for row in data_rows:
            cells = [td.get_text().strip() for td in row.select('td')]
            if len(cells) == len(headers):
                rows.append(dict(zip(headers, cells)))
            elif len(cells) > 0:
                # Handle rows with different cell counts
                row_dict = {}
                for i, cell in enumerate(cells):
                    key = headers[i] if i < len(headers) else f'column_{i}'
                    row_dict[key] = cell
                rows.append(row_dict)
        
        return rows
    
    def extract_price_from_text(self, text: str) -> Optional[float]:
        """Extract price from text using common patterns"""
        import re
        
        # Common price patterns
        patterns = [
            r'\$(\d+(?:\.\d+)?)',  # $123.45
            r'(\d+(?:\.\d+)?)\s*USD',  # 123.45 USD
            r'(\d+(?:\.\d+)?)/hour',  # 123.45/hour
            r'(\d+(?:\.\d+)?)/hr',  # 123.45/hr
        ]
        
        for pattern in patterns:
            match = re.search(pattern, text, re.IGNORECASE)
            if match:
                try:
                    return float(match.group(1))
                except ValueError:
                    continue
        
        return None

class APICollector(BaseCollector):
    """
    Base class for API-based collectors
    Provides common API interaction patterns
    """
    
    def __init__(self, provider_name: str, api_base_url: str):
        super().__init__(provider_name)
        self.api_base_url = api_base_url
        self.api_key = self._get_api_key()
        
    def _get_api_key(self) -> Optional[str]:
        """Get API key from auth configuration"""
        import os
        from pathlib import Path
        
        # Try environment variable first
        key_name = f"{self.provider.upper()}_API_KEY"
        api_key = os.environ.get(key_name)
        if api_key:
            return api_key
        
        # Try to find auth.md file dynamically
        auth_paths = [
            Path.cwd() / 'auth.md',
            Path(__file__).parent.parent.parent / 'auth.md',
        ]
        
        for auth_path in auth_paths:
            if auth_path.exists():
                try:
                    with open(auth_path, 'r') as f:
                        content = f.read()
                        for line in content.split('\n'):
                            if key_name in line and '=' in line:
                                return line.split('=')[1].strip().strip('"\'')
                except Exception:
                    continue
        
        return None
    
    def make_api_request(self, endpoint: str, params: Dict = None, 
                        headers: Dict = None, method: str = 'GET') -> Optional[Dict]:
        """Make an API request with error handling and retry logic"""
        url = f"{self.api_base_url.rstrip('/')}/{endpoint.lstrip('/')}"
        
        try:
            # Prepare headers
            request_headers = headers.copy() if headers else {}
            
            # Add API key to headers if available
            if self.api_key:
                if 'Authorization' not in request_headers:
                    request_headers['Authorization'] = f"Bearer {self.api_key}"
            
            # Apply rate limiting
            self.rate_limit()
            
            # Make request with retry logic
            if method.upper() == 'GET':
                response = self.fetch_with_retry(
                    url, params=params, headers=request_headers
                )
            else:
                # For non-GET requests, use session directly (no retry for safety)
                response = self.session.request(
                    method, url, params=params, headers=request_headers
                )
                response.raise_for_status()
            
            if response:
                return response.json()
            return None
            
        except Exception as e:
            self.logger.error(f"API request failed for {endpoint}: {str(e)}")
            return None
    
    def paginate_api_results(self, endpoint: str, params: Dict = None,
                           page_param: str = 'page', limit_param: str = 'limit',
                           max_pages: int = 10) -> List[Dict]:
        """
        Paginate through API results
        
        Args:
            endpoint: API endpoint
            params: Base parameters
            page_param: Parameter name for page number
            limit_param: Parameter name for page size
            max_pages: Maximum pages to fetch
            
        Returns:
            List of all results combined
        """
        all_results = []
        page = 1
        base_params = params.copy() if params else {}
        
        while page <= max_pages:
            request_params = base_params.copy()
            request_params[page_param] = page
            
            if limit_param not in request_params:
                request_params[limit_param] = 100  # Default page size
            
            response_data = self.make_api_request(endpoint, params=request_params)
            
            if not response_data:
                break
            
            # Handle different response structures
            if isinstance(response_data, list):
                results = response_data
            elif 'data' in response_data:
                results = response_data['data']
            elif 'results' in response_data:
                results = response_data['results']
            elif 'items' in response_data:
                results = response_data['items']
            else:
                results = [response_data]  # Single result
            
            if not results:
                break
            
            all_results.extend(results)
            
            # Check if there are more pages
            if len(results) < request_params.get(limit_param, 100):
                break  # Last page
            
            page += 1
        
        return all_results