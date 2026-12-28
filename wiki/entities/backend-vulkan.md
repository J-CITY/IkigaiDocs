---
type: entity
title: Бэкенд Vulkan (DriverVk)
tags: [rendering, suspected-defect]
created: 2026-11-08
updated: 2026-11-24
sources: [raw/research/05-render-backends.md]
verified_at: c5ac025c
---

# Бэкенд Vulkan

Подробно: `handbook/engine/rendering/backend-vulkan.md`. Пути от корня репозитория.

## Факты

- Класс `DriverVk` (`src/engine/renderModule/backends/vk/driverVk.h:L42`), `vulkan_raii.hpp` + volk; регистрация `src/engine/renderModule/backends/vk/driverVk.cpp:L3401-L3408`.
- Instance: API 1.3 -> 1.2 -> 1.1; validation и sync-validation только в `DEBUG` (`src/engine/renderModule/backends/vk/driverVk.cpp:L401-L478`).
- Устройство: первый discrete GPU, иначе индекс 0; семейство - первое с graphics (`src/engine/renderModule/backends/vk/driverVk.cpp:L517-L540`). Обязательные расширения: swapchain, push descriptor, extended dynamic state 3 (`:L545-L560`).
- VMA: `vmaCreateAllocator`, флаг BDA при AS (`src/engine/renderModule/backends/vk/driverVk.cpp:L738-L754`).
- Async compute очередь и два timeline-семафора только при `pipelined()` + `timelineSemaphore` (`src/engine/renderModule/backends/vk/driverVk.cpp:L594-L616`, `:L799-L812`); передача владения `transferGraphResources` для буферов и образов (`:L1085-L1159`).
- `Frame` индексируется образами swapchain: `minImageCount+1`, при pipelined не меньше `framesInFlight+1` (`src/engine/renderModule/backends/vk/driverVk.cpp:L1988-L1996`, `src/engine/renderModule/backends/vk/driverVk.h:L190-L209`).
- Не-pipelined `submit()` = present + ожидание fence + finishPresent: CPU ждёт GPU каждый кадр (`src/engine/renderModule/backends/vk/driverVk.cpp:L3154-L3158`, `:L1715-L1731`).
- Dynamic rendering, вложения в `eGeneral`, `loadOp = Load` (или `DontCare` после alias-активации) (`src/engine/renderModule/backends/vk/driverVk.cpp:L2170-L2189`); depth-вложение - `eDepthStencilAttachmentOptimal` (`:L2193-L2198`); `VkRenderPass` нет. Layout хранится по подресурсам: `TextureVk::mLayouts` (`src/engine/renderModule/backends/vk/textureVk.cpp:L816-L818`, `:L844-L850`).
- Pipeline: структурный `PipelineKey`, ленивая `mStates`, **дисковый `VkPipelineCache`** (ключ `vendor-device-driver-uuid`, blob до 64 МиБ): `src/engine/renderModule/backends/vk/driverVk.cpp:L209-L292`, `:L1611-L1650`.
- Дескрипторы: новый set выделяется при смене привязок, не на каждый draw: множество `graphics_pipeline_ignore_bindings` пропускает неизменные привязки (`src/engine/renderModule/backends/vk/driverVk.cpp:L2362-L2371`, `:L1670-L1676`; очищается на `:L981`, `:L1649`, `:L3081`); пулы 2048/1024/4096/4096, 512 sets, рост extra-пулов (`:L378-L384`, `:L2491-L2507`); bindless-массивы (`descriptorCount > 1`) пишутся всегда (`:L2436-L2459`). Compute пишет всё на каждый dispatch (`:L3079`).
- Загрузка: `vkCmdUpdateBuffer` до 64 KiB иначе staging + `destroyDeferred` (`src/engine/renderModule/backends/vk/bufferUploadVk.cpp:L27-L51`); uniform - пул snapshot-буферов, слот свободен при `Native.use_count() == 1` (`src/engine/renderModule/backends/vk/uniformBufferVk.cpp:L57-L81`; `BeginFrame/sFrame/sInFlight` удалены); кольца нет.
- Барьеры графа: общий `renderGraphBarrier` (`ALL_COMMANDS`) - запасной путь (`src/engine/renderModule/backends/vk/driverVk.cpp:L3104-L3107`); в pipelined `begin()` первой командой пишет такой барьер (`:L966-L969`); точные `renderGraphImageBarrier` (`:L3109-L3145`) и `renderGraphBufferBarrier` (`src/engine/renderModule/backends/vk/gpuDrivenVk.cpp:L334-L375`); aliasing `UNDEFINED->GENERAL` + `DONT_CARE` (`src/engine/renderModule/backends/vk/driverVk.cpp:L3147-L3152`).
- Состояние устройства: `requireUsableDevice`, `isDeviceLost`, `checkFrameResult`, `reportDeviceFault` (VK_EXT_device_fault), ожидание fence с таймаутом 30 с, `drainForShutdown`: `src/engine/renderModule/backends/vk/driverVk.cpp:L1740-L1892`, `src/engine/renderModule/backends/vk/driverVk.h:L178`.
- Timestamps: пул 4096, чтение сбрасывает запросы (`src/engine/renderModule/backends/vk/timestampQueriesVk.cpp:L8-L67`). RT: `buildAS` с `PREFER_FAST_TRACE` (`src/engine/renderModule/backends/vk/rayTracingVk.cpp:L255-L340`), env `IKIGAI_DISABLE_RT`/`IKIGAI_DISABLE_RAY_QUERY`.
- Readback: `OneTimeSubmit` ждёт собственный fence (не `waitIdle`): `src/engine/renderModule/backends/vk/helpers.cpp:L324-L345`.

## История изменений

- Удалено: «VkPipelineCache отсутствует» - добавлен дисковый кэш.
- Удалено: «барьеры графа только ALL_COMMANDS» - есть точные барьеры образов и буферов.
- Удалено: «readback заканчивается waitIdle» - теперь fence с таймаутом.
- Добавлено: состояние сбоя GPU и безопасный shutdown, `pinUpscalerContext` для pipelined-апскейлера.
- Исправлено в тексте: «set на каждый draw», «всё в GENERAL», `mCurrentState` текстуры, `UniformBufferVk::BeginFrame`.
- Metal-бэкенд теперь тоже имеет путь AS + ray query (`src/engine/renderModule/backends/metal/driverMetal.mm:L1413-L1426`), `traceRays` только у Vulkan и DX12.
- Новое подозрение: `setStorageBuffer` не вычёркивает привязку из `graphics_pipeline_ignore_bindings` (закомментировано, `src/engine/renderModule/backends/vk/driverVk.cpp:L2641`), в отличие от `setUniformBuffer` (`:L2636`): возможен устаревший дескриптор при смене SSBO на том же pipeline; не воспроизведено.
- Подозрения: `swapChainHandler.cpp` по-прежнему целиком закомментирован (`src/engine/renderModule/backends/vk/swapChainHandler.cpp:L5`); `TODO: wtf when mrt` остаётся (`src/engine/renderModule/backends/vk/driverVk.cpp:L2149`) - оба сохранены.

## Открытые вопросы

- TODO выбора адаптера (`src/engine/renderModule/backends/vk/driverVk.cpp:L521`).
- Намеренность `GENERAL` как постоянной модели layout для цвета и storage.

Связано: [[backend-dx12]], [[upscaling-framegen]], [[upload-ring-buffer]], [[shader-pipeline]].
