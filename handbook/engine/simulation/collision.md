---
title: Коллизии - формы, narrow phase, hull и closed surface
description: Shape3D, DefaultNarrowPhase3D, SAT и clipping для box/convex, compound, cooking выпуклых оболочек и 2D-коллизии
verified_at: c5ac025c
---

# Коллизии: формы, narrow phase, hull cooking

## 1. Назначение и границы

`collisionModule` - автономная геометрическая библиотека: формы, проверка пары форм (narrow phase) и "варка" (cooking) замкнутых сеток в выпуклые оболочки с массовыми свойствами. Она ничего не знает о телах, импульсах и решателе контактов: на выходе только `Manifold3D` (нормаль, до 4 точек, глубина). Broad phase, сбор пар, фильтры слоёв и решатель живут в `physicsModule` ([physics3d](physics3d.md)); фрактура использует тот же cooker через [destruction](destruction.md).

Сборка: модуль - отдельные статические библиотеки `ikigai_collision2d` / `ikigai_collision3d`, зависящие только от интерфейсной цели `ikigai_spatial`, которая линкуется с `ikigai_math` (`src/engine/collisionModule/*.cpp` перечислены в `cmake/Collision.cmake:13-30`; прежняя прямая подстановка include-путей `serdepp/json/nameof/magic_enum` удалена, зависимости приходят через публичную цель математики: `cmake/Collision.cmake:3`, `cmake/Collision.cmake:10`). Приложение исключает `collisionModule/*.cpp` из своих источников и берёт их из библиотек (`cmake/Physics3D.cmake:50-56`, `cmake/Physics2D.cmake:17-23`); манифест модуля - `cmake/modules/collisionModule.cmake:3-17`.

Что **не** входит: broad phase (`utilsModule/spatial`, см. [spatial](../foundation/spatial.md)), решатель контактов ([contact-resolution](../../course/c6-simulation/contact-resolution.md)), 2D-мир ([physics2d](physics2d.md)).

!!! info "Вывод"
    Движок не использует GJK/EPA. Для выпуклых тел применён SAT + clipping граней (в стиле "contact manifold by reference/incident face", см. доклад Erin Catto "Contact Manifolds", GDC 2007). Сложность платит quadratic по рёбрам, зато манифолд из нескольких точек получается детерминированно и без итераций.

## 2. Место в архитектуре

```mermaid
flowchart TD
    BP["Broad phase<br/>GridIndex / BvhIndex"] --> W["PhysicWorld::solveRigid<br/>(фильтры, leaf-пары)"]
    W --> NP["INarrowPhase3D::collide"]
    NP --> DNP["DefaultNarrowPhase3D"]
    DNP --> SS["sphereSphere / boxSphere / boxBox<br/>(closed form)"]
    DNP --> CC["collideConvex<br/>SAT + clipping"]
    CC --> CSS["convexSegmentSeparation<br/>(сфера, capsule, sweep)"]
    COOK["cookClosedSurfaceMesh"] --> HULL["buildConvexPolyhedron"]
    HULL --> CC
    COOK --> DEST["destructionModule<br/>(concave cook)"]
```

Стратегии инжектируются через шаблон `CollisionPipeline`: три `unique_ptr` (broad phase, narrow phase, фабрика соседей для частиц), по умолчанию `GridIndex`, narrow phase по умолчанию и `NeighborSearchFactory` (`src/engine/physicsCommon/collisionPipeline.h:L5-L10`). `validate()` бросает при null-стратегии (`:L11-L14`). Для 3D это alias `PHYSICS::CollisionPipeline` с `INarrowPhase3D`/`DefaultNarrowPhase3D` (`src/engine/physicsModule/collisionPipeline.h:L9-L14`). Мир вызывает `mPipeline.narrowPhase->collide(a, b, m)` в `PhysicWorld::detect` и бросает `runtime_error` при `Unsupported` (`src/engine/physicsModule/physicWorld.cpp:L166-L170`).

## 3. Основные типы

