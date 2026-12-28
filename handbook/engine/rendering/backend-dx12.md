---
title: Бэкенд DirectX 12 (DriverDx12)
description: Устройство, очереди, RecordingSlot, fence-цикл, разбиение shader-visible heap, UploadRing, состояния ресурсов, ExecuteIndirect, DXR
verified_at: c5ac025c
---

# Бэкенд DirectX 12 (`DriverDx12`)

## 1. Назначение и границы

Реализация `DriverInterface` для Windows поверх D3D12: каталог `src/engine/renderModule/backends/dx12/`. Контракт драйвера - в [RHI](rhi.md); Vulkan-аналог - в [бэкенде Vulkan](backend-vulkan.md); SDK апскейлеров и frame generation - в [отдельной странице](upscaling-framegen.md). Метка `DX12_BACKEND` оборачивает исходники, класс `DriverDx12` объявлен в `src/engine/renderModule/backends/dx12/driverDx12.h:L50`.

!!! info "Вывод"
    По структуре DX12-бэкенд ближе к «явному» API, чем Vulkan-бэкенд движка: в нём есть кольцо загрузки (`UploadRingDx12`), разбиение дескрипторной кучи на области и пер-слотовые списки отложенного удаления. Зато загрузка текстур остаётся блокирующей через отдельную очередь. Отдельный модуль `DeviceHealthDx12` ведёт состояние сбоя (потеря устройства, таймаут fence, DRED).

## 2. Место в архитектуре

```mermaid
flowchart TD
    DI["DriverInterface"] --> DD["DriverDx12"]
    DD --> MA["D3D12MA allocator"]
    DD --> CQ["mCommandQueue (direct)"]
    DD --> GQ["mGraphComputeQueue (pipelined)"]
    DD --> IS["ImmediateSubmitDx12 (отдельная очередь)"]
    DD --> RS["RecordingSlot[framesInFlight]"]
    DD --> HP["Shader-visible heap: legacy | ImGui | transient x N"]
    DD --> UR["UploadRingDx12"]
    DD --> SH["ShaderDx12: SPIR-V -> HLSL -> DXC, RootSignature"]
    DD --> DXR["rayTracingDx12.cpp"]
    DD --> SL["Streamline proxies"]
    DD --> DH["DeviceHealthDx12: fence/removed/DRED"]
    DD --> PL["ID3D12PipelineLibrary + диск"]
```

## 3. Основные типы

| Тип / функция | Файл:строки | Роль |
|---|---|---|
| `DriverDx12::init` | `src/engine/renderModule/backends/dx12/driverDx12.cpp:L440-L615` | Debug layer, устройство, D3D12MA, очереди, кучи |
| `RecordingSlot` | `src/engine/renderModule/backends/dx12/driverDx12.h:L414-L432` | Ресурсы одного кадра в полёте |
| `createDescriptorHeaps` | `src/engine/renderModule/backends/dx12/driverDx12.cpp:L617-L645` | Разметка shader-visible кучи |
| `createCommandList` | `src/engine/renderModule/backends/dx12/driverDx12.cpp:L699-L728` | Очередь и список; прокси Streamline |
| `begin / end` | `src/engine/renderModule/backends/dx12/driverDx12.cpp:L1365-L1446` | Запись и submit кадра |
| `presentFrame / finishPresent` | `src/engine/renderModule/backends/dx12/driverDx12.cpp:L1259-L1360` | Present и ротация слотов |
| `collectCompletedFrames` | `src/engine/renderModule/backends/dx12/driverDx12.cpp:L1780-L1802` | Освобождение завершённых слотов |
| `applyState` | `src/engine/renderModule/backends/dx12/driverDx12.cpp:L2301-L2510` | PSO, root signature, привязки на draw |
| `bindlessSnapshot` | `src/engine/renderModule/backends/dx12/driverDx12.cpp:L2676-L2815` | Персистентные диапазоны SRV/UAV bindless-таблицы с отпечатками видов |
| `UploadRingDx12` | `src/engine/renderModule/backends/dx12/uploadRingDx12.h:L19-L53` | Кольцо загрузки |
| `ImmediateSubmitDx12` | `src/engine/renderModule/backends/dx12/immediateSubmitDx12.cpp` | Блокирующие одноразовые submit |
| `TextureDx12::setState`, `setSubresourceState` | `src/engine/renderModule/backends/dx12/textureDx12.cpp:L364-L403` | Отслеживание состояний (`mUniformState` + `mSubresourceStates`) |
| `ShaderDx12` | `src/engine/renderModule/backends/dx12/shaderDx12.cpp` | HLSL/DXC и root signature |
| `DeviceHealthDx12` | `src/engine/renderModule/backends/dx12/deviceHealthDx12.h:L11-L33`, `src/engine/renderModule/backends/dx12/deviceHealthDx12.cpp:L58-L180` | Состояние сбоя, ожидание fence с таймаутом, DRED |
| `initializePipelineLibrary`, `savePipelineLibrary` | `src/engine/renderModule/backends/dx12/driverDx12.cpp:L259-L310` | Дисковый `ID3D12PipelineLibrary` |

