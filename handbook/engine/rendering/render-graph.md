---
title: Render graph - компилятор зависимостей и aliasing
description: Legacy и explicit режимы, GRAPH::Compile (версии ресурсов, рёбра, Kahn, отсечение, барьеры по ресурсам, async compute, transient), resolveGraphBarriers, AllocateTransientTargets и цикл исполнения расписания
verified_at: c5ac025c
---

# Render graph: компиляция зависимостей и aliasing

## 1. Назначение и границы

В движке два разных понятия, которые легко спутать:

- **Pipeline** - JSON-список стадий (см. [pipeline-json](pipeline-json.md)), который `GameRenderer` исполняет по порядку.
- **Render graph** - необязательный слой над pipeline: чистый C++-компилятор `GRAPH::Compile`, который по объявленным доступам к ресурсам строит расписание, барьеры и (опционально) разделяет память между временными целями. Включается ключом `Graph.Enabled`.

Страница описывает оба режима, шаги компиляции, превращение барьеров компилятора в хуки драйвера (`resolveGraphBarriers`), выделение aliased-целей и цикл исполнения. Каркас рендера - в [architecture](architecture.md); интерфейс драйвера с хуками барьеров - в [RHI](rhi.md).

!!! info "Вывод"
    Расписание `mGraphPlan.Schedule` исполняется **всегда**, даже в legacy-режиме: тогда это тривиальная цепочка стадий в авторском порядке. Явный граф меняет не «способ исполнения», а то, *кто* решает порядок и синхронизацию - автор JSON или компилятор.

## 2. Место в архитектуре

```mermaid
flowchart TD
    D["Descriptor (JSON)"] --> CG["RenderGraphPipeline::compileGraph<br/>pipelineGraphAdapter.cpp"]
    CG -->|Graph.Enabled=false| LEG["цепочка SideEffect + After<br/>без ресурсов"]
    CG -->|Graph.Enabled=true| EXP["Resources + Passes<br/>из ResourceUses, FrameBuffer, Reads/Writes"]
    LEG --> C["GRAPH::Compile"]
    EXP --> C
    C --> PL["Plan: Schedule+Barriers, Culled,<br/>TransientLifetimes"]
    PL --> RB["resolveGraphBarriers<br/>Images / Buffers / Conservative"]
    PL --> AL["resize -> AllocateTransientTargets<br/>(если Graph.Aliasing)"]
    RB --> RUN["renderScene: цикл по Schedule"]
    AL --> RUN
```

## 3. Основные типы