| Тип / функция | Файл:строки | Роль |
|---|---|---|
| `Status` | `src/engine/collisionModule/status.h:L3` | `Separated, Contact, Unsupported, Overflow` |
| `Shape3D` | `src/engine/collisionModule/collision3d.h:L14-L25` | Sphere / Box / Convex / Compound + фабрики с валидацией |
| `Shape3D::sphere/box/convex` | `src/engine/collisionModule/collision3d.cpp:L8-L37` | Бросают `invalid_argument` на нефинитные/неположительные размеры; `convex` требует >=4 граней и `volume > 0` |
| `ShapeView3D` | `src/engine/collisionModule/collision3d.h:L27-L38` | Ссылка на форму + поза (`position`, ортонормальные `axes`); `world()`/`local()` |
| `Manifold3D` | `src/engine/collisionModule/collision3d.h:L45-L49` | Нормаль, `std::array<ManifoldPoint3D,4>`, `count` |
| `INarrowPhase3D` | `src/engine/collisionModule/collision3d.h:L53-L57` | Интерфейс стратегии |
| `DefaultNarrowPhase3D` | `src/engine/collisionModule/collision3d.h:L59-L67` | Таблица обработчиков 3x3 + `setHandler` |
| `bounds(ShapeView3D)` | `src/engine/collisionModule/collision3d.cpp:L39-L73` | AABB (для compound - объединение листьев) |
| `collideConvex` | `src/engine/collisionModule/convexCollision.cpp:L120-L293` | SAT + clipping для hull/box/sphere-vs-hull |
| `convexSegmentSeparation` | `src/engine/collisionModule/convexCollision.cpp:L62-L118` | Зазор между выпуклым телом и отрезком с радиусом |
| `reduceContacts` | `src/engine/collisionModule/convexCollision.cpp:L33-L59` | Отбор до 4 точек |
| `ConvexPolyhedron` | `src/engine/collisionModule/convexPolyhedron.h:L15-L23` | Вершины, треугольники, грани (plane + контур), рёбра, объём, COM, инерция |
| `buildConvexPolyhedron` | `src/engine/collisionModule/convexPolyhedron.cpp:L10-L107` | Cooking выпуклой оболочки |
| `closestTrianglePoint` | `src/engine/collisionModule/convexPolyhedron.cpp:L109-L144` | Ближайшая точка на треугольнике (Voronoi-регионы, Ericson) |
| `ClosedSurfaceMesh` | `src/engine/collisionModule/closedSurfaceMesh.h:L12-L19` | Сварная замкнутая 2-многообразная сетка + объём/COM/инерция |
| `cookClosedSurfaceMesh` | `src/engine/collisionModule/closedSurfaceMesh.cpp:L69-L187` | Валидация и интегрирование масс |
| `CompoundCollider3D` | `src/engine/collisionModule/compoundCollider.h:L10-L24` | Плоский список жёстко поставленных листьев (`MaxChildren = 32`, `:L18`) |
| `collectManifolds` | `src/engine/collisionModule/compoundCollider.cpp:L101-L135` | Пара compound-форм -> набор манифолдов по листьям |
| `Shape2D`, `DefaultNarrowPhase2D` | `src/engine/collisionModule/collision2d.h:L54-L101` | 2D-аналог (Circle / Polygon) |

## 4. Потоки данных и последовательности вызовов

### 4.1 Диспетчеризация пары

```mermaid
sequenceDiagram
    participant W as PhysicWorld::solveRigid
    participant N as DefaultNarrowPhase3D::collide
    participant H as mHandlers[a*3+b]
    participant F as closed-form / collideConvex
    W->>N: collide(viewA, viewB, manifold)
    N->>N: kind > 2 (Compound)? -> Unsupported
    N->>H: если handler задан
    H-->>W: Status (пользовательский)
    N->>F: иначе по таблице видов
    F-->>N: bool hit
    N-->>W: Contact / Separated
```

`collide` (`src/engine/collisionModule/collision3d.cpp:L224-L252`):

