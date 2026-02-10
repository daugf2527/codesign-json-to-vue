#!/usr/bin/env python3
"""
Collect project context (README, docs, package.json) for RAG-enhanced component mapping.
"""
import argparse
import json
import os
import sys
from pathlib import Path

# Files to look for (priority order)
TARGET_FILES = [
    "README.md",
    "README.txt",
    "package.json",
    "docs/components.md",
    "src/components/README.md"
]

# Extensions to scan in src/components if no docs found
COMPONENT_EXTS = [".vue", ".tsx", ".jsx"]

def get_file_content(path, max_lines=200):
    """Read file content with line limit."""
    try:
        content = path.read_text(encoding="utf-8")
        lines = content.splitlines()
        if len(lines) > max_lines:
            return "\n".join(lines[:max_lines]) + "\n... (truncated)"
        return content
    except Exception as e:
        return f"[Error reading {path.name}: {e}]"

def scan_components_dir(root, max_files=50):
    """List component names and basic info."""
    comp_dir = root / "src" / "components"
    if not comp_dir.exists():
        return ""
    
    summary = ["\n## Existing Project Components (src/components/)\n"]
    
    count = 0
    for p in comp_dir.rglob("*"):
        if p.suffix in COMPONENT_EXTS:
            rel_path = p.relative_to(root)
            summary.append(f"- `{rel_path}`")
            count += 1
            if count >= max_files:
                summary.append("... (more components exist)")
                break
    
    return "\n".join(summary)

def main():
    parser = argparse.ArgumentParser(description="Collect project context for RAG")
    parser.add_argument("project_root", help="Root directory of the target project")
    parser.add_argument("--out", default=None, help="Output file path (default: stdout)")
    args = parser.parse_args()

    root = Path(args.project_root).resolve()
    if not root.exists():
        print(f"❌ Project root not found: {root}", file=sys.stderr)
        sys.exit(1)

    context = ["# Project Context\n"]
    
    # 1. Read Target Files
    for fname in TARGET_FILES:
        fpath = root / fname
        if fpath.exists():
            context.append(f"## {fname}\n")
            context.append("```")
            context.append(get_file_content(fpath))
            context.append("```\n")
    
    # 2. Scan Components Directory
    context.append(scan_components_dir(root))

    final_output = "\n".join(context)

    if args.out:
        out_path = Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(final_output, encoding="utf-8")
        print(f"✅ Context saved to {out_path}")
    else:
        print(final_output)

if __name__ == "__main__":
    main()
