---
type: entity
title: Система материалов и layered PBR
tags: [rendering, open-question]
created: 2026-11-08
updated: 2026-11-22
sources: [raw/research/04-render-frontend-graph.md, raw/research/07-shading-lighting-gi.md]
verified_at: c5ac025c
---

# Система материалов и layered PBR

Подробная страница: `handbook/engine/rendering/materials.md`. Пути от корня репозитория.

## Факты

- `.mat` десериализуется в `MaterialResource` (поля состояния, `Uniforms`, `PbrLayers`, `Emissive`, `Deformation`, `##parent`): `src/engine/renderModule/backends/interface/resourceStruct.h:L420-L482`.
- `.shader` - `ShaderResource` (`Paths`, `SupportsPbrLayers`, `PbrLayerVariant`, `BindingMode`, `UseBinary`): `src/engine/renderModule/backends/interface/resourceStruct.h:L146-L154`, `src/engine/renderModule/backends/interface/resourceStruct.h:L246-L258`.
- Имя uniform-а члена блока = `uniform.mName + member.mName`, т. е. `data_UBO` + `u_Albedo`: `src/engine/renderModule/materials/pbrMaterial.cpp:L20-L25`.
- `isEngineUniform`: имя начинается с `engine_` или `Engine`: `src/engine/renderModule/backends/interface/materialInterface.h:L174-L176`.
- `drawDrawable` привязывает `engine_UBO/Frame/Bones/PreviousBones/MorphWeights/MorphDeltas/Lights/ShadowData/ShadowPass/PointShadowPass/Surface/InstanceTransforms/InstanceMeta` только если имя есть в рефлексии шейдера: `src/engine/renderModule/gameRenderer.cpp:L514-L596`.
- `engine_Frame` обновляется на каждый draw (меняется `PreviousModel`), буфер `mDrawFrameUbo` переиспользуется: `src/engine/renderModule/gameRenderer.cpp:L575-L587`.
- Матрица модели - push constant в `VERTEX`, транспонирована кроме OpenGL: `src/engine/renderModule/gameRenderer.cpp:L503-L506`.
- `ResolveStageBindings` один раз превращает имена стадии в `mBind` и указатели на слоты `mTextures`: `src/engine/renderModule/gameRenderer.cpp:L2244-L2336`; `bindStage` пересчитывает при смене `generation`: `src/engine/renderModule/gameRenderer.cpp:L3272-L3281`.
- `OverrideMaterial`: копирование совпадающих uniform-ов объекта в pass-материал, `u_AlbedoMap` из `u_DiffuseMap`, `u_EmissiveColor` обнуляется; в GPU-material draw копирование пропускается: `src/engine/renderModule/gameRenderer.cpp:L403-L438`.
- Layered PBR: не более 3 дополнительных слоёв (`src/engine/renderModule/materials/pbrMaterialDescriptor.cpp:L66-L68`), число слоёв подставляется в шейдер как `IKIGAI_PBR_LAYER_COUNT`, ключ кеша `path@pbr-layers-N`: `src/engine/resourceModule/shaderManager.cpp:L115-L120`, `src/engine/resourceModule/shaderManager.cpp:L135`.
- Pass-материал для layered объекта - вариант из `PbrLayerVariant` с тем же числом слоёв, кеш по `(материал, generation, N)`: `src/engine/renderModule/gameRenderer.cpp:L387-L402`.
- Бюджет сэмплеров: сумма `mDescriptorCount` фрагментных сэмплеров <= `maxFragmentSampledTextures()`: `src/engine/renderModule/materials/pbrMaterial.cpp:L159-L170`.
- ORM слоя: R=AO, G=roughness, B=metallic; height-blend `w + 4w(1-w)·k·(hL-hB)` + smoothstep; RNM для флага 64: `assets/engine/shaders/render/lib/pbrLayers.glsl:L20-L25`, `assets/engine/shaders/render/lib/pbrLayers.glsl:L70-L81`.
- Новые поля слоя: `Enabled`, `MaskTiling/MaskOffset`, `HeightInfluence in [0,16]`; `requiresLayeredShader()` требует layered-шейдер и при пустых слоях, но нестандартных `AlphaMode/AlphaCutoff/BaseHeight*`: `src/engine/renderModule/materials/pbrMaterialDescriptor.h:L27-L81`, `src/engine/renderModule/materials/pbrMaterialDescriptor.cpp:L110-L112`.
- Погода поверхности: wet `color*0.65`, `roughness -> max(.06, .3r)`; snow `(0.82,0.88,0.95)`, roughness `0.85`; сетка 16x16: `assets/engine/shaders/render/lib/surfaceWeather.glsl:L55-L67`, `src/engine/environmentModule/surfaceWeather.h:L5-L12`.
- Layered материалы не идут в GpuScene: `IsOrdinaryGpuMesh` теперь в `src/engine/renderModule/sceneRenderData.cpp:L420-L425`.
- G-buffer и шейдеры инстансинга - «общий исходник + варианты»: `assets/engine/shaders/render/portable/gbufferShared.frag.glsl:L12-L24` (ветка `IKIGAI_GPU_MATERIALS`), `assets/engine/shaders/render/lib/instances.glsl:L12-L18` (`IKIGAI_GPU_GEOMETRY` -> `InstancePoolIndex`).
- GPU material table (`GpuSceneMaterials`): строка 64 байта (albedo, UV-трансформ, metallic/roughness, индексы текстур), bindless-таблица до 128 текстур, только DX12 и при `Execution.GpuMaterialTable`: `src/engine/renderModule/gpuSceneMaterials.h:L21-L27`, `src/engine/renderModule/gpuSceneMaterials.cpp:L85-L127`, `src/engine/renderModule/gameRenderer.cpp:L1808-L1827`.

## История изменений

- Черновик ссылался на `production_assets/...`; теперь ресурсы в `assets/engine/...` и `assets_packs/<pack>/...`.
- Строки `drawDrawable` сдвинулись (`:L363-L597` -> `:L375-L621`) из-за indirect/GPU-material пути.
- `IsOrdinaryGpuMesh` переехал из `sceneModule/scene.cpp` в `renderModule/sceneRenderData.cpp`.
- Пример layered `.mat` теперь `assets_packs/surface/materials/surface/garden/leaves.mat`; `layeredPBRPaint.mat` удалён вместе с пакетом `legacy`.
- ORM базы в шейдере имеет упакованную ветку (`Base.y > 0.5`), но C++ всегда пишет `Base.y = 0` (`src/engine/renderModule/materials/pbrMaterial.cpp:L219`) - без изменений.

## Открытые вопросы

- Как бэкенды упаковывают `Uniforms` в std140-буфер для нелейерных шейдеров (код `MaterialGl/Vk::bind` не читался).
- Подозрение (сохраняется): pass-материал общий для всех draw-ов; `set()` без источника сохраняет значение предыдущего объекта (кроме `u_EmissiveColor`): `src/engine/renderModule/gameRenderer.cpp:L403-L438`.

Связано: [[gpu-scene]], [[deferred-lighting]], [[shader-pipeline]].
