---
title: Карта архитектуры
description: Подсистемы IkigaiEngine, их ответственности, зависимости и путь кадра
verified_at: 8759b97a
---

# Карта архитектуры IkigaiEngine

!!! info "Как читать эту страницу"
    Состав модулей и разделы о новых возможностях обновлены по рабочему дереву `ebeca4c9`. Базовая схема зависимостей относится к ревизии из `verified_at`. Для конкретной сборки сверяйте опции и манифесты модулей.

    - **Факт** — подтверждено чтением кода, указан `файл:строки`.
    - **Вывод** — следствие из нескольких фактов, помечено явно.
    - Подозрительные места собраны отдельно: [реестр подозрений](../engine/reference/suspected-defects.md).

## 1. Масштаб

Подсчёт для рабочего дерева `ebeca4c9` от 26 декабря 2026. Для каждого каталога в `src/engine/` учтены файлы `.h`, `.hpp`, `.cpp`, `.mm`, `.c` и `.inl`, включая пустые строки. Исключены `generated` и `graphify-out`. Локальные файлы входят в подсчёт.

| Модуль | Файлов | Строк | Роль |
|---|---:|---:|---|
| `renderModule` | 357 | 76 553 | рендер, бэкенды, render graph и virtual geometry |
| `editorModule` | 219 | 70 722 | инспектор, история, редакторы ресурсов, API редактора и MCP |
| `coreModule` | 363 | 49 512 | Core, App, ECS-компоненты и системы, привязки скриптов |
| `utilsModule` | 85 | 17 682 | сервис-локатор, сериализация, контейнеры, память, spatial, выражения, лог, время |
| `resourceModule` | 89 | 13 149 | VFS, загрузчики, async-запросы, hot reload, content releases, content packs |
| `physicsModule` | 28 | 6 219 | 3D-физика, транспорт, ограничения, мягкие тела и жидкости |
| `skeletalModule` | 40 | 5 490 | скелет, позы, IK и поиск движения |
| `windowModule` | 26 | 5 424 | окна, OpenXR, действия ввода и тактильная обратная связь |
| `ecsModule` | 27 | 4 943 | `World`, `ComponentManager`, `SystemManager`, батчи систем |
| `sceneModule` | 20 | 4 839 | `Scene`, `SceneManager`, асинхронная загрузка, префабы |
| `guiModule` | 27 | 3 936 | GUI-системы (layout, input, widgets, animation, field), `SpriteBatcher` |
| `mathModule` | 9 | 3 839 | векторы, матрицы (row-major хранение), кватернионы, кривые |
| `destructionModule` | 21 | 3 676 | разрушение: plane slicing, concave decomposition, support anchors |
| `aiModule` | 22 | 2 904 | деревья поведения и навигационные запросы |
| `networkModule` | 21 | 2 599 | `NetworkRuntime` (Asio), HTTP, `DownloadManager` |
| `virtualGeometryModule` | 14 | 2 385 | формат `.vmesh` (`format/`), CPU-иерархия/residency/выбор (`runtime/`); GPU-рантайм живёт в `renderModule/virtualGeometry/`, кукер — в `src/tools/vmeshCooker` |
| `taskModule` | 8 | 2 230 | пул потоков, батчи заданий, `TaskSystem` |
| `audioModule` | 16 | 2 065 | SoLoud |
| `collisionModule` | 13 | 1 544 | SAT-узкая фаза, манифолды |
| `surfaceModule` | 16 | 1 500 | поверхностный слой (кисти, карты) |
| `particleModule` | 5 | 1 402 | CPU-частицы |
| `environmentModule` | 16 | 1 388 | атмосфера, облака, погода (данные и настройки) |
| `imguiViewsModule` | 9 | 1 358 | JSON-views на ImGui: `ViewHost`, `ViewStore`, `ViewRenderer` |
| `ragdollModule` | 6 | 1 318 | определение и инстанс рэгдолла |
| `physics2dModule` | 7 | 1 317 | 2D sequential impulses |
| `profilerModule` | 10 | 1 249 | CPU/GPU/memory профайлер |
| `vectorGraphicsModule` | 6 | 1 116 | геометрия путей, SDF-шрифты |
| `scriptModule` | 16 | 1 041 | `LuaRuntime` (sol2) |
| `reflectionModule` | 2 | 922 | `reflection.h` + `reflection_macros.h` (раньше в `utilsModule`) |
| `coroutineModule` | 7 | 842 | планировщик корутин C++20 |
| `physicsCommon` | 6 | 397 | общие типы физики |
| `render2dModule` | 4 | 397 | геометрия 2D и сетка тайлов |
| `captureModule` | 2 | 363 | `ScreenshotService` |
| `traceModule` | 1 | 52 | `trace.h` — макросы `IKIGAI_PROFILE_*` (Tracy при `IKIGAI_ENABLE_TRACY`) |
| `cheatModule` | 2 | 20 | заглушка отладочного рендера |
| **Итого** | **1520** | **294393** | 35 каталогов |

