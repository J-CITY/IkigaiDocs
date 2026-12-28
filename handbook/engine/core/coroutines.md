---
title: Корутины и Scheduler
description: Однопоточный кооперативный планировщик C++20-корутин с бюджетом времени на кадр - Task, Scheduler::tick, awaitables, отмена
verified_at: 3d53a5a6
---

# Корутины и Scheduler

## 1. Назначение и границы

`coroutineModule` - это **однопоточный** кооперативный планировщик на C++20-корутинах. Он решает задачу «растянуть длинную работу на много кадров, не блокируя главный цикл»: загрузка сцены, ожидание ресурса, чтение файла кусками. Он **не** распараллеливает работу: все корутины возобновляются на главном потоке внутри `Scheduler::tick`. Потоки и пул задач - отдельная подсистема, см. [Задачи и пул потоков](tasks.md).

!!! info "Вывод"
    Модуль выглядит как «Unity coroutines на стероидах»: есть `yield return null` (`NextFrame`), `WaitForSeconds`, и добавлена вещь, которой в Unity нет, - **бюджет времени** на кадр (`YieldIfBudgetExceeded`). Это переносит ответственность за плавность кадра с автора корутины на планировщик.

## 2. Место в архитектуре

```mermaid
flowchart TD
    loop["App::runMainLoop<br/>coreSched->tick(frameDt, unscaledDt)"] --> sch["Scheduler"]
    core["Core::Core"] -->|"создаёт, setErrorHandler, ServiceManager::Set"| sch
    scene["SceneManager::transition<br/>buildScene, instantiatePrefab"] -->|"start(Task)"| sch
    res["ResourceRequests / ResourceManager"] -->|"start(Produce)"| sch
    fs["File::readAllTask"] -->|"co_await NextFrame"| sch
    scope["Scene::coroutines()<br/>CoroutineScope"] -->|"start + cancel в деструкторе"| sch
    sch -->|"resume() на главном потоке"| frames["корутинные фреймы"]
```

Планировщик создаётся в `Core::Core` рядом с `TaskSystem` и регистрируется в `ServiceManager` (`src/engine/coreModule/core/core.cpp:340-350`); конфигурация остаётся значением по умолчанию (в коде нет ни одного вызова `setConfig` вне самого модуля). Тик вызывается ровно один раз за кадр: после `Window::pollEvent` и до `preUpdate` (`src/engine/coreModule/core/app.cpp:132-147`).

## 3. Основные типы

| Тип | Файл:строки | Роль |
|---|---|---|
| `Task<T>` | `src/engine/coroutineModule/task.h:67-134` | Ленивый move-only возвращаемый тип корутины; `co_await` только на rvalue |
| `detail::PromiseBase` | `src/engine/coroutineModule/task.h:25-41` | Общая часть promise: `scheduler`, `id`, `shared_ptr<ResultBase>`; `initial_suspend`/`final_suspend` = `suspend_always` |
| `detail::Result<T>` | `src/engine/coroutineModule/task.h:17-23` | `exception_ptr` + `optional<T>`; живёт отдельно от фрейма |
| `Task<T>::Awaiter` | `src/engine/coroutineModule/task.h:94-123` | Регистрирует дочерний фрейм в планировщике, возвращает результат или пробрасывает исключение |
| `Scheduler` | `src/engine/coroutineModule/scheduler.h:38-84` | Публичный API: `start`, `tick`, `shutdown`, `stats`, `tasks` |
| `Scheduler::Impl` | `src/engine/coroutineModule/scheduler.cpp:30-184` | Узлы, очереди ready/nextFrame, две multimap таймеров |
| `SchedulerConfig` | `src/engine/coroutineModule/scheduler.h:12-15` | `frameBudget` = 2 мс, `maxResumesPerFrame` = 1024 |
| `SchedulerStats` | `src/engine/coroutineModule/scheduler.h:17-30` | Счётчики последнего тика: resumes, overruns, `budgetExceeded`, `longestStep` |
| `TaskHandle` / `TaskState` | `src/engine/coroutineModule/taskHandle.h:12-51` | Метаданные задачи: статус, имя, ошибка; фрейм не владеет |
| `CoroutineScope` | `src/engine/coroutineModule/coroutineScope.h:9-38`, `src/engine/coroutineModule/coroutineScope.cpp:4-23` | Владелец группы задач; отменяет их в деструкторе |
| `NextFrame`, `WaitForSeconds`, `YieldIfBudgetExceeded` | `src/engine/coroutineModule/awaitables.h:8-55` | Единственные допустимые точки приостановки |

