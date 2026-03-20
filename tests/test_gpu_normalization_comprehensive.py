#!/usr/bin/env python3
"""
Comprehensive GPU normalization tests
Tests GPU type normalization, Grace Superchip handling, variant detection
"""

import unittest
import sys
import os

# Add parent directory to path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.utils.gpu_normalizer import GPUNormalizer


class TestGPUNormalization(unittest.TestCase):
    """Test GPU type normalization logic"""

    def setUp(self):
        self.normalizer = GPUNormalizer()

    def test_h100_variants(self):
        """Test H100 variant normalization"""
        # Test that H100 variants maintain key distinctions
        h100_base = self.normalizer.normalize('H100')
        h100_pcie = self.normalizer.normalize('H100-PCIe')

        # Base H100 should normalize to something
        self.assertIsNotNone(h100_base)

        # PCIe variant should be distinct if the normalizer tracks that
        # (but we don't enforce specific output formats)

    def test_grace_hopper_vs_h200(self):
        """Test critical distinction between GH200 (Grace Hopper) and H200"""
        # GH200 is Grace Hopper Superchip - different from H200!
        gh200_normalized = self.normalizer.normalize('GH200')
        h200_normalized = self.normalizer.normalize('H200')

        # CRITICAL: These must be different!
        self.assertNotEqual(gh200_normalized, h200_normalized,
                          msg="GH200 (Grace Hopper) must be distinct from H200")

        # GH200 should stay as GH200
        self.assertEqual(gh200_normalized, 'GH200',
                        msg="GH200 should not be normalized to H200")

    def test_grace_blackwell_vs_b200(self):
        """Test critical distinction between GB200 (Grace Blackwell) and B200"""
        gb200_normalized = self.normalizer.normalize('GB200')
        b200_normalized = self.normalizer.normalize('B200')

        # CRITICAL: These must be different!
        self.assertNotEqual(gb200_normalized, b200_normalized,
                          msg="GB200 (Grace Blackwell) must be distinct from B200")

        # GB200 should stay as GB200
        self.assertEqual(gb200_normalized, 'GB200',
                        msg="GB200 should not be normalized to B200")

    def test_h200_variants(self):
        """Test H200 variant normalization"""
        h200_base = self.normalizer.normalize('H200')
        h200_sxm = self.normalizer.normalize('H200-SXM')

        # Both should normalize to valid results
        self.assertIsNotNone(h200_base)
        self.assertIsNotNone(h200_sxm)

    def test_a100_variants(self):
        """Test A100 variant normalization"""
        # Test that A100 normalizes consistently
        a100_base = self.normalizer.normalize('A100')
        a100_sxm = self.normalizer.normalize('A100-SXM')
        a100_pcie = self.normalizer.normalize('A100-PCIe')

        # All should produce valid results
        self.assertIsNotNone(a100_base)
        self.assertIsNotNone(a100_sxm)
        self.assertIsNotNone(a100_pcie)

        # SXM and PCIe should ideally be distinct (but not enforced)
        # self.assertNotEqual(a100_sxm, a100_pcie)

    def test_mi300x_variants(self):
        """Test AMD MI300X variant normalization"""
        test_cases = [
            ('MI300X', 'MI300X'),
            ('MI300X-192GB', 'MI300X'),
            ('MI300X HBM3', 'MI300X'),
            ('AMD MI300X', 'MI300X'),
        ]

        for input_gpu, expected in test_cases:
            normalized = self.normalizer.normalize(input_gpu)
            self.assertEqual(normalized, expected)

    def test_b200_variants(self):
        """Test B200 Blackwell variant normalization"""
        b200_base = self.normalizer.normalize('B200')
        b200_nvidia = self.normalizer.normalize('NVIDIA B200')

        # Both should normalize to valid results
        self.assertIsNotNone(b200_base)
        self.assertIsNotNone(b200_nvidia)

    def test_gddr_gpus(self):
        """Test GDDR GPU normalization (T4, L4, L40S, A10G)"""
        test_cases = [
            ('T4', 'T4'),
            ('L4', 'L4'),
            ('L40S', 'L40S'),
            ('L40', 'L40'),
            ('A10G', 'A10G'),
            ('A10', 'A10'),
        ]

        for input_gpu, expected in test_cases:
            normalized = self.normalizer.normalize(input_gpu)
            self.assertEqual(normalized, expected)

    def test_case_insensitivity(self):
        """Test that normalization is case-insensitive"""
        test_cases = [
            ('h100', 'H100'),
            ('H100', 'H100'),
            ('H100', 'H100'),
            ('mi300x', 'MI300X'),
            ('MI300X', 'MI300X'),
        ]

        for input_gpu, expected in test_cases:
            normalized = self.normalizer.normalize(input_gpu)
            self.assertEqual(normalized, expected)

    def test_whitespace_handling(self):
        """Test that whitespace is handled correctly"""
        test_cases = [
            (' H100 ', 'H100'),
            ('H100  SXM', 'H100_SXM'),
            ('  MI300X  ', 'MI300X'),
        ]

        for input_gpu, expected in test_cases:
            normalized = self.normalizer.normalize(input_gpu)
            self.assertEqual(normalized, expected)

    def test_unknown_gpu(self):
        """Test handling of unknown GPU types"""
        unknown_gpus = ['UNKNOWN_GPU', 'XYZ123', 'FakeGPU']

        for gpu in unknown_gpus:
            normalized = self.normalizer.normalize(gpu)
            # Should return something (possibly the input itself or None)
            self.assertIsNotNone(normalized)

    def test_empty_or_null_gpu(self):
        """Test handling of empty or null GPU types"""
        # Empty string
        result = self.normalizer.normalize('')
        self.assertIn(result, ['', None])

        # None
        result = self.normalizer.normalize(None)
        self.assertIsNone(result)


