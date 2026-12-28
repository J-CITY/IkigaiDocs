---
title: RHI - DriverInterface и выбор бэкенда
description: Контракт DriverInterface, настройки RenderSettings, поведение по умолчанию (Unsupported*), самoрегистрация бэкендов и матрица возможностей GL / VK / DX12 / Metal
verified_at: c5ac025c
---

# RHI: `DriverInterface` и выбор бэкенда

## 1. Назначение и границы

RHI (Render Hardware Interface) в IkigaiEngine - это один абстрактный класс `DriverInterface` (`src/engine/renderModule/backends/interface/driverInterface.h:L104-L549`) и четыре реализации: OpenGL/GLES, Vulkan, DirectX 12, Metal. Страница описывает **контракт** (что обязан и что может сделать драйвер), настройки `RenderSettings`, правила выбора бэкенда во время запуска и сводную матрицу возможностей. Детали конкретных API: [OpenGL](backend-opengl.md), [Metal](backend-metal.md), `backend-vulkan.md`, `backend-dx12.md`. Что **не** входит: render graph (E5.5), pipeline JSON (E5.4), upscaler и frame generation как алгоритмы (E5.12).

!!! info "Вывод"
    Интерфейс - это **state-machine в стиле OpenGL** (setShader / setTexture / draw), поверх которого современные бэкенды (VK, DX12, Metal) лениво собирают pipeline state и дескрипторы. Командных буферов в публичном API нет: запись команд спрятана внутри драйвера. Это упрощает рендерер, но переносит стоимость на драйвер (например, в Vulkan смена любой привязки ведёт к новому descriptor set и перезаписи всех привязок шейдера, см. [бэкенд Vulkan](backend-vulkan.md), раздел 7.3).

## 2. Место в архитектуре

```mermaid
flowchart TD
    core["Core::Core<br/>core.cpp"] --> resolve["ResolveRenderBackend<br/>driverFactory.cpp"]
    resolve --> create["CreateRenderDriver"]
    create --> reg["backendFactories()<br/>unordered_map"]
    reg --> gl["DriverGl"]
    reg --> vk["DriverVk"]
    reg --> dx["DriverDx12"]
    reg --> mt["DriverMetal"]
    gl --> di["DriverInterface"]
    vk --> di
    dx --> di
    mt --> di
    renderer["Renderer / GameRenderer / RenderGraph"] --> di
```

`Core` вызывает `ResolveRenderBackend(settings)` и затем `CreateRenderDriver(settings.backend, *window)` (`src/engine/coreModule/core/core.cpp:L234`, `src/engine/coreModule/core/core.cpp:L311`; подробный порядок инициализации - в [app-lifecycle](../core/app-lifecycle.md)).

## 3. Основные типы

| Тип | Файл:строки | Роль |
|---|---|---|
| `RenderSettings` | `src/engine/renderModule/backends/interface/driverInterface.h:L70-L102` | Бэкенд, режим present, режим исполнения, число кадров в полёте, пайплайн, upscaler, framegen |
| `DriverInterface` | `src/engine/renderModule/backends/interface/driverInterface.h:L104-L549` | Абстрактный драйвер |
| `DriverInterface::Dirty` | `src/engine/renderModule/backends/interface/driverInterface.h:L106-L123` | Биты «грязного» состояния |
| реализации по умолчанию | `src/engine/renderModule/backends/interface/driverInterface.cpp:L64-L287` | `BindlessResourceTable`, requireOwnerThread, `withReplayAccess`, present-заглушки, хуки render graph, `fillBuffers`, `waitForCompletion`, `drainForShutdown`, `watchGpuWait` |
| `GpuFeatures`, `BufferUsage`, `UnsupportedGpuFeature` | `src/engine/renderModule/backends/interface/gpuFeatures.h:L8-L72` | Возможности GPU-driven рендеринга |
| `BindlessCapabilities`, `BindlessResourceTable` | `src/engine/renderModule/backends/interface/bindlessInterface.h:L12-L48`, `src/engine/renderModule/backends/interface/driverInterface.cpp:L64-L140` | Возможности и таблица bindless |
| `GpuCompletionToken`, `GpuCompletionSource` | `src/engine/renderModule/frame/gpuCompletion.h:L6-L27` | Токены завершения GPU-работы |
| `RegisterRenderBackend`, `ResolveRenderBackend`, `CreateRenderDriver` | `src/engine/renderModule/backends/driverFactory.cpp:L30-L32`, `:L215-L290`, `:L284-L301` | Реестр и выбор бэкенда |
| `RayTracingCapabilities` | `src/engine/renderModule/backends/interface/rayTracingInterface.h:L20-L27` | Возможности RT |

## 4. Контракт `DriverInterface` по областям

### 4.1 Жизненный цикл

