#!/usr/bin/env python3
"""
search-region.py - 锚点文本 → lite.json 精确坐标对齐

用法:
  python3 search-region.py <lite.json> --title=... [--legend=a,b] [--debug=2]
"""
import argparse
import json
import math
import os
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


def is_obj(x: Any) -> bool:
    return x is not None and isinstance(x, dict)


def norm_text(s: Any) -> str:
    if not s:
        return ""
    return re.sub(r"\s+", " ", str(s).strip()).lower()


def get_text(n: Dict) -> str:
    return n.get("txt") or n.get("text") or n.get("content") or (n.get("name") if n.get("t") == "text" else "") or ""


def get_local_rect(n: Dict) -> Optional[List[float]]:
    r = n.get("r") or n.get("rect")
    if isinstance(r, list) and len(r) == 4:
        return [float(x) for x in r]
    if is_obj(r):
        return [num(r.get("x")), num(r.get("y")), num(r.get("width")), num(r.get("height"))]
    return None


def get_type(n: Dict) -> str:
    return str(n.get("t") or "")


def rect_center(r: List[float]) -> Tuple[float, float]:
    return (r[0] + r[2] / 2, r[1] + r[3] / 2)


def rect_area(r: List[float]) -> float:
    return r[2] * r[3]


def rect_union(rects: List[List[float]]) -> Optional[List[float]]:
    if not rects:
        return None
    x0, y0, x1, y1 = float("inf"), float("inf"), float("-inf"), float("-inf")
    for r in rects:
        if r[0] < x0:
            x0 = r[0]
        if r[1] < y0:
            y0 = r[1]
        if r[0] + r[2] > x1:
            x1 = r[0] + r[2]
        if r[1] + r[3] > y1:
            y1 = r[1] + r[3]
    return [x0, y0, x1 - x0, y1 - y0]


def contains_rect(outer: List[float], inner: List[float], margin: float = 0) -> bool:
    return (
        inner[0] >= outer[0] - margin
        and inner[1] >= outer[1] - margin
        and inner[0] + inner[2] <= outer[0] + outer[2] + margin
        and inner[1] + inner[3] <= outer[1] + outer[3] + margin
    )


def dist2(p1: Tuple[float, float], p2: Tuple[float, float]) -> float:
    dx, dy = p1[0] - p2[0], p1[1] - p2[1]
    return dx * dx + dy * dy


def clamp01(x: float) -> float:
    return max(0, min(1, x))


def num(v: Any) -> float:
    if isinstance(v, (int, float)):
        return v
    try:
        return float(v)
    except (ValueError, TypeError):
        return 0


def is_long_bar_shape(n: Dict, abs_rect_fn) -> bool:
    r = abs_rect_fn(n.get("id"))
    if not r:
        return False
    w, h = r[2], r[3]
    return w / h >= 4.5 and h <= 80


def looks_numeric_text(txt: str) -> bool:
    return bool(re.search(r"\d", txt)) and len(txt) <= 12


def load_lite(file: str) -> Dict:
    with open(file, "r", encoding="utf-8") as f:
        lite = json.load(f)
    if not lite or not isinstance(lite.get("nodes"), list) or not lite.get("children") or not lite.get("index"):
        raise ValueError("lite.json 结构不符合预期：需要 nodes/children/index")
    return lite


def build_by_id(lite: Dict) -> Dict[str, Dict]:
    return {n["id"]: n for n in lite.get("nodes", [])}


def make_abs_rect(by_id: Dict[str, Dict], root_offset_xy: List[float]):
    def abs_rect(node_id: str) -> Optional[List[float]]:
        n = by_id.get(node_id)
        if not n or not n.get("r"):
            return None
        return [n["r"][0] + root_offset_xy[0], n["r"][1] + root_offset_xy[1], n["r"][2], n["r"][3]]
    return abs_rect


def collect_text_ids(lite: Dict, query: str, mode: str = "contains", max_hits: int = 200) -> List[str]:
    q = norm_text(query)
    if not q:
        return []
    idx = lite.get("index", {}).get("text", {})
    if mode == "exact":
        # 精确匹配：对 index 键也归一化
        for key, ids in idx.items():
            if norm_text(key) == q:
                return ids[:max_hits]
        return []
    hits = []
    for key, ids in idx.items():
        if q in norm_text(key):  # contains 匹配：对 index 键归一化
            hits.extend(ids)
            if len(hits) >= max_hits:
                break
    return hits


