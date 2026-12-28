---
title: "C2.1 Конвейер GPU и модель исполнения"
description: "CPU и GPU как асинхронные очереди, запись и отправка команд, стадии графического конвейера, state-machine API с Dirty-битами против явных pipeline-объектов, ленивое создание PSO и дисковые кэши в IkigaiEngine"
verified_at: 1ec2e166
---

# C2.1 Конвейер GPU и модель исполнения

Это первый урок модуля C2. Он отвечает на два вопроса: почему вызов «нарисуй» на CPU не означает, что GPU что-то нарисовал, и почему современные API требуют заранее собранный pipeline state object (PSO), тогда как рендерер движка по-прежнему пишет `setShader / setDepth / draw`. Справочные описания лежат на страницах [архитектура рендера](../../engine/rendering/architecture.md), [RHI](../../engine/rendering/rhi.md) и четырёх backend-страницах. Здесь мы берём из них факты, перепроверяем их по коду на коммите `1ec2e166` и объясняем причины.

Предпосылки: общее представление об игровом цикле ([C1.1](../c1-architecture/game-loop.md)). Следующие уроки модуля: [C2.2 Кадры в полёте](frames-in-flight.md) и [C2.3 Барьеры](barriers.md).

## 1. Задача

**В общем случае.** GPU отдельный процессор со своей памятью, своим планировщиком и своим временем. CPU не вызывает GPU как функцию. Он записывает команды в буфер, а драйвер и ядро ОС позже отправляют этот буфер в аппаратную очередь. Из этого следуют две практические задачи.

1. **Скрыть асинхронность.** Нужно знать, когда ресурс снова безопасен для изменения CPU, и не простаивать, пока GPU работает (урок C2.2).
2. **Выразить состояние.** Фиксированные настройки (смешивание, глубина, culling, форматы целей) должны попасть в GPU так, чтобы драйвер мог заранее скомпилировать под них микрокод. Старые API (OpenGL) скрывают это за конечным автоматом, новые (Vulkan, D3D12, Metal) требуют явного объекта.

**В IkigaiEngine.** Рендерер должен работать на четырёх backend с одним кодом сцены. Поэтому весь контракт сделан по модели самого старого и самого гибкого API: `DriverInterface` это state machine в стиле OpenGL. Современные backend строят поверх неё pipeline-объекты лениво, в момент первого `draw`. Цена такого решения (первое обращение к новой комбинации состояний компилирует PSO прямо в кадре) и средства против неё (дисковые кэши) составляют основную часть урока.

## 2. Базовые понятия

### 2.1 CPU и GPU как две очереди

Модель «производитель - потребитель». CPU производит команды, GPU потребляет. Между ними очередь конечной длины. Пока очередь не пуста и не полна, оба работают независимо. Тот, кто опережает, упирается в границу очереди и ждёт: CPU ждёт места, GPU ждёт работы.

```mermaid
flowchart LR
    subgraph CPU["Поток-владелец рендера"]
        A["GameRenderer: runStage"] --> B["Renderer::push<br/>пакеты CommandHeader"]
    end
    B -->|"replay / flush"| C["DriverInterface<br/>setShader, setDepth, draw"]
    C -->|"нативная запись"| D["VkCommandBuffer /<br/>ID3D12GraphicsCommandList /<br/>MTLCommandBuffer"]
    D -->|"submit"| E["Аппаратная очередь GPU"]
    E --> F["Исполнение на GPU"]
    F -.->|"fence / callback"| G["GpuCompletionSource::completed"]
```

### 2.2 Четыре разных момента времени

Слово «команда» в движке означает разные вещи в разные моменты.

| Момент | Что происходит | Где в движке |
|---|---|---|
| **Запись пакета** | `Renderer::push<T>` складывает POD-пакет с кодом операции в arena-буфер. Графического API здесь ещё нет | `src/engine/renderModule/render.h:L260-L272` |
| **Воспроизведение** | Пакеты по `switch (OpCode)` превращаются в вызовы `DriverInterface`. Драйвер пишет нативный command buffer | `src/engine/renderModule/render.cpp:L261-L276` |
| **Отправка** | Нативный буфер уходит в очередь: `vkQueueSubmit`, `ExecuteCommandLists`, `commit` | `src/engine/renderModule/backends/vk/driverVk.cpp:L1044-L1075` |
| **Исполнение** | GPU выполняет команды, возможно, через десятки миллисекунд | не наблюдается напрямую, только через токены (C2.2) |

