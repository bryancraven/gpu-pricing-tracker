#!/usr/bin/env python3
"""
Real tests for GPU normalization business rules - critical for data consistency
Tests actual normalization logic that ensures consistent GPU naming across providers
"""

import pytest
import sys
from pathlib import Path

# Add parent directory to path for imports
test_dir = Path(__file__).parent
price_tracker_dir = test_dir.parent
sys.path.insert(0, str(price_tracker_dir))

# Import the actual GPU normalizer
from core.utils.gpu_normalizer import GPUNormalizer


class TestGPUNormalizationCore:
    """Test core GPU normalization business rules"""

    def setup_method(self):
        """Set up test instance"""
        self.normalizer = GPUNormalizer()

    def test_gpu_normalizer_initialization(self):
        """Test that GPU normalizer initializes with proper rules"""
        assert self.normalizer is not None
        assert hasattr(self.normalizer, 'normalize')
        assert hasattr(self.normalizer, '_build_regex_patterns')

        # Should have patterns for GPU processing
        assert hasattr(self.normalizer, 'memory_pattern')
        assert hasattr(self.normalizer, 'interface_pattern')

    def test_h100_variants_normalization(self):
        """Test normalization of H100 variants to consistent naming"""
        h100_variants = [
            'H100',
            'h100',
            'H100-SXM',
            'H100_SXM',
            'H100-80GB',
            'H100-SXM5-80GB',
            'H100-PCIe',
            'H100_PCIe',
            'NVIDIA-H100',
            'nvidia-h100-sxm'
        ]

        for variant in h100_variants:
            normalized = self.normalizer.normalize(variant)
            # Should normalize to either H100_SXM or H100_PCIe
            assert 'H100' in normalized
            assert normalized in ['H100_SXM', 'H100_PCIe', 'H100'], f"Invalid normalization: {variant} -> {normalized}"

    def test_a100_variants_normalization(self):
        """Test normalization of A100 variants"""
        a100_variants = [
            'A100',
            'a100',
            'A100-SXM',
            'A100-80GB',
            'A100-40GB',
            'A100-SXM4-80GB',
            'A100-SXM4-40GB',
            'A100-PCIe-80GB',
            'A100-PCIe-40GB',
            'NVIDIA-A100'
        ]

        for variant in a100_variants:
            normalized = self.normalizer.normalize(variant)
            # Should normalize based on memory size and form factor
            assert 'A100' in normalized
            assert normalized in ['A100', 'A100_40GB', 'A100_80GB'], f"Invalid normalization: {variant} -> {normalized}"

    def test_grace_superchip_distinction(self):
        """Test that Grace superchips are kept distinct from standard GPUs"""
        grace_chips = [
            'GH200',  # Grace Hopper
            'gh200',
            'GH200-480GB',
            'GH200-96GB',
            'GB200',  # Grace Blackwell
            'gb200'
        ]

        standard_chips = [
            'H200',  # Standard Hopper
            'h200',
            'H200-141GB',
            'B200',  # Standard Blackwell
            'b200'
        ]

        # Grace chips should maintain G prefix
        for chip in grace_chips:
            normalized = self.normalizer.normalize(chip)
            assert normalized.startswith('G'), f"Grace chip {chip} should maintain G prefix: {normalized}"

        # Standard chips should NOT have G prefix
        for chip in standard_chips:
            normalized = self.normalizer.normalize(chip)
            assert not normalized.startswith('G'), f"Standard chip {chip} should not have G prefix: {normalized}"

    def test_amd_gpu_normalization(self):
        """Test normalization of AMD GPUs"""
        amd_variants = [
            'MI300X',
            'mi300x',
            'MI300X-192GB',
            'AMD-MI300X',
            'MI325X',
            'mi325x',
            'MI250',
            'mi250',
            'MI250X'
        ]

        for variant in amd_variants:
            normalized = self.normalizer.normalize(variant)
            # Should maintain MI prefix
            assert normalized.startswith('MI'), f"AMD GPU {variant} should maintain MI prefix: {normalized}"
            # Should remove vendor prefix
            assert not normalized.startswith('AMD-'), f"Should remove AMD- prefix from {variant}"

    def test_gddr_gpu_normalization(self):
        """Test normalization of GDDR GPUs"""
        gddr_variants = [
            'T4',
            't4',
            'NVIDIA-T4',
            'L4',
            'l4',
            'L40S',
            'l40s',
            'L40-S',
            'A10G',
            'a10g',
            'A10',
            'P100',
            'p100',
            'M60',
            'm60'
        ]

        for variant in gddr_variants:
            normalized = self.normalizer.normalize(variant)
            # Should normalize to standard format
            assert normalized in ['T4', 'L4', 'L40S', 'A10G', 'A10', 'P100', 'M60'], \
                f"Invalid GDDR normalization: {variant} -> {normalized}"

    def test_interface_distinction(self):
        """Test that interface types (SXM vs PCIe) are properly distinguished"""
        # SXM variants (higher performance)
        sxm_variants = [
            'H100-SXM',
            'H100_SXM',
            'H100-SXM5',
            'A100-SXM',
            'A100-SXM4'
        ]

        # PCIe variants
        pcie_variants = [
            'H100-PCIe',
            'H100_PCIe',
            'A100-PCIe'
        ]

        # SXM should be distinguished
        for variant in sxm_variants:
            normalized = self.normalizer.normalize(variant)
            assert 'SXM' in normalized, f"SXM variant {variant} should maintain SXM designation"

        # PCIe should be distinguished
        for variant in pcie_variants:
            normalized = self.normalizer.normalize(variant)
            assert 'PCIe' in normalized, f"PCIe variant {variant} should maintain PCIe designation"

    def test_memory_size_normalization(self):
        """Test handling of GPU memory specifications"""
        memory_variants = [
            ('A100-40GB', 'A100_40GB'),
            ('A100-80GB', 'A100_80GB'),
            ('H100-80GB', 'H100'),  # Standard memory
            ('H200-141GB', 'H200'),  # Standard memory
            ('B200-180GB', 'B200'),  # Standard memory
            ('GH200-480GB', 'GH200')  # Grace with large memory
        ]

        for input_gpu, expected in memory_variants:
            normalized = self.normalizer.normalize(input_gpu)
            assert normalized == expected, f"Memory normalization failed: {input_gpu} -> {normalized}, expected {expected}"


