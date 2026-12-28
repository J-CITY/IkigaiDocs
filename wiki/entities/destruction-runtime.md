---
type: entity
title: Destruction runtime и DestructibleInstance
tags: [simulation, gameplay]
created: 2026-11-08
updated: 2026-11-23
sources: [raw/research/08-physics-destruction-animation-particles.md]
verified_at: c5ac025c
---

# Destruction runtime

Страницы: `handbook/engine/simulation/destruction.md`, `handbook/engine/simulation/destruction-concave.md`. Концепт: [[plane-partition-decomposition]]. Связь с [[narrow-phase-3d]].

## Факты

- `DestructibleDescriptor` (JSON, serdepp): `Version`(1), `Geometry`(Convex), `Mass`(1), `Static`(true), `MaximumTriangles`(2048), `MaximumPieces`(32), `MaximumConvexChildren`(32), `MaximumDepth`(8), `Lifetime`(30), `DamageThreshold`(1), `ImpactSpeed`(5), `ImpactImpulse`(10), `Support`(Disabled): `src/engine/destructionModule/destructibleDefinition.h:L47-L107`.
- `compileDefinition` валидирует дескриптор и зовёт `prepareGeometry`; Concave требует `Version == 2`: `src/engine/destructionModule/destructibleDefinition.cpp:L48-L86`.
- Anchored: `Version == 2`, `Static`, 1..64 якоря с уникальными ненулевыми Id: `src/engine/destructionModule/destructibleDefinition.cpp:L10-L31`.
- Выпуклый срез: `sliceMesh` (Sutherland-Hodgman по плоскости, крышка веером по `atan2`, сохранение объёма 0.1%, лимит hull 512/64/256): `src/engine/destructionModule/planeSlicer.cpp:L51-L190`.
- `DestructibleInstance`: `bind` (выбор куска по пересечению плоскостью и ближайшему расстоянию) `:L164-L231`, `snapshot` `:L232-L238`, `commit` `:L247-L392` (`src/engine/destructionModule/destructibleInstance.cpp`).
- `Stale`, если кусок исчез или `prepared.revision != mRevision`: `src/engine/destructionModule/destructibleInstance.cpp:L254-L258`; ревизия растёт в `clear`, `commit`, `setSupportAnchorEnabled`.
- Масса детей = `parentMass * volume / parentVolume`: `src/engine/destructionModule/destructibleInstance.cpp:L299`; скорость `v + omega x r`: `:L307`; силы/моменты по доле массы: `:L313-L315`; тела создаются пакетом с откатом: `:L352`, `:L367-L373`.
- `DestructionRuntime`: `RuntimeSettings` вынесена в `src/engine/destructionModule/destructionRuntimeSettings.h:L8-L34` (`MaximumJobs=2`, `MaximumWorkingBytes=64 MiB`, `MaximumUploadBytesPerFrame=1 MiB`, `MaximumMainThreadMilliseconds=2`, typed `default_`), читается из ключа `Destruction` документа сцены (`src/engine/sceneModule/sceneManager.cpp:36-45`) и хранится в сцене (`SceneDestructionSettings`, `src/engine/coreModule/ecs/sceneSimulationHost.cpp:274-281`); `validate`: `destructionRuntime.cpp:L15-L24`; `admission` Ready/Wait/ExceedsBudget: `src/engine/destructionModule/destructionRuntime.cpp:L85-L95`; публикация: `canPublish` `:L144-L160` (завершения не-Succeeded публикуются сразу, успешные - строго по очереди).
- Executor: `function<void(work(stop_token), complete(BackgroundResult))>` (`src/engine/destructionModule/destructionRuntime.h:L59`); система отклоняет работу (`Rejected/Unavailable`), если нет `TaskSystem`, иначе `tasks.dispatch("Destruction::Prepare", work, complete)`: `src/engine/coreModule/ecs/systems/destructionSystem.cpp:L95-L106`. Исход (`Rejected->Busy`, `Failed->UnsupportedMesh`, `Cancelled`) и `errorMessage()`: `destructionRuntime.cpp:L52-L71`, `:L105-L141`.
- Вершина фрактуры - `FractureVertex` (`src/engine/destructionModule/planeSlicer.h:L8-L16`), конвертируется в рендерную `Vertex` при загрузке (`destructionSystem.cpp:L50-L58`), размер сверяет `static_assert` (`:L26`, `FractureUploadVertexBytes = 88`, `fracturePreparation.h:L12`).
- Авто-разрез по удару: `closingSpeed >= ImpactSpeed && normalImpulse >= ImpactImpulse`, плоскость через середину между точкой удара и COM; требует `ImpactDamage` на компоненте: `src/engine/coreModule/ecs/systems/destructionSystem.cpp:L546-L563`, `src/engine/coreModule/ecs/components/destructibleMeshComponent.h:L26`.
- `radialDamage` копит урон в компоненте и режет при `>= DamageThreshold`: `src/engine/coreModule/ecs/systems/destructionSystem.cpp:L593-L636`, `src/engine/coreModule/ecs/components/destructibleMeshComponent.cpp:L186-L209`.
- Интерполяция рендера: `present(alpha)` lerp/slerp + `scene.notifyComponentChange(Updated)` вместо прямого обновления BVH: `src/engine/coreModule/ecs/systems/destructionSystem.cpp:L567-L592`; узлы стадий ECS: `src/engine/coreModule/ecs/sceneSimulationHost.cpp:L163-L194`.
- Опоры: `analyzeSupportGraph` вызывается с **пустым** списком bonds: `src/engine/destructionModule/destructibleInstance.cpp:L44-L46`; значит поддержка = прямое касание якоря (SAT в double, перекрытие > 1e-6 на каждой оси: `src/engine/destructionModule/supportAnchors.cpp:L32-L83`).
- `setSupportAnchorEnabled` перепроверяет только статичные куски, заменяет неопёртые динамическими; повторное включение не возвращает упавшие: `src/engine/destructionModule/destructibleInstance.cpp:L393-L463`.