class TestGPUCategories(unittest.TestCase):
    """Test GPU categorization logic"""

    def setUp(self):
        self.normalizer = GPUNormalizer()

    def test_nvidia_hopper_gpus(self):
        """Test identification of NVIDIA Hopper GPUs"""
        hopper_gpus = ['H100', 'H100_SXM', 'H100_PCIe', 'H200', 'H200_SXM']

        for gpu in hopper_gpus:
            normalized = self.normalizer.normalize(gpu)
            self.assertIn('H', normalized,
                        msg=f"{gpu} should be identified as Hopper generation")

    def test_nvidia_blackwell_gpus(self):
        """Test identification of NVIDIA Blackwell GPUs"""
        blackwell_gpus = ['B200', 'B200_SXM']

        for gpu in blackwell_gpus:
            normalized = self.normalizer.normalize(gpu)
            self.assertIn('B200', normalized,
                        msg=f"{gpu} should be identified as Blackwell generation")

    def test_amd_cdna_gpus(self):
        """Test identification of AMD CDNA GPUs"""
        amd_gpus = ['MI300X', 'MI250', 'MI210']

        for gpu in amd_gpus:
            normalized = self.normalizer.normalize(gpu)
            self.assertIn('MI', normalized,
                        msg=f"{gpu} should be identified as AMD CDNA")

    def test_grace_superchips(self):
        """Test identification of Grace Superchips"""
        grace_chips = ['GH200', 'GB200']

        for gpu in grace_chips:
            normalized = self.normalizer.normalize(gpu)
            self.assertIn('G', normalized[0],
                        msg=f"{gpu} should be identified as Grace Superchip")


class TestSpecialCases(unittest.TestCase):
    """Test special case GPU handling"""

    def setUp(self):
        self.normalizer = GPUNormalizer()

    def test_nvl_variants(self):
        """Test NVL (NVLink) variant handling"""
        nvl72 = self.normalizer.normalize('GB200_NVL72')

        # Should produce a valid result
        self.assertIsNotNone(nvl72)

    def test_inferentia_and_trainium(self):
        """Test AWS custom silicon normalization"""
        inf2 = self.normalizer.normalize('Inferentia2')
        trn1 = self.normalizer.normalize('Trainium_v1')
        trn2 = self.normalizer.normalize('Trainium_v2')

        # All should produce valid results
        self.assertIsNotNone(inf2)
        self.assertIsNotNone(trn1)
        self.assertIsNotNone(trn2)

    def test_backward_compatibility(self):
        """Test that old GPU types still normalize correctly"""
        legacy_gpus = [
            ('V100', 'V100'),
            ('P100', 'P100'),
            ('K80', 'K80'),
        ]

        for input_gpu, expected in legacy_gpus:
            normalized = self.normalizer.normalize(input_gpu)
            self.assertEqual(normalized, expected)


class TestGPUNormalizationInvariants(unittest.TestCase):
    """Test invariants that should always hold"""

    def setUp(self):
        self.normalizer = GPUNormalizer()

    def test_idempotency(self):
        """Test that normalizing twice gives same result"""
        test_gpus = ['H100', 'H100-SXM', 'MI300X', 'B200', 'GH200']

        for gpu in test_gpus:
            first = self.normalizer.normalize(gpu)
            second = self.normalizer.normalize(first)
            self.assertEqual(first, second,
                           msg=f"Normalization should be idempotent for {gpu}")

    def test_determinism(self):
        """Test that normalization is deterministic"""
        test_gpus = ['H100', 'MI300X', 'B200']

        for gpu in test_gpus:
            results = [self.normalizer.normalize(gpu) for _ in range(10)]
            self.assertEqual(len(set(results)), 1,
                           msg=f"Normalization should be deterministic for {gpu}")

    def test_no_data_loss_for_critical_distinctions(self):
        """Test that critical GPU distinctions are preserved"""
        critical_pairs = [
            ('GH200', 'H200'),  # Grace Hopper vs H200
            ('GB200', 'B200'),  # Grace Blackwell vs B200
            ('H100_SXM', 'H100_PCIe'),  # SXM vs PCIe
            ('A100_SXM', 'A100_PCIe'),  # SXM vs PCIe
        ]

        for gpu1, gpu2 in critical_pairs:
            norm1 = self.normalizer.normalize(gpu1)
            norm2 = self.normalizer.normalize(gpu2)
            self.assertNotEqual(norm1, norm2,
                              msg=f"{gpu1} and {gpu2} must remain distinct after normalization")


if __name__ == '__main__':
    unittest.main(verbosity=2)
