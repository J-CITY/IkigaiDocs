---
title: Задачи и пул потоков (TaskSystem)
description: ThreadPoolExecutor с bound/unbound очередями и work stealing, JobBatch для параллельных диапазонов, фоновые и I/O-тикеты, жизненный цикл остановки
verified_at: c5ac025c
---

# Задачи и пул потоков (TaskSystem)

## 1. Назначение и границы

`taskModule` - **многопоточная** система задач: фасад `TaskSystem` над тремя пулами рабочих потоков. Через неё выполняются параллельные пакеты ECS-систем и диапазоны внутри систем, обновление частиц, отбор по frustum, фоновая подготовка (импорт моделей, разрушения, поверхности, манифесты ресурс-паков) и блокирующее чтение файлов. К однопоточным корутинам из [соседней страницы](coroutines.md) модуль отношения не имеет, кроме моста: корутина отправляет работу в пул и опрашивает тикет раз в кадр.

Что **не** входит: сами системы ECS и их конфликты по доступу ([ECS](ecs.md)), потоки рендера, сетевые потоки.

!!! info "Вывод"
    С первого черновика модуль переписан вокруг двух новых понятий: **`JobBatch`** (пакет диапазонных заданий с зависимостями, отменой и ожиданием с «помощью», `src/engine/taskModule/jobBatch.h`) и **`BackgroundTicket`** (результат фоновой работы с причиной отказа, `backgroundTicket.h`). Старый путь «`submit` с `future`» остался в API, но в production не используется; барьер кадра `waitSync` из `App` убран. Исправлены и прежние находки: двойной `setup`, исключения, теряющиеся в `Future`, недостижимый `NewThreadExecutor` с нескомпилируемым шаблоном (шаблон `submitInNewThread` остаётся, но бросает `logic_error`).

## 2. Место в архитектуре

```mermaid
flowchart TD
    core["Core::Core<br/>taskManger->setup(), initialize()"] --> ts["TaskSystem"]
    ts --> main["mThreadPoolExecutor<br/>max(hardware - 2, 1) потоков (кадр)"]
    ts --> bg["mBackgroundExecutor<br/>2 потока (CPU-фон)"]
    ts --> io["mIoExecutor<br/>2 потока, лимит 16 незавершённых (I/O)"]
    sbe["ECS::makeTaskSystemBatchExecutor"] -->|"JobBatch"| main
    pfor["parallelForSystem, particles, frustum cull"] -->|"JobBatch"| main
    bgc["модель, разрушения, поверхности, манифест пака"] -->|"dispatch"| bg
    fio["File::readAllTask"] -->|"dispatchIo"| io
```

`TaskSystem` создаётся как `shared_ptr` в `Core::Core`, на Emscripten `setup/initialize` и регистрация в `ServiceManager` пропускаются (`src/engine/coreModule/core/core.cpp:L345`, `:L362-L365`, `:L399-L401`), поэтому `SystemBatchExecutor` пуст и ECS исполняет системы последовательно (`src/engine/coreModule/ecs/systemBatchExecutor.cpp:L32-L35`). `makeTaskSystemBatchExecutor` принимает `weak_ptr`, чтобы исполнитель не продлевал жизнь пула (`:L31-L40`).

## 3. Основные типы

