#!/usr/bin/env python3
"""
Robust collection utilities for GPU pricing collectors
Provides retry logic, error handling, and resilient collection patterns
"""

import asyncio
import logging
import time
import traceback
from functools import wraps
from typing import List, Dict, Any, Optional, Callable, Union
import requests
from requests.exceptions import RequestException, Timeout, ConnectionError


class CollectionError(Exception):
    """Base exception for collection errors"""
    pass


class RetryableError(CollectionError):
    """Error that should trigger a retry"""
    pass


class PermanentError(CollectionError):
    """Error that should not trigger a retry"""
    pass


def with_retry(
    max_attempts: int = 3,
    delay: float = 1.0,
    backoff_factor: float = 2.0,
    retryable_exceptions: tuple = (RequestException, ConnectionError, Timeout, RetryableError)
):
    """
    Decorator to add retry logic to functions
    
    Args:
        max_attempts: Maximum number of attempts
        delay: Initial delay between attempts (seconds)
        backoff_factor: Multiplier for delay on each retry
        retryable_exceptions: Exceptions that should trigger a retry
    """
    def decorator(func):
        @wraps(func)
        def wrapper(*args, **kwargs):
            last_exception = None
            current_delay = delay
            
            for attempt in range(max_attempts):
                try:
                    return func(*args, **kwargs)
                except PermanentError:
                    # Don't retry permanent errors
                    raise
                except retryable_exceptions as e:
                    last_exception = e
                    logger = logging.getLogger(func.__module__)
                    
                    if attempt < max_attempts - 1:
                        logger.warning(
                            f"Attempt {attempt + 1}/{max_attempts} failed for {func.__name__}: {e}. "
                            f"Retrying in {current_delay:.1f}s..."
                        )
                        time.sleep(current_delay)
                        current_delay *= backoff_factor
                    else:
                        logger.error(
                            f"All {max_attempts} attempts failed for {func.__name__}: {e}"
                        )
                except Exception as e:
                    # Log unexpected errors but don't retry
                    logger = logging.getLogger(func.__module__)
                    logger.error(f"Unexpected error in {func.__name__}: {e}")
                    raise
            
            # If we get here, all retries failed
            raise RetryableError(f"Function {func.__name__} failed after {max_attempts} attempts") from last_exception
        
        return wrapper
    return decorator


def with_async_retry(
    max_attempts: int = 3,
    delay: float = 1.0,
    backoff_factor: float = 2.0,
    retryable_exceptions: tuple = (RequestException, ConnectionError, Timeout, RetryableError)
):
    """
    Async version of retry decorator
    """
    def decorator(func):
        @wraps(func)
        async def wrapper(*args, **kwargs):
            last_exception = None
            current_delay = delay
            
            for attempt in range(max_attempts):
                try:
                    return await func(*args, **kwargs)
                except PermanentError:
                    # Don't retry permanent errors
                    raise
                except retryable_exceptions as e:
                    last_exception = e
                    logger = logging.getLogger(func.__module__)
                    
                    if attempt < max_attempts - 1:
                        logger.warning(
                            f"Async attempt {attempt + 1}/{max_attempts} failed for {func.__name__}: {e}. "
                            f"Retrying in {current_delay:.1f}s..."
                        )
                        await asyncio.sleep(current_delay)
                        current_delay *= backoff_factor
                    else:
                        logger.error(
                            f"All {max_attempts} async attempts failed for {func.__name__}: {e}"
                        )
                except Exception as e:
                    # Log unexpected errors but don't retry
                    logger = logging.getLogger(func.__module__)
                    logger.error(f"Unexpected async error in {func.__name__}: {e}")
                    raise
            
            # If we get here, all retries failed
            raise RetryableError(f"Async function {func.__name__} failed after {max_attempts} attempts") from last_exception
        
        return wrapper
    return decorator