Первое и второе разделены намеренно: режимы `DEFERRED / THREADED / PIPELINED` отличаются только тем, когда и на каком потоке происходит воспроизведение ([архитектура](../../engine/rendering/architecture.md), раздел 6).

!!! abstract "Теория"
    Разделение записи и исполнения это command pattern. Для обзора того, как индустрия размещает запись на нескольких потоках, см. Natalya Tatarchuk, «Destiny's Multithreaded Rendering Architecture», GDC 2015. В IkigaiEngine вариант простейший: линейный буфер без сортировки и без перестановки пакетов.

### 2.3 Стадии графического конвейера

Один draw проходит последовательность стадий. Часть из них программируемая (шейдеры), часть фиксированная.

| Стадия | Тип | Что делает |
|---|---|---|
| Input assembly | фикс. | читает индексы и вершинные атрибуты |
| Vertex shader | прогр. | преобразует вершину (`ShaderType::VERTEX`) |
| Tessellation control / evaluation | прогр., опц. | делит патчи (`TESSELLATION_CONTROL`, `TESSELLATION_EVALUATION`) |
| Geometry shader | прогр., опц. | пересоздаёт примитивы (`GEOMETRY`) |
| Растеризация | фикс. | треугольник -> фрагменты, culling, viewport, scissor |
| Early depth/stencil test | фикс. | отбрасывает фрагменты до шейдера |
| Fragment shader | прогр. | считает цвет (`FRAGMENT`) |
| Late depth/stencil, blending, запись в цели | фикс. | сравнение глубины, смешивание, запись |

Перечень типов шейдеров движка находится в `src/engine/renderModule/backends/interface/reflectionStructs.h:L11-L21` (кроме перечисленных там ещё `COMPUTE` и стадии ray tracing). Compute-шейдер идёт отдельным путём без фиксированных стадий.

Названия стадий нужны не для красоты: именно они подставляются в барьеры. Например, ручной барьер движка при переходе из `eDepthStencilReadOnlyOptimal` использует маску `eEarlyFragmentTests | eLateFragmentTests` для глубины и `eVertexShader | eFragmentShader` для сэмплирования (`src/engine/renderModule/backends/vk/helpers.cpp:L181-L185`). Подробно это разобрано в [C2.3](barriers.md).

!!! abstract "Теория"
    Устройство аппаратного конвейера и очередей между стадиями разобрано в серии Fabian Giesen, «A trip through the Graphics Pipeline 2011» (блог, 2011). Номенклатуру стадий в Vulkan задаёт спецификация Khronos, раздел «Pipeline Stages».

### 2.4 Две модели состояния

**Immediate state machine (OpenGL).** Состояние глобально и изменяемо: `glEnable(GL_DEPTH_TEST)`, `glBlendFunc(...)`. Драйвер сам решает, когда и как превратить текущее состояние в аппаратные регистры или микрокод. Любой `draw` потенциально приводит к перекомпиляции шейдера «на лету» (в старых драйверах это основной источник непредсказуемых заиканий).

**Explicit pipeline object (Vulkan, D3D12, Metal).** Всё состояние, влияющее на микрокод, собирается в один объект PSO. Его создают заранее, привязывают командой `bindPipeline` / `SetPipelineState` / `setRenderPipelineState`, и привязка дешёвая. Зато создание PSO (компиляция шейдера в ISA конкретного GPU) стоит от миллисекунд до сотен миллисекунд.

Современные API оставляют часть состояния динамической (viewport, scissor, а с расширениями и depth/blend), чтобы число PSO не росло комбинаторно. Какая часть вынесена в PSO, а какая динамическая, определяет API и расширения. Это важно для §3.2.

### 2.5 Hitch и pipeline cache

**Hitch** (заикание) кадр, в котором случился длинный синхронный вызов на CPU. Для PSO это `vkCreateGraphicsPipelines` или `CreateGraphicsPipelineState` в середине записи кадра. Игрок видит единичный долгий кадр при первом появлении материала или пасса.

**Pipeline cache** сериализованный кэш скомпилированных объектов. Vulkan называет его `VkPipelineCache`, D3D12 `ID3D12PipelineLibrary`. Он не устраняет первую компиляцию в жизни установки, но переносит её через перезапуски: при следующем запуске создание PSO сводится к загрузке готового блоба.

## 3. Математика

### 3.1 Период кадра при последовательной и перекрытой работе