def find_title(lite: Dict, query: str, mode: str) -> List[Dict]:
    q = norm_text(query)
    # 优先使用索引查找
    if lite.get("index", {}).get("text"):
        ids = collect_text_ids(lite, query, mode)
        by_id = {n["id"]: n for n in lite.get("nodes", [])}
        return [by_id[i] for i in ids if i in by_id]
    # 降级：遍历所有节点
    hits = []
    for n in lite.get("nodes", []):
        txt = norm_text(get_text(n))
        if not txt:
            continue
        if (mode == "exact" and txt == q) or (mode != "exact" and q in txt):
            hits.append(n)
    return hits


def ancestors(by_id: Dict[str, Dict], start_id: str, max_up: int = 18) -> List[str]:
    out = []
    cur = by_id.get(start_id)
    step = 0
    while cur and step < max_up:
        out.append(cur["id"])
        pid = cur.get("pid") or cur.get("parent_id")
        if not pid:
            break
        cur = by_id.get(pid)
        step += 1
    return out


def spatial_region(
    lite: Dict,
    by_id: Dict[str, Dict],
    abs_rect_fn,
    title_id: str,
    legend_terms: List[str],
    debug: int = 0,
    expand_steps: int = 2,
    near_radius: float = 280,
    keep_top_k: int = 100,
    styles: Optional[Dict] = None,
) -> Optional[Dict]:
    styles = styles or {}
    title_node = by_id.get(title_id)
    tr = abs_rect_fn(title_id)
    if not title_node or not tr:
        return None
    title_c = rect_center(tr)
    title_text = norm_text(get_text(title_node))
    title_style = styles.get(title_id, {})
    title_font_size = title_style.get("font", {}).get("sz", 14)
    title_font_weight = title_style.get("font", {}).get("w", "Regular")

    # 绝对像素，不缩放
    root_rect = lite.get("meta", {}).get("root_rect", [0, 0, 0, 0])
    page_w, page_h = root_rect[2] or 1512, root_rect[3] or 982
    scale_x, scale_y, scale_area = 1.0, 1.0, 1.0
    is_mobile = page_w < 768

    base_nr = near_radius if near_radius > 0 else 280
    raw_radius = round(base_nr * scale_x)
    min_radius = min(max(100, round(page_w * 0.25)), base_nr)
    max_radius = min(base_nr, round(page_w * 0.5))
    effective_radius = max(min_radius, min(raw_radius, max_radius))
    if debug >= 2:
        print(f"[D2] scaleX={scale_x:.3f}, scaleY={scale_y:.3f}, isMobile={is_mobile}, effectiveRadius={effective_radius}")

    all_nodes = lite.get("nodes", [])
    scored = []
    excluded_same_text = 0
    for n in all_nodes:
        r = abs_rect_fn(n.get("id"))
        if not r:
            continue
        c = rect_center(r)
        d = math.sqrt(dist2(c, title_c))
        if d > effective_radius:
            continue
        t = get_type(n)
        if t not in ("text", "shape", "group"):
            continue
        # 优化4: 排除与标题文本相同但样式不同的节点
        if t == "text" and n.get("id") != title_id:
            txt = norm_text(get_text(n))
            if txt == title_text:
                node_style = styles.get(n.get("id"), {})
                node_font_size = node_style.get("font", {}).get("sz", 14)
                node_font_weight = node_style.get("font", {}).get("w", "Regular")
                if node_font_size != title_font_size or node_font_weight != title_font_weight:
                    excluded_same_text += 1
                    continue
        # 优化5: 排除宽度接近页面宽度的大型背景shape
        if t == "shape":
            root_width = lite.get("meta", {}).get("root_rect", [0, 0, page_w, 0])[2] or page_w
            if r[2] >= root_width * 0.9:
                continue
        s = 0
        if n.get("id") == title_id:
            s += 100
        if t == "shape":
            if is_long_bar_shape(n, abs_rect_fn):
                s += 25
            else:
                w, h = r[2], r[3]
                if w > 50 * scale_x and h >= 5 * scale_x and h <= 30 * scale_x:
                    s += 8
                else:
                    s += 2
        if t == "text":
            txt = get_text(n)
            if looks_numeric_text(txt):
                s += 12
            for term in legend_terms:
                if term and term in txt:
                    s += 20
                    break
            if len(txt) <= 6:
                s += 2
        s += max(0, 15 - d / (30 * scale_x))
        area = rect_area(r)
        if area > 100000 * scale_area:
            s -= 15
        if area > 200000 * scale_area:
            s -= 30
        if s > 0:
            scored.append({"id": n.get("id"), "t": t, "r": r, "s": s, "d": d, "area": area})
    if debug >= 2 and excluded_same_text > 0:
        print(f"[D2] 排除同名但样式不同的节点: {excluded_same_text}个")
    scored.sort(key=lambda x: x["s"], reverse=True)
    seeds = scored[:keep_top_k]
    if debug >= 2:
        print(f"[D2] spatial seeds={len(seeds)}")
    region_ids = {title_id}
    region_rects = [tr]
    scores = sorted([x["s"] for x in seeds], reverse=True)
    p75 = scores[min(len(scores) - 1, max(0, int(len(scores) * 0.25)))] if len(scores) > 4 else 10
    p50 = scores[min(len(scores) - 1, max(0, int(len(scores) * 0.5)))] if len(scores) > 4 else 6
    if debug >= 2:
        print(f"[D2] 自适应阈值: p75={p75:.1f}, p50={p50:.1f}")
    for x in seeds:
        if x["id"] == title_id:
            continue
        if x["s"] >= p75:
            region_ids.add(x["id"])
            region_rects.append(x["r"])

    def rect_expand(r: List[float], pad: float) -> List[float]:
        return [r[0] - pad, r[1] - pad, r[2] + pad * 2, r[3] + pad * 2]

    for step in range(expand_steps):
        cur = rect_union(region_rects)
        if not cur:
            break
        exp = rect_expand(cur, (80 + step * 40) * scale_x)
        added = 0
        for x in seeds:
            if x["id"] in region_ids:
                continue
            if contains_rect(exp, x["r"], 0):
                if x["s"] >= p50:
                    region_ids.add(x["id"])
                    region_rects.append(x["r"])
                    added += 1
        if debug >= 2:
            print(f"[D2] spatial expand step={step} added={added} regionCount={len(region_ids)} union={rect_union(region_rects)}")
        if added == 0:
            break

    region = rect_union(region_rects)
    if not region:
        return None
    legend_hit, value_like, text_total, bars = 0, 0, 0, 0
    text_preview = []
    for node_id in region_ids:
        n = by_id.get(node_id)
        if not n:
            continue
        t = get_type(n)
        if t == "shape" and is_long_bar_shape(n, abs_rect_fn):
            bars += 1
        if t == "text":
            text_total += 1
            txt = get_text(n)
            if looks_numeric_text(txt):
                value_like += 1
            for term in legend_terms:
                if term and term in txt:
                    legend_hit += 1
                    break
            if len(text_preview) < 40:
                text_preview.append(txt)
    region_area = rect_area(region)
    root_area_rect = lite.get("meta", {}).get("root_rect") or root_rect
    root_area = rect_area(root_area_rect) if root_area_rect else 1
    area_ratio = region_area / root_area if root_area else 0
    node_density = len(region_ids) / (region_area / 10000) if region_area else 0
    has_title = 1
    legend_rate = legend_hit / len(legend_terms) if legend_terms else 0.5
    bar_density = bars / max(1, len(region_ids))
    evidence_score = (value_like + legend_hit * 2 + bars * 3) / max(1, text_total)
    confidence = clamp01(
        has_title * 0.3 + legend_rate * 0.2 + bar_density * 0.2 + evidence_score * 0.2 + (1 - area_ratio) * 0.1
    )
    warnings = []
    if len(region_ids) < 3:
        warnings.append("节点过少")
    if area_ratio > 0.8:
        warnings.append("区域过大")
    if bars == 0 and value_like < 3:
        warnings.append("证据不足")
    if debug >= 2:
        print(f"[D2] 质量评估:")
        print(f"  - 面积比例: {area_ratio * 100:.1f}%")
        print(f"  - 节点密度: {node_density:.2f} 个/万px²")
        print(f"  - 置信度: {confidence * 100:.1f}%")
        if warnings:
            print(f"  - 警告: {', '.join(warnings)}")
    return {
        "titleId": title_id,
        "source": "spatial",
        "rect": region,
        "regionCount": len(region_ids),
        "anchors": {"title": 1, "legend": legend_hit, "valueLike": value_like, "textTotal": text_total, "bars": bars},
        "quality": {"confidence": confidence, "areaRatio": area_ratio, "nodeDensity": node_density, "warnings": warnings},
        "dump": {"textPreview": text_preview},
    }