| Тип | Файл:строки | Роль |
|---|---|---|
| `TaskSystem` | `src/engine/taskModule/taskSystem.h:L23-L117` | Фасад: `setup/initialize/terminate`, `createJobBatch/submit/close/cancel/wait`, `dispatch`, `dispatchIo`, устаревший `submit(name, ...)`, `parallelFor` |
| `TaskSystemStatus` | `src/engine/taskModule/taskSystem.h:L16` | `START/ACTIVE/SUSPEND/TERMINANED/STOPPING` (опечатка `TERMINANED` сохранена); теперь поле объекта `mStatus` (`:L91`) |
| `JobBatch`, `JobDescriptor`, `JobBatchResult` | `src/engine/taskModule/jobBatch.h:L34-L48`, `:L15-L22`, `:L26-L29` | Move-only handle пакета; задание - функция `(payload, begin, end)`; результат Completed/Failed/Cancelled |
| `BackgroundTicket`, `BackgroundResult` | `src/engine/taskModule/backgroundTicket.h:L36-L52`, `:L29-L33` | Результат фоновой работы: исход, причина отказа, исключение |
| `ThreadPoolExecutor` | `src/engine/taskModule/task.h:L210-L262`, `src/engine/taskModule/task.cpp:L581-L909` | Пул: `setup(n)`, `terminate`, `waitSync`, батчи, `schedule` |
| `PoolState` | `src/engine/taskModule/task.cpp:L92-L153` | Общее состояние пула: condvar простоя, unbound-очереди, ожидающие задачи, очереди заданий батчей |
| `Thread` | `src/engine/taskModule/task.h:L53-L99`, `src/engine/taskModule/task.cpp:L958-L1192` | Рабочий поток с двумя очередями (bound, unbound) |
| `ITask`, `Task<Functor>` | `src/engine/taskModule/task.h:L101-L136`, `:L138-L176` | Единица работы, continuations, отмена, RAII-финализация |
| `Future<T>` | `src/engine/taskModule/task.h:L178-L208` | Обёртка над `std::future`; деструктор блокирует и логирует необработанное исключение |
| `InflightCounter` | `src/engine/taskModule/task.h:L36-L49`, `src/engine/taskModule/task.cpp:L473-L507` | Счётчик незавершённых задач, на нём стоит `waitSync` |
| `ThreadSafeQueue<T>` | `src/engine/taskModule/safeQueue.h:L10-L127` | `deque` под `shared_mutex`; `tryPop` (хозяин), `tryPopBack` (вор), `tryTakeInvalidated` |
| `TaskBorrowScope` | `src/engine/utilsModule/taskBorrowScope.h:L6-L31` | Различает задачи, заимствующие состояние вызывающего (`Borrowing`), и «оторванные» (`Detached`) |

## 4. Потоки данных и последовательности вызовов

### 4.1 Запуск и остановка

```cpp
// src/engine/taskModule/taskSystem.cpp:L141-L156
	// Leave CPU time for the frame owner and background work, including on machines with an unknown CPU count.
	const auto hardwareThreads = std::thread::hardware_concurrency();
	const auto frameWorkers = hardwareThreads > 2 ? hardwareThreads - 2 : 1u;
	if (!mThreadPoolExecutor.setup(frameWorkers)) {
		return false;
	}
	if (!mBackgroundExecutor.setup(2)) {
		mThreadPoolExecutor.terminate();
		return false;
	}
	if (!mIoExecutor.setup(ioWorkerCount)) {
		mBackgroundExecutor.terminate();
		mThreadPoolExecutor.terminate();
		return false;
	}
	mStatus.store(TaskSystemStatus::START);
```

`setup` теперь вызывается один раз: пулы создаются без потоков (`ThreadPoolExecutor() = default`), потоки создаёт `setup(n)` (`src/engine/taskModule/task.h:L223-L227`, `src/engine/taskModule/task.cpp:L603-L643`). Прежний двойной `setup` с перезапуском N потоков **исправлен**. Размер основного пула - `max(hardware - 2, 1)`: два ядра оставлены владельцу кадра и фоновой работе (`src/engine/taskModule/taskSystem.cpp:L142-L143`). `Core` вызывает `setup` и `initialize` с `IKIGAI_VERIFY` (`src/engine/coreModule/core/core.cpp:L363-L364`); `initialize` переводит статус в `ACTIVE` (`src/engine/taskModule/taskSystem.cpp:L160-L168`).

