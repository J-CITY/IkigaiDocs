---
title: Бэкенд Metal
description: DriverMetal - CAMetalLayer, один кадр в полёте на semaphore, uniform-арена, bindless через argument buffers, MSL через SPIRV-Cross, эмуляция tessellation/geometry compute-ядрами, GPU-driven API (indirect, ICB, readback), compute-программы и ray query
verified_at: c5ac025c
---

# Бэкенд Metal

## 1. Назначение и границы

`DriverMetal` (`src/engine/renderModule/backends/metal/driverMetal.mm`, Objective-C++, компилируется только под `METAL_BACKEND`, `src/engine/renderModule/backends/metal/driverMetal.mm:L2`) реализует контракт [DriverInterface](rhi.md) для macOS / iOS. Страница описывает кадр, ресурсы, шейдерный путь, GPU-driven и ray-query пути (коммит `f7d0a508` «Metal GPU driven») и список нереализованного.

!!! warning "Не подтверждено"
    Metal-бэкенд **не проверялся на этой машине** (Windows 11): сборка и запуск возможны только на Apple-платформе. В `testModule/` и `utils/tests/` не найдено ни одного теста или скрипта, который выбирает Metal (поиск по слову `metal` дал только материалы `Metal*Rough*.mat` окружения). Отчёт исследования ссылается на `docs/bindless-validation.md:59-63` (там сказано, что argument buffers и universal mesh нужны Mac-прогона), но `docs/` в рабочем дереве отсутствует, поэтому это утверждение **не перепроверено**. Всё ниже - результат чтения кода, а не наблюдаемого поведения.

## 2. Место в архитектуре

```mermaid
flowchart LR
    win["Window (SDL)<br/>getMetalLayer"] --> init["DriverMetal::init"]
    init --> layer["CAMetalLayer<br/>BGRA8, 3 drawables"]
    spirv["SPIR-V"] --> msl["SPIRV-Cross CompilerMSL<br/>MSL 2.4"]
    msl --> lib["newLibraryWithSource"]
    lib --> pso["pipeline state (кэш по ключу)"]
    layer --> begin["begin(): semaphore + nextDrawable + commandBuffer"]
    begin --> enc["render / compute encoder"]
    enc --> end["end(): presentDrawable + commit"]
```

## 3. Основные типы

| Тип / функция | Файл:строки | Роль |
|---|---|---|
| `DriverMetal` | `src/engine/renderModule/backends/metal/driverMetal.h:L25-L292` | Класс драйвера |
| `DriverMetal::init` | `src/engine/renderModule/backends/metal/driverMetal.mm:L189-L216` | Устройство, очередь, semaphore, слой |
| `begin / end / submit / waitForCompletion` | `src/engine/renderModule/backends/metal/driverMetal.mm:L218-L238`, `:L307-L337`, `:L339-L355`, `:L357-L369` | Кадр |
| `snapshotUniform` | `src/engine/renderModule/backends/metal/driverMetal.mm:L827-L844` | Арена uniform-снимков |
| `bindlessCapabilities`, `bindArgumentResources` | `src/engine/renderModule/backends/metal/driverMetal.mm:L1428-L1488` | Argument buffers |
| `encodePreDraw` | `src/engine/renderModule/backends/metal/driverMetal.mm:L1059-L1127` | Эмуляция tessellation / geometry |
| `pipelineKey`, `ensurePipeline` | `src/engine/renderModule/backends/metal/driverMetal.mm:L546-L680` | Строковый ключ и кэш `MTLRenderPipelineState` |
| GPU-driven API (`gpuFeatures`, `fillBuffer`, `drawIndexedIndirect*`, readback, `dispatch*`) | `src/engine/renderModule/backends/metal/gpuDrivenMetal.mm:L127-L568` | Compute, indirect, ICB, асинхронный readback |
| `createComputeProgram`, `dispatchComputeProgram`, `dispatchRayQueries` | `src/engine/renderModule/backends/metal/programMetal.mm:L305-L405` | Compute-программы и ray query из SPIR-V |
| `createBottomLevelAS`, `createTopLevelAS`, refit | `src/engine/renderModule/backends/metal/rayAsMetal.mm:L190-L284` | Acceleration structures |
| `kMetal*` индексы | `src/engine/renderModule/backends/metal/metalBindings.h:L22-L38` | Карта индексов буферов |
| `ShaderMetal` (MSL) | `src/engine/renderModule/backends/metal/shaderMetal.mm:L140-L242`, `:L244-L406` | SPIR-V -> MSL -> `MTLLibrary` |

