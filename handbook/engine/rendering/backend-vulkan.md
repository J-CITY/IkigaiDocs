---
title: Бэкенд Vulkan (DriverVk)
description: Инициализация, очереди, кадры, динамический rendering, дескрипторы, загрузка данных, барьеры, GPU-driven, трассировка лучей
verified_at: c5ac025c
---

# Бэкенд Vulkan (`DriverVk`)

## 1. Назначение и границы

Страница описывает реализацию `DriverInterface` поверх Vulkan: `DriverVk` и файлы каталога `src/engine/renderModule/backends/vk/`. Абстрактный контракт драйвера разобран в [RHI](rhi.md), общая архитектура рендера в [архитектуре рендера](architecture.md), DX12-аналог в [бэкенде DX12](backend-dx12.md). Апскейлеры и frame generation вынесены в [отдельную страницу](upscaling-framegen.md).

!!! info "Вывод"
    `DriverVk` построен как **immediate-mode состояние поверх Vulkan**: пользователь вызывает `setShader/setTexture/draw`, а драйвер лениво создаёт pipeline, выделяет новый descriptor set каждый раз, когда набор привязок изменился (не на каждый draw, см. 7.3), и вставляет грубые барьеры. Это упрощает перенос с OpenGL, но платит CPU-временем (перезапись дескрипторов при смене привязок) и GPU-перекрытием (барьеры `ALL_COMMANDS`, слой `GENERAL` для большинства образов). Подробности в разделах 7.3 и 10.

## 2. Место в архитектуре

```mermaid
flowchart TD
    GR["GameRenderer / RenderGraph"] --> DI["DriverInterface"]
    DI --> DVK["DriverVk"]
    DVK --> VMA["VMA allocator"]
    DVK --> SC["SwapchainContextVk -> Frame[]"]
    DVK --> PS["mStates: lazy pipelines"]
    DVK --> DP["Descriptor pools (sets on binding change)"]
    DVK --> Q["mQueue (graphics) + mGraphComputeQueue"]
    DVK --> TS["Timestamp query pool"]
    DVK --> RT["rayTracingVk.cpp"]
    DVK --> GD["gpuDrivenVk.cpp"]
    DVK --> UP["upscalerVk / frameGenerationVk / streamlineVk"]
```

Класс использует `vulkan_raii.hpp` и загрузчик volk (`volkLoadInstance`, `volkLoadDevice`: `src/engine/renderModule/backends/vk/driverVk.cpp:L510`, `:L728`).

## 3. Основные типы

| Тип / функция | Файл:строки | Роль |
|---|---|---|
| `DriverVk` | `src/engine/renderModule/backends/vk/driverVk.h:L42` | Реализация `DriverInterface` |
| `DriverVk::Frame` | `src/engine/renderModule/backends/vk/driverVk.h:L190-L209` | Ресурсы одного кадра: fence, семафоры, command buffer, отложенное удаление |
| `SwapchainContextVk` | `src/engine/renderModule/backends/vk/driverVk.h:L211-L226` | Surface, swapchain, колбэки SDK (Streamline/FSR), массив `frames` |
| `DriverVk::init` | `src/engine/renderModule/backends/vk/driverVk.cpp:L386-L901` | Instance, device, VMA, очереди, swapchain |
| `createDrawDescriptorPool` | `src/engine/renderModule/backends/vk/driverVk.cpp:L378-L384` | Пул дескрипторов для draw/dispatch |
| `PushDescriptors` | `src/engine/renderModule/backends/vk/driverVk.cpp:L2354-L2533` | Запись привязок в новый set, пропуск при неизменных привязках |
| `begin / end / submitGraphics` | `src/engine/renderModule/backends/vk/driverVk.cpp:L951-L1075` | Запись кадра и submit |
| `createState` | `src/engine/renderModule/backends/vk/driverVk.cpp:L1186-L1352` | Создание графического pipeline |
| `graphicsPipelineKey`, `EnsureGraphicsPipelineState` | `src/engine/renderModule/backends/vk/driverVk.cpp:L1611-L1650` | Структурный ключ и ленивый кэш pipeline |
| `initializePipelineCache`, `savePipelineCache` | `src/engine/renderModule/backends/vk/driverVk.cpp:L209-L275` | Дисковый кэш `VkPipelineCache` |
| `requireUsableDevice`, `checkFrameResult`, `drainForShutdown` | `src/engine/renderModule/backends/vk/driverVk.cpp:L1740-L1892` | Состояние устройства и безопасное завершение |
| `createSwapchain` / `createSwapchainFrames` | `src/engine/renderModule/backends/vk/driverVk.cpp:L1979-L2139` | Swapchain и `Frame[]` |
| `beginRenderPass` | `src/engine/renderModule/backends/vk/driverVk.cpp:L2155-L2215` | Dynamic rendering |
| `renderGraphBarrier`, `renderGraphImageBarrier`, `activateAliasedRenderTarget` | `src/engine/renderModule/backends/vk/driverVk.cpp:L3104-L3152` | Хуки барьеров графа |
| `renderGraphBufferBarrier` | `src/engine/renderModule/backends/vk/gpuDrivenVk.cpp:L334-L375` | Буферные барьеры графа |
| `UploadBufferVk` | `src/engine/renderModule/backends/vk/bufferUploadVk.cpp:L27-L52` | Загрузка в буфер |
| `UniformBufferVk::snapshot` | `src/engine/renderModule/backends/vk/uniformBufferVk.cpp:L57-L81` | Пул snapshot-буферов uniform |
| `buildAS` | `src/engine/renderModule/backends/vk/rayTracingVk.cpp:L255-L340` | Сборка BLAS/TLAS |
| `createUpscaler` | `src/engine/renderModule/backends/vk/upscalerVk.cpp:L118-L133` | Фабрика апскейлеров |

