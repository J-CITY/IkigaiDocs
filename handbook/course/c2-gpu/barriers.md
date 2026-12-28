---
title: "C2.3 Барьеры и состояния ресурсов"
description: "Hazards RAW/WAR/WAW, execution и memory dependency, image layouts и маски stage/access в Vulkan, resource states и UAV-барьеры в DX12, aliasing, отслеживание состояний в IkigaiEngine и точные барьеры из render graph против запасного ALL_COMMANDS"
verified_at: 1ec2e166
---

# C2.3 Барьеры и состояния ресурсов

В [C2.1](gpu-pipeline.md) мы видели, что GPU исполняет команды асинхронно, а в [C2.2](frames-in-flight.md) научились ждать завершения целого кадра. Но внутри одного кадра десятки проходов пишут и читают одни и те же текстуры и буферы, и GPU вправе исполнять их перекрываясь. Барьер это инструкция GPU: «подожди и сделай записанные данные видимыми». Справочные описания: [Vulkan](../../engine/rendering/backend-vulkan.md) (раздел 10), [DX12](../../engine/rendering/backend-dx12.md) (раздел 8), [render graph](../../engine/rendering/render-graph.md). Факты перепроверены на коммите `1ec2e166`.

Предпосылки: C2.1 (стадии конвейера), C2.2 (порядок отправки и завершения).

## 1. Задача

**В общем случае.** Без барьеров два прохода, из которых один пишет текстуру, а второй её читает, могут исполняться одновременно или в обратном порядке, а кэши GPU не обязаны сбросить запись до того, как читатель обратится к памяти. Результат: мерцание, устаревшие данные, в худшем случае зависание. Слишком осторожные барьеры, наоборот, превращают GPU в последовательную машину.

**В IkigaiEngine.** Рендерер написан в стиле state machine (C2.1) и не знает про барьеры: код `GameRenderer` вызывает `setTexture / draw / dispatch`. Поэтому барьеры вставляются двумя независимыми механизмами. Первый ленивый: драйвер отслеживает состояние каждого ресурса и переходит в нужное при использовании. Второй точный: render graph заранее вычисляет, где какой ресурс записан и прочитан, и драйверу приходят готовые барьеры. Второй механизм работает только на Vulkan и DX12, и на «неопознанных» случаях откатывается к грубому барьеру.

## 2. Базовые понятия

### 2.1 Hazards

Два обращения к одной памяти образуют **hazard**, если хотя бы одно из них запись и между ними нет упорядочивания.

| Тип | Порядок | Что ломается |
|---|---|---|
| RAW (read after write) | сначала запись, потом чтение | читатель видит старое значение |
| WAR (write after read) | сначала чтение, потом запись | читатель видит новое значение, хотя должен старое |
| WAW (write after write) | две записи подряд | выживает не та запись |

Read-after-read hazard не образует: чтения не конфликтуют.

!!! abstract "Теория"
    Классификация RAW/WAR/WAW пришла из теории конвейеров процессоров: John L. Hennessy, David A. Patterson, «Computer Architecture: A Quantitative Approach», приложение C («Pipelining: Basic and Intermediate Concepts»), раздел о data hazards. В GPU те же понятия применяются к стадиям конвейера и кэшам.

### 2.2 Execution dependency и memory dependency

Вторая половина барьера менее очевидна. Чтобы читатель увидел запись, нужно:

1. **Execution dependency**: читающая стадия начинается после того, как закончилась пишущая.
2. **Availability**: запись сброшена из кэша источника в общий уровень памяти.
3. **Visibility**: кэш потребителя сделан недействительным, чтобы он перечитал память.

В Vulkan пункты 2 и 3 задаются масками доступа (`srcAccessMask`, `dstAccessMask`), а пункт 1 масками стадий (`srcStageMask`, `dstStageMask`). В D3D12 всё это скрыто за парой «состояние до, состояние после».

!!! abstract "Теория"
    Формальная модель (синхронизационные области, availability и visibility operations) изложена в спецификации Vulkan, глава «Synchronization and Cache Control». Популярные разборы: Tobias Hector, «Understanding Vulkan Synchronization», Khronos Blog, и его же «Synchronization Examples» в репозитории Vulkan-Docs (Khronos); Hans-Kristian Arntzen, «Yet another blog explaining Vulkan synchronization», themaister.net, 2019. Точные даты постов Hector здесь не проверялись.

