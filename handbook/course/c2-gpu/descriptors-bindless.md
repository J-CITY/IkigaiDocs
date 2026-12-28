---
title: "C2.4 Дескрипторы и bindless"
description: "Как шейдер находит текстуры и буферы в OpenGL, Vulkan, DX12 и Metal, почему таблицы дескрипторов с индексом заменяют переключение привязок и как RHI движка делает такие таблицы безопасными"
verified_at: 1ec2e166
---

# C2.4 Дескрипторы и bindless

Предыдущие уроки модуля описывали конвейер GPU (C2.1), кадры в полёте (C2.2) и барьеры (C2.3). Здесь разбирается третья часть «контракта с драйвером»: как шейдер получает адрес ресурса. Справочные страницы: [RHI](../../engine/rendering/rhi.md), [Vulkan](../../engine/rendering/backend-vulkan.md), [DX12](../../engine/rendering/backend-dx12.md).

Предпосылки: C2.1 (команды CPU и исполнение на GPU), C2.2 (почему дескриптор нельзя перезаписывать, пока его читает кадр в полёте).

## 1. Задача

Шейдеру нужно прочитать текстуру. Но «текстура» для GPU — это не указатель на пиксели, а небольшая структура: адрес памяти, формат, размеры, число мипов, swizzle, а у сэмплера ещё фильтр и режим адресации. Такая структура называется **дескриптором** (descriptor), или view. Железо читает её при каждом `texture()`. Вопрос архитектуры: **кто и когда кладёт нужный дескриптор туда, где шейдер его найдёт**.

Классическое решение (OpenGL 2.x–4.x, Direct3D 9–11): CPU перед каждым draw привязывает ресурсы к слотам («texture unit 3 — albedo, unit 4 — normal»). Это просто, но у такого решения три цены.

1. **CPU.** Каждая смена привязок — вызов драйвера, а в явных API ещё и запись дескрипторов. При тысячах draw call это доминирует над кадром.
2. **Лимиты слотов.** Слотов фиксированное число (в движке бюджет сэмплеров фрагментного шейдера: 128 на DX12, 31 на Metal, 16 по умолчанию, `src/engine/renderModule/backends/dx12/driverDx12.h:L167-L169`, `src/engine/renderModule/backends/metal/driverMetal.h:L93-L95`, `src/engine/renderModule/backends/interface/driverInterface.h:L271-L273`). Материал с большим числом слоёв проверяется на этот бюджет при загрузке (`src/engine/renderModule/materials/pbrMaterial.cpp:L159-L170`).
3. **Несовместимость с GPU-driven рендерингом.** Если список draw строит compute-шейдер, то между командами одного `ExecuteIndirect` / `vkCmdDrawIndexedIndirect` CPU уже не может поменять привязки. Материал должен выбираться **данными**: индексом внутри записи, которую читает сам шейдер.

Bindless — это ответ на все три пункта: ресурсы лежат в большой таблице дескрипторов, привязанной один раз, а шейдер берёт нужный элемент по целочисленному индексу. В IkigaiEngine это реализовано для таблицы текстур GPU-материалов: фрагментный шейдер читает индекс из строки SSBO и сэмплирует `engine_GpuMaterialTextures[nonuniformEXT(material.Textures.x)]` (`assets/engine/shaders/render/portable/gbufferShared.frag.glsl:L12-L16`, `:L30-L34`).

!!! warning "Не подтверждено"
    Этот путь включается ключом `Execution.GpuMaterialTable` pipeline JSON и только на DirectX 12 (`src/engine/renderModule/gameRenderer.cpp:L1808-L1815`). Скан `assets/` и `assets_packs/` не находит ни одного pipeline с этим ключом: единственный блок `Execution` в поставляемом контенте содержит только `DrivenMode` (`assets_packs/virtual_geometry/renderPipeline/rendering/vg-occlusion.json:L3-L5`). То есть bindless в движке реализован и закрыт тестовым путём, но ни один продакшен-pipeline его сейчас не включает.

## 2. Базовые понятия

### 2.1 Четыре модели привязки

| API | «Форма» интерфейса (тип) | «Содержимое» (значения) | Кто выбирает ресурс |
|---|---|---|---|
| OpenGL | `layout(binding=N)`, uniform блоки | слоты: texture unit, UBO/SSBO binding point | CPU вызывает `glBind*` |
| Vulkan | `VkDescriptorSetLayout` + `VkPipelineLayout` | `VkDescriptorSet` из `VkDescriptorPool` | CPU пишет set, затем `vkCmdBindDescriptorSets` |
| DX12 | root signature | descriptor heap + root arguments (адреса, таблицы, константы) | CPU пишет дескрипторы в heap, затем `SetGraphicsRootDescriptorTable` |
| Metal | индексы слотов функции (`[[texture(3)]]`) | argument buffer (буфер, в котором лежат дескрипторы) или прямые `setTexture:atIndex:` | CPU кодирует argument buffer |

Общая идея у явных API одна: **разделить «форму» и «значения»**. Форма (layout, root signature) создаётся один раз вместе с pipeline и проверяется драйвером заранее; значения (sets, heap) меняются часто и дёшево.