## 4. Потоки данных и последовательности вызовов

### 4.1 Инициализация (`DriverVk::init`)

1. **Instance.** Только в `DEBUG` подключается `VK_LAYER_KHRONOS_validation` и `eSynchronizationValidation` (`src/engine/renderModule/backends/vk/driverVk.cpp:L401-L408`, `:L460-L478`; если слой не установлен, печатается сообщение и запуск продолжается). Если установлено расширение portability enumeration (MoltenVK), оно добавляется вместе с флагом `eEnumeratePortabilityKHR` (`:L413-L418`, `:L436-L438`). Версия API подбирается перебором 1.3, 1.2, 1.1: при `vk::IncompatibleDriverError` берётся следующая (`:L465-L492`).
2. **Физическое устройство.** Берётся первое `eDiscreteGpu`, иначе индекс 0; в коде TODO про выбор по `Adapter` (`:L517-L530`). Семейство очередей - первое с `eGraphics` (`:L533-L540`).
3. **Расширения устройства.** Обязательные: swapchain, push descriptor, extended dynamic state 3 (`:L545-L560`). Остальное (ray tracing, timeline semaphore, bindless-индексирование, `samplerFilterMinmax`, draw indirect count, int64-атомики) проверяется «по возможностям» и цепляется в цепочку `mRTCoreFeatures` (`:L572-L687`).
4. **VMA.** `vmaCreateAllocator` с `vulkanApiVersion = VK_API_VERSION_1_3`; флаг `BUFFER_DEVICE_ADDRESS` ставится при наличии acceleration structure (`:L738-L754`).
5. **Очереди.** См. раздел 5.
6. **Swapchain.** Предпочтительный формат `B8G8R8A8_UNORM` (`:L870-L897`), затем `createSwapchain`, `nextFrame`, `begin` (`:L898-L900`). Конструктор `DriverVk` после `init` вызывает `initializePipelineCache` (`:L200-L208`).

```mermaid
sequenceDiagram
    autonumber
    participant C as Core / Renderer
    participant D as DriverVk
    participant V as Vulkan
    C->>D: init()
    D->>V: createInstance (1.3 -> 1.2 -> 1.1)
    D->>V: pick discrete GPU, queue family (graphics)
    D->>V: createDevice(features chain)
    D->>V: vmaCreateAllocator
    D->>V: createSwapchain + Frame[]
    D->>V: begin() (command buffer open)
```

!!! warning "Не подтверждено"
    Какой именно набор расширений реально включается на конкретной видеокарте, зависит от `configureRayTracing`, `configureGpuFeatures`, `configureUpscalerExtensions`, `configureStreamlineExtensions`. В этой странице перечислены только ветки, прочитанные в `init`.

## 5. Очереди, async compute и timeline semaphore

- **Графическая очередь** `mQueue = getQueue(mQueueFamilyIndex, 0)` (`src/engine/renderModule/backends/vk/driverVk.cpp:L799`).
- **Очереди для SDK.** При сборке с `IKIGAI_USE_FSR_FRAME_GENERATION` или `IKIGAI_USE_STREAMLINE` и семействе с `queueCount >= 4` запрашиваются четыре очереди одного семейства; индексы 1-3 сохраняются в `mPresentationQueues` (`:L575-L579`, `:L815-L819`).
- **Async compute граф-очередь** создаётся только если `settings.pipelined()` и устройство поддерживает `timelineSemaphore` (`:L594-L616`). Ищется семейство «только compute»; если его нет, берётся свободный слот в графическом семействе. Затем создаются `mGraphComputePool` и **два timeline-семафора** `mGraphGraphicsTimeline` / `mGraphComputeTimeline` (`:L799-L812`).
- Передача буферов между очередями: `splitGraphGraphics`, `joinGraphCompute`, `transferGraphResources` (`:L1085-L1159`). Последняя вставляет барьеры с `srcQueueFamilyIndex/dstQueueFamilyIndex` (release и acquire) для буферов и - после правок барьеров - для образов (`mGraphComputeImages`); `supportsGraphComputeImages()` равен `hasGraphComputeQueue()` (`:L1077-L1083`). Это классическая передача владения.
- `submitGraphics` собирает ожидания: семафор acquire (бинарный) и, если есть, timeline-семафор compute со значением `mGraphGraphicsWait`; сигнал либо `renderComplete`, либо timeline графики (`:L1044-L1075`).