### 2.3 Vulkan: layouts, stage и access

**Image layout** описывает, как образ размещён в памяти для конкретного вида доступа (`COLOR_ATTACHMENT_OPTIMAL`, `SHADER_READ_ONLY_OPTIMAL`, `TRANSFER_DST_OPTIMAL`, `PRESENT_SRC_KHR`, `GENERAL`). Переход между layouts выполняется самим барьером. `GENERAL` допустим для любого доступа, но не позволяет драйверу выбрать специализированное размещение (например, сжатую глубину).

**Synchronization2** (`VK_KHR_synchronization2`, ядро 1.3) заменяет `vkCmdPipelineBarrier` на `vkCmdPipelineBarrier2` с масками стадий и доступа внутри каждого барьера и 64-битными флагами. Движок использует обе формы: ручные переходы layout написаны через устаревшую форму, барьеры render graph через `pipelineBarrier2`.

### 2.4 DX12: resource states

D3D12 не имеет масок стадий для барьеров состояний. У каждого ресурса (точнее, подресурса) есть **состояние** (`COMMON`, `RENDER_TARGET`, `DEPTH_WRITE`, `UNORDERED_ACCESS`, `ALL_SHADER_RESOURCE`, `COPY_DEST`, `INDIRECT_ARGUMENT` и т. д.), а **transition barrier** переводит его из одного в другое. Отдельно существуют:

- **UAV barrier**: порядок записей/чтений через unordered access без смены состояния (`UNORDERED_ACCESS -> UNORDERED_ACCESS`). Передаётся ресурс или `nullptr` (все).
- **Aliasing barrier**: смена владельца общей памяти между ресурсами.
- **Split barrier** (`BEGIN_ONLY` / `END_ONLY`): разнесение начала и конца перехода. Движок их не использует.

Состояний в используемом коде встречается 15 разных; чаще всего `COMMON`, `UNORDERED_ACCESS`, `COPY_DEST`, `NON_PIXEL_SHADER_RESOURCE` (подсчёт по `src/engine/renderModule/backends/dx12/*.cpp`, `*.h`).

!!! abstract "Теория"
    Microsoft Learn, «Using Resource Barriers to Synchronize Resource States in Direct3D 12». В пакете Agility SDK появились Enhanced Barriers (`D3D12_BARRIER_LAYOUT`, маски sync/access, как в Vulkan); движок их не использует: в отладочной сборке он даже включает `SetForceLegacyBarrierValidation(true)` (`src/engine/renderModule/backends/dx12/driverDx12.cpp:L447-L451`), а вендорный `d3dx12.h` содержит их определения.

### 2.5 Aliasing

Два транзиентных ресурса, которые не живут одновременно, могут делить одну память (экономия видеопамяти). Перед первым использованием второго нужен барьер: содержимое памяти считается неопределённым, старый владелец «деактивируется».

### 2.6 Metal и OpenGL

Metal по умолчанию отслеживает hazards самостоятельно. Движок явно просит режим `MTLResourceHazardTrackingModeTracked` для своих буферов (`src/engine/renderModule/backends/metal/bufferMetal.mm:L66`, `src/engine/renderModule/backends/metal/gpuDrivenMetal.mm:L281`, `:L301`, `:L501`), барьерных хуков в Metal-драйвере нет. OpenGL требует `glMemoryBarrier` только после записи через image и SSBO: `dispatch` вызывает его безусловно (`src/engine/renderModule/backends/gl/driverGl.cpp:L411-L421`).

## 3. Математика

### 3.1 Когда нужен барьер

Пусть доступ \(a\) описан тройкой \((r, k, s)\): ресурс \(r\), вид \(k \in \{R, W\}\), стадия \(s\). Между доступами \(a_1 \prec a_2\) (в порядке записи команд) барьер нужен тогда и только тогда, когда

\[
r_1 = r_2 \;\wedge\; (k_1 = W \,\vee\, k_2 = W)
\]

плюс случай смены layout или состояния даже при двух чтениях (читатель в другом layout, см. §2.3). Первое условие даёт ровно три hazard из §2.1; чтение после чтения исключено. Именно эта формула лежит в `Compile` render graph (§5.2): барьер выдаётся при `IsWrite(previous) || pair.Write`.

### 3.2 Сколько барьеров