```mermaid
flowchart LR
    S["шейдер: texture(tex[i], uv)"] --> D["дескриптор<br/>адрес, формат, размеры"]
    D --> R["ресурс в памяти GPU"]
    subgraph where["где лежат дескрипторы"]
        GL["GL: драйвер, слоты"]
        VK["VK: DescriptorSet в пуле"]
        DX["DX12: descriptor heap"]
        MT["Metal: argument buffer"]
    end
    where --> D
```

### 2.2 Vulkan

`VkDescriptorSetLayout` перечисляет binding: тип, число элементов (`descriptorCount`), стадии. Set выделяется из `VkDescriptorPool`, заполняется `vkUpdateDescriptorSets` и привязывается к командному буферу. Массив дескрипторов (`descriptorCount > 1`) — это одна привязка с несколькими элементами; шейдер индексирует её `tex[i]`. Для произвольного индекса нужны возможности `VK_EXT_descriptor_indexing` (в ядре с 1.2): `runtimeDescriptorArray`, `shaderSampledImageArrayNonUniformIndexing`, а для настоящего «привязал один раз» ещё `descriptorBindingPartiallyBound` и `descriptorBindingUpdateAfterBind`.

### 2.3 DirectX 12

**Root signature** описывает, какие аргументы получает pipeline: root constants (значения прямо в командном буфере), root descriptors (GPU-адрес CBV/SRV/UAV буфера) и descriptor tables (указатель на непрерывный диапазон дескрипторов в heap). Root signature ограничена 64 DWORD, поэтому таблица (1 DWORD) дешевле root-дескриптора (2 DWORD). **Descriptor heap** — память, где лежат сами дескрипторы; shader-visible heap читает GPU, и одновременно привязано не более одной кучи CBV/SRV/UAV и одной кучи sampler. Resource Binding Tier определяет, какие массивы допустимы: Tier 1 — ограниченные размеры, Tier 2 — неограниченные массивы SRV, Tier 3 — неограниченные во всех классах.

### 2.4 Metal

В Metal по умолчанию ресурсы привязываются к слотам энкодера (`setFragmentTexture:atIndex:`). **Argument buffer** — это обычный `MTLBuffer`, в который `MTLArgumentEncoder` записывает дескрипторы; сам буфер привязывается одним слотом. Tier 2 разрешает произвольные индексы и массивы в шейдере. GPU видит только то, что указано явно: ресурсы из argument buffer нужно объявить в энкодере через `useResource:usage:`, иначе их жизнью и резидентностью никто не управляет.

### 2.5 Что такое bindless

**Bindless** = шейдер адресует ресурс **индексом**, а не слотом. Индекс может прийти из uniform, из SSBO, из `gl_InstanceIndex`, из результата предыдущего чтения. Следствия:

- число материалов в кадре не ограничено числом слотов, а ограничено размером таблицы;
- индекс может быть **неоднородным** (non-uniform): разные потоки одного wave берут разные элементы. Это нужно объявлять (`nonuniformEXT` в GLSL, `NonUniformResourceIndex` в HLSL), иначе компилятор вправе считать индекс общим для wave и прочитать один дескриптор;
- ресурсы живут, пока на них ссылается таблица, а не пока их привязал CPU. Значит, **время жизни** нужно отслеживать отдельно (§2.6).

### 2.6 Handle с generation

Индекс «слот 17» без защиты опасен: слот освободили, туда положили другую текстуру, а в старых данных остался 17. Это классическая ошибка ABA. Стандартное лечение — handle из двух полей: `index` (где лежит) и `generation` (какой по счёту жилец слота). При освобождении `generation` увеличивается, а доступ по handle сверяет оба поля.

!!! abstract "Теория"
    Схему «индекс + поколение» популярно описали Н. Фрикхольм, «Managing Decoupling Part 4: The ID Lookup Table» (Bitsquid blog, 2010) и А. Вайсфлог, «Handles are the better pointers» (floooh.github.io, 2018). Она даёт валидируемую ссылку без указателей.

Но у bindless есть тонкость, которую плотно описывает комментарий в движке: поколение защищает **CPU-handle**, а в GPU-данных лежит «голый» индекс, который сверить нельзя (`src/engine/renderModule/backends/interface/bindlessInterface.h:L31-L33`). Поэтому освобождённый индекс нужно сначала **убрать из всех будущих записей**, а переиспользовать только когда GPU закончил работу со старой записью.

## 3. Математика

### 3.1 CPU-стоимость привязок

Обозначения: \(N_d\) — число draw в кадре; \(n_b\) — число привязываемых ресурсов на draw; \(c_w\) — цена записи одного дескриптора; \(c_s\) — цена остального состояния draw; \(N_r\) — число различных ресурсов в кадре.

Привязка по слотам и «set на draw»:

\[
T_{slot} = N_d\,(c_s + n_b\,c_w).
\]

Bindless-таблица, заполненная один раз:

\[
T_{bl} = N_d\,c_s + N_r\,c_w.
\]

Выигрыш \(T_{slot} - T_{bl} = c_w\,(N_d n_b - N_r)\) положителен, когда ресурсы **переиспользуются**: \(N_d n_b > N_r\). Если каждый draw имеет свои уникальные текстуры, преимущество исчезает. В индустрии ставка именно на переиспользование: сотни материалов на тысячи draw.

