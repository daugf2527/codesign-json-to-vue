#!/usr/bin/env python3
"""
Extract Design Tokens — 扫描项目 Vue SFC 和 SCSS 文件，挖掘事实上的 Design Token 模式，
输出 design-tokens.json，供 AI 代码生成时引用变量而非硬编码值。

用法:
  python3 extract-design-tokens.py <project_root> --out designs/design-tokens.json
  python3 extract-design-tokens.py <project_root> --scan-dir src/components/templates --out designs/design-tokens.json
"""
import argparse
import json
import re
import sys
from collections import Counter
from pathlib import Path
from typing import Dict, List, Any, Tuple


# ── 颜色提取 ─────────────────────────────────────────────────────

_RE_HEX_COLOR = re.compile(r"(?<!\w)(#[0-9a-fA-F]{3,8})\b")
_RE_RGB_COLOR = re.compile(r"(rgba?\([^)]+\))")
_RE_CSS_VAR = re.compile(r"(var\(--[^)]+\))")

# 排除注释行
_RE_COMMENT_LINE = re.compile(r"^\s*(?://|/\*|\*)")


def is_comment_line(line: str) -> bool:
    return bool(_RE_COMMENT_LINE.match(line))


def extract_colors_from_style(style: str) -> List[str]:
    colors = []
    for line in style.splitlines():
        if is_comment_line(line):
            continue
        for m in _RE_HEX_COLOR.finditer(line):
            colors.append(normalize_hex(m.group(1)))
        for m in _RE_RGB_COLOR.finditer(line):
            colors.append(m.group(1).replace(" ", ""))
    return colors


def normalize_hex(color: str) -> str:
    c = color.lower()
    # 扩展 3 位 hex → 6 位
    if len(c) == 4:  # #abc → #aabbcc
        c = "#" + c[1]*2 + c[2]*2 + c[3]*2
    return c


# ── 间距/圆角/字号提取 ───────────────────────────────────────────

_RE_PROPERTY_PX = re.compile(
    r"(padding|margin|gap|border-radius|font-size|width|height|top|right|bottom|left)"
    r"(?:-(?:top|right|bottom|left))?\s*:\s*(\d+)px"
)


def extract_size_values(style: str) -> List[Tuple[str, str]]:
    """返回 [(property_category, value_px), ...]"""
    results = []
    for line in style.splitlines():
        if is_comment_line(line):
            continue
        for m in _RE_PROPERTY_PX.finditer(line):
            prop = m.group(1)
            val = m.group(2) + "px"
            results.append((prop, val))
    return results


# ── CSS 变量使用统计 ──────────────────────────────────────────────

def extract_css_vars(style: str) -> List[str]:
    vars_used = []
    for line in style.splitlines():
        if is_comment_line(line):
            continue
        for m in _RE_CSS_VAR.finditer(line):
            vars_used.append(m.group(1))
    return vars_used


# ── 字体族提取 ────────────────────────────────────────────────────

_RE_FONT_FAMILY = re.compile(
    r"font-family:\s*([^;]+);", re.IGNORECASE
)


def extract_font_families(style: str) -> List[str]:
    families = []
    for m in _RE_FONT_FAMILY.finditer(style):
        fam = m.group(1).strip()
        if fam not in families:
            families.append(fam)
    return families


# ── SCSS 变量提取 ─────────────────────────────────────────────────

_RE_SCSS_VAR_DEF = re.compile(r"(\$[\w-]+)\s*:\s*([^;]+);")
_RE_CSS_VAR_DEF = re.compile(r"(--[\w-]+)\s*:\s*([^;]+);")


def extract_scss_variables(scss_content: str) -> Dict[str, str]:
    vars_dict = {}
    for m in _RE_SCSS_VAR_DEF.finditer(scss_content):
        vars_dict[m.group(1)] = m.group(2).strip()
    return vars_dict


def extract_css_variable_defs(css_content: str) -> Dict[str, str]:
    vars_dict = {}
    for m in _RE_CSS_VAR_DEF.finditer(css_content):
        vars_dict[m.group(1)] = m.group(2).strip()
    return vars_dict


# ── Element Plus 主题覆盖提取 ────────────────────────────────────

_RE_EP_COLOR = re.compile(r'"(base)":\s*(#[0-9a-fA-F]+)')
_RE_EP_SECTION = re.compile(r'"(\w+)":\s*\(\s*"base":\s*(#[0-9a-fA-F]+)')


def extract_element_plus_overrides(scss_content: str) -> Dict[str, str]:
    overrides = {}
    # 匹配 $colors 块中的颜色
    colors_match = re.search(r'\$colors:\s*\((.*?)\)', scss_content, re.DOTALL)
    if colors_match:
        body = colors_match.group(1)
        for m in re.finditer(r'"(\w+)":\s*\(\s*"base":\s*(#[0-9a-fA-F]+)', body):
            name = m.group(1)
            color = m.group(2).lower()
            overrides[f"--el-color-{name}"] = color

    # 匹配 $bg-color 块
    bg_match = re.search(r'\$bg-color:\s*\((.*?)\)', scss_content, re.DOTALL)
    if bg_match:
        body = bg_match.group(1)
        for m in re.finditer(r'"(\w+)":\s*(#[0-9a-fA-F]+)', body):
            name = m.group(1)
            color = m.group(2).lower()
            overrides[f"--el-bg-color-{name}"] = color

    return overrides


