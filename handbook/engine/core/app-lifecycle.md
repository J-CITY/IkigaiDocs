---
title: Жизненный цикл приложения и main loop
description: От main() до Core::~Core - разбор запуска, порядка инициализации, фиксированного шага, кадра и завершения
verified_at: 3d53a5a6
---

# Жизненный цикл приложения и main loop

## 1. Назначение и границы

Страница описывает путь выполнения от точки входа процесса до его завершения: разбор CLI, создание `Core` (composition root), главный цикл `App::runMainLoop` с фиксированным шагом симуляции и порядок разрушения подсистем. Что **не** входит: внутренности ECS ([ECS](ecs.md)), сцены ([сцены](scenes.md)), корутины ([корутины](coroutines.md)), рендер. Общая карта кадра на уровне всего движка лежит в [карте архитектуры](../../architecture/map.md); здесь тот же кадр разобран подробнее.

!!! info "Вывод"
    Движок не имеет «фреймворка жизненного цикла». Порядок запуска, кадра и остановки задан **императивно**: один длинный конструктор `Core::Core`, методы `App::preUpdate/update/postUpdate` и один деструктор `Core::~Core`. Главное изменение относительно первого черновика: `App::update` больше не знает про порядок симуляции. Фазы fixed/update/late вынесены в `Scene` (`beginSimulationFrame`, `simulateFixedStep`, `simulateFrame`), а порядок систем внутри фазы задаёт расписание `SystemManager` (см. [сцены](scenes.md), [ECS](ecs.md)).

## 2. Место в архитектуре

```mermaid
flowchart TD
    main["main()<br/>src/main.cpp"] --> run["RunApplication<br/>CLI, Config, PlatformStartup"]
    quest["android_main()<br/>platform/quest"] --> run
    run --> app["App"]
    app --> core["Core (член App по значению)"]
    app --> loop["App::run / runMainLoop"]
    core --> sm["ServiceManager<br/>(статический locator, utilsModule)"]
    loop --> sm
    loop --> core
    loop --> scene["Scene::simulateFixedStep / simulateFrame"]
```

`App` владеет `Core` по значению (`Core core;`, `src/engine/coreModule/core/app.h:L23`), поэтому `~Core` вызывается при разрушении `App` в конце `RunApplication`. `Core` владеет подсистемами через `unique_ptr`/`shared_ptr` (`src/engine/coreModule/core/core.h:L124-L189`), а `ServiceManager` хранит на них **невладеющие** сырые указатели.

### Порядок инициализации `Core::Core`

```mermaid
flowchart TD
    A["RegisterGeneratedReflection, InitContentRoot, Logger"] --> B["FileSystem (VFS), FileWatcher::start"]
    B --> C["UserStorage, PlayerProfileService, NetworkRuntime"]
    C --> D["ContentService: release/restore или MountLooseAssets"]
    D --> E["render.json, pipeline начальной сцены, ResolveRenderBackend"]
    E --> F["window.json + CLI, WindowManager::createMainWindow"]
    F --> G["Model/Texture/Particle/Shader/Material loaders, SceneManager, InputManager, InputActions"]
    G --> H["CreateRenderDriver, Executor, Renderer"]
    H --> I["Audio, TaskSystem, Scheduler, EventBroadcaster, ECS::World"]
    I --> J["TaskSystem::setup/initialize, applyStorage, registerSystem"]
    J --> K["ServiceManager::Set, Skeleton/BT/VG loaders, ConfigureSceneResourcePreparation"]
    K --> L["GameRenderer, ImGui backend, EditorFrontend, ViewHost, Scene::init"]
```

## 3. Основные типы

