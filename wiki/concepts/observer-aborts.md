---
type: concept
title: Observer aborts в behavior tree
tags: [gameplay]
created: 2026-11-08
updated: 2026-12-26
sources: [raw/research/09-ai-audio-network-editor-ui.md]
verified_at: ebeca4c9
---

# Observer aborts

Как behavior tree движка прерывает активную ветку при смене условия, не опрашивая все условия каждый кадр. Контекст: [[behavior-tree]]; урок `handbook/course/c7-gameplay/behavior-trees.md`; страница `handbook/engine/gameplay/ai.md`.

## Факты (код)

- Режимы `ObserverAborts {None, Self, LowerPriority, Both}` на декораторе: `src/engine/aiModule/behaviorTree/behaviorTree.h:L11`, поле `Aborts` в JSON (`:L100-L111`).
- Условие пересчёта декоратора (`allowed`): принудительно, не валиден, `mTime >= nextWake` или изменилась версия зависимого ключа: `src/engine/aiModule/behaviorTree/behaviorTreeInstance.cpp:L63-L84`. Версии берутся из `VariableContext` (`src/engine/aiModule/blackboard/blackboard.cpp:L42-L44`).
- `observe()` обходит `mPath` (`behaviorTreeInstance.cpp:L528-L574`):
  - Self/Both: если декоратор узла стал ложным -> `beginAbort(depth, nullopt)`.
  - LowerPriority/Both: для родителя-`Selector` просматриваются дети левее текущего; прерывание, если ребёнок был запрещён (`lastAllowed`), теперь разрешён **и** его входы изменились -> `beginAbort(depth + 1, candidate)`.
- `beginAbort` (`:L489-L513`): сбрасывает `mPending`, фиксирует `AbortState{cut, nextChild, deadline}`, деактивирует сервисы поддерева, освобождает хост, вызывает `task->abort`. `true` = синхронный abort, `false` = ждать `token.abortComplete()`.
- `finishAbort` (`:L514-L527`): снимает узлы с `ExitReason::Aborted`; у `Selector` ставит `child = nextChild`, иначе завершает ветку Failure.
- Дедлайн: `AbortTimeout` (по умолчанию 1.0 с); по истечении пишется трасса `abort-timeout` и abort завершается принудительно (`:L639-L647`).
- `observe` и `services` выполняются до обработки inbox и повторно после `pump`, в общем бюджете переходов (`:L590-L593`, `:L652-L669`).
- `TimeLimit` запрещён без Self/Both (`src/engine/aiModule/behaviorTree/behaviorTree.cpp:L196-L198`).
- Пример: `assets/game/ai/patrol.btree` - `chase` с `Aborts: Both` над `IsAlive(Target)`, ключ `Target` пишет сервис `TargetInRange`.

## Теория

Понятие заимствовано из Unreal Engine Behavior Trees (Observer Aborts: Self, Lower Priority, Both). Обзор BT: Iovino et al., «A Survey of Behavior Trees in Robotics and AI», 2022.

## История изменений

- Перед тиком дерева ECS теперь публикует контакт сенсора. Изменение ключей восприятия может инициировать тот же механизм прерывания, что и запись сервиса. `src/engine/coreModule/ecs/components/behaviorTreeComponent.cpp:L48-L75`, `src/engine/coreModule/ecs/components/behaviorTreeComponent.cpp:L163-L169`, `src/engine/aiModule/behaviorTree/behaviorTreeInstance.cpp:L528-L574`.

## Поправки к отчёту (черновик)

- Отчёт указывал `observe` `528-574`, `beginAbort` `489-513`: подтверждено. Параметр «LowerPriority» срабатывает только если родитель - `Selector` (`:L545`), отчёт этого не уточнял.
- Для `Parallel` observe-логика не применяется к веткам: `observe()` идёт только по `mPath`; ветки абортируются через политики Parallel.

## Открытые вопросы

- Поведение abort внутри вложенного `Parallel` при одновременном Self-abort родителя - тестами не проверено.
