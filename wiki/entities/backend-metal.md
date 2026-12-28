---
type: entity
title: Бэкенд Metal (DriverMetal)
tags: [rendering, open-question, experimental]
created: 2026-11-08
updated: 2026-11-24
sources: [raw/research/05-render-backends.md]
verified_at: c5ac025c
---

# Бэкенд Metal

Подробная страница: `handbook/engine/rendering/backend-metal.md`. **Metal не проверялся на этой машине** (Windows): ни тестов в `testModule/`, ни скриптов в `utils/tests/`, использующих Metal, не найдено; код читался, не запускался.

## Факты

- `CAMetalLayer` из окна SDL, `BGRA8Unorm`, `framebufferOnly`, `maximumDrawableCount = 3`: `src/engine/renderModule/backends/metal/driverMetal.mm:L189-L216`.
- `dispatch_semaphore_create(1)`: `src/engine/renderModule/backends/metal/driverMetal.mm:L202`; `begin()` ждёт семафор, берёт `nextDrawable`, создаёт command buffer, обнуляет арену uniform'ов: `src/engine/renderModule/backends/metal/driverMetal.mm:L218-L238`.
- `end()`: `presentDrawable`, completed handler сигналит семафор, токен `completed` только при статусе `Completed`: `src/engine/renderModule/backends/metal/driverMetal.mm:L307-L337`. `submit()` = ImGui + `end(); begin();`: `src/engine/renderModule/backends/metal/driverMetal.mm:L339-L355`.
- `waitForCompletion` коммитит пустой command buffer и ждёт: `src/engine/renderModule/backends/metal/driverMetal.mm:L357-L369`.
- `snapshotUniform`: арена Shared >= 1 MiB, выравнивание 256: `src/engine/renderModule/backends/metal/driverMetal.mm:L827-L844`.
- Bindless: Tier 2 argument buffers, 128 текстур / 64 буфера, `runtimeArrays = true`, жёстко: `src/engine/renderModule/backends/metal/driverMetal.mm:L1428-L1431`. `bindArgumentResources` режет страницу `Shared` (>= 64 КиБ) на срезы, а не выделяет буфер на draw; `MTLArgumentEncoder` кэшируется в `ShaderMetal::argumentEncoder`: `src/engine/renderModule/backends/metal/driverMetal.mm:L1433-L1488`, `src/engine/renderModule/backends/metal/shaderMetal.mm:L108-L114`.
- Карта буферов: bindless=19, push=30, потоки 0 и 16-18, tess 20-29: `src/engine/renderModule/backends/metal/metalBindings.h:L22-L46`. `MetalBufferIndexForBinding` = `binding+1`, потолок 19.
- Сэмплеры уплотняются, лимит 16 на стадию: `src/engine/renderModule/backends/metal/metalBindings.h:L9-L18`.
- MSL: `CompilerMSL`, версия 2.4, argument buffers Tier2 для bindless; замена `unknown` на `kernel` только для geometry: `src/engine/renderModule/backends/metal/shaderMetal.mm:L256-L286`, `:L365-L370`.
- Tessellation/geometry эмулируются compute-ядрами в `encodePreDraw`: `src/engine/renderModule/backends/metal/driverMetal.mm:L1059-L1127`; `draw(DrawArguments)` отвергает base offsets для них: `src/engine/renderModule/backends/metal/driverMetal.mm:L1490-L1499`.
- Ключ PSO: `std::ostringstream` + `std::map<std::string, ...>` на каждый draw, `setRenderPipelineState` каждый раз; `Dirty::PIPELINE` Metal не читает: `src/engine/renderModule/backends/metal/driverMetal.mm:L546-L577`, `:L579-L680`.
- GPU-driven (коммит `f7d0a508`): `gpuFeatures` (Compute, BufferUsageFlags/Transfer/Readback, DrawIndirect, DrawIndirectCount на Apple4+), fill/copy compute-ядрами, синхронный и асинхронный readback буфера, `drawIndexedIndirect` (цикл по draw), `drawIndexedIndirectCount` через ICB, `dispatch`/`dispatchIndirect`: `src/engine/renderModule/backends/metal/gpuDrivenMetal.mm:L127-L568`.
- Compute-программы и ray query из SPIR-V: `src/engine/renderModule/backends/metal/programMetal.mm:L305-L405`; AS (BLAS/TLAS, refit): `src/engine/renderModule/backends/metal/rayAsMetal.mm:L190-L284`; `rayTracingCapabilities` под `USE_RAY_TRACING`: `src/engine/renderModule/backends/metal/driverMetal.mm:L1413-L1426`. RT-пайплайна и `traceRays` нет.
- `readTexture` синхронный (blit + `waitUntilCompleted`): `src/engine/renderModule/backends/metal/driverMetal.mm:L252-L305`.
- `maxFragmentSampledTextures` 31, `supportsVertexPulling` true: `src/engine/renderModule/backends/metal/driverMetal.h:L93-L98`.
- Нет переопределений: timestamps, upscalers, framegen, хуки render graph (`renderGraphBarrier`, `renderGraphImageBarrier` бросают `logic_error`: `src/engine/renderModule/backends/interface/driverInterface.cpp:L215-L221`), `setStorageImage`, `readIntTexture`, `traceRays`.
- Регистрация: `src/engine/renderModule/backends/metal/driverMetal.mm:L144-L149`.

## История изменений

- Удалено: «нет `gpuFeatures` и GPU-driven API» и «`bindArgumentResources` выделяет новый argument buffer на draw» - после `f7d0a508` оба неверны.
- Добавлено: compute-программы, ray query и AS на Metal, ICB-путь `drawIndexedIndirectCount`, ключ PSO строкой на каждый draw.
- Сдвинулись все номера строк `driverMetal.mm` (+1..+14) и `shaderMetal.mm` (+9..+36).
- Режимы `DEFERRED/THREADED/PIPELINED` для Metal запрещены (`src/engine/renderModule/backends/driverFactory.cpp:L278-L281`).

## Открытые вопросы

- Реальная работоспособность argument buffers, ICB-пути и ray query не проверена (нет Apple-оборудования и тестов).
- Подозрение (сохранено): `MetalBufferIndexForBinding` для `binding+1 >= 20` даёт 19, совпадая с индексом argument buffer (`src/engine/renderModule/backends/metal/metalBindings.h:L40-L46`).

Связанные: [[driver-interface]], [[backend-opengl]], [[shader-pipeline]].
