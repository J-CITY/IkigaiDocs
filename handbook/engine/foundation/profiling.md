---
title: Профилирование, логирование и время
description: CPU ProfilerSpy и Profiler, трассировка Tracy (traceModule), GPU GpuStageProfiler в renderModule, MemoryProfiler над AllocationTracker, Logger и Timer
verified_at: 3d53a5a6
---

# Профилирование, логирование и время

## 1. Назначение и границы

Страница описывает пять связанных наборов инструментов диагностики:

1. **CPU-профилировщик**: `Profiler` и `ProfilerSpy` (`src/engine/profilerModule/profiler.h`, `profilerSpy.h`).
2. **GPU-профилировщик по стадиям**: `GpuStageProfiler` (`src/engine/renderModule/diagnostics/gpuStageProfiler.h`, `.cpp`); после выделения из `profilerModule` живёт в `renderModule`, пространство имён осталось `IKIGAI::PROFILER`.
3. **Профилировщик памяти**: `MemoryProfiler`, `GpuMemoryProfiler`, `CaptureProcessMemory`.
4. **Логирование и время**: `LOGG::Logger` и `TIME::Timer` из `src/engine/utilsModule/log/` и `src/engine/utilsModule/time/`.
5. **Трассировка Tracy**: макросы `IKIGAI_PROFILE_*` и `PROFILER::TRACE::*` в отдельном модуле `src/engine/traceModule/trace.h` (раздел 4.7).

Что **не** входит: отображение в редакторе (E7.5; здесь лишь окно профилировщика), счётчики draw calls `RenderStatistics` (E5.1), сами аллокаторы (см. [контейнеры и память](containers-memory.md)).

!!! warning "Не подтверждено"
    Состояние CPU-профилировщика на текущем коммите противоречиво: в `src/` и `testModule/` не найдено ни одного вызова `Profiler::Update`/`Profiler::UpdateEnd` и ни одного создания объекта `Profiler`, хотя окно редактора читает историю кадров, которую наполняет `UpdateEnd`. Подробности и оговорки - в разделе 8.

## 2. Место в архитектуре

```mermaid
flowchart TD
    subgraph CPU
      spy["ProfilerSpy<br/>(RAII)"] --> prof["Profiler<br/>(static state + mutex)"]
      prof --> hist["история отчётов<br/>(256 кадров)"]
      hist --> win["ProfillerWindow<br/>Frame time (flame graph)"]
    end
    subgraph GPU
      gm["GameRenderer::mGpuProfiler"] --> gsp["GpuStageProfiler"]
      gsp --> drv["DriverInterface::writeTimestamp /<br/>glQueryCounter"]
    end
    subgraph Memory
      pa["ProfiledAllocator"] --> at["AllocationTracker<br/>(utilsModule/memory)"]
      at --> mp["MemoryProfiler (фасад)"]
      gtok["GpuAllocationToken"] --> gmp["GpuMemoryProfiler"]
      mp --> snap["MemorySnapshot"]
      gmp --> snap
      pm["CaptureProcessMemory (ОС)"] --> snap
      snap --> win2["ProfillerWindow: Memory"]
    end
    subgraph Trace
      tr["IKIGAI_PROFILE_SCOPE / FRAME / COUNTER<br/>(traceModule/trace.h)"] --> tracy["Tracy (IKIGAI_ENABLE_TRACY)"]
    end
    subgraph Basics
      lg["Logger / LOG_*"]
      tm["Timer"]
    end
```

Окно «Profiler Window» имеет три вкладки: `Memory`, `Frame time`, `Draw statistics` (`src/engine/editorModule/profillerWindow.cpp:L82-L94`). GPU-профилировщик стадий в окне **не** отображается: поиск `gpuProfile` в `profillerWindow.cpp` результатов не дал; единственный потребитель - вывод `printGpuProfile` в консоль (`src/engine/renderModule/gameRenderer.cpp:L2550-L2559`); тестовых драйверов, вызывающих его, в `testModule/` сейчас нет.

## 3. Основные типы

