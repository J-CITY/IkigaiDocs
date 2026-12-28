---
title: Архитектура рендера - от сцены до драйвера
description: Три слоя рендера (списки отрисовки, интерпретатор pipeline, запись команд), Renderer, RenderCommandBuffer, executors, режимы исполнения и жизненный цикл кадра
verified_at: 3d53a5a6
---

# Архитектура рендера: от сцены до драйвера

## 1. Назначение и границы

Страница описывает «каркас» рендера: кто и в каком порядке превращает сцену в вызовы графического API. Внутренности самого pipeline (JSON-схема, стадии) вынесены в [pipeline-json](pipeline-json.md), компилятор графа - в [render-graph](render-graph.md), интерфейс драйвера - в [RHI](rhi.md), конкретные backends - в `backend-*`. Здесь разобраны три слоя, `Renderer` и его командный буфер, executors, четыре режима исполнения (`IMMEDIATE`, `DEFERRED`, `THREADED`, `PIPELINED`), состояния кадра и токены завершения GPU.

!!! info "Вывод"
    Главная идея архитектуры: **запись** команд (всегда на одном потоке-владельце) отделена от их **воспроизведения** в драйвере. Режимы исполнения отличаются только тем, *когда и на каком потоке* происходит воспроизведение. Код отрисовки (`GameRenderer`) от режима не зависит.

## 2. Место в архитектуре

```mermaid
flowchart TD
    subgraph L1["Слой 1: сцена -> списки отрисовки"]
        S["SceneRenderData::findDrawables /<br/>findAndSortDrawables"] --> RC["RenderChunk<br/>4 multimap Drawable"]
    end
    subgraph L2["Слой 2: интерпретатор pipeline"]
        GR["GameRenderer::renderScene"] --> RGP["RenderGraphPipeline<br/>(JSON Descriptor)"]
        RGP --> RS["runStage по mGraphPlan.Schedule"]
    end
    subgraph L3["Слой 3: запись и воспроизведение команд"]
        R["Renderer::push&lt;T&gt;"] --> RCB["RenderCommandBuffer<br/>(пакеты CommandHeader)"]
        RCB --> EX["Executor<br/>Immediate / Buffered"]
        EX --> DISP["DispatchRenderCommand"]
        DISP --> DRV["DriverInterface<br/>GL / VK / DX12 / Metal"]
    end
    RC --> GR
    RS --> R
```

Три слоя соответствуют трём разным вопросам:

1. **Что рисовать.** `SceneRenderData::findDrawables` (после переноса из `Scene` это часть рендера: `src/engine/renderModule/sceneRenderData.cpp:L986-L1003`) отдаёт видимые объекты, разложенные по `RenderChunk` (`src/engine/renderModule/drawable.h:L58-L68`): четыре `std::multimap<float, Drawable>` с аллокатором из кадровой арены - непрозрачные и прозрачные, для forward и deferred. Непрозрачные отсортированы спереди назад (`std::less`), прозрачные - сзади вперёд (`std::greater`) (`src/engine/renderModule/drawable.h:L48-L50`). Выбор варианта отбора (BVH / frustum / без отбора) делает та же функция (`src/engine/renderModule/sceneRenderData.cpp:L990-L1002`). Сцену рендер получает через `mContext.sceneInput()`, а не напрямую из `Core` (`src/engine/renderModule/gameRenderer.cpp:L203-L215`).
2. **В каком порядке и какими проходами.** `GameRenderer::renderScene` интерпретирует `RenderGraphPipeline`: внешняя перегрузка `renderScene()` выбирает pipeline и камеру (`src/engine/renderModule/gameRenderer.cpp:L203-L289`), внутренняя `renderScene(scene, camera, path)` записывает вид (`:L623-L1560`).
3. **Как это превратить в вызовы API.** `Renderer` записывает POD-пакеты, executor воспроизводит их в `DriverInterface`.