1. `out = {}`; если любой вид > 2 (то есть `Compound`) - сразу `Status::Unsupported` (`:L228-L230`). Compound обрабатывает вызывающий код по листьям.
2. Если для индекса `ai*3+bi` задан обработчик - он полностью заменяет встроенную логику (`:L231-L233`).
3. Иначе: любой `Convex` -> `collideConvex` (`:L235-L237`); sphere-sphere -> `sphereSphere`; box-box -> `boxBox`; box-sphere -> `boxSphere` (при порядке sphere-box аргументы меняются местами и нормаль инвертируется, `:L247-L249`).

Таблица dispatch (индекс `kind_a*3 + kind_b`, где Sphere=0, Box=1, Convex=2):

| a \ b | Sphere | Box | Convex |
|---|---|---|---|
| **Sphere** | `sphereSphere` | `boxSphere` (swap) | `collideConvex` |
| **Box** | `boxSphere` | `boxBox` | `collideConvex` |
| **Convex** | `collideConvex` | `collideConvex` | `collideConvex` |

`setHandler` (`src/engine/collisionModule/collision3d.cpp:L216-L222`) принимает только виды 0..2, иначе `invalid_argument`. Обработчик хранится по упорядоченной паре `(a, b)` и **не зеркалится** на `(b, a)`: чтобы перекрыть обе очерёдности, нужно зарегистрировать обе.

!!! warning "Не подтверждено"
    Как именно мир упорядочивает пару `(a, b)` перед вызовом (например, по id тела), здесь не прослежено; от этого зависит, достаточно ли одной регистрации `setHandler` на практике.

### 4.2 Compound

`CompoundCollider3D` валидирует детей в конструкторе (`src/engine/collisionModule/compoundCollider.cpp:L14-L54`): 1..32 листа, вид только Sphere/Box/Convex, конечная ортонормальная правая поза (допуск `1e-4`, `:L39-L45`), затем дрейф убирается Грамом-Шмидтом (`:L46-L50`) и проверяется AABB листа (`:L51`). Лист даёт `compoundLeafView` (`:L85-L99`), который композирует позу листа с позой родителя. Не-compound форма - это "один лист с индексом 0" (`:L81-L83`, `:L89-L91`).

`collectManifolds` (`:L101-L135`) обходит пары листьев по возрастанию `(childA, childB)`, отсекает пары по AABB листьев, только если хотя бы одна форма compound (`:L105-L119`). Любой статус кроме `Separated`/`Contact` обнуляет результат (`:L125-L127`); переполнение выходного буфера - `Overflow` (`:L128-L130`).

!!! info "Вывод"
    `physicWorld.cpp` не вызывает `collectManifolds`, а повторяет тот же цикл вручную (`src/engine/physicsModule/physicWorld.cpp:L517-L533`). `collectManifolds` - автономный эквивалент для тестов и внешнего кода; два цикла нужно держать согласованными вручную.

## 5. Алгоритмы

### 5.1 Закрытые формы

**Sphere-sphere** (`collision3d.cpp:L76-L86`): контакт при `|d| < ra + rb`, нормаль `d/|d|` (при совпадении центров запасная `(-1,0,0)`), точка - середина между центрами, глубина `ra + rb - |d|`.

**Box-sphere** (`:L87-L114`): центр сферы переводится в локальную систему коробки и зажимается в `[-h, h]`; расстояние до зажатой точки - зазор. Если центр внутри коробки (`length < 1e-6`), выбирается ось минимального зазора до грани, и глубина `r + gap`.

### 5.2 Box-box: SAT по 15 осям

!!! abstract "Теория"
    Separating Axis Theorem: два выпуклых тела не пересекаются тогда и только тогда, когда существует ось, на которую их проекции не перекрываются. Для двух OBB достаточно проверить 15 осей: 3 нормали граней A, 3 нормали граней B и 9 векторных произведений рёбер \( a_i \times b_j \) (Gottschalk, Lin, Manocha, "OBBTree", SIGGRAPH 1996; Ericson, "Real-Time Collision Detection", §4.4.1).

Для оси \( n \) (единичной) глубина перекрытия:

\[ d(n) = r_A(n) + r_B(n) - |\,(c_B - c_A)\cdot n\,|, \quad r(n)=\sum_{k} h_k\,|n\cdot u_k| \]

где \( c_A, c_B \) - центры, \( u_k \) - оси коробки, \( h_k \) - её полуразмеры. Реализация (`src/engine/collisionModule/collision3d.cpp:L140-L213`):

- лямбда `test` пропускает почти вырожденные оси (`|axis|^2 < 1e-4` для рёберных произведений параллельных рёбер, `:L146-L149`), нормализует, считает `penetration`; `< 0` - ранний выход "Separated" (`:L152-L154`); побеждает ось с минимальной глубиной (`:L155-L159`);
- грани проверяются первыми (`:L162-L171`), индекс победителя сохраняется как `bestFace` (`:L172`), затем 9 рёберных осей (`:L173-L179`). Поскольку сравнение строгое `<`, при равенстве побеждает ось, проверенная раньше, то есть грань;
- точка контакта: если победила грань A (индекс < 3) - вершина B с наибольшим заглублением против нормали (`vertex(b, -normal)`); грань B - вершина A; ребро-ребро - ближайшая точка между двумя рёбрами через `edgeContact` (`:L128-L139`, `:L190-L207`).

Результат - **одна** точка на пару (`out.count = 1`, `:L210-L211`). Для устойчивой стопки коробок один контакт на манифолд даёт меньше стабильности, чем 4 точки; поэтому box-box, вероятно, опирается на подстеппинг и итерации решателя (вывод, не измерение).

### 5.3 Convex-convex: SAT + reference/incident clipping

Функция `collideConvex` (`src/engine/collisionModule/convexCollision.cpp:L120-L293`) работает для Convex-Convex, Convex-Box и Box-Box при обходе через неё (но Box-Box в `collide` идёт мимо, см. таблицу выше).

1. **Compound не принимается**: возвращает `false` и обнуляет выход (`:L121-L124`).
2. **Сфера против hull** - через `convexSegmentSeparation` с вырожденным отрезком (точка), см. 5.4 (`:L125-L138`). Нормаль направляется от `a` к `b`, поэтому при сфере-первой инвертируется (`:L134`).
3. **Box -> hull**: `boxHull(halfSize)` каждый вызов строит 8 вершин, 12 треугольников и прогоняет `buildConvexPolyhedron` (`:L23-L29`, `:L139-L140`).
4. **Оси**: нормали всех граней A (owner 0), всех граней B (owner 1), затем все пары рёбер `A x B` (owner 2) (`:L189-L206`). Лямбда `test` (`:L149-L188`):
    - отбрасывает оси длины `< 1e-6`, нормализует;
    - дедуплицирует почти параллельные оси (`|dot| > 1 - 1e-6`) линейным поиском по `testedAxes` (`:L155-L158`);
    - проецирует вершины обоих hull (`:L163-L172`), `positive = amax - bmin`, `negative = bmax - amin`; если любой `< -1e-6` - разделяющая ось найдена, `return false`;
    - глубина `overlap = min(positive, negative)`; ось принимается, если `overlap < depth - (owner == 2 ? 1e-5 : 0)` (`:L178-L186`). Комментарий в коде: "Prefer face manifolds for almost equal axes". Для рёберной оси требуется выигрыш не менее `1e-5`, чтобы не переключаться на нестабильный edge-контакт.
5. **Edge-edge победа** (`reference == 2`, `:L208-L237`): из рёбер, параллельных победившему, выбирается рёбро A с максимальной и B с минимальной опорой по нормали, затем `closestSegments` даёт точку - одна точка контакта с `depth`.
6. **Face победа** (`:L238-L292`):
    - reference-грань - у reference-тела грань, наиболее сонаправленная с `outward`; incident-грань - у другого тела наиболее противоположная (`:L243-L246`);
    - полигон incident-грани клиппируется Sutherland-Hodgman по боковым плоскостям reference-грани (`:L251-L273`, фрагмент ниже);
    - остаются точки не выше reference-плоскости (`penetration >= -1e-5`), каждая сдвигается на половину глубины вдоль `outward` (`:L274-L281`);
    - `reduceContacts` оставляет до 4 точек.