Для ресурса, к которому за кадр обращаются \(m\) проходов, число барьеров не больше \(m-1\) (по одному между соседними обращениями) и ровно столько же, если каждая пара соседей содержит запись. Для текстуры с \(M\) мипами и \(L\) слоями Vulkan-путь `applyImageBarrier` порождает по одному `VkImageMemoryBarrier2` на каждую пару (мип, слой) в одном вызове `pipelineBarrier2`, то есть

\[
B_{\text{image}} = m_b \cdot \ell_b ,
\]

где \(m_b \le M\), \(\ell_b \le L\) размер затрагиваемого диапазона. Для куба (6 слоёв) с 10 мипами полный диапазон это 60 структур в одном вызове. Это не 60 синхронизаций GPU, но и не бесплатно: драйвер обрабатывает каждую.

### 3.3 Время кадра с барьерами

Пусть проходы \(i = 1..n\) занимают \(t_i\) времени GPU, а граф зависимостей (ребро при hazard) это DAG \(G\). Если между каждой парой соседних проходов стоит полный барьер, исполнение строго последовательно:

\[
T_{\text{full}} = \sum_{i=1}^{n} t_i .
\]

Если барьеры точные, независимые проходы могут перекрываться, и время ограничено критическим путём \(\ell(G)\) (длиннейшая цепочка зависимостей по весам \(t_i\)):

\[
T_{\text{exact}} \;\ge\; \ell(G) = \max_{\text{путь } \pi}\sum_{i\in\pi} t_i, \qquad \ell(G) \le T_{\text{full}} .
\]

Выигрыш \(T_{\text{full}} - T_{\text{exact}}\) реален, только если проходы не занимают GPU целиком: перекрытие двух проходов, каждый из которых насытил все SM, ничего не даст. Поэтому точные барьеры дают сильный эффект на мелких compute-проходах и слабый на тяжёлых графических.

### 3.4 Инвариант отслеживания

Драйвер хранит \(\hat s(r)\), предполагаемое состояние ресурса, и обновляет его при записи барьера. Отслеживание корректно, если на каждом шаге выполняется инвариант: **\(\hat s(r)\) равно фактическому состоянию \(r\) в точке исполнения, соответствующей текущей точке записи.** Это верно, пока команды записываются и исполняются в одном порядке на одной очереди. Инвариант ломается, если (а) кадр записывается нелинейно (несколько command buffer, исполняемых в другом порядке), (б) ресурс используется на двух очередях (async compute), (в) состояние ресурса меняется вне записи (например, driver «сам» переводит образ в `PRESENT`). Движок обрабатывает (б) явными точками слияния очередей (`joinGraphCompute`, C2.2) и передачей владения `srcQueueFamilyIndex / dstQueueFamilyIndex` (`src/engine/renderModule/backends/vk/driverVk.cpp:L1085-L1159`, по [Vulkan](../../engine/rendering/backend-vulkan.md)).

## 4. Алгоритм по шагам

### 4.1 Ленивый переход при использовании

```text
use(res, wantedState):
  old = tracked[res][subresource]
  if old == wantedState and not needsOrdering(old):   // read -> same read: ничего
      return
  emit barrier(res, subresource, old -> wantedState,
               src = stages/accesses(old), dst = stages/accesses(wantedState))
  tracked[res][subresource] = wantedState
```

### 4.2 Вывод барьеров из графа проходов

```text
for pass in schedule:                       // порядок исполнения после топологической сортировки
  for (res, access) in pass.uses:
      prev = last[res]
      if prev is write or access is write:  // RAW, WAW или WAR
          emit Barrier{res, before = prev, after = access}
      last[res] = (pass, access)
```

Для буферов хранятся ещё и все ожидающие читатели: запись обязана дождаться каждого из них (WAR для всех читателей), а читатель обязан видеть последнего писателя.

### 4.3 Выбор между точным и запасным барьером

```text
for barrier in pass.barriers:
  if resource is image and producer, consumer both on graphics queue:
      t = ResolveImageTransition(...)       // знает ли адаптер все детали?
      if t: emit exact image barrier; continue
  if resource is storage buffer and both accesses classified:
      emit exact buffer barrier; continue
  conservative = true                       // ALL_COMMANDS (VK) / UAV(nullptr) (DX12)
```

## 5. Как это сделано в IkigaiEngine

