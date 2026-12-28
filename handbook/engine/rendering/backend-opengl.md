---
title: Бэкенд OpenGL / GLES
description: DriverGl - применение состояния, создание контекста, glFinish-синхронизация, ресурсы, шейдеры через SPIRV-Cross, ARB bindless и ограничения GLES/WebGL/macOS
verified_at: 3d53a5a6
---

# Бэкенд OpenGL / GLES

## 1. Назначение и границы

`DriverGl` (`src/engine/renderModule/backends/gl/driverGl.cpp`) - самый простой и самый переносимый бэкенд: один код для Windows, Linux, macOS (GL 4.1), Android / Quest (GLES 3.0-3.2), iOS и Emscripten (WebGL2 = GLES 3.00). Он **не имеет** очередей команд, кадров в полёте и fence'ов: GL-драйвер сам прячет очередь. Страница описывает его реализацию контракта [DriverInterface](rhi.md) и ограничения платформ. Не входит: общий конвейер SPIR-V (см. [shader-pipeline](../resources/shader-pipeline.md)).

!!! info "Вывод"
    GL-бэкенд - «эталон наивности»: состояние применяется лениво перед каждым draw, кадр завершается `glFinish()`, bindless-ресурсы делаются resident на кадр. Для обучения это удобная точка отсчёта, с которой сравниваются Vulkan, DX12 и Metal.

## 2. Место в архитектуре

```mermaid
flowchart LR
    win["Window::create<br/>SDL_GL_SetAttribute<br/>SDL_GL_CreateContext"] --> ctx["GL context"]
    ctx --> drv["DriverGl::init<br/>glewInit (Win/Linux)"]
    spirv["SPIR-V (glslang)"] --> cross["CompileSpirvToGlsl<br/>SPIRV-Cross"]
    cross --> sh["ShaderGl::compile<br/>glCompileShader / glLinkProgram"]
    drv --> apply["applyState()<br/>перед каждым draw"]
    apply --> gl["glDraw*Instanced"]
    gl --> fin["end(): glFinish"]
    fin --> swap["SDL_GL_SwapWindow"]
```

## 3. Основные типы

| Тип / функция | Файл:строки | Роль |
|---|---|---|
| `DriverGl` | `src/engine/renderModule/backends/gl/driverGl.h` | Класс драйвера, `waitForCompletion` объявлен `:L215` |
| `DriverGl::applyState` | `src/engine/renderModule/backends/gl/driverGl.cpp:L592-L715` | Привязка шейдера, текстур и грязного состояния |
| `DriverGl::dispatch` | `src/engine/renderModule/backends/gl/driverGl.cpp:L411-L425` | Compute (только desktop GL 4.3+) |
| `DriverGl::end / submit / waitForCompletion` | `src/engine/renderModule/backends/gl/driverGl.cpp:L716-L735` | Завершение кадра |
| `DriverGl::bindlessCapabilities`, `begin`, `bindBindlessResources` | `src/engine/renderModule/backends/gl/driverGl.cpp:L892-L961` | ARB bindless |
| `ShaderGl::compile` | `src/engine/renderModule/backends/gl/shaderGl.cpp:L191-L383` | Таблица версий GLSL, кросс-компиляция, линковка |
| `CompileSpirvToGlsl` | `src/engine/renderModule/backends/interface/shaderInterface.cpp:L716-L754` | Обёртка над `spirv_cross::CompilerGLSL` |
| `StorageBufferGl`, `UniformBufferGl`, `VertexBufferGl` | `src/engine/renderModule/backends/gl/storageBufferGl.cpp`, `.../uniformBufferGl.cpp`, `.../vertexBufferGl.cpp` | Буферы |
| `IKIGAI_GL_HAS_SSBO` | `src/engine/renderModule/backends/graphicsWrapper.hpp:L43-L46` | Макрос наличия SSBO |

## 4. Потоки данных и последовательности вызовов

### 4.1 Создание контекста

