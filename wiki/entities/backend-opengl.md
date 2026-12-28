---
type: entity
title: Бэкенд OpenGL / GLES (DriverGl)
tags: [rendering]
created: 2026-11-08
updated: 2026-11-23
sources: [raw/research/05-render-backends.md]
verified_at: 3d53a5a6
---

# Бэкенд OpenGL / GLES

Подробная страница: `handbook/engine/rendering/backend-opengl.md`.

## Факты

- `applyState()` привязывает шейдер, bindless, sampler'ы шейдера, затем dirty-блоки состояния и **все** UBO/SSBO при каждом вызове: `src/engine/renderModule/backends/gl/driverGl.cpp:L592-L715`.
- Контекст создаёт `Window::create` через `SDL_GL_SetAttribute`: Emscripten ES 3.0, macOS Core 4.1 fwd-compat, iOS ES 3.0, Android ES 3.0/3.1/3.2 по `IKIGAI_GLES_VERSION`, остальные Core 3.0; MSAA 8: `src/engine/windowModule/window/window.cpp:L587-L638`. Swap с колбэком `beforeSwap`: `src/engine/windowModule/window/window.cpp:L535-L541`.
- `initGlew` только Win/Linux (не Android): `src/engine/renderModule/backends/gl/driverGl.cpp:L149-L159`; ошибка не бросается (логирование закомментировано). Деструктор вызывает `begin()`, чистит bindless-таблицы; `// TODO: delete context`: `src/engine/renderModule/backends/gl/driverGl.cpp:L142-L147`.
- Кадр: `end()` = `submitted()`, `glFinish()`, `completed()`: `src/engine/renderModule/backends/gl/driverGl.cpp:L721-L726`; `submit()` = `end(); begin();`: `src/engine/renderModule/backends/gl/driverGl.cpp:L716-L719`; `waitForCompletion`: `src/engine/renderModule/backends/gl/driverGl.cpp:L728-L735`. Кадров в полёте и fence нет.
- Compute: только вне GLES/Apple, `glBindImageTexture(... GL_RGBA32F)`, `glDispatchCompute`, затем `glMemoryBarrier(IMAGE_ACCESS|TEXTURE_FETCH|SHADER_STORAGE)`: `src/engine/renderModule/backends/gl/driverGl.cpp:L411-L425`.
- Base-instance draw требует GL 4.2 или `ARB_base_instance`: `src/engine/renderModule/backends/gl/driverGl.cpp:L853-L891`.
- Буферы: `glBufferData/glBufferSubData`, без persistent mapping (`src/engine/renderModule/backends/gl/uniformBufferGl.cpp:L12`, `src/engine/renderModule/backends/gl/storageBufferGl.cpp:L41`, `src/engine/renderModule/backends/gl/vertexBufferGl.cpp:L56`). Полная перезапись UBO пересоздаёт хранилище (`GL_STREAM_DRAW`): `src/engine/renderModule/backends/gl/uniformBufferGl.cpp:L44-L49`.
- Текстуры: `glTexImage2D/3D` + `glGenerateMipmap`: `src/engine/renderModule/backends/gl/textureGl.cpp:L192-L213`, `src/engine/renderModule/backends/gl/textureGl.cpp:L262`.
- VAO принадлежит **мешу** (`src/engine/renderModule/backends/gl/meshGl.cpp:L24-L35`), класс `VertexArray`: `src/engine/renderModule/backends/gl/vertexBufferGl.cpp:L86-L100`.
- Шейдеры: SPIR-V -> SPIRV-Cross GLSL; версии: Windows/Linux 450, macOS 410 (SSBO -> UBO), Emscripten/iOS ES 300, Android ES 300/310/320: `src/engine/renderModule/backends/gl/shaderGl.cpp:L250-L296`; `CompileSpirvToGlsl`: `src/engine/renderModule/backends/interface/shaderInterface.cpp:L716-L754`.
- `glProgramBinary` существует только в закомментированном блоке: `src/engine/renderModule/backends/gl/shaderGl.cpp:L611-L863`.
- Bindless: `GLEW_ARB_bindless_texture && GLEW_NV_gpu_shader5`, 128 текстур, буферов нет; GLES/Apple/Emscripten - пусто: `src/engine/renderModule/backends/gl/driverGl.cpp:L892-L898`; `begin()` с `glFinish` и снятием residency: `src/engine/renderModule/backends/gl/driverGl.cpp:L916-L927`; шейдер переписывается regex'ом в `layout(bindless_sampler)`: `src/engine/renderModule/backends/gl/shaderGl.cpp:L318-L335`.
- `IKIGAI_GL_HAS_SSBO` = GLES>=3.1 или desktop не-Apple: `src/engine/renderModule/backends/graphicsWrapper.hpp:L43-L46` (заголовок перенесён из `coreModule`).
- Не поддерживается (нет переопределений в `src/engine/renderModule/backends/gl/driverGl.h`): GPU-driven, RT, upscalers, framegen, timestamps, async compute, хуки render graph, `setStorageImage`.
- Регистрация: `src/engine/renderModule/backends/gl/driverGl.cpp:L962-L969`.

## История изменений

- Все номера строк `driverGl.cpp` сдвинуты (+54 и больше); `begin`/`bindBindlessResources` теперь после `draw(DrawArguments)`.
- `graphicsWrapper.hpp` перенесён в `renderModule/backends`; окно знает только `WindowSurfaceKind`, а не драйвер.
- Исправлено: ImGui для GL рисуется в колбэке `beforeSwap` из `App::postUpdate`.

## Открытые вопросы

- Windows/Linux запрашивают Core 3.0 (`src/engine/windowModule/window/window.cpp:L626-L630`) при GLSL 450 и compute 4.3: реальная версия контекста не проверена.
- Как GL исполняет `mVertexStreams`/`VertexLayout` (в `driverGl.cpp` не привязываются, только валидируются).
- Подозрение (сохранено): scissor использует `mHeight` окна даже для offscreen (TODO в `src/engine/renderModule/backends/gl/driverGl.cpp:L693-L697`).

Связанные: [[driver-interface]], [[backend-metal]], [[shader-pipeline]].
