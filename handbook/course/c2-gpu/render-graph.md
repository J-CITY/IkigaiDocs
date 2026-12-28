---
title: "C2.6 Render graph"
description: "Как компилятор зависимостей строит расписание кадра: версии ресурсов, рёбра RAW/WAR/WAW, топологическая сортировка Кана, отсечение мёртвых проходов, барьеры, времена жизни и aliasing transient-целей как раскраска интервального графа, async compute"
verified_at: 1ec2e166
---

# C2.6 Render graph

В C2.3 мы разбирали барьеры как отдельные команды, в C2.2 — кадры в полёте. Render graph объединяет оба предмета: он **выводит** порядок проходов и барьеры из объявленных доступов к ресурсам. Справочная страница: [Render graph](../../engine/rendering/render-graph.md); формат JSON: [pipeline JSON](../../engine/rendering/pipeline-json.md).

Предпосылки: C2.3 (барьеры, RAW/WAR/WAW как состояния памяти), C2.4 (дескрипторы, чтобы понимать, что значит «ресурс используется»).

## 1. Задача

Кадр — это десятки проходов: G-buffer, тени, освещение, пост-обработка. У каждого есть входы и выходы. Без модели зависимостей порядок и синхронизацию приходится держать в голове автора pipeline, а ошибка проявляется как мерцание или как лишний барьер на каждом проходе. Render graph решает четыре задачи сразу.

1. **Порядок.** Из заявленных чтений и записей вывести допустимый порядок проходов.
2. **Отсечение.** Не выполнять проходы, результат которых никто не наблюдает.
3. **Синхронизация.** Поставить барьеры только там, где есть настоящая зависимость, и с правильными источником и приёмником.
4. **Память.** Узнать, когда временный ресурс жив, и разместить непересекающиеся по времени ресурсы в одной памяти (aliasing). Плюс (5) отправить независимую работу на асинхронную compute-очередь.

В IkigaiEngine всё это реализует чистая функция `GRAPH::Compile`, которая не знает ни про драйвер, ни про JSON. Важная оговорка: явный режим включается ключом `Graph.Enabled`, и **ни один поставляемый pipeline его не включает** (§5.1).

## 2. Базовые понятия

- **Pass** — единица работы: растровая стадия или compute-диспатч. Объявляет список использований (`Use`): ресурс, версия, режим доступа.
- **Resource** — именованный ресурс; может быть импортированным (пришёл из прошлого кадра), экспортируемым (виден снаружи графа), transient (живёт внутри кадра), буфером (`StorageBuffer`).
- **Версия ресурса.** Каждая запись создаёт новую версию. Версия 0 существует только у импортированных ресурсов. Читатель указывает, какую версию он ожидает увидеть. Это превращает неявный порядок «кто записал последним» в явные данные.
- **Hazard (зависимость по данным).** RAW — чтение после записи (настоящая зависимость), WAR — запись после чтения (нужно дождаться читателей), WAW — запись после записи.
- **DAG.** Проходы — вершины, зависимости — рёбра; цикл невозможен в корректном кадре.
- **Корни (roots).** Проходы, чьи эффекты наблюдаемы: с побочным эффектом (`SideEffect`) или последний писатель экспортируемого ресурса.
- **Transient-ресурс и lifetime.** Интервал \([f, l]\) индексов расписания от первого до последнего использования.
- **Aliasing.** Два ресурса с непересекающимися lifetime делят одну аллокацию.
- **Queue.** Графическая очередь и асинхронная compute-очередь, между которыми нужна передача владения.

```mermaid
flowchart LR
    J["JSON pipeline<br/>Stages, ResourceUses"] --> A["compileGraph<br/>(адаптер)"]
    A --> C["GRAPH::Compile"]
    C --> S["Schedule + Barriers<br/>Culled<br/>TransientLifetimes"]
    S --> R["resolveGraphBarriers<br/>(точные или консервативные)"]
    S --> AL["AllocateTransientTargets<br/>(aliasing)"]
    R --> X["цикл исполнения<br/>runStage / runComputeStage"]
    AL --> X
```

## 3. Математика

### 3.1 Граф и число рёбер

Пусть для ресурса \(r\) есть версии \(1..k\), писатель версии \(v\) — \(w_v\), множество читателей — \(R_v\). Рёбра:

- RAW: \(w_v \to q\) для каждого \(q \in R_v\), всего \(|R_v|\);
- WAW: \(w_{v-1} \to w_v\), одно на \(v \ge 2\);
- WAR: \(q \to w_v\) для каждого \(q \in R_{v-1}\), всего \(|R_{v-1}|\) (кроме случая \(q = w_v\), то есть in-place обновления).

Итого для ресурса не больше \(2\sum_v |R_v| + (k-1)\) рёбер, то есть **\(E = O(A)\)**, где \(A\) — число объявленных доступов. Рёбер не квадратично, а линейно по числу использований. Дополнительно добавляются явные рёбра `After`.

### 3.2 Сортировка Кана и детерминизм

Алгоритм Кана: пока есть вершина с входной степенью 0, выбрать её, добавить в порядок и уменьшить степени потомков. Если брать готовые вершины из min-heap по номеру прохода \(\text{id}\), то каждая вершина извлекается один раз за \(O(\log P)\), каждое ребро релаксируется один раз:

\[
T_{sort} = O(P \log P + E).
\]

**Утверждение.** Такой порядок — лексикографически наименьшая топологическая последовательность по \(\text{id}\).

*Доказательство.* Пусть \(\sigma^*\) — лексикографически наименьшая топологическая последовательность. Её первый элемент — источник (вершина без входящих рёбер). Наименьший источник \(s\) может стоять первым, потому что удаление источника оставляет DAG; значит \(\sigma^*_1 = s\) (иначе заменой на \(s\) последовательность стала бы лексикографически меньше). Далее индукция на оставшемся графе. Алгоритм на каждом шаге выбирает ровно наименьший доступный источник. ∎

Следствие: при отсутствии зависимостей расписание совпадает с порядком в JSON, а переупорядочение происходит только там, где его требуют рёбра. Слова «максимально близко к авторскому» в документации уточняются так: **лексикографически минимальный**. Это не минимизирует число перестановок или расстояние Кендалла. Если вершин осталось, но готовых нет, граф содержит цикл (см. §5.2).

### 3.3 Отсечение

Пусть \(\text{prod}(q)\) — писатели версий, которые читает \(q\) (только RAW). Живое множество — замыкание корней по \(\text{prod}\):

\[
\text{Live} = \text{closure}_{\text{prod}}(\text{Roots}).
\]

Это обратный обход графа за \(O(P + E_{RAW})\). Обратите внимание: рёбра WAR, WAW и `After` **не** распространяют «живость». Проход, чей результат перезаписан без чтения, отсекается, хотя порядок относительно перезаписывающего всё ещё задан.

### 3.4 Условие барьера

Для обычного (не буферного) ресурса с предыдущим доступом \(a\) и текущим \(b\) барьер нужен тогда и только тогда, когда

\[
B(a,b) = \text{write}(a) \lor \text{write}(b) \;\lor\; (a = \varnothing \land \text{imported}).
\]

Чтение после чтения (RAR) барьера не требует, потому что данные уже видимы. Для запросов видимости это достаточно только если все читатели используют тот же приёмник (стадия, layout). Это ограничение мы увидим в §5.5.

### 3.5 Времена жизни и раскраска интервального графа

Каждому transient-ресурсу \(i\) соответствует замкнутый интервал \([f_i, l_i]\) индексов расписания. Два ресурса **конфликтуют**, если интервалы пересекаются. Граф конфликтов — интервальный. Для него хроматическое число равно размеру наибольшей клики:

\[
\chi = \omega = \max_t \big|\{ i : f_i \le t \le l_i \}\big|.
\]

**Жадный алгоритм.** Отсортировать интервалы по \(f\) и каждый помещать в первую группу, чей последний интервал закончился строго раньше \(f\) (иначе открыть новую группу). **Он использует ровно \(\omega\) групп.**

*Доказательство.* Пусть мы обрабатываем интервал \(I\) с началом \(f\) и все \(g\) существующих групп заняты, то есть последний интервал каждой группы имеет \(l \ge f\). Все эти интервалы начались не позже \(f\) (сортировка), значит содержат точку \(f\) вместе с \(I\): получилась клика размера \(g+1\), поэтому \(g + 1 \le \omega\). Новая группа открывается только когда \(g \le \omega - 1\), а после неё групп не больше \(\omega\). ∎

Экономия памяти при одинаковом размере \(S\): \((n - \omega)\,S\) байт для \(n\) ресурсов одного класса. В движке ресурсы дополнительно делятся на классы по `(width, height, pixelType)`, так что оптимум достигается **внутри каждого класса**. Для ресурсов разного размера задача становится динамическим распределением памяти и NP-трудна.