# ── 智能 Token 命名 ──────────────────────────────────────────────

# 颜色语义映射（硬编码值 → 建议 token 名）
COLOR_SEMANTICS = {
    "#0069ff": ("--kh-color-primary", "品牌主色"),
    "#333333": ("--kh-color-text-primary", "正文/标题文字"),
    "#333": ("--kh-color-text-primary", "正文/标题文字"),
    "#666666": ("--kh-color-text-secondary", "次要文字/单位"),
    "#666": ("--kh-color-text-secondary", "次要文字/单位"),
    "#999999": ("--kh-color-text-tertiary", "辅助文字"),
    "#999": ("--kh-color-text-tertiary", "辅助文字"),
    "#ffffff": ("--kh-color-bg-card", "卡片背景"),
    "#fff": ("--kh-color-bg-card", "卡片背景"),
    "#f0f4f7": ("--kh-color-bg-page", "页面背景"),
    "#f5f8fd": ("--kh-color-bg-page-alt", "页面背景(备选)"),
    "#f6f8ff": ("--kh-color-bg-highlight", "高亮块背景"),
    "#10b2dd": ("--kh-color-switch-active", "切换按钮激活色"),
    "#23c343": ("--kh-color-success", "成功/上涨"),
    "#f76560": ("--kh-color-danger", "危险/下跌"),
    "#ff9a2e": ("--kh-color-warning", "警告"),
}

SPACING_SEMANTICS = {
    "10px": ("--kh-spacing-card", "卡片内边距"),
    "12px": ("--kh-spacing-md", "中等间距"),
    "15px": ("--kh-spacing-lg", "大间距/容器内边距"),
    "20px": ("--kh-spacing-xl", "页面边距"),
    "4px": ("--kh-spacing-xs", "最小间距"),
    "8px": ("--kh-spacing-sm", "小间距"),
}

RADIUS_SEMANTICS = {
    "10px": ("--kh-radius-card", "卡片圆角"),
    "7px": ("--kh-radius-input", "输入框圆角"),
    "5px": ("--kh-radius-sm", "小圆角"),
    "4px": ("--kh-radius-xs", "最小圆角"),
}

FONT_SIZE_SEMANTICS = {
    "12px": ("--kh-font-size-sm", "小字号"),
    "14px": ("--kh-font-size-base", "基础/标题字号"),
    "16px": ("--kh-font-size-lg", "大字号"),
    "20px": ("--kh-font-size-xl", "超大字号"),
    "34px": ("--kh-font-size-value", "KPI 主数值"),
}


