#!/usr/bin/env python3
"""
Audit all collectors for silent failure patterns
Identifies locations where errors may be swallowed without proper logging
"""

import os
import re
from pathlib import Path
from typing import List, Dict, Tuple

class SilentFailurePattern:
    """Represents a detected silent failure pattern"""
    def __init__(self, file_path: str, line_num: int, pattern_type: str, code_snippet: str):
        self.file_path = file_path
        self.line_num = line_num
        self.pattern_type = pattern_type
        self.code_snippet = code_snippet

def find_collectors() -> List[Path]:
    """Find all active collector files"""
    collectors_dir = Path(__file__).parent.parent / 'core' / 'collectors'

    # Exclude backup/old versions
    exclude_patterns = ['_original', '_fixed', '_backup', '_old', '_new', '__pycache__']

    collectors = []
    for file_path in collectors_dir.glob('*_collector.py'):
        if not any(excl in str(file_path) for excl in exclude_patterns):
            collectors.append(file_path)

    # Also include specific non-standard names
    for name in ['base_collector.py']:
        file_path = collectors_dir / name
        if file_path.exists():
            collectors.append(file_path)

    return sorted(collectors)

def analyze_file(file_path: Path) -> List[SilentFailurePattern]:
    """Analyze a file for silent failure patterns"""
    patterns = []

    try:
        with open(file_path, 'r', encoding='utf-8') as f:
            lines = f.readlines()
    except Exception as e:
        print(f"Error reading {file_path}: {e}")
        return patterns

    # Pattern 1: except blocks that return [] without logging
    in_except = False
    except_start_line = 0
    except_has_logging = False

    for i, line in enumerate(lines, 1):
        stripped = line.strip()

        # Check for except blocks
        if re.match(r'\s*except\s+\w+.*:', stripped):
            in_except = True
            except_start_line = i
            except_has_logging = False

        # Check for logging in except block
        if in_except and any(x in line for x in ['logger.error', 'logger.warning', 'self.logger.error', 'self.logger.warning']):
            except_has_logging = True

        # Check for return [] in except block
        if in_except and 'return []' in line:
            if not except_has_logging:
                # Found silent failure - exception returns [] without logging
                patterns.append(SilentFailurePattern(
                    str(file_path.name),
                    except_start_line,
                    "SILENT_EXCEPTION",
                    f"except block returns [] without ERROR/WARNING log"
                ))
            in_except = False

        # Reset if we exit the except block
        if in_except and not line.startswith(' ') and stripped and not stripped.startswith('#'):
            in_except = False

    # Pattern 2: Functions that return empty lists without any records collected logging
    func_pattern = re.compile(r'def\s+(\w+)\s*\(')
    for i, line in enumerate(lines, 1):
        match = func_pattern.search(line)
        if match:
            func_name = match.group(1)
            if 'collect' in func_name.lower() or 'fetch' in func_name.lower():
                # Check next 50 lines for return [] without warning
                has_return_empty = False
                has_zero_warning = False

                for j in range(i, min(i + 50, len(lines) + 1)):
                    if 'return []' in lines[j - 1]:
                        has_return_empty = True
                    if 'len(pricing_data) == 0' in lines[j - 1] or 'len(records) == 0' in lines[j - 1]:
                        # Check if followed by warning
                        for k in range(j, min(j + 3, len(lines) + 1)):
                            if 'logger.warning' in lines[k - 1] or 'self.logger.warning' in lines[k - 1]:
                                has_zero_warning = True
                                break

                if has_return_empty and not has_zero_warning:
                    patterns.append(SilentFailurePattern(
                        str(file_path.name),
                        i,
                        "MISSING_VALIDATION",
                        f"Function '{func_name}' may return [] without validation warning"
                    ))

    # Pattern 3: Fallback mechanisms without warnings
    for i, line in enumerate(lines, 1):
        if 'if not' in line.lower() and any(x in line for x in ['pricing_data', 'records', 'results']):
            # Check if next few lines have a fallback without warning
            for j in range(i, min(i + 5, len(lines) + 1)):
                next_line = lines[j - 1]
                if 'logger.info' in next_line and 'fallback' in next_line.lower():
                    # Fallback with only INFO log - should be WARNING
                    patterns.append(SilentFailurePattern(
                        str(file_path.name),
                        j,
                        "FALLBACK_INFO",
                        "Fallback mechanism uses INFO instead of WARNING"
                    ))

    return patterns

def generate_report(all_patterns: Dict[str, List[SilentFailurePattern]]):
    """Generate a summary report"""
    print("\n" + "="*80)
    print("SILENT FAILURE AUDIT REPORT")
    print("="*80 + "\n")

    total_issues = sum(len(patterns) for patterns in all_patterns.values())

    if total_issues == 0:
        print("✅ No silent failure patterns detected!\n")
        return

    print(f"⚠️  Found {total_issues} potential silent failure patterns across {len(all_patterns)} files\n")

    # Group by pattern type
    by_type = {}
    for file_name, patterns in all_patterns.items():
        for pattern in patterns:
            if pattern.pattern_type not in by_type:
                by_type[pattern.pattern_type] = []
            by_type[pattern.pattern_type].append((file_name, pattern))

    # Print by type
    for pattern_type in sorted(by_type.keys()):
        patterns = by_type[pattern_type]
        print(f"\n{pattern_type} ({len(patterns)} occurrences):")
        print("-" * 80)

        for file_name, pattern in patterns[:10]:  # Show first 10
            print(f"  📄 {file_name}:{pattern.line_num}")
            print(f"     {pattern.code_snippet}")

        if len(patterns) > 10:
            print(f"  ... and {len(patterns) - 10} more")

    print("\n" + "="*80)
    print("RECOMMENDATIONS:")
    print("="*80)
    print("1. Add WARNING logs for 0-record collections")
    print("2. Add ERROR logs in exception handlers that return []")
    print("3. Change fallback INFO logs to WARNING level")
    print("4. Add validation after collection with expected minimums")
    print("\n")

def main():
    """Main audit function"""
    print("Scanning collectors for silent failure patterns...\n")

    collectors = find_collectors()
    print(f"Found {len(collectors)} collector files to analyze\n")

    all_patterns = {}

    for collector_path in collectors:
        patterns = analyze_file(collector_path)
        if patterns:
            all_patterns[collector_path.name] = patterns
            print(f"  {collector_path.name}: {len(patterns)} issues")

    generate_report(all_patterns)

    return len(all_patterns)

if __name__ == '__main__':
    import sys
    sys.exit(0 if main() == 0 else 1)