## 4. Потоки данных и последовательности вызовов

### 4.1 Инициализация

В `DEBUG` включаются debug layer, `SetEnableGPUBasedValidation(true)`, `SetEnableSynchronizedCommandQueueValidation(true)` и `SetForceLegacyBarrierValidation(true)` (`src/engine/renderModule/backends/dx12/driverDx12.cpp:L447-L451`); DRED (`DeviceHealthDx12::enableDred`: авто-breadcrumbs и page-fault) включается всегда (`:L441`). Затем создаётся DXGI-фабрика; адаптер берётся через `EnumAdapterByGpuPreference` и устройство с Feature Level 12.1 (`:L460-L467`). После этого создаются `DeviceHealthDx12` (`:L469`) и дисковая pipeline library (`initializePipelineLibrary`, `:L470`), `D3D12MA::CreateAllocator` (`:L476`) и `UploadRingDx12` (`:L477`). В pipelined-режиме готовятся `RecordingSlot` (по `framesInFlight`), compute-очередь и два fence (`:L566-L578`).

```mermaid
sequenceDiagram
    autonumber
    participant D as DriverDx12
    participant X as D3D12/DXGI
    D->>X: debug layer (DEBUG)
    D->>X: D3D12CreateDevice(FL 12.1)
    D->>X: D3D12MA::CreateAllocator
    D->>D: DeviceHealthDx12 + pipeline library
    D->>D: UploadRingDx12
    D->>X: compute queue + fences (pipelined)
    D->>X: createCommandList, createDescriptorHeaps
    D->>X: createSwapChain
```

### 4.2 Цикл кадра

```cpp
// src/engine/renderModule/backends/dx12/driverDx12.cpp:L1253-L1257
void DriverDx12::submit() {
	presentFrame();
	waitForPresentedFrame();
	finishPresent();
}
```

- **Непайплайновый режим.** `waitForPresentedFrame` сигналит `mFence` и ждёт его через `DeviceHealthDx12::waitForFence` с прокачкой оконных сообщений (`WaitWithWindowMessages`, `src/engine/renderModule/backends/dx12/driverDx12.cpp:L1708-L1713`; хелпер - `src/engine/renderModule/backends/dx12/windowMessageWait.h`). Ожидание нарезано на 100 мс и ограничено 30 с: по таймауту драйвер фиксирует сбой (`src/engine/renderModule/backends/dx12/deviceHealthDx12.cpp:L18`, `:L111-L145`). CPU ждёт GPU каждый кадр. `finishPresent` затем вызывает `releaseCompletedFrame` и `begin` (`src/engine/renderModule/backends/dx12/driverDx12.cpp:L1322-L1360`).
- **Pipelined.** `end()` сохраняет в слот `Completion` и `FenceValue = mFenceValue++`, перекладывает в слот ресурсы и списки отложенного удаления и сигналит fence (`:L1416-L1446`; сигнал fence идёт через `mDeviceHealth->check`). `finishPresent` вызывает `collectCompletedFrames`, переходит к следующему слоту `(mRecordingSlot + 1) % size`, ждёт `waitForCompletion(slot.Completion)`, если слот ещё занят, и дожидается generated frame слота при frame generation (`:L1322-L1345`). Токен кадра публикует функция `presentedFrameWait`, которую `Renderer` исполняет на потоке GPU-completion: она ждёт fence слота и вызывает `source->completed(token)` (`:L1764-L1778`).
- `collectCompletedFrames` сравнивает `mFence->GetCompletedValue()` с `slot.FenceValue`; для готового слота освобождает ресурсы, возвращает legacy-дескрипторы в свободные списки и ImGui-дескрипторы (`:L1780-L1802`).