`init / begin / end / submit / cleanup / resize` - чисто виртуальные (`src/engine/renderModule/backends/interface/driverInterface.h:L159-L161`, `:L177-L180`). `hasOpenRecording()` по умолчанию `true`: «immediate API всегда имеют работу, которую можно слить; командные бэкенды сообщают своё состояние записи» (`:L162-L165`). Новый контракт отказоустойчивости: `isDeviceLost()` (по умолчанию `false`), `hasGpuFailure()` (по умолчанию равен `isDeviceLost`), `drainForShutdown()` (дожидается последнего токена и present-ов frame generation), `rethrowRenderException` и статический `watchGpuWait`, который взводит watchdog на нативное ожидание (`:L167-L176`, `src/engine/renderModule/backends/interface/driverInterface.cpp:L262-L287`). `Renderer::shutdown` пропускает дренаж, если `hasGpuFailure()` ([architecture](architecture.md)). Реальные `submit()`:

- GL: `end(); begin();` (`src/engine/renderModule/backends/gl/driverGl.cpp:L716-L719`).
- Metal: рисует ImGui, затем `end(); begin();` (`src/engine/renderModule/backends/metal/driverMetal.mm:L339-L355`).
- VK и DX12: `presentFrame(); waitForPresentedFrame(); finishPresent();` - полный синхронный путь (`src/engine/renderModule/backends/vk/driverVk.cpp:L3154-L3158`, `src/engine/renderModule/backends/dx12/driverDx12.cpp:L1253-L1257`).

### 4.2 Фиксированное состояние и биты `Dirty`

Сеттеры `setPrimitiveMode / setRasterization / setViewport / setScissor / setBlending / setDepth / setStencil / setCull / setTriangleOrientation / clear / setClearColor` (`src/engine/renderModule/backends/interface/driverInterface.h:L182-L242`). Базовый класс хранит `std::bitset` из 12 флагов `Dirty` (`:L106-L131`) и методы `setDirty / clearDirty / isDirty` (`:L149-L157`). Драйвер ставит бит в сеттере, а применяет состояние лениво перед draw. Пример GL (`src/engine/renderModule/backends/gl/driverGl.cpp:L611-L622`):

```cpp
	if (isDirty(Dirty::DEPTH)) {
		clearDirty(Dirty::DEPTH);
		if (mDepth) {
			glEnable(GL_DEPTH_TEST);
			glDepthFunc(ComparaisonAlgorithmTable[static_cast<unsigned>(mDepth->mFunc)]);
			glDepthMask(mDepth->mWriteMask);
		}
		else {
			glDisable(GL_DEPTH_TEST);
			glDepthMask(true);
		}
	}
```

!!! abstract "Теория"
    Ленивое применение состояния (state caching / dirty flags) - стандартный приём слоёв абстракции над GL: дорогие вызовы драйвера делаются один раз перед draw, а не при каждом `setX`. Современные API (VK/DX12/Metal) требуют иной модели - готовых pipeline state objects. См. Wihlidal, «Optimizing the Graphics Pipeline with Compute» (GDC 2016) для общей картины перехода к GPU-driven; для PSO - спецификация Vulkan, раздел Pipelines.

!!! warning "Бит `Dirty::PIPELINE` не означает «ключ PSO изменился»"
    Бит ставится только в четырёх местах: при смене раскладки вершинных потоков (`src/engine/renderModule/backends/interface/driverInterface.h:L193-L196`, `:L207-L209`), в `invalidateCommandState` Vulkan в начале кадра (`src/engine/renderModule/backends/vk/driverVk.cpp:L992`), после `dispatch` (`:L3082`) и после ray-tracing вызова (`src/engine/renderModule/backends/vk/rayTracingVk.cpp:L1165`). Он лишь **принудительно заставляет перепривязать** pipeline. Читает его только Vulkan (`EnsureGraphicsPipelineState`, `src/engine/renderModule/backends/vk/driverVk.cpp:L1634-L1650`), и даже там на каждом draw строится и сравнивается полный структурный `PipelineKey`. DX12, Metal и GL бит не читают: DX12 строит ключ в `pipelineKey` на каждом draw, Metal собирает строковый ключ через `std::ostringstream` на каждом draw ([Metal](backend-metal.md)), GL не имеет PSO.

Вершинные потоки: `setVertexStreams(layout, streams)` валидирует `VertexLayout`, ставит `Dirty::VERTEX_BUFFER` и, если ключ раскладки изменился, `Dirty::PIPELINE` (`src/engine/renderModule/backends/interface/driverInterface.h:L191-L213`). Устаревший путь (`setVertexBuffer`, "legacy") остаётся для `Vertex`. `draw(DrawArguments)` по умолчанию бросает исключение при `baseVertex` или `firstInstance` (`:L216-L226`). Для visibility-буфера VG добавлен `clearIntColorAttachment` (по умолчанию бросает `UnsupportedGpuFeature`, `:L236-L240`).