Важный нюанс для этого движка: Vulkan-бэкенд **переписывает весь массив целиком** на каждый draw (§5.4), поэтому для него \(T_{bl}^{VK} = N_d\,(c_s + n_a\,c_w)\), где \(n_a\) — размер массива (128). Bindless в таком виде выигрывает не CPU-время, а **число draw**: один indirect draw вместо тысячи.

### 3.2 Ёмкость пула дескрипторов Vulkan

Пул создаётся с лимитами \(P_{img} = 4096\) combined image sampler и \(M = 512\) наборов (`src/engine/renderModule/backends/vk/driverVk.cpp:L378-L384`). Если шейдер содержит массив из \(n\) сэмплеров, то один set расходует \(n\) дескрипторов этого типа. Наборов в одном пуле помещается

\[
S(n) = \min\!\Big(M,\ \Big\lfloor \frac{P_{img}}{n} \Big\rfloor\Big).
\]

Для \(n = 128\) получаем \(S = \min(512, 32) = 32\). Если в кадре \(N_d\) draw с таким шейдером, нужно \(\lceil N_d / S \rceil\) пулов: 100 draw дают 4 пула. Это объясняет цикл «`OutOfPoolMemory` → следующий пул» в `PushDescriptors` (`src/engine/renderModule/backends/vk/driverVk.cpp:L2491-L2508`).

### 3.3 Ёмкость heap в DX12

Каждый слот кадра в полёте получает \(H = 65536\) дескрипторов transient-области (`src/engine/renderModule/backends/dx12/driverDx12.h:L324-L330`). Таблица из \(n = 128\) видов занимает \(n\) подряд идущих дескрипторов, значит различных «снимков» таблицы в кадре не больше

\[
K_{max} = \Big\lfloor \frac{H}{n} \Big\rfloor = 512,
\]

и это без учёта storage-image UAV, которые делят ту же область. Заполнение сверх лимита даёт исключение «capacity exhausted» (`src/engine/renderModule/backends/dx12/driverDx12.cpp:L2733-L2735`).

### 3.4 Generation и срок до переполнения

Поле `generation` — `uint32_t`. Слот можно освободить и снова занять не более \(2^{32}-2\) раз: при достижении `UINT32_MAX` счётчик **насыщается**, а `recycle` отказывается возвращать такой индекс в оборот (`src/engine/renderModule/backends/interface/driverInterface.cpp:L123-L127`, `:L130-L133`). Если один слот переиспользуется с частотой \(r\) раз в секунду, то до насыщения

\[
T_{sat} = \frac{2^{32}-2}{r}\ \text{с}.
\]

При \(r = 1000\) это около 49,7 суток, а для 8-битного поколения (256 значений) то же число уместилось бы в доли секунды. Насыщение здесь безопасно: слот просто становится вечным «надгробием», а не двусмысленным.

### 3.5 Неоднородный индекс и стоимость в wave

Пусть в wave \(W\) потоков, а в таблице используется \(K\) равновероятных значений индекса. Если компилятор не может доказать однородность, он вынужден перебирать **уникальные** значения (waterfall loop). Ожидаемое число уникальных значений — задача о шарах и корзинах:

\[
\mathbb E[U] = K\Big(1 - \big(1 - \tfrac1K\big)^{W}\Big).
\]

Для \(K = 128\): при \(W = 32\) получаем \(\mathbb E[U] \approx 28{,}4\), при \(W = 64\) — \(\approx 50{,}5\). Это худший случай «каждый пиксель случайный материал». Растеризация даёт материал на треугольник, и внутри wave почти все потоки берут один индекс (\(U \approx 1\)). Поэтому `nonuniformEXT` на материалах обычно дёшев, но корректен всегда; цена видна на сильно перемешанных данных, например при ray tracing или в visibility-resolve.

### 3.6 Адрес вершины при vertex pulling

Vertex pulling — родственная техника: вершины читаются из SSBO по вычисленному индексу, а не через fixed-function вход. Адрес слова \(k\) вершины \(v\) при \(w\) словах на вершину:

\[
\text{addr}(v,k) = \text{base} + 4\,(w\,v + k).
\]

В visibility-resolve движка \(w = 7\): три `float` позиции, упакованные нормаль и тангент, два `float` UV (§5.9), то есть 28 байт на вершину.

## 4. Алгоритм по шагам

Жизненный цикл элемента bindless-таблицы (общий для всех бэкендов):

```text
register(binding, resource, capacity):
  prepareBindlessMutation()                  // бэкенд синхронизирует CPU-работу
  check capabilities and capacity <= limit
  if resource already in table: return old handle
  if reusableIndices non-empty: idx = pop; keep entry.generation (already bumped)
  else: idx = entries.size(); require idx < capacity
  entries[idx] = resource; revision++
  return {binding, idx, generation}

use (каждый draw / dispatch):
  rows (CPU) -> store idx in GPU record (material row)
  backend "materialize": для i in 0..capacity-1: entry = table.get(i) // slot 0 заменяет дыры
      Vulkan: write descriptor i into a fresh set
      DX12:   create SRV i in heap range (dedup by stamps)
      Metal:  encoder.setTexture(i); useResource
      GL:     make handle resident

release(handle):
  check generation (else "Stale bindless resource handle")
  drop shared_ptr, generation++, revision++        // "надгробие"
  backend.onBindlessResourceReleased(handle)       // ждёт GPU, затем recycle

recycle(handle):                                   // только драйвер
  if entry.generation == handle.generation + 1 and entry empty: push to reusableIndices
```

