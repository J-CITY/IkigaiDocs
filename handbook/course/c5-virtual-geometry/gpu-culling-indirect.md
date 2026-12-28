---
title: "C5.2 GPU culling и indirect draw"
description: "Как compute-шейдер решает, что рисовать, и пишет аргументы indirect draw: компактизация атомиками и через shared memory, постоянные строки GpuScene, счётчик как размер dispatch, плоский и иерархический отбор кластеров"
verified_at: c5ac025c
---

# C5.2 GPU culling и indirect draw

Прошлый урок ([C5.1](frustum-bvh.md)) отсекал объекты на CPU: дерево, массивы масок, потоки. Здесь решение о видимости переезжает на GPU. Компьют-шейдер читает постоянные данные сцены, отбрасывает невидимое и сам пишет аргументы команды отрисовки. Следующий урок ([C5.3](hzb-occlusion.md)) добавляет отсечение по глубине. Справочные страницы: [Культинг и GpuScene](../../engine/rendering/culling.md) и [Virtual geometry: GPU-отбор](../../engine/rendering/virtual-geometry-runtime.md).

Предпосылки: C2.1 ([GPU pipeline](../c2-gpu/gpu-pipeline.md)), C2.3 ([барьеры](../c2-gpu/barriers.md)), урок C5.1.

## 1. Задача

Классический цикл рендера на CPU: для каждого видимого объекта установить состояние, привязать ресурсы, вызвать `draw`. Если объектов десятки тысяч, этот цикл становится узким местом задолго до GPU. GPU-driven рендеринг переворачивает схему: данные объектов постоянно лежат в видеопамяти, compute-шейдер отбирает видимые и **записывает команды отрисовки в буфер**, а CPU выдаёт одну-две команды вида «выполни то, что записано» (`drawIndexedIndirect`).

В движке два потребителя этой идеи.

1. **`GpuScene`** — «обычные» меши. Один compute-поток на экземпляр, результат — компактный список видимых матриц для каждой пары `(меш, материал)` и один indirect draw на пару.
2. **Виртуальная геометрия.** Потоков больше: сначала экземпляры, потом пары «экземпляр × кластер». Результат — по одной команде на видимый кластер, сложенной в сегмент нужного материала.

Различие в «зернистости» результата и есть главная тема урока. У `GpuScene` решение принимается по объекту, поэтому нужен один счётчик на пару. У кластеров команд десятки тысяч, и тут вопросы компактизации и ёмкости буфера выходят на первый план.

## 2. Базовые понятия

- **Compute dispatch.** Запуск сетки рабочих групп (workgroup). Размер группы в движке 64 потока (`local_size_x = 64`): `src/engine/renderModule/gpuScene.cpp:L24`, `assets_packs/virtual_geometry/shaders/virtualGeometry/vgClusterCull.comp.glsl:L17`. Число групп \(\lceil n/64\rceil\).
- **SSBO.** Читаемый и записываемый буфер. Шейдер может не только читать входные матрицы, но и дописывать результат в произвольное место.
- **Атомик** (`atomicAdd`). Неделимое чтение-изменение-запись одного слова. Возвращает старое значение, поэтому годится как «выдача номера слота».
- **Stream compaction.** Из массива \(N\) элементов с предикатом нужно получить плотный массив прошедших. Простейший способ: каждый прошедший поток берёт номер `atomicAdd(counter, 1)` и пишет в `out[номер]`.
- **Indirect draw.** Параметры вызова (число индексов, число экземпляров, смещения) лежат не в аргументах CPU-вызова, а в GPU-буфере. В движке команда занимает 20 байт: `IndexCount, InstanceCount, FirstIndex, VertexOffset, FirstInstance` (`src/engine/renderModule/backends/interface/gpuFeatures.h:L52-L59`).
- **Count buffer.** Вариант `drawIndexedIndirectCount`: число команд тоже берётся из GPU-буфера, а CPU задаёт лишь верхнюю границу `maxDrawCount`.
- **Indirect dispatch.** Размеры сетки (x, y, z) берутся из буфера: результат предыдущего прохода сам определяет, сколько групп запустить следующему.
- **Instance-rate vertex stream.** Вершинный атрибут, который двигается по экземплярам, а не по вершинам. Индекс чтения равен `FirstInstance + instanceIndex`.
- **Vertex pulling.** Вершинный шейдер сам читает данные из SSBO по индексу, а не получает их через fixed-function входную сборку.

## 3. Математика

### 3.1 Стоимость компактизации атомиками

Пусть \(N\) потоков, из них доля \(p\) проходит предикат, группа имеет \(T=64\) потока, групп \(G=N/T\).

**Вариант А: глобальный атомик на каждый прошедший поток.** Число атомарных операций над глобальной памятью \(A_{\text{glob}}=Np\). Если все они бьют в один адрес (один счётчик на корзину), они сериализуются в блоке атомиков кэша L2. Часть компиляторов агрегирует атомики внутри волны (один атомик на волну, остальным номера выдаются арифметикой по маске), но это свойство драйвера, а не языка.

