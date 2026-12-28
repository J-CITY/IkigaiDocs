---
type: entity
title: Сцены и SceneManager (асинхронная загрузка, префабы)
tags: [core, open-question, suspected-defect]
created: 2026-11-08
updated: 2026-11-23
sources: [raw/research/01-core-ecs-lifecycle.md]
verified_at: 3d53a5a6
---

# Сцены и SceneManager

Проверено по коду на коммите 3d53a5a6. Подробная страница: `handbook/engine/core/scenes.md`. Связано: [[app-lifecycle]], [[coroutine-scheduler]], [[ecs-world]].

## Факты

- `Scene` - вектор `shared_ptr<Object>`, `World*`, ленивый `CoroutineScope`, `unique_ptr<SceneSimulation>`, документ префабов: `src/engine/sceneModule/scene.h:19-159`.
- `getWorld()` отдаёт собственный мир или глобальный `ServiceManager::Get<World>`: `src/engine/sceneModule/scene.cpp:111-113`.
- Собственный `World` получает только кэш loading scene: `src/engine/sceneModule/sceneLoading.cpp:394`; основной сцене `world` не передаётся (`:221`).
- Интеграцию систем сцены даёт интерфейс `SceneSimulation` (физика 2D/3D, настройки разрушения, регистрация систем, дефолтная сцена): `src/engine/sceneModule/sceneSimulation.h:42-65`; реализация `EngineSceneSimulation`: `src/engine/coreModule/ecs/sceneSimulationHost.cpp:34-72`; фабрика `ECS::CreateSceneSimulation` передаётся в `SceneManager` из `Core`: `src/engine/coreModule/core/core.cpp:L385-L386`.
- Типизированные настройки симуляции: ключ `Destruction` читается `DATA::readDescriptor<DESTRUCTION::RuntimeSettings>`, пишется в `serializeScene`: `src/engine/sceneModule/sceneManager.cpp:36-45`, `:118-130`; `src/engine/destructionModule/destructionRuntimeSettings.h:8-33`.
- Фазы: `beginSimulationFrame`, `simulateFixedStep`, `simulateFrame` через `runScheduledPhase`: `src/engine/sceneModule/scene.cpp:L237-L279`.
- Пространственный индекс (BVH) удалён из `Scene` и живёт в `SceneRenderData::SpatialIndex`, подписанном на `Scene::componentChanges()`: `src/engine/renderModule/sceneRenderData.cpp:70-75`, `:156-174`; `src/engine/sceneModule/scene.cpp:300-319`.
- GUI-сервисы сцены - в `src/engine/guiModule/`; в `Scene` остался неиспользуемый `guiObjs`: `scene.h:110`.
- `createDeferredObject` создаёт оболочку без компонентов, `IsActive=false`: `src/engine/sceneModule/scene.cpp:334-339`; `Object::activateLoaded` = `onAwake` всех, затем `onEnable/onStart` активных: `src/engine/coreModule/ecs/object.cpp:137-153`.
- Состояния: `Idle, ShowingLoadingScene, Preparing, Unloading, Loading, Activating, HidingLoadingScene, CleaningUp, Failed`: `src/engine/sceneModule/sceneLoading.h:5`; присваивания `src/engine/sceneModule/sceneLoading.cpp:81`, `:209`, `:217`, `:277`, `:281`, `:305`, `:319`, `:341`, `:359`.
- `loadFromFileAsync` отменяет префаб-загрузку, активную и очередную; очередь глубиной 1: `src/engine/sceneModule/sceneLoading.cpp:54-70`; `startQueuedLoad`: `:72-84`; также из `SceneManager::update` (`src/engine/sceneModule/sceneManager.cpp:47-48`, `src/engine/coreModule/core/app.cpp:328`).
- `transition` ждёт `mLoadingFramePresented` (ставит `notifyPresented`, `src/engine/coreModule/core/app.cpp:360`), затем `buildScene`: `src/engine/sceneModule/sceneLoading.cpp:266-279`.
- `buildScene` (`:114-264`): чтение `readAllTask`, `PreloadPrefabs`, `Resolver::Expand`, `Validate`, `ReadSceneObjectDescriptor` (типизированный разбор), проверка Transform/ID/циклов итеративно, `record.prepare`, `clearScene` старой, `createDeferredObject`, `AddSceneComponent`, `setParent`, `postLoadObject`, `FoliageComponent::bind`.
- Бюджет: `co_await YieldIfBudgetExceeded()` в каждой итерации (`:138`, `:165`, `:187`, `:206`, `:226`, `:233`, `:243`, `:249`).
- Активация и подмена: `m_currentScene = move(mBuild->scene)`, `activateLoaded` по объектам: `:281-294`; успех - `sceneLoadEvent.run()`: `:354-365`.
- Отмена/ошибка: ветка `CleaningUp`, итоговое `Idle`/`Failed`: `:311-353`. `clearScene` разрывает `parent->child` до удаления: `:99-112`.
- Loading scene: `prepareLoadingScene`/`cacheLoadingScene` (`:368-433`), warmup четырёх материалов (`src/engine/coreModule/core/sceneResourcePreparation.cpp:196-207`), `lightweight` допускает только компоненты с `record.lightweight` (`src/engine/sceneModule/sceneLoading.cpp:157-159`); `getPresentedScene` и `updateLoadingScene`: `:86-97`.
- `isEditingLocked()` = переход или префаб-загрузка: `src/engine/sceneModule/sceneManager.h:40-48`; при нём `App` не симулирует (`src/engine/coreModule/core/app.cpp:204`) и зовёт `updateLoadingScene` (`:255-257`).
- Синхронный путь: `loadFromFile` (`src/engine/sceneModule/sceneManager.cpp:87-112`), `saveToFile` атомарно (`:132-137`), `createPrefab` (`:139-206`), `unloadCurrentScene` бросает при активной операции (`:208-216`).
- Асинхронный префаб: `instantiatePrefabAsync`/`instantiatePrefab`, откат при отмене: `src/engine/sceneModule/sceneLoading.cpp:462-597`.
- Документ: `Resolver`, `Expand`, `MakePrefab`, `Compact`: `src/engine/sceneModule/sceneDocument.h:L263-L281` (реализация `sceneDocument.cpp`); путь префаба `*.prefab.json`, без `..` и `:` (`sceneDocument.h:38-66`); `PrefabVersion` 1 или 2, вложенность только в 2 (`src/engine/sceneModule/sceneDocument.cpp:220-260`); допустимые overrides: `Name/Tag`, `IsActive/IsVisible`, `Transform` (Local*), `Components` (`src/engine/sceneModule/sceneDocument.cpp:120-160`).
- Пример сцены: `assets/engine/scenes/scene.json`; реального `*.prefab.json` в `assets/` и `assets_packs/` нет.

