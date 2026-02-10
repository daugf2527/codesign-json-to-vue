#!/usr/bin/env python3
"""
CoDesign / Sketch 导出 JSON 精简脚本 v5（两文件 + 目录树 + 树压缩）

输出：
1) <name>.lite.json  —— 第二步检索用（nodes + children + index + collapsed）
2) <name>.style.json —— 样式用（按 nodeId 存 fill/border/gradient/shadow/effects 等）

关键策略：
- nodes 扁平化（合并 root.layers + root.groups）
- rect 统一压成 [x,y,w,h]
- 删除 css、重复字段、空字段
- 颜色统一压为 #AARRGGBB（8位，便于一致性与体积）
- collapseGroups：合并无意义中间层 group
"""
import argparse
import json
import os
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple, Union


# ---------- utils ----------
def is_obj(x: Any) -> bool:
    return x is not None and isinstance(x, dict)


def to_rect_array(rect: Any) -> Optional[List[float]]:
    if not rect:
        return None
    # 兼容可能出现 x/y/width/height 在节点上
    x = rect.get("x") if isinstance(rect, dict) else rect[0] if isinstance(rect, (list, tuple)) else 0
    y = rect.get("y") if isinstance(rect, dict) else rect[1] if isinstance(rect, (list, tuple)) else 0
    w = rect.get("width", rect.get("w")) if isinstance(rect, dict) else rect[2] if isinstance(rect, (list, tuple)) else 0
    h = rect.get("height", rect.get("h")) if isinstance(rect, dict) else rect[3] if isinstance(rect, (list, tuple)) else 0
    return [num(x), num(y), num(w), num(h)]


def num(v: Any) -> float:
    if isinstance(v, (int, float)):
        return v
    try:
        n = float(v)
        return n
    except (ValueError, TypeError):
        return 0


def rect_area(r: List[float]) -> float:
    return max(0, r[2]) * max(0, r[3])


def rect_union(rects: List[List[float]]) -> Optional[List[float]]:
    if not rects:
        return None
    min_x, min_y = float("inf"), float("inf")
    max_x, max_y = float("-inf"), float("-inf")
    for r in rects:
        if not r:
            continue
        x1, y1 = r[0], r[1]
        x2, y2 = r[0] + r[2], r[1] + r[3]
        min_x, min_y = min(min_x, x1), min(min_y, y1)
        max_x, max_y = max(max_x, x2), max(max_y, y2)
    if min_x == float("inf"):
        return None
    return [min_x, min_y, max_x - min_x, max_y - min_y]


def rect_intersect_area(a: List[float], b: List[float]) -> float:
    ax2, ay2 = a[0] + a[2], a[1] + a[3]
    bx2, by2 = b[0] + b[2], b[1] + b[3]
    ix1, iy1 = max(a[0], b[0]), max(a[1], b[1])
    ix2, iy2 = min(ax2, bx2), min(ay2, by2)
    iw, ih = max(0, ix2 - ix1), max(0, iy2 - iy1)
    return iw * ih


def rect_iou(a: List[float], b: List[float]) -> float:
    inter = rect_intersect_area(a, b)
    ua = rect_area(a) + rect_area(b) - inter
    return inter / ua if ua > 0 else 0


def norm_text(s: Any) -> str:
    if not s:
        return ""
    return re.sub(r"\s+", " ", str(s).strip())


def should_keep_key(k: str, v: Any) -> bool:
    if v is None:
        return False
    if isinstance(v, list) and len(v) == 0:
        return False
    if is_obj(v) and len(v) == 0:
        return False
    return True


# ---------- color: output #AARRGGBB ----------
def to_hex2(n: int) -> str:
    return format(max(0, min(255, round(n))), "02X")