| Тип | Файл:строки | Роль |
|---|---|---|
| `GRAPH::Access` | `src/engine/renderModule/renderGraph/renderGraphCompiler.h:L13` | `SAMPLED, UNIFORM, INDIRECT, STORAGE_READ/WRITE, ATTACHMENT_READ/WRITE, TRANSFER_READ/WRITE` |
| `GRAPH::Queue` | `src/engine/renderModule/renderGraph/renderGraphCompiler.h:L14` | `GRAPHICS`, `ASYNC_COMPUTE` |
| `GRAPH::Resource`, `Use`, `Pass` | `src/engine/renderModule/renderGraph/renderGraphCompiler.h:L16-L37` | Вход компилятора; у `Resource` есть флаги `Imported/Exported/Transient/StorageBuffer`, у `Pass` - `ClearedColorAttachments` |
| `GRAPH::Barrier`, `ScheduledPass`, `Plan` | `src/engine/renderModule/renderGraph/renderGraphCompiler.h:L39-L68` | Результат. `Barrier` хранит ресурс, флаг `Uav`, источник `Before{Pass, Mode}` и целевой `After` |
| `GRAPH::Compile` | `src/engine/renderModule/renderGraph/renderGraphCompiler.cpp:L36-L274` | Алгоритм |
| `GRAPH::IsWrite` | `src/engine/renderModule/renderGraph/renderGraphCompiler.cpp:L32-L34` | Запись = `STORAGE_WRITE`, `ATTACHMENT_WRITE`, `TRANSFER_WRITE` |
| `GRAPH::Descriptor`, `UseDescriptor` | `src/engine/renderModule/renderGraph/renderGraphDescriptor.h:L7-L34` | JSON-блок `Graph` и элемент `ResourceUses` (JSON-ключ режима доступа - `Access`) |
| `RenderGraphPipeline::compileGraph` | `src/engine/renderModule/renderGraph/pipelineGraphAdapter.cpp:L180-L450` | Адаптер: Descriptor -> входы компилятора, валидация |
| `RenderGraphPipeline::resolveGraphBarriers` | `src/engine/renderModule/renderGraph/pipelineGraphAdapter.cpp:L452-L514` | Барьеры плана -> точные барьеры образов/буферов или консервативный |
| `ResolvedGraphBarriers` | `src/engine/renderModule/gameRenderer.h:L420-L436` | `Images`, `Buffers`, `ComputeBarriersCovered`, `Conservative`, `Uav` на проход |
| `GraphImageBarrier`, `GraphBufferBarrier` | `src/engine/renderModule/backends/interface/graphImageBarrier.h:L5-L31` | Перечисления доступов и описание барьера для драйвера |
| `AllocateTransientTargets` | `src/engine/renderModule/gameRenderer.cpp:L2844-L2891` | Группировка и выделение aliased-памяти |
| `ValidateGraphMaterial` | `src/engine/renderModule/gameRenderer.cpp:L2190-L2243` | Сверка объявленных доступов с рефлексией шейдера |
| Хуки `renderGraph*`, `createAliasedRenderTargets` | `src/engine/renderModule/backends/interface/driverInterface.h:L250-L267` | Хуки драйвера |

## 4. Два режима

### 4.1 Legacy (`Graph.Enabled = false`, по умолчанию)

`compileGraph` отвергает любые объявления графа без `Enabled` («Graph declarations require Graph.Enabled») - это `Aliasing`, `Imports`, `Exports` и любая стадия с `ResourceUses`, `After`, `SideEffect` или `Queue != GRAPHICS` (`src/engine/renderModule/renderGraph/pipelineGraphAdapter.cpp:L42-L44`, `:L183-L187`). Далее для каждой стадии создаётся `Pass` без ресурсов, с `SideEffect = true` и зависимостью `After` от предыдущей (`:L188-L197`):

```cpp
for (const auto& stage : descriptor.Stages) {
	GRAPH::Pass pass { stage.Name, {}, {}, true };
	if (!passes.empty()) {
		pass.After.push_back(passes.size() - 1);
	}
	passes.push_back(std::move(pass));
}
return GRAPH::Compile({}, passes);
```

Результат: порядок как в JSON, ничего не отсекается (все проходы - корни), барьеров компилятора нет (нет ресурсов). Синхронизация, если она нужна, остаётся на стороне драйвера.

!!! info "Вывод"
    В legacy-режиме компилятор - формальность. Вся «умная» часть (версионирование, барьеры, aliasing) работает только при `Graph.Enabled`.

### 4.2 Explicit (`Graph.Enabled = true`)

Требования (адаптер выбрасывает `invalid_argument`, если не выполнены):