Обозначения: \(c\) время записи кадра на CPU, \(g\) время исполнения кадра на GPU, \(P\) период кадра (обратная величина частоты кадров), \(N\) число кадров, одновременно занимающих очередь («кадры в полёте»).

Если CPU после отправки ждёт GPU (\(N = 1\)), то CPU и GPU работают по очереди и

\[
P_{\text{serial}} = c + g .
\]

Если CPU может записывать кадр \(k+1\), пока GPU исполняет кадр \(k\), то в установившемся режиме каждый из двух процессоров загружен независимо, и частоту задаёт более медленный:

\[
P_{\text{overlap}} = \max(c, g) .
\]

Выигрыш \(P_{\text{serial}} / P_{\text{overlap}} = (c+g)/\max(c,g) \le 2\), равенство при \(c = g\). Строгий вывод с учётом конечного \(N\) и связью с латентностью дан в [C2.2](frames-in-flight.md) (закон Литтла).

В IkigaiEngine оба режима существуют: вне `PIPELINED` Vulkan и DX12 в `submit()` вызывают `presentFrame(); waitForPresentedFrame(); finishPresent();`, то есть CPU ждёт fence каждый кадр (`src/engine/renderModule/backends/vk/driverVk.cpp:L3154-L3158`, `src/engine/renderModule/backends/dx12/driverDx12.cpp:L1253-L1257`).

### 3.2 Размер пространства PSO

Ключ PSO это кортеж полей. Верхняя оценка числа возможных объектов равна произведению мощностей компонент ключа. Пусть \(S\) число шейдерных программ, \(F\) число комбинаций форматов целей, \(L\) число вершинных раскладок, а \(B\), \(D\), \(C\) числа вариантов смешивания, глубины и culling.

\[
|\text{PSO}_{\text{DX12}}| \;\le\; S \cdot F \cdot L \cdot B \cdot D \cdot C \cdot \dots,
\qquad
|\text{PSO}_{\text{VK}}| \;\le\; S \cdot F \cdot L \cdot T ,
\]

где \(T\) число топологий, а многоточие означает остальные поля. Во втором выражении \(B\), \(D\), \(C\) отсутствуют, если эти настройки вынесены в динамическое состояние.

Иллюстративный пример (числа выдуманы для масштаба, **не измерены на движке**): \(S=200\), \(F=6\), \(L=4\), \(B=5\), \(D=4\), \(C=3\), \(T=3\). Тогда оценка DX12 равна \(200\cdot6\cdot4\cdot5\cdot4\cdot3 = 288\,000\), оценка Vulkan (с динамическим blend/depth/cull) равна \(200\cdot6\cdot4\cdot3 = 14\,400\). Фактически достижимо лишь малое подмножество, но верхняя оценка показывает, зачем стремятся вынести настройки из ключа.

### 3.3 Стоимость Dirty-битов

Пусть между двумя draw вызывается \(n\) сеттеров состояния, из которых реально меняют значение \(m \le n\) различных настроек, а стоимость одного нативного вызова равна \(t_{api}\). Без отложенного применения стоимость равна \(n\,t_{api}\), с Dirty-битами она равна \(m\,t_{api} + n\,t_{bit}\), где \(t_{bit}\) стоимость установки бита (одна запись в `std::bitset`, порядка наносекунды). Выигрыш растёт, когда рендерер много раз пишет одно и то же значение. Применение выполняется один раз перед draw, а не при каждом `setX`.

### 3.4 Бюджет hitch

Пусть за сессию встречено \(M\) различных PSO, время компиляции одного равно \(t_{comp}\), время загрузки из кэша \(t_{load}\), \(\rho\) доля попаданий в дисковый кэш. Суммарная добавка к времени кадров

\[
\Delta T = M\,\big[(1-\rho)\,t_{comp} + \rho\,t_{load}\big].
\]

Каждое слагаемое приходится на конкретный кадр, поэтому худший кадр равен \(\max_i\) этих слагаемых плюс базовое время кадра. При \(\rho=1\) остаётся \(M\,t_{load}\), и \(t_{load} \ll t_{comp}\). Это объясняет полезность кэша: он не уменьшает \(M\), он уменьшает цену каждого обращения.

## 4. Алгоритм по шагам

Общая схема лениво собираемого PSO в state-machine драйвере:

