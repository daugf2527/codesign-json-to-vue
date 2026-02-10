## 概览
 
此工作流将 Codesign 设计文件转换为响应式 Vue 3 页面，达到 **95%+ 像素级精度** 和 **100% 组件覆盖率**。
 
**核心原则**：使用 `containerRect` 获取精确组件尺寸，**禁止使用 `rect`**。
 
---
 
## 硬性规则（Fail-Fast）

- 先切 Block，再在 Block 内处理；**禁止跨 Block 联合计算 grid/gap/列数**
- Block **不存几何**，所有几何/样式事实写入 `component-manifest`（含 `parent_block_id`）
- `containerRect` **只用于推断**，禁止在主布局表达 top/left/width/height
- Orphan 必须 rescue
- Overlay/Modal 必须提升到 Page 根或 `Teleport`
- DOM 顺序按语义流（标题/正文 > 装饰）
- 违反任一条即 Fail

## 前置条件
 
- Codesign token（`.codesign_token` 文件）
- Python 3
- 项目模板位于 `src/components/templates`

---

### Step 0.5: 项目上下文采集（首次执行一次，组件库变更后重新执行）

> **目标**：扫描项目代码库，生成结构化的组件索引和 Design Token 字典，供后续 AI 步骤做组件映射和代码生成。

```bash
# 1. 组件索引：扫描 Vue SFC → 提取 Props/Slots/Emits/依赖/样式模式
python3 ~/.codex/skills/codesign-json-to-vue/scripts/build-component-index.py \
  <project_root> --out designs/component-index.json

# 2. Design Token 提取：扫描样式 → 挖掘事实 token（颜色/间距/圆角/字号）
python3 ~/.codex/skills/codesign-json-to-vue/scripts/extract-design-tokens.py \
  <project_root> --out designs/design-tokens.json
```

**输出**：
- `component-index.json` — 组件 Props/Slots/Emits + `roleMapping`（manifest role → 候选组件列表）
- `design-tokens.json` — 事实 token + `valueLookup` 反向查找表（`#0069ff` → `var(--kh-color-primary)`）

> ⚠️ AI 在 Step 5-6 生成代码时**必须参考这两个文件**：用 `roleMapping` 选组件，用 `valueLookup` 替换硬编码值。

---

**依赖顺序总结**（🤖 = AI 执行，⚙️ = 脚本执行）：
0. ⚙️ `build-component-index.py` + `extract-design-tokens.py` → component-index.json + design-tokens.json
1. ⚙️ `codesign_pipeline.py` → screen.json + preview.png
2. ⚙️ `simplify-design.py` → lite.json + style.json
3. 🤖 视觉 AI 看预览图 + 文本节点列表 → vision-result.json
4. 🤖 AI 读 index.text 校验锚点 → 修正 vision-result.json
5. 🤖 AI 逐个调用 `search-region.py` → retrieval-results.json
6. 🤖 AI 检测容器冲突 + 语义分组 + rect union → 更新 retrieval-results.json
7. ⚙️ `extract-component-styles.py` → style-extract.json ⚠️ **依赖 #6**
8. 🤖 AI 计算间距 → spacing-tokens.json
9. ⚙️ `build-component-manifest.py` → component-manifest.json
 
---
 
## 完整工作流（7 步）

**复制此检查清单并跟踪进度：**

```
Workflow Progress:
- [ ] Step 1: Download Original Data (⚙️ 脚本)
- [ ] Step 2: Simplify JSON (⚙️ 脚本)
- [ ] Step 3: 视觉 AI 识别 + 精确对齐
  - [ ] 3.1 视觉 AI 组件识别（🤖 预览图 + 文本列表 → vision-result.json）
  - [ ] 3.1.5 锚点校验（🤖 AI 读 index.text 逐条核对，修正幻觉/错别字）
  - [ ] 3.2 锚点对齐（🤖 AI 逐个调用 search-region.py → retrieval-results.json）
  - [ ] 3.2.5 容器冲突修复（🤖 AI 检测共享容器 → 语义分组 → rect union）
  - [ ] 3.3 样式提取（⚙️ 脚本 → style-extract.json）
  - [ ] 3.4 间距推断（🤖 AI 从 containerRect 计算 → spacing-tokens.json）
  - [ ] 3.5 组装 manifest（⚙️ 脚本 → component-manifest.json）
- [ ] Step 4: Pattern & Layout（🤖 AI 推断 grid/flex 策略）
- [ ] Step 5: 组件映射（🤖 AI 读 component-index.json 的 roleMapping）
- [ ] Step 6: Generate Vue Components（🤖 AI 生成响应式 SFC）
- [ ] Step 7: Verification（🤖 AI 13 项 Gate 检查）
```


