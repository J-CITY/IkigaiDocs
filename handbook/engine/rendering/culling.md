---
title: Культинг и GpuScene (frustum, BVH, HZB)
description: CPU-культинг (Frustum, BVH, свет), теневые кастеры, GPU-driven GpuScene с двухфазным HZB-окклюжном и LOD-селектом
verified_at: c5ac025c
---

# Культинг и GpuScene (frustum, BVH, HZB)

## 1. Назначение и границы

Страница объясняет, **какие объекты попадают в draw-списки кадра** и как это решается на CPU и на GPU: пирамида видимости (`Frustum`), режимы отсечения камеры (в т.ч. параллельный линейный культинг `evaluateFrustumVisibility`), BVH сцены, отсечение источников света, и отдельный путь `GpuScene` - компьют-культинг «обычных» мешей в indirect draw. Виртуальная геометрия (кластеры, Nanite-подобный путь) разбирается в E5.11 ([virtual-geometry](virtual-geometry.md)); граф кадра - в E5.5 ([render-graph](render-graph.md)); сами материалы - в [materials](materials.md).

!!! info "Вывод"
    В движке два независимых культинга: **CPU** (теперь класс `SceneRenderData` в `renderModule`, а не `Scene`), который строит списки `RenderChunk` для классического пути, и **GPU** (`GpuScene`), которому CPU отдаёт *весь* набор подходящих объектов без отсечения, а решение о видимости принимает компьют-шейдер. По умолчанию (в `migrated.json` и без `DrivenMode`) работает только CPU-путь, а режимы CPU-отсечения камеры выключены - то есть без явной настройки отсекается **ничего**.

!!! info "Вывод"
    Compute-культинг устроен как «общий исходник + варианты»: `cullShared.glsl` содержит весь код, а `cull.comp.glsl`, `cullGpuMaterials.comp.glsl` и `cullGpuGeometry.comp.glsl` определяют `IKIGAI_GPU_MATERIALS` / `IKIGAI_GPU_GEOMETRY` перед `#include`. Вариант с материалами дополнительно пишет индекс строки материала в `VisibleMaterials`, вариант с геометрией - ещё и индекс команды indirect-буфера (`instance.Lod.w`) для общего пула геометрии (DX12).

## 2. Место в архитектуре

```mermaid
flowchart TD
    cam["Camera::cacheFrustum<br/>Frustum::make"] --> scene["SceneRenderData::findDrawables"]
    scene -->|BVH флаг| bvh["findAndSortFrustumCulledBVHDrawables<br/>(FrustumBvh.query)"]
    scene -->|линейный флаг| lin["findAndSortFrustumCulledDrawables<br/>(evaluateFrustumVisibility, TaskSystem)"]
    scene -->|иначе| all["findAndSortDrawables"]
    all --> snap["GpuSceneSnapshot (если GPU-путь включён)"]
    snap --> gs["GpuScene::prepare<br/>(+GpuSceneMaterials, DX12)"]
    gs --> cs["cullShared.glsl<br/>фазы Frustum/PreviousHzb/CurrentHzb/Shadow/Recover"]
    cs --> ind["drawIndexedIndirect"]
    lights["updateLightsInFrustum"] --> ssbo["engine_Lights"]
```

## 3. Основные типы

| Тип | Файл:строки | Роль |
|---|---|---|
| `Frustum` | `src/engine/renderModule/frustum.h:L23-L42` | 6 плоскостей `A x + B y + C z + D >= 0` (`getPlanes()` отдаёт их виртуальной геометрии) |
| `Frustum::make` | `src/engine/renderModule/frustum.cpp:L21-L66` | Извлечение и нормализация плоскостей |
| `Frustum::boundingSphereInFrustumCollide` | `src/engine/renderModule/frustum.cpp:L142-L170` | `OUTSIDE / INTERSECTION / INSIDE` для сферы (перегрузка с `Transform` - `src/engine/renderModule/frustumTransform.cpp:L12-L20`) |
| `SphereIntersectsFrustum` | `src/engine/mathModule/geometry/frustumPlanes.cpp:L4-L11` | Булев тест сферы, общий с `virtualGeometrySelection.cpp` |
| `evaluateFrustumVisibility` | `src/engine/renderModule/spatial/frustumVisibility.cpp:L37-L81` | Параллельный (TaskSystem) тест моделей и мешей на булевых масках |
| `Camera` (флаги) | `src/engine/renderModule/camera.h:L58-L60` | `frustumGeometryCulling`, `frustumGeometryBVHCulling`, `frustumLightCulling` |
| `SceneRenderData::findDrawables` | `src/engine/renderModule/sceneRenderData.cpp:L986-L1003` | Выбор режима отсечения |
| `SceneRenderData::SpatialIndex` | `src/engine/renderModule/sceneRenderData.cpp:L70-L151` | BVH мешей + очередь обновлений по событиям компонентов |
| `Bvh` | `src/engine/utilsModule/spatial/bvh.h:L10-L104` | Value-owned BVH с ленивой пересборкой |
| `FrustumBvh`, `frustumPredicate` | `src/engine/renderModule/spatial/frustumBvh.h:L6-L37` | Адаптер BVH <-> `Frustum` |
| `GpuScene` | `src/engine/renderModule/gpuScene.h:L62-L87` | API: `available`, `prepare`, `recordOcclusionPost`, `recordShadow`, `contains/containsShadow` |
| `GpuSceneSnapshot` | `src/engine/renderModule/gpuScene.h:L38-L42` | Вход: инстансы + LOD-объекты за кадр + `UseBvhBounds` |
| `Bin`, `CullPhase`, `InstanceGpu` | `src/engine/renderModule/gpuScene.cpp:L31-L77` | Корзина (меш, материал), фазы, GPU-строка (208 байт) |
| `LodTable` | `src/engine/renderModule/gpuScene.cpp:L183-L265` | Таблица LOD-объектов и dispatch `selectLod` |
| `cull.comp.glsl` (общий код) | `assets_packs/gpu_cull/shaders/render/ordinary/cullShared.glsl:L102-L146` | Компьют-культинг |
| `hzbSphereOccluded` | `assets_packs/gpu_cull/shaders/gpuDriven/hzb/hzbOcclusion.glsl:L5-L70` | Консервативный HZB-тест сферы |