## История изменений

- Логика `DestructibleInstance`, `planeSlicer`, `supportGraph`, `supportAnchors`, `concaveDestruction` не менялась (только `Vertex` -> `FractureVertex`, `m_Weights` -> `boneWeights`); их цитаты подтверждены.
- Изменилось владение: runtime и настройки теперь принадлежат `EngineSceneSimulation`, а не полям `Scene`; настройки - типизированный serdepp-блок `Destruction` сцены.
- Изменился асинхронный контракт: ticket/`BackgroundResult`, `stop_token`, явные исходы отказа вместо исключения «executor is not initialized».
- Строки `destructionSystem.cpp` сдвинуты: `beforePhysics` `:L78-L507`, `afterPhysics` `:L508-L566`, `present` `:L567-L592`, `radialDamage` `:L593-L636`; `supportGraph.cpp:L30-L98`, `afterPhysics` по-прежнему не режет без `ImpactDamage`.

## Открытые вопросы

- Union-find в `analyzeSupportGraph` использует path halving, а не полное сжатие (`src/engine/destructionModule/supportGraph.cpp:L66-L70`). `supportedPieces` возвращает `island.pieces.front()` на островок (`src/engine/destructionModule/destructibleInstance.cpp:L24-L50`) - безвредно, потому что список связей всегда пуст.
- Резерв вогнутого разреза при умолчаниях `2048*3*(88+64)*48` около 42,75 МиБ из 64 МиБ `MaximumWorkingBytes` (`src/engine/destructionModule/destructionRuntime.cpp:L8-L13`): два job-а не идут одновременно, хотя `MaximumJobs = 2`.

- Подозрение: ветка `candidates.empty()` в `commit` (`src/engine/destructionModule/destructibleInstance.cpp:L381-L383`) достижима только при вырезе без остатка.
- Что происходит с геометрией `ConcaveResult::removed` после выреза - `prepareFracture` её не использует.
- Примеров JSON дескриптора в `assets/` и `assets_packs/` не найдено.