**Вариант Б: пакетирование в shared memory.** Группа считает прошедшие потоки по «слотам» (в движке слот — индекс материала) в разделяемой памяти, затем один поток на слот делает один глобальный `atomicAdd` на всю группу и получает базу, и каждый поток пишет по `base + local`. Глобальных атомиков:

\[
A_{\text{glob}}^{B}=\sum_{g=1}^{G}s_g,\qquad s_g=\#\{\text{слоты, в которые попал хотя бы один поток группы }g\}\le\#\{\text{прошедшие потоки группы }g\}.
\]

Поэтому \(A^{B}_{\text{glob}}\le A^{A}_{\text{glob}}\) всегда, а выигрыш растёт с долей прошедших. Если в группе в среднем \(\bar s\) занятых слотов, отношение \(A^{B}/A^{A}=\bar s/(Tp)\). Пример (оценка): \(T=64\), \(\bar s=1.5\). При \(p=0.1\) отношение \(\approx0.23\) (в 4 раза меньше), при \(p=1\) оно \(\approx0.023\) (в 43 раза). Платим тремя барьерами и работой с разделяемой памятью.

**Порядок вывода.** В обоих вариантах номер слота определяется порядком прихода атомиков, поэтому порядок команд в буфере недетерминирован между кадрами. Для непрозрачной геометрии с z-буфером это безвредно (результат не зависит от порядка), для прозрачной или для побитовых сравнений кадров нужен другой подход: префиксная сумма даёт стабильный порядок.

!!! abstract "Теория"
    Стабильная компактизация делается через параллельный префиксный скан: M. Harris, S. Sengupta, J. D. Owens, «Parallel Prefix Sum (Scan) with CUDA», GPU Gems 3, глава 39, 2007; одно-проходный вариант с «decoupled look-back»: D. Merrill, M. Garland, «Single-pass Parallel Prefix Scan with Decoupled Look-back», NVIDIA Technical Report NVR-2016-002. Агрегация атомиков волной: A. Adinets, «CUDA Pro Tip: Optimized Filtering with Warp-Aggregated Atomics», NVIDIA Developer Blog, 2014.

### 3.2 Размеры dispatch и счётчик как аргумент

Для массива из \(n\) элементов нужно \(g=\lceil n/64\rceil\) групп. Когда \(g\) превышает лимит по оси (`MaxComputeWorkGroupCountX`), сетка «складывается» в две оси с шириной \(w\): размер \((\min(g,w),\lceil g/w\rceil,1)\), номер группы \(\text{id}=x+y\,w\) (`assets_packs/virtual_geometry/shaders/virtualGeometry/vgFlatSchedule.comp.glsl:L17-L20`, `assets_packs/virtual_geometry/shaders/virtualGeometry/vgFlatSelection.glsl:L22`).

**Счётчик, равный размеру dispatch.** Если проход 1 выдаёт номера видимым экземплярам атомиком `atomicAdd(Words[asset*4+1], 1)`, то после прохода это слово равно числу видимых. Если оно же лежит в поле Y буфера `DispatchIndirectCommand`, то проход 2 запускается ровно по видимым экземплярам без обратной связи с CPU. Для спискового размера \(m\) с шагом 64 поле X растёт, когда номер слота кратен 64: после добавления \(m\) элементов получено \(\lceil m/64\rceil\) приращений.

### 3.3 Отображение «рабочая группа → ассет»: поиск по префиксам

В пакетном плоском отборе (§5.7) нужно запустить **одним** dispatch все группы всех \(A\) ассетов, у каждого свой объём работы \(w_a\) (групп). Пусть \(E_a=\sum_{j\le a}w_j\) — префиксные суммы (конец диапазона ассета \(a\)). Рабочая группа с глобальным номером \(g\) принадлежит ассету

\[
a(g)=\min\{a:\;E_a>g\},\qquad g_{\text{in}}=g-E_{a-1}\;(E_{-1}=0).
\]

Это нижняя граница по строго большим значениям, поэтому нулевые ассеты (с повторяющимся \(E\)) пропускаются сами. Поиск бинарный: \(\lceil\log_2A\rceil\) чтений таблицы на группу.

### 3.4 Ёмкость выходного буфера

Выходной буфер команд имеет фиксированную ёмкость, а число прошедших кластеров зависит от камеры. Нужна **доказуемая** верхняя граница. Для сегмента (ассет, слот материала) движок берёт число листьев этого слота. Идея: LOD-разрез строится так, что при каждом укрупнении \(c\) дочерних кластеров группы заменяются \(p\le c\) выходами, поэтому размер разреза не превосходит числа листьев (формулировка условий — в `ComputeSlotCutBounds`, `src/engine/virtualGeometryModule/runtime/virtualGeometrySelection.cpp:L144-L205`). Если условия не доказаны, берётся число всех кластеров слота. Ёмкость сегмента равна границе, умноженной на число экземпляров батча (`src/engine/renderModule/virtualGeometry/virtualGeometryRenderer.cpp:L907-L920`).

