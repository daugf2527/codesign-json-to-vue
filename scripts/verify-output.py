#!/usr/bin/env python3
"""
Step 7: Verification (Automated Gate Checks)
Validates the component-manifest.json against vision-result.json and heuristics.
"""
import argparse
import json
import sys
from collections import Counter
from pathlib import Path

# ── 可调阈值（集中管理，避免散落硬编码） ──
COMPONENT_COUNT_RATIO = 0.8      # manifest 组件数 < vision 的此比例 → 警告
LOW_CONFIDENCE_THRESHOLD = 0.6   # quality < 此值 → 低置信度警告
PATTERN_REPEAT_MIN = 3           # ≥ 此数量的同 role 组件应标注 pattern

def main():
    parser = argparse.ArgumentParser(description="Verify component manifest quality")
    parser.add_argument("manifest", help="Path to component-manifest.json")
    parser.add_argument("--vision", help="Path to vision-result.json (for comparison)")
    args = parser.parse_args()

    manifest_path = Path(args.manifest)
    vision_path = Path(args.vision) if args.vision else None

    if not manifest_path.exists():
        print(f"❌ Manifest not found: {manifest_path}")
        sys.exit(1)

    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except Exception as e:
        print(f"❌ Invalid JSON in manifest: {e}")
        sys.exit(1)

    vision = None
    if vision_path and vision_path.exists():
        try:
            vision = json.loads(vision_path.read_text(encoding="utf-8"))
        except:
            print(f"⚠️ Warning: Could not read vision result for comparison")

    components = manifest.get("components", [])
    blocks = manifest.get("blocks", [])
    
    errors = []
    warnings = []

    # 1. Component Quantity Check
    if vision:
        vision_comps = vision.get("components", [])
        # Filter vision comps that might be containers or structural
        # This is a loose check
        if len(components) < len(vision_comps) * COMPONENT_COUNT_RATIO:
            warnings.append(f"Component count mismatch: Manifest has {len(components)}, Vision saw {len(vision_comps)} (possible omission)")

    # 2. Orphan Check (No parentBlockId)
    # Some orphans might be allowed if they are overlays, but strictly they should have a parent or be handled.
    orphans = [c for c in components if not c.get("parentBlockId")]
    if orphans:
        errors.append(f"Found {len(orphans)} orphan components (no parentBlockId): " + ", ".join([c.get("name", "unnamed") for c in orphans[:3]]))

    # 3. Block Integrity
    block_ids = {b["id"] for b in blocks}
    for c in components:
        bid = c.get("parentBlockId")
        if bid and bid not in block_ids:
            errors.append(f"Component '{c.get('name')}' references non-existent block '{bid}'")

    # 4. Quality/Confidence Check
    low_confidence = [c for c in components if c.get("quality") is not None and c.get("quality") < LOW_CONFIDENCE_THRESHOLD]
    if low_confidence:
        warnings.append(f"Found {len(low_confidence)} components with low alignment confidence (< {LOW_CONFIDENCE_THRESHOLD})")

    # 5. Pattern Check: ≥ PATTERN_REPEAT_MIN 个同 role 组件应标注 pattern
    if vision:
        vision_comps = vision.get("components", [])
        role_counts = Counter(c.get("role") for c in vision_comps if c.get("role"))
        for role, count in role_counts.items():
            if count >= PATTERN_REPEAT_MIN:
                role_comps = [c for c in vision_comps if c.get("role") == role]
                has_pattern = any(c.get("pattern") for c in role_comps)
                if not has_pattern:
                    warnings.append(f"Role '{role}' has {count} components (>={PATTERN_REPEAT_MIN}) but none has 'pattern' marked — consider v-for")

    # 6. Spacing Token Usage Check
    spacing_tokens = manifest.get("spacingTokens", {})
    if not spacing_tokens.get("horizontal") or not spacing_tokens.get("vertical"):
        warnings.append("Spacing tokens are missing or empty.")

    # Report
    print(f"🔍 Verified {len(components)} components in {len(blocks)} blocks.")
    
    if warnings:
        print("\n⚠️  Warnings:")
        for w in warnings:
            print(f"  - {w}")
    
    if errors:
        print("\n❌ Errors:")
        for e in errors:
            print(f"  - {e}")
        print("\nVerification FAILED.")
        sys.exit(1)
    else:
        print("\n✅ Verification PASSED.")
        sys.exit(0)

if __name__ == "__main__":
    main()