Контекст создаёт не драйвер, а окно. `Window::create` задаёт атрибуты SDL по платформе (`src/engine/windowModule/window/window.cpp:L587-L638`; `WindowSurfaceKind` выбирает поверхность: OpenGL, Vulkan или Metal, а окно больше не знает о драйвере):

| Платформа | Профиль | Версия | Строки |
|---|---|---|---|
| Emscripten | ES | 3.0 | `src/engine/windowModule/window/window.cpp:L593-L597` |
| macOS | Core + forward-compatible | 4.1 | `src/engine/windowModule/window/window.cpp:L604-L608` |
| iOS | ES | 3.0 | `src/engine/windowModule/window/window.cpp:L599-L603` (внутри `TARGET_OS_IPHONE`) |
| Android / Quest | ES | 3.0 / 3.1 / 3.2 по `IKIGAI_GLES_VERSION` (по умолчанию 320) | `src/engine/windowModule/window/window.cpp:L610-L625` |
| остальные (Windows, Linux) | Core | запрос 3.0 | `src/engine/windowModule/window/window.cpp:L626-L630` |

Общие атрибуты: double buffer, depth 24, stencil 8, MSAA 8 образцов (`src/engine/windowModule/window/window.cpp:L632-L636`).

!!! warning "Не подтверждено"
    Для Windows и Linux запрашивается Core 3.0, тогда как драйвер использует GLSL 450 и compute (GL 4.3). Обычно SDL/драйвер выдаёт контекст не ниже запрошенного (на практике максимальный совместимый), но реальную версию контекста на конкретной машине в рамках этой страницы не проверяли.

`DriverGl::init` инициализирует GLEW только для Windows и Linux без Android (`initGlew`, `src/engine/renderModule/backends/gl/driverGl.cpp:L149-L159`). Ошибка `glewInit` только формируется в строку: логирование закомментировано (`:L156`), исключение не бросается. Далее `init` включает seamless cubemap (вне GLES) и, в отладочных сборках вне Apple/GLES, `glDebugMessageCallback` (`:L161-L180`). Деструктор вызывает `begin()` (снять residency), очищает таблицы bindless и потоки вершин, но содержит `// TODO: delete context` (`:L142-L147`): контекст драйвером не удаляется.

### 4.2 Кадр и синхронизация

```mermaid
sequenceDiagram
    participant G as GameRenderer
    participant D as DriverGl
    participant W as Window
    G->>D: begin()
    Note over D: снимает residency bindless-хэндлов (glFinish если были)
    G->>D: setShader / setTexture / draw
    D->>D: applyState() -> glDraw*
    G->>D: end()
    D->>D: token = submitted(); glFinish(); completed(token)
    G->>W: draw -> SDL_GL_SwapWindow
```

`end()`: `submitted()` -> `glFinish()` -> `completed(token)` (`src/engine/renderModule/backends/gl/driverGl.cpp:L721-L726`). `submit()` = `end(); begin();` (`:L716-L719`). Своп - `SDL_GL_SwapWindow` в `Window::draw` после необязательного колбэка `beforeSwap` (`src/engine/windowModule/window/window.cpp:L535-L541`); колбэк рисует ImGui и делает скриншот окна (`src/engine/coreModule/core/app.cpp:L331-L351`).

```cpp
void IKIGAI::RENDER::DriverGl::end() {
	requireOwnerThread();
	const auto token = completionSource()->submitted();
	glFinish();
	completionSource()->completed(token);
}
```

`src/engine/renderModule/backends/gl/driverGl.cpp:L721-L726`. `waitForCompletion` повторно делает `glFinish()` и помечает всё отправленное завершённым (`:L728-L735`). Для OpenGL `App::postUpdate` после `window->draw()` вызывает `render->submit()`, если кадр ещё открыт: отправка попадает в тот же serial-барьер, что и наложенный overlay (`src/engine/coreModule/core/app.cpp:L353-L358`).

