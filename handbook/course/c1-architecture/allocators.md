---
title: "C1.7 Аллокаторы"
description: "Почему malloc недостаточно для игр, фрагментация, математика выравнивания, linear/stack/pool/free list/monotonic/frame arena, FrameArena и AllocationTracker движка, STL-адаптеры и декораторы профилирования"
verified_at: 8759b97a
---

# C1.7 Аллокаторы

Справочное описание подсистемы памяти находится на странице [Контейнеры, идентификаторы и аллокаторы](../../engine/foundation/containers-memory.md). Здесь мы разбираем идеи, на которых она построена: чем семейство аллокаторов отличается друг от друга, что именно оплачивается в каждом из них и почему в игровом движке типичен набор «арена на кадр + пул на объект + общий free list на остальное».

Предпосылки: placement new, `alignof`, шаблонные аллокаторы STL; урок [Игровой цикл](game-loop.md) (понятие кадра).
## 1. Задача

**В общем виде.** Программа запрашивает память переменного размера, в произвольном порядке освобождает её и хочет, чтобы запрос выполнялся быстро, предсказуемо по времени, не раздувал резидентный набор и не ломал локальность кэша. Универсальный `malloc` решает эту задачу для *любой* программы, поэтому о жизни выделения он не знает ничего. Игре известно гораздо больше:

- у большей части данных кадра время жизни ровно один кадр (списки drawable, временные буферы, частицы, предыдущие матрицы);
- миллионы объектов имеют один и тот же размер (компоненты, узлы, control block-и);
- бюджет памяти жёсткий (консоли, мобильные устройства, Web), и важно знать, *кто* её съел;
- кадр длится 8–16 мс, и одиночный запрос, заблокированный на мьютексе кучи или ушедший в системный вызов, виден как хитч.

**В IkigaiEngine** есть единый интерфейс `IAllocator` и набор реализаций под разные профили времени жизни (`src/engine/utilsModule/memory/allocator.h:L20-L40`). Контейнеры берут память через `StlAllocator`, рендерер раздаёт арену на кадр, а профилирование подключается декоратором и в обычной сборке исчезает.

!!! abstract "Теория"
    Классическая причина «кастомных» аллокаторов в играх изложена у Jason Gregory, *Game Engine Architecture*, 3rd ed., CRC Press 2018, глава «Memory Management» (стоимость `malloc`, фрагментация, стековые, пуловые и арена-аллокаторы). Строгий обзор самой проблемы динамического выделения: P. Wilson, M. Johnstone, M. Neely, D. Boles, «Dynamic Storage Allocation: A Survey and Critical Review», IWMM 1995. Там же приведён главный вывод для практики: фрагментация зависит от *политики и от свойств нагрузки* (времён жизни и распределения размеров), а не только от алгоритма поиска блока.

!!! abstract "Теория"
    Контрточка, которую полезно знать студенту. E. Berger, B. Zorn, K. McKinley, «Reconsidering Custom Memory Allocation», OOPSLA 2002, измерили реальные программы и обнаружили, что большинство самописных аллокаторов *не быстрее* хорошего универсального (dlmalloc), а выигрывают в основном регионы (арены), потому что освобождают всё разом. Это не отменяет подхода игр: у них выигрыш в предсказуемости, лимитах и учёте, а не только в средней скорости. Но показывает, что «свой аллокатор» без измерений ничего не гарантирует.

## 2. Базовые понятия

**Выделение (allocation)** возвращает указатель на блок байт нужного размера и выравнивания. **Освобождение (deallocation)** сообщает, что блок больше не нужен. **Арена (arena, region)** освобождает память не по одному блоку, а целиком (`reset`). **Domain** (в терминологии движка) — разделяемый объект аллокатора, от которого зависят контейнеры.

**Выравнивание (alignment).** Адрес `p` выровнен по `a`, если `p mod a = 0`. SIMD-типы, `std::max_align_t` и GPU-структуры требуют `a` от 16 байт, кэш-линия 64 байта. Невыровненный доступ на некоторых платформах даёт исключение, а на остальных — лишние циклы.

**Фрагментация.** Два разных явления.

- *Внутренняя (internal)*: блок больше запроса (выравнивание, заголовок, округление до размера слота). Потери внутри занятого блока.
- *Внешняя (external)*: свободной памяти в сумме достаточно, но она разбита на куски, ни один из которых не вмещает запрос.

**Времена жизни.** Единица, которая определяет выбор: LIFO (стек), всё вместе (арена), одинаковый размер и произвольный порядок (пул), произвольный размер и порядок (free list, куча).

```mermaid
flowchart TD
    Q["Запрос памяти"] --> L{"Время жизни?"}
    L -->|"весь кадр / всё вместе"| ARENA["Арена: Monotonic / FrameArena / Linear<br/>reset за O(страниц)"]
    L -->|"строго вложенное (LIFO)"| STACK["StackAllocator<br/>marker + rewind"]
    L -->|"произвольное, размер один"| POOL["PoolAllocator<br/>слот фиксированного размера"]
    L -->|"произвольное, размер разный"| FL["FreeListAllocator<br/>first-fit / best-fit + слияние"]
    L -->|"редкое, крупное"| HEAP["HeapAllocator -> malloc"]
```

