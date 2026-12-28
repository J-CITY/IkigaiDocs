---
title: Сцены, SceneManager и асинхронная загрузка
description: Scene и её симуляция (SceneSimulation), SceneManager, state machine асинхронной загрузки на корутинах, loading scene и документ префабов
verified_at: 3d53a5a6
---

# Сцены, SceneManager и асинхронная загрузка

## 1. Назначение и границы

Модуль `sceneModule` отвечает за три вещи: **контейнер объектов** (`Scene`), **жизненный цикл смены сцены** (`SceneManager` и его state machine) и **формат документа** сцены и префабов (`sceneDocument.h`). Сам ECS - в [ECS](ecs.md) и [объектах и компонентах](objects-components.md); корутины, на которых построена загрузка, - в [корутинах](coroutines.md); кадр - в [жизненном цикле приложения](app-lifecycle.md).

!!! info "Вывод"
    Сцена в IkigaiEngine - это **не** владелец данных ECS, а список `shared_ptr<Object>` плюс координатор фаз симуляции и корутинный scope. Компоненты живут в `ECS::World`; основная сцена использует глобальный `World` из `ServiceManager`, и только кэшированная loading scene получает собственный. С первого черновика `sceneModule` стал **независимым от игровых систем**: физика, окружение, частицы и прочие системы сцены подключаются через интерфейс `SceneSimulation`, который собирает `coreModule` (`src/engine/coreModule/ecs/sceneSimulationHost.cpp`); пространственный индекс (BVH) переехал в рендер (`SceneRenderData`); чтение компонентов из JSON - в `sceneObjectDescriptor`.

## 2. Место в архитектуре

```mermaid
flowchart TD
    app["App::update / postUpdate<br/>coreModule/core/app.cpp"] -->|"simulateFixedStep, simulateFrame, notifyPresented, update()"| sm["SceneManager"]
    core["Core::Core"] -->|"SceneManager(..., CreateSceneSimulation)"| sm
    sm -->|"владеет"| cur["m_currentScene : Scene"]
    sm -->|"владеет"| cache["LoadingSceneCache<br/>(Scene + свой World)"]
    sm -->|"start(transition(...))"| sch["COROUTINE::Scheduler"]
    sm -->|"getFile, readAllTask"| vfs["FileSystem (VFS)"]
    sm -->|"Record::read / prepare"| cat["ComponentCatalog"]
    sm -->|"Expand / Compact"| doc["DOCUMENT (sceneDocument.h)"]
    cur --> obj["vector&lt;shared_ptr&lt;Object&gt;&gt;"]
    cur --> simu["SceneSimulation<br/>(EngineSceneSimulation)"]
    cur --> world["ECS::World (глобальный)"]
    cache --> world2["ECS::World (собственный)"]
    render["SceneRenderData"] -->|"componentChanges()"| cur
```

`Core` передаёт `SceneManager` корневой путь, набор фабрик физики, настройку профилирования загрузки и фабрику симуляции (`src/engine/coreModule/core/core.cpp:L385-L386`). В конструкторе менеджера вызывается `loadEmptyScene` (`src/engine/sceneModule/sceneManager.cpp:L27-L34`). Запрос основной сцены создаётся позднее через `loadFromFileAsync` (`src/engine/coreModule/core/application.cpp:L161-L166`). Поэтому наличие текущей сцены ещё не означает завершения загрузки выбранного уровня.

## 3. Основные типы