```cpp
// src/engine/renderModule/backends/vk/driverVk.cpp:L1059-L1072
	if (mGraphGraphicsWait) {
		waits[waitCount] = *mGraphComputeTimeline;
		waitValues[waitCount++] = mGraphGraphicsWait;
	}
	const auto signal = graphSignal ? *mGraphGraphicsTimeline : renderComplete;
	const uint32_t signalCount = signal ? 1 : 0;
	const vk::TimelineSemaphoreSubmitInfo timeline(waitCount, waitValues.data(), signalCount, &graphSignal);
	const auto command = *getCurrentFrame().mCommandBuffer;
	vk::SubmitInfo submit(waitCount, waits.data(), stages.data(), 1, &command, signalCount, &signal);
	if (graphSignal || mGraphGraphicsWait) {
		submit.setPNext(&timeline);
	}
	submitToQueue(mQueue, submit, fence, "vkQueueSubmit (graphics)");
```

Отправка идёт через `submitToQueue`, который прогоняет результат через `checkFrameResult` (`:L1831-L1838`).

!!! abstract "Теория"
    Timeline semaphore (Vulkan 1.2 / `VK_KHR_timeline_semaphore`) - семафор с монотонным 64-битным счётчиком; submit может ждать «значение >= N» и сигналить «значение = M». Он заменяет связки бинарных семафоров и fence при синхронизации нескольких очередей. Khronos Vulkan Specification, раздел «Semaphores». Урок: [кадры в полёте](../../course/c2-gpu/frames-in-flight.md).

## 6. Кадры: `Frame`, swapchain-индексация и каденс

`Frame` создаётся **по числу изображений swapchain**, а не по числу «кадров в полёте». Число изображений: `minImageCount + 1`, а в pipelined-режиме не меньше `framesInFlight + 1`, с ограничением по `maxImageCount` (`src/engine/renderModule/backends/vk/driverVk.cpp:L1988-L1996`). Каждый `Frame` содержит fence, семафор «изображение получено», `AcquireFence`, семафор «рендер завершён», один command buffer, списки descriptor sets, `destroyDeferred`, пулы и списки команд для передач и `FrameBuffer`, оборачивающий изображение swapchain (`src/engine/renderModule/backends/vk/driverVk.h:L190-L209`).

### 6.1 Непайплайновый режим

```cpp
// src/engine/renderModule/backends/vk/driverVk.cpp:L3154-L3158
void DriverVk::submit() {
	presentFrame();
	waitForPresentedFrame();
	finishPresent();
```

`waitForPresentedFrame` (`src/engine/renderModule/backends/vk/driverVk.cpp:L1715-L1721`) ожидает fence кадра через `waitFrameFence` с таймаутом 30 с (`GpuWaitTimeoutNs`, `src/engine/renderModule/backends/vk/driverVk.h:L178`; `:L1723-L1731`), `finishPresent` (`src/engine/renderModule/backends/vk/driverVk.cpp:L3227-L3253`) вызывает `releaseCompletedFrame`, затем `nextFrame` и `begin`. Следовательно, **CPU ждёт GPU каждый кадр**: фактически один кадр в полёте. Пока кадр не завершён, следующий не записывается.

!!! info "Вывод"
    Это упрощает освобождение ресурсов (после fence можно сразу чистить всё кадровое), но убирает перекрытие CPU и GPU. Для сравнения: в pipelined-режиме `finishPresent` лишь вызывает `collectCompletedFrames`, `nextFrame`, `begin` и не блокирует на текущем кадре; при активной frame generation он ждёт последний токен (`src/engine/renderModule/backends/vk/driverVk.cpp:L3227-L3253`).

### 6.2 Pipelined

Каждый `Frame` хранит `GpuCompletionToken Completion`; `collectCompletedFrames` проверяет `completion().isComplete(token)` и вызывает `releaseFrame` (`src/engine/renderModule/backends/vk/driverVk.cpp:L1922-L1930`). Токен перед этим снимается с источника: `presentedFrameWait` возвращает функцию, которая ждёт fence и вызывает `source->completed(token)` на потоке GPU-completion (`:L1877-L1892`). В `end()` дескрипторы, снимки uniform, ресурсы RT и bindless переезжают из «текущих» векторов в `Frame` (`:L1030-L1041`), чтобы жить до завершения кадра.

### 6.3 Запись кадра