!!! abstract "Теория"
    Разделение «запись команд / воспроизведение» - стандартный приём (command pattern); для современных многопоточных рендеров см. доклад Natalya Tatarchuk, *Destiny's Multithreaded Rendering Architecture*, GDC 2015. Здесь вариант простейший: линейный буфер пакетов без сортировки и без перестановки.

## 3. Основные типы

| Тип | Файл:строки | Роль |
|---|---|---|
| `Renderer` | `src/engine/renderModule/render.h:L210-L541`, `src/engine/renderModule/rendererFrame.cpp:L38-L488` | Фасад записи: `push<T>`, `beginFrame`, `submitAsync` (в том числе с колбэком `prepare`), `addView`, `flush`, `pollPresent`, владение кадрами и потоками |
| `OpCode`, `CommandHeader` | `src/engine/renderModule/commands/renderCommand.h:L8-L58` | Код операции (`uint8_t`) и заголовок пакета `{op, size}` |
| `CmdLambda` | `src/engine/renderModule/render.h:L63-L65` | Пакет `LAMBDA`: произвольный `std::function<void()>`; путь для операций без собственного opcode |
| `RenderCommandBuffer` | `src/engine/renderModule/commands/renderCommandBuffer.h:L7-L35`, `src/engine/renderModule/commands/renderCommandBuffer.cpp:L11-L255` | Страничный arena-буфер пакетов с деструкторами; умеет `seal` (запрет дозаписи) |
| `RenderExecutorInterface`, `ImmediateExecutor`, `BufferedExecutor` | `src/engine/renderModule/executors/renderExecutor.h:L8-L70`, `src/engine/renderModule/executors/renderExecutor.cpp:L1-L74` | Политика воспроизведения; базовый класс умеет `detachSealedFrame` (отдать запечатанный кадр на воспроизведение в другом потоке) |
| `RenderThread`, `RenderTicket`, `AwaitRender` | `src/engine/renderModule/executors/renderThread.h:L7-L36`, `src/engine/renderModule/executors/renderTicket.h:L9-L12` | Рабочий поток с ограниченной очередью и `shared_future<void>`; роли `REPLAY` и `GPU_COMPLETION` |
| `RenderOwner` | `src/engine/renderModule/frame/renderOwner.h:L6-L15` | Запоминает поток-владелец, проверяет `requireCurrentThread` |
| `FrameContext`, `FrameSubmissionReceipt` | `src/engine/renderModule/frame/frameContext.h:L10-L43`, `src/engine/renderModule/frame/frameContext.cpp:L8-L87` | Автомат состояний кадра, расписка с токеном GPU |
| `RenderFrameSnapshot`, `RenderViewSnapshot` | `src/engine/renderModule/frame/renderFrameSnapshot.h:L7-L30` | Неизменяемый снимок видов кадра (матрицы, размеры, jitter) |
| `GpuCompletionSource`, `GpuCompletionToken` | `src/engine/renderModule/frame/gpuCompletion.h:L6-L27`, `src/engine/renderModule/frame/gpuCompletion.cpp:L9-L41` | Монотонный счётчик отправок/завершений GPU |
| `RenderSettings::Execution` | `src/engine/renderModule/backends/interface/driverInterface.h:L70-L98` | Enum режимов и поле `execution` в `render.json` |
| `GameRenderer` | `src/engine/renderModule/gameRenderer.h:L494`, `src/engine/renderModule/gameRendererInterface.h:L34` | Конкретный рендерер сцены |

!!! warning "Поправка к исходному отчёту"
    `RenderThread` иногда называют «третьим executor». По коду это не так: executor-ов два (`ImmediateExecutor`, `BufferedExecutor`, оба `final`, `src/engine/renderModule/executors/renderExecutor.h:L53-L69`). `RenderThread` - отдельный класс, которым управляет `Renderer`.

## 4. Потоки данных и последовательности вызовов

### 4.1 Кадр от `App::update` до `submitAsync`