### 5.1 Уровень 1: ленивое отслеживание состояния

**Vulkan.** Каждая `TextureVk` хранит layout **для каждой пары (мип, слой)**: `std::vector<vk::ImageLayout> mLayouts` (`src/engine/renderModule/backends/vk/textureVk.h:L69`, индекс `mip * arrayLayerCount + layer` в `src/engine/renderModule/backends/vk/textureVk.cpp:L808-L814`). Переход выполняет `setState` (`:L844-L850`):

```cpp
void IKIGAI::RENDER::TextureVk::setState(const vk::raii::CommandBuffer& cmdbuf, vk::ImageLayout state, uint32_t mip, uint32_t layer) {
	auto& oldState = mLayouts[layoutIndex(mip, layer)];
	if (oldState != state) {
		UtilityVk::SetImageMemoryBarrier(cmdbuf, mImagePtr, layoutAspects(), oldState, state, mip, 1, layer, 1);
		oldState = state;
	}
}
```

Барьер строит `UtilityVk::SetImageMemoryBarrier`: два `switch` по паре (старый, новый layout) выбирают стадии и маски доступа, затем вызывается устаревший `cmdbuf.pipelineBarrier` (`src/engine/renderModule/backends/vk/helpers.cpp:L176-L306`). Например, для старого `GENERAL` источник это `ALL_COMMANDS` с `eMemoryWrite`, для нового `ColorAttachmentOptimal` получатель `ColorAttachmentOutput` с чтением и записью цвета (`:L197-L200`, `:L248-L251`). Тот же код выбирает самые узкие стадии для глубины (`eEarlyFragmentTests | eLateFragmentTests`, `:L181-L182`).

!!! warning "Поправка к странице Vulkan"
    Раздел 10 страницы [Vulkan](../../engine/rendering/backend-vulkan.md) утверждает, что `TextureVk::mCurrentState` хранит последний `VkImageLayout`. На `1ec2e166` поля `mCurrentState` у текстуры нет: есть вектор `mLayouts` по подресурсам и методы `state(mip, layer)`, `isInState`, `setState(...)` (`src/engine/renderModule/backends/vk/textureVk.cpp:L816-L823`).

**Почему это не вырождается в `GENERAL` везде.** Цветовые цели и сэмплируемые образы переводятся в `GENERAL` (`beginRenderPass`: `src/engine/renderModule/backends/vk/driverVk.cpp:L2170-L2190`, `PushDescriptorTexture`: `:L2292-L2300`), но **глубина** вложения использует `DepthStencilAttachmentOptimal` (`:L2191-L2201`). Стало быть, при чтении глубины как текстуры образ переходит `DepthStencilAttachmentOptimal -> GENERAL`, а при следующем рендере назад. Страница Vulkan говорит «все образы в `GENERAL`», что для глубины неверно.

Кроме layout есть «глобальное» состояние памяти: `EnsureMemoryState(stage)` хранит `mCurrentMemoryStage` и при смене стадии вставляет глобальный барьер (`src/engine/renderModule/backends/vk/driverVk.cpp:L2264-L2273`). Он вызывается перед графическим состоянием (`:L1683`, стадия `eAllGraphics`), перед compute (`:L3071`, `eComputeShader`, комментарий: «Orders earlier graphics/transfer work (including indirect-argument reads) before compute writes») и перед передачей (`src/engine/renderModule/backends/vk/bufferUploadVk.cpp:L37`). Маски источника в `SetMemoryBarrier` фиксированы: `eMemoryWrite -> eMemoryWrite | eMemoryRead` (`src/engine/renderModule/backends/vk/helpers.cpp:L162-L173`). Это упорядочивает переходы между классами работ, но не различает буферы.

**DX12.** Состояние хранит `TextureDx12`: общее `mUniformState` и, если подресурсы разошлись, вектор `mSubresourceStates` (`src/engine/renderModule/backends/dx12/textureDx12.h:L66-L67`). `setState` для всего ресурса (`src/engine/renderModule/backends/dx12/textureDx12.cpp:L382-L403`):