!!! abstract "Теория"
    Для кадров в полёте в D3D12 нужен один command allocator на кадр и fence на очереди; allocator нельзя сбрасывать, пока GPU его исполняет. Документация Microsoft «Memory management in Direct3D 12», раздел о fences. Урок: [кадры в полёте](../../course/c2-gpu/frames-in-flight.md).

### 4.3 Swapchain

`createSwapChain` создаёт flip-discard swapchain (`DXGI_SWAP_EFFECT_FLIP_DISCARD`, `Scaling = NONE`) (`src/engine/renderModule/backends/dx12/driverDx12.cpp:L1546-L1602`, `:L1565-L1567`). Число буферов: `framesInFlight + 1` при pipelined, иначе константа `DEFAULT_FB_SIZE` = 2 (`:L1542-L1544`, `src/engine/renderModule/backends/dx12/driverDx12.h:L69`). `Present(vsync ? 1 : 0, 0)` под `mDeviceHealth->check`; флага tearing нет, поэтому MAILBOX и IMMEDIATE оба дают интервал 0 (комментарий `:L1281-L1284`). Для скриншота `presentFrame` сначала ждёт fence (`:L1274-L1279`).

## 5. Кучи дескрипторов

Одна shader-visible куча CBV/SRV/UAV делится на три области (`src/engine/renderModule/backends/dx12/driverDx12.h:L324-L330`, `src/engine/renderModule/backends/dx12/driverDx12.cpp:L617-L645`):

| Область | Размер | Назначение |
|---|---|---|
| Legacy | `LegacyDescriptorCapacity = 4096` | Постоянные дескрипторы ресурсов; списки свободных слотов по длине серии (1 или 2); освобождаются после завершения GPU |
| ImGui | `ImGuiDescriptorCapacity = 64` | SRV для ImGui |
| Transient | `65536` на слот кадра | Курсор снизу: временные UAV storage-image (`storageImageUav`) и буферные виды; сверху вниз выделяются персистентные диапазоны bindless-таблиц слота |

Общее число дескрипторов: `TransientDescriptorStart + 65536 * framesInFlight`. Sampler-куча: `BindlessSamplerCapacity = 2048`; в pipelined-режиме у каждого слота собственная sampler-куча (`src/engine/renderModule/backends/dx12/driverDx12.cpp:L626-L633`). В `begin()` курсор transient-области устанавливается на начало области текущего слота, а верхняя граница берётся из `BindlessDescriptorSlot::ViewEnd` (`:L1378-L1387`); у каждого слота свой `BindlessDescriptorSlot` с набором диапазонов (`src/engine/renderModule/backends/dx12/driverDx12.h:L340-L370`).

!!! info "Вывод"
    Разбиение по слотам решает проблему «перезапись дескриптора, который читает GPU»: каждый кадр пишет только в свою область. Legacy-слоты, наоборот, живут долго и возвращаются в пул лишь после завершения слота (`collectCompletedFrames`).

## 6. Root signature и шейдеры

