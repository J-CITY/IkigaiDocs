---
type: concept
title: XPBD-ограничения (частицы 2D/3D)
tags: [simulation]
created: 2026-11-08
updated: 2026-11-23
sources: [raw/research/08-physics-destruction-animation-particles.md]
verified_at: c5ac025c
---

# XPBD-ограничения

Extended Position-Based Dynamics: Macklin, Müller, Chentanez, «XPBD: Position-Based Simulation of Compliant Constrained Dynamics» (MIG 2016). Используется для soft, cloth и (в PBF-варианте) fluid в [[physics-world-3d]] и [[physics-world-2d]].

## Математика (как в коде)

Для ограничения \(C\) с податливостью \(\alpha_0\) (compliance), \(\alpha = \alpha_0/\Delta t^2\) и взвешенным градиентом \(w = \sum_i w_i |\nabla_i C|^2\):

\[
\Delta\lambda = \frac{-C - \alpha\lambda}{w + \alpha},\qquad \lambda \leftarrow \lambda + \Delta\lambda,\qquad \Delta x_i = w_i \nabla_i C\,\Delta\lambda
\]

где \(w_i\) - обратная масса частицы \(i\), \(\Delta t\) - длительность подшага.

## Реализация

- `multiplier` и `solveDistance` (общие для 2D и 3D): `src/engine/physicsCommon/constraints.h:12-32`. Для `w < 1e-12` возвращается 0.
- 3D: лямбды обнуляются в начале подшага (`src/engine/physicsModule/particles.cpp:293-295`); distance-связи с `compliance = связь + тело` (`:369-374`); тетраэдральный объём, градиенты через векторные произведения /6 (`:375-391`).
- Шаг частиц: ветер на ткань по треугольникам (`:296-320`) -> предсказание (`:321-338`) -> `particleIterations` итераций ограничений и контактов -> скорость `(x - prev)/h` (`:660-670`).
- Жидкость - PBF (Macklin, Müller, «Position Based Fluids», SIGGRAPH 2013): poly6 `315/(64πh⁹)` и его градиент (`:76-83`), `λ = -max(0, ρ/ρ0 - 1)/(Σ|∇C|² + relaxation)` (`:421`), Jacobi-обновление позиций (`:423-435`), XSPH-вязкость (`:671-693`).
- 2D: тот же `solveDistance`; ограничение площади по контуру; poly6 нормирован для диска (`src/engine/physics2dModule/particles.cpp:24-35`); legacy-ветка `stiffness` при `compliance < 0` с пересчётом `1-(1-s)^(1/iters)` (`:182-200`).
- Привязки частиц к телам и проекция частиц на твёрдые тела - только 3D (`physicsModule/particles.cpp:641-658`).

## История изменений

- Перепроверено на 3d53a5a6: `physicsModule/particles.cpp`, `physics2dModule/particles.cpp`, `physicsCommon/constraints.h` не менялись; строки подтверждены (`lambdas` PBF `src/engine/physicsModule/particles.cpp:421`, ветер `:310`, жидкость первой `:394`). Удалён лишь прототип ткани `physicsModule/cloth/*` (коммит 2415b934): живая ткань - XPBD в `particles.cpp` (`createCloth`).

### Поправки к исходному отчёту (остаются верными)

- Градиент жидкости - градиент poly6, не spiky (`src/engine/physicsModule/particles.cpp:80-83`).
- Вычисление ветра использует единичную массу в `evaluate(center, velocity, 1, ...)` (`:310`).

## Открытые вопросы

- Жидкости: параметры берутся у первой (`:394`, `:672`), но `createFluid` не допускает жидкости с разными параметрами (`src/engine/physicsModule/particles.cpp:L170-L174`), так что подмены нет. В 3D PBF нет анти-кластерного члена и клэмпа смещения `h/4`, которые есть в 2D (`src/engine/physics2dModule/particles.cpp:L262-L274`). Ветер на ткань идёт вдоль потока, не нормали (`src/engine/physicsModule/particles.cpp:L297-L319`).
- Уравнивание порядка обхода (Gauss-Seidel для связей, Jacobi для плотности) на сходимость не измерялось.
- Уроки: `handbook/course/c6-simulation/xpbd.md`, `pbf-fluids.md`.
