---
title: Контейнеры, идентификаторы и аллокаторы
description: FlatMap, SmallVector, ChunkedVector, StringPool, Id, события, интерфейс IAllocator, аллокаторы со сложностью операций, FrameArena и AllocationTracker
verified_at: c5ac025c
---

# Контейнеры, идентификаторы и аллокаторы

## 1. Назначение и границы

Страница описывает «ядро утилит» в `src/engine/utilsModule/`: контейнеры (`containers/`), интернирование строк и типизированные идентификаторы, события, `Result`, перечисления с отражением (`enum.h`) и подсистему аллокаторов (`memory/`). Что **не** входит: рефлексия и serdepp (E3.1, E3.2), spatial-структуры (E3.6), профилировщик памяти (E3.7; здесь только точка стыка: `ProfiledAllocator` пишет в `AllocationTracker`, который лежит в `utilsModule/memory`).

!!! info "Вывод"
    Код в `containers/` и `memory/` написан значительно строже остального движка: везде проверки переполнения (`CheckedAdd/CheckedMultiply`), strong-гарантия исключений, документированные инварианты в комментариях. Но у многих типов в самом движке почти нет потребителей: они покрыты отдельными тестами и служат «библиотекой на вырост» (таблица потребителей в разделе 6).

## 2. Место в архитектуре

```mermaid
flowchart TD
    IA["IAllocator<br/>memory/allocator.h"] --> HA["HeapAllocator"]
    IA --> LA["LinearAllocator"]
    IA --> SA["StackAllocator"]
    IA --> PA["PoolAllocator"]
    IA --> FA["FreeListAllocator"]
    IA --> MA["MonotonicAllocator"]
    IA --> PRA["ProfiledAllocator&lt;A,Cat&gt;"]
    IA --> SYN["SynchronizedAllocator&lt;A&gt;"]
    SYN --> OA["ObjectAllocator&lt;T,Cat&gt;<br/>(pool, 128/page)"]
    SYN --> BA["BufferAllocator&lt;Cat&gt;<br/>(free list, 64 KiB/page)"]
    BA --> STL["StlAllocator&lt;T,Cat&gt;"]
    OA --> MS["MakeShared&lt;T,Cat&gt;"]
    STL --> FM["FlatMap, SmallVector,<br/>ChunkedVector"]
    MA --> SP["StringPool"]
    MA --> FR["FrameArena<br/>(кадровая арена)"]
    PRA --> AT["AllocationTracker<br/>(utilsModule/memory)"]
    AT --> MP["MemoryProfiler<br/>(E3.7, фасад)"]
```

Все аллокаторы реализуют единый интерфейс `IAllocator` (`src/engine/utilsModule/memory/allocator.h:L20-L40`), а контейнеры по умолчанию берут `StlAllocator<T>` (категория `General`, `src/engine/utilsModule/memory/resourceAllocator.h:L55`), который тянет потокобезопасный `FreeListAllocator` через `BufferAllocator<Category>()`. Это **шаблон функции** со `static`-экземпляром (`src/engine/utilsModule/memory/resourceAllocator.h:L47-L51`): для каждой `Category` создаётся собственный free list со **своим** `std::mutex`, а не один глобальный; контейнеры разных категорий (например `ChunkList` с `Category::Component`) друг друга не блокируют. `ObjectAllocator<T,Cat>()` устроен так же, но экземпляр - на пару `(T, Cat)` (`:L42-L46`).

## 3. Основные типы