| Тип | Файл:строки | Роль |
|---|---|---|
| `PROFILER_EVENT()` | `src/engine/profilerModule/profilerSpy.h:L7-L9` | Макрос: создаёт `unique_ptr<ProfilerSpy>` с именем `__FUNCTION__`, если профилировщик включён |
| `ProfilerSpy` | `src/engine/profilerModule/profilerSpy.h:L12-L18`, `src/engine/profilerModule/profilerSpy.cpp:L6-L18` | RAII-замер скоупа |
| `Profiler` | `src/engine/profilerModule/profiler.h:L11-L55` | Статическое состояние и мьютекс, отчёты, история |
| `ProfilerReport` | `src/engine/profilerModule/profilerReport.h:L9-L29` | `Action` (итоги по имени) и `Node` (событие для flame graph) |
| `GpuStageProfiler` | `src/engine/renderModule/diagnostics/gpuStageProfiler.h:L32-L65` | Пары timestamp-запросов, статистика по стадиям |
| `GpuProfileSnapshot`, `GpuStageTiming` | `src/engine/renderModule/diagnostics/gpuStageProfiler.h:L10-L30` | Результат: среднее, минимум, максимум, медиана, P95 |
| `MemoryProfiler` | `src/engine/profilerModule/memoryProfiler.h:L22-L67` | Фасад: делегирует CPU-реестр в `AllocationTracker` и добавляет GPU и процесс |
| `AllocationTracker` | `src/engine/utilsModule/memory/allocationTracker.h:L37-L57` | Реестр CPU-выделений с итогами по категориям (раньше жил в `MemoryProfiler`) |
| `MemorySnapshot` | `src/engine/profilerModule/memoryProfiler.h:L14-L21` | CPU + GPU + процесс |
| `GpuMemoryProfiler`, `GpuAllocationToken` | `src/engine/profilerModule/gpuMemoryProfiler.h:L99-L157` | Реестр GPU-ресурсов и RAII-токен |
| `CaptureProcessMemory` | `src/engine/profilerModule/processMemory.h:L11`, `src/engine/profilerModule/processMemory.cpp:L26` | Счётчики ОС (Win32 PSAPI, Mach, `/proc`) |
| `Logger`, `Log`, `Channel`, `Manager` | `src/engine/utilsModule/log/logger.h:L16-L190` | Каналы с уровнем, RAII-сообщение, выходы |
| `Timer` | `src/engine/utilsModule/time/time.h:L8-L40` | Синглтон времени кадра |
| `LoadTimer` | `src/engine/utilsModule/time/loadTimer.h:L7-L17`, `src/engine/utilsModule/time/loadTimer.cpp:L4-L19` | RAII-замер загрузки (опционально); реализация вынесена в `.cpp` |
| `IKIGAI_PROFILE_SCOPE`, `TRACE::setThreadName` | `src/engine/traceModule/trace.h:L3-L52` | Обёртки над Tracy, пустые без `IKIGAI_ENABLE_TRACY` |

## 4. Потоки данных и последовательности вызовов

### 4.1 CPU-профилировщик

Использование - вручную создаваемые «шпионы» скоупов. Макрос `PROFILER_EVENT()` в `src/` не используется (поиск по имени находит только определение); вместо него движок встраивает тот же шаблон:

```cpp
// src/engine/renderModule/gameRenderer.cpp:L632
	auto renderSceneCpuProfile = PROFILER::Profiler::IsEnabled() ? std::make_unique<PROFILER::ProfilerSpy>("GameRenderer::renderScene") : nullptr;
```

Найдено 10 мест такого вида: `CoroutineScheduler::tick` (`src/engine/coreModule/core/app.cpp:L143`), `Destruction::beforePhysics/afterPhysics` (`src/engine/coreModule/ecs/systems/destructionSystem.cpp:L79`, `:L509`), `Scene::findDrawables` (теперь в рендерере: `src/engine/renderModule/sceneRenderData.cpp:L990`), `VirtualGeometry` (`src/engine/renderModule/virtualGeometry/virtualGeometryRenderer.cpp:L531`), `GameRenderer::renderScene` (`src/engine/renderModule/gameRenderer.cpp:L632`), стадии рендера `Stage::<имя>` (`src/engine/renderModule/gameRenderer.cpp:L1053`), `GameRenderer::submitStages` (`src/engine/renderModule/gameRenderer.cpp:L1474`) и заполнение буферов в VK/DX12 (`src/engine/renderModule/backends/vk/gpuDrivenVk.cpp:L187`, `src/engine/renderModule/backends/dx12/gpuDrivenDx12.cpp:L202`).

```mermaid
sequenceDiagram
    autonumber
    participant S as ProfilerSpy (ctor)
    participant P as Profiler
    participant D as ProfilerSpy (dtor)
    S->>S: mStart = steady_clock::now()
    S->>P: IncreaseLevel() [lock mutex]
    Note over S,D: выполняется профилируемый код
    D->>D: mEnd = now()
    D->>P: Save(spy) [lock mutex]
    P->>P: __ELPASED_HISTORY[name] += длительность
    P->>P: __CALLS_COUNTER[name]++
    P->>P: Node{name, mFrameStart - spy.mStart, дл., уровень} в вектор потока
    D->>P: DecreaseLevel() [lock mutex]
```

