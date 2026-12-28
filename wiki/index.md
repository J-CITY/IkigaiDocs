# Wiki IkigaiEngine

[Как читать справочник](../handbook/index.md) · [Практикум](../handbook/examples/index.md) · [Курс](../handbook/course/index.md) · [История изменений](log.md) · [Правила базы знаний](SCHEMA.md)

## Маршруты по новым материалам

| Задача | Первая страница | Продолжение |
|---|---|---|
| Подключить игру и проверить ресурсы | [GameModule](entities/game-module.md) | [Валидация](entities/asset-validation.md) · [VFS](entities/virtual-file-system.md) |
| Проследить запрос редактора | [MCP](entities/editor-mcp.md) | [История команд](entities/editor-command-history.md) |
| Разобрать игровой кадр | [OpenXR](entities/openxr.md) | [Действия](entities/input-actions.md) · [Вибрация](concepts/haptics.md) |
| Найти путь и выбрать позу | [A*](concepts/navigation-astar.md) | [Motion matching](concepts/motion-matching.md) · [Ragdoll](entities/ragdoll.md) |
| Связать источник света и камеру | [Кластеры](concepts/clustered-lighting.md) | [Освещение](entities/deferred-lighting.md) · [Экспозиция](concepts/auto-exposure.md) |
| Проверить взаимодействие с окружением | [Сцепление колеса](concepts/vehicle-contact.md) | [Физика 3D](entities/physics-world-3d.md) · [Тайлы](entities/tilemap.md) |
| Подготовить данные для исполнения | [Байткод IKBC](concepts/ikbc.md) | [Скриптовая среда](entities/script-runtime.md) · [Потоковое аудио](concepts/audio-streaming.md) |

Каталог ниже поддерживает ссылки вида `[[имя-страницы]]`. При чтении в обычном Markdown откройте каталог [подсистем](entities/) или [алгоритмов](concepts/).

## Sources

Сведения сверяются по исходникам движка, манифестам и ресурсам. Ноябрьские отчёты в старых полях `sources` отражают историю подготовки страниц.

## Entities

- [[allocators]] — Контейнеры и аллокаторы (utilsModule)
- [[animation-state-graph]] — Граф состояний анимации (.stategraph)
- [[app-lifecycle]] — Жизненный цикл приложения (App, Core, main loop)
- [[asset-validation]] — Граф зависимостей, рецепты PNG и проверка опубликованных файлов
- [[audio-manager]] — AudioManagerAL (SoLoud)
- [[backend-dx12]] — Бэкенд DirectX 12 (DriverDx12)
- [[backend-metal]] — Бэкенд Metal (DriverMetal)
- [[backend-opengl]] — Бэкенд OpenGL / GLES (DriverGl)
- [[backend-vulkan]] — Бэкенд Vulkan (DriverVk)
- [[behavior-tree]] — Behavior tree (aiModule)
- [[component-catalog]] — ComponentCatalog и Object
- [[content-service]] — ContentService, релизы контента и DownloadManager
- [[coroutine-scheduler]] — Корутины и Scheduler
- [[deferred-lighting]] — Deferred-освещение, G-buffer и постобработка
- [[destruction-runtime]] — Destruction runtime и DestructibleInstance
- [[driver-interface]] — DriverInterface (RHI) и выбор бэкенда
- [[ecs-world]] — ECS World (ecsModule)
- [[editor-command-history]] — Общая история Undo/Redo, объединение правок инспектора, сохранённая позиция и ревизия
- [[editor-mcp]] — Локальный сервер, типизированные запросы, ссылки на сцену, очередь и журнал операций
- [[environment-runtime]] — Окружение - environmentModule (время суток, погода, атмосфера, облака, IBL)
- [[game-module]] — Точка входа игры, монтирование, регистрация систем и вызов обновления
- [[game-renderer]] — GameRenderer и RenderGraphPipeline (интерпретатор pipeline)
- [[gpu-scene]] — GpuScene (GPU-культинг обычных мешей)
- [[ikigai-header-tool]] — IkigaiHeaderTool (кодогенератор рефлексии)
- [[input-actions]] — От событий SDL и Quest до действий, фаз, профиля игрока и обратной связи
- [[json-views]] — Загрузка окон из VFS, контроллеры, состояние редактирования и перезагрузка
- [[material-system]] — Система материалов и layered PBR
- [[math-library]] — Математическая библиотека (mathModule)
- [[narrow-phase-3d]] — Narrow phase 3D (collisionModule)
- [[network-runtime]] — NetworkRuntime (транспорт на Asio/Beast)
- [[openxr]] — Сессия, синхронизация ввода и стереопроекции, Vulkan и GLES, расширения Quest
- [[particle-runtime]] — Частицы VFX (Runtime<D>, ParticleRenderer)
- [[physics-world-2d]] — World2D (2D физика)
- [[physics-world-3d]] — PhysicWorld (3D физика)
- [[profiler]] — Профилировщик, логгер и таймер
- [[ragdoll]] — Ragdoll (RagdollDefinition, RagdollInstance, RagdollSystem)
- [[reflection-manager]] — ReflectionManager (рантайм-реестр типов)
- [[render-command-buffer]] — Renderer, RenderCommandBuffer, executors и кадр
- [[resource-manager]] — ResourceManager и загрузчики ресурсов
- [[scene-manager]] — Сцены и SceneManager (асинхронная загрузка, префабы)
- [[screen-probe-gi]] — Screen-probe GI (блок ScreenProbes, цепочка зондов, GIDenoise)
- [[screenshot-service]] — ScreenshotService (захват кадра)
- [[script-runtime]] — Скриптовые рантаймы (Lua/sol2 и IkigaiScript)
- [[shader-pipeline]] — Конвейер шейдеров (GLSL -> SPIR-V -> бэкенд)
- [[spatial-indexes]] — Пространственные индексы (grid, BVH, FrustumBvh)
- [[task-system]] — TaskSystem и пул потоков (work stealing)
- [[tilemap]] — TileMapComponent и TileGrid
- [[upscaling-framegen]] — Апскейлеры и frame generation
- [[variable-context]] — VariableSchema и VariableContext (переменные и выражения)
- [[vector-graphics]] — Векторная графика, SDF-текст и GUI
- [[virtual-file-system]] — Виртуальная файловая система (FileSystem, UserStorage, PlayerProfileService)
- [[virtual-geometry-cooker]] — Cooker виртуальной геометрии (.vmesh)
- [[virtual-geometry-runtime]] — Рантайм виртуальной геометрии (отбор, иерархия, visibility, software raster, тени)
- [[virtual-geometry-streaming]] — Стриминг виртуальной геометрии
- [[vmesh-format]] — Формат .vmesh (v1 и v2)

