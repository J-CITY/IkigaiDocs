---
type: entity
title: Рантайм виртуальной геометрии (отбор, иерархия, visibility, software raster, тени)
tags: [rendering, experimental, open-question]
created: 2026-11-08
updated: 2026-11-23
sources: [raw/research/06-virtual-geometry.md]
verified_at: c5ac025c
lines_synced_from: c5ac025c
---

# Рантайм виртуальной геометрии

Страницы: `handbook/engine/rendering/virtual-geometry.md` (обзор, матрица совместимости), `handbook/engine/rendering/virtual-geometry-runtime.md`. Связано: [[virtual-geometry-streaming]], [[vmesh-format]], [[screen-space-error-lod-cut]]. Все шейдеры VG закоммичены в пак `assets_packs/virtual_geometry/` (платформы windows/linux/macos, `requires: gpu_cull`): `assets_packs/virtual_geometry/pack.json:L1-L10`.

## Факты

- Размещение кода: платформенно-независимое ядро - `src/engine/virtualGeometryModule/` (формат, CPU-выбор, BVH, residency, источник страниц); GPU-часть - `src/engine/renderModule/virtualGeometry/`; загрузчик - `src/engine/resourceModule/virtualMeshLoader.cpp`.
- Значения по умолчанию: `HierarchyTraversal=false`, `BatchedFlatSelection=false`, `SoftwareRaster=false`, `SelectionPath=AUTO`, `OcclusionCulling=true`: `src/engine/renderModule/virtualGeometry/virtualGeometryRenderer.h:L51-L74`; `GpuFeedback=false`: `src/engine/renderModule/virtualGeometry/virtualGeometryStreaming.h:L35`; VG-тени `Enabled=false`: `src/engine/renderModule/virtualGeometry/virtualGeometryShadows.h:L31`; у компонента `StreamPages=false`, `VisibilityBuffers=false`: `src/engine/coreModule/ecs/components/virtualMeshRenderer.h:L33-L34`.
- Выбор пути: `IKIGAI_VG_SELECTION` > `Execution.DrivenMode` конвейера > `SelectionPath`; `AUTO` равносильно `GPU`, если `unavailableReason` пуст; тип пути - псевдоним `RENDER::SubmissionMode`: `src/engine/renderModule/virtualGeometry/virtualGeometryRenderer.cpp:L390-L420`, `src/engine/renderModule/virtualGeometry/virtualGeometrySelectionPath.h:L1-L6`.
- `unavailableReason`: `backend`, `compute`, `draw-indirect-count`, `dispatch-indirect`, `buffer-transfer`, `shaders`: `src/engine/renderModule/virtualGeometry/virtualGeometryGpuSelection.cpp:L253-L274`.
- Только Vulkan и DX12: `src/engine/renderModule/virtualGeometry/virtualMeshAsset.cpp:L47-L58`; DX12 `BufferInt64Atomics=false`: `src/engine/renderModule/backends/dx12/gpuDrivenDx12.cpp:L91`.
- Один стриминговый экземпляр переводит кадр на CPU-выбор: `src/engine/renderModule/virtualGeometry/virtualGeometryRenderer.cpp:L628-L629`; активная visibility также: `src/engine/renderModule/virtualGeometry/virtualGeometryRenderer.cpp:L634-L639`.
- Visibility-конвейер не должен содержать стадии `VIRTUAL_GEOMETRY_POST`; при отсутствии поддержки бэкенда пара стадий удаляется автоматически: `src/engine/renderModule/gameRenderer.cpp:L2383-L2392`, `src/engine/renderModule/gameRenderer.cpp:L2442-L2452`.
- `vgInstanceCull`: сфера ассета в пирамиду, история против HZB прошлого кадра, счётчик видимых = Y-размер индиректного диспатча: `assets_packs/virtual_geometry/shaders/virtualGeometry/vgInstanceCull.comp.glsl:L37-L68`.
- `vgClusterCullPass`: LOD-разрез, пирамида, конус, окклюзия; пакетирование по слотам в shared memory (32 слота), один глобальный атомик на слот на группу: `assets_packs/virtual_geometry/shaders/virtualGeometry/vgClusterCullPass.glsl:L73-L236`.
- Команда на каждый кластер (`DrawIndexedIndirectCommand`), индекс записи идёт как instance-rate поток (особенность `SV_InstanceID` на DX12): `assets_packs/virtual_geometry/shaders/virtualGeometry/vgClusterCullPass.glsl:L203-L215`, `assets_packs/virtual_geometry/shaders/virtualGeometry/vgGBuffer.vert.glsl:L2-L5`.
- Пакетный плоский отбор (новое): при `BatchedFlatSelection`, >= 3 ассетов без иерархии и стриминга один `vgFlatSchedule` строит префиксы групп, затем один индиректный диспатч `vgClusterCullBatched` (и `...PostBatched` в фазе 2) обслуживает все ассеты; общий буфер кластеров до 64 МиБ: `src/engine/renderModule/virtualGeometry/virtualGeometryGpuSelection.cpp:L175-L251`, `src/engine/renderModule/virtualGeometry/virtualGeometryGpuSelection.cpp:L408-L445`, `assets_packs/virtual_geometry/shaders/virtualGeometry/vgFlatSchedule.comp.glsl:L22-L37`, `assets_packs/virtual_geometry/shaders/virtualGeometry/vgFlatSelection.glsl:L19-L40`.
- Двухфазная HZB: `vgInstanceCullPost`, `vgClusterCull` (post), `vgClusterCullPost`; список окклюдированных ограничен, при переполнении кластер рисуется в фазе 1: `src/engine/renderModule/virtualGeometry/virtualGeometryGpuSelection.cpp:L631-L689`, `assets_packs/virtual_geometry/shaders/virtualGeometry/vgClusterCullPass.glsl:L159-L177`.
- Окклюзия липко отключается, если фаза 2 не отработала (`VG_OCCLUSION_POST_MISSED`): `src/engine/renderModule/virtualGeometry/virtualGeometryRenderer.cpp:L375-L379`.
- BVH по всем кластерам всех уровней, лист до 8, сортировка сначала по `LodLevel`: `src/engine/virtualGeometryModule/runtime/virtualGeometryHierarchy.cpp:L62-L124`; узел 64 байта: `src/engine/virtualGeometryModule/runtime/virtualGeometryHierarchy.h:L13-L26`.
- Обход иерархии: до 64 групп на пару, маршрутизация по двоичному пути, обход через `Escape`, бюджет посещений через CAS, переполнение даёт плоский откат ассета и фазы: `assets_packs/virtual_geometry/shaders/virtualGeometry/vgHierarchyTraverse.comp.glsl:L121-L271`, `assets_packs/virtual_geometry/shaders/virtualGeometry/vgHierarchyFinalize.comp.glsl:L21-L38`.
- `HierarchyTraversal` влияет и на CPU-путь (`SelectHierarchyLodCut`): `src/engine/renderModule/virtualGeometry/virtualGeometryRenderer.cpp:L740-L750`.
- Visibility: `RG32_INT` + глубина; resolve - полноэкранный проход на батч, аналитические барицентрики и UV-градиенты: `assets_packs/virtual_geometry/shaders/virtualGeometry/vgResolve.frag.glsl:L100-L126`; нет bindless-таблицы материалов: `src/engine/renderModule/virtualGeometry/virtualGeometryRenderer.cpp:L1137-L1160`.
- Software raster: Vulkan, `BufferInt64Atomics`, цель до 1920x1080, хвост 64 draw, ключ `atomicMin` 64 бит: `src/engine/renderModule/virtualGeometry/virtualGeometrySoftwareRaster.cpp:L15-L21`, `src/engine/renderModule/virtualGeometry/virtualGeometrySoftwareRaster.cpp:L77-L81`, `assets_packs/virtual_geometry/shaders/virtualGeometry/vgSoftwareRaster.comp.glsl:L23-L31`.
- Классификатор software raster требует И `clip.w == 1.0`, И одинаковые биты глубины у трёх вершин (проходят только треугольники постоянной глубины): `assets_packs/virtual_geometry/shaders/virtualGeometry/vgSoftwareClassify.comp.glsl:L58`, `assets_packs/virtual_geometry/shaders/virtualGeometry/vgSoftwareClassify.comp.glsl:L77-L79`. Каждый активный кадр платит за fill и merge буфера ключей (`w*h*8` байт, до 16.6 МБ): `src/engine/renderModule/virtualGeometry/virtualGeometrySoftwareRaster.cpp:L93-L94`.
- Visibility-путь отвергает материал с непустой текстурой albedo (`src/engine/renderModule/virtualGeometry/virtualGeometryRenderer.cpp:L46-L52`), поэтому albedo-`textureGrad` в `vgResolve` выполняется только с пустой текстурой. Очистка цели visibility - `src/engine/renderModule/gameRenderer.cpp:L1065`.
- VG-тени: плоский CPU-`SelectLodCut` на каскад, бюджеты 65536 тестов и 4096 draw; спотовые и точечные тени, RT, GI используют fallback: `src/engine/renderModule/virtualGeometry/virtualGeometryShadows.cpp:L101-L161`, `src/engine/renderModule/virtualGeometry/virtualGeometryRenderer.cpp:L558-L559`.
- Нет mesh/task shaders, нет персистентных потоков, нет bindless-материалов.