| Тип | Файл:строки | Роль |
|---|---|---|
| `Scene` | `src/engine/sceneModule/scene.h:L19-L159` | Список объектов, корутинный scope, симуляция, документ префабов |
| `Scene::Descriptor` | `src/engine/sceneModule/scene.h:L21-L29` | serde-описание `{ "Objects": [...] }` |
| `SceneSimulation`, `SceneSimulationFactory`, `PhysicsFactories` | `src/engine/sceneModule/sceneSimulation.h:L42-L65`, `:L67`, `:L24-L31` | Интерфейс интеграции систем сцены; фабрика; фабрики физических миров |
| `EngineSceneSimulation` | `src/engine/coreModule/ecs/sceneSimulationHost.cpp:L34-L72` | Реализация: физика 2D/3D, настройки разрушения, регистрация систем сцены |
| `ScenePhaseContext`, `RegisterSceneSystem` | `src/engine/sceneModule/sceneSystem.h:L9-L22` | Контекст фазы и регистрация системы сцены |
| `SceneObjectDocument`, `SceneObjectDescriptor` | `src/engine/sceneModule/sceneObjectDescriptor.h:L7-L31` | JSON-описание объекта и его типизированный разбор |
| `SceneManager` | `src/engine/sceneModule/sceneManager.h:L13-L108` | Текущая сцена, state machine перехода, кэш loading scene |
| `SceneTransitionState` | `src/engine/sceneModule/sceneLoading.h:L5` | Девять состояний перехода |
| `SceneLoadState` / `SceneLoadHandle` | `src/engine/sceneModule/sceneLoading.h:L7-L26`, `:L27-L60` | Опрашиваемый дескриптор операции: статус, фаза, прогресс, ошибка, отмена |
| `LoadContext`, `LoadingSceneCache` | `src/engine/sceneModule/sceneLoadingContext.h:L6-L16` | Промежуточное состояние сборки и кэш загрузочной сцены |
| `DOCUMENT::Resolver`, `Expand`, `Compact`, `MakePrefab` | `src/engine/sceneModule/sceneDocument.h:L263-L281` | Раскрытие и сворачивание префабов (реализация в `sceneDocument.cpp`) |
| `DOCUMENT::Instance` | `src/engine/sceneModule/sceneDocument.h:L21-L25` | Запись об экземпляре префаба (`entry` + `baseline`) |

### 3.1 Scene

`Scene` хранит `std::vector<std::shared_ptr<ECS::Object>> objects` (`src/engine/sceneModule/scene.h:L155`), указатель на `World` (`:L150`, `nullptr` означает «взять глобальный»), лениво создаваемый `CoroutineScope` (`:L151`) и `unique_ptr<SceneSimulation>` (`:L145`). Каждому объекту `Scene` записывает его индекс (`mSceneObjectIndex`), чтобы `getObjectIndex` и `destroyObject` работали без линейного поиска (`scene.cpp:L538-L555`, `:L617-L623`).

`getWorld()` возвращает собственный мир или глобальный (`src/engine/sceneModule/scene.cpp:L111-L113`). Единственное место, где в `Scene` передаётся не-null `World`, - кэш loading scene (`sceneLoading.cpp:L221` передаёт `context.world.get()`, а он заполнен только в `cacheLoadingScene`, `:L394`).

**Симуляция сцены.** Физические миры, настройки разрушения и системы сцены принадлежат `SceneSimulation`, а не `Scene`: фабрики физики задаются через `setPhysicsFactories` до создания физического мира, иначе `logic_error` (`src/engine/coreModule/ecs/sceneSimulationHost.cpp:L208-L220`), мир создаётся лениво (`:L222-L228`, `:L253-L259`). **Типизированные настройки симуляции** читаются при загрузке: `SceneManager::makeSimulation` берёт ключ `Destruction` документа через `DATA::readDescriptor<DESTRUCTION::RuntimeSettings>` (`src/engine/sceneModule/sceneManager.cpp:L36-L45`; поля и значения по умолчанию - `src/engine/destructionModule/destructionRuntimeSettings.h:L8-L33`), валидирует их (`sceneSimulationHost.cpp:L89-L92`) и записывает обратно в `serializeScene` (`sceneManager.cpp:L118-L130`). Без `SceneSimulation` (`mSimulation == nullptr`) физические методы бросают `logic_error` (`scene.cpp:L60-L65`).

**Фазы.** `Scene::simulateFixedStep` вызывает `fixedUpdate` и фазу `FixedUpdate`, затем при наличии симуляции выполняет включённые шаги 3D и 2D и завершает `finishFixedUpdate`. В `simulateFrame` после `Update` и `update` предусмотрена фаза `Present`, затем `lateUpdate` и `LateUpdate` (`src/engine/sceneModule/scene.cpp:L249-L279`).

В обычном кадре \(\alpha=acc/fixedDt\). При ручном шаге \(\alpha=1\), чтобы сразу показать результат (`src/engine/coreModule/core/app.cpp:L361-L365`). В сборке с 3D-физикой метод с историческим именем `presentDestructibles` запускает общую фазу `Present`. В сборке только с 2D она запускается прямо из `simulateFrame` (`src/engine/sceneModule/scene.cpp:L108-L112`, `src/engine/sceneModule/scene.cpp:L264-L278`). На неё подписываются `Physics3D.Present`, `Destruction.Present` и `Physics2D.Present` в зависимости от сборки (`src/engine/coreModule/ecs/sceneSimulationHost.cpp:L229-L243`).