```text
setShader(s):        state.shader = s                     // O(1), нативных вызовов нет
setDepth/Blend/...:  state.depth = d; dirty.set(DEPTH)    // O(1)
setFrameBuffer(fb):  state.framebuffer = fb

draw(count):
  1. key = BuildKey(state)              // шейдер, форматы целей, раскладка, топология, ...
  2. if key == boundKey: goto 5         // быстрый путь
  3. pso = cache.find(key)
     if not found:
         pso = DiskCacheLoad(hash(key)) or Compile(key)   // дорого: hitch
         cache.insert(key, pso)
  4. bind(pso); boundKey = key
  5. for each dirty bit not baked into the PSO: apply (viewport, scissor, ...)
  6. flush resources (descriptors, textures, buffers)
  7. record native draw
```

Шаги 1-2 выполняются на каждом draw, шаг 3 только при смене ключа, компиляция только при первой встрече ключа за всю историю кэша.

## 5. Как это сделано в IkigaiEngine

### 5.1 Рендерер записывает ту же state machine

Набор кодов операций зеркалит сеттеры `DriverInterface`: `SET_SHADER`, `SET_BLEND`, `SET_DEPTH`, `SET_CULL`, `SET_FRAMEBUFFER`, `DRAW`, `DRAW_INDEXED` и так далее, плюс `LAMBDA` для всего остального (`src/engine/renderModule/commands/renderCommand.h:L8-L58`). Таким образом даже промежуточное представление не знает о PSO: у него нет ни объекта pipeline, ни его дескриптора.

!!! info "Вывод"
    Это сознательный компромисс. Код сцены и `RenderGraphPipeline` остаются одним и тем же для всех backend, а стоимость современных API переносится внутрь драйвера (вычисление ключа на каждом draw, ленивое создание PSO). В [RHI](../../engine/rendering/rhi.md) это записано как «state-machine в стиле OpenGL, поверх которого VK / DX12 / Metal лениво собирают pipeline state».

### 5.2 Dirty-биты в базовом классе

Базовый класс хранит 12 флагов. Последние строки перечисления (`src/engine/renderModule/backends/interface/driverInterface.h:L114-L123`; первые шесть, `VIEWPORT` ... `INDEX_BUFFER`, стоят выше):

```cpp
		DEPTH,
		STENCIL,
		BLENDING,
		CULLING,
		TRIANGULATION_ORDER,

		PIPELINE,

		SIZE
	};
```

Флаги лежат в `std::bitset` (`:L131`), методы `setDirty / clearDirty / isDirty` занимают `:L149-L157`. В базовом классе бит `PIPELINE` взводят только `setVertexStreams` при смене раскладки и `resetVertexStreams` (`:L194-L211`).

OpenGL использует флаги так, как описано в §3.3. Каждый блок `applyState()` начинается с `isDirty`, сразу сбрасывает бит и вызывает `glEnable/glDepthFunc/...` (`src/engine/renderModule/backends/gl/driverGl.cpp:L611-L622`). У GL нет PSO, весь `applyState` занимает `:L592-L715`.

!!! warning "Поправка к странице RHI"
    В [RHI](../../engine/rendering/rhi.md) сказано, что бит `Dirty::PIPELINE` «как раз сигнализирует, что ключ PSO изменился». По коду это верно только частично. В Vulkan `PIPELINE` взводят `invalidateCommandState` (начало кадра, `src/engine/renderModule/backends/vk/driverVk.cpp:L978-L994`), конец `dispatch` (`:L3082`), ray tracing (`src/engine/renderModule/backends/vk/rayTracingVk.cpp:L1165`) и `setVertexStreams`. То есть бит означает «принудительно перепривяжи pipeline», а изменение ключа обнаруживается сравнением полного ключа на каждом draw (см. §5.3). В DX12, Metal и GL бит `PIPELINE` вообще не читается (поиск `Dirty::PIPELINE` по этим каталогам пуст).

### 5.3 Vulkan: структурный ключ, `std::map`, динамическое состояние

`graphicsPipelineKey` строит ключ из идентификатора и поколения шейдера, handle `VkPipelineLayout`, топологии, форматов цветовых целей и глубины и, если шейдер не использует vertex pulling, вершинной раскладки (`src/engine/renderModule/backends/vk/driverVk.cpp:L1611-L1632`, структура - `src/engine/renderModule/backends/vk/driverVk.h:L258-L270`). Форматы лежат в `SmallVector<vk::Format, 8>` (`:L248-L256`), то есть построение ключа не обращается к куче. Функция привязки (`src/engine/renderModule/backends/vk/driverVk.cpp:L1634-L1647`):

