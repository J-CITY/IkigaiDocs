---
title: "C1.2 Хранение компонентов в ECS"
description: "AoS и SoA, archetype-таблицы и sparse set, swap-and-pop, поколения и устаревшие ссылки, эпохи доступа к хранилищу и WeakPtr; сравнение с Unity DOTS, EnTT, Bevy и flecs"
verified_at: 8759b97a
---

# C1.2 Хранение компонентов в ECS

Предыдущий урок ([C1.1](game-loop.md)) показал, **когда** вызываются системы. Здесь разберём, **что** они читают: как лежат в памяти компоненты, как найти компонент сущности и как не получить «висячую» ссылку после удаления. Следующий урок ([C1.3](system-scheduling.md)) строит на этом расписание. Справочные описания: [ECS](../../engine/core/ecs.md) и [Objects и компоненты](../../engine/core/objects-components.md).

Предпосылки: знание кэша процессора (строка кэша 64 байта), `std::vector` и `std::unordered_map`.

## 1. Задача

Сцена игры — десятки тысяч объектов, у каждого от одного до десятка компонентов (трансформ, меш, коллайдер, скрипт). Три операции встречаются постоянно, и у них конфликтующие требования.

1. **Обойти все компоненты типа \(T\)** (или пересечение нескольких типов) каждый кадр. Нужна максимальная скорость чтения: плотные массивы, предсказуемый доступ.
2. **Найти компонент типа \(T\) у заданной сущности.** Нужен быстрый произвольный доступ.
3. **Добавить или удалить компонент.** Нужна дешёвая структурная правка, не ломающая остальное.

Ни одна раскладка не выигрывает везде. Урок разбирает две основные (archetype и sparse set), показывает, какую из них реально использует IkigaiEngine, и какая защита от устаревших ссылок нужна независимо от выбора.

## 2. Базовые понятия

- **Сущность (entity)** — идентификатор без данных. В движке это `Entity`, обёртка над `Id<Entity>` в диапазоне \([1, 2^{31}-1]\) (`src/engine/ecsModule/entityManager.h:L7-L38`).
- **Компонент** — структура данных, привязанная к сущности. Не больше одного компонента каждого типа на сущность.
- **AoS (Array of Structures)** — массив записей: `[{x,y,z,hp}, {x,y,z,hp}, ...]`. Все поля одной записи рядом.
- **SoA (Structure of Arrays)** — отдельный массив на поле: `x[]`, `y[]`, `z[]`, `hp[]`. Все значения одного поля рядом.
- **Колонка (column)** — массив значений одного типа компонента. В ECS «компонент = структура», поэтому колонка — это AoS на уровне компонента, а набор колонок — SoA на уровне сущности.
- **Строка (row)** — индекс элемента в колонке.
- **Archetype** — множество сущностей с одним и тем же **набором типов** компонентов. Каждому набору соответствует таблица из колонок. Сигнатура архетипа — битовая маска типов (`Signature mMask`, `src/engine/ecsModule/componentManager.h:L53`).
- **Sparse set** — структура «разреженный индекс + плотный массив». Индекс по ID сущности отвечает «в какой строке плотного массива лежит значение», а плотный массив хранит значения подряд.
- **Swap-and-pop** — удаление элемента из плотного массива заменой на последний и уменьшением размера на 1. Порядок не сохраняется, зато стоимость \(O(1)\).
- **Generation (поколение)** — счётчик, который увеличивается при каждом «рождении» слота. Пара (ID, generation) в handle позволяет отличить новую сущность на месте старой.

!!! abstract "Теория"
    Sparse set как структура данных описана в Preston Briggs, Linda Torczon, «An efficient representation for sparse sets», ACM Letters on Programming Languages and Systems, 2(1–4), 1993. Bevy называет два режима хранения `Table` и `SparseSet` (`bevy_ecs::component::StorageType`); о раскладке архетипов подробно рассказывает Sander Mertens, «Building an ECS #2: Archetypes and Vectorization» (2020, серия статей на Medium).

