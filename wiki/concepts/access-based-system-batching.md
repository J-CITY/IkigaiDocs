---
type: concept
title: "Батчи систем по конфликтам доступа"
tags: [core, experimental]
created: 2026-11-08
updated: 2026-11-24
sources: [raw/research/01-core-ecs-lifecycle.md]
verified_at: c5ac025c
---

# Батчи систем по конфликтам доступа

Урок курса: `handbook/course/c1-architecture/system-scheduling.md`. Страница движка: `handbook/engine/core/ecs.md`. См. также [[ecs-world]], [[component-catalog]].

## Факт (код)

- Метаданные системы: `mReads`, `mWrites`, `mPriority`, `mExclusiveBatch`, `mPreferInline`, `mValidateAccess`, ресурсы (`readsResource/writesResource`), рёбра `runBefore/runAfter`: `src/engine/ecsModule/systemManager.h:96-131`. Фазы - `SystemPhase` (18 значений): `:28-48`.
- `MultiPhaseSystem<Cs...>` кладёт тип в `mReads`, если `AccessTraits<C>::ReadOnly` (`const T`, `Read<T>`), иначе в `mWrites`; лямбда получает `QueryReference` (`const T&` для `Read<T>`): `src/engine/ecsModule/systemBuilder.h:10-11`, `:55`, `src/engine/ecsModule/access.h:5-41`. `Exclude` не поддерживается в `forEach`.
- Конфликт `systemsAccessConflict`: система без объявленного доступа конфликтует со всеми; иначе write/read или write/write по компонентам либо ресурсам: `src/engine/ecsModule/systemManager.cpp:295-311`, `:358-361`, `src/engine/ecsModule/systemAccessConflict.h:15-33`.
- Порядок систем: топологическая сортировка графа `runAfter/runBefore` с приоритетной очередью `(priority, порядок регистрации)`, цикл - исключение: `src/engine/ecsModule/systemManager.cpp:313-354`; расписание строится отдельно для каждой фазы, пути через системы вне фазы сохраняются: `:380-476`.
- `buildSystemBatches`: система открывает новый батч, если она exclusive, батч пуст, либо конфликтует с любым членом **последнего** батча или зависит от него: `src/engine/ecsModule/systemManager.cpp:364-378`.
- Расписание перестраивается лениво при первом `runPhase` после `mIsDirty`: `src/engine/ecsModule/systemManager.cpp:146-150`.
- Исполнение `runPhase`: одна система - inline, несколько - через `SystemBatchExecutor` (если не `preferInline` и нет структурной резервации на потоке), иначе последовательно; у каждой системы свой `CommandBuffer`, буферы воспроизводятся после батча в порядке расписания даже при сбое соседа: `src/engine/ecsModule/systemManager.cpp:140-292`.
- Исполнитель Core: одно `JobBatch`-задание на систему, `wait` с помощью, исключение пробрасывается: `src/engine/coreModule/ecs/systemBatchExecutor.cpp:31-74`.
- Проверка доступа: в разделяемом батче (и при `mValidateAccess`) недекларированное обращение к компоненту или ресурсу бросает `logic_error`: `src/engine/ecsModule/componentManager.cpp:673-692`, включение `src/engine/ecsModule/systemManager.cpp:190-203`.
- Стандартный набор: Script(0, excl), GuiLayout(5, excl), GuiInput(11), GuiWidget(12), GuiField(13), GuiAnimation(14) (все excl), PropertyAnimation(15, excl), Input(20, excl), аудио: gather-системы (не excl, `mPreferInline`) -> `AudioSystem` (excl): `src/engine/coreModule/core/core.cpp:377-386`, `src/engine/coreModule/ecs/systems/audioSystem.cpp:44-116`. Системы сцены упорядочены `runAfter` внутри фаз: `src/engine/coreModule/ecs/sceneSimulationHost.cpp:113-231`; каждая такая система - `SceneSystem` с `setLegacyImmediateExecution()` (`src/engine/sceneModule/scene.cpp:21-28`), т.е. exclusive для планировщика (`src/engine/ecsModule/systemManager.cpp:405`). Единственная многосистемная пачка в штатном наборе - две аудио-gather-системы.

## Теория

Подход - упрощение графа зависимостей из data-oriented ECS: Unity DOTS (job dependencies по типам компонентов) и расписание Bevy (`bevy_ecs::schedule`) строят DAG по тем же признакам read/write; здесь явные рёбра `runAfter` дают порядок, а доступ - только разбиение на параллельные батчи жадным проходом.

## История изменений

С черновика (10bd289): порядок из одного `priority` заменён графом с рёбрами; добавлены фазы, ресурсы систем, проверка доступа в рантайме и `mPreferInline`; расписание хранится по фазам; пакеты систем исполняются через инъектируемый `SystemBatchExecutor` и `JobBatch`, исключения пробрасываются.

- Снято: расхождение момента выполнения командных буферов между режимами с пулом и без; `Read<T>` как «только декларация» (теперь `const T&`); отчёт «`ScriptSystem` не exclusive» по-прежнему неверен (`scriptSystem.cpp:12-20`).

## Подозрения и открытые вопросы

- Жадность сравнения только с последним батчем теряет параллелизм; влияние не измерялось.
- Реально параллельно не исполняется ничего: все штатные системы и все `SceneSystem` exclusive/legacy, а единственные две неэксклюзивные (аудио-gather) помечены `mPreferInline`, так что пул систем в штатном наборе не задействуется; когда он был бы задействован - не проверялось запуском.
- `mQueryHas/mQueryNot` в `System` определены (`systemManager.h:133-135`) и нигде не используются.
