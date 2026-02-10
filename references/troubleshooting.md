# CoDesign 转 Vue 常见问题与解决方案

## 📚 概览

本文档记录了实际项目中遇到的问题和经过验证的解决方案。

---

## 🔧 问题分类

### 1. 嵌套容器识别问题

> ✅ **已融入主流程**：Step 3.2.5 容器冲突检测与修复会自动处理此问题。AI 会检测共享 containerRect 的组件，做语义分组并计算精细边界。以下内容仅作参考。

#### 问题描述
多个组件的 `containerRect` 返回相同的位置和尺寸，误以为是检索错误或 bug。

#### 实际原因
这是**嵌套容器设计模式**，多个指标共享一个背景容器。

#### 识别特征
- 多个指标有相同的 `containerRect`
- 容器有明显的背景色（如 #F6F8FF）
- 容器有圆角设计（如 5px）
- 指标在视觉上属于同一个区块

#### 自动修复流程（Step 3.2.5）
AI 会自动检测容器冲突，并执行：
1. 提取共享容器内的所有节点
2. 根据空间位置和语义分组
3. 为每个组件计算独立的精细 containerRect（节点 rect union）
4. 更新 `retrieval-results.json`

#### 手动修复方案（备选）

**步骤 1：确认嵌套结构**
```bash
# 检查容器节点
python3 search-region.py lite.json --title="标题1" --debug=2
# 查看 containerName 和 containerRect
```

**步骤 2：创建容器组件**
```vue
<!-- MetricsGroup.vue -->
<template>
  <div class="metrics-group">
    <div v-for="(metric, index) in metrics" :key="index" class="metric-item">
      <div class="metric-title">{{ metric.title }}</div>
      <div class="metric-value">{{ metric.value }}</div>
      <div class="metric-trends">
        <div v-for="trend in metric.trends" :key="trend.label">
          {{ trend.label }}: {{ trend.value }}
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped lang="scss">
.metrics-group {
  display: flex;
  gap: 0;
  background: /* 从 style.json提取背景色 */;
  border-radius: /* 从 style.json提取圆角 */;
  padding: 16px;
  
  .metric-item {
    flex: 1;
    padding: 0 20px;
    
    &:not(:last-child)::after {
      content: "";
      position: absolute;
      right: 0;
      width: 1px;
      height: 80%;
      background: /* 从 style.json提取分隔线颜色 */;
    }
  }
}
</style>
```

**步骤 3：使用容器组件**
```vue
<MetricsGroup :metrics="[
  { title: '指标A', value: 12345, trends: [...] },
  { title: '指标B', value: 67890, trends: [...] },
  { title: '指标C', value: 54321, trends: [...] }
]" />
```

#### 关键经验
- 嵌套容器是常见设计模式，不是 bug
- `containerRect` 返回外层容器尺寸是正确的
- 需要创建专门的容器组件处理这种布局
- 不要假设每个指标都是独立卡片

---

### 2. 标题文本不匹配问题

> **✅ 已融入主流程**：Step 3.1.5 "锚点校验" 会自动检测并修正文本差异。

#### 问题描述
使用预览图上看到的标题进行检索时，返回 `TITLE_NOT_FOUND` 错误。

#### 实际原因
预览图显示的文本与设计稿中的实际文本节点不一致。

#### 示例
- **预览图显示**：`总金额（万元）`
- **实际文本节点**：`总金额(万)`

#### 解决方案

**方法 1：提取所有文本（推荐）**
```bash
# 提取所有文本节点
cat designs/screen.lite.json | python3 -c "
import json, sys
data = json.load(sys.stdin)
texts = [n['txt'] for n in data['nodes'] if n.get('txt')]
print('\n'.join(sorted(set(texts))))
"

# 找到正确的标题后再检索
python3 search-region.py lite.json --title="总金额(万)"
```

**方法 2：模糊匹配**
```bash
# 搜索包含关键字的文本
cat designs/screen.lite.json | python3 -c "
import json, sys
data = json.load(sys.stdin)
texts = [n['txt'] for n in data['nodes'] if n.get('txt') and '总金额' in n['txt']]
print('\n'.join(texts))
"
```

**方法 3：使用 grep**
```bash
# 在 lite.json 中搜索文本
grep -o '"txt":"[^"]*总金额[^"]*"' designs/screen.lite.json
```

#### 关键经验
- ✅ 始终先验证实际文本再检索
- ✅ 预览图仅供视觉参考，不能作为检索依据
- ✅ 提取文本列表是最可靠的方法
- ❌ 不要直接使用预览图上的文字

---

### 3. 摘要生成失败问题（已废弃）

> ⚠️ `codesign_summarize.py` 脚本已被移除，当前 pipeline 不再包含摘要生成步骤。以下内容仅作历史参考。