---
 
### Step 1: 下载原始数据
 
**目标**：下载 meta JSON 和预览图。
 
**命令**：
```bash
# 一行命令流程（推荐）
python3 ~/.codex/skills/codesign-json-to-vue/scripts/codesign_pipeline.py \
  "https://codesign.qq.com/app/design/<design_id>/<screen_id>/inspect"
 
# 或手动下载
python3 scripts/codesign_preview_download.py \
  "https://codesign.qq.com/app/design/<design_id>/<screen_id>/inspect" \
  --out-dir ./designs
```
 
**输出**：
- `screen.{object_id}.json` - 原始 meta JSON
- `screen.{object_id}.preview.png` - 预览图（优先压缩版）
 
**注意**：
- 压缩预览：追加 `?imageMogr2/thumbnail/1580x/format/jpg/quality/85`
- 如果压缩版失败（404/403）则回退到原图
 
---
 
### Step 2: 精简 JSON
 
**目标**：将原始 JSON 转换为轻量级格式以提高处理效率。
 
**命令**：
```bash
python3 scripts/simplify-design.py designs/screen.{object_id}.json
```
 
**输出**：
- `screen.{object_id}.lite.json` - 精简的节点结构（id/pid/t/r/txt/n）
- `screen.{object_id}.style.json` - 样式信息（字体/颜色/边框/圆角）
 
**压缩率**：通常减少 60-70% 体积。
 
---
 
### Step 3: 视觉 AI 识别 + 精确对齐

这是实现 95%+ 精度的**最关键步骤**。

**核心思路**：视觉 AI 看图定“是什么 + 在哪里”，lite.json 提供“精确到像素的怎么画”。

```
视觉 AI 能力边界：
  ✅ 看图知道“这是 KPI 卡片 / 数据表格 / tab 切换”
  ✅ 看图知道“省区贡献内部有 tab + 统计 + 表格 三层嵌套”
  ✅ 看图知道“这 10 行是表格，应该 v-for”
  ❌ 看不清字号是 14px 还是 16px
  ❌ 看不清颜色是 #333333 还是 #666666
  ❌ 看不清间距是 10px 还是 12px

lite.json 能力边界：
  ✅ 精确的文本内容、坐标、字号、字重、颜色
  ✅ 精确的 shape 填充色、圆角、边框、阴影
  ❌ 不知道哪些节点组成一个“组件”
  ❌ 不知道嵌套的语义层级
```

**桥梁**：锚点文本——AI 输出每个组件的代表性文本，脚本拿这个文本去 lite.json 里精确查找节点 ID 和坐标。

---

#### 3.1 视觉 AI 组件识别

> **🤖 视觉 AI 执行**：将预览图 + 文本节点列表一起提供给 AI，输出结构化组件树。
> **🚀 分治策略增强**：对于长页面（Height > 2000px），自动切片识别再合并，避免底部遗漏。

**目标**：识别页面中所有 Block、组件、嵌套关系、重复模式、overlay/modal 层级。

**步骤**：
1. **切片**：
   ```bash
   python3 scripts/slice_preview.py designs/preview.png --max-height 2000 --overlap 400
   ```
2. **识别**（对每个切片）：
   - 输入：`preview_slice_X.png` + 对应的文本节点列表（按 Y 范围筛选）
   - 输出：`vision-result-slice-X.json`
3. **合并**：
   ```bash
   python3 scripts/merge_vision_results.py \
     designs/preview.slices.json \
     designs/vision-result-slice-*.json \
     --out designs/vision-result.json
   ```

**输入**：
1. `preview.png` — 预览图
2. 文本节点列表（从 lite.json 提取，带坐标）

**文本节点列表生成命令**：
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

**Prompt 模板**：见 `references/vision-prompt.md`

**输出**：`vision-result.json`（组件树 + 锚点文本）

