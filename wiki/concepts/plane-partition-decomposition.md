---
type: concept
title: Выпуклая декомпозиция плоскостями поверхности
tags: [simulation, experimental]
created: 2026-11-08
updated: 2026-11-23
sources: [raw/research/08-physics-destruction-animation-particles.md]
verified_at: c5ac025c
---

# Plane-partition convex decomposition

Реализация в [[destruction-runtime]]; страница `handbook/engine/simulation/destruction-concave.md`. Не V-HACD и не CoACD: разбиение точное, по плоскостям треугольников самой оболочки.

## Факты (код)

- `cookConcaveMesh`: cook замкнутой поверхности, `validateNoIntersections`, бюджет `maximumConvexChildren * 8`, затем `decompose`: `src/engine/destructionModule/concaveDestruction.cpp:L1012-L1028`.
- `decompose`: сначала попытка принять поверхность как одну выпуклую ячейку (`cookCell`); при `invalid_argument` ищется плоскость: `src/engine/destructionModule/concaveDestruction.cpp:L695-L763`.
- Кандидаты - плоскости треугольников, разделяющие вершины глубже `4*eps`, без дубликатов, отсортированы по балансу `min(-dmin, dmax)`: `src/engine/destructionModule/concaveDestruction.cpp:L640-L675`.
- Не более 16 кандидатов на узел: `src/engine/destructionModule/concaveDestruction.cpp:L717-L718`; откат `children`/счётчиков при ошибке: `:L754-L760`.
- Объём детей обязан совпасть с родителем: допуск `max(5e-5*V, 4*eps*cbrt(V)^2)`: `src/engine/destructionModule/concaveDestruction.cpp:L614-L619`, `:L748-L752`.
- `splitSurface`: клиппинг треугольников + крышка из открытых рёбер; контуры, вложенность even-odd, earcut; потерянные коллинеарные вершины вставляются обратно: `src/engine/destructionModule/concaveDestruction.cpp:L190-L446`.
- `cookCell` ограничивает ячейку 512 вершин / 64 плоскости / 256 рёбер: `src/engine/destructionModule/concaveDestruction.cpp:L690-L692`.
- Ячейки становятся детьми `CompoundCollider3D`; масса и инерция - с цельной поверхности: `src/engine/destructionModule/fracturePreparation.cpp:L46-L59`.

## Теория

- BSP-разбиение: Thibault, Naylor, "Set Operations on Polyhedra Using Binary Space Partitioning Trees", SIGGRAPH 1987.
- Приближённые альтернативы: V-HACD (Mamou, Ghorbel, ICIP 2009), CoACD (Wei et al., SIGGRAPH 2022).

## История изменений

- Перепроверено на 3d53a5a6: `concaveDestruction.cpp` (1110 строк) изменён только типами (`Vertex` -> `FractureVertex`, `m_Weights` -> `boneWeights`) и include earcut: теперь `<mapbox/earcut.hpp>` (`concaveDestruction.cpp:L6`) через цель `ikigai_earcut` (`cmake/Physics3D.cmake:L16-L17`, `:L36`), а не `3rd/assimp/contrib`. Номера строк алгоритма не сдвинулись (`decompose :L695-L763`, `splitSurface :L371-L446`, `cookConcaveMesh :L1012-L1028`).

### Поправки к исходному отчёту (остаются верными)

- `decompose` занимает `:L695-L763` (отчёт: 676-763; `:L676-L694` - `cookCell`).
- `validateNoIntersections` - `:L583-L603` (отчёт: 550-605; `illegalContacts` - `:L550-L582`).
- Отчёт: "work budget 4x maximumTriangles, child cap 32" - в коде три бюджета: scratch `4*maximumTriangles` (`:L736`), агрегат треугольников ячеек (`:L704-L707`), число ячеек `maximumConvexChildren` (`:L698`).

## Открытые вопросы

- Для каких форм поиск разбиения завершается неудачей (лимит 16 кандидатов) - не исследовалось на реальных ассетах.
- Эффективность выбора по балансу против других эвристик - не измерялась.
