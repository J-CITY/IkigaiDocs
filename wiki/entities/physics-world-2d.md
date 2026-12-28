---
type: entity
title: World2D (2D физика)
tags: [simulation, experimental]
created: 2026-11-08
updated: 2026-11-24
sources: [raw/research/08-physics-destruction-animation-particles.md]
verified_at: c5ac025c
---

# World2D (2D физика)

Перепроверено по коду на c5ac025c (первый черновик - 10bd289). Подробная страница: `handbook/engine/simulation/physics2d.md`. 3D аналог: [[physics-world-3d]]; общая математика частиц: [[xpbd-constraints]].

У динамических тел `Interpolate` включает отдельную позу для отрисовки (`src/engine/coreModule/ecs/systems/physics2dSystem.cpp:L136-L160`). По умолчанию флаг выключен. На паузе система берёт конечную позу. [Расчёт промежуточной позиции](../../handbook/course/c1-architecture/game-loop.md).

## Факты

- `USE_PHYSICS_2D` по умолчанию OFF (описание «educational»): `cmake/Physics2D.cmake:6`. Ядро - библиотека `ikigai_physics2d` (`cmake/Physics2D.cmake:49-68`); при OFF компоненты, система и их generated-файлы исключаются из приложения (`cmake/Physics2D.cmake:9-47`); сцена с 2D компонентами отвергается: `src/engine/sceneModule/sceneObjectDescriptor.cpp:78-82` (прежний `physics2dModule/features.h` удалён).
- `PHYSICS2D::World`: `src/engine/physics2dModule/physics2d.h:127-207`; заголовок без ECS/рендера (`:3`). Хранилище - `std::map` (`:196-199`).
- `Settings`: `substeps=2`, `velocityIterations=8`, `positionIterations=4`, `particleIterations=5`, `contactSlop=0.003`, сон 0.03/0.03/0.6 с: `physics2d.h:114-120`.
- `step`: на подшаг - интегрирование (полунеявный Эйлер, `v *= 1/(1+c h)`), `findContacts`, `velocityIterations` x (`solveJoints`, `solveContacts`), `positionIterations` x (повторный `detect` + сдвиг `0.5*max(0,pen-slop)/Σinv`, позиционные шарниры), `stepParticles`, `updateSleeping`: `src/engine/physics2dModule/world2d.cpp:384-454`.
- Контакты: sequential impulses с накопленным и зажатым нормальным импульсом и кулоновским конусом, без warm starting: `world2d.cpp:247-287`. Отскок только при закрытии > 1 м/с: `:240-243`.
- Шарниры: Distance (bias `0.1 err/dt`, ошибка зажата ±0.2) и Revolute (эффективная масса 2x2): `world2d.cpp:288-335`.
- Сон по островам динамических тел; статика - не вершина графа: `world2d.cpp:336-383`. `wake` не идёт сквозь статику: `:128-172`.
- Частицы: общие `solveDistance/multiplier` (`src/engine/physicsCommon/constraints.h:12-32`); ограничение площади по граничному контуру; PBF с 2D-нормированным poly6; legacy `stiffness` при `compliance < 0`: `src/engine/physics2dModule/particles.cpp:24-35`, `:182-214`.
- ECS: lease по подписи, шаг при `!paused || singleStep`, write-back x,y и вращения вокруг Z: `src/engine/coreModule/ecs/systems/physics2dSystem.cpp:310-319`.
- Порядок в приложении: `stepPhysics3D`, затем `stepPhysics2D`: `src/engine/coreModule/core/app.cpp:204-228`, `src/engine/sceneModule/scene.cpp:201-215`; `stepPhysics2D` запускает стадию `Physics2D` с узлом `Physics2D.Step` (`src/engine/sceneModule/scene.cpp:105-108`, `src/engine/coreModule/ecs/sceneSimulationHost.cpp:220-224`); мир создаётся лениво в `EngineSceneSimulation::physics2d` (`:277-283`).
- Окно «2D Physics» вынесено из `Physics2DSystem` (метод `drawDebug` удалён) в `src/engine/editorModule/physicsDebugWindow.cpp:62-119`, через `SceneSimulation::physics2dDebug()` (`src/engine/coreModule/ecs/sceneSimulationHost.cpp:285-290`).
- PBF в 2D: искусственное давление `antiClump` и зажим сдвига `h/4` (`src/engine/physics2dModule/particles.cpp:L262-L274`); `createFluid` отвергает жидкость с иными `smoothingRadius/particleMass/restDensity/viscosity/relaxation` (`:L69-L74`).
- Нет бюджета контактов и отката тика (в отличие от 3D).

## История изменений

- Ядро (`world2d.cpp`, `particles.cpp`, `physics2d.h`) с черновика не менялось: `step 384-454`, `findContacts 205-246`, SI `247-287`, joints `288-335`, комментарий Jacobi `src/engine/physics2dModule/particles.cpp:260` подтверждены.
- Изменилось окружение: проверка фич, стадии планировщика ECS, вынос ImGui-панели, сборка библиотекой. `physics2dSystem.cpp` стал короче на 63 строки (нет `drawDebug`), номера строк сдвинулись на -3..-4.
- c5ac025c: из `cmake/Physics2D.cmake` убраны опция тестов и хвостовой include (номера строк библиотеки сместились), `sceneSimulationHost.cpp` вырос (регистрация 2D на `L220-L224`).
- Прежнее наблюдение остаётся верным: интегрирование идёт до поиска контактов, позиционная фаза заново вызывает narrowphase (`world2d.cpp:434-435`), без warm starting (`:219`).

## Открытые вопросы

- Покрытие тестами: опция `IKIGAI_PHYSICS_2D_TESTS` удалена; тесты лежат в `testModule/unit/physics2d/main.cpp` (тела, `collide`, импульс, Distance-шарнир; `testModule/CMakeLists.txt:L136-L137`). Revolute, сон и частицы не покрыты.
- Write-back перезаписывает полный кватернион вращения `(0,0,sin,cos)` - намерение для объектов с наклоном не выяснено (`src/engine/coreModule/ecs/systems/physics2dSystem.cpp:318`).
