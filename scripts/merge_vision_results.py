#!/usr/bin/env python3
"""
Merge vision results from multiple slices into a single coherent result.

Step 3.1 的 vision-result 是纯语义输出（id/role/anchorText），没有坐标。
坐标在 Step 3.2 (search-region.py) 才会产生。
因此合并策略基于 anchorText + role 做去重，而非坐标。

去重核心思路：
- 每个 slice 有 y_offset 和 height，相邻 slice 有 overlap 区域
- overlap 区域内的组件可能被两个 slice 重复识别
- 只在 overlap 区域内做去重：用 (anchorText, role) 作为 key
- 非 overlap 区域（safe zone）的组件直接保留，即使 anchorText 相同
  （比如列表中多个同文本行，分布在不同 safe zone 内不应去重）
"""
import argparse
import json
import sys
from pathlib import Path


def _dedup_key(item):
    """生成去重 key：(归一化 anchorText, role)"""
    anchor = (item.get("anchorText") or "").strip().lower()
    role = (item.get("role") or "").strip().lower()
    return (anchor, role)


def _is_in_overlap_top(comp_index, total_comps, overlap_ratio=0.3):
    """启发式判断：组件是否在当前 slice 的顶部 overlap 区域。

    因为 vision-result 没有坐标，我们假设 AI 按从上到下顺序输出组件。
    slice 顶部 overlap_ratio 比例的组件被认为在 overlap 区域内。
    """
    if total_comps == 0:
        return False
    return comp_index < max(1, int(total_comps * overlap_ratio))


def _is_in_overlap_bottom(comp_index, total_comps, overlap_ratio=0.3):
    """启发式判断：组件是否在当前 slice 的底部 overlap 区域。"""
    if total_comps == 0:
        return False
    return comp_index >= total_comps - max(1, int(total_comps * overlap_ratio))


def main():
    parser = argparse.ArgumentParser(description="Merge vision results from slices")
    parser.add_argument("slices_meta", help="Path to slices.json")
    parser.add_argument("results", nargs="+", help="Path to vision-result-slice-X.json (in order)")
    parser.add_argument("--out", required=True, help="Output path for merged vision-result.json")
    args = parser.parse_args()

    meta_path = Path(args.slices_meta)
    if not meta_path.exists():
        print(f"❌ Meta file not found: {meta_path}", file=sys.stderr)
        sys.exit(1)

    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    slices = meta.get("slices", [])

    if len(slices) != len(args.results):
        print(f"❌ Mismatch: {len(slices)} slices in meta, but {len(args.results)} result files.", file=sys.stderr)
        sys.exit(1)

def _adjust_coordinates(item, y_offset):
    """还原组件的全局坐标（如果存在）。
    
    虽然标准 Prompt 仅输出语义，但若未来扩展或 VLM 输出了 bounding box，
    需要将其从 slice 局部坐标还原为 page 全局坐标。
    """
    # 处理 rect: [x, y, w, h]
    if "rect" in item and isinstance(item["rect"], list) and len(item["rect"]) == 4:
        item["rect"][1] += y_offset
    
    # 处理单独的 y 坐标
    if "y" in item and isinstance(item["y"], (int, float)):
        item["y"] += y_offset
        
    # 处理 region 可能是 [x1, y1, x2, y2]
    if "region" in item and isinstance(item["region"], list) and len(item["region"]) == 4:
        item["region"][1] += y_offset
        item["region"][3] += y_offset