## 4. Потоки данных и последовательности вызовов

### 4.1 Алгоритм `Scheduler::tick`

```mermaid
flowchart TD
    A["tick(gameDt, realDt)"] --> B["проверки: поток, повторный вход, конечность dt"]
    B --> C["gameTime += gameDt<br/>realTime += realDt<br/>tickStart = now()"]
    C --> D["drainCancelled()"]
    D --> E["nextFrame -> в конец ready (splice)"]
    E --> F["wake(gameTimers), wake(realTimers)<br/>due-таймеры -> в конец ready"]
    F --> G{"ready не пуст<br/>resumes < 1024<br/>now - tickStart < budget?"}
    G -->|да| H["pop front, resume()"]
    H --> I{"состояние фрейма"}
    I -->|"done"| J["finish: Completed или Failed"]
    I -->|"location = None"| K["Failed: Unsupported awaitable"]
    I -->|"иначе"| L["Suspended"]
    J --> M["drainCancelled()"]
    K --> M
    L --> M
    M --> G
    G -->|нет| N["stats.elapsed, budgetExceeded"]
```

Построчно (`src/engine/coroutineModule/scheduler.cpp:251-305`):

1. Проверка потока владельца, запрет повторного входа и валидация дельт: конечные и неотрицательные (`:252-257`).
2. Сброс статистики, `tickStart = now()`, накопление двух независимых часов `gameTime` и `realTime` (`:258-264`).
3. `drainCancelled()` - сначала уничтожаются отменённые задачи (`:265`).
4. Всё из `nextFrame` переносится в хвост `ready` (`:266-268`): то, что ждало «следующий кадр», становится готовым.
5. `wake` по таймерам: пока наименьший ключ `multimap<double, id>` не больше текущего времени, узел переносится в хвост `ready` (`:269-270`, `:169-176`).
6. Основной цикл: пока есть готовые, не превышен лимит возобновлений и **бюджет**, берётся голова очереди и вызывается `frame.resume()` (`:272-282`).
7. После возобновления разбор исхода (`:289-300`) и снова `drainCancelled()` (`:301`).

```cpp
// src/engine/coroutineModule/scheduler.cpp:272-282
	while (!impl.ready.empty() && impl.stats.resumes < impl.config.maxResumesPerFrame && impl.accepting) {
		const auto before = impl.now();
		if (before - impl.tickStart >= impl.config.frameBudget)
			break;
		const auto id = impl.ready.front();
		auto* node = impl.find(id);
		impl.unlink(*node);
		node->state->status = TaskStatus::Running;
		impl.current = id;
		node->frame.resume();
```

Нюансы алгоритма:

- **Очередь FIFO, без приоритетов.** Недоработанные в этом тике готовые корутины остаются в `ready` и при следующем тике оказываются **впереди** новых, потому что `nextFrame` и таймеры добавляются в хвост. Голодания нет, пока бюджет вообще позволяет что-то возобновлять.
- **Бюджет проверяется только между возобновлениями.** Одна «тяжёлая» итерация не прерывается: она лишь увеличит `stepOverruns`, если длилась дольше бюджета (`:283-287`). Кооперативность означает, что автор корутины сам режет работу на кусочки.
- **Часы разделены.** В тик передаются *масштабированная* и *реальная* дельты: `core.coroutineScheduler->tick(frameDt, timer.getDeltaTimeUnscaled())` (`src/engine/coreModule/core/app.cpp:144`). `frameDt` уже обрезан до 0,1 с и умножен на time scale (`src/engine/utilsModule/time/time.cpp:15-17`), `Unscaled` - нет. Значит, `WaitForSeconds(x, Clock::Game)` замедляется вместе с `Timer::setScale` и останавливается при `scale = 0`, а `Clock::Real` - нет.

!!! abstract "Теория"
    Модель «главный цикл раздаёт корутинам квант времени» - частный случай *cooperative multitasking*; в играх её популяризировали корутины Unity и «игровые скрипты» движков эпохи PS2. Бюджет на кадр - то же, что *time slicing* в *Game Engine Architecture* (Jason Gregory, глава о главном цикле и многозадачности).