| Тип | Файл:строки | Роль |
|---|---|---|
| `FlatMap<K,V,Cmp,Alloc>` | `src/engine/utilsModule/containers/flatMap.h:L12-L298` | Упорядоченная карта на отсортированном `vector<pair>` |
| `SmallVector<T,N,Alloc>` | `src/engine/utilsModule/containers/smallVector.h:L17` | Вектор с `N` слотами во внутренней области |
| `ChunkedVector<T,Chunk,Alloc>` | `src/engine/utilsModule/containers/chunkedVector.h:L16` | Сегментный вектор со стабильными адресами |
| `ChunkList` | `src/engine/utilsModule/chunkList.h:L8-L20` | Фасад над `ChunkedVector` с категорией `Component` |
| `BasicStringPool`, `StringPool` | `src/engine/utilsModule/stringPool.h:L20`, `:L83` | Интернирование строк в арене |
| `SynchronizedStringPool` | `src/engine/utilsModule/stringPool.h:L87-L119` | Потокобезопасная обёртка с `shared_mutex` |
| `Identifier` | `src/engine/utilsModule/identifier.h:L9-L35` | 8-байтный символ (токен пула + индекс) |
| `InternedNameMap<V>` | `src/engine/utilsModule/containers/internedNameMap.h:L8-L80` | `FlatMap<Identifier,V>` с пулом имён |
| `Id<Tag,Rep>` | `src/engine/utilsModule/idGenerator.h:L13-L51` | Типизированный числовой идентификатор |
| `IdSequence`, `IdGenerator<T>` | `src/engine/utilsModule/idGenerator.h:L53-L90`, `:L98-L122` | Атомарный генератор и CRTP-база |
| `LockFreeQueue<T>` | `src/engine/utilsModule/lockFreeQueue.h:L7-L72` | Очередь SPSC на списке с переиспользованием узлов |
| `Event<Args...>`, `EventBroadcaster` | `src/engine/utilsModule/event.h:L16-L43`, `:L47-L141` | Типизированный делегат и именованная шина сообщений |
| `unique_any` | `src/engine/utilsModule/uniqueAny.h:L42` | Move-only аналог `std::any` с small-buffer |
| `Result<T,E>`, `Ok`, `Err` | `src/engine/utilsModule/result.h:L9`, `:L131`, `:L141` | Простой результат-вариант |
| `IKIGAI_ENUM`, `enumToString` | `src/engine/utilsModule/enum.h:L67-L100` | Consteval-отражение перечислений |
| `IAllocator`, `AllocatorStats`, `Category` | `src/engine/utilsModule/memory/allocator.h:L11-L40` | Контракт аллокатора |
| `HeapAllocator` ... `MonotonicAllocator` | `src/engine/utilsModule/memory/` | Реализации, раздел 4.6 |
| `FrameArena` | `src/engine/utilsModule/memory/frameArena.h:L11-L29`, `src/engine/utilsModule/memory/frameArena.cpp:L5-L30` | Кадровая арена поверх `MonotonicAllocator`, раздел 4.6 |
| `AllocationTracker`, `MemoryAllocation`, `AllocationSnapshot` | `src/engine/utilsModule/memory/allocationTracker.h:L17-L57` | Реестр живых выделений (при включённом трекинге), раздел 4.7 |
| `ProfiledAllocator`, `SynchronizedAllocator`, `StlAllocator`, `MakeShared` | `src/engine/utilsModule/memory/profiledAllocator.h:L7`, `src/engine/utilsModule/memory/resourceAllocator.h:L12`, `:L55`, `:L113-L150` | Декораторы и адаптеры |

## 4. Потоки данных и последовательности вызовов

### 4.1 `FlatMap`: отсортированный вектор вместо дерева

`FlatMap` хранит `std::vector<std::pair<Key,Value>, Allocator>` и ищет через `std::lower_bound` с компаратором (по умолчанию `std::less<>`, то есть разнородный поиск) - `src/engine/utilsModule/containers/flatMap.h:L288-L292`.

| Операция | Сложность | Замечание |
|---|---|---|
| `find` / `contains` / `at` | O(log n) | Бинарный поиск по непрерывной памяти, дружественно кэшу |
| `try_emplace` / `operator[]` / `insert_or_assign` | O(n) | Вставка со сдвигом; `src/engine/utilsModule/containers/flatMap.h:L210-L235` |
| `erase(key)` | O(n) | Сдвиг (nothrow-путь) или полная перекладка в новый буфер (путь с возможными исключениями) |
| `assign(first,last)` | O(n log n) | Сортировка, дубликаты - ошибка (`std::invalid_argument`) |
| Итерация | O(n) | В порядке ключей |

Итератор отдаёт прокси `pair<const Key&, Value&>` (`src/engine/utilsModule/containers/flatMap.h:L39-L45`), чтобы нельзя было испортить ключ и сломать порядок. Следствия: категория итератора заявлена как `input_iterator_tag` (`:L47`), хотя есть `operator--`, поэтому стандартные алгоритмы, требующие forward-итераторов, неприменимы. Любая вставка и удаление **инвалидируют все ссылки и итераторы** (итератор хранит индекс, а не указатель: после вставки он остаётся «валидным», но может указывать на другой элемент).

Если `pair<Key,Value>` не `nothrow` перемещаем, вставка идёт через построение нового буфера из копий (`src/engine/utilsModule/containers/flatMap.h:L224-L231`, статическая проверка `SafeMove` - `:L16-L18`): strong-гарантия оплачена копированием.

!!! abstract "Теория"
    Flat-map против `std::map`/`unordered_map`: поиск в отсортированном массиве выигрывает у дерева на малых и средних n из-за локальности кэша; вставка проигрывает из-за O(n) сдвига. Практика индустрии - `boost::container::flat_map`, `absl::btree_map`, `llvm::SmallDenseMap`. Доклад: Chandler Carruth, «Efficiency with Algorithms, Performance with Data Structures», CppCon 2014.

### 4.2 `SmallVector`

`SmallVector<T,N,Alloc>` хранит до `N` элементов внутри объекта, при переполнении переходит на кучу, выделяя через `Allocator`. Поддерживает `N = 0`, over-aligned типы и move-only `T`; при релокации использует `std::move_if_noexcept` (константа `NothrowRelocation` - `src/engine/utilsModule/containers/smallVector.h:L25-L33`). Важное отличие от `std::vector`: `clear` и `erase` **не возвращаются** во внутренний буфер, это делает только явный `shrink_to_fit()` (`src/engine/utilsModule/containers/smallVector.h:L259-L266`). `is_inline()` проверяет `mData == inlineData()` (`:L171-L173`).

Требования к аллокатору: сырые указатели и несбрасывающие деструкторы (`static_assert` в `:L19-L22`).