- Конструктор шпиона фиксирует `steady_clock::now()` и зовёт `Profiler::IncreaseLevel` (`src/engine/profilerModule/profilerSpy.cpp:L6-L12`); деструктор ставит `mEnd`, вызывает `Save`, затем `DecreaseLevel` (`:L14-L18`).
- `IncreaseLevel`: при первом появлении потока устанавливает уровень 0 и создаёт пустой вектор вызовов, иначе увеличивает уровень (`src/engine/profilerModule/profiler.cpp:L160-L169`). Так уровень вложенности внешнего скоупа равен 0.
- `Save` под **одним глобальным мьютексом** `__SAVE_MUTEX` накапливает суммарное время по имени, счётчик вызовов и добавляет `Node` в вектор потока (`src/engine/profilerModule/profiler.cpp:L120-L141`).
- Каждый шпион = 3 захвата одного мьютекса (вход, `Save`, выход) + копия строки имени (`const std::string mName`, `src/engine/profilerModule/profilerSpy.h:L16`) + две вставки в `unordered_map` по строковому ключу.

!!! info "Вывод"
    Профилировщик измеряет также и самого себя: захват общего мьютекса сериализует потоки (рендер, воркеры задач), поэтому включённый профилировщик заметно меняет тайминги многопоточных участков. Это допустимо для отладки, но числа не годятся для «чистых» бенчмарков. Типичная альтернатива в индустрии - потоковые буферы без блокировок и слияние в конце кадра (Tracy, Superluminal, Unreal Insights).

**Отчёты и история.** `generateReportUnlocked` строит `ProfilerReport`: `mFrames`, прошедшее время, список `Action` (имя, суммарное время, процент от времени, число вызовов), отсортированный по убыванию через `std::multimap<double, string, greater<>>`, и полную копию дерева вызовов по потокам (`src/engine/profilerModule/profiler.cpp:L26-L48`). `UpdateEnd()` кладёт отчёт и длительность кадра в кольцевой буфер ёмкостью `kReportHistoryCapacity = 256` (`src/engine/profilerModule/profiler.cpp:L55-L64`, `:L111-L118`; константа - `src/engine/profilerModule/profiler.h:L34`). Копия истории для UI - `getReportHistory()` возвращает **копию всего вектора** (до 256 отчётов с деревьями вызовов) под мьютексом (`src/engine/profilerModule/profiler.cpp:L66-L75`, `:L179-L182`).

Проценты: \( p_i = 100\cdot T_i / T_{wall} \), где \( T_i \) - накопленное время `Action`, \( T_{wall} \) - время с момента `mLastTime`. `mLastTime` ставится в конструкторе `Profiler` и в `ClearHistory`, но не сбрасывается покадрово (`src/engine/profilerModule/profiler.cpp:L20-L24`, `:L88-L99`), а `__ELPASED_HISTORY` тоже накапливается между очистками - поэтому проценты относятся ко всему окну записи, а не к одному кадру. Для отдельного кадра пригодна только вкладка flame graph (`mCallsTree` очищается на кадре в `Update`, `:L101-L109`).

### 4.2 Окно «Frame time» и flame graph

`ProfillerWindow::drawFrameTime` включает/выключает запись (`Profiler::Enable/Disable`), берёт историю, рисует гистограмму длительностей кадров (`PlotHistogramPressed`), по клику выбирает кадр и строит flame graph для `mCallsTree` выбранного кадра (`src/engine/editorModule/profillerWindow.cpp:L96-L120`). Вершины отдаёт `ProfilerValueGetter`: `start = node.mStart`, `end = node.mStart + node.mDuration`, `level = node.level` (`:L21-L27`).

!!! bug "Подозрение"
    **Знак `mStart`.** Узел создаётся как `start = mFrameStart - p_spy.mStart` (`src/engine/profilerModule/profiler.cpp:L138`). `mFrameStart` ставится в начале кадра, шпион стартует позже, поэтому `mStart` **неположителен**: \( s=-o \), где \( o\ge 0 \) - смещение начала шпиона от начала кадра. `ProfilerValueGetter` не меняет знак и рисует отрезок \( [s,\;s+d]=[-o,\;-o+d] \) (\( d \) - длительность). Настоящий отрезок \( [o,\;o+d] \) в зеркальной системе координат имел бы вид \( [-o-d,\;-o] \). Пример: родитель \( o=0,\ d=10 \) рисуется на \( [0,10] \), вложенный потомок \( o=2,\ d=3 \) - на \( [-2,1] \), то есть выходит за границы родителя слева. Компенсации в `profillerWindow.cpp` не найдено. Это вывод из чтения кода, на экране не проверялось. Дополнительно: `PlotFlame` вызывается только для **первого непустого потока** из `unordered_map` (цикл завершается `break`, `src/engine/editorModule/profillerWindow.cpp:L112-L118`), а порядок обхода `unordered_map<thread::id,...>` не определён, так что может отобразиться не главный поток.

