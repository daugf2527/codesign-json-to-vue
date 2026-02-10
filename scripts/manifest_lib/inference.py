import re
import json
from pathlib import Path
from .utils import slugify

# Load rules configuration
RULES_PATH = Path(__file__).parent / "rules.json"
RULES = {}
if RULES_PATH.exists():
    try:
        RULES = json.loads(RULES_PATH.read_text(encoding="utf-8"))
    except Exception as e:
        print(f"Warning: Failed to load rules.json: {e}")

def _get_rule(section, key, default):
    return RULES.get(section, {}).get(key, default)

def infer_component_role(title, raw_text_nodes=None, size_basis=None, scale=1.0):
    """通用组件角色推断——基于标题关键词 + 文本字号 + 组件尺寸。

    scale: 页面宽度相对参考宽度(1512)的缩放因子(scaleX)，用于归一化像素阈值。
    返回: kpi_card | data_card | chart_panel | filter_bar | text_note | label | component
    """
    title_str = title or ""

    # 说明/注释文本
    note_prefixes = _get_rule("component_role", "text_note_prefixes", ["说明：", "说明:"])
    if any(title_str.startswith(p) for p in note_prefixes):
        return "text_note"

    h = (size_basis or {}).get("height", 0)

    # 检测是否有大字号数字
    big_num_sz = _get_rule("component_role", "thresholds", {}).get("big_number_font_size", 20)
    has_big_number = any(
        ((t.get("style") or {}).get("fontSize") or 0) >= big_num_sz
        for t in (raw_text_nodes or [])
    )

    # 图表/分析面板关键词
    chart_kw = _get_rule("component_role", "chart_keywords", 
        ["分析", "趋势", "分布", "占比", "排名", "对比", "走势", "明细", "图表"])
    if any(k in title_str for k in chart_kw):
        return "chart_panel"

    # 有大数字 → 卡片类
    if has_big_number:
        kpi_kw = _get_rule("component_role", "kpi_keywords", 
            ["销售", "目标", "完成", "发货", "纯销", "回款", "费用", "额", "率"])
        if any(k in title_str for k in kpi_kw):
            return "kpi_card"
        return "data_card"

    # 大面积 → 面板（固定像素阈值，组件高度是绝对值，不随页面宽度变化）
    panel_min_h = _get_rule("component_role", "thresholds", {}).get("panel_height_min", 200)
    if h > panel_min_h:
        return "chart_panel"

    # 小高度 → 标签（固定像素阈值）
    label_max_h = _get_rule("component_role", "thresholds", {}).get("label_height_max", 50)
    if h < label_max_h:
        return "label"

    return "component"


def infer_component_variant(title: str, block_id: str):
    """返回 None，不做变体推断。
    
    如需区分变体，由 Step 6 的 AI 根据 component.name 内容判断。
    """
    return None


def infer_component_type(component_role: str):
    _map = {
        "kpi_card": "card",
        "data_card": "card",
        "chart_panel": "panel",
        "structure_panel": "panel",
        "text_note": "text",
        "filter_bar": "filter",
        "filter_select": "select",
        "label": "text",
    }
    return _map.get(component_role, "component")


def infer_template_key(component_type: str):
    """返回 None，不做组件映射。
    
    组件模板选择由 Step 6 的 AI 完成：
    - 读取 manifest 中的 name、textNodes、sizeBasis、styles 等字段
    - 扫描项目 components 目录，识别可用组件
    - 智能匹配最合适的模板组件
    """
    return None


def infer_component_state(component_role: str):
    _ = component_role
    return ["default"]


def infer_component_slots(component_type: str):
    if component_type == "card":
        return ["header", "body", "footer"]
    if component_type == "panel":
        return ["header", "headerRight", "body"]
    return []


def infer_text_role(text, component_role, component_title=None, style=None):
    """通用文本角色推断——零业务硬编码。

    判断依据：文本模式、字号、文本长度、组件上下文。
    返回: header | unit | value_ratio | value | axis_tick | tab | label | legend | note | text
    """
    text = (text or "").strip()
    if not text:
        return "text"
    font_size = ((style or {}).get("fontSize")) or 14

    # 说明/注释
    note_prefixes = _get_rule("component_role", "text_note_prefixes", ["说明：", "说明:"])
    if any(text.startswith(p) for p in note_prefixes):
        return "note"

    # 标题匹配（文本与组件标题完全相同 → header）
    if component_title and text == component_title:
        return "header"

    # 单位标记：短文本 + 含单位关键字或被括号包裹
    if len(text) <= 8:
        unit_patterns = _get_rule("text_role", "unit_patterns", [
            r"[（(].{1,6}[）)]",
            r"(万元|万|元|%|％|个|件|吨|箱|人)"
        ])
        for pat in unit_patterns:
            if re.search(pat, text):
                # 如果是第二个模式（关键字），需确保不含数字（避免把"100元"当单位）
                # 这里逻辑稍微特化一点：如果匹配的是关键字模式且含数字，则跳过
                if "元" in pat or "万" in pat: 
                     if re.search(r"\d", text):
                         continue
                return "unit"

    # 百分比值
    ratio_pat = _get_rule("text_role", "value_ratio_pattern", r"-?[\d,.]+\s*[%％]")
    if re.fullmatch(ratio_pat, text):
        return "value_ratio"

    # 数值：带逗号/小数点/单位后缀
    val_pat = _get_rule("text_role", "value_pattern", r"-?[\d,]+(\.\d+)?\s*(元|万|万元)?")
    if re.fullmatch(val_pat, text):
        # 面板中小字号纯数字 → 坐标轴刻度
        tick_sz = _get_rule("text_role", "axis_tick_font_size_max", 13)
        if component_role == "chart_panel" and font_size <= tick_sz and re.fullmatch(r"\d+", text):
            return "axis_tick"
        return "value"

    # 极短文本（1-2 字符）→ tab
    if len(text) <= 2:
        return "tab"

    # 短文本（3-8 字符）→ 按组件上下文区分 label / legend
    if len(text) <= 8:
        if component_role == "chart_panel":
            legend_sz = _get_rule("text_role", "legend_font_size_max", 12)
            if font_size <= legend_sz:
                return "legend"
        return "label"

    return "text"


