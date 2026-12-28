---
type: concept
title: Кластерное освещение на GPU
tags: [rendering]
created: 2026-12-26
updated: 2026-12-26
sources: [briefs/clustered-lighting.md]
verified_at: ebeca4c9
---

# Кластерное освещение

Урок `handbook/course/c3-shading/clustered-lighting.md` и справочник `handbook/engine/rendering/lighting-shadows-post.md`, раздел 5.3.

## Факты

- `clustered.json` наследует `migrated.json` и включает сетку 64 пикселя × 24 слоя с бюджетом 16 МиБ. Пак объявлен для Windows, Linux, macOS и iOS. `assets_packs/clustered_lighting/renderPipeline/clustered.json:L1-L15` `assets_packs/clustered_lighting/pack.json:L1-L5`
- `ClusteredLighting::create` проверяет возможности устройства и подменяет шейдеры штатных `Lighting` и `Transparent`. Пайплайн с `LightPasses` пропускается. `src/engine/renderModule/renderGraph/clusteredLighting.cpp:L50-L98`
- `GameRenderer` подготавливает маски для вида до проходов графа. `ClusterParams` занимает 32 байта. Слоты UBO камеры, SSBO света, масок и UBO параметров — 0, 1, 7, 32. `src/engine/renderModule/gameRenderer.cpp:L1330-L1334` `src/engine/renderModule/renderGraph/clusteredLighting.cpp:L17-L27` `src/engine/renderModule/renderGraph/clusteredLighting.cpp:L42-L47`
- Сетка содержит \(\lceil W/T\rceil\lceil H/T\rceil S\) ячеек для размера кадра \(W,H\), тайла \(T\) и числа слоёв \(S\). На ячейку приходится \(\max(1,\lceil L/32\rceil)\) слов для \(L\) записей. `src/engine/renderModule/renderGraph/clusteredLighting.cpp:L108-L119`
- Границы слоя равны \(d_k=n(f/n)^{k/S}\), где \(n,f\) — ближняя и дальняя плоскости. Поток строит AABB, проверяет сферу источника и выставляет его бит. Directional, ambient и источники без конечного положительного радиуса проходят во все ячейки. `assets_packs/clustered_lighting/shaders/render/cluster/build.comp.glsl:L15-L46` `assets_packs/clustered_lighting/shaders/render/cluster/grid.glsl:L11-L18`
- `clusterLights` проецирует мировую позицию и вычисляет индекс слоя по логарифму глубины. `nextLight` читает установленные биты в порядке исходного массива. `assets_packs/clustered_lighting/shaders/render/cluster/lookup.glsl:L14-L39`
- За пределами бюджета масок или допустимого dispatch включается полный обход. У перспективной камеры сохраняется плавное затухание на последних 10% радиуса point и spot. Для ортографической камеры используется полный цикл с базовой формулой. `src/engine/renderModule/renderGraph/clusteredLighting.cpp:L110-L131` `assets/engine/shaders/render/portable/lightingBody.glsl:L114-L123`
- При повторной записи буфера Vulkan и DX12 ставят барьер `GraphicsRead → ComputeWrite`. Фактическое число записей передаётся в `LightCount`, поскольку ёмкость буфера может превышать текущий размер. `src/engine/renderModule/renderGraph/clusteredLighting.cpp:L124-L126` `src/engine/renderModule/renderGraph/clusteredLighting.cpp:L139-L157`

## История изменений

В базовом пресете сохраняется полный перебор. В кластерном варианте шейдеры используют общий код освещения и отдельный механизм обхода. `assets/engine/shaders/render/portable/lightingBody.glsl:L91-L97` `assets_packs/clustered_lighting/shaders/render/cluster/lighting.frag.glsl:L1-L3`

## Открытые вопросы

Время построения масок и выигрыш на последующих проходах зависят от плотности источников. Для сравнения следует сохранить одинаковые настройки дальности и учитывать суммарное GPU-время трёх стадий.

Связано с [[deferred-lighting]] и [[cascaded-shadow-atlas]].
