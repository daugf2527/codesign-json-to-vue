#!/usr/bin/env python3
"""
validate-anchors.py

校验 vision-result.json 中每个 anchorText 是否能在 lite.json 的 index.text 中命中。
命中失败的，用全角半角归一化 + 子串匹配 + 编辑距离找最接近的真实文本。

用法:
  python3 validate-anchors.py <vision-result.json> <lite.json> [--fix] [--out=validated.json]

不带 --fix: 只输出校验报告（不修改任何文件）
带 --fix:   输出修正后的 JSON 到 --out 指定的文件（默认 vision-result.validated.json）
"""
import argparse
import json
import math
import os
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


# ── 文本归一化（与 search-region.py 保持一致） ──
def norm_text(s: Any) -> str:
    if not s:
        return ""
    return re.sub(r"\s+", " ", str(s).strip()).lower()


# ── 全角→半角 归一化 ──
def to_half_width(s: str) -> str:
    result = []
    for ch in s:
        code = ord(ch)
        # 全角字符范围: U+FF01 - U+FF5E
        if 0xFF01 <= code <= 0xFF5E:
            result.append(chr(code - 0xFEE0))
        else:
            result.append(ch)
    return "".join(result)


# ── 深度归一化：trim + 空白合并 + 小写 + 全角转半角 ──
def deep_norm(s: Any) -> str:
    return norm_text(to_half_width(str(s or "")))


# ── Levenshtein 编辑距离 ──
def levenshtein(a: str, b: str) -> int:
    m, n = len(a), len(b)
    if m == 0:
        return n
    if n == 0:
        return m
    # 使用一维数组优化空间
    prev = list(range(n + 1))
    curr = [0] * (n + 1)
    for i in range(1, m + 1):
        curr[0] = i
        for j in range(1, n + 1):
            if a[i - 1] == b[j - 1]:
                curr[j] = prev[j - 1]
            else:
                curr[j] = 1 + min(prev[j], curr[j - 1], prev[j - 1])
        prev, curr = curr, prev
    return prev[n]


# ── 坐标距离计算（Y 轴优先，因为页面纵向排列） ──
def coord_dist(rect_a: Optional[List[float]], rect_b: Optional[List[float]]) -> float:
    if not rect_a or not rect_b:
        return float("inf")
    ay = rect_a[1] + rect_a[3] / 2
    by = rect_b[1] + rect_b[3] / 2
    ax = rect_a[0] + rect_a[2] / 2
    bx = rect_b[0] + rect_b[2] / 2
    return abs(ay - by) * 2 + abs(ax - bx)


# ── 在候选列表中找最接近的文本 ──
# coord_map: { text -> [rect, ...] }  从 lite.json nodes 构建
# hint_rect: 目标组件的大致坐标 [x,y,w,h]（可选）
def find_closest_match(target: str, candidates: List[str], coord_map: Optional[Dict], hint_rect: Optional[List[float]]) -> Optional[Dict]:
    nt = deep_norm(target)
    if not nt:
        return None

    # 1) 精确匹配（深度归一化后）
    exact_hits = [c for c in candidates if deep_norm(c) == nt]
    if len(exact_hits) == 1:
        return {"text": exact_hits[0], "type": "exact", "dist": 0}
    if len(exact_hits) > 1 and hint_rect and coord_map:
        return {"text": _pick_closest(exact_hits, coord_map, hint_rect), "type": "exact", "dist": 0}
    if len(exact_hits) > 1:
        return {"text": exact_hits[0], "type": "exact", "dist": 0}

    # 2) 子串匹配（优先选长度差最小的，同分时按坐标择优）
    sub_hits = []
    for c in candidates:
        nc = deep_norm(c)
        if nt in nc or nc in nt:
            sub_hits.append({"text": c, "diff": abs(len(nc) - len(nt))})
    if sub_hits:
        sub_hits.sort(key=lambda x: x["diff"])
        best_diff = sub_hits[0]["diff"]
        ties = [h for h in sub_hits if h["diff"] == best_diff]
        if len(ties) > 1 and hint_rect and coord_map:
            return {"text": _pick_closest([t["text"] for t in ties], coord_map, hint_rect), "type": "substring", "dist": best_diff}
        return {"text": ties[0]["text"], "type": "substring", "dist": best_diff}

    # 3) 编辑距离（容忍度 = max(3, 目标长度的 30%)，同分时按坐标择优）
    max_dist = max(3, math.ceil(len(nt) * 0.3))
    edit_hits = []
    for c in candidates:
        nc = deep_norm(c)
        if abs(len(nc) - len(nt)) > max_dist:
            continue
        d = levenshtein(nt, nc)
        if d <= max_dist:
            edit_hits.append({"text": c, "dist": d})
    if edit_hits:
        edit_hits.sort(key=lambda x: x["dist"])
        best_d = edit_hits[0]["dist"]
        ties = [h for h in edit_hits if h["dist"] == best_d]
        if len(ties) > 1 and hint_rect and coord_map:
            return {"text": _pick_closest([t["text"] for t in ties], coord_map, hint_rect), "type": "edit", "dist": best_d}
        return {"text": edit_hits[0]["text"], "type": "edit", "dist": edit_hits[0]["dist"]}

    return None


