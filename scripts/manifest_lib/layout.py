from .inference import infer_block_role, infer_orphan_group_role, is_system_ui

def x_overlap(r1, r2):
    """计算两个矩形在 X 轴的重叠比例（相对于较小矩形的宽度）。"""
    if not r1 or not r2:
        return 0.0
    x1_start, x1_end = r1[0], r1[0] + r1[2]
    x2_start, x2_end = r2[0], r2[0] + r2[2]
    overlap = max(0, min(x1_end, x2_end) - max(x1_start, x2_start))
    min_width = min(r1[2], r2[2])
    return overlap / min_width if min_width > 0 else 0.0


def split_row_by_x(row, x_gap_threshold=0.1):
    """将同一 Y 行内 X 方向完全不重叠的组件拆分为多个子行。

    x_gap_threshold: X 重叠比例低于此值认为不在同一列。
    对于横排卡片（如 3 个 KPI 并排），它们的 X 不重叠但间距小，
    判断方法是：所有组件的 X 范围是否连续紧凑。
    如果是左右分栏（中间有大片空白），才拆分。
    """
    if len(row) <= 1:
        return [row]

    # 按 X 坐标排序
    sorted_row = sorted(row, key=lambda x: (x[1].get("rectPage") or [0, 0, 0, 0])[0])

    # 计算相邻组件之间的 X 间距比例
    rects = [(x[1].get("rectPage") or [0, 0, 0, 0]) for x in sorted_row]
    total_span = rects[-1][0] + rects[-1][2] - rects[0][0]
    if total_span <= 0:
        return [row]

    # 找到间距异常大的分裂点：间距 > 组件平均宽度的 2 倍
    avg_width = sum(r[2] for r in rects) / len(rects)

    sub_rows = [[sorted_row[0]]]
    for k in range(1, len(sorted_row)):
        prev_end = rects[k - 1][0] + rects[k - 1][2]
        cur_start = rects[k][0]
        gap = cur_start - prev_end
        if gap > avg_width * 2:
            # 间距超过平均宽度的 2 倍 → 拆分为不同 block
            sub_rows.append([sorted_row[k]])
        else:
            sub_rows[-1].append(sorted_row[k])

    return sub_rows


def infer_blocks_from_components(components, y_threshold=30, scale=1.0):
    """从所有组件的 rectPage 自动聚类出 block。

    算法：
    1. 按 Y 坐标排序，Y 差值 <= y_threshold 的归为同一行
    2. 同一行内检测 X 间距，如果有大间隔则拆分为不同 block（防止左右分栏误合并）
    scale: scaleX（基于宽度），仅用于日志，Y 聚类阈值保持固定像素值。
    返回 (blocks_list, {comp_index: block_id})。
    """
    # Y 聚类阈值保持固定像素值，不随 scale 缩放
    # 像素间距在移动端和桌面端是相同的物理概念
    if not components:
        return [], {}

    indexed = list(enumerate(components))
    indexed.sort(key=lambda x: (x[1].get("rectPage") or [0, 9999, 0, 0])[1])

    # Step 1: Y 聚类
    y_rows = []
    cur_row = [indexed[0]]
    cur_y = (indexed[0][1].get("rectPage") or [0, 0, 0, 0])[1]

    for i, comp in indexed[1:]:
        comp_y = (comp.get("rectPage") or [0, 0, 0, 0])[1]
        if abs(comp_y - cur_y) <= y_threshold:
            cur_row.append((i, comp))
        else:
            y_rows.append(cur_row)
            cur_row = [(i, comp)]
            cur_y = comp_y
    y_rows.append(cur_row)

    # Step 2: 每个 Y 行内做 X 拆分
    final_rows = []
    for y_row in y_rows:
        sub_rows = split_row_by_x(y_row)
        final_rows.extend(sub_rows)

    # Step 3: 按首个组件的 Y 坐标重新排序
    final_rows.sort(key=lambda row: (row[0][1].get("rectPage") or [0, 0, 0, 0])[1])

    blocks = []
    comp_block_map = {}

    for row_idx, row in enumerate(final_rows):
        roles = [c.get("role") for _, c in row]
        block_id = f"block_{row_idx + 1}"
        block_role = infer_block_role(roles)

        rects = [c.get("rectPage") for _, c in row if c.get("rectPage")]
        if rects:
            min_x = min(r[0] for r in rects)
            min_y = min(r[1] for r in rects)
            max_x = max(r[0] + r[2] for r in rects)
            max_y = max(r[1] + r[3] for r in rects)
            block_rect = [min_x, min_y, max_x - min_x, max_y - min_y]
        else:
            block_rect = None

        blocks.append({
            "id": block_id,
            "role": block_role,
            "order": row_idx + 1,
            "rect": block_rect,
        })

        for idx, _ in row:
            comp_block_map[idx] = block_id

    return blocks, comp_block_map


def build_orphan_groups(orphan_nodes, y_threshold=30, scale=1.0, styles=None, page_height=0):
    """将孤儿文本节点按 Y 坐标分组归并。

    同一行（Y 差值 <= y_threshold）的文本归为一组，
    然后根据内容和字号推断语义角色。
    会自动过滤系统 UI 元素（状态栏时间/信号等）。

    每组包含 rect、nodes、role、name。
    """
    if not orphan_nodes:
        return []

    # 过滤系统 UI 元素
    orphan_nodes = [n for n in orphan_nodes if not is_system_ui(n, page_height, scale)]
    if not orphan_nodes:
        return []

    # Y 阈值保持固定像素值，不随 scale 缩放
    effective_threshold = y_threshold

    orphan_nodes.sort(key=lambda n: (n.get("r") or [0, 0, 0, 0])[1])

    groups = []
    cur_group = [orphan_nodes[0]]
    cur_y = (orphan_nodes[0].get("r") or [0, 0, 0, 0])[1]

    for n in orphan_nodes[1:]:
        ny = (n.get("r") or [0, 0, 0, 0])[1]
        if abs(ny - cur_y) <= effective_threshold:
            cur_group.append(n)
        else:
            groups.append(cur_group)
            cur_group = [n]
            cur_y = ny
    groups.append(cur_group)

    result = []
    for group in groups:
        rects = [n["r"] for n in group if n.get("r")]
        if not rects:
            continue
        min_x = min(r[0] for r in rects)
        min_y = min(r[1] for r in rects)
        max_x = max(r[0] + r[2] for r in rects)
        max_y = max(r[1] + r[3] for r in rects)
        group_rect = [min_x, min_y, max_x - min_x, max_y - min_y]

        role, name = infer_orphan_group_role(group, styles, scale=scale)

        result.append({
            "rect": group_rect,
            "nodes": group,
            "role": role,
            "name": name,
        })

    return result
