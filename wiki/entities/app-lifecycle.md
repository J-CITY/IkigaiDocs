---
type: entity
title: Жизненный цикл приложения (App, Core, main loop)
tags: [core]
created: 2026-11-08
updated: 2026-11-23
sources: [raw/research/01-core-ecs-lifecycle.md]
verified_at: 3d53a5a6
---

# Жизненный цикл приложения

Проверено по коду на коммите 3d53a5a6. Пути от корня репозитория. Подробная страница: `handbook/engine/core/app-lifecycle.md`.

## Факты

- `main()` ставит crash-handler, собирает `PlatformContext` (редактор при `USE_EDITOR`) и вызывает `IKIGAI::CORE::RunApplication`; под `OCULUS` не компилируется: `src/main.cpp:12-22`, `:7`.
- Quest-вход `android_main` вызывает `RunApplication(0, nullptr, { app })`: `src/platform/quest/android_main.cpp:4-6`.
- `RunApplication` принимает `PlatformContext` с полем `game`. Перед разбором аргументов берётся `game.initialScene`, если оно задано. Игра может расширить парсер через `registerArguments`. Справка возвращает 0, ошибка разбора — 2 (`src/engine/coreModule/core/application.cpp:L111-L134`).
- [Внешняя точка входа](../../handbook/examples/external-game.md) использует [[game-module]]. Для подготовленной сцены порядок вызовов см. `src/engine/coreModule/core/application.cpp:L157-L166`.
- В начале кадра `App` запоминает паузу и забирает запрос ручного шага. На паузе игровое время корутин равно нулю или одному `fixedDt`, а немасштабированное время идёт дальше (`src/engine/coreModule/core/app.cpp:L205-L215`). При паузе и на границе возобновления остаток накопителя очищается. Ручной шаг подставляет `dt=fixedDt`. Симуляция требует доступной сцены вне режима редактирования и без блокировки (`src/engine/coreModule/core/app.cpp:L294-L316`).
- Fixed dt по умолчанию `1.0/50.0` (`src/engine/utilsModule/time/time.h:38`); `frameDt = min(dt, 0.1) * scale` (`time.h:39`, `src/engine/utilsModule/time/time.cpp:15-17`).
- `Scene::simulateFixedStep` вызывает `fixedUpdate` и фазу `FixedUpdate`, затем при наличии симуляции выполняет включённые шаги 3D и 2D и завершает `finishFixedUpdate`. В `simulateFrame` после `Update` и `update` предусмотрена фаза `Present`, затем `lateUpdate` и `LateUpdate` (`src/engine/sceneModule/scene.cpp:L249-L279`).
- После fixed-шагов при доступной симуляции `beginInputFrame`, `prepareMaps` и `resolve` обрабатывают ввод один раз за кадр. Учитывается захват клавиатуры интерфейсом редактора. Для Quest подготавливаются контроллеры. При переходе без симуляции `updateLoadingScene` получает немасштабированное время (`src/engine/coreModule/core/app.cpp:L337-L368`).
- На desktop `App` проверяет, разрешён ли показ, и вызывает `beginFrame`, рендер превью и `renderScene`. Передача команд и сохранение предыдущих трансформаций могут перекрываться (`src/engine/coreModule/core/app.cpp:L371-L431`). На Quest каждый глаз обрабатывается отдельно, с ветками Vulkan и GLES (`src/engine/coreModule/core/app.cpp:L440-L469`). В `postUpdate` есть отдельная отправка команд OpenGL, завершение ввода и уведомление о показе (`src/engine/coreModule/core/app.cpp:L472-L507`).
- Редактор начинает остановку, сбрасываются аудиособытия, watcher и сеть. `SceneManager` завершает загрузку и Play, затем останавливаются корутины и присоединяются рабочие потоки. Они ещё могут держать обращения к загрузчикам, сценам и GPU. После ожидания снимков останавливаются рендер и показ. Затем освобождаются UI, скрипты, сцена, мир и графические сервисы (`src/engine/coreModule/core/core.cpp:L612-L676`).
- `ServiceManager` переехал в `utilsModule`: статическая `std::map<type_index, std::any>` + `std::mutex`, сырые указатели: `src/engine/utilsModule/serviceManager.h:13-38`; `src/engine/resourceModule/serviceManager.h` - совместимый заголовок.
- Настройки окна читаются при наличии `/Configs/window.json` (`src/engine/coreModule/core/core.cpp:L314-L322`). Для стереокадра см. [[openxr]].

## История изменений

С черновика (10bd289) изменилось: фазы кадра вынесены из `App::update` в `Scene::simulate*`; `InputActions` отвязан от ECS (карты собирает `App`); ввод карт грузит `Core` (`inputActionStorage`); `App`/`Core` принимают начальную сцену для выбора pipeline до создания драйвера; `TaskSystem::waitSync` из кадра убран; `~Core` останавливает `TaskSystem` отдельным шагом; добавлены редактор-фабрика `PlatformContext::createEditor` и `RENDER_CPU_OVERLAP`.

- Запуск требует активного рендерера (`src/engine/coreModule/core/core.cpp:L550`). В ветке Android используется `androidApp` (`src/engine/coreModule/core/core.cpp:L189-L192`).
- В `runMainLoop` остаётся локальный `static bool init` (`src/engine/coreModule/core/app.cpp:L181-L184`).

## Подозрения и открытые вопросы

- В `~Core` снимается только часть регистраций. Сверяйте срок жизни владельца при использовании сырых указателей (`src/engine/coreModule/core/core.cpp:L492-L495`, `src/engine/coreModule/core/core.cpp:L612-L676`).
- `RunApplication` не ожидает результат `initialSceneLoad` перед входом в цикл (`src/engine/coreModule/core/application.cpp:L161-L166`). Переходами управляет [[scene-manager]].
- Освобождение частично созданного `Core` при исключении в конструкторе - не проверено (комментарий `core.h:187`).
- Включён ли `USE_FILE_WATCHER` в конкретных сборках: опция выключается без `USE_EDITOR`, по умолчанию выключена на ios/web/android/quest (`cmake/EngineOptions.cmake:37-41`).