**Пространственный индекс.** `Scene::SpatialIndex` и BVH из `Scene` **удалены**. BVH только для `ModelRenderer` теперь строит `SceneRenderData::SpatialIndex` (`src/engine/renderModule/sceneRenderData.cpp:L70-L75`) и подписывается на `Scene::componentChanges()` (`:L156-L174`); `Scene` лишь ретранслирует события компонентов объектов (`scene.cpp:L300-L319`). Видимость и отбор - тема рендера.

**Два способа создания объекта.** `createDeferredObject` создаёт «оболочку» без компонентов и с `IsActive = false` (`scene.cpp:L334-L339`): её использует загрузчик, чтобы сначала создать все объекты, потом добавить компоненты, потом связать родителей. Обычные `createObject(...)` создают объект сразу (`:L257-L298`); вставка идёт через `insertObject` под структурной резервацией (`:L530-L536`).

**GUI.** Сервисы GUI сцены переехали в `guiModule` (`src/engine/guiModule/`); в `Scene` остался неиспользуемый вектор `guiObjs` (`scene.h:L110`, ссылок на него в `src/` нет).

### 3.2 SceneManager

Поля `SceneManager` (`src/engine/sceneModule/sceneManager.h:L76-L107`) складываются в три независимые «полосы» операций:

| Полоса | Поля | Запуск |
|---|---|---|
| Переход сцены | `mActiveLoad`, `mQueuedLoad`, `mTransitionTask`, `mBuild`, `mTransitionState` | `loadFromFileAsync` |
| Кэш loading scene | `mCacheLoad`, `mCacheTask`, `mCacheBuild`, `mLoadingCache` | `prepareLoadingScene` |
| Префаб в живую сцену | `mPrefabLoad`, `mPrefabTask` | `instantiatePrefabAsync` |

Одновременно допустимы не все комбинации: `startQueuedLoad` не стартует, пока идёт префаб-загрузка или предыдущий переход (`src/engine/sceneModule/sceneLoading.cpp:L72-L75`), а `instantiatePrefabAsync` бросает `logic_error`, если `isEditingLocked()` (`:L462-L465`).

## 4. Потоки данных и последовательности вызовов

### 4.1 State machine перехода

```mermaid
stateDiagram-v2
    [*] --> Idle
    Idle --> ShowingLoadingScene: startQueuedLoad
    ShowingLoadingScene --> Preparing: кадр с loading scene показан
    Preparing --> Unloading: ресурсы подготовлены
    Unloading --> Loading: старая сцена удалена
    Loading --> Activating: объекты созданы, scene = new
    Activating --> HidingLoadingScene: activateLoaded всех объектов
    HidingLoadingScene --> Idle: NextFrame, sceneLoadEvent
    Preparing --> CleaningUp: отмена или ошибка
    Loading --> CleaningUp: отмена или ошибка
    Activating --> CleaningUp: отмена или ошибка
    CleaningUp --> Idle: есть текущая сцена
    CleaningUp --> Failed: сцены нет
    Failed --> ShowingLoadingScene: новая загрузка
```

Каждый переход - присваивание `mTransitionState`: `ShowingLoadingScene` (`src/engine/sceneModule/sceneLoading.cpp:L81`), `Preparing` (`:L277`), `Unloading` (`:L209`), `Loading` (`:L217`), `Activating` (`:L281`), `HidingLoadingScene` (`:L305`), `CleaningUp` (`:L319`), итог `Idle` или `Failed` (`:L341`, `:L359`). `Unloading`/`Loading` выставляются только для обычной сборки: для loading scene (`lightweight = true`) блок пропускается (`:L208`).

### 4.2 Асинхронная загрузка

```mermaid
sequenceDiagram
    autonumber
    participant C as Вызывающий код
    participant M as SceneManager
    participant S as Scheduler
    participant T as transition()
    participant B as buildScene()
    participant A as App (postUpdate)

    C->>M: loadFromFileAsync(path)
    M->>M: отмена prefab/active/queued, mQueuedLoad = state
    M->>S: start(transition(state)), mLoadingFramePresented = false
    S->>T: resume (следующий tick)
    loop пока кадр не показан
        T->>T: co_await NextFrame()
    end
    A->>M: notifyPresented() - в конце кадра
    T->>B: co_await buildScene(...)
    B->>B: чтение файла, раскрытие префабов, подготовка ресурсов
    B->>B: удаление старой сцены, создание объектов
    B-->>T: сцена собрана
    T->>T: m_currentScene = new, activateLoaded по объектам
    T->>T: NextFrame, state = Idle
    T->>M: sceneLoadEvent.run()
```