- Backend - Vulkan или DirectX 12 (`src/engine/renderModule/renderGraph/pipelineGraphAdapter.cpp:L200-L203`).
- Каждая стадия - растровая (`CLEAR`, `QUAD`, `FORWARD`, `DEFERRED`, `TRANSPARENT_GEOMETRY`, `GUI`, `GPU_SCENE_OCCLUSION_POST`, `VIRTUAL_GEOMETRY_VISIBILITY/RESOLVE`) или `COMPUTE`, и обязана обещать безусловные доступы: `Enabled`, без `Once`, `UpdateInterval == 1`, пустой `Bypass`, `Unsupported != "BYPASS"`, имя не `CloudShadowMap`, а compute-программа - только вида `COMPUTE` (`:L264-L273`).
- У `StartStages` не может быть графовых полей (`:L249-L251`).
- Ресурсы: имя непустое и уникально; каждый `ResourceUses.Resource` существует; режим доступа совместим с типом ресурса; запись в read-only ресурс (загруженный по `Path`) запрещена (`:L207-L220`, `:L289-L296`, функция `SupportsAccess` - `:L22-L40`).
- Если у стадии есть `FrameBuffer`, он должен быть целым (без `Mip`/`Layer`), вложения - 2D/Depth без мипов, и для каждого вложения объявлен `ATTACHMENT_WRITE` (а без очистки - ещё и `ATTACHMENT_READ`) (`:L297-L330`).
- Строковые `Uniforms`, `BufferLinks`, `Reads`, `Writes`, `Compute.DispatchBuffer`, `MipChain`, `ClearBuffers` обязаны быть отражены в `ResourceUses` (`:L331-L385`).
- Стадия с `Queue: ASYNC_COMPUTE` должна быть compute-программой с объявленными доступами к storage-буферам или локальным одномиповым 2D-образам; иначе исключение (`:L386-L446`).
- `ValidateGraphMaterial` сверяет `ResourceUses` с типами биндингов из рефлексии шейдера (sampler -> `SAMPLED`, UBO -> `UNIFORM`, image/SSBO -> `STORAGE_READ` или `STORAGE_WRITE` по флагу read-only) (`src/engine/renderModule/gameRenderer.cpp:L2190-L2243`). Вызывается из конструктора (`:L2526-L2531`), при горячей перезагрузке (`:L2604-L2610`) и в `bindStage`, если шейдер был пересобран (`:L3277-L3279`).
- Для виртуальной геометрии расписание обязано ставить `Geometry`, visibility и resolve подряд: `ValidateVgVisibilitySchedule` (`src/engine/renderModule/gameRenderer.cpp:L2457-L2482`).

Ресурсы формируются из `Textures` (для `History`-текстуры добавляется read-only импортируемый `XPrevious`, а сама `X` помечается экспортом), `Buffers` (непрозрачные буферы получают `StorageBuffer = true`, чтобы компилятор отслеживал их писателей и читателей по отдельности), а также `Graph.Imports` и `Graph.Exports` (`src/engine/renderModule/renderGraph/pipelineGraphAdapter.cpp:L221-L241`). Проход пишет в бэкбуфер, если растровый и без `FrameBuffer`; такие проходы - корни и выстраиваются в цепочку между собой (`:L274-L281`).

### Production-пайплайны режим не включают

Проверено сканом на текущем дереве: разбор всех JSON в `assets/engine/renderPipeline/` и `assets_packs/*/renderPipeline/` показывает 25 pipeline с ключом `Stages` (всего 25 файлов) и **ни одного** с верхнеуровневым ключом `Graph`; рекурсивный поиск `"Graph": {` по репозиторию находит только state-graph файлы диагностики `assets_packs/demo_third_person/third-person/diagnostics/*.json`, не относящиеся к рендеру. Единственный pipeline с блоком `Execution` - `assets_packs/virtual_geometry/renderPipeline/rendering/vg-occlusion.json` (`DrivenMode: AUTO`). Значит в поставляемом контенте работает только legacy-ветка; явный граф доступен как возможность кода (адаптер, компилятор, хуки драйвера), но активного pipeline-примера в репозитории нет (прежние тестовые `testModule/rc*` из дерева ушли).

!!! warning "Не подтверждено"
    Покрытие явного графа тестами не проверялось (`testModule/unit` не разбирался).

## 5. `GRAPH::Compile` по шагам