В основном репозитории находятся `assets/engine` и `assets/game`. В рабочей копии подмодуля `assets_packs` найдено 45 файлов `<pack>/pack.json`. Для воспроизводимости сверяйте ревизию подмодуля и отдельную установку архивов через [инструкцию по запуску](../engine/getting-started.md). [Проверка ресурсов](../engine/resources/asset-validation.md) учитывает целевую платформу.

Список модулей — `cmake/ModuleManifests.cmake:L1-L40`. Сборка платформы и точка входа внешней игры выбираются в `CMakeLists.txt:L28-L70`.

## 2. Слои и зависимости

Слои задаёт скрипт проверки включений: он замораживает «вверх идущие» includes, чтобы новых не появлялось
(`utils/build/check_include_layers.py:L14-L31`). Модули, которых нет в его таблице, получают слой 2 по умолчанию.

```mermaid
flowchart TB
    subgraph APP["Приложение"]
        main["src/main.cpp / src/platform/quest"] --> RunApp["RunApplication<br/>application.cpp"]
        RunApp --> App["App::runMainLoop<br/>app.cpp"]
        App --> Core["Core (composition root)<br/>core.cpp"]
    end

    subgraph L5["Слой 5: инструменты"]
        Editor["editorModule<br/>(imguiHelper)"]
    end

    subgraph L4["Слой 4: рендер"]
        Render["renderModule<br/>GameRenderer, render graph, RHI"]
        BK["backends: GL · Vulkan · DX12 · Metal"]
        VGR["renderModule/virtualGeometry"]
        Render --> BK
        Render --> VGR
    end

    subgraph L3["Слой 3: сцены"]
        Scene["sceneModule"]
    end

    subgraph L2["Слой 2: игровая логика и симуляция"]
        CoreM["coreModule<br/>Object, компоненты, системы"]
        ECS["ecsModule"]
        Phys["physicsModule"]
        Skel["skeletalModule"]
        Audio["audioModule"]
        Script["scriptModule"]
        Ragdoll["ragdollModule"]
        Gui["guiModule"]
        Views["imguiViewsModule"]
        Destr["destructionModule"]
        Other["aiModule · particleModule · physics2dModule<br/>environmentModule · surfaceModule · networkModule"]
        Refl["reflectionModule"]
    end

    subgraph L1["Слой 1"]
        Res["resourceModule<br/>VFS, loaders, content"]
        Win["windowModule"]
        Coll["collisionModule"]
    end

    subgraph L0["Слой 0: фундамент"]
        Utils["utilsModule<br/>ServiceManager, serde, memory, spatial"]
        Task["taskModule"]
        Coro["coroutineModule"]
        Math["mathModule"]
        Trace["traceModule<br/>IKIGAI_PROFILE_*"]
        Prof["profilerModule"]
    end

    subgraph ASSETS["Данные"]
        AE["assets/engine + assets/game"]
        AP["assets_packs/&lt;pack&gt;"]
    end

    Core --> CoreM & Render & Scene & Res & Win
    Editor --> CoreM & Render & Scene
    Render --> Res & Utils & CoreM & Math
    Scene --> CoreM & ECS & Res
    CoreM --> ECS & Phys & Skel & Audio & Script & Refl & Gui
    Gui --> CoreM
    Views --> Utils
    Ragdoll --> Skel & Phys
    Destr --> Coll & Phys
    Phys --> Coll --> Math
    ECS --> Utils
    Skel --> Utils
    Res --> Utils & Task & Coro
    Task --> Trace
    Utils --> Math
    Res -. монтирует .-> AE & AP
```