```mermaid
stateDiagram-v2
    [*] --> Live: add (новый индекс)
    Live --> Tombstone: release (generation++)
    Tombstone --> Reusable: recycle (GPU закончил, CPU-снимки сброшены)
    Reusable --> Live: add (берёт индекс из reusableIndices)
    Tombstone --> Tombstone: recycle отклонён (generation насыщен)
```

Порядок важен: пока слот в состоянии `Tombstone`, шейдер, который всё ещё читает старый индекс из уже записанных GPU-данных, получает **слот 0** (запасной ресурс), а не мусор: `get(index)` возвращает `entries.front()` для освобождённых или вышедших за границу индексов (`src/engine/renderModule/backends/interface/driverInterface.cpp:L103-L111`).

## 5. Как это сделано в IkigaiEngine

### 5.1 Контракт RHI

`BindlessCapabilities` — пять флагов и два лимита (`src/engine/renderModule/backends/interface/bindlessInterface.h:L12-L20`): `sampledTextures`, `storageBuffers`, `storageImages`, `nonUniformIndexing`, `runtimeArrays` и `maxSampledTextures`, `maxStorageBuffers`. Драйвер сообщает их виртуальным `bindlessCapabilities()`, по умолчанию все `false` (`src/engine/renderModule/backends/interface/driverInterface.h:L268-L270`). Регистрация `registerBindlessTexture` / `registerBindlessBuffer` проверяет возможность и лимит и бросает `std::runtime_error` (`:L279-L294`).

Шейдер объявляет режим в `.shader`: `"BindingMode": "Bindless"` (`assets/engine/shaders/render/portable/gbufferGpuMaterials.shader:L1-L7`). `isBindlessResource` истинно, если режим bindless и привязка является массивом: либо `mRuntimeArray`, либо `mDescriptorCount > 1` (`src/engine/renderModule/backends/interface/shaderInterface.h:L83-L88`). Для runtime-массива размер подставляется из `BindlessCapacity` шейдера, то есть **массив без границы в GLSL всё равно становится фиксированным** на уровне движка.

### 5.2 Таблица и generation

`add` проверяет ёмкость, тип и дубликаты, затем берёт индекс из `reusableIndices`, если он есть, иначе ставит запись в конец (`src/engine/renderModule/backends/interface/driverInterface.cpp:L65-L101`). Ветка переиспользования:

`src/engine/renderModule/backends/interface/driverInterface.cpp:L86-L93`
```cpp
if (!reusableIndices.empty()) {
	const auto index = reusableIndices.back();
	reusableIndices.pop_back();
	value.generation = entries[index].generation;
	entries[index] = std::move(value);
	++revision;
	return { binding, index, entries[index].generation };
}
```

`release` сверяет поколение, обнуляет оба `shared_ptr` и увеличивает `generation` (`:L113-L128`), `recycle` принимает индекс обратно только если поколение ровно на единицу больше, запись пуста и индекса ещё нет в списке (`:L130-L141`). Метод `recycle` приватный, а `DriverInterface` объявлен `friend` (`src/engine/renderModule/backends/interface/bindlessInterface.h:L44-L47`): клиентский код **физически не может** вернуть индекс раньше времени, это право есть только у бэкенда, который знает про fence.

!!! info "Вывод"
    Дедупликация в `add` линейна по числу записей: \(O(C)\) на вызов при \(C \le 128\). Для сотен тысяч ресурсов (как в «настоящем» bindless на 10⁵–10⁶ дескрипторов) нужна хеш-таблица `resource → index`; для лимита 128 линейный просмотр дешевле хеширования.

Движок использует эту таблицу из `GpuSceneMaterials`: каждая текстура материала получает слот при первом использовании, лишние слоты освобождаются, при исчерпании таблицы материал пропускается (`src/engine/renderModule/gpuSceneMaterials.cpp:L141-L176`). Слот 0 обязан занять запасная текстура (`:L151-L157`).

### 5.3 Vulkan: set на draw и полная перезапись

Layout создаётся обычным, **не push** (комментарий про MoltenVK: `vkCmdPushDescriptorSet` не записывает `spvBufferSizeConstants`), без флагов `UPDATE_AFTER_BIND` и `PARTIALLY_BOUND`: `src/engine/renderModule/backends/vk/shaderVk.cpp:L99-L132`. Поиск по `src/engine/renderModule/backends/vk` не находит ни `UpdateAfterBind`, ни `PartiallyBound`, ни `descriptorBuffer`.

Возможности берутся из `VkPhysicalDeviceVulkan12Features`, лимит текстур — минимум из четырёх лимитов устройства (`src/engine/renderModule/backends/vk/driverVk.cpp:L622-L636`).

