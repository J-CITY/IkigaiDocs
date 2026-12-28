---
type: concept
title: "Экранная ошибка и монотонный разрез cluster LOD DAG"
tags: [rendering]
created: 2026-11-08
updated: 2026-11-23
sources: [raw/research/06-virtual-geometry.md]
verified_at: 3d53a5a6
lines_synced_from: 3d53a5a6
---

# Экранная ошибка и монотонный разрез cluster LOD DAG

Как runtime virtual geometry выбирает LOD для каждого кластера независимо и при этом без трещин. Урок курса: `handbook/course/c5-virtual-geometry/screen-space-error.md`.

## Факт (код)

Проверено по дереву на коммите 3d53a5a6. Шейдеры `vgCullCommon.glsl` и `vgClusterCullPass.glsl` теперь закоммичены в `assets_packs/virtual_geometry/`.

**Формат (контракт).**

- Инварианты `ParentError >= Error`, `ParentLodBounds ⊇ LodBounds` и предикат разреза записаны в комментарии `src/engine/virtualGeometryModule/vmeshFormat.h:L19-L28`.
- `VMeshRootError = FLT_MAX` (`:L35`).
- `VMeshCluster` занимает 96 байт (`:L67-L82`). `Error` равен 0 у уровня 0 (`:L74`).

**Cooker** (`src/tools/vmeshCooker/vmeshCooker.cpp`, раньше `virtualGeometryModule/cook/`).

- `groupError = max(childError, simplifyError)` (`:L760`). `childError` — максимум по членам группы (`:L728`).
- Одна и та же пара `groupError/bounds` уходит в `ParentError/ParentLodBounds` детей через `emitGroup` (`:L766`) и в `Error/LodBounds` выходов (`:L769-L773`).
- `MergeSpheres` (`:L509-L522`) начинает с `meshopt_computeSphereBounds`, расширяет радиус в `double` до \(\max(\lVert c_i - c\rVert + r_i)\) и делает `nextafter(float(radius), FLT_MAX)`.
- `lockGroupBorders` (`:L560-L582`) блокирует вершины, чья позиция (через remap) встречается в двух и более группах, а также frozen-вершины и base locks материала.
- Застрявшая группа после `MaxStuckDeferrals` становится корнями, а её вершины замораживаются (`:L750-L756`). Последний кластер становится корнем (`:L778-L780`).
- Fallback-разрез использует `Error <= t < ParentError` в объектном пространстве (`:L798-L799`).
- Атрибуты упрощения заранее умножаются на `NormalWeight` 0.5 и `UvWeight` 0.25 (`:L241-L245`, `src/tools/vmeshCooker/vmeshCookSettings.h:L29-L30`), а в `meshopt_simplifyWithAttributes` передаются веса 1.0 (`:L588`).

**CPU-эталон** (`src/engine/virtualGeometryModule/runtime/virtualGeometrySelection.cpp`).

- `ProjectedErrorPixels` (`:L73-L85`) вычисляет `e*MaxScale*ProjectionScale / max(|M·c − cam| − r*MaxScale, ZNear)`. В ортографии — `e*MaxScale*ProjectionScale`. Для root-ошибки возвращает `+inf`.
- `IsClusterInLodCut` (`:L87-L94`) сначала проверяет родителя в форме `!(proj > τ)`, поэтому NaN даёт отказ.
- `MaxScale` — максимальная длина столбца матрицы (`:L56-L62`).
- `ComputeSlotCutBounds` проверяет монотонность и вложенность сфер с допуском 1e-5 (`:L43-L50`, `:L177-L180`).

**ProjectionScale.**

- `src/engine/renderModule/gameRenderer.cpp:L822`: `renderSize.y * P[1][1] * 0.5`.
- \(P_{11} = 2n/(t-b) = \cot(\text{fovY}/2)\) (`src/engine/mathModule/math.h:L2329`, `:L2216-L2222`).
- Clip-коррекция затрагивает только z (`src/engine/renderModule/gameRenderer.cpp:L638-L647`).
- `renderSize` — внутреннее разрешение рендера (`src/engine/renderModule/gameRenderer.cpp:L678`).
- Объяснение формулы — комментарий в `src/engine/virtualGeometryModule/runtime/virtualGeometrySelection.h:L17-L19`.

**GPU-зеркало** (`assets_packs/virtual_geometry/shaders/virtualGeometry/vgCullCommon.glsl`).

- `vgProjectedError` (`:L127-L141`) и `vgInLodCut` (`:L144-L150`) написаны с `precise` и тем же порядком операций, что на CPU (`:L1-L4`). Эти номера строк теперь верны и для закоммиченного состояния (раньше были +5 относительно HEAD).

**Порог.**

- Порог равен `ErrorThreshold × ThresholdScale` (`src/engine/renderModule/virtualGeometry/virtualGeometryRenderer.cpp:L589`).
- По умолчанию `ErrorThreshold = 1.0` (`src/engine/coreModule/ecs/components/virtualMeshRenderer.h:L38`) и `ThresholdScale = 1.0` (`src/engine/renderModule/virtualGeometry/virtualGeometryRenderer.h:L62`).

**FreezeLod.**