**Старт.** `loadFromFileAsync` создаёт `SceneLoadState`, отменяет префаб-загрузку, активную загрузку и ранее поставленную в очередь, и кладёт новую в `mQueuedLoad` (`src/engine/sceneModule/sceneLoading.cpp:L54-L70`). Очередь глубиной в один элемент: более новый запрос вытесняет предыдущий, а предыдущий получает статус `Cancelled` (`:L63-L66`). `startQueuedLoad` вызывается из `loadFromFileAsync` и из `SceneManager::update()` каждый кадр (`src/engine/sceneModule/sceneManager.cpp:L47-L48`, `src/engine/coreModule/core/app.cpp:L328`); он стартует корутину на глобальном планировщике:

```cpp
// src/engine/sceneModule/sceneLoading.cpp:L81-L83
	mTransitionState = SceneTransitionState::ShowingLoadingScene;
	mLoadingFramePresented = false;
	mTransitionTask = ServiceManager::Get<Scheduler>().start(transition(mActiveLoad), "Scene: " + mActiveLoad->path);
```

**Ожидание loading frame.** Первое, что делает `transition`, - ждёт, пока приложение покажет хотя бы один кадр с загрузочной сценой:

```cpp
// src/engine/sceneModule/sceneLoading.cpp:L272-L279
		while (!mLoadingFramePresented) {
			state->control->check();
			co_await NextFrame();
		}
		state->control->check();
		mTransitionState = SceneTransitionState::Preparing;
		mBuild = std::make_unique<LoadContext>();
		co_await buildScene(*mBuild, state, false);
```

Флаг выставляет `App::postUpdate` через `notifyPresented()` (`src/engine/coreModule/core/app.cpp:L360`) - безусловно в конце **каждого** кадра, а `startQueuedLoad` сбрасывает его перед стартом. До тяжёлой работы проходит один полноценный кадр.

**`buildScene`** (`src/engine/sceneModule/sceneLoading.cpp:L114-L264`) выполняет шаги по порядку, обновляя `state->phase` и `state->progress`:

| Шаг | Фаза (`state->phase`) | Строки | Что происходит |
|---|---|---|---|
| 1 | `Reading` | `:L116-L126` | `getFile`, `co_await file->readAllTask`, `json::parse`, `ReadRenderPipeline`, `makeSimulation(&json)` |
| 2 | `Reading prefab dependencies`, `Expanding prefabs` | `:L127-L144` | `PreloadPrefabs` читает префабы с зависимостями (`:L20-L47`), `Resolver::Expand` каждой записи `Objects`, `DOCUMENT::Validate` |
| 3 | `Preparing descriptors` | `:L145-L194` | `ReadSceneObjectDescriptor` (типизированный разбор компонентов), проверка `Id > 0` и уникальности, `TransformComponent`, итеративная проверка циклов родителей |
| 4 | `Loading resources` | `:L195-L207` | для каждого компонента `co_await record.prepare(...)`: подготовитель держит strong-ссылки на ресурсы в `context.resources` |
| 5 | `Unloading old scene` | `:L208-L218` | `clearScene(старая)`, `sceneUnloadEvent` (только не-lightweight) |
| 6 | `Creating objects` | `:L220-L236` | `new Scene(world, simulation)`, `createDeferredObject` по дескрипторам, затем `AddSceneComponent` |
| 7 | `Resolving references` | `:L237-L244` | `setParent` по `ParentId` |
| 8 | `Finalizing` | `:L245-L263` | `postLoadObject`, `FoliageComponent::bind`, `setPendingActive`, `isSceneReady = true`, `progress = .9` |

Ключевой приём - **двухфазная загрузка**: сначала асинхронно подготовить (и удержать в `resources`) все ресурсы, и только потом - уже без ожиданий ввода-вывода - создавать объекты. Поэтому шаг 6 не блокируется на диске.

!!! abstract "Теория"
    Идея «сначала собрать всё в стороне, потом атомарно подменить» - это *double buffering* на уровне сцены; в играх её же называют *background level streaming* с последующим swap (см. Jason Gregory, *Game Engine Architecture*, раздел о resource management и streaming).

**Бюджет.** Почти каждая итерация цикла в `buildScene` заканчивается `co_await YieldIfBudgetExceeded()` (например, `:L138`, `:L165`, `:L187`, `:L206`, `:L226`, `:L233`, `:L243`, `:L249`). Этот awaitable отдаёт управление планировщику только когда бюджет кадра (по умолчанию 2 мс) исчерпан (см. [корутины](coroutines.md), раздел 4.2). Благодаря этому сборка сцены из тысяч объектов растягивается на много кадров, а loading scene продолжает анимироваться.