Выделение set и запись дескрипторов в `PushDescriptors`. Решение «нужен ли новый set» принимает множество «чистых» привязок:

`src/engine/renderModule/backends/vk/driverVk.cpp:L2362-L2368`
```cpp
	bool needsUpdate = false;
	for (const auto& required : required_descriptor_bindings) {
		if (required.descriptorCount > 1 || !ignore_bindings.contains(required.binding)) {
			needsUpdate = true;
			break;
		}
	}
```

`setTexture` и `setUniformBuffer` убирают привязку из множества `graphics_pipeline_ignore_bindings` (`src/engine/renderModule/backends/vk/driverVk.cpp:L2610-L2614`, `:L2634-L2637`), смена pipeline и начало кадра очищают его (`:L1649`, `:L981`). Поэтому обычный draw **не** выделяет новый set, если с прошлого draw ничего не менялось. Но условие `descriptorCount > 1` делает bindless-шейдер **всегда грязным**: каждый его draw выделяет set, пишет `capacity` отдельных `VkWriteDescriptorSet` и привязывает его (`:L2436-L2458`, `:L2491-L2532`). Update-after-bind не используется, поэтому таблицу нельзя «привязать один раз на кадр».

!!! info "Вывод"
    Описание в странице [Vulkan](../../engine/rendering/backend-vulkan.md) «новый set на каждый draw» верно только для bindless-шейдеров и для draw после смены привязки. Для обычных шейдеров есть dirty-механизм. Практический смысл: bindless на Vulkan окупается GPU-driven схемой (мало indirect draw), а не снижением стоимости одного draw.

!!! bug "Подозрение"
    `setStorageBuffer` не сбрасывает «чистую» привязку: строка `graphics_pipeline_ignore_bindings.erase(binding)` закомментирована (`src/engine/renderModule/backends/vk/driverVk.cpp:L2639-L2642`). Если два draw подряд с тем же pipeline получают разные SSBO и больше ничего не меняют, второй draw может использовать старый set. Это наблюдение по коду; воспроизведения нет, возможно вызывающий код всегда меняет UBO или pipeline между такими draw.

### 5.4 DirectX 12: root signature и куча

Root signature строится по reflection шейдера. Bindless-таблица превращается в **один descriptor table на привязку** с `count` дескрипторами в собственном `register space = 100 + binding`, плюс отдельная таблица sampler (`src/engine/renderModule/backends/dx12/shaderDx12.cpp:L357-L377`). Тот же `register space` назначается SPIRV-Cross при генерации HLSL (`:L127-L137`), иначе массив привязки 0 и одиночный ресурс привязки 1 заняли бы пересекающиеся регистры. Обычные ресурсы: UBO — root CBV (по GPU-адресу), текстуры — таблица из одного SRV, push constants — root constants (`:L379-L442`).

Куча CBV/SRV/UAV разбита на области (`src/engine/renderModule/backends/dx12/driverDx12.h:L324-L328`): 4096 «legacy» (долгоживущие SRV/UAV текстур), 64 для ImGui и по 65536 transient на слот кадра в полёте; куча sampler отдельная на 2048 дескрипторов. Создание: `src/engine/renderModule/backends/dx12/driverDx12.cpp:L617-L645`.

Снимок таблицы строится в `bindlessSnapshot` (`src/engine/renderModule/backends/dx12/driverDx12.cpp:L2676-L2815`) и устроен хитрее, чем «копия на draw»:

1. для каждого из `count` элементов строится **штамп** (`BindlessViewStamp`): владелец, нативный ресурс, ревизия текстуры, размер (`src/engine/renderModule/backends/dx12/driverDx12.h:L340-L345`);
2. ищется ранее записанный диапазон в этом слоте кадра с тем же набором штампов; если найден, дескрипторы **не пишутся вообще** (`:L2724-L2728`);
3. иначе берётся неиспользованный в этом кадре диапазон и переписываются **только отличающиеся** элементы, или создаётся новый (`:L2729-L2749`);
4. новые диапазоны выделяются с **конца** области слота (`slot.ViewEnd -= count`), а transient-курсор растёт с начала (`:L2739-L2741`): куча используется как двусторонний линейный аллокатор.

В начале кадра флаги `Used` сбрасываются, а сами диапазоны остаются между кадрами (`src/engine/renderModule/backends/dx12/driverDx12.cpp:L1378-L1397`). Включив переменную `IKIGAI_BINDLESS_UPDATES`, можно увидеть, сколько view и sampler реально записано за draw (`:L125-L128`, `:L2810-L2813`).

!!! info "Вывод"
    Страница [DX12](../../engine/rendering/backend-dx12.md) описывает «копию дескрипторов в transient-область с кэшем по ревизии» (`mBindlessSnapshots`). В текущем коде этим кэшем пользуется только `storageImageUav` (`src/engine/renderModule/backends/dx12/textureFeaturesDx12.cpp:L42-L79`), а таблицы идут через персистентные диапазоны со штампами. Это эффективнее: в устойчивом состоянии кадр не пишет дескрипторов.

### 5.5 Переиспользование индексов в DX12