| Тип / функция | Файл:строки | Роль |
|---|---|---|
| `main` | `src/main.cpp:L12-L22` | Ставит crash-handler (`:L13`), собирает `PlatformContext` (редактор при `USE_EDITOR`), вызывает `RunApplication`. Под `OCULUS` не компилируется (`:L7`, `:L23`) |
| `ApplicationOptions` | `src/engine/coreModule/core/application.h:L11-L37` | Исходные значения параметров запуска |
| `PlatformContext` | `src/engine/coreModule/core/application.h:L38-L46` | Платформа, фабрика редактора, игра, регистрация аргументов |
| `GameModule`, `PlatformStartup` | `src/engine/coreModule/core/platformStartup.h:L21-L39` | Настройки игры и контекст создания `App` |
| `RunApplication` | `src/engine/coreModule/core/application.cpp:L111-L175` | Парсинг CLI, создание `App`, запуск цикла, перехват исключений |
| `makeParser` / `applyOptions` | `src/engine/coreModule/core/application.cpp:L23-L62`, `:L63-L109` | Описание CLI-флагов (ArgParse) и запись в статический `Config` и `RENDER::SetCli*Override` |
| `App` | `src/engine/coreModule/core/app.h:L11-L36` | Владеет `Core`, игровым модулем и накопителем времени |
| `App::run` | `src/engine/coreModule/core/app.cpp:L152-L160` | Нативно `while (runMainLoop())`, на Emscripten - callback браузера |
| `App::runMainLoop` | `src/engine/coreModule/core/app.cpp:L162-L224` | Внешний кадр: сеть, события, корутины, три фазы |
| `App::preUpdate` | `src/engine/coreModule/core/app.cpp:L231-L273` | Начало кадра ImGui, отладка физики, `ViewHost`, редактор |
| `App::update` | `src/engine/coreModule/core/app.cpp:L274-L470` | Fixed-шаги, ввод, симуляция кадра, рендер, фиксация истории трансформов |
| `App::postUpdate` | `src/engine/coreModule/core/app.cpp:L472-L508` | `window->draw`, submit (GL), `notifyPresented`, `endFrame` ввода |
| `Core` / `Core::Core` / `Core::~Core` | `src/engine/coreModule/core/core.h:L124-L189`, `src/engine/coreModule/core/core.cpp:L135-L610`, `:L612-L676` | Composition root, порядок инициализации и завершения |
| `ServiceManager` | `src/engine/utilsModule/serviceManager.h:L13-L38` | Статический service locator; `src/engine/resourceModule/serviceManager.h:L4` - совместимый заголовок |
| `Timer` | `src/engine/utilsModule/time/time.h:L15-L26`, `:L38-L39` | `getDeltaTime`, `getFixedDeltaTime`, `fixedDt = 1/50`, `maxFrameDt = 0,1` |
| `Scene::simulateFixedStep` | `src/engine/sceneModule/scene.cpp:L203-L216` | Один fixed-шаг сцены |

## 4. Потоки данных и последовательности вызовов

### 4.1 Запуск

1. `main` вызывает `RunApplication` (`src/main.cpp:L21`). На Quest точка входа - `android_main`: `RunApplication(0, nullptr, { app })` (`src/platform/quest/android_main.cpp:L4-L6`).
2. `RunApplication` принимает `PlatformContext` с полем `game`. Перед разбором аргументов берётся `game.initialScene`, если оно задано. Игра может расширить парсер через `registerArguments`. Справка возвращает 0, ошибка разбора — 2 (`src/engine/coreModule/core/application.cpp:L111-L134`).
3. После `applyOptions` возможен ранний выход для `--cook-vmesh`. В обычном запуске поля платформы, включая `game`, передаются в `PlatformStartup` (`src/engine/coreModule/core/application.cpp:L135-L156`).
4. `App` создаёт `Core` с путём начальной сцены. До создания драйвера движок разрешает профиль и граф сцены (`src/engine/coreModule/core/core.cpp:L243-L303`). Затем подготавливает сцену загрузки, запускает `loadFromFileAsync`, обрабатывает запрос снимка и входит в цикл. Внешний обработчик исключений возвращает 1 (`src/engine/coreModule/core/application.cpp:L157-L174`).

[Внешняя игра на C++](../../examples/external-game.md) показывает обе ветки вызова `game.update` и отличие `mountContent` от стандартного монтирования.

### 4.2 Один кадр