## История изменений

С черновика (10bd289): `Scene` лишилась BVH, физики и статических вызовов систем (перенесены в `SceneRenderData` и `SceneSimulation`); чтение компонентов из JSON перенесено в `sceneObjectDescriptor` (загрузчик валидирует типы заранее); подготовка ресурсов компонентов вынесена в `coreModule/core/sceneResourcePreparation.cpp`; кэш loading scene получает `SystemBatchExecutor` от `Core`; настройки разрушения типизированы; `pbr-gpu-test.json` удалён, пример - `scene.json`.

- Снято как исправленное: `Scene::lateUpdate` не вызывался для основной сцены (теперь вызывается в `simulateFrame`, `src/engine/sceneModule/scene.cpp:226`).
- Отчёт: `setCurrentSceneSourcePath` пишет `Scenes/<name>.xml` - подтверждено (`src/engine/sceneModule/sceneManager.cpp:230-232`).
- `docs/scene-loading.md`, `docs/prefabs.md` отсутствуют; сверка не выполнена.

## Открытые вопросы

- `Scene::go()` и `getIsExecute()` без вызовов в `src/` и `testModule/` (кроме временных проверок в `testModule/build/`); `isExecute` всегда `false` (`src/engine/sceneModule/scene.cpp:142-171`, `:260`, `:277`).
- `Scene::coroutines()` нигде не вызывается (`src/engine/sceneModule/scene.cpp:117-125`).
- Поведение после `Failed` (нет текущей сцены, `isTransitioning()` истинно) - не проверялось запуском.
- Рендерная часть BVH (отбор по frustum) - вне этого прохода.