### 4.3 `ChunkedVector` и `ChunkList`

Вектор «блоков» по `ChunkSize` (по умолчанию 100) элементов: `blocks[i / ChunkSize][i % ChunkSize]` - O(1) доступ (`src/engine/utilsModule/containers/chunkedVector.h:L265-L270`). Рост выделяет новый блок и не трогает старые, поэтому **адреса элементов стабильны**, а существующие итераторы валидны (кроме `end()`) - `emplace_back` `:L166-L178`. Есть `chunk(i)` - `std::span` на один блок (`:L294-L305`); `pop_back` и `clear` допустимы, вставки в середину нет. `ChunkList` - тонкий фасад для старых объявлений (`CONT` оставлен для совместимости) с `StlAllocator<T, Category::Component>` и методами `moveFrom/moveTo` (`src/engine/utilsModule/chunkList.h:L8-L20`).

Потребитель - массив компонентов ECS: `using Storage = UTILS::ChunkList<T, CONT, CHUNK_SIZE>` (`src/engine/ecsModule/componentArray.h:L16`). Для пакетных операций миграции компонентов между архетипами `ChunkedVector` получил набор trivially-copyable методов: `append_trivial_range_reserved`, `append_trivial_fill_reserved`, `erase_trivial_range_unordered` (заполняет дыру хвостом, порядок оставшихся не сохраняется), `append_trivial_rows_reserved` и `append_trivial_gather_reserved`; они `noexcept` и требуют, чтобы вызывающий заранее зарезервировал место (`src/engine/ecsModule/componentArray.h:L301-L335`). Вероятная причина выбора - стабильность адресов компонентов для ссылок и `WeakPtr` (вывод, см. [ECS, E2.2](../core/ecs.md)).

!!! warning "Не подтверждено"
    Какие именно инварианты ECS опираются на стабильность адресов `ChunkList` (а какие переживают swap-and-pop) на этой странице не прослежено; см. E2.2.

### 4.4 `StringPool`, `Identifier`, `InternedNameMap`

`BasicStringPool::intern(text)` ищет строку в `unordered_map<string_view, uint32>`; если нет, копирует байты **с терминирующим нулём** в арену `MonotonicAllocator` и публикует индекс (`src/engine/utilsModule/stringPool.h:L34-L57`). Возвращаемые `string_view` живут, пока жив пул (арена не освобождает страницы), ключи хэш-таблицы - сами эти представления. Перед выделением резервируется `mEntries`, чтобы публикация не могла бросить исключение между вставками (`:L41-L43`, комментарий `:L50-L52`).

Идентификатор - пара `(токен пула, индекс)`:

```cpp
// src/engine/utilsModule/identifier.h:L26-L35
	constexpr Id<StringEntryTag> entry() const noexcept {
		return mEntry;
	}
	constexpr auto operator<=>(const Identifier&) const noexcept = default;

private:
	std::uint32_t mPool = 0;
	Id<StringEntryTag> mEntry;
};
static_assert(sizeof(Identifier) == 8);
```

Токен выдаётся от статического `IdSequence` и начинается с 1 (`src/engine/utilsModule/stringPool.h:L14-L17`), поэтому нулевой токен означает «пустой идентификатор», а идентификаторы разных пулов никогда не равны. Комментарий в `src/engine/utilsModule/identifier.h:L7-L8` фиксирует: идентификатор - process-local символ, сериализуется **строка**, не значение.

`SynchronizedStringPool` защищает пул `shared_mutex`: `find` и `view` берут разделяемую блокировку, `intern` - эксклюзивную (`src/engine/utilsModule/stringPool.h:L93-L116`). Нюанс: `intern` берёт эксклюзивную блокировку и тогда, когда строка уже есть, поэтому для читающей нагрузки лучше сначала `find` (эта оптимизация в коде не применена; `InternedNameMap::operator[]` всегда зовёт `intern`).

`InternedNameMap<V>` = `shared_ptr<SynchronizedStringPool>` + `FlatMap<Identifier,V>`: поиск по имени `find`'ится в пуле и затем бинарно в карте (`src/engine/utilsModule/containers/internedNameMap.h:L36-L67`). Потребитель - структура `ShaderReflection` (`src/engine/renderModule/backends/interface/reflectionStructs.h:L95`): `UTILS::InternedNameMap<size_t> mNameToUniforms;` (`src/engine/renderModule/backends/interface/reflectionStructs.h:L152`).

!!! abstract "Теория"
    Интернирование строк - классический приём компиляторов (символьная таблица) и движков (`FName` в Unreal, `StringId` у Gregory, *Game Engine Architecture*, 3rd ed., раздел «String Classes and Hashed String Ids»). Выигрыш: сравнение строк за O(1) по идентификатору.

### 4.5 `Id`, `IdSequence`, `IdGenerator`

`Id<Tag, Rep>` - сильно типизированный целый: ноль допустим, максимальное значение `Rep` - признак «недействителен» (`src/engine/utilsModule/idGenerator.h:L10-L12`, `:L29-L34`). Явные конструкторы и проверяемые преобразования (`std::in_range`) исключают молчаливое усечение.