Сигнатура: `Plan Compile(std::span<const Resource>, std::span<const Pass>)` (`src/engine/renderModule/renderGraph/renderGraphCompiler.cpp:L36`). Все структуры - обычные `std::vector`/`map`; функция чистая и не знает ни про драйвер, ни про JSON.

### 5.1 Версионированные доступы

Каждый ресурс имеет временную линию версий. Запись создаёт новую версию, поэтому писатель обязан указать `Version >= 1`; версия 0 существует только у импортированных ресурсов (`:L70-L76`, условие `!use.Version || version.Writer` -> «Invalid or duplicate writer»). Чтение указывает версию, которую хочет видеть.

- Один проход не может иметь два чтения или две записи одного ресурса («Duplicate resource access», `:L64-L69`).
- Чтение и запись одного ресурса в одном проходе допустимы только как **in-place** обновление: версия записи ровно на 1 больше версии чтения, режимы `STORAGE_READ -> STORAGE_WRITE` либо `ATTACHMENT_READ -> ATTACHMENT_WRITE` (`:L26-L29`, `:L81-L85`).
- Линия версий должна быть без пропусков, у каждой версии кроме нулевой есть писатель; у экспортируемого ресурса должен быть хотя бы один доступ (`:L88-L102`).

### 5.2 Рёбра

Для каждой версии с писателем (`:L103-L123`):

- **RAW** (read-after-write): писатель -> каждый читатель этой версии.
- **WAR/WAW**: все версии одного ресурса делят одну аллокацию, поэтому писатель новой версии обязан дождаться писателя предыдущей версии (WAW) и всех читателей предыдущей (WAR), даже если никто не читает новое содержимое (`:L109-L120`).
- Явные зависимости `After` добавляются как рёбра в начале (`:L54-L59`).

!!! abstract "Теория"
    Классификация RAW/WAR/WAW - зависимости данных по Hennessy, Patterson, *Computer Architecture: A Quantitative Approach*. В render graph той же логикой решается, какие проходы можно переставлять; обзор подхода: Yuriy O'Donnell, *FrameGraph: Extensible Rendering Architecture in Frostbite*, GDC 2017.

### 5.3 Топологическая сортировка

Алгоритм Кана с `std::priority_queue<PassId, vector, greater<>>`, то есть из готовых проходов всегда берётся с наименьшим `PassId` (индексом стадии в JSON) (`:L129-L145`). Результат - лексикографически наименьший топологический порядок по `PassId`: порядок **детерминированный**, но это не «ближайший к авторскому» в каком-то метрическом смысле, а именно жадный выбор минимального готового индекса (проход с большим индексом, чьи зависимости выполнены раньше, может оказаться впереди прохода с меньшим индексом, который ждёт зависимость). Если отсортировано меньше проходов, чем есть, бросается «Render graph has a dependency cycle involving ...» со списком проходов, у которых остался ненулевой indegree (`:L146-L154`).

### 5.4 Отсечение (culling)

Корни: проходы с `SideEffect` и последний писатель каждого экспортируемого ресурса (`:L51-L53`, `:L124-L126`). Обратный обход по `producers` (RAW-писатели читаемых версий) помечает живые проходы; остальные попадают в `Plan::Culled` (`:L156-L164`, `:L174-L178`).

!!! bug "Подозрение"
    `Plan::Culled` по-прежнему нигде за пределами компилятора не читается: поиск `Culled` по `src/engine/renderModule` не находит использований вне `renderGraphCompiler.cpp` (остальные совпадения - статистика VG и BVH-отбор). Рантайм итерирует лишь `Schedule` (`src/engine/renderModule/gameRenderer.cpp:L1483`). Отсечённые стадии просто не выполняются, но их ресурсы (текстуры, материалы) по-прежнему создаются в конструкторе `RenderGraphPipeline`. Это наблюдение, а не утверждение об ошибке.

### 5.5 Барьеры