## 4. Потоки данных и последовательности вызовов

### 4.1 Кадр с включённым GpuScene

```mermaid
sequenceDiagram
    participant R as renderScene
    participant S as Scene
    participant G as GpuScene
    participant C as cull.comp
    R->>S: SceneRenderData::findDrawables(camera)  (CPU-списки)
    R->>S: findAndSortDrawables(..., gpuSnapshot)  (заполняет снимок и shadowChunks)
    R->>G: prepare(snapshot, frustum?, HZB, VP, prevVP)
    G->>C: dispatch (Frustum | PreviousHzb) на корзину
    Note over R: стадия Geometry: drawGpuScene() рисует indirect
    R->>G: recordOcclusionPost(HZB текущего кадра)
    G->>C: dispatch (CurrentHzb | Recover)
    Note over R: GPU_SCENE_OCCLUSION_POST дорисовывает спасённые инстансы
    R->>G: recordShadow(light frustum) для каждой грани тени
    G->>C: dispatch (Shadow)
```

Источники: `src/engine/renderModule/gameRenderer.cpp:L757-L807` (снимок и `prepare`), `src/engine/renderModule/gameRenderer.cpp:L1442-L1446` (рисование в Geometry), `src/engine/renderModule/gameRenderer.cpp:L1077-L1096` (post-стадия), `src/engine/renderModule/gameRenderer.cpp:L1643-L1650` (тени).

### 4.2 Стадия `GPU_SCENE_OCCLUSION_POST`

Это отдельная стадия JSON-пайплайна (`assets_packs/virtual_geometry/renderPipeline/rendering/vg-occlusion.json:L18818-L18830`): `"Draw": "GPU_SCENE_OCCLUSION_POST"`, `FrameBuffer` = `Geometry`, `Bindings.Hzb = "HZB"`, `ClearColor/ClearDepth = false`. Она находится *после* построения HZB текущего кадра, который строится из G-buffer-глубины компьют-стадиями `hzbInit` + `hzbReduce` (`assets_packs/gpu_cull/shaders/gpuDriven/hzb`). Без неё (если стадии нет или она выключена) второй фазы нет вообще.

HZB в этом пайплайне строится **дважды за кадр в одну и ту же текстуру**: сначала `HZBInit` + `HZBBuild` (`assets_packs/virtual_geometry/renderPipeline/rendering/vg-occlusion.json:L18766-L18783`) - из глубины после первого прохода, затем после пост-стадий `HZBFinalInit` + `HZBFinalBuild` (`assets_packs/virtual_geometry/renderPipeline/rendering/vg-occlusion.json:L18832`) - из итоговой глубины кадра. Историю следующего кадра (`PreviousHzb`) поэтому составляет результат именно финальной сборки; промежуточная нужна только для `CurrentHzb`/`Recover` текущего кадра.

## 5. Жизненный цикл ключевых объектов

### 5.1 Frustum и его построение (Gribb-Hartmann)

`Frustum::make` берёт матрицу `viewProjection`, транспонирует её и строит плоскости как суммы/разности четвёртой строки с остальными:

```cpp
data[RIGHT][A] = clip[3] - clip[0];
data[RIGHT][B] = clip[7] - clip[4];
data[RIGHT][C] = clip[11] - clip[8];
data[RIGHT][D] = clip[15] - clip[12];

normalizePlane(data, RIGHT);
```

(`src/engine/renderModule/frustum.cpp:L25-L30`). Для остальных плоскостей `LEFT/BOTTOM/TOP` - то же с `+`/`-` по строкам 0 и 1, `BACK = row3 - row2`, `FRONT = row3 + row2` (`src/engine/renderModule/frustum.cpp:L32-L65`).

!!! abstract "Теория"
    Для clip-координат \( \mathbf{c} = M\,\mathbf{x} \) точка внутри пирамиды при \( -c_w \le c_x \le c_w \), \( -c_w \le c_y \le c_w \), \( -c_w \le c_z \le c_w \) (OpenGL-диапазон). Каждое неравенство линейно по \( \mathbf{x} \), поэтому плоскости - это строки \( \mathbf{m}_3 \pm \mathbf{m}_k \) матрицы \( M \) (\( \mathbf{m}_i \) - i-я строка). Метод: G. Gribb, K. Hartmann, «Fast Extraction of Viewing Frustum Planes from the World-View-Projection Matrix», 2001. Подробный разбор - в [c5-virtual-geometry/frustum-bvh](../../course/c5-virtual-geometry/frustum-bvh.md).

В коде `FRONT = row3 + row2` соответствует near-плоскости OpenGL-диапазона `z in [-w, w]`. Рендерер для Vulkan/DX12/Metal домножает проекцию на коррекцию глубины в `[0,1]` **после** `Camera::cacheFrustum` (`src/engine/renderModule/gameRenderer.cpp:L639-L649` против `src/engine/renderModule/camera.cpp:L37-L39`), поэтому frustum камеры строится по OpenGL-проекции.

!!! info "Вывод"
    Культинг и projection-коррекция разнесены: `Camera::cacheFrustum` вызывается из `Camera` с исходной (GL) проекцией, а `viewProjection` с `clipCorrection(2,2)=0.5, (2,3)=0.5` существует только в рендерере. Для GPU-культинга используются плоскости из `Camera::getFrustum()` (`src/engine/renderModule/gameRenderer.cpp:L802-L803`), то есть GL-конвенции; пересчёта под reversed-Z нет.