### 4.3 Модель привязки ресурсов

`setTexture / setUniformBuffer / setStorageBuffer` - в двух вариантах: по слоту и по имени (`src/engine/renderModule/backends/interface/driverInterface.h:L473-L478`). `setPushConstant(stage, offset, size, data)` по умолчанию ничего не делает (`:L482`). `setStorageImage(binding, texture, mip, layer)` по умолчанию бросает `UnsupportedGpuFeature` (`:L412-L415`).

### 4.4 Compute и hooks render graph

`dispatch(x, y, z)` обязателен (`:L243`). Хуки графа - виртуальные методы с реализацией по умолчанию (`:L244-L267`):

- `renderGraphBarrier(bool uav)`, `renderGraphImageBarrier(texture, GraphImageBarrier)` и `renderGraphBufferBarrier(buffer, GraphBufferBarrier)` **по умолчанию бросают `std::logic_error`** (`src/engine/renderModule/backends/interface/driverInterface.cpp:L215-L233`), а не являются no-op. `renderGraphIndirectBarrier` - обёртка над буферным барьером `ComputeWriteWithTransfer -> Indirect` (`:L227-L229`). Переопределяют только VK и DX12 (`src/engine/renderModule/backends/vk/driverVk.h:L447-L449`, `src/engine/renderModule/backends/dx12/driverDx12.h:L157-L159`).
- `dispatchGraphGroups` по умолчанию вызывает `dispatch` (стадия, чьи доступы уже упорядочил граф; `:L244-L247`); `dispatchMipCompute` - тоже `dispatch` (`src/engine/renderModule/backends/interface/driverInterface.cpp:L223-L225`).
- Aliased render targets: `createAliasedRenderTargets` возвращает пустой результат, `activateAliasedRenderTarget` - no-op (`:L254-L257`). Async compute графа: `hasGraphComputeQueue()` и `supportsGraphComputeImages()` = `false`, `dispatchGraphCompute` откатывается к `dispatchComputeProgram`, `joinGraphCompute` - no-op (`:L258-L267`).

Вызовы делает `GameRenderer` из цикла расписания через `execute(lambda)` (`src/engine/renderModule/gameRenderer.cpp:L1482-L1523`). Так как реализации по умолчанию бросают, на GL и Metal они не вызываются: явный граф запрещён там уже при компиляции (адаптер требует Vulkan или DX12, `src/engine/renderModule/renderGraph/pipelineGraphAdapter.cpp:L200-L203`), а в legacy-режиме барьеров компилятор не выдаёт ([render-graph](render-graph.md)). Это закрывает вопрос черновика о том, как избегается вызов на GL/Metal.

### 4.5 Bindless

Контракт: `bindlessCapabilities()` (по умолчанию пустая структуру: всё `false`, лимиты 0), `supportsVertexPulling()` (по умолчанию `false`), `maxFragmentSampledTextures()` (по умолчанию 16) - `src/engine/renderModule/backends/interface/driverInterface.h:L268-L276`.

Регистрация: `registerBindlessTexture(binding, texture, capacity=64)` и `registerBindlessBuffer(...)` проверяют, что бэкенд поддерживает таблицу и ёмкость не больше лимита, иначе бросают `std::runtime_error` (`:L279-L299`).

Семантика `BindlessResourceTable` (`src/engine/renderModule/backends/interface/bindlessInterface.h:L31-L48`, реализация - `src/engine/renderModule/backends/interface/driverInterface.cpp:L64-L140`):

- одна таблица на binding, один тип ресурса, ёмкость фиксирована при первом `add`;
- слот 0 - ресурс по умолчанию; `get(index)` возвращает слот 0, если индекс вне диапазона или слот освобождён (`src/engine/renderModule/backends/interface/driverInterface.cpp:L100-L108`);
- повторная регистрация того же ресурса возвращает прежний хэндл (`:L82-L86`);
- `release` не переиспользует слот сразу: он становится «надгробием» с увеличенным `generation` (`:L110-L127`), поэтому устаревший хэндл даёт `Stale bindless resource handle`; индексы в долгоживущих буферах материалов/мешей остаются безопасными (комментарий `bindlessInterface.h:L31-L33`);
- **новое:** индекс можно вернуть в оборот через `recycle`, но только драйвер (он `friend`), и только когда все CPU-снимки и GPU-обращения к старому индексу завершены (`bindlessInterface.h:L44-L47`, `src/engine/renderModule/backends/interface/driverInterface.cpp:L130-L140`); `add` сначала берёт индексы из `reusableIndices` (`:L87-L94`). Драйверы переопределяют `prepareBindlessMutation` и `onBindlessResourceReleased` (`src/engine/renderModule/backends/interface/driverInterface.h:L301-L309`);
- `revision` растёт при `add` и `release` - по нему бэкенды инвалидируют кэш снимков (например DX12).