### 4.2 Awaitables

| Awaitable | Что делает | Файл:строки |
|---|---|---|
| `NextFrame()` | `SuspendNextFrame`: узел уходит в `nextFrame`, возобновится в **следующем** тике | `src/engine/coroutineModule/awaitables.h:10-20`, `src/engine/coroutineModule/scheduler.cpp:408-414` |
| `WaitForSeconds(s, clock)` | Узел вставляется в `gameTimers` или `realTimers` с ключом `время + s`; `0` вырождается в `NextFrame`; отрицательное или нечисло - `invalid_argument` | `src/engine/coroutineModule/awaitables.h:23-42`, `src/engine/coroutineModule/scheduler.cpp:415-430` |
| `YieldIfBudgetExceeded()` | `await_suspend` возвращает `bool`: если бюджет исчерпан, задача отложена на следующий кадр (`true`), иначе корутина продолжается **без** приостановки (`false`) | `src/engine/coroutineModule/awaitables.h:44-55`, `src/engine/coroutineModule/scheduler.cpp:431-442` |
| `co_await Task<T>&&` | Дочерний фрейм регистрируется как ребёнок, родитель паркуется в `Location::Child` | `src/engine/coroutineModule/task.h:108-112`, `src/engine/coroutineModule/scheduler.cpp:399-407` |

Условие приостановки в `YieldIfBudgetExceeded` включает отмену: задача уходит в очередь и при `cancelRequested` или после `shutdown` (`src/engine/coroutineModule/scheduler.cpp:437`). Каждый такой вызов - дешёвая проверка таймера, поэтому его принято ставить в каждую итерацию цикла (так сделано в `buildScene`, [сцены](scenes.md), раздел 4.2).

Любой другой awaiter (мьютекс, `std::future`, сетевой) приведёт к ошибке: `running()` бросает, если awaitable используется вне возобновления (`src/engine/coroutineModule/scheduler.cpp:68-73`), а если фрейм остановился, не попав ни в одну очередь, тик помечает задачу `Failed` с текстом «Unsupported awaitable» (`:293-296`).

### 4.3 Вложенный `co_await`: дочерняя задача без symmetric transfer

```cpp
// src/engine/coroutineModule/task.h:108-112
		template <class P> void await_suspend(std::coroutine_handle<P> parent) {
			static_assert(std::is_base_of_v<detail::PromiseBase, P>);
			detail::ScheduleChild(parent.promise(), mFrame, mFrame.promise());
			mFrame = { };
		}
```

`await_suspend` возвращает `void` и отдаёт ребёнка планировщику: `ScheduleChild` вызывает `adopt(child, promise, parentName, parent.id)`, ребёнок ставится в хвост `ready`, а у родителя `location = Child` и `child = id` (`src/engine/coroutineModule/scheduler.cpp:212-249`, `:399-407`). Когда ребёнок завершается, `finish` уничтожает его фрейм и ставит родителя обратно в `ready`, если на родителе нет запроса отмены (`:113-140`).

```mermaid
sequenceDiagram
    autonumber
    participant S as Scheduler::tick
    participant P as transition() (родитель)
    participant B as buildScene() (ребёнок)
    participant R as readAllTask() (внук)

    S->>P: resume()
    P->>S: co_await buildScene -> adopt(child), parent = Child
    S->>B: resume() (тот же тик, если бюджет позволяет)
    B->>S: co_await readAllTask -> adopt(grandchild)
    S->>R: resume()
    R->>S: co_await NextFrame -> nextFrame
    Note over S: следующий тик: nextFrame -> ready
    S->>R: resume() ... завершение
    R-->>S: finish: уничтожить фрейм, enqueue(parent=B)
    S->>B: resume() с результатом
```

!!! abstract "Теория"
    *Symmetric transfer* позволяет `await_suspend` вернуть `coroutine_handle` ребёнка и продолжить его без возврата в планировщик и без роста стека (см. Lewis Baker, «C++ Coroutines: Understanding Symmetric Transfer», lewissbaker.github.io, 2020). Здесь выбран противоположный путь: каждый вложенный `co_await` проходит через очередь планировщика. Цена - как минимум одна лишняя итерация цикла на вызов; выигрыш - единая точка контроля бюджета, отмены и учёта (`resumes`, имя задачи, `tasks()`), а стек вызовов не растёт при любой глубине вложенности.