## 3. Математика

### 3.1 AlignUp и Padding

Пусть выравнивание \(a = 2^k\) — степень двойки. Условие «адрес кратен \(a\)» означает, что младшие \(k\) бит нулевые. Маска младших бит: \(m = a - 1\) (например, \(a = 16\), \(m = 0\mathrm{x}0F\)). Тогда

\[
\text{AlignUp}(v, a) = (v + a - 1)\ \&\ \sim(a-1).
\]

Вывод. Запишем \(v = qa + r\), \(0 \le r < a\). Если \(r = 0\), то \(v + a - 1 = qa + (a-1)\), и сброс младших бит даёт \(qa = v\). Если \(r > 0\), то \(v + a - 1 = (q+1)a + (r-1)\) с \(0 \le r - 1 < a\), и сброс младших бит даёт \((q+1)a\) — ближайшее кратное вверх. Условие «степень двойки» нужно, чтобы остаток по модулю \(a\) совпадал с побитовым `&` с маской \(a-1\).

Нужна и величина отступа для *адреса*, а не размера. Пусть \(p\) — текущий свободный адрес. Минимальный отступ \(\pi\) до выровненного адреса:

\[
\pi(p, a) = \big(a - (p\ \&\ (a-1))\big)\ \&\ (a-1).
\]

Внешнее `& (a-1)` обрабатывает случай, когда \(p\) уже выровнен: тогда \(p\ \&\ (a-1) = 0\), выражение в скобках равно \(a\), а \(a\ \&\ (a-1) = 0\). Без него отступ был бы \(a\), а не 0.

Пример: \(p = \mathrm{0x1003}\), \(a = 16\). \(p\ \&\ 15 = 3\), \(16 - 3 = 13\), \(13\ \&\ 15 = 13\), выровненный адрес \(\mathrm{0x1003} + 13 = \mathrm{0x1010}\). Максимальный отступ равен \(a - 1\), поэтому для запроса размера \(n\) с выравниванием \(a\) *гарантированно* достаточно \(n + a - 1\) байт — именно на этом основан запас в `HeapAllocator`.

Движок реализует обе формулы с проверкой степени двойки и переполнения (`src/engine/utilsModule/memory/allocator.h:L42-L66`).

### 3.2 Заголовок блока

Free list должен знать размер освобождаемого блока, но пользователь передаёт только указатель. Поэтому перед пользовательским адресом лежит заголовок `Header{blockBytes, padding}`. Чтобы заголовок сам был выровнен и лежал *вплотную* перед выровненным пользовательским адресом, отступ считается от адреса, *сдвинутого* на размер заголовка:

\[
\text{pad} = h + \pi(p + h,\ a), \qquad h = \texttt{sizeof(Header)}.
\]

Тогда пользовательский адрес \(u = p + \text{pad}\) выровнен, а заголовок занимает \([u - h, u)\). Накладные расходы на блок: \(\text{pad} \in [h,\ h + a - 1]\) плюс округление размера.

### 3.3 Метрики фрагментации

Пусть \(F\) — множество свободных блоков, \(S = \sum_{f\in F} |f|\) — суммарно свободно, \(L = \max_{f \in F}|f|\) — самый крупный свободный блок. Распространённая оценка внешней фрагментации:

\[
\Phi_{ext} = 1 - \frac{L}{S}, \qquad S > 0.
\]

\(\Phi_{ext} = 0\), когда вся свободная память — один блок; \(\Phi_{ext} \to 1\), когда она раздроблена на мелочь. Внутренняя фрагментация пула со слотом \(s\) (stride) при запросах размера \(n \le s\):

\[
\Phi_{int} = \frac{s - n}{s}.
\]

В движке \(s = \text{AlignUp}(\max(n_{obj}, 8),\ a)\), где 8 — `sizeof(FreeNode)`, поскольку свободный слот хранит указатель на следующий (`src/engine/utilsModule/memory/poolAllocator.h:L20-L28`). Пример: \(n_{obj} = 40\), \(\text{alignof} = 16\) даёт \(s = 48\) и \(\Phi_{int} = 8/48 \approx 16.7\%\).

### 3.4 Сложность

Обозначим: \(f\) — число свободных блоков, \(P\) — число страниц, \(N\) — число живых выделений. Итоговая таблица для реализаций движка (подтверждено разбором кода в разделе 5):

| Аллокатор | allocate | deallocate | reset | Замечание |
|---|---|---|---|---|
| `LinearAllocator` | \(O(1)\) | no-op | \(O(1)\) | фиксированная ёмкость |
| `StackAllocator` | \(O(1)\) амортиз. | \(O(1)\), только LIFO | \(O(1)\) | вектор записей `mEntries` |
| `PoolAllocator` (учебник) | \(O(1)\) | \(O(1)\) | \(O(P)\) | список свободных слотов |
| `PoolAllocator` (движок) | \(O(P)\) | \(O(P)\) | \(O(P \cdot k)\) | `locate()` обходит страницы |
| `FreeListAllocator` first-fit | \(O(f)\) в худшем | \(O(f + P)\) | \(O(P\,(f+P))\) | список по адресам |
| `FreeListAllocator` best-fit | \(\Theta(f)\) | \(O(f + P)\) | то же | нет раннего выхода |
| `MonotonicAllocator` | \(O(1)\) амортиз. | no-op | \(O(P)\) | бюджет в байтах |
| `FrameArena` | как Monotonic | no-op | \(O(P)\) | плюс проверка `use_count` |
| `HeapAllocator` | \(O(\text{malloc})\) | \(O(\text{free})\) | — | заголовок `{base,size}` |

