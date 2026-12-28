---
type: entity
title: "ECS World (ecsModule)"
tags: [core, suspected-defect]
created: 2026-11-08
updated: 2026-11-24
sources: [raw/research/01-core-ecs-lifecycle.md, raw/research/02-utils-math-reflection-profiler.md]
verified_at: c5ac025c
---

# ECS World (ecsModule)

Проверено по коду на коммите c5ac025c. Подробная страница: `handbook/engine/core/ecs.md`. Связанные: [[component-catalog]], [[archetype-vs-sparse-storage]], [[access-based-system-batching]], [[app-lifecycle]].

## Факты

- `World` владеет `SystemManager` (`unique_ptr`) и `ComponentManager` (`shared_ptr`): `src/engine/ecsModule/world.h:31-32`, `src/engine/ecsModule/world.cpp:10-13`. Главный мир - `World(ArchetypeLayout::PerColumn, batchExecutor)` в `Core::Core`: `src/engine/coreModule/core/core.cpp:359`, `:367`; второй мир - кэш загрузочной сцены: `src/engine/sceneModule/sceneLoading.cpp:394`.
- `Entity` - `Id<Entity>` в `[1, INT_MAX]`, номера не переиспользуются: `src/engine/ecsModule/entityManager.h:7-10`, `:15-38`, `src/engine/utilsModule/idGenerator.h:53-96`. Поколения несёт `EntityHandle` (id + владелец + generation регистрации): `entityManager.h:40-57`; `getEntityHandle/resolveEntity`: `src/engine/ecsModule/componentManager.h:1134-1154`.
- Компонент идентифицируется `ComponentHandle<T>` (владелец + тип + generation): `src/engine/ecsModule/componentHandle.h:10-30`; `getComponentHandle/resolveComponent`: `src/engine/ecsModule/componentManager.h:1156-1206`.
- `ComponentArray<T>` - `ChunkList` (блок 1024) + индекс (`unordered_map` либо `SparseRowIndex`) + `mGenerations`: `src/engine/ecsModule/componentArray.h:14-16`, `:468-473`; `src/engine/ecsModule/sparseRowIndex.h:10-40`.
- `WeakPtr` переживает перемещение за счёт **обмена** блоков управления (`swapControlBlocks`), `invalidateWeakReferences` обнуляет `mPtr`: `src/engine/ecsModule/weakPtr.cpp:32-54`, `src/engine/ecsModule/weakPtr.h:14-38`, `:93-237`, вызов `componentArray.h:378-382`.
- Id типа компонента - процессный, из `IdGenerator<ComponentManager>`, общий для всех миров: `src/engine/ecsModule/componentManager.h:691-699`.
- Эпохи доступа: `StorageScope` Query/Mutation (`mStorageUsers`), структурное изменение в запросе бросает; `beginStructuralChange()`: `src/engine/ecsModule/componentManager.h:258-282`, `:667-670`, `src/engine/ecsModule/componentManager.cpp:519-580`.
- `forEach` принимает Sparse-типы на любой позиции: запрос ведёт самый маленький Sparse-пул; `Exclude` не поддерживается: `src/engine/ecsModule/componentManager.h:1249-1394`. `forEachSparse` (`:674-689`), `getComponentsArray` (`:1396-1405`).
- События `OnAdd/OnRemove` шлются из `addRvalueComponents/removeComponents` только при наличии слушателей (`src/engine/ecsModule/componentManager.h:642-652`, `:925`, `:944`); `OnSet` не отправляется; подписчиков вне `ecsModule` в `src/` нет: `src/engine/ecsModule/events.h:8-68`.
- `RelationManager::onEntityDestroyed` линейно обходит все связи: `src/engine/ecsModule/relationManager.h:80-96`. Связи и синглтоны используются только в демо `src/ecsDemo/`.
- `CommandBuffer`: `createEntity` (`PendingEntity`), `addComponent/removeComponent/destroyEntity` по `EntityHandle`, воспроизведение пропускает устаревшие handle; `thread_local` активный буфер: `src/engine/ecsModule/commandBuffer.h:17-130`. Откладываются `World::destroyEntity`, `Object::removeComponent`, `Object::dispose`: `src/engine/ecsModule/world.cpp:35-48`.
- Расписание по фазам (`SystemPhase`, 18 фаз), топологический порядок `runAfter/runBefore`, жадные батчи, исполнитель батчей инъектируется: `src/engine/ecsModule/systemManager.h:28-48`, `src/engine/ecsModule/systemManager.cpp:140-292`, `:313-378`, `:380-476`. Фазы запускает `Scene::runScheduledPhase` (`src/engine/sceneModule/scene.cpp:177-195`), `App` их напрямую не вызывает.
- Проверка доступа систем и ресурсов во время выполнения: `src/engine/ecsModule/componentManager.cpp:636-692`, `src/engine/ecsModule/systemAccessScope.h:16-65`.
- `runAwake/runStart/runDestroy/run` и фазы `Awake/Start/Destroy` в production не вызываются (только демо и тесты).
- Штатные системы в `Core::Core`: `ScriptSystem`, `GuiLayoutSystem`, `GuiInputSystem`, `GuiWidgetSystem`, `GuiFieldSystem`, `GuiAnimationSystem` (приоритеты 5, 11-14, все exclusive), `PropertyAnimationSystem`, `InputSystem`, аудио-системы: `src/engine/coreModule/core/core.cpp:377-386`. Системы сцены (`RegisterSceneSystem`) - `SceneSystem` с `setLegacyImmediateExecution()`, планировщик считает их exclusive: `src/engine/sceneModule/scene.cpp:21-28`, `src/engine/ecsModule/systemManager.cpp:405`. Единственный реальный многосистемный батч - две аудио-gather-системы (`mPreferInline`).

## История изменений

С черновика (10bd289) `ecsModule` переписан: generation и handle; эпохи/`StorageScope`; `SparseRowIndex`; `ArchetypeLayout::SharedRows` (используется тестами и бенчмарками, не движком); фазы, `runBefore/runAfter`, ресурсы систем; проверка доступа; расширенный `CommandBuffer`; `WeakPtr` перенесён из `utilsModule` в `ecsModule`; исполнитель батчей через `JobBatch` и инъекция из `Core`; `Read<T>` даёт `const T&`.

- Исправлено и снято с подозрений: общий для миров id компонента при счётчике менеджера (теперь процессный генератор, `src/engine/ecsModule/componentManager.h:691-699`); расхождение момента выполнения буфера между режимами с пулом и без (`src/engine/ecsModule/systemManager.cpp:206-286`).
- Отчёт «`ScriptSystem` не exclusive» по-прежнему неверен (`mExclusiveBatch = true`, `src/engine/coreModule/ecs/systems/scriptSystem.cpp:12-20`).
- Номера строк `systemManager.cpp` из отчёта (`56-268`) устарели: см. выше.

## Подозрения и открытые вопросы

- `mSignatures` нигде не заполняется, `getSignature` всегда пуст: `src/engine/ecsModule/componentManager.h:254`, `:1407-1416`.
- `ScriptSystem::onAwake/onStart/onDestroy` в production не срабатывают, поскольку фазы `Awake/Start/Destroy` не запускаются (`src/engine/sceneModule/scene.cpp:146-148` лишь требует допуск `SceneStart`).
- Реальная стоимость `destroyEntity` растёт с числом Sparse-типов (77): `src/engine/ecsModule/componentManager.h:1222-1224`.


См. также: [[input-actions]] (ввод), [[particle-runtime]] (VFX-частицы), [[scene-manager]].