**Факты, определяющие архитектуру:**

- `Core::Core` — единственный composition root: один длинный конструктор задаёт порядок инициализации, деструктор — порядок остановки (`src/engine/coreModule/core/core.cpp:L135-L610`, `src/engine/coreModule/core/core.cpp:L612-L676`). `App` владеет `Core` по значению.
- Сервис-локатор — `UTILS::ServiceManager` со статической `std::map<std::type_index, …>` под мьютексом (`src/engine/utilsModule/serviceManager.h:L13-L42`); `RESOURCES::ServiceManager` — алиас на него. Подсистемы находят друг друга через него.
- Feature-флаги (`USE_EDITOR`, `USE_JSON_VIEWS`, `USE_PHYSICS_3D/2D`, `*_BACKEND`, `OCULUS`, `USE_SDL`) включают и выключают целые части кода, а не только модули (видно в `src/engine/coreModule/core/app.cpp:L231-L273` и `src/engine/sceneModule/scene.cpp:L249-L279`).
- Рендер-пайплайн — **данные**: JSON в `assets/engine/renderPipeline/` и `assets_packs/*/renderPipeline/`, интерпретируется локальным обработчиком `runStage` (`src/engine/renderModule/gameRenderer.cpp:L1389-L1411`).
- Сторонних физических и анимационных библиотек нет: физика, коллизии, разрушение и анимация — собственный код.
- Игровые «окна» двух видов: `imguiViewsModule` (JSON-views на ImGui, `USE_JSON_VIEWS`) и `guiModule` (игровой GUI на ECS-системах: layout, input, widgets, animation).

**Вывод:** фактическая зависимость не строго слоистая. По слоям из скрипта выше есть «вверх идущие» includes,
которые заморожены базой на 34 ребра (`utils/build/include_layers_baseline.txt:L1-L34`): например `resourceModule` включает
`renderModule`, `skeletalModule`, `aiModule`, `audioModule` (загрузчики знают про ресурсы всех подсистем), а `utilsModule` и `windowModule`
ссылаются на `coreModule`/`resourceModule`. Диаграмма выше показывает *намеченные* слои и прямые рёбра, а не полный граф включений.
Новые такие рёбра проверка не пропустит.

## 3. Кадр: путь выполнения

`App::update` больше не знает порядок симуляции: фазы fixed/update/late вынесены в `Scene`
(`beginSimulationFrame`, `simulateFixedStep`, `simulateFrame`), а порядок систем внутри фазы задаёт расписание `SystemManager`
(18 фаз, `src/engine/ecsModule/systemManager.h:L28-L48`; регистрация систем сцены — `src/engine/coreModule/ecs/sceneSimulationHost.cpp:L117-L200`).

