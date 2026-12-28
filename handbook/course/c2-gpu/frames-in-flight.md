---
title: "C2.2 Кадры в полёте, fences и completion tokens"
description: "Задержка и пропускная способность при асинхронном GPU, fence и semaphore, слоты кадров, отложенное удаление, GpuCompletionToken и его реализации в OpenGL, Vulkan, DX12 и Metal, режим PIPELINED, перекрытие CPU и определение потери устройства"
verified_at: 1ec2e166
---

# C2.2 Кадры в полёте, fences и completion tokens

В [C2.1](gpu-pipeline.md) мы выяснили, что CPU записывает команды, а GPU исполняет их позже. Теперь нужно ответить на три вопроса. Сколько кадров допускается в очереди одновременно? Откуда CPU узнаёт, что GPU закончил кадр и ресурсы кадра можно переиспользовать? Что делать, если GPU так и не отвечает? Справочные страницы: [архитектура рендера](../../engine/rendering/architecture.md), [RHI](../../engine/rendering/rhi.md), [Vulkan](../../engine/rendering/backend-vulkan.md), [DX12](../../engine/rendering/backend-dx12.md), [OpenGL](../../engine/rendering/backend-opengl.md), [Metal](../../engine/rendering/backend-metal.md). Факты ниже перепроверены на коммите `1ec2e166`.

Предпосылки: C2.1 (запись, отправка, исполнение) и [C1.1](../c1-architecture/game-loop.md).

## 1. Задача

**В общем случае.** Если CPU после каждого кадра ждёт GPU, процессоры работают по очереди и половина времени пропадает. Если CPU убегает вперёд без ограничений, очередь растёт, растёт задержка ввода, а память под ресурсы кадров не освобождается. Нужен ограничитель: не больше \(N\) кадров между началом записи и завершением исполнения. Этот ограничитель имеет побочный продукт, без которого нельзя обойтись: он говорит, когда безопасно переписывать то, что GPU мог ещё читать (командные аллокаторы, uniform-буферы, дескрипторы, staging-память) и когда можно уничтожить ресурс.

**В IkigaiEngine.** Задача решается на двух уровнях. На уровне драйвера каждый backend знает свой нативный примитив (fence, semaphore, `glFinish`) и публикует факт завершения в `GpuCompletionSource`. На уровне `Renderer` кадр (`FrameContext`) держит токен и освобождает свои пакеты команд только после завершения токена. Число \(N\) задаётся `framesInFlight` из `Execution.FramesInFlight` pipeline-файла (1..4) или по умолчанию 1 (вне `PIPELINED`) и 2 (в `PIPELINED`).

## 2. Базовые понятия

### 2.1 Примитивы синхронизации

| Примитив | Кто сигналит | Кто ждёт | Значение |
|---|---|---|---|
| Vulkan `VkFence` | GPU (завершение submit) | CPU | бинарное; нужен `vkResetFences` |
| Vulkan `VkSemaphore` (бинарный) | GPU | GPU (другой submit или present) | бинарное |
| Vulkan timeline semaphore | CPU или GPU | CPU или GPU | монотонный 64-битный счётчик |
| D3D12 `ID3D12Fence` | GPU (`Signal` на очереди) или CPU | CPU (`SetEventOnCompletion`) или очередь (`Wait`) | монотонный 64-битный счётчик |
| Metal completion handler, `dispatch_semaphore` | GPU по завершении `MTLCommandBuffer` | CPU-поток | блок, вызываемый драйвером |
| OpenGL `glFinish` | неявно | вызывающий поток | блокирующий вызов |

D3D12-fence по смыслу совпадает с Vulkan timeline semaphore: оба являются счётчиками, которые только растут, и ожидание формулируется как «значение \(\ge v\)». Бинарные fence и semaphore Vulkan это «флажки»: их нужно сбрасывать и нельзя ждать двумя потребителями без осторожности.

!!! abstract "Теория"
    Семантику semaphore и fence определяет Khronos Vulkan Specification, глава «Synchronization and Cache Control» (раздел о fences, semaphores и timeline semaphores). Введение в timeline semaphores: Tobias Hector, «Vulkan Timeline Semaphores», Khronos Blog. Для D3D12: Microsoft Learn, «Multi-engine synchronization» (раздел о fences). Для Metal: Apple, «Synchronizing CPU and GPU Work» (документация Metal).

### 2.2 Слот кадра

Слот это комплект ресурсов, которыми владеет один кадр в полёте и которые нельзя трогать, пока GPU не закончил кадр: командный аллокатор (D3D12) или буфер (Vulkan), области дескрипторов, snapshot-буферы uniform, страницы upload-кольца, список отложенного удаления. Слот возвращается в оборот после fence.

### 2.3 Отложенное удаление

Объект, который мог использоваться в уже записанных, но ещё не завершённых командах, нельзя уничтожить немедленно. Его кладут в список текущего слота и уничтожают, когда слот освобождается.

### 2.4 Completion token

**Токен** это пара «домен, значение»: домен идентифицирует независимую очередь отправок, значение монотонно растёт. Токен выдаётся при отправке и «завершается», когда нативный примитив подтвердил выполнение. В отличие от голого `VkFence`, токен одинаково выглядит для всех backend и может храниться в `FrameContext`, `Frame`, `RecordingSlot` и в очереди освобождения bindless-слотов.