`begin()` очищает кадровые списки дескрипторов, bindless- и RT-ресурсов, открывает command buffer с `eOneTimeSubmit`, сбрасывает состояние (`invalidateCommandState`: ключи pipeline, множество `graphics_pipeline_ignore_bindings`, все `Dirty`-биты; `:L978-L995`), в pipelined-режиме первой командой пишет глобальный барьер `ALL_COMMANDS -> ALL_COMMANDS` через `renderGraphBarrier(false)` (`:L966-L969`, тело в `:L3104-L3107`) и переводит backbuffer в `eColorAttachmentOptimal` (`:L951-L976`). Метода `UniformBufferVk::BeginFrame` и счётчиков `sFrame`/`sInFlight` больше нет: время жизни uniform-snapshot определяется счётчиком ссылок (раздел 8). `end()` переводит backbuffer в `ePresentSrcKHR` (или `eTransferSrcOptimal`/`eShaderReadOnlyOptimal` для swapchain Streamline/FSR), закрывает буфер и вызывает `submitGraphics` (`:L996-L1042`). Режим презентации выбирает `selectPresentMode`; MAILBOX/IMMEDIATE, недоступные на устройстве, заменяются на FIFO (`:L1958-L1978`).

## 7. Рендер, pipeline и дескрипторы

### 7.1 Dynamic rendering

Объектов `VkRenderPass/VkFramebuffer` нет. `beginRenderPass` строит `vk::RenderingAttachmentInfo`; каждая **цветовая** цель переводится в `eGeneral`, `loadOp` равен `eLoad`, кроме случая после alias-активации (`eDontCare`), `storeOp` равен `eStore`. **Depth-вложение** использует `eDepthStencilAttachmentOptimal` (`src/engine/renderModule/backends/vk/driverVk.cpp:L2191-L2199`), и только при сэмплировании/чтении в шейдере переводится в `eGeneral`:

```cpp
// src/engine/renderModule/backends/vk/driverVk.cpp:L2170-L2189
	for (auto target : targets->getTextures()) {
		auto* native = static_cast<TextureVk*>(target.get());
		auto view = *native->mImageView;
		if (target->getType() == TextureType::TEXTURE_3D) {
			native->setState(getCurrentFrame().mCommandBuffer, vk::ImageLayout::eGeneral);
		}
		else {
			native->setState(getCurrentFrame().mCommandBuffer, vk::ImageLayout::eGeneral, mip, layer);
			if (native->getMipCount() > 1 || native->arrayLayerCount() > 1 || target->getType() == TextureType::TEXTURE_2D_ARRAY) {
				view = native->attachmentView(mip, layer);
			}
		}
		const auto load = std::exchange(native->mDiscardAliasContents, false) ? vk::AttachmentLoadOp::eDontCare : vk::AttachmentLoadOp::eLoad;
		auto color_attachment = vk::RenderingAttachmentInfo()
									.setImageView(view)
									.setImageLayout(vk::ImageLayout::eGeneral)
									.setLoadOp(load)
									.setStoreOp(vk::AttachmentStoreOp::eStore);
```

### 7.2 Ленивая карта pipeline и дисковый кэш

`graphicsPipelineKey` строит **структурный** ключ `PipelineKey`: идентификатор и поколение шейдера, handle `PipelineLayout`, топология, форматы цветовых и depth/stencil вложений текущего framebuffer и (если шейдер не использует vertex pulling) `VertexLayout` (`src/engine/renderModule/backends/vk/driverVk.cpp:L1611-L1633`). `EnsureGraphicsPipelineState` **на каждом draw** строит ключ заново и пропускает работу, только если `Dirty::PIPELINE` не взведён и ключ совпадает с привязанным (сравнивается полный структурный ключ; бит `Dirty::PIPELINE` лишь принудительно заставляет перепривязать pipeline: после начала кадра, после dispatch и других вставок); при промахе вызывает `createState` и кладёт результат в `mStates` (`:L1634-L1650`). Устаревшие pipeline шейдера (после hot reload) снимаются через `retireShaderPipelines` с отложенным удалением (`:L152-L175`).

- **Дисковый кэш есть.** Раньше страница утверждала, что `VkPipelineCache` в коде отсутствует; теперь `DriverVk` создаёт `vk::raii::PipelineCache`, ключ кэша - `vendorID-deviceID-driverVersion-pipelineCacheUUID`, данные читаются через `PIPELINE_CACHE::Read` и проверяются по `VkPipelineCacheHeaderVersionOne` (`:L209-L253`); при невалидном или отвергнутом blob создаётся пустой кэш. Сохраняет кэш `savePipelineCache` в деструкторе (не при GPU-сбое, размер не больше `MaxBlobBytes` = 64 МиБ; `:L255-L275`, `:L277-L292`, `src/engine/renderModule/backends/interface/pipelineCacheStorage.h:L9-L16`). `createGraphicsPipeline` получает этот кэш (`:L1335`). Переменная `IKIGAI_PROFILE_PIPELINE_CACHE` включает вывод `PSO_DISK_CACHE ...` и feedback о попаданиях (`:L213-L214`, `:L1328-L1340`).
- Первый запуск на новом устройстве или после смены драйвера по-прежнему компилирует pipeline в момент первого draw (hitch); повторные запуски используют кэш.
- Вершинный ввод не динамический (`TODO: use dynamic state for InputLayout`, `:L1272`), поэтому `VertexLayout` входит в ключ.
- Сопоставление: DX12 строит PSO так же лениво и тоже имеет дисковый кэш (см. [DX12](backend-dx12.md)).

