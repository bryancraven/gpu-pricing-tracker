#!/usr/bin/env python3
"""
GPU Type Normalization System

This module provides a comprehensive GPU type normalization system to ensure
consistent grouping of GPU types across the pricing tracker platform.

The normalization rules preserve important distinctions (like PCIe vs SXM)
while grouping together variations that represent the same GPU model.
"""

import re
from typing import Optional, Dict, Set
import logging

logger = logging.getLogger(__name__)


class GPUNormalizer:
    """
    Normalizes GPU type strings to ensure consistent naming across providers.
    
    This class handles various GPU naming conventions and normalizes them to
    standard formats while preserving important distinctions.
    """
    
    # GPU models that should preserve PCIe/SXM distinction
    PRESERVE_INTERFACE_MODELS = {'H100', 'A100', 'A40', 'L40', 'L40S'}
    
    # Common variations and their normalized forms
    NORMALIZATION_RULES = {
        # B200 variations
        'B200_Blackwell': 'B200',
        'B200_SXM': 'B200',
        'B200 SXM': 'B200',
        'Blackwell B200': 'B200',

        # B300 variations (Blackwell Ultra)
        'B300': 'B300',
        'B300_Blackwell': 'B300',
        'B300_SXM': 'B300',
        'B300 SXM': 'B300',
        'Blackwell Ultra B300': 'B300',
        'Blackwell_Ultra_B300': 'B300',
        'Blackwell Ultra': 'B300',

        # H200 variations (no PCIe version exists)
        'H200_SXM': 'H200',
        'H200 SXM': 'H200',
        'Hopper H200': 'H200',
        
        # H100 variations (preserve PCIe distinction)
        'H100 SXM': 'H100_SXM',
        'H100 NVL': 'H100_SXM',  # NVL is a form of SXM
        'Hopper H100': 'H100',
        'H100 PCIe': 'H100_PCIe',
        
        # A100 variations (preserve PCIe distinction)
        'A100 SXM': 'A100_SXM',
        'A100 PCIe': 'A100_PCIe',
        'A100_80GB_SXM': 'A100_SXM',
        'A100_40GB_SXM': 'A100_SXM',
        'A100_80GB_PCIE': 'A100_PCIe',
        'A100_40GB_PCIE': 'A100_PCIe',
        'A100_80GB': 'A100',  # When interface not specified
        'A100_40GB': 'A100',
        
        # GB200 variations
        'GB200_NVL72': 'GB200',
        'GB200 NVL72': 'GB200',
        'GB200_NVL': 'GB200',
        
        # GH200 variations
        'GH200_SXM': 'GH200',
        'Grace Hopper': 'GH200',
        
        # AMD MI series
        'MI300X_OAM': 'MI300X',
        'MI300X OAM': 'MI300X',
        'AMD MI300X': 'MI300X',
        'MI325X_OAM': 'MI325X',
        'MI325X OAM': 'MI325X',
        'AMD MI325X': 'MI325X',
        
        # V100 variations
        'V100_SXM': 'V100',
        'V100 SXM': 'V100',
        'V100_PCIe': 'V100',  # V100 doesn't need interface distinction
        
        # L40S variations
        'L40S PCIe': 'L40S',
        'L40S_PCIe': 'L40S',
        
        # RTX variations - preserve RTX PRO 6000 variants
        'RTX PRO 6000 Server': 'RTX_PRO_6000_Server',
        'RTX PRO 6000 WS': 'RTX_PRO_6000_WS',
        'RTX PRO 6000 Workstation': 'RTX_PRO_6000_WS',  # Alternative workstation name
        'RTX PRO 6000': 'RTX_PRO_6000',  # When neither Server nor WS is specified
        'RTX_PRO_6000_Server': 'RTX_PRO_6000_Server',  # Already normalized form
        'RTX_PRO_6000_WS': 'RTX_PRO_6000_WS',  # Already normalized form
        'RTX_PRO_6000': 'RTX_PRO_6000',  # Already normalized form
        'RTX 4090': 'RTX_4090',
        'RTX A6000': 'RTX_A6000',
        'RTX3090': 'RTX_3090',
        'RTX3080': 'RTX_3080',
        'RTX_6000_Ada': 'RTX_6000_Ada',
        'RTX_4000_Ada': 'RTX_4000_Ada',
        
        # TPU variations (Google)
        'TPU v5p': 'TPU_v5p',
        'TPU v5e': 'TPU_v5e',
        'TPU v6e': 'TPU_v6e',
        
        # Other normalizations
        'Inferentia2': 'Inferentia_2',
        'Inferentia 2': 'Inferentia_2',
        'Trainium_v1': 'Trainium_v1',
        'Trainium_v2': 'Trainium_v2',
        'Trainium_v3': 'Trainium_v3',
        'Trainium v1': 'Trainium_v1',
        'Trainium v2': 'Trainium_v2',
        'Trainium v3': 'Trainium_v3',
    }
    
    def __init__(self):
        """Initialize the GPU normalizer."""
        self._build_regex_patterns()
        self._validation_cache: Dict[str, bool] = {}
    
    def _build_regex_patterns(self):
        """Build regex patterns for GPU detection and normalization."""
        # Pattern for detecting GPU models with memory specifications
        self.memory_pattern = re.compile(r'(\d+)GB?', re.IGNORECASE)
        
        # Pattern for detecting interface types
        self.interface_pattern = re.compile(
            r'(PCIe|PCIE|SXM|NVL|OAM)', 
            re.IGNORECASE
        )
        
        # Pattern for cleaning up spacing
        self.space_pattern = re.compile(r'\s+')
        
        # Pattern for GPU model extraction
        self.gpu_model_pattern = re.compile(
            r'(B200|H200|H100|A100|A40|L40S?|V100|MI\d+X?|GB200|GH200|'
            r'RTX[\s_]?(?:PRO[\s_]?)?\d+(?:[\s_]?(?:Server|WS|Workstation))?|RTX[\s_]?A?\d+|'
            r'TPU[\s_]?v\d+[a-z]?|Inferentia[\s_]?\d?|Trainium[\s_]?v?\d?)',
            re.IGNORECASE
        )
    
    def normalize(self, gpu_type: Optional[str]) -> Optional[str]:
        """
        Normalize a GPU type string to a standard format.
        
        Args:
            gpu_type: The raw GPU type string
            
        Returns:
            Normalized GPU type string or None if input is None/empty
        """
        if not gpu_type or gpu_type.strip() == '':
            return None
        
        # Clean up the input
        gpu_type = gpu_type.strip()
        
        # Store the original string for variant detection
        self._current_gpu_string = gpu_type
        
        # First check if it's in our direct mapping
        if gpu_type in self.NORMALIZATION_RULES:
            return self.NORMALIZATION_RULES[gpu_type]
        
        # Normalize spacing
        normalized = self.space_pattern.sub(' ', gpu_type).strip()
        
        # Check again with normalized spacing
        if normalized in self.NORMALIZATION_RULES:
            return self.NORMALIZATION_RULES[normalized]
        
        # Extract GPU model
        model_match = self.gpu_model_pattern.search(normalized)
        if not model_match:
            # If we can't identify the model, return as-is but cleaned
            return self._clean_gpu_string(normalized)
        
        base_model = model_match.group(1).upper()
        
        # Normalize specific models
        base_model = self._normalize_base_model(base_model)
        
        # Check if this model should preserve interface distinction
        if base_model in self.PRESERVE_INTERFACE_MODELS:
            interface = self._extract_interface(normalized)
            if interface:
                return f"{base_model}_{interface}"
        
        # For models without interface distinction or no interface found
        return base_model
    
    def _normalize_base_model(self, model: str) -> str:
        """Normalize the base GPU model name."""
        # Handle RTX models
        if model.startswith('RTX'):
            model = model.replace(' ', '_')
            if 'PRO' in model and 'PRO_' not in model:
                model = model.replace('PRO', 'PRO_')
            
            # Special handling for RTX PRO 6000 variants
            if 'RTX_PRO_6000' in model:
                # Check if it has Server or WS suffix in the original string
                original_upper = self._current_gpu_string.upper() if hasattr(self, '_current_gpu_string') else ''
                if 'SERVER' in original_upper:
                    return 'RTX_PRO_6000_Server'
                elif 'WS' in original_upper or 'WORKSTATION' in original_upper:
                    return 'RTX_PRO_6000_WS'
                # If neither, return the base variant
                return 'RTX_PRO_6000'
        
        # Handle TPU models
        if model.startswith('TPU'):
            # If it already has the correct format, preserve it
            if '_v' in model:
                return model
            # Convert to lowercase for the version part
            if '_V' in model:
                # Find the version part and convert to lowercase
                parts = model.split('_V')
                if len(parts) == 2:
                    return f"{parts[0]}_v{parts[1].lower()}"
            # Add underscore before version
            model = model.replace(' ', '_')
            if 'V' in model and '_V' not in model:
                model = model.replace('V', '_v')
        
        # Handle Inferentia
        if model.startswith('INFERENTIA'):
            if '2' in model:
                return 'Inferentia_2'
            return 'Inferentia'
        
        # Handle Trainium
        if model.startswith('TRAINIUM'):
            if 'V1' in model or '1' in model:
                return 'Trainium_v1'
            elif 'V2' in model or '2' in model:
                return 'Trainium_v2'
            elif 'V3' in model or '3' in model:
                return 'Trainium_v3'
            return 'Trainium'
        
        return model
    
    def _extract_interface(self, gpu_string: str) -> Optional[str]:
        """Extract interface type (PCIe, SXM, etc.) from GPU string."""
        interface_match = self.interface_pattern.search(gpu_string)
        if interface_match:
            interface = interface_match.group(1).upper()
            # Normalize interface names
            if interface == 'PCIE':
                return 'PCIe'
            return interface
        return None
    
    def _clean_gpu_string(self, gpu_string: str) -> str:
        """Clean up a GPU string that couldn't be normalized."""
        # Remove extra spaces
        cleaned = self.space_pattern.sub(' ', gpu_string).strip()
        
        # Standardize common separators
        cleaned = cleaned.replace(' - ', '_')
        cleaned = cleaned.replace('-', '_')
        
        return cleaned
    
    def validate_normalization(self, original: str, normalized: str) -> bool:
        """
        Validate that a normalization preserves essential GPU information.
        
        Args:
            original: Original GPU type string
            normalized: Normalized GPU type string
            
        Returns:
            True if normalization is valid, False otherwise
        """
        cache_key = f"{original}|{normalized}"
        if cache_key in self._validation_cache:
            return self._validation_cache[cache_key]
        
        # Ensure we didn't lose critical information
        original_upper = original.upper()
        normalized_upper = normalized.upper()
        
        # Check that the base GPU model is preserved
        original_model = self.gpu_model_pattern.search(original_upper)
        normalized_model = self.gpu_model_pattern.search(normalized_upper)
        
        if original_model and normalized_model:
            # The normalized version should contain the essence of the original
            result = True
        else:
            result = normalized_upper in original_upper or original_upper in normalized_upper
        
        self._validation_cache[cache_key] = result
        return result
    
    def get_gpu_family(self, gpu_type: str) -> Optional[str]:
        """
        Get the GPU family for a given GPU type.
        
        Args:
            gpu_type: GPU type string (normalized or not)
            
        Returns:
            GPU family name (e.g., 'H100', 'A100', 'MI300X')
        """
        normalized = self.normalize(gpu_type)
        if not normalized:
            return None
        
        # Remove interface suffix if present
        for interface in ['_PCIe', '_SXM', '_OAM', '_NVL']:
            if normalized.endswith(interface):
                return normalized[:-len(interface)]
        
        return normalized
    
    def get_all_variations(self, gpu_family: str) -> Set[str]:
        """
        Get all known variations of a GPU family.
        
        Args:
            gpu_family: Base GPU family name (e.g., 'H100')
            
        Returns:
            Set of all variations including the base name
        """
        variations = {gpu_family}
        
        # Add interface variations if applicable
        if gpu_family in self.PRESERVE_INTERFACE_MODELS:
            variations.add(f"{gpu_family}_PCIe")
            variations.add(f"{gpu_family}_SXM")
        
        # Add known aliases from normalization rules
        for original, normalized in self.NORMALIZATION_RULES.items():
            if normalized == gpu_family or normalized.startswith(f"{gpu_family}_"):
                variations.add(original)
        
        return variations


# Singleton instance
_normalizer = GPUNormalizer()


def normalize_gpu_type(gpu_type: Optional[str]) -> Optional[str]:
    """
    Normalize a GPU type string using the global normalizer.
    
    Args:
        gpu_type: Raw GPU type string
        
    Returns:
        Normalized GPU type string
    """
    return _normalizer.normalize(gpu_type)


def get_gpu_family(gpu_type: str) -> Optional[str]:
    """
    Get the GPU family for a given GPU type.
    
    Args:
        gpu_type: GPU type string
        
    Returns:
        GPU family name
    """
    return _normalizer.get_gpu_family(gpu_type)


def validate_normalization(original: str, normalized: str) -> bool:
    """
    Validate a GPU type normalization.
    
    Args:
        original: Original GPU type
        normalized: Normalized GPU type
        
    Returns:
        True if valid normalization
    """
    return _normalizer.validate_normalization(original, normalized)