!!! abstract "Теория"
    Интервальные графы совершенны, \(\chi = \omega\), а раскраска по возрастанию левого конца оптимальна: Kleinberg, Tardos, *Algorithm Design* (2005), раздел 4.1 «Interval Partitioning». Динамическое распределение памяти (dynamic storage allocation) NP-полно: Garey, Johnson, *Computers and Intractability* (1979).

### 3.6 Выигрыш асинхронной очереди

Пусть графическая цепочка занимает \(T_g\), compute-проход \(T_c\), а проходы, которые могут идти параллельно с ним, суммарно \(T_{par}\). Без асинхронности \(T = T_g + T_c\). С асинхронностью выигрыш ограничен перекрытием:

\[
T_{async} \ge T_g + T_c - \min(T_c,\ T_{par}) + t_{sync},
\]

где \(t_{sync}\) — цена передачи владения и семафоров. Если \(T_{par} = 0\) (следующий проход зависит от compute), выигрыша нет, а \(t_{sync} > 0\) делает асинхронность убыточной. Это объясняет эвристику движка в §5.7.

## 4. Алгоритм по шагам

```text
Compile(resources, passes):
  1. for each pass: register explicit After edges
     for each use: versions[res][ver].Writer/Readers; reject duplicates, version 0 writes,
                   read+write in one pass unless in-place (R->W, ver+1)
  2. for each resource timeline (no gaps): connect RAW (writer -> readers),
     WAW (prev writer -> writer), WAR (prev readers -> writer)
     roots += last writer of every Exported resource
  3. Kahn with min-heap by PassId; leftover -> "dependency cycle involving ..."
  4. live = closure of roots over RAW producers; the rest -> Culled
  5. walk order; for each live pass and each resource: derive Barrier{Before, After, Uav}
  6. async: tag at most one outstanding compute pass; first dependent gets WaitForCompute
  7. transient lifetimes [first, last] over the schedule; filter ineligible resources
adapter / runtime:
  8. resolveGraphBarriers: Barrier -> exact image/buffer barrier or conservative global
  9. AllocateTransientTargets: sort by first, greedy groups, native aliased allocation
 10. per frame: for pass in Schedule: join compute / alias activate / barriers / run stage
```

Пример из упражнения 1 показывает все шаги на малом графе.

```mermaid
flowchart LR
    G["GBuffer (A@1)"] -->|RAW A| L["Lighting (B@1)"]
    L -->|RAW B| Bl["Blur (C@1)"]
    L -->|RAW B| Bo["Bloom (D@1)"]
    Bl -->|RAW C| Co["Compose (Out@1, exported)"]
    Bo -->|RAW D| Co
    Dbg["Debug (U@1)"]:::dead
    classDef dead fill:#9e9e9e,color:#ffffff,stroke:#616161
```

## 5. Как это сделано в IkigaiEngine

### 5.1 Два режима и что реально работает

Структуры компилятора: `Access`, `Queue`, `Resource`, `Use`, `Pass`, `Barrier`, `Plan` (`src/engine/renderModule/renderGraph/renderGraphCompiler.h:L13-L68`). JSON-схема: блок `Graph` (`Enabled`, `Aliasing`, `Imports`, `Exports`) и `ResourceUses` у стадий (`src/engine/renderModule/renderGraph/renderGraphDescriptor.h:L7-L34`), блок `Execution` с `AsyncCompute` (`src/engine/renderModule/renderGraph/pipelineExecution.h:L13-L19`).

**Legacy (по умолчанию).** Адаптер превращает каждую стадию в проход без ресурсов, с `SideEffect = true` и зависимостью `After` от предыдущей, поэтому `Compile` возвращает тот же порядок, ничего не отсекает и не создаёт барьеров (`src/engine/renderModule/renderGraph/pipelineGraphAdapter.cpp:L180-L197`). Любые объявления графа без `Enabled` отвергаются.

**Explicit.** Требует Vulkan или DX12 (`src/engine/renderModule/renderGraph/pipelineGraphAdapter.cpp:L200-L203`), растровые или compute-стадии без `Once`, `UpdateInterval != 1`, `Bypass` и т. п., точное совпадение `ResourceUses` с reflection шейдера (`ValidateGraphMaterial`, `src/engine/renderModule/gameRenderer.cpp:L2189-L2242`).