```json
{
  "pageInfo": { "width": 375, "height": 2546, "deviceType": "mobile" },
  "blocks": [
    { "id": "B1_Header", "role": "page_header", "anchorText": "阿米巴经营报告", "children": [...] },
    { "id": "B5_Modal", "role": "modal", "layer": "overlay", "anchorText": "确认删除", "children": [...] }
  ],
  "components": [
    { "id": "C1_Title", "role": "page_header", "anchorText": "阿米巴经营报告", "pattern": null },
    { "id": "C10_DataTable", "role": "data_table", "anchorText": "排名",
      "pattern": { "type": "v-for", "count": 10 },
      "columns": ["排名", "省区", "收入", "成本"] }
  ]
}
```

---

#### 3.1.5 锚点文本校验

> **🤖 AI 直接执行**：读取 lite.json 的 `index.text`，逐条核对 vision-result.json 中的锚点文本。

**目标**：解决视觉 AI 产生的"幻觉文本"或微小差异（全角/半角、多字/少字），强制将锚点文本修正为 lite.json 中存在的真实文本。

**AI 执行步骤**：
1. 读取 `lite.json` 的 `index.text` 获取所有真实文本 key
2. 逐条检查 vision-result.json 中的锚点：
   - `blocks[].anchorText`
   - `components[].anchorText`
   - `components[].pattern.itemAnchor`
3. 对每个锚点做匹配（逐级降级）：
   - 精确命中 `index.text[key]` → ✅ 通过
   - 子串命中（锚点包含某个 key 或被某个 key 包含）→ ✅ 通过
   - 全角/半角差异、多余空格 → 🔧 直接修正
   - 以上均未命中 → ❌ 在文本列表中找最接近的文本，替换并标注
4. 直接修改 `vision-result.json`，输出校验报告

**质量门槛**：修正后所有锚点必须 100% 可在 index.text 中命中。如果有无法匹配的锚点，需回到 3.1 重新识别。

> 💡 **备选**：也可用 `validate-anchors.py --fix` 脚本执行，效果相同。

---

#### 3.2 锚点文本 → lite.json 精确对齐

> **🤖 AI 编排执行**：AI 读取 vision-result.json 提取所有锚点，逐个调用 `search-region.py`，将结果组装为 `retrieval-results.json`。

**目标**：将 AI 输出的每个组件的锚点文本，在 lite.json 中精确定位到节点 ID 和坐标。

**AI 执行步骤**：
1. 读取 `vision-result.json`，提取所有 `components[].anchorText`
2. 对每个锚点，调用脚本获取精确坐标：
   ```bash
   python3 ~/.codex/skills/codesign-json-to-vue/scripts/search-region.py \
     designs/screen.{object_id}.lite.json --title="<锚点文本>"
   ```
3. 收集所有脚本输出（每个是一个 JSON 对象），组装为 JSON 数组写入 `designs/retrieval-results.json`
4. 检查每个结果的 `quality.confidence`，低于 70% 的需要换一个更独特的锚点文本重试

**输出字段**：
- `containerRect`：**精确卡片尺寸** — **用于组件生成** ✅
- `containerName`：容器节点名称
- `quality.confidence`：检索置信度（应该 >70%）

**关键区别**：
```javascript
// ❌ 错误 - rect 太大
const width = result.rect[2];

// ✅ 正确 - containerRect 精确
const width = result.containerRect[2];
const height = result.containerRect[3];
```

---

#### 3.2.5 容器冲突检测与修复（🤖 AI 执行）

> **核心问题**：多个组件的 `containerRect` 完全相同或高度重叠（IoU > 0.9），说明它们共享同一个大容器。这会导致后续样式提取"串味"、manifest 语义模糊。

**AI 执行步骤**：
1. **检测冲突**：扫描 `retrieval-results.json`，找出 `containerRect` 相同或 IoU > 0.9 的组件组
2. **坐标系转换**：`containerRect` 是绝对坐标，`lite.json` 节点 `r` 是相对坐标。转换公式：
   ```
   relRect = [absRect[0] - root_rect[0], absRect[1] - root_rect[1], absRect[2], absRect[3]]
   ```
   其中 `root_rect` 来自 `lite.json → meta.root_rect`