`IdSequence::next()` - CAS-цикл `compare_exchange_weak` с `memory_order_relaxed`; при превышении `Last` бросает `std::overflow_error` (`src/engine/utilsModule/idGenerator.h:L58-L74`). `observeLoaded(id)` «догоняет» счётчик после загрузки из файла, чтобы новые идентификаторы не совпали с загруженными (`:L76-L86`); комментарий признаёт, что дубликаты загруженных значений это не обнаруживает (`:L52`). `IdGenerator<T>` - база с общим для типа `T` статическим диапазоном `[0, INT_MAX]` (`IdDomain`, `:L92-L96`), потому что «legacy-код сериализует идентификаторы через знаковый int».

Следствие, видимое в `event.h`: `Event<Args...>` наследует `IdGenerator<Event<>>`, то есть **все** события всех сигнатур делят одну последовательность `Id<Event<>>` (`src/engine/utilsModule/event.h:L16`).

### 4.6 Интерфейс аллокатора и семь реализаций

`IAllocator` определяет `allocate(bytes)`, `allocate(bytes, alignment)` (по умолчанию бросает `bad_alloc` для выравнивания больше `max_align_t`), `deallocate`, `stats()` и флаг `tracksAllocations()` (чтобы слоистые арены не считали одну и ту же память дважды) - `src/engine/utilsModule/memory/allocator.h:L20-L40`. Категории: `General, Node, Component, Texture, Mesh, Model, Shader, Material, Audio, Skeleton, Font` (+`Count`) - `:L11`. Вспомогательные функции проверяют переполнение и степень двойки (`:L42-L66`).

| Аллокатор | Файл:строки | Выделение | Освобождение | Особенности |
|---|---|---|---|---|
| `HeapAllocator` | `src/engine/utilsModule/memory/heapAllocator.h:L9-L38` | O(1) + `malloc` | O(1) + `free` | Заголовок `{base,size}` перед блоком для выровненного `free` |
| `LinearAllocator` | `src/engine/utilsModule/memory/linearAllocator.h:L6-L45` | O(1) bump | no-op | `reset()` O(1); фиксированная ёмкость; при нехватке `bad_alloc` |
| `StackAllocator` | `src/engine/utilsModule/memory/stackAllocator.h:L7-L74` | O(1) амортиз. | O(1), только LIFO | `Marker`+`rewind`; не-LIFO даёт `logic_error`; счётчик поколений против устаревших маркеров |
| `PoolAllocator` | `src/engine/utilsModule/memory/poolAllocator.h:L10-L115` | O(страниц) | O(страниц) | Список свободных слотов, но `locate()` линейно обходит страницы; ловит double free |
| `FreeListAllocator` | `src/engine/utilsModule/memory/freeListAllocator.h:L7-L160` | O(свободных блоков) | O(свободных блоков + страниц) | Список в порядке адресов, FirstFit/BestFit, слияние соседей **в пределах одной страницы** |
| `MonotonicAllocator` | `src/engine/utilsModule/memory/monotonicAllocator.h:L10-L116` | O(1) амортиз. | no-op | Страницы, бюджет в байтах, `reset()` O(страниц), `release()` |
| `ScratchMemory` | `src/engine/utilsModule/memory/monotonicAllocator.h:L118-L141` | как арена | - | `reset()` бросает, если остались потребители (`use_count != 1`) |

Комплексность `PoolAllocator`: идея пула - O(1), но реализация в `allocate` и `deallocate` вызывает `locate()` для установки флага живого слота (`src/engine/utilsModule/memory/poolAllocator.h:L49-L50`, `:L86-L94`):

```cpp
// src/engine/utilsModule/memory/poolAllocator.h:L86-L94
	std::pair<Page*, std::size_t> locate(const void* ptr) noexcept {
		const auto address = reinterpret_cast<std::uintptr_t>(ptr);
		for (auto& page : mPages) {
			const auto base = reinterpret_cast<std::uintptr_t>(page.data);
			if (address >= base && address - base < mStride * mObjectsPerPage && (address - base) % mStride == 0)
				return { &page, (address - base) / mStride };
		}
		return { nullptr, 0 };
	}
```

За это пул получает безопасность (обнаружение чужого указателя и double free через вектор флагов `live`), но платит O(числа страниц) на операцию. При 128 слотах на страницу и тысячах объектов это десятки итераций на каждый вызов.

!!! abstract "Теория"
    Семейство «линейный / стековый / пул / free list» разобрано в Gregory, *Game Engine Architecture*, 3rd ed., глава «Memory Management» (раздел «Dynamic Memory Allocation»). Здесь код адаптирован из репозитория mtrebi/memory-allocators (MIT) - см. комментарий в заголовках, например `src/engine/utilsModule/memory/stackAllocator.h:L2`. Первоисточник идеи арен - D. Hanson, «Fast Allocation and Deallocation of Memory Based on Object Lifetimes», Software: Practice and Experience, 1990.