- Root signature строится **из SPIR-V reflection** отдельно для шейдера (`ShaderDx12`, функция создания - вызов `CreateRootSignature` на `src/engine/renderModule/backends/dx12/shaderDx12.cpp:L531`). Uniform buffer привязывается как root CBV по GPU-адресу из кольца загрузки; SRV/UAV - таблицами дескрипторов (`src/engine/renderModule/backends/dx12/driverDx12.cpp:L2301-L2510`, функция `applyState`).
- Путь шейдера: GLSL -> SPIR-V -> SPIRV-Cross HLSL -> DXC. Модели: `vs_6_6/ps_6_6/cs_6_6` (`src/engine/renderModule/backends/dx12/shaderDx12.cpp:L27-L29`); `kHlslShaderModel = 60`, для bindless поднимается до 66 (`:L35`, `:L122`). Проверки `D3D12_FEATURE_SHADER_MODEL` в бэкенде нет: `CheckFeatureSupport` запрашивает только `SHADER_CACHE`, `ARCHITECTURE`, `MULTISAMPLE_QUALITY_LEVELS` и `D3D12_OPTIONS` (`src/engine/renderModule/backends/dx12/driverDx12.cpp:L265`, `:L486`, `:L604`, `:L2563`), хотя DXC целится в SM 6.6; что произойдёт на устройстве без SM 6.6, в коде не определено. Код также переставляет `SV_Position` во входной структуре фрагментного шейдера (`:L166-L177`). Статические сэмплеры root signature берут режим адресации **по имени uniform**: `Equirectangular` - wrap по U и clamp по V/W, `ShapeNoise`/`DetailNoise`/`JitterNoise`/`CurlNoise` - wrap по всем осям, `PointShadow` (cube) - point-фильтр, остальные текстуры без префикса `u_` - clamp, с префиксом `u_` остаётся значение по умолчанию (clamp, линейная фильтрация) (`src/engine/renderModule/backends/dx12/shaderDx12.cpp:L445-L480`). Для bindless-шейдеров статических сэмплеров нет, сэмплеры лежат в sampler-таблице (раздел 7).
- PSO создаётся лениво: `pipelineKey` включает id шейдера, поколение, сигнатуру вложений, вершинный layout (`src/engine/renderModule/backends/dx12/driverDx12.cpp:L2218-L2279`), `ensurePipelineState` ищет в `mStates` и при промахе вызывает `createNewState` (`:L2280-L2300`).
- **Дисковый кэш.** Раньше страница не упоминала кэш; теперь `initializePipelineLibrary` создаёт `ID3D12PipelineLibrary` (если устройство поддерживает `D3D12_SHADER_CACHE_SUPPORT_LIBRARY`), ключ устройства - `VendorId-DeviceId-SubSysId-Revision`, данные читает `PIPELINE_CACHE::Read` (`:L259-L286`). `createNewState` и `createCachedComputePipeline` сначала пробуют `LoadGraphicsPipeline`/`LoadComputePipeline` по имени, а после компиляции вызывают `StorePipeline` и помечают библиотеку грязной (`:L1969-L1992`, `:L2172-L2186`); `savePipelineLibrary` сериализует её не более `MaxBlobBytes` (`:L291-L310`; общий слой - `src/engine/renderModule/backends/interface/pipelineCacheStorage.h:L9-L16`). Отладочный вывод - `PSO_DISK_CACHE ...`.

!!! abstract "Теория"
    Root signature определяет, как параметры шейдера отображаются на регистры; слишком большие подписи расходуют root parameters (лимит 64 DWORD). Microsoft Docs, «Root Signatures». Урок: [SPIR-V и кросс-компиляция](../../course/c2-gpu/spirv-cross-compilation.md).

## 7. Bindless