def parse_color_to_aarrggbb(color: Any) -> Optional[str]:
    if not is_obj(color):
        return None
    # 优先 argb-hex / color-hex
    hex_str = color.get("argb-hex") or color.get("color-hex")
    if isinstance(hex_str, str) and hex_str.startswith("#"):
        # 去掉后面的 " 100%"
        token = hex_str.split()[0].strip()
        raw = token.replace("#", "").upper()
        if len(raw) == 8:
            # CoDesign argb-hex 字段固定为 AARRGGBB 格式（Alpha + Red + Green + Blue）
            # 示例: #FF999999 = 不透明灰色, #80FF0000 = 半透明红色
            # 下游 normalize_color() 负责转换为 CSS 标准格式（去 alpha 或转 RRGGBBAA）
            return f"#{raw}"
        if len(raw) == 6:
            # 如果 color-hex 带百分比，取 alpha；否则 alpha=FF
            match = re.search(r"\s(\d+)%$", hex_str)
            a = round(int(match.group(1)) / 100 * 255) if match else 255
            return f"#{to_hex2(a)}{raw}"
    # fallback: r,g,b,a
    if color.get("r") is not None and color.get("g") is not None and color.get("b") is not None:
        a = round(num(color.get("a", 1)) * 255) if color.get("a") is not None else 255
        return f"#{to_hex2(a)}{to_hex2(color['r'])}{to_hex2(color['g'])}{to_hex2(color['b'])}"
    return None


# ---------- style simplification ----------
def simplify_fill(fill: Any) -> Optional[Dict]:
    if not is_obj(fill):
        return None
    if fill.get("fillType") == "color" and fill.get("color"):
        c = parse_color_to_aarrggbb(fill["color"])
        return {"t": "c", "c": c} if c else None
    if fill.get("fillType") == "gradient" and fill.get("gradient"):
        g = fill["gradient"]
        stops = g.get("colorStops") or g.get("stops") or []
        s_stops = [{"p": num(s["position"]), "c": parse_color_to_aarrggbb(s.get("color"))} for s in stops]
        s_stops = [s for s in s_stops if s["c"]]
        return {"t": "g", "gt": g.get("type", "linear"), "from": g.get("from"), "to": g.get("to"), "s": s_stops}
    if fill.get("fillType") == "image":
        src = fill.get("imageURL") or fill.get("imageName")
        return {"t": "i", "src": src} if src else {"t": "i"}
    return None


def simplify_border(border: Any) -> Optional[Dict]:
    if not is_obj(border):
        return None
    c = parse_color_to_aarrggbb(border.get("color"))
    out = {"w": num(border.get("thickness")), "p": border.get("position", "center")}
    if c:
        out["c"] = c
    return out


def simplify_effects(node: Dict) -> Optional[Dict]:
    out = {}
    if node.get("shadows"):
        out["sh"] = node["shadows"]
    if node.get("effects"):
        out["ef"] = node["effects"]
    return out if out else None


# ---------- flatten & normalize ----------
def flatten_root(root: Dict) -> List[Dict]:
    layers = root.get("layers") or []
    groups = root.get("groups") or []
    return layers + groups


def simplify_node_base(node: Dict) -> Dict:
    # lite node（用于检索）
    node_id = node.get("object_id")
    pid = node.get("parent_id")
    t = node.get("type")
    r = to_rect_array(node.get("rect") or {"x": node.get("x"), "y": node.get("y"), "width": node.get("width"), "height": node.get("height")})
    lite = {"id": node_id, "pid": pid, "t": t, "n": node.get("name", ""), "r": r}
    if node.get("layerIndex") is not None:
        lite["idx"] = node["layerIndex"]
    if node.get("rotation") and num(node["rotation"]) != 0:
        lite["rot"] = num(node["rotation"])
    if node.get("opacity") is not None and num(node["opacity"]) != 1:
        lite["op"] = num(node["opacity"])
    # text content（检索用强依赖）
    if t == "text":
        lite["txt"] = norm_text(node.get("content") or node.get("name") or "")
    # 清理空字段
    return {k: v for k, v in lite.items() if should_keep_key(k, v)}