```mermaid
sequenceDiagram
    autonumber
    participant L as App::runMainLoop
    participant W as Window / InputManager
    participant C as Coroutine Scheduler
    participant U as App::update
    participant S as Scene / SystemManager
    participant R as Renderer

    L->>L: isRunning(), network->poll()
    L->>W: Timer::update(), pollEvent()
    L->>C: tick(gameDt, unscaledDt)
    L->>R: render->pollPresent()
    L->>W: preUpdate: ImGui newFrame, редактор, ViewHost
    L->>U: update(frameDt)
    U->>S: beginSimulationFrame (BeginFrame)
    loop accumulator >= fixedDt и шагов < 8
        U->>S: simulateFixedStep(fixedDt)
    end
    U->>W: beginInputFrame, prepareMaps, resolve
    U->>S: simulateFrame(dt, alpha)
    U->>R: imgui endFrame, render->beginFrame, renderScene
    U->>R: submitAsync (не OpenGL)
    U->>S: commitRenderTransforms, SceneManager::update
    L->>W: postUpdate: window->draw, submit (GL), notifyPresented, endFrame
```

#### Внешняя часть: `runMainLoop`

В начале кадра `App` запоминает паузу и забирает запрос ручного шага. На паузе игровое время корутин равно нулю или одному `fixedDt`, а немасштабированное время идёт дальше (`src/engine/coreModule/core/app.cpp:L205-L215`). При паузе и на границе возобновления остаток накопителя очищается. Ручной шаг подставляет `dt=fixedDt`. Симуляция требует доступной сцены вне режима редактирования и без блокировки (`src/engine/coreModule/core/app.cpp:L294-L316`).

`src/engine/coreModule/core/app.cpp:L207-L221`

```cpp
		PROFILER::ProfilerSpy coroutineProfile("CoroutineScheduler::tick");
		mPlayPausedAtFrameStart = core.sceneManager->isPlayPaused();
		mPlayStepThisFrame = core.sceneManager->consumePlayStep();
		auto gameDt = frameDt;
		if (mPlayPausedAtFrameStart) {
			gameDt = mPlayStepThisFrame ? timer.getFixedDeltaTime() : std::chrono::duration<double>::zero();
		}
		core.coroutineScheduler->tick(gameDt, timer.getDeltaTimeUnscaled());
	}
	core.render->pollPresent();
	preUpdate(frameDt);

	update(frameDt);

	postUpdate(frameDt);
```

`frameDt` - это `Timer::getDeltaTime()` = `min(dt, maxFrameDt) * scale` (`src/engine/utilsModule/time/time.cpp:L15-L17`). Длинный кадр обрезается до 0,1 с **до** накопления, а `Timer::setScale` влияет на скорость накопления fixed-шагов. Первый кадр имеет `dt = 0` (`:L52-L57`).

#### Fixed-step accumulator

`src/engine/coreModule/core/app.cpp:L317-L334` ограничивает число шагов и отбрасывает избыток. Схема цикла в сокращении приведена ниже.

```cpp
	while (m_fixedTimeAccumulator >= fixedDt && fixedSteps < kMaxFixedStepsPerFrame) {
		m_fixedTimeAccumulator -= fixedDt;
		++fixedSteps;

		if (core.sceneManager->hasCurrentScene()) {
			PROFILER::ProfilerSpy fixedZone("Simulation Fixed Step");
			core.sceneManager->getCurrentScene().simulateFixedStep(fixedDt);
		}
	}
	if (m_fixedTimeAccumulator >= fixedDt) {
		// Drop excess whole steps under overload, but preserve the fractional remainder.
		m_fixedTimeAccumulator = std::chrono::duration<double>(std::fmod(m_fixedTimeAccumulator.count(), fixedDt.count()));
	}
```

`Scene::simulateFixedStep` вызывает `fixedUpdate` и фазу `FixedUpdate`, затем при наличии симуляции выполняет включённые шаги 3D и 2D и завершает `finishFixedUpdate`. В `simulateFrame` после `Update` и `update` предусмотрена фаза `Present`, затем `lateUpdate` и `LateUpdate` (`src/engine/sceneModule/scene.cpp:L249-L279`).