3. **收集候选节点**：用转换后的相对 rect，在 `lite.json` 中提取该区域内所有文本节点
4. **语义推断分组**（AI 核心能力）：
   - **第一优先级：vision description 引导**——读取 `vision-result.json` 中每个冲突组件的 `description`，用语义理解判断节点归属。例如 description="同比增长指标 11.2%" → 把"同比"和"11.2%"分到一组
   - **第二优先级：空间聚类**——Y 坐标接近（±5px）的节点优先归为同组
   - **第三优先级：锚点就近**——未分配节点按与各锚点的加权距离（`dy + 0.5*dx`）分配
   - **多层嵌套处理**：如果冲突组内存在子冲突（分组后 2+ 组件仍共享新框），递归执行分组
5. **计算新框**：对每个组件分配到的节点做 `rect union` + **4px padding**（避免边框紧贴文字），再转回绝对坐标
6. **更新结果**：用新的精细 `containerRect` 替换原来的共享容器，写回 `retrieval-results.json`

**AI 推断决策记录**（输出到 console）：
```
容器冲突修复:
  冲突组 [3300,3265,347,121] → 5 个组件
  C6_MainMetric: "同比增长指标" → 节点["531,128","门店购进(万)"] → rect=[3314,3279,82,56]
  C8_YoYIndicator: "同比增长" → 节点["同比","11.2%"] → rect=[3552,3295,67,20]
  ...
```

**回退策略**：
- 如果分组后新框不包含原锚点文本节点 → 回退到原 containerRect
- 仅对冲突组执行，非冲突组件不受影响
- 如果 vision-result.json 缺少 description → 退化到纯空间聚类

**验收**：冲突组件的 containerRect 不再完全相同，每个组件有独立的精细边界。

---

#### 3.3 样式提取（🚫 阻断：必须先完成 3.2 + 3.2.5）

> **⚠️ 强制前置依赖：必须先执行 Step 3.2 生成 `retrieval-results.json`**

**目标**：为每个已对齐的组件，从 `style.json` 提取精确样式（字号、颜色、背景、圆角、边框等）。

**命令**：
```bash
python3 ~/.codex/skills/codesign-json-to-vue/scripts/extract-component-styles.py \
  designs/screen.{object_id}.lite.json \
  --retrieval designs/retrieval-results.json \
  --out designs/style-extract.json
```

**输出**：`style-extract.json`——每个组件的标题样式、容器样式、内部文本样式。

---

#### 3.4 间距推断

> **🤖 AI 自动执行**：读取 `retrieval-results.json` 中的 `containerRect` 坐标，计算相邻组件间的实际间距。

**目标**：计算组件之间的实际间距（**不要假设为 10px**）。

**方法**：
1. 按 Y 坐标排序，相近 Y 的归为同一行
2. 同行内按 X 排序，计算相邻组件的水平间距 = `next.x - (cur.x + cur.w)`
3. 相邻行之间计算垂直间距 = `nextRow.y - (curRow.y + curRow.h)`

**输出**：`spacing-tokens.json`
```json
{
  "baseWidth": "<页面宽度>",
  "horizontal": { "<语义名>": "<px值>" },
  "vertical": { "<语义名>": "<px值>" }
}
```

---

#### 3.5 组装 Manifest（🚫 阻断：必须先完成 3.1 + 3.2 + 3.3 + 3.4）

**目标**：将视觉 AI 的语义结构（`vision-result.json`）与精确样式数据（`style-extract.json` + `spacing-tokens.json`）合并，生成最终的 `component-manifest.json`。

**数据来源**：
| 字段 | 来源 |
|------|------|
| `id`, `role`, `parentBlock`, `pattern`, `children` | `vision-result.json`（AI 语义） |
| `containerRect`, `rectPage` | `retrieval-results.json`（锚点对齐） |
| `styles`, `textNodes[].style` | `style-extract.json`（精确样式） |
| `spacing` | `spacing-tokens.json`（间距推断） |

**命令**：
```bash
python3 ~/.codex/skills/codesign-json-to-vue/scripts/build-component-manifest.py \
  --vision designs/vision-result.json \
  --retrieval designs/retrieval-results.json \
  --style-extract designs/style-extract.json \
  --spacing designs/spacing-tokens.json \
  --lite designs/screen.{object_id}.lite.json \
  --style designs/screen.{object_id}.style.json \
  --out designs/component-manifest.json
```

