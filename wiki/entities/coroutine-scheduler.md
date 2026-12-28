---
type: entity
title: Корутины и Scheduler
tags: [core, open-question, suspected-defect]
created: 2026-11-08
updated: 2026-11-23
sources: [raw/research/01-core-ecs-lifecycle.md]
verified_at: 3d53a5a6
---

# Корутины и Scheduler

Проверено по коду на коммите 3d53a5a6. Подробная страница: `handbook/engine/core/coroutines.md`. Связано: [[scene-manager]], [[task-system]], [[app-lifecycle]]. Файлы `src/engine/coroutineModule/*` не менялись с черновика, изменились клиенты.

## Факты

- `Task<T>` - ленивый move-only тип, `initial_suspend` и `final_suspend` = `suspend_always`, `co_await` только на rvalue: `src/engine/coroutineModule/task.h:25-41`, `:67-134`.
- Результат (`exception_ptr`, `optional<T>`) лежит в отдельном `shared_ptr<ResultBase>` и переживает фрейм: `src/engine/coroutineModule/task.h:17-28`, `:94-123`.
- Вложенный `co_await` не использует symmetric transfer: `await_suspend` возвращает `void` и регистрирует ребёнка в планировщике: `src/engine/coroutineModule/task.h:108-112`, `src/engine/coroutineModule/scheduler.cpp:399-407`.
- `Scheduler::tick`: `src/engine/coroutineModule/scheduler.cpp:251-305`: проверки, часы, `drainCancelled`, `nextFrame` -> `ready`, таймеры, цикл возобновлений до `maxResumesPerFrame` или `frameBudget`, разбор исхода.
- Бюджет проверяется перед каждым возобновлением; перерасход считается в `stepOverruns`: `src/engine/coroutineModule/scheduler.cpp:272-287`.
- Очереди: `ready`/`nextFrame` - `std::list<id>`, таймеры - две `multimap<double,id>`: `src/engine/coroutineModule/scheduler.cpp:31-33`, `:45-60`.
- Часы: `tick(gameDt, realDt)`; в `App` это `frameDt` и `getDeltaTimeUnscaled`: `src/engine/coreModule/core/app.cpp:140-146`, `src/engine/utilsModule/time/time.cpp:15-17`.
- Awaitables: `NextFrame`, `WaitForSeconds(s, Game|Real)`, `YieldIfBudgetExceeded`: `src/engine/coroutineModule/awaitables.h:8-55`; реализации `src/engine/coroutineModule/scheduler.cpp:408-442`.
- Чужой awaitable: `running()` бросает (`:68-73`); фрейм без очереди -> `Failed` «Unsupported awaitable» (`:293-296`).
- Отмена - флаг по цепочке детей; `drainCancelled` уничтожает фреймы без рекурсии, линейно ищет помеченные узлы: `src/engine/coroutineModule/scheduler.cpp:103-110`, `:149-168`.
- `finish`: убирает узел до пользовательских деструкторов, ставит родителя в `ready`, вызывает `ErrorHandler`: `src/engine/coroutineModule/scheduler.cpp:113-148`.
- Дочерняя задача наследует имя родителя: `src/engine/coroutineModule/scheduler.cpp:405-406`.
- `TaskHandle` не владеет фреймом, переживает планировщик, проверяет поток: `src/engine/coroutineModule/taskHandle.h:12-51`, `src/engine/coroutineModule/scheduler.cpp:361-396`.
- `CoroutineScope` отменяет задачи в деструкторе: `src/engine/coroutineModule/coroutineScope.cpp:9-23`, `coroutineScope.h:9-38`.
- Планировщик создаётся в `Core::Core` рядом с `TaskSystem`, обработчик ошибок пишет `LOG_ERROR`: `src/engine/coreModule/core/core.cpp:340-350`; `shutdown()` перед остановкой пула и рендера: `:496-505`.
- `SchedulerConfig`: 2 мс, 1024; `setConfig` вне модуля не вызывается: `scheduler.h:12-15`.
- Клиенты: `SceneManager` (`src/engine/sceneModule/sceneLoading.cpp:83`, `:381`, `:469`), `ResourceRequests::Produce` (`src/engine/resourceModule/resourceRequest.h:93-112`), `File::readAllTask` (`src/engine/resourceModule/fileSystem/fileSystem.cpp:540-603`), `HoldResource` (`src/engine/coreModule/core/sceneResourcePreparation.cpp:35-47`), `AwaitRender` (`src/engine/renderModule/executors/renderThread.cpp:8-16`).
- Мост с пулом задач: импорт модели через `TaskSystem::dispatch` и опрос `ticket.ready()` раз в кадр (`src/engine/resourceModule/modelManager.cpp:64-70`); чтение файла через `dispatchIo` (`src/engine/resourceModule/fileSystem/fileSystem.cpp:576-587`); `createResourceTask` по умолчанию - `YieldIfBudgetExceeded` + загрузка на главном потоке (`src/engine/resourceModule/resourceManager.h:236-243`).

## История изменений

С черновика (10bd289): модуль корутин не менялся. Изменились клиенты: `readAllTask` теперь читает файл на I/O-пуле и опрашивает тикет (на Emscripten по-прежнему кусками с `NextFrame`); `HoldResource` переехал в `coreModule/core/sceneResourcePreparation.cpp`; `createResourceTask` по умолчанию больше не уходит в пул.

- Снято как исправленное: подозрение «`readAllTask` делает `NextFrame` на каждый 64 КБ чанк» (нативные сборки, `src/engine/resourceModule/fileSystem/fileSystem.cpp:540-599`).
- Отчёт: `Scheduler` на `scheduler.h` строка 232 (в файле 85 строк) - класс на `src/engine/coroutineModule/scheduler.h:38-84`.
- Подтверждено: два механизма отмены (разрушение фрейма планировщиком и кооперативный `ResourceLoadControl::check`, `src/engine/resourceModule/resourceRequest.h:15-22`); опрос вместо уведомления в `ResourceRequest::Wait` (`:56-70`).
- `docs/coroutines.md`, `docs/coroutines-plan.md` отсутствуют.

## Открытые вопросы

- `frameBudget = 0` проходит валидацию (`src/engine/coroutineModule/scheduler.cpp:15`), но блокирует цикл (`:274`).
- `Scene::coroutines()` без вызовов (`src/engine/sceneModule/scene.cpp:117-125`): scope сцены не используется.
- `Scheduler::stats()`/`tasks()` вне модуля не вызываются.
- `drainCancelled` - линейный скан узлов при каждом наличии отмены (`src/engine/coroutineModule/scheduler.cpp:153`); влияние при тысячах задач не измерено.
