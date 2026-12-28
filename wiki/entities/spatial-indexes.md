---
type: entity
title: Пространственные индексы (grid, BVH, FrustumBvh)
tags: [foundation, suspected-defect, experimental]
created: 2026-11-08
updated: 2026-11-23
sources: [raw/research/02-utils-math-reflection-profiler.md, raw/research/08-physics-destruction-animation-particles.md]
verified_at: c5ac025c
---

# Пространственные индексы

Проверено по коду на коммите c5ac025c (файлы `utilsModule/spatial/*` не менялись с черновика; изменилась только сцена и frustum). Подробная страница: `handbook/engine/foundation/spatial.md`.

## Факты

- `ISpatialIndex<N,Id>`: `reset(cellSize)`, `upsert`, `remove`, `query`, `pairs`; три реализации - `GridIndex`, `BvhIndex`, `BruteForceIndex`: `src/engine/utilsModule/spatial/spatialIndex.h:L7-L102`.
- `SpatialGrid`: `std::map<Cell,vector>` + список `mLarge` для объектов с > 4096 ячеек: `src/engine/utilsModule/spatial/spatialGrid.h:L14-L37`.
- Сетка: `upsert` существующего id и `remove` вызывают полный `rebuild()`: `src/engine/utilsModule/spatial/spatialGrid.h:L54-L59`, `:L83-L99`. Запрос, покрывающий > 4096 ячеек, возвращает все id: `:L100-L116`. `query` сортирует весь выходной вектор: `:L114-L115`.
- Сетка возвращает кандидатов по ячейкам, BVH и brute force - точное пересечение AABB (вывод из `src/engine/utilsModule/spatial/spatialGrid.h:L117-L139` против `src/engine/utilsModule/spatial/spatialIndex.h:L61-L62`, `:L97-L100`).
- `Bvh<Volume,Payload,Traits>`: сверху вниз, `nth_element` по центру на оси `depth % dimensions`, равные центры - по индексу; один элемент в листе: `src/engine/utilsModule/spatial/bvh.h:L23-L39`. Это не SAH.
- Ленивая перестройка: любая запись ставит `mDirty`, `prepare()` вызывается в первом `query`: `src/engine/utilsModule/spatial/bvh.h:L40-L50`, `:L61-L79`; `mNodes` и `mDirty` - `mutable`: `:L21-L22`.
- `upsert`/`remove` - линейный поиск O(n): `src/engine/utilsModule/spatial/bvh.h:L61-L79`; набор n элементов - O(n^2).
- Inside-распространение: потомки узла, помеченного `Inside`, посещаются без вызова предиката: `src/engine/utilsModule/spatial/bvh.h:L88-L102`. `BvhIndex` возвращает из предиката только `Intersect/Outside`: `src/engine/utilsModule/spatial/spatialIndex.h:L61-L62`.
- `SpatialQuery<N,Vec,Id>`: канонизация результата, запрос "точка+радиус" строит куб: `src/engine/utilsModule/spatial/spatialIndex.h:L159-L171`.
- Физика: `broadPhase = GridIndex<N>` по умолчанию: `src/engine/physicsCommon/collisionPipeline.h:L8`; 2D-мир на каждом шаге делает `reset`, `upsert` всех тел, `pairs`: `src/engine/physics2dModule/world2d.cpp:L205-L214`.
- `FrustumBvh<Payload>` = `Bvh<BoundingSphere,...>` с `SphereBvhTraits` (merge = `createFromTwo`): `src/engine/renderModule/spatial/frustumBvh.h:L6-L24`; `frustumPredicate` переводит `COLLISION::TYPE` в `Intersection`: `:L25-L37`.
- Сцена: BVH теперь принадлежит рендереру - `SceneRenderData::SpatialIndex::meshesTree` (`src/engine/renderModule/sceneRenderData.cpp:L70-L152`); `refresh` вставляет отдельный элемент на каждый меш (`:L92-L123`), `remove` (`:L83-L90`), `onChange` принимает `ModelRenderer` и `TransformComponent` и копит изменения в `pendingUpdates` (`:L125-L141`), `refreshPending()` применяет их перед запросом (`:L143-L151`, `:L588`); запрос: `:L587-L590`. Включается флагом камеры `GeometryBVHCulling` (по умолчанию `false`): `src/engine/coreModule/ecs/components/cameraComponent.h:L38-L39`.
- `FrustumPlanes` и `SphereIntersectsFrustum` вынесены в `mathModule`: `src/engine/mathModule/geometry/frustumPlanes.h:L7-L9`, `src/engine/mathModule/geometry/frustumPlanes.cpp:L4-L11`; `Frustum::sphereInFrustum` делегирует им (`src/engine/renderModule/frustum.cpp:L77-L79`).

