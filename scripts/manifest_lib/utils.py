import hashlib
import json
import re
from pathlib import Path


def slugify(text: str) -> str:
    if not text:
        return "unknown"
    text = text.strip().lower()
    text = re.sub(r"[^a-z0-9\u4e00-\u9fa5]+", "_", text)
    text = re.sub(r"_+", "_", text).strip("_")
    return text or "item"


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


def inside(node_rect, container_rect):
    x, y, w, h = node_rect
    rx, ry, rw, rh = container_rect
    return x >= rx and y >= ry and (x + w) <= (rx + rw) and (y + h) <= (ry + rh)


def center(rect):
    x, y, w, h = rect
    return (x + w / 2, y + h / 2)


def dist(a, b):
    ax, ay = a
    bx, by = b
    return ((ax - bx) ** 2 + (ay - by) ** 2) ** 0.5


def size_bounds(size_basis, sizing):
    width = size_basis.get("width")
    height = size_basis.get("height")
    min_scale = (sizing or {}).get("minScale", 1.0)
    max_scale = (sizing or {}).get("maxScale", 1.0)
    return {
        "minWidth": int(round(width * min_scale)) if width else None,
        "maxWidth": int(round(width * max_scale)) if width else None,
        "minHeight": int(round(height * min_scale)) if height else None,
        "maxHeight": int(round(height * max_scale)) if height else None,
    }


def register_style(style_dict, style_obj, prefix):
    if not style_obj:
        return None
    raw = json.dumps(style_obj, sort_keys=True, ensure_ascii=True, separators=(",", ":"))
    digest = hashlib.sha1(raw.encode("utf-8")).hexdigest()[:10]
    style_id = f"{prefix}_{digest}"
    if style_id not in style_dict:
        style_dict[style_id] = style_obj
    return style_id


def constraints_from_rect(rect_local, container_size, threshold=12):
    x, y, w, h = rect_local
    cw, ch = container_size
    left = x
    right = max(0, cw - (x + w))
    top = y
    bottom = max(0, ch - (y + h))
    pin_left = left <= threshold
    pin_right = right <= threshold
    pin_top = top <= threshold
    pin_bottom = bottom <= threshold
    return {
        "pinLeft": pin_left,
        "pinRight": pin_right,
        "pinTop": pin_top,
        "pinBottom": pin_bottom,
        "stretchX": pin_left and pin_right,
        "stretchY": pin_top and pin_bottom,
    }


def pick_lite_and_style(retrieval_titles, base_dir: Path, lite_arg: str, style_arg: str):
    lite_path = Path(lite_arg) if lite_arg else None
    style_path = Path(style_arg) if style_arg else None
    if lite_path and not style_path:
        style_path = Path(str(lite_path).replace(".lite.json", ".style.json"))
    if lite_path:
        return lite_path, style_path

    best = None
    best_score = -1
    for candidate in base_dir.glob("*.lite.json"):
        try:
            data = json.loads(candidate.read_text(encoding="utf-8"))
        except Exception:
            continue
        texts = {n.get("txt") for n in data.get("nodes", []) if n.get("txt")}
        score = sum(1 for t in retrieval_titles if t in texts)
        if score > best_score:
            best_score = score
            best = candidate
    if not best:
        return None, None
    style_path = Path(str(best).replace(".lite.json", ".style.json"))
    return best, style_path if style_path.exists() else None
