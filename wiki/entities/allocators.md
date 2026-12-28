---
type: entity
title: Контейнеры и аллокаторы (utilsModule)
tags: [foundation, suspected-defect, open-question]
created: 2026-11-08
updated: 2026-11-24
sources: [raw/research/02-utils-math-reflection-profiler.md]
verified_at: c5ac025c
---

# Контейнеры и аллокаторы

Проверено по коду на коммите c5ac025c. Подробная страница: `handbook/engine/foundation/containers-memory.md`.

## Факты: аллокаторы

- Интерфейс `IAllocator` (`allocate`, `allocate(bytes, alignment)`, `deallocate`, `stats`, `tracksAllocations`): `src/engine/utilsModule/memory/allocator.h:L20-L40`; `Category` включает `General` и `Count`: `:L11`.
- `HeapAllocator` (malloc + заголовок): `src/engine/utilsModule/memory/heapAllocator.h:L9-L38`. `LinearAllocator` (bump, free - no-op): `src/engine/utilsModule/memory/linearAllocator.h:L6-L45`.
- `StackAllocator` (LIFO, `Marker`/`rewind`, поколения): `src/engine/utilsModule/memory/stackAllocator.h:L7-L74`; не-LIFO - `logic_error` (`:L41-L47`).
- `PoolAllocator`: свободный список, но `locate()` линейно обходит страницы при `allocate` и `deallocate` - O(страниц): `src/engine/utilsModule/memory/poolAllocator.h:L49-L50`, `:L86-L94`. Ловит double free через флаги `live`.
- `FreeListAllocator`: список по адресам, FirstFit/BestFit, слияние только в пределах страницы, `samePage` O(страниц): `src/engine/utilsModule/memory/freeListAllocator.h:L41-L56`, `:L113-L141`.
- `MonotonicAllocator`: страницы + бюджет; `ScratchMemory::reset` бросает при живых потребителях: `src/engine/utilsModule/memory/monotonicAllocator.h:L42-L77`, `:L118-L141`.
- `ProfiledAllocator`/`OptionalProfiledAllocator`: запись в `AllocationTracker` (`src/engine/utilsModule/memory/allocationTracker.h:L37-L57`) при `IKIGAI_ENABLE_MEMORY_TRACKING`, иначе псевдоним; `MemoryProfiler` в `profilerModule` теперь фасад над трекером (`src/engine/profilerModule/memoryProfiler.h:L22-L67`): `src/engine/utilsModule/memory/profiledAllocator.h:L7-L71`.
- `SynchronizedAllocator` (mutex), `ObjectAllocator<T,Cat>` (пул, 128/страница), `BufferAllocator<Cat>` (free list), `StlAllocator`, `MakeShared`: `src/engine/utilsModule/memory/resourceAllocator.h:L12-L150`. `ObjectAllocator` и `BufferAllocator` - **шаблоны функций** с локальным `static shared_ptr` (`:L42-L51`): free list и `std::mutex` свои на каждую `Category` (пул - на пару `T, Category`), а не один глобальный. `StlAllocator<T>` по умолчанию берёт `Category::General` (`:L55`).
- `ObjectPool`: `Spawn` возвращает `nullptr` при исчерпании, `Destroy` - линейный `std::find`: `src/engine/utilsModule/memory/objectPool.h:L30-L56`.
- Код адаптирован из mtrebi/memory-allocators (MIT): комментарий `src/engine/utilsModule/memory/stackAllocator.h:L2`.
- `FrameArena`: кадровая арена над `MonotonicAllocator`, `reset()` бросает при живых потребителях и сохраняет страницы; потребитель - `GameRenderer::mDrawableArena`: `src/engine/utilsModule/memory/frameArena.h:L11-L29`, `src/engine/utilsModule/memory/frameArena.cpp:L5-L30`, `src/engine/renderModule/gameRenderer.h:L511`, `src/engine/renderModule/gameRenderer.cpp:L627-L628`.
- CMake: `IKIGAI_ENABLE_MEMORY_TRACKING` (OFF) - `cmake/MemoryTracking.cmake:L3-L8`; опция `IKIGAI_MEMORY_TESTS` удалена из `cmake/Memory.cmake`; цель `ikigai_memory` включает `frameArena.cpp` и `allocationTracker.cpp` (`cmake/Memory.cmake:L7-L30`).

## Факты: контейнеры и утилиты