### 3.5 Плоский и иерархический отбор

Пусть в кадре \(I\) видимых экземпляров ассета, в ассете \(C\) кластеров всех уровней, а размер разреза \(S\ll C\).

- **Плоский отбор:** работа \(T_{\text{flat}}\propto I\cdot C\) (каждая пара тестируется целиком).
- **Иерархический:** работа \(T_{\text{hier}}\propto I\cdot V\), где \(V\) — число посещённых узлов BVH над кластерами. При хорошем отсечении \(V\) порядка \(S\cdot\log C\), но добавляются очередь кандидатов, финализация и четыре dispatch вместо одного на ассет.

Выбор зависит от \(C/V\) и накладных расходов. Поэтому в движке иерархический режим выключен по умолчанию с комментарием «Opt-in until traversal has demonstrated a full-frame benefit on the target scene» (`src/engine/renderModule/virtualGeometry/virtualGeometryRenderer.h:L64-L65`).

## 4. Алгоритм по шагам

**GpuScene, один кадр** (на корзину `(меш, материал)`):

1. CPU собирает снимок всех подходящих экземпляров и сравнивает каждый с постоянной строкой (`memcmp`); изменившиеся индексы идут в список dirty.
2. Dirty-индексы сортируются, склеиваются в непрерывные диапазоны и загружаются в буфер строк.
3. CPU записывает в буфер аргументов `{IndexCount, 0, 0, 0, 0}` (счётчик экземпляров обнулён).
4. Dispatch \(\lceil\text{rows}/64\rceil\) групп: поток читает строку, делает тесты пирамиды и (с историей) HZB, прошедший берёт слот `atomicAdd(InstanceCount,1)` и пишет свою матрицу.
5. Барьер. `drawIndexedIndirect`: GPU читает `InstanceCount` из буфера аргументов.

**Кластеры виртуальной геометрии:**

```text
instanceCull:   по экземпляру: frustum; slot = atomicAdd(Dispatch[asset].Y); Visible[slot] = i
clusterCull:    dispatchIndirect(Dispatch[asset])   # X = кластеры/64, Y = видимые экземпляры
  в группе: lod-разрез + frustum + cone + окклюзия -> emit?, slot материала
  shared: sSlotCount[slot] += 1 (локальный номер)
  barrier
  один поток на слот: base[slot] = atomicAdd(BatchCount[slotBatch], sSlotCount[slot])
  barrier
  emit: Commands[segment.first + base[slot] + local] = {IndexCount,1,IndexOffset,0,draw}
  барьер -> drawIndexedIndirectCount(Commands, Counts, max = capacity)
```

```mermaid
flowchart LR
    subgraph CPU
      S["Снимок экземпляров"] --> D["dirty-диапазоны"]
    end
    D --> R[("Строки InstanceGpu<br/>постоянный SSBO")]
    R --> C["cull.comp: 1 поток = 1 экземпляр"]
    C -->|"atomicAdd"| V[("Visible.Rows")]
    C -->|"atomicAdd"| A[("Arguments.InstanceCount")]
    A --> I["drawIndexedIndirect"]
    V --> I
```

## 5. Как это сделано в IkigaiEngine

### 5.1 GpuScene: постоянные строки и dirty-загрузка

Для каждой пары `(MeshInterface*, MaterialInterface*)` создаётся `Bin` с вектором строк, списком свободных слотов, списком dirty и картой слотов с ключом `(Owner, Lod, Material, Mesh)` (`src/engine/renderModule/gpuScene.cpp:L63-L77`). Строка `InstanceGpu` занимает 208 байт и содержит текущую и предыдущую матрицы, сферы и индексы LOD (`src/engine/renderModule/gpuScene.cpp:L31-L38`). На каждом кадре снимок сравнивается со строкой побайтово (`src/engine/renderModule/gpuScene.cpp:L460-L469`):

```cpp
		auto& row = bin.Rows[slot->second];
		row.LastSeen = state.Frame;
		const auto& transform = instance.Transform;
		const InstanceGpu data { { MATH::Matrix4f::Transpose(transform.World), MATH::Matrix4f::Transpose(transform.PreviousWorld), transform.Tint },
			PackBounds(instance.ModelBounds), PackBounds(instance.MeshBounds), { lodIndex, instance.Lod, materialId, row.Data.Lod[3] },
			PackBounds(instance.Mesh->getBoundingSphere()) };
		if (std::memcmp(&row.Data, &data, sizeof(data)) != 0) {
			row.Data = data;
			bin.Dirty.push_back(slot->second);
		}
		return true;
```

Слоты, не виденные в этом кадре, получают `ModelBounds.w = -2`, попадают в свободный список и в dirty (`src/engine/renderModule/gpuScene.cpp:L544-L554`); шейдер отбрасывает такие строки по `ModelBounds.w < -1.0` (`assets_packs/gpu_cull/shaders/render/ordinary/cullShared.glsl:L125`). Ёмкость растёт степенью двойки не меньше 16, при росте вся корзина перезаливается (`src/engine/renderModule/gpuScene.cpp:L565-L571`). Загрузка идёт непрерывными диапазонами (`src/engine/renderModule/gpuScene.cpp:L116-L126`):