Для каждого живого прохода по его ресурсам (`std::map`, порядок по `ResourceId`) компилятор берёт текущий доступ (`Write`, если есть, иначе `Read`) и добавляет `Barrier{Resource, Uav, Before, After}` (`:L179-L211`). `Before` - последний доступ к ресурсу (`Barrier::SourceAccess{Pass, Mode}`), `Uav` истинен, если текущий или предыдущий доступ - `STORAGE_*`.

- **Обычный ресурс** (`:L205-L208`): барьер ставится, если предыдущий доступ был записью, либо текущий - запись, либо это первое использование импортированного ресурса. Чтение после чтения (оба `SAMPLED`) барьера не создаёт.
- **Storage-буфер** (`StorageBuffer = true`, `:L183-L204`): компилятор помнит последнего писателя и список читателей. Читатель получает барьер от писателя, а новый писатель - барьеры от писателя и от каждого ещё не закрытого читателя (WAR на уровне буфера), после чего список читателей очищается.

Это изменение относительно черновика: раньше барьер был «булевым» (нужен или нет); теперь он несёт источник и приёмник, и именно по ним адаптер подбирает точные стадии и маски (раздел 6).

### 5.6 Async compute

Для прохода с `PreferredQueue == ASYNC_COMPUTE` (адаптер выставляет его, только если `Execution.AsyncCompute` включён: `src/engine/renderModule/renderGraph/pipelineGraphAdapter.cpp:L443-L445`) компилятор переносит проход на compute-очередь, если **следующий** проход в расписании от него не зависит (`!needsCompute`): это условие избегает бессмысленной передачи между очередями (`src/engine/renderModule/renderGraph/renderGraphCompiler.cpp:L226-L238`). `needsCompute(compute, graphics)` истинна, если есть ребро между ними **или** они имеют общий ресурс (в комментарии: даже одновременные чтения могут использовать разные нативные состояния или владельцев queue family) (`:L214-L225`). Первому проходу, которому нужен результат compute, ставится `WaitForCompute` (`:L228-L231`). Одновременно в полёте не более одного compute-прохода (`outstandingCompute`, `:L213`).

### 5.7 Времена жизни transient-ресурсов

Рассматриваются ресурсы с `Transient`, не `Imported`/`Exported` (`:L240-L244`). Ресурс остаётся кандидатом, только пока все его доступы:

- идут на очереди `GRAPHICS`;
- запись - только `ATTACHMENT_WRITE`; чтение - только `SAMPLED` или `ATTACHMENT_READ`;
- первое использование - запись с очисткой (проход содержит ресурс в `ClearedColorAttachments`), то есть прежнее содержимое не нужно.

Тогда `Plan::TransientLifetimes` получает `{Name, First, Last}` - индексы в расписании (`:L245-L272`). «Линейный интервал доказывает порядок только внутри одной очереди» (комментарий `:L239`), поэтому compute-доступы исключают ресурс.

Адаптер помечает ресурс `Transient` только если нет `StartStages` и `LightPasses` и текстура подходит под `IsTransientColor`: `Transient`, без `Persistent/History/Path/FullMipChain`, 2D, не storage, без мипов и данных, имя не из списка «неявных» (`src/engine/renderModule/renderGraph/pipelineGraphAdapter.cpp:L53-L65`, `:L227`). Ресурс, использованный в `Bindings` стадии, сбрасывает `Transient` (нативные доступы через программу не видны компилятору) (`:L408-L410`). Очистку цветовых вложений адаптер объявляет в `ClearedColorAttachments` для `CLEAR`/`QUAD` с одним вложением без depth и для visibility-проходов VG (`:L316-L326`).

## 6. Из барьеров плана в вызовы драйвера: `resolveGraphBarriers`

Новый шаг после компиляции (`src/engine/renderModule/renderGraph/pipelineGraphAdapter.cpp:L452-L514`; вызывается из конструктора `RenderGraphPipeline`, `src/engine/renderModule/gameRenderer.cpp:L2532`, и при горячей перезагрузке, `:L2606`). Для каждого барьера плана:

1. **Образ.** Если текстура известна, источник и приёмник на очереди `GRAPHICS`, вызывается `ResolveImageTransition` (`:L126-L177`). Точный `GraphImageBarrier` возвращается лишь в трёх узких случаях: depth-вложение -> sampled-чтение (`DepthAttachmentWrite -> *SampledRead`, аспект `Depth`); цепочка мипов compute (`StorageWrite -> StorageRead` по mip 0, если у потребителя `MipScopedBarriers`); `StorageWrite -> *SampledRead` после mip-chain. Обязательное условие - у записи **единственный** читатель (`HasSoleReader`, `:L74-L93`): компилятор пока не отслеживает видимость отдельно по читателям.
2. **Storage-буфер.** `ResolveBufferAccess` (`:L95-L124`) переводит `Access` и контекст стадии в `GraphBufferAccess` (`ComputeRead/Write`, `GraphicsRead/Write`, `Indirect`, `TransferRead/Write`, `ComputeWriteWithTransfer`). Если определены обе стороны - в `Buffers` попадает `GraphBufferBarrier{Before, After}`.
3. **Иначе** - `Conservative = true` и `Uav |= barrier.Uav` (`:L505-L506`): будет вызван старый «большой» `renderGraphBarrier`.

Дополнительно `ComputeBarriersCovered` истинен для compute-стадии на графической очереди, все ресурсы которой находятся строго внутри интервала записей (между первым и последним писателем) и которая не очищает буферы и не `SideEffect`: тогда стадия может вызвать `dispatchGraphGroups` (без собственных ресурсных барьеров), потому что граф уже упорядочил доступы (`:L456-L484`, `src/engine/renderModule/backends/interface/driverInterface.h:L244-L247`). При непустом `Images` в лог пишется `GRAPH_IMAGE_BARRIERS pass=... count=... conservative=...` (`:L508-L511`).

!!! info "Вывод"
    Это ответ на «Fix render barriers»: общий барьер `AllCommands` остался как запасной путь, но для типовых связок (depth -> sampled, mip-chain, storage-буферы GPU-driven) драйвер получает пару точных состояний и ставит узкий барьер. Всё, что адаптер не смог доказать, остаётся консервативным - корректность важнее скорости.

## 7. Выделение aliased-целей

`AllocateTransientTargets` вызывается из `RenderGraphPipeline::resize` только при `Graph.Aliasing` (`src/engine/renderModule/gameRenderer.cpp:L2925`):

1. Времена жизни сортируются по `First` (stable sort) (`:L2845-L2846`).
2. Совместимость - равенство `(width, height, pixelType)` (`:L2847-L2853`).
3. Жадная упаковка: для каждого времени жизни ищется группа, чей последний член закончился **строго раньше** (`group.back()->Last < lifetime.First`); иначе открывается новая группа (`:L2854-L2863`).
4. Группы из одного элемента пропускаются (aliasing бессмыслен). Для остальных вызывается `renderer.getDriver()->createAliasedRenderTargets(descriptors)`; базовая реализация возвращает пустой результат (`src/engine/renderModule/backends/interface/driverInterface.h:L254-L256`), нативные есть у Vulkan (`src/engine/renderModule/backends/vk/textureVk.cpp:L83-L105`, требует `maintenance4`, иначе пустой результат) и DX12 (`src/engine/renderModule/backends/dx12/textureDx12.cpp:L285-L297`). Размеры нативного результата обязаны совпасть с размером группы, иначе `logic_error` (`src/engine/renderModule/gameRenderer.cpp:L2875-L2880`).
5. Учёт: `AllocationBytes` и `SavedBytes = AllocationBytes * (размер группы - 1)`; `Activations[passId]` получают те текстуры, чья жизнь начинается в этом проходе (`:L2881-L2887`).
6. Текстуры, вошедшие в группы, не создаются обычным путём (`transient.Names.contains`), а регистрируются в `mTextures` как есть; `mAliasedTextures` хранит их имена. Доступ к ним по имени снаружи запрещён: `getPipelineTexture` бросает «Aliased render graph textures are local to their passes» (`src/engine/renderModule/gameRenderer.h:L687-L692`).
7. В лог выводится `Render graph aliasing: targets=... shared_bytes=... saved_bytes=...` (`src/engine/renderModule/gameRenderer.cpp:L2965-L2968`).

