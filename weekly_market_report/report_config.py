"""
Configuration for Weekly GPU Market Report

Chart styling, GPU colors, and report settings.
Dark theme matching gpulist pattern for consistent visual identity.
"""

from typing import List, Dict

# =============================================================================
# CHART DIMENSIONS (960x540 at 120 DPI = half of 1920x1080 slide)
# =============================================================================
CHART_WIDTH = 8.0   # inches (8 * 120 = 960 pixels)
CHART_HEIGHT = 4.5  # inches (4.5 * 120 = 540 pixels)
CHART_DPI = 120

# =============================================================================
# FOCUS GPU TYPES - Market priority order (newest to prior gen)
# =============================================================================
FOCUS_GPU_TYPES: List[str] = [
    "B300",      # Next-gen flagship
    "GB300",     # Next-gen Grace variant
    "GB200",     # Grace Blackwell
    "B200",      # Blackwell flagship
    "H200",      # Current flagship+
    "H100",      # Current flagship
    "MI300X",    # AMD flagship
    "MI325X",    # AMD variant
    "MI355X",    # Newest AMD
    "A100",      # Prior gen
]

# =============================================================================
# CHROMATIC DATA COLOR SCHEME (Dark Theme)
# =============================================================================
COLORS: Dict = {
    # Backgrounds
    "background": "#0D0D0D",      # Near-black canvas
    "plot_area": "#1A1A1A",       # Slightly lighter for contrast
    "grid": "#2A2A2A",            # Subtle grid lines

    # Text hierarchy
    "title": "#FFFFFF",           # White - high emphasis
    "subtitle": "#B0B0B0",        # Light gray - medium emphasis
    "labels": "#E0E0E0",          # Off-white - readable
    "value_labels": "#FFFFFF",    # White - data annotations

    # GPU colors by generation/tier - distinctive for line charts
    "gpu": {
        "B300": "#059669",        # Deep emerald - newest gen
        "GB300": "#047857",       # Darker emerald - Grace variant
        "B200": "#10B981",        # Emerald green - flagship
        "GB200": "#0D9488",       # Teal - Grace variant
        "H200": "#06B6D4",        # Cyan - current flagship+
        "H100": "#3B82F6",        # Bright blue - current flagship
        "MI300X": "#F97316",      # Orange - AMD flagship
        "MI325X": "#EA580C",      # Darker orange - AMD variant
        "MI355X": "#DC2626",      # Red - newest AMD
        "A100": "#A855F7",        # Violet - prior gen
        "A100 80GB": "#A855F7",   # Violet - prior gen (80GB)
        "A100 40GB": "#C084FC",   # Light violet - prior gen (40GB)
        "L40S": "#FB7185",        # Rose - enterprise
        "L40": "#FB7185",         # Rose - enterprise
        "V100": "#FBBF24",        # Amber - legacy
        "default": "#6B7280",     # Gray - unknown/other
    }
}

# =============================================================================
# PRICING MODEL CATEGORIES
# =============================================================================
PRICING_MODEL_GROUPS = {
    'on_demand': ['on_demand', 'on-demand', 'standard', 'payg'],
    'spot': ['spot', 'preemptible', 'interruptible'],
    'reserved': ['reserved_1yr', 'reserved_3yr', 'cud_1yr', 'cud_3yr',
                 'sud', 'commitment', 'contract'],
}

# =============================================================================
# REPORT SETTINGS
# =============================================================================
REPORT_CONFIG = {
    'recipient': os.environ.get('EMAIL_RECIPIENTS', '').split(',')[0].strip() if os.environ.get('EMAIL_RECIPIENTS') else '',
    'subject_prefix': 'Weekly GPU Market Report',
    'time_series_days': 180,  # 6 months of data
    'price_floor': 0.10,      # Minimum valid price $/GPU/hr
    'price_ceiling': 50.0,    # Maximum valid price $/GPU/hr
}

# =============================================================================
# HELPER FUNCTIONS
# =============================================================================

def get_gpu_color(gpu_type: str) -> str:
    """Get color for a GPU type, with fallback to default."""
    if not gpu_type:
        return COLORS["gpu"]["default"]

    # Direct match
    if gpu_type in COLORS["gpu"]:
        return COLORS["gpu"][gpu_type]

    # Uppercase match
    gpu_upper = gpu_type.upper()
    for key in COLORS["gpu"]:
        if key.upper() == gpu_upper:
            return COLORS["gpu"][key]

    # Partial match
    for key in COLORS["gpu"]:
        if key in gpu_type or gpu_type in key:
            return COLORS["gpu"][key]

    return COLORS["gpu"]["default"]


def normalize_gpu_type(gpu_type: str) -> str:
    """
    Normalize GPU type names for consistent aggregation.
    Returns canonical names that match COLORS["gpu"] keys.
    """
    if not gpu_type:
        return "Unknown"

    gpu = str(gpu_type).strip().upper()

    # A100 variants
    if "A100" in gpu:
        if "80" in gpu:
            return "A100 80GB"
        if "40" in gpu:
            return "A100 40GB"
        return "A100"

    # Standard mappings (order matters - check longer strings first)
    mapping = [
        ("MI355X", "MI355X"),
        ("MI325X", "MI325X"),
        ("MI300X", "MI300X"),
        ("GB300", "GB300"),
        ("GB200", "GB200"),
        ("B300", "B300"),
        ("B200", "B200"),
        ("H200", "H200"),
        ("H100", "H100"),
        ("L40S", "L40S"),
        ("L40", "L40"),
        ("V100", "V100"),
    ]

    for pattern, canonical in mapping:
        if pattern in gpu:
            return canonical

    return gpu_type.strip()


def categorize_pricing_model(model: str) -> str:
    """Categorize a pricing model into on_demand, spot, or reserved."""
    if not model:
        return "on_demand"

    model_lower = model.lower()

    for category, patterns in PRICING_MODEL_GROUPS.items():
        for pattern in patterns:
            if pattern in model_lower:
                return category

    return "on_demand"