## 3. Математика

### 3.1 Полезные байты на строку кэша

Пусть компонент занимает \(s\) байт, система читает из него \(u\) байт (часть полей), строка кэша имеет \(L=64\) байта. При последовательном обходе \(n\) компонентов через AoS-колонку процессор загружает примерно \(\lceil n s / L\rceil\) строк, а полезны из них только доли \(u/s\):

\[
\eta_{AoS}=\frac{u}{s},\qquad \eta_{SoA}\approx 1,
\]

где \(\eta\) — доля полезных байт среди загруженных. Для SoA система, читающая поле целиком, загружает только нужный массив. Пример: компонент размером \(s=96\) байт, а системе нужна только позиция \(u=12\) байт: \(\eta_{AoS}=12/96=0{,}125\), то есть 87,5% трафика памяти уходит впустую.

Однако SoA-разбиение полей одного компонента увеличивает число потоков чтения и усложняет код. ECS обычно останавливается на «SoA по компонентам»: каждое поле — отдельный тип компонента, если оно читается отдельно от других. Какая колонка «горячая», решает проектировщик компонентов, а не хранилище.

### 3.2 Стоимость обхода

Для запроса по \(k\) компонентам и \(m\) совпавших сущностей:

- **Archetype.** Нужно найти все таблицы, чья сигнатура содержит нужные типы (\(A\) подходящих таблиц), и пройти колонки подряд: \(T_{query}\approx A\cdot c_{match}+m\cdot k\cdot c_{read}\). Слагаемое с \(m\) имеет линейный доступ, так как значения всех \(k\) колонок в одной таблице идут в одинаковом порядке строк.
- **Sparse set (пересечение).** Выбираем самый маленький пул из \(k\) (его размер \(m_{min}\)), обходим его плотный массив, а в остальных \(k-1\) пулах ищем строку по ID: \(T_{query}\approx m_{min}\,(c_{read}+(k-1)(c_{probe}+c_{read}))\). Каждый поиск — несколько зависимых чтений памяти (индекс, затем значение), то есть вероятный промах кэша.

Поэтому архетипы выигрывают при частых обходах с одним и тем же набором типов, а sparse set — при частой смене набора.

### 3.3 Стоимость смены состава

- **Archetype.** Добавление компонента меняет сигнатуру, значит, сущность переезжает в другую таблицу. Нужно скопировать \(q\) существующих колонок и освободить строку в исходной: \(T_{move}\approx q\cdot c_{copy}+O(1)\) (swap-and-pop в каждой колонке). Чем толще сущность, тем дороже.
- **Sparse set.** Добавление — запись в конец плотного массива и в индекс: \(O(1)\), других типов не касается.

### 3.4 Swap-and-pop и порядок строк

Пусть плотный массив \(D[0..n-1]\), удаляем строку \(i\). Операция:

\[
D[i]\leftarrow D[n-1],\qquad n\leftarrow n-1,\qquad \text{index}[\text{entity}(D[i])]\leftarrow i.
\]

Три следствия.

1. Стоимость \(O(1)\) и нет сдвига хвоста. Для вектора с сохранением порядка было бы \(O(n-i)\).
2. Строка последнего элемента изменилась: любой сохранённый **номер строки** или **указатель на элемент** теперь указывает на другую сущность или за пределы массива.
3. Если удалять во время прямого обхода \(i=0,1,\dots\), то при удалении текущего \(i\) на его место встаёт ещё не посещённый элемент \(n-1\), а итератор уходит к \(i+1\): элемент \(n-1\) пропущен. Поэтому структурные правки во время обхода запрещены (раздел 5.5).

### 3.5 Вероятность ложного срабатывания handle

