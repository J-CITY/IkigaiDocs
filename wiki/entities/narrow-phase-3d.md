---
type: entity
title: Narrow phase 3D (collisionModule)
tags: [simulation]
created: 2026-11-08
updated: 2026-11-23
sources: [raw/research/08-physics-destruction-animation-particles.md]
verified_at: c5ac025c
---

# Narrow phase 3D

Подробная страница: `handbook/engine/simulation/collision.md`. Алгоритм: [[convex-sat-clipping]].

## Факты

- Сборка: библиотеки `ikigai_collision2d/3d` над интерфейсной целью `ikigai_spatial` -> `ikigai_math` (`cmake/Collision.cmake:3-30`); манифест `cmake/modules/collisionModule.cmake:3-17`; приложение исключает эти `.cpp` (`cmake/Physics3D.cmake:50-56`).

- Виды форм: `Sphere, Box, Convex, Compound`: `src/engine/collisionModule/collision3d.h:L14-L25`. Compound - до 32 листьев: `src/engine/collisionModule/compoundCollider.h:L18`.
- `Status { Separated, Contact, Unsupported, Overflow }`: `src/engine/collisionModule/status.h:L3`.
- Стратегия инжектируется: `CollisionPipeline<N,...>` держит `broadPhase`, `narrowPhase`, `neighbors` (`unique_ptr`), `validate()` бросает при null: `src/engine/physicsCommon/collisionPipeline.h:L5-L15`; alias 3D: `src/engine/physicsModule/collisionPipeline.h:L9-L14`.
- `DefaultNarrowPhase3D::collide`: вид > 2 (Compound) -> `Unsupported`; затем пользовательский handler по индексу `a*3+b`; затем Convex -> `collideConvex`, sphere-sphere, box-box, box-sphere (с swap и инверсией нормали): `src/engine/collisionModule/collision3d.cpp:L224-L252`.
- `setHandler(a, b, handler)` принимает только виды 0..2 и не зеркалится на `(b, a)`: `src/engine/collisionModule/collision3d.cpp:L216-L222`.
- Box-box: SAT по 15 осям, одна точка контакта: `src/engine/collisionModule/collision3d.cpp:L140-L213`.
- Convex-convex: SAT по граням A, граням B и парам рёбер, дедупликация почти параллельных осей, предпочтение граней (рёберная ось должна выиграть на `1e-5`): `src/engine/collisionModule/convexCollision.cpp:L149-L206`.
- `boxHull` строит и варит полиэдр на каждый вызов `collideConvex` с коробкой: `src/engine/collisionModule/convexCollision.cpp:L23-L29`, `:L139-L140`.
- `convexSegmentSeparation` (Cyrus-Beck внутри + перебор треугольников/рёбер снаружи): `src/engine/collisionModule/convexCollision.cpp:L62-L118`.
- Compound: `compoundLeafView` композирует позы; `collectManifolds` обходит пары листьев с AABB-отсечением: `src/engine/collisionModule/compoundCollider.cpp:L85-L135`. Мир повторяет цикл вручную: `src/engine/physicsModule/physicWorld.cpp:L517-L533`.
- `cookClosedSurfaceMesh`: weld O(V^2), манифольдность рёбер, связность, bow-tie, объём; лимит 8192 треугольников / 16384 вершин; масс-свойства по знаковым тетраэдрам в `double`: `src/engine/collisionModule/closedSurfaceMesh.cpp:L69-L187`.
- `buildConvexPolyhedron`: группировка копланарных треугольников в грани, проверка выпуклости по вершинам (допуск `4*eps`), контур грани по `atan2`: `src/engine/collisionModule/convexPolyhedron.cpp:L10-L107`.
- 2D: `Shape2D` Circle/Polygon (3..64 вершин, строгая выпуклость, центр масс в нуле), SAT + Sutherland-Hodgman, до 2 точек: `src/engine/collisionModule/collision2d.cpp:L69-L98`, `:L125-L208`.

## История изменений

- Исходники `collisionModule/*` с черновика не менялись, все цитаты подтверждены (`collide` `collision3d.cpp:L224-L252`, `setHandler` `:L216-L222`, `boxBox` `:L140-L213`, cook `closedSurfaceMesh.cpp:L69-L187`, `buildConvexPolyhedron` `convexPolyhedron.cpp:L10-L107`).
- Изменилась только сборка (прямые include-пути serdepp/json/nameof/magic_enum убраны, зависимости идут через `ikigai_math`: `cmake/Collision.cmake:3`, `:10`).
- Прежнее остаётся верным: handler не зеркалится на `(b, a)`; compound -> `Unsupported` (`:L228-L230`).

## Открытые вопросы

- Как мир упорядочивает пару перед `collide` (влияет на достаточность одной регистрации `setHandler`) - не прослежено.
- Подтверждено: `convexSegmentSeparation` используют запросы персонажа (`src/engine/physicsModule/characterQueries.cpp:13`), `radialDamage` (`src/engine/coreModule/ecs/systems/destructionSystem.cpp:622`) и `DestructibleInstance::bind` (`src/engine/destructionModule/destructibleInstance.cpp:204`).