`FreeListAllocator` выбирает блок первым подходящим или лучшим по размеру остатка (`find`-лямбда - `src/engine/utilsModule/memory/freeListAllocator.h:L41-L56`), делит найденный блок и хранит перед пользовательским указателем `Header{blockBytes,padding}`; при освобождении блок вставляется в список по адресу и сливается с соседями только если оба в одной странице (`samePage` - O(страниц), `:L113-L121`, `insert` - `:L122-L141`), потому что смежные `malloc`-блоки не обязаны быть смежными по смыслу.

`MonotonicAllocator` просматривает страницы начиная с `mCurrent` и ищет место, при отсутствии выделяет новую страницу не меньше запрошенного размера и сверяется с бюджетом: `capacity > mBudget - mReserved` -> `bad_alloc` (`src/engine/utilsModule/memory/monotonicAllocator.h:L42-L77`). Это арена с жёстким лимитом - основа `StringPool`. Логические выделения арена записывает в `AllocationTracker` только если её upstream сам не отслеживает выделения (`mTrackLogical`, `src/engine/utilsModule/memory/monotonicAllocator.h:L26`, `:L56-L58`), а при `reset()` снимает все записи группой (`:L84-L86`) - это и есть назначение флага `tracksAllocations()`.

**`FrameArena`** (новое). Тонкая обёртка над `MonotonicAllocator` для данных одного кадра: конструктор принимает размер страницы (64 KiB по умолчанию), бюджет и необязательный upstream (иначе - `HeapAllocator` в `OptionalProfiledAllocator`), `domain()` отдаёт `shared_ptr<IAllocator>` для контейнеров, `reset()` бросает `logic_error`, пока домен держит хоть один потребитель (`use_count() != 1`), и сохраняет страницы для следующего кадра (`src/engine/utilsModule/memory/frameArena.h:L11-L29`, `src/engine/utilsModule/memory/frameArena.cpp:L5-L30`). `FrameArena::heapDomain()` - общий статический `HeapAllocator` для случаев, когда арена не передана. Потребитель - рендерер: `GameRenderer::mDrawableArena` сбрасывается в начале подготовки кадра, а контейнеры списков drawable берут её домен (`src/engine/renderModule/gameRenderer.cpp:L627-L628`, `src/engine/renderModule/drawable.cpp:L9`). Правило из комментария: потоки, использующие память арены, нужно присоединить до разрушения потребителей и сброса.

### 4.7 Декораторы: `ProfiledAllocator`, `SynchronizedAllocator`

`ProfiledAllocator<A,Cat>` оборачивает аллокатор: при `IKIGAI_ENABLE_MEMORY_TRACKING` вносит запись `{ptr, this, bytes, alignment, Cat}` в `AllocationTracker` (`src/engine/utilsModule/memory/allocationTracker.h:L37-L57`) после успешного выделения и **снимает запись до** освобождения (чтобы адрес не мог быть переиспользован другим потоком, пока старая запись жива; при исключении запись возвращается) - `src/engine/utilsModule/memory/profiledAllocator.h:L17-L51`. Без флага `OptionalProfiledAllocator<A,Cat>` просто псевдоним `A` и накладных расходов нет (`:L67-L71`). Флаг по умолчанию выключен (`option(IKIGAI_ENABLE_MEMORY_TRACKING ... OFF)` - `cmake/MemoryTracking.cmake:L3`, значение 0 по умолчанию в `src/engine/utilsModule/memory/allocationTracker.h:L12-L14`).

`SynchronizedAllocator<A>` - `std::mutex` вокруг каждого вызова (`src/engine/utilsModule/memory/resourceAllocator.h:L12-L40`). Готовые доменные фабрики: `ObjectAllocator<T,Cat>()` = синхронизированный пул из слотов `sizeof(T)` по 128 на страницу, `BufferAllocator<Cat>()` = синхронизированный free list; оба - шаблоны функций с локальным `static shared_ptr` (`:L42-L51`), то есть **по одному домену и одному мьютексу на каждое значение шаблонного параметра** (`Category` или пара `T, Category`), а не один общий на процесс.

### 4.8 `StlAllocator` и `MakeShared`

`StlAllocator<T,Cat>` - stateful STL-аллокатор: держит `shared_ptr<IAllocator>` («домен»), `is_always_equal = false`, при `rebind` сохраняет категорию, равенство - равенство доменов (`src/engine/utilsModule/memory/resourceAllocator.h:L55-L111`). Конструктор по умолчанию берёт `BufferAllocator<Tag>()`. Условие «move-конструкция оставляет оба аллокатора на одном валидном домене» нужно, потому что отладочные прокси MSVC могут обратиться к moved-from аллокатору (комментарий `:L84-L85`).

`MakeSharedWithDeleter` выделяет память **под объект** в пуле `ObjectAllocator<T,Cat>` (или в переданном аллокаторе), создаёт `T` через placement new и возвращает `shared_ptr` с кастомным deleter и **control block**, выделенным через `StlAllocator<byte>` (`src/engine/utilsModule/memory/resourceAllocator.h:L113-L148`). Особенность: пользовательский колбэк deleter-а - только уведомление, а `~T()` и освобождение памяти выполняются всегда (`:L135-L146`). `MakeShared<T,Cat>(args...)` - вариант без колбэка. Применяется для текстур и шейдеров бэкендов: `MEMORY::MakeShared<ShaderGl, Category::Shader>(res)` (`src/engine/renderModule/backends/gl/shaderGl.cpp:L77`), `MakeShared<TextureDx12, Category::Texture>` (`src/engine/renderModule/backends/dx12/driverDx12.cpp:L1891`).