**Переход и активация.** После `buildScene` корутина `transition` под `Activating` подменяет `m_currentScene` (`:L283`), выставляет `committed = true` и вызывает `activateLoaded()` у каждого объекта с точками возврата бюджета (`:L285-L294`). `Object::activateLoaded` снимает `mDeferred`, вызывает `onAwake` всех компонентов и, если объект активен, `onEnable` и `onStart` (`src/engine/coreModule/ecs/object.cpp:L137-L153`). Затем освобождаются `resources` и `descriptors` (по одному элементу за шаг, `sceneLoading.cpp:L295-L302`), останавливаются задачи loading scene, после ещё одного `NextFrame` переход завершается: `sceneLoadEvent.run()` и `surrentSceneSourcePathChangedEvent.run(...)` (`:L354-L365`).

### 4.3 Отмена и очистка

`SceneLoadState::cancel()` ставит `control->cancelled = true` и вызывает `cancelResource` - замыкание, которое `HoldResource` оставляет на время ожидания ресурса (`src/engine/sceneModule/sceneLoading.h:L19-L25`, `src/engine/coreModule/core/sceneResourcePreparation.cpp:L35-L47`). Дальше любой `state->control->check()` бросает `ResourceLoadCancelled`.

`transition` перехватывает три класса исключений (`src/engine/sceneModule/sceneLoading.cpp:L311-L317`): отмена, `std::exception` (сообщение в `state->error`), всё остальное. Затем ветка `CleaningUp` (`:L318-L353`):

1. `clearScene` для недостроенной сцены (`mBuild->scene`);
2. если сцена уже подменена (`committed`) - `clearScene` и для `m_currentScene`, она сбрасывается;
3. освобождение `resources` и `descriptors` с точками возврата;
4. итоговый статус `Cancelled` или `Failed`; состояние `Idle`, если текущая сцена осталась, иначе `Failed` (`:L340-L341`).

`clearScene` разрывает родительские связи **до** удаления объектов, чтобы удаление корня не уничтожало иерархию рекурсивно за один шаг:

```cpp
// src/engine/sceneModule/sceneLoading.cpp:L99-L112
Task<> SceneManager::clearScene(Scene& scene) {
	scene.cancelTasks();
	scene.isSceneReady = false;
	// Break owning parent->child edges before popping objects, so destroying a
	// root does not recursively delete an entire hierarchy in a single step.
	for (auto& object : scene.getObjects()) {
		object->detachFromParent();
		co_await YieldIfBudgetExceeded();
	}
	while (!scene.getObjects().empty()) {
		scene.removeLastObject();
		co_await YieldIfBudgetExceeded();
	}
}
```

!!! warning "Не подтверждено"
    Если ошибка случится на шаге 5-8 (старая сцена удалена, новая не подменена), сцены не остаётся вовсе и состояние становится `Failed` (`src/engine/sceneModule/sceneLoading.cpp:L209-L216`, `:L341`). Как приложение ведёт себя дальше, кроме того что `isTransitioning()` остаётся истинным (`src/engine/sceneModule/sceneManager.h:L46-L48`) и `simulate` ложно (`src/engine/coreModule/core/app.cpp:L204`), не прослежено.

### 4.4 Loading scene со своим World

`prepareLoadingScene(path)` (`src/engine/sceneModule/sceneLoading.cpp:L368-L383`) запускает корутину `cacheLoadingScene` (`:L389-L433`). Она создаёт **отдельный** `ECS::World(ArchetypeLayout::PerColumn, mLoadingSceneBatchExecutor)` (исполнитель батчей передаёт `Core` через `setLoadingSceneBatchExecutor`, `src/engine/coreModule/core/core.cpp:L354`), применяет к нему `ComponentCatalog::applyStorage`, вызывает **warmup**, зарегистрированный при старте (`setLoadingSceneWarmup`), строит сцену через тот же `buildScene` в режиме `lightweight` и сразу активирует объекты. Warmup удерживает четыре материала `gui.mat`, `text.mat`, `vector.mat`, `sdfText.mat` по пути `/materials/render/portable/` (`src/engine/coreModule/core/sceneResourcePreparation.cpp:L196-L207`). В `buildScene` lightweight-режим отвергает любой компонент без флага `record.lightweight` (`sceneLoading.cpp:L157-L159`): загрузочный экран может содержать только камеру и лёгкие GUI-компоненты.