!!! info "Вывод"
    При перегрузке после 8 шагов целые лишние шаги **отбрасываются**, остаётся дробная часть (`fmod`): симуляционное время отстаёт от настенного, это защита от «спирали смерти». Поскольку `Timer` обрезает кадр до 0,1 с, при `scale = 1` больше 5 шагов за кадр не набирается; лимит 8 достижим при `scale > 1,6` или при остатке в аккумуляторе (оценка из `time.cpp:L16`, `time.h:L38-L39`).

#### Ввод, update, lateUpdate

После fixed-шагов при доступной симуляции `beginInputFrame`, `prepareMaps` и `resolve` обрабатывают ввод один раз за кадр. Учитывается захват клавиатуры интерфейсом редактора. Для Quest подготавливаются контроллеры. При переходе без симуляции `updateLoadingScene` получает немасштабированное время (`src/engine/coreModule/core/app.cpp:L337-L368`).

В обычном кадре \(\alpha=acc/fixedDt\). При ручном шаге \(\alpha=1\), чтобы сразу показать результат (`src/engine/coreModule/core/app.cpp:L361-L365`). В сборке с 3D-физикой метод с историческим именем `presentDestructibles` запускает общую фазу `Present`. В сборке только с 2D она запускается прямо из `simulateFrame` (`src/engine/sceneModule/scene.cpp:L108-L112`, `src/engine/sceneModule/scene.cpp:L264-L278`). На неё подписываются `Physics3D.Present`, `Destruction.Present` и `Physics2D.Present` в зависимости от сборки (`src/engine/coreModule/ecs/sceneSimulationHost.cpp:L229-L243`).

#### Рендер

На desktop `App` проверяет, разрешён ли показ, и вызывает `beginFrame`, рендер превью и `renderScene`. Передача команд и сохранение предыдущих трансформаций могут перекрываться (`src/engine/coreModule/core/app.cpp:L371-L431`). На Quest каждый глаз обрабатывается отдельно, с ветками Vulkan и GLES (`src/engine/coreModule/core/app.cpp:L440-L469`). В `postUpdate` есть отдельная отправка команд OpenGL, завершение ввода и уведомление о показе (`src/engine/coreModule/core/app.cpp:L472-L507`).

!!! warning "Не подтверждено"
    Вызова `TaskSystem::waitSync()` из `App` в текущем коде нет (поиск по `src/`): барьер кадра по пулу задач убран, синхронизация идёт через `JobBatch` внутри систем (см. [задачи](tasks.md)).

### 4.3 Варианты платформ

| Платформа | Отличие | Файл:строки |
|---|---|---|
| Web | Циклом управляет браузер | `src/engine/coreModule/core/app.cpp:L152-L160` |
| Quest | Вызов для каждого глаза, привязка Vulkan или GLES | `src/engine/coreModule/core/app.cpp:L440-L463`, [OpenXR](openxr.md) |
| SDL на desktop | F12 и приостановка показа при свёрнутом окне | `src/engine/coreModule/core/app.cpp:L192-L204`, `src/engine/coreModule/core/app.cpp:L380-L392` |

## 5. Жизненный цикл ключевых объектов

`Core` создаётся при конструировании `App` (`src/engine/coreModule/core/app.cpp:L129-L137`). Редактор начинает остановку, сбрасываются аудиособытия, watcher и сеть. `SceneManager` завершает загрузку и Play, затем останавливаются корутины и присоединяются рабочие потоки. Они ещё могут держать обращения к загрузчикам, сценам и GPU. После ожидания снимков останавливаются рендер и показ. Затем освобождаются UI, скрипты, сцена, мир и графические сервисы (`src/engine/coreModule/core/core.cpp:L612-L676`).

## 6. Практические примеры

### 6.1 Добавление сервиса через `ServiceManager`

`ServiceManager` - статическая `std::map<type_index, std::any>` под мьютексом, хранится **сырой указатель**:

```cpp
// src/engine/utilsModule/serviceManager.h:L15-L33
	template <class T> static void Set(T* service) {
		std::lock_guard<std::mutex> lock(MUTEX);
		SERVICES[std::type_index(typeid(T))] = service;
	}

	template <class T> static T& Get() {
		std::lock_guard<std::mutex> lock(MUTEX);
		return *std::any_cast<T*>(SERVICES.at(std::type_index(typeid(T))));
	}

	template <class T> static bool Check() { /* contains */ }
	template <class T> static void Remove() { /* erase */ }
```

Так сервис добавляется в `Core` (владелец - `unique_ptr`, регистрация - `Set`), на примере планировщика корутин:

```cpp
// src/engine/coreModule/core/core.cpp:L340-L350 (сокращено)
	coroutineScheduler = std::make_unique<COROUTINE::Scheduler>();
	coroutineScheduler->setErrorHandler([](const COROUTINE::TaskHandle& task) { /* LOG_ERROR */ });
	RESOURCES::ServiceManager::Set<COROUTINE::Scheduler>(coroutineScheduler.get());
```

Потребитель получает его без include `Core`: `ServiceManager::Get<ECS::World>()` или с проверкой `Check<INPUT_SYSTEM::InputManager>()` (`src/engine/coreModule/core/app.cpp:L231-L233`). Чтобы добавить свой сервис: объявить поле в `Core` (`core.h`), создать в `Core::Core` до первого потребителя, вызвать `Set`, а в `~Core` вызвать `Remove` в правильном месте порядка завершения.

!!! abstract "Теория"
    Сервис-локатор скрывает зависимости от сигнатуры потребителя. См. Robert Nystrom, *Game Programming Patterns*, главу «Service Locator». В `Core` есть примеры явной передачи зависимостей. `SceneManager` принимает фабрику симуляции, `InputActions` получает менеджер ввода, `World` — исполнитель пакетных заданий (`src/engine/coreModule/core/core.cpp:L385-L395`, `src/engine/coreModule/core/core.cpp:L441-L442`).

### 6.2 CLI-запуск

```text
IkigaiEngine --scene scenes/scene.json --render-backend vulkan --width 1280 --height 720 --screenshot out.png
```

`--scene` по умолчанию `scenes/scene.json` (`src/engine/coreModule/core/application.h:L13`). `--screenshot` запрашивает кадр до `run()`; если запрос не принят, бросается `runtime_error("Cannot request screenshot")` (`src/engine/coreModule/core/application.cpp:L162-L165`).

## 7. Конфигурация

**CLI-флаги** (`makeParser`, `src/engine/coreModule/core/application.cpp:L23-L62`):

| Флаг | Тип | Назначение |
|---|---|---|
| `--assets` | строка | Каталог с `engine/` и `game/` (проверяется в `applyOptions`, `src/engine/coreModule/core/application.cpp:L63-L75`) |
| `--scene`, `--loading-scene` | строка | Начальная и загрузочная сцены |
| `--pipeline` | строка | Переопределение render pipeline |
| `--render-backend` | строка | `opengl`, `vulkan`, `directx12`, `metal` |
| `--render-executor` | строка | `immediate`, `deferred`, `threaded`, `pipelined` |
| `--render-cpu-overlap`, `--no-render-cpu-overlap` | bool | История трансформов во время replay (по умолчанию включена для pipelined Vulkan/DX12, `src/engine/coreModule/core/application.cpp:L55-L59`) |
| `--upscaler`, `--upscaler-quality`, `--frame-generation`, `--frame-generation-multiplier` | строка / int | Upscaling и frame generation (множитель >= 1, `src/engine/coreModule/core/application.cpp:L103-L108`) |
| `--storage-root`, `--profile`, `--content-release` | строка | Каталог хранилища, профиль игрока, локальный манифест релиза контента |
| `--screenshot`, `--screenshot-texture` | строка | Снимок кадра и источник |
| `--width`, `--height`, `--title`, `--fullscreen`, `--windowed` | разные | Переопределение окна (размеры > 0, `src/engine/coreModule/core/application.cpp:L63-L65`) |
| `--profile-loading` | bool | Отчёт о таймингах загрузки |
| `--cook-vmesh`, `--cook-output`, `--cook-settings` | строка | Только сборки `IKIGAI_VG_COOKER` (`src/engine/coreModule/core/application.cpp:L42-L46`) |

