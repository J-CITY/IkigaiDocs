---
type: entity
title: GameRenderer и RenderGraphPipeline (интерпретатор pipeline)
tags: [rendering]
created: 2026-11-08
updated: 2026-11-24
sources: [raw/research/04-render-frontend-graph.md, raw/research/05-render-backends.md]
verified_at: c5ac025c
---

# GameRenderer и RenderGraphPipeline

Подробно: `handbook/engine/rendering/architecture.md`, `handbook/engine/rendering/pipeline-json.md`. Связано: [[render-command-buffer]], [[render-graph-compilation]], [[app-lifecycle]].

## Факты

- Три слоя: списки отрисовки (`SceneRenderData::findDrawables`, `RenderChunk`), интерпретатор pipeline (`GameRenderer`), запись команд (`Renderer`): `src/engine/renderModule/drawable.h:L58-L68`, `src/engine/renderModule/sceneRenderData.cpp:L986-L1003`, `src/engine/renderModule/gameRenderer.cpp:L624-L1561`, `src/engine/renderModule/render.h:L210-L541`.
- `RenderChunk` держит четыре `multimap<float, Drawable>`: opaque/transparent x forward/deferred; opaque - `less`, transparent - `greater`: `src/engine/renderModule/drawable.h:L48-L50`, `:L58-L68`.
- Сцена приходит в рендер через `mContext.sceneInput()` (после выноса извлечения drawable из `Scene` в `renderModule`): `src/engine/renderModule/gameRenderer.cpp:L204-L216`.
- `GameRenderer : GameRendererInterface`: `src/engine/renderModule/gameRenderer.h:L494`, `src/engine/renderModule/gameRendererInterface.h:L34`.
- Pipeline - JSON `RenderGraphPipeline::Descriptor` (serdepp): `src/engine/renderModule/gameRenderer.h:L361-L399`. Стадия - `PipelineStage::Descriptor`, обязательны `Name` и `Draw`: `src/engine/renderModule/gameRenderer.h:L103-L195`. Поле `SurfaceCache` в дескрипторе есть, но не объявлено в `serde` (из JSON не читается).
- `DrawContent` имеет 20 значений (FORWARD ... VIRTUAL_GEOMETRY_RESOLVE): `src/engine/renderModule/gameRenderer.h:L75-L97`.
- Старт: без `--pipeline`/`render.json` pipeline - одна стадия `Forward`: `src/engine/renderModule/gameRenderer.cpp:L185-L201`.
- Выбор по сцене: ключ JSON сцены `RenderPipeline` -> `Scene::renderPipelineAsset` (`src/engine/sceneModule/sceneLoading.cpp:L124`, `:L222`); смена pipeline в `renderScene`: `src/engine/renderModule/gameRenderer.cpp:L226-L247`.
- `Execution.FramesInFlight` нового pipeline обязан совпадать со стартовым: `src/engine/renderModule/gameRenderer.cpp:L2479-L2481`.
- `runStage` - лямбда внутри `renderScene`: ранние выходы (Enabled/Bypass, Once, UpdateInterval), затем ветки по `Draw`: `src/engine/renderModule/gameRenderer.cpp:L1007-L1472`.
- `Bypass` - перепривязка имени текстуры к другой (`mTextures.at(out) = mTextures.at(in)`) только у выключенной стадии: `src/engine/renderModule/gameRenderer.cpp:L1009-L1018`.
- Жёстко заданные имена стадий: `TAA`, `fxaa`, `Geometry`, `CloudShadowMap`, `PrepareFrameGenMotion`, `PrepareUpscaleVelocity`, `Atmosphere*`: `src/engine/renderModule/gameRenderer.cpp:L696-L699`, `:L1009`, `:L1033-L1035`, `:L1049`, `:L1363`, `:L1840-L1847`.
- `StartStages` выполняются при `!mIsInitialized`; затем цикл по `mGraphPlan.Schedule`, в котором для каждого прохода записываются барьеры графа (`ResolvedGraphBarriers`), активации aliased-целей и join async compute: `src/engine/renderModule/gameRenderer.cpp:L1474-L1527`.
- `advanceHistory` меняет местами `X` и `XPrevious` для `History`-текстур и переключает набор framebuffer-ов: `src/engine/renderModule/gameRenderer.cpp:L3092-L3109`.
- Hot reload: `pollSettings` каждые 60 кадров; допускает изменение только `Settings`/`SettingsAsset`: `src/engine/renderModule/gameRenderer.cpp:L665-L667`, `:L2560-L2597`.
- GPU-driven: при `Execution.DrivenMode != CPU` стадия `Geometry` (`DEFERRED`, `OverrideMaterial`) становится `mGpuSceneStage`; её drawable-ы рисуются через `drawGpuScene`: `src/engine/renderModule/gameRenderer.cpp:L1790-L1811`, `:L1443-L1446`.
- Рендер добавляет в кадр `RenderViewSnapshot` (`addView`) и в pipelined-режиме записывает `setTemporalCamera` в поток команд: `src/engine/renderModule/gameRenderer.cpp:L951-L968`.
- Production-пресеты: 25 JSON в `assets/engine/renderPipeline/` и `assets_packs/*/renderPipeline/`; ни в одном нет `Graph` (explicit render graph не включён), блок `Execution` только в `assets_packs/virtual_geometry/renderPipeline/rendering/vg-occlusion.json`.
- Выбор executor-а и режима исполнения: `src/engine/coreModule/core/core.cpp:L325-L333`.

## История изменений

- Все номера строк `gameRenderer.cpp` до `renderGui` сдвинуты на +1 (новый `#include` на `:L47`, коммит `8759b97a`).
- Ни один поставляемый pipeline не задаёт `Execution.FramesInFlight`: один кадр в полёте, пока не указан `--render-executor pipelined` (`src/engine/renderModule/backends/driverFactory.cpp:L277`). `resolveGraphBarriers` печатает `GRAPH_IMAGE_BARRIERS` в `std::cout` при каждом разрешении барьеров (`src/engine/renderModule/renderGraph/pipelineGraphAdapter.cpp:L508-L511`).
- Jitter при upscaler: SDK даёт его только FSR; для DLSS движок считает Хэлтон сам (`src/engine/renderModule/backends/dlssUpscalerCommon.h:L111-L114`).

- Черновик (10bd289): 34 pipeline-файла в `production_assets/`; теперь ресурсы лежат в `assets/engine/` и `assets_packs/<pack>/`, всего 25 pipeline.
- `Scene::findDrawables` перенесён в `SceneRenderData` (renderModule); `GameRenderer` получает сцену через `sceneInput()`.
- Расписание теперь несёт точные барьеры по ресурсам; барьер больше не «булев».
- `RenderThread` не является executor-ом (executor-ов два: Immediate и Buffered); `DriverInterface::renderGraphBarrier` по умолчанию бросает `logic_error`: `src/engine/renderModule/backends/interface/driverInterface.cpp:L215-L217`.

## Открытые вопросы

- Полный разбор веток `LIGHT_ACCUMULATION`, `RAY_TRACE`, VG-стадий в `runStage` не сделан.
- Подозрение (сохранено): у выключенной `LIGHT_ACCUMULATION` стадии `Bypass` не применяется (`src/engine/renderModule/gameRenderer.cpp:L1010-L1015`); на реальных пресетах не проверено.
