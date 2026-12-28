---
type: concept
title: SAT + reference/incident clipping для выпуклых тел
tags: [simulation]
created: 2026-11-08
updated: 2026-11-23
sources: [raw/research/08-physics-destruction-animation-particles.md]
verified_at: c5ac025c
---

# SAT + clipping (contact manifold)

Реализация: [[narrow-phase-3d]]. Урок: `handbook/course/c6-simulation/sat-contacts.md`.

## Идея

Выпуклые тела не пересекаются тогда и только тогда, когда есть разделяющая ось среди нормалей граней и векторных произведений пар рёбер. Минимальная глубина по осям даёт нормаль контакта; для граневого случая контактный патч получается клиппингом incident-грани по боковым плоскостям reference-грани и сокращением до 4 точек.

## Факты (код)

- Box-box: 15 осей (3+3 граней, 9 рёбер), одна точка: `src/engine/collisionModule/collision3d.cpp:L140-L213`.
- Convex-convex: `collideConvex`, оси = грани A + грани B + |Ea|x|Eb| рёбер: `src/engine/collisionModule/convexCollision.cpp:L189-L206`.
- Дедупликация осей линейным поиском (`|dot| > 1 - 1e-6`): `src/engine/collisionModule/convexCollision.cpp:L155-L158`.
- Рёберная ось выигрывает только при преимуществе `1e-5` (предпочтение граней): `src/engine/collisionModule/convexCollision.cpp:L180`.
- Edge-edge: опорные параллельные рёбра + `closestSegments`, одна точка: `src/engine/collisionModule/convexCollision.cpp:L208-L237`.
- Face: reference = грань, наиболее сонаправленная с нормалью; incident = наиболее противоположная: `src/engine/collisionModule/convexCollision.cpp:L243-L246`.
- Sutherland-Hodgman incident-полигона по боковым плоскостям reference: `src/engine/collisionModule/convexCollision.cpp:L251-L273`; точки ниже reference-плоскости сдвигаются на половину глубины: `:L274-L281`.
- `reduceContacts`: самая глубокая + farthest-point sampling до 4: `src/engine/collisionModule/convexCollision.cpp:L33-L59`.
- Fallback при пустом клиппинге - один контакт между опорными вершинами: `src/engine/collisionModule/convexCollision.cpp:L283-L291`.
- Тот же Sutherland-Hodgman в 2D (`src/engine/collisionModule/collision2d.cpp:L29-L50`) и при резе меша (`src/engine/destructionModule/planeSlicer.cpp:L115-L135`).

## Теория

- Gregorius, "The Separating Axis Test between Convex Polyhedra", GDC 2013.
- Catto, "Contact Manifolds", GDC 2007.
- Ericson, "Real-Time Collision Detection", §4.4 (OBB SAT).

## История изменений

- Перепроверено на 3d53a5a6: `collisionModule/*` не менялся, строки подтверждены. Sutherland-Hodgman в `planeSlicer.cpp:L115-L135` сохранён (вершина теперь `FractureVertex`). Порог `1e-8` (`convexCollision.cpp:L215`, `:L224`) без изменений: подозрение остаётся.

### Поправки к исходному отчёту (остаются верными)

- Строки отчёта `convexCollision.cpp:149-206`, `243-273`, `283-291` подтверждены; `boxHull` - `:L23-L29`.
- Box-box в отчёте: collision3d.cpp 208-281; фактически `:L140-L213`.

## Открытые вопросы

- Стоимость на больших hull (число рёберных пар) не измерялась.
- Подозрение: порог параллельности `1e-8` на ненормализованных рёбрах (`src/engine/collisionModule/convexCollision.cpp:L215`, `:L224`) не масштабируется с размером модели.