- Замораживает LOD-трансформ, вид и порог экземпляра (`src/engine/renderModule/virtualGeometry/virtualGeometryRenderer.cpp:L842-L853`, `src/engine/renderModule/virtualGeometry/virtualGeometryRenderer.h:L55-L56`).
- Culling продолжает использовать текущий `World`.

**Валидация paged-формата.** Требует побитового равенства: `fine.ParentError == coarse.Error`, `SameSphere`, а также `ContainsSphere` (`src/engine/virtualGeometryModule/format/vmeshIO.cpp:L384-L389`, `:L424-L426`).

**Стоимость.**

- Плоский путь запускает один поток на (видимый экземпляр, кластер) (`assets_packs/virtual_geometry/shaders/virtualGeometry/vgClusterCull.comp.glsl:L2-L5`) и загружает весь 96-байтный кластер (`assets_packs/virtual_geometry/shaders/virtualGeometry/vgClusterCullPass.glsl:L131`).
- `HierarchyTraversal = false` по умолчанию (`src/engine/renderModule/virtualGeometry/virtualGeometryRenderer.h:L64-L65`).
- Опциональный пакетный плоский отбор (`BatchedFlatSelection`, `:L66`) уменьшает число диспатчей, но не число тестов.

## Вывод

- **Лемма.** Из (I1) \(e_B \ge e_A\), (I2) \(S_B \supseteq S_A\) и \(\lVert M v\rVert \le s\lVert v\rVert\) следует \(p_A \le p_B\). Доказательство — неравенство треугольника для расстояния до ближайшей точки. Отсюда на каждом пути лист→корень выбирается ровно один кластер, а все выходы и все дети группы решают согласованно.
- **Трещины.** Соседство «выход группы B — более тонкий кластер» проходит только по заблокированной границе B. Обратный случай противоречит монотонности.
- **`precise`.** Нужен не только для сверки CPU/GPU. `vgProjectedError` встраивается в `vgInLodCut` дважды. Если FMA-contraction в двух местах встраивания окажется разной, тесты «\(p_G > \tau\)» у детей и «\(p_G \le \tau\)» у выходов перестанут быть дополнениями.
- **Метрика.** Евклидово расстояние вместо глубины делает метрику инвариантной к повороту камеры. Ценой этого ошибка у края экрана недооценивается в \(1/\cos\theta\) раз.

## Теория

- B. Karis et al., «A Deep Dive into Nanite Virtualized Geometry», SIGGRAPH 2021 Advances.
- P. Cignoni et al., «Batched Multi Triangulation», IEEE Vis 2005.
- H. Hoppe, «Progressive Meshes», SIGGRAPH 1996, и «View-Dependent Refinement of Progressive Meshes», SIGGRAPH 1997.
- T. Ulrich, «Chunked LOD», SIGGRAPH 2002 course.
- meshoptimizer `clusterlod.h` (A. Kapoulkine); на него ссылается `src/tools/vmeshCooker/vmeshCooker.cpp:L700-L702`.

## История изменений

- Куккер переехал в `src/tools/vmeshCooker/` (строки +5), runtime-выбор остался в `virtualGeometryModule/runtime/` (строки -2), рендерер - в `renderModule/virtualGeometry/`; все номера обновлены.
- Прежняя оговорка про незакоммиченный `vgCullCommon.glsl` снята: файл закоммичен, номера строк `:L127-L150` совпадают с HEAD.
- Локальный тест `testModule/renderModule/virtualGeometry/gpuSelectionTests.cpp`, на который опирался черновик («0 disagreements», допуск 1e-4), в текущем дереве не найден: утверждение о побитовом совпадении CPU/GPU остаётся целью дизайна, но без теста в дереве не подтверждено. Возможность снять GPU-разрез для сверки сохранилась (`captureGpuSelection`/`collectGpuSelection`: `src/engine/renderModule/virtualGeometry/virtualGeometryRenderer.h:L263-L270`).
- Отчёт ссылался на `docs/rendering/status-nanite-lumen.md`; файла нет, утверждение не подтверждено.
- Валидация v1-кластеров (`src/engine/virtualGeometryModule/format/vmeshIO.cpp:L155-L172`) проверяет `ParentError >= Error` и флаги; вложенность сфер проверяется в `ValidateTransitions` (`:L426`) и в `ComputeSlotCutBounds`.
- Веса 0.5/0.25 применяются к атрибутам заранее (`:L241-L245` куккера), в meshopt уходят единицы (`:L588`).

## Открытые вопросы

- **Подозрение (остаётся).** `MaxScale` — это максимальная длина столбца, а не спектральная норма. При сдвиге (дочерний объект повёрнут внутри неравномерно масштабированного родителя) лемма формально не выполняется, и радиус для frustum culling может быть занижен. BVH-путь сознательно использует норму Фробениуса «including for sheared transforms» (`src/engine/virtualGeometryModule/runtime/virtualGeometryHierarchy.cpp:L126-L128`). Нужен тест.
- Насколько часто на реальных ассетах float-округление нарушает монотонность \(p_A \le p_B\) в окне нескольких ulp.
- Даёт ли иерархический обход выигрыш по времени кадра. Авторы говорят, что не даёт («Opt-in until… benefit»: `src/engine/renderModule/virtualGeometry/virtualGeometryRenderer.h:L64`).