## История изменений

- Подозрение «BVH сцены не обновляется при перемещении объекта» снято: `TransformComponent` через `ComponentChange::Updated` попадает в `SpatialIndex::onChange` (`src/engine/renderModule/sceneRenderData.cpp:L132`), объект пересоздаётся в `refreshPending` (`src/engine/coreModule/ecs/components/transform.cpp:L66-L103`, `src/engine/sceneModule/scene.cpp:L309-L318`). Цена - `remove` + `upsert` на каждый меш при линейном `Bvh::upsert`.
- `FRUSTUM_PER_MESH`: TODO снят вместе со старым кодом `Scene`; опция реализована на линейном пути (`src/engine/renderModule/sceneRenderData.cpp:L316-L332`).

## Подозрения

- Остаются свойства структур: O(n) `upsert`/`remove` в `Bvh`, полная перестройка сетки при смене существующего id; `Bvh::query` объявлен `const`, но перестраивает `mutable`-дерево лениво - не потокобезопасно (`src/engine/utilsModule/spatial/bvh.h:L21-L22`, `src/engine/utilsModule/spatial/bvh.h:L80-L83`).
- Новое по сцене: `getGlobalBoundingSphere` (`src/engine/renderModule/sceneRenderData.cpp:L44-L56`; тот же шаблон в `src/engine/renderModule/frustum.cpp:L112-L121`) умножает повёрнутый сдвиг центра на `maxScale` целиком. Пример: масштаб (1,1,5), локальный сдвиг (10,0,0) дают центр (50,0,0) вместо (10,0,0), и объект возможно ошибочно отсекается. Не воспроизводилось.
- `boundingSphereInFrustumCollide` возвращает `INTERSECTION` на первой же плоскости с `|d| < r` (`src/engine/renderModule/frustum.cpp:L162-L165`), а `findAndSortFrustumCulledBVHDrawables` не делает второй проверки листа (`src/engine/renderModule/sceneRenderData.cpp:L581-L660`) - листья BVH дают ложные срабатывания.

## Поправки к отчёту

- Отчёт 08 ссылался на строки 164-180 и 204 файла bvh.h; в файле 109 строк. Реальные места: `nth_element` - `src/engine/utilsModule/spatial/bvh.h:L30-L38`, линейный поиск в `upsert` - `:L61-L71`.
- `BvhIndex::pairs` делает запрос на каждую запись (`src/engine/utilsModule/spatial/spatialIndex.h:L64-L73`): O(n log n + k) после перестройки (подтверждено).
- Адаптер `FrustumBvh` находится в `renderModule/spatial/`, а не в `utilsModule/spatial/`.
- Размер ячейки по умолчанию 2 задан в конструкторе `GridIndex` (`src/engine/utilsModule/spatial/spatialIndex.h:L23`); фактическое значение мира берётся из `settings.cellSize` (`src/engine/physics2dModule/world2d.cpp:L207`).

## Открытые вопросы

- Даёт ли BVH-отсечение выигрыш против линейного обхода (не измерялось).
- Стоимость пакетного `refreshPending` на сценах с тысячами движущихся мешей (не измерялась).
- Связанные страницы: [[math-library]], [[allocators]], [[profiler]].
