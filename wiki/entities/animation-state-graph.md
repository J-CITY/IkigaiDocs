---
type: entity
title: Граф состояний анимации (.stategraph)
tags: [simulation, suspected-defect]
created: 2026-11-08
updated: 2026-12-26
sources: [raw/research/08-physics-destruction-animation-particles.md]
verified_at: ebeca4c9
---

# Граф состояний анимации

Подробная страница: `handbook/engine/simulation/animation-graph.md`. Базовые типы: `handbook/engine/simulation/animation.md`.

## Факты

- Компиляция вынесена из `skeletalModule` в загрузчик ресурсов: `SkeletonStateGraphLoader::CompileDefinition` десериализует документ в `StateGraphDescriptor`, проверяет скелет (<= 128 суставов, родитель раньше ребёнка), выражения, клипы, строит IR: `src/engine/resourceModule/skeletonStateGraphCompiler.cpp:L86-L450`. `Version == 2` проверяет `CompileDocument`: `src/engine/resourceModule/skeletonStateGraphManager.cpp:L92-L102`.
- Внешние `.blendspace1d/2d` раскрываются узлом `Resource` в вложенные `Blendspace1D` до компиляции: `src/engine/resourceModule/skeletonStateGraphManager.cpp:L18-L89`.
- Типизированные serdepp-дескрипторы документа: `src/engine/skeletalModule/stateGraphDescriptor.h:L14-L232`; строки разрешаются в enum-ы (`ClipRootMode`, `RootMotionPolicy`, `AnimationLayerMode`): `src/engine/skeletalModule/stateGraphIr.cpp:L7-L49`.
- Узлы IR - variant `ClipNode | BlendNode | SelectNode | Blendspace1DNode`: `src/engine/skeletalModule/stateGraphIr.h:L66-L92`.
- Переходы выбирает `DATA::StateMachineInstance::select`: побеждает строго больший `Priority`, при активном cross-fade нужен `Interrupt`, `AnyState` блокируется `lockTransitions` без `Force`: `src/engine/utilsModule/expressions/stateMachine.h:L26-L53`. `lockTransitions` берётся из `CompiledState`: `src/engine/skeletalModule/stateGraphRuntime.cpp:L396-L398`.
- Порядок `StateGraphRuntime::update`: bindings (экспоненциальное сглаживание), `select`/`enter`, часы и фаза sync group, события и кривые клипа, `sampleNode`, слои, PoseOffset, root motion, cross-fade или инерциализация, `clearTriggers`: `src/engine/skeletalModule/stateGraphRuntime.cpp:L394-L522`.
- Cross-fade: `blendWeight = min(1, t/duration)` (`src/engine/skeletalModule/stateGraphRuntime.h:L67-L69`); предыдущее состояние пересэмплируется вживую, если не нужен snapshot: `src/engine/skeletalModule/stateGraphRuntime.cpp:L486-L513`.
- `Inertialize` включает затухание разностей поз и скоростей. `src/engine/skeletalModule/stateGraphRuntime.cpp:L354-L392`.
- Sync group: `phase += dt*rate/duration`, время клипа `frac(phase + phaseOffset) * duration`: `src/engine/skeletalModule/stateGraphRuntime.cpp:L172-L184`, `src/engine/skeletalModule/stateGraphRuntime.cpp:L425-L438`.
- Phase matching (`PhaseReference`) выполняется при компиляции: 32 отсчёта разности высот стоп, циклическая корреляция `strideOffset`: `src/engine/resourceModule/skeletonStateGraphCompiler.cpp:L265-L298`, `src/engine/skeletalModule/characterAnimation.h:L21-L35`.
- Root motion `extract`: дельта корня * `unitsToMeters`, корень фиксируется в позе первого кадра: `src/engine/skeletalModule/stateGraphRuntime.cpp:L298-L324`.
- Для прямого зацикленного `Clock` учитывается смещение за пропущенные циклы. Компонент ставит дельту в очередь мотора. `src/engine/skeletalModule/stateGraphRuntime.cpp:L455-L482`, `src/engine/coreModule/ecs/components/skeletalStateGraphComponent.cpp:L312-L327`.
- Слои: Override -> `blendMasked`, Additive -> `blendMaskedAdditive`: `src/engine/skeletalModule/stateGraphRuntime.cpp:L325-L341`.
- Горячая перезагрузка `replace` переносит состояние по имени: `src/engine/skeletalModule/stateGraphRuntime.cpp:L541-L610`; загрузчик меняет `definition`/`revision`: `src/engine/resourceModule/skeletonStateGraphManager.cpp:L108-L118`.
- ECS: `SkeletalStateGraph.Update` регистрируется в фазе `FinishFixedUpdate` после `BehaviorTree.Update` (при `USE_AI`; без него - после `VariableContext.Update`) и перед `Ragdoll.AfterAnimation` (при `USE_PHYSICS_3D`): `src/engine/coreModule/ecs/sceneSimulationHost.cpp:L144-L193`; компонент: `src/engine/coreModule/ecs/components/skeletalStateGraphComponent.cpp:L83-L143`.
- `PoseLods` и `PoseBudget` управляют частотой плановых выборок. Часы, события и кривые продолжают обновляться. Переходы, смешивание и `extract` требуют позу. `src/engine/coreModule/ecs/systems/skeletalStateGraphSystem.cpp:L77-L112`, `src/engine/skeletalModule/stateGraphRuntime.cpp:L446-L454`.
- `SharePoses` включает локальный кэш четырёх выборок на поток. При совпадении клипа, рига и времени копируются только активные ключи. `src/engine/skeletalModule/animationInstance.cpp:L10-L30`, `src/engine/skeletalModule/animationInstance.cpp:L72-L80`.
- События `Instant`, `Begin`, `End` и `Cancel` доставляются через ECS и доступные скриптовые модули после обновления графов. `src/engine/skeletalModule/stateGraphRuntime.cpp:L250-L296`, `src/engine/coreModule/ecs/systems/skeletalStateGraphSystem.cpp:L15-L46`, `src/engine/coreModule/ecs/systems/skeletalStateGraphSystem.cpp:L113-L123`.
- Корневой узел `MotionMatching` назначает фильтр и резервное дерево. При наличии профиля итоговая поза может быть заменена результатом поиска перед динамикой и IK. `src/engine/resourceModule/skeletonStateGraphCompiler.cpp:L379-L396`, `src/engine/coreModule/ecs/components/skeletalStateGraphComponent.cpp:L220-L303`.
- У манекена фильтр `Ground` и `Fallback` заданы в `assets_packs/demo_third_person/third-person/game-animation-sample/mannequin/locomotion.stategraph:L371-L376`.