!!! abstract "Теория"
    `glFinish` блокирует CPU до полного завершения всех команд, в отличие от `glFlush` (только отправка). Это делает кадр синхронным: CPU и GPU не перекрываются, зато память можно переиспользовать сразу. Современные API заменяют это явными fence'ами и N кадрами в полёте - см. [кадры в полёте](../../course/c2-gpu/frames-in-flight.md).

### 4.3 Применение состояния (`applyState`)

`applyState()` вызывается из `dispatch`, `draw`, `drawIndexed`, `draw(DrawArguments)` и `draw(mesh)`. Порядок (`src/engine/renderModule/backends/gl/driverGl.cpp:L592-L715`):

1. `mShader->bind()` и `bindBindlessResources()` (`:L593-L596`).
2. Для каждого не-bindless sampler-uniform шейдера - `texture->bind(slot)` (`:L597-L608`). «Устаревшие» привязки, не объявленные шейдером, не сэмплируются.
3. Блоки `Dirty::DEPTH`, `STENCIL`, `BLENDING`, `CULLING`, `RASTERIZATION_MODE`, `TRIANGULATION_ORDER`, `VIEWPORT`, `SCISSOR` - каждый: `clearDirty`, затем `glEnable/glDisable` и соответствующие `gl*` (`:L611-L700`).
4. Все `mUniformBuffers` через `glBindBufferBase(GL_UNIFORM_BUFFER)` и все `mStorageBuffers` через `GL_SHADER_STORAGE_BUFFER` (если `IKIGAI_GL_HAS_SSBO`) или `GL_UNIFORM_BUFFER` (иначе) - **при каждом вызове, без dirty-флага** (`:L702-L714`).

Положение viewport/scissor: scissor пересчитывает Y вручную (`mHeight - y - h`), комментарий `TODO: need different calculations when render target` (`:L693-L697`).

!!! bug "Подозрение"
    Scissor использует высоту окна `mHeight` даже при отрисовке во framebuffer (комментарий в коде признаёт это ограничением, `src/engine/renderModule/backends/gl/driverGl.cpp:L693-L697`). Вывод о поведении на offscreen-таргетах не делается.

### 4.4 Compute и барьеры

`dispatch` доступен только вне GLES и Apple: привязывает image-uniform'ы через `glBindImageTexture(... GL_READ_WRITE, GL_RGBA32F)`, вызывает `glDispatchCompute`, затем **безусловный** `glMemoryBarrier(IMAGE_ACCESS | TEXTURE_FETCH | SHADER_STORAGE)` (`src/engine/renderModule/backends/gl/driverGl.cpp:L411-L421`). В остальных ветках: `throw std::runtime_error("Compute pipeline requires desktop OpenGL 4.3+")` (`:L423`). Формат image фиксирован `GL_RGBA32F`.

Хуки render graph (`renderGraphBarrier`, `renderGraphImageBarrier`, `renderGraphBufferBarrier`), `setStorageImage`, `gpuFeatures`, `isDeviceLost` и все GPU-driven методы в `DriverGl` **не переопределены** - работают значения по умолчанию из [RHI](rhi.md) (бросают исключение или возвращают пустую структуру).

### 4.5 Draw

`draw(DrawArguments)` без `baseVertex/firstInstance` делегирует `draw/drawIndexed` (`glDrawArraysInstanced`, `glDrawElementsInstanced`). С базовыми смещениями требуется GL 4.2 или `ARB_base_instance`, иначе исключение; на GLES/Apple - исключение «requires desktop OpenGL» (`src/engine/renderModule/backends/gl/driverGl.cpp:L853-L891`). Индексы - только 16 или 32 бита: тип выбирается по `getStride()` (2 -> `GL_UNSIGNED_SHORT`, иначе `GL_UNSIGNED_INT`).