Здесь \(k\) — число слотов на странице: `reset` пула перелинковывает все слоты каждой страницы.

## 4. Алгоритм по шагам

### 4.1 Linear / bump и Stack

1. Хранить `offset` в буфере ёмкости `capacity`; для запроса `(n, a)` вычислить \(\pi\) по адресу `data + offset`.
2. Если \(\pi + n > capacity - offset\) — ошибка; иначе вернуть `data + offset + π` и увеличить `offset` на \(\pi + n\). `free` — no-op, `reset`: `offset = 0`.
3. Stack дополнительно запоминает предыдущий `offset` каждого выделения; освобождение допустимо только для последнего (LIFO). `marker()`/`rewind()` откатывают всё, что выделено после маркера.

### 4.2 Pool

1. Страница делится на \(k\) слотов размера \(s\); свободные слоты образуют односвязный список *внутри самих слотов* (intrusive free list), память для указателя не нужна.
2. `allocate`: снять голову списка. Если список пуст — добавить страницу.
3. `deallocate`: положить слот в голову списка.

Оба действия — по два присваивания указателей, \(O(1)\), без поиска и без фрагментации (все блоки одного размера).

### 4.3 Free list

1. Свободные блоки в связном списке, упорядоченном по адресу.
2. *Поиск*: first-fit берёт первый блок, в который помещается запрос; best-fit просматривает все и берёт блок с минимальным остатком.
3. *Разрезание*: если остаток не меньше `sizeof(FreeNode)`, он остаётся свободным блоком, иначе блок отдаётся целиком.
4. *Освобождение*: вставить блок на своё место в списке по адресу.
5. *Слияние (coalescing)*: если соседний свободный блок вплотную примыкает (адрес конца = адрес начала следующего), склеить. Без слияния список вырождается в мелкие осколки.

```mermaid
flowchart LR
    subgraph before["До free(B)"]
        A1["A: free<br/>64"] --- B1["B: used<br/>128"] --- C1["C: free<br/>32"]
    end
    subgraph after["После free(B) и слияния"]
        ALL["один свободный блок<br/>64+128+32 = 224"]
    end
    before --> after
```

Пример: свободные блоки 100 и 40, запросы 30 и затем 100. First-fit отдаст 30 из блока 100, и второй запрос не поместится; best-fit отдаст 30 из блока 40 и сохранит блок 100.

!!! abstract "Теория"
    Wilson et al. (1995) показывают, что на реальных нагрузках address-ordered first-fit и best-fit дают близкую и низкую фрагментацию, при этом address-ordered first-fit дешевле. Слияние за \(O(1)\) делается через *boundary tags* (D. Knuth, *The Art of Computer Programming*, vol. 1, §2.5): заголовок и «подвал» блока с размером позволяют найти левого и правого соседа без обхода списка. Для real-time существует TLSF: M. Masmano et al., «TLSF: a New Dynamic Memory Allocator for Real-Time Systems», ECRTS 2004 — \(O(1)\) выделение и освобождение за счёт двухуровневых сегрегированных списков и битовых масок.

### 4.4 Monotonic и frame arena

1. Память берётся у *upstream* страницами размера `pageBytes`.
2. Запрос обслуживается bump-указателем текущей страницы; если не помещается, идём к следующей странице; если страниц нет — берём новую страницу размера `max(pageBytes, n + a - 1)`.
3. Новая страница проверяется на бюджет (`budget`).
4. `free` — no-op. `reset` обнуляет смещения всех страниц, но *страницы не возвращаются* upstream — их переиспользует следующий кадр.
5. До `reset` все потребители арены должны быть разрушены (деструкторы объектов арена не вызывает).

```mermaid
sequenceDiagram
    autonumber
    participant R as GameRenderer
    participant FA as FrameArena
    participant C as Контейнеры кадра
    R->>FA: reset() в начале renderScene
    FA-->>R: ok, если use_count == 1
    R->>FA: domain()
    FA-->>R: shared_ptr<IAllocator>
    R->>C: StlAllocator(domain) для списков drawable
    C->>FA: allocate (bump) на каждый узел
    Note over R,C: в конце renderScene контейнеры уничтожаются
    R->>FA: следующий reset() -> страницы переиспользуются
```

## 5. Как это сделано в IkigaiEngine

### 5.1 Контракт и базовая кучa