```mermaid
sequenceDiagram
    autonumber
    participant Loop as App::runMainLoop
    participant Win as Window / InputManager
    participant Coro as Coroutine Scheduler
    participant Drv as Renderer / Driver
    participant Upd as App::update
    participant Scene as Scene (SystemManager)
    participant GR as GameRenderer

    Loop->>Loop: isRunning(), network->poll()
    Loop->>Win: Timer::update, window->pollEvent
    Loop->>Coro: tick(gameDt, unscaledDt)
    Loop->>Drv: render->pollPresent()
    Loop->>Win: preUpdate: ImGui newFrame, ViewHost, редактор
    Loop->>Upd: update(frameDt)
    Upd->>Scene: beginSimulationFrame (BeginFrame)
    loop accumulator ≥ fixedDt, до 8 шагов
        Upd->>Scene: simulateFixedStep: ObjectFixedUpdate, FixedUpdate
        Upd->>Scene: Physics3D (Destruction, Ragdoll, Physics3D.Step), Physics2D
        Upd->>Scene: FinishFixedUpdate (BT, Character, StateGraph, Ragdoll)
    end
    Upd->>Win: InputManager::beginInputFrame, InputActions::resolve
    Upd->>Scene: simulateFrame: Update, ObjectUpdate, Present(α), LateUpdate
    Upd->>Drv: ImGui endFrame, render->beginFrame
    Upd->>GR: renderScene
    Upd->>Drv: submitAsync + RenderTransformStaging (не OpenGL)
    Upd->>Scene: commitRenderTransforms, SceneManager::update
    Loop->>Drv: postUpdate: window->draw, submit (GL), notifyPresented
    Loop->>Win: InputManager::endFrame
```

Внешний кадр, подготовка, симуляция и показ находятся в `src/engine/coreModule/core/app.cpp:L162-L224`, `src/engine/coreModule/core/app.cpp:L231-L273`, `src/engine/coreModule/core/app.cpp:L274-L470` и `src/engine/coreModule/core/app.cpp:L472-L508`. Путь выше относится к обычному игровому кадру на desktop. На паузе запрос Step даёт один такт, фаза Present получает долю 1. Обычный кадр допускает до восьми шагов, лишние целые шаги отбрасываются (`src/engine/coreModule/core/app.cpp:L294-L334`, `src/engine/coreModule/core/app.cpp:L361-L368`).
Подробный разбор — [жизненный цикл](../engine/core/app-lifecycle.md), [сцены](../engine/core/scenes.md).

## 4. Подсистемы

Каждая строка ведёт на страницу раздела; точки входа сверены с кодом.

### 4.1 Ядро выполнения

| Подсистема | Ответственность | Ключевые типы / точки входа |
|---|---|---|
| [Жизненный цикл](../engine/core/app-lifecycle.md) | CLI, создание `Core`, main loop, shutdown | `RunApplication` (`src/engine/coreModule/core/application.cpp:L108-L156`), `App::runMainLoop`, `Core` |
| [ECS-ядро](../engine/core/ecs.md) | хранилища (archetype + sparse), системы, батчи по доступу, command buffer | `World` (`src/engine/ecsModule/world.h:L14-L33`), `ComponentManager` (`src/engine/ecsModule/componentManager.h:L97`), `SystemManager` (`src/engine/ecsModule/systemManager.h:L154`), `buildSystemBatches` (`src/engine/ecsModule/systemAccessConflict.h:L33`) |
| [Объекты и компоненты](../engine/core/objects-components.md) | `Object` поверх entity, самоописание компонентов | `ECS::Object` (`src/engine/coreModule/ecs/object.h:L23-L260`), `ComponentCatalog::enroll<T>` (`src/engine/coreModule/ecs/componentCatalog.h:L63`) |
| [Сцены](../engine/core/scenes.md) | сцена, async-переходы, префабы, интеграция симуляции | `Scene` (`src/engine/sceneModule/scene.h:L19`), `SceneManager` (`src/engine/sceneModule/sceneManager.h:L13`), `EngineSceneSimulation` (`src/engine/coreModule/ecs/sceneSimulationHost.cpp:L117-L200`) |
| [Корутины](../engine/core/coroutines.md) | кооперативный планировщик с бюджетом кадра 2 мс | `COROUTINE::Task<T>` (`src/engine/coroutineModule/task.h:L67`), `Scheduler` (`src/engine/coroutineModule/scheduler.h:L38`) |
| [Task system](../engine/core/tasks.md) | пул потоков, батчи заданий, `parallelFor` | `TaskSystem` (`src/engine/taskModule/taskSystem.h:L23`), `ThreadPoolExecutor` (`src/engine/taskModule/task.h:L210`) |
| [Окно и ввод](../engine/core/input.md) | SDL3/OpenXR, action maps, жесты | `Window`, `InputManager` (`src/engine/windowModule/inputManager/inputManager.h:L304`), `InputActions` (`src/engine/windowModule/inputManager/inputActions.h:L196`) |