Тесты: `pointInFrustum`, `sphereInFrustum` (делегирует `SphereIntersectsFrustum`, `src/engine/renderModule/frustum.cpp:L77-L79`), `cubeInFrustum`, `boundingSphereInFrustum(sphere, position, rotation, scale)` (учитывает позицию, поворот и максимум масштаба: `src/engine/renderModule/frustum.cpp:L112-L121`; версия с `Transform` живёт в `src/engine/renderModule/frustumTransform.cpp:L8-L10`). Сфера отбрасывается, если расстояние до плоскости \( d \le -r \) (`src/engine/mathModule/geometry/frustumPlanes.cpp:L6`).

!!! bug "Подозрение"
    В `boundingSphereInFrustumCollide` цикл по плоскостям возвращает `INTERSECTION` сразу, как только `|d| < r` для **любой** плоскости (`src/engine/renderModule/frustum.cpp:L162-L165`), не дойдя до проверки оставшихся плоскостей на `OUTSIDE`. Сфера, пересекающая раннюю плоскость, но целиком вне поздней (по порядку `RIGHT, LEFT, BOTTOM, TOP, BACK, FRONT`), получит `INTERSECTION`, а не `OUTSIDE`. Результат консервативен (лишние кандидаты), но влияет на эффективность BVH. В BVH-пути это важнее, чем кажется: `Bvh::query` вызывает посетителя для любого листа, не получившего `Outside` (`src/engine/utilsModule/spatial/bvh.h:L93-L97`), а `findAndSortFrustumCulledBVHDrawables` не делает второй проверки листа (`src/engine/renderModule/sceneRenderData.cpp:L581-L660`), поэтому ложные срабатывания «ранней» `INTERSECTION` попадают прямо в draw-список. Это наблюдение по коду, не измерение.

!!! bug "Подозрение"
    **`getGlobalBoundingSphere` неверно строит мировую сферу при неравномерном масштабе.** Функция умножает повёрнутый локальный сдвиг центра сферы на `maxScale` **целиком** (`MATH::QuaternionF::RotatePoint(boundingSphere.position, rotation) * maxScale`, `src/engine/renderModule/sceneRenderData.cpp:L44-L56`); тот же шаблон повторяют `Frustum::boundingSphereInFrustum` (`src/engine/renderModule/frustum.cpp:L112-L121`) и `Frustum::boundingSphereInFrustumCollide(sphere, transform)` (`src/engine/renderModule/frustumTransform.cpp:L12-L20`). Правильный сдвиг - \( R\,(S\,\mathbf{o}) \), то есть покомпонентное масштабирование **до** поворота. При равномерном масштабе оба варианта совпадают; при неравномерном - нет.

    Пример. Локальная сфера \( \mathbf{o}=(10,0,0) \), \( r=1 \); масштаб \( S=(1,1,5) \), поворот единичный, позиция в нуле. Реальный центр объекта - \( S\mathbf{o}=(10,0,0) \), а из-за ширины по z сфера радиуса `r * maxScale = 5` вокруг него - корректная оболочка. Код же даёт центр \( \mathbf{o}\cdot 5=(50,0,0) \) с тем же радиусом 5: сфера смещена на 40 единиц от объекта. Если камера видит область около \( x\in[-20,20] \), сфера в \( x=50 \) целиком вне пирамиды, и объект, стоящий в \( xpprox10 \) на экране, будет **отсечён**. GPU-фазы теней и окклюжна (3, 2, 4, 1) берут `worldBounds` по матрице экземпляра через матрицу Грама и этой проблемы не имеют (`assets_packs/gpu_cull/shaders/render/ordinary/cullShared.glsl:L83-L96`). Но **фазы Frustum и PreviousHzb** (0 и 1) тестируют `ModelBounds` и `MeshBounds`, которые CPU упаковывает в снимок тем же `getGlobalBoundingSphere` (`src/engine/renderModule/sceneRenderData.cpp:L945-L953`, `assets_packs/gpu_cull/shaders/render/ordinary/cullShared.glsl:L119-L121`), так что расхождение затрагивает и основной вид GpuScene, а не только CPU-режимы `GeometryCulling`/`GeometryBVHCulling`. Не воспроизводилось: нужна сцена с мешем, чей центр bounding sphere сдвинут от начала координат, и неравномерным `Scale`.

### 5.2 Режимы отсечения камеры

`SceneRenderData::findDrawables` выбирает **ровно один** из трёх путей (`src/engine/renderModule/sceneRenderData.cpp:L986-L1003`):

1. `isFrustumGeometryBVHCulling()` - `findAndSortFrustumCulledBVHDrawables` (запрос в BVH, `src/engine/renderModule/sceneRenderData.cpp:L581-L660`);
2. иначе `isFrustumGeometryCulling()` - `findAndSortFrustumCulledDrawables` (линейно, режим `FrustumCullMode::Automatic`, `src/engine/renderModule/sceneRenderData.cpp:L662-L888`);
3. иначе - `findAndSortDrawables` (все видимые, `src/engine/renderModule/sceneRenderData.cpp:L890-L984`).

Все три флага камеры по умолчанию `false`: `src/engine/renderModule/camera.h:L58-L60` и в сериализуемом дескрипторе `CameraComponent` (`GeometryCulling`, `GeometryBVHCulling`, `LightCulling`) - `src/engine/coreModule/ecs/components/cameraComponent.h:L36-L41`. Они применяются в `CameraComponent` при загрузке (`src/engine/coreModule/ecs/components/cameraComponent.cpp:L24-L26`). Отдельно у `ModelRenderer` есть `EFrustumBehaviour` (`DISABLED | CULL_MODEL | CULL_MESHES | CULL_CUSTOM`, по умолчанию `CULL_MODEL`), которое выбирает, *по какой сфере* тестировать (модель, каждый меш, пользовательская): `src/engine/coreModule/ecs/components/modelRenderer.h:L11`, `src/engine/coreModule/ecs/components/modelRenderer.h:L48`; в коде выбора - `src/engine/renderModule/sceneRenderData.cpp:L822-L825`.