!!! info "Вывод"
    Расписание `mGraphPlan.Schedule` исполняется всегда, даже в legacy-режиме (цикл в `src/engine/renderModule/gameRenderer.cpp:L1483-L1527`). Режим `Graph.Enabled` меняет не способ исполнения, а то, **кто решает порядок и барьеры**: компилятор или автор JSON.

Проверка текущего дерева: Python-разбор всех JSON в `assets/engine/renderPipeline` и `assets_packs/*/renderPipeline` находит 25 pipeline со `Stages`; ни у одного нет ключа `Graph`; блок `Execution` есть у одного (`assets_packs/virtual_geometry/renderPipeline/rendering/vg-occlusion.json:L3-L5`, только `DrivenMode`). Значит, в поставляемом контенте работает только legacy-ветка, а алгоритмы этого урока доступны как возможность кода и покрыты только модульным тестом `render_graph_compiler` (`testModule/CMakeLists.txt:L147-L148`, `testModule/unit/renderGraph/main.cpp:L14-L40`).

### 5.2 Версии и рёбра

Проверка использований и накопление версий (`src/engine/renderModule/renderGraph/renderGraphCompiler.cpp:L60-L86`): два доступа одного класса (оба чтения или обе записи) к одному ресурсу в проходе — ошибка; запись версии 0 или вторая запись версии — ошибка «Invalid or duplicate writer»; пара чтение+запись допустима только как in-place обновление `STORAGE_READ -> STORAGE_WRITE` или `ATTACHMENT_READ -> ATTACHMENT_WRITE` с версией записи на единицу больше (`:L26-L29`, `:L81-L85`). Рёбра по временной линии (`:L88-L123`):

`src/engine/renderModule/renderGraph/renderGraphCompiler.cpp:L103-L120`
```cpp
			if (version.Writer) {
				const auto writer = *version.Writer;
				for (auto reader : version.Readers) {
					connect(writer, reader);
					producers[reader].push_back(writer);
				}
				// All versions share the same allocation. Finish using the old contents
				// before overwriting them, even if no pass reads the new contents.
				if (previous) {
					if (previous->Writer) {
						connect(*previous->Writer, writer);
					}
					for (auto reader : previous->Readers) {
						if (reader != writer) {
							connect(reader, writer);
```

Комментарий объясняет **почему** WAW и WAR нужны: версии — это логические имена, а физически все версии ресурса делят одну аллокацию. В JSON версии нужно писать вручную (`UseDescriptor::Version`), в отличие от схем, где запись возвращает новый handle.

### 5.3 Сортировка и цикл

`src/engine/renderModule/renderGraph/renderGraphCompiler.cpp:L136-L145`
```cpp
	while (!ready.empty()) {
		const auto id = ready.top();
		ready.pop();
		order.push_back(id);
		for (auto next : edges[id]) {
			if (--indegree[next] == 0) {
				ready.push(next);
			}
		}
	}
```

`ready` — `std::priority_queue<PassId, std::vector<PassId>, std::greater<>>` (`:L129`): min-heap, то есть именно тот порядок, для которого доказано утверждение из §3.2. Если отсортированы не все проходы, бросается `invalid_argument` со списком проходов с ненулевой входной степенью (`:L146-L154`); это проверяет тест `rejectsDataAndOrderCycle` (`testModule/unit/renderGraph/main.cpp:L38-L39`).

### 5.4 Отсечение

Корни: проходы с `SideEffect` и последний писатель каждого экспортируемого ресурса (`:L51-L53`, `:L124-L126`). Обход идёт по `producers`, заполняемому только RAW-рёбрами (`:L156-L164`), как в §3.3. Отсечённые проходы попадают в `Plan::Culled` (`:L174-L178`). Тест показывает единственный случай: писатель в неиспользуемый ресурс отсекается (`testModule/unit/renderGraph/main.cpp:L24`).

!!! bug "Подозрение"
    Поле `Plan::Culled` нигде за пределами компилятора не читается: рантайм итерирует только `Schedule` (`src/engine/renderModule/gameRenderer.cpp:L1483`). Отсечённая стадия не исполняется, но её текстуры и материалы всё равно создаются в конструкторе pipeline. Наблюдение, а не вердикт.

### 5.5 Барьеры

Правила §3.4 закодированы в одной строке (`src/engine/renderModule/renderGraph/renderGraphCompiler.cpp:L205-L209`):