!!! abstract "Теория"
    Это упрощённый вариант interval-graph colouring: жадное назначение по возрастанию левой границы интервала даёт оптимальное число групп для интервальных графов (классический результат, см. Kleinberg, Tardos, *Algorithm Design*, раздел 4.1, interval partitioning). Здесь дополнительно требуется равенство формата и размера, поэтому группы делятся ещё и по `Compatibility`.

## 8. Цикл исполнения

Для каждого `ScheduledPass` (`src/engine/renderModule/gameRenderer.cpp:L1481-L1527`):

```cpp
for (const auto& pass : mRenderPipeline->mGraphPlan.Schedule) {
	if (asyncCompute && pass.WaitForCompute) {
		mContext.render->execute([presentationDriver] { presentationDriver->joinGraphCompute(); });
		computePending = false;
	}
	if (auto activations = mRenderPipeline->mAliasActivations.find(pass.Id); activations != mRenderPipeline->mAliasActivations.end()) {
		mContext.render->execute([presentationDriver, textures = activations->second] {
			for (const auto& texture : textures) {
				presentationDriver->activateAliasedRenderTarget(*texture);
			}
		});
	}
```

Затем (`:L1495-L1522`) для прохода записываются разрешённые барьеры: если `Conservative` или есть буферные барьеры - один `execute`, который вызывает `renderGraphBarrier(uav)` (только при `Conservative`) и `renderGraphBufferBarrier` по каждому буферу; для каждого образа - отдельный `execute` с `renderGraphImageBarrier` (слот текстуры разыменовывается при записи, чтобы ресайз и отложенное воспроизведение использовали актуальную аллокацию). Если проход назначен на `ASYNC_COMPUTE` при `asyncCompute` - `runComputeStage(*stage, true)` и `computePending = true`, иначе обычный `runStage(stage, barriers.ComputeBarriersCovered)`. После цикла незавершённая compute-работа join-ится (`:L1525-L1527`). `asyncCompute = Execution.AsyncCompute && driver->hasGraphComputeQueue()` (`:L1481`).

Все хуки драйвера записываются **в командный буфер** лямбдами, а не вызываются напрямую - они воспроизводятся в правильной позиции относительно остальных пакетов кадра ([architecture](architecture.md), раздел 4.2).