**Остановка** `TaskSystem::terminate` (вызывается из `Core::~Core`, `src/engine/coreModule/core/core.cpp:L513-L518`): запрещена из колбэков пула (`logic_error`), помечает `STOPPING`, закрывает приём в фоновом, I/O и основном пулах, просит остановиться кооперативные задачи через общий `stop_source`, отменяет ожидающие upstream задачи, затем останавливает I/O, фон и основной пул (`src/engine/taskModule/taskSystem.cpp:L174-L208`). Пул присоединяет все потоки до разрушения очередей, чтобы кража не обратилась к уничтоженному `Thread`, и ждёт обнуления `inflight` (`src/engine/taskModule/task.cpp:L688-L727`). Задачи в очередях при остановке отменяются (`Thread::cancelPendingTasks`, `:L996-L1011`), а не молча теряются.

### 4.2 Планирование задач: `schedule`

```mermaid
flowchart TD
    A["submit(name, threadID, upstream, func)"] --> B["packaged_task + Future<br/>Task<PackagedTask>"]
    B --> C["PoolState::schedule(task, threadID, front)"]
    C --> D{"threadID < 0 ?"}
    D -->|да| E["stealable<br/>threadIndex = cursor++ mod N"]
    D -->|нет| F["bound<br/>threadIndex = threadID mod N"]
    E --> G["inflight++"]
    F --> G
    G --> H{"есть upstream?"}
    H -->|нет| I["enqueue в очередь потока"]
    H -->|да| J["mWaitingTasks + upstream->continueWith"]
```

Код - `src/engine/taskModule/task.cpp:L796-L838`. `threadID >= 0` привязывает задачу к потоку `threadID % N`; `threadID < 0` берёт поток атомарным round-robin-курсором и кладёт в **unbound**-очередь (может быть украдена). `inflight` растёт при планировании, в том числе для задач, ждущих upstream. Задача с upstream хранится в `mWaitingTasks` и ставится в очередь продолжением; при остановке ожидающие задачи отменяются (`finishWaitingTask`, `cancelWaitingTasks`, `:L849-L891`). Продолжение держит `weak_ptr` на пул и задачу, поэтому цепочка не продлевает жизнь пула.

`ITask::continueWith` исполняет продолжение сразу, если задача уже завершена, иначе откладывает; `markFinished` запускает накопленные продолжения **вне** мьютекса и логирует исключения (`:L536-L577`). Продолжение выполняется на потоке, завершившем upstream.

!!! warning "Не подтверждено"
    Путь `submit(name, ...)` / `submitImmediately` (`src/engine/taskModule/taskSystem.h:L62-L70`) в production-коде не вызывается (поиск по `src/`); он используется только как инфраструктура и, возможно, внешним кодом. Везде в `src/` upstream-цепочки не применяются, поэтому `mWaitingTasks` в production пуст.

### 4.3 Цикл рабочего потока и кража

```cpp
// src/engine/taskModule/task.cpp:L1163-L1181
	if (mPoolState) {
		// Do not block forever on this thread's queue: an idle worker has to wake up and steal.
		while (!mIsDone.load()) {
			if (auto task = tryPopLocal()) {
				runQueuedTask(std::move(*task));
				continue;
			}
			if (auto job = mPoolState->popJob()) {
				mThreadState = ThreadState::BUSY;
				mPoolState->runJob(*job);
				mThreadState = ThreadState::FREE;
				continue;
			}
			if (auto task = trySteal()) {
				runQueuedTask(std::move(*task));
				continue;
			}
			mPoolState->waitForWork([this]() { return mIsDone.load() || hasPendingWork(); });
		}
	}
```

Важное различие: **задания `JobBatch` не крадутся** - они лежат в одной общей очереди пула `mReadyJobs` (`src/engine/taskModule/task.cpp:L127`, `:L242`, `:L405-L408`), из которой любой свободный рабочий (и ожидающий вызывающий поток) просто берёт следующее готовое; work stealing в строгом смысле (кража с хвоста чужого `deque`) применяется только к обычным unbound-`Task`. Порядок приоритета рабочего: (1) своя bound-очередь, спереди; (2) своя unbound-очередь, спереди (`tryPopLocal`, `:L1088-L1096`); (3) **задание из общей очереди батчей** (`popJob`, `:L405-L408`); (4) кража по кругу `(mIndex + step) % count` из **хвоста** чужих unbound-очередей (`tryPopBack`, `:L1098-L1117`); bound-очереди чужих потоков не трогаются; (5) сон на общем `condition_variable`. Таймаут сна в 2 мс из первого черновика **убран**: сон безусловный, пробуждение по `notifyWork` (`:L101-L115`), а предикат `hasPendingWork` проверяет свои очереди, готовые задания и чужие unbound-очереди (`:L1070-L1086`).