!!! bug "Подозрение"
    **Кто вызывает `Profiler::Update` и `UpdateEnd`?** Определения есть (`src/engine/profilerModule/profiler.cpp:L101-L118`), но в `src/` и `testModule/` поиск по `Profiler::Update`, `.UpdateEnd`, `->UpdateEnd` и по созданию объекта `Profiler` пуст; в `app.cpp` включены только заголовки (`src/engine/coreModule/core/app.cpp:L14-L15`). По истории git вызов `profiler.UpdateEnd()` существовал в старой версии `App` и позднее был закомментирован (коммиты `71924ff1`, `65a73ebc`). Если вызовов действительно нет, то: (1) история кадров остаётся пустой, вкладка «Frame time» показывает «No frame samples»; (2) `__WORKING_THREADS_CALLS` никогда не очищается и при включённой записи растёт на каждый скоуп (очистка есть только в `Update` и `ClearHistory`); (3) `mFrameStart` остаётся нулевым моментом эпохи, поэтому `mStart` в `Save` огромен по модулю. Не проверялось запуском.

!!! bug "Подозрение"
    **Исключение из деструктора.** `ProfilerSpy::~ProfilerSpy` вызывает `DecreaseLevel`, а тот бросает `std::logic_error`, если для потока нет записи уровня (`src/engine/profilerModule/profiler.cpp:L171-L177`). `ClearHistory` очищает `__WORKING_THREADS_LEVEL` (`:L91`), в том числе у потоков с живыми шпионами. Деструкторы по умолчанию `noexcept`, поэтому при такой гонке (очистка из UI-потока во время скоупа на другом потоке) процесс завершится через `std::terminate`. Сценарий выведен из кода, не воспроизводился.

Прочее: `Profiler::Update(float)` принимает неиспользуемый параметр; `mFrameStart` - `static inline`, `mLastTime` - поле экземпляра.

### 4.3 GPU-профилировщик стадий

`GpuStageProfiler` измеряет интервалы на GPU парой timestamp-запросов. Он живёт в `GameRenderer` (`src/engine/renderModule/gameRenderer.h:L664`) и с момента выделения из `profilerModule` находится в `src/engine/renderModule/diagnostics/`.

```mermaid
sequenceDiagram
    autonumber
    participant GR as GameRenderer::renderScene
    participant GP as GpuStageProfiler
    participant R as Renderer (команды)
    participant DR as DriverInterface
    GR->>GP: beginFrame() - ++Frame, читать готовые пары
    GP->>DR: readTimestamps(slot*2, 2) для старых пар
    GR->>GP: measure("Stage") -> Scope
    GP->>R: execute(writeTimestamp(slot*2))
    R->>DR: writeTimestamp
    Note over GR,DR: рендер стадии
    GR->>GP: ~Scope -> end(slot)
    GP->>R: execute(writeTimestamp(slot*2+1))
```

Ключевые решения (`src/engine/renderModule/diagnostics/gpuStageProfiler.cpp`):

- **Пара запросов на скоуп.** `measure(name)` берёт слот из списка свободных или создаёт новый, пока `Queries.size() < QueryPairCapacity` (не более `MaximumQueryPairs = 2048`, `src/engine/renderModule/diagnostics/gpuStageProfiler.cpp:L15`); иначе увеличивает `Dropped` и возвращает пустой `Scope` (`src/engine/renderModule/diagnostics/gpuStageProfiler.cpp:L204-L257`). Деструктор `Scope` записывает конечную метку (`end` - `src/engine/renderModule/diagnostics/gpuStageProfiler.cpp:L258-L268`).
- **Два бэкенда.** Vulkan/DX12: `DriverInterface::writeTimestamp/readTimestamps` (индексы `slot*2` и `slot*2+1`); `timestampDriver()` отказывается, если нет `TimestampQueries`, период нулевой или ёмкость меньше 2 (`src/engine/renderModule/diagnostics/gpuStageProfiler.cpp:L44-L56`). Десктопный OpenGL: `glQueryCounter(GL_TIMESTAMP)`, требует 64 бита счётчика (`glSupported` - `src/engine/renderModule/diagnostics/gpuStageProfiler.cpp:L27-L43`). Запись в драйвер идёт через `Renderer::execute`, если рендер-поток есть (`writeTimestamp` - `src/engine/renderModule/diagnostics/gpuStageProfiler.cpp:L19-L26`).
- **Задержка чтения 3 кадра.** `beginFrame()` обходит очередь `Pending` строго по порядку, останавливаясь на первой паре, которая ещё не закрыта (`!Ended`) или моложе `MinimumFrameDelay = 3` кадров (`src/engine/renderModule/diagnostics/gpuStageProfiler.cpp:L147-L202`, константа `src/engine/renderModule/diagnostics/gpuStageProfiler.cpp:L18`). Для GL дополнительно проверяется `GL_QUERY_RESULT_AVAILABLE`, для драйверного пути - успех `readTimestamps`. Так CPU не ждёт GPU (нет stall).
- **Перевод тиков.** Миллисекунды: \( t_{ms}=(T_1-T_0)\cdot \text{period}_{ns}\cdot 10^{-6} \) (`src/engine/renderModule/diagnostics/gpuStageProfiler.cpp:L163`), для GL тики уже в наносекундах (`src/engine/renderModule/diagnostics/gpuStageProfiler.cpp:L193`). Отрицательные интервалы считаются в `Dropped`.
- **Статистика по стадиям.** `record` ведёт для каждого имени (максимум 512 имён, `src/engine/renderModule/diagnostics/gpuStageProfiler.cpp:L16`, `src/engine/renderModule/diagnostics/gpuStageProfiler.cpp:L87-L91`) счётчик, сумму, минимум, максимум и кольцо последних 4096 образцов (`MaximumRetainedSamples`, `src/engine/renderModule/diagnostics/gpuStageProfiler.cpp:L17`; запись в `Recent[Count % 4096]` - `src/engine/renderModule/diagnostics/gpuStageProfiler.cpp:L96-L101`).
- **Снимок.** `snapshot()` сортирует копию колец и считает медиану и P95 линейной интерполяцией: \( \text{index}=q\,(n-1) \), результат \( x_{\lfloor i\rfloor}+(x_{\lceil i\rceil}-x_{\lfloor i\rfloor})(i-\lfloor i\rfloor) \) (`src/engine/renderModule/diagnostics/gpuStageProfiler.cpp:L270-L293`). Среднее считается по **всем** образцам (`Sum/Count`), а медиана и P95 - только по последним 4096, поэтому на долгой сессии эти числа описывают разные окна.
- **Сброс.** `reset()` увеличивает `Generation` и очищает статистику; запросы, созданные до сброса, дочитываются, но не попадают в новые данные (`src/engine/renderModule/diagnostics/gpuStageProfiler.cpp:L142-L146`, проверка `query.Generation == mImpl->Generation`).