```mermaid
sequenceDiagram
    autonumber
    participant A as App::update
    participant R as Renderer
    participant G as GameRenderer
    participant Sc as Scene
    participant E as Executor
    participant T as RenderThread
    participant D as DriverInterface

    A->>R: beginFrame()
    R->>R: flush + retireFrames (если нужно)
    R->>E: beginFrame(RenderCommandBuffer кадра)
    A->>G: renderScene()
    G->>Sc: SceneRenderData::findDrawables / findAndSortDrawables
    Sc-->>G: vector RenderChunk
    loop mGraphPlan.Schedule
        G->>G: runStage(stage)
        G->>R: setFrameBuffer, draw, execute(lambda)
        R->>E: submit packet (Immediate: сразу воспроизвести)
    end
    A->>R: submitAsync() или submitAsync(prepare)
    R->>R: FrameContext::seal
    alt PIPELINED + CPU overlap (VK/DX12)
        R->>T: post(воспроизведение отделённого буфера)
        R->>A: prepare() - история трансформов, пока идёт replay
        R->>R: waitForReplay
        R->>D: presentFrame
        R->>R: finishFrame(token), pending present
    else THREADED / PIPELINED
        R->>T: post(flush под withReplayAccess)
        T->>D: воспроизведение пакетов
        R->>D: presentFrame
        R->>R: finishFrame(token), pending present
    else IMMEDIATE / DEFERRED
        R->>E: execute(lambda: driver submit)
        R->>E: flush()
        E->>D: DispatchRenderCommand для оставшихся пакетов
        R->>R: finishFrame(token)
    end
```

Опорные места в коде:

- `App::update` вызывает `core.render->beginFrame()` и `core.renderer->renderScene()` только если разрешено представление (окно не свёрнуто): `src/engine/coreModule/core/app.cpp:L283-L286`.
- Явного `TaskSystem::waitSync()` между рендером и отправкой в `App::update` больше нет (поиск `waitSync` в `src/engine/coreModule` пуст).
- `submitAsync` вызывается для всех backend, кроме OpenGL: `src/engine/coreModule/core/app.cpp:L288-L306`. Если включён `RenderTransformStaging` (по умолчанию при pipelined Vulkan/DX12; флаги `--render-cpu-overlap` / `--no-render-cpu-overlap`, `src/engine/coreModule/core/application.cpp:L53-L56`), используется `submitAsync([&]{ staging->prepare(scene); })`: копирование мировых матриц для истории трансформов выполняется, пока render-поток воспроизводит запечатанный кадр, а `commit()` применяет их после (`src/engine/coreModule/core/app.cpp:L66-L100`, `:L296-L302`). Для OpenGL отправка происходит позже, в `App::postUpdate`, после `window->draw()`: `src/engine/coreModule/core/app.cpp:L331-L360`.
- Внутри `renderScene`: UBO и jitter (`src/engine/renderModule/gameRenderer.cpp:L636-L735`), `findDrawables` (`:L756`), `findAndSortDrawables` для теней (`:L779`), VG `prepareFrame` (`:L845`), `addView` (`:L956-L967`), цикл по расписанию (`:L1482-L1523`), `advanceHistory` (`:L1551`).

### 4.2 Запись пакета: `Renderer::push`

`push` проверяет поток-владелец, запрещает запись после `shutdown`, запрещает запись в запечатанный кадр, при необходимости освобождает завершённые кадры и делегирует executor-у (`src/engine/renderModule/render.h:L260-L272`):

```cpp
template <typename T, typename... Args> void push(OpCode op, Args&&... args) {
	mOwner.requireCurrentThread();
	if (mShutdown) {
		throw std::logic_error("Renderer is shut down");
	}
	if (mActiveFrame && mActiveFrame->state() != FrameContext::State::RECORDING) {
		throw std::logic_error("Cannot append to a sealed render frame");
	}
	if (!mActiveFrame && !mSubmittedFrames.empty()) {
		retireFrames(!mGpuWaitThread);
	}
	mExecutor->submit<T>(mDriver, op, std::forward<Args>(args)...);
}
```