## История изменений

- Компиляция в `resourceModule` и регистрация фаз в `sceneSimulationHost.cpp` сохранились после переноса из ранних версий.
- Импортёр Assimp раскладывает каналы по индексам суставов. Аддитивные дельты строятся в `makeAdditive`. `src/engine/resourceModule/parser/assimpAnimation.cpp:L107-L125`, `src/engine/skeletalModule/animation.cpp:L4-L47`.
- Снято прежнее замечание о перезаписи `mPreviousPlaybackTime`. Время для событий теперь локальная переменная. `src/engine/skeletalModule/stateGraphRuntime.cpp:L149-L153`, `src/engine/skeletalModule/stateGraphRuntime.cpp:L411-L425`.

## Открытые вопросы

- Подозрение (сохранено): 32-битная маска слоя против скелета до 128 суставов (`src/engine/skeletalModule/stateGraphIr.h:L118`, `src/engine/skeletalModule/animationBlend.cpp:L155`).
- Подозрение (сохранено): аддитивный слой смешивает от `QuaternionF(1,0,0,0)` (`src/engine/skeletalModule/animationBlend.cpp:L173`), тогда как единичный кватернион `(0,0,0,1)`.
- При живом cross-fade исходная поза выбирается через `sampleNode` без повторного применения слоёв и root motion. Проверка на реальном клипе остаётся открытой. `src/engine/skeletalModule/stateGraphRuntime.cpp:L486-L513`.
- Подозрение (расширено): аддитивная нулевая дельта даёт поворот pi*(1-t) вокруг X; аддитивный масштаб `base + delta*t`, а дельта масштаба при импорте - отношение с нейтралью 1. `src/engine/skeletalModule/animation.cpp:L41-L47`, `src/engine/skeletalModule/animationBlend.cpp:L167-L181`.
- Не проверено: молча ли serdepp пропускает неизвестные поля дескрипторов (в ассете есть `Tag`, `SoleOffset`).

Связанные: [[linear-blend-skinning]], [[ragdoll]], [[motion-matching]], [[ecs-world]], [[variable-context]].