!!! warning "Не подтверждено"
    В `DriverGl` нет кода, который привязывает `mVertexStreams` / `mVertexLayout` (в `driverGl.cpp` они только очищаются: `:L145`; `setVertexBuffer` вызывает `resetVertexStreams`, `:L181-L185`; при этом `draw(DrawArguments)` вызывает `validateVertexDraw` / `validateVertexInputs`, `:L853-L859`), хотя базовый класс предоставляет `setVertexStreams`. Как GL-бэкенд исполняет потоки с произвольной раскладкой, не прослежено.

## 5. Жизненный цикл ключевых объектов

- **Буферы.** `UniformBufferGl`: создаётся `glBufferData(GL_UNIFORM_BUFFER, ..., GL_STATIC_DRAW)` (`src/engine/renderModule/backends/gl/uniformBufferGl.cpp:L12`); при полной перезаписи делается `glBufferData(... GL_STREAM_DRAW)` - буфер **пересоздаётся**, чтобы «in-flight draws могли читать прежние данные» (`:L44-L49`), а повторная загрузка тех же байт пропускается через `mLastUpload` (`:L41-L43`); частичные обновления - `glBufferSubData` (`:L52`). `StorageBufferGl`: `GL_DYNAMIC_DRAW` + `glBufferSubData` (`src/engine/renderModule/backends/gl/storageBufferGl.cpp:L41`, `:L55`); цель определяется функцией `StorageBufferTarget()` (SSBO либо UBO, `src/engine/renderModule/backends/gl/storageBufferGl.cpp:L6-L14`). `VertexBufferGl`: `glBufferData/glBufferSubData` с типом использования из таблицы (`src/engine/renderModule/backends/gl/vertexBufferGl.cpp:L56`, `:L81`). Persistent mapping и `glBufferStorage` не используются.
- **Текстуры.** `glTexImage2D/3D` для 2D, 3D, cube, 2D array (`src/engine/renderModule/backends/gl/textureGl.cpp:L192-L213`) и `glGenerateMipmap` (`:L262`, `:L266`). Иммутабельное хранилище (`glTexStorage*`) в этих местах не используется.
- **VAO.** Класс `VertexArray` создаёт VAO в конструкторе (`src/engine/renderModule/backends/gl/vertexBufferGl.cpp:L86-L89`); он владеется **мешем**, а не вертексным буфером: `MeshGl` создаёт `std::make_unique<VertexArray>()` и привязывает 7 атрибутов (`src/engine/renderModule/backends/gl/meshGl.cpp:L24-L35`).
- **Framebuffer.** `glGenFramebuffers`, `glFramebufferTexture2D`, `glDrawBuffers`; глубина - renderbuffer или текстура (`src/engine/renderModule/backends/gl/frameBufferGl.cpp:L68-L118`).
- **Bindless residency.** `begin()` снимает residency у хэндлов, сделанных resident в прошлом кадре (`glFinish` + `glMakeTextureHandleNonResidentARB`) и очищает `mBindlessFrameResources` (`src/engine/renderModule/backends/gl/driverGl.cpp:L916-L927`). Хэндлы делаются resident лениво в `bindBindlessResources` (`:L928-L961`).

## 6. Практические примеры

### 6.1 Таблица версий GLSL (SPIR-V -> GLSL)

Шейдеры компилируются glslang в SPIR-V (для GL - SPIR-V 1.5 по отчёту, **НП** в этой странице), затем `CompileSpirvToGlsl` генерирует GLSL/ESSL (`src/engine/renderModule/backends/gl/shaderGl.cpp:L250-L296`):

| Платформа | `es` | `version` | `enable_420pack` | `force_flattened_io_blocks` | Строки |
|---|---|---|---|---|---|
| iOS (`IOS` / `TARGET_OS_IPHONE`) | да | 300 | нет | нет | `src/engine/renderModule/backends/gl/shaderGl.cpp:L254-L258`, `:L265-L269` |
| Windows (`WINDOWS`) и значения по умолчанию (Linux) | нет | 450 | да | да | `:L259-L263` |
| macOS | нет | 410 | нет | да | `:L270-L276` |
| Emscripten (`EMSCRIPTEN`) | да | 300 | нет | нет | `:L277-L281` |
| Android / Quest | да | 300 / 310 / 320 по `IKIGAI_GLES_VERSION` | нет | да | `:L282-L296` |