Пара (ID, generation) помогает, пока поколение не может повториться. Если поколение — монотонный 64-битный счётчик, то повторное значение появится не раньше чем через \(2^{64}\) регистраций. При \(10^{9}\) регистраций в секунду это \(2^{64}/10^{9}\approx 1{,}8\cdot10^{10}\) с, то есть около 585 лет. Значит ложное «живой» для устаревшего handle невозможно практически, а при исчерпании счётчик должен выдать ошибку, а не переполниться. Именно так сделано в движке (раздел 5.4).

## 4. Алгоритм по шагам

**Sparse set: вставка, поиск, удаление.**

```text
insert(id, value):                       # O(1) амортизированно
  row = dense.size()
  index[id] = row + 1                    # 0 означает «нет»
  dense.push_back(value); owner.push_back(id)

find(id):                                # O(1), несколько зависимых чтений
  r = index[id]                          # 0 -> нет
  return dense[r-1]

erase(id):                               # swap-and-pop
  r = index[id] - 1 ; last = dense.size() - 1
  if r != last:
      dense[r] = move(dense[last])
      owner[r] = owner[last]
      index[owner[r]] = r + 1
  index[id] = 0
  dense.pop_back(); owner.pop_back()
```

**Archetype: добавление компонента \(C\) к сущности \(e\).**

```text
add(e, C):
  from = table_of(e) ; to = table_with(from.signature + C)   # кэш переходов
  for column in from.columns:
      move row of e from column into to.column               # copy + swap-and-pop в источнике
  to.C.append(value)
  record[e] = (to, new_row)
```

**Handle: проверка живости.**

```text
resolve(handle(id, gen)):
  rec = records.find(id)
  if rec is null or rec.generation != gen: return null       # устаревший handle
  return &entity
```

## 5. Как это сделано в IkigaiEngine

### 5.1 Два режима и выбор по умолчанию

Режим хранения задаёт `enum class StorageType { Archetype, Sparse }` (`src/engine/ecsModule/componentManager.h:L39`). Тип регистрируется явно через `registerComponent<T>(type)`; повторная регистрация с другим режимом — `logic_error` (`src/engine/ecsModule/componentManager.h:L701-L711`). Если тип встретился без регистрации, `ensureComponentRegistered` регистрирует его как **Archetype** (`src/engine/ecsModule/componentManager.h:L305-L313`).

Для Sparse создаётся `ComponentArray<T>` с `mSparseRows` и кладётся в `mSparseArrays`, для Archetype — в `mDefaultArraysArchetype` (`src/engine/ecsModule/componentManager.h:L718-L725`). Таблицы архетипов хранятся в `mMaskToArchetype` (`:L286`).

Игровые компоненты регистрируются через `ComponentCatalog::enroll<T>`, у которого параметр `storage` по умолчанию `StorageType::Sparse` (`src/engine/coreModule/ecs/componentCatalog.h:L46`, `:L63`). В `src/` нет ни одного вызова `enroll` с `Archetype`: это 77 строк вызовов на момент проверки (в документации движка стоит число 69, которое устарело), все с `Sparse` явно или по умолчанию. Archetype-режим используют только демо `src/ecsDemo/example.cpp:L17-L19`, юнит-тесты и бенчмарки `testModule/benchmarks/ecs/`.

!!! info "Вывод"
    Production-движок — это набор sparse-пулов. Выбор разумен для игрового объекта с десятками типов компонентов, где набор часто меняется (скрипт добавляется в рантайме, объект включается и выключается), а обход в основном идёт по одному типу: `getComponentsArray<T>()` возвращает пул и по нему итерируются штатные системы (`src/engine/ecsModule/componentManager.h:L1396-L1405`, пример: `src/engine/coreModule/ecs/systems/propertyAnimationSystem.cpp:L19-L25`). Причины выбора в коде не записаны; это реконструкция.

### 5.2 Устройство sparse-пула