def extract_style(node: Dict) -> Optional[Dict]:
    # style 只在需要还原时使用，按 nodeId 存
    t = node.get("type")
    style: Dict[str, Any] = {}
    # radius
    if node.get("radius") is not None:
        style["rad"] = node["radius"]
    # fills
    if node.get("fills"):
        fills = [simplify_fill(f) for f in node["fills"]]
        fills = [f for f in fills if f]
        if fills:
            style["f"] = fills
    # borders
    if node.get("borders"):
        borders = [simplify_border(b) for b in node["borders"]]
        borders = [b for b in borders if b]
        if borders:
            style["b"] = borders
    # text style
    if t == "text":
        c = parse_color_to_aarrggbb(node.get("color"))
        if c:
            style["c"] = c
        font = {}
        fam = node.get("fontFace") or node.get("fontFamily")
        if fam:
            font["fam"] = fam
        if node.get("fontSize"):
            font["sz"] = num(node["fontSize"])
        if node.get("fontWeight"):
            font["w"] = node["fontWeight"]
        if node.get("textAlign"):
            font["al"] = node["textAlign"]
        if node.get("lineHeight"):
            font["lh"] = num(node["lineHeight"])
        if node.get("letterSpacing"):
            font["ls"] = num(node["letterSpacing"])
        if font:
            style["font"] = font
    # effects
    fx = simplify_effects(node)
    if fx:
        style.update(fx)
    # 只有非空才返回
    return style if style else None


# ---------- build children & indexes ----------
def build_children(nodes: List[Dict]) -> Dict[str, List[str]]:
    children: Dict[str, List[str]] = {}
    for n in nodes:
        pid = n.get("pid") or "__root__"
        children.setdefault(pid, []).append(n["id"])
    return children


def build_index(nodes: List[Dict]) -> Dict[str, Any]:
    text: Dict[str, List[str]] = {}
    node_type: Dict[str, List[str]] = {}
    for n in nodes:
        t = n.get("t")
        node_type.setdefault(t, []).append(n["id"])
        if t == "text" and n.get("txt"):
            text.setdefault(n["txt"], []).append(n["id"])
    return {"text": text, "type": node_type}


# ---------- collapse groups ----------
def default_collapse_name(name: str) -> bool:
    if not name:
        return True
    return bool(re.match(r"^(group\b|path\b|rectangle\b|shape\b|copy\b)", name.strip(), re.IGNORECASE))


def is_visually_empty_style(style: Optional[Dict]) -> bool:
    if not style:
        return True
    if style.get("f"):
        return False
    if style.get("b"):
        return False
    if style.get("sh") or style.get("ef"):
        return False
    if style.get("rad") is not None:
        return False
    return True


def collapse_groups(nodes: List[Dict], styles: Dict[str, Dict], children: Dict[str, List[str]], iou_threshold: float = 0.95):
    by_id: Dict[str, Dict] = {n["id"]: n for n in nodes}
    collapsed: Dict[str, Optional[str]] = {}
    # 迭代折叠，直到稳定
    changed = True
    while changed:
        changed = False
        for n in nodes:
            if not n or n.get("t") != "group":
                continue
            cid_list = children.get(n["id"])
            if not cid_list:
                continue
            st = styles.get(n["id"])
            if not is_visually_empty_style(st):
                continue
            if not default_collapse_name(n.get("n")):
                continue
            # 子节点 rect union
            child_rects = [by_id.get(cid, {}).get("r") for cid in cid_list]
            child_rects = [r for r in child_rects if r]
            u = rect_union(child_rects)
            if not u or not n.get("r"):
                continue
            ok = len(cid_list) == 1 or rect_iou(n["r"], u) >= iou_threshold or abs(rect_area(n["r"]) - rect_area(u)) / max(1, rect_area(n["r"])) < 0.05
            if not ok:
                continue
            # 执行折叠：把 children 提升到 n.pid
            new_pid = n.get("pid") or "__root__"
            old_pid = n["id"]
            # 1) 从 new_pid children 中确保存在
            if new_pid not in children:
                children[new_pid] = []
            # 2) 把 old_pid 的 children 挂到 newPid，并修改它们的 pid
            for cid in cid_list:
                child = by_id.get(cid)
                if child:
                    child["pid"] = n.get("pid")
                children[new_pid].append(cid)
            # 3) 清空 oldPid children
            children[old_pid] = []
            # 4) 记录折叠关系
            collapsed[n["id"]] = n.get("pid")
            # 5) 标记该 group 为删除
            n["__dead"] = True
            changed = True
        if changed:
            # 移除 dead nodes
            alive = [n for n in nodes if not n.get("__dead")]
            nodes.clear()
            nodes.extend(alive)
            # 重建 byId
            by_id.clear()
            for nn in nodes:
                by_id[nn["id"]] = nn
            # 顺便清理 children 中指向 dead 的 id
            for pid in list(children.keys()):
                children[pid] = [i for i in children[pid] if i in by_id]
    return {"nodes": nodes, "children": children, "collapsed": collapsed}


