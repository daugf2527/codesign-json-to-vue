#!/usr/bin/env python3
"""Extract component styles from lite/style + retrieval-results.

Outputs per-component title style, container style, and all text nodes inside container.
"""
import argparse
import json
from pathlib import Path


def normalize_color(color):
    if not color:
        return None
    # CoDesign AARRGGBB 9位格式 → 标准 CSS 格式
    if len(color) == 9 and color.startswith("#"):
        alpha_hex = color[1:3].upper()
        rrggbb = color[3:]
        if alpha_hex == "FF":
            return "#" + rrggbb
        # 半透明：转为 CSS RRGGBBAA 格式
        return "#" + rrggbb + color[1:3]
    return color


def text_style(styles, node_id):
    s = styles.get(node_id) or {}
    font = s.get("font") or {}
    return {
        "fontFamily": font.get("fam"),
        "fontSize": font.get("sz"),
        "fontWeight": font.get("w"),
        "lineHeight": font.get("lh"),
        "align": font.get("al"),
        "color": normalize_color(s.get("c")),
    }




def iou(a, b):
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    ax2, ay2 = ax + aw, ay + ah
    bx2, by2 = bx + bw, by + bh
    ix1, iy1 = max(ax, bx), max(ay, by)
    ix2, iy2 = min(ax2, bx2), min(ay2, by2)
    if ix2 <= ix1 or iy2 <= iy1:
        return 0.0
    inter = (ix2 - ix1) * (iy2 - iy1)
    union = aw * ah + bw * bh - inter
    return inter / union if union else 0.0

def shape_style(styles, node_id):
    s = styles.get(node_id) or {}
    fills = s.get("f") or []
    fill_color = None
    for f in fills:
        if isinstance(f, dict) and f.get("t") == "c":
            fill_color = f.get("c")
            break
    return {
        "fill": normalize_color(fill_color),
        "radius": s.get("rad"),
        "border": s.get("b"),
        "shadow": s.get("sd"),
    }


def inside(node_rect, container_rect):
    x, y, w, h = node_rect
    rx, ry, rw, rh = container_rect
    return x >= rx and y >= ry and (x + w) <= (rx + rw) and (y + h) <= (ry + rh)


def to_local(rect, root_rect):
    return [rect[0] - root_rect[0], rect[1] - root_rect[1], rect[2], rect[3]]


def main():
    parser = argparse.ArgumentParser(description="Extract component styles from lite/style/retrieval results")
    parser.add_argument("lite", help="Path to *.lite.json")
    parser.add_argument("--style", default=None, help="Path to *.style.json (optional)")
    parser.add_argument("--retrieval", default=None, help="Path to retrieval-results.json")
    parser.add_argument("--out", default=None, help="Output path (default: designs/style-extract.json)")
    args = parser.parse_args()

    lite_path = Path(args.lite)
    style_path = Path(args.style) if args.style else Path(str(lite_path).replace(".lite.json", ".style.json"))
    retrieval_path = Path(args.retrieval) if args.retrieval else lite_path.parent / "retrieval-results.json"
    out_path = Path(args.out) if args.out else lite_path.parent / "style-extract.json"

    lite = json.loads(lite_path.read_text(encoding="utf-8"))
    style = json.loads(style_path.read_text(encoding="utf-8"))
    results = json.loads(retrieval_path.read_text(encoding="utf-8"))

    nodes = lite.get("nodes", [])
    styles = style.get("styles", {})

    node_by_text = {}
    node_by_name = {}
    for n in nodes:
        if n.get("txt") and n.get("txt") not in node_by_text:
            node_by_text[n.get("txt")] = n
        if n.get("n"):
            node_by_name[n.get("n")] = n

    root_rect = None
    for r in results:
        root_rect = (r.get("meta") or {}).get("root_rect")
        if root_rect:
            break
    if root_rect is None:
        root_rect = [0, 0, 0, 0]

    text_nodes = [n for n in nodes if n.get("txt")]

    output = []
    for r in results:
        title = (r.get("query") or {}).get("title")
        block_id = (r.get("query") or {}).get("parent_block_id")
        cand = (r.get("candidates") or [None])[0] or {}
        container_rect = cand.get("containerRect")
        container_name = cand.get("containerName")
        if not container_rect:
            continue
        local_rect = to_local(container_rect, root_rect)

        title_node = node_by_text.get(title)
        title_style = text_style(styles, title_node["id"]) if title_node else None
        title_node_id = title_node["id"] if title_node else None

        container_node = None
        if container_name:
            candidates = [n for n in nodes if n.get("n") == container_name and n.get("t") == "shape"]
            if candidates:
                best = None
                best_iou = -1.0
                for n in candidates:
                    score = iou(n["r"], local_rect)
                    if score > best_iou:
                        best_iou = score
                        best = n
                container_node = best
        if not container_node:
            # fallback: find any shape with IoU >= 0.3 overlapping the rect
            best = None
            best_iou = 0.3  # minimum IoU threshold to avoid matching unrelated shapes
            for n in nodes:
                if n.get("t") != "shape":
                    continue
                score = iou(n["r"], local_rect)
                if score > best_iou:
                    best_iou = score
                    best = n
            container_node = best

        container_node_id = container_node["id"] if container_node else None
        container_style = shape_style(styles, container_node["id"]) if container_node else None

        inner_texts = []
        for n in text_nodes:
            if inside(n["r"], local_rect):
                inner_texts.append(
                    {
                        "text": n.get("txt"),
                        "nodeId": n["id"],
                        "rect": n.get("r"),
                        "localRect": [n["r"][0]-local_rect[0], n["r"][1]-local_rect[1], n["r"][2], n["r"][3]],
                        "style": text_style(styles, n["id"]),
                    }
                )

        inner_texts.sort(key=lambda x: (x["rect"][1], x["rect"][0]))

        output.append(
            {
                "blockId": block_id,
                "title": title,
                "titleNodeId": title_node_id,
                "container": {
                    "name": container_name,
                    "nodeId": container_node_id,
                    "rect": local_rect,
                    "style": container_style,
                },
                "titleStyle": title_style,
                "textNodes": inner_texts,
            }
        )

    out_path.write_text(json.dumps(output, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Saved {out_path}")


if __name__ == "__main__":
    main()