> ⚠️ `--vision` 参数是关键：它将 AI 识别的语义结构（blocks/roles/pattern/children/columns）合并到 manifest 中。不传此参数会退化为自动空间聚类，丢失语义信息。

**输出**：
- `component-manifest.json` — 唯一真相源（组件 ID、角色、约束、文本节点、blocks、样式）
- `component-manifest.derived.json` — 调试信息（name、sizeBasis、quality）

---

### Step 4: 模式与布局

> **🤖 AI 自动执行**：读取 `component-manifest.json`，结合 `vision-result.json` 中的 `pattern` 信息，推断布局策略。

**注意**：Step 3.1 视觉 AI 已经识别了重复模式（`pattern` 字段）和层级分类（`layer` 字段），此步骤在其基础上推断 CSS 布局。模式确认（≥3 个重复是否都标注了 pattern）在 Step 7 验证中检查。

#### 4.1 Block 布局推断

**目标**：为每个 Block 独立推断 CSS 布局策略（grid/flex）。

**规则**：
- 禁止跨 Block 联合计算 grid/gap/列数
- 只输出策略描述，不输出绝对像素值
- 间距使用 `spacing-tokens.json` 中的实测值

#### 4.2 页面组合

**目标**：拼接 Block 为 Page，DOM 顺序遵循语义流。

**规则**：
- DOM 顺序：标题/正文 > 装饰
- 禁止仅按坐标排序

### Step 5: 组件映射（Block 容器 / Component 原子）

> **🤖 AI 语义推断执行**：将 manifest 中的抽象组件映射到项目中的具体 Vue 组件。roleMapping 只是起点，AI 语义理解是核心。

**输入**：
- `component-manifest.json`
- `designs/component-index.json`（Step 0.5 生成的组件索引，含 `roleMapping` + 每个组件的 `props/slots/emits`）
- `designs/design-tokens.json`（Step 0.5 生成的 token 字典，含 `valueLookup`）
- `references/project-mapping.md`（通用映射模式参考）

**AI 三级推断策略**：

**Level 1：roleMapping 直接命中**
- 读取 `component-index.json` 的 `roleMapping[role]`，获取候选组件列表
- 如果候选 ≥ 1 个，进入 Level 1.5 精选

**Level 1.5：候选精选（多候选时）**
- 读取每个候选组件的 `props`/`slots` 签名
- 与 manifest 组件的 `textNodes` 数量、`pattern` 类型、`children` 结构做语义匹配
- 例如：manifest 有 `pattern.type=grid, count=3` → 优选有 `columns` prop 的组件

**Level 2：语义推断（roleMapping 未命中）**
- AI 读取 manifest 组件的 `role` + `description` + `textNodes`
- 扫描 `component-index.json` 全量组件列表，按语义相似度匹配
- 推断线索：
  - `description` 关键词 → 组件名/category 匹配（如"进度条" → `ProgressBar`）
  - `textNodes` 结构 → props 签名匹配（如 3 个 textNode → 有 3 个 slot 的组件）
  - `pattern.type` → 组件内部是否支持列表渲染

**Level 3：无匹配决策树**
- 如果 Level 2 仍无匹配，AI 判断：
  - **简单组件**（≤3 个 textNodes，无 pattern）→ **内联实现**：用 `<div>` + CSS 直接写
  - **复杂组件**（>3 个 textNodes 或有 pattern）→ **创建新组件**：在 `src/components/templates/` 下新建
  - **布局容器**（Block 级别）→ **用 grid/flex 容器**：不需要映射到具体组件

**输出：映射决策表**（AI 必须在生成代码前输出）：
```
组件映射决策:
| manifest ID          | role            | 映射目标                    | 级别   | 理由 |
|----------------------|-----------------|----------------------------|--------|------|
| cmp_main_531_128     | metric_value    | KpiCardProgress             | L1     | roleMapping 命中 data_card |
| cmp_main_trend       | trend_indicator | 内联 <div>                  | L3     | 简单组件，2 个 textNode |
| cmp_main_table       | data_table      | src/components/RankTable    | L2     | description 含"排名表格" |
```