# ── 从多个同分候选中选坐标最近的 ──
def _pick_closest(text_list: List[str], coord_map: Dict, hint_rect: List[float]) -> str:
    best = text_list[0]
    best_dist = float("inf")
    for t in text_list:
        rects = coord_map.get(t)
        if not rects:
            continue
        for r in rects:
            d = coord_dist(r, hint_rect)
            if d < best_dist:
                best_dist = d
                best = t
    return best


# ── 校验单个 anchorText ──
def validate_anchor(anchor: Any, valid_texts: List[str], index_text: Dict, coord_map: Dict, hint_rect: Optional[List[float]]) -> Dict:
    if not anchor:
        return {"status": "skip"}
    dn = deep_norm(anchor)
    # 精确命中 index
    if norm_text(anchor) in index_text:
        return {"status": "hit", "original": anchor}
    # 深度归一化后命中
    if dn in index_text:
        return {"status": "hit", "original": anchor}
    # 子串命中 index
    for key in index_text.keys():
        if dn in key or key in dn:
            return {"status": "hit_contains", "original": anchor, "matchedKey": key}
    # 未命中，尝试模糊修正
    match = find_closest_match(anchor, valid_texts, coord_map, hint_rect)
    if match:
        return {"status": "fixable", "original": anchor, "suggestion": match["text"], "matchType": match["type"], "dist": match["dist"]}
    return {"status": "fail", "original": anchor}