`bindlessCapabilities` требует Resource Binding Tier не ниже 2 и возвращает лимиты 128 текстур и 64 буферов (`src/engine/renderModule/backends/dx12/driverDx12.cpp:L2561-L2568`). `bindlessSnapshot` вызывается из `applyState` на каждый draw/dispatch для каждого bindless-ресурса шейдера (`:L2354-L2356`), но **не копирует дескрипторы каждый раз**: таблицы живут в постоянных диапазонах области слота. Диапазон выбирается по ключу таблицы (binding, число элементов, read-only, текстуры или буферы) и по «отпечаткам» видов (`BindlessViewStamp`: владелец, ресурс, ревизия текстуры, размер буфера). Если отпечатки совпали с диапазоном, он переиспользуется без записи; иначе берётся свободный диапазон либо выделяется новый с конца области слота (`ViewEnd -= count`), и пишутся только изменившиеся элементы (`:L2724-L2810`). Сэмплеры текстур копируются в отдельную sampler-таблицу тем же способом (`bindlessSamplerTable`, `:L2626-L2674`). Лимит 128 видов проверяется явно. Буферы - только raw (byte-address) с кратностью размера 4. Каждая таблица получает отдельный register space.

Карта `mBindlessSnapshots` (`src/engine/renderModule/backends/dx12/driverDx12.h:L339`) bindless-таблицы больше **не кэширует**: она используется только для покадрового кэша UAV storage-image в `storageImageUav` (`src/engine/renderModule/backends/dx12/textureFeaturesDx12.cpp:L43-L79`), а `begin()` её очищает (`:L1374`).

!!! info "Вывод"
    В DX12-бэкенде bindless-таблицы - это персистентные диапазоны дескрипторов со штампами, а не покадровая копия. Это дешевле на CPU при неизменном наборе ресурсов, но область каждого слота растёт «сверху» и исчерпывается исключением `Bindless persistent view descriptor capacity exhausted` (`:L2733-L2735`).

Сейчас bindless-путь на уровне движка включает только `GpuMaterialTable` (таблица материалов GPU-сцены): она доступна лишь на DX12 (`gameRenderer.cpp` проверяет `Backend::DIRECTX12`) и ни один поставляемый pipeline JSON её не включает (`src/engine/renderModule/gameRenderer.cpp:L1808-L1811`, по умолчанию `false`: `src/engine/renderModule/renderGraph/pipelineExecution.h:L18`).

**Переиспользование слотов.** `release` в общей таблице оставляет «надгробие»; DX12 возвращает индекс в оборот через `recycleBindlessResource`, только когда использовавший таблицу submission завершён (`mRetiredBindlessSlots`, `markBindlessTableUsed`, `submitBindlessUses`; `prepareBindlessMutation` и `onBindlessResourceReleased`, `src/engine/renderModule/backends/dx12/driverDx12.cpp:L1815-L1859`). Токен submission берётся из `completionSource()->submitted()` в `end()` (`:L1431-L1432`). См. [RHI](rhi.md).

## 8. Состояния ресурсов и барьеры

- Состояние хранится в самом ресурсе: `TextureDx12` держит `mUniformState` (одно состояние на все подресурсы) и вектор `mSubresourceStates`, который заполняется лениво, когда подресурсы расходятся (`src/engine/renderModule/backends/dx12/textureDx12.cpp:L357-L380`). `setState` для всей текстуры, если состояния единые, вызывает `DirectX::TransitionResource(cmdList, resource, previous, state)`, иначе строит барьер на каждый подресурс, затем сбрасывает вектор и пишет `mUniformState` (`:L382-L403`). У буферов аналог - `StorageBufferDx12::transition`.
- `ScopedBarrier` (вендорный `DirectXHelpers.h`) делает переход в конструкторе и обратный в деструкторе. Используется при загрузке в буферы (`src/engine/renderModule/backends/dx12/storageBufferDx12.cpp:L110`, `:L116`, `:L143`, `:L149`; `src/engine/renderModule/backends/dx12/vertexBufferDx12.cpp:L54`; `src/engine/renderModule/backends/dx12/indexBufferDx12.cpp:L51`).
- `renderGraphBarrier(true)` выпускает UAV barrier `nullptr` (глобальный), при `false` не делает ничего (`src/engine/renderModule/backends/dx12/driverDx12.cpp:L1134-L1139`).
- **Точные барьеры графа.** `renderGraphImageBarrier` переводит образ через `setPlaneZeroState` в `UNORDERED_ACCESS` или `ALL_SHADER_RESOURCE` с поддиапазоном мипов (`:L1141-L1156`); `renderGraphBufferBarrier` делает `transition` в `INDIRECT_ARGUMENT` / `COPY_*` либо UAV-барьер буфера (`src/engine/renderModule/backends/dx12/gpuDrivenDx12.cpp:L348-L363`). Выбор между ними делает адаптер графа ([render-graph](render-graph.md), раздел 6).
- Aliasing: `activateAliasedRenderTarget` ставит `Aliasing` barrier (`:L1158-L1163`).