**Линейный путь параллелен.** `findAndSortFrustumCulledDrawables` сначала извлекает «запросы» (`FrustumModelQuery`: сфера, поза, интервал мешей), затем `evaluateFrustumVisibility` заполняет булевы маски видимости моделей и мешей и, при наличии `TaskSystem`, режет модели на до 8 чанков по воркерам (`src/engine/renderModule/spatial/frustumVisibility.cpp:L59-L80`); после этого drawable-ы собираются в исходном порядке (`src/engine/renderModule/sceneRenderData.cpp:L865-L883`). В режиме `Automatic` параллельность включается только при `>= 1024` рендерерах (`minParallelModels`) и, для per-mesh культинга, при `>= 16384` проверок видимых родителей (`minParallelMeshChecks`) (`src/engine/renderModule/sceneRenderData.cpp:L733-L743`, `src/engine/renderModule/sceneRenderData.cpp:L747-L780`); иначе всё считается inline тем же кодом. Модели со скелетом, деформацией (`DeformationPadding > 0`) или `DISABLED` обходят культинг (`src/engine/renderModule/sceneRenderData.cpp:L810-L820`).

### 5.3 BVH сцены (FrustumBvh)

`Bvh<Volume, Payload, Traits>` хранит плоский массив записей и дерево, которое **перестраивается лениво** при первом запросе после любой мутации (`mDirty`, `prepare`). Построение - рекурсивное: медиана по оси `depth % dimensions` через `std::nth_element`, объёмы родителя - `Traits::merge` (`src/engine/utilsModule/spatial/bvh.h:L23-L50`).

Запрос с отсечением по предикату несёт флаг `inside`: если узел целиком внутри пирамиды, поддерево не тестируется заново:

```cpp
auto classification = inside ? Intersection::Inside : predicate(n.volume);
if (classification == Intersection::Outside)
	continue;
if (n.leaf)
	visitor(mEntries[n.entry].payload);
```

(`src/engine/utilsModule/spatial/bvh.h:L93-L97`). Для рендера `Volume = BoundingSphere`, `merge = createFromTwo`, а `frustumPredicate` переводит `COLLISION::TYPE` в `Intersection` (`src/engine/renderModule/spatial/frustumBvh.h:L6-L37`).

**Владелец индекса - `SceneRenderData`, а не `Scene`.** `SpatialIndex` держит `FrustumBvh<shared_ptr<BVHData>>` с **записью на каждый меш** `ModelRenderer` (`BVHData{object, mesh}`) и карту `objectToMeshes` (`src/engine/renderModule/sceneRenderData.cpp:L70-L123`). Он подписывается на `Scene::componentChanges()` (события `Added/Removed/Updated`, ретранслируются из `Object::component*Event`, `src/engine/sceneModule/scene.cpp:L300-L318`); для компонентов `ModelRenderer` и `TransformComponent` объект кладётся в `pendingUpdates` (`Removed` - сразу удаляется), а реальный `refresh` выполняется один раз перед запросом в `refreshPending()` (`src/engine/renderModule/sceneRenderData.cpp:L125-L150`, `src/engine/renderModule/sceneRenderData.cpp:L587-L590`). Сеттеры `TransformComponent` вызывают `componentChangedEvent` (`src/engine/coreModule/ecs/components/transform.cpp:L64-L88`), поэтому движение объекта попадает в BVH. К сфере добавляется `DeformationPadding` материала (`src/engine/renderModule/sceneRenderData.cpp:L104-L107`), а для симулируемого рэгдолла сфера расширяется радиусом позы (`src/engine/renderModule/sceneRenderData.cpp:L108-L117`). Явные вызовы `updateInBVH` из `destructionSystem`/`ragdollSystem` исчезли.

!!! bug "Подозрение"
    `upsert` ищет существующую запись линейным `find_if` по `payload ==` (`src/engine/utilsModule/spatial/bvh.h:L61-L71`), а любая мутация помечает дерево грязным, так что следующий запрос перестраивает его целиком за \( O(n \log n) \). `refresh` объекта с \( m \) мешами делает \( m \) таких `upsert` плюс \( m \) линейных `remove` (`src/engine/renderModule/sceneRenderData.cpp:L83-L90`, `src/engine/renderModule/sceneRenderData.cpp:L118-L122`; `bvh.h:L72-L79`). Для сцены с множеством движущихся объектов это означает пересборку почти каждый кадр. Практическая стоимость не измерялась. Отложенный `pendingUpdates` лишь схлопывает несколько событий одного объекта в один `refresh`. Кроме того, `query` объявлен `const`, но через `mutable`-поля `mNodes` и `mDirty` лениво перестраивает дерево (`src/engine/utilsModule/spatial/bvh.h:L21-L22`, `src/engine/utilsModule/spatial/bvh.h:L40-L50`, `src/engine/utilsModule/spatial/bvh.h:L80-L83`): два потока, вызвавшие `query` на грязном индексе, гонятся за одним буфером. Сейчас запрос идёт из одного потока, но сигнатура этого не гарантирует.

!!! abstract "Теория"
    BVH как «иерархия ограничивающих объёмов» с обходом пирамиды и пропуском полностью внутренних поддеревьев - стандартный приём (см. J. Akenine-Möller, E. Haines, N. Hoffman, «Real-Time Rendering», 4th ed., глава «Spatial Data Structures»). Урок: [c5-virtual-geometry/frustum-bvh](../../course/c5-virtual-geometry/frustum-bvh.md).

### 5.4 Теневые кастеры и свет