Точки измерений: `Frame`, `Ordinary GPU cull`, по одной на стадию пайплайна и вложенные измерения VG (`src/engine/renderModule/gameRenderer.cpp:L629-L630`, `:L784`, `:L1051`; `src/engine/renderModule/virtualGeometry/virtualGeometryGpuSelection.cpp:L123`). Включение: `GameRenderer::enableGpuProfiling` (`src/engine/renderModule/gameRenderer.cpp:L2541-L2543`).

!!! abstract "Теория"
    Асинхронное чтение timestamp-запросов с задержкой в несколько кадров - стандартный приём (OpenGL: `GL_ARB_timer_query`, Vulkan: `vkCmdWriteTimestamp` + `vkGetQueryPoolResults`, D3D12: `EndQuery(TIMESTAMP)` + `ResolveQueryData`). Описание подходов - Wicked Engine, «GPU profiler» (wickedengine.net), и документация API соответствующих графических API.

### 4.4 Профилирование памяти

**CPU.** Реестр выделений переехал из `profilerModule` в `utilsModule/memory`: `MEMORY::AllocationTracker` (`src/engine/utilsModule/memory/allocationTracker.h:L37-L57`) - никогда не уничтожаемый синглтон (`new` без `delete`, комментарий «keep it available during late teardown», `src/engine/utilsModule/memory/allocationTracker.cpp:L6-L10`), потому что освобождения возможны во время завершения процесса. Он хранит `unordered_map<адрес, MemoryAllocation>` под мьютексом и итоги по `MEMORY::Category` (байты, пик, число выделений). Операции: `record` (дубликаты адреса увеличивают счётчик `mDropped`, `:L12-L31`), `take` (снять запись; сверяется аллокатор-владелец, `:L33-L50`), `releaseAllocator` (убрать все записи арены, `:L52-L69`), `captureSnapshot` (`:L71-L83`). Всё это существует только при `IKIGAI_ENABLE_MEMORY_TRACKING`; иначе методы пусты (`#if` внутри каждого, `src/engine/utilsModule/memory/allocationTracker.h:L12-L14`). `PROFILER::MemoryProfiler` остался тонким фасадом с теми же методами: он делегирует их трекеру и в `captureSnapshot` добавляет GPU-снимок и данные процесса (`src/engine/profilerModule/memoryProfiler.h:L22-L66`). Причина разделения: арены и аллокаторы (`MonotonicAllocator`, `ProfiledAllocator`) пишут в трекер напрямую и больше не зависят от модуля профилировщика. Заполняют реестр `ProfiledAllocator` и логически отслеживаемые арены (см. [контейнеры и память](containers-memory.md), раздел 4.7).

