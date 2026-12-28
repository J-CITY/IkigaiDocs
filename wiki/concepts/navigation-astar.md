---
type: concept
title: A* и маршруты NavMesh и VoxelGrid
tags: [gameplay]
created: 2026-12-26
updated: 2026-12-26
sources: []
verified_at: ebeca4c9
---

# A* и навигация

Связано с [[behavior-tree]] и [[observer-aborts]]. Урок `handbook/course/c7-gameplay/navigation.md`.

## Факты

- `PathQuery` возвращает необязательный список точек. `revision()` позволяет обнаружить изменение среды. `volumetric()` отличает полёт. `src/engine/aiModule/behaviorTree/behaviorTree.h:L44-L54`.
- Общий `DETAIL::astar` хранит стоимость и родителя для каждого плотного ID. Сначала извлекается минимальное \(g+h\), при равенстве максимальное \(g\), затем минимальный ID. Устаревшие записи пропускаются. `src/engine/aiModule/navigation/astar.h:L10-L50`.
- `NavMesh` отсекает слишком крутые треугольники и вырезает препятствия с запасом под форму агента. Портал требует общего участка ребра в XYZ. `src/engine/aiModule/navigation/navMesh.cpp:L111-L143`, `src/engine/aiModule/navigation/navMesh.cpp:L213-L238`, `src/engine/aiModule/navigation/navMesh.cpp:L246-L296`.
- Цена перехода равна сумме расстояний от центров граней до середины портала. Эвристика измеряет расстояние до центра целевой грани. Путь сокращается проверкой пересечений с последовательностью порталов. `src/engine/aiModule/navigation/navMesh.cpp:L144-L161`, `src/engine/aiModule/navigation/navMesh.cpp:L298-L339`.
- `VoxelGrid` сначала проверяет прямой отрезок, затем рассматривает шесть соседей по осям. Старт и цель используют точные координаты. Промежуточные точки сокращаются при свободном отрезке. `src/engine/aiModule/navigation/voxelGrid.cpp:L38-L115`.
- `PathFollower` обновляет маршрут при изменении запроса, ревизии или существенном смещении цели. Неудачная попытка сохраняется до изменения входов. `src/engine/aiModule/steering.cpp:L41-L62`.
- `GridPathQuery` использует отдельный A* с манхэттенской эвристикой по XZ. Этот совместимый запрос не учитывает препятствия. `src/engine/aiModule/navigation/pathQuery.cpp:L52-L109`.

## Вывод

Стоимость на графе задаёт выбор коридора. После сокращения длина ломаной может уменьшиться. Перестройка графа при движении препятствий способна вызвать повторный поиск сразу у нескольких агентов.

## Теория

P. E. Hart, N. J. Nilsson, B. Raphael, *A Formal Basis for the Heuristic Determination of Minimum Cost Paths*, IEEE Transactions on Systems Science and Cybernetics, 1968. Для согласованной эвристики оценка оставшегося пути не превышает стоимости следующего ребра плюс оценка для его конца.