7. **Fallback** (`:L283-L291`): если clipping опустошил полигон, выдаётся один контакт между опорными вершинами - "не превращать доказанное перекрытие в разделение".

`src/engine/collisionModule/convexCollision.cpp:L259-L271`:

```cpp
		std::vector<Vec3> clipped {};
		for (size_t vertex = 0; vertex < polygon.size(); ++vertex) {
			auto from = polygon[vertex];
			auto to = polygon[(vertex + 1) % polygon.size()];
			float fd = inward.dot(from - p);
			float td = inward.dot(to - p);
			if (fd >= -1e-6f) {
				clipped.push_back(from);
			}
			if ((fd < 0 && td > 0) || (fd > 0 && td < 0)) {
				clipped.push_back(from + (to - from) * (fd / (fd - td)));
			}
		}
```

Это один шаг Sutherland-Hodgman: signed-расстояние `fd`/`td` до плоскости, вершина сохраняется, если лежит внутри, пересечение вставляется при смене знака. Тот же алгоритм используется в 2D (`collision2d.cpp:L29-L50`) и при нарезке сетки плоскостью (`planeSlicer.cpp:L115-L135`, см. [destruction](destruction.md)).

**`reduceContacts`** (`:L33-L59`): первой берётся самая глубокая точка, затем в цикле добавляется точка, наиболее удалённая от уже выбранных (farthest-point sampling), пока их меньше 4 и расстояние^2 не меньше `1e-12`. Цель - максимальная площадь опоры при 4 точках.

!!! abstract "Теория"
    Схема "reference face / incident face + clipping + reduction to 4 points" описана в Gregorius, "The Separating Axis Test between Convex Polyhedra", GDC 2013, и Catto, "Contact Manifolds", GDC 2007.

### 5.4 `convexSegmentSeparation`

`SegmentSeparation convexSegmentSeparation(hull, start, end, radius)` (`src/engine/collisionModule/convexCollision.cpp:L62-L118`) - расстояние (со знаком) между отрезком и выпуклым телом, минус `radius`. Это "capsule = segment + radius"; сфера - вырожденный отрезок.

1. **Пересекается ли отрезок с телом**: параметрический клиппинг отрезка полупространствами всех граней (Cyrus-Beck): диапазон `[lower, upper]` сужается, при пустом диапазоне `intersects = false` (`:L74-L91`).
2. **Внутри**: зазор - максимум по граням из `min(n.start, n.end) - offset - radius` (отрицательный, глубина по ближайшей грани), точка - проекция середины отрезка на эту грань (`:L92-L104`).
3. **Снаружи**: перебор всех треугольников: ближайшая точка для обоих концов (`closestTrianglePoint`) и для каждой из трёх рёбер - ближайшая пара отрезок-отрезок `closestSegments` (`:L105-L115`); стоимость \( O(T) \) на вызов.

Используется контактами сферы (`:L129-L130`), выбором целевой части для разреза в `DestructibleInstance::bind` (`src/engine/destructionModule/destructibleInstance.cpp:L204`), `radialDamage` (`src/engine/coreModule/ecs/systems/destructionSystem.cpp:L622`) и запросами персонажа `sweep`/`overlaps` (`src/engine/physicsModule/characterQueries.cpp:L13`).

## 6. Hull cooking и closed surface

### 6.1 `cookClosedSurfaceMesh`

`src/engine/collisionModule/closedSurfaceMesh.cpp:L69-L187`. Шаги и проверки (каждая бросает `invalid_argument`):