Пока идёт переход, `getPresentedScene()` возвращает сцену из кэша (`:L86-L91`), а `App::update` вместо основной симуляции вызывает `updateLoadingScene`, которая выполняет `update` и `lateUpdate` загрузочной сцены (`:L92-L97`, `src/engine/coreModule/core/app.cpp:L255-L257`). Системы в этот мир не регистрируются (у `Scene` loading scene нет `SceneSimulation`, а `Scene::update` без симуляции запускает только фазу `ObjectUpdate`, `scene.cpp:L230-L238`), поэтому работает лишь `Object::onUpdate` по объектам.

!!! info "Вывод"
    Отдельный `World` нужен, чтобы загрузочная сцена оставалась живой и рисуемой, пока идёт массовое создание и удаление сущностей в основном мире. Цена - ограничение `lightweight` и дублирование хранилищ компонентов.

### 4.5 Синхронная загрузка, сохранение, префабы

- `loadFromFile` (`src/engine/sceneModule/sceneManager.cpp:L87-L112`): бросает, если идёт префаб-загрузка или переход; читает JSON и префабы синхронно, `DOCUMENT::Expand`, **типизированно разбирает все дескрипторы до замены сцены** (`ReadSceneObjectDescriptors`), выставляет `Idle`, пересоздаёт `Scene` с новой симуляцией и вызывает `appendDocument`.
- `saveToFile` (`:L132-L137`): запрещён при `isEditingLocked()`; `serializeScene` = `DOCUMENT::Compact(serializeObjects(), prefabInstances)` плюс ключи `RenderPipeline` и `Destruction` (`:L118-L130`); запись атомарная, `writeTextAtomic`. `serializeObjects` обходит иерархию итеративно и пишет объект через `WriteSceneObject` (`scene.cpp:L363-L388`).
- `createPrefab(rootId, path)` (`:L139-L206`): обходит поддерево, запрещает экспорт частично выбранного экземпляра, вызывает `MakePrefab`, записывает файл и регистрирует экземпляр в сцене.
- `instantiatePrefabAsync(path, parentId)` (`src/engine/sceneModule/sceneLoading.cpp:L462-L597`): отдельная корутина с тем же приёмом «подготовка ресурсов - потом создание», но в уже живую сцену; при отмене откатывает созданные объекты (`:L578-L587`).

## 5. Жизненный цикл ключевых объектов

**`Scene`.** Создаётся внутри `buildScene` (`src/engine/sceneModule/sceneLoading.cpp:L221`) либо напрямую (`src/engine/sceneModule/sceneManager.cpp:L67`, `:L75`, `:L107`). Деструктор останавливает корутинный scope и вызывает `dispose()` у каждого объекта (`scene.cpp:L134-L140`).

**Объект при загрузке.** `createDeferredObject` (оболочка, `mDeferred`) -> `AddSceneComponent` -> `setParent` -> `postLoadObject` -> `setPendingActive` -> `activateLoaded` (`onAwake`, `onEnable`, `onStart`). К моменту `onAwake` любого объекта все его соседи и родители уже существуют.

**`SceneLoadState`.** `Queued` -> `Running` (`transition`, `:L268`) -> `Completed` / `Cancelled` / `Failed`. Опрашивается через `SceneLoadHandle`: `done()`, `status()`, `progress()`, `phase()`, `error()`, `resultRootId()` (`src/engine/sceneModule/sceneLoading.h:L27-L60`). Прогресс - эвристика: `0.1` после чтения, до `0.5` после подготовки ресурсов, до `0.75` после создания компонентов, `0.9` по завершении сборки, `1.0` по завершении (`sceneLoading.cpp:L196`, `:L205`, `:L235`, `:L263`, `:L357`).

**Завершение.** `~Core` вызывает `sceneManager->shutdownLoading()` до остановки планировщика: отменяет все три полосы, сбрасывает `mBuild`, `mCacheBuild`, `mLoadingCache` (`src/engine/sceneModule/sceneLoading.cpp:L435-L460`, `src/engine/coreModule/core/core.cpp:L492-L498`).

## 6. Практические примеры

### 6.1 Асинхронная загрузка и опрос прогресса

Начальная сцена запускается из `RunApplication`:

```cpp
// src/engine/coreModule/core/application.cpp:L141-L145
		App application(startup, options.scene);
		if (!options.loadingScene.empty()) {
			application.getCore()->sceneManager->prepareLoadingScene(options.loadingScene);
		}
		auto initialSceneLoad = application.getCore()->sceneManager->loadFromFileAsync(options.scene);
```

Возвращённый `SceneLoadHandle` здесь дальше не используется; код, которому нужен прогресс, держит его и опрашивает: `handle.done()`, `handle.progress()`, `handle.phase()`.