`bindlessTable(uniform, count)` проверяет совпадение ёмкости и тип вида (cube / 3D / 2D array / 2D; DEPTH допускается для 2D) - `src/engine/renderModule/backends/interface/driverInterface.h:L312-L335`.

!!! abstract "Теория"
    Bindless-ресурсы и non-uniform indexing подробно разобраны в уроке [Дескрипторы и bindless](../../course/c2-gpu/descriptors-bindless.md). Для Vulkan - расширение `VK_EXT_descriptor_indexing` (ядро 1.2); для DX12 - Resource Binding Tier 2/3 и Shader Model 6.6.

### 4.6 GPU-driven API

`gpuFeatures()` возвращает структуру `GpuFeatures` (`src/engine/renderModule/backends/interface/driverInterface.h:L371-L376`, `src/engine/renderModule/backends/interface/gpuFeatures.h:L8-L30`). Поведение по умолчанию (все методы бросают `UnsupportedGpuFeature`, кроме указанных):

| Метод | Строки | По умолчанию |
|---|---|---|
| `createStorageBuffer(..., BufferUsage)` | `src/engine/renderModule/backends/interface/driverInterface.h:L378-L380` | бросает |
| `fillBuffer`, `copyBuffer`, `readBuffer` | `:L381-L391` | бросает |
| `fillBuffers` | `src/engine/renderModule/backends/interface/driverInterface.cpp:L248-L252` | цикл по `fillBuffer` |
| `requestBufferReadback` / `collectBufferReadback` | `src/engine/renderModule/backends/interface/driverInterface.h:L395-L400` | бросает / `false` |
| `drawIndexedIndirect[Count]`, `dispatchIndirect` | `:L402-L411` | бросает |

Эти умолчания переопределяют Vulkan, DX12 и (после коммита `f7d0a508`) Metal: на Metal реализованы `gpuFeatures`, `createStorageBuffer(..., BufferUsage)`, `fillBuffer(s)`, `copyBuffer`, `readBuffer`, оба вида readback, `drawIndexedIndirect[Count]` и `dispatchIndirect` (`src/engine/renderModule/backends/metal/gpuDrivenMetal.mm:L127-L568`). Поэтому формула «GPU-driven только VK и DX12» устарела (см. и обновлённый комментарий в `src/engine/renderModule/backends/interface/gpuFeatures.h:L6`); признак поддержки проверяйте через `gpuFeatures()`.

Раскладки `DrawIndexedIndirectCommand` (20 байт) и `DispatchIndirectCommand` (12 байт) совпадают с Vulkan и D3D12 и закреплены `static_assert` (`src/engine/renderModule/backends/interface/gpuFeatures.h:L51-L67`).

### 4.7 Timestamps

`timestampQueryCapacity()` = 0 по умолчанию, `writeTimestamp` бросает, `readTimestamps` возвращает `false` (`src/engine/renderModule/backends/interface/driverInterface.h:L417-L426`). Потребитель - `GpuStageProfiler`.

### 4.8 Ray tracing и reflected compute

`rayTracingCapabilities()` по умолчанию пустая (`:L368-L370`). `createRayTracingVertexBuffer` бросает `UnsupportedRayTracing`; остальные методы (`createBottomLevelAS`, `createTopLevelAS`, `refit*`, `traceRays`, `dispatchRayQueries`, `createComputeProgram`, `dispatchComputeProgram`, `createRayTracingProgram`) бросают обычный `std::runtime_error` (`:L430-L460`) - то есть тип исключения **не единообразен**. Metal переопределяет `createComputeProgram` / `dispatchComputeProgram` всегда, а при `USE_RAY_TRACING` - ещё `rayTracingCapabilities`, `createRayTracingProgram`, `dispatchRayQueries`, `createRayTracingVertexBuffer`, `createBottomLevelAS`, `createTopLevelAS` и `refit*` (`src/engine/renderModule/backends/metal/driverMetal.h:L80-L91`); `traceRays` на Metal не переопределён.

### 4.9 Readback

`readTexture(texture, mip, layer)` по умолчанию бросает `std::runtime_error`, `readIntTexture` - `UnsupportedGpuFeature` (`:L464-L469`). Оба синхронные: «submit and complete the frame before calling».

### 4.10 Present и upscaler / framegen

`presentFrame / waitForPresentedFrame / finishPresent / presentedFrameWait` - приватные виртуальные (`:L535-L540`); `presentedFrameWait` возвращает функцию, которую `Renderer` выполняет на потоке GPU-completion. Реализации по умолчанию бросают `std::logic_error` («Backend does not support threaded presentation» / «...pipelined frame completion») - `src/engine/renderModule/backends/interface/driverInterface.cpp:L199-L213`. Их переопределяют VK и DX12 (`src/engine/renderModule/backends/vk/driverVk.h:L532-L535`, `src/engine/renderModule/backends/dx12/driverDx12.h:L604-L610`).