| Шаг | Строки | Условие отказа |
|---|---|---|
| Размеры | `:L70-L73` | `epsilon<=0`, вершин `>16384`, индексов `>24576` (то есть `>8192` треугольников), `<12` индексов, не кратно 3 |
| Weld вершин | `:L76-L86` | нефинитная позиция; слияние в радиусе `epsilon`, линейный поиск - \( O(V^2) \) |
| Вырожденный треугольник | `:L119-L125` | нефинитная нормаль или `|n| <= eps^2` |
| Рёбра | `:L157-L161` | каждое ребро ровно 2 раза с противоположной ориентацией (`orientation == 0`) |
| Связность | `:L19-L37` | несколько оболочек (DFS по соседям треугольников) |
| Bow-tie | `:L39-L65` | вершина с несвязным веером треугольников |
| Объём | `:L163-L165` | `volume <= eps^3` (отрицательный - нормали внутрь) |

Замечание из заголовка (`src/engine/collisionModule/closedSurfaceMesh.h:L8-L11`): самопересечения **не** проверяются; массовые свойства корректны только для несамопересекающегося тела. Проверку пересечений делает уже слой concave destruction ([destruction-concave](destruction-concave.md)).

**Массовые свойства** (`:L90-L172`). С опорной точкой \( r \) около центроида вершин (снижает потерю точности, `:L92-L110`) для каждого треугольника \( (a,b,c) \) со смещёнными вершинами считается знаковый объём тетраэдра с началом \( r \):

\[ V_T = \frac{a\cdot(b\times c)}{6}, \qquad V=\sum_T V_T \]

Первый момент \( \sum V_T \,(a+b+c)/4 \) даёт центр масс, второй момент (интеграл \( x_i x_j \) по тетраэдру):

\[ \int_T x_i x_j\,dV = \frac{V_T}{20}\Big( S_i S_j + a_i a_j + b_i b_j + c_i c_j \Big), \quad S = a+b+c \]

Здесь \( i,j \in \{x,y,z\} \). Ковариация \( C_{ij} = M_{ij}/V - \mu_i\mu_j \), тензор инерции на единицу массы \( I = \mathrm{tr}(C)\,E - C \) (`:L166-L175`). Всё накапливается в `double` (`:L90-L91`).

`src/engine/collisionModule/closedSurfaceMesh.cpp:L145-L147`:

```cpp
		const double volume = double(a.x) * (double(b.y) * c.z - double(b.z) * c.y) / 6 + double(a.y) * (double(b.z) * c.x - double(b.x) * c.z) / 6
			+ double(a.z) * (double(b.x) * c.y - double(b.y) * c.x) / 6;
		mesh.volume += volume;
```

!!! abstract "Теория"
    Интегрирование масс-свойств многогранника по знаковым тетраэдрам: Eberly, "Polyhedral Mass Properties (Revisited)", Geometric Tools, 2002; Mirtich, "Fast and Accurate Computation of Polyhedral Mass Properties", JGT 1996.

### 6.2 `buildConvexPolyhedron`

`src/engine/collisionModule/convexPolyhedron.cpp:L10-L107`:

1. Вызывает `cookClosedSurfaceMesh` и забирает вершины, треугольники, объём, COM, инерцию (`:L11-L17`).
2. Каждый треугольник присваивается существующей грани, если нормаль совпадает (`dot > 1 - 1e-4`) и все три вершины лежат в плоскости грани с допуском `4*eps*max(1, condition)` (`:L36-L45`). Иначе создаётся новая грань. Плоскость грани обновляется по треугольнику наибольшей площади - тонкие треугольники плохо оценивают плоскость (`:L51-L57`).
3. Рёбра: ребро, у которого два использования приходятся на **разные** грани, попадает в `edges` (`:L58-L66`). Внутренние рёбра триангуляции грани отбрасываются.
4. **Проверка выпуклости**: если любая вершина дальше плоскости грани на `4*eps` - `"nonconvex or inward-wound surface"` (`:L70-L75`).
5. Контур грани: вершины рёбер, лежащие в плоскости (допуск `2*eps`), сортируются по `atan2` вокруг центроида в базисе грани (`:L79-L104`).

Возвращается `shared_ptr<const ConvexPolyhedron>` - иммутабельный объект, который безопасно делят листья compound и несколько тел.