# ── 主流程 ───────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(
        description="Extract design tokens from Vue SFC and SCSS files"
    )
    parser.add_argument("project_root", help="Root directory of the target project")
    parser.add_argument(
        "--scan-dir",
        default="src/components/templates",
        help="Main scan directory for .vue files (default: src/components/templates)",
    )
    parser.add_argument(
        "--styles-dir",
        default="src/styles",
        help="SCSS/CSS directory (default: src/styles)",
    )
    parser.add_argument("--out", required=True, help="Output JSON path")
    parser.add_argument(
        "--min-count",
        type=int,
        default=2,
        help="Minimum occurrences to be considered a token (default: 2)",
    )
    args = parser.parse_args()

    root = Path(args.project_root).resolve()
    scan_path = root / args.scan_dir
    styles_path = root / args.styles_dir

    # ── 1. 扫描 .vue 文件的 <style> 块 ──
    all_colors: Counter = Counter()
    all_spacing: Counter = Counter()
    all_radius: Counter = Counter()
    all_font_size: Counter = Counter()
    all_font_families: Counter = Counter()
    all_css_vars: Counter = Counter()

    vue_files = list(scan_path.rglob("*.vue")) if scan_path.exists() else []
    print(f"📂 Scanning {len(vue_files)} .vue files in {args.scan_dir}", file=sys.stderr)

    _RE_STYLE_BLOCK = re.compile(r"<style\b[^>]*>(.*?)</style>", re.DOTALL)

    for vf in vue_files:
        try:
            content = vf.read_text(encoding="utf-8")
        except Exception:
            continue

        for sm in _RE_STYLE_BLOCK.finditer(content):
            style = sm.group(1)
            # Colors
            for c in extract_colors_from_style(style):
                all_colors[c] += 1
            # Sizes
            for prop, val in extract_size_values(style):
                if prop in ("padding", "margin", "gap"):
                    all_spacing[val] += 1
                elif prop == "border-radius":
                    all_radius[val] += 1
                elif prop == "font-size":
                    all_font_size[val] += 1
            # Font families
            for fam in extract_font_families(style):
                all_font_families[fam] += 1
            # CSS vars
            for v in extract_css_vars(style):
                all_css_vars[v] += 1

    # ── 2. 扫描 SCSS/CSS 变量定义 ──
    scss_vars: Dict[str, str] = {}
    css_var_defs: Dict[str, str] = {}
    ep_overrides: Dict[str, str] = {}

    if styles_path.exists():
        for sf in styles_path.rglob("*"):
            if sf.suffix in (".scss", ".css"):
                try:
                    sc = sf.read_text(encoding="utf-8")
                except Exception:
                    continue
                scss_vars.update(extract_scss_variables(sc))
                css_var_defs.update(extract_css_variable_defs(sc))
                ep = extract_element_plus_overrides(sc)
                if ep:
                    ep_overrides.update(ep)

    # ── 3. 构建 token 输出 ──
    min_count = args.min_count

    # Colors
    color_tokens = {}
    for color, count in all_colors.most_common():
        if count < min_count:
            continue
        norm = normalize_hex(color) if color.startswith("#") else color
        if norm in COLOR_SEMANTICS:
            token_name, desc = COLOR_SEMANTICS[norm]
        else:
            idx = len(color_tokens) + 1
            token_name = f"--kh-color-{idx}"
            desc = f"自动发现（出现 {count} 次）"
        # 去重：同一 token 不重复
        if token_name not in color_tokens:
            color_tokens[token_name] = {
                "value": norm,
                "usage": desc,
                "count": count,
            }
        else:
            color_tokens[token_name]["count"] += count

    # Spacing
    spacing_tokens = {}
    for val, count in all_spacing.most_common():
        if count < min_count:
            continue
        if val in SPACING_SEMANTICS:
            token_name, desc = SPACING_SEMANTICS[val]
        else:
            token_name = f"--kh-spacing-{val.replace('px', '')}"
            desc = f"间距（出现 {count} 次）"
        if token_name not in spacing_tokens:
            spacing_tokens[token_name] = {"value": val, "usage": desc, "count": count}

    # Radius
    radius_tokens = {}
    for val, count in all_radius.most_common():
        if count < min_count:
            continue
        if val in RADIUS_SEMANTICS:
            token_name, desc = RADIUS_SEMANTICS[val]
        else:
            token_name = f"--kh-radius-{val.replace('px', '')}"
            desc = f"圆角（出现 {count} 次）"
        if token_name not in radius_tokens:
            radius_tokens[token_name] = {"value": val, "usage": desc, "count": count}

    # Typography
    typography_tokens = {}
    for val, count in all_font_size.most_common():
        if count < min_count:
            continue
        if val in FONT_SIZE_SEMANTICS:
            token_name, desc = FONT_SIZE_SEMANTICS[val]
        else:
            token_name = f"--kh-font-size-{val.replace('px', '')}"
            desc = f"字号（出现 {count} 次）"
        if token_name not in typography_tokens:
            typography_tokens[token_name] = {"value": val, "usage": desc, "count": count}

    # Font families
    font_families = []
    for fam, count in all_font_families.most_common():
        if count >= min_count:
            font_families.append({"family": fam, "count": count})

    # ── 4. 输出 ──
    output = {
        "version": "1.0",
        "projectRoot": str(root),
        "scanDir": args.scan_dir,
        "colors": color_tokens,
        "spacing": spacing_tokens,
        "radius": radius_tokens,
        "typography": typography_tokens,
        "fontFamilies": font_families,
        "cssVariablesUsed": dict(all_css_vars.most_common(20)),
        "scssVariables": scss_vars,
        "cssVariableDefinitions": css_var_defs,
        "elementPlusOverrides": ep_overrides,
        "valueLookup": {},
    }

    # 构建反向查找表：硬编码值 → token name
    lookup: Dict[str, str] = {}
    for token_name, info in color_tokens.items():
        val = info["value"]
        if val not in lookup:
            lookup[val] = token_name
    for token_name, info in spacing_tokens.items():
        val = info["value"]
        key = f"spacing:{val}"
        if key not in lookup:
            lookup[key] = token_name
    for token_name, info in radius_tokens.items():
        val = info["value"]
        key = f"radius:{val}"
        if key not in lookup:
            lookup[key] = token_name
    for token_name, info in typography_tokens.items():
        val = info["value"]
        key = f"font-size:{val}"
        if key not in lookup:
            lookup[key] = token_name
    output["valueLookup"] = lookup

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(
        json.dumps(output, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    print(
        f"✅ Design tokens extracted: "
        f"{len(color_tokens)} colors, {len(spacing_tokens)} spacing, "
        f"{len(radius_tokens)} radius, {len(typography_tokens)} typography "
        f"→ {out_path}",
        file=sys.stderr,
    )


if __name__ == "__main__":
    main()