Хозяин берёт спереди, вор - сзади, чтобы два конца `deque` реже конкурировали за один элемент (комментарий `src/engine/taskModule/safeQueue.h:L26`).

!!! abstract "Теория"
    Work stealing описан в R. Blumofe, C. Leiserson, «Scheduling Multithreaded Computations by Work Stealing», *JACM* 46(5), 1999. Практичная lock-free реализация дека - D. Chase, Y. Lev, «Dynamic Circular Work-Stealing Deque», SPAA 2005. Здесь вместо lock-free дека стоит `std::deque` под `shared_mutex` с эксклюзивной блокировкой на каждой операции: проще и корректнее, но каждый конец проходит через один мьютекс.

!!! info "Вывод"
    Пробуждение стало точнее: unbound-задача будит **одного** рабочего (`signalWork(!stealable)`, `src/engine/taskModule/task.cpp:L1043`), bound-задача - всех (чтобы проснулся владелец), готовое задание батча - одного (`notifyWork(false)`, `:L251-L253`). Первый черновик отмечал `notify_all` на каждую задачу; это исправлено.

### 4.4 `JobBatch`: параллельные диапазоны

`JobBatch` - современный путь для CPU-параллелизма. Заданиям не нужны `future`: это функция `void(*)(void* payload, size_t begin, size_t end)` с указателем на данные вызывающего (`src/engine/taskModule/jobBatch.h:L15-L22`). Жизненный цикл:

1. `createJobBatch()` создаёт пакет (пустой, если пул не принимает работу, `src/engine/taskModule/taskSystem.cpp:L214-L216`).
2. `submit(batch, job, begin, end, prerequisites)` добавляет задание; `false` означает отказ без принятия работы. Предшественники обязаны быть **закрытыми** пакетами того же пула; если предшественник провалился или отменён, задание сразу терминально отменено (`src/engine/taskModule/task.cpp:L212-L255`). Заданию без предшественников узел очереди выделяется до изменения счётчиков (комментарий `:L239`).
3. `close(batch)` запрещает добавлять задания.
4. `wait(batch)` закрывает пакет и **помогает**: вызывающий поток сам берёт готовые задания этого пакета и его предшественников (`runJob`), пока `mPending != 0`, иначе паркуется (`:L348-L390`). `JobAffinity::PoolWorker` запрещает выполнять задание не-рабочему потоку (`:L366`). `wait` из колбэка, от которого зависит ожидаемый пакет, - `logic_error` (`:L352-L359`).
5. `cancel(batch)` выбрасывает не начатые задания; выполняющиеся возвращаются сами, поэтому после `cancel` обязателен `wait` до освобождения данных (`:L310-L330`, комментарий `src/engine/taskModule/task.h:L244`).

Исключение задания сохраняется в пакете (первое), `wait` возвращает `JobBatchStatus::Failed` с `exception_ptr` (`:L421-L433`, `:L386-L388`). Заданиям передаётся `TaskBorrowScope`, унаследованный от отправителя, чтобы задача, заимствующая состояние системы, не отправила наружу «оторванных» детей (`src/engine/utilsModule/taskBorrowScope.h:L8-L31`, `src/engine/taskModule/task.cpp:L33`, `:L415`).

Потребители в production:

| Потребитель | Что делает | Место |
|---|---|---|
| Параллельные системы ECS | одно задание на систему батча, затем `wait`, исключение пробрасывается | `src/engine/coreModule/ecs/systemBatchExecutor.cpp:L36-L72` |
| `parallelForSystem` | диапазоны внутри одной системы, у каждого свой `CommandBuffer` и `SystemAccessScope` | `src/engine/coreModule/ecs/systemParallelFor.cpp:L47-L101` |
| Обновление частиц | чанки по `min(workers + 1, MaxParallelJobs)`, `close`, `wait` | `src/engine/coreModule/ecs/systems/particleSimulationSystem.cpp:L67-L95` |
| Frustum cull | диапазоны моделей; при отказе - обработка в вызывающем потоке | `src/engine/renderModule/spatial/frustumVisibility.cpp:L61-L80` |

Общий шаблон использования: если первый `submit` отклонён - вернуть `false` и выполнить работу inline; при отказе после первого - `cancel` + `wait` и исключение (`src/engine/coreModule/ecs/systemBatchExecutor.cpp:L50-L64`).

!!! abstract "Теория"
    Это вариант *fork-join* с «помогающим ожиданием» (work-helping): ждущий поток не простаивает, а выполняет задания, которые нужны ему же. Тем же приёмом избегают взаимоблокировки, когда все рабочие потоки заняты ожиданием (ср. `tbb::task_group::wait`, `parallel_for` в TBB).

### 4.5 Старый `parallelFor` и `submit` с `Future`

`TaskSystem::parallelFor` (`src/engine/taskModule/taskSystem.h:L119-L186`) сохранён: при вызове с рабочего потока кадра (`isFrameWorkerThread`) или нулевом пуле выполняет диапазон inline; иначе режет на unbound-задачи, ждёт их `wait()` и **пробрасывает первое исключение** (`:L174-L185`). Прежнее подозрение «исключение теряется, `parallelFor` возвращается без ошибки» **снято**. Не отправленный (отменённый при остановке) кусок выполняется в вызывающем потоке (`:L175-L178`).

!!! warning "Не подтверждено"
    В production `parallelFor` не вызывается (поиск по `src/`). Постоянный тест есть: `testModule/unit/task/main.cpp:L77-L82` проверяет, что каждый индекс полуоткрытого диапазона посещается ровно один раз и пустой диапазон не вызывает функцию; там же проверены `dispatch` (успех, исключение, отклонение пустой работы, отклонение после остановки) и сумма по `JobBatch` (`:L43-L66`).

### 4.6 Фоновая работа: `dispatch` и `dispatchIo`

`dispatch(name, work, completion)` отправляет CPU-работу в фоновый пул вне барьера кадра; `work` может быть `void()` (дренируется при остановке) или `void(std::stop_token)` (кооперативная: при остановке получает запрос, нормальный возврат считается `Cancelled`) (`src/engine/taskModule/taskSystem.h:L46-L51`, `src/engine/taskModule/taskSystem.cpp:L234-L250`). `dispatchIo` - отдельный пул из двух потоков с лимитом **16** для блокирующих чтений; при насыщении сразу возвращает `QueueFull`, и владелец повторяет на следующем кадре (`:L252-L257`, `:L9-L10`, `:L268-L270`). Важно, что «ёмкость 16» - это не длина очереди: проверка `executor.getUnfinishedWorkCount() >= capacity` (`:L268`) читает счётчик `InflightCounter` пула (`src/engine/taskModule/task.cpp:L907-L909`), который считает **все** принятые и ещё не завершённые задачи, включая уже выполняющиеся. Поэтому при двух занятых потоках в очереди остаётся место максимум для 14 ожидающих чтений. Возвращается `BackgroundTicket`: `accepted()`, `ready()`, `get()`; `get()` на неготовой работе из колбэка исполнителя - `logic_error` (`src/engine/taskModule/taskSystem.cpp:L77-L99`). Причины отказа: `Unavailable`, `Stopping`, `InvalidWork`, `SchedulingFailed`, `QueueFull` (`src/engine/taskModule/backgroundTicket.h:L9`, `:L11-L26`). Завершающий колбэк выполняется один раз для принятой работы, на рабочем потоке или на вызывающем `terminate` (`src/engine/taskModule/taskSystem.cpp:L53-L65`).