`ComponentArray<T>` объединяет три части (`src/engine/ecsModule/componentArray.h:L468-L473`): плотные значения в `ChunkList` (блок 1024 элемента, `:L14-L16`), массив `indexToEntity` и вектор `mGenerations`. Индекс «ID → строка» — `SparseRowIndex`:

```cpp
// src/engine/ecsModule/sparseRowIndex.h:L38-L46
	[[nodiscard]] std::size_t find(std::uint32_t id) const noexcept {
		const auto pageIndex = id >> pageBits;
		const auto directoryIndex = pageIndex >> directoryBits;
		if (directoryIndex >= mDirectories.size() || !mDirectories[directoryIndex]) {
			return missing;
		}
		const auto& page = mDirectories[directoryIndex]->pages[pageIndex & (directorySize - 1)];
		return page ? static_cast<std::size_t>(page->rows[id & (pageSize - 1)]) - 1 : missing;
	}
```

Это трёхуровневое дерево с битами \(10+10+10\): страница хранит 1024 слота по 4 байта (`rows`, 0 означает «нет»), директория — 1024 указателя на страницы (`src/engine/ecsModule/sparseRowIndex.h:L11-L25`). Память выделяется только для занятых веток. Страница стоит \(1024\cdot4=4\) КиБ, директория — \(1024\cdot8=8\) КиБ на 64-битной платформе и покрывает \(2^{20}\) ID. Слот хранит «строка + 1», поэтому пустой слот \(0\) после вычитания единицы в беззнаковом `size_t` превращается в `missing` (максимальное значение).

```mermaid
flowchart LR
    id["Entity ID<br/>10 | 10 | 10 бит"] --> dir["mDirectories[d]"]
    dir --> page["pages[p]"]
    page --> slot["rows[s] = row+1"]
    slot --> dense["Плотный ChunkList<T><br/>блоки по 1024"]
    slot --> gens["mGenerations[row]"]
    slot --> owner["indexToEntity[row]"]
```

Для поиска нужно до пяти зависимых чтений: вектор директорий, директория, страница, затем указатель на блок плотного массива и сам элемент. Чанк в 1024 элемента делает адресацию `row / 1024` и `row % 1024` сдвигом и маской (замер ниже). Для не-sparse колонок в раскладке `PerColumn` индекс — `std::unordered_map<Entity, Slot>`, то есть **у каждой колонки свой хеш** (`src/engine/ecsModule/componentArray.h:L199-L213`, `:L469`). В режиме `SharedRows` строка общая для всех колонок и хеш не нужен.

### 5.3 Swap-and-pop и перенос WeakPtr

```cpp
// src/engine/ecsModule/componentArray.h:L435-L449
	void eraseRow(Entity entity, size_t index) {
		if (index != componentArray.size() - 1) {
			auto& removed = componentArray[index];
			auto& last = componentArray.back();
			removed = std::move(last);
			relocateWeakReferences(removed, last);
			const Entity lastEntity = indexToEntity.back();
			setIndependentRow(lastEntity, index);
			if (mSparseRows) {
				mGenerations[index] = mGenerations.back();
			}
			indexToEntity[index] = lastEntity;
		}
		popBack(entity);
	}
```

Это алгоритм из раздела 4 дословно, с одним добавлением: вместе со значением в новую строку переезжает **поколение** (`mGenerations[index] = mGenerations.back()`). Поколение принадлежит компоненту, а не строке, поэтому handle на переехавший компонент остаётся действительным. После перемещения вызывается `relocateWeakReferences`, о нём ниже. `ChunkedVector` сохраняет адреса элементов при росте (`src/engine/utilsModule/containers/chunkedVector.h:L14-L15`), но при удалении данные перемещаются, и указатель на элемент перестаёт быть надёжным.

### 5.4 Поколения: сущности и компоненты

Движок различает три слоя идентичности.