Имя задачи наследуется от родителя и не растёт с глубиной (`src/engine/coroutineModule/scheduler.cpp:405-406`): в `tasks()` вся цепочка видна как `Scene: <path>`.

### 4.4 Отмена

Отмена - это **флаг**, а не исключение: `markCancelled` помечает узел и всю цепочку его детей (`src/engine/coroutineModule/scheduler.cpp:103-110`). Затем `drainCancelled` линейно ищет любой помеченный узел, спускается до самого глубокого ребёнка и уничтожает фреймы снизу вверх без рекурсии (`:149-168`).

Следствия, важные для автора корутины:

- Отменённый фрейм **уничтожается, а не возобновляется**: блоки `catch` и код после `co_await` не выполняются, исполняются только деструкторы локальных объектов. Поэтому в `HoldResource` очистка `cancelResource` сделана RAII-структурой `Reset` (`src/engine/coreModule/core/sceneResourcePreparation.cpp:38-45`).
- Корутина, которой нужна *асинхронная* очистка (сцена: `clearScene` сама `co_await`), использует другой механизм - кооперативный: `ResourceLoadControl::check()` бросает `ResourceLoadCancelled` (`src/engine/resourceModule/resourceRequest.h:15-22`), `transition` ловит его и сама выполняет очистку (`src/engine/sceneModule/sceneLoading.cpp:311-353`). Два механизма отмены сосуществуют: планировщика (разрушение) и приложения (флаг + исключение).
- `Scheduler::cancel` вне тика сразу выполняет `drainCancelled` (`:307-315`), внутри тика - откладывает до конца текущего возобновления.
- `shutdown()` не блокирует: ставит `accepting = false` и помечает все узлы (`:317-328`); `~Core` вызывает его после `sceneManager->shutdownLoading()` (`src/engine/coreModule/core/core.cpp:492-498`).

### 4.5 Ошибки

Исключение внутри корутины попадает в `unhandled_exception` и сохраняется в `Result::error` (`src/engine/coroutineModule/task.h:38-40`). Для дочерней задачи `Awaiter::await_resume` перебрасывает его в родителя (`:113-115`) - обычная семантика `try/catch` через `co_await`. Для корневой задачи `finish` ставит `Failed` и вызывает обработчик ошибок, подавляя его исключения (`src/engine/coroutineModule/scheduler.cpp:141-147`); в `Core` обработчик пишет `LOG_ERROR` с именем задачи (`src/engine/coreModule/core/core.cpp:341-349`).

## 5. Жизненный цикл ключевых объектов

**Фрейм корутины.** Владеет им сначала `Task<T>` (деструктор уничтожает фрейм, `src/engine/coroutineModule/task.h:77-80`). `Scheduler::start` забирает фрейм (`task.mFrame = {}`, `src/engine/coroutineModule/scheduler.h:52-58`), а `Awaiter::await_suspend` - обнуляет `mFrame` в awaiter. После этого фрейм принадлежит узлу планировщика и уничтожается в `finish` (`src/engine/coroutineModule/scheduler.cpp:137`). Результат хранится в отдельном `shared_ptr<Result>`, на который ссылается и promise, и awaiter (`src/engine/coroutineModule/task.h:28`, `:98`), поэтому его можно прочитать **после** уничтожения фрейма.

**Состояния `TaskStatus`:** `Pending` -> `Running` (на время `resume`) -> `Suspended` -> `Completed` | `Cancelled` | `Failed` (`src/engine/coroutineModule/taskHandle.h:12`, `src/engine/coroutineModule/scheduler.cpp:279`, `:298`). `TaskHandle::done()` истинно для любого из трёх терминальных.

**`TaskHandle`.** Хранит `shared_ptr<TaskState>` и `weak_ptr<SchedulerLifetime>`, поэтому переживает планировщик (`src/engine/coroutineModule/taskHandle.h:21-51`); все методы проверяют поток (`src/engine/coroutineModule/scheduler.cpp:361-366`). Деструктор handle задачу **не** отменяет.

**`CoroutineScope`.** Складывает handles стартованных задач и в деструкторе вызывает `cancel()` (`src/engine/coroutineModule/coroutineScope.cpp:9-23`); `cancel` сначала забирает вектор (`std::move`), потому что деструкторы локальных переменных корутин могут повторно войти в scope (комментарий в коде, `:19-21`). Запуск после `cancel()` или после гибели планировщика - `logic_error` (`src/engine/coroutineModule/coroutineScope.h:18-31`).

