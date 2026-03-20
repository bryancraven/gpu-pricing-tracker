#!/usr/bin/env python3
"""
VCR configuration for recording and replaying HTTP responses
This allows testing with real API data without hitting live endpoints
"""

try:
    import vcr
    VCR_AVAILABLE = True
except ImportError:
    # Create a mock vcr for when the module isn't available
    VCR_AVAILABLE = False
    class MockVCR:
        def __init__(self, *args, **kwargs):
            pass

        def use_cassette(self, *args, **kwargs):
            def decorator(func):
                return func
            return decorator

    class MockVCRModule:
        def VCR(self, *args, **kwargs):
            return MockVCR()

    vcr = MockVCRModule()
import os
from pathlib import Path

# Ensure cassette directory exists
CASSETTE_DIR = Path(__file__).parent / 'cassettes'
CASSETTE_DIR.mkdir(exist_ok=True)

def get_vcr():
    """
    Configure VCR for recording/replaying HTTP responses

    Returns:
        vcr.VCR instance configured for the project
    """
    # Determine record mode from environment
    record_mode = os.environ.get('VCR_RECORD_MODE', 'once')

    # Create VCR instance with project settings
    my_vcr = vcr.VCR(
        cassette_library_dir=str(CASSETTE_DIR),
        record_mode=record_mode,
        match_on=['uri', 'method', 'body'],
        filter_headers=[
            'authorization',
            'x-api-key',
            'api-key',
            'cookie',
            'user-agent',
            'accept-encoding'
        ],
        filter_post_data_parameters=['api_key', 'secret', 'password', 'token'],
        filter_query_parameters=['api_key', 'access_token'],
        decode_compressed_response=True,
        before_record_response=sanitize_response,
        serializer='yaml'
    )

    return my_vcr

def sanitize_response(response):
    """
    Sanitize sensitive data from responses before recording

    Args:
        response: VCR response object

    Returns:
        Sanitized response
    """
    # Remove sensitive headers from response
    sensitive_headers = ['set-cookie', 'x-api-key', 'authorization']
    for header in sensitive_headers:
        response['headers'].pop(header, None)
        response['headers'].pop(header.title(), None)

    return response

def use_cassette(cassette_name):
    """
    Decorator to use a specific cassette for a test

    Args:
        cassette_name: Name of the cassette file (without extension)

    Returns:
        VCR decorator or passthrough if VCR not available
    """
    if not VCR_AVAILABLE:
        # Return a passthrough decorator when VCR is not available
        def decorator(func):
            return func
        return decorator

    vcr_instance = get_vcr()
    cassette_path = f'{cassette_name}.yaml'
    return vcr_instance.use_cassette(cassette_path)

def clear_cassettes():
    """Clear all recorded cassettes (use with caution)"""
    import shutil
    if CASSETTE_DIR.exists():
        shutil.rmtree(CASSETTE_DIR)
        CASSETTE_DIR.mkdir(exist_ok=True)
        print(f"Cleared all cassettes from {CASSETTE_DIR}")

def get_cassette_age(cassette_name):
    """
    Get the age of a cassette file in days

    Args:
        cassette_name: Name of the cassette file

    Returns:
        Age in days or None if not found
    """
    from datetime import datetime

    cassette_path = CASSETTE_DIR / f'{cassette_name}.yaml'
    if cassette_path.exists():
        mtime = cassette_path.stat().st_mtime
        age = datetime.now() - datetime.fromtimestamp(mtime)
        return age.days
    return None

def list_cassettes():
    """List all recorded cassettes with their sizes and ages"""
    from datetime import datetime

    cassettes = []
    for cassette_file in CASSETTE_DIR.glob('*.yaml'):
        size = cassette_file.stat().st_size / 1024  # Size in KB
        mtime = cassette_file.stat().st_mtime
        age = datetime.now() - datetime.fromtimestamp(mtime)

        cassettes.append({
            'name': cassette_file.stem,
            'size_kb': round(size, 2),
            'age_days': age.days,
            'path': str(cassette_file)
        })

    return sorted(cassettes, key=lambda x: x['age_days'])

# Export commonly used functions
__all__ = ['get_vcr', 'use_cassette', 'clear_cassettes', 'get_cassette_age', 'list_cassettes', 'CASSETTE_DIR']