`submit<T>` требует, чтобы `T` был агрегатом, производным от `CommandHeader`, с `nothrow`-деструктором (`static_assert`, `src/engine/renderModule/executors/renderExecutor.h:L26-L27`). Пакет конструируется на месте в памяти arena-буфера (placement new), а указатель на деструктор хранится отдельно (`Entry.destroy`, `src/engine/renderModule/commands/renderCommandBuffer.cpp:L29-L32`). Поэтому в пакетах можно держать `std::shared_ptr` на ресурсы (текстуры, буферы): они живут, пока пакет не уничтожен.

Большая часть публичного API `Renderer` - тонкие обёртки над `push`: `setViewport`, `setShader`, `draw`, `clear`, `setFrameBuffer` и т.д. Всё, для чего нет отдельного opcode (`dispatch`, `traceRays`, `dispatchRayQueries`, пользовательские действия), идёт через `execute(lambda)`, то есть через `OpCode::LAMBDA` (`src/engine/renderModule/render.h:L285-L308`). Для GPU-driven потока (Vulkan и DX12) добавлены собственные opcode `FILL_BUFFER`, `COPY_BUFFER`, `DRAW_INDEXED_INDIRECT(_COUNT)`, `DISPATCH_INDIRECT` (`src/engine/renderModule/commands/renderCommand.h:L47-L51`, обёртки - `src/engine/renderModule/render.h:L310-L331`); хуки барьеров render graph идут лямбдами.

### 4.3 Воспроизведение: `DispatchRenderCommand`

`DispatchRenderCommand` проверяет, что пакет не нулевой, вызывает `driver->requireOwnerThread()`, а затем `PacketDispatcher::Dispatch` - `switch` по `OpCode` (`src/engine/renderModule/render.cpp:L261-L276`). Без драйвера допускаются только `LAMBDA` и `EXIT`. Неизвестный opcode даёт `invalid_argument` (`src/engine/renderModule/render.cpp:L255-L257`).

### 4.4 `RenderCommandBuffer`

- **Arena.** Список блоков по `blockSize` (по умолчанию 64 КиБ). `allocate` идёт по блокам вперёд и выравнивает указатель; если места нет, создаёт новый блок размером `max(size, blockSize)` (`src/engine/renderModule/commands/renderCommandBuffer.cpp:L73-L88`). Страницы сохраняются на уровне high-water mark и освобождаются только в деструкторе (комментарий в `src/engine/renderModule/commands/renderCommandBuffer.h:L29`).
- **Ошибки.** Сбой конструирования или воспроизведения отменяет всю накопленную пачку (`cancelPending`, `src/engine/renderModule/commands/renderCommandBuffer.cpp:L105-L119`, `:L160-L165`, `:L199-L205`).
- **Рекурсия запрещена.** `checkIdle` бросает исключение при записи или воспроизведении изнутри воспроизведения (`:L63-L67`).
- **Привязка к драйверу.** Пока в буфере есть команды, они принадлежат одному драйверу (`checkDriver`, `:L68-L72`).
- **`seal`.** `FrameContext::seal` запечатывает буфер: дальше `append` бросает исключение (`:L129-L135`, `:L231-L234`). Запечатанный буфер можно отделить от executor-а (`detachSealedFrame`, `src/engine/renderModule/executors/renderExecutor.cpp:L44-L49`) и воспроизвести на render-потоке, пока producer занят другой работой.
- **`retainExecuted`.** Если флаг включён, уже воспроизведённые пакеты **не уничтожаются** сразу (`:L178-L194`). Для кадров он включён: `std::make_shared<RenderCommandBuffer>(64 * 1024, true)` (`src/engine/renderModule/rendererFrame.cpp:L157`). Смысл: нативные команды GPU могут ссылаться на ресурсы, захваченные пакетами, и эти `shared_ptr` должны пережить исполнение на GPU. Освобождение (`reset`) происходит только после `GpuCompletionSource::isComplete` (`src/engine/renderModule/frame/frameContext.cpp:L46-L58`).