`createUpscaler` и `createFrameGeneration` по умолчанию бросают `UnsupportedUpscaler` / `UnsupportedFrameGeneration` (`src/engine/renderModule/backends/interface/driverInterface.h:L336-L345`). Оркестрация framegen (`prepareFrameGeneration`, `dispatchFrameGeneration`) - в базовом классе (`:L346-L347`); там же `setTemporalCamera`, `latency*` и `renderPresentationUI` (`:L348-L358`), реализация в `backends/frameGeneration.cpp` (E5.12).

### 4.11 Владение, потоки, токены завершения

- `requireOwnerThread()` проверяет, что вызов идёт с потока-владельца, если только текущий поток не выполняет replay этого драйвера (`src/engine/renderModule/backends/interface/driverInterface.cpp:L150-L154`; `withReplayAccess` выставляет `sReplayDriver` на время воспроизведения, `:L160-L170`). `DriverInterface::Get()` вызывает `prepareAccess()`, который проверяет владельца и вызывает `mAccessBoundary` (граница доступа, её ставит `Renderer`) - `:L172-L184`.
- `GpuCompletionSource` - один упорядоченный «домен»: `submitted()` выдаёт токен, `completed(token)` публикует завершение; значения разных доменов несравнимы, а нативные callback'и могут публиковать завершение, тогда как запись остаётся только на потоке-владельце (`src/engine/renderModule/frame/gpuCompletion.h:L12-L14`).
- `waitForCompletion(token)` по умолчанию валидирует токен и бросает, если он не завершён (`src/engine/renderModule/backends/interface/driverInterface.cpp:L254-L260`). Переопределяют: GL (`glFinish`, `src/engine/renderModule/backends/gl/driverGl.cpp:L728-L735`), Metal (пустой command buffer + `waitUntilCompleted`, `src/engine/renderModule/backends/metal/driverMetal.mm:L357-L369`), VK и DX12.

```mermaid
sequenceDiagram
    participant R as Renderer (поток-владелец)
    participant D as DriverXxx
    participant S as GpuCompletionSource
    R->>D: end()
    D->>S: submitted() -> token
    D->>D: commit / glFinish / Signal
    D-->>S: completed(token) из callback или сразу
    R->>D: waitForCompletion(token)
    D->>S: isComplete(token)?
```

## 5. Жизненный цикл ключевых объектов

**Драйвер.** Создаётся фабрикой из `CreateRenderDriver` (`src/engine/renderModule/backends/driverFactory.cpp:L284-L301`), которая вызывает `DriverInterface::SetActive(driver.get())` - драйвер становится глобальным синглтоном для `DriverInterface::Get()`. Время жизни: `unique_ptr` у `Core`.

**Таблица bindless.** Создаётся лениво при первой `registerBindless*` (`mBindlessTables[binding]`), хранит `shared_ptr` на ресурсы; освобождение слота обнуляет указатели (`src/engine/renderModule/backends/interface/driverInterface.cpp:L110-L127`).

**Токен завершения.** `submitted()` -> нативная работа на GPU -> `completed(token)`; ресурсы с отложенным удалением освобождаются, когда токен завершён (VK / DX12, см. их страницы).

## 6. Практические примеры

### 6.1 Перечисление настроек в JSON

Поля `RenderSettings` сериализуются через serdepp (`src/engine/renderModule/backends/interface/driverInterface.h:L92-L101`): `backend`, `pipeline`, `execution`, `upscaler`, `frameGeneration`, `presentMode`; все с `default_`. Файл - `/Configs/render.json` (игра переопределяет движок; по отчёту исследования - см. раздел 8).

### 6.2 Самoрегистрация бэкенда

Каждый бэкенд регистрируется статическим инициализатором в своей единице трансляции под `#ifdef <X>_BACKEND`:

`src/engine/renderModule/backends/vk/driverVk.cpp:L3401-L3408`
```cpp
namespace {
const bool kRegisterVkBackend = [] {
	IKIGAI::RENDER::RegisterRenderBackend(IKIGAI::RENDER::RenderSettings::Backend::VULKAN,
		[] { return std::make_unique<IKIGAI::RENDER::DriverVk>(); });
	return true;
}();
}
#endif
```

Остальные: GL `src/engine/renderModule/backends/gl/driverGl.cpp:L962-L969`, DX12 `src/engine/renderModule/backends/dx12/driverDx12.cpp:L2831-L2838`, Metal `src/engine/renderModule/backends/metal/driverMetal.mm:L144-L149`.