!!! bug "Подозрение"
    `Scene::coroutines()` создаёт `CoroutineScope` лениво (`src/engine/sceneModule/scene.cpp:117-122`), но вызовов `.coroutines()` нет ни в `src/`, ни в `testModule/`; единственное, что трогает scope, - `cancelTasks()`, которое его обнуляет (`src/engine/sceneModule/scene.cpp:123-125`). То есть в этом коммите scope сцены фактически не используется: механизм «задачи живут и умирают со сценой» есть, а пользователей у него нет. Возможно, предназначен для скриптов или внешних проектов - не проверялось.

## 6. Практические примеры

### 6.1 Реальный `co_await` в загрузке ресурсов

Ожидание готовности ресурса - цикл с опросом раз в кадр:

```cpp
// src/engine/resourceModule/resourceRequest.h:56-70
	static COROUTINE::Task<std::shared_ptr<T>> Wait(std::shared_ptr<Subscription> subscription) {
		if (!subscription)
			throw ResourceLoadCancelled();
		while (subscription->active) {
			auto& state = *subscription->state;
			if (state.status == ResourceLoadStatus::Ready)
				co_return state.value;
			if (state.status == ResourceLoadStatus::Failed)
				std::rethrow_exception(state.error);
			if (state.status == ResourceLoadStatus::Cancelled)
				break;
			co_await COROUTINE::NextFrame();
		}
		throw ResourceLoadCancelled();
	}
```

Чтение файла уходит на отдельный I/O-пул, а корутина раз в кадр опрашивает тикет (на Emscripten, где пула нет, чтение остаётся кусками по 64 КБ с `NextFrame` после каждого):

```cpp
// src/engine/resourceModule/fileSystem/fileSystem.cpp:576-587
		auto ticket = tasks.dispatchIo("Read file", work);
		while (!ticket.accepted() && ticket.get().Rejection == TASK::BackgroundRejection::QueueFull) {
			co_await COROUTINE::NextFrame();
			check();
			ticket = tasks.dispatchIo("Read file", work);
		}
		while (!ticket.ready()) {
			co_await COROUTINE::NextFrame();
			check();
		}
		check();
```

Исправлено с первого черновика: прежнее подозрение («`readAllTask` делает `NextFrame` после каждого чанка 64 КБ, большие файлы читаются много кадров») снято для нативных сборок: весь файл читается воркером I/O-пула (`src/engine/resourceModule/fileSystem/fileSystem.cpp:540-599`), а корутина ждёт не более одного кадра на опрос. На Emscripten прежнее поведение сохраняется (`:551-555`, размер чанка `:531`).

Удержание ресурса на время сборки сцены (RAII-сброс при отмене + `check` до и после ожидания):

```cpp
// src/engine/coreModule/core/sceneResourcePreparation.cpp:35-47
template <class T>
Task<> HoldResource(ResourceRequest<T> request, std::shared_ptr<SceneLoadState> state, std::vector<std::shared_ptr<void>>& resources) {
	state->control->check();
	state->cancelResource = [request] { request.cancel(); };
	struct Reset {
		SceneLoadState& state;
		~Reset() {
			state.cancelResource = {};
		}
	} reset { *state };
	resources.push_back(co_await request.wait());
	state->control->check();
}
```

Фабрика ресурса запускается как корневая задача планировщика `Resource: <ключ>` (`src/engine/resourceModule/resourceRequest.h:93-112`), а `createResourceTask` по умолчанию делает `YieldIfBudgetExceeded` и загружает ресурс на главном потоке (`src/engine/resourceModule/resourceManager.h:236-243`); тяжёлые загрузчики сами уходят в [пул задач](tasks.md): импорт модели отправляется через `TaskSystem::dispatch`, корутина опрашивает `ticket.ready()` раз в кадр (`src/engine/resourceModule/modelManager.cpp:64-70`) - мост между корутинами и пулом.

### 6.2 Запуск своей корутины

Схема (по публичному API `scheduler.h`, не копия кода движка): корутина возвращает `Task<>`, стартует через сцену или планировщик, умеет ждать и отдавать время.