**Тени не отсекаются на CPU.** Список кастеров формируется как `mSceneRenderData.findAndSortDrawables(scene, cameraPosition, mEmptyMaterial, gpuSnapshot, ...)` - без всякого frustum (`src/engine/renderModule/gameRenderer.cpp:L780`), и дальше перебирается целиком для каждой грани каскада/карты (`src/engine/renderModule/gameRenderer.cpp:L1704-L1711`). Для света отсекается только по `isCastShadow()` материала (`src/engine/renderModule/gameRenderer.cpp:L1692`).

Исключение - GPU-путь: при `Execution.GpuShadowViews = true` (и активном `gpuSnapshot`) `captureShadows` для каждой грани строит `Frustum` света и вызывает `GpuScene::recordShadow(render, frustum)`, а объекты, уже находящиеся в `GpuScene` (`containsShadow`), пропускаются в CPU-цикле (`src/engine/renderModule/gameRenderer.cpp:L1376-L1383`, `src/engine/renderModule/gameRenderer.cpp:L1643-L1650`, `src/engine/renderModule/gameRenderer.cpp:L1697-L1700`, `src/engine/renderModule/gameRenderer.cpp:L1712-L1716`). Подробнее о тенях - в [lighting-shadows-post](lighting-shadows-post.md).

**Свет.** Флаг `frustumLightCulling` переключает `updateLights` на `updateLightsInFrustum` (`src/engine/renderModule/gameRenderer.cpp:L651-L653`, `src/engine/renderModule/gameRenderer.cpp:L1747-L1757`). `SceneRenderData::findLightDataInFrustum` оставляет источник, если `effectRange` бесконечен или сфера `(position, effectRange)` пересекает пирамиду (`src/engine/renderModule/sceneRenderData.cpp:L230-L314`). Размер массива света на ES без SSBO ограничен `MAX_LIGHTS = 64` (`src/engine/renderModule/light.h:L20`, `src/engine/renderModule/gameRenderer.cpp:L1723-L1742`).

### 5.5 GpuScene: данные

**Корзины.** Инстансы группируются по ключу `(MeshInterface*, MaterialInterface*)` (`Bins`); при активной таблице материалов (`GpuSceneMaterials`, только DX12 - см. [materials](materials.md), 6.11) инстансы с материалом из таблицы попадают в **объединённые корзины** `MergedBins` с ключом `(меш или nullptr для пула, backface-culling, frontface-culling)`, а кастеры теней таких инстансов дублируются в `ShadowBins` (`src/engine/renderModule/gpuScene.cpp:L49-L56`, `src/engine/renderModule/gpuScene.cpp:L472-L498`). Внутри корзины - строки `Row<InstanceGpu>` с номером кадра `LastSeen` и слоты `map<(Owner, Lod, Material, Mesh), row>` (`src/engine/renderModule/gpuScene.cpp:L58-L77`). Постоянные строки: слот переиспользуется между кадрами, строка пишется в GPU только если `memcmp` показал изменение (`src/engine/renderModule/gpuScene.cpp:L441-L471`), загрузка идёт **непрерывными диапазонами** по отсортированному списку dirty-индексов через `updateStorageBufferRange` (`UploadRows`, `src/engine/renderModule/gpuScene.cpp:L105-L127`). Строка, не виденная в кадре, помечается `ModelBounds.w = -2` («удалена»), попадает в `Free` и тоже в dirty (`src/engine/renderModule/gpuScene.cpp:L544-L554`). Ёмкость растёт степенью двойки \( \ge 16 \) (`std::bit_ceil`, `src/engine/renderModule/gpuScene.cpp:L565-L570`); пустая корзина удаляется (`src/engine/renderModule/gpuScene.cpp:L555-L558`).

Строка GPU (`InstanceGpu`, 208 байт): `InstanceTransform` (текущая и предыдущая матрицы + tint), `ModelBounds`, `MeshBounds`, `Lod{индекс в таблице, уровень, id материала, индекс команды пула}`, `LocalBounds` меша (`src/engine/renderModule/gpuScene.cpp:L31-L38`, заполнение - `src/engine/renderModule/gpuScene.cpp:L463-L465`).

**Лимиты.** `MaxInstancesPerBin = 65536` (`src/engine/renderModule/gpuScene.cpp:L25`), `WorkGroupSize = 64` (`src/engine/renderModule/gpuScene.cpp:L24`), `GpuSceneLod::MaxLevels = 4` (`src/engine/renderModule/gpuScene.h:L30`). Переполнившаяся корзина просто молча не принимает новые инстансы (`src/engine/renderModule/gpuScene.cpp:L447-L449`). Для LOD-объекта переполнение проверяется заранее *для всех корзин объекта*, чтобы не получилось «половины» объекта (`src/engine/renderModule/gpuScene.cpp:L499-L517`, комментарий «Reserve the whole object ...»). Поддержка устройства: compute, флаги буферов, indirect draw и `MaxComputeWorkGroupCountX >= 1024` (`src/engine/renderModule/gpuScene.cpp:L402-L417`); иначе `GPU_SCENE_FALLBACK` в stdout, а при ошибке разрешения компьют-шейдера - в `std::cerr` (`src/engine/renderModule/gpuScene.cpp:L174-L178`).

**View-UBO.** Все dispatch-и `record()` делят **один** `ViewBuffer`: перед каждым dispatch буфер перезаписывается (`updateUniformBuffer`) и привязывается заново (`src/engine/renderModule/gpuScene.cpp:L384-L388`). Это безопасно только если бэкенд снимает копию данных на момент dispatch. Vulkan так и делает (слот снимка освобождается по `use_count()`), DX12 копирует `mData` в upload ring в момент привязки перед dispatch (`src/engine/renderModule/backends/dx12/driverDx12.cpp:L2401-L2403`, `src/engine/renderModule/backends/dx12/uniformBufferDx12.cpp:L20-L46`), так что тоже получает отдельный адрес; для Metal/GL ветка не проверялась (GPU-путь собирается только при `USE_VULKAN OR USE_DX12`, см. 5.9).

