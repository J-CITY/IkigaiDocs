---
title: Сборка и первый запуск
description: Как собрать редактор, открыть сцену без демопаков и отличить ошибку запуска от ошибки поставки ресурсов
verified_at: ebeca4c9
---

# Сборка и первый запуск

## 1. Первое наблюдение

Начните с куба. У сцены `scenes/scene.json` есть собственный `RenderPipeline`, камера, два источника света и объект `box1`. Они лежат в основном репозитории (`assets/engine/scenes/scene.json:L1-L6`, `assets/engine/scenes/scene.json:L47-L48`, `assets/engine/scenes/scene.json:L81-L82`, `assets/engine/scenes/scene.json:L119-L147`). Так можно проверить запуск до установки демо.

## 2. Что подготовить

Выполняйте команды из корня клона. Нужны Git, CMake от 3.22 (`CMakeLists.txt:L1-L4`), компилятор C++20 и сеть при первой подготовке. На Windows подойдёт Visual Studio 2022 с компонентами разработки C++. Скрипты `run.cmd` и `run.sh` подготавливают проектное окружение Python. Зависимости скриптовых модулей подгружаются по мере надобности (`run_vs.py:L92-L110`). Флаг `--skip-setup` пропускает этот шаг.

```powershell
cmake --list-presets
cmake --list-presets=build
.\run.cmd run_vs.py --help
```

Первый список зависит от хоста. Второй содержит имена для `cmake --build --preset`. У `run_vs.py --preset` аргументом служит имя из первого списка (`run_vs.py:L248-L283`).

## 3. Сборка Windows

```powershell
.\run.cmd run_vs.py -p win -g opengl --build -t Release
.\out\windows\Release\IkigaiEngine.exe --help
.\out\windows\Release\IkigaiEngine.exe --render-backend=opengl --scene=scenes/scene.json
```

При успехе первой команды появится исполняемый файл. Вторая завершается с кодом 0 до создания приложения (`src/engine/coreModule/core/application.cpp:L111-L134`). Третья открывает сцену. В редакторе проверьте иерархию, запустите копию через F5 и остановите симуляцию. [Как редактор разделяет сцену и Play](gameplay/editor.md).

## 4. Как выбирается сборка

```mermaid
flowchart LR
    A["run.cmd / run.sh"] --> B["run_vs.py"]
    B --> C["Пресет и переопределения"]
    C --> D["CMake"]
    C --> E["Android / Quest — Gradle"]
    D --> F["Приложение"]
    F --> G["--render-backend и --scene"]
```

| Задача | Аргумент | Где смотреть |
|---|---|---|
| Выбрать платформу, генератор и пресет | `-p`, `-c`, `--preset` | `run_vs.py:L248-L265` |
| Скомпилировать нужные API | `-g opengl vulkan` на Windows | `run_vs.py:L475-L488` |
| Передать параметры CMake | `-DNAME=VALUE`, можно повторять | `run_vs.py:L436-L444` |
| Отделить кэш и результат | `-b build/my-win -o out/my-win` | `run_vs.py:L493-L498` |
| Выбрать цель и параллелизм | `--build --target IkigaiEngine -j 4` | `run_vs.py:L404-L426` |
| Получить только библиотеки | `--preset core-windows --build` | `CMakeLists.txt:L21-L26` |

`--build` запускает сборку после конфигурации. При смене генератора или набора API выделите отдельное дерево сборки. В готовом бинарнике `--render-backend` выбирает один из уже включённых API. Настройки графики загружаются из `assets/engine/Configs/render.json:L1-L4`. Явное указание OpenGL в примере сохраняет выбор даже при другом значении в JSON.

## 5. Пак и игровая сцена

```powershell
.\run.cmd utils/assets/sync_packs.py init
.\run.cmd utils/assets/sync_packs.py status
.\out\windows\Release\IkigaiEngine.exe --render-backend=opengl --scene=scenes/vehicle-proving-ground.json
```