!!! bug "Подозрение"
    В `StorageBufferDx12::setSubData` вторая пара `ScopedBarrier` создана как безымянный временный объект (`src/engine/renderModule/backends/dx12/storageBufferDx12.cpp:L116-L118`): деструктор срабатывает сразу после конструктора и выпускает обратный переход, а затем деструктор именованного `barrier` (`:L110`) снова меняет состояние. Итоговое состояние, вероятно, согласовано, но выпускается лишняя пара барьеров. Намерение не подтверждено.

## 9. Загрузка данных

### UploadRing

`UploadRingDx12` - линейный аллокатор страниц UPLOAD по 4 МиБ с постоянным маппингом (`src/engine/renderModule/backends/dx12/uploadRingDx12.h:L19-L36`, `src/engine/renderModule/backends/dx12/uploadRingDx12.cpp:L10-L21`):

```cpp
// src/engine/renderModule/backends/dx12/uploadRingDx12.cpp:L22-L47
UploadAllocationDx12 UploadRingDx12::allocate(uint64_t size, uint64_t alignment) {
	alignment = std::max<uint64_t>(alignment, 1);
	size = std::max<uint64_t>(size, 1);
	auto alignedOffset = [alignment](uint64_t offset) { return (offset + alignment - 1) / alignment * alignment; };
	if (mActivePages.empty() || alignedOffset(mActivePages.back().Used) + size > mActivePages.back().Size) {
		if (size > PageSize) {
			mActivePages.push_back(CreatePage(size));
		}
		else if (!mFreePages.empty()) {
			mActivePages.push_back(std::move(mFreePages.back()));
			mFreePages.pop_back();
		}
		else {
			mActivePages.push_back(CreatePage(PageSize));
		}
	}
```

Жизненный цикл страницы: `allocate` -> активная; `retireFrame(fenceValue)` в `end()` (`src/engine/renderModule/backends/dx12/driverDx12.cpp:L1428`) переносит активные страницы в `mRetiredPages` с `RetireFence`; `beginFrame(completedFence)` в `begin()` (`:L1405`; fence читается через `mDeviceHealth->completedValue`) возвращает в `mFreePages` страницы, чей fence пройден, до `MaxFreePages = 8`; сверхразмерные и лишние страницы освобождаются (`src/engine/renderModule/backends/dx12/uploadRingDx12.cpp:L49-L72`). `serial()` растёт на каждом `beginFrame`.

Потребители: constant buffer snapshot - `UniformBufferDx12::getGpuAddress` переаллоцирует, если `mUploadSerial != ring.serial()` (`src/engine/renderModule/backends/dx12/uniformBufferDx12.cpp:L36-L47`); `StorageBufferDx12::setSubData` выделяет staging в кольце (`src/engine/renderModule/backends/dx12/storageBufferDx12.cpp:L107`). Подробнее: wiki (`wiki/concepts/upload-ring-buffer.md`).

### Текстуры

Кольцо не используется: `TextureDx12::setData` создаёт новый UPLOAD-буфер и копирует через `d3dUtil::OneTimeSubmit` (`src/engine/renderModule/backends/dx12/textureDx12.cpp:L299-L326`), который вызывает `immediateSubmit` (`src/engine/renderModule/backends/dx12/d3dUtil.cpp:L380-L381`; `src/engine/renderModule/backends/dx12/driverDx12.cpp:L650-L656`). `ImmediateSubmitDx12` ждёт fence через `DeviceHealthDx12::waitForFence` (с таймаутом): вызов блокирующий (`src/engine/renderModule/backends/dx12/immediateSubmitDx12.cpp:L47-L92`). `submitTransient` при занятой очереди создаёт новую очередь и fence на каждый вызов.