```cpp
void TextureDx12::setState(ID3D12GraphicsCommandList* cmdList, D3D12_RESOURCE_STATES state) {
	const auto firstState = mSubresourceStates.empty() ? mUniformState : mSubresourceStates.front();
	if (std::ranges::all_of(mSubresourceStates, [firstState](auto previous) { return previous == firstState; })) {
		DirectX::TransitionResource(cmdList, mResource.Get(), firstState, state);
	}
	else {
		// ALL_SUBRESOURCES requires a single matching before-state. Walk the tracked states when they can differ.
		std::vector<D3D12_RESOURCE_BARRIER> barriers;
		barriers.reserve(mSubresourceStates.size());
		for (UINT subresource = 0; subresource < mSubresourceStates.size(); ++subresource) {
```

Комментарий в коде объясняет, зачем нужна двухуровневая схема: барьер `ALL_SUBRESOURCES` требует единого состояния «до», поэтому при расхождении нужно перебирать подресурсы. Страница [DX12](../../engine/rendering/backend-dx12.md) говорит о `mCurrentState`; на `1ec2e166` этого поля у `TextureDx12` нет (то же исправление). Состояния применяются прямо перед использованием: `setSampledState` для сэмплера и `setSubresourceState(..., UNORDERED_ACCESS)` для storage image внутри `applyState` (`src/engine/renderModule/backends/dx12/driverDx12.cpp:L2377`, `:L2396`), `RENDER_TARGET` и `DEPTH_WRITE` в `clear` (`:L918`, `:L931`), `PRESENT` в `end()` (`:L1422`).

### 5.2 Уровень 2: барьеры из графа проходов

`Compile` обходит расписание и для каждого ресурса прохода применяет правило §3.1. Для обычных ресурсов (`src/engine/renderModule/renderGraph/renderGraphCompiler.cpp:L205-L208`):

```cpp
			else if ((previous && (IsWrite(previous->Mode) || pair.Write)) || (!previous && resources[resource].Imported)) {
				scheduled.Barriers.push_back(
					{ resource, IsStorage(current->Mode) || (previous && IsStorage(previous->Mode)), previous, current->Mode });
			}
```

Условие `IsWrite(previous) || pair.Write` это ровно «был писателем» (RAW и WAW) или «будет писателем» (WAR). Поле `Uav` истинно, если хотя бы с одной стороны доступ через storage. Для импортированного ресурса без предыдущего доступа барьер тоже выдаётся (состояние извне неизвестно). Для storage-буферов компилятор ведёт писателя и список читателей (`:L183-L204`):

```cpp
				if (pair.Write) {
					for (const auto& reader : readers) {
						add(reader);
					}
					readers.clear();
					writer = Barrier::SourceAccess { id, current->Mode };
				}
				else {
					readers.push_back({ id, current->Mode });
				}
```

То есть писатель ждёт каждого читателя предыдущей версии (WAR), читатель видит последнего писателя (RAW). Типы доступа перечислены в `GRAPH::Access` (`src/engine/renderModule/renderGraph/renderGraphCompiler.h:L13`); `IsWrite` истинно для `STORAGE_WRITE`, `ATTACHMENT_WRITE`, `TRANSFER_WRITE` (`renderGraphCompiler.cpp:L32-L34`). Юнит-тест `render_graph_compiler` проверяет базовый случай «запись цели, затем сэмплирование» (`testModule/unit/renderGraph/main.cpp:L25-L29`).

**Адаптер.** `resolveGraphBarriers` пытается превратить абстрактный барьер в точный (`src/engine/renderModule/renderGraph/pipelineGraphAdapter.cpp:L452-L514`). Точный образ-барьер допустим, только если производитель и потребитель на графической очереди, ресурс это обычная 2D-текстура без истории, и барьер относится к одному из распознанных случаев: запись глубины -> сэмплирование, запись storage -> чтение storage в цепочке мипов, запись storage-цепочки -> сэмплирование (`:L126-L179`). Любой иной случай, а также если у ресурса не один читатель (`HasSoleReader`), остаётся консервативным: выставляется `Conservative = true` и `Uav` (`:L505-L506`). Комментарий адаптера: «The compiler does not yet track visibility separately for each reader» (`:L151-L153`). Для буферов классифицируются связки compute/graphics read/write, transfer и indirect (`:L95-L125`).

**Применение.** В цикле расписания `GameRenderer` кладёт в поток команд лямбды (`src/engine/renderModule/gameRenderer.cpp:L1495-L1507`):