### 2.5 Pipelined режим и перекрытие CPU

В режиме `PIPELINED` отправка кадра не ждёт его завершения. Ожидание перенесено в отдельный поток (`mGpuWaitThread`), а основной поток сразу начинает записывать следующий кадр. «CPU overlap» это ещё один уровень: пока render-поток воспроизводит запечатанный буфер команд кадра \(k\), основной поток готовит данные для кадра \(k+1\) (копирует матрицы трансформаций для истории), не касаясь backend.

### 2.6 Состояние устройства

Если GPU завис, драйвер сбросил контекст или ОС удалила устройство, нативные вызовы начинают возвращать `VK_ERROR_DEVICE_LOST` или `DXGI_ERROR_DEVICE_REMOVED`. Движку нужна единая точка, которая это фиксирует, переводит драйвер в состояние «сбой» и запрещает дальнейшие ожидания, иначе деструкторы начнут освобождать ресурсы, которые GPU ещё держит.

## 3. Математика

### 3.1 Пропускная способность и закон Литтла

Обозначения: \(c\) время записи кадра на CPU, \(g\) время исполнения на GPU (GPU не начинает кадр раньше, чем CPU его отправил), \(N\) число слотов, \(P\) период кадра в установившемся режиме, \(\lambda = 1/P\) частота кадров, \(W\) среднее время пребывания кадра в системе (от начала записи до конца исполнения), \(\bar n\) среднее число кадров, занимающих слоты.

**Закон Литтла:** \(\bar n = \lambda W\). Для любой стабильной системы массового обслуживания среднее число заявок в системе равно произведению интенсивности потока на среднее время пребывания.

!!! abstract "Теория"
    John D. C. Little, «A Proof for the Queuing Formula: \(L = \lambda W\)», Operations Research 9(3), 1961. Формула не зависит от распределения времён и порядка обслуживания, поэтому подходит и для конвейера «CPU, затем GPU».

**Вывод нижней оценки периода.**

1. Кадр пребывает в системе не меньше, чем выполняется работа над ним: \(W \ge c + g\).
2. Слотов \(N\), значит \(\bar n \le N\). Подстановка в закон Литтла даёт \(\lambda (c+g) \le \lambda W = \bar n \le N\), то есть \(P \ge (c+g)/N\).
3. CPU один поток, значит \(P \ge c\). GPU исполняет кадры по очереди, значит \(P \ge g\).

Итог:

\[
P \;\ge\; \max\!\Big(c,\; g,\; \frac{c+g}{N}\Big).
\]

Для детерминированных \(c\) и \(g\) граница достигается. Три частных случая.

- \(N = 1\): третий член равен \(c+g\) и превосходит остальные, \(P = c+g\). Это вне-`PIPELINED` режим Vulkan и DX12.
- \(N = 2\): \((c+g)/2 \le \max(c,g)\), поэтому \(P = \max(c,g)\). **Второго слота достаточно для полной пропускной способности.**
- \(N \ge 3\): период не улучшается. Дополнительные слоты поглощают разброс \(c\) и \(g\) от кадра к кадру (джиттер), но не ускоряют средний кадр.

### 3.2 Задержка

Если \(g > c\) (GPU узкое место), CPU быстро заполняет все слоты и ждёт. Тогда \(\bar n = N\), \(\lambda = 1/g\), и по закону Литтла

\[
W = \frac{\bar n}{\lambda} = N\,g .
\]

Если \(c \ge g\) (CPU узкое место), очередь не накапливается и \(W = c + g\) независимо от \(N\).

Иллюстративный пример (числа не измерены): \(c = 4\) мс, \(g = 10\) мс.

| \(N\) | \(P\), мс | FPS | \(W\), мс |
|---|---|---|---|
| 1 | 14 | 71 | 14 |
| 2 | 10 | 100 | 20 |
| 3 | 10 | 100 | 30 |

Переход с \(N=1\) на \(N=2\) прибавляет 40% к частоте кадров ценой 6 мс задержки, переход на \(N=3\) только добавляет 10 мс задержки. Именно поэтому по умолчанию движок берёт \(N = 2\) для `PIPELINED`.

### 3.3 Число изображений swapchain

Присутствующее на экране изображение занято дисплеем, а \(N\) кадров в полёте занимают по изображению каждый, поэтому нужно как минимум \(N+1\) изображений. Движок выбирает

\[
n_{\text{img}} = \max\!\big(\,\text{minImageCount}+1,\; N+1\,\big)
\]

в Vulkan при `PIPELINED`, ограничивая сверху `maxImageCount` (`src/engine/renderModule/backends/vk/driverVk.cpp:L1988-L1996`), и \(N+1\) в DX12 (`src/engine/renderModule/backends/dx12/driverDx12.cpp:L1542-L1544`).

### 3.4 Монотонный счётчик завершения