!!! bug "Подозрение"
    Immediate-очередь отдельная, а отслеживаемое состояние текстуры (`mUniformState` / `mSubresourceStates`) общее с основным списком. Из прочитанного кода не видно, всегда ли основной список сериализован с immediate-работой по GPU. Не подтверждено.

## 10. Отложенное удаление

`destroyDeferred` складывает COM-объекты и `Dx12Resource` в `mDestroyDeffered` / `mDestroyDeferredResources` (`src/engine/renderModule/backends/dx12/driverDx12.cpp:L1603-L1615`); в pipelined-режиме `end()` меняет их местами с векторами слота (`:L1440-L1441`), после fence слот очищается. `clearForDestroy` крутит цикл, пока какой-либо список не пуст, потому что деструкторы могут добавлять новые отложенные объекты (`:L1651-L1671`).

## 11. GPU-driven, timestamps, DXR

- **ExecuteIndirect.** Command signatures для draw и dispatch создаются в `gpuDrivenDx12.cpp` (`src/engine/renderModule/backends/dx12/gpuDrivenDx12.cpp:L110`, `:L132`); `ExecuteIndirect` вызывается на `:L374`, `:L394`, `:L407`. `IKIGAI_DISABLE_DRAW_INDIRECT_COUNT` отключает count-режим (`:L77-L78`). Асинхронный readback использует READBACK-кучу и fence value.
- **Timestamps.** Query heap на 4096 запросов (`src/engine/renderModule/backends/dx12/timestampQueriesDx12.cpp:L12`), в `end()` результаты резолвятся в readback-буфер (`ResolveQueryData`, `:L65`) и сигналится отдельный timestamp-fence (`:L77`). Индивидуальные serial защищают от повторной выдачи устаревшего значения.
- **DXR.** Нужен DXR tier; tier 1.1 даёт ray query (`src/engine/renderModule/backends/dx12/rayTracingDx12.cpp:L307-L324`). BLAS/TLAS: `BuildRaytracingAccelerationStructure` (`:L275`), pipeline - `CreateStateObject` (`:L650`). Шейдеры идут тем же путём GLSL -> HLSL -> DXC с профилем `lib_6_6` (compute: `cs_6_6`) и ключами `-Od` (`:L185`).

!!! warning "Не подтверждено"
    Ключ `-Od` отключает оптимизации DXC для DXR-шейдеров; влияние на производительность в этом разборе не измерялось.

## 11a. Состояние устройства и сбои GPU

Это новая подсистема (после `Fix render contracts`): `DeviceHealthDx12` оборачивает проверки `HRESULT`, `ExecuteCommandLists`, чтение fence и ожидание (`src/engine/renderModule/backends/dx12/deviceHealthDx12.h:L11-L33`).