```cpp
			else if ((previous && (IsWrite(previous->Mode) || pair.Write)) || (!previous && resources[resource].Imported)) {
				scheduled.Barriers.push_back(
					{ resource, IsStorage(current->Mode) || (previous && IsStorage(previous->Mode)), previous, current->Mode });
			}
			last[resource] = Barrier::SourceAccess { id, current->Mode };
```

`Barrier` хранит источник (`Before{Pass, Mode}`), приёмник (`After`) и флаг `Uav`. Для буферов (`StorageBuffer = true`) компилятор ведёт писателя и список читателей: читатель получает барьер от писателя, а новый писатель получает барьеры от писателя и от каждого ещё не закрытого читателя, после чего список читателей очищается (`:L183-L204`).

Из барьеров компилятора адаптер делает вызовы драйвера (`resolveGraphBarriers`, `src/engine/renderModule/renderGraph/pipelineGraphAdapter.cpp:L452-L514`): точный `GraphImageBarrier` в трёх узких случаях (depth → sampled; mip-chain compute; storage write → sampled), точный `GraphBufferBarrier` для буферов, иначе `Conservative = true` и общий барьер. Обязательное условие для точного образного барьера — единственный читатель записи (`HasSoleReader`, `:L74-L93`; комментарий об этом ограничении `:L150-L152`).

!!! info "Вывод"
    В §3.4 барьер у второго читателя одной версии не создаётся (RAR). Это корректно только при том, что первый барьер видим обоим. Поэтому адаптер, обнаружив двух читателей, переводит барьер первого в консервативный: в Vulkan это глобальный `eAllCommands -> eAllCommands` (`src/engine/renderModule/backends/vk/driverVk.cpp:L3104-L3107`), покрывающий и второго читателя. Если бы не было консервативного отката, второй читатель на другой стадии мог бы прочитать невидимые данные. Упражнение 1 показывает, у какого прохода барьера нет.

Драйверы реализуют хуки по-разному: Vulkan строит `ImageMemoryBarrier2` с точными стадиями и масками (`src/engine/renderModule/backends/vk/driverVk.cpp:L3109-L3145`), DX12 переводит состояние ресурса (`src/engine/renderModule/backends/dx12/driverDx12.cpp:L1141-L1156`) и ставит UAV-барьер только при `uav` (`:L1134-L1139`). Базовые реализации бросают `logic_error` (`src/engine/renderModule/backends/interface/driverInterface.cpp:L215-L233`), поэтому на GL и Metal явный граф запрещён.

### 5.6 Времена жизни и aliasing

Transient-кандидат (`src/engine/renderModule/renderGraph/renderGraphCompiler.cpp:L239-L272`) остаётся им, только пока все его доступы на графической очереди, запись — `ATTACHMENT_WRITE`, чтение — `SAMPLED` или `ATTACHMENT_READ`, а первое использование — запись с очисткой (прежнее содержимое не нужно). Результат `{Name, First, Last}` — индексы расписания; комментарий «линейный интервал доказывает порядок только внутри одной очереди» (`:L239`) — причина исключения compute-доступов. Адаптер помечает `Transient` только простые 2D-цели без мипов и без неявных имён вроде `CloudShadowMap` или `Display` (`src/engine/renderModule/renderGraph/pipelineGraphAdapter.cpp:L53-L65`).

Группировка (`src/engine/renderModule/gameRenderer.cpp:L2844-L2861`) — жадный алгоритм из §3.5:

`src/engine/renderModule/gameRenderer.cpp:L2845-L2861`
```cpp
		auto lifetimes = plan.TransientLifetimes;
		std::stable_sort(lifetimes.begin(), lifetimes.end(), [](const auto& a, const auto& b) { return a.First < b.First; });
		using Compatibility = std::tuple<int, int, PixelFormat>;
		using Group = std::vector<const GRAPH::Plan::TransientLifetime*>;
		std::map<Compatibility, std::vector<Group>> groups;
		for (const auto& lifetime : lifetimes) {
			const auto& descriptor = resources.at(lifetime.Name);
			auto& compatible = groups[{ descriptor.width, descriptor.height, descriptor.pixelType }];
			const auto free
				= std::find_if(compatible.begin(), compatible.end(), [&](const auto& group) { return group.back()->Last < lifetime.First; });
			if (free == compatible.end()) {
				compatible.push_back({ &lifetime });
			}
			else {
				free->push_back(&lifetime);
			}
		}
```