!!! info "Вывод"
    «Скомпилирован ли бэкенд» определяется не `#ifdef` в фабрике, а **наличием записи в реестре** (`IsBackendCompiled` = `backendFactories().contains(backend)`, `src/engine/renderModule/backends/driverFactory.cpp:L79-L81`). Следовательно, если линкер отбросит объектный файл без внешних ссылок (например, из статической библиотеки), бэкенд молча пропадёт; это общая особенность паттерна static-initializer registration.

### 6.3 Правила `ResolveRenderBackend`

`src/engine/renderModule/backends/driverFactory.cpp:L215-L290`. Порядок применения CLI-переопределений: execution, presentMode, frameGeneration, multiplier, upscaler, quality, pipeline, backend (`:L216-L238`). Далее:

1. Если бэкенд из JSON не скомпилирован и **нет** CLI-переопределения бэкенда, выбирается единственный скомпилированный; при нескольких - `ValidateBackendAvailable` бросает (`:L239-L256`).
2. `FramesInFlight` читается из `Execution` JSON пайплайна, диапазон 1..4 (`:L258-L270`); значение > 1 принудительно переводит режим в `PIPELINED`, но если CLI явно задал не-`PIPELINED`, бросается исключение (`:L271-L276`).
3. `framesInFlight` = значение из пайплайна, иначе 2 для pipelined и 1 в остальных случаях (`:L277`).
4. `DEFERRED / THREADED / PIPELINED` - только VK или DX12 (`:L278-L281`).
5. `THREADED / PIPELINED` - только Windows и не OCULUS (`:L282-L286`).

Проверка «pipelined требует отключённых upscaler и framegen», бывшая пунктом 4 черновика, из кода удалена ([architecture](architecture.md), раздел 6.2).

Имена бэкендов для `--render-backend`: `opengl|gl`, `vulkan|vk`, `directx12|dx12|d3d12`, `metal` (`:L62-L77`). Present-mode: `default|fifo|vsync|mailbox|immediate|novsync` (`:L167-L183`). Множитель framegen - 2..6 (`:L161-L166`).

## 7. Конфигурация

| Ключ / флаг | Где | Значения |
|---|---|---|
| `backend` | JSON `RenderSettings` | `OPENGL, VULKAN, DIRECTX12, METAL` (`src/engine/renderModule/backends/interface/driverInterface.h:L71`) |
| `execution` | JSON, `SetCliRenderExecutorOverride` (`src/engine/renderModule/backends/driverFactory.cpp:L196-L213`) | `immediate / deferred / threaded / pipelined` |
| `presentMode` | JSON, CLI | `DEFAULT, FIFO, MAILBOX, IMMEDIATE` (`src/engine/renderModule/backends/interface/driverInterface.h:L75`) |
| `upscaler`, `frameGeneration` | JSON, CLI | `off / fsr / dlss / auto` (`src/engine/renderModule/backends/driverFactory.cpp:L112-L160`) |
| `pipeline` | JSON, CLI | путь к pipeline JSON; из него берётся `Execution.FramesInFlight` |

Семантика `PresentMode` из комментария: `DEFAULT` сохраняет историческое поведение бэкенда (VK FIFO, DX12 - `frameGeneration.vsync`), `FIFO` форсирует vsync, `MAILBOX`/`IMMEDIATE` его выключают; на DX12 оба дают interval 0; неподдерживаемые режимы Vulkan откатываются к FIFO (`src/engine/renderModule/backends/interface/driverInterface.h:L72-L74`). Остальные CLI-флаги и CMake-опции `USE_*` - в справочнике [CLI / CMake](../reference/cli-cmake-env.md).

## 8. Матрица возможностей

Условные обозначения: ссылка на код = подтверждено чтением кода; **НП** = «Не подтверждено» (из отчёта исследования, в коде этой страницы не проверено). Значения «зависит» означают проверку возможностей устройства в рантайме.