!!! info "Вывод"
    Выпуклость проверяется только по вершинам относительно плоскостей граней, а не по топологии. Для фрактуры дополнительные лимиты (512 вершин, 64 плоскости, 256 рёбер) накладываются снаружи (`src/engine/destructionModule/planeSlicer.cpp:L68-L70`, `src/engine/destructionModule/concaveDestruction.cpp:L690-L692`).

## 7. Двумерная коллизия

`collision2d.cpp` реализует тот же интерфейс для `Shape2D::Kind::{Circle, Polygon}` (`src/engine/collisionModule/collision2d.h:L54-L64`); таблица обработчиков 2x2 (`:L100`), `setHandler` как в 3D (`src/engine/collisionModule/collision2d.cpp:L209-L214`).

- **Валидация полигона** (`:L69-L98`): 3..64 вершин, CCW, строгая выпуклость - каждая вершина строго внутри каждого ориентированного ребра, \( O(n^2) \) (`:L86-L90`; это отсекает и звёздчатые полигоны), центр масс должен лежать в начале координат с допуском `1e-3` (`:L91-L93`).
- **`detect`** (`:L125-L208`): circle-circle - аналитически (`d > r` - нет контакта; касание считается контактом). Иначе SAT по нормалям рёбер обоих полигонов плюс, для круга, ось "центр круга -> ближайшая вершина" (`:L148-L156`). Глубина - `min(forward, backward)` на каждой оси (`:L166-L171`).
- **Polygon-polygon**: `intersection` (Sutherland-Hodgman, `:L29-L50`) даёт патч пересечения; из него берутся две крайние по тангенту точки, проецируются на общую плоскость контакта посередине между поверхностями (`:L191-L205`).
- **Circle-polygon**: одна точка - ближайшая к центру на периметре (`:L175-L190`).
- Инерция полигона вычисляется аналитически (`:L99-L110`).

Решатель 2D описан в [physics2d](physics2d.md).

## 8. Ограничения и типичные ошибки

- **Один контакт у box-box** против до 4 у convex-convex: поведение стопок различается в зависимости от того, как задана коробка (Box или Convex).
- **`boxHull` на каждый вызов** `collideConvex` с коробкой (`src/engine/collisionModule/convexCollision.cpp:L139-L140`): выделение памяти + полный cook (weld \( O(V^2) \), `std::map` рёбер) на каждую пару. Это горячий путь для пар Box-Convex; для Box-Box в таблице используется `boxBox` без аллокаций.
- **Рёберные оси квадратичны**: \( |E_A|\cdot|E_B| \) произведений, затем линейная дедупликация по `testedAxes` - ещё до \( O(n^2) \) по числу принятых осей, и каждая ось проецирует все вершины обоих тел. Для hull с сотнями рёбер пара становится дорогой.
- **Compound не обрабатывается `DefaultNarrowPhase3D`** (`Unsupported`); кастомная реализация `INarrowPhase3D` не должна на это полагаться и обязана позволять вызывающему делать обход по листьям.
- **`setHandler` не зеркальна** и допускает только виды 0..2.
- **Convex-тело должно быть центрировано в COM**: `createBody` требует `polyhedron->center.magnitude() < 1e-3` (`src/engine/physicsModule/physicWorld.cpp:L213-L215`); динамический compound требует явный тензор инерции (`:L216-L217`).
- **Лимиты cooker**: `8192` треугольников, `16384` вершин; фрактура дополнительно `512/64/256`.
- **Нет самопересечений в проверке cooker** - ответственность вызывающего.

!!! bug "Подозрение"
    `src/engine/collisionModule/convexCollision.cpp:L215`: выбор рёбер, параллельных победившему, использует порог `cross.squareMagnitude() < 1e-8` на ненормализованных векторах. При очень длинных или очень коротких рёбрах (масштаб модели) порог не масштабируется. Наблюдение по коду; воспроизведение не выполнялось.

## 9. Связанные уроки курса

- [SAT и построение контактов](../../course/c6-simulation/sat-contacts.md)
- [Разрешение контактов](../../course/c6-simulation/contact-resolution.md)
- [Фрактура](../../course/c6-simulation/fracture.md) - использует cooker и slicing