```cpp
		std::vector<T> data;
		for (size_t start = 0; start < dirty.size();) {
			const uint32_t first = dirty[start];
			data.clear();
			do {
				data.push_back(rows[dirty[start]].Data);
				++start;
			} while (start < dirty.size() && dirty[start] == first + data.size());
			renderer.updateStorageBufferRange(input, data.data(), data.size() * sizeof(T), first * sizeof(T));
		}
		dirty.clear();
```

!!! info "Вывод"
    «GPU-driven» здесь относится к решению о видимости и к выдаче draw. Обход сцены остаётся на CPU: на каждом кадре `findAndSortDrawables` проходит все `ModelRenderer`, собирает снимок, а `prepare` делает \(O(\log n)\)-поиск в `std::map` и сравнение 208 байт на каждый экземпляр. Для \(10^5\) экземпляров это порядка 20 МБ побайтового сравнения за кадр (оценка по размеру строки). Схема из доклада Haar и Aaltonen (§7) держит сцену на GPU целиком и не трогает неизменившиеся объекты; в движке это не реализовано.

Постоянные строки и dirty-загрузка — компромисс: при полностью динамической сцене строки меняются каждый кадр и выигрыша нет, при статичной сцене CPU всё равно проходит все объекты, но не заливает данные.

### 5.2 Compute-ядро GpuScene и компактизация

Ядро одно, общее для трёх вариантов шейдера: `cullShared.glsl` включается из `cull.comp.glsl`, `cullGpuMaterials.comp.glsl` и `cullGpuGeometry.comp.glsl`, которые лишь определяют `IKIGAI_GPU_MATERIALS` и `IKIGAI_GPU_GEOMETRY` (`assets_packs/gpu_cull/shaders/render/ordinary/cull.comp.glsl:L1-L3`, `assets_packs/gpu_cull/shaders/render/ordinary/cullGpuGeometry.comp.glsl:L1-L5`). Решение принимается по стадиям: удалённая строка, сферы модели и меша против плоскостей, LOD, окклюзия (`assets_packs/gpu_cull/shaders/render/ordinary/cullShared.glsl:L102-L135`), после чего видимый поток пишет себя (`assets_packs/gpu_cull/shaders/render/ordinary/cullShared.glsl:L136-L145`):

```glsl
#ifdef IKIGAI_GPU_GEOMETRY
    const uint commandIndex = instance.Lod.w;
    const uint slot = Arguments.Rows[commandIndex].FirstInstance + atomicAdd(Arguments.Rows[commandIndex].InstanceCount, 1);
#else
    const uint slot = atomicAdd(Arguments.InstanceCount, 1);
#endif
    Visible.Rows[slot] = instance.Transform;
#ifdef IKIGAI_GPU_MATERIALS
    VisibleMaterials.Rows[slot] = instance.Lod.z;
#endif
```

Это вариант А из §3.1: **один глобальный атомик на видимый экземпляр**, в один адрес на корзину. Пакетирование в shared memory здесь не применяется, потому что внутри корзины экземпляры ничем не различаются (один меш, один материал): выигрыш давали бы только слоты, а слот один. В варианте с пулом геометрии (DX12) у каждого меша своя команда, и `FirstInstance` задаёт непересекающийся диапазон «видимых строк», поэтому атомик бьёт в адрес команды меша (`src/engine/renderModule/gpuScene.cpp:L336-L363`).

Аргументы обнуляются на CPU перед каждым dispatch (`src/engine/renderModule/gpuScene.cpp:L366-L374`):

```cpp
void GpuScene::State::record(
	Renderer& renderer, const Bin& bin, const GpuSceneDraw& output, const std::shared_ptr<TextureInterface>& hzb, CullPhase phase, CullView& view) {
	const DrawIndexedIndirectCommand args { uint32_t(bin.Mesh->getIndexCount()), 0, 0, 0, 0 };
	if (output.PooledGeometry) {
		renderer.updateStorageBufferRange(output.Arguments, bin.Commands.data(), bin.Commands.size() * sizeof(args), 0);
	}
	else {
		renderer.updateStorageBufferRange(output.Arguments, &args, sizeof(args), 0);
	}
```

Один dispatch на корзину: \(\lceil\text{rows}/64\rceil\) групп (`src/engine/renderModule/gpuScene.cpp:L395`). Это означает, что число dispatch и indirect draw растёт с числом **различных** пар `(меш, материал)`: тысяча разных ассетов даёт тысячу dispatch и тысячу indirect-вызовов. Режим с таблицей материалов (DX12) объединяет корзины по `(меш, backface, frontface)`, а с пулом геометрии и по мешам (`src/engine/renderModule/gpuScene.cpp:L472-L498`).

