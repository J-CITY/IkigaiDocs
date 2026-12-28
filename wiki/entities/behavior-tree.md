---
type: entity
title: Behavior tree (aiModule)
tags: [gameplay, suspected-defect]
created: 2026-11-08
updated: 2026-12-26
sources: [raw/research/09-ai-audio-network-editor-ui.md]
verified_at: ebeca4c9
---

# Behavior tree (aiModule)

Справочник `handbook/engine/gameplay/ai.md` и урок `handbook/course/c7-gameplay/behavior-trees.md`. Связано с [[observer-aborts]], [[variable-context]], [[component-catalog]] и [[navigation-astar]].

## Факты

- Дерево - JSON `.btree` + `.blackboard`; пример патруля `assets/game/ai/patrol.btree`, `patrol.blackboard`.
- Дескрипторы (serdepp): `src/engine/aiModule/behaviorTree/behaviorTree.h:L100-L161`; умолчания `Mode=Loop`, `TransitionBudget=256`, `AbortTimeout=1.0`, `Interval=0.2`.
- `AuthoringParameters` хранит сырой JSON параметров только на загрузке: `src/engine/aiModule/descriptor.h:L9-L27`.
- `BehaviorTreeDefinition::compile` (`src/engine/aiModule/behaviorTree/behaviorTree.cpp:L114-L238`) отвергает: версию != 1, > 4096 узлов, дубли/пустые Id, неизвестный корень/ребёнка, нескольких родителей, цикл, глубину > 128, недостижимые узлы, `TimeLimit` без Self/Both.
- Реестр `BehaviorRegistry` (имя -> компилятор параметров), `defaults()` собирается из `registerBuiltin*`: `behaviorTree.cpp:L73-L112`; дубликат имени бросает исключение (`:L18-L22`).
- Встроенные задачи: Wait, Succeed, Fail, SetBlackboardValue, ClearBlackboardValue, MoveDirectlyTo, MoveTo, FaceTarget: `src/engine/aiModule/tasks/builtinTasks.cpp:L194-L243`.
- Декораторы: BlackboardCondition, ExpressionCondition, Cooldown, TimeLimit: `src/engine/aiModule/decorators/builtinDecorators.cpp:L98-L126`. Сервис: TargetInRange (`src/engine/aiModule/services/builtinServices.cpp:L18-L59`).
- `BehaviorTreeInstance::update`: `src/engine/aiModule/behaviorTree/behaviorTreeInstance.cpp:L575-L675`. Рантайм тикает только лист активного пути `mPath`; `pump` ограничен `TransitionBudget` (`:L430-L477`).
- Кэш декораторов по версиям ключей `VariableContext` и `wakeTime` (`:L63-L84`).
- Async: `TaskToken{weak_ptr<CompletionInbox>, node, generation}`; inbox до 4096 сообщений, вычерпывается в `update` (`behaviorTree.cpp:L6-L32`, `behaviorTreeInstance.cpp:L593-L637`).
- Парралель: политики RequireAll/RequireOne, ветки со своим `path` (`behaviorTreeInstance.cpp:L237-L370`).
- `Blackboard` - view над `DATA::VariableContext` через таблицу слотов: `src/engine/aiModule/blackboard/blackboard.cpp:L15-L35`.
- ECS: `BehaviorTreeComponent::update` (`src/engine/coreModule/ecs/components/behaviorTreeComponent.cpp:L106-L175`) и отдельный `applyCommands` (`:L35-L45`); `CharacterBehaviorHost` (теперь `src/engine/coreModule/ecs/characterBehaviorHost.cpp:L13-L129`, namespace по-прежнему `IKIGAI::AI`).
- Hot reload: `BehaviorTreeLoader::reloadResource` (`src/engine/resourceModule/behaviorTreeManager.cpp:L32-L45`; после успеха сам перепривязывает file-watch, `:L38`); при отказе остаётся прежнее определение; компонент при ошибке сцены держит прежний instance (`behaviorTreeComponent.cpp:L153-L161`).
- `MoveTo` использует запрос сцены, затем сервис при отсутствии локального запроса. Непроходимый маршрут даёт Failure. `MoveDirectlyTo` вычисляет направление напрямую. `src/engine/aiModule/tasks/builtinTasks.cpp:L74-L84`, `src/engine/aiModule/tasks/builtinTasks.cpp:L113-L179`.
- Флаг `USE_AI` (`cmake/EngineOptions.cmake:L7`, по умолчанию ON): при OFF `aiModule`, `characterBehaviorHost.cpp`, `behaviorTreeComponent.cpp`, `blackboardComponent.cpp`, `behaviorTreeSystem.cpp`, `behaviorTreeManager.cpp`, `blackboardManager.cpp` не линкуются (`cmake/EngineFeatures.cmake:L29-L45`); `core.cpp`, `core.h`, `sceneSimulationHost.cpp`, `componentEditorGameplay.cpp` оборачивают AI в `#if USE_AI`.
- `BehaviorTreeSystem` регистрируется в `src/engine/coreModule/ecs/sceneSimulationHost.cpp:L143-L188`, фаза `FinishFixedUpdate`: `ApplyCommands` перед `Character.FixedUpdate`/`VariableContext.Update`, `BehaviorTree.Update` после `VariableContext.Update`, `SkeletalStateGraph.Update` после `BehaviorTree.Update`.
- Юнит-тесты: `testModule/unit/ai/main.cpp` (basics, selector, paths), цель `ikigai_ai_under_test` (`testModule/CMakeLists.txt:L67-L87`, `:L111-L113`).
- Пример собственной задачи `src/EcsDemo.cpp:L10-L37` **исключён из сборки**: `cmake/EngineFeatures.cmake:L25-L26` (`ikigai_exclude_sources`); `testModule/CMakeLists.txt:L58-L61` собирает только `src/ecsDemo/example.cpp` и `systems.cpp`.

## История изменений

После c5ac025c система получила навигацию, восприятие и steering. При обновлении дерева публикация контакта предшествует `instance->update`. Ссылка на видимую сущность очищается при потере обзора, а последняя позиция сохраняется до истечения памяти. `src/engine/coreModule/ecs/systems/behaviorTreeSystem.cpp:L28-L45`, `src/engine/coreModule/ecs/components/behaviorTreeComponent.cpp:L48-L75`, `src/engine/coreModule/ecs/components/behaviorTreeComponent.cpp:L163-L169`.

## Подозрения

- `tickPath` сопоставляет ветку Parallel сравнением `path.data()` (`behaviorTreeInstance.cpp:L388-L398`) - хрупко при реаллокации вектора.
- `GridCellHash` = `hash(x) ^ (hash(z) << 1)` (`pathQuery.cpp:L13-L17`) - возможны коллизии, только производительность.

## Открытые вопросы

- Кто вызывает `GridPathQuery` (в `src/` вызовов не найдено) и как подменять сервис `PathQuery` после `registerDefaultPathQuery`.
- Поведение при `USE_AI=OFF` в сценах с `BehaviorTreeComponent`: компонент не зарегистрирован, как сцена его загрузит - не проверялось.
