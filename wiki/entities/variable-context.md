---
type: entity
title: VariableSchema и VariableContext (переменные и выражения)
tags: [foundation, gameplay]
created: 2026-11-08
updated: 2026-11-23
sources: [raw/research/02-utils-math-reflection-profiler.md]
verified_at: 3d53a5a6
---

# VariableSchema и VariableContext

Типизированное хранилище переменных с версиями, вычисляемыми ключами и снимком, плюс выражения `DATA::Expression`. Потребители: Blackboard деревьев поведения, граф состояний анимации (через `VariableContextComponent`). Подробная страница: `handbook/engine/foundation/expressions-variables.md`.

## Факты: выражения

- `ValueType {Float, Int, Bool, Vector3, EntityRef}`, `Value` - variant в том же порядке: `src/engine/utilsModule/expressions/expression.h:L11-L12`; 26 опкодов `Op`: `:L18-L45`.
- `Expression::compile(descriptor)`: проверка числа аргументов и типов, `depth < 64`, разрешение имён через `Symbols`; узлы пишутся в post-order: `src/engine/utilsModule/expressions/expression.cpp:L135-L216`. Вход JSON принимает объект-дескриптор или legacy-массив `["op", ...]`: `src/engine/utilsModule/expressions/expression.cpp:L74-L119`.
- `run`: короткое замыкание `and/or`, ленивый `if`, `finite()` на арифметике, деление при `|y| <= 1e-5` даёт 0: `src/engine/utilsModule/expressions/expression.cpp:L217-L308`. `dependencies()` - слоты переменных без повторов: `src/engine/utilsModule/expressions/expression.cpp:L309-L317`.
- `StateMachineInstance::select`: строго больший приоритет, any-state пропускаются при `locked` без `force`, при смешивании нужны `interrupt`: `src/engine/utilsModule/expressions/stateMachine.h:L26-L53`.

## Факты: контекст

- Ключ: `Name, Type, Access (Local|Input|Computed), Default, Expression, Event`: `src/engine/utilsModule/variables/variableContext.h:L9-L26`.
- `VariableSchema::compile`: `Version == 1`, до 4096 ключей, уникальные имена, ключ с выражением становится `Computed`, `Event` - только `Bool` + `Local`, `EntityRef` не попадает в `symbols`, тип выражения равен типу ключа: `src/engine/utilsModule/variables/variableContext.cpp:L36-L81`. JSON читается через `readDescriptor`: `:L26-L35`.
- Состояние: `mCurrent`, `mSnapshot`, `mVersions`, `mComputations`, `mDependents`, `mDirty`, `mEvaluating`, `mTick`: `src/engine/utilsModule/variables/variableContext.h:L72-L80`.
- `assign` не меняет версию при равном значении, иначе `++version` и `invalidateDependents`: `src/engine/utilsModule/variables/variableContext.cpp:L126-L147`.
- `evaluate` ленивый, зависимости сначала, рекурсия -> ошибка: `src/engine/utilsModule/variables/variableContext.cpp:L148-L176`. `readCurrent` и `version` вызывают `evaluate`: `:L112-L122`.
- `bindComputation` проверяет циклы (`validateComputations`: DFS, глубина <= 128) и откатывается при ошибке, затем перестраивает обратные рёбра: `src/engine/utilsModule/variables/variableContext.cpp:L203-L244`.
- `publish`: `expireEntities`, `poll`-вычисления в dirty, вычислить всё, `mSnapshot = mCurrent`, `++mTick`, затем события в `false`: `src/engine/utilsModule/variables/variableContext.cpp:L245-L263`. `migrate` переносит `Local` не-события того же типа: `:L273-L282`.
- Порядок в fixed-шаге: `BehaviorTree.ApplyCommands`, (3D-физика) `Character.FixedUpdate`, `VariableContext.Update`, `BehaviorTree.Update`, `SkeletalStateGraph.Update` - системы фазы `FinishFixedUpdate` с явными зависимостями: `src/engine/coreModule/ecs/sceneSimulationHost.cpp:L138-L153`; фазу запускает `Scene::finishFixedUpdate` (`src/engine/sceneModule/scene.cpp:L243-L247`).
- `Blackboard` = обёртка над `VariableContext` (`BlackboardSchema` - алиас `VariableSchema`): `src/engine/aiModule/blackboard/blackboard.h:L5-L13`, `src/engine/aiModule/blackboard/blackboard.cpp:L8-L35`. Кэш условий декораторов по версиям: `src/engine/aiModule/behaviorTree/behaviorTreeInstance.cpp:L63-L84`.
- Граф анимации (компиляция символов, bindings и переходов теперь в `src/engine/resourceModule/skeletonStateGraphCompiler.cpp:L247-L290`) читает **снимок** (`VariableContextComponent::read`: `src/engine/coreModule/ecs/components/variableContextComponent.cpp:L26-L32`) и копирует `float/int/bool` в `UTILS::Environment`, только когда `tick()` изменился: `src/engine/coreModule/ecs/components/skeletalStateGraphComponent.cpp:L111-L125`.
- Legacy `UTILS::Environment` (`variant<float,int,bool>`, триггеры, подписки, `snapshot()`): `src/engine/utilsModule/environment.h:L9-L86`; используется анимацией (`src/engine/coreModule/ecs/components/skeletalAnimationComponent.cpp:L23`, `src/engine/coreModule/ecs/components/skeletalStateGraphComponent.cpp:L59`).