!!! info "Вывод"
    Хотя ECS поддерживает archetype-хранение, `ComponentCatalog::enroll` по умолчанию регистрирует компоненты как `Sparse`
    (`src/engine/coreModule/ecs/componentCatalog.h:L46`, `:L63`). Archetype-путь явно включают только в примере
    `src/ecsDemo/example.cpp:L17-L18`.

### 4.2 Фундамент

| Подсистема | Ответственность | Ключевые типы |
|---|---|---|
| [Рефлексия](../engine/foundation/reflection.md) | `IKI_*` → `utils/build/IkigaiHeaderTool.py` → `src/engine/generated/*` → `ReflectionManager` | `reflectionModule/reflection.h`, `reflection_macros.h` (`src/engine/reflectionModule/reflection_macros.h:L7-L21`) |
| [Сериализация](../engine/foundation/serialization.md) | serdepp-дескрипторы, строгая проверка формы, `##parent`/`##patch` | `readDescriptor` (`src/engine/utilsModule/serialization/typedDescriptor.h:L10-L18`), `jsonLoader.h` (`src/engine/resourceModule/jsonLoader.h:L24-L84`) |
| [Математика](../engine/foundation/math.md) | `Vector2/3/4`, `Matrix3/4`, `Quaternion`, кривые | `src/engine/mathModule/math.h:L40`, `:L1708`, `:L2350` |
| [Контейнеры и память](../engine/foundation/containers-memory.md) | `FlatMap`, `SmallVector`, `ChunkedVector`, string pool, аллокаторы | `src/engine/utilsModule/containers/`, `utilsModule/memory/` |
| [Выражения и переменные](../engine/foundation/expressions-variables.md) | компилируемый типизированный DSL | `Expression` (`src/engine/utilsModule/expressions/expression.h:L54-L76`) |
| [Spatial](../engine/foundation/spatial.md) | hash grid, BVH, brute force | `ISpatialIndex` (`src/engine/utilsModule/spatial/spatialIndex.h:L7-L17`) |
| [Профилирование](../engine/foundation/profiling.md) | CPU scopes, GPU timestamps, memory ledger; макросы `IKIGAI_PROFILE_*` в `traceModule` | `Profiler` (`src/engine/profilerModule/profiler.h:L11-L55`), `GpuStageProfiler` (`src/engine/renderModule/diagnostics/gpuStageProfiler.h:L32-L65`) |

### 4.3 Ресурсы и контент