Условие `Last < First` строгое, потому что интервалы замкнуты: если ресурс \(A\) читается в проходе 3, а \(B\) пишется в проходе 3, они одновременно живы. Группы из одного элемента пропускаются; остальным драйвер выделяет единую память (`createAliasedRenderTargets`: Vulkan, нужен `maintenance4`, `src/engine/renderModule/backends/vk/textureVk.cpp:L83-L105`; DX12 через `AliasHeapDx12`, `src/engine/renderModule/backends/dx12/textureDx12.cpp:L285-L297`). Перед первым проходом, использующим текстуру группы, исполняется `activateAliasedRenderTarget`: глобальный барьер и сброс состояния в Vulkan (`src/engine/renderModule/backends/vk/driverVk.cpp:L3147-L3152`), aliasing-барьер в DX12 (`src/engine/renderModule/backends/dx12/driverDx12.cpp:L1158-L1163`). Статистика `SavedBytes = AllocationBytes * (размер группы - 1)` выводится в лог `Render graph aliasing: ...`.

Aliased-текстуры нельзя читать по имени снаружи прохода, а экспорт ресурса исключает его из aliasing (`src/engine/renderModule/renderGraph/renderGraphCompiler.cpp:L243`).

### 5.7 Async compute

`Pass::PreferredQueue = ASYNC_COMPUTE` адаптер выставляет только если `Execution.AsyncCompute` включён и стадия — отражённая compute-программа (`src/engine/renderModule/renderGraph/pipelineGraphAdapter.cpp:L438-L445`). Компилятор переносит проход на compute-очередь, только если **следующий** в расписании от него не зависит; на очереди одновременно не более одного такого прохода (`src/engine/renderModule/renderGraph/renderGraphCompiler.cpp:L213-L238`):

```cpp
		if (!outstandingCompute && passes[pass.Id].PreferredQueue == Queue::ASYNC_COMPUTE && index + 1 < result.Schedule.size()
			&& !needsCompute(pass.Id, result.Schedule[index + 1].Id)) {
			pass.ExecutionQueue = Queue::ASYNC_COMPUTE;
			outstandingCompute = pass.Id;
		}
```

`needsCompute` истинна при ребре **или** при общем ресурсе, даже read/read: комментарий поясняет, что нативные состояния и владельцы queue family могут различаться (`:L214-L225`). Первому проходу, которому нужен результат compute, выставляется `WaitForCompute` (`:L228-L231`). Рантайм превращает это в `joinGraphCompute`; после цикла незавершённая работа join-ится тоже (`src/engine/renderModule/gameRenderer.cpp:L1481-L1487`, `:L1525-L1527`), а исполнение разрешено при `Execution.AsyncCompute && driver->hasGraphComputeQueue()` (`:L1481`). Выделенная очередь есть только в pipelined-режиме: на VK нужны timeline-семафоры, и передача владения буферами делается барьерами release/acquire (`src/engine/renderModule/backends/vk/driverVk.cpp:L1077-L1130`).

### 5.8 Отличия от Frostbite и Unreal

!!! abstract "Теория"
    Yuriy O'Donnell, «FrameGraph: Extensible Rendering Architecture in Frostbite», GDC 2017: три фазы (setup, compile, execute), виртуальные ресурсы, отсечение по счётчикам ссылок, транзитные ресурсы с aliasing. В Unreal Engine аналог — Render Dependency Graph (`FRDGBuilder`): проходы-лямбды, флаги `AsyncCompute`, выделение transient-ресурсов с aliasing. Hans-Kristian Arntzen, «Render graphs and Vulkan — a deep dive» (themaister.net, 2017) разбирает те же шаги для Vulkan, включая барьеры по версиям доступов.

| | Frostbite / UE RDG | IkigaiEngine |
|---|---|---|
| Описание графа | код C++ (лямбды setup/execute) | данные JSON, чистая функция `Compile` |
| Версии ресурсов | обычно неявные (handle) | явные числа в `ResourceUses` |
| Отсечение | по ссылкам, рантайм пропускает | `Plan::Culled`, рантайм не использует поле |
| Барьеры | по каждому доступу, split barriers | пары состояний; точные только при одном читателе, иначе консервативный |
| Aliasing | пулы памяти, подбор по размеру | группы по `(w, h, format)`, жадно по началу интервала |
| Режим по умолчанию | всегда граф | legacy: цепочка стадий, граф выключен |

## 6. Стоимость