**映射规则**：
- 优先复用项目已有组件（禁止重复造轮子）
- 角色名是语义提示，不是硬编码 key（同一个 `data_table` 角色在不同项目中可能映射到不同组件）
- 参考 `references/project-mapping.md` 了解项目组件库的通用映射模式
- `design-tokens.json` 的 `valueLookup` 用于 Step 6 生成代码时替换硬编码值

---
 
### Step 6: 生成 Vue 组件

> **🤖 AI 语义推断生成**：不是机械地模板填充，而是理解设计意图后生成符合项目风格的响应式 SFC。

**⚠️ 关键规则：必须查阅 `style-extract.json`，禁止凭经验脑补样式！**
- 写 Header 背景色前，先查 `style-extract.json` 中 Header 组件的 `fill`。
- 写文字颜色前，先查 `color`。
- **只有当文件中没有样式数据时，才允许使用默认值。**

**目标**：基于 `component-manifest.json` 生成响应式 Vue SFC。

**生成流程**：
1. 读取 `component-manifest.json`（唯一真相源）
2. 遍历 blocks → AI 推断布局策略 → 生成容器
3. 遍历 components → 使用 Step 5 映射决策 → 填充 props/slots
4. 有 `pattern` 的组件 → AI 生成 mock data + `v-for`
5. 样式 → AI 用 design-tokens 替换硬编码值

**AI 推断能力清单**：

**① 布局推断（从 rectPage 坐标计算）**
- 读取同一 block 内所有组件的 `rectPage`，推断排列方式：
  - Y 坐标相近（±10px）的组件 → 同一行 → `flex-direction: row` 或 `grid-template-columns`
  - X 坐标相近（±10px）的组件 → 同一列 → `flex-direction: column`
- 列数推断：同行组件数 = grid 列数，用 `repeat(N, minmax(0, 1fr))`
- 间距推断：相邻组件 rectPage 之间的 gap = `clamp(gap*0.8, gap, gap*1.2)`

**② Design Token 替换（从 valueLookup 查表）**
- 生成样式时，先查 `design-tokens.json` 的 `valueLookup`：
  - 颜色 `#333333` → `var(--kh-color-text-primary)`
  - 字号 `14px` → 如有对应 token 则替换，否则保留原值
  - 间距 `16px` → 如有对应 token 则替换
- **AI 判断**：只替换高频 token（出现 ≥3 次的），低频值保留原始值避免过度抽象

**③ Mock Data 生成（pattern 组件）**
- `pattern.type=v-for, count=10` → 生成 10 条 mock 数据
- 数据字段从 `textNodes` 和 `columns` 推断：
  ```js
  // manifest: columns=["排名","省区","门店数(家)","8月任务","8月门店购进"]
  const mockData = Array.from({ length: 10 }, (_, i) => ({
    rank: i + 1,
    province: ['北京','上海','广东',...][i],
    stores: Math.floor(Math.random() * 1000),
    task: (Math.random() * 100).toFixed(1),
    purchase: (Math.random() * 10000).toFixed(0),
  }))
  ```

**④ 组件组合决策**
- **映射到已有组件**：生成 `<KpiCardProgress :value="531128" :target="550000" />`，props 从 textNodes 提取
- **内联实现**：简单组件直接写 template + scoped CSS
- **新建组件**：复杂组件在 `src/components/templates/` 下新建，然后在页面中 import

**关键字段用途**：
| manifest 字段 | 用途 |
|--------------|------|
| `role` + `description` | 选择组件模板（Step 5 映射决策） |
| `rectPage` | 推断布局行列和间距（不直接写死尺寸） |
| `styles` → `container.styleRef` | 精确字号、颜色、背景、圆角 |
| `textNodes` | 填充文本内容和 props |
| `pattern` | 决定 `v-for` / grid 结构 + mock data |
| `children` | 决定嵌套组件结构 |
| `columns` | 表格列定义 |
| `spacing` | 间距值（用 `clamp()` 包装） |

**样式规范**：
- 间距用 `clamp(min, preferred, max)` 或 `vw` 单位
- 颜色/字号/圆角优先用 design token（`var(--xx)`），无 token 则用 manifest 精确值
- 布局用 `grid` / `flex`，禁止 `position: absolute`
- 响应式：`min-width: 0` 防溢出，`max-width: 100%` 防超宽

---
 
### Step 7: 验证

