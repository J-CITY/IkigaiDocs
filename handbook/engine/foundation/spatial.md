---
title: Пространственные индексы и BVH
description: ISpatialIndex, uniform-сетка, BVH с медианным делением и lazy-перестройкой, brute force, SpatialQuery и FrustumBvh для сцены
verified_at: 3d53a5a6
---

# Пространственные индексы и BVH

## 1. Назначение и границы

Страница описывает «нейтральный» слой пространственных запросов в `src/engine/utilsModule/spatial/` и его адаптер для рендера `src/engine/renderModule/spatial/frustumBvh.h`. Слой не знает ни о физике, ни о рендере: он хранит пары «идентификатор - ограничивающий объём» и отвечает на два вопроса - что пересекает заданный объём (`query`) и какие пары объектов могут пересекаться (`pairs`).

Что **не** входит: узкая фаза столкновений (E6.2), построение BVH над треугольниками для трассировки лучей (E5.10, это другая структура), HZB и occlusion culling (E5.7). Frustum-плоскости (`Frustum::make`) - отдельная тема в [culling, E5.7](../rendering/culling.md); тип `FrustumPlanes` и тест сферы вынесены в `mathModule` (`src/engine/mathModule/geometry/frustumPlanes.h:L7-L9`).

!!! info "Вывод"
    Все структуры здесь - **широкая фаза «в лоб»**: просты, детерминированы (результаты сортируются) и проверяемы, но не оптимизированы под динамику. Ни одна не поддерживает инкрементальное обновление: сетка при каждом изменении существующего элемента пересобирается целиком, BVH - лениво, но тоже целиком. Для учебного движка это разумный компромисс; ниже указаны места, где он начинает болеть.

## 2. Место в архитектуре

```mermaid
flowchart LR
    ISI["ISpatialIndex&lt;N,Id&gt;<br/>spatialIndex.h"] --> GI["GridIndex<br/>(SpatialGrid)"]
    ISI --> BI["BvhIndex<br/>(AabbBvh)"]
    ISI --> BF["BruteForceIndex"]
    GI --> PIPE["CollisionPipeline&lt;N&gt;<br/>physicsCommon"]
    BI --> PIPE
    PIPE --> P3["physicsModule (N=3)"]
    PIPE --> P2["physics2dModule (N=2)"]
    SQ["SpatialQuery&lt;N,Vec,Id&gt;"] --> ISI
    SQ --> PART["particles.cpp (соседи)"]
    BVH["Bvh&lt;Volume,Payload,Traits&gt;<br/>bvh.h"] --> BI
    BVH --> FB["FrustumBvh&lt;Payload&gt;<br/>BoundingSphere"]
    FB --> SC["SceneRenderData::findAndSortFrustumCulledBVHDrawables"]
```

Физический конвейер по умолчанию использует сетку: `broadPhase = make_unique<GridIndex<N>>()` (`src/engine/physicsCommon/collisionPipeline.h:L8`). Каждый шаг 2D-мира выполняет `reset(cellSize)` -> `upsert` для всех тел -> `pairs` (`src/engine/physics2dModule/world2d.cpp:L205-L214`).

## 3. Основные типы

| Тип | Файл:строки | Роль |
|---|---|---|
| `ISpatialIndex<N,Id>` | `src/engine/utilsModule/spatial/spatialIndex.h:L7-L17` | Интерфейс: `reset`, `upsert`, `remove`, `query`, `pairs` |
| `GridIndex` | `src/engine/utilsModule/spatial/spatialIndex.h:L18-L40` | Адаптер к `SpatialGrid` |
| `BvhIndex` | `src/engine/utilsModule/spatial/spatialIndex.h:L41-L74` | Адаптер к `AabbBvh` + `map<Id,Bounds>` для `pairs` |
| `BruteForceIndex` | `src/engine/utilsModule/spatial/spatialIndex.h:L75-L102` | Эталон для проверки (O(n) на запрос) |
| `NeighborSearchFactory` | `src/engine/utilsModule/spatial/spatialIndex.h:L103-L113` | Фабрика индексов для задач соседства (частицы) |
| `SpatialQuery<N,Vec,Id>` | `src/engine/utilsModule/spatial/spatialIndex.h:L116-L188` | Канонизация результатов, запросы по точке+радиус |
| `SpatialGrid<N,Payload>` | `src/engine/utilsModule/spatial/spatialGrid.h:L9-L140` | Однородная хэш-сетка с «большим» списком |
| `Bvh<Volume,Payload,Traits>` | `src/engine/utilsModule/spatial/bvh.h:L10-L104` | Сбалансированное дерево, lazy-перестройка |
| `Intersection` | `src/engine/utilsModule/spatial/bvh.h:L7` | `Outside / Intersect / Inside` |
| `Aabb<N,Scalar>`, `AabbTraits<N>` | `src/engine/mathModule/geometry/aabb.h:L8-L42` | Объём и трейты для BVH |
| `SphereBvhTraits`, `FrustumBvh` | `src/engine/renderModule/spatial/frustumBvh.h:L6-L37` | BVH по `BoundingSphere` |
| `frustumPredicate` | `src/engine/renderModule/spatial/frustumBvh.h:L25-L37` | Преобразует `COLLISION::TYPE` во `Intersection` |