class RobustHTTPClient:
    """
    HTTP client with built-in retry logic and error handling
    """
    
    def __init__(
        self,
        timeout: int = 30,
        max_retries: int = 3,
        retry_delay: float = 1.0,
        backoff_factor: float = 2.0
    ):
        self.timeout = timeout
        self.max_retries = max_retries
        self.retry_delay = retry_delay
        self.backoff_factor = backoff_factor
        self.logger = logging.getLogger(__name__)
        
        # Create session with proper configuration
        self.session = requests.Session()
        self.session.headers.update({
            'User-Agent': 'Mozilla/5.0 (X11; Linux aarch64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
            'Accept': 'application/json, text/html, */*',
            'Accept-Language': 'en-US,en;q=0.9',
            'Accept-Encoding': 'gzip, deflate, br',
            'Connection': 'keep-alive',
            'Upgrade-Insecure-Requests': '1'
        })
    
    @with_retry(max_attempts=3, delay=1.0, backoff_factor=2.0)
    def get(self, url: str, **kwargs) -> requests.Response:
        """
        Robust GET request with retry logic
        """
        try:
            kwargs.setdefault('timeout', self.timeout)
            response = self.session.get(url, **kwargs)
            
            # Check for rate limiting
            if response.status_code == 429:
                retry_after = response.headers.get('Retry-After', '60')
                try:
                    delay = int(retry_after)
                except ValueError:
                    delay = 60
                
                self.logger.warning(f"Rate limited by {url}. Waiting {delay}s...")
                time.sleep(delay)
                raise RetryableError(f"Rate limited, retrying after {delay}s")
            
            # Check for temporary server errors
            if response.status_code >= 500:
                raise RetryableError(f"Server error {response.status_code} from {url}")
            
            # Check for client errors that shouldn't be retried
            if response.status_code >= 400:
                raise PermanentError(f"Client error {response.status_code} from {url}: {response.text[:200]}")
            
            response.raise_for_status()
            return response
            
        except (ConnectionError, Timeout) as e:
            raise RetryableError(f"Network error for {url}: {e}")
        except RequestException as e:
            if hasattr(e, 'response') and e.response and e.response.status_code >= 400:
                if e.response.status_code >= 500:
                    raise RetryableError(f"Server error {e.response.status_code} for {url}")
                else:
                    raise PermanentError(f"Client error {e.response.status_code} for {url}")
            raise RetryableError(f"Request error for {url}: {e}")
    
    @with_retry(max_attempts=3, delay=1.0, backoff_factor=2.0)
    def post(self, url: str, **kwargs) -> requests.Response:
        """
        Robust POST request with retry logic
        """
        try:
            kwargs.setdefault('timeout', self.timeout)
            response = self.session.post(url, **kwargs)
            
            # Similar error handling as GET
            if response.status_code == 429:
                retry_after = response.headers.get('Retry-After', '60')
                try:
                    delay = int(retry_after)
                except ValueError:
                    delay = 60
                
                self.logger.warning(f"Rate limited by {url}. Waiting {delay}s...")
                time.sleep(delay)
                raise RetryableError(f"Rate limited, retrying after {delay}s")
            
            if response.status_code >= 500:
                raise RetryableError(f"Server error {response.status_code} from {url}")
            
            if response.status_code >= 400:
                raise PermanentError(f"Client error {response.status_code} from {url}: {response.text[:200]}")
            
            response.raise_for_status()
            return response
            
        except (ConnectionError, Timeout) as e:
            raise RetryableError(f"Network error for {url}: {e}")
        except RequestException as e:
            if hasattr(e, 'response') and e.response and e.response.status_code >= 400:
                if e.response.status_code >= 500:
                    raise RetryableError(f"Server error {e.response.status_code} for {url}")
                else:
                    raise PermanentError(f"Client error {e.response.status_code} for {url}")
            raise RetryableError(f"Request error for {url}: {e}")


