---
title: Внешняя игра на C++ с GameModule
description: Два файла, отдельная сборка и проверка первого игрового кадра
verified_at: ebeca4c9
---

# Внешняя игра на C++ с GameModule

Запустим движок со своей функцией `main`. На первом игровом кадре она напечатает `dt` в секундах. Пользователь сможет выбрать сцену через привычный `--scene`. Исходники примера лежат в каталоге `docs/handbook/examples/mini-game/`.

## 1. Присоедините игру к цели

Файл [CMakeLists.txt](mini-game/CMakeLists.txt) добавляет исходник к существующей цели. Из корневого `CMakeLists.txt:L60-L70` видно, откуда берётся её имя. Движок удаляет штатный `src/main.cpp` из списка исходников, задаёт `IKIGAI_GAME_TARGET` и вызывает `add_subdirectory` для проекта игры.

```cmake
# Loaded by IkigaiEngine after the platform target has been created.
target_sources(${IKIGAI_GAME_TARGET} PRIVATE "${CMAKE_CURRENT_SOURCE_DIR}/main.cpp")
```

Настраивайте **корневой** проект движка. Подкаталог игры получает целевую платформу, пути заголовков и библиотеки от родителя. Вариант рассчитан на Windows, macOS и Linux с включённым приложением и выключенным `IKIGAI_BUILD_TEST_MODULE`.

## 2. Задайте поведение процесса

Полный [main.cpp](mini-game/main.cpp) включает SDL при соответствующей сборке и устанавливает обработчик аварий. Вот точка входа (`docs/handbook/examples/mini-game/main.cpp:L20-L26`).

```cpp
int main(int argc, char* argv[]) {
	IKIGAI::UTILS::CRASH::install();
	IKIGAI::CORE::PlatformContext platform {};
	platform.game.initialScene = "scenes/multi-light-demo.json";
	platform.game.update = UpdateScene;
	return IKIGAI::CORE::RunApplication(argc, argv, platform);
}
```

Указатель `game.update` принимает ссылку на сцену и `double`. Для печати времени достаточно объявления класса `Scene`. Если понадобится получить объекты сцены, подключите её определение. Пример не сохраняет ссылку между вызовами. После смены уровня движок передаст уже другую сцену.

## 3. Соберите отдельно от редактора

Сначала подготовьте [окружение](../engine/getting-started.md). Команды для PowerShell выполняются из корня движка. Каталог `build/lesson-game` должен относиться именно к этому примеру.

```powershell
cmake --preset windows -B build/lesson-game `
  -DIKIGAI_GAME_PROJECT="$PWD/docs/handbook/examples/mini-game" `
  -DENGINE_RUNTIME_OUTPUT_DIRECTORY="$PWD/build/lesson-game/runtime" `
  -DUSE_EDITOR=OFF -DUSE_NETWORK=OFF -DUSE_OPENGL=ON -DUSE_VULKAN=OFF `
  -DENGINE_WIN_SUBSYSTEM=console -DIKIGAI_BUILD_TEST_MODULE=OFF `
  -DPython3_EXECUTABLE="$PWD/.venv/Scripts/python.exe"
cmake --build build/lesson-game --config Release --target IkigaiEngine
.\build\lesson-game\runtime\Release\IkigaiEngine.exe --render-backend=opengl
```

`-B` отделяет проект Visual Studio и кэш. `ENGINE_RUNTIME_OUTPUT_DIRECTORY` отделяет исполняемые файлы, к пути добавляется конфигурация (`cmake/OutputDirectories.cmake:L5-L16`). Консоль нужна для наглядности (`cmake/windows/CMakeLists.txt:L194-L204`). В примере нет сетевых запросов.

**Ожидаемый результат.** Откроется `multi-light-demo.json`. В консоли один раз появится `GameModule: first update, dt = … s`. Значение зависит от кадра. Затем повторите запуск с аргументом `--scene=scenes/scene.json`. Должен открыться куб. `game.initialScene` задаёт начальное значение до разбора CLI (`src/engine/coreModule/core/application.cpp:L111-L134`).

## 4. Что происходит в кадре

```mermaid
sequenceDiagram
    participant G as main игры
    participant A as RunApplication
    participant C as Core
    participant F as App
    G->>A: PlatformContext с GameModule
    A->>A: initialScene, затем разбор аргументов
    A->>C: создание App и Core
    C->>C: монтирование и выбор графа
    A->>F: запрос сцены и run
    F->>G: update(Scene&, dt) при доступной сцене
```

- В самостоятельной игре вызов идёт при наличии незаблокированной сцены вне редактирования и Play (`src/engine/coreModule/core/app.cpp:L249-L258`).
- В режиме Play вызов зависит от запроса симуляции. Пауза с ручным шагом даёт один `fixedDt` (`src/engine/coreModule/core/app.cpp:L294-L314`). За обычный кадр может быть несколько шагов физики. Не считайте вызовы `game.update` тиками физики.
- Для собственных систем есть `game.registerSystems`. Регистрация применяется к основному миру и при создании мира Play (`src/engine/coreModule/core/core.cpp:L477-L484`, `src/engine/coreModule/core/core.cpp:L607-L609`). Полученный менеджер относится к конкретному миру.

## 5. Почему исчезли ресурсы игры

В примере `game.mountContent` оставлен пустым. Если установить его, в ветке распакованных ресурсов `Core` подключит только `MountEngineAssets` вместо полного `MountLooseAssets`. Затем движок вызовет обработчик игры до чтения настроек рендера. Пустая функция и нулевой указатель дадут **разный** набор файлов. Отдельно учитывайте ветку восстановленного релиза (`src/engine/coreModule/core/core.cpp:L176-L188`, `src/engine/coreModule/core/core.cpp:L225-L244`).

См. [монтирование VFS](../engine/resources/vfs.md), [цикл кадра](../course/c1-architecture/game-loop.md) и [обработку аргументов](../engine/reference/cli-cmake-env.md).
