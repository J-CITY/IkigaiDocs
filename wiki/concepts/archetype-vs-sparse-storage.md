---
type: concept
title: "Archetype против Sparse хранилища компонентов"
tags: [core, experimental]
created: 2026-11-08
updated: 2026-11-24
sources: [raw/research/01-core-ecs-lifecycle.md]
verified_at: c5ac025c
---

# Archetype против Sparse хранилища компонентов

Урок курса: `handbook/course/c1-architecture/ecs-storage.md`. Страница движка: `handbook/engine/core/ecs.md`. См. также [[ecs-world]], [[component-catalog]].

## Факт (код)

- Выбор режима - `enum class StorageType { Archetype, Sparse }`: `src/engine/ecsModule/componentManager.h:39`. Явная регистрация: `registerComponent<T>(type)` (`:701-732`); повторная регистрация с тем же режимом игнорируется, с другим - `logic_error` (`:706-711`).
- **Режим по умолчанию - Archetype**: `ensureComponentRegistered` при первом использовании незарегистрированного типа (`src/engine/ecsModule/componentManager.h:305-313`); параметр `registerComponent` тоже по умолчанию `Archetype` (`:701`).
- Archetype: `mMaskToArchetype[Signature] -> Archetype` с колонками; смена маски переносит колонки (`moveEntity`, `:374-403`; для `SharedRows` - индексированные переходы с кэшем `Archetype::mTransitions`, `:51-87`, `:405-411`).
- Раскладка архетипов: `ArchetypeLayout::PerColumn` (движок, `src/engine/coreModule/core/core.cpp:359`) и `SharedRows` (общий индекс строк; только тесты и бенчмарки): `src/engine/ecsModule/entityManager.h:13`, `componentManager.cpp:10-12`.
- Sparse: один `ComponentArray<T>` на тип в `mSparseArrays`, индекс `SparseRowIndex`; бит в маске не ставится: `src/engine/ecsModule/componentManager.h:328-334`, `:721-724`, `src/engine/ecsModule/sparseRowIndex.h:10-40`.
- Удаление в обоих случаях - swap-and-pop: `src/engine/ecsModule/componentArray.h:435-449`, `:359-376`.
- Итерация: `forEach` принимает Sparse на любой позиции; смешанный запрос ведёт самый маленький Sparse-пул и по оценке цены выбирает между обходом таблиц и обходом строк пула: `src/engine/ecsModule/componentManager.h:1249-1394`.
- `destroyEntity` обходит все Sparse-массивы: `src/engine/ecsModule/componentManager.h:1222-1224`.
- **Движок использует только Sparse**: 77 вызовов `ComponentCatalog::enroll<T>` (76 строк в `.cpp`), все Sparse, ни одного с `StorageType::Archetype` (поиск по `src/`); Archetype только в демо `src/ecsDemo/example.cpp:17-18`. Умолчания различаются: `ComponentCatalog::enroll` - `Sparse` (`src/engine/coreModule/ecs/componentCatalog.h:63`), `ComponentManager::registerComponent` - `Archetype` (`:701`). Применение: `src/engine/coreModule/core/core.cpp:371`.
- Штатные системы обходят `getComponentsArray<T>()`, а не `forEach` (пример: `src/engine/coreModule/ecs/systems/propertyAnimationSystem.cpp:19-25`).

## Теория

Bevy называет те же режимы `Table` и `SparseSet` (`bevy_ecs::component::StorageType`); Sander Mertens, «Building an ECS #2: Archetypes and Vectorization» (2020). Sparse set: Briggs, Torczon, «An efficient representation for sparse sets», ACM LOPLAS, 1993.

## История изменений

С черновика (10bd289): хранилище переписано (generation, `SparseRowIndex`, `SharedRows`, чанковая итерация, пакетные переходы). Снято: ограничение «Sparse на первом месте даёт пустой обход» (теперь допустим любой порядок); подозрение про общие для миров id типов и счётчик менеджера (id теперь из процессного генератора, `src/engine/ecsModule/componentManager.h:691-699`, колонки создаются по `mDefaultArraysArchetype`, `:1082-1090`). Комментарий демо «Unregistered components default to Sparse» исправлен (демо регистрирует явно).

## Подозрения и открытые вопросы

- Причины выбора Sparse для всех компонентов в коде не записаны; объяснение (большие компоненты, редкие наборы, частые добавления) - вывод, не факт.
- Реальная стоимость `forEach` для архетипов в движке не измерялась (путь не горячий); бенчмарки лежат в `testModule/benchmarks/ecs/`.