1. **`Entity`** — сериализуемый ID, не переиспользуется: генератор выдаёт растущие значения (`src/engine/utilsModule/idGenerator.h:L53-L90`). Сохранённые сцены используют именно его.
2. **`EntityHandle`** — runtime-идентичность одной регистрации: `id`, `owner` (какому миру принадлежит) и `generation` (`src/engine/ecsModule/entityManager.h:L40-L57`). Поколение выдаёт менеджер из счётчика `mNextEntityGeneration`, который растёт на каждую регистрацию (`src/engine/ecsModule/componentManager.h:L1102-L1127`); при нуле выбрасывается `overflow_error`. Так одна и та же `Entity`, зарегистрированная повторно (например, при перезагрузке сцены), получает новое поколение.
3. **`ComponentHandle<T>`** — `owner` (handle сущности), тип и поколение компонента (`src/engine/ecsModule/componentHandle.h:L10-L30`). Поколение компонента выдаёт `ComponentArray<T>::nextGeneration()` из статической `IdSequence<..., uint64_t, 1>` (`src/engine/ecsModule/componentArray.h:L241-L248`). Для каждого типа \(T\) последовательность одна на весь процесс, счёт начинается с 1, а значение 0 зарезервировано как «пусто».

```cpp
// src/engine/ecsModule/componentManager.h:L1143-L1154
	[[nodiscard]] std::optional<Entity> resolveEntity(EntityHandle handle) const {
		SystemAccessScope::requireWorld(*this);
		if (handle.owner != mOwner || !handle.id.valid() || handle.generation == 0) {
			return std::nullopt;
		}
		const Entity entity(handle.id);
		const auto* record = mEntityRecords.find(entity);
		if (!record || record->generation != handle.generation) {
			return std::nullopt;
		}
		return entity;
	}
```

Это реализация `resolve` из раздела 4. Для компонента `resolveComponent` делает то же с проверкой `mGenerations[row] == generation` (`src/engine/ecsModule/componentArray.h:L77-L87`, `src/engine/ecsModule/componentManager.h:L1185-L1199`). Обратите внимание на комментарий в `ComponentHandle`: «непустой handle всё ещё может быть устаревшим, проверьте его разрешением» (`componentHandle.h:L15-L18`) — `operator bool` проверяет только `generation != 0`.

!!! info "Вывод"
    Двухуровневые handle (сущность + компонент) разделяют два вопроса: «жива ли сущность» и «тот ли это компонент». Если снять компонент и добавить такой же снова, `EntityHandle` остаётся действительным, а старый `ComponentHandle` — нет. Именно поэтому в `CommandBuffer` команды по `EntityHandle` просто пропускаются, если сущность уже уничтожена (`src/engine/ecsModule/commandBuffer.h:L58-L60`).

### 5.5 Эпохи доступа: StorageScope

Структурное изменение (вставка, удаление, смена архетипа) может перемещать элементы и аннулировать указатели на них. Чтобы такого не случилось во время обхода, `ComponentManager` ведёт счётчик `mStorageUsers`: положительное значение — число одновременных читающих областей (Query), `-1` — одна исключительная область изменения (Mutation) (`src/engine/ecsModule/componentManager.h:L258-L282`).

```cpp
// src/engine/ecsModule/componentManager.cpp:L533-L542
	for (auto* outer = mPrevious; outer; outer = outer->mPrevious) {
		if (&outer->mManager == &manager) {
			if (writing && outer->mAccess == StorageAccess::Query) {
				throw std::logic_error("ECS structural changes must be deferred during a query");
			}
			// A nested query or internal mutation borrows the enclosing reservation.
			sCurrent = this;
			return;
		}
	}
```

Конструктор `StorageScope` реализует блокировку «читатели или один писатель» на атомарном счётчике: читатель увеличивает счётчик, писатель устанавливает \(-1\) только при нуле, ожидание через `atomic::wait` (`src/engine/ecsModule/componentManager.cpp:L519-L562`). Вложенная область того же потока заимствует внешнюю, а попытка изменить структуру внутри запроса выбрасывает ошибку. Так прямой обход из раздела 3.4 («пропущен последний элемент») превращён в явное исключение. Структурные правки внутри систем откладываются: см. `CommandBuffer` в [C1.3](system-scheduling.md).