`IAllocator` выставляет `allocate(bytes)`, перегрузку с выравниванием (по умолчанию бросает `bad_alloc`, если запрошено больше `max_align_t`), `deallocate`, `stats()` и флаг `tracksAllocations()` (`src/engine/utilsModule/memory/allocator.h:L20-L40`). Последний нужен слоистым аренам, чтобы не учитывать одну и ту же память дважды (см. 5.6). Категории учёта — enum `Category` из 11 значений (`src/engine/utilsModule/memory/allocator.h:L11`).

`HeapAllocator` — обёртка над `malloc` с заголовком `{base, size}` перед выровненным адресом, чтобы выровненное освобождение не зависело от платформенных API (`aligned_free`, `_aligned_free`). Запас: `size + sizeof(Header) + alignment - 1` — прямое следствие формулы из 3.1 (`src/engine/utilsModule/memory/heapAllocator.h:L19-L30`).

### 5.2 Linear и Stack

`LinearAllocator::allocate` — буквально шаги 1–2 из 4.1 (`src/engine/utilsModule/memory/linearAllocator.h:L20-L30`). Отличия от учебного кода: нулевой размер превращается в 1 байт (разные выделения получают разные адреса), сравнение `required > mCapacity - mOffset` написано так, чтобы исключить переполнение суммы, нехватка места даёт `bad_alloc`, а не `nullptr`.

`StackAllocator` в учебниках хранит заголовок с предыдущим смещением *внутри* буфера. Здесь — во внешнем `std::vector<Entry>` (`src/engine/utilsModule/memory/stackAllocator.h:L30-L48`). Это даёт проверку LIFO (`mEntries.back().ptr != ptr` -> `logic_error`), но означает, что `allocate` может обратиться к куче через `vector::push_back`, то есть «стековый» аллокатор формально не свободен от `malloc`. Маркеры `Marker{owner, offset, count, generation}` защищены счётчиком поколений: после `reset()` старый маркер отвергается как `invalid_argument` (`src/engine/utilsModule/memory/stackAllocator.h:L49-L64`).

!!! info "Вывод"
    Выбор «вектор вместо заголовка» — сознательный размен: безопасность (обнаружение не-LIFO порядка и устаревших маркеров) за счёт амортизированных, а не строго \(O(1)\) гарантий и отдельной аллокации. В документации [containers-memory](../../engine/foundation/containers-memory.md) отмечено, что вне собственных заголовков `StackAllocator` и `LinearAllocator` в `src/` и `testModule/` не используются — это пример «библиотеки на вырост», полезный как учебный материал.

### 5.3 Pool: безопасность против \(O(1)\)

Пул держит свободные слоты в intrusive-списке (`FreeNode{next}`), страницы по 128 слотов по умолчанию, `stride` вычисляется по формуле 3.3 (`src/engine/utilsModule/memory/poolAllocator.h:L10-L28`). Идея учебника — \(O(1)\), но реализация добавляет вектор флагов `live` на страницу, чтобы ловить double free и чужие указатели. Платой за это стала функция `locate`, которая линейно обходит страницы:

`src/engine/utilsModule/memory/poolAllocator.h:L86-L94`

```cpp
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

`locate` вызывается и из `allocate` (`src/engine/utilsModule/memory/poolAllocator.h:L47-L50`), и из `deallocate` (`:L55-L64`), так что обе операции стоят \(O(P)\). Страниц \(P = \lceil N_{peak}/128 \rceil\): 10 000 живых объектов — 79 страниц, то есть в среднем десятки сравнений на вызов.

!!! info "Вывод"
    Классическое решение — найти страницу за \(O(1)\) по выравниванию адреса: если страницы выделены с выравниванием по своему размеру, то `page = ptr & ~(pageSize-1)`; так делают slab-аллокаторы. Здесь страницы — обычные куски `HeapAllocator`, и такой приём неприменим, поэтому для проверки принадлежности нужен обход. Для тихого, горячего пути (создание шейдеров и текстур через `MakeShared`) это приемлемо; для сотен тысяч объектов в кадре — нет. Измерений на этой странице нет.

`PoolAllocator` не потокобезопасен; синхронизация — отдельный декоратор (комментарий `src/engine/utilsModule/memory/poolAllocator.h:L8-L9`, `SynchronizedAllocator` в 5.7).

### 5.4 FreeListAllocator: first-fit / best-fit и слияние

Узел свободного блока `FreeNode{bytes, next}`, заголовок занятого блока `Header{blockBytes, padding}`. Поиск реализован одной лямбдой `find` для обеих политик, различаются они единственным `break`:

`src/engine/utilsModule/memory/freeListAllocator.h:L41-L56`

```cpp
		auto find = [&] {
			FreeNode* previous = nullptr;
			for (auto* node = mHead; node; previous = node, node = node->next) {
				const auto address = reinterpret_cast<std::uintptr_t>(node);
				const auto padding = sizeof(Header) + Detail::Padding(address + sizeof(Header), alignment);
				const auto required = Detail::AlignUp(Detail::CheckedAdd(bytes, padding), alignof(FreeNode));
				if (required <= node->bytes && (!selected || node->bytes - required < selected->bytes - selectedRequired)) {
					selected = node;
					selectedPrevious = previous;
					selectedPadding = padding;
					selectedRequired = required;
					if (mPolicy == PlacementPolicy::FirstFit)
						break;
				}
			}
		};