```cpp
		const auto& barriers = mRenderPipeline->mGraphBarriers[pass.Id];
		if (barriers.Conservative || !barriers.Buffers.empty()) {
			mContext.render->execute([presentationDriver, conservative = barriers.Conservative, uav = barriers.Uav, buffers = barriers.Buffers] {
				if (conservative) {
					presentationDriver->renderGraphBarrier(uav);
				}
				for (const auto& buffer : buffers) {
					presentationDriver->renderGraphBufferBarrier(buffer.Buffer, buffer.Transition);
				}
			});
		}
		for (const auto& image : barriers.Images) {
			// Resolve the current allocation when recording, so resize and delayed replay use the right texture.
```

Если у прохода барьеры полностью покрыты графом (`ComputeBarriersCovered`), compute-стадия вызывает `dispatchGraphGroups` вместо `dispatch`, то есть отключает автоматические post-dispatch барьеры драйвера (`src/engine/renderModule/renderGraph/computeStage.cpp:L719-L730`, условие - `pipelineGraphAdapter.cpp:L478-L484`). Без этого DX12 после каждого `dispatch` ставит UAV-барьеры на все привязанные ресурсы (`finishComputeDispatch`, `src/engine/renderModule/backends/dx12/driverDx12.cpp:L1083-L1121`), а при непроверенных привязках и вовсе глобальный `UAV(nullptr)`.

### 5.3 Точные барьеры Vulkan

`renderGraphImageBarrier` строит `ImageMemoryBarrier2` по таблице «до / после» (`src/engine/renderModule/backends/vk/driverVk.cpp:L3109-L3145`): источник `DepthAttachmentWrite` даёт стадии `EarlyFragmentTests | LateFragmentTests` и доступ `DepthStencilAttachmentWrite`, `StorageWrite` даёт `ComputeShader` и `ShaderStorageWrite`; получатель `StorageRead` даёт `ComputeShader` и `ShaderStorageRead`, `ComputeSampledRead` даёт `ComputeShader` и `ShaderSampledRead`, `GraphicsSampledRead` даёт `AllGraphics` и `ShaderSampledRead`. Новый layout всегда `GENERAL`. Применяет барьер `TextureVk::applyImageBarrier`: проверяет диапазон, строит по барьеру на каждую пару (мип, слой) (§3.2), подставляя фактический старый layout, и обновляет `mLayouts` (`src/engine/renderModule/backends/vk/textureVk.cpp:L852-L887`):

```cpp
	for (auto mip = range.baseMipLevel; mip < mipEnd; ++mip) {
		for (auto layer = range.baseArrayLayer; layer < layerEnd; ++layer) {
			// Equal layouts still need the dependency. Packed depth/stencil uses the native aspect mask.
			barriers.push_back(barrier.setOldLayout(state(mip, layer)).setSubresourceRange(vk::ImageSubresourceRange(aspects, mip, 1, layer, 1)));
		}
	}
	cmdbuf.pipelineBarrier2(vk::DependencyInfo().setImageMemoryBarriers(barriers));
```

Комментарий важен: даже когда layout не меняется, барьер нужен ради execution и memory dependency. Буферный барьер использует таблицу доступов `GraphBufferAccess` -> (стадия, доступ) и `BufferMemoryBarrier2` на весь буфер (`src/engine/renderModule/backends/vk/gpuDrivenVk.cpp:L334-L375`). Запасной `renderGraphBarrier` это глобальный `ALL_COMMANDS -> ALL_COMMANDS` с завершением рендер-пасса (`driverVk.cpp:L3104-L3107`). Глубина, перешедшая в `GENERAL` через такой барьер, при следующей отрисовке вернётся в `DepthStencilAttachmentOptimal` через ленивый `setState` (§5.1): два механизма работают на одном и том же `mLayouts`.

### 5.4 Точные барьеры DX12

`renderGraphImageBarrier` не знает стадий, он переводит образ в состояние назначения (`src/engine/renderModule/backends/dx12/driverDx12.cpp:L1141-L1156`): `StorageRead` даёт `UNORDERED_ACCESS`, оба сэмплирования `ALL_SHADER_RESOURCE`. Параметр `orderUavWrites` включается только для пары StorageWrite -> StorageRead: тогда `setPlaneZeroState` добавляет UAV-барьер на ресурс, потому что при совпадении состояний («UAV -> UAV») transition не выпускается, а порядок записей надо обеспечить (`src/engine/renderModule/backends/dx12/textureDx12.cpp:L415-L450`). Буферный барьер переводит буфер в `INDIRECT_ARGUMENT` или `COPY_*`, а для остальных случаев выпускает `UAV` (`src/engine/renderModule/backends/dx12/gpuDrivenDx12.cpp:L348-L363`). Запасной барьер `renderGraphBarrier(uav)` в DX12 при `uav = false` не делает **ничего**, при `true` выпускает `UAV(nullptr)` (`driverDx12.cpp:L1134-L1139`): переходы состояний и так выполнены лениво (§5.1), а глобально нужен только порядок UAV.