### 5.6 WeakPtr: идентичность через блок управления

Для компонентов-наследников `Component` часть кода держит `UTILS::WeakPtr<T>` (например, `WeakPtr<InteractionComponent>` в `GuiInputSystem`, `src/engine/guiModule/guiInputSystem.h:L21`). Обычный `std::weak_ptr` здесь не подходит: компонент лежит по значению в массиве и не принадлежит `shared_ptr`. Решение — у каждого компонента `ControlBlockHandler`, содержащий атомарный указатель на `ControlBlock { mRC, mPtr }` (`src/engine/ecsModule/weakPtr.h:L14-L38`). Слабая ссылка держит блок (счётчик `mRC`), а блок указывает на текущий адрес компонента.

При перемещении компонента в `eraseRow` вызывается `swapControlBlocks`: блоки обмениваются между «живым» адресом и «умирающим», и `mPtr` обоих обновляется.

```cpp
// src/engine/ecsModule/weakPtr.cpp:L32-L43
void ControlBlockHandler::swapControlBlocks(ControlBlockHandler& other) noexcept {
	// ECS storage changes happen outside parallel iteration.
	auto* block = mCb.load(std::memory_order_relaxed);
	auto* otherBlock = other.mCb.exchange(block, std::memory_order_relaxed);
	mCb.store(otherBlock, std::memory_order_relaxed);
	if (block) {
		block->mPtr.store(&other, std::memory_order_release);
	}
	if (otherBlock) {
		otherBlock->mPtr.store(this, std::memory_order_release);
	}
}
```

Рассуждение. После `removed = std::move(last)` слабые ссылки на `last` должны указывать на `removed` (новый адрес), а ссылки на прежний `removed` — стать «пустыми», потому что тот компонент удалён. Обмен блоков делает и то и другое за один шаг: первые теперь привязаны к `removed`, а вторые оказались в `last`, который сразу же `popBack`-ом аннулируется через `invalidateWeakReferences` (`mPtr = nullptr`, `src/engine/ecsModule/weakPtr.cpp:L45-L54`, `src/engine/ecsModule/componentArray.h:L420-L433`). Копирование и перемещение самого `ControlBlockHandler` не переносит блок (`weakPtr.cpp:L5-L15`), поэтому присваивание значения не крадёт чужую идентичность.

!!! warning "Не подтверждено"
    Комментарий в коде говорит, что хранилище меняется вне параллельной итерации (`weakPtr.cpp:L33`), а обмен использует `memory_order_relaxed`. Корректность опирается на `StorageScope`/`CommandBuffer`: мы не проверяли это тестом с несколькими потоками.

### 5.7 Обход запросом

`forEach<Components...>` принимает типы в любом порядке и режиме хранения. Для чисто sparse-запроса из двух типов выбирается **меньший пул**, и по нему идёт обход чанками; в других случаях сравниваются стоимости «обойти таблицы» и «пройти строки пула и искать по ID» (`src/engine/ecsModule/componentManager.h:L1249-L1394`, решение в `:L1334-L1337`). Для архетипов цикл идёт по `mMaskToArchetype`, фильтруя по маске (`:L1382-L1393`). `Exclude` в `forEach` не поддерживается (`:L1252`).

Ещё одна цена sparse-хранилища: `destroyEntity` обходит **все** sparse-пулы (`for (auto& [type, array] : mSparseArrays) array->entityDestroyed(entity)`, `src/engine/ecsModule/componentManager.h:L1222-L1224`). Стоимость уничтожения сущности \(O(P)\), где \(P\) — число зарегистрированных типов (порядка 77 по числу `enroll`), даже если у сущности два компонента.

## 6. Стоимость