## 4. Потоки данных и последовательности вызовов

### 4.1 Интерфейс

`ISpatialIndex` - абстрактный класс, параметризованный размерностью `N` и типом идентификатора (по умолчанию `uint64_t`). `Bounds = Aabb<N>`; `reset(cellSize)` заменяет все прокси, а размер ячейки - лишь подсказка для сеточных реализаций (BVH и brute force его игнорируют). `query` **добавляет** идентификаторы в выходной вектор, `pairs` добавляет пары (`src/engine/utilsModule/spatial/spatialIndex.h:L7-L17`).

`Aabb<N>` проверяет вход: `validate()` бросает `std::invalid_argument("Invalid spatial bounds")` при нечисловых значениях или `min > max`; `overlaps` - стандартный SAT по осям (`src/engine/mathModule/geometry/aabb.h:L11-L21`).

### 4.2 Uniform-сетка (`SpatialGrid`)

Структура: `std::map<array<int,N>, vector<Payload>> mCells` + `std::map<Payload,Bounds> mEntries` + список `mLarge` (`src/engine/utilsModule/spatial/spatialGrid.h:L14-L18`). Координата ячейки: \( c_i=\lfloor p_i/s \rfloor \), где \( s \) - размер ячейки; значения вне диапазона `int` или нечисловые дают `std::invalid_argument` (`:L19-L28`).

Объект, чей диапазон ячеек \( \prod_i (c^{max}_i-c^{min}_i+1) \) больше 4096, не размещается по ячейкам, а попадает в `mLarge` (`large()` - `:L29-L37`, `place()` - `:L60-L66`). Это защита от взрыва памяти для огромных коллайдеров (земля, триггер на весь уровень).

```cpp
// src/engine/utilsModule/spatial/spatialGrid.h:L60-L66
	void place(const Payload& id, const Bounds& b) {
		auto low = cell(b.min), high = cell(b.max);
		if (large(low, high))
			mLarge.push_back(id);
		else
			cells(low, high, [&](auto c) { mCells[c].push_back(id); });
	}
```

| Операция | Сложность | Замечание |
|---|---|---|
| `upsert` нового id | O(c log C) | `c` - число покрытых ячеек, `C` - число занятых ячеек (`std::map`) |
| `upsert` существующего id | **O(весь набор)** | вызывается `rebuild()`: `mCells.clear()` и повторное размещение всех (`:L83-L99`) |
| `remove` | **O(весь набор)** | то же, `rebuild()` |
| `query` | O(c log C + k log k) | собирает кандидатов, затем `sort`+`unique`; если запрос покрывает > 4096 ячеек - **возвращает все id** (`:L100-L116`) |
| `pairs` | O(\( \sum_{cell} m^2 \) + L·n + P log P) | все пары внутри каждой ячейки, плюс каждый «большой» со всеми; `sort`+`unique` |

!!! info "Вывод"
    Сетка возвращает **кандидатов по ячейкам**, а не точное пересечение AABB: два объекта в одной ячейке попадают в `pairs`, даже если их боксы не пересекаются; в `query` можно получить объект, лишь касающийся ячейки запроса. BVH и brute force, наоборот, проверяют `overlaps` точно. Поэтому backends **не взаимозаменяемы** по множеству результатов (по составу ложных срабатываний), и потребитель обязан выполнять свою узкую фазу. Это следствие чтения `GridIndex::query` и `BvhIndex::query`, тестом не подтверждалось.

