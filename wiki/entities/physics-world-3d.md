---
type: entity
title: PhysicWorld (3D физика)
tags: [simulation, suspected-defect, open-question]
created: 2026-11-08
updated: 2026-11-23
sources: [raw/research/08-physics-destruction-animation-particles.md]
verified_at: c5ac025c
---

# PhysicWorld (3D)

Перепроверено по коду на 3d53a5a6 (первый черновик - 10bd289). Подробная страница: `handbook/engine/simulation/physics3d.md`. Концепты: [[millington-contact-resolver]], [[xpbd-constraints]]. 2D аналог: [[physics-world-2d]].

У динамических тел `Interpolate` включает отдельную позу для отрисовки (`src/engine/coreModule/ecs/systems/physics3dSystem.cpp:L234-L256`). По умолчанию флаг выключен. На паузе система берёт конечную позу. [Расчёт промежуточной позиции](../../handbook/course/c1-architecture/game-loop.md).

## Факты

- Собственное ядро, сторонних физ. библиотек нет. `USE_PHYSICS_3D` по умолчанию ON: `cmake/Physics3D.cmake:8`; ядро - статическая библиотека `ikigai_physics3d` (`cmake/Physics3D.cmake:10-45`), приложение исключает её `.cpp` (`:47-113`); при OFF сцена с 3D компонентами отвергается при чтении объекта: `validatePhysicsFeatures`, `src/engine/sceneModule/sceneObjectDescriptor.cpp:78-90` (прежний `physicsModule/features.h` удалён).
- Мир принадлежит сцене через `SceneSimulation`/`EngineSceneSimulation` (`src/engine/sceneModule/sceneSimulation.h:41-65`, `src/engine/coreModule/ecs/sceneSimulationHost.cpp:222-228`); фабрика `PhysicsFactories::physics3d` подменяет мир (`sceneSimulation.h:24-31`).
- `PhysicWorld` (псевдоним `World`): `src/engine/physicsModule/physicWorld.h:115-218`; хранилище `std::map<Id,...>` (`:197-208`).
- `Settings` по умолчанию: gravity (0,-9.81,0), `cellSize=2`, `substeps=2`, `velocityIterations=12`, `positionIterations=12`, `particleIterations=6`, `maximumContacts=1024`: `physicWorld.h:98-103`. Валидация в `step`: `src/engine/physicsModule/physicWorld.cpp:582-585`.
- Фиксированный шаг живёт в `App::update` (`src/engine/coreModule/core/app.cpp:204-228`; затем `Scene::simulateFixedStep`, `src/engine/sceneModule/scene.cpp:201-215`, и стадия `SystemPhase::Physics3D` с узлами `Destruction.BeforePhysics` -> `Ragdoll.BeforePhysics` -> `Physics3D.Step` -> `Ragdoll.AfterPhysics` -> `Destruction.AfterPhysics`: `src/engine/coreModule/ecs/sceneSimulationHost.cpp:165-191`), `step(dt)` не накапливает; `startFrame()` пуст (`physicWorld.h:187`).
- `advance`: накопители -> подшаги: силы полей, `integrate(h)`, без шарниров `solveRigid(h)`, с шарнирами warm start + `max(vel,pos)` итераций с `solveRigid(h,true)` в каждой; затем `stepParticles(h)`: `physicWorld.cpp:601-668`.
- Интегратор - полунеявный Эйлер, ориентация первым порядком + нормализация: `src/engine/physicsModule/body.cpp:60-115`.
- `solveRigid`: полный `refreshBroadPhase` каждый вызов (`physicWorld.cpp:302-308`), фильтры, compound-листья, `detect` с валидацией манифолда (`:165-184`), бюджет контактов (`:535-538`), `ImpactEvent` (`:557-576`).
- Контакты решает резолвер Миллингтона, позиции до скоростей: `src/engine/physicsModule/contacts.cpp:462-479`.
- Транзакционный тик: `TickCheckpoint` (`physicWorld.cpp:30-138`); откат только на `ContactBudgetExceeded` (`:595-598`); частицы сохраняются лишь при `substeps > 1` (`:75-100`).
- Шарниры Hinge/ConeTwist: warm start с затуханием 0.75 и окном ratio [0.5,2] (`src/engine/physicsModule/rigidJointSolver.cpp:50-57`), угловой bias `clamp(0.1 err/dt, -2, 2)` (`:91`), `turn` ограничен 0.2 рад (`:12-20`).
- Сон: EMA `motion` против `SLEEP_EPS=0.3` (`body.cpp:101-113`, `src/engine/mathModule/math.h:26`); `wake` обходит шарниры и контакты прошлого тика (`physicWorld.cpp:420-455`).
- Broadphase по умолчанию `GridIndex` (`src/engine/physicsCommon/collisionPipeline.h:5-15`).
- Запросы персонажа `sweep/overlaps` перебирают все тела без broadphase: `src/engine/physicsModule/characterQueries.cpp:127-148`.
- ECS: `synchronize` по JSON-подписи дескриптора (`src/engine/coreModule/ecs/systems/physics3dSystem.cpp:19-47`); `Physics3DLease` (`src/engine/coreModule/ecs/components/physics3dLease.h:7-32`); `ContactBudgetExceeded` -> `paused = true` (`src/engine/coreModule/ecs/systems/physics3dSystem.cpp:354-366`); write-back в `Transform` (`:369-388`).
- Отладочное окно «3D Physics» вынесено из `Physics3DSystem` в редактор: `src/engine/editorModule/physicsDebugWindow.cpp:19-58`, `:124-139`, данные через `SceneSimulation::physics3dDebug()` (`src/engine/coreModule/ecs/sceneSimulationHost.cpp:243-250`).
- Типизированный блок настроек сцены только для разрушения (`Destruction`): `src/engine/sceneModule/sceneManager.cpp:36-45`; `Settings` мира из файла сцены не читаются.
- Ветка жидкости берёт параметры первой жидкости (`src/engine/physicsModule/particles.cpp:394`, `:672`), но `createFluid` отвергает жидкость с другими `smoothingRadius`/`particleMass`/`restDensity`/`viscosity`/`relaxation`, так что в мире один материал: `src/engine/physicsModule/particles.cpp:L170-L174`.
- Ветер на ткань прикладывается вдоль относительного потока, а не нормали: `src/engine/physicsModule/particles.cpp:L297-L319`. В 3D PBF нет искусственного давления и клэмпа `h/4`, которые есть в 2D: `src/engine/physics2dModule/particles.cpp:L262-L274`.
- Тесты: `testModule/unit/physics/main.cpp` (твёрдые тела `basics`, шарнир `hinge`) и `testModule/unit/physics2d/main.cpp`, зарегистрированы в `testModule/CMakeLists.txt:L136-L139`; soft/fluid/destruction не покрыты.

