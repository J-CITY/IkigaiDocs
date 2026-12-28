---
type: entity
title: Deferred-освещение, G-buffer и постобработка
tags: [rendering]
created: 2026-11-08
updated: 2026-12-26
sources: [raw/research/04-render-frontend-graph.md, raw/research/07-shading-lighting-gi.md]
verified_at: ebeca4c9
---

# Deferred-освещение

Подробные страницы: `handbook/engine/rendering/lighting-shadows-post.md`, `handbook/engine/rendering/post-processing.md`.

## Факты

- В базовом пресете используются `/materials/render/portable/*.mat`. Шейдеры лежат в `assets/engine/shaders/render/portable/` (ядро), `assets_packs/environment/shaders/render/portable/` (IBL-освещение и compose) и `assets_packs/post/shaders/render/portable/` (god rays, fog, DoF, FXAA, vignette). Прежний «старый набор» (standardPBR, ssaoBlur, PCSS) в активных корнях отсутствует.
- В `migrated.json` 36 стадий. После теней и `Geometry` идут `GtaoDepth`, `GtaoRaw`, `GtaoFilter`, `ScreenSpaceShadows`, `Lighting`, `SSR`, `SSGI`, `Compose` и `Transparent`. Дальше идут постобработка, `Present` и `GUI`. `assets/engine/renderPipeline/migrated.json:L910-L1460`
- G-buffer хранит `Velocity`, `Normals`, `Albedo` и `Roughness`. В `Normals.w` кодируются каналы декалей. Цвет текстуры переводится в линейное пространство до умножения на коэффициент материала. В `Albedo.a` записан metallic. В `Roughness` лежат шероховатость, AO, линейная глубина и `1 - transmission`. У базового варианта `g=a=1`. `assets/engine/shaders/render/portable/gbufferShared.frag.glsl:L32-L42` `assets/engine/shaders/render/lib/pbrAlbedo.glsl:L4-L11` `assets/engine/shaders/render/portable/gbufferShared.frag.glsl:L59-L68` `assets/engine/shaders/render/portable/gbufferLayeredBody.glsl:L53-L61`
- Память G-buffer: `RGBA_FLOAT` = RGBA32F на Vulkan/DX12/Metal (`src/engine/renderModule/backends/vk/driverVk.cpp:L139`, `src/engine/renderModule/backends/dx12/textureDx12.cpp:L66`, `src/engine/renderModule/backends/metal/textureMetal.mm:L22`); 4 цели по 16 Б + D32 = 68 Б/пиксель, около 141 МБ при 1080p (расчёт).
- Velocity = `uv - prevUV - jitterDelta`: `assets/engine/shaders/render/portable/gbufferShared.frag.glsl:L64-L65`.
- `CameraParams`/`FrameState` заполняются в `src/engine/renderModule/gameRenderer.cpp:L1082-L1088`; каждая стадия обёрнута `mGpuProfiler.measure(stage->mName)`: `src/engine/renderModule/gameRenderer.cpp:L1444`.
- У направленного света работают стабилизация, смешивание каскадов и PCSS. В атласе spot и point используется 3×3 PCF. В cube-пути точечный свет использует выборки по спирали Фогеля и смещение по нормали. `assets/engine/shaders/render/lib/cascadedShadow.glsl:L12-L103` `assets/engine/shaders/render/portable/lightingBody.glsl:L41-L67` `assets/engine/shaders/render/portable/lightingCube.frag.glsl:L50-L65` `assets/engine/shaders/render/portable/lightingCube.frag.glsl:L94-L96`
- Типы света в шейдере — 0 point, 1 directional, 2 spot, 3 ambient box, 4 ambient sphere, 6 rectangle. Для прямоугольного излучателя применяется LTC. `src/engine/renderModule/light.h:L47-L48` `src/engine/renderModule/light.cpp:L45-L69` `assets/engine/shaders/render/lib/rectLight.glsl:L59-L77`
- BRDF: GGX (alpha=r²), Smith-Schlick-GGX `k=(r+1)²/8`, Fresnel-Schlick `F0=mix(0.04, albedo, metal)`, Lambert `(1-F)·albedo·(1-metal)/π`: `assets/engine/shaders/render/portable/lightingBody.glsl:L124-L131`, `assets/engine/shaders/render/portable/lightingBody.glsl:L140`.
- `AO.r * Roughness.g` влияет на ambient. В варианте с окружением этот множитель применяется и к IBL. `assets/engine/shaders/render/portable/lightingBody.glsl:L79` `assets/engine/shaders/render/portable/lightingBody.glsl:L98-L106` `assets_packs/environment/shaders/render/portable/environmentLighting.frag.glsl:L85-L101`
- Базовый цикл перебирает `engine_Lights`. Пресет `clustered.json` включает битовые маски для штатных `Lighting` и `Transparent`. При профиле GL без SSBO массив дополняется до 64 записей или обрезается. Metal исключён из этого ограничения. `assets/engine/shaders/render/portable/lightingBody.glsl:L91-L97` `assets_packs/clustered_lighting/renderPipeline/clustered.json:L1-L15` `src/engine/renderModule/renderGraph/clusteredLighting.cpp:L65-L81` `src/engine/renderModule/gameRenderer.cpp:L2335-L2348`
- Тень направленного света умножается на `ScreenShadow` (контактные тени, 24 шага); солнечный свет - ещё на тень облаков: `assets/engine/shaders/render/portable/lightingBody.glsl:L132-L134`, `assets/engine/shaders/render/portable/sss.frag.glsl:L44-L50`.
- GTAO использует полурезолюционные глубину и оценку окклюзии, затем полноразмерный фильтр 3×3. У SSR 64 шага, у SSGI 16 выборок. `assets/engine/renderPipeline/migrated.json:L187-L236` `assets/engine/shaders/render/portable/gtao.frag.glsl:L52-L74` `assets/engine/shaders/render/portable/gtaoFilter.frag.glsl:L10-L24` `assets/engine/shaders/render/portable/ssr.frag.glsl:L31-L47` `assets/engine/shaders/render/portable/ssgi.frag.glsl:L30-L45`
- `Compose` в `migrated.json` = `Scene + Reflection + Indirect`: `assets/engine/shaders/render/portable/compose.frag.glsl:L15`; версия с IBL - `assets_packs/environment/shaders/render/portable/environmentCompose.frag.glsl:L21-L29`.
- Volumetric light: до 64 шагов, HG-фаза, только направленный свет `LightIndices.x`: `assets/engine/shaders/render/lib/volumetricLight.glsl:L72-L121`. God rays (mask/integrate/compose, `assets_packs/post/shaders/render/portable/godRayMask.frag.glsl:L31-L38`) - в hybrid/lighting-demo, не в `migrated.json`.
- TAA выбирает вектор движения ближайшего пикселя в окрестности 3×3. Глубина сравнивается с перепроецированной глубиной прошлого кадра. История ограничивается в YCoCg по диапазону и дисперсии. Вес до 0.95 меняется с движением и контрастом. При активном апскейлере `TAA` и `fxaa` пропускаются. `assets/engine/shaders/render/lib/taa.glsl:L53-L97` `assets/engine/shaders/render/lib/taa.glsl:L115-L142` `assets/engine/shaders/render/lib/taa.glsl:L185-L199` `src/engine/renderModule/gameRenderer.cpp:L1397`
- Bloom: порог по max-каналу, 5-тап гаусс на 2 смещениях, половинное разрешение; Tonemap `(S+0.08·B)·Exposure`, ACES Нарковича, gamma 2.2: `assets/engine/shaders/render/portable/bright.frag.glsl:L14`, `assets/engine/shaders/render/portable/blur.frag.glsl:L15-L17`, `assets/engine/shaders/render/portable/tonemap.frag.glsl:L16-L17`.
- Мульти-свет: стадия `LIGHT_ACCUMULATION` (индекс света через `mCaptureLightIndex`, `src/engine/renderModule/gameRenderer.cpp:L1518-L1620`) использует тот же `captureShadows`: `src/engine/renderModule/gameRenderer.cpp:L2145-L2152`.