```cpp
void DriverVk::EnsureGraphicsPipelineState(vk::raii::CommandBuffer& cmdlist) {
	const auto key = graphicsPipelineKey();
	if (!isDirty(Dirty::PIPELINE) && mBoundPipelineKey == key) {
		return;
	}
	clearDirty(Dirty::PIPELINE);

	auto state = mStates.find(key);
	if (state == mStates.end()) {
		state = mStates.emplace(key, createState(mCurrentState)).first;
	}
	cmdlist.bindPipeline(vk::PipelineBindPoint::eGraphics, *state->second);
	setDirty(Dirty::VERTEX_BUFFER);
	mBoundPipelineKey = key;
```

Шаги из §4 легко узнать: построение ключа (шаг 1), быстрый путь `mBoundPipelineKey == key` (шаг 2), поиск и создание (шаг 3), `bindPipeline` (шаг 4). `mStates` это упорядоченный `std::map` с трёхсторонним сравнением (`:L273`), поэтому промах стоит \(O(\log M)\) сравнений ключей.

**Что вынесено из ключа.** `createState` объявляет динамическими viewport, scissor, топологию, ширину линий, cull mode, front face, stride вершинных биндингов, depth test/compare/write и stencil test, а при наличии цветовых вложений ещё маску записи, уравнение и включение смешивания (`src/engine/renderModule/backends/vk/driverVk.cpp:L1279-L1291`):

```cpp
	std::vector<vk::DynamicState> dynamic_states = { vk::DynamicState::eViewport, vk::DynamicState::eScissor, vk::DynamicState::ePrimitiveTopology,
		vk::DynamicState::eLineWidth, vk::DynamicState::eCullMode, vk::DynamicState::eFrontFace, vk::DynamicState::eVertexInputBindingStride,
		vk::DynamicState::eDepthTestEnable, vk::DynamicState::eDepthCompareOp, vk::DynamicState::eDepthWriteEnable,
		vk::DynamicState::eStencilTestEnable };
```

Поэтому ни depth, ни blend, ни cull в ключ Vulkan не входят. Вершинный ввод динамическим не сделан: в коде стоит `TODO: use dynamic state for InputLayout` (`:L1272`), и раскладка входит в ключ.

### 5.4 DX12: все фиксированные настройки в ключе

В DX12 фиксированные настройки запечены в PSO, поэтому `PipelineKey` содержит cull mode, порядок обхода, топологию, весь depth/stencil и все шесть полей смешивания (`src/engine/renderModule/backends/dx12/driverDx12.h:L517-L549`, заполнение - `src/engine/renderModule/backends/dx12/driverDx12.cpp:L2218-L2278`). Привязка устроена так же, как в Vulkan (`:L2280-L2293`):

```cpp
void DriverDx12::ensurePipelineState(bool compute) {
	const auto key = pipelineKey(mCurrentState, compute);
	if (mBoundPipelineKey == key) {
		return;
	}

	IKIGAI_PROFILE_SCOPE("DX12 Resolve and Bind Pipeline");
	auto cached = mStates.find(key);
	if (cached == mStates.end()) {
		UTILS::LoadTimer timing(compute ? "compute-pipeline" : "graphics-pipeline", Config::PROFILE_LOADING, mCurrentState.mShader->mPath);
		cached = mStates.emplace(key, createNewState(mCurrentState)).first;
	}
	mCommandList->SetPipelineState(cached->second.Get());
	mBoundPipelineKey = key;
```

Разница с Vulkan состоит в том, что `Dirty::PIPELINE` не нужен вовсе: любое изменение blend/depth/cull уже меняет ключ. Это прямая иллюстрация §3.2: в DX12 тот же рендерер порождает больше различных PSO.

### 5.5 Metal и OpenGL

**Metal.** Ключ это строка, собираемая `std::ostringstream` на каждый вызов: идентификатор и поколение шейдера, число образцов, форматы глубины и цвета, раскладка, параметры tessellation и geometry, режим смешивания (`src/engine/renderModule/backends/metal/driverMetal.mm:L546-L577`). Pipeline создаётся в `ensurePipeline` вызовом `newRenderPipelineStateWithDescriptor` (`:L579`, `:L664`), compute - `newComputePipelineStateWithFunction` (`:L1007`). Глубина и cull в ключ не входят: они задаются отдельными объектами и командами encoder.