**GPU.** `GpuMemoryProfiler::instance()` хранит записи о ресурсах (`GpuAllocationInfo`: бэкенд, тип ресурса, байты, режим измерения `ReportedAllocation/EstimatedStorage/Unavailable`), а `GpuAllocationToken` регистрирует ресурс при создании и снимает при разрушении нативной обёртки (после fence GPU) - `src/engine/profilerModule/gpuMemoryProfiler.h:L33-L157`. `GpuMemorySampler` позволяет бэкендам отдавать данные о кучах (бюджет, использование) в момент снимка, вне замка реестра. Снимок содержит итоги по бэкендам и типам, кучи (`GpuHeapSnapshot`), счётчики потерянных записей.

**Процесс.** `CaptureProcessMemory()` читает счётчики ОС: Windows - `K32GetProcessMemoryInfo` и `GlobalMemoryStatusEx`; macOS - `task_info`; Linux - `/proc/self/status` и `/proc/meminfo` (`src/engine/profilerModule/processMemory.cpp:L26-L88`). Компилируется в реальный код только при `IKIGAI_ENABLE_MEMORY_TRACKING` (`:L28`).

**Отображение.** Вкладка `Memory` строит таблицы по `MemorySnapshot` и сортирует выделения по размеру (`src/engine/editorModule/profillerWindow.cpp:L180-L212`); список категорий и типов ресурсов закреплён `static_assert`-ами на размер перечислений (`:L34-L36`). Снимок делается по кнопке «Capture snapshot» (`:L215`), а не непрерывно.

### 4.5 Логирование

`Logger` - лёгкий логгер с каналами: `Logger(channelName)` берёт канал у `Manager` (создаёт при отсутствии, `src/engine/utilsModule/log/logger.cpp:L137-L141`, `:L173-L182`). Методы `debug/info/notice/warning/error/critic` возвращают временный `Log` (RAII): сообщение накапливается в `std::optional<std::ostringstream>` и **печатается в деструкторе**, если уровень сообщения не ниже уровня канала (`src/engine/utilsModule/log/logger.cpp:L11-L19`, `:L35-L41`). Уровни: `Debug < Info < Notice < Warning < Error < Critic` (`src/engine/utilsModule/log/logger.h:L19`). Вывод идёт во все зарегистрированные `Output` (копия списка под мьютексом, вызов вне замка - `src/engine/utilsModule/log/logger.cpp:L184-L193`).

Макросы `LOG_INFO/LOG_WARNING/LOG_ERROR` разворачиваются в `ServiceManager::Get<Logger>().info()` и т. п. (`src/engine/utilsModule/log/loggerDefine.h:L25-L27`): логгер должен быть зарегистрирован в `Core::Core` (`src/engine/coreModule/core/core.cpp:L137-L139`); до этого `Get` бросит исключение. Макрос `IKIGAI_COUT` - прямой вывод в `std::cout`/logcat, минующий каналы (`src/engine/utilsModule/log/loggerDefine.h:L14-L22`).

Нюансы:

- Аргументы `LOG_*` **вычисляются всегда**, даже если уровень отключён: фильтр срабатывает внутри `operator<<`, после вычисления выражения.
- `OutputConsole::output` тело имеет только под `#ifndef NDEBUG` (`src/engine/utilsModule/log/logger.cpp:L121-L122`): в релизной сборке консольный вывод логгера пуст.
- На Android вывод идёт в logcat (`src/engine/utilsModule/log/logger.cpp:L124-L129`).

!!! bug "Подозрение"
    **Уровень канала по умолчанию равен `Critic`.** `Manager::mDefaultLevel = Log::Level::Critic` (`src/engine/utilsModule/log/logger.h:L188`), канал `default` создаётся с этим уровнем, а `Log` активен только при `level >= logger.getLevel()` (`src/engine/utilsModule/log/logger.cpp:L11-L19`). Поиск по `SetDefaultLevel` и `setLevel` в `src/` и `testModule/` вне самого модуля логирования результатов не дал. Тогда сообщения `LOG_INFO`, `LOG_WARNING`, `LOG_ERROR` (уровни ниже `Critic`) подавляются, а макроса для `critic` нет. Таких вызовов в движке порядка 96 (подсчёт по `src` вне модуля логирования), в том числе сообщения об ошибках корутин (`src/engine/coreModule/core/core.cpp:L349-L351`). Не проверялось запуском; возможно, уровень задаётся извне (переменная окружения, Lua), но этого не найдено.

### 4.6 Время: `Timer`

`TIME::Timer` - синглтон (`GetInstance`), `update()` вызывается раз в кадр (`App::runMainLoop`, см. [жизненный цикл приложения](../core/app-lifecycle.md)) и считает `dt` как разность `steady_clock` (`src/engine/utilsModule/time/time.cpp:L52-L57`). Свойства (по `time.h` и `time.cpp`):

