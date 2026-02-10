# 项目映射（模板组件）

> **使用说明**：本文档提供通用映射模式。AI 在 Step 5-6 会读取以下文件做组件映射：
> - `designs/component-index.json` — 组件索引，含 `roleMapping`（manifest role → 候选组件列表）和每个组件的 Props/Slots/Emits
> - `designs/design-tokens.json` — token 字典，含 `valueLookup`（硬编码值 → CSS 变量）
> 
> 这两个文件由 Step 0.5 的脚本生成，无需手动配置。

## 导入与设置
- 必须从 'vue' 导入 `ref`。如果使用页面布局组件，还需导入 `computed`。
- **推荐模式（使用页面布局）：**
  - `const layoutRef = ref<InstanceType<typeof PageLayout>>()`
  - `const containerRef = computed(() => layoutRef.value?.pageContainerRef)`
- **备用模式（不使用页面布局）：**
  - `const containerRef = ref<HTMLElement>()` 并绑定到根容器。
- 组件导入路径：`@/components/templates`（按项目实际路径调整）

## 标题/属性提取规则
- 卡片/面板/图表/表格组件：
  - 使用容器内**左上角****字号最大**的文本作为 `title`。
  - 将该文本节点从插槽内容中移除。
- 页面布局组件：
  - 显式的页面标题文本映射到相应属性（例如：`filename` / `title`）。

## 布局映射

以下为通用映射规则。AI 会在 Step 5 自动扫描项目组件库，将 manifest 中的角色映射到实际组件：

| manifest 角色 | 通用组件类型 | 示例组件名 |
|---------------|-------------|-----------|
| 页面根 | 页面包装器 | `PageLayout` |
| `kpi_card` / `data_card` | 指标卡片 | `CardWrapper` |
| `chart_panel` | 图表面板 | `ChartPanel` |
| 表格类 | 表格面板 | `TablePanel` |
| 通用容器 | 通用面板 | `PanelShell` |
| `filter_bar` | 筛选区 | 页面布局的 `filters` 插槽 |

## 语义清单项 -> 模板映射示例
- KPI 卡片区 → `CardWrapper` + grid 布局
- 趋势区（图表） → `ChartPanel` + 图表占位符
- 排名区（表格） → `TablePanel` + 表头组件（如需操作）
- 完成/进度区 → `PanelShell` + 进度条/列表


## 筛选器示例（如使用 Element Plus）
```vue
<el-select v-model="value" multiple collapse-tags collapse-tags-tooltip>
  <template #tag>
    <el-tag v-for="item in selected" :key="item" closable>{{ item }}</el-tag>
  </template>
</el-select>
```

## 样式约定
- 使用 scoped 样式（CSS/SCSS/Less 等）
- 优先使用 grid/flex 配合 `fr` 和 `clamp()` 实现响应式间距
- 排版遵循 style.json（字体家族/粗细/大小/行高/颜色）
- 避免绝对定位，优先使用流式布局

## 最小脚手架
```vue
<template>
  <PageLayout ref="layoutRef" :title="pageTitle">
    <template #filters><!-- 筛选器 --></template>
    <CardWrapper title="卡片标题">...</CardWrapper>
    <ChartPanel title="图表标题">...</ChartPanel>
  </PageLayout>
</template>
```