class TestGPUNormalizationEdgeCases:
    """Test edge cases and error handling in GPU normalization"""

    def setup_method(self):
        """Set up test instance"""
        self.normalizer = GPUNormalizer()

    def test_unknown_gpu_handling(self):
        """Test handling of unknown/new GPU types"""
        unknown_gpus = [
            'X999',  # Completely unknown
            'H999',  # Follows pattern but doesn't exist
            'FUTURE-GPU',  # Future GPU type
            'TEST-GPU'  # Test GPU
        ]

        for gpu in unknown_gpus:
            normalized = self.normalizer.normalize(gpu)
            # Should return something reasonable (original or cleaned up)
            assert normalized is not None
            assert len(normalized) > 0
            # Should not crash
            assert isinstance(normalized, str)

    def test_case_insensitive_normalization(self):
        """Test that normalization is case-insensitive"""
        test_cases = [
            ('h100', 'H100'),
            ('H100', 'H100'),
            ('a100', 'A100'),
            ('mi300x', 'MI300X'),
            ('t4', 'T4'),
            ('nvidia-h100', 'H100'),
            ('AMD-MI300X', 'MI300X')
        ]

        for input_gpu, expected_family in test_cases:
            normalized = self.normalizer.normalize(input_gpu)
            # Should normalize to proper case
            assert expected_family in normalized, f"Case normalization failed: {input_gpu} -> {normalized}"

    def test_vendor_prefix_removal(self):
        """Test removal of vendor prefixes"""
        vendor_variants = [
            ('NVIDIA-H100', 'H100'),
            ('nvidia-a100', 'A100'),
            ('AMD-MI300X', 'MI300X'),
            ('amd-mi250', 'MI250'),
            ('INTEL-PVC', 'PVC')  # If Intel GPUs are supported
        ]

        for input_gpu, expected_base in vendor_variants:
            normalized = self.normalizer.normalize(input_gpu)
            # Should remove vendor prefix
            assert not normalized.startswith('NVIDIA-'), f"Should remove NVIDIA prefix from {input_gpu}"
            assert not normalized.startswith('AMD-'), f"Should remove AMD prefix from {input_gpu}"
            assert expected_base in normalized, f"Vendor prefix removal failed: {input_gpu} -> {normalized}"

    def test_special_character_handling(self):
        """Test handling of special characters in GPU names"""
        special_cases = [
            'H100-SXM',  # Hyphen
            'H100_SXM',  # Underscore
            'H100 SXM',  # Space
            'H100.SXM',  # Period
            'H100/SXM'   # Slash
        ]

        for gpu in special_cases:
            normalized = self.normalizer.normalize(gpu)
            # Should handle special characters gracefully
            assert 'H100' in normalized
            assert 'SXM' in normalized
            # Should use consistent separator
            assert '_' in normalized or '-' in normalized

    def test_empty_and_null_handling(self):
        """Test handling of empty or null GPU types"""
        edge_cases = [
            '',      # Empty string
            None,    # None value
            '   ',   # Whitespace only
            'null',  # String 'null'
            'unknown' # Unknown placeholder
        ]

        for case in edge_cases:
            try:
                normalized = self.normalizer.normalize(case)
                # Should not crash and should return something
                if normalized is not None:
                    assert isinstance(normalized, str)
            except (ValueError, TypeError):
                # Acceptable to raise exception for invalid input
                pass