| Метод | Значение |
|---|---|
| `getDeltaTime()` | \( \min(dt, 0.1\,\text{с})\cdot \text{scale} \) - сначала обрезка, потом масштаб (`src/engine/utilsModule/time/time.cpp:L15-L17`) |
| `getDeltaTimeUnscaled()` | Реальное `dt` без обрезки и масштаба |
| `getFixedDeltaTime()` | Фиксированный шаг симуляции, по умолчанию \( 1/50 \) с (`src/engine/utilsModule/time/time.h:L38`), не зависит от масштаба |
| `setScale(s)` | Принимает только конечные \( s\ge 0 \); 0 ставит игру на паузу (`src/engine/utilsModule/time/time.cpp:L41-L45`) |
| `setFixedDeltaTime(step)` | Принимает только конечные положительные значения |
| `getFPS()` | \( 1/dt \) по необрезанному `dt` |
| первый кадр | `dt = 0` (`firstFrame`) |

Обрезка до 0.1 с скрывает длинные паузы (отладчик, загрузка) от игровой логики; цена - игровое время отстаёт от реального. Поскольку фиксированный шаг не масштабируется, а `dt` масштабируется, при `scale > 1` за кадр набирается больше шагов симуляции (ограничение 8 шагов - в `App::update`, см. [app-lifecycle](../core/app-lifecycle.md)).

`LoadTimer` - RAII-таймер, печатающий `LOAD_TIMING stage=... ms=... path=...` только при `Config::PROFILE_LOADING` (`src/engine/utilsModule/time/loadTimer.h:L7-L17`, реализация - `src/engine/utilsModule/time/loadTimer.cpp:L4-L19`; флаг передаётся конструктором); комментарий уточняет, что для асинхронных загрузок в замер входит время приостановки.

### 4.7 Трассировка Tracy (`traceModule`)

Новый модуль `src/engine/traceModule/trace.h` отделён от `profilerModule` и ничего не знает о `Profiler`/`ProfilerSpy`. Он даёт пять макросов: `IKIGAI_PROFILE_SCOPE(name)` (зона `ZoneScopedN`), `IKIGAI_PROFILE_FRAME()` (`FrameMark`), `IKIGAI_PROFILE_COUNTER(name, value)` (`TracyPlot`, только при подключённом клиенте), `IKIGAI_PROFILE_ZONE_TEXT` и `IKIGAI_PROFILE_ZONE_VALUE`, а также функции `PROFILER::TRACE::setThreadName` и `isConnected` (`src/engine/traceModule/trace.h:L3-L52`). Без `IKIGAI_ENABLE_TRACY` всё это `((void)0)` или пустые inline-функции (`:L28-L52`): накладных расходов нет. Сборка: `cmake/Tracy.cmake` создаёт интерфейсную цель `ikigai_trace`; при включённой опции тянет Tracy v0.14.1 с проверкой SHA256 и режимами `TRACY_ON_DEMAND`, `TRACY_ONLY_LOCALHOST`, `TRACY_NO_BROADCAST`, `TRACY_NO_SYSTEM_TRACING` (`cmake/Tracy.cmake:L3-L35`).

Использование: порядка 65 вызовов `IKIGAI_PROFILE_SCOPE` в `src` (главный цикл `src/engine/coreModule/core/app.cpp:L118`, `:L141`, `:L162`, `:L186`; `IKIGAI_PROFILE_FRAME` - `:L152`; рендер, VK/DX12, задачи), имена потоков задают `App` (`src/engine/coreModule/core/app.cpp:L102`), пул задач (`src/engine/taskModule/task.cpp:L1147`) и потоки рендера (`src/engine/renderModule/executors/renderThread.cpp:L20`); счётчики идентификаторов кадров - `src/engine/renderModule/rendererFrame.cpp:L162`, `:L200`.

!!! info "Вывод"
    Теперь в движке два независимых CPU-инструмента: самодельный `Profiler`/`ProfilerSpy` с окном редактора и внешний Tracy, который включается только флагом сборки. Они не связаны: одно место кода может содержать и `IKIGAI_PROFILE_SCOPE`, и ручной `ProfilerSpy` (например `src/engine/coreModule/core/app.cpp:L141-L143`). Tracy решает перечисленные в разделе 4.1 проблемы самодельного профилировщика (глобальный мьютекс, копии строк) за счёт потоковых буферов, поэтому для измерений предпочтителен именно он.

## 5. Жизненный цикл ключевых объектов

- `Profiler::__ENABLED` - статический `atomic<bool>`; конструктор объекта `Profiler` **сбрасывает** его в `false` (`src/engine/profilerModule/profiler.cpp:L21-L24`), поэтому создание второго экземпляра выключит запись.
- `GpuStageProfiler` создаётся вместе с `GameRenderer`; первый `setEnabled(true)` выбирает бэкенд и фиксирует его до уничтожения (комментарий `Keep the backend chosen when the first query was allocated`, `src/engine/renderModule/diagnostics/gpuStageProfiler.cpp:L128-L141`). Деструктор удаляет GL-запросы; слоты драйвера не владеют объектами GL (`:L118-L127`).
- `AllocationTracker` и `GpuMemoryProfiler` живут до конца процесса (`MemoryProfiler` - фасад, также никогда не уничтожается, `src/engine/profilerModule/memoryProfiler.h:L24-L27`).
- `Logger` принадлежит `Core` (`unique_ptr`) и регистрируется в `ServiceManager`; `Timer` - статический синглтон.