Потребители: чтение файлов (`dispatchIo`, `src/engine/resourceModule/fileSystem/fileSystem.cpp:L576-L587`), импорт модели (`src/engine/resourceModule/modelManager.cpp:L66`), манифест ресурс-пака (`src/engine/resourceModule/resourcePackManager.cpp:L466`), подготовка разрушений (`src/engine/coreModule/ecs/systems/destructionSystem.cpp:L96-L106`), сборка поверхностей (`src/engine/coreModule/ecs/surface/surfaceJob.cpp:L10-L20`).

Прежнее подозрение про `waitSync` и загрузчики снято: **`TaskSystem::waitSync` не вызывается из `App`** (поиск по `src/`), а загрузчики используют `dispatch`/`dispatchIo` и барьер кадра не блокируют. `waitSync` остаётся методом пула (`src/engine/taskModule/taskSystem.cpp:L210-L212`, `src/engine/taskModule/task.cpp:L729-L737`, `InflightCounter::waitUntilIdle` `:L494-L503`); он бросает, если вызван из колбэка того же пула.

## 5. Жизненный цикл ключевых объектов

**Пул.** `ThreadPoolExecutor::setup` создаёт `PoolState` и потоки, запускает их после регистрации всех unbound-очередей (`src/engine/taskModule/task.cpp:L618-L631`), чтобы список для кражи был полон к старту. Состояние пула хранится атомарно (`atomic<shared_ptr>` или `atomic_load`, `:L587-L601`), поэтому `terminate` и приём задач не гоняются.

**Задача.** `Task<Functor>::execute` оборачивает вызов в `FinishGuard`, помечающий задачу завершённой и при возврате, и при исключении (`src/engine/taskModule/task.h:L147-L157`); `cancel` сбрасывает функтор и помечает завершённой с флагом отмены (`:L168-L171`). `runQueuedTask` ловит исключения, отменяет задачу, если она не завершена, и пишет `[Task] ...` в `std::cerr` (`src/engine/taskModule/task.cpp:L1119-L1144`); при закрытом приёме задача отменяется без исполнения (`:L1121-L1124`).

**`Future`.** Деструктор вызывает `get()` и логирует исключение (`src/engine/taskModule/task.h:L183-L191`): **уничтожение `Future` блокирует поток до окончания задачи**. Системы ECS больше не используют `Future` (параллельные системы идут через `JobBatch`), поэтому исключение системы пробрасывается в `runPhase` (см. [ECS](ecs.md), раздел 4.8).

**Статус.** `TaskSystemStatus` теперь поле объекта `mStatus` с переходами `TERMINANED -> START -> ACTIVE -> STOPPING -> TERMINANED` под `mLifecycleMutex` (`src/engine/taskModule/taskSystem.cpp:L130-L208`). `update()` и `getStatus()` вне модуля не вызываются.

## 6. Практические примеры

### 6.1 Ожидание фоновой работы из корутины

Реальная связка двух подсистем: корутина импорта модели отдаёт CPU-работу фону и раз в кадр проверяет готовность тикета.

```cpp
// src/engine/resourceModule/modelManager.cpp:L64-L70
	auto& tasks = ServiceManager::Get<TASK::TaskSystem>();
	// Assimp completes the import before returning. The worker owns all inputs and the CPU result.
	const auto ticket = tasks.dispatch("Import model", std::move(prepare));
	while (!ticket.ready()) {
		control->check();
		co_await COROUTINE::NextFrame();
	}
```

### 6.2 Параллельный пакет внутри системы

Обновление частиц - образец использования `JobBatch` (`src/engine/coreModule/ecs/systems/particleSimulationSystem.cpp:L67-L95`):