## Concepts

- [[access-based-system-batching]] — Батчи систем по конфликтам доступа
- [[archetype-vs-sparse-storage]] — Archetype против Sparse хранилища компонентов
- [[audio-streaming]] — Потоковое декодирование аудио
- [[auto-exposure]] — Измерение EV100, отсечение долей гистограммы и сглаживание экспозиции
- [[cascaded-shadow-atlas]] — Каскадный атлас теней, центрированный на камере
- [[clustered-lighting]] — Кластерное освещение на GPU
- [[convex-sat-clipping]] — SAT + reference/incident clipping для выпуклых тел
- [[ddgi]] — DDGI - динамическое диффузное GI на зондах
- [[haptics]] — Вибрация телефонов, геймпадов и контроллеров Quest, выбор источника и расписание паттерна
- [[ikbc]] — IKBC — байткод IkigaiScript
- [[json-patch-inheritance]] — Наследование JSON-файлов: ##parent и ##patch
- [[linear-blend-skinning]] — Linear blend skinning в IkigaiEngine
- [[millington-contact-resolver]] — Резолвер контактов Миллингтона (worst-first)
- [[motion-matching]] — Поиск точки входа в клип по позе, контактам и прогнозу движения мотора
- [[navigation-astar]] — A* и маршруты NavMesh и VoxelGrid
- [[observer-aborts]] — Observer aborts в behavior tree
- [[plane-partition-decomposition]] — Выпуклая декомпозиция плоскостями поверхности
- [[render-graph-compilation]] — Компиляция render graph (версии, рёбра, барьеры, aliasing)
- [[screen-space-error-lod-cut]] — Экранная ошибка и монотонный разрез cluster LOD DAG
- [[sdf-surface-cache]] — Программный SDF-трейс и SDF surface cache
- [[upload-ring-buffer]] — Upload ring buffer
- [[vehicle-contact]] — Опора на дорогу, неявный расчёт продольной силы и ограничение сцепления по двум направлениям
- [[xpbd-constraints]] — XPBD-ограничения (частицы 2D/3D)

## Synthesis

[Карта архитектуры](../handbook/architecture/map.md) · [Реестр наблюдений](../handbook/engine/reference/suspected-defects.md)