| Подсистема | Ответственность | Ключевые типы |
|---|---|---|
| [VFS](../engine/resources/vfs.md) | стек монтирований (native/zip/storage), tombstones, generation | `FileSystem` (`src/engine/resourceModule/fileSystem/fileSystem.h:L95-L156`), `MountLooseAssets` (`src/engine/resourceModule/contentPacks.h:L21`) |
| [Менеджеры ресурсов](../engine/resources/resource-managers.md) | кэш `weak_ptr`, sync/async загрузка, отмена, hot reload | `ResourceManager<R,C>` (`src/engine/resourceModule/resourceManager.h:L40`), `ResourceRequest` (`src/engine/resourceModule/resourceRequest.h:L33`), `FileWatcher` (`src/engine/resourceModule/fileWatcher.h:L21`) |
| [Content delivery](../engine/resources/content-delivery.md) | content-addressed релизы, активация/откат | `ContentService` (`src/engine/resourceModule/contentService.h:L9-L28`), `DownloadManager` (`src/engine/networkModule/downloadManager.h:L28`) |
| [Подготовка контента](../engine/resources/asset-pipeline.md) | Подмодуль, зависимости, проверка и сборка | `utils/assets/sync_packs.py:L11-L23`, [валидатор](../engine/resources/asset-validation.md) |
| [Шейдерный конвейер](../engine/resources/shader-pipeline.md) | GLSL → SPIR-V → бэкенд (Vulkan / GLSL / HLSL+DXC / MSL), кэш SPIR-V | `CompileGlslToSpirv` (`src/engine/renderModule/backends/interface/shaderInterface.cpp:L543-L651`), `ShaderLoader` (`src/engine/resourceModule/shaderManager.cpp:L246-L266`) |

### 4.4 Рендер

| Подсистема | Ответственность | Ключевые типы |
|---|---|---|
| [Архитектура рендера](../engine/rendering/architecture.md) | `Renderer` пишет пакеты в `RenderCommandBuffer`, executors воспроизводят в драйвер | `Renderer` (`src/engine/renderModule/render.h:L210`), `RenderThread` (`src/engine/renderModule/executors/renderThread.h:L7-L36`), `FrameContext` (`src/engine/renderModule/frame/frameContext.h:L10-L43`) |
| [RHI](../engine/rendering/rhi.md) | state-based API, bindless, GPU-driven, RT | `DriverInterface` (`src/engine/renderModule/backends/interface/driverInterface.h:L104`), `CreateRenderDriver` (`src/engine/renderModule/backends/driverFactory.cpp:L284-L301`) |
| Бэкенды: [Vulkan](../engine/rendering/backend-vulkan.md), [DX12](../engine/rendering/backend-dx12.md), [OpenGL](../engine/rendering/backend-opengl.md), [Metal](../engine/rendering/backend-metal.md) | реализации драйвера | `src/engine/renderModule/backends/{vk,dx12,gl,metal}/` |
| [JSON-пайплайн](../engine/rendering/pipeline-json.md) | textures/framebuffers/stages/light passes; интерпретатор стадий | `RenderGraphPipeline::Descriptor` (`src/engine/renderModule/gameRenderer.h:L361-L399`), локальным обработчиком `runStage` (`src/engine/renderModule/gameRenderer.cpp:L1389-L1411`) |
| [Render graph](../engine/rendering/render-graph.md) | версии ресурсов, сортировка, барьеры, async compute, aliasing | `GRAPH::Compile` (`src/engine/renderModule/renderGraph/renderGraphCompiler.cpp:L36`) |
| [Материалы](../engine/rendering/materials.md), [culling](../engine/rendering/culling.md) | `.mat`/`.shader`, CPU/GPU culling | `materials/`, `gpuScene.cpp`, `frustum.cpp` |
| [Освещение, тени, post](../engine/rendering/lighting-shadows-post.md), [post-processing](../engine/rendering/post-processing.md) | deferred, CSM, post-стадии | `assets_packs/post/`, `assets_packs/shading_shared/` |
| [Окружение](../engine/rendering/environment.md), [поверхность](../engine/rendering/environment-surface.md) | атмосфера, облака, погода, surface-слой | `environmentModule/`, `surfaceModule/`, `assets_packs/{environment,weather,surface}/` |
| GI и RT: [RT](../engine/rendering/gi-raytracing.md), [screen probes / SDF](../engine/rendering/gi-screen-probes-sdf.md) | RT-эффекты, DDGI, screen probes | `renderModule/indirectLighting/`, `assets_packs/{raytracing,screen_probes}/` |
| Virtual geometry: [обзор](../engine/rendering/virtual-geometry.md), [cook и формат](../engine/rendering/virtual-geometry-cook-format.md), [рантайм](../engine/rendering/virtual-geometry-runtime.md), [streaming](../engine/rendering/virtual-geometry-streaming.md) | кластерный LOD, GPU-выбор, страницы | `VirtualGeometryRenderer` (`src/engine/renderModule/virtualGeometry/virtualGeometryRenderer.cpp:L528`), `VirtualMeshLoader` (`src/engine/resourceModule/virtualMeshLoader.cpp:L35-L123`) |
| [Upscaling / frame gen](../engine/rendering/upscaling-framegen.md) | DLSS/FSR | `src/engine/renderModule/backends/frameGeneration.cpp` |
| [Vector graphics и GUI](../engine/rendering/vector-graphics-gui.md) | SDF-текст, пути, спрайты, layout | `VectorRenderer` (`src/engine/renderModule/vectorGraphics/vectorRenderer.h:L33`), `SpriteBatcher` (`src/engine/guiModule/spriteBatcher.h:L23`), `GuiLayoutSystem` (`src/engine/guiModule/guiLayoutSystem.h:L6`) |