# 优化6: 查找包含标题的最小容器 shape
def find_container_rect(lite: Dict, by_id: Dict[str, Dict], abs_rect_fn, title_id: str, root_offset_xy: List[float], styles: Optional[Dict], debug: int = 0) -> Optional[Dict]:
    tr = abs_rect_fn(title_id)
    if not tr:
        return None
    title_center_x, title_center_y = tr[0] + tr[2] / 2, tr[1] + tr[3] / 2
    title_area = tr[2] * tr[3]
    rr = lite.get("meta", {}).get("root_rect", [0, 0, 0, 0])
    root_area = (rr[2] or 1512) * (rr[3] or 982)
    min_container_area_strict = title_area * 4
    min_container_area_styled = title_area * 1.2
    all_candidates = []
    for n in lite.get("nodes", []):
        if n.get("t") != "shape":
            continue
        r = abs_rect_fn(n.get("id"))
        if not r or r[2] <= 0 or r[3] <= 0:
            continue
        # 标题中心必须在此 shape 内
        if title_center_x >= r[0] and title_center_x <= r[0] + r[2] and title_center_y >= r[1] and title_center_y <= r[1] + r[3]:
            area = r[2] * r[3]
            if area >= root_area * 0.5:
                continue
            s = (styles or {}).get(n.get("id"), {})
            has_fill = isinstance(s.get("f"), list) and len(s.get("f", [])) > 0
            has_radius = s.get("rad") is not None
            has_border = isinstance(s.get("b"), list) and len(s.get("b", [])) > 0
            is_container = has_fill or has_radius or has_border
            # 有明确样式的 shape 使用更宽松的面积门槛，避免过滤掉小背景
            effective_min = min_container_area_styled if is_container else min_container_area_strict
            if area < effective_min:
                continue
            all_candidates.append({"id": n.get("id"), "name": n.get("n") or "(unnamed)", "rect": r, "area": area, "isContainer": is_container})
    if not all_candidates:
        return None
    containers = [c for c in all_candidates if c["isContainer"]]
    pool = containers if containers else all_candidates
    pool.sort(key=lambda x: x["area"])
    best = pool[0]
    if debug >= 1:
        tag = "容器" if best["isContainer"] else "fallback"
        print(f"[D1] {tag}: {best['name']}, 尺寸={best['rect'][2]}×{best['rect'][3]}, 有样式={best['isContainer']}")
    return best