```cpp
// схема; API: scheduler.h:52-58, awaitables.h:10-55, coroutineScope.h:18-31
COROUTINE::Task<> Countdown(int seconds) {
	for (int i = seconds; i > 0; --i) {
		co_await COROUTINE::WaitForSeconds(1.0);            // игровое время
		co_await COROUTINE::YieldIfBudgetExceeded();        // дешёвая точка возврата
	}
}
// scope.start(Countdown(5), "Countdown");  // отмена в деструкторе scope
```

Запуск с handle: `auto h = scheduler.start(Countdown(5), "Countdown"); h.done(); h.cancel();`. Корутину нельзя `co_await`-ить из обычной функции: ждать результат можно только из другой `Task`-корутины.

## 7. Конфигурация

Ни JSON, ни CLI, ни CMake-опций у модуля нет. Параметры - структура `SchedulerConfig` (`src/engine/coroutineModule/scheduler.h:12-15`), меняется через `Scheduler::setConfig` (`src/engine/coroutineModule/scheduler.cpp:330-334`):

| Поле | По умолчанию | Валидация |
|---|---|---|
| `frameBudget` | 2 мс | конечное и `>= 0` (`src/engine/coroutineModule/scheduler.cpp:14-17`) |
| `maxResumesPerFrame` | 1024 | `!= 0` |

Тестовые часы подставляются конструктором `Scheduler(config, Now)` для детерминированных проверок бюджета (`src/engine/coroutineModule/scheduler.h:41-45`). Постоянные тесты корутин в `utils/tests/` не найдены.

## 8. Ограничения и типичные ошибки

- **Только главный поток.** `checkThread` бросает `logic_error` на любом другом (`src/engine/coroutineModule/scheduler.cpp:203-206`); handles и scope проверяют поток так же. Поток пула не может ни стартовать, ни отменять корутины.
- **Только свои awaitables.** `std::future::wait`, мьютексы, чужие awaiter-ы дают «Unsupported awaitable» или повисшую задачу (`src/engine/coroutineModule/task.h:66` - комментарий об этом).
- **`co_await` только на rvalue** (`operator co_await() &&`, `src/engine/coroutineModule/task.h:125-129`): `co_await std::move(task)` или прямой вызов; повторное ожидание пустой задачи - `logic_error`.
- **Нет приоритетов и нет fairness между «тяжёлыми» и «лёгкими» задачами:** FIFO по готовности.
- **Опрос вместо уведомления.** `ResourceRequest::Wait` и `AwaitRender` (`src/engine/renderModule/executors/renderThread.cpp:8-16`) опрашивают состояние каждый кадр через `NextFrame`; стоимость растёт линейно с числом ожидающих.
- **`drainCancelled` линейно сканирует все узлы** `unordered_map` при каждом наличии отмены (`src/engine/coroutineModule/scheduler.cpp:153`); при тысячах задач массовая отмена квадратична (оценка по коду, не замер).

!!! bug "Подозрение"
    `SchedulerConfig::frameBudget = 0` проходит валидацию (`src/engine/coroutineModule/scheduler.cpp:15`, проверка `< 0.0`), но в цикле `tick` условие `before - tickStart >= frameBudget` при нулевом бюджете истинно сразу (`:274`): ни одна готовая задача не будет возобновлена. Вердикта нет, значение 0 в коде нигде не используется.

!!! warning "Не подтверждено"
    Не проверялось: поведение при нехватке памяти в `adopt` (в коде есть явная защита порядка владения, `src/engine/coroutineModule/scheduler.cpp:232-239`); интеграция `Scheduler::stats()` и `tasks()` с редактором - вне модуля они не вызываются (поиск по `src/`); `docs/coroutines.md` и `docs/coroutines-plan.md` отсутствуют в рабочей копии, сверка с авторскими заметками не выполнена.

## 9. Связанные уроки курса

- [Корутины: scheduler, бюджет и отмена](../../course/c1-architecture/coroutines.md) - теория кооперативной многозадачности и сравнение с symmetric transfer.
- [Игровой цикл](../../course/c1-architecture/game-loop.md) - где в кадре стоит `tick`.
- [Work stealing](../../course/c1-architecture/work-stealing.md) - противоположный подход: параллельное исполнение вместо кооперативного.
- Страницы движка: [сцены](scenes.md), [задачи и пул потоков](tasks.md), [жизненный цикл приложения](app-lifecycle.md).