## 4. Потоки данных и последовательности вызовов

### 4.1 Инициализация и слой

`init()` создаёт `MTLCreateSystemDefaultDevice`, `newCommandQueue` и `dispatch_semaphore_create(1)`, берёт `CAMetalLayer` у окна SDL (`window.getMetalLayer()`), задаёт `pixelFormat = BGRA8Unorm`, `framebufferOnly = YES`, `maximumDrawableCount = 3` (`src/engine/renderModule/backends/metal/driverMetal.mm:L189-L216`):

```objc
		mCommandQueue = [mDevice newCommandQueue];
		mInFlightSemaphore = dispatch_semaphore_create(1);
```

Если устройство или слой отсутствуют, `init` пишет `LOG_ERROR` и возвращается без исключения (`:L190-L193`, `:L207-L210`); последующие `begin()` тихо выходят (`:L219-L221`). `updateDrawableSize` приводит размер слоя к пикселям SDL, сбрасывает depth / MSAA-цели и при несоответствии текущего drawable размеру делает `end(); begin();` (`:L159-L187`).

### 4.2 Один кадр в полёте

```mermaid
sequenceDiagram
    participant CPU as Поток-владелец
    participant S as mInFlightSemaphore (1)
    participant L as CAMetalLayer
    participant GPU
    CPU->>S: wait (begin, если кадр не удерживается)
    CPU->>L: nextDrawable
    CPU->>CPU: commandBuffer, uniform arena offset = 0
    CPU->>GPU: encode ... end(): presentDrawable, commit
    GPU-->>S: completedHandler: signal
    GPU-->>CPU: completion->completed(token)
```

- `begin()` ждёт семафор (`DISPATCH_TIME_FOREVER`) один раз на кадр (флаг `mHoldingFrame`), берёт `nextDrawable`, создаёт command buffer, обнуляет `mPushBytes` и `mUniformStagingOffset` (`src/engine/renderModule/backends/metal/driverMetal.mm:L218-L238`). Комментарий: «The one-frame semaphore above waits for completion before arena reuse» (`:L236`).
- `end()` завершает encoder, делает `presentDrawable`, вешает на command buffer `addCompletedHandler`, который сигналит семафор; затем публикует токен: `completion->submitted()` и в обработчике `completed(token)` **только при статусе `Completed`** (`:L307-L337`).
- `submit()` сначала рисует ImGui в текущий encoder, пытается выполнить отложенный скриншот, затем `end(); begin();` (`:L339-L355`).

!!! info "Вывод"
    Так как `submit()` сразу вызывает `begin()`, а тот ждёт семафор, который сигналится только по завершении предыдущего command buffer, CPU фактически не может начать запись следующего кадра, пока GPU не закончил предыдущий: одна кадровая «очередь». Это согласуется с тем, что арена uniform'ов сбрасывается в `begin()` без отдельных per-frame регионов. `maximumDrawableCount = 3` позволяет дисплею держать несколько drawable, но не даёт параллельной записи кадров.

`waitForCompletion(token)`: если токен ещё не завершён, коммитит пустой command buffer в ту же очередь и ждёт `waitUntilCompleted`; при статусе, отличном от `Completed`, бросает исключение, иначе помечает завершённым всё отправленное (`:L357-L369`). Свойство in-order очереди Metal гарантирует, что пустой буфер завершится после предыдущих.

!!! abstract "Теория"
    Схема «семафор на N кадров + completed handler» - рекомендуемый Apple приём ограничения кадров в полёте (см. Apple, «Synchronizing CPU and GPU Work», Metal documentation). Здесь N = 1; увеличение N требует кольца uniform-арен. Сравнение с VK / DX12: [кадры в полёте](../../course/c2-gpu/frames-in-flight.md).