DX12 переопределяет `prepareBindlessMutation` и `onBindlessResourceReleased` (`src/engine/renderModule/backends/dx12/driverDx12.cpp:L1815-L1840`). `markBindlessTableUsed` помечает, что в записываемом списке команд таблица использована, `submitBindlessUses` в `end()` привязывает к этому токен завершения (`:L1842-L1859`). Если слот освобождают, пока таблица ещё не отработала на GPU, он попадает в `mRetiredBindlessSlots` и вернётся в оборот только когда токен завершён. Это и есть тот «fence для индексов», о котором говорит комментарий `bindlessInterface.h:L44-L47`.

### 5.6 Metal и OpenGL

**Metal.** Для bindless-шейдера SPIRV-Cross вызывается с `argument_buffers = true`, Tier 2 и `force_active_argument_buffer_resources` (`src/engine/renderModule/backends/metal/shaderMetal.mm:L259-L263`). Каждому ресурсу назначаются подряд идущие индексы внутри argument buffer: `resource`, а для текстур ещё `sampler` (`:L336-L345`). На draw `bindArgumentResources` выделяет «ломтик» страницы argument buffers, кодирует туда все `count` элементов и вызывает `useResource:usage:` для каждого (`src/engine/renderModule/backends/metal/driverMetal.mm:L1433-L1488`). Возможности: Tier 2, 128 текстур, 64 буфера, runtime-массивы `true` (`:L1428-L1431`). Запрос длины буфера в bindless-шейдере запрещён: `needs_buffer_size_buffer()` даёт исключение (`shaderMetal.mm:L362-L364`).

**OpenGL.** Таблица реализуется расширениями `GL_ARB_bindless_texture` и `GL_NV_gpu_shader5` только на desktop-GL без Apple (`src/engine/renderModule/backends/gl/driverGl.cpp:L892-L899`), лимит 128 текстур, буферов нет. Перед компиляцией шейдер переписывается регулярными выражениями: удаляется `nonuniformEXT`, объявления `uniform sampler...[` получают `layout(bindless_sampler)` (`src/engine/renderModule/backends/gl/shaderGl.cpp:L318-L333`). Для GLES, WebGL и macOS бросается исключение.

### 5.7 Сводка лимитов

| | OpenGL | Vulkan | DX12 | Metal |
|---|---|---|---|---|
| bindless текстуры | при ARB_bindless_texture, 128 | если `shaderSampledImageArrayNonUniformIndexing`, лимит = min из 4 лимитов устройства | Tier ≥ 2, 128 | Argument Buffers Tier 2, 128 |
| bindless SSBO | нет | если `shaderStorageBufferArrayNonUniformIndexing` | Tier ≥ 2, 64 | 64 |
| runtime-массивы | нет | `runtimeDescriptorArray` | только Tier 3 | `true` |
| бюджет сэмплеров фрагмента | `GL_MAX_TEXTURE_IMAGE_UNITS` | min двух лимитов | 128 | 31 |

Источники: `src/engine/renderModule/backends/gl/driverGl.cpp:L892-L904`, `src/engine/renderModule/backends/vk/driverVk.cpp:L627-L636`, `src/engine/renderModule/backends/vk/driverVk.cpp:L3397-L3400`, `src/engine/renderModule/backends/dx12/driverDx12.cpp:L2561-L2568`, `src/engine/renderModule/backends/metal/driverMetal.mm:L1428-L1431`.

### 5.8 Vertex pulling

В `.shader` режим вершинной выборки задаётся ключом `VertexFetchMode: Pulling`. При создании шейдера драйвер должен сообщить `supportsVertexPulling()`, иначе бросается «Vertex pulling requires storage buffer reads» (`src/engine/renderModule/backends/interface/shaderInterface.cpp:L66-L86`). VK, DX12 и Metal отвечают `true` безусловно, GL — при наличии SSBO (`src/engine/renderModule/backends/gl/driverGl.cpp:L905-L915`). Vulkan при pulling-шейдере запрещает объявлять вершинные атрибуты и убирает `eVertexInputBindingStride` из динамического состояния (`src/engine/renderModule/backends/vk/driverVk.cpp:L1249-L1254`, `:L1287-L1289`), а `VertexLayout` не входит в ключ pipeline (`:L1628`).

Настоящий pulling в движке находится в visibility-resolve виртуальной геометрии: вершинный шейдер рисует только полноэкранный треугольник по `gl_VertexIndex` (`assets_packs/virtual_geometry/shaders/virtualGeometry/vgResolve.vert.glsl:L1-L6`), а фрагментный читает кластер, индексы и вершины из SSBO:

`assets_packs/virtual_geometry/shaders/virtualGeometry/vgResolve.frag.glsl:L60-L69`
```glsl
Vertex loadVertex(uint index, mat3 normalMatrix) {
    uint first = index * 7u;
    vec3 p = vec3(uintBitsToFloat(engine_VgResolveVertices.Words[first]),
        uintBitsToFloat(engine_VgResolveVertices.Words[first + 1u]), uintBitsToFloat(engine_VgResolveVertices.Words[first + 2u]));
    vec3 n = decodeNormal(engine_VgResolveVertices.Words[first + 3u]);
    vec4 t = decodeTangent(engine_VgResolveVertices.Words[first + 4u]);
    vec2 uv = vec2(uintBitsToFloat(engine_VgResolveVertices.Words[first + 5u]),
        uintBitsToFloat(engine_VgResolveVertices.Words[first + 6u]));
    vec3 b = t.w * cross(n, t.xyz);
    return Vertex(p, uv, mat3(normalize(normalMatrix * t.xyz), normalize(normalMatrix * b), normalize(normalMatrix * n)));
}
```