!!! info "Вывод"
    Две схемы по-разному отвечают на вопрос «как передать вид в шейдер между dispatch». `GpuScene` пишет один `ViewBuffer` перед каждым dispatch (`src/engine/renderModule/gpuScene.cpp:L384-L388`): это корректно, пока бэкенд снимает копию при записи (в Vulkan есть `UniformSnapshots`, `src/engine/renderModule/backends/vk/driverVk.cpp:L1029-L1032`; DX12 мы не проверяли). Виртуальная геометрия заводит пул буферов по одному на dispatch, и комментарий объясняет причину: чтобы не зависеть от версионирования `setData` (`src/engine/renderModule/virtualGeometry/virtualGeometryGpuSelection.h:L285-L288`, `src/engine/renderModule/virtualGeometry/virtualGeometryGpuSelection.cpp:L373-L380`).

### 5.3 Отрисовка и vertex pulling

После `prepare` у `GpuScene` готов список `Draw {Mesh, Material, Buffers}`; `drawGpuScene` вызывает для каждого `drawDrawable` с буферами корзины, а он ставит один indirect draw (`src/engine/renderModule/gameRenderer.cpp:L368-L373`, `src/engine/renderModule/gameRenderer.cpp:L611`):

```cpp
			render->drawIndexedIndirect(indirect->Arguments, 0, indirect->CommandCount, sizeof(DrawIndexedIndirectCommand));
```

CPU-путь пропускает такие объекты: `drawOpaque` возвращается, если `mGpuScene->contains(drawable)` (`src/engine/renderModule/gameRenderer.cpp:L1415-L1421`). Матрицы видимых экземпляров вершинный шейдер читает сам из SSBO (vertex pulling в смысле «данные экземпляра приходят не через входную сборку»). `assets/engine/shaders/render/lib/instances.glsl:L8-L14` объявляет `engine_InstanceTransforms` и берёт индекс `gl_InstanceIndex / max(shellCount, 1)`; в варианте `IKIGAI_GPU_GEOMETRY` индекс приходит атрибутом `InstancePoolIndex` (`assets/engine/shaders/render/portable/gbufferShared.vert.glsl:L19-L21`). Вершины и индексы при этом читает входная сборка как обычно.

### 5.4 Виртуальная геометрия: счётчик как размер dispatch

`vgInstanceCull` — один поток на экземпляр. Видимый выдаёт себе слот и сразу увеличивает Y индиректного dispatch (`assets_packs/virtual_geometry/shaders/virtualGeometry/vgInstanceCull.comp.glsl:L65-L66`):

```glsl
		uint slot = atomicAdd(engine_VgAssetDispatch.Words[instance.Indices.x * 4u + 1u], 1u);
		engine_VgVisibleInstances.Items[instance.Indices.y + slot] = index;
```

Начальные значения (X = число групп кластеров, Y = 0, Z = 1) заливает CPU, поэтому `dispatchIndirect(instanceDispatch, dispatchOffset)` запускает кластерный проход ровно по видимым экземплярам (`src/engine/renderModule/virtualGeometry/virtualGeometryGpuSelection.cpp:L558-L566`, `src/engine/renderModule/virtualGeometry/virtualGeometryGpuSelection.cpp:L481`). Тот же приём применён для списка окклюдированных экземпляров: X растёт, когда номер слота кратен 64 (`assets_packs/virtual_geometry/shaders/virtualGeometry/vgInstanceCull.comp.glsl:L56-L60`). Обратная связь с CPU не нужна, но буфер аргументов обязан иметь флаг `INDIRECT` и обнуляться каждый кадр (`src/engine/renderModule/virtualGeometry/virtualGeometryGpuSelection.cpp:L582-L590`).

### 5.5 Пакетирование через shared memory

Все потоки группы относятся к одному экземпляру (`gl_WorkGroupID.y`), а соседние кластеры обычно делят материал. Поэтому здесь работает вариант Б (`assets_packs/virtual_geometry/shaders/virtualGeometry/vgClusterCullPass.glsl:L182-L202`):

```glsl
				if (!culled) {
					emit = true;
					slot = cluster.MaterialSlot;
					batch = engine_VgSlotBatches.Items[instance.Indices.z + slot] + segmentOffset;
					if (slot < VG_LOCAL_SLOTS) {
						localOffset = atomicAdd(sSlotCount[slot], 1u);
					}
					else {
						localOffset = atomicAdd(engine_VgBatchCounts.Items[batch], 1u);
					}
				}
			}
		}
		barrier();
		for (uint slotIndex = local; slotIndex < min(VG_LOCAL_SLOTS, instance.Draw.z); slotIndex += VG_CLUSTER_GROUP_SIZE) {
			if (sSlotCount[slotIndex] != 0u) {
```

Третий шаг (после второго `barrier()`): поток читает `sSlotBase[slot] + localOffset`, проверяет `drawInSegment < segment.y` и пишет пять слов команды (`assets_packs/virtual_geometry/shaders/virtualGeometry/vgClusterCullPass.glsl:L203-L229`). Общее число глобальных атомиков равно числу пар (группа, слот с прошедшими) — это ровно \(A^B_{\text{glob}}\) из §3.1. Слоты \(\ge32\) идут по медленному пути с глобальным атомиком на кластер (`assets_packs/virtual_geometry/shaders/virtualGeometry/vgClusterCullPass.glsl:L68-L71`, `:L189-L191`).

