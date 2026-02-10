#!/usr/bin/env python3
"""
Build Component Index — 扫描项目 Vue SFC 组件库，提取 Props/Slots/Emits/依赖/样式模式，
输出结构化 component-index.json，供 AI 代码生成时做组件映射。

用法:
  python3 build-component-index.py <project_root> --out designs/component-index.json
  python3 build-component-index.py <project_root> --scan-dir src/components/templates --out designs/component-index.json
"""
import argparse
import json
import re
import sys
from pathlib import Path
from typing import Dict, List, Optional, Any


# ── Vue SFC 块提取 ──────────────────────────────────────────────

_RE_SCRIPT = re.compile(
    r"<script\b[^>]*>(.*?)</script>", re.DOTALL
)
_RE_STYLE = re.compile(
    r"<style\b[^>]*>(.*?)</style>", re.DOTALL
)
_RE_TEMPLATE = re.compile(
    r"<template\b[^>]*>(.*?)</template>", re.DOTALL
)


def extract_block(content: str, regex) -> str:
    m = regex.search(content)
    return m.group(1) if m else ""


# ── Props 解析 ───────────────────────────────────────────────────

_RE_INTERFACE_PROPS = re.compile(
    r"(?:export\s+)?interface\s+Props\s*\{(.*?)\}", re.DOTALL
)
_RE_WITH_DEFAULTS = re.compile(
    r"withDefaults\s*\(\s*defineProps<Props>\(\)\s*,\s*\{(.*?)\}\s*\)", re.DOTALL
)
_RE_PROP_LINE = re.compile(
    r"(\w+)(\?)?:\s*([^\n;/]+)"
)


def parse_props(script: str) -> Dict[str, Dict[str, Any]]:
    props: Dict[str, Dict[str, Any]] = {}

    # 1. 从 interface Props 提取字段
    m = _RE_INTERFACE_PROPS.search(script)
    if not m:
        return props
    body = m.group(1)
    for pm in _RE_PROP_LINE.finditer(body):
        name = pm.group(1)
        optional = pm.group(2) == "?"
        type_str = pm.group(3).strip().rstrip(",")
        props[name] = {
            "type": type_str,
            "required": not optional,
        }

    # 2. 从 withDefaults 提取默认值
    dm = _RE_WITH_DEFAULTS.search(script)
    if dm:
        defaults_body = dm.group(1)
        # 简单匹配 key: value 或 key: () => value
        for dl in re.finditer(r"(\w+):\s*(.+?)(?:,\s*$|,\s*(?=\w+:)|\s*$)", defaults_body, re.MULTILINE):
            key = dl.group(1)
            val = dl.group(2).strip().rstrip(",")
            if key in props:
                props[key]["default"] = val

    return props


# ── Slots 解析 ───────────────────────────────────────────────────

_RE_SLOT = re.compile(r'<slot\b[^>]*(?:name=["\']([^"\']+)["\'])?')


def parse_slots(template: str) -> List[str]:
    slots = []
    for m in _RE_SLOT.finditer(template):
        name = m.group(1) or "default"
        if name not in slots:
            slots.append(name)
    return slots


# ── Emits 解析 ───────────────────────────────────────────────────

_RE_DEFINE_EMITS = re.compile(
    r"defineEmits<\{(.*?)\}>", re.DOTALL
)
_RE_EMIT_LINE = re.compile(r'["\']?([\w:.-]+)["\']?\s*:?\s*\[')


def parse_emits(script: str) -> List[str]:
    emits = []
    m = _RE_DEFINE_EMITS.search(script)
    if not m:
        # fallback: defineEmits(["a", "b"])
        m2 = re.search(r"defineEmits\(\[([^\]]+)\]", script)
        if m2:
            for em in re.findall(r'["\']([^"\']+)["\']', m2.group(1)):
                if em not in emits:
                    emits.append(em)
        return emits
    body = m.group(1)
    for em in _RE_EMIT_LINE.finditer(body):
        name = em.group(1)
        if name not in emits:
            emits.append(name)
    return emits


# ── 依赖解析 ─────────────────────────────────────────────────────

_RE_IMPORT = re.compile(
    r'import\s+(?:(?:type\s+)?(?:\{[^}]+\}|\w+)(?:\s*,\s*(?:\{[^}]+\}|\w+))*\s+from\s+)?["\']([^"\']+)["\']'
)


def parse_dependencies(script: str, component_dir: Path) -> List[str]:
    deps = []
    for m in _RE_IMPORT.finditer(script):
        source = m.group(1)
        # 只收集相对路径的本地组件依赖
        if source.startswith("."):
            name = Path(source).stem
            if name == "index":
                name = Path(source).parent.name
            if name not in deps and name != "vue":
                deps.append(name)
        elif source.startswith("@/components/"):
            parts = source.replace("@/components/", "").split("/")
            name = parts[0]
            if name not in deps:
                deps.append(name)
    return deps


# ── 样式模式提取 ─────────────────────────────────────────────────

_RE_COLOR = re.compile(r"(#[0-9a-fA-F]{3,8})\b")
_RE_PX_VALUE = re.compile(r":\s*(\d+)px")