### 4.3 Uniform-арена

`snapshotUniform` копирует содержимое uniform-буфера в общую `Shared` арену: выравнивание 256 байт, ёмкость не менее 1 MiB, при переполнении выделяется новая арена (`src/engine/renderModule/backends/metal/driverMetal.mm:L827-L844`):

```objc
		constexpr NSUInteger alignment = 256;
		const NSUInteger bytes = source.length;
		const NSUInteger aligned = (bytes + alignment - 1) & ~(alignment - 1);
		if (!mUniformStaging || mUniformStagingOffset + aligned > mUniformStaging.length) {
			const NSUInteger capacity = std::max<NSUInteger>(aligned, 1024 * 1024);
```

Зачем снимок: uniform-буферы обновляются CPU между draw'ами одного кадра, а команды Metal исполняются позже; без копии все draw'ы увидели бы последнее значение. Тот же приём - `UniformBufferVk::snapshot` и upload ring DX12 (см. страницы тех бэкендов).

!!! bug "Подозрение"
    При переполнении арены `mUniformStaging` заменяется новой, а `mUniformStagingOffset` сбрасывается в 0 (`src/engine/renderModule/backends/metal/driverMetal.mm:L835-L839`); старая арена остаётся жить лишь пока на неё ссылается encoder / command buffer. Наблюдение: явного удержания старой арены в драйвере нет (retain делает Metal для привязанных к encoder'у ресурсов). Вывода о дефекте не делается.

### 4.4 Карта индексов буферов (`metalBindings.h`)

`src/engine/renderModule/backends/metal/metalBindings.h:L22-L38`:

| Индекс | Назначение | Константа |
|---|---|---|
| 0 | вершинный буфер (vertex fetch) / поток 0 | `kMetalVertexBufferIndex`, `MetalVertexStreamIndex(0)` |
| 1..19 | ресурсы шейдера: `binding + 1`, потолок 19 | `kMetalResourceBufferBase`, `MetalBufferIndexForBinding` (`:L40-L46`) |
| 16, 17, 18 | дополнительные вершинные потоки 1..3 (`15 + binding`, максимум 4 потока) | `MetalVertexStreamIndex` (`:L24-L27`) |
| 19 | argument buffer bindless | `kMetalBindlessArgumentBufferIndex` |
| 20 / 21 / 22 | patch input / index / shader input | `kMetalShaderPatchInputBufferIndex` и далее |
| 25 | buffer sizes | `kMetalBufferSizeBufferIndex` |
| 26 / 27 / 28 / 29 | tess factors / patch output / shader output / indirect params | `kMetal*BufferIndex` |
| 30 | push constants | `kMetalPushConstantBufferIndex` |

!!! bug "Подозрение"
    `MetalBufferIndexForBinding` при `binding + 1 >= 20` возвращает 19 (`src/engine/renderModule/backends/metal/metalBindings.h:L40-L46`) - то есть такой binding совпадёт с индексом argument buffer'а (19), а также индексы 16-18 используются и для вершинных потоков, и в диапазоне ресурсов `1..19`. Пересечения возможны только при большом числе привязок; реальные шейдеры не проверялись.

Сэмплеры уплотняются на стадию: `MetalSamplerBindings` сортирует и нумерует уникальные binding'и подряд, лимит 16 на стадию (`src/engine/renderModule/backends/metal/metalBindings.h:L9-L18`) - потому что у текстур и сэмплеров Metal разные лимиты слотов.

### 4.5 Bindless через argument buffers

`bindlessCapabilities()`: если `argumentBuffersSupport != MTLArgumentBuffersTier2`, возвращается пустая структура, иначе `{sampledTextures=true, storageBuffers=true, storageImages=false, nonUniformIndexing=true, runtimeArrays=true, maxSampledTextures=128, maxStorageBuffers=64}` - значения **жёстко заданы** (`src/engine/renderModule/backends/metal/driverMetal.mm:L1428-L1431`). Раньше `runtimeArrays` было `false` и шейдер с runtime-массивом отвергался; теперь `ShaderMetal` отвергает его только если `runtimeArrays` не заявлено, а размер массива берётся из `binding.count` (`src/engine/renderModule/backends/metal/shaderMetal.mm:L331-L338`).

При компиляции bindless-шейдера SPIRV-Cross получает `argument_buffers = true`, `Tier2`, `force_active_argument_buffer_resources = true` (`src/engine/renderModule/backends/metal/shaderMetal.mm:L259-L263`). Во время draw `bindArgumentResources(stage, compute)` (`src/engine/renderModule/backends/metal/driverMetal.mm:L1433-L1488`):

1. берёт у `ShaderMetal` закэшированный `MTLArgumentEncoder` стадии (`ShaderMetal::argumentEncoder`, `src/engine/renderModule/backends/metal/shaderMetal.mm:L108-L114`; кэш `mArgumentEncoders` переживает hot reload через `swap`, `:L135`);
2. **не создаёт новый буфер на каждый вызов**: кадровая страница `Shared` размером не меньше 64 КиБ нарезается на срезы, выровненные по `max(256, encoder.alignment)`; когда срез не помещается, выделяется новая страница, все страницы лежат в `mBindlessArgumentBuffers` (`:L1439-L1450`). Курсор `mArgumentPageOffset` объявлен в `src/engine/renderModule/backends/metal/driverMetal.h` и в `begin()` не сбрасывается: после `end()` список страниц пуст, поэтому следующий вызов всё равно начнёт с новой страницы;
3. для каждой записи шейдера кодирует текстуру + сэмплер или буфер; таблицу берёт у `bindlessTable`, а для не-bindless ресурсов (локальных uniform, storage buffer, текстуры) - из текущих привязок драйвера; uniform'ы кодируются через `snapshotUniform` (`:L1451-L1479`);
4. вызывает `useResource:usage:` (Read, плюс Write для storage image/RW-буфера) (`:L1480-L1481`);
5. кладёт запись в `mBindlessFrameResources`, а в `end()` оба списка перемещаются в completed handler, чтобы ресурсы жили до завершения кадра (`:L322-L326`).

Для обычных (bound) шейдеров ресурсы привязываются по карте из 4.4.

!!! abstract "Теория"
    Argument buffer Tier 2 позволяет хранить указатели на ресурсы внутри обычного буфера и индексировать их неконстантным индексом; ресурсы обязаны быть объявлены через `useResource`/`useHeap`. См. Apple, «Argument Buffers» (Metal Best Practices) и [дескрипторы и bindless](../../course/c2-gpu/descriptors-bindless.md).

### 4.6 Шейдерный путь: SPIR-V -> MSL

`ShaderMetal::compileStage` строит `spirv_cross::CompilerMSL` с `set_msl_version(2, 4)`, платформой macOS или iOS, `swizzle_buffer_index = 15`, индексами служебных буферов из `metalBindings.h` и флагами `multi_patch_workgroup` (для tess control) и `raw_buffer_tese_input` (для tess eval) (`src/engine/renderModule/backends/metal/shaderMetal.mm:L256-L286`). Полученный MSL компилируется `newLibraryWithSource` с `MTLLanguageVersion2_4` (`:L372-L376`); при ошибке пишется `LOG_ERROR` и возвращается пустой результат (без исключения, `:L377-L381`). Реплейс `"unknown "` на `"kernel "` в тексте MSL теперь выполняется только для geometry-стадии (`:L365-L370`): это ядро SPIRV-Cross выдаёт без квалификатора функции. Для bindless-шейдера, которому нужен буфер длин (`needs_buffer_size_buffer`), компиляция бросает исключение (`:L363-L364`).

Общая схема GLSL -> SPIR-V: [shader-pipeline](../resources/shader-pipeline.md); теория - [SPIRV-Cross](../../course/c2-gpu/spirv-cross-compilation.md).

### 4.7 Tessellation и geometry через compute

В Metal нет ни geometry shader, ни tessellation control / evaluation в стиле GL; `DriverMetal` эмулирует:

- `ShaderMetal::hasTessellation()` истинно при наличии tess-evaluation функции, `hasGeometry()` - при geometry-функции (`src/engine/renderModule/backends/metal/shaderMetal.h:L52-L53`).
- `encodePreDraw(count, indexed)` перед draw завершает render pass и открывает compute encoder; для tessellation вычисляет число патчей `count / controlPoints`, запускает ядра vertex-for-tessellation / control (результаты - в `mStageVertexOutput`, `mStagePatchOutput`, `mStageTessFactors`), для geometry-ядра запускает его compute-функцию (`src/engine/renderModule/backends/metal/driverMetal.mm:L1059-L1127`, группы по 64 потока, `:L1072-L1075`).
- Затем `draw` привязывает буферы стадий по индексам 20 / 21 / 22 / 26 и рисует `drawPatches` / `drawIndexedPatches` с `setTessellationFactorBuffer` (`:L1151-L1163`, `:L1186-L1205`).
- Базовые смещения (`baseVertex`, `firstInstance`) для tess / geometry запрещены: «Base offsets for Metal tessellation/geometry are unavailable» (`:L1494-L1499`). Indirect-отрисовка для tess / geometry тоже запрещена (`UnsupportedGpuFeature`, раздел 4.9).

### 4.8 Compute и readback текстур

`dispatch` (`src/engine/renderModule/backends/metal/gpuDrivenMetal.mm:L422-L429`) проверяет размер сетки по `MaxWorkGroups = 65535` и вызывает `encodeDispatch` (`:L394-L420`): берёт `computePipeline(shader->getComputeFunction())`, проверяет `mLocalSize` по лимитам устройства (`checkComputeThreads`, `:L384-L392`), открывает frame command buffer через `beginGpuCommands` (при необходимости вызывает `begin()` и завершает render encoder), создаёт compute encoder, привязывает ресурсы (`bindComputeResources`) и вызывает `dispatchThreadgroups` либо `dispatchThreadgroupsWithIndirectBuffer`.

`readTexture` синхронный: blit в `Shared`-буфер с выравниванием строки 256, `commit` и `waitUntilCompleted`, затем перекодировка. Поддерживаются форматы R32F, Depth32F, RG32F, RGBA32F, RGBA8, BGRA8 (`src/engine/renderModule/backends/metal/driverMetal.mm:L252-L305`). Если был активный кадр, после ожидания создаётся новый command buffer (`:L287`) - то есть частично записанный кадр **коммитится досрочно** вместе с blit. `readIntTexture` по-прежнему не реализован.

Скриншот окна: `submit()` передаёт в `ScreenshotService::capture` лямбду, которая бросает «Metal window screenshots require a pipeline texture source» (`:L346-L352`) - то есть работает только с именованным источником конвейера.

### 4.9 GPU-driven API (коммит `f7d0a508`)

Раньше страница утверждала, что у Metal нет GPU-driven API: это неверно. `DriverMetal` теперь переопределяет `gpuFeatures`, `createStorageBuffer(..., BufferUsage)`, `fillBuffer(s)`, `copyBuffer`, `readBuffer`, `requestBufferReadback` / `collectBufferReadback`, `drawIndexedIndirect`, `drawIndexedIndirectCount`, `dispatchIndirect` (`src/engine/renderModule/backends/metal/driverMetal.h:L67-L91`, реализация в `src/engine/renderModule/backends/metal/gpuDrivenMetal.mm`).

- **`gpuFeatures`** (`:L127-L148`): `Compute`, `BufferUsageFlags`, `BufferTransfer`, `BufferReadback` включены при наличии устройства; `DrawIndirect` определяет `SupportsIndirect`; `DrawIndirectCount` - только семейство `MTLGPUFamilyApple4` и без `IKIGAI_DISABLE_DRAW_INDIRECT_COUNT`; лимиты: 65535 draw в одном вызове и 65535 групп по каждой оси.
- **Fill / copy** выполняются compute-ядрами `ikigaiFillWords` / `ikigaiCopyBytes`, которые компилируются из встроенного MSL-текста при первом использовании (`:L66-L78`, `:L167-L189`, `:L191-L278`).
- **Readback буфера:** синхронный `readBuffer` (blit в staging, `commit`, `waitUntilCompleted`, при активном кадре заменяет command buffer, как `readTexture`; `:L310-L332`) и асинхронный `requestBufferReadback` / `collectBufferReadback` по билету, с очередью до 64 ожидающих копий и статусом из completed handler (`:L334-L376`).
- **`drawIndexedIndirect`** выпускает по одному `drawIndexedPrimitives:indirectBuffer:` на каждую запись (цикл по `drawCount`), то есть это не multi-draw: число команд драйвера растёт линейно (`:L441-L479`).
- **`drawIndexedIndirectCount`** строит `MTLIndirectCommandBuffer`: compute-ядро `encodeDraws` читает счётчик и аргументы, кодирует draw-команды в ICB, после чего render encoder исполняет их через `executeCommandsInBuffer` порциями по 1024 (`DrawsPerRange`); для этого нужен pipeline с `supportIndirectCommandBuffers` (ключ `:icb`, `ensurePipeline(true)`) (`:L481-L568`, `src/engine/renderModule/backends/metal/driverMetal.mm:L588-L591`).
- Для tessellation/geometry-шейдеров оба indirect-пути бросают `UnsupportedGpuFeature`.
- **Compute-программы и ray query** (`src/engine/renderModule/backends/metal/programMetal.mm:L305-L405`): `createComputeProgram` / `dispatchComputeProgram` собирают MSL из SPIR-V (SPIRV-Reflect + SPIRV-Cross) для интерфейса `RayTracingProgram`; при `USE_RAY_TRACING` добавляются `createRayTracingProgram` и `dispatchRayQueries` (ray query внутри compute), `createBottomLevelAS` / `createTopLevelAS` / refit (`src/engine/renderModule/backends/metal/rayAsMetal.mm:L190-L284`) и `rayTracingCapabilities` (`AccelerationStructure`, `RayQuery`, `DescriptorIndexing` при argument buffers Tier 2 и не менее 64 сэмплеров; `src/engine/renderModule/backends/metal/driverMetal.mm:L1413-L1426`). RT-пайплайна и `traceRays` нет: см. [GI и ray tracing](gi-raytracing.md).

## 5. Жизненный цикл ключевых объектов

- **Command buffer / encoder:** создаётся в `begin()`, закрывается в `endPass` и `end()`; `hasOpenRecording()` = `mCurrentCommandBuffer != nil` (`src/engine/renderModule/backends/metal/driverMetal.h:L34-L36`).
- **Drawable:** берётся в `begin()`; при `nil` семафор отпускается и кадр пропускается с `LOG_ERROR` (`src/engine/renderModule/backends/metal/driverMetal.mm:L222-L232`).
- **Argument buffers:** живут в `mBindlessArgumentBuffers` до `end()`, затем перемещаются в completed handler.
- **Токен завершения:** `submitted()` в `end()`, `completed()` в обработчике (`:L327-L333`).

## 6. Практические примеры

Регистрация бэкенда - `src/engine/renderModule/backends/metal/driverMetal.mm:L144-L149`:

```objc
	namespace {
	const bool kRegisterMetalBackend = [] {
		RegisterRenderBackend(RenderSettings::Backend::METAL, [] { return CreateDriverMetal(); });
		return true;
	}();
	}
```

Выбор в конфигурации: `render.json` -> `"backend": "METAL"` либо `--render-backend metal` (`src/engine/renderModule/backends/driverFactory.cpp:L73-L75`). Режим исполнения должен быть `immediate`: `DEFERRED/THREADED/PIPELINED` разрешены только для VK / DX12 (`src/engine/renderModule/backends/driverFactory.cpp:L278-L281`).

## 7. Конфигурация

- CMake: бэкенд включается определением `METAL_BACKEND` (`src/engine/renderModule/backends/metal/driverMetal.mm:L2`); состав `USE_*` для Mac - в [CLI / CMake](../reference/cli-cmake-env.md).
- Жёсткие значения: `maximumDrawableCount = 3`, `maxFragmentSampledTextures = 31` (`src/engine/renderModule/backends/metal/driverMetal.h:L93-L95`), bindless 128 / 64, арена >= 1 MiB, выравнивание 256, страница argument buffers >= 64 КиБ.
- `supportsVertexPulling()` всегда `true` (`src/engine/renderModule/backends/metal/driverMetal.h:L96-L98`).
- Окружение: `IKIGAI_DISABLE_RT`, `IKIGAI_DISABLE_RAY_QUERY`, `IKIGAI_DISABLE_DRAW_INDIRECT_COUNT`.

## 8. Ограничения и типичные ошибки

Не переопределено в `DriverMetal` (поиск по `driverMetal.h`: нет `timestampQueryCapacity`, `createUpscaler`, `createFrameGeneration`, `renderGraphBarrier`, `renderGraphImageBarrier`, `createAliasedRenderTargets`, `setStorageImage`, `readIntTexture`, `traceRays`). Значит срабатывают значения по умолчанию из [RHI](rhi.md): нет GPU-таймстампов, upscaler и framegen бросают `Unsupported*`; `renderGraphBarrier` и `renderGraphImageBarrier` бросают `std::logic_error` (`src/engine/renderModule/backends/interface/driverInterface.cpp:L215-L221`); `setStorageImage` не поддерживается. Бывшие в этом списке `gpuFeatures`, `fillBuffer`, `drawIndexedIndirect*`, `dispatchIndirect`, `createStorageBuffer(..., BufferUsage)` и `rayTracingCapabilities` теперь реализованы (раздел 4.9), так что `GpuFeatures` для Metal не пуст.

Прочее:

- Один кадр в полёте -> нет перекрытия CPU/GPU (4.2).
- Нет `readIntTexture` (по умолчанию бросает).
- `init` без устройства / слоя не бросает исключений, а логирует (4.1) - дальнейшие вызовы молча ничего не делают.
- Два режима `draw` (`mVertexLayout` и legacy): при наличии `VertexLayout` и шейдере без tess / geometry `draw(count, ...)` перенаправляется в `draw(DrawArguments)` (`src/engine/renderModule/backends/metal/driverMetal.mm:L1132-L1136`, `:L1490-L1511`).
- **Ключ PSO строится строкой на каждый draw.** `pipelineKey` собирает `std::ostringstream` (id и поколение шейдера, число сэмплов, форматы, раскладку вершин, tess/geom, blend) и ищет `std::map<std::string, ...>` на каждом `ensurePipeline` (`src/engine/renderModule/backends/metal/driverMetal.mm:L546-L577`, `:L588-L589`); затем `setRenderPipelineState` вызывается снова при каждом draw (`:L677`). Для сравнения: Vulkan сравнивает структурный `PipelineKey`, DX12 тоже структурный.
- Бит `Dirty::PIPELINE` Metal не читает вообще (в `src/engine/renderModule/backends/metal/` нет обращений к `Dirty::`); общий смысл бита описан в [RHI](rhi.md).

!!! warning "Не подтверждено"
    По отчёту `docs/render-backends.md:77` утверждает, что `CreateMesh` для Metal не реализован, но `metal/meshMetal.mm` содержит `CreateMeshMetal`. Файл документации в рабочем дереве отсутствует, утверждение документа не проверено; наличие реализации в `meshMetal.mm` подтверждено только отчётом (не перечитывалось).

!!! warning "Не подтверждено"
    Реальная производительность, корректность argument buffers и универсальных мешей, поведение на iOS - не проверялись (нет Apple-оборудования и тестов).

## 9. Связанные уроки курса

- [Кадры в полёте](../../course/c2-gpu/frames-in-flight.md) - семафор Metal против fence'ов VK / DX12.
- [Дескрипторы и bindless](../../course/c2-gpu/descriptors-bindless.md) - argument buffers Tier 2.
- [SPIRV-Cross](../../course/c2-gpu/spirv-cross-compilation.md) - MSL 2.4, индексы служебных буферов.
- [GPU-конвейер](../../course/c2-gpu/gpu-pipeline.md).