def main():
    parser = argparse.ArgumentParser(description="锚点文本 → lite.json 精确坐标对齐")
    parser.add_argument("file", help="lite.json 文件路径")
    parser.add_argument("--title", "-t", required=True, help="标题查询")
    parser.add_argument("--legend", help="图例关键词（逗号分隔）")
    parser.add_argument("--mode", default="contains", help="匹配模式（exact/contains）")
    parser.add_argument("--top", type=int, default=5, help="返回候选数")
    parser.add_argument("--debug", type=int, default=0, help="调试级别")
    parser.add_argument("--dump", type=int, default=0, help="dump 详情")
    parser.add_argument("--expand-steps", type=int, default=2, help="扩展步数")
    parser.add_argument("--near-radius", type=float, default=280, help="近邻半径")
    parser.add_argument("--keep-top-k", type=int, default=100, help="保留种子数")
    args = parser.parse_args()

    lite = load_lite(args.file)
    style_file = args.file.replace(".lite.json", ".style.json")
    styles = {}
    try:
        with open(style_file, "r", encoding="utf-8") as f:
            styles = json.load(f).get("styles", {})
    except Exception:
        pass
    by_id = build_by_id(lite)
    rr = lite.get("meta", {}).get("root_rect")
    root_offset_xy = [num(rr[0]) if rr else 0, num(rr[1]) if rr else 0] if isinstance(rr, list) and len(rr) >= 2 else [0, 0]
    abs_rect_fn = make_abs_rect(by_id, root_offset_xy)
    debug = args.debug
    dump = args.dump
    legend_terms = [norm_text(t) for t in re.split(r"[,\s]+", args.legend or "") if t]

    if debug >= 1:
        print(f"[D1] file = {args.file}")
        print(f'[D1] query title = "{args.title}" legendTerms = {legend_terms}')
        print(f"[D1] meta: {lite.get('meta')}")
        print(f"[D1] params: {{ mode: '{args.mode}', top: {args.top}, debug: {debug} }}")

    title_hits = find_title(lite, args.title, args.mode)
    if not title_hits:
        print(
            json.dumps(
                {
                    "ok": False,
                    "error": "TITLE_NOT_FOUND",
                    "query": {"title": args.title, "legend": args.legend or ""},
                    "candidates": [],
                },
                indent=2,
                ensure_ascii=False,
            )
        )
        return

    if debug >= 1:
        print(f"[D1] title hits = {len(title_hits)}")
    if debug >= 2:
        print("[D2] title hit nodes:", [{"id": n["id"], "txt": get_text(n)} for n in title_hits])

    # 优化1: 样式评分（只用于标题筛选）
    def select_best_title(candidates: List[Dict]) -> Dict:
        if len(candidates) == 1:
            return candidates[0]
        scored = []
        for n in candidates:
            txt = get_text(n)
            r = abs_rect_fn(n.get("id"))
            if not r:
                continue
            style = styles.get(n.get("id"), {})
            font_size = style.get("font", {}).get("sz", 14)
            font_weight = style.get("font", {}).get("w", "Regular")
            score = 0
            if len(txt) > 30:
                score -= 1000
            score += font_size * 10
            if font_weight == "Medium":
                score += 30
            if font_weight == "Bold":
                score += 50
            score -= r[1] / 100
            scored.append({"node": n, "score": score, "fontSize": font_size, "fontWeight": font_weight, "y": r[1], "txt": txt})
        scored = [s for s in scored if s]
        scored.sort(key=lambda x: x["score"], reverse=True)
        if debug >= 2:
            print("[D2] 标题候选评分:")
            for s in scored[:3]:
                print(f'  - "{s["txt"]}" 得分={s["score"]:.1f} (字号={s["fontSize"]}, 粗细={s["fontWeight"]})')
        return scored[0]["node"] if scored else candidates[0]

    best_title = select_best_title(title_hits)
    if debug >= 2 and len(title_hits) > 1:
        print(f'[D2] 选择: "{get_text(best_title)}"')

    reg = spatial_region(
        lite=lite,
        by_id=by_id,
        abs_rect_fn=abs_rect_fn,
        title_id=best_title.get("id"),
        legend_terms=legend_terms,
        debug=debug,
        expand_steps=args.expand_steps,
        near_radius=args.near_radius,
        keep_top_k=args.keep_top_k,
        styles=styles,
    )

    # 优化6: 查找容器shape作为精确边界
    container = find_container_rect(lite, by_id, abs_rect_fn, best_title.get("id"), root_offset_xy, styles, debug)

    results = []
    if reg:
        if container:
            reg["containerRect"] = container["rect"]
            reg["containerName"] = container["name"]
            if debug >= 1:
                print(f"[D1] 容器Rectangle: {container['name']}, 尺寸={container['rect'][2]}×{container['rect'][3]}")
        # 优化3: 区域大小检查
        root_rect = lite.get("meta", {}).get("root_rect") or [0, 0, 1000, 1000]
        root_width = root_rect[2] or 1000
        region_width = reg["rect"][2]
        if region_width >= root_width * 0.95:
            reg["quality"]["warnings"].append("⚠️ 区域宽度接近页面宽度")
            reg["quality"]["confidence"] *= 0.3
            if debug >= 1:
                print(f"[D1] 警告: 区域宽度{region_width}接近页面宽度{root_width}")
        if reg["quality"]["areaRatio"] > 0.6:
            reg["quality"]["warnings"].append("⚠️ 区域面积过大")
            reg["quality"]["confidence"] *= 0.4
        results.append(reg)

    results.sort(key=lambda a: (a["anchors"]["bars"] * 3 + a["anchors"]["legend"] * 2 + a["anchors"]["valueLike"], -rect_area(a["rect"])), reverse=True)

    out = {
        "ok": True,
        "error": None,
        "query": {"title": args.title, "legend": args.legend or ""},
        "meta": lite.get("meta", {}),
        "candidates": [
            {
                "source": x["source"],
                "titleId": x["titleId"],
                "rect": x["rect"],
                "containerRect": x.get("containerRect"),
                "containerName": x.get("containerName"),
                "anchors": x["anchors"],
                "regionCount": x["regionCount"],
                "quality": x["quality"],
                **({"dump": x["dump"]} if dump else {}),
            }
            for x in results[: args.top]
        ],
    }
    print(json.dumps(out, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