`Memory::Allocate/Reallocate/Deallocate` - тонкая обёртка над глобальным синхронизированным `HeapAllocator`; `Reallocate` = allocate + `memcpy` + free и при ошибке сохраняет исходный блок (`src/engine/utilsModule/memory/memory.cpp:L5-L30`). `ObjectPool<T,Cat>` - типизированный пул фиксированной ёмкости: `Spawn` возвращает `nullptr` при исчерпании, `Destroy` ищет указатель линейно в `std::vector` (`std::find`, O(n)) и удаляет swap-and-pop (`src/engine/utilsModule/memory/objectPool.h:L18-L63`).

### 4.9 События

```mermaid
sequenceDiagram
    autonumber
    participant P as Producer
    participant B as EventBroadcaster
    participant M as mEventMap (под mutex)
    participant H as Handler
    P->>B: run(msg, payload, IMMEDIATELY)
    B->>M: lock, скопировать handlers
    B-->>B: unlock
    B->>H: handler(msg, payload) для каждой копии
    P->>B: run(msg, payload, DEFERRED)
    B->>M: lock, если есть слушатели - положить в очередь
    P->>B: runDeferred()
    B->>M: lock, переместить очередь, собрать handlers
    B->>H: вызвать вне блокировки
```

`EventBroadcaster::run` копирует список обработчиков под блокировкой и **вызывает их уже вне блокировки** (`src/engine/utilsModule/event.h:L87-L108`), поэтому обработчик может безопасно подписываться и отписываться. Цена: отписанный во время `run` обработчик всё равно будет вызван из копии. Для `DEFERRED` сообщение ставится в очередь **только если в момент вызова есть слушатели**; список обработчиков для него вычисляется в момент `runDeferred()` (`:L93-L99`, `:L110-L141`). Полезная нагрузка - `unordered_map<string, std::any>`.

`Event<Args...>` проще: `std::map<ID, Callback>` без блокировки; `run` итерирует карту напрямую (`src/engine/utilsModule/event.h:L35-L39`). Если колбэк удалит собственный ключ (`removeListener`), итератор цикла окажется недействительным; потокобезопасности нет вообще.

### 4.10 `LockFreeQueue` (только SPSC)

Односвязный список с узлом-страж ( `mFirst` ) и повторным использованием освобождённых узлов. Роли указателей:

- производитель владеет `mFirst` и `mList` (список свободных узлов) и пишет `mLast`;
- потребитель пишет только `mBeforeNext`.

`push` берёт узел из `mList` или аллоцирует, присоединяет в хвост, публикует `mLast.store(..., release)`, затем возвращает в `mList` все узлы до `mBeforeNext` (`src/engine/utilsModule/lockFreeQueue.h:L20-L50`). `pop` читает `mLast` (acquire), сравнивает с `mBeforeNext` и перемещает значение из `before_next->mNext` (`:L52-L66`). В коде нет ни одной RMW-операции, то есть корректность построена на том, что у каждого указателя ровно один пишущий поток.

!!! info "Вывод"
    По структуре это строго single-producer / single-consumer: два производителя одновременно меняют `mFirst`/`mList`/`mLast->mNext` без синхронизации, а два потребителя читают и двигают `mBeforeNext` неатомарно относительно друг друга. Защиты от ABA нет, но SPSC она и не нужна. Как MPMC эту очередь преподавать нельзя. В `src/` и `testModule/` потребителей `LockFreeQueue` не найдено (поиск по имени).

Интересный урок: сравните с MPMC-очередью Вьюкова (D. Vyukov, «Bounded MPMC queue», 1024cores.net) и с `moodycamel::ConcurrentQueue`.

### 4.11 `unique_any` и `Result`

`unique_any` - move-only «любое значение»: объекты размером до `3 * sizeof(void*)` с nothrow-перемещением хранятся в буфере внутри, остальные - в куче; vtable из ссылок на статические функции (`src/engine/utilsModule/uniqueAny.h:L9-L35`, `:L42`). Имя класса в коде - `unique_any` (не `UniqueAny`), потребителей в `src/` нет.

`Result<T,E>` - `std::variant<Ok<T>, Err<E>>` с `map`, `mapErr`, `unwrapOr`; `unwrap()` на ошибке **бросает значение ошибки** (`throw err().value()`), а не исключение-обёртку, `unwrapErr()` на успехе - значение успеха (`src/engine/utilsModule/result.h:L116-L128`). Используется загрузчиком JSON (`src/engine/resourceModule/jsonLoader.h`), корутинами (`src/engine/coroutineModule/task.h`) и компонентами.

### 4.12 `enum.h`: `IKIGAI_ENUM` и побитовые операторы