**Снимок.** `GpuSceneSnapshot::UseBvhBounds` включается, когда у камеры включён BVH-культинг (`src/engine/renderModule/gameRenderer.cpp:L769`): тогда CPU не считает мировые сферы моделей, а `ModelBounds` берётся как «граница BVH» (`src/engine/renderModule/sceneRenderData.cpp:L945-L957`); при линейном режиме `CULL_MESHES` дополнительно упаковывается `MeshBounds`.

### 5.6 GpuScene: фазы компьюта

`enum class CullPhase : uint32_t { Frustum, PreviousHzb, CurrentHzb, Shadow, Recover }` (`src/engine/renderModule/gpuScene.cpp:L40`); номер фазы передаётся в `Cull.Counts.y`. Логика `assets_packs/gpu_cull/shaders/render/ordinary/cullShared.glsl:L102-L146`:

| Фаза | Значение | Что делает |
|---|---|---|
| `Frustum` (0) | нет валидной истории HZB | сфера модели и сфера меша против 6 плоскостей; затем выбор LOD (`LodSelection.Selected[Lod.x].y == Lod.y`) |
| `PreviousHzb` (1) | история валидна | то же + тест окклюжна по HZB **предыдущего кадра** с *предыдущей* VP; отвергнутые записываются в `Occlusion.Rejected[i] = 1` |
| `CurrentHzb` (2) | пост-проход, HZB текущего кадра валиден | берёт только `Rejected != 0`, повторяет тест с HZB и VP **текущего** кадра; видимые добавляются |
| `Shadow` (3) | карта света | пропускает LOD-инстансы и удалённые строки; сфера из `LocalBounds` (`worldBounds`) против плоскостей света, без окклюжна |
| `Recover` (4) | HZB пост-прохода не совпал с ожидаемым | берёт все `Rejected != 0` **без** теста - спасает всё, что отвергла фаза 1 |

Видимый инстанс добавляется атомарно: `slot = atomicAdd(Arguments.InstanceCount, 1); Visible.Rows[slot] = instance.Transform` (`assets_packs/gpu_cull/shaders/render/ordinary/cullShared.glsl:L136-L142`). В варианте `IKIGAI_GPU_MATERIALS` рядом пишется `VisibleMaterials.Rows[slot] = instance.Lod.z`, в варианте `IKIGAI_GPU_GEOMETRY` счётчик берётся из команды `Arguments.Rows[instance.Lod.w]` со смещением `FirstInstance` (непересекающиеся диапазоны на меш, `src/engine/renderModule/gpuScene.cpp:L336-L363`). Параметры indirect-команды (`DrawIndexedIndirectCommand`) с `InstanceCount = 0` перезаписываются CPU перед *каждым* dispatch (`src/engine/renderModule/gpuScene.cpp:L366-L373`).

!!! info "Вывод"
    Так как `record()` обнуляет `InstanceCount` перед каждой фазой, пост-проход пишет в `Visible` и `Arguments` **только** инстансы, спасённые из `Rejected`, а их отрисовка идёт отдельным `drawGpuScene()` внутри стадии `GPU_SCENE_OCCLUSION_POST` (`src/engine/renderModule/gameRenderer.cpp:L1077-L1096`). То есть draw фазы 1 и draw фазы 2 - два разных indirect-вызова над одним буфером, упорядоченные потоком команд. Зависимость от порядка записи команд бэкендом (запись `Arguments` между двумя indirect draw) в коде не проверялась.

**История HZB.** `TestHistory = HistoryValid && ExpectedHzb && ExpectedHzb == PreviousHzb`, где `PreviousHzb` устанавливается `recordOcclusionPost` прошлого кадра, если текстура HZB совпала (`src/engine/renderModule/gpuScene.cpp:L534-L535`, `src/engine/renderModule/gpuScene.cpp:L605-L623`). Если истории нет, используется фаза `Frustum` и белая заглушка `Fallback`, а `recordOcclusionPost` возвращает `false` (второй проход пропускается). История сбрасывается при смене размера/пайплайна/камеры (см. `historyValidity.h`).

!!! abstract "Теория"
    Схема «два прохода» (two-phase occlusion culling): сначала отрисовать объекты, видимые в прошлом кадре, затем построить HZB из получившейся глубины и перепроверить отвергнутые объекты. Описано в докладе M. Wihlidal / H. Haar, «GPU-Driven Rendering Pipelines», SIGGRAPH 2015 (Advances in Real-Time Rendering) и в работе по Nanite (B. Karis et al., SIGGRAPH 2021). Урок: [c5-virtual-geometry/hzb-occlusion](../../course/c5-virtual-geometry/hzb-occlusion.md), [c5-virtual-geometry/gpu-culling-indirect](../../course/c5-virtual-geometry/gpu-culling-indirect.md).

### 5.7 Выбор LOD на GPU

`selectLod.comp.glsl` обрабатывает по одному LOD-объекту: расстояние от камеры до позиции, затем смещение уровня **с гистерезисом** `min(0.05 * distance, 0.25 * min(зазор_слева, зазор_справа))` (`assets_packs/gpu_cull/shaders/render/ordinary/selectLod.comp.glsl:L24-L57`). Выбранный уровень хранится в `LodSelection[index] = (generation, level)`; смена числа уровней или дистанций увеличивает `generation` и выбор делается заново без гистерезиса (`assets_packs/gpu_cull/shaders/render/ordinary/selectLod.comp.glsl:L43-L46`). Расстояние-based LOD, а не screen-space error: для сравнения см. [screen-space-error](../../course/c5-virtual-geometry/screen-space-error.md).

### 5.8 Тест окклюжна `hzbSphereOccluded`

