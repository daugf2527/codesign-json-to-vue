# 视觉 AI 组件识别 Prompt 模板

## 使用方式

将预览图（preview.png）和文本节点列表一起提供给视觉 AI，AI 输出结构化的组件树 JSON。
适用于任意类型的设计稿：报表、电商、表单、聊天、管理后台、落地页……

---

## Prompt 模板

````
你是一个专业的 UI 设计稿分析师。请仔细观察这张设计稿预览图，结合下方的文本节点列表（含精确坐标），输出结构化的组件树。

## 你的任务

1. **从上到下、从左到右**系统扫描预览图
2. 识别所有视觉区域（Block）和其中的组件（Component）
3. 识别嵌套关系（大面板内部的子组件）
4. 识别重复模式（表格行、卡片列表、商品网格等）
5. 为每个组件指定一个**锚点文本**（用于后续在 lite.json 中精确定位）

## 排除项

- 系统 UI（状态栏时间/信号/电池、导航栏返回箭头）→ 跳过，不作为组件

## 角色命名规则

**不要从固定列表中选择角色**。请根据你看到的实际视觉内容，用 `snake_case` 自行命名角色。

命名原则：
- 描述组件**是什么**，而不是它**包含什么数据**
- 用通用的 UI 术语，不要用业务术语
- 粒度适中：太粗（"panel"）没有信息量，太细（"blue_rounded_card_with_number"）不可复用

好的角色名示例：
- `page_header`, `nav_bar`, `search_bar`
- `tab_bar`, `segmented_control`, `filter_group`
- `metric_card`, `stat_grid`, `progress_bar`
- `data_table`, `list_item`, `ranking_list`
- `chart_area`, `line_chart`, `bar_chart`, `pie_chart`
- `form_field`, `input_group`, `radio_group`
- `image_carousel`, `product_card`, `avatar_row`
- `action_bar`, `button_group`, `fab`
- `modal`, `toast`, `popover`, `drawer`
- `section`, `card_container`, `collapsible_panel`

以上仅为参考，你可以自由创造任何合适的角色名。

## 输出格式

严格输出以下 JSON 结构：

```json
{
  "pageInfo": {
    "width": "<从文本节点坐标推断或直接观察>",
    "height": "<从文本节点坐标推断或直接观察>",
    "deviceType": "mobile | tablet | desktop",
    "description": "<一句话描述页面用途和内容>"
  },
  "blocks": [
    {
      "id": "B<序号>_<语义名>",
      "role": "<自定义角色名>",
      "layer": "base | overlay",
      "description": "<这个区域包含什么>",
      "anchorText": "<该区域最具辨识度的文本>",
      "children": ["<子组件id>", "..."]
    }
  ],
  "components": [
    {
      "id": "C<序号>_<语义名>",
      "role": "<自定义角色名>",
      "parentBlock": "<所属 block id>",
      "anchorText": "<该组件最具辨识度的文本，必须是预览图中实际可见的文本>",
      "description": "<组件的视觉内容描述>",
      "pattern": null,
      "children": null,
      "columns": null
    }
  ]
}
```

### 字段说明

**pattern**（仅当存在重复/网格/切换时填写）：
```json
{
  "type": "v-for | grid | tabs | carousel",
  "count": "<重复/项目数量>",
  "itemAnchor": "<单个重复项中的代表性文本>"
}
```
- `v-for`：结构相同的重复行/项（表格行、列表项、商品卡片）
- `grid`：网格排列的同类元素（指标网格、图标网格）
- `tabs`：tab/segment 切换项
- `carousel`：轮播/滑动项

**layer**（block 层级分类）：
- `base`：普通页面内容（默认，可省略）
- `overlay`：弹窗/遮罩/tooltip/drawer/popover（半透明背景、居中浮动、高 z-index）→ 生成时提升到 Page 根或 `Teleport`

**children**（仅当组件内部有可独立识别的子组件时填写）：
- 子组件 id 数组

**columns**（仅当组件是表格/列表时填写）：
- 列名数组，按从左到右顺序

## 关键规则