### 6.2 Формат сцены (реальный ассет)

Минимальная реальная сцена по умолчанию - `assets/engine/scenes/scene.json` (201 строка; каталог `assets/engine` отслеживается git, тяжёлые демо-паки - нет). Корень содержит `RenderPipeline` и `Objects` (`assets/engine/scenes/scene.json:L2-L3`). Компоненты объекта `Camera` (`:L7-L41`):

```json
        {
          "CameraComponentType": "class IKIGAI::ECS::CameraComponent",
          "Far": 1000.0,
          "Fov": 60.0,
          "Near": 0.1,
          "Mode": "PERSPECTIVE"
        },
        {
          "AudioListenerComponentType": "class IKIGAI::ECS::AudioListenerComponent"
        }
```

Правила формата, подтверждённые кодом:

- Корень: `Objects` (обязателен, `json.at("Objects")`, `src/engine/sceneModule/sceneLoading.cpp:L126`), необязательные `RenderPipeline` (строка, `src/engine/sceneModule/sceneDocument.cpp:L555-L567`) и `Destruction` (настройки разрушения, `sceneManager.cpp:L36-L45`). Пример с `RenderPipeline`: `assets/engine/scenes/surface-garden.json:L429`.
- Объект - `SceneObjectDocument`: `Name`, `Id`, `ParentId` (по умолчанию `-1`), `IsActive` и `IsVisible` (по умолчанию `true`), `Tag`, массив `Components` (`src/engine/sceneModule/sceneObjectDescriptor.h:L10-L21`).
- Каждый компонент - объект с ключом-типом `<Имя>Type`, значение - полное имя класса. Строго один `TransformComponent` на объект (`sceneLoading.cpp:L153-L163`, `src/engine/sceneModule/sceneDocument.h:L138-L208`).
- `Id` - положительное целое, уникальное в сцене; порядок объектов на родителей не влияет, цикл или отсутствующий родитель - ошибка (`sceneLoading.cpp:L150-L152`, `:L167-L194`).

### 6.3 Формат префаба (схема по коду, не реальный ассет)

Файлов `*.prefab.json` в `assets/` и `assets_packs/` на этом коммите нет, поэтому ниже - **схема, собранная из правил** `MakePrefab` и `Resolver`, а не копия ассета. Расширение обязательно `.prefab.json`, путь - VFS, без `..` и `:` (`src/engine/sceneModule/sceneDocument.h:L38-L66`).

```json
// схема: sceneDocument.cpp (MakePrefab, Resolver::expandPrefab)
// файл /prefabs/door.prefab.json
{ "PrefabVersion": 2, "RootId": 1,
  "Objects": [ { "Id": 1, "ParentId": -1, "Name": "Door", "Components": [ ... ] },
               { "Id": 2, "ParentId": 1,  "Name": "Handle", "Components": [ ... ] } ] }

// запись в сцене (объекты префаба в сцене получают Id 40 и 41)
{ "Prefab": "/prefabs/door.prefab.json", "Id": 40, "ParentId": -1,
  "IdMap": { "1": 40, "2": 41 },
  "Overrides": { "1": { "Transform": { "LocalPosition": { "X": 3, "Y": 0, "Z": 0 } } } } }
```

Смысл полей: локальные `Id` внутри префаба нумеруются с 1; `IdMap` отображает локальный Id на Id в сцене; `Overrides` - патч по локальному Id, допускающий `Name/Tag`, `IsActive/IsVisible`, `Transform` (`LocalPosition/Rotation/Scale`, поля `X/Y/Z`) и `Components` (замена полей существующего компонента) (`src/engine/sceneModule/sceneDocument.cpp:L120-L160`). Вложенные префабы - только `PrefabVersion` 2, запись содержит `NestedInstances` (`:L107-L116`, `:L220-L260`). Версия по умолчанию при создании префаба - 2 (`:L46`).

## 7. Конфигурация

- CLI: `--scene` (по умолчанию `scenes/scene.json`), `--loading-scene` (`src/engine/coreModule/core/application.h:L9`, `src/engine/coreModule/core/application.cpp:L26-L27`).
- Бюджет корутин, на которых идёт загрузка: `SchedulerConfig` (2 мс и 1024 возобновления за кадр по умолчанию, `src/engine/coroutineModule/scheduler.h:L12-L15`); из других мест он не меняется.
- Профилирование загрузки: `--profile-loading` включает `Config::PROFILE_LOADING` (`src/engine/coreModule/core/application.cpp:L51`, `:L80`), значение передаётся в `SceneManager` при создании (`core.cpp:L301-L302`), и `LoadTimer` печатает `LOAD_TIMING stage=scene-build` и `scene-transition` (`src/engine/sceneModule/sceneLoading.cpp:L115`, `:L267`).
- Физика сцены создаётся лениво фабриками из `PhysicsFactories`; сменить фабрики можно, только пока физический мир не создан (`src/engine/coreModule/ecs/sceneSimulationHost.cpp:L208-L220`). Фабрики для новых сцен задаёт `setPhysicsFactoriesForNewScenes` (`src/engine/sceneModule/sceneManager.h:L20-L22`).

