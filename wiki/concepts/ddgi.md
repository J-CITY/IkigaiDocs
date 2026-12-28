---
type: concept
title: DDGI - динамическое диффузное GI на зондах
tags: [rendering, experimental]
created: 2026-11-08
updated: 2026-12-26
sources: [raw/research/07-shading-lighting-gi.md, raw/research/05-render-backends.md]
verified_at: ebeca4c9
---

# DDGI

Подробно: `handbook/engine/rendering/gi-raytracing.md` (раздел 6). Урок курса: `handbook/course/c4-rt-gi/ddgi.md`. Теория: Majercik et al., JCGT 8(2), 2019.

## Факты

- Трассировка: сфера Фибоначчи со случайным поворотом по кадру \(z=1-2(i+0.5)/N\), угол \(i\cdot 2.39996+\rho\); прямой диффузный свет с теневыми лучами, включая выборку точки на прямоугольном источнике; один отскок из прошлого атласа с весом `Options.x` и уверенностью: `assets_packs/raytracing/shaders/raytracing/ddgiTrace.glsl:L38-L68`.
- Выходы: радианс и (направление, расстояние) по осям X (луч) и Y (зонд): `assets_packs/raytracing/shaders/raytracing/ddgiTrace.glsl:L70-L71`. В `assets_packs/raytracing/renderPipeline/hybrid-ddgi.json` стадия `DDGIProbeTrace` запускается 64 x 75 (`assets_packs/raytracing/renderPipeline/hybrid-ddgi.json:L3602-L3603`).
- Атлас: тайл 10x10 на зонд (8x8 октаэдр + рамка 1), освещённость \(\hat E=\frac4N\sum L\cos\theta\) (= E/pi), моменты расстояния с весом \(\cos^{16}\theta\), гистерезис <= 0.98 (в поставляемых материалах 0.9: `assets_packs/raytracing/materials/render/portable/ddgiUpdate.mat:L10`): `assets_packs/raytracing/shaders/render/portable/ddgiUpdate.glsl:L52-L72`.
- Выборка: 8 зондов трилинейно, вес x `max(0.05, n.(-d))` x Чебышёв \((\sigma^2/(\sigma^2+(d-\mu)^2))^3\), нормальное смещение 0.03; в режиме прокрутки альфа = покрытие: `assets_packs/shading_shared/shaders/raytracing/ddgiSample.glsl:L2-L29`.
- Прокрутка и бюджет: `PlanDdgiScroll` - сетка на камере сдвигается целыми ячейками, история переиспользуется при сдвиге меньше сетки, грязные объёмы инвалидируют зонды, `DdgiProbeBudget` строк на кадр по кругу, недействительные зонды первыми: `src/engine/renderModule/indirectLighting/ddgiScroll.cpp:L20-L74`.
- Грязные объёмы строятся из ограничивающих сфер движущихся мешей: `src/engine/renderModule/gameRayTracing.cpp:L60-L79`, `src/engine/renderModule/gameRayTracing.cpp:L448-L463`.
- Сброс по причинам PipelineReload, SceneLoading, SceneTopology, SceneMaterial, LightChange, EnvironmentChange, ResourceUpdate, UserReset: `src/engine/renderModule/renderGraph/screenProbeStage.cpp:L713-L745`.
- Сброс истории при смене света работает и для не-прокручиваемого DDGI: `src/engine/renderModule/gameRenderer.cpp:L1252-L1258`.
- Валидация сетки: `ConfigureScrollingDdgi` (<= 256 зондов, бюджет `[1, размер]`: `src/engine/renderModule/renderGraph/screenProbeStage.cpp:L460-L467`), счётчики осей `[2, 64]`, лучи `[1, 1024]`: `src/engine/renderModule/renderGraph/screenProbeSettings.cpp:L68-L70`.
- Не реализованы: классификация и релокация зондов (в коде не найдено).

## История изменений

- Шейдеры переехали: `ddgiTrace.glsl` - `assets_packs/raytracing/shaders/raytracing/`, `ddgiUpdate.glsl` - `assets_packs/raytracing/shaders/render/portable/`, `ddgiSample.glsl` - `assets_packs/shading_shared/shaders/raytracing/`; прежние `production_assets/...` не существуют.
- Запуск 64 x 75 находится в `hybrid-ddgi.json` и `hybrid-ddgi-all.json` (ссылки на `hybrid-sp-rt.json` устарели). Пайплайн `hybrid-sp-rt` больше не поставляется; DDGI представлен `hybrid-ddgi.json` и `hybrid-ddgi-all.json`.
- Ни один пайплайн в `assets/` и `assets_packs/` не задаёт `DdgiProbeBudget` (значение по умолчанию 0, `src/engine/renderModule/renderGraph/screenProbeSettings.h:L72`), то есть прокручиваемый DDGI в поставке не активен.

## Открытые вопросы

- Снято: подозрение «нет проверки `count <= 256`» - проверка есть (см. Факты).
- Подозрение: параметры сетки дублируются в трёх местах (push-константы `DDGIProbeTrace`, `ddgiUpdate.mat`, `ddgiSample.mat`) без общей точки правды.
- Связанные страницы: [[screen-probe-gi]], [[sdf-surface-cache]], [[environment-runtime]].