`init` извлекает закреплённую ревизию подмодуля `assets_packs` (`utils/assets/sync_packs.py:L11-L23`). В рабочем подмодуле со своими правками сначала проверьте `git -C assets_packs status --short`. Для тяжёлых демо может понадобиться отдельный архив, например `.\run.cmd utils/assets/sync_packs.py install demo_sponza`.

Сцена полигона лежит в `assets_packs/vehicle/scenes/vehicle-proving-ground.json:L1-L10`. Имя пака отсутствует в `--scene`, потому что файлы паков доступны от виртуального корня. См. [VFS](resources/vfs.md), [проверку контента](resources/asset-validation.md) и [практикум](../examples/index.md).

## 6. Другие платформы

| Цель | Команда из корня | Особенности |
|---|---|---|
| Linux | `sh ./run.sh run_vs.py -p linux -g opengl --build -t Release` | Нужен Ninja |
| macOS | `sh ./run.sh run_vs.py -p mac -g metal --build -t Release` | `-c xcode` выбирает генератор Xcode |
| iOS | `sh ./run.sh run_vs.py -p ios -g metal --build` | На хосте с Xcode |
| Web | `sh ./run.sh run_vs.py -p web -g opengl --build --run` | `--run` запускает emrun, только для Web |
| Android | `sh ./run.sh run_vs.py -p android -g opengl --build` | SDK, NDK, Gradle |
| Quest | `sh ./run.sh run_vs.py -p quest -g vulkan --build` | На один APK выбирают Vulkan или OpenGL. Редактор и наблюдение за файлами выключены |

Источники — `CMakePresets.json:L49-L176`, `run_vs.py:L360-L403`, `run_vs.py:L429-L433`, `cmake/EngineOptions.cmake:L52-L85`. Особенности [OpenXR](core/openxr.md) вынесены отдельно.

## 7. Какие настройки сработали

1. `--assets` указывает на каталог с двумя дочерними каталогами `engine/` и `game/` (`src/engine/coreModule/core/application.cpp:L63-L75`). При стандартном запуске используйте корень репозитория.
2. Для рендера сначала читается `/Configs/render.json`, затем применяются настройки профиля графики. При наличии `RenderPipeline` в сцене он перекрывает выбор профиля. Явный `--pipeline` имеет высший приоритет (`src/engine/coreModule/core/core.cpp:L243-L303`).
3. `/Configs/window.json` читается при наличии файла (`src/engine/coreModule/core/core.cpp:L314-L322`). Размер для разового запуска можно задать через `--width=1280 --height=720` (`src/engine/coreModule/core/application.cpp:L47-L48`).
4. Привязки ввода загружаются через `LoadInputActions` (`src/engine/coreModule/core/core.cpp:L394`). Проверяйте обе копии `Configs/input.input` в `assets/engine` и `assets/game`. [Действия и устройства](core/input.md).

## 8. Если запуск остановился

| Симптом | Что проверить |
|---|---|
| Пресет недоступен | Совпадает ли хост с пресетом, есть ли нужный SDK, что показывает `cmake --list-presets` |
| Собрались только библиотеки | `IKIGAI_BUILD_APPLICATION` и выбранный пресет |
| `Content root not found` | Рабочий каталог и наличие `assets/engine/`. Подсказка в `src/engine/coreModule/core/core.cpp:L176-L181` ещё содержит старый путь к утилите |
| Куб открылся, демо нет | Путь от виртуального корня, наличие пака и его зависимостей, установка бинарных данных, нужный модуль в сборке |
| Запрошенный API недоступен | Значения `USE_OPENGL`, `USE_VULKAN`, `USE_DX12`, `USE_METAL` в `CMakeCache.txt` именно этого дерева |
| Вместо редактора запустился другой сценарий | `IKIGAI_BUILD_TEST_MODULE` и `IKIGAI_GAME_PROJECT` в кэше (`CMakeLists.txt:L46-L69`) |

## 9. Куда дальше

- [Внешняя игра с собственной точкой входа](../examples/external-game.md)
- [Жизненный цикл приложения](core/app-lifecycle.md) и [урок о цикле кадра](../course/c1-architecture/game-loop.md)
- [Флаги приложения, параметры сборки и переменные окружения](reference/cli-cmake-env.md)
