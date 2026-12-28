---
type: entity
title: GpuScene (GPU-культинг обычных мешей)
tags: [rendering, experimental]
created: 2026-11-08
updated: 2026-11-22
sources: [raw/research/04-render-frontend-graph.md]
verified_at: c5ac025c
---

# GpuScene

Подробная страница: `handbook/engine/rendering/culling.md`. Пути от корня репозитория.

## Факты

- Сборка: `IKIGAI_USE_GPU_DRIVEN` только при `USE_GPU_DRIVEN AND (USE_VULKAN OR USE_DX12)`; опция по умолчанию `ON`: `cmake/windows/CMakeLists.txt:L16`, `cmake/windows/CMakeLists.txt:L223-L224`; иначе `gpuScene.cpp` исключён (`cmake/PlatformSources.cmake:L40`).
- Включение: `Execution.DrivenMode` (`AUTO|CPU|GPU`, `src/engine/renderModule/renderGraph/submissionMode.h:L4`) не `CPU`; отсутствие поля = `CPU`: `src/engine/renderModule/gameRenderer.cpp:L1796`. Среди пайплайнов `DrivenMode` задаёт только `assets_packs/virtual_geometry/renderPipeline/rendering/vg-occlusion.json:L4`.
- Нужна стадия `Geometry` (`DEFERRED`, `OverrideMaterial`) с шейдером `gbuffer.shader`/`gbufferEmissive.shader`, `GpuInstances == 1`, не blendable, в рефлексии `engine_InstanceTransforms` и `engine_InstanceMeta`: `src/engine/renderModule/gameRenderer.cpp:L81-L92`, `src/engine/renderModule/gameRenderer.cpp:L1796-L1807`.
- Допуск объекта: нет скелета/камеры-чанка/facial, `DeformationPadding == 0`, `IsOrdinaryGpuMesh` (без morph, без `vertexLayout`, без PBR-слоёв, без деформации): `src/engine/renderModule/sceneRenderData.cpp:L420-L425`, `src/engine/renderModule/sceneRenderData.cpp:L924`, `src/engine/renderModule/sceneRenderData.cpp:L943-L944`. Логика отбора переехала из `Scene` в `SceneRenderData`.
- Корзины по `(MeshInterface*, MaterialInterface*)`, слоты `(Owner, Lod, Material, Mesh)`, постоянные строки `InstanceGpu` (208 байт), `memcmp`-dirty, загрузка непрерывными диапазонами: `src/engine/renderModule/gpuScene.cpp:L31-L77`, `src/engine/renderModule/gpuScene.cpp:L105-L127`, `src/engine/renderModule/gpuScene.cpp:L441-L471`.
- Объединённые корзины `MergedBins` (меш|пул, raster key) при таблице материалов, `ShadowBins` для кастеров теней: `src/engine/renderModule/gpuScene.cpp:L49-L56`, `src/engine/renderModule/gpuScene.cpp:L472-L498`.
- Лимиты: `MaxInstancesPerBin = 65536`, `WorkGroupSize = 64` (`src/engine/renderModule/gpuScene.cpp:L24-L25`), `GpuSceneLod::MaxLevels = 4` (`src/engine/renderModule/gpuScene.h:L30`). Переполнение молча отбрасывает инстанс (`src/engine/renderModule/gpuScene.cpp:L447-L449`).
- Фазы `Frustum, PreviousHzb, CurrentHzb, Shadow, Recover`: `src/engine/renderModule/gpuScene.cpp:L40`; логика компьюта - в общем `assets_packs/gpu_cull/shaders/render/ordinary/cullShared.glsl:L102-L146`, варианты `cull.comp.glsl`/`cullGpuMaterials.comp.glsl`/`cullGpuGeometry.comp.glsl` задают `IKIGAI_GPU_MATERIALS`/`IKIGAI_GPU_GEOMETRY`.
- Двухфазный HZB: фаза 1 против HZB прошлого кадра и предыдущей VP, отвергнутые -> `Rejected`; стадия `GPU_SCENE_OCCLUSION_POST` повторяет тест по текущему HZB (`recordOcclusionPost`): `src/engine/renderModule/gpuScene.cpp:L605-L623`, `src/engine/renderModule/gameRenderer.cpp:L1077-L1096`.
- `TestHistory = HistoryValid && ExpectedHzb == PreviousHzb`: `src/engine/renderModule/gpuScene.cpp:L534`.
- LOD: `selectLod.comp.glsl`, дистанционный выбор с гистерезисом `min(0.05·d, 0.25·gap)`: `assets_packs/gpu_cull/shaders/render/ordinary/selectLod.comp.glsl:L24-L57`.
- Тени: `recordShadow(frustum)` при `Execution.GpuShadowViews`; LOD-инстансы в фазе Shadow пропускаются: `src/engine/renderModule/gameRenderer.cpp:L1643-L1650`, `src/engine/renderModule/gameRenderer.cpp:L1697-L1700`; `src/engine/renderModule/gpuScene.cpp:L625-L643`.
- `hzbSphereOccluded`: 8 углов AABB сферы, выбор mip, `farthest < 1 && nearest > farthest + 1e-6`, любые сомнения = «виден»; добавлен параметр `unsafe`: `assets_packs/gpu_cull/shaders/gpuDriven/hzb/hzbOcclusion.glsl:L5-L70`.
- HZB в `vg-occlusion.json` строится дважды за кадр в одну текстуру: `HZBInit`/`HZBBuild` (`assets_packs/virtual_geometry/renderPipeline/rendering/vg-occlusion.json:L18766-L18783`) и `HZBFinalInit`/`HZBFinalBuild` (`assets_packs/virtual_geometry/renderPipeline/rendering/vg-occlusion.json:L18832`); историей следующего кадра становится результат финальной сборки. Запас окклюжна - 1 пиксель и `1e-6` по глубине (`assets_packs/gpu_cull/shaders/gpuDriven/hzb/hzbOcclusion.glsl:L32-L33`, `assets_packs/gpu_cull/shaders/gpuDriven/hzb/hzbOcclusion.glsl:L69`).
- Один `ViewBuffer` переиспользуется всеми dispatch-ами `record()`: `src/engine/renderModule/gpuScene.cpp:L384-L388`; безопасно, потому что Vulkan снимает копию по `use_count()`, а DX12 копирует `mData` в upload ring при привязке (`src/engine/renderModule/backends/dx12/driverDx12.cpp:L2401-L2403`, `src/engine/renderModule/backends/dx12/uniformBufferDx12.cpp:L36-L46`).
- Объекты в GpuScene не рисуются CPU-путём: `src/engine/renderModule/gameRenderer.cpp:L1415-L1421`.
- Общий пул геометрии (DX12, `GpuGeometryPool`): индекс команды в `instance.Lod.w`, непересекающиеся диапазоны `FirstInstance`: `src/engine/renderModule/gpuScene.cpp:L336-L363`, `assets_packs/gpu_cull/shaders/render/ordinary/cullShared.glsl:L136-L142`.