## История изменений

- Шейдеры, которые в черновике были untracked (иерархия, visibility, resolve, software raster, VG-тени, `vgClusterCullPass.glsl`, `vgPageFeedback`, `vg-visibility-resident.json`), теперь закоммичены в `assets_packs/virtual_geometry/`; ссылки на `production_assets/engine/shaders/...` в черновике больше не существуют.
- GPU-код переехал из `virtualGeometryModule/runtime/` в `renderModule/virtualGeometry/`; ядро (selection, hierarchy, residency, page source) осталось в `virtualGeometryModule/runtime/`.
- Добавлен пакетный плоский отбор (`BatchedFlatSelection`, шейдеры `vgFlatSchedule`, `vgClusterCullBatched`, `vgClusterCullPostBatched`), `ValidateVirtualGeometrySettings`, `ViewId` в входе кадра, автоудаление visibility-стадий на неподдерживаемых бэкендах.
- `visibilityEligible` теперь требует `!OcclusionPostStageActive`: `src/engine/renderModule/virtualGeometry/virtualGeometryRenderer.cpp:L542-L543`.
- Поправка черновика сохраняется: `FreezeLod` работает и на GPU-пути (`LodRows`/`LodCamera`): `src/engine/renderModule/virtualGeometry/virtualGeometryRenderer.cpp:L842-L870`; `HierarchyTraversal` имеет CPU-ветку (`:L740-L750`).
- Поправка черновика сохраняется: HZB-тест - расширение прямоугольника на пиксель, до 16 повышений mip, условие `farthest < 1.0`: `assets_packs/gpu_cull/shaders/gpuDriven/hzb/hzbOcclusion.glsl:L18-L69`.
- Подозрение (остаётся): комментарий `assets_packs/virtual_geometry/shaders/virtualGeometry/vgCullCommon.glsl:L6` (176 байт) устарел: C++ проверяет 240 (`src/engine/renderModule/virtualGeometry/virtualGeometryGpuSelection.h:L53`).

## Открытые вопросы

- Работоспособность иерархического обхода и пакетного плоского отбора end-to-end и выигрыш по кадру не проверялись; тестов VG в `testModule/` в дереве нет.
- Загрузка `VirtualGeometrySettings` из JSON в продакшен-коде не найдена (`setSettings` вне рендерера не вызывается): `src/engine/renderModule/virtualGeometry/virtualGeometryRenderer.cpp:L228-L250`.