## История изменений

- Все `production_assets/...` заменены на `assets/engine/...` и `assets_packs/<pack>/...`; shader-ссылки `post`/`environment` ушли в пакеты.
- G-buffer: добавлен GPU-вариант (`gbufferGpuMaterials`, `gbufferGpuGeometry`); базовая логика не изменилась.
- В `migrated.json` вместо одиночной стадии SSAO используются три стадии GTAO. Добавлены кластерное освещение, прямоугольные излучатели и новые параметры каскадов. `assets/engine/renderPipeline/migrated.json:L981-L1022` `assets_packs/clustered_lighting/renderPipeline/clustered.json:L1-L15` `src/engine/renderModule/gameRenderer.h:L103-L112`
- Отчёт (07 §1.1): «A=1-transmission» верно только для layered-варианта; базовый `gbuffer` пишет A=1 и AO=1. `Compose` из `migrated.json` - простое сложение, версия с IBL - `environmentCompose`.

## Открытые вопросы

- Подозрения (код, не замер): GGX-защита `max(pi*denom^2, 1e-5)` (`assets/engine/shaders/render/portable/lightingBody.glsl:L126-L127`) срезает пик D при roughness меньше около 0.2; `*ShadowColor` RGBA32F (около 104 МиБ в `migrated.json`) только цветовые вложения и нигде не читаются; MSAA в Vulkan-пайплайне зашит в 1 (`src/engine/renderModule/backends/vk/driverVk.cpp:L1412`, `mMSAA` только пишется); SSGI без теста видимости, радиус 48 px; god rays пропадают, когда солнце вне кадра (`assets_packs/post/shaders/render/portable/godRayMask.frag.glsl:L15-L24`); порог bloom до экспозиции; отбраковка глубины в TAA по нелинейной глубине.

- Сняты два подозрения. `applyVignette` вызывается из `main`, а линейная глубина `Roughness.b` используется в диффузии и контактных тенях. `assets_packs/post/shaders/render/portable/vignette.frag.glsl:L16-L20` `assets_packs/material_optics/shaders/render/optics/diffusion.glsl:L23-L45` `assets/engine/shaders/render/lib/contactVisibility.glsl:L27-L32`
- `pixelize`/`posterize` читают `positionTexture`, источник текстуры не найден.
- При движении камеры стоит проверить стабильность каскадов и TAA в HDR. Замеров нет.

Связано с [[cascaded-shadow-atlas]], [[clustered-lighting]], [[material-system]] и [[gpu-scene]].