## История изменений

- Шейдеры теперь в `assets_packs/gpu_cull/shaders/...`, прежние `production_assets/...` и `windows/CMakeLists.txt` не существуют.
- Появились `GpuSceneMaterials`/`MergedBins`/пул геометрии (DX12) и флаги `GpuMaterialTable`, `GpuGeometryPool` в `PipelineExecution` (`src/engine/renderModule/renderGraph/pipelineExecution.h:L18-L19`).
- Тестов `hzbSphereOccluded` по-прежнему нет; прежние `validate_hzb.py` и `testModule/rc9/smoke.cpp` из дерева удалены.

## Открытые вопросы

- Подозрение: фазы Frustum/PreviousHzb тестируют `ModelBounds`/`MeshBounds`, посчитанные на CPU `getGlobalBoundingSphere` (`src/engine/renderModule/sceneRenderData.cpp:L44-L56`, `src/engine/renderModule/sceneRenderData.cpp:L945-L953`), который при неравномерном масштабе смещает центр (умножает повёрнутый сдвиг на `maxScale`, а не `R*(S*o)`); фазы Shadow/окклюжна используют корректный `worldBounds` по матрице Грама (`assets_packs/gpu_cull/shaders/render/ordinary/cullShared.glsl:L83-L96`). Не воспроизводилось; подробности и пример - в `handbook/engine/rendering/culling.md`.
- Тестов для HZB, frustum и BVH в `testModule/` и `utils/tests/` нет.

- Порядок записи `Arguments` между indirect draw фазы 1 и пост-фазы зависит от бэкенда; не проверялось.
- Работа без post-стадии (нет `GPU_SCENE_OCCLUSION_POST` или `AsyncCompute = true`) - только фаза `Frustum`.

Связано: [[material-system]], [[screen-space-error-lod-cut]], [[cascaded-shadow-atlas]].
