---
type: entity
title: Renderer, RenderCommandBuffer, executors и кадр
tags: [rendering]
created: 2026-11-08
updated: 2026-11-23
sources: [raw/research/04-render-frontend-graph.md, raw/research/05-render-backends.md]
verified_at: 3d53a5a6
---

# Renderer, RenderCommandBuffer, executors и FrameContext

Подробно: `handbook/engine/rendering/architecture.md`. Связано: [[game-renderer]], [[app-lifecycle]], frames-in-flight.

## Факты

- `Renderer::push<T>` проверяет поток-владелец, `mShutdown` и состояние кадра (в запечатанный кадр писать нельзя), освобождает завершённые кадры, затем `mExecutor->submit<T>`: `src/engine/renderModule/render.h:L260-L272`.
- `submit<T>`: `T` - агрегат, наследник `CommandHeader`, с nothrow-деструктором; пакет конструируется placement new в arena: `src/engine/renderModule/executors/renderExecutor.h:L25-L40`.
- `OpCode : uint8_t`, значения от `LAMBDA` до `EXIT`; GPU-driven opcode `FILL_BUFFER`, `COPY_BUFFER`, `DRAW_INDEXED_INDIRECT(_COUNT)`, `DISPATCH_INDIRECT`; `CommandHeader{op, size}`: `src/engine/renderModule/commands/renderCommand.h:L8-L58`.
- Всё без своего opcode идёт через `execute(lambda)` = `OpCode::LAMBDA` (`CmdLambda`), включая хуки барьеров render graph: `src/engine/renderModule/render.h:L63-L65`, `:L285-L308`.
- `DispatchRenderCommand`: проверка потока драйвера + `switch` по opcode; без драйвера допустимы только `LAMBDA` и `EXIT`: `src/engine/renderModule/render.cpp:L261-L276`.
- `RenderCommandBuffer`: блоки по 64 КиБ, страницы хранятся до деструктора, рекурсивная запись/воспроизведение запрещены, сбой отменяет всю пачку; умеет `seal()`: `src/engine/renderModule/commands/renderCommandBuffer.cpp:L11-L255`.
- Буфер кадра создаётся с `retainExecuted = true`: воспроизведённые пакеты (и захваченные `shared_ptr`) живут до `retire` после завершения GPU: `src/engine/renderModule/rendererFrame.cpp:L157`, `src/engine/renderModule/commands/renderCommandBuffer.cpp:L178-L194`.
- Executors: `ImmediateExecutor` воспроизводит в `onSubmitted`, `BufferedExecutor` - только в `flush`; базовый класс умеет `detachSealedFrame`: `src/engine/renderModule/executors/renderExecutor.cpp:L44-L74`.
- `RenderThread`: очередь с ёмкостью (включает выполняемую задачу), исключения задач уходят в `promise`; роли `REPLAY` и `GPU_COMPLETION`: `src/engine/renderModule/executors/renderThread.h:L7-L36`, `src/engine/renderModule/executors/renderThread.cpp:L24-L75`.
- `RenderOwner` запоминает поток при конструировании; чужой поток -> `logic_error`; корутины владение не передают: `src/engine/renderModule/frame/renderOwner.cpp:L5-L20`, `src/engine/renderModule/frame/renderOwner.h:L5`.
- `FrameContext::State`: RECORDING -> SEALED -> SUBMITTED -> COMPLETE; `cancelledSubmission` - путь при shutdown: `src/engine/renderModule/frame/frameContext.cpp:L8-L87`.
- `GpuCompletionToken{Domain, Value}`; домен из глобального атомарного счётчика; `completed` монотонно поднимает значение CAS-циклом: `src/engine/renderModule/frame/gpuCompletion.cpp:L9-L41`.
- Режимы `Execution { IMMEDIATE, DEFERRED, THREADED, PIPELINED }`: `src/engine/renderModule/backends/interface/driverInterface.h:L77`. Не-IMMEDIATE -> `BufferedExecutor`; `threaded = THREADED || PIPELINED`: `src/engine/coreModule/core/core.cpp:L325-L333`.
- Валидация: режимы кроме IMMEDIATE - только Vulkan/DX12; THREADED/PIPELINED - только Windows без OCULUS; `FramesInFlight` 1..4, >1 форсирует PIPELINED; по умолчанию 2 при PIPELINED: `src/engine/renderModule/backends/driverFactory.cpp:L258-L286`.
- В `App::update`: `beginFrame`/`renderScene` (`src/engine/coreModule/core/app.cpp:L283-L286`), `submitAsync` кроме OpenGL, при включённом CPU overlap - `submitAsync(prepare)` (`:L288-L306`); для OpenGL `submit()` в `postUpdate` (`:L353-L358`).
- `submitAsync`: ветка с render-потоком (seal, flush либо `replayWhilePreparing`, `presentFrame`, токен; в PIPELINED ещё GPU-wait-поток и `mPendingPresents`) и прямая ветка (лямбда `driver->submit()` + flush): `src/engine/renderModule/rendererFrame.cpp:L209-L333`.
- CPU overlap: `supportsCpuReplayOverlap()` (pipelined VK/DX12), `replayWhilePreparing` воспроизводит отделённый запечатанный буфер на render-потоке, пока producer выполняет `prepare`: `src/engine/renderModule/rendererFrame.cpp:L213-L264`.
- `finishFrame` требует, чтобы токен был больше `mFrameStartSubmission`: `src/engine/renderModule/rendererFrame.cpp:L188-L202`.

## История изменений

- Удалено: «PIPELINED несовместим с upscaler/frame generation» - проверки в `ResolveRenderBackend` больше нет.
- Удалено: явный `TaskSystem::waitSync` в `App::update`.
- Добавлено: `submitAsync(prepare)`, `pollPresent`, `waitForPendingPresent`, запечатывание буфера и `detachSealedFrame`, device-failure-aware `shutdown` (`src/engine/renderModule/rendererFrame.cpp:L380-L453`).
- Остаётся: `RenderThread` - не executor; у PIPELINED есть `mGpuWaitThread` (`src/engine/renderModule/rendererFrame.cpp:L44-L52`).

## Открытые вопросы

- Что делают `presentFrame`, `presentedFrameWait`, `finishPresent` в каждом backend: см. [[backend-vulkan]], [[backend-dx12]].
- Подозрение (память, сохранено): при IMMEDIATE выполненные пакеты кадра держатся до `retire` из-за `retainExecuted` (`src/engine/renderModule/rendererFrame.cpp:L157`).