### 4.5 Симуляция

| Подсистема | Ответственность | Ключевые типы |
|---|---|---|
| [3D-физика](../engine/simulation/physics3d.md) | substeps, joints, XPBD soft/cloth, PBF-жидкость | `PhysicWorld` (`src/engine/physicsModule/physicWorld.h:L115`), `Settings` (`src/engine/physicsModule/physicWorld.h:L98-L103`) |
| [Коллизии](../engine/simulation/collision.md) | SAT, манифолды | `Shape3D` (`src/engine/collisionModule/collision3d.h:L14`), `DefaultNarrowPhase3D` (`src/engine/collisionModule/collision3d.h:L59`) |
| [2D-физика](../engine/simulation/physics2d.md) | sequential impulses, сон островов | `World` (`src/engine/physics2dModule/physics2d.h:L127`) |
| [Разрушение](../engine/simulation/destruction.md), [concave](../engine/simulation/destruction-concave.md) | slicing, декомпозиция, support anchors | `compileDefinition` (`src/engine/destructionModule/destructibleDefinition.cpp:L48`), `prepareFracture` (`src/engine/destructionModule/fracturePreparation.cpp:L60`) |
| [Анимация](../engine/simulation/animation.md), [state graph](../engine/simulation/animation-graph.md) | сэмплинг, blend spaces, data-driven граф | `Skeleton` (`src/engine/skeletalModule/skeleton.h:L16`), `StateGraphRuntime` (`src/engine/skeletalModule/stateGraphRuntime.h:L34`) |
| [Рэгдолл](../engine/simulation/ragdoll.md) | сегменты и суставы по скелету, блендинг с анимацией | `RagdollDefinition` (`src/engine/ragdollModule/ragdollDefinition.h:L117`), `RagdollInstance` (`src/engine/ragdollModule/ragdollInstance.h:L12`), `RagdollComponent` (`src/engine/coreModule/ecs/components/ragdollComponent.h:L10`) |
| [Частицы](../engine/simulation/particles.md) | CPU-частицы, события | `Runtime<D>` (`src/engine/particleModule/particles.h:L137`) |

### 4.6 Геймплей и инструменты