!!! abstract "Теория"
    Uniform grid / spatial hashing как широкая фаза: C. Ericson, *Real-Time Collision Detection*, Morgan Kaufmann (2005), глава 7 «Spatial Partitioning». Выбор размера ячейки - компромисс между числом ячеек на объект и числом объектов на ячейку; практическое правило - размер порядка диаметра типичного объекта.

### 4.3 BVH (`Bvh`)

Дерево хранит `vector<Entry>` (полезная нагрузка + объём) и `mutable vector<Node> mNodes`; узел - объём, индексы потомков и индекс записи для листа (`src/engine/utilsModule/spatial/bvh.h:L10-L22`). Любая модификация (`upsert`, `remove`, `clear`) лишь ставит `mDirty = true`; дерево пересобирается при **первом последующем `query`** (`prepare()` - `:L40-L50`).

Построение - рекурсивное, сверху вниз, **медианное деление**:

```cpp
// src/engine/utilsModule/spatial/bvh.h:L30-L38
		auto middle = first + (last - first) / 2;
		std::nth_element(order.begin() + first, order.begin() + middle, order.begin() + last, [&](auto a, auto b) {
			auto ca = Traits::center(mEntries[a].volume, depth % Traits::dimensions);
			auto cb = Traits::center(mEntries[b].volume, depth % Traits::dimensions);
			return ca == cb ? a < b : ca < cb;
		});
		auto left = build(order, first, middle, depth + 1), right = build(order, middle, last, depth + 1);
		mNodes[index] = { Traits::merge(mNodes[left].volume, mNodes[right].volume), left, right, 0, false };
		return index;
```

Шаги: (1) массив индексов `order` делится на две равные по числу элементов половины; (2) ось выбирается циклически `depth % dimensions` (X, Y, Z, X, ...), не по самой длинной стороне и не по SAH; (3) `nth_element` ставит на место медиану центров за среднее O(m); при равных центрах порядок разрешается по индексу - результат детерминирован; (4) объём родителя - `merge` объёмов потомков; (5) лист содержит ровно одну запись (`src/engine/utilsModule/spatial/bvh.h:L26-L29`). Узлов получается \( 2n-1 \), глубина \( \lceil \log_2 n \rceil \) независимо от распределения данных, суммарная стоимость построения \( O(n\log n) \).

Обход `query(predicate, visitor)` - итеративный, со стеком пар `(узел, inside)`:

```cpp
// src/engine/utilsModule/spatial/bvh.h:L88-L102
		std::vector<Visit> stack { { 0, false } };
		while (!stack.empty()) {
			auto [index, inside] = stack.back();
			stack.pop_back();
			const auto& n = mNodes[index];
			auto classification = inside ? Intersection::Inside : predicate(n.volume);
			if (classification == Intersection::Outside)
				continue;
			if (n.leaf)
				visitor(mEntries[n.entry].payload);
			else {
				stack.push_back({ n.right, classification == Intersection::Inside });
				stack.push_back({ n.left, classification == Intersection::Inside });
			}
		}
```

**Inside-распространение**: если предикат объявил узел `Inside` (весь объём целиком внутри запроса), все потомки помечаются `inside = true`, предикат для них не вызывается, а листья посещаются безусловно. Корректно только если объём родителя содержит объёмы потомков (верно для `Aabb::merge` и для `BoundingSphere::createFromTwo`). Для AABB-запроса `BvhIndex` предикат возвращает лишь `Intersect`/`Outside` (`src/engine/utilsModule/spatial/spatialIndex.h:L61-L62`), поэтому ускорение работает только у frustum-предиката.

| Операция | Сложность |
|---|---|
| `upsert` | **O(n)**: линейный поиск существующей записи по `payload ==` (`:L61-L71`) |
| `remove` | O(n): `find_if` + `vector::erase` (`:L72-L79`) |
| Первый `query` после изменения | O(n log n): полная перестройка |
| `query` | O(log n + k) в типичном случае, O(n) в худшем |
| `BvhIndex::pairs` | n запросов: O(n log n + k) плюс перестройка |

Следствие: **наполнение BVH по одному элементу - O(n²)**, потому что каждый `upsert` линейно ищет совпадающий payload. В `BvhIndex::upsert` к этому добавляется `std::map::insert_or_assign` (`src/engine/utilsModule/spatial/spatialIndex.h:L51-L54`).