`IKIGAI_ENUM(T, A, B = 5, C)` объявляет `enum class T : int` и специализирует `isEnum<T>`, `Max<T>` (число перечислителей по запятым в `#__VA_ARGS__`) и `Tokens<T>` - `constexpr` массив пар «имя - значение», полученный разбором строки макроса на этапе компиляции (`consteval tokenize_enum`) - `src/engine/utilsModule/enum.h:L45-L64`, `:L95-L100`. `enumToString(e)` и `stringToEnum<E>(s)` линейно ищут по этому массиву (`:L67-L92`); неизвестное имя даёт `numeric_limits<int>::min()`, а не ошибку (`:L87`). Разбор числа в `to_num` понимает только десятичные литералы, выражения вида `1 << 3` или `A | B` не поддерживаются (`:L30-L40`).

!!! warning "Не подтверждено"
    `IKIGAI_ENUM` / `IKIGAI_ENUM_NS` в `src/` потребителей не имеют (поиск по имени макроса находит только `enum.h`). Работает ли разбор на всех целевых компиляторах (MSVC/Clang/GCC в режиме C++20), не проверялось.

Макрос `DEFINE_ENUM_CLASS_BITWISE_OPERATORS(Enum)` определяет операторы `|`, `&`, `^`, `~` и составные присваивания. Обычные операторы корректны, составные - нет:

```cpp
// src/engine/utilsModule/enum.h:L119-L121
	inline Enum& operator|=(Enum& Lhs, Enum Rhs) {
		return Lhs = static_cast<Enum>(static_cast<std::underlying_type_t<Enum>>(Lhs) | static_cast<std::underlying_type_t<Enum>>(Lhs));
	}
```

!!! bug "Подозрение"
    В `operator|=`, `operator&=` и `operator^=` второй операнд - `Lhs`, а не `Rhs` (`src/engine/utilsModule/enum.h:L125-L133`). Алгебра: \( x\,|\,x = x \) и \( x\,\&\,x = x \), поэтому `a |= b` и `a &= b` ничего не меняют, а \( x\oplus x = 0 \) - `a ^= b` обнуляет `a`. Макрос применён один раз: `DEFINE_ENUM_CLASS_BITWISE_OPERATORS(Color)` (`src/engine/renderModule/backends/interface/renderEnums.h:L139`); составных присваиваний над `Color` в `src/engine/renderModule` не найдено, а используется `&` (например `src/engine/renderModule/backends/dx12/driverDx12.cpp:L2030`). Для `CullingOptions` в `render.h` написаны отдельные, корректные операторы (`src/engine/renderModule/render.h:L707-L719`). Эффект - потенциальная ловушка для будущих использований макроса.

## 5. Жизненный цикл ключевых объектов

- **Арена и строки.** `StringPool` создаёт `MonotonicAllocator`, который берёт страницы у домена (`BufferAllocator` по умолчанию). Страницы освобождаются только при разрушении пула; `string_view` из `view()` не должен пережить пул (`src/engine/utilsModule/stringPool.h:L18-L19`).
- **Идентификатор.** Не владеет пулом и не продлевает ему жизнь (`src/engine/utilsModule/identifier.h:L7-L8`).
- **`MakeShared`-объект.** Нужен `shared_ptr<IAllocator>` для фабричного пула: он хранится в лямбде-deleter-е (`owner`), поэтому пул переживает все объекты (`src/engine/utilsModule/memory/resourceAllocator.h:L115-L134`).
- **Арены.** `MonotonicAllocator::reset()` сбрасывает смещения страниц и записи в `AllocationTracker`, но не вызывает деструкторы: потребители должны быть разрушены раньше (комментарий `src/engine/utilsModule/memory/monotonicAllocator.h:L6-L9`).
- **`ObjectPool`.** Деструктор и `clear()` вызывают `~T()` у всех живых объектов (`src/engine/utilsModule/memory/objectPool.h:L58-L63`).

## 6. Практические примеры

Кто что реально использует (по поиску имён в `src/` и `testModule/`, исключая сами файлы реализации):

| Тип | Потребители |
|---|---|
| `ChunkList` / `ChunkedVector` | `src/engine/ecsModule/componentArray.h:L16`; `ChunkedVector` напрямую - `testModule/benchmarks/ecs/targetAllocation.cpp:L16` |
| `InternedNameMap` + `FlatMap` + `StringPool` | `src/engine/renderModule/backends/interface/reflectionStructs.h:L152` |
| `MakeShared` + `ObjectAllocator` | бэкенды GL/DX12 (`src/engine/renderModule/backends/gl/shaderGl.cpp:L77`) |
| `EventBroadcaster` | `src/engine/coreModule/core/core.h`, `src/engine/coreModule/core/core.cpp`, `src/engine/utilsModule/animation.cpp` |
| `Result` | `src/engine/resourceModule/jsonLoader.h`, `src/engine/coroutineModule/task.h` |
| `SmallVector` | `src/engine/coreModule/ecs/systems/particleSimulationSystem.cpp:L116`, `src/engine/renderModule/backends/vk/driverVk.h:L249` (появились после черновика) |
| `FrameArena` | `src/engine/renderModule/gameRenderer.h:L511` (`mDrawableArena`, сброс каждый кадр в `src/engine/renderModule/gameRenderer.cpp:L627`), `src/engine/renderModule/drawable.cpp:L9`, `src/engine/renderModule/sceneRenderData.cpp:L361` |
| `FlatMap` (кроме `InternedNameMap`), `unique_any`, `LockFreeQueue`, `StackAllocator`, `LinearAllocator`, `ObjectPool`, `ScratchMemory`, `IKIGAI_ENUM` | в `src/` и `testModule/` вне собственных заголовков не найдено |

