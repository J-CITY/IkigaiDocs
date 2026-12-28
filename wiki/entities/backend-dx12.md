---
type: entity
title: Бэкенд DirectX 12 (DriverDx12)
tags: [rendering, suspected-defect]
created: 2026-11-08
updated: 2026-11-24
sources: [raw/research/05-render-backends.md]
verified_at: c5ac025c
---

# Бэкенд DirectX 12

Подробно: `handbook/engine/rendering/backend-dx12.md`.

## Факты

- `DriverDx12` (`src/engine/renderModule/backends/dx12/driverDx12.h:L50`), регистрация `src/engine/renderModule/backends/dx12/driverDx12.cpp:L2831-L2838`.
- Init: debug layer + GBV + synchronized queue validation только в `DEBUG` (`src/engine/renderModule/backends/dx12/driverDx12.cpp:L447-L451`); DRED включается всегда (`:L441`); FL 12.1 (`:L460-L467`); `DeviceHealthDx12` и pipeline library (`:L469-L470`); D3D12MA (`:L476`).
- Pipelined: `RecordingSlot` на кадр (`src/engine/renderModule/backends/dx12/driverDx12.h:L414-L432`), compute-очередь + два fence (`src/engine/renderModule/backends/dx12/driverDx12.cpp:L566-L578`).
- Не-pipelined `submit()` блокируется на fence каждый кадр (`src/engine/renderModule/backends/dx12/driverDx12.cpp:L1253-L1257`, `:L1708-L1713`); pipelined - ротация слотов и `collectCompletedFrames` (`:L1322-L1345`, `:L1780-L1802`); токен публикует `presentedFrameWait` (`:L1764-L1778`).
- Swapchain flip-discard, `Scaling=NONE`; буферов `framesInFlight+1` или `DEFAULT_FB_SIZE`; tearing-флага нет (`src/engine/renderModule/backends/dx12/driverDx12.cpp:L1542-L1602`).
- Куча CBV/SRV/UAV: 4096 legacy + 64 ImGui + 65536 transient на слот; sampler-куча 2048 (`src/engine/renderModule/backends/dx12/driverDx12.h:L324-L330`, `src/engine/renderModule/backends/dx12/driverDx12.cpp:L617-L645`).
- Root signature из SPIR-V reflection; CBV как root CBV по адресу кольца (`src/engine/renderModule/backends/dx12/shaderDx12.cpp:L531`, `src/engine/renderModule/backends/dx12/driverDx12.cpp:L2301-L2510`). HLSL `vs/ps/cs_6_6`, bindless SM 6.6; проверки `D3D12_FEATURE_SHADER_MODEL` нет; статические сэмплеры выбирают адресацию по имени uniform (`src/engine/renderModule/backends/dx12/shaderDx12.cpp:L445-L480`).
- PSO: структурный `pipelineKey`, ленивая `mStates` и **дисковый `ID3D12PipelineLibrary`** (`LoadGraphicsPipeline`/`StorePipeline`): `src/engine/renderModule/backends/dx12/driverDx12.cpp:L259-L310`, `:L2218-L2300`.
- Bindless: tier не ниже 2, лимиты 128 текстур / 64 буфера (`src/engine/renderModule/backends/dx12/driverDx12.cpp:L2561-L2568`); персистентные диапазоны SRV/UAV на слот со штампами видов, выделяются с конца области слота (`:L2676-L2815`); `mBindlessSnapshots` кэширует только storage-image UAV (`src/engine/renderModule/backends/dx12/textureFeaturesDx12.cpp:L43-L79`); `GpuMaterialTable` - только DX12 и ни один pipeline JSON его не включает (`src/engine/renderModule/gameRenderer.cpp:L1808-L1811`); повторное использование слотов после завершения submission (`:L1815-L1859`).
- Состояния: `TextureDx12` хранит `mUniformState` + `mSubresourceStates` (`src/engine/renderModule/backends/dx12/textureDx12.cpp:L357-L403`); `renderGraphBarrier(true)` = UAV barrier (`src/engine/renderModule/backends/dx12/driverDx12.cpp:L1134-L1139`); точные `renderGraphImageBarrier` (`:L1141-L1156`) и `renderGraphBufferBarrier` (`src/engine/renderModule/backends/dx12/gpuDrivenDx12.cpp:L348-L363`).
- Состояние устройства: `DeviceHealthDx12` (`check`, `execute`, `waitForFence` с таймаутом 30 с, DRED), `drainForShutdown`: `src/engine/renderModule/backends/dx12/deviceHealthDx12.cpp:L29-L180`, `src/engine/renderModule/backends/dx12/driverDx12.cpp:L1715-L1754`.
- Текстуры грузятся блокирующе через `ImmediateSubmit` (`src/engine/renderModule/backends/dx12/textureDx12.cpp:L299-L326`, `src/engine/renderModule/backends/dx12/d3dUtil.cpp:L380-L381`).
- Отложенное удаление по слотам (`src/engine/renderModule/backends/dx12/driverDx12.cpp:L1603-L1671`). ExecuteIndirect (`src/engine/renderModule/backends/dx12/gpuDrivenDx12.cpp:L374-L407`). Timestamps 4096 (`src/engine/renderModule/backends/dx12/timestampQueriesDx12.cpp:L12`). DXR `lib_6_6 -Od` (`src/engine/renderModule/backends/dx12/rayTracingDx12.cpp:L185`).
- Streamline: прокси устройства и очереди (`src/engine/renderModule/backends/dx12/driverDx12.cpp:L699-L728`).

## История изменений

- Добавлено: `DeviceHealthDx12`, дисковая pipeline library, точные барьеры графа, переиспользование bindless-слотов, `presentedFrameWait`.
- Исправлено в тексте: bindless больше не «snapshot-копия в transient-области»; состояние текстуры - `mUniformState`/`mSubresourceStates`; в хэндбуке исправлены два повреждённых цитирования в разделе 11a.
- Строки `driverDx12.cpp` сдвинуты (файл вырос до 2838 строк); `retireFrame` в `end()` - `src/engine/renderModule/backends/dx12/driverDx12.cpp:L1428`, `beginFrame` - `:L1405`.
- Подозрение (сохранено): безымянный временный `ScopedBarrier` в `setSubData` (`src/engine/renderModule/backends/dx12/storageBufferDx12.cpp:L116`).

## Открытые вопросы

- Сериализация immediate-очереди с основной относительно общего состояния текстуры (`mUniformState`/`mSubresourceStates`) не прослежена.
- Влияние `-Od` на DXR-шейдеры не измерялось.

Связано: [[backend-vulkan]], [[upscaling-framegen]], [[upload-ring-buffer]].