**Единый поток управления перед барьером.** `barrier()` требует, чтобы его выполнили все потоки группы. Поэтому в шейдере нет раннего `return` между первым и последним барьером: поток вне диапазона (`clusterIndex >= count`) не выходит, а просто получает `testCluster = false`, и даёт нулевой вклад. Единственный ранний выход стоит до первого барьера и одинаков для всей группы (комментарий «All lanes take the same branch before the first workgroup barrier», `assets_packs/virtual_geometry/shaders/virtualGeometry/vgClusterCullPass.glsl:L80`; `return` по `groupInAsset` в пакетном варианте тоже зависит только от `gl_WorkGroupID`, `:L93-L96`).

### 5.6 Команды, записи и indirect draw со счётчиком

Команда пишется пятью словами, а запись `VgDraw {instance, cluster, lodLevel, groupId}` лежит в отдельном буфере (`assets_packs/virtual_geometry/shaders/virtualGeometry/vgClusterCullPass.glsl:L207-L215`):

```glsl
				engine_VgDrawCommands.Words[word + 0u] = cluster.IndexCount;
				engine_VgDrawCommands.Words[word + 1u] = 1u;
				engine_VgDrawCommands.Words[word + 2u] = cluster.IndexOffset;
				engine_VgDrawCommands.Words[word + 3u] = 0u;
				// FirstInstance = global draw index: the instance-rate stream of vgGBuffer.vert.glsl turns it into the record index.
				engine_VgDrawCommands.Words[word + 4u] = draw;
				engine_VgDrawRecords.Items[draw] = uvec4(instance.Draw.x, clusterIndex, cluster.LodLevel, cluster.GroupId);
```

Откуда вершинный шейдер знает, какому экземпляру и кластеру принадлежит текущая команда? Через `FirstInstance`. Движок создаёт «тождественный» буфер `[0,1,2,...]` и подключает его как поток `PerInstance` (`src/engine/renderModule/virtualGeometry/virtualGeometryGpuSelection.cpp:L316-L320`, раскладка `src/engine/renderModule/virtualGeometry/virtualGeometryRenderer.cpp:L216-L222`). Для команды с `InstanceCount = 1` атрибут `DrawIndex` равен `identity[FirstInstance] = draw`, а шейдер использует его как индекс записи (`assets_packs/virtual_geometry/shaders/virtualGeometry/vgGBuffer.vert.glsl:L61-L62`). Причина выбора в заголовке шейдера: на DX12 `SV_InstanceID` не включает `StartInstanceLocation`, а чтение instance-rate атрибута его учитывает (`assets_packs/virtual_geometry/shaders/virtualGeometry/vgGBuffer.vert.glsl:L2-L5`).

Рисует сегмент `drawIndexedIndirectCount`: буфер счётчиков заполнял атомик из шейдера, а `maxDrawCount` равен ёмкости сегмента (`src/engine/renderModule/virtualGeometry/virtualGeometryRenderer.cpp:L1226-L1228`). Атомик увеличивает счётчик **до** проверки ёмкости, поэтому значение в буфере может превысить ёмкость; API берёт минимум из счётчика и `maxDrawCount`, а лишние команды в буфер не записаны (проверка `drawInSegment < segment.y`, `assets_packs/virtual_geometry/shaders/virtualGeometry/vgClusterCullPass.glsl:L206`, переполнение считается в `VG_STAT_OVERFLOW`, `:L224-L228`).

Ёмкость каждого сегмента доказана заранее (§3.4), а сумма ограничена `MaxDrawIndirectCount` устройства; иначе кадр отдаётся CPU-пути (`src/engine/renderModule/virtualGeometry/virtualGeometryRenderer.cpp:L907-L920`).

### 5.7 Плоский, пакетный и иерархический отбор

**Плоский (по умолчанию).** Для каждого ассета свой `dispatchIndirect`: X — кластеры, Y — видимые экземпляры (`src/engine/renderModule/virtualGeometry/virtualGeometryGpuSelection.cpp:L464-L483`). Число dispatch равно числу ассетов кадра.

**Пакетный (`BatchedFlatSelection`, выключен по умолчанию).** Если в кадре не меньше трёх ассетов, ни один не стриминговый и суммарный буфер кластеров не больше 64 МиБ, кластеры всех ассетов копируются в общий буфер (`src/engine/renderModule/virtualGeometry/virtualGeometryGpuSelection.cpp:L175-L231`). Расписание строит один поток шейдера, пробегающий таблицу ассетов (`assets_packs/virtual_geometry/shaders/virtualGeometry/vgFlatSchedule.comp.glsl:L22-L37`):