### 7.3 Модель дескрипторов

Для каждого шейдера создаётся обычный (не push) `DescriptorSetLayout` (`src/engine/renderModule/backends/vk/shaderVk.cpp:L130-L132`), хотя функция называется `PushDescriptors`. Set выделяется **не на каждый draw, а когда набор привязок изменился**. Драйвер ведёт множество `graphics_pipeline_ignore_bindings` («эти привязки уже записаны в текущий set»): `PushDescriptors` сразу возвращается, если все требуемые привязки шейдера в нём есть и ни одна не является массивом (`descriptorCount > 1`) (`src/engine/renderModule/backends/vk/driverVk.cpp:L2362-L2371`). После записи `EnsureGraphicsDescriptors` добавляет все привязки шейдера в множество (`:L1670-L1676`). Множество очищается при каждой перепривязке pipeline (`:L1649`), в `begin()` (`:L981`) и после `dispatch` (`:L3081`); отдельные привязки из него вычёркивают `setTexture` (`:L2613`) и `setUniformBuffer` (`:L2636`). Compute-путь всегда передаёт пустое множество, то есть пишет каждую привязку каждого dispatch (`:L3079`).

Если обновление нужно, **в новый set пишутся все привязки** (новый set пуст):

```cpp
// src/engine/renderModule/backends/vk/driverVk.cpp:L2491-L2507
	const vk::DescriptorSetLayout layout = *mCurrentState.mShader->mDescriptorSetLayout;
	auto allocInfo = vk::DescriptorSetAllocateInfo().setDescriptorPool(*mDescriptorPool).setDescriptorSetCount(1).setPSetLayouts(&layout);
	for (;;) {
		const auto pool = mDescriptorPoolIndex == 0 ? *mDescriptorPool : *mExtraDescriptorPools.at(mDescriptorPoolIndex - 1);
		allocInfo.setDescriptorPool(pool);
		try {
			auto allocated = mDevice.allocateDescriptorSets(allocInfo);
			mFrameDescriptorSets.push_back(std::move(allocated.front()));
			break;
		} catch (const vk::OutOfPoolMemoryError&) {
			// Growing the number of lights grows draws, not shadow textures.
		} catch (const vk::FragmentedPoolError&) { }
		++mDescriptorPoolIndex;
```

- Размеры базового пула: 2048 UBO, 1024 SSBO, 4096 combined image sampler, 4096 storage image, максимум 512 set (`:L378-L384`).
- При `OutOfPoolMemory` создаётся дополнительный пул (`mExtraDescriptorPools`) - пулы растут, но не сокращаются (`:L2504-L2507`).
- Sets освобождаются в начале `begin()` (`mFrameDescriptorSets.clear()`, `:L956`); в pipelined-режиме перед этим переезжают во `Frame` (`:L1037-L1038`).
- «A new set starts empty, so every binding is written, not only the dirty ones» - комментарий в коде (`:L2373`). Переходы layout текстур вынесены до записи, потому что внутри dynamic rendering они запрещены.

!!! info "Вывод"
    Черновик говорил «set на каждый draw»; это неверно. Серия draw с тем же pipeline и теми же привязками использует один set. Но выигрыш грубый: смена **любой** привязки (материал, текстура) выделяет новый set и переписывает **все** остальные привязки шейдера.

!!! abstract "Теория"
    Дескриптор-пулы с аллокацией на draw - самый простой, но дорогой способ; индустриальные альтернативы - push descriptors, descriptor buffers или bindless-таблица с индексом в push constant. См. Vulkan Guide, раздел «Descriptor sets»; урок [дескрипторы и bindless](../../course/c2-gpu/descriptors-bindless.md).

### 7.4 Bindless

Массивы дескрипторов фиксированной ёмкости: возможности берутся из `VkPhysicalDeviceVulkan12Features` (`runtimeDescriptorArray`, `shader*ArrayNonUniformIndexing`) (`src/engine/renderModule/backends/vk/driverVk.cpp:L621-L636`). `maxSampledTextures` равно минимуму из четырёх лимитов устройства (`:L632-L634`). Массив (`descriptorCount > 1`) **всегда целиком переписывается в новый set** при каждом draw/dispatch шейдера с таким массивом, даже если остальные привязки не менялись (`:L2362-L2371`, `:L2436-L2459`), то есть update-after-bind не используется; таблицу даёт `bindlessTable` ([RHI](rhi.md)), а использованные записи удерживаются в `mBindlessFrameResources` до завершения кадра. Перед записью каждая текстура таблицы переводится в `eGeneral` (`:L2385-L2398`).