!!! info "Вывод"
    Один и тот же результат адаптера означает разное. В Vulkan «консервативный» путь это самый тяжёлый барьер в API (`ALL_COMMANDS`), в DX12 это чаще пустая операция. Поэтому один и тот же `Conservative = true` стоит очень по-разному на двух backend, а число точных барьеров не сравнивается между ними напрямую.

### 5.5 Aliasing

В Vulkan `activateAliasedRenderTarget` ставит глобальный барьер через `renderGraphBarrier(false)` и вызывает `TextureVk::resetAliasedState`: барьер `UNDEFINED -> GENERAL`, все `mLayouts` становятся `GENERAL`, флаг `mDiscardAliasContents` заставляет следующий `loadOp` быть `eDontCare` (`src/engine/renderModule/backends/vk/driverVk.cpp:L3147-L3152`, `src/engine/renderModule/backends/vk/textureVk.cpp:L828-L842`, `:L2182` в `beginRenderPass`). В DX12 это `CD3DX12_RESOURCE_BARRIER::Aliasing(nullptr, resource)`; в комментарии кода: «Native transition states persist» (`driverDx12.cpp:L1158-L1163`). Запуск активации решает расписание: список `mAliasActivations` применяется перед проходом (`gameRenderer.cpp:L1488-L1494`).

### 5.6 Сводка

| Аспект | Vulkan | DX12 | Metal / GL |
|---|---|---|---|
| Единица состояния | layout на (мип, слой) | `mUniformState` + `mSubresourceStates` | нет (Metal tracked, GL `glMemoryBarrier` после dispatch) |
| Ленивые переходы | `setState` по layout | `setState`, `setSubresourceState` | нет |
| Точный барьер графа (изображение) | `ImageMemoryBarrier2`, stage+access, всегда в `GENERAL` | transition в `UAV` / `ALL_SHADER_RESOURCE` (+UAV) | хуки бросают `logic_error`, граф запрещён |
| Точный барьер графа (буфер) | `BufferMemoryBarrier2` | transition или UAV | то же |
| Запасной | `ALL_COMMANDS -> ALL_COMMANDS` | `UAV(nullptr)` или ничего | то же |
| Aliasing | глобальный барьер + `UNDEFINED -> GENERAL` | `Aliasing` barrier | нет |

Хуки по умолчанию бросают `std::logic_error` (`src/engine/renderModule/backends/interface/driverInterface.cpp:L215-L233`), а явный граф на GL и Metal запрещён уже при компиляции (`src/engine/renderModule/renderGraph/pipelineGraphAdapter.cpp:L200-L203`).

## 6. Стоимость

- **CPU.** Отслеживание состояния \(O(1)\) на ресурс при совпадении состояния; `setState` для всех подресурсов \(O(M L)\). `applyImageBarrier` \(O(m_b \ell_b)\) на барьер (§3.2). Адаптер выполняется один раз при построении плана, а не в кадре (`resolveGraphBarriers`), однако на каждый вызов печатает строку `GRAPH_IMAGE_BARRIERS` в `std::cout` (`pipelineGraphAdapter.cpp:L508-L511`).
- **GPU.** Полный барьер сливает конвейер: пока выполнение не прошло все стадии, следующие команды не стартуют. Цена на барьер примерно равна длине хвоста недоисполненной работы (§3.3). В Vulkan барьер `ALL_COMMANDS` ещё и сбрасывает/инвалидирует все кэши. В pipelined-режиме `begin()` записывает такой барьер в начало каждого кадра (`driverVk.cpp:L966-L969`).
- **Расход памяти.** `GENERAL` вместо специализированных layouts может отключить на части GPU сжатие и оптимальный тайлинг. Это общее наблюдение из спецификации, на железе движка не измерялось.
- **Чего движок не измеряет.** Числа барьеров и стоимости на кадр профайлер не выводит, кроме текстовой строки адаптера. Для оценки используйте отладочные слои (`eSynchronizationValidation` в Vulkan, `src/engine/renderModule/backends/vk/driverVk.cpp:L470`) и внешние профайлеры.