def infer_text_behavior(text: str):
    note_prefixes = _get_rule("component_role", "text_note_prefixes", ["说明：", "说明:"])
    if any(text.startswith(p) for p in note_prefixes):
        return {"wrap": True, "truncate": False}
    if len(text) > 6:
        return {"wrap": False, "truncate": False}
    return {"wrap": False, "truncate": False}


def infer_text_overflow(behavior):
    wrap = bool(behavior.get("wrap")) if behavior else False
    truncate = bool(behavior.get("truncate")) if behavior else False
    if wrap:
        return {"wrap": True, "truncate": False, "ellipsis": False, "maxLines": None}
    if truncate:
        return {"wrap": False, "truncate": True, "ellipsis": True, "maxLines": 1}
    return {"wrap": False, "truncate": False, "ellipsis": False, "maxLines": 1}


def infer_block_role(roles):
    """根据行内组件角色推断 block 角色。"""
    if any(r == "text_note" for r in roles):
        return "note"
    if any(r in ("filter_bar", "filter_select") for r in roles):
        return "filters"
    if any(r == "kpi_card" for r in roles):
        return "kpi_row"
    if any(r == "data_card" for r in roles):
        return "data_row"
    if any(r == "chart_panel" for r in roles):
        return "charts"
    return "section"


def is_system_ui(node, page_height, scale=1.0):
    """判断文本节点是否为系统 UI（状态栏时间/信号等），应排除。"""
    text = (node.get("txt") or "").strip()
    rect = node.get("r")
    if not rect:
        return False
    
    sys_ui_rules = _get_rule("text_role", "system_ui", {})
    
    # 系统状态栏通常在页面顶部 5% 以内
    bar_ratio = sys_ui_rules.get("status_bar_height_ratio", 0.05)
    if rect[1] > page_height * bar_ratio:
        return False
        
    # 时间格式：9:41, 10:30, 12:00 等
    time_pat = sys_ui_rules.get("time_pattern", r"\d{1,2}:\d{2}")
    if re.fullmatch(time_pat, text):
        return True
        
    # 纯装饰性极短文本（1-2字符）在顶部
    if len(text) <= 2 and rect[3] < 25:
        return True
    return False


def infer_orphan_group_role(group, styles=None, scale=1.0):
    """基于文本内容和字号推断孤儿分组的语义角色。

    优先级：text_note > kpi_summary > filter_bar > text
    """
    texts = [n.get("txt", "") for n in group]
    rects = [n["r"] for n in group if n.get("r")]
    if not rects:
        return "text", "文本"

    min_y = min(r[1] for r in rects)
    max_y = max(r[1] + r[3] for r in rects)

    # 说明文本
    note_prefixes = _get_rule("component_role", "text_note_prefixes", ["说明：", "说明:"])
    if any(any(t.startswith(p) for p in note_prefixes) for t in texts):
        return "text_note", "页面说明"

    # 检查是否有大字号数字（KPI 指标）
    has_big_number = False
    has_label = False
    
    big_num_sz = _get_rule("component_role", "thresholds", {}).get("big_number_font_size", 20)
    val_pat = _get_rule("text_role", "value_pattern", r"-?[\d,]+(\.\d+)?\s*(元|万|万元)?")
    val_ratio_pat = _get_rule("text_role", "value_ratio_pattern", r"-?[\d,.]+\s*[%％]")
    
    for n in group:
        text = n.get("txt", "")
        nid = n.get("id", "")
        font_size = ((styles or {}).get(nid, {}).get("font", {}).get("sz")) or 14
        
        is_numeric = bool(re.fullmatch(val_pat, text) or re.fullmatch(val_ratio_pat, text))
        
        if is_numeric and font_size >= big_num_sz:
            has_big_number = True
        if not is_numeric and len(text) >= 2:
            has_label = True

    # 大数字 + 标签 → KPI 指标行
    if has_big_number:
        return "data_card", "指标汇总"

    # 多个短文本在同一行 → 筛选栏（固定像素阈值）
    row_height_threshold = _get_rule("orphan_group", "row_height_threshold", 50)
    
    if len(group) >= 2 and (max_y - min_y) < row_height_threshold:
        # 但如果全是数字，不是筛选栏
        all_numeric = all(bool(re.fullmatch(val_pat, t.strip()) or re.fullmatch(val_ratio_pat, t.strip())) for t in texts)
        if all_numeric:
            return "data_card", "数据行"
        return "filter_bar", "筛选栏"

    return "text", f"文本_{texts[0][:8]}" if texts else "文本"