!!! info "Вывод"
    `retainExecuted` превращает командный буфер в механизм продления времени жизни ресурсов: ресурс, упомянутый в пакете, нельзя уничтожить, пока GPU не закончил кадр. Это решает для записанных команд ту же задачу, что и deferred deletion в других движках. Прямой связи с отложенным удалением ресурсов самим движком я в коде не проверял.

## 5. Жизненный цикл ключевых объектов

### 5.1 `FrameContext`

```mermaid
stateDiagram-v2
    [*] --> RECORDING: конструктор (пустой буфер с retainExecuted)
    RECORDING --> SEALED: seal() - снимок видов, запрет append
    SEALED --> SUBMITTED: submitted(token) - токен GPU
    SUBMITTED --> COMPLETE: retire() после isComplete(token)
    RECORDING --> SUBMITTED: cancelledSubmission (shutdown)
```

- Конструктор требует непустой указатель, `retainsExecuted()` и ноль ожидающих команд, иначе `invalid_argument` (`src/engine/renderModule/frame/frameContext.cpp:L12-L18`).
- `addView` разрешён только в `RECORDING`, `ViewId` уникален (`:L20-L26`).
- `seal` строит неизменяемый `RenderFrameSnapshot` и запечатывает буфер (`:L28-L35`).
- `submitted` принимает только токен с ненулевыми `Domain` и `Value`, и только из `SEALED` (`:L37-L44`).
- `retire` возвращает `true` лишь при состоянии `SUBMITTED` и завершённом токене; затем `commands()->reset()` (`:L46-L58`).
- `cancelledSubmission` используется при завершении работы: сбрасывает ожидающие пакеты, очищает виды, переводит кадр в `SEALED` и сразу в `SUBMITTED` (`:L60-L70`).

`FrameSubmissionReceipt` публикует токен только после реальной нативной отправки (комментарий в `src/engine/renderModule/frame/frameContext.h:L8-L9`); внешний код получает её через `Renderer::submissionReceipt()` во время записи и читает токен после отправки.

### 5.2 `GpuCompletionToken`

Токен - пара `{Domain, Value}` (`src/engine/renderModule/frame/gpuCompletion.h:L6-L10`). `GpuCompletionSource` - одна упорядоченная очередь отправок:

- Домен берётся из глобального атомарного счётчика `nextDomain` в конструкторе, поэтому токены разных источников несравнимы (`src/engine/renderModule/frame/gpuCompletion.cpp:L7-L10`).
- `submitted()` увеличивает `mSubmitted` на 1 (исключение при переполнении `uint64_t`) и возвращает новый токен (`:L12-L19`).
- `completed(token)` поднимает `mCompleted` через CAS-цикл до максимума, значение никогда не уменьшается (`:L36-L41`).
- `isComplete(token)` валидирует токен (домен совпадает, значение не больше отправленного) и сравнивает `mCompleted >= token.Value` (`:L25-L34`).

Запись разрешена только на потоке-владельце, а нативные колбэки завершения могут вызывать `completed` с других потоков (комментарий в `src/engine/renderModule/frame/gpuCompletion.h:L12-L13`): поэтому счётчики атомарные, с парой `release`/`acquire`.

### 5.3 Правила потока-владельца