## 8. Загрузка данных

| Данные | Механизм | Файл:строки |
|---|---|---|
| Буфер ≤ 64 КиБ, выравнивание 4 | `vkCmdUpdateBuffer` | `src/engine/renderModule/backends/vk/bufferUploadVk.cpp:L27-L44` |
| Буфер больше или не выровнен | staging `AUTO + HOST_ACCESS_SEQUENTIAL_WRITE + MAPPED` + `copyBuffer`, staging уходит в `destroyDeferred` | `src/engine/renderModule/backends/vk/bufferUploadVk.cpp:L45-L51`; `src/engine/renderModule/backends/vk/helpers.cpp` (`CreateBuffer`) |
| Текстура | свежий staging на каждый `setData` | `src/engine/renderModule/backends/vk/textureVk.cpp` |
| Uniform | пул host-visible snapshot-буферов | `src/engine/renderModule/backends/vk/uniformBufferVk.cpp:L57-L81` |

Кольцевого буфера загрузки в Vulkan-бэкенде нет; для сравнения см. кольцо загрузки DX12 (`wiki/concepts/upload-ring-buffer.md`) (wiki).

Snapshot uniform-буфера: если текущие байты совпадают с уже сохранённым snapshot, он переиспользуется; иначе берётся слот, который больше никто не держит (`Native.use_count() == 1`), либо создаётся новый. Счётчиков кадров (`sFrame`, `sInFlight`) и `UniformBufferVk::BeginFrame` в коде больше нет: `getBuffer()` вызывает `DriverVk::retainUniformSnapshot`, кладущий `shared_ptr` snapshot в список записанных (`src/engine/renderModule/backends/vk/driverVk.cpp:L2314-L2319`), `end()` переносит этот список в `Frame::UniformSnapshots` (`:L1029-L1032`), и слот освобождается, когда кадр с ним завершён и ссылка отпущена. Цель, по комментарию в коде: избежать `vkCmdUpdateBuffer`, transfer-барьеров и завершения dynamic rendering на каждую привязку материала (`src/engine/renderModule/backends/vk/uniformBufferVk.cpp:L57-L81`).

## 9. Отложенное удаление

`destroyDeferred(VulkanObject&&)` кладёт объект в `Frame::destroyDeferred` текущего кадра (`src/engine/renderModule/backends/vk/driverVk.cpp:L2240-L2258`). `VulkanObject` - `std::variant` из `VmaBuffer`, `VmaImage`, `ImageView`, `Sampler`, `shared_ptr<void>`, `Pipeline`, `AccelerationStructureKHR` (`src/engine/renderModule/backends/vk/driverVk.h:L187-L188`). `releaseFrame` вычищает вектор в цикле: удаление TLAS может поставить в очередь ещё объекты, поэтому вектор перемещается и очищается, пока не опустеет (`src/engine/renderModule/backends/vk/driverVk.cpp:L1905-L1921`). Поле `destroyDeferred` объявлено первым, чтобы разрушаться последним (комментарий в `src/engine/renderModule/backends/vk/driverVk.h:L191`).

## 10. Барьеры и layout

- **Layout на уровне подресурса.** `TextureVk::mLayouts` хранит `VkImageLayout` для каждой пары (mip, слой) (`src/engine/renderModule/backends/vk/textureVk.cpp:L162`, `:L816-L818`; `textureVk.h:L69`); перегрузка `setState(mip, layer)` вызывает `UtilityVk::SetImageMemoryBarrier`, если layout отличается (`:L844-L850`), а `setState(layout)` для всей текстуры сводит все подресурсы к одному (`:L889-L900`). Барьер строится жёстким `switch` по паре (старый, новый layout) и использует устаревший `vkCmdPipelineBarrier` в `src/engine/renderModule/backends/vk/helpers.cpp`.
- **Почти всё в `GENERAL`.** Цветовые вложения, bindless-текстуры, sampled и storage images переводятся в `eGeneral` (см. 7.1, 7.4). Исключение - depth-вложение: на время рендера оно в `eDepthStencilAttachmentOptimal` (`src/engine/renderModule/backends/vk/driverVk.cpp:L2193-L2198`) и переводится в `eGeneral`, когда его привязывают как текстуру. Для цвета это убирает переходы между read/write, но запрещает драйверу использовать оптимальные layout.
- **Глобальные барьеры.** `EnsureMemoryState` переключает `mCurrentMemoryStage` (например, на `eTransfer` перед загрузкой) (`src/engine/renderModule/backends/vk/driverVk.cpp:L2264-L2273`). `renderGraphBarrier` - полный барьер `ALL_COMMANDS -> ALL_COMMANDS` с завершением render pass (`:L3104-L3107`); теперь это запасной путь и первая команда `begin()` в pipelined-режиме (`:L966-L969`).
- **Точные барьеры графа.** `renderGraphImageBarrier` строит `ImageMemoryBarrier2` с точными стадиями и масками для связок depth write -> sampled, compute storage write -> storage read / sampled, layout `GENERAL`, поддиапазон мипов (`:L3109-L3145`; применяется через `TextureVk::applyImageBarrier`, `src/engine/renderModule/backends/vk/textureVk.cpp:L852`). `renderGraphBufferBarrier` строит `BufferMemoryBarrier2` по паре `GraphBufferAccess` (`src/engine/renderModule/backends/vk/gpuDrivenVk.cpp:L334-L375`). Какие барьеры выбрать, решает адаптер графа ([render-graph](render-graph.md), раздел 6).
- **Aliasing.** `activateAliasedRenderTarget` ставит глобальный барьер, затем image barrier `UNDEFINED -> GENERAL` и взводит `mDiscardAliasContents`, из-за чего следующий `loadOp` станет `eDontCare` (`:L3147-L3152`, `src/engine/renderModule/backends/vk/textureVk.cpp:L828`).