## История изменений

- Порядок систем fixed-шага перенесён из `Scene` в планировщик фаз (`src/engine/coreModule/ecs/sceneSimulationHost.cpp`).
- Граф состояний анимации разделён на компилятор (`resourceModule`) и рантайм (`skeletalModule/stateGraphRuntime.cpp`); `StateTransition` получил `consumeSlots` и `displayText` вместо `json metadata` (`src/engine/utilsModule/expressions/stateMachine.h:L12-L13`).
- Подозрения про `select` и `migrate` остаются; код `variableContext.*` и `expression.*` не менялся.

## Поправки к исходному отчёту

- Диапазоны: `compile` `L135-L216`, `evaluate/run` `L217-L308`, `select` `L25-L52`, `publish` `L245-L263`, `evaluate` (контекст) `L148-L176`, `validateComputations` `L203-L221`, `migrate` `L273-L282`.
- Отчёт: «Environment и VariableContext - две перекрывающиеся системы». Уточнение: `Environment` не мёртв, это буфер параметров графа анимации; мост - ручной цикл копирования.
- Отчёт: «события сбрасываются после `publish`» - точнее: сброс идёт после копирования в `mSnapshot`, поэтому снимок хранит событие один тик (`src/engine/utilsModule/variables/variableContext.cpp:L245-L263`).

## Подозрения

- `select`: any-state ребро к текущему состоянию с высоким приоритетом обновляет `priority`, но `selected = nullptr` (`src/engine/utilsModule/expressions/stateMachine.h:L40-L41`), т. е. глушит остальные рёбра. Возможно намеренно.
- `migrate` копирует и значение `nullopt` поверх `Default` нового контекста (`src/engine/utilsModule/variables/variableContext.cpp:L279`).
- Конструктор контекста: `bindComputation` на каждый вычисляемый ключ перепроверяет весь граф, итог порядка `O(n^2)` (`src/engine/utilsModule/variables/variableContext.cpp:L222-L244`, `:L82-L108`).

## Открытые вопросы

- Измерения стоимости `std::function`-чтения в `Expression::evaluate` для массовых агентов отсутствуют.
- Как `TraversalSystem` формирует `facts` для `Expression::compile` (`src/engine/coreModule/ecs/systems/traversalSystem.cpp:L56`) не прослежено.

См. также: [[component-catalog]], [[json-patch-inheritance]], [[app-lifecycle]].