- `RenderOwner` запоминает `std::this_thread::get_id()` при конструировании и бросает `std::logic_error("Render backend access from a non-owning thread")` при обращении с другого потока (`src/engine/renderModule/frame/renderOwner.cpp:L5-L20`).
- Комментарий в заголовке: «Coroutines do not transfer its ownership» (`src/engine/renderModule/frame/renderOwner.h:L5`). То есть корутина, возобновившаяся на другом потоке, не получает права записи.
- Каждый публичный метод записи `Renderer` начинается с `mOwner.requireCurrentThread()`. `RenderThread::post` тоже имеет свой `RenderOwner mProducer` (`src/engine/renderModule/executors/renderThread.cpp:L33-L35`).
- Драйвер получает собственную проверку (`requireOwnerThread`), а `Renderer` ставит ему «границу доступа» `setAccessBoundary([this]{ prepareBackendAccess(); })` (`src/engine/renderModule/rendererFrame.cpp:L53-L56`). Любое прямое обращение к драйверу через `Renderer::getDriver()` сначала вызывает `prepareBackendAccess`: дожидается воспроизведения запечатанного кадра (`waitForReplay`) и представления, сбрасывает накопленные пакеты и освобождает завершённые кадры (`:L70-L92`); во время самого воспроизведения (`sReplayDriver == mDriver`) граница не срабатывает.

## 6. Режимы исполнения

### 6.1 Что выбирается и где

`RenderSettings::Execution` - `IMMEDIATE`, `DEFERRED`, `THREADED`, `PIPELINED`; значение по умолчанию `IMMEDIATE` (`src/engine/renderModule/backends/interface/driverInterface.h:L77-L83`). Источники значения: `render.json` (ключ `execution`, `:L97`) и CLI `--render-executor immediate|deferred|threaded|pipelined` (`src/engine/coreModule/core/application.cpp:L30`, `:L88-L90`; разбор - `src/engine/renderModule/backends/driverFactory.cpp:L196-L213`). CLI перекрывает файл: `ResolveRenderBackend` начинает с `if (gCliExecution) settings.execution = ...`.

Выбор executor-а делает `Core::Core`: любой режим, кроме `IMMEDIATE`, получает `BufferedExecutor`; `IMMEDIATE` - `ImmediateExecutor`. Флаг `threaded` для `Renderer` равен `execution == THREADED || settings.pipelined()` (`src/engine/coreModule/core/core.cpp:L325-L333`).

| Режим | Executor | Потоки | Когда воспроизводятся пакеты |
|---|---|---|---|
| `IMMEDIATE` | `ImmediateExecutor` | только владелец | сразу в `push` (`onSubmitted -> executePending`, `src/engine/renderModule/executors/renderExecutor.cpp:L58-L60`) |
| `DEFERRED` | `BufferedExecutor` | только владелец | при `flush()` (в `submitAsync`, перед readback, при `prepareBackendAccess`) |
| `THREADED` | `BufferedExecutor` | владелец + `RenderThread` (ёмкость 1) | `flush` постится на render-поток под `withReplayAccess`; там же `presentFrame` |
| `PIPELINED` | `BufferedExecutor` | как `THREADED` + `mGpuWaitThread` (ёмкость `framesInFlight`) | как `THREADED`, плюс ожидание GPU-кадров в отдельном потоке; на VK/DX12 возможен CPU overlap (`prepare` в `submitAsync`) |

Создание потоков - в конструкторе `Renderer`: render-поток при `threaded`, GPU-wait-поток при `settings.pipelined()` (`src/engine/renderModule/rendererFrame.cpp:L44-L52`).

!!! warning "Не подтверждено"
    В `THREADED`-ветке `submitAsync` вызов `mDriver->presentFrame()` выполняется на потоке-владельце (`src/engine/renderModule/rendererFrame.cpp:L291-L295`), а пакеты воспроизводятся на render-потоке. Что именно делает `presentFrame` в каждом backend, здесь не разбиралось.

### 6.2 Валидация

`ResolveRenderBackend` (`src/engine/renderModule/backends/driverFactory.cpp:L215-L290`) после применения CLI проверяет:

1. Из pipeline-файла (`PipelineExecutionAsset`) читается `Execution.FramesInFlight`; допустимо 1..4 (`MaxPipelineFramesInFlight`), иначе `invalid_argument` (`:L258-L270`).
2. `FramesInFlight > 1` **принудительно** включает `PIPELINED`; но если в CLI явно задан другой executor, это ошибка (`:L271-L276`).
3. Если число кадров не задано, `framesInFlight = pipelined() ? 2 : 1` (`:L277`).
4. Любой режим кроме `IMMEDIATE` требует Vulkan или DirectX 12: «Deferred and threaded rendering require Vulkan or DirectX 12» (`:L278-L281`). Значит OpenGL и Metal всегда работают в `IMMEDIATE`.
5. `THREADED` и `PIPELINED` - только Windows и не `OCULUS` (`#if !defined(_WIN32) || defined(OCULUS)`, `:L282-L286`).