## 6. Практические примеры

Типичный CPU-скоуп (шаблон движка):

```cpp
// src/engine/renderModule/gameRenderer.cpp:L1474
	auto submitCpuProfile = PROFILER::Profiler::IsEnabled() ? std::make_unique<PROFILER::ProfilerSpy>("GameRenderer::submitStages") : nullptr;
```

Скоуп GPU-измерения (стадия пайплайна):

```cpp
// src/engine/renderModule/gameRenderer.cpp:L1051
		auto stageProfile = mGpuProfiler.measure(stage->mName);
```

Вывод статистики GPU в консоль (используется в тестовых драйверах):

```cpp
// src/engine/renderModule/gameRenderer.cpp:L2550-L2559
void GameRenderer::printGpuProfile() const {
	const auto profile = gpuProfile();
	std::cout << "GPU_PROFILE supported=" << profile.Supported << " enabled=" << profile.Enabled << " pending=" << profile.PendingSamples
			  << " dropped=" << profile.DroppedSamples << " query_pairs=" << profile.AllocatedQueryPairs << std::endl;
	for (const auto& stage : profile.Stages) {
		std::cout << "LIGHTING_GPU_STAGE " << stage.Name << " mean_ms=" << stage.MeanMilliseconds << " samples=" << stage.Samples
				  << " median_ms=" << stage.MedianMilliseconds << " p95_ms=" << stage.Percentile95Milliseconds << std::endl;
	}
}
```

## 7. Конфигурация

| Параметр | Где | Эффект |
|---|---|---|
| `IKIGAI_ENABLE_MEMORY_TRACKING` (CMake, OFF) | `cmake/MemoryTracking.cmake:L3`, `:L6-L8` | Включает реестр CPU/GPU выделений и счётчики процесса |
| `IKIGAI_ENABLE_TRACY` (CMake, OFF) | `cmake/Tracy.cmake:L3`, `:L9-L35` | Подключает Tracy v0.14.1 в режиме on-demand, только localhost; определяет `IKIGAI_ENABLE_TRACY` для цели `ikigai_trace` |
| Чекбокс «Record frame time» | `src/engine/editorModule/profillerWindow.cpp:L96-L100` | `Profiler::Enable/Disable` |
| `GameRenderer::enableGpuProfiling(bool)` | `src/engine/renderModule/gameRenderer.cpp:L2541` | Включает GPU-замеры (только в коде, не в UI) |
| `Config::PROFILE_LOADING` | `src/engine/coreModule/config.h:L13`, задаётся в `src/engine/coreModule/core/application.cpp:L80` | Включает `LOAD_TIMING` (передаётся в `LoadTimer` как `enabled`, например `src/engine/coreModule/core/core.cpp:L131`) |
| Константы | `MaximumQueryPairs=2048`, `MaximumStages=512`, `MaximumRetainedSamples=4096`, `MinimumFrameDelay=3` (`src/engine/renderModule/diagnostics/gpuStageProfiler.cpp:L15-L18`), `kReportHistoryCapacity=256` | Не настраиваются |

## 8. Ограничения и типичные ошибки

- Один глобальный мьютекс на всех потоках; копия строки на шпион; профилировщик искажает измеряемое.
- Проценты в CPU-отчёте накопительные, а не покадровые.
- GPU-профилировщик не отображается в редакторе; на OpenGL ES и бэкендах без timestamp-запросов сообщает `Supported = false` и не выдаёт запросов (`src/engine/renderModule/diagnostics/gpuStageProfiler.h:L32-L34`).
- Очередь `Pending` читается строго по порядку: одна не закрытая или не готовая пара блокирует выдачу последующих (вложенный скоуп виден только после закрытия внешнего).
- `Logger`: уровень по умолчанию и условная компиляция вывода (см. подозрение выше).
- `Timer::getDeltaTime()` обрезан, `getFPS()` - нет; использовать их для разных целей.

## 9. Связанные уроки курса

- [Аллокаторы](../../course/c1-architecture/allocators.md) - декоратор профилирования над аллокатором.
- [Frames in flight](../../course/c2-gpu/frames-in-flight.md) - почему результаты GPU-замеров приходят с задержкой.
- [Игровой цикл](../../course/c1-architecture/game-loop.md) - фиксированный шаг, обрезка `dt`.
- Смежные страницы: [контейнеры и память](containers-memory.md), [жизненный цикл приложения](../core/app-lifecycle.md), [spatial](spatial.md).