| Хук | Vulkan | DX12 | Базовый драйвер |
|---|---|---|---|
| `renderGraphBarrier(uav)` | завершает render pass и ставит глобальный memory barrier `eAllCommands -> eAllCommands` (`src/engine/renderModule/backends/vk/driverVk.cpp:L3104-L3107`); `uav` игнорируется | UAV-барьер (`nullptr`), только если `uav` (`src/engine/renderModule/backends/dx12/driverDx12.cpp:L1134-L1139`) | бросает `logic_error` «Backend does not support explicit render graph barriers» (`src/engine/renderModule/backends/interface/driverInterface.cpp:L215-L217`) |
| `renderGraphImageBarrier` | `ImageMemoryBarrier2` с точными стадиями (depth write / compute storage write -> storage read / sampled), layout `GENERAL`, поддиапазон мипов (`src/engine/renderModule/backends/vk/driverVk.cpp:L3109-L3145`) | `setPlaneZeroState` в `UNORDERED_ACCESS` или `ALL_SHADER_RESOURCE` (`src/engine/renderModule/backends/dx12/driverDx12.cpp:L1141-L1156`) | `logic_error` (`src/engine/renderModule/backends/interface/driverInterface.cpp:L219-L221`) |
| `renderGraphBufferBarrier` | `BufferMemoryBarrier2` по паре `GraphBufferAccess` (`src/engine/renderModule/backends/vk/gpuDrivenVk.cpp:L334-L375`) | `transition` в `INDIRECT_ARGUMENT/COPY_*` или UAV-барьер буфера (`src/engine/renderModule/backends/dx12/gpuDrivenDx12.cpp:L348-L363`) | `logic_error` (`src/engine/renderModule/backends/interface/driverInterface.cpp:L231-L233`) |
| `activateAliasedRenderTarget` | глобальный барьер + `resetAliasedState` образа (`src/engine/renderModule/backends/vk/driverVk.cpp:L3147-L3151`) | `Aliasing`-барьер (`src/engine/renderModule/backends/dx12/driverDx12.cpp:L1158-L1163`) | пустая |
| `hasGraphComputeQueue` / `joinGraphCompute` | есть выделенная compute-очередь; join разбивает графическую часть и передаёт ресурсы между семействами очередей (`src/engine/renderModule/backends/vk/driverVk.cpp:L1077-L1110`) | аналогично через fence (`src/engine/renderModule/backends/dx12/driverDx12.cpp:L1448-L1480`) | `false` / пустая |

!!! info "Вывод"
    Тезис черновика «Vulkan всегда ставит глобальный `AllCommands`» устарел: общий барьер остался запасным путём (и для `activateAliasedRenderTarget`), а основные связки получили узкие барьеры с точными стадиями и масками.

## 9. Ограничения и типичные ошибки

- Включение `Graph.Enabled` на OpenGL - исключение при создании pipeline.
- Любая `Once`/`UpdateInterval`/`Bypass`-стадия несовместима с явным графом: придётся убрать условное поведение из pipeline.
- `ResourceUses` должны **точно** соответствовать шейдеру: `ValidateGraphMaterial` падает при расхождении (например, объявлен `SAMPLED`, а в шейдере image).
- Скриншот текстуры в явном графе возможен только для экспортированной или `History`-текстуры, иначе `readback.fail("... not exported by the render graph")` (`src/engine/renderModule/gameRenderer.cpp:L1542-L1547`).
- Aliased-текстуры нельзя читать по имени вне прохода; для отладки их нужно экспортировать (но экспорт исключает ресурс из aliasing: `Exported` -> не eligible).
- Горячая перезагрузка пересчитывает план (`compileGraph(candidate)`) и барьеры, но структуру (стадии/ресурсы/`Graph`) менять в рантайме нельзя ([pipeline-json](pipeline-json.md)).
- Расписание компилируется только по `Stages`; `StartStages` и `LightPasses` вне графа ([pipeline-json](pipeline-json.md)).
- Точные барьеры образов выдаются только для связок с единственным читателем; при двух читателях одной версии образ получит консервативный барьер.
- Рефлексия шейдера объединяет uniform'ы разных стадий **только по имени**: если имя уже есть в `mNameToUniforms`, к существующей записи просто добавляется маска стадии, а binding/set/тип второй стадии не сверяются (`src/engine/renderModule/backends/interface/shaderInterface.cpp:L142-L145`). Поэтому `ValidateGraphMaterial` видит единую запись на имя, и расхождение типов между стадиями одного шейдера им не ловится.

## 10. Связанные уроки курса

- [Render graph](../../course/c2-gpu/render-graph.md)
- [Барьеры](../../course/c2-gpu/barriers.md)
- [Кадры в полёте](../../course/c2-gpu/frames-in-flight.md)
- Соседние страницы: [architecture](architecture.md), [pipeline-json](pipeline-json.md), [rhi](rhi.md).