- `FlatMap`: отсортированный `vector<pair>`, поиск O(log n), вставка/удаление O(n), итераторы - input-прокси: `src/engine/utilsModule/containers/flatMap.h:L12-L298`.
- `SmallVector<T,N>`: `src/engine/utilsModule/containers/smallVector.h:L17`; `clear/erase` не возвращаются во внутренний буфер: `:L259-L266`.
- `ChunkedVector`/`ChunkList`: стабильные адреса, O(1) индексация: `src/engine/utilsModule/containers/chunkedVector.h:L166-L270`, `src/engine/utilsModule/chunkList.h:L8-L20`. Потребитель - `src/engine/ecsModule/componentArray.h:L16`; для миграции компонентов добавлены `append_trivial_*_reserved` и `erase_trivial_range_unordered` (`src/engine/ecsModule/componentArray.h:L301-L335`).
- `StringPool`/`SynchronizedStringPool`/`Identifier` (8 байт, токен пула + индекс): `src/engine/utilsModule/stringPool.h:L20-L119`, `src/engine/utilsModule/identifier.h:L9-L35`. Потребитель - `InternedNameMap` в `src/engine/renderModule/backends/interface/reflectionStructs.h:L152`.
- `Id`, `IdSequence` (CAS, `overflow_error`), `IdGenerator<T>` (диапазон до `INT_MAX`): `src/engine/utilsModule/idGenerator.h:L13-L122`.
- `LockFreeQueue`: по структуре SPSC; потребителей не найдено: `src/engine/utilsModule/lockFreeQueue.h:L20-L66`.
- `Event` без блокировок; `EventBroadcaster` копирует обработчики под замком и вызывает вне замка; `DEFERRED` теряет сообщение без слушателей: `src/engine/utilsModule/event.h:L35-L39`, `:L87-L108`.
- `unique_any` (класс называется так, не `UniqueAny`): `src/engine/utilsModule/uniqueAny.h:L42`.
- `Result::unwrap` бросает значение ошибки: `src/engine/utilsModule/result.h:L116-L120`.
- `IKIGAI_ENUM`/`enumToString`: потребителей нет: `src/engine/utilsModule/enum.h:L45-L100`.

## Подозрения

- `DEFINE_ENUM_CLASS_BITWISE_OPERATORS`: в `|=`, `&=`, `^=` второй операнд - `Lhs`; `^=` обнуляет значение: `src/engine/utilsModule/enum.h:L125-L133`. Макрос применён к `Color` (`src/engine/renderModule/backends/interface/renderEnums.h:L139`); составных присваиваний над `Color` не найдено.
- `Event::run` итерирует `std::map` напрямую; удаление собственного ключа из колбэка недопустимо: `src/engine/utilsModule/event.h:L35-L39`.

## Поправки к отчёту

- `Category` содержит ещё `General` и `Count` (`src/engine/utilsModule/memory/allocator.h:L11`).
- Класс `UniqueAny` в коде называется `unique_any`.
- Три составных оператора в `src/engine/utilsModule/enum.h` занимают `:L125-L133` (прежние `:L119-L127`); подозрение сохраняется.
- `SynchronizedStringPool::intern` всегда берёт эксклюзивный замок (`src/engine/utilsModule/stringPool.h:L93-L103`), хотя `find` разделяемый.
- `FlatMap` (кроме `InternedNameMap`), `unique_any`, `LockFreeQueue`, `StackAllocator`, `LinearAllocator`, `ObjectPool`, `ScratchMemory` не имеют потребителей в `src/` и `testModule/`. `SmallVector` получил потребителей: `src/engine/coreModule/ecs/systems/particleSimulationSystem.cpp:L116`, `src/engine/renderModule/backends/vk/driverVk.h:L249`.

## История изменений

- Реестр выделений перенесён из `profilerModule` в `utilsModule/memory/allocationTracker.*`, чтобы `MonotonicAllocator` не зависел от профилировщика (`src/engine/utilsModule/memory/monotonicAllocator.h:L56-L58`).
- Новое: `FrameArena`. Каталоги тестов контейнеров и аллокаторов в дереве отсутствуют (`utils/tests/cmake/Containers.cmake` удалён).
- Подозрения (enum-операторы, `Event::run`) остаются в силе.
- Уточнено: мьютекс и free list у `BufferAllocator` - на каждую `Category`, а не глобальные (прежняя формулировка «общий» была неточной). Опция `IKIGAI_MEMORY_TESTS` убрана из CMake; тестов контейнеров/аллокаторов в `testModule/unit` по-прежнему нет.

## Открытые вопросы

- Какие инварианты ECS опираются на стабильность адресов `ChunkList`.
- Реальная цена `PoolAllocator::locate` при тысячах страниц (не измерялась).
- Связанные страницы: [[math-library]], [[spatial-indexes]], [[profiler]].