- `check(result, operation)` при ошибке вызывает `fail`: сравнивает с причинами потери устройства (`DEVICE_REMOVED/RESET/HUNG/DRIVER_INTERNAL_ERROR` или `GetDeviceRemovedReason`), формирует сообщение с HRESULT и, при потере, дописывает данные DRED (page-fault адрес и последние breadcrumb-узлы) (`src/engine/renderModule/backends/dx12/deviceHealthDx12.cpp:L29-L56`, `:L147-L179`). Если исход ожидания неизвестен и устройство не потеряно, процесс завершается через `UTILS::CRASH::terminate`, чтобы раскрутка стека не освободила ресурсы, которыми ещё владеет GPU (`:L171-L177`).
- `execute` проверяет `GetDeviceRemovedReason` до и после `ExecuteCommandLists` и сериализует вызов мьютексом (`:L90-L101`). `completedValue` трактует `UINT64_MAX` как потерю устройства (`:L103-L109`). `waitForFence` ждёт события порциями по 100 мс до дедлайна 30 с, при желании прокачивая оконные сообщения (`:L111-L145`).
- `DriverDx12` реализует `isDeviceLost`, `hasGpuFailure` и `drainForShutdown`: дренаж ждёт frame generation, compute-fence и graphics-fence, а при ошибке вне потери устройства завершает процесс (`src/engine/renderModule/backends/dx12/driverDx12.cpp:L1715-L1754`). `Renderer::shutdown` не пытается дренировать после `hasGpuFailure()` ([RHI](rhi.md)).
- Вызовы драйвера обращаются к `mDeviceHealth->requireHealthy()` в `presentFrame`, `end`, `waitForPresentedFrame` (`:L1260`, `:L1417`, `:L1709`).

## 12. Streamline-прокси

При сборке с `IKIGAI_USE_STREAMLINE` и наличии `mDlssRuntime` `createCommandList` оборачивает устройство (`slUpgradeInterface`) и очередь (`slGetNativeInterface`), так что `mCommandQueue` - нативный интерфейс очереди-прокси (`src/engine/renderModule/backends/dx12/driverDx12.cpp:L699-L728`). В `presentFrame` вокруг `Present` ставятся маркеры PCL и вызовы `commonPresentBefore/After` (`:L1293-L1316`). Для pipelined Streamline ведёт собственную ветку (`src/engine/renderModule/backends/dx12/streamlineDx12.cpp:L75`). Подробнее: [апскейлинг и frame generation](upscaling-framegen.md).

## 13. Практические примеры

Порядок работы пользователя драйвера (из `GameRenderer`): `render->beginFrame()` -> команды -> `submit()`. Для DX12 `submit` - это именно `presentFrame/waitForPresentedFrame/finishPresent` (раздел 4.2). Выбор бэкенда задаётся `render.json` или CLI `--render-backend` (`src/engine/renderModule/backends/driverFactory.cpp:L215-L290`).

## 14. Конфигурация

- `Execution`: `IMMEDIATE/DEFERRED/THREADED/PIPELINED`; `FramesInFlight` 1..4 из pipeline JSON (`src/engine/renderModule/backends/driverFactory.cpp:L258-L290`).
- Env: `IKIGAI_DISABLE_RT`, `IKIGAI_DISABLE_RAY_QUERY`, `IKIGAI_DISABLE_DRAW_INDIRECT_COUNT`, `IKIGAI_PROFILE_GRAPH_QUEUES` (`src/engine/renderModule/backends/dx12/driverDx12.cpp:L576`), `IKIGAI_PROFILE_PIPELINE_CACHE` (профиль кэша PSO).
- Регистрация бэкенда: `src/engine/renderModule/backends/dx12/driverDx12.cpp:L2831-L2838`.
- DX12 `PIPELINED` больше не требует отключённых upscaler/frame generation: фабрика такой проверки не делает ([architecture](architecture.md)).

## 15. Ограничения и типичные ошибки

- Блокирующая загрузка текстур и скриншотов; каждый кадр CPU ждёт GPU вне `PIPELINED`.
- Таймаут 30 с на любое ожидание fence превращается в фатальный сбой устройства (процесс завершается, если исход неизвестен).
- Жёсткие лимиты bindless 128/64 (`src/engine/renderModule/backends/dx12/driverDx12.cpp:L2567`).
- MAILBOX/IMMEDIATE неотличимы (без tearing flag).
- Любой драйвер, работающий в `DEBUG` с GPU-based validation, существенно медленнее.

## 16. Связанные уроки курса

- [Кадры в полёте](../../course/c2-gpu/frames-in-flight.md)
- [Барьеры](../../course/c2-gpu/barriers.md)
- [Дескрипторы и bindless](../../course/c2-gpu/descriptors-bindless.md)
- [Acceleration structures](../../course/c4-rt-gi/acceleration-structures.md)