!!! info "Вывод"
    Вывод черновика «барьеры только `ALL_COMMANDS`» устарел: после правок барьеров общий барьер остался для неопределённых случаев, а типовые связки графа получили точные `srcStage/dstStage`. Остальные места (`begin()` в pipelined, `activateAliasedRenderTarget`, загрузка буферов) по-прежнему используют грубые барьеры, а для цвета и storage layout остаётся `GENERAL`. Урок: [барьеры](../../course/c2-gpu/barriers.md).

!!! abstract "Теория"
    Layout `VK_IMAGE_LAYOUT_GENERAL` допустим для любого доступа, но может быть медленнее специализированных layout на ряде GPU. Khronos Vulkan Specification, раздел «Image Layouts»; Synchronization2: `VK_KHR_synchronization2`.

## 11. GPU-driven, timestamps, RT, скриншоты

### GPU-driven

`configureGpuFeatures` (`src/engine/renderModule/backends/vk/gpuDrivenVk.cpp:L66-L114`) сообщает: compute, indirect, indirect count (нужны `drawIndirectCount` и `multiDrawIndirect`), subgroup basic/ballot, int64-атомики буфера, лимиты workgroup. Переменная окружения `IKIGAI_DISABLE_DRAW_INDIRECT_COUNT` отключает indirect count (`src/engine/renderModule/backends/vk/gpuDrivenVk.cpp:L86-L93`). Флаги текстурных возможностей приходят из `textureFeaturesVk.cpp`.

### Timestamps

Пул из 4096 запросов (`src/engine/renderModule/backends/vk/timestampQueriesVk.cpp:L8`); запись `writeTimestamp2(eAllCommands)` (`:L39-L45`); `readTimestamps` читает результаты `vkGetQueryPoolResults`, маскирует по `mTimestampMask` и **сбрасывает прочитанные запросы** в текущем command buffer (`:L48-L67`). Сброс запрещён внутри render pass, поэтому вызывается `deactivateRenderPass`.

### Ray tracing

`configureRayTracing` (`src/engine/renderModule/backends/vk/rayTracingVk.cpp:L343-L412`) требует acceleration structure и deferred host operations; пайплайн RT и ray query опциональны. Переключатели `IKIGAI_DISABLE_RT` (`:L348`) и `IKIGAI_DISABLE_RAY_QUERY` (`:L379`). `buildAS` задаёт `PREFER_FAST_TRACE`, при необходимости `ALLOW_UPDATE` (`:L262-L265`). SBT создаётся в host-visible буфере с выравниванием по свойствам устройства; запись длиннее `maxShaderGroupStride` - ошибка (`:L811-L812`). Подробнее об алгоритмах: [GI и ray tracing](gi-raytracing.md), урок [acceleration structures](../../course/c4-rt-gi/acceleration-structures.md). Для сравнения: Metal-бэкенд теперь тоже сообщает `AccelerationStructure` и `RayQuery` (`src/engine/renderModule/backends/metal/driverMetal.mm:L1413-L1426`, сборка BLAS/TLAS в `src/engine/renderModule/backends/metal/rayAsMetal.mm`), но без RT-пайплайна; Vulkan и DX12 остаются единственными бэкендами с `traceRays` ([Metal](backend-metal.md)).

### Скриншоты

`readTexture` / `readIntTexture` копируют образ в staging-буфер через `copyTextureToReadback`, который использует `UtilityVk::OneTimeSubmit` (`src/engine/renderModule/backends/vk/driverVk.cpp:L2796-L2822`). Теперь `OneTimeSubmit` ждёт собственный fence (`waitFrameFence`, с таймаутом), а не `waitIdle` (`src/engine/renderModule/backends/vk/helpers.cpp:L324-L345`). Операция по-прежнему синхронна для вызывающего. Скриншоты окна идут через `ScreenshotReadback`: `presentFrame` вызывает `captureBackbuffer` (`src/engine/renderModule/backends/vk/driverVk.cpp:L3160-L3172`).