**Что измерено в проекте.** Бенчмарки лежат в `testModule/benchmarks/ecs/` (отчёт `RESULTS.md`; машина Ryzen 9 9950X, MSVC Release, один поток, медиана по 5–7 прогонам). Важно: основная часть сравнений сделана в режиме `SharedRows`, которого production не использует (раздел 5.1), поэтому её цифры показывают **потенциал** архетипов, а не поведение движка. К production напрямую относится только серия «чистый sparse», где оба компонента зарегистрированы как `StorageType::Sparse`.

| Что | Результат (нс на сущность) | Замечание |
|---|---|---|
| Плотный проход, архетип, `SharedRows` | 0,46 | EnTT 1,53, flecs без кэша 0,40 |
| Чистый sparse, 100% совпадений | 1,23 | чанк 1024; было 3,16 до обхода чанками и увеличения блока |
| Чистый sparse, 10% совпадений | 1,69 | EnTT 1,57 в той же серии |
| Смешанный запрос, 10% | 2,55 | позиция в архетипе, скорость в sparse |
| Добавить компонент, один | 43 | EnTT 17, flecs 63; до оптимизации 1471 |
| Создать пустую сущность | 7,3 | EnTT 17,3 |

Источник: `testModule/benchmarks/ecs/RESULTS.md`, разделы 3, 4 и 5. Цифры из последней серии зависят от шума (коэффициент вариации отдельных серий достигал 13%), поэтому различия в 5–10% нельзя считать значимыми.

!!! info "Вывод"
    Из таблицы следуют два вывода для студента. Во-первых, sparse-обход в 2,7–3,7 раза медленнее плотной колонки (1,2–1,7 нс против 0,46), но остаётся в пределах 1–2 нс на элемент: игровые системы с \(m\sim10^4\) компонентов тратят на это порядка 20 мкс. Во-вторых, главный выигрыш замеров дали не «архетипы вообще», а локальность: обход чанков вместо поэлементной адресации, страничный индекс вместо хеша, общий индекс строк вместо хеша на колонку. Это те же аргументы, что в разделе 3.2.

**Память.** Sparse-индекс: страница 4 КиБ на каждый 1024-й диапазон ID, где есть хотя бы один компонент, плюс 8 КиБ на директорию. Плотные массивы занимают \(n\cdot(s+4+8)\) байт: значение, `indexToEntity` (4 байта: `Entity` хранит `Id` на `uint32_t`) и поколение (8 байт). Плюс 4 байта слота индекса. Накладные расходы на компонент — 16 байт, что для маленьких компонентов (16 байт полезных данных) означает удвоение.

**Время смены состава.** Добавление в sparse — \(O(1)\) без переносов. Для Archetype оно было 1471 нс до оптимизаций и 43 нс после (раздел 4 отчёта), и всё равно выше, чем у sparse EnTT (17 нс). Это цена переноса \(q\) колонок из раздела 3.3.

## 7. Альтернативы и современная практика

!!! abstract "Теория"
    Сводка по основным реализациям (подробности — в документации самих библиотек).

| Движок / библиотека | Основная раскладка | Идентификатор сущности | Заметка |
|---|---|---|---|
| Unity DOTS (Entities) | Архетипы, таблицы-чанки по 16 КиБ | `Entity { Index, Version }` | Структурные правки идут через `EntityCommandBuffer`; чанки удобны для Burst/SIMD |
| EnTT | Sparse set на каждый тип, `view`/`group` для пересечений | целое с версией в старших битах | Дешёвые добавление и удаление; `group` даёт плотность при владении пулами |
| Bevy | Table (архетипы) по умолчанию, `SparseSet` по выбору для компонента | `Entity { index, generation }` | Режим задаётся на тип компонента атрибутом `#[component(storage = "SparseSet")]` |
| flecs | Архетипы-таблицы, графы переходов между ними, пары `(Relation, Target)` | 64 бита, поколение в верхней части | Кэш запросов, отношения как первоклассные объекты |

