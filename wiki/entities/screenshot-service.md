---
type: entity
title: ScreenshotService (захват кадра)
tags: [gameplay, suspected-defect]
created: 2026-11-08
updated: 2026-11-23
sources: [raw/research/09-ai-audio-network-editor-ui.md]
verified_at: c5ac025c
---

# ScreenshotService

Перепроверено на коммите c5ac025c (черновик - 10bd289). Страница: `handbook/engine/gameplay/screenshots.md`. Связано: [[audio-manager]], [[game-renderer]], [[upscaling-framegen]], [[app-lifecycle]].

## Факты

- Синглтон `CAPTURE::ScreenshotService`, состояния `IDLE, PENDING, SAVING, SAVED, FAILED`: `src/engine/captureModule/screenshot.h:L34-L92`. Модуль теперь чисто CPU и не зависит от рендера.
- Флаг `USE_CAPTURE` (ON, `cmake/EngineOptions.cmake:L8`): при OFF `cmake/EngineFeatures.cmake:L32-L34` исключает `captureModule` из линковки, а `screenshot.h` отдаёт inline-заглушки (`request`/`pending`/`busy` = `false`, остальное пусто; `screenshot.h:L10-L12`, `:L64-L91`).
- Контракт потоков: request/capture/status/wait - на main/render thread, writer владеет только CPU-пикселями и путём (`screenshot.h:L32-L33`).
- `request` отказывает при `busy()`, требует `.png`, без пути использует `screenshots/screenshot_YYYYMMDD_HHMMSS_<мс>_<seq>.png`: `src/engine/captureModule/screenshot.cpp:L28-L42`, `L170-L184`.
- `capture(ScreenshotImage)` принимает готовый образ; чтение пикселей и композит UI вынесены в `RENDER::ScreenshotReadback` (`src/engine/renderModule/screenshotReadback.h:L16-L28`, `src/engine/renderModule/screenshotReadback.cpp:L11-L86`), экземпляр - в `DriverInterface` (`src/engine/renderModule/backends/interface/driverInterface.h:L359-L361`).
- Источники запроса: F12 (`src/engine/coreModule/core/app.cpp:L132-L138`), меню Capture (`src/engine/editorModule/menuBar.cpp:L14-L30`), CLI `--screenshot` и `--screenshot-texture` (`src/engine/coreModule/core/application.cpp:L37-L38`, `L146-L149`).
- Захват окна OpenGL: `readback.capture` в `App::postUpdate` (`src/engine/coreModule/core/app.cpp:L333-L344`) и `DriverGl::readBackbufferScreenshot` (`src/engine/renderModule/backends/gl/driverGl.cpp:L343-L386`, flip Y вручную, сохранение pixel-pack состояния); GLES -> `fail` (`app.cpp:L345-L348`).
- Vulkan: `src/engine/renderModule/backends/vk/driverVk.cpp:L3165-L3173` (bgra по формату поверхности); DX12: `src/engine/renderModule/backends/dx12/driverDx12.cpp:L1275-L1282` (сначала `waitForPresentedFrame`).
- Текстура pipeline: `src/engine/renderModule/gameRenderer.cpp:L1533-L1551`; frame generation с UI: `L1280-L1284`; сброс при смене сцены `L302`; ошибка «текстура не произведена» `L281-L284`.
- `readSource`: premultiplied композит `rgb = ov.rgb + scene.rgb * (1 - ov.a)`, `src/engine/renderModule/screenshotReadback.cpp:L24-L28`.
- `fromFloats`: clamp 0..1, отказ на нефинитных, альфа 255, flipY/BGRA: `screenshot.cpp:L23-L27`, `L124-L138`; tonemapping нет.
- Запись: `std::async` (синхронно на Emscripten) `L195-L199`; `writeExclusive` - `CREATE_NEW`/`O_EXCL`, частичный файл удаляется: `L43-L83`.
- `poll` печатает `SCREENSHOT_SAVED <путь>` в stdout или `SCREENSHOT_ERROR <текст>` в stderr: `L147-L161`.
- `wait()` при завершении превращает висящий `PENDING` в `FAILED` (`L205-L212`), вызывается из `src/engine/coreModule/core/core.cpp:L523` после `driver->screenshotReadback().reset()` (`:L521`).

## История изменений

- c5ac025c: `screenshot.cpp` и `screenshotReadback.*` не менялись; `screenshot.h` вырос до 93 строк (флаг `USE_CAPTURE`, заглушки), строки `gameRenderer.cpp` сдвинулись на +1..+2, `core.cpp` (`wait`) - на +14.
- Из сервиса убраны `setSource`, `readSource`, `captureTexture` и зависимость от `DriverInterface`; они переехали в `ScreenshotReadback`. Захват окна OpenGL больше не в `window.cpp`, а в `App::postUpdate` + `DriverGl`. `imageSize` стал `ScreenshotImage::rgbaSize`.

## Подозрения (сохранились)

- Emscripten: `SCREENSHOT_SAVED` печатается лишь в `poll()` при валидном `mWriter` (`screenshot.cpp:L148`), а синхронная ветка его не создаёт (`L196-L198`).
- Состояние `mResult` не синхронизировано; безопасно только благодаря соглашению о потоках.

## Открытые вопросы

- Metal и WebGL: пути захвата не прослежены.
- Поведение при свёрнутом окне в Vulkan/DX12 не проверено (для OpenGL заявка остаётся `PENDING`, `app.cpp:L342`).