## 8. Ограничения и типичные ошибки

- **Поиск объектов линеен.** `findObjectByID/Name/Tag` - `find_if` по вектору (`src/engine/sceneModule/scene.cpp:L557-L591`); `getObjectIndex` и `destroyObject` быстрые (`:L544-L555`, `:L617-L623`).
- **Сохранение префаба с изменённой структурой запрещено.** `BuildOverrides` бросает ошибку при неподдержанной правке экземпляра («unpack prefab before saving», `src/engine/sceneModule/sceneDocument.cpp:L471`); нужно сначала `unpackPrefab` (`scene.cpp:L403-L405`). Добавлять детей к экземпляру тоже нельзя (`sceneLoading.cpp:L485-L487`).
- **Синхронный unload при активной операции бросает** `logic_error` (`src/engine/sceneModule/sceneManager.cpp:L208-L211`); `loadFromFile` - тоже (`:L87-L89`).
- **Состояние `Failed` липкое.** Пока не начнётся новая загрузка, `isTransitioning()` истинно (`sceneManager.h:L46-L48`); синхронный `loadFromFile` сбрасывает его в `Idle` (`sceneManager.cpp:L104`).
- **`setCurrentSceneSourcePath` формирует `Scenes/<name>.xml`** (`sceneManager.cpp:L230-L232`), тогда как реальные сцены - JSON.
- **`Scene::onSerialize/onDeserialize` пусты** и закомментированы (`src/engine/sceneModule/scene.h:L86-L101`): сериализация идёт через `serializeObjects` и `Compact`.
- **Порядок колбэков компонентов не определён**, потому что `Object` хранит компоненты в `std::map<type_index, ...>` (`src/engine/coreModule/ecs/object.h:L256`).
- Исправлено с первого черновика: `Scene::lateUpdate` для основной сцены теперь вызывается из `simulateFrame` (`scene.cpp:L226`) - прежнее подозрение снято.

!!! bug "Подозрение"
    `Scene::go()` и `Scene::getIsExecute()` не имеют вызовов в `src/` и `testModule/` (кроме временных проверок в `testModule/build/`, не отслеживаемых git): `isExecute` всегда `false`, и ни одна перегрузка `createObject` не вызывает `onEnable/onStart` для создаваемого объекта (`src/engine/sceneModule/scene.cpp:L142-L171`, `:L260`, `:L277`). Затронуты объекты, созданные кодом уже после загрузки (например, в `loadDefaultScene`, `src/engine/sceneModule/sceneManager.cpp:L73-L85`); объекты из файла активируются через `activateLoaded`. Вердикт отсутствует: вызов мог остаться во внешнем проекте. `go()` теперь дополнительно требует допуска фазы `SceneStart` (`scene.cpp:L146-L148`).

!!! bug "Подозрение"
    `Scene::coroutines()` создаёт `CoroutineScope` лениво (`src/engine/sceneModule/scene.cpp:L117-L122`), но вызовов `.coroutines()` нет ни в `src/`, ни в `testModule/`; единственное, что трогает scope, - `cancelTasks()`, которое его сбрасывает (`:L123-L125`). Механизм «задачи живут и умирают со сценой» есть, а пользователей у него нет.

!!! warning "Не подтверждено"
    Не проверялось: поведение `FoliageComponent::bind` и отбор по BVH (рендер); совпадение авторских заметок `docs/scene-loading.md` и `docs/prefabs.md` с кодом - файлов в рабочей копии нет.

## 9. Связанные уроки курса

- [Корутины и кооперативная многозадачность](../../course/c1-architecture/coroutines.md) - на чём построена загрузка.
- [Игровой цикл](../../course/c1-architecture/game-loop.md) - место `SceneManager::update` и `notifyPresented` в кадре.
- Страницы движка: [корутины](coroutines.md), [жизненный цикл приложения](app-lifecycle.md), [ECS](ecs.md), [объекты и компоненты](objects-components.md).