!!! bug "Подозрение"
    Построение строкового ключа через `ostringstream` на каждый draw выглядит дорогим по сравнению с бинарными ключами VK и DX12 (аллокации, форматирование чисел). Это наблюдение по структуре кода, замеров нет. Metal-бэкенд на этой машине (Windows) не запускался.

**OpenGL.** PSO отсутствует. «Pipeline» это связанная программа, а состояние применяется в `applyState` (§5.2). Загрузка бинарных программ `glProgramBinary` присутствует только внутри блока комментариев (`src/engine/renderModule/backends/gl/shaderGl.cpp:L611-L863`, см. [backend-opengl](../../engine/rendering/backend-opengl.md)), поэтому драйверный кэш GL от движка не управляется.

### 5.6 Ленивое создание и дисковые кэши

Сводка по backend (все ссылки проверены на `1ec2e166`):

| Backend | Создание PSO | Что в ключе, а что нет | Дисковый кэш |
|---|---|---|---|
| OpenGL | нет PSO | состояние применяется через `Dirty` | не используется |
| Vulkan | при первом draw с новым ключом (`createState`, `src/engine/renderModule/backends/vk/driverVk.cpp:L1186-L1352`) | шейдер, layout, топология, форматы, раскладка; depth/blend/cull динамические | `VkPipelineCache`, `src/engine/renderModule/backends/vk/driverVk.cpp:L209-L253` |
| DX12 | при первом draw (`createNewState`, `src/engine/renderModule/backends/dx12/driverDx12.cpp:L1993-L2216`) | почти всё состояние | `ID3D12PipelineLibrary`, `src/engine/renderModule/backends/dx12/driverDx12.cpp:L259-L310` |
| Metal | при первом draw (`ensurePipeline`) | шейдер, форматы, раскладка, blend | в коде `metal/` нет `MTLBinaryArchive` (поиск пуст) |

**Vulkan.** Ключ кэша содержит `vendorID-deviceID-driverVersion-pipelineCacheUUID`, а загруженный блоб проверяется по заголовку `VkPipelineCacheHeaderVersionOne` до передачи драйверу (`src/engine/renderModule/backends/vk/driverVk.cpp:L215-L229`). Фрагмент проверки (`:L222-L229`):

```cpp
VkPipelineCacheHeaderVersionOne header {};
bool valid = bytes.size() >= sizeof(header);
if (valid) {
	std::memcpy(&header, bytes.data(), sizeof(header));
	valid = header.headerSize >= sizeof(header) && header.headerSize <= bytes.size()
		&& header.headerVersion == VK_PIPELINE_CACHE_HEADER_VERSION_ONE && header.vendorID == properties.vendorID
		&& header.deviceID == properties.deviceID && std::memcmp(header.pipelineCacheUUID, properties.pipelineCacheUUID, VK_UUID_SIZE) == 0;
}
```

Невалидный блоб игнорируется, создаётся пустой кэш; сохранение при выходе пропускается после GPU-сбоя и для блобов больше `MaxBlobBytes` = 64 MiB (`:L255-L275`, `src/engine/renderModule/backends/interface/pipelineCacheStorage.h:L9-L16`). Кэш передаётся в `createGraphicsPipeline` (`:L1334-L1335`), там же стоит `LoadTimer`.

**DX12.** `ID3D12PipelineLibrary` создаётся, только если устройство сообщает `D3D12_SHADER_CACHE_SUPPORT_LIBRARY` (`src/engine/renderModule/backends/dx12/driverDx12.cpp:L259-L270`). Имя PSO внутри библиотеки это SHA-256 от байтов всего дескриптора: корневой сигнатуры, байткода всех стадий, состояния смешивания, растеризатора, глубины, форматов (`:L130-L152`, `:L166-L255`). То есть кэш адресуется по содержимому, и смена шейдера или состояния даёт новое имя без явной инвалидации. Загрузка и сохранение (`:L2178-L2187`):

```cpp
HRESULT psoHr = !name.empty() ? mPipelineLibrary->LoadGraphicsPipeline(name.c_str(), &psoDescriptor, IID_PPV_ARGS(&result)) : E_FAIL;
if (SUCCEEDED(psoHr) && profilePipelineCache()) {
	std::cout << "PSO_DISK_CACHE backend=dx12 hit graphics\n";
}
if (FAILED(psoHr)) {
	psoHr = mDevice->CreateGraphicsPipelineState(&psoDescriptor, IID_PPV_ARGS(&result));
	if (SUCCEEDED(psoHr) && !name.empty() && SUCCEEDED(mPipelineLibrary->StorePipeline(name.c_str(), result.Get()))) {
		mPipelineLibraryDirty = true;
	}
}
```