def main():
    parser = argparse.ArgumentParser(description="校验 vision-result.json 中的锚点文本")
    parser.add_argument("vision_file", help="vision-result.json 文件路径")
    parser.add_argument("lite_file", help="lite.json 文件路径")
    parser.add_argument("--fix", action="store_true", help="执行修正并输出")
    parser.add_argument("--out", help="输出文件路径（默认: vision-result.validated.json）")
    args = parser.parse_args()

    with open(args.vision_file, "r", encoding="utf-8") as f:
        vision = json.load(f)
    with open(args.lite_file, "r", encoding="utf-8") as f:
        lite = json.load(f)

    index_text = lite.get("index", {}).get("text", {})
    valid_texts = list(index_text.keys())
    if not valid_texts:
        print("❌ lite.json 中没有 text index", file=sys.stderr)
        sys.exit(1)
    print(f"📖 lite.json 文本索引: {len(valid_texts)} 个唯一文本\n")

    # 构建 coord_map: text -> [rect, ...] 用于坐标辅助排序
    coord_map: Dict[str, List[List[float]]] = {}
    for n in lite.get("nodes", []):
        if n.get("txt") and n.get("r"):
            coord_map.setdefault(n["txt"], []).append(n["r"])

    # 收集所有需要校验的锚点
    checks = []
    for b in vision.get("blocks", []):
        if b.get("anchorText"):
            checks.append({"owner": f"block  {b.get('id')}", "field": "anchorText", "obj": b})
    for c in vision.get("components", []):
        if c.get("anchorText"):
            checks.append({"owner": f"comp   {c.get('id')}", "field": "anchorText", "obj": c})
        if (c.get("pattern") or {}).get("itemAnchor"):
            checks.append({"owner": f"comp   {c.get('id')}", "field": "pattern.itemAnchor", "obj": c["pattern"], "key": "itemAnchor"})

    # 逐条校验
    report = {"hit": 0, "hit_contains": 0, "fixable": 0, "fail": 0, "skip": 0, "total": len(checks)}
    fixes = []
    fails = []

    for chk in checks:
        key = chk.get("key", "anchorText")
        anchor = chk["obj"].get(key)
        # 尝试从 vision-result 中获取 hint 坐标
        hint_rect = chk["obj"].get("rect") or chk["obj"].get("hintRect")
        result = validate_anchor(anchor, valid_texts, index_text, coord_map, hint_rect)

        if result["status"] == "hit":
            report["hit"] += 1
            print(f'  ✅ {chk["owner"]} | "{anchor}"')
        elif result["status"] == "hit_contains":
            report["hit_contains"] += 1
            print(f'  ✅ {chk["owner"]} | "{anchor}" (子串命中 "{result["matchedKey"]}")')
        elif result["status"] == "fixable":
            report["fixable"] += 1
            print(f'  🔧 {chk["owner"]} | "{anchor}" → "{result["suggestion"]}" [{result["matchType"]}, dist={result["dist"]}]')
            fixes.append({**chk, "suggestion": result["suggestion"], "key": key})
        elif result["status"] == "fail":
            report["fail"] += 1
            print(f'  ❌ {chk["owner"]} | "{anchor}" (无候选)')
            fails.append(chk)
        else:
            report["skip"] += 1

    # 汇总报告
    hit_rate = f'{((report["hit"] + report["hit_contains"]) / report["total"] * 100):.1f}' if report["total"] > 0 else "N/A"
    fixable_rate = f'{((report["hit"] + report["hit_contains"] + report["fixable"]) / report["total"] * 100):.1f}' if report["total"] > 0 else "N/A"

    print(f"\n{'─' * 50}")
    print("📊 校验报告")
    print(f"   总锚点数:   {report['total']}")
    print(f"   精确命中:   {report['hit']}")
    print(f"   子串命中:   {report['hit_contains']}")
    print(f"   可修正:     {report['fixable']}")
    print(f"   无法匹配:   {report['fail']}")
    print(f"   直接命中率: {hit_rate}%")
    print(f"   可修正率:   {fixable_rate}%")

    # --fix 模式：应用修正并输出
    if args.fix and fixes:
        for f in fixes:
            f["obj"][f["key"]] = f["suggestion"]
        out_path = args.out or args.vision_file.replace(".json", ".validated.json")
        with open(out_path, "w", encoding="utf-8") as f:
            json.dump(vision, f, indent=2, ensure_ascii=False)
        print(f"\n💾 修正后文件: {out_path} (修正 {len(fixes)} 处)")
    elif fixes:
        print(f"\n💡 有 {len(fixes)} 处可自动修正，加 --fix 参数执行修正")

    if report["fail"] > 0:
        print(f"\n⚠️  {report['fail']} 处锚点无法自动匹配，需手动检查:")
        for f in fails:
            field = f.get("key", "anchorText")
            print(f'   - {f["owner"]}: "{f["obj"].get(field)}"')

    # 退出码: 有 fail 返回 1，全部可修正返回 0
    sys.exit(1 if report["fail"] > 0 else 0)


if __name__ == "__main__":
    main()