```glsl
	for (uint asset = 0u; asset < VgCullView.Pass.y; ++asset) {
		uvec4 instanceDispatch = engine_VgAssetDispatch.Items[asset];
		total.x += instanceDispatch.x * instanceDispatch.y;
		if (post) {
			uint count = min(engine_VgOccludedClusterCounts.Items[asset], engine_VgFlatAssets.Items[asset].Limits.x);
			total.y += (count + 63u) / 64u;
		}
		engine_VgFlatPrefix.Ends[asset] = total;
	}
```

Затем **один** `dispatchIndirect` запускает все группы, а каждая группа находит ассет бинарным поиском по `Ends` — это отображение из §3.3 (`assets_packs/virtual_geometry/shaders/virtualGeometry/vgFlatSelection.glsl:L19-L40`). Число dispatch падает с \(A\) до двух (расписание плюс отбор). Цена: последовательный проход одного потока по таблице \(A\) ассетов (маленькая, но однопоточная), общий буфер кластеров. Диспатч «складывается» в 2D с шириной не больше 32768 (`src/engine/renderModule/virtualGeometry/virtualGeometryGpuSelection.cpp:L76`, `:L181`).

**Иерархический (`HierarchyTraversal`, выключен).** BVH строится над кластерами всех уровней и отбрасывает целые поддеревья по консервативным границам ошибки и пирамиды. Параметры: лист до 8 кластеров, деление по самой длинной оси с предварительной группировкой по `LodLevel` (`src/engine/virtualGeometryModule/runtime/virtualGeometryHierarchy.cpp:L98-L121`). Четыре dispatch на ассет (обход, финализация, выдача, плоский откат) и очередь кандидатов ёмкостью до \(2^{20}\) (`src/engine/renderModule/virtualGeometry/virtualGeometryGpuSelection.cpp:L486-L535`, `:L69-L70`). Переполнение очереди или бюджета посещений не ломает корректность: ассет и фаза откатываются на плоский путь (`assets_packs/virtual_geometry/shaders/virtualGeometry/vgHierarchyFinalize.comp.glsl:L21-L38`).

!!! warning "Не подтверждено"
    Выигрыш пакетного режима и иерархического обхода в кадре не измерялся, а тестов VG для проверки эквивалентности разрезов в текущем дереве нет (поиск `virtualGeometry`/`vmesh` в `testModule/` пуст). Подтверждено только то, что код реализует описанную схему.

!!! bug "Подозрение"
    Комментарий в `assets_packs/virtual_geometry/shaders/virtualGeometry/vgCullCommon.glsl:L6` называет размер `VgCullInstance` 176 байтами, тогда как C++-структура фиксирована в 240 байт (`src/engine/renderModule/virtualGeometry/virtualGeometryGpuSelection.h:L53`), и GLSL-структура из 15 `vec4` дает те же 240. Похоже, комментарий устарел. Влияния на поведение нет, но при правке раскладки он собьёт с толку.

## 6. Стоимость

| Статья | GpuScene | Кластеры VG |
|---|---|---|
| CPU за кадр | \(O(N)\) обход сцены, \(O(\log n)\) поиск в `map`, `memcmp` 208 Б на экземпляр | \(O(N)\) сбор экземпляров, заливка 240 Б на экземпляр |
| Dispatch за кадр | по одному на корзину (+ постпроход) | по одному на ассет (или 2 в пакетном режиме), 4 на ассет в иерархии |
| Глобальные атомики | один на видимый экземпляр | один на (группа, слот) |
| Память на строку | 208 Б вход + 144 Б `InstanceTransform` выход + 4 Б `Rejected` | 96 Б кластера + 20 Б команда + 16 Б запись на видимый кластер |
| Порядок вывода | недетерминирован | недетерминирован |

Чтение входа GPU: за один проход читаются все строки корзины, то есть \(208\,N\) байт. Для \(N=10^5\) экземпляров это около 21 МБ (оценка, шина GPU переносит такое за доли миллисекунды).

Для плоского VG-пути работа \(\propto I\cdot C\): при 1М треугольников на меш и кластерах по 128 треугольников получается около 16 тыс. кластеров всех уровней, 100 экземпляров дают 1.6 млн потоков (оценка из урока [C5.5](screen-space-error.md)). Загрузка 96 Б кластера целиком, при том что LOD-тесту нужны около 40 Б, увеличивает трафик.

Движок измеряет GPU-время стадий через `GpuStageProfiler` (`Measure(profiler, "VgInstanceCull")`, `src/engine/renderModule/virtualGeometry/virtualGeometryGpuSelection.cpp:L609-L623`) и ведёт статистику на GPU (`VG_STAT_*`, `assets_packs/virtual_geometry/shaders/virtualGeometry/vgCullCommon.glsl:L62-L87`): число экземпляров, LOD-кластеров, видимых кластеров, переполнений. Замеры миллисекунд в репозитории не приводятся, кроме комментария про заливку счётчиков: на 64 драконах DX12 Release `record()` занимал 1.2 мс с двумя `fillBuffer` и 0.05 мс без них (`src/engine/renderModule/virtualGeometry/virtualGeometryGpuSelection.cpp:L582-L584`).