> **🤖 AI 智能验证**：不只是结构检查，更做语义验证、文本覆盖审计、代码质量审查，并对失败项给出修复建议。

**目标**：通过智能 Gate 验证 95%+ 精度和 100% 覆盖率。**任何违规 = 失败。**

**manifest 字段名速查**（AI 检查时注意用正确的字段名）：
| 概念 | manifest 字段 | 说明 |
|------|-------------|------|
| 组件 ID | `componentId` | 非 `id` |
| 所属 Block | `parentBlockId` | 非 `parentBlock` |
| 页面坐标 | `rectPage` | 非 `containerRect`（后者在 retrieval 中） |
| 容器样式 | `container.styleRef` → `styles[ref]` | 间接引用共享样式表 |
| 文本节点 | `textNodes[]` | 每个组件的文本列表 |
| Block 列表 | `blocks[].id` / `.children` | Block 内组件 ID 列表 |

**验证分三轮执行**：

#### 第一轮：结构 Gate（manifest 自检）
1. 组件数量：`manifest.components.length` ≥ `vision.components.length`
2. 无孤立组件：所有组件的 `parentBlockId` 非空
3. Block 完整：每个 block 的 `children` 与组件的 `parentBlockId` 双向一致
4. Overlay/Modal 的 block `layer=overlay`，不在基础 DOM 中
5. ≥3 个重复已通过 `v-for` 折叠（对照 vision 的 `pattern`）
6. DOM 顺序遵循语义流

#### 第二轮：语义 Gate（AI 推断验证）
7. **文本覆盖审计**：遍历 manifest 所有 `textNodes`，检查生成代码中是否包含每个文本（允许截断但不允许遗漏）
8. **组件映射合理性**：检查 Step 5 映射决策表，AI 判断映射是否语义合理（如"进度条"不应映射到"表格组件"）
9. **样式一致性**：抽查 3-5 个组件，对比 manifest `styles` 中的颜色/字号与生成代码中的实际值
10. **Design Token 使用率**：生成代码中 `var(--` 出现次数 / 总样式值数量 ≥ 30%（如有 token 可用）

#### 第三轮：代码 Gate（生成代码审查）
11. `rectPage` 存在（每个组件有页面坐标）
12. 主布局使用 grid/flex，**grep 检查无 `position: absolute` / `top:` / `left:`**
13. 响应式：有 `clamp()` 或 `minmax()` 或 `vw` 使用（至少出现 1 次）

**失败项修复建议**（AI 必须对每个失败项输出修复方案）：
```
Gate 检查结果:
| # | 检查项 | 状态 | 问题 | 修复建议 |
|---|--------|------|------|----------|
| 2 | 孤立组件 | ❌ | cmp_orphan_1 无 parentBlockId | 检查 vision-result 是否遗漏该组件所属 block |
| 7 | 文本覆盖 | ⚠️ | "月均(万)" 未出现在代码中 | C14_SummaryMetrics 缺少第 3 个 slot |
| 12 | 布局规范 | ❌ | .table-header 用了 position:absolute | 改为 position:sticky; top:0 |
```

**回归检查**（修复后必须执行）：
- 修复一个问题后，重新运行全部 13 项 Gate
- 确认修复没有引入新问题（如补文本后导致布局溢出）
- 如果修复引入新问题，AI 分析根因并一并修复
- 最终状态：**13/13 PASS** 才算通过

## 常见错误与解决方案

### 错误 1: 视觉 AI 遗漏组件
**症状**：`vision-result.json` 中组件数量少于预览图中可见的  
**原因**：AI 扫描不够系统，或将多个组件合并为一个  
**解决方案**：在 prompt 中强调"100% 覆盖"，对照文本节点列表逐一核对

### 错误 2: 锚点文本匹配失败
**症状**：`search-region.py` 返回 `TITLE_NOT_FOUND`  
**原因**：AI 输出的锚点文本与 lite.json 中的实际文本不一致（多/少字、全角/半角差异）  
**解决方案**：用文本节点列表核对，修正锚点文本后重新对齐

### 错误 3: 使用 rect 而非 containerRect
**症状**：组件尺寸过大，与设计不匹配  
**原因**：使用了 `rect`（语义区域）而非 `containerRect`（精确容器）  
**解决方案**：始终使用 `containerRect[2]` 和 `containerRect[3]`