!!! abstract "Теория"
    Построение BVH разделением по медиане быстрое и даёт сбалансированное дерево, но качество (стоимость обхода) обычно хуже, чем у SAH: J. D. MacDonald, K. S. Booth, «Heuristics for ray tracing using space subdivision», Visual Computer 6(3), 1990; I. Wald, «On fast construction of SAH-based bounding volume hierarchies», IEEE Symposium on Interactive Ray Tracing, 2007. Инкрементальное обновление и refit - обзор в Ericson (2005), глава 6. См. также [frustum-BVH](../../course/c5-virtual-geometry/frustum-bvh.md).

### 4.4 `BruteForceIndex` и `SpatialQuery`

`BruteForceIndex` хранит `std::map<Id,Bounds>` и проверяет `overlaps` для каждой записи; `pairs` - двойной цикл \( O(n^2) \) (`src/engine/utilsModule/spatial/spatialIndex.h:L75-L102`). Назначение - эталон для сравнения реализаций.

`SpatialQuery<N,Vec,Id>` - адаптер для «векторных» API (частицы, Lua): строит `Aabb` из пары векторов (`bounds`), вставляет объекты (`insert`), канонизирует результаты (сортировка + уникальность) и реализует запрос «точка+радиус» (`src/engine/utilsModule/spatial/spatialIndex.h:L116-L188`). Запрос `query(Vec p, float radius)` строит **куб** со стороной \( 2r \), а не сферу (`:L159-L171`): это кандидаты, истинную дистанцию должен проверить вызывающий код. `pairs()` упорядочивает каждую пару по возрастанию и убирает пары `(a,a)` (`:L172-L181`). Фабрика `NeighborSearchFactory<N, Index>` создаёт новый индекс на каждый набор данных и итерацию (`:L103-L113`); публичные обёртки `PHYSICS::SpatialGrid` и `PHYSICS2D::SpatialGrid` наследуют `SpatialQuery` (`src/engine/physicsModule/spatialGrid.h:L5-L19`).

### 4.5 `FrustumBvh`: BVH из сфер для отсечения по пирамиде видимости

`FrustumBvh<Payload>` - это тот же `Bvh`, но с объёмом `BoundingSphere` и трейтами `SphereBvhTraits`: `merge` = `createFromTwo`, `center(axis)` = `position[axis]`, `validate` отклоняет отрицательный или нечисловой радиус (`src/engine/renderModule/spatial/frustumBvh.h:L6-L23`). `BoundingSphere::createFromTwo` строит минимальную сферу, охватывающую две: если одна содержит другую - берёт большую; иначе радиус \( r=\tfrac12(d+r_1+r_2) \), центр сдвинут от первой сферы на \( (r-r_1)/d \) вдоль линии центров (`src/engine/renderModule/objects/boundingSphere.cpp:L24-L48`).

`frustumPredicate(frustum)` превращает ответ `Frustum::boundingSphereInFrustumCollide` (`OUTSIDE/INTERSECTION/INSIDE`) в `Intersection` (`src/engine/renderModule/spatial/frustumBvh.h:L25-L37`). Тест сферы против шести плоскостей: расстояние до плоскости \( d_i=n_i\cdot c+D_i \); если \( d_i<-r \) - снаружи; если \( |d_i|<r \) - пересекает; если для всех плоскостей \( d_i\ge r \) - внутри (`src/engine/renderModule/frustum.cpp:L142-L169`). Плоскости получены методом Грибба-Хартмана из матрицы вид-проекция (`src/engine/renderModule/frustum.cpp:L20-L48`).

```mermaid
sequenceDiagram
    autonumber
    participant G as GameRenderer
    participant S as SceneRenderData::findDrawables
    participant T as meshesTree (FrustumBvh)
    participant F as Frustum
    G->>S: findDrawables(cameraPosition, camera, frustum)
    S->>S: camera.isFrustumGeometryBVHCulling()
    S->>S: refreshPending() - применить накопленные изменения
    S->>T: query(frustumPredicate(frustum), visitor)
    T->>T: prepare() - при dirty полная перестройка
    loop обход со стеком
        T->>F: boundingSphereInFrustumCollide(node.volume)
        F-->>T: OUTSIDE / INTERSECTION / INSIDE
    end
    T-->>S: payload-ы BVHData (obj, mesh)
    S->>S: фильтр visible/active, материал, сортировка
```