# ---------- main ----------
def main():
    parser = argparse.ArgumentParser(description="CoDesign JSON 精简脚本")
    parser.add_argument("input_file", help="输入文件")
    parser.add_argument("out_prefix", nargs="?", help="输出前缀（可选，默认从输入文件推断）")
    parser.add_argument("--debug", type=int, default=0, help="调试级别 (0=关闭, 1=基本, 2=详细)")
    parser.add_argument("--iou", type=float, default=0.95, help="IoU阈值 (默认: 0.95)")
    parser.add_argument("--no-collapse", action="store_true", help="禁用树压缩")
    args = parser.parse_args()

    input_file = args.input_file
    out_prefix = args.out_prefix or re.sub(r"\.json$", "", input_file, flags=re.IGNORECASE)
    debug = args.debug
    iou_threshold = args.iou
    no_collapse = args.no_collapse

    if not os.path.exists(input_file):
        print(f"❌ 文件不存在: {input_file}", file=sys.stderr)
        sys.exit(1)

    if debug >= 1:
        print(f"[D1] 调试模式: {debug}")
        print(f"[D1] 输入文件: {input_file}")
        print(f"[D1] 输出前缀: {out_prefix}")
        print(f"[D1] IoU阈值: {iou_threshold}")
        print(f"[D1] 树压缩: {not no_collapse}")

    print(f"📖 读取: {input_file}")
    try:
        with open(input_file, "r", encoding="utf-8") as f:
            root = json.load(f)
    except Exception as e:
        print(f"❌ JSON解析失败: {e}", file=sys.stderr)
        sys.exit(1)

    original_size = os.path.getsize(input_file)

    # meta
    root_id = root.get("object_id") or "root"
    meta = {
        "version": "codesign-lite-5",
        "rootId": root_id,
        "name": root.get("name", ""),
        "page_id": root.get("page_id", ""),
        "page_name": root.get("page_name", ""),
        "slug": root.get("slug", ""),
        "root_rect": to_rect_array(
            root.get("rect") or {"x": root.get("x"), "y": root.get("y"), "width": root.get("width"), "height": root.get("height")}
        ),
    }

    # flatten
    raw_nodes = flatten_root(root)
    print(f"🧱 节点数量(原始扁平): {len(raw_nodes)}")
    if debug >= 2:
        from collections import Counter
        type_stats = Counter(n.get("type", "unknown") for n in raw_nodes)
        print(f"[D2] 原始节点类型分布: {dict(type_stats)}")

    # simplify nodes + collect styles
    nodes: List[Dict] = []
    styles: Dict[str, Dict] = {}
    skipped_no_rect = 0
    for rn in raw_nodes:
        if not rn or not rn.get("object_id"):
            continue
        lite = simplify_node_base(rn)
        if not lite.get("r"):
            skipped_no_rect += 1
            continue
        nodes.append(lite)
        st = extract_style(rn)
        if st:
            styles[lite["id"]] = st

    if debug >= 1:
        print(f"[D1] 简化后节点: {len(nodes)}, 跳过(无rect): {skipped_no_rect}")
        print(f"[D1] 有样式的节点: {len(styles)}")

    # build children
    children = build_children(nodes)
    if debug >= 2:
        print(f"[D2] children keys: {len(children)}")
        child_counts = [len(c) for c in children.values()]
        avg = sum(child_counts) / len(child_counts) if child_counts else 0
        print(f"[D2] 平均子节点数: {avg:.1f}")

    # collapse groups
    collapsed = {}
    if no_collapse:
        print("⏭️  跳过树压缩 (--no-collapse)")
    else:
        print("🪓 树压缩: 折叠无意义 group ...")
        before_count = len(nodes)
        result = collapse_groups(nodes, styles, children, iou_threshold)
        collapsed = result["collapsed"]
        children = result["children"]
        if debug >= 1:
            print(f"[D1] 折叠前: {before_count}, 折叠后: {len(nodes)}, 减少: {before_count - len(nodes)}")

    # rebuild index after collapse
    index = build_index(nodes)

    # 输出 lite / style
    lite_out = f"{out_prefix}.lite.json"
    style_out = f"{out_prefix}.style.json"

    lite = {
        "meta": meta,
        "nodes": nodes,
        "children": children,
        "index": index,
        "collapsed": collapsed,
    }

    # style 只保留仍存在的节点
    alive_ids = {n["id"] for n in nodes}
    style = {"meta": {**meta, "kind": "style"}, "styles": {k: v for k, v in styles.items() if k in alive_ids}}

    print(f"💾 写入: {lite_out}")
    with open(lite_out, "w", encoding="utf-8") as f:
        json.dump(lite, f)

    print(f"💾 写入: {style_out}")
    with open(style_out, "w", encoding="utf-8") as f:
        json.dump(style, f)

    lite_size = os.path.getsize(lite_out)
    style_size = os.path.getsize(style_out)
    total_size = lite_size + style_size
    reduction = ((original_size - total_size) / original_size) * 100

    # stats
    type_count = {k: len(v) for k, v in index["type"].items()}
    text_keys = len(index["text"])
    collapsed_count = len(collapsed)

    print(f"\n✅ v5 完成!")
    print(f"   原始: {original_size / 1024:.1f} KB")
    print(f"   lite: {lite_size / 1024:.1f} KB")
    print(f"   style: {style_size / 1024:.1f} KB")
    print(f"   合计: {total_size / 1024:.1f} KB")
    print(f"   减少: {reduction:.1f}%")

    print(f"\n📦 lite 结构:")
    print(f"   nodes: {len(nodes)}")
    print(f"   children keys: {len(children)}")
    print(f"   textIndex keys: {text_keys}")
    print(f"   collapsed groups: {collapsed_count}")
    print(f"   type counts: {json.dumps(type_count, ensure_ascii=False)}")

    if debug >= 2:
        print(f"\n[D2] 详细统计:")
        text_nodes_sample = [{"id": n["id"], "txt": n.get("txt")} for n in nodes if n.get("t") == "text"][:10]
        print(f"[D2] 文本节点示例 (前10个): {text_nodes_sample}")
        style_sample = [{"id": k, "style": v} for k, v in list(style["styles"].items())[:5]]
        print(f"[D2] 样式节点示例 (前5个): {style_sample}")

    print(f"\n🧭 第二步检索建议:")
    print(f"   1) 先用 lite.index.text[标题] 命中 text 节点")
    print(f"   2) 通过 nodes[id].pid 上溯，结合 lite.children 下钻聚合区域")
    print(f"   3) 若需样式再去 style.styles[nodeId] 查")


if __name__ == "__main__":
    main()