def extract_style_patterns(style: str) -> Dict[str, Any]:
    patterns: Dict[str, Any] = {}
    colors = {}
    for m in _RE_COLOR.finditer(style):
        c = m.group(1).lower()
        colors[c] = colors.get(c, 0) + 1
    if colors:
        # 取出现次数最多的几个
        top_colors = sorted(colors.items(), key=lambda x: -x[1])[:5]
        patterns["dominantColors"] = [c for c, _ in top_colors]

    # 提取关键样式值
    bg_match = re.search(r"background(?:-color)?:\s*(#[0-9a-fA-F]+)", style)
    if bg_match:
        patterns["background"] = bg_match.group(1).lower()

    radius_match = re.search(r"border-radius:\s*(\d+px)", style)
    if radius_match:
        patterns["borderRadius"] = radius_match.group(1)

    padding_match = re.search(r"padding:\s*(\d+px)", style)
    if padding_match:
        patterns["padding"] = padding_match.group(1)

    return patterns


# ── 组件分类推断 ─────────────────────────────────────────────────

def infer_category(rel_path: str, component_name: str) -> str:
    parts = rel_path.replace("\\", "/").split("/")
    # 如果在 templates/xxx/ 下，直接取 xxx
    if "templates" in parts:
        idx = parts.index("templates")
        if idx + 1 < len(parts) - 1:
            return parts[idx + 1]
    return "general"


# ── role 映射规则 ────────────────────────────────────────────────

ROLE_MAPPING_RULES = {
    "chart_panel": {
        "keywords": ["Chart", "Panel", "Mixed"],
        "exact": ["ChartPanel", "PanelShell"],
    },
    "kpi_card": {
        "keywords": ["Kpi", "Card"],
        "exact": ["KpiCardSimple", "KpiCardProgress", "KpiCardDualRow",
                  "KpiCardStack", "KpiCardCircle", "KpiCardTriple"],
    },
    "data_card": {
        "keywords": ["Card", "Metrics"],
        "exact": ["CardWrapper", "MetricsGroup"],
    },
    "data_table": {
        "keywords": ["Table"],
        "exact": ["DataTable", "ConfigurableTable", "DrilldownTable"],
    },
    "filter_bar": {
        "keywords": ["Filter", "Select", "Switch", "Picker"],
        "exact": ["RadioSwitch", "PeriodSwitch", "TimeRangeSelect", "TabPicker"],
    },
    "page_layout": {
        "keywords": ["Layout", "Page"],
        "exact": ["PageLayout"],
    },
    "dialog": {
        "keywords": ["Dialog", "Drilldown"],
        "exact": ["DrilldownDialog", "DrilldownTableDialog", "FullscreenDialog"],
    },
}


def build_role_mapping(components: List[Dict]) -> Dict[str, List[str]]:
    mapping: Dict[str, List[str]] = {}
    for role, rules in ROLE_MAPPING_RULES.items():
        matched = []
        for comp in components:
            name = comp["name"]
            if name in rules.get("exact", []):
                if name not in matched:
                    matched.append(name)
                continue
            for kw in rules.get("keywords", []):
                if kw.lower() in name.lower() and name not in matched:
                    matched.append(name)
                    break
        if matched:
            mapping[role] = matched
    return mapping


# ── 主流程 ───────────────────────────────────────────────────────

def scan_component(vue_path: Path, project_root: Path) -> Optional[Dict]:
    try:
        content = vue_path.read_text(encoding="utf-8")
    except Exception:
        return None

    script = extract_block(content, _RE_SCRIPT)
    template = extract_block(content, _RE_TEMPLATE)
    style = extract_block(content, _RE_STYLE)

    if not script:
        return None

    rel_path = str(vue_path.relative_to(project_root))
    name = vue_path.stem
    if name == "index":
        name = vue_path.parent.name

    props = parse_props(script)
    slots = parse_slots(template)
    emits = parse_emits(script)
    deps = parse_dependencies(script, vue_path.parent)
    style_patterns = extract_style_patterns(style)
    category = infer_category(rel_path, name)

    return {
        "name": name,
        "path": rel_path,
        "category": category,
        "props": props,
        "slots": slots,
        "emits": emits,
        "dependencies": deps,
        "stylePatterns": style_patterns,
    }


def main():
    parser = argparse.ArgumentParser(
        description="Build component index from Vue SFC files"
    )
    parser.add_argument("project_root", help="Root directory of the target project")
    parser.add_argument(
        "--scan-dir",
        default="src/components",
        help="Directory to scan relative to project root (default: src/components)",
    )
    parser.add_argument("--out", required=True, help="Output JSON path")
    parser.add_argument(
        "--max-files", type=int, default=200, help="Max files to scan"
    )
    args = parser.parse_args()

    root = Path(args.project_root).resolve()
    scan_path = root / args.scan_dir
    if not scan_path.exists():
        print(f"❌ Scan directory not found: {scan_path}", file=sys.stderr)
        sys.exit(1)

    # 扫描所有 .vue 文件
    vue_files = sorted(scan_path.rglob("*.vue"))
    if len(vue_files) > args.max_files:
        print(
            f"⚠️  Found {len(vue_files)} .vue files, limiting to {args.max_files}",
            file=sys.stderr,
        )
        vue_files = vue_files[: args.max_files]

    components = []
    for vf in vue_files:
        comp = scan_component(vf, root)
        if comp:
            components.append(comp)

    # 构建 role → component 映射
    role_mapping = build_role_mapping(components)

    # 输出
    index = {
        "version": "1.0",
        "projectRoot": str(root),
        "scanDir": args.scan_dir,
        "totalComponents": len(components),
        "components": components,
        "roleMapping": role_mapping,
    }

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(
        json.dumps(index, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(
        f"✅ Component index built: {len(components)} components, "
        f"{len(role_mapping)} role mappings → {out_path}",
        file=sys.stderr,
    )


if __name__ == "__main__":
    main()