Отдельных тестов контейнеров и аллокаторов в дереве нет: `utils/tests/cmake/Containers.cmake` удалён, а опция `IKIGAI_MEMORY_TESTS` убрана из `cmake/Memory.cmake` совсем (раньше она завершала конфигурацию ошибкой; теперь `cmake/Memory.cmake:L1-L30` только подключает `MemoryTracking.cmake` и описывает цель `ikigai_memory`). В `testModule/unit` есть каталоги `ai`, `coroutine`, `ecs`, `math`, `particle`, `physics`, `physics2d`, `reflection`, `renderGraph`, `scene`, `task`, `utils`, `vfs`; ни в одном из них имена `FlatMap`, `SmallVector`, `ChunkedVector`, `PoolAllocator`, `FreeListAllocator`, `MonotonicAllocator`, `StringPool` и `FrameArena` не встречаются (поиск по `testModule`, не считая бенчмарка `testModule/benchmarks/ecs/targetAllocation.cpp`). Покрытие самих контейнеров тестами не найдено.

Пример использования `InternedNameMap` (по API, `src/engine/utilsModule/containers/internedNameMap.h:L36-L67`):

```cpp
UTILS::InternedNameMap<size_t> uniforms;
uniforms["u_viewProj"] = 3;                 // intern + FlatMap::try_emplace
const bool known = uniforms.contains("u_model");   // find в пуле, затем lower_bound
```

## 7. Конфигурация

| Ключ | Где | Эффект |
|---|---|---|
| `IKIGAI_ENABLE_MEMORY_TRACKING` (CMake, OFF) | `cmake/MemoryTracking.cmake:L3`, `:L6-L8` | Включает `ProfiledAllocator` и реестр в `AllocationTracker`; передаётся как compile definition через интерфейсную цель `ikigai_memory_tracking`, чтобы значение совпадало во всех целях |
| `IKIGAI_MEMORY_TESTS` | - | Опция удалена из `cmake/Memory.cmake`; упоминается только в `docs/handbook/engine/reference/cli-cmake-env.md` |
| Размер страницы/бюджет | аргументы конструкторов `MonotonicAllocator`, `FreeListAllocator` (64 KiB), `PoolAllocator` (128 слотов) | Параметры времени создания, не файлов конфигурации |

## 8. Ограничения и типичные ошибки

- **`FlatMap`**: вставка и удаление O(n); все ссылки и итераторы инвалидируются; итераторы - input.
- **`PoolAllocator::locate` и `FreeListAllocator::samePage`** - O(страниц); `FreeListAllocator` - O(свободных блоков) на каждое выделение. Под `SynchronizedAllocator` (так создаётся `BufferAllocator`) это mutex на каждую `Category`: аллокации через `StlAllocator` одной и той же категории (по умолчанию `General`, в том числе пулы строк и `FlatMap` по умолчанию) сериализуются между потоками, разные категории - нет.
- **Арены** (`LinearAllocator`, `MonotonicAllocator`): `deallocate` - no-op; `ScratchMemory::reset()` бросает исключение при живых потребителях (`src/engine/utilsModule/memory/monotonicAllocator.h:L129-L134`).
- **`Event::run`**: удаление текущего ключа из колбэка недопустимо; нет защиты от повторного входа.
- **`EventBroadcaster::run(..., DEFERRED)`** молча теряет сообщение, если слушателей в момент вызова нет.
- **`SynchronizedStringPool::intern`** захватывает эксклюзивный замок даже для уже известных строк.
- **`StringPool`**: нет удаления и `reset`, пул только растёт; сравнение байтовое и регистрозависимое, без нормализации путей/Unicode (`src/engine/utilsModule/stringPool.h:L18-L19`).
- **`IKIGAI_ENUM`**: неизвестная строка превращается в `INT_MIN`.
- **Составные операторы `DEFINE_ENUM_CLASS_BITWISE_OPERATORS`** - см. подозрение выше.
- **`Result::unwrap`** бросает значение ошибки произвольного типа, что затрудняет перехват через `std::exception`.

## 9. Связанные уроки курса

- [Аллокаторы](../../course/c1-architecture/allocators.md) - линейный, стековый, пул, free list; арены; STL-адаптер.
- [Хранилище ECS](../../course/c1-architecture/ecs-storage.md) - зачем стабильные адреса (`ChunkedVector`).
- [Рефлексия и кодогенерация](../../course/c1-architecture/reflection-codegen.md) - соседний механизм «отражения» (макросы `IKI_*`, страница E3.1).
- Смежные страницы: [математика](math.md), [профилирование (MemoryProfiler)](profiling.md), [spatial](spatial.md).