| Возможность | OpenGL / GLES | Vulkan | DirectX 12 | Metal |
|---|---|---|---|---|
| Bindless sampled textures | ARB_bindless_texture + NV_gpu_shader5, лимит 128; GLES/Apple/Emscripten - нет (`src/engine/renderModule/backends/gl/driverGl.cpp:L892-L898`) | зависит от `shaderSampledImageArrayNonUniformIndexing`, лимит - min из 4 лимитов (`src/engine/renderModule/backends/vk/driverVk.cpp:L628-L634`) | Resource Binding Tier >= 2, лимит 128 (`src/engine/renderModule/backends/dx12/driverDx12.cpp:L2561-L2567`) | Argument Buffers Tier 2, лимит 128 (`src/engine/renderModule/backends/metal/driverMetal.mm:L1428-L1431`) |
| Bindless storage buffers | нет (0) (`src/engine/renderModule/backends/gl/driverGl.cpp:L894-L895`) | зависит (`src/engine/renderModule/backends/vk/driverVk.cpp:L629`, лимит `:L635-L636`) | да при Tier >= 2, лимит 64 (`src/engine/renderModule/backends/dx12/driverDx12.cpp:L2567`) | да, лимит 64 (`src/engine/renderModule/backends/metal/driverMetal.mm:L1430`) |
| Runtime arrays | нет (`false`) | зависит от `runtimeDescriptorArray` (`src/engine/renderModule/backends/vk/driverVk.cpp:L631`) | `true` только при Tier 3 (`src/engine/renderModule/backends/dx12/driverDx12.cpp:L2567`) | `true` при Tier 2 (раньше `false`; `src/engine/renderModule/backends/metal/driverMetal.mm:L1430`) |
| Vertex pulling (`supportsVertexPulling`) | `true` при SSBO: GLES с SSBO (3.1+) или GL >= 4.3 (`src/engine/renderModule/backends/gl/driverGl.cpp:L905-L915`) | `true` (`src/engine/renderModule/backends/vk/driverVk.h:L465-L467`) | `true` (`src/engine/renderModule/backends/dx12/driverDx12.h:L170-L172`) | `true` (`src/engine/renderModule/backends/metal/driverMetal.h:L96-L98`) |
| Compute (`dispatch`) | desktop GL 4.3+, не Apple (`src/engine/renderModule/backends/gl/driverGl.cpp:L411-L424`) | да (`GpuFeatures.Compute = true`, `src/engine/renderModule/backends/vk/gpuDrivenVk.cpp:L77`) | да (набор `GpuFeatures`, `src/engine/renderModule/backends/dx12/gpuDrivenDx12.cpp:L70-L80`) | да (`src/engine/renderModule/backends/metal/gpuDrivenMetal.mm:L394-L429`) |
| `GpuFeatures` (GPU-driven API) | нет, значения по умолчанию (`src/engine/renderModule/backends/interface/driverInterface.h:L374-L376`) | да (`src/engine/renderModule/backends/vk/gpuDrivenVk.cpp:L66-L114`) | да (`src/engine/renderModule/backends/dx12/gpuDrivenDx12.cpp:L68-L106`) | да, `Compute`, `Buffer*`, `DrawIndirect`, `DispatchIndirect`; `DrawIndirectCount` на Apple4+ (`src/engine/renderModule/backends/metal/gpuDrivenMetal.mm:L127-L148`) |
| Indirect draw count | нет | зависит: `drawIndirectCount` + `multiDrawIndirect`, отключается `IKIGAI_DISABLE_DRAW_INDIRECT_COUNT` (`src/engine/renderModule/backends/vk/gpuDrivenVk.cpp:L86-L93`) | да, кроме env-переключателя (`src/engine/renderModule/backends/dx12/gpuDrivenDx12.cpp:L78`) | зависит: семейство Apple4+ и без env-переключателя; реализовано через ICB (`src/engine/renderModule/backends/metal/gpuDrivenMetal.mm:L139-L141`, `:L518-L568`) |
| Int64 buffer atomics | нет | зависит (`src/engine/renderModule/backends/vk/gpuDrivenVk.cpp:L98`) | всегда `false` (`src/engine/renderModule/backends/dx12/gpuDrivenDx12.cpp:L91-L94`) | нет |
| Ray tracing | нет (`rayTracingCapabilities` по умолчанию, `src/engine/renderModule/backends/interface/driverInterface.h:L368-L370`) | да, при наличии расширений (`src/engine/renderModule/backends/vk/driverVk.h:L105-L107`) | да, при наличии DXR (`src/engine/renderModule/backends/dx12/driverDx12.h:L101-L103`) | частично: acceleration structures и ray query при `USE_RAY_TRACING` и `supportsRaytracing`, без RT-пайплайна и `traceRays` (`src/engine/renderModule/backends/metal/driverMetal.mm:L1413-L1426`) |
| Upscalers (DLSS/FSR) | нет (`src/engine/renderModule/backends/interface/driverInterface.h:L336-L338`) | переопределён `createUpscaler` (`src/engine/renderModule/backends/vk/driverVk.h:L80`); состав SDK - НП | переопределён (`src/engine/renderModule/backends/dx12/driverDx12.h:L79`); состав SDK - НП | нет |
| Frame generation | нет | переопределён `createFrameGeneration` (`src/engine/renderModule/backends/vk/driverVk.h:L81`) | переопределён (`src/engine/renderModule/backends/dx12/driverDx12.h:L80`) | нет |
| GPU timestamps | нет (`timestampQueryCapacity()` = 0) | да (`src/engine/renderModule/backends/vk/driverVk.h:L152`, `src/engine/renderModule/backends/vk/gpuDrivenVk.cpp:L116-L121`) | да (`src/engine/renderModule/backends/dx12/driverDx12.h:L176`, `src/engine/renderModule/backends/dx12/gpuDrivenDx12.cpp:L114-L121`) | нет |
| Async compute графа (`hasGraphComputeQueue`) | нет | при наличии очереди (`src/engine/renderModule/backends/vk/driverVk.cpp:L1077-L1079`) | при наличии очереди (`src/engine/renderModule/backends/dx12/driverDx12.cpp:L1448-L1450`) | нет |
| Хуки render graph (`renderGraphBarrier`, `...ImageBarrier`, `...BufferBarrier`) | бросают (по умолчанию) | переопределён (`src/engine/renderModule/backends/vk/driverVk.h:L447-L449`) | переопределён (`src/engine/renderModule/backends/dx12/driverDx12.h:L157-L159`) | бросает (по умолчанию) |
| Aliased render targets | нет (пустой результат) | да (`src/engine/renderModule/backends/vk/driverVk.h:L450`) | да (`src/engine/renderModule/backends/dx12/driverDx12.h:L160`) | нет |
| `setStorageImage` | бросает | да (`src/engine/renderModule/backends/vk/driverVk.h:L453`) | да (`src/engine/renderModule/backends/dx12/driverDx12.h:L163`) | бросает |
| `readTexture` | desktop GL (`src/engine/renderModule/backends/gl/driverGl.cpp`, ветка `#else` бросает) | да, синхронный | да, синхронный | да, синхронный (`src/engine/renderModule/backends/metal/driverMetal.mm:L252-L305`) |
| Deferred/Threaded/Pipelined execution | нет (`src/engine/renderModule/backends/driverFactory.cpp:L278-L281`) | да | да | нет |
| Mesh/task shaders | нет в интерфейсе (`ShaderType` без MESH/TASK, **НП** - не перепроверено) | нет | нет | нет |