**Файлы конфигурации** (читаются через VFS в `Core::Core`):

- `/Configs/render.json` задаёт базовые настройки. После применения графического профиля явный конвейер сцены меняет выбор, а `--pipeline` имеет приоритет (`src/engine/coreModule/core/core.cpp:L243-L303`).
- `/Configs/window.json` необязателен. Ошибка разбора прерывает запуск. Затем CLI переопределяет размер, полноэкранный режим и заголовок. Для размеров допустим диапазон 1…16384, частота должна быть положительной (`src/engine/coreModule/core/core.cpp:L314-L336`).
- `/Configs/input.input` - карты ввода: путь задан в `src/engine/coreModule/core/inputActionStorage.h:L10`, загрузка `LoadInputActions` (`src/engine/coreModule/core/core.cpp:L394`).

## 8. Ограничения и типичные ошибки

- **Ввод разрешается после fixed-шагов.** `simulateFixedStep` выполняется **до** `beginInputFrame/resolve` (`src/engine/coreModule/core/app.cpp:L322-L356`), поэтому fixed-код видит действия ввода предыдущего кадра. Ввод разрешается только при `simulate` (`src/engine/coreModule/core/app.cpp:L337`).
- **Отброшенные fixed-шаги.** При перегрузке целые шаги пропадают, симуляция «замедляется» (`app.cpp:L331-L334`).
- **Time scale влияет на накопление.** Используется `getDeltaTime()` (со scale и обрезкой), а не `Unscaled` (`src/engine/coreModule/core/app.cpp:L180`, `time.cpp:L15-L17`); при `scale = 0` fixed-шаги не выполняются.
- **Остановка.** Подсистемы, которые требуют живого окна, сервисов и драйвера, завершайте до разрушения этих объектов (`src/engine/coreModule/core/core.cpp:L624-L675`).
- **Время жизни сервиса.** В реестр передаётся `inputManager.get()`. Деструктор `Core` вызывает `Remove` для части сервисов, включая тактильную обратную связь. Сравните регистрацию ввода и явное удаление записей (`src/engine/coreModule/core/core.cpp:L492-L495`, `src/engine/coreModule/core/core.cpp:L612-L676`). Наличие записи само по себе не гарантирует, что её владелец ещё жив.
- **Асинхронная сцена.** Между `loadFromFileAsync` и `run()` нет ожидания `initialSceneLoad` (`src/engine/coreModule/core/application.cpp:L161-L166`). Проверяйте состояние загрузки в [менеджере сцен](scenes.md).
- **Web.** В ветке Emscripten кадр передаётся callback браузера (`src/engine/coreModule/core/app.cpp:L152-L160`).
- **Мёртвый `static bool init`** в `runMainLoop` ничего не делает (`src/engine/coreModule/core/app.cpp:L181-L184`).
- Перед запуском редактора `Core` проверяет наличие рендерера через `IKIGAI_VERIFY` (`src/engine/coreModule/core/core.cpp:L550`).

!!! warning "Не подтверждено"
    Не проверялись: освобождение частично созданного `Core` при исключении в конструкторе (порядок задан только комментарием в `core.h:L187`), включённость `USE_FILE_WATCHER` в конкретных сборках (по `cmake/EngineOptions.cmake:L37-L41` опция выключается без `USE_EDITOR` и по умолчанию выключена для ios/web/android/quest), сборка Quest не запускалась.

## 9. Связанные уроки курса

- C1.1 «Игровой цикл и фиксированный шаг» - [accumulator, spiral of death, интерполяция](../../course/c1-architecture/game-loop.md). Там теория фиксированного шага разбирается на примере `App::update` из этой страницы.
- Карта кадра движка целиком: [architecture/map.md](../../architecture/map.md).