def main():
    parser = argparse.ArgumentParser(description="Merge vision results from slices")
    parser.add_argument("slices_meta", help="Path to slices.json")
    parser.add_argument("results", nargs="+", help="Path to vision-result-slice-X.json (in order)")
    parser.add_argument("--out", required=True, help="Output path for merged vision-result.json")
    args = parser.parse_args()

    meta_path = Path(args.slices_meta)
    if not meta_path.exists():
        print(f"❌ Meta file not found: {meta_path}", file=sys.stderr)
        sys.exit(1)

    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    slices = meta.get("slices", [])

    if len(slices) != len(args.results):
        print(f"❌ Mismatch: {len(slices)} slices in meta, but {len(args.results)} result files.", file=sys.stderr)
        sys.exit(1)

    # 如果只有一个 slice 且 is_full=True，直接增强并复制
    if len(slices) == 1 and slices[0].get("is_full"):
        res_data = json.loads(Path(args.results[0]).read_text(encoding="utf-8"))
        # 即使是单图，也可以加上 searchScope (全图范围)
        full_h = meta.get("original_height", 10000)
        for b in res_data.get("blocks", []):
            b["searchScope"] = {"minY": 0, "maxY": full_h}
        for c in res_data.get("components", []):
            c["searchScope"] = {"minY": 0, "maxY": full_h}
            
        out_path = Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(res_data, indent=2, ensure_ascii=False), encoding="utf-8")
        print(f"✅ Single slice (full image), copied to {out_path}")
        return

    merged_blocks = []
    merged_components = []
    global_block_idx = 1
    global_comp_idx = 1

    # 上一个 slice 底部 overlap 区域的组件 key 集合
    prev_bottom_keys = set()

    has_overlap = meta.get("overlap", 0) > 0

    for i, res_file in enumerate(args.results):
        slice_info = slices[i]
        slice_y = slice_info.get("y_offset", 0)
        slice_h = slice_info.get("height", 0)
        # 为该 slice 定义的搜索范围（用于 Step 3.2 锚点定位）
        search_scope = {"minY": slice_y, "maxY": slice_y + slice_h}

        is_first = (i == 0)
        is_last = (i == len(slices) - 1)

        try:
            res_data = json.loads(Path(res_file).read_text(encoding="utf-8"))
        except Exception as e:
            print(f"❌ Failed to read {res_file}: {e}", file=sys.stderr)
            continue

        slice_blocks = res_data.get("blocks", [])
        slice_comps = res_data.get("components", [])
        total_comps = len(slice_comps)
        total_blocks = len(slice_blocks)

        id_map = {}  # old slice ID → new global ID

        # ── Block 处理 ──
        # 去重策略：相邻 slice 中 role + anchorText 完全相同的 block 合并 children
        for bi, b in enumerate(slice_blocks):
            bkey = _dedup_key(b)
            old_id = b.get("id", f"B{bi}")
            
            # 坐标还原
            _adjust_coordinates(b, slice_y)
            # 注入搜索范围
            b["searchScope"] = search_scope

            # 检查是否与已有 block 重复（仅在有 overlap 时检查最近几个 block）
            merged_into = None
            if has_overlap and not is_first:
                for prev_b in reversed(merged_blocks[-total_blocks:]):
                    if _dedup_key(prev_b) == bkey:
                        merged_into = prev_b
                        break

            if merged_into:
                # 合并 children，稍后更新引用
                id_map[old_id] = merged_into["id"]
                # 扩展 merged block 的 scope，使其覆盖新的 slice 区域
                if "searchScope" in merged_into:
                    merged_into["searchScope"]["maxY"] = max(merged_into["searchScope"]["maxY"], search_scope["maxY"])
                print(f"  🔗 Block merged in slice {i}: {bkey[0]} ({bkey[1]})")
            else:
                new_id = f"B{global_block_idx}_{old_id}"
                id_map[old_id] = new_id
                b["id"] = new_id
                b["_source_slice"] = i
                merged_blocks.append(b)
                global_block_idx += 1

        # ── Component 处理 ──
        # 收集当前 slice 底部 overlap 区域的 key（供下一个 slice 去重用）
        cur_bottom_keys = set()

        for ci, c in enumerate(slice_comps):
            ckey = _dedup_key(c)
            old_id = c.get("id", f"C{ci}")
            
            # 坐标还原
            _adjust_coordinates(c, slice_y)
            # 注入搜索范围
            c["searchScope"] = search_scope

            # 判断是否在顶部 overlap 区域（可能是上一个 slice 的重复）
            in_top_overlap = (
                has_overlap
                and not is_first
                and _is_in_overlap_top(ci, total_comps)
            )

            # 在顶部 overlap 区域内，检查是否与上一个 slice 底部重复
            is_dup = False
            if in_top_overlap and ckey in prev_bottom_keys:
                is_dup = True

            if is_dup:
                print(f"  ⏭️  Dup skipped in slice {i}: {ckey[0]} ({ckey[1]})")
                # 不加入 merged，但需要在 id_map 中映射到已有组件
                for prev_c in reversed(merged_components[-20:]):
                    if _dedup_key(prev_c) == ckey:
                        id_map[old_id] = prev_c["id"]
                        # 同样扩展 Scope
                        if "searchScope" in prev_c:
                            prev_c["searchScope"]["maxY"] = max(prev_c["searchScope"]["maxY"], search_scope["maxY"])
                        break
                continue

            # 记录底部 overlap 区域的 key
            if has_overlap and not is_last and _is_in_overlap_bottom(ci, total_comps):
                cur_bottom_keys.add(ckey)

            # 分配新 ID
            new_id = f"C{global_comp_idx}_{old_id}"
            id_map[old_id] = new_id
            c["id"] = new_id
            c["_source_slice"] = i

            # 更新 parentBlock 引用
            parent = c.get("parentBlock")
            if parent and parent in id_map:
                c["parentBlock"] = id_map[parent]

            merged_components.append(c)
            global_comp_idx += 1

        # 更新 block 的 children 引用
        for b in slice_blocks:
            if "children" in b and isinstance(b["children"], list):
                b["children"] = [
                    id_map.get(cid, cid) for cid in b["children"]
                    if id_map.get(cid, cid)  # 过滤掉被去重删除且没有映射的
                ]
            # 如果是合并进已有 block 的，追加 children
            merged_id = id_map.get(b.get("id", ""))
            if merged_id:
                for mb in merged_blocks:
                    if mb["id"] == merged_id and mb is not b:
                        existing = set(mb.get("children") or [])
                        for cid in (b.get("children") or []):
                            mapped = id_map.get(cid, cid)
                            if mapped not in existing:
                                mb.setdefault("children", []).append(mapped)
                                existing.add(mapped)
                        break

        prev_bottom_keys = cur_bottom_keys

    # 清理内部标记
    for item in merged_blocks + merged_components:
        item.pop("_source_slice", None)

    merged_data = {
        "pageInfo": {
            "width": meta.get("original_width"),
            "height": meta.get("original_height"),
            "deviceType": "mobile" if (meta.get("original_width") or 0) < 768 else "desktop",
        },
        "blocks": merged_blocks,
        "components": merged_components,
    }

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(merged_data, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"✅ Merged {len(args.results)} slices → {out_path}")
    print(f"   Blocks: {len(merged_blocks)}, Components: {len(merged_components)}")


if __name__ == "__main__":
    main()