## 7. Альтернативы и современная практика

!!! abstract "Теория"
    - **Кластеры и GPU-culling в играх.** U. Haar, S. Aaltonen, «GPU-Driven Rendering Pipelines», SIGGRAPH 2015, курс «Advances in Real-Time Rendering in Games» (Assassin's Creed Unity): сцена целиком в GPU-буферах, меши разбиты на небольшие кластеры, на GPU отсекаются кластеры (пирамида, задняя сторона по конусу нормалей, HZB), результат уходит в multi-draw indirect; двухфазная окклюзия (урок C5.3).
    - **Compute вместо fixed-function.** G. Wihlidal, «Optimizing the Graphics Pipeline with Compute», GDC 2016 (Frostbite): отсечение кластеров, отсев мелких и вырожденных треугольников перед растеризацией, компактизация индексных буферов, подробно об экономии на накладных расходах конвейера.
    - **Nanite.** B. Karis, R. Stubbe, G. Wihlidal, «A Deep Dive into Nanite Virtualized Geometry», SIGGRAPH 2021: иерархическое отсечение с очередью и persistent threads, отдельный программный растеризатор для мелких треугольников.
    - **API.** `vkCmdDrawIndexedIndirectCount` (ядро Vulkan 1.2), `ExecuteIndirect` в D3D12 (сигнатура команды умеет менять константы корня на каждый draw, что даёт `DrawID` без instance-rate потока), расширение `VK_EXT_device_generated_commands`, mesh/amplification shaders, work graphs в D3D12.
    - **Стабильная компактизация.** Скан вместо атомиков (§3.1) даёт детерминированный порядок и часто лучше масштабируется, но стоит лишнего прохода.

**Как выбирать.** Если число отдельных мешей мало, а экземпляров много (трава, камни), одной корзины с одним atomicAdd достаточно, и это случай `GpuScene`. Когда объектов-команд десятки тысяч (кластеры), нужны пакетирование на группу или скан, и ёмкость буферов должна быть доказана заранее: переполнение надо уметь переживать (счётчики `VG_STAT_OVERFLOW`, откат на CPU). Иерархия оправдывается, когда плоский перебор \(I\cdot C\) упирается в пропускную способность, а не в число dispatch. Для обучения плоский путь ценен тем, что весь отбор помещается в один шейдер без очередей.

## 8. Упражнения

1. **Число атомиков (на бумаге).** Для ассета с 16000 кластерами, 3 слотами материала и 100 экземплярами посчитайте число глобальных атомиков в варианте А (по числу прошедших при \(p=0.1\)) и в варианте Б (по формуле §3.1, \(\bar s=1.5\)). Затем выведите условие, при котором \(A^B_{\text{glob}}=A^A_{\text{glob}}\), и объясните, когда оно достижимо.
2. **Поиск по префиксам.** Таблица \(E=(0,0,6,6,10)\) — пять ассетов, у первых двух работы нет. Для групп \(g=0,5,6,9,10\) найдите \((a,g_{\text{in}})\) по формуле §3.3 и сверьте с циклом бинарного поиска из `vgFlatSelection.glsl:L26-L38`. Что вернёт `vgFlatWorkgroup` для \(g=10\)?
3. **Эксперимент (в `testModule/`, без правок движка).** Напишите смоук-сцену с \(N\) экземплярами одного меша и одной группой материалов. Включите `GpuScene` через `Execution.DrivenMode = "AUTO"` и измерьте `Ordinary GPU cull` из GPU-профайлера при \(N=10^3,10^4,10^5\), а потом при \(N\) уникальных мешей. Постройте зависимость времени dispatch от числа корзин и сравните с предсказанием «число dispatch линейно по корзинам».
4. **Недетерминизм.** Опишите на бумаге сценарий, при котором недетерминированный порядок `Visible.Rows` меняет итоговое изображение (подсказка: прозрачность или равные глубины). Затем предложите, как получить стабильный порядок для одной корзины через `subgroupBallot` и `bitCount` и сколько глобальных атомиков останется.

## См. также

- [Культинг и GpuScene (E5.7)](../../engine/rendering/culling.md): корзины, фазы, история HZB.
- [Virtual geometry: GPU-отбор](../../engine/rendering/virtual-geometry-runtime.md): `vgInstanceCull`, `vgClusterCull`, пакетный и иерархический режимы.
- [Virtual geometry (обзор)](../../engine/rendering/virtual-geometry.md) и [стриминг](../../engine/rendering/virtual-geometry-streaming.md).
- Предыдущий урок: [C5.1 Frustum culling и BVH](frustum-bvh.md). Следующий: [C5.3 HZB и двухфазный occlusion culling](hzb-occlusion.md). Формула разреза: [C5.5 Экранная ошибка](screen-space-error.md).
- C2.1 [GPU pipeline](../c2-gpu/gpu-pipeline.md), C2.3 [Барьеры](../c2-gpu/barriers.md), C2.4 [Дескрипторы и bindless](../c2-gpu/descriptors-bindless.md).