Запрет «`PIPELINED` несовместим с frame generation и upscaler», описанный в черновике, из `ResolveRenderBackend` **удалён**: строки `Pipelined rendering requires frame generation and upscaling disabled` в дереве нет. Совместимость обеспечивают рендер и драйверы: при pipelined+upscaler `setTemporalCamera` записывается лямбдой в поток команд (`src/engine/renderModule/gameRenderer.cpp:L950-L955`), у DX12/Streamline есть ветка для pipelined (`src/engine/renderModule/backends/dx12/streamlineDx12.cpp:L75`). Подробности - [upscaling-framegen](upscaling-framegen.md).

Дополнительно `RenderGraphPipeline` при создании сверяет `Execution.FramesInFlight` с числом, определённым при старте: «must match the startup pipeline; select this pipeline at launch» (`src/engine/renderModule/gameRenderer.cpp:L2478-L2480`). Сменить число кадров в полёте при смене сцены нельзя.

### 6.3 `submitAsync` по веткам

Код `Renderer::submitAsync` (`src/engine/renderModule/rendererFrame.cpp:L209-L333`; перегрузка без аргументов делегирует `submitAsync({})`):

- **Поточный путь (`mRenderThread`).** Запечатать кадр (`seal`). Без `prepare`: `flush()` (пакеты воспроизводятся на render-потоке: `mRenderThread->post(...).get()`, `:L94-L114`). С `prepare` (только `PIPELINED` на VK/DX12, `supportsCpuReplayOverlap`, иначе `logic_error`): `replayWhilePreparing` отделяет запечатанный буфер от executor-а, постит его воспроизведение в render-поток **без ожидания**, исполняет `prepare()` на потоке-владельце (флаг `mPreparingCpuReplay` запрещает в нём новую отправку и `shutdown`) и только потом join-ит воспроизведение; при двойной ошибке побеждает ошибка backend (`:L236-L264`, `:L276-L290`). Далее `presentFrame()`, снять токен `lastSubmitted()`, `finishFrame(token)`. Затем при `PIPELINED`: поставить в `mGpuWaitThread` задачу `presentedFrameWait(token)`, добавить билет в `mPendingPresents`; если очередь достигла `framesInFlight`, ждать самого старого (на Windows с прокачкой оконных сообщений: DXGI может слать синхронные сообщения), затем `finishPresent` и `retireFrames(false)` (`:L298-L309`, `:L342-L361`). При `THREADED`: поставить `waitForPresentedFrame()` на render-поток, билет вернуть вызывающему (`:L310-L315`). `pollPresent` без блокировки снимает уже готовые билеты (`:L363-L373`).
- **Прямой путь.** Положить в поток пакетов лямбду с `driver->submit()` и запоминанием токена, запечатать кадр, `flush()`; если токен не получен - `logic_error` («cancelled before native execution»); иначе `finishFrame`. Возвращает пустой `RenderTicket` («синхронное завершение», комментарий в `src/engine/renderModule/render.h:L241-L242`).

`finishFrame` отказывается принимать токен, не больший значения `mFrameStartSubmission`, снятого в `beginFrame`: кадр без нативной отправки - ошибка (`src/engine/renderModule/rendererFrame.cpp:L188-L202`, `:L163`).

### 6.4 `RenderThread`