Комментарий на macOS: GL 4.1 не имеет SSBO (нужен 4.3), поэтому «cross-compile remaps them to UBOs» (`:L271`). Для Android комментарий (`:L289-L291`): GLES связывает struct-varying по имени, поэтому блоки вход/выход переименовываются в `varying_N` и «сплющиваются» (реализация - `CompileSpirvToGlsl`, `src/engine/renderModule/backends/interface/shaderInterface.cpp:L720-L754`).

После кросс-компиляции `need_fix_uniform` (`es && version <= 300` или `!es && version < 420 && !enable_420pack_extension`) заставляет программу вручную привязывать uniform-блоки к слотам: `glUseProgram` и цикл по рефлексии (`src/engine/renderModule/backends/gl/shaderGl.cpp:L342-L360`), поскольку `layout(binding=)` недоступен в этих версиях.

Линковка: `glCompileShader` на стадию, `glLinkProgram`, проверка `GL_LINK_STATUS`, при ошибке `glDeleteProgram` и исключение (`src/engine/renderModule/backends/gl/shaderGl.cpp:L405-L416`). Кэш SPIR-V на диске `*.spirv.json` читается/пишется в `src/engine/renderModule/backends/gl/shaderGl.cpp:L95-L150`. Загрузчик `glProgramBinary` присутствует только внутри блока комментариев (`src/engine/renderModule/backends/gl/shaderGl.cpp:L611-L863`, вызов - `:L620`) и не используется.

!!! abstract "Теория"
    Подробности цепочки GLSL -> SPIR-V -> целевой язык и причины сплющивания I/O блоков: [компиляция через SPIRV-Cross](../../course/c2-gpu/spirv-cross-compilation.md). Сам проект SPIRV-Cross: KhronosGroup/SPIRV-Cross; issue #1104, на который ссылается код, указан в `src/engine/renderModule/backends/interface/shaderInterface.cpp:L731`.

### 6.2 ARB bindless

`bindlessCapabilities()` возвращает `{sampledTextures=true, storageBuffers=false, storageImages=false, nonUniformIndexing=true, runtimeArrays=false, maxSampledTextures=128, maxStorageBuffers=0}` только если вне GLES/Apple/Emscripten и есть `GLEW_ARB_bindless_texture && GLEW_NV_gpu_shader5` (`src/engine/renderModule/backends/gl/driverGl.cpp:L892-L898`). То есть расширения именно **ARB + NV_gpu_shader5** (последнее нужно для индексирования массива bindless-сэмплеров неконстантным индексом).

Сборка шейдера: в начало добавляются `#extension GL_ARB_bindless_texture : require` и `GL_NV_gpu_shader5`, убираются `nonuniformEXT` и `GL_EXT_nonuniform_qualifier`, а объявления массивов сэмплеров переписываются regex'ом в `layout(bindless_sampler)`; runtime-массивы и storage buffers в bindless-режиме запрещены: «OpenGL bindless profile supports bounded sampler arrays; buffers use ordinary SSBO arenas» (`src/engine/renderModule/backends/gl/shaderGl.cpp:L318-L335`). На GLES/WebGL/macOS - исключение «Bindless shaders are not implemented for GLES/WebGL/macOS OpenGL» (`:L319-L320`).

Во время draw `bindBindlessResources`:

```cpp
const GLuint64 handle = glGetTextureHandleARB(texture->id);
if (std::find(mBindlessResidentHandles.begin(), mBindlessResidentHandles.end(), handle) == mBindlessResidentHandles.end()) {
	glMakeTextureHandleResidentARB(handle);
	mBindlessResidentHandles.push_back(handle);
}
```