Это формула из §3.6 с \(w = 7\). Данные берёт триплет `(id.x, id.y)` из visibility-буфера, то есть адрес вычисляется **после** растеризации, что невозможно при fixed-function входе.

### 5.9 Отличия от учебника

| Учебник | IkigaiEngine | Почему |
|---|---|---|
| «Привязал один раз на кадр» (update-after-bind) | VK: массив переписывается на каждый bindless draw | драйвер сначала строился как immediate-state поверх VK, дескрипторные расширения подключены частично |
| Неограниченные массивы (Tier 3, SM 6.6 `ResourceDescriptorHeap`) | Фиксированные таблицы 128/64 с `register space = 100 + binding`; индексация heap по SM 6.6 в коде не используется (в `assets/` нет `ResourceDescriptorHeap`) | один контракт на все бэкенды, включая Metal и GL, где неограниченных массивов нет |
| Индекс = голое число | Индекс + generation на CPU, голый индекс на GPU, слот 0 как страховка | безопасность CPU-стороны и безвредное чтение освобождённого слота |

## 6. Стоимость

- **CPU, Vulkan.** \(O(N_d \cdot n_a)\) записей дескрипторов для bindless-шейдера плюс аллокация set (`vkAllocateDescriptorSets` и освобождение через RAII). При \(n_a = 128\) и 1000 draw это 128 000 `VkWriteDescriptorSet` в кадр. Это оценка по коду, не замер.
- **CPU, DX12.** В устойчивом состоянии 0 записей на таблицу: штампы совпали, диапазон найден. При изменении содержимого переписываются только отличающиеся элементы; лишний вызов `CreateShaderResourceView` на элемент дешевле копирования и точнее, чем `CopyDescriptors`.
- **GPU.** Чтение дескриптора идёт через скалярные/векторные загрузки; при неоднородном индексе цена умножается до \(\mathbb E[U]\) (§3.5).
- **Память.** DX12: \(65536 \cdot \text{inc}\) на слот кадра, где `inc` — размер дескриптора, который сообщает драйвер (`GetDescriptorHandleIncrementSize`, `src/engine/renderModule/backends/dx12/driverDx12.cpp:L635`). Vulkan: пулы растут и не сокращаются, о каждом новом пуле печатается `Vulkan draw descriptor pools=N` (`:L2506`).
- **Что измеряет движок.** `IKIGAI_BINDLESS_UPDATES` для DX12 и счётчик пулов для Vulkan. Автоматического замера доли времени на дескрипторы нет.

## 7. Альтернативы и современная практика

!!! abstract "Теория"
    **Descriptor indexing + update-after-bind.** С `VK_EXT_descriptor_indexing` (ядро Vulkan 1.2) таблица создаётся с флагами `UPDATE_AFTER_BIND` и `PARTIALLY_BOUND`, привязывается один раз на кадр, а записывается в любой момент, пока элемент не используется выполняющимися командами. Спецификация Vulkan, раздел Descriptor Set Layout Binding flags.

!!! abstract "Теория"
    **Descriptor buffer.** `VK_EXT_descriptor_buffer` убирает пулы и наборы: дескрипторы пишутся прямо в буфер, как в DX12-heap или Metal argument buffer. Khronos, 2022.

!!! abstract "Теория"
    **DX12 SM 6.6 dynamic resources.** Шейдер обращается к `ResourceDescriptorHeap[i]` и `SamplerDescriptorHeap[i]` без объявления таблиц в root signature: весь heap становится «таблицей». Спецификация «HLSL Shader Model 6.6: Dynamic Resources» (репозиторий DirectX-Specs, Microsoft). Это делает root signature почти пустой и снимает ограничение 64 DWORD.

!!! abstract "Теория"
    **GPU-driven pipelines.** Идея «материал и геометрия выбираются данными»: Ulrich Haar, Sebastian Aaltonen, «GPU-Driven Rendering Pipelines», SIGGRAPH 2015 (Advances in Real-Time Rendering in Games); Graham Wihlidal, «Optimizing the Graphics Pipeline with Compute», GDC 2016. Практические детали управления дескрипторами в Vulkan: Arseny Kapoulkine, «Writing an efficient Vulkan renderer», GPU Zen 2, 2019.

!!! abstract "Теория"
    **Metal.** Apple, Metal Shading Language Specification, раздел Argument Buffers; Tier 2 разрешает индексацию массивов и хранение указателей на буферы внутри argument buffer. **OpenGL.** Расширение `ARB_bindless_texture` (Khronos OpenGL registry): 64-битные handle текстур, которые нужно сделать resident.

Сравнение подходов для этого движка:

| Подход | Плюс | Минус | Применимость здесь |
|---|---|---|---|
| Слоты + set на draw | просто, хорошо отлаживается | CPU-цена пропорциональна draw | остаётся для обычных шейдеров |
| Bindless с фиксированной таблицей (текущий) | один контракт для 4 API | лимит 128, VK переписывает массив | уже реализован |
| Update-after-bind + partially bound | таблица один раз на кадр | нужны расширения, строже к синхронизации | следующий шаг для VK |
| Descriptor buffer / SM 6.6 heap | минимум CPU, почти нет root signature | не переносится на GL, Metal тоже по-другому | кандидат для VK/DX12 после переделки RHI |

Для учебной цели полезно помнить: «bindless» — не одна фича, а договор из трёх частей: **как хранятся дескрипторы**, **как их адресует шейдер** и **когда их можно менять**. Движок реализует первые две в общем виде, а третью решает отдельно на каждом бэкенде (fence-токены в DX12, пересоздание set в VK).

## 8. Упражнения

**Упражнение 1 (бумага). Ёмкость.** Шейдер объявляет `sampler2D tex[64]` и ещё три одиночных `sampler2D`. На Vulkan рисуется 300 draw этим шейдером за кадр. Используя лимиты пула из §3.2, посчитайте: сколько наборов помещается в один пул, сколько пулов потребуется, и достигается ли лимит 512 наборов раньше лимита 4096 дескрипторов. Подсказка: один set расходует 64 + 3 дескриптора `combined image sampler`.

??? note "Ответ"
    Один set занимает 67 дескрипторов. \(\lfloor 4096/67 \rfloor = 61 < 512\), значит лимит ограничивает именно число дескрипторов. 300 draw требуют \(\lceil 300/61 \rceil = 5\) пулов.

**Упражнение 2 (бумага). Жизнь слота.** Таблица текстур имеет ёмкость 4 и слот 0 занят запасной текстурой. Выполняется последовательность: `add(A)`, `add(B)`, `release(B)`, `recycle(B)`, `add(C)`, `release(B)` (старым handle), `add(D)`. Для каждого шага выпишите состояние таблицы (индекс, generation, `reusableIndices`) и укажите, где будет исключение и какое. Затем объясните, что произойдёт с шейдерным чтением индекса 2 между `release(B)` и `recycle(B)`.

??? note "Ответ"
    `add(A)` → handle {1, g=1}; `add(B)` → {2, g=1}; `release(B)` → слот 2 пуст, g=2; `recycle(B)` → условие `generation == handle.generation + 1` выполнено, `reusableIndices = [2]`; `add(C)` → берёт индекс 2, g остаётся 2, handle {2, 2}; `release(B)` старым handle {2, g=1} → `entries[2].generation (2) != 1` → «Stale bindless resource handle»; `add(D)` → индекса в `reusableIndices` нет, новый индекс 3, ёмкость 4 хватает. Пока слот 2 пуст, бэкенд при построении таблицы берёт для элемента 2 слот 0 (запасную текстуру), потому что `get` отдаёт `entries.front()` для пустой записи; шейдер с устаревшим индексом 2 читает запасную текстуру, а не мусор.

**Упражнение 3 (эксперимент в `testModule`, без правки движка).** Под DX12 соберите любое тестовое приложение с pipeline, у которого в `Execution` включено `GpuMaterialTable`, и запустите его с `IKIGAI_BINDLESS_UPDATES=1`. Посчитайте строки `DX12_BINDLESS_UPDATE`: на первом кадре и в устойчивом состоянии. Ожидание из §5.4: в устойчивом состоянии `views=0 samplers=0`. Если это не так, найдите, какая текстура меняет ревизию (`getRevision`) каждый кадр. Pipeline для такого опыта нужно писать отдельно: ни один поставляемый его не включает (§1).

**Упражнение 4 (бумага + код-ревью).** Объясните, почему `setStorageBuffer` без `erase` в `graphics_pipeline_ignore_bindings` (§5.3) безопасен или опасен в трёх сценариях: (а) два draw одним pipeline с разными SSBO, (б) тот же SSBO, изменилось содержимое, (в) между draw меняется pipeline. Для какого сценария нужен тест и где его положить по правилам репозитория (`testModule/`, не в `src/`)?

## См. также

- Движок: [RHI](../../engine/rendering/rhi.md), [бэкенд Vulkan](../../engine/rendering/backend-vulkan.md), [бэкенд DX12](../../engine/rendering/backend-dx12.md), [бэкенд Metal](../../engine/rendering/backend-metal.md), [бэкенд OpenGL](../../engine/rendering/backend-opengl.md), [материалы](../../engine/rendering/materials.md), [конвейер шейдеров](../../engine/resources/shader-pipeline.md).
- Уроки: [GPU-конвейер](gpu-pipeline.md), [кадры в полёте](frames-in-flight.md), [барьеры](barriers.md), [один шейдер — четыре API](spirv-cross-compilation.md), [render graph](render-graph.md), [GPU culling и indirect](../c5-virtual-geometry/gpu-culling-indirect.md), [visibility buffer](../c5-virtual-geometry/visibility-buffer.md).