Аналогично для compute (`:L1969-L1992`). Библиотека сериализуется на выходе, если помечена «грязной» (`:L291-L310`).

### 5.7 Горячая перезагрузка шейдеров

Ключ содержит `shaderGeneration`. После перезагрузки шейдера поколение растёт, старые PSO перестают совпадать, а `retireShaderPipelines` снимает привязку и откладывает удаление старых объектов в список кадра (`src/engine/renderModule/backends/vk/driverVk.cpp:L152-L172`). Объект нельзя удалить сразу: GPU может ещё исполнять команды, ссылающиеся на него (см. [C2.2](frames-in-flight.md)).

### 5.8 Цепочка «запись - отправка» в Vulkan и DX12

Для сравнения с §2.2: Vulkan держит по одному `VkCommandBuffer` на `Frame` (`src/engine/renderModule/backends/vk/driverVk.h:L190-L209`). `begin()` вызывает `vkBeginCommandBuffer` с флагом `eOneTimeSubmit` (`src/engine/renderModule/backends/vk/driverVk.cpp:L951-L976`), `end()` закрывает его и вызывает `submitGraphics` (`:L996-L1042`), а `submitGraphics` отправляет через `submitToQueue` (`:L1044-L1075`, `:L1831-L1837`). DX12 использует один `ID3D12GraphicsCommandList`, который `begin()` сбрасывает (`beginCommandList`, `:L1487-L1492`), а `end()` закрывает и отправляет (`endCommandList` + `mDeviceHealth->execute`, `src/engine/renderModule/backends/dx12/driverDx12.cpp:L1494-L1507`). Metal создаёт command buffer на каждый кадр и коммитит его в `end()` (`src/engine/renderModule/backends/metal/driverMetal.mm:L233`, `:L334`). В OpenGL нативного буфера команд нет: `end()` вызывает `glFinish` (`src/engine/renderModule/backends/gl/driverGl.cpp:L721-L726`).

## 6. Стоимость

- **Ключ на draw.** Построение и сравнение ключа \(O(|key|)\) на каждый draw, поиск в `std::map` \(O(\log M \cdot |key|)\) только при смене ключа. Ключи DX12 заметно шире Vulkan (десятки полей против десяти), поэтому быстрый путь в DX12 дороже при той же частоте draw. Относительные величины не измерялись.
- **Первое появление ключа.** Компиляция PSO на потоке записи; в `LoadTimer` её время попадает в лог при `--profile-loading` (`Config::PROFILE_LOADING`, `src/engine/coreModule/config.h:L13`, включается в `src/engine/coreModule/core/application.cpp:L80`).
- **Что движок реально измеряет.** Переменная окружения `IKIGAI_PROFILE_PIPELINE_CACHE` выводит строки `PSO_DISK_CACHE ...` (загрузка/сохранение, попадания, а для Vulkan 1.3 ещё `duration_ns` создания каждого pipeline из `VkPipelineCreationFeedback`; `src/engine/renderModule/backends/vk/driverVk.cpp:L1326-L1340`). `IKIGAI_PROFILE_PIPELINE_BINDS` печатает каждую привязку DX12-pipeline (`src/engine/renderModule/backends/dx12/driverDx12.cpp:L2294-L2298`). Профайлерная зона `DX12 Resolve and Bind Pipeline` показывает и промахи кэша, и привязки (`:L2286`).
- **Прогрева нет.** Поиск `warmup / precompile / prewarm` в `src/engine/renderModule` ничего не находит, а расширения `VK_EXT_graphics_pipeline_library` и `VK_EXT_shader_object` в `backends/vk` не используются. Первый запуск на новой видеокарте или после смены драйвера компилирует PSO на лету, а повторные запуски берут их из дискового кэша.

## 7. Альтернативы и современная практика