- **CPU компиляции.** \(O(P \log P + A)\) на pipeline (§3.2), порядка тысячи операций для десятков проходов; выполняется при создании pipeline и при горячей перезагрузке (`src/engine/renderModule/gameRenderer.cpp:L2485`, `:L2604`), а не каждый кадр.
- **CPU кадра.** В цикле исполнения на каждый проход — несколько `execute`-лямбд (join, alias, барьеры, образные барьеры). Точные образные барьеры записываются отдельным `execute` на каждый образ (`src/engine/renderModule/gameRenderer.cpp:L1506-L1511`).
- **GPU.** Точный барьер заменяет глобальный `ALL_COMMANDS`, который сериализует всё; выигрыш — перекрытие независимых проходов. Консервативный путь остаётся для всего, что адаптер не смог доказать.
- **Память.** Aliasing экономит \((n - \omega) S\) на класс (§3.5), в логах — `saved_bytes`. Цена: любое использование aliased-цели вне расписания запрещено, а активация требует барьера.
- **Что измеряет движок.** Печатает `GRAPH_IMAGE_BARRIERS pass=... count=... conservative=...` (`src/engine/renderModule/renderGraph/pipelineGraphAdapter.cpp:L508-L511`) и итог aliasing; профайлер оборачивает compute-стадии в зону `Record Async Compute Stage` (`src/engine/renderModule/gameRenderer.cpp:L1515`). Измерения выигрыша на реальной сцене в репозитории нет, потому что граф не включён ни в одном pipeline.

## 7. Альтернативы и современная практика

- **Без графа, ручные барьеры** — то, что делает legacy-режим: проще, но порядок и синхронизацию держит автор.
- **Автоматический граф при каждом кадре (Frostbite, UE RDG).** Граф пересобирается каждый кадр из кода; позволяет динамически включать проходы. Цена — CPU на сборку и аллокации (UE жёстко оптимизирует это).
- **Статический граф, скомпилированный один раз (подход этого движка).** Дешевле в кадре, но структура фиксирована; конфликт с `Once` и `UpdateInterval` (§5.1).
- **Split barriers.** Разделение барьера на release после записи и acquire перед чтением позволяет GPU перекрыть работу между ними; граф их выводит естественно, потому что знает оба конца ребра. Движок использует только точечные барьеры.
- **Раскраска не интервалами, а размерами.** Для ресурсов разного размера применяют эвристики упаковки по убыванию размера; движок их избегает, группируя только равные форматы.

!!! abstract "Теория"
    Kahn, «Topological sorting of large networks», Communications of the ACM 5(11), 1962 — алгоритм из §3.2. Hennessy, Patterson, *Computer Architecture: A Quantitative Approach* — классификация RAW/WAR/WAW как hazard-ов.

## 8. Упражнения

**Упражнение 1 (бумага). Расписание.** Ресурсы: `A, B, C, D` — transient цветовые цели одного размера и формата (каждая очищается при первой записи), `Out` — экспортируется, `U` — прочий. Проходы в порядке JSON (номер — `PassId`):

| id | Имя | Использования |
|---|---|---|
| 0 | Compose | читает `C@1`, `D@1` (SAMPLED); пишет `Out@1` (ATTACHMENT_WRITE) |
| 1 | Blur | читает `B@1`; пишет `C@1` |
| 2 | Bloom | читает `B@1`; пишет `D@1` |
| 3 | Lighting | читает `A@1`; пишет `B@1` |
| 4 | GBuffer | пишет `A@1` |
| 5 | Debug | пишет `U@1` |

Найдите: порядок сортировки Кана, отсечённые проходы, барьеры по правилу §3.4, времена жизни transient-ресурсов и группы aliasing. У какого прохода барьера нет, хотя он читает записанный ресурс?

??? note "Ответ"
    Порядок Кана: 4, 3, 1, 2, 0, 5 (на каждом шаге берётся наименьший готовый id: 4 и 5 готовы сначала, после 4 готов 3, после 3 готовы 1 и 2 и т. д.). Culled: проход 5 (`U` никто не читает, не экспортирует и у прохода нет `SideEffect`). Расписание (индексы 0..4): GBuffer, Lighting, Blur, Bloom, Compose. Барьеры: Lighting (A: запись GBuffer → SAMPLED), Blur (B: запись Lighting → SAMPLED), Compose (C: запись Blur → SAMPLED, D: запись Bloom → SAMPLED), всего 4. **У Bloom барьера нет**: предыдущий доступ к `B` — чтение Blur, а RAR барьера не требует. Времена жизни: A [0,1], B [1,3], C [2,4], D [3,4]. Aliasing: A создаёт группу 1; B (First=1, у группы 1 Last=1 — не строго раньше) открывает группу 2; C (First=2 > 1) входит в группу 1; D (First=3, у групп 1 и 2 Last=4 и 3 — не раньше 3) открывает группу 3. Итог 3 группы {A,C}, {B}, {D}; \(\omega = 3\) в точке 3 (B, C, D живы одновременно), экономия одной цели.