```cpp
// src/engine/coreModule/ecs/systems/particleSimulationSystem.cpp:L73-L85
		auto batch = tasks.createJobBatch();
		TASK::JobBatchResult result = {};
		try {
			for (std::size_t chunk = 0; chunk < chunkCount; ++chunk) {
				if (!tasks.submit(batch, job, chunk, chunk + 1)) {
					if (chunk == 0) {
						return false;
					}
					throw std::runtime_error("Task system rejected part of a particle batch");
				}
			}
			tasks.close(batch);
			result = tasks.wait(batch);
```

Данные заданий (`ParticleBatchWork`) живут в стеке вызывающего и заимствуются заданиями, поэтому при исключении обязательны `cancel` + `wait` до выхода из функции (`:L86-L91`).

### 6.3 Цепочка с зависимостью

`submit(name, threadID, upstream, func, args...)` принимает `shared_ptr<ITask>` предыдущей задачи; для батчей зависимость - `prerequisites` (закрытые `JobBatch`). В production-коде батчи с `prerequisites` не используются (`submit(batch, job, begin, end)` везде без четвёртого аргумента), цепочки есть как инфраструктура.

## 7. Конфигурация

JSON-ключей, CLI-флагов и CMake-опций у модуля нет. Размеры пулов зашиты: кадр - `max(hardware - 2, 1)` (`src/engine/taskModule/taskSystem.cpp:L142-L143`), фон - 2 (`:L147`), I/O - 2 потока и лимит 16 незавершённых задач, включая выполняющиеся (`:L9-L10`, `:L268`). Единственное условие компиляции - `__EMSCRIPTEN__` без pthreads: `setup` возвращает `false`, пул не создаётся (`src/engine/taskModule/task.cpp:L608-L611`).

## 8. Ограничения и типичные ошибки

- **Уничтожение `Future` / `TaskHandle` блокирует.** Не выбрасывайте handle сразу после `submit`, если не хотите синхронного вызова.
- **`wait` на `JobBatch` из задания, от которого он зависит, бросает** `logic_error`; не ждите батч, который требует выполнения текущего колбэка (`src/engine/taskModule/task.cpp:L352-L359`).
- **Данные заданий заимствуются.** После `cancel` вызовите `wait` до освобождения `payload` (`src/engine/taskModule/task.h:L244`).
- **`TaskSystem::terminate` нельзя вызывать из колбэков пула** и из своего колбэка завершения (`src/engine/taskModule/taskSystem.cpp:L174-L184`).
- **Bound-задачи не крадутся.** Задача с явным `threadID` ждёт именно свой поток.
- **Блокирующий ввод-вывод - только через `dispatchIo`**: основной пул предназначен для коротких CPU-заданий кадра.
- **Опечатка `TERMINANED`** в публичном enum (`src/engine/taskModule/taskSystem.h:L16`) - при поиске по имени её легко пропустить.

!!! bug "Подозрение"
    Шаблон `submitInNewThread` и класс `NewThreadExecutor` по-прежнему недостижимы: `mNewThreadExecutor` объявлен (`src/engine/taskModule/taskSystem.h:L90`), но нигде не создаётся, `addTaskInNewThread` бросает `logic_error("Dedicated task executor is not supported")` (`src/engine/taskModule/taskSystem.cpp:L291-L294`). Шаблон не инстанцируется в `src/` и по тексту обращается к `std::function::get_future` и однаргументному `addTask` (`src/engine/taskModule/taskSystem.h:L72-L84`) - при инстанцировании ожидалась бы ошибка компиляции (вывод из чтения, не из сборки). Кандидат на удаление только по явному выбору владельца проекта.

## 9. Связанные уроки курса

- [Work stealing: очереди, кража, барьеры](../../course/c1-architecture/work-stealing.md) - теория и сравнение с lock-free декой.
- [Корутины](../../course/c1-architecture/coroutines.md) и страница [Корутины и Scheduler](coroutines.md) - альтернативная модель многозадачности на главном потоке.
- [Игровой цикл](../../course/c1-architecture/game-loop.md) - где в кадре стояла синхронизация пула.
- Страницы движка: [жизненный цикл приложения](app-lifecycle.md), [ECS](ecs.md).