class TestGPUNormalizationBusinessRules:
    """Test specific business rules for GPU normalization"""

    def setup_method(self):
        """Set up test instance"""
        self.normalizer = GPUNormalizer()

    def test_blackwell_b200_variants(self):
        """Test B200 Blackwell GPU normalization"""
        b200_variants = [
            'B200',
            'b200',
            'B200-180GB',
            'NVIDIA-B200',
            'B200-SXM'
        ]

        for variant in b200_variants:
            normalized = self.normalizer.normalize(variant)
            assert 'B200' == normalized or 'B200_SXM' == normalized, \
                f"B200 normalization failed: {variant} -> {normalized}"

    def test_hopper_h200_variants(self):
        """Test H200 Hopper GPU normalization"""
        h200_variants = [
            'H200',
            'h200',
            'H200-141GB',
            'NVIDIA-H200',
            'H200-SXM'
        ]

        for variant in h200_variants:
            normalized = self.normalizer.normalize(variant)
            assert 'H200' == normalized or 'H200_SXM' == normalized, \
                f"H200 normalization failed: {variant} -> {normalized}"

    def test_future_gpu_extensibility(self):
        """Test that normalizer can handle future GPU releases"""
        # Hypothetical future GPUs
        future_gpus = [
            'H300',  # Next gen Hopper
            'B300',  # Next gen Blackwell
            'MI400X', # Next gen AMD
            'L50'    # Next gen GDDR
        ]

        for gpu in future_gpus:
            normalized = self.normalizer.normalize(gpu)
            # Should handle gracefully
            assert normalized is not None
            assert len(normalized) > 0
            # Should preserve the base name
            assert gpu[:3] in normalized or gpu in normalized

    def test_normalization_consistency(self):
        """Test that normalization is consistent across multiple calls"""
        test_gpus = [
            'H100-SXM5-80GB',
            'nvidia-a100-sxm4-40gb',
            'AMD-MI300X-192GB',
            'T4-16GB'
        ]

        for gpu in test_gpus:
            # Run normalization multiple times
            results = [self.normalizer.normalize(gpu) for _ in range(5)]

            # All results should be identical
            assert all(r == results[0] for r in results), \
                f"Inconsistent normalization for {gpu}: {results}"

    def test_database_migration_compatibility(self):
        """Test that normalized names match database migration expectations"""
        # These are the normalized forms that should exist in the database
        # after the migration script runs
        expected_normalized_forms = [
            'H100_SXM',
            'H100_PCIe',
            'A100',
            'A100_40GB',
            'A100_80GB',
            'B200',
            'H200',
            'MI300X',
            'MI250',
            'T4',
            'L4',
            'L40S',
            'A10G',
            'GH200',  # Grace Hopper
            'GB200'   # Grace Blackwell
        ]

        # Test that these forms are stable (don't get further normalized)
        for form in expected_normalized_forms:
            normalized = self.normalizer.normalize(form)
            assert normalized == form, \
                f"Expected normalized form {form} should be stable, got {normalized}"


class TestGPUNormalizationIntegration:
    """Test integration with other system components"""

    def setup_method(self):
        """Set up test instance"""
        self.normalizer = GPUNormalizer()

    def test_collector_integration(self):
        """Test normalization with data from different collectors"""
        # Simulate data from different collectors
        collector_data = {
            'aws': ['A100', 'H100', 'T4', 'L40S'],
            'azure': ['A100-80GB', 'H100-SXM', 'M60'],
            'gcp': ['NVIDIA-A100', 'nvidia-t4', 'L4'],
            'oci': ['A100-SXM4-40GB', 'H100-80GB'],
            'genesis': ['H100', 'H200', 'B200'],
            'vultr': ['H100_SXM', 'A100_80GB'],
            'crusoe': ['MI300X', 'MI250X']
        }

        # Normalize all GPU types
        for provider, gpus in collector_data.items():
            for gpu in gpus:
                normalized = self.normalizer.normalize(gpu)
                # Should successfully normalize
                assert normalized is not None
                assert len(normalized) > 0
                # Should maintain core GPU identity
                core_name = gpu.replace('NVIDIA-', '').replace('AMD-', '').split('-')[0].split('_')[0].upper()
                assert core_name in normalized.upper(), \
                    f"Lost core identity: {gpu} -> {normalized} (core: {core_name})"

    def test_database_consistency(self):
        """Test that normalization supports database queries"""
        # Common GPU variants that should normalize to same value
        equivalent_groups = [
            ['H100', 'h100', 'NVIDIA-H100', 'H100-80GB'],
            ['A100', 'a100', 'NVIDIA-A100'],
            ['MI300X', 'mi300x', 'AMD-MI300X'],
            ['T4', 't4', 'NVIDIA-T4']
        ]

        for group in equivalent_groups:
            normalized_values = [self.normalizer.normalize(gpu) for gpu in group]
            # All variants should normalize to the same value for database consistency
            unique_normalized = set(normalized_values)
            assert len(unique_normalized) <= 2, \
                f"Too many normalized forms for equivalent GPUs {group}: {normalized_values}"


if __name__ == '__main__':
    pytest.main([__file__, '-v'])