Файл `assets_packs/gpu_cull/shaders/gpuDriven/hzb/hzbOcclusion.glsl` - общая функция (подключается и в `assets_packs/gpu_cull/shaders/render/ordinary/cullShared.glsl:L69`, и в `vgCullCommon.glsl`). Алгоритм (`assets_packs/gpu_cull/shaders/gpuDriven/hzb/hzbOcclusion.glsl:L5-L70`): восемь углов AABB сферы проецируются; если любой угол за камерой (`clip.w <= 1e-5`) или ближайшая NDC-глубина `< 0` - ответ «виден»; прямоугольник в пикселях расширяется на 1 пиксель; уровень mip выбирается как \( \lceil \log_2 \max(\Delta x, \Delta y) \rceil \) и повышается, пока прямоугольник не покрывает не более 2x2 текселей; берётся максимум глубины (HZB хранит MAX-редукцию, стандартная глубина 0 = ближе) и возвращается `farthest < 1.0 && nearest > farthest + 1.0e-6`. Все сомнительные случаи отвечают «виден» (консервативно): шапка файла `assets_packs/gpu_cull/shaders/gpuDriven/hzb/hzbOcclusion.glsl:L1-L4`. Запас на ошибку - **1 пиксель** с каждой стороны прямоугольника (`assets_packs/gpu_cull/shaders/gpuDriven/hzb/hzbOcclusion.glsl:L32-L33`) и `1.0e-6` по глубине (`assets_packs/gpu_cull/shaders/gpuDriven/hzb/hzbOcclusion.glsl:L69`). Параметр `unsafe` (в `cullShared.glsl` всегда `false`, `assets_packs/gpu_cull/shaders/render/ordinary/cullShared.glsl:L99`) снижает уровень mip на 1 и берёт один тексель - режим для вызывающих, которым нужна другая точность.

Проверки: в текущем дереве `utils/tests/` и `testModule/` (вне `build/`) не содержат ни GLSL-эталона, ни смоука, ссылающегося на `hzbSphereOccluded`, `OrdinaryOcclusionPost` или `hzbOcclusion`; прежние `testModule/rc9/smoke.cpp` и `utils/tests/validation/validate_hzb.py` отсутствуют.

!!! warning "Не подтверждено"
    Автоматических тестов ни функции `hzbSphereOccluded`, ни построения HZB (`hzbReduce`) в репозитории не найдено поиском по `hzb`/`HZB` в `utils/` и `testModule/`; корректность подтверждена только чтением кода. Исходный отчёт ссылался на «hzbOcclusion.glsl test» - подтверждения такого теста нет.

### 5.9 Условия допуска в GpuScene

1. **Сборка.** `IKIGAI_USE_GPU_DRIVEN` определяется только при `USE_GPU_DRIVEN AND (USE_VULKAN OR USE_DX12)` (`cmake/windows/CMakeLists.txt:L223-L224`; опция по умолчанию `ON` - `cmake/windows/CMakeLists.txt:L16`). Иначе `gpuScene.cpp` вообще исключён из сборки (`cmake/PlatformSources.cmake:L40`), а при `DrivenMode == GPU` печатается `GPU_SCENE_FALLBACK ordinary GPU submission is disabled in this build` (`src/engine/renderModule/gameRenderer.cpp:L1828-L1831`).
2. **Пайплайн.** `Execution.DrivenMode` (значения `AUTO | CPU | GPU`, `src/engine/renderModule/renderGraph/submissionMode.h:L4`) не должен быть `CPU`; при отсутствии поля считается `CPU` (`value_or(SubmissionMode::CPU)`, `src/engine/renderModule/gameRenderer.cpp:L1796`). Среди пайплайнов в `assets/` и `assets_packs/` `DrivenMode` задаёт только `assets_packs/virtual_geometry/renderPipeline/rendering/vg-occlusion.json:L4` (`"AUTO"`); `GpuShadowViews`, `GpuMaterialTable` и `GpuGeometryPool` ни в одном JSON-пайплайне не включены.
3. **Стадия.** Нужна стадия `Draw = DEFERRED` с именем `Geometry`, `OverrideMaterial = true` и материалом, чей шейдер `/shaders/render/portable/gbuffer.shader` или `gbufferEmissive.shader`, `GpuInstances == 1`, не `Blendable`, и в рефлексии есть `engine_InstanceTransforms` и `engine_InstanceMeta` (`src/engine/renderModule/gameRenderer.cpp:L81-L92`, `src/engine/renderModule/gameRenderer.cpp:L1796-L1807`); иначе `GPU_SCENE_FALLBACK requires the portable Geometry pass`. Рантайм дополнительно требует включённую стадию (`src/engine/renderModule/gameRenderer.cpp:L763-L778`).
4. **Объект.** Для включения в снимок: нет `chunk.camera`, нет скелета, `DeformationPadding == 0`, нет facial-анимации, материал берётся без fallback (`src/engine/renderModule/sceneRenderData.cpp:L924`, `src/engine/renderModule/sceneRenderData.cpp:L943-L944`); и `IsOrdinaryGpuMesh` (`src/engine/renderModule/sceneRenderData.cpp:L420-L425`): есть индексы, `offset == 0`, нет `vertexLayout`, нет morph targets, не blendable, `GpuInstances == 1`, **нет PBR-слоёв**, нет деформации. LOD-объекты (`ModelLODRenderer`) добавляются через `AppendGpuLod` с теми же условиями (`src/engine/renderModule/sceneRenderData.cpp:L427-L466`).
5. **Рантайм.** `GpuScene::available` проверяет возможности устройства и разрешает compute-шейдер по именам биндингов `Candidates, Visible, Arguments, Cull, LodSelection, Hzb, Occlusion` и их типам (`src/engine/renderModule/gpuScene.cpp:L402-L417`); для объединённых корзин нужен шейдер с ещё и `VisibleMaterials` (`src/engine/renderModule/gpuScene.cpp:L425-L429`); при ошибке - `GPU_SCENE_FALLBACK <путь>: <причина>` в `std::cerr` и откат к CPU (`src/engine/renderModule/gpuScene.cpp:L174-L178`).

