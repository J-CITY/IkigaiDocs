---
type: entity
title: Апскейлеры и frame generation
tags: [rendering, experimental]
created: 2026-11-08
updated: 2026-11-24
sources: [raw/research/05-render-backends.md]
verified_at: c5ac025c
---

# Апскейлеры и frame generation

Подробно: `handbook/engine/rendering/upscaling-framegen.md`.

## Факты

- `UpscalerInterface`: `capabilities/renderSize/configure/jitter/dispatch` (`src/engine/renderModule/backends/interface/upscalerInterface.h:L54-L62`); входы `UpscaleFrameInputs` (`:L37-L48`); `ValidateUpscaleInputs` (`:L71-L81`); Halton (`:L64-L70`).
- DLSS: Streamline (`IKIGAI_USE_STREAMLINE`) или NGX; FSR: FFX API (`src/engine/renderModule/backends/vk/upscalerVk.cpp:L118-L133`, `src/engine/renderModule/backends/dx12/upscalerDx12.cpp:L81-L93`).
- Создание апскейлера в `src/engine/renderModule/gameRenderer.cpp:L2762-L2834`: одна стадия `UPSCALE`, `AUTO` = DLSS затем FSR, при сбое лог `UPSCALER_FALLBACK`. Исполнение стадии: `:L1291-L1361`; сам `dispatch` записывается лямбдой и сразу воспроизводится через `flush()` (`:L1323-L1338`).
- Jitter: SDK даёт смещение только FSR (`src/engine/renderModule/backends/fsrUpscalerCommon.h:L99-L119`); для DLSS движок использует собственный Хэлтон: NGX - `max(8, ceil(8*r^2))` (`src/engine/renderModule/backends/dlssUpscalerCommon.h:L111-L114`), Streamline - `max(8, floor(8*S_display/S_render))` (`src/engine/renderModule/backends/streamlineRuntime.cpp:L300-L302`). При апскейлере стадии `TAA`/`fxaa` пропускаются; environment-пайплайны используют `environmentTaa` (пропуск неба, reactive-маска погоды): `assets/engine/shaders/render/lib/environmentTaa.glsl:L23-L42`.
- Frame generation: `prepareFrameGeneration` (множитель 2..6, AUTO = DLSS затем FSR, `FRAMEGEN_FALLBACK`) и `dispatchFrameGeneration` в `src/engine/renderModule/backends/frameGeneration.cpp:L5-L69`; входы проверяет `ValidateFrameGenerationInputs` (`src/engine/renderModule/backends/interface/frameGenerationInterface.h:L57-L72`): RGBA8 сцена и UI, D32 глубина, RG32F движение. Интерфейс получил `waitForFrame(id)` (`:L50-L52`).
- FSR FG на DX12 - только x2 (`src/engine/renderModule/backends/dx12/frameGenerationDx12.cpp:L134`).
- Флаги: `--dlss-sr`, `--fsr-sr`, `--dlss-fg`, `--fsr-fg` дают `USE_DLSS`, `USE_FSR`, `USE_DLSS_FRAME_GENERATION`, `USE_FSR_FRAME_GENERATION`, `USE_STREAMLINE` (`utils/environment/render_sdk_options.py:L51-L58`, `run_vs.py:L502`); только Windows x64, VK/DX12.
- Pipelined-режим **больше не запрещает** upscaler и frame generation: проверок в `ResolveRenderBackend` нет (`src/engine/renderModule/backends/driverFactory.cpp:L258-L290`); в pipelined `setTemporalCamera` идёт в поток команд (`src/engine/renderModule/gameRenderer.cpp:L951-L956`), Streamline сверяет `RealFrameId` для обоих API (`src/engine/renderModule/backends/streamlineRuntime.cpp:L157`), контекст апскейлера закрепляется до завершения кадра (`src/engine/renderModule/backends/vk/upscalerVk.cpp:L48-L50`).

## История изменений

- Номера строк `gameRenderer.cpp` сдвинуты на +1; уточнено, что jitter от SDK получает только FSR.
- Удалено: «pipelined запрещает upscaler и frame generation» (последние проверки удалены в `Fix render barriers and dlss on vk`).
- Добавлено: поведение в pipelined, `waitForFrame`, `pinUpscalerContext`.

## Открытые вопросы

- Версии SDK и поведение FG на уровне swapchain не сверены.

Связано: [[backend-vulkan]], [[backend-dx12]].