Построчные детали VK и DX12 (напр. «DX12 int64 atomics = false») вынесены в их страницы; здесь приведены только факты, найденные в `gpuDriven*.cpp` и заголовках драйверов.

## 9. Ограничения и типичные ошибки

- **Разное поведение «не поддерживается».** Часть методов бросает `UnsupportedGpuFeature` / `UnsupportedRayTracing` / `UnsupportedUpscaler` / `UnsupportedFrameGeneration`, часть - `std::runtime_error`, часть - `std::logic_error`, часть тихо ничего не делает (`setPushConstant`, `activateAliasedRenderTarget`). Код вызывающей стороны, который ловит только `UnsupportedGpuFeature`, пропустит остальные. Сначала проверяйте `gpuFeatures()` / `rayTracingCapabilities()` / `bindlessCapabilities()`.
- **Режим pipelined** больше не блокирует upscaler и framegen на уровне фабрики; поддержка зависит от драйвера ([upscaling-framegen](upscaling-framegen.md)).
- **GPU-ошибки:** после `hasGpuFailure()` рендер пропускает дренаж на shutdown; проверяйте это состояние, а не пытайтесь ждать токены.
- **Нет переключения бэкенда без перезапуска**: бэкенд выбирается один раз в `Core::Core` (`src/engine/coreModule/core/core.cpp:L234`, `:L311`).
- **Единственный глобальный драйвер**: `DriverInterface::Get()` через `sActive` (`src/engine/renderModule/backends/interface/driverInterface.h:L525-L548`); при тестах с несколькими драйверами нужен `SetActive`.

!!! bug "Подозрение"
    `DriverInterface::readTexture` объявлена как `virtual std::vector<float> readTexture(std::shared_ptr<TextureInterface> texture, unsigned mip, unsigned layer)` с неиспользуемыми параметрами и бросает `std::runtime_error` (`src/engine/renderModule/backends/interface/driverInterface.h:L467-L469`), тогда как соседний `readIntTexture` бросает `UnsupportedGpuFeature` (`:L464-L466`). Типы исключений для «readback недоступен» различаются.

Работа исполнителей и `GpuCompletionSource` описана в [architecture](architecture.md); страница RHI на них только ссылается.

## 10. Связанные уроки курса

- [Кадры в полёте](../../course/c2-gpu/frames-in-flight.md) - сравнение `glFinish`, fence на swapchain image, `RecordingSlot` и semaphore Metal.
- [Дескрипторы и bindless](../../course/c2-gpu/descriptors-bindless.md) - как таблица `BindlessResourceTable` отображается на VK / DX12 / Metal / GL.
- [Компиляция через SPIR-V Cross](../../course/c2-gpu/spirv-cross-compilation.md) - один источник GLSL -> четыре целевых языка.
- [GPU-конвейер](../../course/c2-gpu/gpu-pipeline.md) - общая модель от команд CPU до present.
- Страницы бэкендов: [OpenGL](backend-opengl.md), [Metal](backend-metal.md), [Vulkan](backend-vulkan.md), [DX12](backend-dx12.md).