class CollectionManager:
    """
    Manager for robust data collection from multiple sources
    """
    
    def __init__(self, provider_name: str):
        self.provider_name = provider_name
        self.logger = logging.getLogger(f"{__name__}.{provider_name}")
        self.http_client = RobustHTTPClient()
        self.collected_records = []
        self.errors = []
    
    def collect_from_sources(
        self,
        sources: List[Dict[str, Any]],
        max_concurrent: int = 3
    ) -> List[Dict[str, Any]]:
        """
        Collect data from multiple sources with controlled concurrency
        
        Args:
            sources: List of source configurations
            max_concurrent: Maximum concurrent collection operations
        
        Returns:
            List of collected records
        """
        all_records = []
        
        for source in sources:
            try:
                source_records = self._collect_from_source(source)
                all_records.extend(source_records)
                self.logger.info(f"Collected {len(source_records)} records from {source.get('name', 'unknown')}")
            except Exception as e:
                error_info = {
                    'source': source.get('name', 'unknown'),
                    'error': str(e),
                    'traceback': traceback.format_exc()
                }
                self.errors.append(error_info)
                self.logger.error(f"Failed to collect from {source.get('name', 'unknown')}: {e}")
        
        self.logger.info(f"Total collected: {len(all_records)} records from {len(sources)} sources")
        return all_records
    
    def _collect_from_source(self, source: Dict[str, Any]) -> List[Dict[str, Any]]:
        """
        Collect from a single source with error handling
        """
        source_type = source.get('type', 'unknown')
        
        if source_type == 'api':
            return self._collect_from_api(source)
        elif source_type == 'web':
            return self._collect_from_web(source)
        else:
            raise PermanentError(f"Unknown source type: {source_type}")
    
    def _collect_from_api(self, source: Dict[str, Any]) -> List[Dict[str, Any]]:
        """
        Collect from API source
        """
        url = source['url']
        method = source.get('method', 'GET').upper()
        headers = source.get('headers', {})
        params = source.get('params', {})
        
        try:
            if method == 'GET':
                response = self.http_client.get(url, headers=headers, params=params)
            elif method == 'POST':
                response = self.http_client.post(url, headers=headers, json=params)
            else:
                raise PermanentError(f"Unsupported HTTP method: {method}")
            
            data = response.json()
            
            # Apply source-specific data processing
            processor = source.get('processor')
            if processor and callable(processor):
                return processor(data)
            
            return []
            
        except (ValueError, KeyError) as e:
            raise PermanentError(f"Data processing error for {url}: {e}")
    
    def _collect_from_web(self, source: Dict[str, Any]) -> List[Dict[str, Any]]:
        """
        Collect from web scraping source
        """
        # This would integrate with the existing web scraper
        # For now, return empty list
        return []
    
    def get_collection_summary(self) -> Dict[str, Any]:
        """
        Get summary of collection results
        """
        return {
            'provider': self.provider_name,
            'total_records': len(self.collected_records),
            'total_errors': len(self.errors),
            'errors': self.errors,
            'success_rate': len(self.collected_records) / (len(self.collected_records) + len(self.errors)) if (len(self.collected_records) + len(self.errors)) > 0 else 0
        }


def safe_extract_number(value: Any, default: float = 0.0) -> float:
    """
    Safely extract a numeric value from various input types
    """
    if value is None:
        return default
    
    if isinstance(value, (int, float)):
        return float(value)
    
    if isinstance(value, str):
        # Remove common currency symbols and formatting
        cleaned = value.replace('$', '').replace(',', '').replace('€', '').replace('£', '').strip()
        
        try:
            return float(cleaned)
        except ValueError:
            # Try to extract first number from string
            import re
            numbers = re.findall(r'[\d.]+', cleaned)
            if numbers:
                try:
                    return float(numbers[0])
                except ValueError:
                    pass
    
    return default


def safe_extract_string(value: Any, default: str = "") -> str:
    """
    Safely extract a string value from various input types
    """
    if value is None:
        return default
    
    if isinstance(value, str):
        return value.strip()
    
    return str(value).strip()


def validate_pricing_record(record: Dict[str, Any]) -> bool:
    """
    Validate that a pricing record has the minimum required fields
    """
    required_fields = ['provider', 'instance_type', 'price']
    
    for field in required_fields:
        if field not in record or not record[field]:
            return False
    
    # Validate price is positive
    try:
        price = float(record['price'])
        if price <= 0:
            return False
    except (ValueError, TypeError):
        return False
    
    return True