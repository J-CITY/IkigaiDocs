---
type: concept
title: Каскадный атлас теней, центрированный на камере
tags: [rendering, open-question]
created: 2026-11-08
updated: 2026-12-26
sources: [raw/research/04-render-frontend-graph.md, raw/research/07-shading-lighting-gi.md]
verified_at: ebeca4c9
---

# Каскадный атлас теней (camera-centred)

Подробнее: `handbook/engine/rendering/lighting-shadows-post.md`, урок `handbook/course/c3-shading/shadow-mapping.md`.

## Идея

Каскады направленного света покрывают вложенные области вокруг камеры. Дальность задаёт масштаб, а расстояние от камеры до точки определяет выбор тайла.

## Факты

- `CascadeFractions` по умолчанию задаёт доли 0.125, 0.25, 0.5. Последний радиус равен `range`. Для `migrated.json` радиусы равны 12.5, 25, 50 и 100. `src/engine/renderModule/gameRenderer.h:L103-L112` `src/engine/renderModule/gameRenderer.cpp:L2179-L2186` `assets/engine/renderPipeline/migrated.json:L910-L920`
- Ортографический бокс имеет сторону \(2r\) и глубину \(2\,\mathrm{range}\). При `Stabilize=true` координаты центра в плоскости света округляются с шагом \(T=2r/N\), где \(N\) — размер тайла. У стандартного атласа 2048×2048 каждый тайл 1024×1024. `src/engine/renderModule/gameRenderer.cpp:L2203-L2220` `src/engine/renderModule/gameRenderer.cpp:L2273-L2279` `assets/engine/renderPipeline/migrated.json:L107-L122`
- `ShadowUBO.Matrices[11]` хранит четыре каскада, spot и шесть граней point. При виртуальных страницах первого каскада кастеры используют обрезанные матрицы, а получатели — полную. `src/engine/renderModule/gameRenderer.h:L720-L729` `src/engine/renderModule/gameRenderer.cpp:L2170-L2172` `src/engine/renderModule/gameRenderer.cpp:L2251-L2267`
- `directionalVisibility` выбирает каскад по `distance(position, engine_UBO.ViewPos)` и смешивает соседние значения на последних `BlendFraction` интервала. За пределами последнего каскада видимость равна 1. `assets/engine/shaders/render/lib/cascadedShadow.glsl:L82-L103`
- Смещение по глубине состоит из постоянного члена и поправки на наклон, сдвиг по нормали зависит от синуса угла. Оба масштабируются размером текселя. `assets/engine/shaders/render/lib/cascadedShadow.glsl:L12-L24`
- В `migrated.json` два ближних каскада используют PCSS с угловым радиусом 0.5°. При поиске блокеров используются восемь выборок, при их обнаружении — 16 сравнений. Запасной путь — PCF 3×3. `assets/engine/renderPipeline/migrated.json:L918-L920` `assets/engine/shaders/render/lib/cascadedShadow.glsl:L45-L78`
- В обычном CPU-пути перед отрисовкой направленной тени проверяется пересечение кастера с объёмом. При подходящем материале отбираются отдельные инстансы. `src/engine/renderModule/gameRenderer.cpp:L2174-L2176` `src/engine/renderModule/gameRenderer.cpp:L2290-L2322`

## История изменений

Выбор по глубине вида заменён радиальным. Введены стабилизация, смешивание и настраиваемая фильтрация. Глобальный допуск `Settings.x=0.001` используется для spot и point в атласе. `assets/engine/shaders/render/portable/lightingBody.glsl:L41-L67` `src/engine/renderModule/gameRenderer.h:L720-L729`

## Открытые вопросы

Для проверки стабильности сравните медленное равномерное движение камеры при `Stabilize=true` и `false`. При первом режиме сдвиг в пространстве света должен меняться на целое число текселей. Влияние на изображение зависит от движения геометрии и света.


Связано: [[deferred-lighting]], [[screen-space-error-lod-cut]].
