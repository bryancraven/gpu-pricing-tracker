#!/usr/bin/env python3
"""
Enhanced GPU Detection Utilities
Advanced detection for cutting-edge GPU types including Blackwell, MI325X, Grace architectures
"""

import re
import logging
from typing import Dict, List, Set, Optional, Tuple
from dataclasses import dataclass

logger = logging.getLogger(__name__)

@dataclass
class GPUDetectionResult:
    """Result of GPU detection with confidence scoring"""
    gpu_type: str
    gpu_count: Optional[int]
    gpu_memory: Optional[str]
    confidence: float
    detection_method: str
    raw_text: str

class CuttingEdgeGPUDetector:
    """
    Advanced GPU detection for next-generation datacenter GPUs
    Focuses on detecting latest GPU architectures as they become available
    """
    
    def __init__(self):
        # Cutting-edge GPU patterns (priority detection)
        self.cutting_edge_patterns = {
            # Blackwell Series (B200, B100)
            'B200_SXM': {
                'patterns': [
                    r'B200\s*SXM',
                    r'NVIDIA\s+B200',
                    r'Blackwell\s+B200',
                    r'HGX\s+B200',
                    r'B200x\d+x\d+',  # Baseten pattern
                ],
                'memory': '192GB',
                'architecture': 'Blackwell',
                'priority': 10  # Highest priority for newest GPU
            },
            
            'B100_SXM': {
                'patterns': [
                    r'B100\s*SXM',
                    r'NVIDIA\s+B100',
                    r'Blackwell\s+B100',
                    r'HGX\s+B100'
                ],
                'memory': '128GB',
                'architecture': 'Blackwell',
                'priority': 10
            },
            
            # AMD MI325X (Latest AMD)
            'MI325X': {
                'patterns': [
                    r'MI325X',
                    r'MI\s*325X',
                    r'AMD\s+MI325X',
                    r'Instinct\s+MI325X'
                ],
                'memory': '256GB',  # Massive memory for latest AMD
                'architecture': 'CDNA3+',
                'priority': 10
            },
            
            # Grace Blackwell (GB200)
            'GB200_NVL72': {
                'patterns': [
                    r'GB200\s*NVL72',
                    r'Grace\s+Blackwell\s+GB200',
                    r'NVIDIA\s+GB200',
                    r'GB200\s+NVL\s*72'
                ],
                'memory': '192GB',  # Per GPU in Grace Blackwell
                'architecture': 'Grace Blackwell',
                'priority': 10
            },
            
            # Grace Hopper (GH200)
            'GH200': {
                'patterns': [
                    r'GH200',
                    r'Grace\s+Hopper',
                    r'NVIDIA\s+GH200',
                    r'GH200\s+Superchip'
                ],
                'memory': '144GB',
                'architecture': 'Grace Hopper',
                'priority': 9
            },
            
            # Latest TPUs (v5P, v5e, Trillium)
            'TPU_v5P': {
                'patterns': [
                    r'TPU\s*v5P',
                    r'TPU\s+v5p',
                    r'Cloud\s+TPU\s+v5p'
                ],
                'memory': '95GB',
                'architecture': 'TPU v5',
                'priority': 9
            },
            
            'TPU_v5e': {
                'patterns': [
                    r'TPU\s*v5e',
                    r'TPU\s+v5e',
                    r'Cloud\s+TPU\s+v5e'
                ],
                'memory': '16GB',
                'architecture': 'TPU v5',
                'priority': 9
            },
            
            'Trillium': {
                'patterns': [
                    r'Trillium',
                    r'TPU\s+Trillium',
                    r'Google\s+Trillium'
                ],
                'memory': '32GB',
                'architecture': 'Trillium',
                'priority': 10  # Google's newest TPU
            },
            
            # H100 MIG (Fractional GPU)
            'H100_MIG': {
                'patterns': [
                    r'H100\s*MIG',
                    r'H100MIG',
                    r'H100.*Multi.*Instance',
                    r'H100.*3x13x117'  # Baseten specific pattern
                ],
                'memory': '40GB',  # Fractional memory
                'architecture': 'Hopper MIG',
                'priority': 8
            }
        }
        
        # Established GPU patterns (lower priority)
        self.established_patterns = {
            'H200_SXM': {
                'patterns': [r'H200\s*SXM', r'NVIDIA\s+H200', r'HGX\s+H200'],
                'memory': '141GB',
                'architecture': 'Hopper',
                'priority': 7
            },
            
            'H100_SXM': {
                'patterns': [r'H100\s*SXM', r'NVIDIA\s+H100', r'HGX\s+H100'],
                'memory': '80GB',
                'architecture': 'Hopper',
                'priority': 7
            },
            
            'H100_PCIe': {
                'patterns': [r'H100\s*PCIe', r'H100.*PCIe'],
                'memory': '80GB',
                'architecture': 'Hopper',
                'priority': 6
            },
            
            'MI300X': {
                'patterns': [r'MI300X', r'MI\s*300X', r'AMD\s+MI300X'],
                'memory': '192GB',
                'architecture': 'CDNA3',
                'priority': 7
            }
        }
        
        # Combined patterns for detection
        self.all_patterns = {**self.cutting_edge_patterns, **self.established_patterns}

    def detect_gpu_type(self, text: str) -> List[GPUDetectionResult]:
        """
        Detect GPU types in text with confidence scoring
        Returns list of detected GPUs sorted by confidence
        """
        results = []
        text_upper = text.upper()
        
        # Check each GPU pattern
        for gpu_type, config in self.all_patterns.items():
            for pattern in config['patterns']:
                matches = list(re.finditer(pattern, text, re.IGNORECASE))
                
                for match in matches:
                    # Calculate confidence based on pattern strength and context
                    confidence = self._calculate_confidence(
                        gpu_type, pattern, match, text, config
                    )
                    
                    # Extract GPU count if present
                    gpu_count = self._extract_gpu_count(text, match)
                    
                    result = GPUDetectionResult(
                        gpu_type=gpu_type,
                        gpu_count=gpu_count,
                        gpu_memory=config['memory'],
                        confidence=confidence,
                        detection_method=f"pattern: {pattern}",
                        raw_text=match.group()
                    )
                    
                    results.append(result)
        
        # Sort by confidence (highest first)
        results.sort(key=lambda x: x.confidence, reverse=True)
        
        # Remove duplicates with lower confidence
        unique_results = []
        seen_types = set()
        
        for result in results:
            if result.gpu_type not in seen_types:
                unique_results.append(result)
                seen_types.add(result.gpu_type)
        
        return unique_results

    def _calculate_confidence(self, gpu_type: str, pattern: str, match, text: str, config: Dict) -> float:
        """Calculate confidence score for GPU detection"""
        confidence = 0.5  # Base confidence
        
        # Priority boost for cutting-edge GPUs
        confidence += config['priority'] * 0.05
        
        # Pattern specificity boost
        if 'SXM' in pattern:
            confidence += 0.15  # SXM is more specific than generic names
        if 'NVIDIA' in pattern or 'AMD' in pattern:
            confidence += 0.1   # Vendor-specific patterns
        if 'HGX' in pattern:
            confidence += 0.1   # HGX indicates datacenter variants
            
        # Context boost - look for pricing indicators nearby
        context_window = text[max(0, match.start()-100):match.end()+100]
        context_lower = context_window.lower()
        
        if any(indicator in context_lower for indicator in ['$', 'price', 'cost', 'hour', 'pricing']):
            confidence += 0.2
            
        # GPU count context
        if any(count in context_lower for count in ['8x', '4x', '1x', '8 gpu', '4 gpu']):
            confidence += 0.1
            
        # Memory specification context  
        if any(mem in context_lower for mem in ['gb', 'memory', 'vram']):
            confidence += 0.1
            
        # Cutting-edge detection boost
        if gpu_type in self.cutting_edge_patterns:
            confidence += 0.2  # Extra boost for new GPU detection
            
        # Cap confidence at 1.0
        return min(confidence, 1.0)

    def _extract_gpu_count(self, text: str, match) -> Optional[int]:
        """Extract GPU count from context around the match"""
        # Look for GPU count patterns near the match
        context = text[max(0, match.start()-50):match.end()+50]
        
        # Common GPU count patterns
        count_patterns = [
            r'(\d+)x',           # 8x, 4x, 1x
            r'(\d+)\s*GPU',      # 8 GPU, 4 GPU
            r'(\d+)\s*×',        # 8×, 4×
            r'x(\d+)',           # x8, x4
        ]
        
        for pattern in count_patterns:
            match_count = re.search(pattern, context, re.IGNORECASE)
            if match_count:
                try:
                    count = int(match_count.group(1))
                    if 1 <= count <= 16:  # Reasonable range for GPU count
                        return count
                except ValueError:
                    continue
                    
        # Default based on GPU type
        default_counts = {
            'B200_SXM': 8,
            'GB200_NVL72': 4,
            'H200_SXM': 8,
            'H100_SXM': 8,
            'MI325X': 8,
            'MI300X': 8,
            'H100_MIG': 0.5  # Fractional GPU
        }
        
        return default_counts.get(match.group().upper().replace(' ', '_'), 1)

    def detect_new_gpu_variants(self, text: str) -> List[GPUDetectionResult]:
        """
        Detect potential new GPU variants using pattern analysis
        For discovering GPUs not yet in our database
        """
        results = []
        
        # Advanced patterns for unknown GPU detection
        unknown_patterns = [
            r'[BH]\d{3}[A-Z]*\s*SXM',      # Pattern like B300 SXM, H300 SXM
            r'MI\d{3}[A-Z]*',              # Pattern like MI400X, MI350
            r'TPU\s*v\d+[a-z]*',           # Pattern like TPU v6, TPU v7
            r'Grace\s+\w+\s+\w\w\d{3}',    # Grace architecture patterns
            r'Blackwell\s+[BH]\d{3}',      # Blackwell variants
            r'Trillium\s+\w+',             # Trillium variants
        ]
        
        for pattern in unknown_patterns:
            matches = re.finditer(pattern, text, re.IGNORECASE)
            
            for match in matches:
                gpu_name = match.group().strip()
                
                # Skip if we already know this GPU
                if any(gpu_name.upper().replace(' ', '_') in known_gpu 
                       for known_gpu in self.all_patterns.keys()):
                    continue
                
                # High confidence for new GPU detection
                confidence = 0.8
                
                result = GPUDetectionResult(
                    gpu_type=f"UNKNOWN_{gpu_name.upper().replace(' ', '_')}",
                    gpu_count=self._extract_gpu_count(text, match),
                    gpu_memory="Unknown",
                    confidence=confidence,
                    detection_method=f"new_variant_pattern: {pattern}",
                    raw_text=gpu_name
                )
                
                results.append(result)
        
        return results

    def is_cutting_edge_gpu(self, gpu_type: str) -> bool:
        """Check if GPU type is cutting-edge (high priority for alerts)"""
        return gpu_type in self.cutting_edge_patterns

    def get_gpu_generation(self, gpu_type: str) -> str:
        """Get GPU generation/architecture"""
        if gpu_type in self.all_patterns:
            return self.all_patterns[gpu_type]['architecture']
        return "Unknown"

def detect_gpus_in_text(text: str) -> List[GPUDetectionResult]:
    """Convenience function for GPU detection"""
    detector = CuttingEdgeGPUDetector()
    return detector.detect_gpu_type(text)

def detect_new_gpu_variants(text: str) -> List[GPUDetectionResult]:
    """Convenience function for new GPU variant detection"""
    detector = CuttingEdgeGPUDetector()
    return detector.detect_new_gpu_variants(text)

if __name__ == "__main__":
    # Test the detector
    test_texts = [
        "NVIDIA B200 SXM pricing starts at $5.99/hour",
        "AMD MI325X with 256GB memory available",
        "Grace Blackwell GB200 NVL72 configuration",
        "H100 MIG 3x13x117 40 GiB VRAM",
        "TPU v5P and Trillium pricing"
    ]
    
    detector = CuttingEdgeGPUDetector()
    
    for text in test_texts:
        print(f"\nTesting: {text}")
        results = detector.detect_gpu_type(text)
        for result in results:
            print(f"  {result.gpu_type}: {result.confidence:.2f} confidence")
            if detector.is_cutting_edge_gpu(result.gpu_type):
                print(f"    ⚡ CUTTING-EDGE GPU DETECTED!")