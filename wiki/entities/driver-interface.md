---
type: entity
title: DriverInterface (RHI) и выбор бэкенда
tags: [rendering]
created: 2026-11-08
updated: 2026-11-24
sources: [raw/research/05-render-backends.md]
verified_at: c5ac025c
---

# DriverInterface (RHI)

Подробная страница: `handbook/engine/rendering/rhi.md`. Пути от корня репозитория.

## Факты

- `DriverInterface` - абстрактный класс: `src/engine/renderModule/backends/interface/driverInterface.h:L104-L549`.
- `RenderSettings`: enum `Backend {OPENGL, VULKAN, DIRECTX12, METAL}`, `PresentMode {DEFAULT, FIFO, MAILBOX, IMMEDIATE}`, `Execution {IMMEDIATE, DEFERRED, THREADED, PIPELINED}`, `framesInFlight`, serdepp-поля с `default_`: `src/engine/renderModule/backends/interface/driverInterface.h:L70-L102`. Статический `DriverInterface::settings`: `src/engine/renderModule/backends/interface/driverInterface.h:L530`.
- 12 битов `Dirty` (VIEWPORT ... PIPELINE) в `std::bitset`: `src/engine/renderModule/backends/interface/driverInterface.h:L106-L131`. `setVertexStreams` ставит `VERTEX_BUFFER` и, при смене ключа раскладки, `PIPELINE`: `src/engine/renderModule/backends/interface/driverInterface.h:L201-L210`. Бит `Dirty::PIPELINE` только принудительно перепривязывает pipeline (начало кадра, после dispatch, после RT, смена раскладки потоков: `src/engine/renderModule/backends/vk/driverVk.cpp:L992`, `:L3082`, `src/engine/renderModule/backends/vk/rayTracingVk.cpp:L1165`); читает его один Vulkan (`src/engine/renderModule/backends/vk/driverVk.cpp:L1634-L1650`), там на каждом draw сравнивается полный `PipelineKey`; DX12, Metal и GL бит не читают.
- `draw(DrawArguments)` по умолчанию бросает при `baseVertex/firstInstance`: `src/engine/renderModule/backends/interface/driverInterface.h:L216-L226`.
- Хуки графа `renderGraphBarrier`, `renderGraphImageBarrier`, `renderGraphBufferBarrier` по умолчанию **бросают `std::logic_error`**: `src/engine/renderModule/backends/interface/driverInterface.cpp:L215-L233`. Переопределяют только VK (`src/engine/renderModule/backends/vk/driverVk.h:L447-L449`) и DX12 (`src/engine/renderModule/backends/dx12/driverDx12.h:L157-L159`).
- Present-split (`presentFrame/waitForPresentedFrame/finishPresent/presentedFrameWait`) по умолчанию бросают `std::logic_error`: `src/engine/renderModule/backends/interface/driverInterface.cpp:L199-L213`.
- Отказоустойчивость: `isDeviceLost`, `hasGpuFailure`, `drainForShutdown`, `rethrowRenderException`, `watchGpuWait` (watchdog на нативные ожидания): `src/engine/renderModule/backends/interface/driverInterface.h:L167-L176`, `src/engine/renderModule/backends/interface/driverInterface.cpp:L262-L287`.
- Исключения «unsupported»: `UnsupportedGpuFeature` (`src/engine/renderModule/backends/interface/gpuFeatures.h:L69-L72`), `UnsupportedRayTracing`, `UnsupportedUpscaler`, `UnsupportedFrameGeneration`; но AS/RT/compute-program методы бросают просто `std::runtime_error` (`src/engine/renderModule/backends/interface/driverInterface.h:L430-L460`). Единообразия нет.
- `BindlessResourceTable`: фиксированная ёмкость, слот 0 - default, `release` оставляет «надгробие» и увеличивает `generation`; новое - `recycle` возвращает индекс в `reusableIndices`, только драйвер и только после завершения использования: `src/engine/renderModule/backends/interface/bindlessInterface.h:L31-L48`, `src/engine/renderModule/backends/interface/driverInterface.cpp:L64-L140`.
- `registerBindlessTexture/Buffer` проверяют `bindlessCapabilities()` и лимит: `src/engine/renderModule/backends/interface/driverInterface.h:L279-L299`.
- Токен завершения: `GpuCompletionToken{Domain, Value}`, `GpuCompletionSource::submitted/completed`: `src/engine/renderModule/frame/gpuCompletion.h:L6-L27`. `waitForCompletion` по умолчанию бросает, если не завершён: `src/engine/renderModule/backends/interface/driverInterface.cpp:L254-L260`.
- Саморегистрация: GL `src/engine/renderModule/backends/gl/driverGl.cpp:L962-L969`, VK `src/engine/renderModule/backends/vk/driverVk.cpp:L3401-L3408`, DX12 `src/engine/renderModule/backends/dx12/driverDx12.cpp:L2831-L2838`, Metal `src/engine/renderModule/backends/metal/driverMetal.mm:L144-L149`. `IsBackendCompiled` = наличие в реестре: `src/engine/renderModule/backends/driverFactory.cpp:L79-L81`.
- `ResolveRenderBackend`: `src/engine/renderModule/backends/driverFactory.cpp:L215-L290`; fallback на единственный скомпилированный бэкенд при отсутствии CLI-выбора (`:L239-L256`); `FramesInFlight` 1..4 из pipeline JSON (`:L258-L270`); не-immediate => VK/DX12 (`:L278-L281`); threaded/pipelined => Windows (`:L282-L286`).
- Без override `framesInFlight` = 2 для pipelined, иначе 1: `src/engine/renderModule/backends/driverFactory.cpp:L277`.
- Bindless-возможности: GL 128/0 (`src/engine/renderModule/backends/gl/driverGl.cpp:L892-L898`), DX12 128/64, Tier>=2 (`src/engine/renderModule/backends/dx12/driverDx12.cpp:L2561-L2568`), Metal 128/64 при Tier 2, `runtimeArrays = true` (`src/engine/renderModule/backends/metal/driverMetal.mm:L1428-L1431`), VK из `Vulkan12Features` (`src/engine/renderModule/backends/vk/driverVk.cpp:L628-L636`).
- DX12 `BufferInt64Atomics` всегда `false`: `src/engine/renderModule/backends/dx12/gpuDrivenDx12.cpp:L91-L94`.
- GPU timestamps, `hasGraphComputeQueue`, `createUpscaler`, `createFrameGeneration`, `traceRays`, хуки графа: переопределены только в VK и DX12 (`src/engine/renderModule/backends/vk/driverVk.h`, `src/engine/renderModule/backends/dx12/driverDx12.h`).
- GPU-driven API (`gpuFeatures`, indirect draw/dispatch, fill/copy/readback) реализует и Metal (коммит `f7d0a508`): `src/engine/renderModule/backends/metal/gpuDrivenMetal.mm:L127-L568`; compute-программы, acceleration structures и ray query на Metal - `src/engine/renderModule/backends/metal/programMetal.mm:L305-L405`, `src/engine/renderModule/backends/metal/rayAsMetal.mm:L190-L284`, `src/engine/renderModule/backends/metal/driverMetal.mm:L1413-L1426` (RT-пайплайна нет).

## История изменений

- Удалено из черновика: «pipelined => upscaler/framegen OFF» (проверки нет).
- Добавлено: хуки `renderGraphImageBarrier`/`renderGraphBufferBarrier`, device-health API, `clearIntColorAttachment`, `requestBufferReadback`, `recycle` bindless-слотов.
- Исправлено после повторной проверки: «Metal без GPU-driven API» неверно (теперь есть); «`Dirty::PIPELINE` = ключ PSO изменился» неверно (только принудительная перепривязка, читает один Vulkan).
- Закрыт вопрос «как `GameRenderer` избегает `renderGraphBarrier` на GL/Metal»: явный граф запрещён на них адаптером, а legacy-режим барьеров не выдаёт (`src/engine/renderModule/renderGraph/pipelineGraphAdapter.cpp:L183-L203`).

## Открытые вопросы

- Mesh shaders: нет в `ShaderType` по прежней проверке, не перепроверялось.

Связанные: [[backend-opengl]], [[backend-metal]], [[backend-vulkan]], [[backend-dx12]], [[render-graph-compilation]], [[upscaling-framegen]].