**Упражнение 2 (бумага). WAR и WAW.** Ресурс `X` без импорта. `P0` пишет `X@1`; `P1` и `P2` (оба с `SideEffect`) читают `X@1`; `P3` пишет `X@2`; `P4` (`SideEffect`) читает `X@2`. Выпишите рёбра по типам, порядок Кана и барьер у `P3`. Что произойдёт, если `P3` объявит запись `X@1`?

??? note "Ответ"
    RAW: P0→P1, P0→P2, P3→P4. WAW: P0→P3. WAR: P1→P3, P2→P3. Порядок: P0, P1, P2, P3, P4 (единственный). Барьер у P3: источник — чтение P2 (последний доступ к `X`), приёмник `ATTACHMENT_WRITE`, потому что текущий доступ — запись. Объявление `X@1` вторым писателем даёт `invalid_argument` «Invalid or duplicate writer of X» (`src/engine/renderModule/renderGraph/renderGraphCompiler.cpp:L72-L74`).

**Упражнение 3 (бумага). Асинхронная очередь.** К графу из упражнения 1 добавьте проход `Histogram` (id 0, остальные номера +1) с `PreferredQueue = ASYNC_COMPUTE`, пишущий storage-буфер `H@1`, который читает `Compose`. Найдите порядок, очередь `Histogram`, проход с `WaitForCompute`, барьер для `H`, и объясните, почему сдвинулись времена жизни. Затем поставьте `Histogram` после `Bloom` в JSON: изменится ли очередь?

??? note "Ответ"
    Порядок: Histogram, GBuffer, Lighting, Blur, Bloom, Compose (Debug отсекается). `Histogram` стоит первым и не делит ресурсов со следующим проходом (`GBuffer`), поэтому уходит на `ASYNC_COMPUTE`. `WaitForCompute` получает `Compose`, ему нужен `H`. Барьер для `H` у `Compose`: источник запись Histogram (`STORAGE_WRITE`), приёмник `STORAGE_READ`, `Uav = true`. Индексы расписания сдвинулись на 1 (Histogram занимает индекс 0): A [1,2], B [2,4], C [3,5], D [4,5]; группы aliasing те же. Если поставить `Histogram` в JSON после `Bloom` (id 3), порядок не изменится: он готов с самого начала и имеет наименьший id среди готовых проходов, поэтому снова идёт первым. Если же поставить его последним (id 6), он окажется в расписании прямо перед `Compose`: `needsCompute(Histogram, Compose)` истинна (есть ребро), проход остаётся на графической очереди и `WaitForCompute` не нужен. Вывод: выгода от async compute зависит от **порядка id** так же, как и от зависимостей.

**Упражнение 4 (эксперимент в `testModule`, без правки движка).** Скопируйте шаблон `testModule/unit/renderGraph/main.cpp`, задайте графы из упражнений 1–3 и сравните вывод `Compile` с ответами (порядок, `Culled`, `Barriers`, `TransientLifetimes`). Целевой тест `render_graph_compiler` уже собирается (`testModule/CMakeLists.txt:L147-L148`). Локальную копию не коммитьте: постоянные тесты оформляются отдельной задачей. Дополнительно поймайте случай, который наш предикат §3.4 пропускает: два читателя разной стадии одной версии, и проверьте, как `resolveGraphBarriers` на уровне адаптера переводит его в консервативный барьер.

## См. также

- Движок: [Render graph](../../engine/rendering/render-graph.md), [pipeline JSON](../../engine/rendering/pipeline-json.md), [RHI](../../engine/rendering/rhi.md), [бэкенд Vulkan](../../engine/rendering/backend-vulkan.md), [бэкенд DX12](../../engine/rendering/backend-dx12.md), [архитектура рендера](../../engine/rendering/architecture.md).
- Уроки: [Барьеры](barriers.md), [Кадры в полёте](frames-in-flight.md), [Дескрипторы и bindless](descriptors-bindless.md), [Один шейдер — четыре API](spirv-cross-compilation.md), [GPU-конвейер](gpu-pipeline.md), [Системное расписание](../c1-architecture/system-scheduling.md).