```

Это точная реализация 3.2: `padding = sizeof(Header) + Padding(address + sizeof(Header), alignment)`. Критерий best-fit — минимальный остаток `node->bytes - required`. В first-fit цикл останавливается на первом подходящем, в best-fit всегда проходит весь список, то есть \(\Theta(f)\).

Разрезание: остаток \(\ge \text{sizeof(FreeNode)}\) превращается в новый свободный узел, иначе блок отдаётся целиком, а `selectedRequired` приравнивается к размеру блока (внутренняя фрагментация) (`src/engine/utilsModule/memory/freeListAllocator.h:L67-L89`). Если подходящего блока нет, добавляется страница размера `max(pageBytes, …)` (64 KiB по умолчанию) и поиск повторяется (`:L58-L66`, `addPage` — `:L143-L153`).

Освобождение читает `Header` по указателю, вставляет блок в список по адресу (`insert`, `src/engine/utilsModule/memory/freeListAllocator.h:L122-L136`) и сливает его с правым соседом, если концы примыкают.
Затем так же склеивает блок с левым соседом (`src/engine/utilsModule/memory/freeListAllocator.h:L138-L141`). Ключевое отличие от учебника — условие `samePage`: два блока склеиваются, только если оба лежат в одной странице (`src/engine/utilsModule/memory/freeListAllocator.h:L113-L121`). Комментарий там же: «смежные независимые malloc-блоки никогда нельзя сливать». Страницы приходят от `HeapAllocator`, адреса двух разных страниц могут случайно оказаться вплотную, но принадлежать разным аллокациям `malloc`, и слияние через границу страницы испортило бы кучу.

Цена: вставка \(O(f)\) (обход до места по адресу) плюс два вызова `samePage` по \(O(P)\). Это *не* \(O(1)\)-слияние boundary tags из теории.

!!! warning "Не подтверждено"
    `FreeListAllocator::deallocate` читает `Header` перед указателем без какой-либо проверки (`src/engine/utilsModule/memory/freeListAllocator.h:L90-L99`), в отличие от `PoolAllocator`, который ловит чужой указатель и double free. Что произойдёт при освобождении чужого указателя, зависит от случайных байт перед ним. Проверок на уровне вызывающего кода не прослежено.

### 5.5 MonotonicAllocator и FrameArena

`MonotonicAllocator` — арена со страницами, бюджетом и учётом. Цикл поиска стартует со страницы `mCurrent` и никогда не возвращается назад:

`src/engine/utilsModule/memory/monotonicAllocator.h:L45-L54`

```cpp
		for (std::size_t i = mCurrent; i < mPages.size(); ++i) {
			auto& page = mPages[i];
			const auto padding = Detail::Padding(reinterpret_cast<std::uintptr_t>(page.data + page.offset), alignment);
			if (padding <= page.capacity - page.offset && size <= page.capacity - page.offset - padding) {
				void* result = page.data + page.offset + padding;
				page.offset += padding + size;
				mUsed += padding + size;
				mCurrent = i;
				mPeak = std::max(mPeak, mUsed);
				++mCount;
```

Так как `mCurrent` растёт монотонно между сбросами, пропущенная страница больше не сканируется, поэтому суммарное число проверок за кадр не превышает числа выделений плюс числа страниц: \(O(1)\) амортизированно. Побочный эффект (вывод): остаток пропущенной страницы теряется до `reset`. Если в середине кадра пришёл крупный запрос и арена завела большую страницу, хвосты предыдущих страниц остаются неиспользованными — это внешняя фрагментация арены.

Новая страница: `capacity = max(pageBytes, size + alignment - 1)`, затем проверка бюджета `capacity > mBudget - mReserved` -> `bad_alloc` (`src/engine/utilsModule/memory/monotonicAllocator.h:L63-L79`). `reset()` обнуляет смещения всех страниц и снимает записи трекера группой; страницы остаются у арены (`:L82-L92`), `release()` возвращает их upstream (`:L93-L100`).

`FrameArena` — тонкая обёртка: `MonotonicAllocator` + проверка потребителей. Её `reset()` бросает `logic_error`, если у `domain` есть ещё хотя бы один владелец (`use_count() != 1`):

`src/engine/utilsModule/memory/frameArena.cpp:L21-L26`

```cpp
void FrameArena::reset() {
	if (mArena.use_count() != 1) {
		throw std::logic_error("Frame arena consumers must be destroyed before reset");
	}
	mArena->reset();
}
```

Это ответ на главный риск арен: «висячие» указатели после сброса. Контейнер, выделенный из арены, хранит `StlAllocator` с `shared_ptr` на домен, поэтому `use_count` = 1 означает «контейнеров нет». Проверка ловит ошибку жизненного цикла в момент сброса, а не как порчу памяти потом. Условия: только главный/владеющий поток и заранее присоединённые джобы (комментарий `src/engine/utilsModule/memory/frameArena.h:L9-L10`).

Потребитель — рендерер. `GameRenderer::mDrawableArena` объявлена в `src/engine/renderModule/gameRenderer.h:L511`; в начале записи сцены арена сбрасывается, и её домен раздаётся двум поисковым функциям: основному и теневому проходам (`src/engine/renderModule/gameRenderer.cpp:L627-L628`, `:L757`, `:L780`). Списки drawable — это `std::multimap<float, Drawable, …, StlAllocator<…>>` (`src/engine/renderModule/drawable.h:L48-L50`), то есть **каждый узел красно-чёрного дерева — это bump-выделение в арене**, а не вызов `malloc`; `RenderChunk` пробрасывает домен всем четырём спискам (`src/engine/renderModule/drawable.cpp:L9`). `ChunkContext` кладёт в тот же домен карты `objToChunk` и `previousWorlds` (`src/engine/renderModule/sceneRenderData.cpp:L361-L363`). Если арена не передана, используется общий `FrameArena::heapDomain()` — обычная куча (`src/engine/utilsModule/memory/frameArena.cpp:L16-L19`).

!!! info "Вывод"
    `std::multimap` с аренным аллокатором — демонстрация того, зачем аллокатору нужен интерфейс STL: сам контейнер менять не пришлось. Ограничение: арена не возвращает память по одному узлу, поэтому такой контейнер нельзя долго жить и много перестраивать — его `erase` освобождает ничего, а память растёт до `reset`.

### 5.6 AllocationTracker и профилирующие декораторы

`ProfiledAllocator<A, Cat>` оборачивает любой аллокатор и при включённом `IKIGAI_ENABLE_MEMORY_TRACKING` записывает `{ptr, this, bytes, alignment, Cat}` в `AllocationTracker` после успешного выделения. При освобождении запись **снимается до** возврата памяти:

`src/engine/utilsModule/memory/profiledAllocator.h:L40-L51`

```cpp
		// Remove before releasing storage so another allocator/thread cannot
		// reuse the address while the old record is still present.
		auto& tracker = AllocationTracker::instance();
		auto record = tracker.take(ptr, this);
		try {
			mAllocator.deallocate(ptr);
		} catch (...) {
			if (record) {
				tracker.record(*record);
			}
			throw;
		}
```

Порядок важен. Если бы запись снималась *после* `free`, другой поток мог бы получить тот же адрес и вызвать `record`, который отвергает дубликат ключа (`mAllocations.emplace(...).second`), увеличивая счётчик `droppedRecords` (`src/engine/utilsModule/memory/allocationTracker.cpp:L12-L30`). Это вывод из комментария в коде: классическая гонка «переиспользование адреса» на ключе-адресе, решённая порядком операций.

Трекер — это `unordered_map<адрес, MemoryAllocation>` и массив итогов по категориям под одним `std::mutex` (`src/engine/utilsModule/memory/allocationTracker.h:L37-L57`). Он создаётся через `new` и никогда не удаляется, чтобы быть доступным во время позднего разрушения (`src/engine/utilsModule/memory/allocationTracker.cpp:L6-L10`). `take` проверяет и адрес, и владельца (`:L32-L50`), `releaseAllocator` стирает все записи арены разом за один проход по *всей* карте (`:L52-L69`).

Без флага `OptionalProfiledAllocator<A, Cat>` — это просто `A` (`src/engine/utilsModule/memory/profiledAllocator.h:L67-L71`), и накладных расходов нет. Значение флага по умолчанию — `OFF` (`cmake/MemoryTracking.cmake:L3`) и передаётся как compile definition через INTERFACE-цель, потому что оно меняет inline-код и раскладку типов (комментарий `cmake/MemoryTracking.cmake:L5`): расхождение между целями дало бы нарушение ODR.

Разделение ответственности через `tracksAllocations()`: если upstream арены сам трекается (профилированная куча), арена не пишет логические выделения, иначе байты были бы посчитаны дважды — один раз как страница, второй как под-выделение (`src/engine/utilsModule/memory/monotonicAllocator.h:L8-L9`, `:L26`). `FrameArena` по умолчанию берёт upstream `OptionalProfiledAllocator<HeapAllocator, Category::General>`, поэтому при включённом трекинге в трекер попадают только 64-килобайтные страницы, а не каждый узел списка (`src/engine/utilsModule/memory/frameArena.cpp:L6-L8`).

!!! info "Вывод"
    У `ScratchMemory` upstream — «голый» `HeapAllocator`, не отслеживающий выделения (`src/engine/utilsModule/memory/monotonicAllocator.h:L122-L123`), значит при включённом трекинге его арена пишет *каждое* под-выделение, а её `reset()` проходит по всей карте трекера за \(O(N_{total})\). Это не замерено; но показывает, что «профилирование включено» меняет не только константу, а асимптотику сброса арен.

### 5.7 SynchronizedAllocator, ObjectAllocator, BufferAllocator

`SynchronizedAllocator<A>` — `std::mutex` вокруг каждого вызова (`src/engine/utilsModule/memory/resourceAllocator.h:L12-L40`). Фабрики `ObjectAllocator<T, Cat>()` (пул слотов `sizeof(T)` по 128) и `BufferAllocator<Cat>()` (free list) возвращают функциональные `static shared_ptr` (`:L42-L51`).

!!! warning "Не подтверждено"
    Страница документации [containers-memory](../../engine/foundation/containers-memory.md) (раздел 8) говорит про «глобальный mutex» для `StlAllocator`. По коду `BufferAllocator<Tag>` — шаблон по категории, поэтому `static` в нём один *на категорию*: разные `Category` имеют разные free list и разные мьютексы (`src/engine/utilsModule/memory/resourceAllocator.h:L47-L51`). Контейнеры `Component` (ECS) не борются за блокировку с контейнерами `General`. Но внутри одной категории сериализация сохраняется. Подробнее влияние на реальные нагрузки не измерялось.

### 5.8 StlAllocator: stateful-адаптер

`StlAllocator<T, Cat>` держит `shared_ptr<IAllocator>` (домен), объявляет `is_always_equal = false`, а равенство определяет равенством доменов (`src/engine/utilsModule/memory/resourceAllocator.h:L55-L111`). Следствия, из которых полезно вынести урок.

- *Stateful-аллокатор* — каждый контейнер ссылается на домен. Копирование аллокатора копирует `shared_ptr` (атомарный счётчик ссылок), поэтому копировать такие аллокаторы в горячем коде дороже, чем статические.
- Правила распространения: `propagate_on_container_move_assignment = true`, `propagate_on_container_copy_assignment = false`, `propagate_on_container_swap = true`, `select_on_container_copy_construction` возвращает копию. Это нужно, потому что при присваивании контейнеров с разными доменами нельзя молча переносить память из одной арены в другую.
- `rebind` сохраняет категорию, поэтому узлы `std::map` и control block `shared_ptr` выделяются из того же домена (`:L64-L66`).
- `allocate(n)` вызывает `IAllocator::allocate(n * sizeof(T), alignof(T))` с проверкой переполнения умножения (`:L93-L98`).
- Move-конструктор *копирует* `shared_ptr`, а не перемещает, потому что отладочные прокси MSVC могут обратиться к moved-from аллокатору (комментарий `:L82-L85`).

`MakeSharedWithDeleter` аллоцирует объект в пуле, создаёт `T` через placement new и возвращает `shared_ptr` с кастомным deleter и control block, выделенным тем же STL-адаптером (`src/engine/utilsModule/memory/resourceAllocator.h:L113-L148`). Заметка: deleter-колбэк пользователя здесь *только уведомление*, а `~T()` и возврат слота выполняет вспомогательная структура `Cleanup` в любом случае (`:L130-L146`).

## 6. Стоимость

**Выделение.** Для арены — одна проверка границы и сложение (единицы наносекунд); для пула — теоретически два присваивания, на деле плюс \(O(P)\) обход; для free list — линейный проход по списку; для `malloc` — зависит от реализации, обычно десятки–сотни наносекунд плюс возможный системный вызов при росте.

**Синхронизация.** Каждый вызов под `SynchronizedAllocator` берёт `std::mutex`. Незанятый мьютекс стоит порядка десятков наносекунд, занятый — планировщик и очередь. Именно поэтому арена кадра (`FrameArena`) *не синхронизирована* и привязана к потоку-владельцу.

**Память.** `FrameArena` держит пик кадра: `stats()` отдаёт `reserved`, `used`, `peak`, `allocations` (`src/engine/utilsModule/memory/allocator.h:L13-L18`), где `peak` охватывает все интервалы между сбросами (комментарий `src/engine/utilsModule/memory/frameArena.h:L24`). Страницы не освобождаются: резидентная память равна пику самого тяжёлого кадра за всё время работы.

**Что движок меряет.** `AllocationTracker` собирает итоги по 11 категориям и список живых выделений, `MemoryProfiler` в профилировщике отдаёт снимок (`src/engine/profilerModule/memoryProfiler.h:L55-L62`) и окно редактора показывает его (`src/engine/editorModule/profillerWindow.cpp:L183`). Это учёт живых байт, а не время выделения: бенчмарка скорости аллокаторов в `testModule/` не найдено (поиск по имени).

!!! info "Вывод (оценка, не замер)"
    Если в кадре тысячи drawable, то каждый узел `multimap` — отдельное выделение, и без арены это тысячи обращений к `malloc` на каждый список в кадре. С ареной это сложения указателя; страницы выделяются один раз и переиспользуются, поэтому в установившемся режиме кадр не обращается к куче за узлами. Размер `Drawable` и число узлов здесь не измерялись, количественной оценки нет.

## 7. Альтернативы и современная практика

!!! abstract "Теория"
    - **`std::pmr`.** C++17 вводит `std::pmr::memory_resource`, `polymorphic_allocator` и готовые `monotonic_buffer_resource`, `unsynchronized_pool_resource`, `synchronized_pool_resource` (стандарт C++17, [mem.res]). `IAllocator` + `StlAllocator(shared_ptr)` — тот же замысел в собственной упаковке: полиморфный ресурс и stateful-адаптер к STL. Отличие: pmr не владеет ресурсом (только указатель), здесь домен удерживается `shared_ptr` — безопаснее по времени жизни, дороже на копию аллокатора. Контейнеры типа `std::pmr::vector` имеют другой тип, чем `std::vector<T, StlAllocator<T>>`, что для обоих решений создаёт ту же проблему «заражения» типов.
    - **Slab-аллокатор.** J. Bonwick, «The Slab Allocator: An Object-Caching Kernel Memory Allocator», USENIX Summer 1994. Пул объектов с кэшем «уже сконструированных» объектов; страницы выровнены, поэтому поиск страницы по указателю — маска, а не обход (контраст с `locate`).
    - **Современные универсальные аллокаторы.** jemalloc: J. Evans, «A Scalable Concurrent malloc(3) Implementation for FreeBSD», BSDCan 2006; mimalloc: D. Leijen, B. Zorn, L. de Moura, «Mimalloc: Free List Sharding in Action», APLAS 2019. Thread-local кэши и сегрегированные списки по размерным классам устраняют бóльшую часть выигрыша от самописного пула при нагрузке «много мелких объектов, много потоков».
    - **Buddy-система.** Knuth, TAOCP vol. 1, §2.5. Размеры блоков — степени двойки, слияние за \(O(1)\) по адресу «приятеля», цена — внутренняя фрагментация до 50%. Основа физического аллокатора страниц Linux.
    - **Frame allocators в играх.** Арена на кадр и две арены «чётный/нечётный кадр» (для данных, переживающих кадр на один шаг, например при `frames in flight`) — стандартный приём (Gregory, гл. «Memory Management»).

Как выбирать: если нагрузка — много мелких объектов одного размера с разным временем жизни, пул окупается; если данные одного кадра — арена безусловно хороша (измеримо дешевле и проще); для «всего остального» берите универсальный аллокатор уровня mimalloc/jemalloc, а не пишите free list. Free list в движке полезен как *учебный пример* и как источник учёта по категориям, а не как замена кучи высокого качества. Это согласуется с выводом Berger et al., приведённым в разделе 1.

## 8. Упражнения

1. **Выравнивание на бумаге.** Для адресов \(p \in \{\mathrm{0x2001},\ \mathrm{0x2008},\ \mathrm{0x2040}\}\) и \(a \in \{8, 16, 64\}\) посчитайте \(\pi(p, a)\) по формуле 3.1. Затем для `FreeListAllocator` с \(h = 16\) (два `size_t`) найдите `pad` и итоговый пользовательский адрес для свободного узла с адресом \(\mathrm{0x2001}\) и \(a = 32\); убедитесь, что адрес заголовка \(u - 16\) лежит не раньше начала узла.
2. **Фрагментация (эксперимент в `testModule/`, без правки движка).** Напишите временный драйвер, который создаёт `FreeListAllocator` в режимах `FirstFit` и `BestFit` и прогоняет по 100 000 случайных операций (размеры \(\in [16, 4096]\), 55% allocate / 45% free случайного живого блока, фиксированный seed). Каждые 1000 шагов считайте \(\Phi_{ext}\) по `stats()` и по обходу списка (для обхода понадобится временная копия логики в драйвере: у класса нет публичного доступа к списку). Сравните кривые и объясните разницу с точки зрения раздела 4.3. Результат не коммитится (см. правила проекта о временных проверках).
3. **Стоимость `locate`.** Измерьте время `allocate`+`deallocate` пула при 128 слотах на страницу для \(N \in \{128, 1280, 12800, 128000\}\) живых объектов. Постройте график времени на операцию от \(P = N/128\) и убедитесь в линейном росте. Предложите (на бумаге) схему, при которой `locate` становится \(O(1)\): страницы выровнены по собственному размеру, адрес страницы получается маской, а флаги `live` хранятся в заголовке страницы. Какой дополнительный запрос она предъявляет к upstream-аллокатору (`HeapAllocator::allocate(size, alignment)`)?
4. **Время жизни арены.** Объясните, почему `FrameArena::reset()` бросает исключение при `use_count() != 1`, а `MonotonicAllocator::reset()` — нет. Что произойдёт, если контейнер списка drawable пережил `reset()` и потом обращается к узлам? Пользуясь уроками [Корутины](coroutines.md) и [Work stealing](work-stealing.md), опишите, как джоб на другом потоке, держащий указатель в арену, может нарушить правило из комментария `src/engine/utilsModule/memory/frameArena.h:L9-L10` и как это можно отловить.

## См. также

- Справочник: [Контейнеры, идентификаторы и аллокаторы](../../engine/foundation/containers-memory.md), [Профилирование (MemoryProfiler)](../../engine/foundation/profiling.md), [Менеджеры ресурсов](../../engine/resources/resource-managers.md).
- Соседние уроки: [Хранилище ECS](ecs-storage.md) (почему `ChunkedVector` даёт стабильные адреса), [Управление ресурсами](resource-management.md) (время жизни ресурсов через `shared_ptr` и `MakeShared`), [Игровой цикл](game-loop.md), [Корутины](coroutines.md), [Планирование систем](system-scheduling.md).
- Wiki: `wiki/entities/allocators.md`.