## История изменений

- С черновика (10bd289) файлы `physicsModule/*.cpp` (физика, контакты, шарниры, частицы) не менялись, их цитаты подтверждены: `physicWorld.cpp` `step 581-600`, `advance 601-668`, `solveRigid 497-580`, `debugDraw 669-735`.
- Изменилось окружение: проверка фич при OFF перенесена в `sceneObjectDescriptor.cpp`; планирование шага - через стадии ECS и `SceneSimulation`; ImGui-панель переехала в `editorModule`; сборка - библиотека `ikigai_physics3d` и явные манифесты `cmake/modules/physicsModule.cmake`.
- Прототип ткани `physicsModule/cloth/*`: файлы удалены коммитом 2415b934, пустой неотслеживаемый каталог остался; живая ткань - `createCloth` (`src/engine/physicsModule/particles.cpp:L116-L163`). `forceGenerator.*`, `joint.*` по-прежнему без внешних включений (`src/engine/physicsModule/forceGenerator.cpp:3`), но входят в манифест `cmake/modules/physicsModule.cmake:12-16`.
- Прежние поправки сохраняются: `narrowPhase.h` не мёртвый (`physicWorld.h:7`, `cmake/Physics3D.cmake:22`, `physics3dSystem.cpp:185-196`); градиент жидкости - poly6 (`src/engine/physicsModule/particles.cpp:80-83`); сохранение частиц в чекпойнте условно (`physicWorld.cpp:75-100`).

## Открытые вопросы

- Подозрения (код, не замер): нет гироскопического члена в `RigidBody::integrate` (`src/engine/physicsModule/body.cpp:L60-L72`); метрика сна `v^2 + w^2` смешивает единицы, `SLEEP_EPS = 0.3`; box-box даёт один контакт на пару (`src/engine/physicsModule/narrowPhase.cpp:L335-L345`); «итерация» резолвера = один импульс (12 итераций = 12 импульсов за подшаг независимо от числа контактов); допуск проникновения 3D 1 см против 3 мм (`contactSlop`) в 2D; `solveRigid` не проверяет сон.

- Подозрение: откат тика только для `ContactBudgetExceeded`; прочие исключения в `advance` оставляют мир частично продвинутым (`physicWorld.cpp:595-598`).
- Подтверждено: `ContactResolver(unsigned,unsigned,...)` теряет `positionIterations` (`contacts.cpp:443-446`); мир вызывает `setIterations(v, p)` явно (`physicWorld.cpp:554`).
- Нужны ли `forceGenerator.cpp`/`joint.cpp` платформенным сборкам - не проверено (удалять без выбора пользователя нельзя).
- Подозрения остаются в силе: код `physicWorld.cpp`/`contacts.cpp` не менялся.