Реальные места: выбор пути - `SceneRenderData::findDrawables` (`src/engine/renderModule/sceneRenderData.cpp:L991-L994`), запрос - `src/engine/renderModule/sceneRenderData.cpp:L587-L590`, структура `SceneRenderData::SpatialIndex` - `src/engine/renderModule/sceneRenderData.cpp:L70-L152`. **Дерево теперь принадлежит рендереру, а не `Scene`**: раньше `meshesTree` жил в `Scene::SpatialIndex` и подписывался на события объектов, теперь им владеет `SceneRenderData`, а `Scene` лишь отдаёт общий канал `ComponentChanges` (`src/engine/sceneModule/scene.h:L112-L115`, `src/engine/sceneModule/scene.cpp:L300-L318`).

Наполнение (`SpatialIndex::refresh`): для объекта с `ModelRenderer` берётся ограничивающая сфера модели (или пользовательская при `CULL_CUSTOM`), переводится в мировое пространство (`getGlobalBoundingSphere`), к радиусу добавляется запас на деформацию материала, для рэгдолла в состоянии `Simulated` - радиус позы; затем **для каждого меша модели** вставляется отдельный элемент с тем же объёмом (`src/engine/renderModule/sceneRenderData.cpp:L92-L123`). То есть модель из \( m \) мешей даёт \( m \) одинаковых листьев. Удаление - `SpatialIndex::remove` по таблице `objectToMeshes` (`src/engine/renderModule/sceneRenderData.cpp:L83-L90`). Отсечение по мешам внутри модели (`FRUSTUM_PER_MESH`) реализовано на линейном пути `getMeshesInFrustum` (`src/engine/renderModule/sceneRenderData.cpp:L316-L332`); прежний `TODO` для BVH-пути снят вместе со старым кодом.

## 5. Жизненный цикл ключевых объектов

- **Индекс физического мира** создаётся вместе с `CollisionPipeline` и живёт весь мир; каждый шаг `reset` + заполнение заново (поэтому «O(n) пересборка при изменении» для сетки там не критична: изменений существующих id нет).
- **BVH сцены** живёт в `SceneRenderData::SpatialIndex` (`meshesTree`), создаётся лениво при первом `spatial(scene)` и привязан к каналу `ComponentChanges` конкретной сцены (при смене сцены создаётся заново и заполняется существующими `ModelRenderer`); `onChange` помечает объект «грязным» для `ModelRenderer` и для `TransformComponent` (`src/engine/renderModule/sceneRenderData.cpp:L125-L141`, `:L153-L175`). Изменения накапливаются в `pendingUpdates` и применяются пачкой в `refreshPending()` перед запросом (`src/engine/renderModule/sceneRenderData.cpp:L143-L151`, `:L588`); удаление компонента убирает записи сразу.
- **Состояние «dirty»**: BVH считается актуальным только до первой записи; `prepare()` меняет `mutable` поля внутри `const query`, то есть **`query` не потокобезопасен**, даже когда логически только читает (`src/engine/utilsModule/spatial/bvh.h:L21-L22`, `:L40-L50`).

## 6. Практические примеры

Заполнение и опрос сетки 2D, как это делает физика (по коду `world2d.cpp`):

```cpp
// src/engine/physics2dModule/world2d.cpp:L206-L213
	auto& broad = *mPipeline.broadPhase;
	broad.reset(settings.cellSize);
	for (const auto& [id, b] : mBodies) {
		auto box = b.bounds();
		broad.upsert(id, UTILS::SPATIAL::SpatialQuery<2, Vec2>::bounds(box.min, box.max));
	}
	std::vector<std::pair<Id, Id>> pairs;
	broad.pairs(pairs);
```

Подмена стратегии широкой фазы: в обоих мирах определены псевдонимы `GridBroadPhase3D/BvhBroadPhase3D/BruteForceBroadPhase3D` (`src/engine/physicsModule/collisionPipeline.h:L5-L13`) и `...2D` (`src/engine/physics2dModule/collisionPipeline.h:L5-L13`).

Использование `FrustumBvh` для сцены - см. `SceneRenderData::findAndSortFrustumCulledBVHDrawables`:

```cpp
// src/engine/renderModule/sceneRenderData.cpp:L587-L590
	auto& index = spatial(scene);
	index.refreshPending();
	std::vector<std::shared_ptr<BVHData>> toDraw;
	index.meshesTree.query(RENDER::frustumPredicate(frustum), [&](const auto& payload) { toDraw.push_back(payload); });
```

## 7. Конфигурация

- Размер ячейки сетки: `settings.cellSize` физического мира (`src/engine/physics2dModule/world2d.cpp:L207`); конструктор `GridIndex` по умолчанию использует 2 (`src/engine/utilsModule/spatial/spatialIndex.h:L23`).
- Порог «большого» объекта - константа 4096 ячеек в `SpatialGrid::large` (`src/engine/utilsModule/spatial/spatialGrid.h:L29-L37`), не настраивается.
- BVH-отсечение геометрии включается полем камеры `GeometryBVHCulling` (по умолчанию `false`): `src/engine/coreModule/ecs/components/cameraComponent.h:L38-L39`, свойство редактора `FrustumCullingBVH` (`:L86`). В `assets/` и `assets_packs/` явных включений этого флага не искали отдельно.

## 8. Ограничения и типичные ошибки

- **Сетка: `upsert` существующего id и `remove` - полная перестройка** (O(n)). Для динамических объектов, обновляемых по одному, это квадратично; физика обходит это через `reset` на каждом шаге.
- **Сетка: большой запрос возвращает все объекты**, если покрывает > 4096 ячеек (`src/engine/utilsModule/spatial/spatialGrid.h:L103-L106`).
- **BVH: O(n) на `upsert`/`remove`, O(n log n) перестройка после любого изменения.** Сцена с тысячами мешей на загрузке вызывает `upsert` n раз -> O(n²) (каждый payload - новый `shared_ptr`, совпадений нет, но поиск полный).
- **BVH: `query` изменяет `mutable` состояние** - нельзя вызывать параллельно из нескольких потоков без предварительного `prepare` (метод приватный; специального публичного «прогрева» нет).
- **`SpatialQuery::query(point, radius)` - куб, не сфера.**
- **`SpatialGrid::query` сортирует и дедуплицирует весь выходной вектор**, включая элементы, которые вызывающий код положил туда до вызова (`src/engine/utilsModule/spatial/spatialGrid.h:L114-L115`); BVH и brute force только дописывают в конец. Поведение при повторном использовании одного вектора между запросами различается.
- **`BvhIndex::pairs` делает запрос на каждую запись** и фильтрует `id < other` (`src/engine/utilsModule/spatial/spatialIndex.h:L64-L73`): для `Id`, у которых `<` не определён консистентно, дедупликация сломается.

!!! info "Вывод"
    **Исправлено с момента черновика:** подозрение «BVH сцены не обновляется при перемещении объекта» снято. Сеттеры `TransformComponent` по-прежнему вызывают `obj->componentChangedEvent.run(this)` (`src/engine/coreModule/ecs/components/transform.cpp:L66-L103`), `Scene` пересылает событие как `ComponentChange::Updated` (`src/engine/sceneModule/scene.cpp:L309-L318`), а `SpatialIndex::onChange` теперь принимает и `TransformComponent` (`src/engine/renderModule/sceneRenderData.cpp:L132`). Цена: объект переставляется целиком (`remove` + `upsert` по каждому мешу), а `Bvh::upsert` линеен по размеру дерева, поэтому кадр с многими движущимися объектами остаётся дорогим (O(k·n) плюс полная перестройка при первом запросе). Измерений нет.

!!! warning "Не подтверждено"
    Реальный выигрыш BVH-отсечения против линейного обхода сцены (`findAndSortFrustumCulledDrawables`) не измерялся; сравнение стоимости построения (при каждом перемещении полная перестройка) и обхода зависит от числа объектов и доли подвижных.

## 9. Связанные уроки курса

- [Frustum-BVH](../../course/c5-virtual-geometry/frustum-bvh.md) - иерархия объёмов, медианное деление против SAH, Inside-распространение.
- [GPU-отсечение и indirect](../../course/c5-virtual-geometry/gpu-culling-indirect.md) - следующий уровень той же задачи на GPU.
- Смежные страницы: [контейнеры и память](containers-memory.md), [математика (Aabb, плоскости)](math.md), [физика 3D (E6.1)](../simulation/physics3d.md), [коллизии (E6.2)](../simulation/collision.md), [отсечение (E5.7)](../rendering/culling.md).