Пусть отправки получают номера \(1, 2, 3, \dots\) в порядке записи, а \(C\) счётчик завершённых. Определим \(\text{isComplete}(t) \iff C \ge t\), а публикацию \(\text{completed}(t)\) как \(C \leftarrow \max(C, t)\). Это корректно, если завершения идут **в порядке отправки**: тогда из «\(t\) завершён» следует «все \(t' \le t\) завершены», и достаточно одного числа вместо множества. Если бы две очереди могли завершаться независимо, понадобились бы раздельные домены, как у токена: значения разных доменов несравнимы (`src/engine/renderModule/frame/gpuCompletion.cpp:L25-L29`).

## 4. Алгоритм по шагам

Универсальный цикл с \(N\) слотами (псевдокод):

```text
frame k:
  slot = slots[k mod N]
  if slot.token != none:
      wait until fence/token of slot completes      // GPU закончил прошлое использование слота
      destroy slot.deferred; free slot.descriptors, upload pages, snapshots
      reset slot.command_allocator
  record commands into slot
  token = driver.submit(slot, signal = slot.fence)  // submitted()
  slot.token = token
publisher (callback или отдельный поток):
  on fence(slot) signalled: completion.completed(slot.token)
```

Конкретные схемы движка:

- **OpenGL.** \(N = 1\) де-факто: после кадра `glFinish`, токен завершается сразу.
- **Metal.** \(N = 1\): семафор на единицу, освобождается обработчиком завершения command buffer.
- **Vulkan вне PIPELINED.** \(N = 1\): `presentFrame`, затем ожидание fence кадра, затем освобождение.
- **Vulkan и DX12 в PIPELINED.** \(N\) слотов, fence ждёт отдельный поток, слот переиспользуется после `waitForCompletion(slot.token)`.

## 5. Как это сделано в IkigaiEngine

### 5.1 Токен и источник завершения

`GpuCompletionToken` содержит `Domain` и `Value` (`src/engine/renderModule/frame/gpuCompletion.h:L6-L10`). `GpuCompletionSource` это один упорядоченный домен: счётчики `mSubmitted` и `mCompleted` атомарные. Домен берётся из глобального атомарного счётчика, поэтому токены разных источников несовместимы (`src/engine/renderModule/frame/gpuCompletion.cpp:L7-L10`). Публикация завершения (`:L36-L41`):

```cpp
void GpuCompletionSource::completed(GpuCompletionToken token) {
	validate(token);
	auto previous = mCompleted.load(std::memory_order_relaxed);
	while (previous < token.Value && !mCompleted.compare_exchange_weak(previous, token.Value, std::memory_order_release, std::memory_order_relaxed)) {
	}
}
```

CAS-цикл поднимает счётчик до максимума и никогда его не уменьшает (§3.4). Запись разрешена только на потоке-владельце, а публиковать завершение могут нативные колбэки с других потоков (комментарий `src/engine/renderModule/frame/gpuCompletion.h:L12-L13`). Поэтому счётчики атомарные, а пара `release / acquire` гарантирует: поток, увидевший `C >= t`, видит и все записи GPU, сделанные до публикации.

**Условие упорядоченности (§3.4) выполняется за счёт того, что токены выдаются только на графической очереди.** Работа async-compute очереди присоединяется к графической до финального сигнала кадра: `end()` в Vulkan начинается с `joinGraphCompute()` (`src/engine/renderModule/backends/vk/driverVk.cpp:L996-L1003`), в DX12 `end()` тоже (`src/engine/renderModule/backends/dx12/driverDx12.cpp:L1421`; комментарий в `begin()`, `:L1366-L1367`). Метод `waitForCompletion` по умолчанию бросает исключение, если токен ещё не завершён (`src/engine/renderModule/backends/interface/driverInterface.cpp:L254-L260`), и каждый backend переопределяет его.

!!! info "Вывод"
    В Vulkan «в порядке отправки» поддерживается не самой очередью (спецификация требует порядка начала, но не окончания команд), а тем, что `begin()` в pipelined-режиме записывает полный барьер `ALL_COMMANDS -> ALL_COMMANDS` первой командой кадра (`src/engine/renderModule/backends/vk/driverVk.cpp:L967-L969`). Комментарий в коде объясняет его другим: «Pipeline attachments and persistent storage may be shared across submissions». Побочный эффект барьера в том, что кадр \(k+1\) не начинает исполнение, пока не завершится кадр \(k\), что и делает завершения упорядоченными. Цена: GPU не может перекрыть хвост кадра \(k\) с началом кадра \(k+1\). Это вывод по чтению кода, не измерение.

### 5.2 Кадр на уровне Renderer

`FrameContext` проходит состояния `RECORDING -> SEALED -> SUBMITTED -> COMPLETE` (`src/engine/renderModule/frame/frameContext.h:L21`). `submitted(token)` принимает только токен с ненулевым доменом и значением и только из `SEALED`, а `retire(completion)` возвращает `true`, лишь когда токен завершён, и тогда сбрасывает буфер пакетов (`src/engine/renderModule/frame/frameContext.cpp:L37-L58`). Буфер пакетов создаётся с `retainExecuted = true`: воспроизведённые пакеты, а с ними и захваченные `shared_ptr` на текстуры и буферы, живут до `retire` (`src/engine/renderModule/rendererFrame.cpp:L157`, `src/engine/renderModule/commands/renderCommandBuffer.cpp:L178-L194`). То есть это ещё один уровень отложенного удаления: ресурс, упомянутый в пакете, нельзя уничтожить, пока GPU не закончил кадр.

`Renderer::retireFrames(wait)` проходит по `mSubmittedFrames` от старых к новым. С `wait = true` вызывает `mDriver->waitForCompletion(frame->completionToken())`, без ожидания только снимает уже завершённые (`src/engine/renderModule/rendererFrame.cpp:L116-L143`). `finishFrame(token)` отказывается принимать токен, не больший значения `lastSubmitted`, снятого в `beginFrame`: кадр без нативной отправки это ошибка (`:L188-L202`, `:L163`).

### 5.3 Настройка \(N\)

`ResolveRenderBackend` читает `Execution.FramesInFlight` из pipeline-файла, допускает 1..4 и принудительно включает `PIPELINED` при значении больше 1. Без значения \(N\) равно 2 для pipelined и 1 иначе (`src/engine/renderModule/backends/driverFactory.cpp:L258-L277`). Режимы, отличные от `IMMEDIATE`, допустимы только для Vulkan и DX12, а `THREADED / PIPELINED` только на Windows (`:L278-L286`). Максимум описан константой `MaxPipelineFramesInFlight = 4` (`src/engine/renderModule/renderGraph/pipelineExecution.h:L11`). Поиск по `assets` и `assets_packs` не находит ни одного pipeline JSON с ключом `FramesInFlight`, то есть по умолчанию поставляемые pipeline работают с \(N = 1\), а `PIPELINED` включается флагом `--render-executor pipelined` или явным ключом. Смена \(N\) во время работы запрещена: `RenderGraphPipeline` сверяет значение со стартовым и бросает исключение при несовпадении (`src/engine/renderModule/gameRenderer.cpp:L2479-L2480`).

| Режим | Поток записи | Поток воспроизведения | Поток ожидания GPU | Кадров в полёте |
|---|---|---|---|---|
| `IMMEDIATE` | владелец | владелец | нет, ждёт `submit()` | 1 |
| `DEFERRED` | владелец | владелец (при `flush`) | нет | 1 |
| `THREADED` | владелец | `RenderThread` (ёмкость 1) | `RenderThread` | 1 |
| `PIPELINED` | владелец | `RenderThread` | `mGpuWaitThread` (ёмкость \(N\)) | \(N\) |

Строки о потоках: `src/engine/renderModule/rendererFrame.cpp:L44-L52`. Ограничитель на уровне `Renderer`: после отправки кадра `submitAsync` кладёт билет в `mPendingPresents`, и если очередь достигла \(N\), блокируется на самом старом билете (`:L298-L309`). Следовательно, в момент начала записи следующего кадра незавершённых отправленных кадров не больше \(N-1\), а вместе с записываемым занято не больше \(N\) слотов, что точно соответствует определению \(N\) из §3.1.

### 5.4 OpenGL: `glFinish` на кадр

```cpp
void IKIGAI::RENDER::DriverGl::end() {
	requireOwnerThread();
	const auto token = completionSource()->submitted();
	glFinish();
	completionSource()->completed(token);
}
```

`src/engine/renderModule/backends/gl/driverGl.cpp:L721-L726`. `waitForCompletion` при необходимости повторяет `glFinish` и помечает завершённым всё отправленное (`:L728-L735`). Токен здесь завершается синхронно, поэтому \(N = 1\) и \(P = c + g\). Дополнительная полная синхронизация происходит в `begin()` при bindless: если в прошлом кадре были resident-хэндлы, перед снятием residency вызывается `glFinish` (`:L916-L927`). Объекты синхронизации `glFenceSync` и `glClientWaitSync` в `backends/gl` не используются (поиск пуст), поэтому GL в движке не может держать больше одного кадра в полёте.

### 5.5 Metal: семафор на один кадр и обработчик завершения

`init` создаёт `dispatch_semaphore_create(1)` (`src/engine/renderModule/backends/metal/driverMetal.mm:L202`). `begin()` блокируется на семафоре один раз за кадр (`:L222-L226`):

```objc
if (!mHoldingFrame) {
	dispatch_semaphore_wait(mInFlightSemaphore, DISPATCH_TIME_FOREVER);
	mHoldingFrame = true;
}
mCurrentDrawable = [mLayer nextDrawable];
```

`end()` вешает на command buffer обработчики и коммитит его (`:L315-L334`). Семафор освобождается при завершении, токен публикуется только при статусе `Completed` (`:L327-L334`):

```objc
auto completion = completionSource();
const auto token = completion->submitted();
[mCurrentCommandBuffer addCompletedHandler:^(id<MTLCommandBuffer> command) {
	if (command.status == MTLCommandBufferStatusCompleted) {
		completion->completed(token);
	}
}];
[mCurrentCommandBuffer commit];
```

Ожидание токена (`:L357-L369`) коммитит пустой command buffer в ту же очередь и ждёт `waitUntilCompleted`: очередь Metal выполняет буферы по порядку, поэтому пустой буфер завершается после всех предыдущих (§3.4). Арена uniform сбрасывается в `begin()` без кольца, потому что семафор уже гарантирует, что GPU закончил предыдущий кадр (комментарий `:L236`). Все выводы о Metal сделаны чтением кода: на этой машине (Windows) backend не запускался.

!!! warning "Не подтверждено"
    Страницы [RHI](../../engine/rendering/rhi.md) и [Metal](../../engine/rendering/backend-metal.md) утверждают, что у Metal нет GPU-driven API и ray tracing, но коммит `f7d0a508` («Metal GPU driven») добавил `gpuFeatures`, indirect draw, readback и compute-программы (`src/engine/renderModule/backends/metal/driverMetal.h:L64-L91`, `src/engine/renderModule/backends/metal/gpuDrivenMetal.mm:L127-L148`). Для кадровой синхронизации это не меняет ничего (семафор и обработчик те же), но таблицы возможностей на этих страницах устарели.

### 5.6 Vulkan: fence на изображение swapchain

`Frame` создаётся не по числу кадров в полёте, а по числу изображений swapchain (`src/engine/renderModule/backends/vk/driverVk.cpp:L2039-L2095`). Каждый содержит свой fence (создан в состоянии `eSignaled`), семафор «изображение получено», семафор «рендер завершён», command buffer и собственный `FrameBuffer` с глубиной (`src/engine/renderModule/backends/vk/driverVk.h:L190-L209`).

**Вне `PIPELINED`.** `submit()` равен `presentFrame(); waitForPresentedFrame(); finishPresent();` (`:L3154-L3158`). `waitForPresentedFrame` ждёт fence кадра (`:L1715-L1721`) через `waitFrameFence` с таймаутом `GpuWaitTimeoutNs` = 30 с (`:L1723-L1731`, `src/engine/renderModule/backends/vk/driverVk.h:L178`), `finishPresent` публикует токен и освобождает кадр (`releaseCompletedFrame`, `:L1893-L1903`, `:L3227-L3253`). CPU ждёт GPU каждый кадр.

**В `PIPELINED`.** `end()` присваивает кадру `Completion = completionSource()->submitted()` и переносит во `Frame` наборы дескрипторов, snapshot-буферов, ресурсов RT и bindless (`:L1027-L1039`). Ожидание fence выполняет не основной поток, а функция, которую возвращает `presentedFrameWait` (`:L1877-L1891`):

```cpp
std::function<void()> DriverVk::presentedFrameWait(GpuCompletionToken token) {
	if (completion().isComplete(token)) {
		return [] { };
	}
	const auto& frame = getCurrentFrame();
	if (frame.Completion != token) {
		throw std::logic_error("Vulkan presentation fence does not match the submission");
	}
	return [this, fence = frame.fence, source = completionSource(), token] {
		IKIGAI_PROFILE_SCOPE("Wait for Present GPU Completion");
		IKIGAI_PROFILE_ZONE_VALUE(token.Value);
		waitFrameFence(*fence);
		source->completed(token);
	};
}
```

Замыкание захватывает `shared_ptr` на fence (а не ссылку на `Frame`), поэтому оно переживает пересоздание swapchain. `Renderer` выполняет его на `mGpuWaitThread`. Тем временем основной поток в `nextFrame()` получает следующее изображение и, если у него ещё висит неподтверждённый токен, ждёт его (`:L2134-L2137`):

```cpp
mAcquireWaitPending = true;
if (settings.pipelined() && getCurrentFrame().Completion.Value) {
	waitForCompletion(getCurrentFrame().Completion);
}
```

Бинарные семафоры acquire защищены токеном: `end()` записывает в слот `AcquireConsumed = frame.Completion` (`:L1034`), а `nextFrame` перед повторным использованием слота ждёт этот токен (`:L2103-L2107`). По-видимому, так бинарный semaphore не сигналится повторно, пока предыдущая отправка, ждавшая его, не завершена (назначение выведено из структуры кода). Timeline semaphores задействованы только для связи графической и async-compute очередей (`mGraphGraphicsTimeline`, `mGraphComputeTimeline`, `:L1044-L1075`), но не для кадрового ограничителя.

### 5.7 DX12: слоты записи и один монотонный fence

DX12 держит массив `RecordingSlot[framesInFlight]`: командный аллокатор, sampler-кучу, токен `Completion`, значение `FenceValue` и списки ресурсов, подлежащих освобождению (`src/engine/renderModule/backends/dx12/driverDx12.h:L414-L432`). Аллокаторы создаются по одному на слот, общий `mCommandList` один (`src/engine/renderModule/backends/dx12/driverDx12.cpp:L699-L728`). Единственный `ID3D12Fence mFence` растёт монотонно: `mFenceValue` стартует с 1 (`:L591-L592`).

**Вне `PIPELINED`** `waitForPresentedFrame` сигналит fence и ждёт его (`:L1708-L1713`):

```cpp
void DriverDx12::waitForPresentedFrame() {
	mDeviceHealth->requireHealthy();
	mDeviceHealth->check(mCommandQueue->Signal(mFence.Get(), mFenceValue), "Signal presentation fence");
	mDeviceHealth->waitForFence(mFence.Get(), mFenceValue, "Wait for presentation fence", mFenceEvent, true);
	++mFenceValue;
}
```

**В `PIPELINED`** `end()` записывает слоту токен и значение fence, переносит в слот все списки отложенных ресурсов и сигналит fence без ожидания (`:L1432-L1445`):

```cpp
if (settings.pipelined()) {
	auto& slot = mRecordingSlots[mRecordingSlot];
	slot.Completion = token;
	slot.FenceValue = mFenceValue++;
	slot.RayResources.swap(mRayFrameResources);
	slot.RayDeferred.swap(mRayDeferred);
	slot.BindlessResources.swap(mBindlessFrameResources);
	slot.BindlessNativeResources.swap(mBindlessNativeResources);
	slot.Objects.swap(mDestroyDeffered);
	slot.Resources.swap(mDestroyDeferredResources);
	slot.LegacyDescriptors.swap(mPendingLegacyDescriptors);
	slot.ImGuiDescriptors.swap(mPendingImGuiSrv);
	mDeviceHealth->check(mCommandQueue->Signal(mFence.Get(), slot.FenceValue), "Signal pipelined frame fence");
}
```

`finishPresent` переходит к следующему слоту и, если тот ещё занят, ждёт его токен, прежде чем сбросить аллокатор в `begin()` (`:L1322-L1345`):

```cpp
collectCompletedFrames();
mRecordingSlot = (mRecordingSlot + 1) % mRecordingSlots.size();
auto& slot = mRecordingSlots[mRecordingSlot];
if (slot.Completion.Value) {
	waitForCompletion(slot.Completion);
	collectCompletedFrames();
}
```

`collectCompletedFrames` сравнивает `GetCompletedValue()` с `slot.FenceValue`, публикует токен и очищает слот: ресурсы, `Objects`, `Resources`, возвращает дескрипторы в свободные списки (`:L1780-L1802`). Вся эта логика держится на правиле D3D12: `ID3D12CommandAllocator::Reset` нельзя вызывать, пока GPU исполняет записанные в него команды, и слот-fence это правило обеспечивает. Токен кадра публикует функция `presentedFrameWait` (`:L1764-L1778`), которую исполняет тот же поток ожидания, что и в Vulkan.

### 5.8 Отложенное удаление

**Vulkan.** `destroyDeferred` кладёт объект в список **текущего записываемого** `Frame` (`src/engine/renderModule/backends/vk/driverVk.cpp:L2240-L2258`). Тип `VulkanObject` это `std::variant` из буферов, образов, видов, сэмплеров, `shared_ptr<void>`, pipeline и acceleration structure (`src/engine/renderModule/backends/vk/driverVk.h:L187-L188`). `releaseFrame` очищает список в цикле, потому что деструктор TLAS может поставить в очередь новые объекты (`src/engine/renderModule/backends/vk/driverVk.cpp:L1913-L1919`):

```cpp
// Retiring a TLAS can release BLAS/mesh owners which themselves enqueue
// buffers for retirement. Do not mutate the vector being destroyed.
while (!frame.destroyDeferred.empty()) {
	auto retired = std::move(frame.destroyDeferred);
	frame.destroyDeferred.clear();
	retired.clear();
}
```

Список поля объявлен первым, чтобы разрушаться последним (комментарий `src/engine/renderModule/backends/vk/driverVk.h:L191`). Объект мог быть использован кадром \(k-1\), а удаляется вместе с кадром \(k\), в который его положили. Это безопасно, потому что кадр \(k\) завершается не раньше кадра \(k-1\) (§3.4); вывод опирается на порядок завершений, который обеспечивает барьер из §5.1.

**DX12.** `destroyDeferred` складывает COM-объекты и `Dx12Resource` в `mDestroyDeffered` / `mDestroyDeferredResources` (`src/engine/renderModule/backends/dx12/driverDx12.cpp:L1603-L1615`); `end()` обменивает их с векторами слота (`:L1440-L1441`). Метод `clearForDestroy` крутит цикл, пока какой-либо из списков не пуст (`:L1651-L1670`).

**Другие ресурсы кадра.** Upload-кольцо DX12 маркирует страницы значением fence в `end()` (`mUploadRing->retireFrame(mFenceValue)`, `:L1428`) и возвращает их в `begin()`, когда `completedValue` прошёл эту метку (`:L1405`, `src/engine/renderModule/backends/dx12/uploadRingDx12.cpp:L49-L72`). Uniform-снимки Vulkan освобождаются по счётчику ссылок: слот пригоден, если `use_count() == 1`, а кадр держит `shared_ptr` до `releaseFrame` (`src/engine/renderModule/backends/vk/uniformBufferVk.cpp:L57-L81`, `src/engine/renderModule/backends/vk/driverVk.cpp:L1029-L1032`). Индексы bindless возвращаются в оборот через токен последнего использования (`submitBindlessUses`, `src/engine/renderModule/backends/dx12/driverDx12.cpp:L1846-L1859`).

!!! warning "Поправка к странице Vulkan"
    Страница [Vulkan](../../engine/rendering/backend-vulkan.md) в разделах 6.3 и 8 говорит, что `begin()` вызывает `UniformBufferVk::BeginFrame(settings.framesInFlight)`, а слот snapshot считается свободным при `sFrame - usedFrame >= sInFlight`. В коде на `1ec2e166` ни `BeginFrame`, ни `sFrame`, ни `sInFlight` нет: пригодность слота определяется `Native.use_count() == 1` (`src/engine/renderModule/backends/vk/uniformBufferVk.cpp:L57-L81`). Время жизни snapshot теперь связано с токеном кадра через `shared_ptr`, а не с числом кадров.

### 5.9 Pipelined режим и перекрытие CPU

В `App::update` после `renderScene` вызывается `submitAsync` (для OpenGL нет, там отправка происходит позже в `postUpdate`). При включённом `RenderTransformStaging` передаётся колбэк `prepare`, который копирует мировые матрицы для истории (`src/engine/coreModule/core/app.cpp:L288-L306`, `:L66-L100`). Перекрытие доступно только при `supportsCpuReplayOverlap()`: есть `mGpuWaitThread` и backend равен VK или DX12 (`src/engine/renderModule/rendererFrame.cpp:L213-L219`).

```mermaid
sequenceDiagram
    autonumber
    participant A as Поток-владелец
    participant R as RenderThread (replay)
    participant G as mGpuWaitThread
    participant D as Driver (VK / DX12)
    A->>A: seal(): запечатать кадр k
    A->>R: post(воспроизведение запечатанного буфера)
    R->>D: пакеты -> нативная запись -> submit
    A->>A: prepare(): копия матриц для кадра k+1
    A->>R: waitForReplay (join)
    A->>D: presentFrame()
    A->>A: finishFrame(token)
    A->>G: post(presentedFrameWait(token))
    G->>D: ждать fence кадра k
    G-->>D: completed(token)
    A->>A: если ожидающих >= N: ждать самого старого
    A->>D: finishPresent(): следующий слот, begin()
```

`replayWhilePreparing` отделяет запечатанный буфер от executor-а и постит его воспроизведение в render-поток без ожидания, выполняет `prepare()` на потоке-владельце (флаг `mPreparingCpuReplay` запрещает в нём новую отправку и `shutdown`) и только потом присоединяет воспроизведение. Если упали обе стороны, наружу выходит ошибка backend (`src/engine/renderModule/rendererFrame.cpp:L236-L264`). Эта конструкция работает, потому что запись пакетов и воспроизведение разделены (C2.1, §2.2): воспроизведение это единственное место, которое трогает нативный API.

### 5.10 Состояние устройства

**Vulkan.** `checkFrameResult` оборачивает каждый нативный вызов, возвращающий `VkResult`. Любой неуспех взводит `mGpuFailed`. Если результат `VK_ERROR_DEVICE_LOST`, дополнительно взводится `mDeviceLost` и вызывается `reportDeviceFault` (расширение `VK_EXT_device_fault`, до 16 адресов и 16 вендорных записей без аллокации) (`src/engine/renderModule/backends/vk/driverVk.cpp:L1805-L1829`, `:L1764-L1803`). Если неуспех получен в ожидании, исход которого неизвестен (`completionUnknown`), и устройство не потеряно, процесс завершается через `UTILS::CRASH::terminate` (`:L1824-L1826`). Рассуждение: раскрутка стека вызвала бы деструкторы ресурсов, которыми GPU ещё может пользоваться. `requireUsableDevice` перед каждой отправкой бросает сохранённое первое сообщение (`:L1740-L1745`).

**DX12.** `DeviceHealthDx12::fail` сравнивает код с причинами потери устройства (`DEVICE_REMOVED/RESET/HUNG/DRIVER_INTERNAL_ERROR` или `GetDeviceRemovedReason`) и при потере добавляет данные DRED: адрес page-fault и последние breadcrumbs очередей (`src/engine/renderModule/backends/dx12/deviceHealthDx12.cpp:L29-L59`, `:L147-L185`). `waitForFence` ждёт события порциями по 100 мс до дедлайна `FenceTimeoutMs` = 30 с и при необходимости прокачивает оконные сообщения: DXGI может присылать синхронные сообщения во время ожидания (`:L18`, `:L111-L145`; тот же приём в `Renderer::waitOldestPresent`, `src/engine/renderModule/rendererFrame.cpp:L342-L361`). `completedValue` трактует `UINT64_MAX` как потерю устройства (`deviceHealthDx12.cpp:L103-L109`).

**Общий watchdog.** `DriverInterface::watchGpuWait` взводит поточно-локальный сторожевой поток на 30 с вокруг нативного ожидания, которое нельзя прервать (`vkDeviceWaitIdle`, ожидание present у frame generation). По истечении срока он вызывает `UTILS::CRASH::terminate` (`src/engine/renderModule/backends/interface/driverInterface.cpp:L14-L53`, `:L273-L287`; использование: `src/engine/renderModule/backends/vk/driverVk.cpp:L1844`).

**Завершение работы.** `Renderer::shutdown` пытается дождаться последнего токена и `retireFrames(true)` только если `!hasGpuFailure()`, иначе пропускает дренаж, чтобы не ждать токены, которые никогда не завершатся (`src/engine/renderModule/rendererFrame.cpp:L404-L453`). `drainForShutdown` у Vulkan ждёт frame generation и `waitDeviceIdle`, публикует `lastSubmitted` и при неудаче вне потери устройства аварийно завершает процесс (`src/engine/renderModule/backends/vk/driverVk.cpp:L1856-L1875`); DX12 сигналит и ждёт отдельные shutdown-fence для графической и compute-очередей (`src/engine/renderModule/backends/dx12/driverDx12.cpp:L1723-L1754`).

## 6. Стоимость

- **Вне `PIPELINED`.** Один блокирующий вызов на кадр (`vkWaitForFences`, `WaitForSingleObject` или `glFinish`). \(P = c + g\), загрузка GPU при \(c \approx g\) не превышает 50%.
- **`PIPELINED`.** \(P \to \max(c,g)\) (§3.1), но память растёт линейно по \(N\). Примеры из кода: transient-область shader-visible кучи DX12 равна 65536 дескрипторам **на слот** (`src/engine/renderModule/backends/dx12/driverDx12.h:L327`, размер кучи - `src/engine/renderModule/backends/dx12/driverDx12.cpp:L617-L622`), число изображений swapchain \(N+1\), по аллокатору команд и sampler-куче на слот, по набору дескрипторов Vulkan на `Frame`. Дополнительный поток ожидания стоит один поток ОС и контекстные переключения на каждый кадр.
- **Что измеряется.** Профайлерные зоны `Wait for Present GPU Completion`, `Vulkan Wait for GPU Fence`, `DX12 Wait for GPU Fence`, `Wait for Frame Retirement`, `Wait for Present Ticket`, `Replay Sealed Render Frame`, `Prepare Frame CPU State` и счётчики `Render Frame ID` / `Submitted Render Frame ID` (`src/engine/renderModule/rendererFrame.cpp:L116-L202`, `src/engine/renderModule/backends/dx12/deviceHealthDx12.cpp:L111-L145`, `src/engine/renderModule/backends/vk/driverVk.cpp:L1723-L1731`). Из зон видно, где CPU ждёт GPU: суммарное время в `Wait for ...` это \(P - c\) в режиме с блокировкой.

## 7. Альтернативы и современная практика

!!! abstract "Теория"
    **Явное управление задержкой.** Современные API позволяют ждать не только завершения GPU, но и показа кадра. В DXGI это `DXGI_SWAP_CHAIN_FLAG_FRAME_LATENCY_WAITABLE_OBJECT` и `IDXGISwapChain2::SetMaximumFrameLatency`, в Vulkan расширение `VK_KHR_present_wait`. В IkigaiEngine ни то, ни другое не используется (поиск по `backends` пуст), ограничение кадров реализовано собственным \(N\)-слотовым механизмом. Отдельный класс решений это SDK низкой задержки: Streamline PCL, NVIDIA Reflex, AMD Anti-Lag. Движок помещает маркеры PCL вокруг `Present` (`src/engine/renderModule/backends/vk/driverVk.cpp:L3184-L3217`) и вызывает `latencySubmitEnd` (`:L3176`), то есть место для интеграции с ними уже есть.

!!! abstract "Теория"
    **Один fence на очередь вместо fence на кадр.** Распространённая схема из учебника Vulkan Tutorial (Alexander Overvoorde, глава «Frames in flight») держит \(N\) наборов {command buffer, fence, semaphores}. Альтернатива из практики D3D12 и timeline semaphore в Vulkan: единый монотонный счётчик на очередь, а слот \(k \bmod N\) ждёт «счётчик \(\ge\) значение слота». DX12-бэкенд движка именно так и устроен (`mFence` + `FenceValue`), Vulkan-бэкенд использует per-image fence, а timeline semaphore применяет только для связи очередей.

Компромисс выбора \(N\) (рекомендация для учебного движка, не догма): \(N = 2\) даёт полную пропускную способность (§3.1) при минимальной цене в памяти и задержке. \(N = 3\) оправдан, когда \(c\) или \(g\) сильно колеблются от кадра к кадру или когда есть async compute. Значения 4 и выше в движке допустимы, но по §3.2 только увеличивают задержку.

## 8. Упражнения

1. **Модель кадров (бумага).** Для \(c = 6\) мс, \(g = 8\) мс и \(c = 12\) мс, \(g = 8\) мс вычислите по §3.1 и §3.2 \(P\) и \(W\) при \(N = 1, 2, 3\). Какой \(N\) вы выберете для каждого случая и почему? В каком из случаев третий кадр в полёте вообще не накапливается в очереди?
2. **Трассировка токенов (бумага).** Для `PIPELINED`, \(N = 2\), Vulkan, выпишите последовательность вызовов `submitted()`, `completed()`, `isComplete()` на трёх последовательных кадрах, если GPU опаздывает на кадр. Покажите, какой вызов `waitForCompletion` блокирует основной поток и в какой функции (`nextFrame` или `Renderer::waitOldestPresent`).
3. **Эксперимент (без правки движка).** Запустите любую сцену на Vulkan или DX12 с `--render-executor pipelined` и без него. По профайлеру найдите зоны `Wait for ...` и сравните суммарное время ожидания CPU в кадре. Совпадает ли оно с \(P - c\) из §6? Отдельно запишите разницу в частоте кадров и наблюдаемой задержке ввода.
4. **Тест на токены (в `testModule/`).** `GpuCompletionSource` не зависит от графических API (`src/engine/renderModule/frame/gpuCompletion.h`). Напишите отдельный unit-тест по образцу `testModule/unit/renderGraph/main.cpp` (подключается через `ikigai_add_module_test` в `testModule/CMakeLists.txt`): проверьте, что `isComplete` для токена чужого домена бросает исключение, что `completed` монотонен при вызовах в обратном порядке и что токен со значением больше `lastSubmitted()` отвергается (`validate`). Вынесите тест отдельной задачей, как требуют правила проекта, и не изменяйте код движка.

## См. также

- Страницы движка: [архитектура рендера](../../engine/rendering/architecture.md) (разделы 5 и 6), [RHI](../../engine/rendering/rhi.md), [Vulkan](../../engine/rendering/backend-vulkan.md), [DX12](../../engine/rendering/backend-dx12.md), [OpenGL](../../engine/rendering/backend-opengl.md), [Metal](../../engine/rendering/backend-metal.md), [жизненный цикл приложения](../../engine/core/app-lifecycle.md).
- Соседние уроки: [C2.1 Конвейер GPU](gpu-pipeline.md), [C2.3 Барьеры](barriers.md), [C2.4 Дескрипторы и bindless](descriptors-bindless.md), [C2.6 Render graph](render-graph.md).
