#!/usr/bin/env python3
"""
Step 3.4: Compute spacing tokens from retrieval results.
Reads retrieval-results.json (containing precise containerRects) and infers
standard horizontal and vertical spacing tokens based on actual measurements.
"""

import argparse
import json
import statistics
from pathlib import Path
from collections import Counter

def parse_rect(rect):
    """[x, y, w, h]"""
    return {
        "x": rect[0],
        "y": rect[1],
        "w": rect[2],
        "h": rect[3],
        "r": rect[0] + rect[2],
        "b": rect[1] + rect[3],
        "cx": rect[0] + rect[2] / 2,
        "cy": rect[1] + rect[3] / 2
    }

def get_candidates(retrieval_results):
    candidates = []
    for res in retrieval_results:
        # We only care about the best candidate for spacing
        cands = res.get("candidates", [])
        if not cands:
            continue
        best = cands[0]
        rect_data = best.get("containerRect") or best.get("rect")
        if not rect_data:
            continue
        
        candidates.append({
            "id": res.get("titleId") or best.get("titleId"),
            "title": res.get("query", {}).get("title"),
            "rect": parse_rect(rect_data),
            "role": best.get("role") # Assuming role might be passed through or inferred later
        })
    return candidates

def cluster_rows(candidates, y_threshold=30):
    """Group items into rows based on Y proximity."""
    # Sort by Y
    sorted_cands = sorted(candidates, key=lambda c: c["rect"]["y"])
    
    rows = []
    if not sorted_cands:
        return rows
        
    current_row = [sorted_cands[0]]
    rows.append(current_row)
    
    for i in range(1, len(sorted_cands)):
        curr = sorted_cands[i]
        prev = current_row[-1] # Compare with last added to row, or maybe representative of row?
        
        # Simple clustering: if top Y is close enough
        if abs(curr["rect"]["y"] - prev["rect"]["y"]) <= y_threshold:
            current_row.append(curr)
        else:
            current_row = [curr]
            rows.append(current_row)
            
    return rows

def compute_horizontal_gaps(rows):
    gaps = []
    for row in rows:
        if len(row) < 2:
            continue
        # Sort by X
        sorted_row = sorted(row, key=lambda c: c["rect"]["x"])
        
        for i in range(len(sorted_row) - 1):
            left = sorted_row[i]
            right = sorted_row[i+1]
            
            # Gap = right.x - left.right
            gap = right["rect"]["x"] - left["rect"]["r"]
            if gap > 0:
                gaps.append(gap)
    return gaps

def compute_vertical_gaps(rows, page_height=0):
    gaps = []
    if len(rows) < 2:
        return gaps
    
    # Representative Y for each row (e.g., average bottom of items in prev row vs average top of items in next row)
    # Or simplified: Min Y of next row - Max Bottom of prev row?
    # Better: find vertically adjacent elements.
    
    # Flatten all items
    # Iterate all pairs, check if they overlap in X range, calculate Y gap
    
    all_items = [item for row in rows for item in row]
    
    for i, top_item in enumerate(all_items):
        for j, bottom_item in enumerate(all_items):
            if i == j:
                continue
            
            # Check if bottom_item is essentially "below" top_item
            # top_item.bottom <= bottom_item.top
            gap = bottom_item["rect"]["y"] - top_item["rect"]["b"]
            
            # 动态上限：页面高度的 20%，避免硬编码 200px 在桌面端截断大间距
            max_v_gap = max(200, int(page_height * 0.2)) if page_height > 0 else 200
            if gap > 0 and gap < max_v_gap:
                # Check horizontal overlap
                # x_overlap = max(0, min(r1.r, r2.r) - max(r1.x, r2.x))
                overlap = max(0, min(top_item["rect"]["r"], bottom_item["rect"]["r"]) - max(top_item["rect"]["x"], bottom_item["rect"]["x"]))
                if overlap > 0:
                    gaps.append(gap)
                    
    return gaps

def analyze_gaps(gaps):
    if not gaps:
        return {}
    
    # Round gaps to nearest integer
    rounded_gaps = [int(round(g)) for g in gaps]
    
    # Frequency analysis
    counts = Counter(rounded_gaps)
    
    # Get most common gaps
    common = counts.most_common()
    
    return {
        "all_counts": dict(counts),
        "most_common": [k for k, v in common if v >= 1] # Filter noise if needed
    }

def main():
    parser = argparse.ArgumentParser(description="Compute spacing tokens from retrieval results")
    parser.add_argument("retrieval_file", help="Path to retrieval-results.json")
    parser.add_argument("--out", default="designs/spacing-tokens.json", help="Output path")
    args = parser.parse_args()
    
    retrieval_path = Path(args.retrieval_file)
    if not retrieval_path.exists():
        print(f"Error: {retrieval_path} does not exist.")
        return

    try:
        data = json.loads(retrieval_path.read_text(encoding="utf-8"))
    except Exception as e:
        print(f"Error reading retrieval results: {e}")
        return

    candidates = get_candidates(data)
    rows = cluster_rows(candidates)
    
    h_gaps = compute_horizontal_gaps(rows)
    # 从 meta 中获取页面高度用于动态 gap 上限
    page_height = 0
    if data and isinstance(data, list) and len(data) > 0:
        meta = data[0].get("meta", {})
        if meta and meta.get("root_rect"):
            page_height = meta["root_rect"][3] if len(meta["root_rect"]) > 3 else 0
    v_gaps = compute_vertical_gaps(rows, page_height=page_height)
    
    h_analysis = analyze_gaps(h_gaps)
    v_analysis = analyze_gaps(v_gaps)
    
    # Infer standard tokens (simple heuristic)
    # e.g., smallest common gap -> xs, mode gap -> md, largest common -> lg
    
    def infer_tokens(analysis):
        common = analysis.get("most_common", [])
        if not common:
            return None  # 无数据时返回 None，而不是编造默认值
        
        sorted_common = sorted(common)
        
        # Simple assignment strategy
        tokens = {}
        if len(sorted_common) == 1:
            val = sorted_common[0]
            tokens = {"sm": val, "md": val, "lg": val}
        elif len(sorted_common) == 2:
            tokens = {"sm": sorted_common[0], "md": sorted_common[1], "lg": sorted_common[1]}
        else:
            tokens["sm"] = sorted_common[0]
            tokens["md"] = sorted_common[len(sorted_common)//2]
            tokens["lg"] = sorted_common[-1]
            
        return tokens

    output = {
        "raw_stats": {
            "horizontal": h_analysis,
            "vertical": v_analysis
        },
        "horizontal": infer_tokens(h_analysis),
        "vertical": infer_tokens(v_analysis),
        "baseWidth": None,
    }
    
    # baseWidth 从 meta 中读取，不硬编码
    if data and isinstance(data, list) and len(data) > 0:
        meta = data[0].get("meta", {})
        if meta and meta.get("root_rect"):
            output["baseWidth"] = meta["root_rect"][2]
    
    if output["baseWidth"] is None:
        print("⚠️ Warning: baseWidth could not be determined from meta, defaulting to page width from first candidate.")
        # 最后回退：从 candidates 的 rect 推断
        if candidates:
            max_r = max(c["rect"]["r"] for c in candidates)
            output["baseWidth"] = int(max_r)
        else:
            output["baseWidth"] = 0

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(output, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"✅ Spacing tokens saved to {out_path}")

if __name__ == "__main__":
    main()