`src/engine/renderModule/backends/gl/driverGl.cpp:L942-L946`. Затем массив 64-битных хэндлов передаётся через `glUniformHandleui64vARB` и проверяется `glGetError` (`:L953-L958`); таблицу даёт `bindlessTable(uniform, count)` ([RHI](rhi.md)). Обратите внимание: `std::find` по вектору - линейный поиск на каждый слот.

### 6.3 Самoрегистрация

`src/engine/renderModule/backends/gl/driverGl.cpp:L962-L969` - `RegisterRenderBackend(Backend::OPENGL, ...)`. Подробности - в [RHI](rhi.md).

## 7. Конфигурация

- `backend: OPENGL` в `render.json` (значение по умолчанию в `RenderSettings`, `src/engine/renderModule/backends/interface/driverInterface.h:L77`, `:L97`) или `--render-backend gl`.
- `IKIGAI_GLES_VERSION` (макрос: по умолчанию 320 - `src/engine/renderModule/backends/graphicsWrapper.hpp:L16-L18` и `src/engine/windowModule/window/window.cpp:L613-L615`; `USING_GLES` для Android / Quest задаёт `cmake/IkigaiEngineAndroid.cmake:L172`).
- Режимы `DEFERRED / THREADED / PIPELINED` для GL запрещены (`src/engine/renderModule/backends/driverFactory.cpp:L278-L281`).
- `IKIGAI_GL_HAS_SSBO` определяется автоматически: GLES >= 3.1 или desktop не-Apple (`src/engine/renderModule/backends/graphicsWrapper.hpp:L43-L46`).

## 8. Ограничения и типичные ошибки

| Платформа | Что недоступно | Подтверждение |
|---|---|---|
| macOS (GL 4.1) | compute, SSBO (ремап в UBO), bindless, base-instance draws | `src/engine/renderModule/backends/gl/driverGl.cpp:L411-L424`, `src/engine/renderModule/backends/gl/shaderGl.cpp:L270-L276`, `:L319-L320`, `src/engine/renderModule/backends/gl/driverGl.cpp:L853-L891` |
| GLES 3.0 / WebGL2 | compute, SSBO, readback `glGetTexImage`, `glPolygonMode`, bindless | `src/engine/renderModule/backends/gl/driverGl.cpp:L905-L915`, `:L389-L410`, `:L665-L671` |
| GLES 3.1+ (Android) | bindless, base-instance draws; compute не открыт в `dispatch` (ветка `#if !defined(USING_GLES)`) | `src/engine/renderModule/backends/gl/driverGl.cpp:L411-L424` |
| Все | GPU-driven API, RT, upscaler, framegen, timestamps, async compute, `renderGraphBarrier` | отсутствие переопределений в `gl/driverGl.h` |

Типичные ошибки:

- **`glFinish` в `begin()` при bindless.** Если в прошлом кадре были resident-хэндлы, `begin()` вызывает `glFinish()` перед снятием residency (`src/engine/renderModule/backends/gl/driverGl.cpp:L916-L923`) - это ещё одна полная синхронизация.
- **Комментарий и код расходятся**: ImGui для GL рисуется в колбэке `beforeSwap` в `App::postUpdate` (`src/engine/coreModule/core/app.cpp:L331-L338`).
- **Контекст не удаляется** в деструкторе (`src/engine/renderModule/backends/gl/driverGl.cpp:L146`).
- **Ошибка GLEW игнорируется** (`src/engine/renderModule/backends/gl/driverGl.cpp:L151-L156`).

## 9. Связанные уроки курса

- [Кадры в полёте](../../course/c2-gpu/frames-in-flight.md) - почему `glFinish` на кадр делает GL «одним кадром в полёте».
- [Дескрипторы и bindless](../../course/c2-gpu/descriptors-bindless.md) - ARB bindless против descriptor indexing.
- [Компиляция через SPIRV-Cross](../../course/c2-gpu/spirv-cross-compilation.md) - таблица версий и сплющивание varying'ов.
- [GPU-конвейер](../../course/c2-gpu/gpu-pipeline.md).