### 错误 4: 假设间距
**症状**：布局间距不准确  
**原因**：未从 `containerRect` 坐标计算实际间距  
**解决方案**：按 Step 3.4 方法计算，不要假设为 10px

### 错误 5: 角色映射不匹配
**症状**：生成的 Vue 组件与设计稿视觉差异大  
**原因**：AI 定义的角色名与项目组件库不对应  
**解决方案**：Step 5 映射时结合 `description` 字段理解组件含义，不要仅依赖角色名

---

## 精度目标

### 像素级精度 (95%+)
- ✅ 使用 `containerRect` 获取精确尺寸
- ✅ 间距从坐标实测，不假设
- ✅ 字号/圆角/边框从 `style-extract.json` 精确提取

### 视觉还原 (90%+)
- ✅ 颜色精确匹配（来自 lite.json 精确值）
- ✅ 字体/字重精确匹配
- ✅ 背景色/渐变/阴影精确匹配

### 组件覆盖 (100%)
- ✅ 视觉 AI 系统扫描，不遗漏
- ✅ 锚点对齐 100% 成功率
- ✅ 嵌套关系和重复模式正确标注

---
 
## 输出文件
 
```
designs/
├── screen.{object_id}.json           # 原始 meta JSON
├── screen.{object_id}.lite.json      # 精简结构
├── screen.{object_id}.style.json     # 样式信息
├── screen.{object_id}.preview.png    # 预览图
├── vision-result.json                # 视觉 AI 输出（组件树 + 锚点文本）
├── retrieval-results.json            # 锚点对齐结果（精确坐标）
├── style-extract.json                # 样式提取结果
├── spacing-tokens.json               # 间距 token
├── component-manifest.json           # 完整组件 manifest
└── batch-retrieve.sh                 # 批处理对齐脚本
 
src/views/example/
└── index.vue                         # 生成的页面组件
```
 
---
 
## 最佳实践

1. **视觉 AI 先行**：先让 AI 看图理解全局结构，再用脚本提取精确数据
2. **锚点文本核对**：AI 输出的锚点文本必须在文本节点列表中确认存在
3. **始终用 `containerRect`**：尺寸计算只用 `containerRect`，不用 `rect`
4. **间距实测**：从 `containerRect` 坐标计算，不假设
5. **100% 覆盖再继续**：Step 3.1 完成后，对照预览图逐一核对，确认无遗漏
6. **角色名是提示不是约束**：Step 5 映射时结合 `description` 理解含义

---

## 故障排查

**Q: 锚点文本对齐失败（TITLE_NOT_FOUND）？**  
A: AI 输出的文本与 lite.json 中的实际文本不一致。
```bash
# 列出所有实际文本，找到正确的锚点
cat designs/screen.*.lite.json | python3 -c "
import json, sys
data = json.load(sys.stdin)
texts = [n['txt'] for n in data['nodes'] if n.get('txt')]
print('\n'.join(sorted(set(texts))))
"
```

**Q: 检索置信度 < 70%？**  
A: 锚点文本可能不够具体，尝试换一个更独特的文本。用 `--debug=2` 查看详情。

**Q: 组件尺寸与预览图不匹配？**  
A: 确认使用的是 `containerRect`，而非 `rect`。

**Q: 多个组件的 containerRect 位置相同？**  
A: 这是嵌套容器设计模式（多个子组件共享一个背景容器）。在 `vision-result.json` 中用 `children` 表达嵌套关系，生成 Vue 时创建容器组件包裹子组件。

**Q: 视觉 AI 输出的组件数量对不上？**  
A: 对照文本节点列表逐一核对。常见遗漏：嵌套容器内的子组件、设计稿底部的组件、纵向铺排的多个 tab 状态。

---

## 参考资源

- `scripts/codesign_pipeline.py` — Step 1+2 一行命令流程
- `scripts/simplify-design.py` — JSON 精简
- `scripts/search-region.py` — 锚点文本对齐（findTitle + findContainerRect）
- `scripts/extract-component-styles.py` — 样式提取
- `scripts/build-component-manifest.py` — manifest 组装
- `references/vision-prompt.md` — 视觉 AI prompt 模板
- `references/project-mapping.md` — 项目组件库映射模式