| Подсистема | Ответственность | Ключевые типы |
|---|---|---|
| [AI](../engine/gameplay/ai.md) | data-driven behavior tree | `BehaviorTreeDescriptor` (`src/engine/aiModule/behaviorTree/behaviorTree.h:L93`), `BehaviorRegistry` (`src/engine/aiModule/behaviorTree/behaviorTree.h:L159`) |
| [Скриптинг](../engine/gameplay/scripting.md) | Lua (sol2) | `LuaRuntime` (`src/engine/scriptModule/luaRuntime.h:L7`), `ScriptInterpreter` (`src/engine/coreModule/scripting/scriptInterpreter.h:L15`) |
| [Аудио](../engine/gameplay/audio.md) | SoLoud | `AudioManagerAL` (`src/engine/audioModule/audioManager.h:L73`) |
| [Сеть](../engine/gameplay/network.md) | транспорт Asio, HTTP, докачка | `NetworkRuntime` (`src/engine/networkModule/networkRuntime.h:L67`) |
| [Редактор](../engine/gameplay/editor.md) | ImGui, undo/redo по рефлексии | `EditorFrontend` (`src/engine/coreModule/core/editorFrontend.h:L4`), `CommandHistory` (`src/engine/editorModule/commandHistory.h:L12`) |
| JSON views | горячо перезагружаемые ImGui-окна | `ViewHost` (`src/engine/imguiViewsModule/viewHost.h:L12`) |
| [Скриншоты](../engine/gameplay/screenshots.md) | захват на render thread, запись PNG | `ScreenshotService` (`src/engine/captureModule/screenshot.h:L21`) |

## 5. Как соединяются новые подсистемы

| Маршрут | Точка входа | Как проверить |
|---|---|---|
| Внешняя игра → `App` → симуляция сцены | [GameModule](../examples/external-game.md) | [Пауза и ручной шаг](../course/c1-architecture/game-loop.md) |
| MCP → команды → история редактора | [Подключение](../engine/gameplay/editor-mcp.md) | [Чтение лампы](../examples/index.md#light) |
| Контроллер → ввод → прогноз позы | [OpenXR](../engine/core/openxr.md) | [Кадр XR](../course/c7-gameplay/xr-frame.md) |
| Траектория → поза → физическое тело | [Motion matching](../course/c6-simulation/motion-matching.md) | [Активный ragdoll](../examples/index.md#ragdoll) |
| Сетка → тайлы → представление сцены | [Карта тайлов](../engine/rendering/tilemap.md) | [Поиск пути](../course/c7-gameplay/navigation.md) |
| Контакт колеса → нагрузка → сцепление | [Модель автомобиля](../engine/simulation/vehicle.md) | [Полигон](../examples/index.md#vehicle) |
| Глубина → кластер → выбор локального света | [Кластерное освещение](../course/c3-shading/clustered-lighting.md) | [Освещение и тени](../engine/rendering/lighting-shadows-post.md) |
| Профиль камеры → замер EV → история | [Автоэкспозиция](../course/c3-shading/auto-exposure.md) | [Смешивание объёмов](../examples/index.md#volumes) |

### Частые заблуждения


| Что ожидаешь | Что в коде |
|---|---|
| «Archetype по умолчанию» | компоненты движка — `Sparse`, archetype только в `src/ecsDemo/example.cpp:L17-L18` (см. раздел 4.1) |
| «Слои модулей соблюдаются» | 34 замороженных «вверх идущих» include (`utils/build/include_layers_baseline.txt:L1-L34`) |
| «`ResourcePackManager` — это паки контента» | это загрузчик `.pack` preload-списков (`src/engine/resourceModule/resourcePackManager.h:L14-L57`); паки контента — `assets_packs/<pack>/` и `MountLooseAssets` (`src/engine/resourceModule/contentPacks.cpp:L62-L86`) |
| «`AudioManager` проигрывает звук» | `AudioManager` — пустая заглушка, звук играет `AudioManagerAL` (`src/engine/audioModule/audioManager.h:L38-L68`, `:L73-L136`) |

Политика handbook: код — источник истины.

## 6. Подозрительные места

Реестр кандидатов в дефекты ведётся автоматически со страниц раздела и лежит здесь:
[Реестр подозрительных мест](../engine/reference/suspected-defects.md). Это наблюдения без вердикта; прежний список
из этой карты там перепроверен и заменён актуальным.
