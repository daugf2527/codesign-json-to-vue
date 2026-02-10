#!/usr/bin/env python3
"""Build component-manifest v2 from retrieval/style/spacing outputs.

Manifest is the single source of truth. No further reading of lite/style/retrieval is allowed downstream.
Refactored to use manifest_lib for modularity.
"""
import argparse
import json
import sys
import re
from pathlib import Path

# Import from the new library
# Ensure the script directory is in sys.path to find manifest_lib
script_dir = Path(__file__).parent.resolve()
if str(script_dir) not in sys.path:
    sys.path.insert(0, str(script_dir))

from manifest_lib.utils import (
    register_style,
    size_bounds,
    constraints_from_rect,
    pick_lite_and_style,
    inside,
    text_style,
)
from manifest_lib.inference import (
    infer_component_role,
    infer_component_variant,
    infer_component_type,
    infer_template_key,
    infer_component_state,
    infer_component_slots,
    infer_text_role,
    infer_text_behavior,
    infer_text_overflow,
)
from manifest_lib.layout import (
    infer_blocks_from_components,
    build_orphan_groups,
)
from manifest_lib.builder import (
    build_component_id,
    build_core_manifest,
    build_derived_manifest,
)


def main():
    parser = argparse.ArgumentParser(description="Build component-manifest v2")
    parser.add_argument("--retrieval", required=True)
    parser.add_argument("--style-extract", required=True)
    parser.add_argument("--spacing", required=True)
    parser.add_argument("--vision", default=None, help="Path to vision-result.json (AI semantic structure)")
    parser.add_argument("--component-index", default=None, help="Path to component-index.json (project component registry)")
    parser.add_argument("--lite", default=None)
    parser.add_argument("--style", default=None)
    parser.add_argument("--out", required=True)
    parser.add_argument("--compact", action="store_true", help="compact text nodes into role groups")
    parser.add_argument(
        "--panel-text-mode",
        choices=["full", "lite"],
        default="lite",
        help="panel text extraction mode (lite keeps only header/unit/tab)",
    )
    args = parser.parse_args()

    # Load inputs
    results = json.loads(Path(args.retrieval).read_text(encoding="utf-8"))
    style_extract = json.loads(Path(args.style_extract).read_text(encoding="utf-8"))
    spacing = json.loads(Path(args.spacing).read_text(encoding="utf-8"))

    # Load vision-result.json if provided
    vision = None
    vision_comp_map = {}   # anchorText → vision component
    vision_block_map = {}  # block id → vision block
    if args.vision:
        vision_path = Path(args.vision)
        if vision_path.exists():
            vision = json.loads(vision_path.read_text(encoding="utf-8"))
            for vc in vision.get("components", []):
                anchor = vc.get("anchorText", "")
                if anchor:
                    vision_comp_map[anchor] = vc
            for vb in vision.get("blocks", []):
                vision_block_map[vb["id"]] = vb
            print(f"📖 vision-result.json loaded: {len(vision.get('blocks', []))} blocks, "
                  f"{len(vision.get('components', []))} components", file=sys.stderr)
        else:
            print(f"⚠️  vision file not found: {vision_path}, falling back to auto-inference", file=sys.stderr)

    # Load component-index.json if provided (for role → component mapping)
    role_mapping = {}
    if args.component_index:
        ci_path = Path(args.component_index)
        if ci_path.exists():
            ci = json.loads(ci_path.read_text(encoding="utf-8"))
            role_mapping = ci.get("roleMapping", {})
            print(f"📦 component-index.json loaded: {ci.get('totalComponents', 0)} components, "
                  f"{len(role_mapping)} role mappings", file=sys.stderr)
        else:
            print(f"⚠️  component-index not found: {ci_path}", file=sys.stderr)

    # Map retrieval results by title
    retrieval_map = {r.get("query", {}).get("title"): r for r in results}

    # Determine root rect for coord system
    root_rect = None
    for r in results:
        root_rect = (r.get("meta") or {}).get("root_rect")
        if root_rect:
            break
    if root_rect is None:
        root_rect = [0, 0, 0, 0]

    # Page scaling logic (Fixed Hardcoded Values)
    # page_w = root_rect[2] or 1512
    # page_h = root_rect[3] or 982
    # is_mobile = page_w < 768
    # scale = 1.0 (Absolute pixels used for thresholds)
    page_scale = 1.0

    components = []
    used_ids = {}
    component_rects = []
    style_text_dict = {}
    style_container_dict = {}

    # ── Phase 1: Process Retrieved Components ──
    for item in style_extract:
        title = item.get("title")
        ret = retrieval_map.get(title) or {}
        cand = (ret.get("candidates") or [None])[0] or {}
        cr = cand.get("containerRect")
        
        if not cr:
            print(f"WARNING: '{title}' has no containerRect, skipped. Check search-region output.", file=sys.stderr)
            continue
            
        rect_page = [cr[0] - root_rect[0], cr[1] - root_rect[1], cr[2], cr[3]]
        comp_size = {"width": rect_page[2], "height": rect_page[3]}
        
        # Inference
        comp_role = infer_component_role(title, item.get("textNodes") or [], comp_size, scale=page_scale)
        comp_variant = infer_component_variant(title, None)
        comp_type = infer_component_type(comp_role)
        template_key = infer_template_key(comp_type)
        comp_state = infer_component_state(comp_role)
        comp_slots = infer_component_slots(comp_type)
        comp_id = build_component_id("main", title, used_ids)
        
        comp_constraints = None
        title_style_ref = register_style(style_text_dict, item.get("titleStyle"), "txt")

        # Process Text Nodes
        text_nodes = []
        for t in item.get("textNodes") or []:
            role = infer_text_role(t.get("text") or "", comp_role, component_title=title, style=t.get("style"))
            
            # Panel optimization
            if comp_type == "panel" and args.panel_text_mode == "lite":
                if role not in ("header", "unit", "tab"):
                    continue
            
            behavior = infer_text_behavior(t.get("text") or "")
            overflow = infer_text_overflow(behavior)
            rect_local = t.get("localRect")
            text_constraints = None
            if rect_local:
                text_constraints = constraints_from_rect(rect_local, (comp_size["width"], comp_size["height"]))
            
            text_style_ref = register_style(style_text_dict, t.get("style"), "txt")
            text_nodes.append({
                "textId": t.get("nodeId") or t.get("text"),
                "text": t.get("text"),
                "nodeId": t.get("nodeId"),
                "rectPage": t.get("rect"),
                "rectLocal": rect_local,
                "styleRef": text_style_ref,
                "role": role,
                "behavior": behavior,
                "overflow": overflow,
                "constraints": text_constraints,
            })

        sizing = {"mode": "ratio", "minScale": 0.8, "maxScale": 1.0}
        size_bound = size_bounds(comp_size, sizing)
        
        component_item = {
            "componentId": comp_id,
            "name": title,
            "role": comp_role,
            "variant": comp_variant,
            "componentType": comp_type,
            "templateKey": template_key,
            "state": comp_state,
            "slots": comp_slots,
            "parentBlockId": None,
            "coordSystem": "page",
            "rectPage": rect_page,
            "sizeBasis": comp_size,
            "sizing": sizing,
            **size_bound,
            "titleNodeId": item.get("titleNodeId"),
            "container": {
                "name": (item.get("container") or {}).get("name"),
                "nodeId": (item.get("container") or {}).get("nodeId"),
                "styleRef": register_style(style_container_dict, (item.get("container") or {}).get("style"), "ct"),
            },
            "titleStyleRef": title_style_ref,
            "textNodes": text_nodes,
            "quality": (cand.get("quality") or {}).get("confidence"),
        }
        
        # ── Vision overlay: merge AI semantic info ──
        vc = vision_comp_map.get(title) if vision else None
        if vc:
            component_item["visionId"] = vc.get("id")
            component_item["role"] = vc.get("role") or comp_role
            component_item["visionParentBlock"] = vc.get("parentBlock")
            component_item["description"] = vc.get("description")
            if vc.get("pattern"):
                component_item["pattern"] = vc["pattern"]
            if vc.get("children"):
                component_item["children"] = vc["children"]
            if vc.get("columns"):
                component_item["columns"] = vc["columns"]
        
        # ── Suggest project components based on role mapping ──
        final_role = component_item.get("role", comp_role)
        if role_mapping:
            suggested = _suggest_components(final_role, role_mapping)
            if suggested:
                component_item["suggestedComponents"] = suggested

        if comp_constraints:
            component_item["constraints"] = comp_constraints
            
        components.append(component_item)
        component_rects.append(rect_page)

    # ── Phase 2: Orphan Rescue ──
    retrieval_titles = [r.get("query", {}).get("title") for r in results if (r.get("query") or {}).get("title")]
    lite_path, style_path = pick_lite_and_style(retrieval_titles, Path(args.retrieval).parent, args.lite, args.style)
    
    if lite_path and style_path and lite_path.exists() and style_path.exists():
        lite = json.loads(lite_path.read_text(encoding="utf-8"))
        style = json.loads(style_path.read_text(encoding="utf-8"))
        styles = style.get("styles", {})
        all_text_nodes = [n for n in lite.get("nodes", []) if n.get("txt")]

        orphan_list = []
        for n in all_text_nodes:
            rect = n.get("r")
            if not rect:
                continue
            if any(inside(rect, cr) for cr in component_rects):
                continue
            text = n.get("txt") or ""
            if not text.strip():
                continue
            orphan_list.append(n)

        orphan_groups = build_orphan_groups(
            orphan_list, 
            scale=page_scale, 
            styles=styles, 
            page_height=root_rect[3] or 0
        )

        for og in orphan_groups:
            group_rect = og["rect"]
            comp_role = og["role"]
            comp_type = infer_component_type(comp_role)
            comp_size = {"width": group_rect[2], "height": group_rect[3]}
            comp_id = build_component_id("orphan", og["name"], used_ids)

            rescue_text_nodes = []
            for n in og["nodes"]:
                style_ref = register_style(style_text_dict, text_style(styles, n.get("id")), "txt")
                
                # Inline role logic for orphans (simplified)
                t_txt = (n.get("txt") or "").strip()
                t_role = "text"
                if comp_role == "text_note":
                    t_role = "note"
                elif comp_role == "filter_bar":
                    t_role = "filter_item"
                elif comp_role == "data_card":
                    if re.fullmatch(r"-?[\d,.]+(%|元|万|万元)?", t_txt):
                        t_role = "value"
                    else:
                        t_role = "label"
                
                rescue_text_nodes.append({
                    "textId": n.get("id"),
                    "text": n.get("txt"),
                    "nodeId": n.get("id"),
                    "rectPage": n.get("r"),
                    "rectLocal": [n["r"][0] - group_rect[0], n["r"][1] - group_rect[1], n["r"][2], n["r"][3]] if n.get("r") else None,
                    "styleRef": style_ref,
                    "role": t_role,
                    "behavior": {"wrap": True, "truncate": False} if comp_role == "text_note" else {"wrap": False, "truncate": False},
                    "overflow": infer_text_overflow({"wrap": True, "truncate": False} if comp_role == "text_note" else {"wrap": False, "truncate": False}),
                    "constraints": None,
                })

            orphan_item = {
                "componentId": comp_id,
                "name": og["name"],
                "role": comp_role,
                "variant": None,
                "componentType": comp_type,
                "templateKey": None,
                "state": ["default"],
                "slots": infer_component_slots(comp_type),
                "parentBlockId": None,
                "coordSystem": "page",
                "rectPage": group_rect,
                "sizeBasis": comp_size,
                "sizing": {"mode": "ratio", "minScale": 0.8, "maxScale": 1.0},
                **size_bounds(comp_size, {"mode": "ratio", "minScale": 0.8, "maxScale": 1.0}),
                "titleNodeId": None,
                "container": None,
                "titleStyleRef": None,
                "textNodes": rescue_text_nodes,
                "rescue": True,
            }
            if role_mapping and comp_role in role_mapping:
                orphan_item["suggestedComponents"] = role_mapping[comp_role]
            components.append(orphan_item)

    # ── Layout Analysis ──
    if vision and vision.get("blocks"):
        # Use vision blocks (AI semantic structure) instead of auto-clustering
        blocks = []
        for vb in vision["blocks"]:
            blocks.append({
                "id": vb["id"],
                "role": vb.get("role", "section"),
                "order": len(blocks) + 1,
                "rect": None,  # Will be computed from children
                "layer": vb.get("layer", "base"),
                "description": vb.get("description"),
                "children": vb.get("children"),
            })

        # Map components to vision blocks via visionParentBlock
        for c in components:
            vpb = c.pop("visionParentBlock", None)
            if vpb and any(b["id"] == vpb for b in blocks):
                c["parentBlockId"] = vpb
            else:
                # Fallback: find block whose children list contains this component's visionId
                vid = c.get("visionId")
                if vid:
                    for vb in vision["blocks"]:
                        if vid in (vb.get("children") or []):
                            c["parentBlockId"] = vb["id"]
                            break
                # Last resort: leave as None (orphan)

        # First pass: compute block rects from assigned children
        for b in blocks:
            child_rects = [c.get("rectPage") for c in components
                          if c.get("parentBlockId") == b["id"] and c.get("rectPage")]
            if child_rects:
                min_x = min(r[0] for r in child_rects)
                min_y = min(r[1] for r in child_rects)
                max_x = max(r[0] + r[2] for r in child_rects)
                max_y = max(r[1] + r[3] for r in child_rects)
                b["rect"] = [min_x, min_y, max_x - min_x, max_y - min_y]

        # Spatial fallback: assign orphan components to nearest block by Y center
        orphan_count = 0
        blocks_with_rect = [(b, b["rect"]) for b in blocks if b.get("rect")]
        for c in components:
            if c.get("parentBlockId") is not None:
                continue
            cr = c.get("rectPage")
            if not cr or not blocks_with_rect:
                continue
            cy = cr[1] + cr[3] / 2
            best_block = None
            best_dist = float("inf")
            for b, br in blocks_with_rect:
                by_center = br[1] + br[3] / 2
                d = abs(cy - by_center)
                if d < best_dist:
                    best_dist = d
                    best_block = b
            if best_block:
                c["parentBlockId"] = best_block["id"]
                orphan_count += 1

        # Second pass: recompute block rects including newly assigned orphans
        if orphan_count > 0:
            for b in blocks:
                child_rects = [c.get("rectPage") for c in components
                              if c.get("parentBlockId") == b["id"] and c.get("rectPage")]
                if child_rects:
                    min_x = min(r[0] for r in child_rects)
                    min_y = min(r[1] for r in child_rects)
                    max_x = max(r[0] + r[2] for r in child_rects)
                    max_y = max(r[1] + r[3] for r in child_rects)
                    b["rect"] = [min_x, min_y, max_x - min_x, max_y - min_y]

        assigned = sum(1 for c in components if c.get("parentBlockId"))
        print(f"📦 Using {len(blocks)} vision blocks, {assigned}/{len(components)} components assigned"
              f" ({orphan_count} spatial fallback)", file=sys.stderr)
    else:
        # Fallback: auto-cluster blocks from component rects
        blocks, comp_block_map = infer_blocks_from_components(components, y_threshold=30, scale=page_scale)
        for i, c in enumerate(components):
            c["parentBlockId"] = comp_block_map.get(i)
        # Clean up visionParentBlock if present
        for c in components:
            c.pop("visionParentBlock", None)
        print(f"📦 Auto-clustered {len(blocks)} blocks (no vision)", file=sys.stderr)

    # ── Assembly ──
    full_manifest = {
        "schemaVersion": "2.0.0",
        "manifestRevision": 1,
        "meta": {
            "rootRect": root_rect,
            "pageScale": page_scale,
            "generatedBy": "codesign-json-to-vue/build-component-manifest.py",
        },
        "spacingTokens": spacing,
        "styles": {
            "text": style_text_dict,
            "container": style_container_dict,
        },
        "blocks": blocks,
        "components": components,
    }

    out_path = Path(args.out)
    derived_name = out_path.name.replace(".json", ".derived.json")
    
    # Build core manifest
    core_manifest = build_core_manifest(full_manifest, derived_name, compact=args.compact)
    
    # Build derived manifest
    derived_manifest = build_derived_manifest(full_manifest, out_path.name)

    # Output
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(core_manifest, indent=2, ensure_ascii=False), encoding="utf-8")
    
    derived_path = out_path.parent / derived_name
    derived_path.write_text(json.dumps(derived_manifest, indent=2, ensure_ascii=False), encoding="utf-8")
    
    print(f"✅ Manifest built: {out_path} (Core) + {derived_path} (Derived)")


if __name__ == "__main__":
    main()