Выбор — это компромисс между скоростью чтения и скоростью смены состава: Unity и flecs идут в сторону чтения, EnTT — в сторону смены состава, Bevy оставляет выбор на уровне типа, как делает и IkigaiEngine (`StorageType`). Различие в том, что в Bevy таблицы — по умолчанию, а в движке по умолчанию стоит Sparse для всех игровых компонентов.

Полезные первоисточники: Michele Caini (skypjack), цикл «ECS back and forth» (блог skypjack.github.io, 2019–2020) о sparse set и группах EnTT; документация Unity Entities (разделы про chunks и archetypes); The Bevy Book и документация `bevy_ecs`; Sander Mertens, «Building an ECS» (серия 2020 года) и документация flecs.

**Чего нет в движке и что стоит помнить.**

- **Исключающих фильтров.** `Exclude` в `forEach` не работает, поэтому запросы «A без B» пишутся вручную.
- **Поколений в индексе.** `SparseRowIndex` поколений не хранит: при удалении ячейка обнуляется, а поколение лежит в плотном массиве и исчезает вместе с компонентом. Защита от устаревшего handle держится на том, что каждая вставка получает новое число из глобальной последовательности (`src/engine/ecsModule/componentArray.h:L36-L40`).

## 8. Упражнения

1. **Бумага: swap-and-pop.** Плотный массив из пяти сущностей \(e_1..e_5\) в строках 0..4, индекс «ID → строка+1». Удалите \(e_2\), затем \(e_1\). Нарисуйте массив, `indexToEntity` и индекс после каждого шага. Что будет, если сохранить `ComponentHandle` на \(e_5\) до удалений и разрешить его после? Покажите, что поколение переехало вместе со значением (раздел 5.3).
2. **Бумага: цена обхода.** Компонент `Light` занимает \(s=96\) байт, система читает \(u=12\) байт. Посчитайте \(\eta_{AoS}\) (3.1) и число строк кэша на \(10^4\) компонентов при последовательном обходе. Во сколько раз можно уменьшить трафик, если вынести читаемые 12 байт в отдельный тип компонента (SoA на уровне компонента)? Что при этом теряется (подсказка: раздел 3.2, поиск второго пула).
3. **Эксперимент в `testModule/`.** Сравните три способа получить значение: прямой обход пула (`getComponentsArray<T>()`), `forEach<Read<A>, Read<B>>` с двумя sparse-типами и поиск `tryGetComponent` по ID в цикле. Меняйте долю совпадений (10%, 50%, 100%) и объём (\(10^3,10^4,10^5\)). Сопоставьте с таблицей раздела 6. Движок не менять: бенчмарк оформить как сценарий в `testModule/benchmarks/ecs/` или отдельный временный файл вне системы контроля версий.
4. **Дизайн.** Допустим, система обходит `TransformComponent` (самый популярный тип, \(m\sim10^5\)) и делает `forEach` вместе с `MeshComponent`. Оцените по формулам 3.2, при каком \(m_{min}\) и доле пересечения выгоднее перенести оба типа в архетипы. Какие ограничения `registerComponent` для `SharedRows` (раздел 5.2, `noexcept` для move) вы бы проверили у `TransformComponent` перед переходом? Сверьтесь с `src/engine/ecsModule/componentManager.h:L713-L717`.

## См. также

- Страницы движка: [ECS: World и хранилище](../../engine/core/ecs.md), [Objects и компоненты](../../engine/core/objects-components.md), [Сцены](../../engine/core/scenes.md), [Контейнеры и память](../../engine/foundation/containers-memory.md).
- Предыдущий урок: [C1.1 Игровой цикл и фиксированный шаг](game-loop.md). Следующий: [C1.3 Планирование систем](system-scheduling.md).
- Позднее в модуле: [C1.7 Аллокаторы](allocators.md) о том, как `StlAllocator<T, Category::Component>` выделяет блоки колонок.