Объекты, попавшие в `GpuScene`, **не рисуются CPU-путём**: `drawOpaque` пропускает drawable, если `mGpuScene->contains(drawable)` (`src/engine/renderModule/gameRenderer.cpp:L1415-L1421`).

## 6. Практические примеры

**Включить BVH-культинг камеры** (JSON сцены, поля дескриптора из `src/engine/coreModule/ecs/components/cameraComponent.h:L36-L41`):

```json
{ "GeometryBVHCulling": true, "GeometryCulling": false, "LightCulling": true }
```

Имена ключей подтверждены кодом; сам пример - иллюстрация, готовой сцены с такими значениями я не искал.

**Включить GPU-путь в пайплайне** (по образцу `assets_packs/virtual_geometry/renderPipeline/rendering/vg-occlusion.json:L2-L5`):

```json
"Execution": { "DrivenMode": "AUTO", "GpuShadowViews": true }
```

`GpuShadowViews` - поле `PipelineExecution` (`src/engine/renderModule/renderGraph/pipelineExecution.h:L17`, `src/engine/renderModule/renderGraph/pipelineExecution.h:L42`). Рядом лежат `GpuMaterialTable` и `GpuGeometryPool` (`:L18-L19`) - они включают `GpuSceneMaterials` на DX12 (см. [materials](materials.md), 6.11).

## 7. Конфигурация

| Ключ | Где | По умолчанию | Эффект |
|---|---|---|---|
| `GeometryCulling` / `GeometryBVHCulling` / `LightCulling` | сцена, `CameraComponent` | `false` | режимы CPU-отсечения |
| `EFrustumBehaviour` | `ModelRenderer` | см. компонент | сфера, по которой тестируется объект |
| `Execution.DrivenMode` | пайплайн | не задан = `CPU` | `AUTO/GPU` включают `GpuScene` |
| `Execution.GpuShadowViews` | пайплайн | `false` | GPU-отсечение кастеров теней |
| `Execution.AsyncCompute` | пайплайн | `false` | при `true` post-стадия окклюжна не ищется (`src/engine/renderModule/gameRenderer.cpp:L771-L773`) |
| `Execution.GpuMaterialTable` / `GpuGeometryPool` | пайплайн | `false` | таблица материалов и общий пул геометрии (DX12, `src/engine/renderModule/gameRenderer.cpp:L1808-L1827`) |
| `USE_GPU_DRIVEN`, `USE_VULKAN`, `USE_DX12` | CMake | `ON` (GPU_DRIVEN) | компиляция `gpuScene.cpp` (`cmake/PlatformSources.cmake:L40`) |

## 8. Ограничения и типичные ошибки

- **Культинг выключен по умолчанию.** Без `Geometry*Culling` все видимые объекты уходят в draw-список (`src/engine/renderModule/sceneRenderData.cpp:L1000-L1002`).
- **Тени без CPU-отсечения.** Каждая грань каскада перебирает все кастеры (`src/engine/renderModule/gameRenderer.cpp:L1704-L1711`).
- **Слои PBR и GpuScene несовместимы** (`src/engine/renderModule/sceneRenderData.cpp:L420-L425`).
- **Исправлено со времён черновика:** BVH теперь обновляется по событиям `Transform`/`ModelRenderer` через `SpatialIndex` (раньше было неясно, срабатывает ли `componentChangedEvent` при движении), а линейный культинг параллелен (`evaluateFrustumVisibility`).
- **Лимит 65536 инстансов на корзину** и **4 уровня LOD**; превышение молча игнорируется.
- **Fallback молчаливый.** Любая несовместимость шейдера даёт строку в консоли и откат на CPU.
- **Все-плоскостные ошибки конвенций.** Frustum построен по GL-проекции, а HZB/depth - по `[0,1]`; `hzbOcclusion.glsl` рассчитан на стандартную (не reversed) глубину (`assets_packs/gpu_cull/shaders/gpuDriven/hzb/hzbOcclusion.glsl:L1`, `assets_packs/gpu_cull/shaders/gpuDriven/hzb/hzbOcclusion.glsl:L69`).
- **Нет SIMD в пути культинга.** Тесты сфер и плоскостей скалярные (`src/engine/mathModule/geometry/frustumPlanes.cpp:L4-L11`, `src/engine/renderModule/frustum.cpp:L142-L170`), параллелизм - только потоковый в `evaluateFrustumVisibility` (grep по `simd`/`_mm_`/`immintrin` в этих файлах и в `spatial/` пуст). Для тысяч объектов это приемлемо; вся «тяжёлая» работа по-настоящему переносится в GpuScene.
- **Тестов нет** ни для `Frustum`, ни для BVH, ни для HZB (поиск по `frustum`, `bvh`, `hzb`, `boundingSphere` в `testModule/` и `utils/tests/` вне `build/` пуст).
- **Shadow-фаза пропускает LOD-инстансы** (`assets_packs/gpu_cull/shaders/render/ordinary/cullShared.glsl:L110`), поэтому LOD-объекты в GPU-тенях не участвуют; `CastsShadow` требует хотя бы один не-LOD слот (`src/engine/renderModule/gpuScene.cpp:L589-L590`).

## 9. Связанные уроки курса

- [c5-virtual-geometry/frustum-bvh](../../course/c5-virtual-geometry/frustum-bvh.md) - плоскости пирамиды, BVH
- [c5-virtual-geometry/hzb-occlusion](../../course/c5-virtual-geometry/hzb-occlusion.md) - HZB и двухфазный окклюжн
- [c5-virtual-geometry/gpu-culling-indirect](../../course/c5-virtual-geometry/gpu-culling-indirect.md) - компьют-культинг и indirect draw
- [c5-virtual-geometry/screen-space-error](../../course/c5-virtual-geometry/screen-space-error.md) - LOD по экранной ошибке
- Вики: gpu-scene (`wiki/entities/gpu-scene.md`), screen-space-error-lod-cut (`wiki/concepts/screen-space-error-lod-cut.md`)
