---
title: Справочник: флаги CLI, опции CMake и переменные окружения
description: Таблицы флагов бинарника (makeParser и render-переопределения), CMake-пресетов и опций (top-level CMakeLists.txt, cmake/*.cmake) и IKIGAI_* переменных окружения с их действием
verified_at: 3d53a5a6
---

# Справочник: флаги CLI, опции CMake и переменные окружения

## 1. Назначение и границы

Страница собирает три вещи: флаги, которые понимает бинарник движка; пресеты и опции CMake, которые задают состав сборки; переменные окружения, которые меняют поведение рендера и профилирования. Сценарий запуска и сборки - в [главе о сборке и первом запуске](../getting-started.md). Здесь только таблицы и ссылки на код.

!!! info "Вывод"
    Три поверхности настраиваются по-разному и действуют в разное время. CLI-флаги читаются один раз при старте (`RunApplication`). CMake-опции меняют состав бинарника на этапе сборки. Переменные окружения читаются точечно в местах использования. Поэтому одна и та же настройка может работать в одном месте и не работать в другом.

## 2. Таблица (a): флаги бинарника

### 2.1. Флаги из `makeParser`

Парсер создаётся в `makeParser` (`src/engine/coreModule/core/application.cpp:L23-L60`). Строковые флаги принимают значение через `--flag value` или `--flag=value` (`3rd/ArgParse/argParse.h:L127-L134`). Булевы флаги (`bool`) не принимают значение: наличие означает `true` (`3rd/ArgParse/argParse.h:L221-L222`). Значения по умолчанию - из `ApplicationOptions` (`src/engine/coreModule/core/application.h:L11-L37`).

| Флаг | Тип | По умолчанию | Действие | Источник |
| --- | --- | --- | --- | --- |
| `--assets` | строка | не задано: корень из `Config` (`assets/`) | Каталог с подкаталогами `engine/` и `game/`; `assets_packs/` ищется рядом. Без `engine/` и `game/` ошибка | `src/engine/coreModule/core/application.cpp:L28`, `src/engine/coreModule/core/application.cpp:L66-L75` |
| `--scene` | строка | `scenes/scene.json` | Начальная сцена, загружается асинхронно | `src/engine/coreModule/core/application.cpp:L29`, `src/engine/coreModule/core/application.h:L13`, `src/engine/coreModule/core/application.cpp:L161` |
| `--loading-scene` | строка | пусто | Сцена загрузки, подготавливается до основной | `src/engine/coreModule/core/application.cpp:L30`, `src/engine/coreModule/core/application.cpp:L158-L160` |
| `--pipeline` | строка | пусто | Путь к render pipeline JSON; переопределяет `pipeline` из `render.json` | `src/engine/coreModule/core/application.cpp:L31`, `src/engine/coreModule/core/application.cpp:L85-L87`, `src/engine/renderModule/backends/driverFactory.cpp:L106-L108` |
| `--render-backend` | строка | пусто | Активный бэкенд: `opengl`/`gl`, `vulkan`/`vk`, `directx12`/`dx12`/`d3d12`, `metal` | `src/engine/coreModule/core/application.cpp:L32`, `src/engine/coreModule/core/application.cpp:L88-L90`, `driverFactory.cpp:L62-L77`, `driverFactory.cpp:L90-L104` |
| `--render-executor` | строка | пусто | Исполнитель: `immediate`, `deferred`, `threaded`, `pipelined` | `src/engine/coreModule/core/application.cpp:L33`, `src/engine/coreModule/core/application.cpp:L91-L93`, `driverFactory.cpp:L196-L213` |
| `--upscaler` | строка | пусто | `off`, `fsr`, `dlss`, `auto`; иное значение бросает исключение | `src/engine/coreModule/core/application.cpp:L34`, `src/engine/coreModule/core/application.cpp:L94-L96`, `driverFactory.cpp:L112-L127` |
| `--upscaler-quality` | строка | пусто | `quality`, `balanced`, `performance` | `src/engine/coreModule/core/application.cpp:L35`, `src/engine/coreModule/core/application.cpp:L97-L99`, `driverFactory.cpp:L129-L142` |
| `--frame-generation` | строка | пусто | `off`, `fsr`, `dlss`, `auto` | `src/engine/coreModule/core/application.cpp:L36`, `src/engine/coreModule/core/application.cpp:L100-L102`, `driverFactory.cpp:L144-L159` |
| `--frame-generation-multiplier` | целое | не задано | Множитель кадров. В `applyOptions` должен быть больше 0, в драйвере допустим диапазон [2,6] | `src/engine/coreModule/core/application.cpp:L49-L50`, `src/engine/coreModule/core/application.cpp:L103-L108`, `driverFactory.cpp:L161-L166` |
| `--storage-root` | строка | пусто | Каталог для записываемых данных приложения | `src/engine/coreModule/core/application.cpp:L37`, `src/engine/coreModule/core/application.cpp:L80` |
| `--profile` | строка | `default` | Идентификатор профиля игрока | `src/engine/coreModule/core/application.cpp:L38`, `src/engine/coreModule/core/application.h:L23`, `src/engine/coreModule/core/application.cpp:L81` |
| `--content-release` | строка | пусто | Локальный манифест релиза; при наличии `ContentService` ставит релиз, иначе `restore()` или `MountLooseAssets` | `src/engine/coreModule/core/application.cpp:L39`, `src/engine/coreModule/core/application.cpp:L82`, `src/engine/coreModule/core/core.cpp:L225-L234` |
| `--screenshot` | строка | пусто | Запросить скриншот при старте, путь сохранения | `src/engine/coreModule/core/application.cpp:L40`, `src/engine/coreModule/core/application.cpp:L162-L165` |
| `--screenshot-texture` | строка | пусто | Текстура-источник для скриншота | `src/engine/coreModule/core/application.cpp:L41`, `src/engine/coreModule/core/application.cpp:L163` |
| `--width` | целое | не задано | Ширина окна, больше 0 | `src/engine/coreModule/core/application.cpp:L47`, `src/engine/coreModule/core/application.cpp:L63-L65`, `src/engine/coreModule/core/application.cpp:L76` |
| `--height` | целое | не задано | Высота окна, больше 0 | `src/engine/coreModule/core/application.cpp:L48`, `src/engine/coreModule/core/application.cpp:L63-L65`, `src/engine/coreModule/core/application.cpp:L77` |
| `--title` | строка | не задано | Заголовок окна | `src/engine/coreModule/core/application.cpp:L51`, `src/engine/coreModule/core/application.cpp:L79` |
| `--fullscreen` | флаг | выкл. | Полноэкранный режим | `src/engine/coreModule/core/application.cpp:L52` |
| `--windowed` | флаг | выкл. | Оконный режим, сбрасывает `--fullscreen` | `src/engine/coreModule/core/application.cpp:L53` |
| `--profile-loading` | флаг | выкл. | Выводить тайминги загрузки | `src/engine/coreModule/core/application.cpp:L54`, `src/engine/coreModule/core/application.cpp:L83` |
| `--render-cpu-overlap` | флаг | не задано | Готовить историю трансформаций во время pipelined-replay Vulkan/DX12 (для pipelined включено по умолчанию) | `src/engine/coreModule/core/application.cpp:L55-L58`, `src/engine/coreModule/core/app.cpp:L96` |
| `--no-render-cpu-overlap` | флаг | выкл. | Готовить историю после replay | `src/engine/coreModule/core/application.cpp:L59` |
| `-h`, `--help` | флаг | | Печать справки, код возврата 0 | `src/engine/coreModule/core/application.cpp:L127-L129` |

Ошибка разбора аргументов возвращает 2, исключение при запуске — 1 (`src/engine/coreModule/core/application.cpp:L121-L134`, `src/engine/coreModule/core/application.cpp:L167-L175`). [Игра](../../examples/external-game.md) может добавить свои флаги до вызова парсера.

### 2.2. Флаги, доступные только в сборке с `IKIGAI_VG_COOKER`

Команды доступны под `IKIGAI_VG_COOKER` (`src/engine/coreModule/core/application.cpp:L42-L46`). В Windows этот макрос задаётся через `IKIGAI_ENABLE_VG_COOKER` (`cmake/windows/CMakeLists.txt:L68-L69`, `cmake/windows/CMakeLists.txt:L251-L253`).

| Флаг | Действие | Источник |
| --- | --- | --- |
| `--cook-vmesh PATH` | Сварить модель в виртуальную сетку и выйти до создания `App` | `src/engine/coreModule/core/application.cpp:L43`, `src/engine/coreModule/core/application.cpp:L136-L140` |
| `--cook-output PATH` | Путь `.vmesh` для `--cook-vmesh` | `src/engine/coreModule/core/application.cpp:L44` |
| `--cook-settings PATH` | Необязательный JSON с настройками варки | `src/engine/coreModule/core/application.cpp:L45` |

### 2.3. Переопределения рендера

Функции `SetCli*Override` в `src/engine/renderModule/backends/driverFactory.cpp` хранят переопределения; часть вызывается из `applyOptions` (`application.cpp:L82-L105`). `SetCliPresentModeOverride` объявлен (`driverFactory.cpp:L167-L183`, `driverFactory.h:L26`), но вызовов нет: флага `--present-mode` в `makeParser` нет, и из CLI режим презентации недоступен.

| Функция | Допустимые значения | Источник |
| --- | --- | --- |
| `SetCliRenderPipelineOverride` | любой путь | `driverFactory.cpp:L106-L108` |
| `SetCliRenderBackendOverride` | имена бэкендов (2.1) | `driverFactory.cpp:L90-L92` |
| `SetCliUpscalerOverride` | `off`, `fsr`, `dlss`, `auto` | `driverFactory.cpp:L112-L127` |
| `SetCliUpscalerQualityOverride` | `quality`, `balanced`, `performance` | `driverFactory.cpp:L129-L142` |
| `SetCliFrameGenerationOverride` | `off`, `fsr`, `dlss`, `auto` | `driverFactory.cpp:L144-L159` |
| `SetCliFrameGenerationMultiplier` | целое 2-6 | `driverFactory.cpp:L161-L166` |
| `SetCliPresentModeOverride` | `default`, `fifo`/`vsync`, `mailbox`, `immediate`/`novsync` (CLI-флага нет) | `driverFactory.cpp:L167-L183` |
| `SetCliRenderExecutorOverride` | `immediate`, `deferred`, `threaded`, `pipelined` | `driverFactory.cpp:L196-L213` |

`ResolveRenderBackend` (`driverFactory.cpp:L215-L299`) применяет: execution, present mode, frame generation, multiplier, upscaler, quality, pipeline, backend. Если бэкенд из конфига не скомпилирован и CLI не задан, а скомпилирован единственный - берётся он; иначе ошибка. Затем из pipeline-ассета читается `Execution.FramesInFlight` (1..4); значение больше 1 включает pipelined и несовместимо с явным CLI-исполнителем, отличным от `pipelined`. Проверки: deferred/threaded требуют Vulkan или DX12; threaded и pipelined только на Windows и не-Oculus. **Изменилось:** прежнего запрета «pipelined требует выключенных upscaler и frame generation» в `ResolveRenderBackend` больше нет.

## 3. Таблица (b): пресеты и опции CMake

### 3.1. Точка входа и пресеты

Корневой `CMakeLists.txt` собирает приложение либо только SDK-независимые библиотеки (`CMakeLists.txt:L1-L26`). Платформа задаётся кэш-переменной `IKIGAI_PLATFORM` (`auto`, `windows`, `linux`, `mac`, `ios`, `web`, `android`, `quest`; `CMakeLists.txt:L4-L5`); при `auto` она определяется по цели (`CMakeLists.txt:L28-L44`), затем подключается `cmake/<платформа>/CMakeLists.txt` (`CMakeLists.txt:L50-L54`). Прежних каталогов `windows/`, `linux/`, `mac/`, `emscripten/`, `ios/` как точек входа больше нет.

`CMakePresets.json` (version 3) содержит скрытый `engine-base` (`CMAKE_BUILD_TYPE=Release`, `CMakePresets.json:L10`) и пресеты платформ; у платформенных пресетов есть vendor-метаданные `ikigai.dev/launcher/1.0` для `run_vs.py`:

| Пресет (configure) | Генератор | Каталог сборки | Источник |
| --- | --- | --- | --- |
| `windows` / `windows-vs2019` | Visual Studio 17 2022 / 16 2019 | `build/windows` / `build/windows/vs2019` | `CMakePresets.json:L17-L48` |
| `mac` / `mac-xcode` | Unix Makefiles / Xcode | `build/mac` / `build/mac/xcode` | `CMakePresets.json:L49-L78` |
| `linux` | Ninja | `build/linux` | `CMakePresets.json:L79-L99` |
| `ios` | Xcode | `build/ios` | `CMakePresets.json:L100-L121` |
| `web` | Ninja, toolchain Emscripten из `3rd/emsdk` | `build/web` | `CMakePresets.json:L122-L138` |
| `android`, `quest` | Ninja, toolchain `$env{ANDROID_NDK_ROOT}`, `ANDROID_ABI=arm64-v8a`, `ANDROID_PLATFORM=android-24` | `build/android/native`, `build/quest/native` | `CMakePresets.json:L139-L176` |
| `core-windows`, `core-linux`, `core-mac` | VS / Ninja Multi-Config | `build/<платформа>/core` | `CMakePresets.json:L177-L247` (`IKIGAI_BUILD_APPLICATION=OFF`) |
| `<платформа>-debug` / `-release` | наследуют платформенный пресет | `build/<платформа>/Debug|Release` | `CMakePresets.json:L248-L336` |

Есть и build-пресеты `<платформа>-debug|release` (`CMakePresets.json:L339-L460`). Выход исполняемого файла по умолчанию - `out/<платформа>/<Config>` (`ENGINE_RUNTIME_OUTPUT_DIRECTORY`, `cmake/OutputDirectories.cmake:L5-L15`).

### 3.2. Общие опции движка

Опции объявлены в `cmake/EngineOptions.cmake` (макрос `ikigai_configure_engine_options`, вызывается платформой; `cmake/windows/CMakeLists.txt:L15`). `cmake/ResolveBuildOptions.cmake` считает эффективные значения без SDK для `run_vs.py` (`ResolveBuildOptions.cmake:L1-L19`).

| Опция | По умолчанию | Назначение | Источник |
| --- | --- | --- | --- |
| `USE_LUA` | ON | Lua | `cmake/EngineOptions.cmake:L5` |
| `USE_IKIGAI_SCRIPT` | ON | IkigaiScript | `cmake/EngineOptions.cmake:L6` |
| `USE_NETWORK` | ON | Сетевые транспорты и загрузка контента | `cmake/EngineOptions.cmake:L7` |
| `IKIGAI_NETWORK_TLS` | ON | HTTPS/WSS через OpenSSL | `cmake/EngineOptions.cmake:L8` |
| `USE_DLSS`, `USE_FSR`, `USE_FSR_FRAME_GENERATION`, `USE_DLSS_FRAME_GENERATION` | OFF | SR/FG (только Windows и Vulkan/DX12) | `cmake/EngineOptions.cmake:L9-L12`, проверка `:L73-L79` |
| `USE_STREAMLINE` | = `USE_DLSS_FRAME_GENERATION` | Streamline | `cmake/EngineOptions.cmake:L13` |
| `USE_SDL` | ON | Оконный бэкенд SDL | `cmake/EngineOptions.cmake:L37` |
| `USE_MIMALLOC` | OFF | Аллокатор mimalloc | `cmake/EngineOptions.cmake:L38` |
| `USE_EDITOR` | ON, для Quest OFF | Редактор | `cmake/EngineOptions.cmake:L29-L39` |
| `USE_FILE_WATCHER` | ON на desktop | Без редактора не используется | `cmake/EngineOptions.cmake:L30-L51` |
| `USE_OPENGL` | ON | OpenGL | `cmake/EngineOptions.cmake:L52` |
| `USE_VULKAN` | OFF | Windows, macOS, Linux, Quest | `cmake/EngineOptions.cmake:L53-L60` |
| `USE_DX12` | OFF | Только Windows | `cmake/EngineOptions.cmake:L54-L70` |
| `USE_METAL` | OFF | macOS, iOS | `cmake/EngineOptions.cmake:L55-L71` |
| `IKIGAI_GAME_PROJECT` | пусто | [Внешняя игра](../../examples/external-game.md) на Windows, Linux, macOS | `CMakeLists.txt:L60-L70` |

Для приложения нужен хотя бы один подходящий платформе бэкенд. В [Quest](../core/openxr.md) включайте ровно один из OpenGL и Vulkan, без редактора и наблюдения за файлами (`cmake/EngineOptions.cmake:L57-L85`).

### 3.3. Прочие опции и кэш-переменные

| Опция / переменная | По умолчанию | Назначение | Источник |
| --- | --- | --- | --- |
| `IKIGAI_PLATFORM` | `auto` | Целевая платформа | `CMakeLists.txt:L4` |
| `IKIGAI_BUILD_APPLICATION` | ON | Собирать приложение; OFF - только SDK-независимые библиотеки | `CMakeLists.txt:L17` |
| `IKIGAI_BUILD_TEST_MODULE` | OFF | Подключить локальный `testModule/` вместо точки входа приложения | `cmake/Application.cmake:L8` |
| `USE_RAY_TRACING` | ON, кроме Android/Emscripten (там включение - `FATAL_ERROR`) | Аппаратный ray tracing | `cmake/EngineFeatures.cmake:L7-L15` |
| `USE_JSON_VIEWS` | ON | JSON-окна редактора/отладки независимо от `USE_EDITOR` | `cmake/JsonViews.cmake:L2` |
| `USE_PHYSICS_3D` | ON | 3D-физика | `cmake/Physics3D.cmake:L8` |
| `USE_PHYSICS_2D` | OFF | Учебная 2D-физика | `cmake/Physics2D.cmake:L6` |
| `IKIGAI_ENABLE_MEMORY_TRACKING` | OFF | Учёт CPU/GPU-аллокаций | `cmake/MemoryTracking.cmake:L3` |
| `IKIGAI_ENABLE_TRACY` | OFF | Tracy (только native) | `cmake/Tracy.cmake:L3` |
| `USE_GPU_DRIVEN` | ON (только Windows) | GPU-подача сцены; нужен Vulkan или DX12 | `cmake/windows/CMakeLists.txt:L16`, `:L223-L224` |
| `IKIGAI_ENABLE_VG_COOKER` | ON (только Windows) | Кукер `.vmesh` | `cmake/windows/CMakeLists.txt:L68` |
| `ENGINE_WIN_SUBSYSTEM` | `windows` | `windows` или `console` | `cmake/windows/CMakeLists.txt:L193` |
| `ENGINE_RUNTIME_OUTPUT_DIRECTORY` | `out/<платформа>` | Базовый каталог артефактов | `cmake/OutputDirectories.cmake:L9` |
| `IKIGAI_GLES_VERSION` | 320 (300, 310, 320) | Версия GLES (Android/Quest) | `cmake/IkigaiEngineAndroid.cmake:L13`, `cmake/IkigaiEngineQuest.cmake:L15` |
| `IOS_BUNDLE_IDENTIFIER`, `IOS_DEVELOPMENT_TEAM` | `com.yourcompany.IkigaiEngine`, пусто | Подпись iOS | `cmake/ios/CMakeLists.txt:L10-L11` |
| `IKIGAI_DLSS_PROJECT_ID`, `IKIGAI_FSR_VULKAN_RUNTIME` | GUID по умолчанию / путь | NGX/FSR | `cmake/Upscalers.cmake:L6`, `:L47` |
| `Python3_EXECUTABLE` | проектный интерпретатор | Python для инструментов | `cmake/Python.cmake:L11` |
| `ENABLE_HLSL`, `SKIP_GLSLANG_INSTALL`, `ENABLE_CTEST`, `ENABLE_GLSLANG_BINARIES`, `ENABLE_SPVREMAPPER` | OFF / ON / OFF / OFF / OFF | Сторонний `glslang` (Windows) | `cmake/windows/CMakeLists.txt:L35-L39` |
| `SPIRV_CROSS_SKIP_INSTALL` (ON), `SPIRV_CROSS_CLI`, `_ENABLE_TESTS`, `_ENABLE_C_API`, `_ENABLE_CPP`, `_ENABLE_UTIL` (OFF) | | Сторонний SPIRV-Cross | `cmake/windows/CMakeLists.txt:L49-L54`, `cmake/linux/CMakeLists.txt:L43-L48`, `cmake/mac/CMakeLists.txt:L59-L64`, `cmake/ios/CMakeLists.txt:L70-L75` |

`USE_CHEATS` - не опция: определяется как `1` в конфигурации Debug и `0` иначе (`cmake/EngineFeatures.cmake:L33-L37`). `IKIGAI_BUILD_VISUAL_EDITOR` принудительно OFF для IkigaiScript (`cmake/IkigaiScript.cmake:L14`).

## 4. Опции, которые `run_vs.py` передаёт в CMake

`run_vs.py` выбирает пресет (`select_preset`, `run_vs.py:L250-L266`) и добавляет `-D` переопределения (`run_vs.py:L287-L311`) к `cmake --preset ... -S ... -B ...` (`run_vs.py:L406-L413`). Значения пресета и кэша объединяются и проверяются через `cmake -P cmake/ResolveBuildOptions.cmake` (`run_vs.py:L235-L247`).

| Флаг CMake | Откуда | Источник |
| --- | --- | --- |
| `USE_LUA`, `USE_IKIGAI_SCRIPT`, `USE_EDITOR`, `USE_FILE_WATCHER` | `--use-lua`, `--use-ikigai-script`, `--use-editor`, `--use_file_watcher` | `run_vs.py:L288-L291` |
| `USE_OPENGL`, `USE_VULKAN`, `USE_DX12`, `USE_METAL` | `-g` (все четыре выставляются явно) | `run_vs.py:L292-L294` |
| `ENGINE_WIN_SUBSYSTEM` | `-s` | `run_vs.py:L295-L296` |
| `USE_DLSS`, `USE_FSR`, `USE_DLSS_FRAME_GENERATION`, `USE_FSR_FRAME_GENERATION` (+ `USE_STREAMLINE=ON` при `--dlss-fg`) | `--dlss-sr`, `--fsr-sr`, `--dlss-fg`, `--fsr-fg` | `run_vs.py:L297-L302` |
| произвольные | `-D NAME=VALUE` | `run_vs.py:L303-L309` |
| `CMAKE_BUILD_TYPE` | `-t/--build-type` | `run_vs.py:L328-L329` |
| `ENGINE_RUNTIME_OUTPUT_DIRECTORY` | `-o` | `run_vs.py:L404-L405` |
| `Python3_EXECUTABLE` | текущий интерпретатор | `run_vs.py:L366-L367` |
| `IKIGAI_FSR_VULKAN_RUNTIME` | при FSR и Vulkan | `run_vs.py:L368-L370` |

## 5. Таблица (c): переменные окружения

Все переменные ниже читаются через `std::getenv` в `src/engine`; значение, как правило, проверяется только на наличие (`!= nullptr`).

| Переменная | Где читается | Действие | Источник |
| --- | --- | --- | --- |
| `IKIGAI_PROFILE_PIPELINE_CACHE` | DX12, Vulkan | Журнал дискового кэша PSO; на Vulkan 1.3+ включает pipeline-creation feedback | `src/engine/renderModule/backends/dx12/driverDx12.cpp:L122-L124`; `src/engine/renderModule/backends/vk/driverVk.cpp:L213`, `L246`, `L269` |
| `IKIGAI_PROFILE_PIPELINE_BINDS` | DX12, Vulkan | **Новая.** Печатает `PSO_BIND ...` при каждой привязке pipeline | `src/engine/renderModule/backends/dx12/driverDx12.cpp:L2294`; `src/engine/renderModule/backends/vk/driverVk.cpp:L3061` |
| `IKIGAI_PROFILE_GRAPH_QUEUES` | DX12, Vulkan | Профилирование очередей графа; на Vulkan требует `timestampValidBits == 64` | `driverDx12.cpp:L576`; `driverVk.cpp:L613` |
| `IKIGAI_PROFILE_RT` | Vulkan | Timestamp query pool для диспетчеризации ray tracing | `src/engine/renderModule/backends/vk/rayTracingVk.cpp:L947` |
| `IKIGAI_DISABLE_RT` | DX12, Vulkan | Отключает аппаратный ray tracing | `src/engine/renderModule/backends/dx12/rayTracingDx12.cpp:L311`; `rayTracingVk.cpp:L348` |
| `IKIGAI_DISABLE_RAY_QUERY` | DX12, Vulkan | Отключает только ray query | `rayTracingDx12.cpp:L314`; `rayTracingVk.cpp:L379` |
| `IKIGAI_DISABLE_DRAW_INDIRECT_COUNT` | DX12, Vulkan | Сообщает, что indirect-count draw не поддерживается (тестовый переключатель) | `src/engine/renderModule/backends/dx12/gpuDrivenDx12.cpp:L78`; `src/engine/renderModule/backends/vk/gpuDrivenVk.cpp:L88` |
| `IKIGAI_BINDLESS_UPDATES` | DX12 | Печатает `DX12_BINDLESS_UPDATE` в `std::cerr` при обновлении bindless-таблиц | `driverDx12.cpp:L125-L127` |
| `IKIGAI_VECTOR_STATS` | Векторная графика | Печатает `VECTOR_STATS` каждый кадр | `src/engine/renderModule/vectorGraphics/vectorRenderer.cpp:L333-L336` |
| `IKIGAI_VG_OCCLUSION` | Virtual geometry | `on`/`off`; иное - `VG_OCCLUSION_ENV_INVALID` | `src/engine/renderModule/virtualGeometry/virtualGeometryRenderer.cpp:L295-L302` |
| `IKIGAI_VG_OCCLUSION_DEBUG` | Virtual geometry | `none`, `phase-colors`, `phase1-only`, `unsafe-mip` | `virtualGeometryRenderer.cpp:L303-L309` |
| `IKIGAI_VG_SELECTION` | Virtual geometry | `cpu`, `gpu`, `auto` | `virtualGeometryRenderer.cpp:L394-L399` |

Переменные вне префикса `IKIGAI_`, влияющие на каталог хранения (`AppDataPath`, `src/engine/resourceModule/fileSystem/storage.cpp:L48-L79`): при `USE_SDL` каталог берётся из `SDL_GetPrefPath` (`:L52-L57`); без SDL - `APPDATA` на Windows (`:L60`), `HOME` и `XDG_DATA_HOME` на Linux (`:L67-L73`), `~/Library/Application Support` на macOS; на Android и Web нужен явный `--storage-root` (`:L63-L65`).

Для инструментов сборки лаунчер задаёт `IKIGAI_PROJECT_PYTHON` и каталоги uv (`run.sh:L7-L10`, `run.sh:L31-L33`). Android и Quest используют `ANDROID_NDK_ROOT` (`CMakePresets.json:L139-L176`). Команды подмодуля и установки демо приведены в [инструкции по запуску](../getting-started.md).

Снято с подозрений: `IKIGAI_BINDLESS_UPDATES` теперь читается один раз в `static const bool` (`driverDx12.cpp:L125-L127`), а не на каждом обновлении таблиц.

## 6. Ограничения

- Флаги `makeParser` читаются один раз при старте, так же как `render.json` и `window.json`.
- Неверные `--upscaler`, `--frame-generation`, `--render-executor` бросают исключение и останавливают запуск (`driverFactory.cpp:L126`, `L158`, `L211`).
- `--present-mode` в CLI отсутствует (раздел 2.3).
- Опции CMake влияют на состав бинарника: переключение `USE_DX12` или `USE_VULKAN` требует повторной настройки.
- Каталог сборки со старым кэшем другой платформы отвергается `run_vs.py` (`run_vs.py:L322-L323`).

## 7. Связанные страницы

- [Сборка и первый запуск](../getting-started.md): порядок команд и подготовка окружения.
- [Жизненный цикл приложения](../core/app-lifecycle.md): что делает `RunApplication` и `Core::Core`.
- [Курс: game loop](../../course/c1-architecture/game-loop.md): теория главного цикла.