1. **锚点文本必须从文本节点列表中选取**：直接复制列表中的原文作为 anchorText，禁止自行编造、修改或缩写。如果预览图中看到的文字与列表中的文字有差异（多字/少字/全角半角），**以列表为准**。找不到对应文本时，选择列表中最接近的文本并在 description 中说明差异
2. **嵌套关系必须正确**：大面板内的子组件用 children 表达，不要拍平为同级
3. **重复模式必须标注**：≥3 个结构相同的元素必须标注 pattern
4. **100% 覆盖**：预览图中每个有独立视觉边界的区域都要识别，不能遗漏
5. **设计稿展示 ≠ 运行时结构**：设计稿可能将多个状态/tab 纵向铺排展示，识别时注意区分
6. **同容器多组件识别**：多个指标/卡片可能共享同一个背景容器（有统一的背景色、圆角、边框）。这种情况下：
   - 每个指标仍然是**独立的组件**，各自有自己的 anchorText
   - 用 `children` 表达容器与子组件的嵌套关系
   - 在 description 中说明"共享背景容器"
   - **不要因为它们在同一背景内就合并为一个组件**
   - 后续 Step 3.2.5 会自动处理容器冲突，为每个子组件计算精细边界

## 文本节点列表

以下是设计稿中所有文本节点的精确信息（Y坐标升序），供你对照预览图使用：

```
<在此粘贴 lite.json 的文本节点列表>
```
````

---

## 文本节点列表生成命令

```bash
cat designs/screen.*.lite.json | python3 -c "
import json, sys
data = json.load(sys.stdin)
nodes = data['nodes']
text_nodes = [n for n in nodes if n.get('txt')]
text_nodes.sort(key=lambda n: (n['r'][1], n['r'][0]))
for n in text_nodes:
    r = n['r']
    print(f'Y={r[1]:6.0f} X={r[0]:6.0f} W={r[2]:5.0f} H={r[3]:4.0f}  {n[\"txt\"][:60]}')
"
```

---

## 锚点文本 → lite.json 对齐

AI 输出的锚点文本用于在 lite.json 中精确定位节点。对齐脚本：

```bash
# 单个锚点查找
cat designs/screen.*.lite.json | python3 -c "
import json, sys
data = json.load(sys.stdin)
target = sys.argv[1]
for n in data['nodes']:
    if n.get('txt') and target in n['txt']:
        r = n['r']
        print(f'id={n[\"id\"]}  rect=[{r[0]},{r[1]},{r[2]},{r[3]}]  txt={n[\"txt\"]}')
" "锚点文本"
```

---

## 示例

以下展示两种不同类型页面的输出片段，说明同一个模板如何适配不同设计。

### 示例 A：数据报表页

```json
{
  "pageInfo": { "width": 375, "height": 2546, "deviceType": "mobile",
    "description": "经营报告页，含指标卡片、数据表格和趋势图表" },
  "blocks": [
    { "id": "B1_Header", "role": "page_header", "anchorText": "经营报告",
      "children": ["C1_Title", "C2_PeriodTabs"] },
    { "id": "B2_Metrics", "role": "metric_section", "anchorText": "收入金额",
      "children": ["C3_MainMetric", "C4_SubMetrics"] }
  ],
  "components": [
    { "id": "C4_SubMetrics", "role": "stat_grid", "parentBlock": "B2_Metrics",
      "anchorText": "成本(万)",
      "pattern": { "type": "grid", "count": 4, "itemAnchor": "成本(万)" } }
  ]
}
```

### 示例 B：电商商品列表页

```json
{
  "pageInfo": { "width": 375, "height": 1800, "deviceType": "mobile",
    "description": "商品列表页，含搜索栏、分类导航和商品瀑布流" },
  "blocks": [
    { "id": "B1_TopBar", "role": "search_bar", "anchorText": "搜索商品",
      "children": ["C1_SearchInput", "C2_CartIcon"] },
    { "id": "B2_Categories", "role": "category_nav", "anchorText": "推荐",
      "children": ["C3_CategoryTabs"] },
    { "id": "B3_Products", "role": "product_grid", "anchorText": "¥99.00",
      "children": ["C4_ProductCard"] }
  ],
  "components": [
    { "id": "C3_CategoryTabs", "role": "tab_bar", "parentBlock": "B2_Categories",
      "anchorText": "推荐",
      "pattern": { "type": "tabs", "count": 6, "itemAnchor": "推荐" } },
    { "id": "C4_ProductCard", "role": "product_card", "parentBlock": "B3_Products",
      "anchorText": "¥99.00",
      "pattern": { "type": "v-for", "count": 8, "itemAnchor": "¥99.00" } }
  ]
}
```