!!! abstract "Теория"
    **Предварительное создание PSO.** Крупные движки собирают набор PSO заранее. Unreal Engine с версии 5.1 предсоздаёт («precaches») PSO при загрузке ассета (Epic Games, документация Unreal Engine, «PSO Precaching»), а раньше записывал bundled PSO cache из игровых сессий. Valve публикует Fossilize, инструмент записи и воспроизведения состояния pipeline для прогрева кэшей драйвера (ValveSoftware/Fossilize, репозиторий на GitHub). В Vulkan для этого предназначено расширение `VK_EXT_graphics_pipeline_library` (части pipeline компилируются отдельно и линкуются быстро), в D3D12 `ID3D12PipelineLibrary` и, на новых версиях, прогрев на фоновых потоках.

!!! abstract "Теория"
    **Меньше PSO вместо быстрой компиляции.** `VK_EXT_extended_dynamic_state3` (Khronos) выносит blend, polygon mode и подобные настройки в динамическое состояние, `VK_EXT_shader_object` убирает PSO вовсе. Metal предлагает `MTLBinaryArchive` (Apple, WWDC20, «Build GPU binaries with Metal»). Движок уже использует extended dynamic state 3 для blend (`src/engine/renderModule/backends/vk/driverVk.cpp:L1283-L1286`), но не `shader_object`.

Что выбрать для учебного движка? Практический порядок (рекомендация автора урока, не догма): сначала измерить число и стоимость промахов (`IKIGAI_PROFILE_PIPELINE_CACHE`), затем, если hitch заметен, добавить фоновый прогрев по списку ключей, записанному в предыдущей сессии. Это естественное расширение, поскольку ключи уже структурные и сериализуемые.

Отдельно заметьте компромисс самой архитектуры. Явные API создавались, чтобы убрать скрытую работу драйвера. Движок, построенный на state machine, вновь прячет эту работу, но уже в своём коде, где её можно профилировать. Это типичный путь кроссплатформенных движков с одним кодом сцены; цена в том, что набор PSO нельзя перечислить заранее из данных, он выясняется только во время работы.

## 8. Упражнения

1. **Оценка пространства PSO (бумага).** По полям `PipelineKey` Vulkan (`driverVk.h:L258-L270`) и DX12 (`driverDx12.h:L517-L549`) выпишите, какие поля есть в одном и отсутствуют в другом. Для набора из 3 шейдеров, 2 форматов целей, 1 раскладки, 2 режимов blend, 2 режимов depth и 2 режимов cull подсчитайте верхнюю оценку \(|\text{PSO}|\) для каждого backend. Совпадает ли оценка с интуицией «DX12 порождает больше PSO»?
2. **Эксперимент с кэшем (без правки движка).** Запустите любую сцену на DX12 или Vulkan с `IKIGAI_PROFILE_PIPELINE_CACHE=1` дважды подряд и сравните число строк `PSO_DISK_CACHE ... hit` и суммарное `duration_ns` в первом и втором запуске. Удалите файл кэша и повторите. Запишите результаты в таблицу; сформулируйте \(\rho\) из §3.4 на ваших данных.
3. **Горячий путь ключа (бумага + профайлер).** Опираясь на §5.3-§5.5, оцените количество байт, сравниваемых в быстром пути `mBoundPipelineKey == key` для Vulkan и DX12. Затем с помощью профайлерной зоны `DX12 Resolve and Bind Pipeline` проверьте, что доля этого пути в кадре мала. Если нет, предложите (письменно) бинарное хеширование ключа.
4. **Dirty-биты (мысленный эксперимент).** Рендерер вызывает `setDepth` с одним и тем же значением 500 раз между draw. Что произойдёт в OpenGL (`applyState`) и что в Vulkan (`EnsureGraphicsPipelineState`)? Какой бит или поле ключа изменится в каждом случае? Подтвердите ответ строками кода.

## См. также

- Страницы движка: [архитектура рендера](../../engine/rendering/architecture.md), [RHI](../../engine/rendering/rhi.md), [Vulkan](../../engine/rendering/backend-vulkan.md), [DX12](../../engine/rendering/backend-dx12.md), [OpenGL](../../engine/rendering/backend-opengl.md), [Metal](../../engine/rendering/backend-metal.md), [render graph](../../engine/rendering/render-graph.md).
- Соседние уроки: [C2.2 Кадры в полёте](frames-in-flight.md), [C2.3 Барьеры](barriers.md), [C2.4 Дескрипторы и bindless](descriptors-bindless.md), [C2.5 SPIRV-Cross](spirv-cross-compilation.md), [C2.6 Render graph](render-graph.md).
- Модуль C1: [игровой цикл](../c1-architecture/game-loop.md).