#### 问题描述
执行旧版 `codesign_pipeline.py` 时，摘要生成步骤报错：
```
AttributeError: 'str' object has no attribute 'get'
```

#### 实际原因
已移除的 `codesign_summarize.py` 脚本期望旧版 JSON 格式，与 lite.json v5 格式不兼容。

**v5 格式**：
```json
{
  "nodes": [
    {"id": "xxx", "pid": "yyy", "t": "shape", "r": [x,y,w,h]}
  ]
}
```

**旧格式期望**：
```python
lid = layer.get("object_id")  # 期望 layer 是 dict
```

#### 解决方案

**方案 1：跳过摘要生成（推荐）**
```bash
# 摘要文件非必需，核心文件已足够
# lite.json + style.json + 预览图 = 完整信息
```

**方案 2：手动生成摘要**
```bash
# 使用简单的统计脚本
cat designs/screen.lite.json | python3 -c "
import json, sys
data = json.load(sys.stdin)
nodes = data['nodes']
print(f'总节点数: {len(nodes)}')
print(f'文本节点: {len([n for n in nodes if n.get(\"txt\")])}')
print(f'形状节点: {len([n for n in nodes if n[\"t\"] == \"shape\"])}')
"
```

#### 关键经验
- ✅ 摘要文件不是必需的
- ✅ lite.json + style.json 包含所有必要信息
- ✅ 预览图 + 手动识别更可靠
- ❌ 不要因为摘要失败而停止流程

---

### 4. 组件数量识别不完整

> **✅ 部分改善**：Step 3.1 的"100% 覆盖"规则 + Step 3.2.5 容器冲突检测有助于避免遗漏，但仍需 AI 系统扫描。

#### 问题描述
只识别出部分组件，总数与预览图不符。

#### 常见原因
1. 只识别了独立卡片，遗漏嵌套容器内的指标
2. 扫描预览图不够系统
3. 误判某些区域为装饰元素

#### 主流程保障
- Step 3.1：vision-prompt 明确要求"100% 覆盖"和"系统扫描（上→下，左→右）"
- Step 3.2.5：容器冲突检测确保共享容器内的所有组件都被正确识别
- Step 7：验证步骤会检查组件数量是否与 vision-result 一致

#### 解决方案

**步骤 1：系统扫描预览图**
```
扫描顺序：从上到下，从左到右
记录内容：
- 标题文字（精确）
- 数值
- 趋势指标
- 背景容器
```

**步骤 2：识别容器结构**
```
检查项：
✓ 是否有背景色块？
✓ 是否有圆角？
✓ 多个指标是否在同一个视觉区块内？
✓ 容器尺寸是多少？
```

**步骤 3：统计验证**
```
计算公式：
总组件数 = 独立组件数 + Σ(每个容器内的组件数)

示例：
- 容器1：3个指标（业务指标A组）
- 容器2：3个指标（业务指标B组）
- 独立：4个指标（业务指标C组）
- 总计：3 + 3 + 4 = 10个 ✅
```

**步骤 4：创建检查清单**
```markdown
## 组件识别清单

### 第一行（容器A）
- [ ] 指标A1
- [ ] 指标A2
- [ ] 指标A3

### 第二行（容器B）
- [ ] 指标B1
- [ ] 指标B2
- [ ] 指标B3

### 右侧独立指标
- [ ] 指标C1
- [ ] 指标C2
- [ ] 指标C3
- [ ] 指标C4

总计：10个 ✅
```

#### 关键经验
- ✅ 系统扫描预览图（上→下，左→右）
- ✅ 识别背景容器（颜色、圆角、尺寸）
- ✅ 统计容器内指标数量
- ✅ 验证总数与预览图一致
- ❌ 不要遗漏嵌套容器内的指标

---

## 最佳实践

### 组件识别流程

```mermaid
graph TD
    A[查看预览图] --> B[系统扫描所有元素]
    B --> C{是否有背景容器?}
    C -->|是| D[识别容器结构]
    C -->|否| E[记录独立组件]
    D --> F[统计容器内指标]
    E --> G[汇总所有组件]
    F --> G
    G --> H[验证总数]
    H --> I{数量正确?}
    I -->|是| J[开始检索]
    I -->|否| B
```

### 检索前检查清单

- [ ] 已查看预览图
- [ ] 已系统扫描所有元素
- [ ] 已识别背景容器
- [ ] 已统计容器内指标
- [ ] 已验证组件总数
- [ ] 已提取实际文本列表
- [ ] 已准备检索脚本

### 代码质量检查

- [ ] 使用 `containerRect` 而非 `rect`
- [ ] 实测间距，不假设 10px
- [ ] 提取 `style.json` 样式
- [ ] 创建容器组件处理嵌套
- [ ] 通过 ESLint 检查
- [ ] 通过 TypeScript 检查

---
