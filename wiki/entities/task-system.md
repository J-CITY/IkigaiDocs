---
type: entity
title: TaskSystem и пул потоков (work stealing)
tags: [core, open-question]
created: 2026-11-08
updated: 2026-11-24
sources: [raw/research/01-core-ecs-lifecycle.md]
verified_at: c5ac025c
---

# TaskSystem и пул потоков

Проверено по коду на коммите c5ac025c. Подробная страница: `handbook/engine/core/tasks.md`. Связано: [[coroutine-scheduler]], [[ecs-world]], [[app-lifecycle]].

## Факты

- Фасад `TaskSystem`: `setup/initialize/terminate`, `createJobBatch/submit/close/cancel/wait`, `dispatch`, `dispatchIo`, `submit(name, ...)`, `parallelFor`, `waitSync`: `src/engine/taskModule/taskSystem.h:23-117`, `:119-186`.
- Три пула: кадр `max(hardware - 2, 1)`, фон 2, I/O 2 с лимитом 16 незавершённых задач (проверка `executor.getUnfinishedWorkCount() >= 16` в `dispatchImpl`, `src/engine/taskModule/taskSystem.cpp:268`; счётчик - `InflightCounter`, `src/engine/taskModule/task.cpp:907-909`, включает выполняющиеся задачи, это не длина очереди): `src/engine/taskModule/taskSystem.cpp:130-158`, `:9-10`.
- Статус - поле объекта `mStatus` (`START/ACTIVE/SUSPEND/TERMINANED/STOPPING`), переходы под мьютексом: `src/engine/taskModule/taskSystem.h:16`, `:91`, `src/engine/taskModule/taskSystem.cpp:130-208`.
- Остановка: закрытие приёма, `stop_source`, отмена ожидающих, остановка пулов; запрещена из колбэков: `src/engine/taskModule/taskSystem.cpp:174-208`, `src/engine/taskModule/task.cpp:688-727`. `Core::~Core` вызывает `terminate` до остановки рендера: `src/engine/coreModule/core/core.cpp:513-518`.
- Планирование `PoolState::schedule`: `threadID >= 0` - bound (`% N`), `< 0` - unbound с round-robin и кражей; `inflight++` при планировании; upstream -> `mWaitingTasks` + `continueWith`: `src/engine/taskModule/task.cpp:796-838`, `:849-891`.
- Задания `JobBatch` лежат в **одной общей очереди пула** `mReadyJobs` (`src/engine/taskModule/task.cpp:127`, `:242`, `:405-408`) и не крадутся; deque и кража с хвоста (`tryPopBack`, `:1098-1117`) - только для обычных unbound `Task`.
- У `Thread` две очереди: `mBoundQueue` и `mUnboundQueue` (хозяин спереди, воры сзади): `src/engine/taskModule/task.h:53-99`, `src/engine/taskModule/safeQueue.h:16-47`.
- Цикл рабочего: bound, unbound, задание батча (`popJob`), кража из хвоста чужих unbound, сон на общем condvar (без таймаута): `src/engine/taskModule/task.cpp:1163-1181`, `:1088-1117`, `:101-115`.
- Пробуждение: unbound-задача - `notify_one`, bound - `notify_all`, готовое задание батча - `notify_one`: `src/engine/taskModule/task.cpp:1043`, `:251-253`.
- `JobBatch`: `createJobBatch/submit/close/wait/cancel`, предшественники только закрытые, `wait` помогает выполнять задания, отмена при провале предшественника: `src/engine/taskModule/jobBatch.h:15-48`, `src/engine/taskModule/task.cpp:212-390`, `:410-448`.
- `BackgroundTicket`/`BackgroundResult` и причины отказа (`QueueFull`, `Stopping`, ...): `src/engine/taskModule/backgroundTicket.h:8-52`, `src/engine/taskModule/taskSystem.cpp:77-99`, `:234-281`.
- `Task<F>::execute` помечает задачу завершённой RAII-guard-ом и при исключении: `src/engine/taskModule/task.h:147-157`; `runQueuedTask` ловит всё, отменяет и пишет в `std::cerr`: `src/engine/taskModule/task.cpp:1119-1144`.
- `Future<T>`: деструктор вызывает `get()` (блокирует) и логирует исключение: `src/engine/taskModule/task.h:178-208`.
- `parallelFor`: inline при вызове с рабочего потока кадра или нуле потоков; иначе куски, ожидание, проброс первого исключения: `src/engine/taskModule/taskSystem.h:119-186`.
- Потребители `JobBatch`: ECS-батчи (`src/engine/coreModule/ecs/systemBatchExecutor.cpp:31-74`), `parallelForSystem` (`src/engine/coreModule/ecs/systemParallelFor.cpp:47-101`), частицы (`src/engine/coreModule/ecs/systems/particleSimulationSystem.cpp:67-95`), frustum cull (`src/engine/renderModule/spatial/frustumVisibility.cpp:61-80`).
- Потребители `dispatch/dispatchIo`: чтение файлов (`src/engine/resourceModule/fileSystem/fileSystem.cpp:576-587`), импорт модели (`src/engine/resourceModule/modelManager.cpp:66`), манифест пака (`src/engine/resourceModule/resourcePackManager.cpp:466`), разрушения (`src/engine/coreModule/ecs/systems/destructionSystem.cpp:96-106`), поверхности (`src/engine/coreModule/ecs/surface/surfaceJob.cpp:10-20`).
- Emscripten: пул не создаётся, `SystemBatchExecutor` пуст: `src/engine/coreModule/core/core.cpp:362-365`, `src/engine/coreModule/ecs/systemBatchExecutor.cpp:32-35`.
- `TaskBorrowScope` различает заимствующие и «оторванные» задачи: `src/engine/utilsModule/taskBorrowScope.h:6-31`.

## История изменений

С черновика (10bd289) модуль переписан: `JobBatch`, `BackgroundTicket`, третий (I/O) пул, статус как поле, управляемая остановка с отменой очередей, `TaskBorrowScope`; `waitSync` из `App` убран; ECS-батчи идут через инъектируемый `SystemBatchExecutor` и `JobBatch`, а не `submit` + `Future`.

- Снято как исправленное: двойной `setup` (пулы создаются без потоков, `setup(n)` один раз); `notify_all` на каждую задачу; таймаут сна 2 мс; потеря исключения в `parallelFor` (теперь пробрасывается); `waitSync` и загрузчики (загрузчики используют `dispatch`/`dispatchIo`, барьера в кадре нет).
- Отчёт о «мёртвом коде» `submitInNewThread` подтверждён: `mNewThreadExecutor` не создаётся, `addTaskInNewThread` бросает `logic_error` (`src/engine/taskModule/taskSystem.cpp:291-294`).

## Открытые вопросы

- `submit(name, ...)` с `Future` и upstream-цепочки в production не используются (`src/`).
- Шаблон `submitInNewThread` не инстанцируется и по тексту не скомпилировался бы (`src/engine/taskModule/taskSystem.h:72-84`); кандидат на удаление только по выбору владельца.
- Тесты: `testModule/unit/task/main.cpp:43-82` покрывает `dispatch`, сумму через `JobBatch` и `parallelFor`; `dispatchIo` и очереди с upstream не покрыты.