## 7. Альтернативы и современная практика

!!! abstract "Теория"
    **Render graph как источник барьеров.** Идея вычислять барьеры из декларации использования ресурсов описана в Yuriy O'Donnell, «FrameGraph: Extensible Rendering Architecture in Frostbite», GDC 2017. Граф знает всех читателей и писателей, поэтому может объединять барьеры, выбирать самые узкие стадии и разносить начало и конец перехода (split barrier). IkigaiEngine реализует часть этой идеи: граф выдаёт барьеры, но распознаёт только несколько классов изображений (§5.2) и не объединяет их.

!!! abstract "Теория"
    **Enhanced Barriers.** Microsoft добавила в D3D12 (Agility SDK) модель барьеров, близкую к Vulkan: отдельные layouts, маски синхронизации и доступа, без привязки к `COMMON`-промоушену. Она позволяет избавиться от «пессимизма» legacy-состояний. Движок остаётся на legacy-барьерах (§2.4).

!!! abstract "Теория"
    **Один layout против оптимальных.** Практика ряда движков: `GENERAL` только для storage-образов, для остальных узкие layouts, потому что сжатие глубины и цвета на некоторых GPU зависит от layout. Рекомендация для учебного движка (мнение автора, не догма): сначала измерить, затем возвращать `ShaderReadOnlyOptimal` на цепочке «записал цель -> прочитал сэмплером», где граф уже знает единственного читателя.

Основное архитектурное решение движка, прятать барьеры за state machine и одновременно иметь точный путь для графа, это переходная форма. Её цена в двойной бухгалтерии: ленивый `setState` и граф должны согласованно менять `mLayouts`; несогласованность проявляется как неверный `oldLayout` в барьере, которую ловят валидационные слои.

## 8. Упражнения

1. **Классификация hazards (бумага).** Для последовательности доступов к одному буферу `W1(compute), R2(compute), R3(graphics), W4(compute), W5(compute)` выпишите все пары, требующие барьера, и их тип (RAW / WAR / WAW). Сверьтесь с кодом `Compile` (§5.2): сколько барьеров выпустит ветка для storage-буфера на проходе W4? (Подсказка: писатель ждёт каждого читателя и предыдущего писателя.)
2. **Тест компилятора (в `testModule/`).** Добавьте в отдельную задачу кейсы по образцу `testModule/unit/renderGraph/main.cpp:L14-L30`: два читателя одной цели, затем писатель; проверьте, что у писателя два барьера WAR. Код движка не менять.
3. **Бухгалтерия барьеров (бумага).** Для куба 512x512 с полной цепочкой мипов (10 уровней, 6 слоёв) подсчитайте число структур `VkImageMemoryBarrier2`, которые выпустит `applyImageBarrier` при `FirstMip = 0, MipCount = 0, FirstLayer = 0, LayerCount = 0` и при `MipCount = 1`. Какое наблюдение это даёт про `MipScopedBarriers` (`pipelineGraphAdapter.cpp:L167-L170`)?
4. **Эксперимент с валидацией.** В отладочной сборке Vulkan (синхронизационная валидация включена, `driverVk.cpp:L470`) запустите сцену с явным render graph и посмотрите, остаются ли сообщения `SYNC-HAZARD`. Для каждого сообщения определите, какой из двух механизмов (§5.1 или §5.2) должен был выпустить барьер. Результаты оформите как наблюдения, без вывода о дефекте.

## См. также

- Страницы движка: [Vulkan](../../engine/rendering/backend-vulkan.md), [DX12](../../engine/rendering/backend-dx12.md), [RHI](../../engine/rendering/rhi.md) (хуки render graph, раздел 4.4), [render graph](../../engine/rendering/render-graph.md), [архитектура рендера](../../engine/rendering/architecture.md).
- Соседние уроки: [C2.1 Конвейер GPU](gpu-pipeline.md), [C2.2 Кадры в полёте](frames-in-flight.md), [C2.4 Дескрипторы и bindless](descriptors-bindless.md), [C2.6 Render graph](render-graph.md).