Очередь `std::deque<Job>` и один `std::thread`. `capacity` включает исполняемую задачу; `post` бросает `logic_error("Render thread slot is unavailable")`, если `mOutstanding == mCapacity` или поток останавливается (`src/engine/renderModule/executors/renderThread.cpp:L33-L45`). Исключение из задачи не убивает поток: оно сохраняется в `promise` и пробрасывается при `ticket.get()` (`:L47-L75`). Деструктор выставляет `mStopping` и делает `join` (`:L24-L31`). `AwaitRender` - корутина, опрашивающая билет каждый кадр через `NextFrame()` (`:L8-L15`); отмена ожидающей корутины не отменяет уже поставленную работу (комментарий в `src/engine/renderModule/executors/renderTicket.h:L11`).

## 7. Практические примеры

Типичный фрагмент `runStage` - установка framebuffer и viewport и обновление UBO; всё это превращается в пакеты (`src/engine/renderModule/gameRenderer.cpp:L1353-L1360`):

```cpp
auto& render = *mContext.render;
render.setFrameBuffer(stage->mFrameBuffer);
const auto size = stage->mFrameBuffer ? MATH::Vector2f(stage->mFrameBuffer->getWidth(), stage->mFrameBuffer->getHeight())
									  : MATH::Vector2f(float(sz.x), float(sz.y));
uboData.ViewportSize = size;
mContext.render->updateUniformBuffer(mEngineUbo, uboData);
render.setViewport({ { 0, 0 }, size });
render.resetScissor();
```

`updateUniformBuffer` копирует данные в `std::vector<std::byte>` (`copyUpload`) и кладёт лямбду в поток команд: к моменту воспроизведения источник уже может быть изменён, но копия в пакете остаётся прежней (`src/engine/renderModule/rendererFrame.cpp:L26-L35`, `:L455-L462`). Это правило отложенной записи: **пакет всегда владеет своими данными**.

Синхронный диагностический читатель буфера: `readBuffer` сначала `flush()`, потом `driver->readBuffer` (`src/engine/renderModule/render.h:L332-L336`). Такой вызов разрушает параллелизм (ждёт GPU) и годится только для отладки.

## 8. Ограничения и типичные ошибки

- Любое обращение к `Renderer` с чужого потока бросает исключение (не assert): корутины и задачи `TaskSystem` не должны писать команды.
- `getDriver()` вне воспроизведения форсирует `prepareBackendAccess` (flush и ожидание): вызывать его в горячем цикле дорого.
- Кадр без нативной отправки нельзя завершить (`finishFrame`), а `beginFrame` при открытом кадре бросает `logic_error("Cannot begin render frame")` (`src/engine/renderModule/rendererFrame.cpp:L145-L150`).
- Лямбды в `LAMBDA`-пакетах должны безопасно переживать контекст записи: захватывайте `shared_ptr`, а не ссылки на локальные переменные.
- Колбэк `prepare` в `submitAsync` выполняется, пока backend воспроизводит буфер: он не должен писать команды и трогать backend (прямой `getDriver()` присоединяет воспроизведение), только готовить CPU-данные продюсера.
- Смена `FramesInFlight` в рантайме невозможна; выбирайте стартовый pipeline с нужным значением.

!!! bug "Подозрение"
    Для `IMMEDIATE` пакеты воспроизводятся сразу в `push`, но кадровый буфер создан с `retainExecuted = true`, поэтому память под уже выполненными пакетами и захваченные ими `shared_ptr` держатся до `retire` кадра (`src/engine/renderModule/rendererFrame.cpp:L157`, `src/engine/renderModule/commands/renderCommandBuffer.cpp:L178-L194`). Это наблюдение о расходе памяти и времени жизни ресурсов, а не о корректности.

## 9. Связанные уроки курса

- [Кадры в полёте (frames in flight)](../../course/c2-gpu/frames-in-flight.md)
- [Render graph](../../course/c2-gpu/render-graph.md)
- [Конвейер GPU](../../course/c2-gpu/gpu-pipeline.md)
- Соседние страницы: [pipeline-json](pipeline-json.md), [render-graph](render-graph.md), [жизненный цикл приложения](../core/app-lifecycle.md), [RHI](rhi.md).