### Состояние устройства и сбои GPU

После `Fix render contracts` драйвер ведёт состояние сбоя: `requireUsableDevice` бросает при `mGpuFailed` (`src/engine/renderModule/backends/vk/driverVk.cpp:L1740-L1745`), `isDeviceLost` / `hasGpuFailure` читают атомики (`:L1747-L1753`), `checkFrameResult` превращает `VK_ERROR_DEVICE_LOST` и таймаут ожидания в сбой и вызывает `reportDeviceFault` (расширение `VK_EXT_device_fault`, если доступно; `:L1764-L1830`). `drainForShutdown` ждёт frame generation и `waitDeviceIdle`, а при неудаче вне потери устройства аварийно завершает процесс (`:L1856-L1875`). Все нативные ожидания идут через watchdog `watchGpuWait` ([RHI](rhi.md)).

## 12. Практические примеры

Выбор бэкенда и режима выполнения задаётся JSON; пример ключей берётся из конфигурации рендера (`/Configs/render.json`, раздел 7). Типовой запуск через `run_vs.py` (корень репозитория) собирает проект; значения `Execution`/`FramesInFlight` читаются `ResolveRenderBackend` (`src/engine/renderModule/backends/driverFactory.cpp:L258-L290`).

## 13. Конфигурация

- Регистрация: статический инициализатор `DriverVk` в конце `driverVk.cpp` (`src/engine/renderModule/backends/vk/driverVk.cpp:L3401-L3408`); выбор - `ResolveRenderBackend`.
- `Execution = PIPELINED` активирует несколько кадров в полёте, async compute и timeline-семафоры; требует Windows (`src/engine/renderModule/backends/driverFactory.cpp:L277-L286`). Запрет на одновременное включение upscaler и frame generation в фабрике удалён: при pipelined+upscaler Vulkan-драйвер получает `setTemporalCamera` через очередь команд ([upscaling-framegen](upscaling-framegen.md)). Колбэк CPU overlap (`submitAsync(prepare)`) для Vulkan включён по умолчанию ([architecture](architecture.md)).
- Переменные окружения: `IKIGAI_DISABLE_RT`, `IKIGAI_DISABLE_RAY_QUERY`, `IKIGAI_DISABLE_DRAW_INDIRECT_COUNT`, `IKIGAI_PROFILE_GRAPH_QUEUES` (`src/engine/renderModule/backends/vk/driverVk.cpp:L613`), `IKIGAI_PROFILE_PIPELINE_CACHE` (`:L213`).

## 14. Ограничения и типичные ошибки

- CPU-стол на каждом кадре вне `PIPELINED` (раздел 6.1).
- Первые draw на новом устройстве/драйвере дают hitch (ленивые pipeline); дальше работает дисковый `VkPipelineCache`.
- Новый set и перезапись всех привязок при смене любой привязки; bindless-массив переписывается при каждом draw: рост CPU-стоимости с числом draw.
- `GENERAL` для цвета, sampled и storage образов (depth-вложение - `DepthStencilAttachmentOptimal`); грубые барьеры остаются в запасных путях.
- Блокирующие readback (ожидание fence).
- GPU-таймаут 30 с (`GpuWaitTimeoutNs`) приводит к сбою устройства, а не к бесконечному ожиданию.

!!! bug "Подозрение"
    `DriverVk::setUniformBuffer` вычёркивает привязку из `graphics_pipeline_ignore_bindings` (`src/engine/renderModule/backends/vk/driverVk.cpp:L2636`), а `setStorageBuffer` - нет: строка закомментирована (`:L2641`). Если после draw подменить SSBO в той же привязке при том же pipeline, `PushDescriptors` увидит привязку в множестве и не пересоздаст set, то есть второй draw может использовать старый дескриптор. Координатор прочитал код, но сбой не воспроизводился; может быть безвредным, если SSBO всегда меняются вместе с pipeline.

!!! bug "Подозрение"
    `src/engine/renderModule/backends/vk/swapChainHandler.cpp` целиком закомментирован (все 246 строк; `#include` заголовка закомментирован уже на `:L5`); реальный swapchain живёт в `DriverVk`. Удалять файл не предлагается без проверки регистраций (правило проекта).

!!! bug "Подозрение"
    `src/engine/renderModule/backends/vk/driverVk.cpp:L2149` содержит комментарий `TODO: wtf when mrt` у `getBackbufferFormat`: поведение при нескольких целях не определено в комментарии.

## 15. Связанные уроки курса

- [Кадры в полёте](../../course/c2-gpu/frames-in-flight.md)
- [Барьеры](../../course/c2-gpu/barriers.md)
- [Дескрипторы и bindless](../../course/c2-gpu/descriptors-bindless.md)
- [Acceleration structures](../../course/c4-rt-gi/acceleration-structures.md)
