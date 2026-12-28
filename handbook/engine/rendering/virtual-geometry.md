---
title: Virtual geometry (кластерный LOD) - обзор
description: Что такое и чем не является подсистема virtual geometry, компонент VirtualMeshRenderer, путь данных от кука до отрисовки, матрица совместимости режимов
verified_at: c5ac025c
lines_synced_from: c5ac025c
---

# Virtual geometry (кластерный LOD) - обзор

## 1. Назначение и границы

Подсистема рисует статические непрозрачные меши из предварительно собранного файла `.vmesh`: меш разбит на кластеры до 128 треугольников, кластеры образуют направленный ациклический граф уровней детализации (DAG), а на каждом кадре выбирается «разрез» DAG по экранной ошибке. Выбор может идти на CPU или в compute-шейдерах; отрисовка - `drawIndexedIndirect` в G-buffer.

Код подсистемы теперь разделён на три места:

- `src/engine/virtualGeometryModule/` - платформенно-независимое ядро: формат `.vmesh` (`format/`, `vmeshFormat.h`), CPU-выбор разреза, BVH, автомат резидентности и источник страниц (`runtime/`). Не зависит от графического API.
- `src/engine/renderModule/virtualGeometry/` - всё, что говорит с GPU: `VirtualGeometryRenderer`, `VirtualGeometryGpuSelection`, `VirtualMeshAsset`, стриминг, пул страниц, тени, software raster, обратная связь.
- `src/engine/resourceModule/` - загрузчик `VirtualMeshLoader` и CLI кука (`tools/vmeshCookModel.*`). Сам куккер (`Cooker`) - в `src/tools/vmeshCooker/`.

Шейдеры и конвейеры лежат в ресурсном паке `assets_packs/virtual_geometry/` (`pack.json`: платформы `windows`, `linux`, `macos`, `requires: ["gpu_cull"]`: `assets_packs/virtual_geometry/pack.json:L1-L10`).

Что это **не** такое (по коду и значениям по умолчанию):

- Это не аналог Nanite целиком. Нет mesh/task shaders, нет персистентных потоков и очередей работы, нет bindless-таблицы материалов, нет сжатия страниц (см. [формат и кук](virtual-geometry-cook-format.md)). Каждый кластер - **отдельная команда** `DrawIndexedIndirectCommand` (`assets_packs/virtual_geometry/shaders/virtualGeometry/vgClusterCullPass.glsl:L203-L215`).
- Режимы, которые делают её «похожей на Nanite», выключены по умолчанию: `HierarchyTraversal = false` (`src/engine/renderModule/virtualGeometry/virtualGeometryRenderer.h:L64-L65`), `BatchedFlatSelection = false` (`:L66`), `SoftwareRaster = false` (`:L67-L68`), `GpuFeedback = false` (`src/engine/renderModule/virtualGeometry/virtualGeometryStreaming.h:L35`), VG-тени `Enabled = false` (`src/engine/renderModule/virtualGeometry/virtualGeometryShadows.h:L31`), у компонента `StreamPages = false` и `VisibilityBuffers = false` (`src/engine/coreModule/ecs/components/virtualMeshRenderer.h:L33-L34`).
- Эти режимы **взаимно исключают** друг друга в нескольких местах (раздел 7): конфигурации «стриминг + GPU-иерархия + visibility buffer + HW/SW-растеризация» одновременно не существует.

!!! info "Вывод"
    По умолчанию рабочая конфигурация - «резидентный меш + GPU-отбор плоским перебором всех кластеров + двухфазная HZB-окклюзия (если конвейер содержит нужные стадии) + растеризация в G-buffer». Остальное - опциональные эксперименты с отдельными ограничениями.

!!! warning "Не подтверждено"
    Исходные документы авторов (`docs/rendering/m2-virtual-geometry-spec.md` и др.) в дереве отсутствуют (каталога `docs/rendering/` нет), а ссылки на них остались в комментариях кода (например `src/engine/virtualGeometryModule/vmeshFormat.h:L19`, `:L58`). Формулы кодирования вершин взяты из кода, а не из спецификации. Цифры производительности из тех документов здесь не приводятся.

!!! info "Вывод"
    Шейдеры иерархии, visibility, resolve, software raster, обратной связи страниц, VG-теней и конвейер `vg-visibility-resident.json` теперь закоммичены в `assets_packs/virtual_geometry/`. Прежняя проблема «C++ ссылается на шейдеры, которых нет в чистой выгрузке» снята. Но пак - десктопный: на Web, Android и Quest шейдеры VG не поставляются, а кластерный путь там и так недоступен (раздел 7, поддержка бэкендов).

## 2. Место в архитектуре

```mermaid
flowchart LR
    src["Модель .fbx/.obj/..."] --> cook["Cooker (CPU, офлайн)<br/>--cook-vmesh"]
    cook --> vmesh[".vmesh v2<br/>(страницы + метаданные)"]
    vmesh --> loader["VirtualMeshLoader<br/>(resourceModule)"]
    loader --> asset["VirtualMeshAsset<br/>кластеры, BVH, буферы GPU"]
    comp["VirtualMeshRenderer<br/>(ECS-компонент)"] --> asset
    asset --> rend["VirtualGeometryRenderer"]
    rend --> sel{"Путь выбора"}
    sel -->|GPU| gpu["VirtualGeometryGpuSelection<br/>instance/cluster cull"]
    sel -->|CPU| cpu["SelectLodCut + CullClusters"]
    sel -->|стриминг| str["VirtualGeometryStreaming"]
    gpu --> draw["drawIndexedIndirectCount"]
    cpu --> draw
    str --> draw
    draw --> gb["G-buffer / visibility"]
```

Подсистема подключена к рендеру через `GameRenderer`: `virtualGeometry().prepareFrame(...)` вызывается до любой стадии конвейера (`src/engine/renderModule/gameRenderer.cpp:L813-L847`; экземпляры собирает `CollectVirtualGeometryInstances`: `src/engine/renderModule/virtualGeometry/virtualGeometryScene.cpp:L12-L36`), затем стадии конвейера вызывают `drawGeometry`, `drawVisibility`, `resolveVisibility`, `recordOcclusionPost`, `drawOcclusionPost` (`src/engine/renderModule/gameRenderer.cpp:L1053-L1071`, `:L1099-L1114`, `:L1446-L1448`). Загрузчик регистрируется в `ServiceManager` в `Core::Core` (`src/engine/coreModule/core/core.cpp:L409-L410`).

Подробности разделены на страницы:

| Страница | Содержимое |
|---|---|
| эта | компонент, путь данных, матрица совместимости, отладка |
| [Кук и формат](virtual-geometry-cook-format.md) | `Cooker`, настройки, структуры `.vmesh` v1/v2 |
| [Рантайм GPU](virtual-geometry-runtime.md) | culling, пакетный плоский отбор, иерархия, visibility buffer, software raster, тени |
| [Стриминг](virtual-geometry-streaming.md) | страницы, residency, пул GPU, обратная связь |

## 3. Основные типы

| Тип | Файл:строки | Роль |
|---|---|---|
| `VirtualMeshRenderer` | `src/engine/coreModule/ecs/components/virtualMeshRenderer.h:L27-L114` | ECS-компонент: путь, материалы, порог ошибки, режимы |
| `VirtualMeshRenderer::Descriptor` | `src/engine/coreModule/ecs/components/virtualMeshRenderer.h:L29-L55` | JSON-дескриптор (serdepp) |
| `VirtualMeshLoader` | `src/engine/resourceModule/virtualMeshLoader.cpp:L35-L123` | Три способа загрузки: резидентный, visibility, стриминговый |
| `VirtualMeshAsset` | `src/engine/renderModule/virtualGeometry/virtualMeshAsset.cpp:L60-L77` | Кластеры в памяти CPU, иерархия, границы разреза, буферы GPU, fallback-модель |
| `VirtualGeometryRenderer` | `src/engine/renderModule/virtualGeometry/virtualGeometryRenderer.cpp:L528-L704` | Покадровый выбор пути, батчи, отрисовка |
| `VirtualGeometrySettings` | `src/engine/renderModule/virtualGeometry/virtualGeometryRenderer.h:L51-L95` | Глобальные переключатели рантайма |
| `VirtualGeometryGpuSelection` | `src/engine/renderModule/virtualGeometry/virtualGeometryGpuSelection.h:L207-L333` | Compute-проходы выбора |
| `VirtualGeometryStreaming` | `src/engine/renderModule/virtualGeometry/virtualGeometryStreaming.h:L57-L92` | Страничная подгрузка |
| `VirtualGeometryShadows` | `src/engine/renderModule/virtualGeometry/virtualGeometryShadows.h:L55-L82` | Кластерные тени направленного света |
| `VirtualGeometrySoftwareRaster` | `src/engine/renderModule/virtualGeometry/virtualGeometrySoftwareRaster.cpp:L73-L117` | Экспериментальная программная растеризация |

### 3.1 Компонент `VirtualMeshRenderer`

| Ключ JSON | Тип | По умолчанию | Смысл |
|---|---|---|---|
| `VirtualMeshRendererType` | string | - | Тип компонента (служебный) |
| `Path` | string | - | `.vmesh` в виртуальной ФС |
| `StreamPages` | bool | `false` | Стриминговая загрузка v2 (страницы по требованию) |
| `VisibilityBuffers` | bool | `false` | Создать дополнительные storage-буферы для resolve |
| `Materials` | string[] | `[]` | Материал на слот `.vmesh` (порядок материалов импортёра) |
| `ErrorThreshold` | float | `1.0` | Порог экранной ошибки в пикселях; `0` рисует исходные треугольники уровня 0 |
| `DebugMode` | enum | `NONE` | `NONE`, `CLUSTER`, `LOD`, `GROUP` |
| `FallbackModel` | string | пусто | Обычная модель на случай, если `.vmesh` не читается |

Источник: `src/engine/coreModule/ecs/components/virtualMeshRenderer.h:L29-L55`. Комбинация `StreamPages` + `VisibilityBuffers` отвергается и в конструкторе (`src/engine/coreModule/ecs/components/virtualMeshRenderer.cpp:L28-L30`), и в `setStreamPages` (`:L92-L95`). Выбор загрузчика - `setPath` (`:L55-L90`):

```cpp
// src/engine/coreModule/ecs/components/virtualMeshRenderer.cpp:62-71
auto& loader = RESOURCES::ServiceManager::Get<VG::VirtualMeshLoader>();
if (mStreamPages) {
	mAsset = loader.loadStreamedResource(path);
}
else if (mVisibilityBuffers) {
	mAsset = loader.loadVisibilityResource(path);
}
else {
	mAsset = loader.loadResource(path, RESOURCES::ELoadingType::FILE);
}
```

Ошибка чтения не бросает исключение наружу: сообщение сохраняется в `getLoadError()`, в консоль выводится `VG_LOAD_FAIL`, а при заданном `FallbackModel` загружается обычная модель (`virtualMeshRenderer.cpp:L72-L89`).

## 4. Потоки данных и последовательности вызовов

### 4.1 От кука до кадра

1. **Кук** (офлайн): `IkigaiEngine --cook-vmesh model.fbx --cook-output out.vmesh [--cook-settings s.json]`; пишет `.vmesh` v2 и сразу перечитывает его с валидацией (`src/engine/resourceModule/tools/vmeshCookModel.cpp:L154-L186`). CLI собирается, когда включена опция CMake `IKIGAI_ENABLE_VG_COOKER` (по умолчанию `ON`, только Windows).
2. **Загрузка.** Резидентная: `createResidentResource` определяет версию по 4-байтному полю после magic. Если версия 2 - читается префикс метаданных и все страницы склеиваются в плоские массивы (`readResident`); если 1 - файл разбирается как плоский формат (`src/engine/resourceModule/virtualMeshLoader.cpp:L92-L123`). Стриминговая: версия 1 откатывается на резидентную с сообщением `VG_STREAM_RESIDENT_COMPAT` (`:L56-L59`); версия 2 открывает только `VirtualMeshPageSource` без загрузки геометрии (`:L60-L63`).
3. **`VirtualMeshAsset`.** Считает число треугольников уровня 0, `ComputeSlotCutBounds`, строит BVH `BuildVirtualGeometryHierarchy` (для **любого** ассета, независимо от `HierarchyTraversal`), создаёт fallback-модель, а при поддержке GPU-пути - буферы кластеров (`src/engine/renderModule/virtualGeometry/virtualMeshAsset.cpp:L60-L77`, `:L202-L225`).
4. **Покадровый выбор** - `prepareFrame` (раздел 4.2).
5. **Отрисовка** - `drawBatches`: на каждый батч `(ассет, слот, материал[, страница])` один `drawIndexedIndirectCount` для GPU-пути, либо `drawIndexedIndirect` для CPU-пути (`virtualGeometryRenderer.cpp:L1170-L1248`).

### 4.2 Выбор пути и `unavailableReason`

```mermaid
sequenceDiagram
    autonumber
    participant G as GameRenderer
    participant R as VirtualGeometryRenderer
    participant S as VirtualGeometryGpuSelection
    participant ST as VirtualGeometryStreaming
    G->>R: prepareFrame(scene, input)
    R->>R: clusterPath = Enabled && GeometryStageActive<br/>&& IsVirtualGeometryGpuPathSupported && ensureClusterMaterial
    R->>R: resolveSelectionPath(env, input, settings)
    R->>S: unavailableReason(renderer)
    S-->>R: "" или backend/compute/draw-indirect-count/...
    loop по компонентам
        R->>R: appendFallback в shadowChunks (всегда)
        alt материал blendable или нет ассета
            R->>R: appendFallback в viewChunks
        else стриминговый ассет
            R->>ST: select(...)
            ST-->>R: StreamCut (или пусто = fallback)
            R->>R: gpuSelection = false
        else резидентный
            R->>R: в кандидаты
        end
    end
    R->>R: visibility? тогда CPU. GPU? buildGpuFrame, record()
```

Реализация: `src/engine/renderModule/virtualGeometry/virtualGeometryRenderer.cpp:L528-L704`. Решающие места:

- `clusterPath` (`:L538`): рендерер включён, в конвейере есть активная стадия `Geometry` с `DrawContent::DEFERRED` (`gameRenderer.cpp:L829-L832`), бэкенд поддерживает путь, материал `vgGBuffer.mat` загрузился. Иначе `reason = "cluster-path-off"` и все экземпляры рисуются своими fallback-мешами (`:L404-L406`).
- Приоритет запрошенного пути (`:L401`): переменная окружения `IKIGAI_VG_SELECTION=cpu|gpu|auto` > `input.SelectionPath` (из `Execution.DrivenMode` конвейера, `src/engine/renderModule/gameRenderer.cpp:L819`) > `VirtualGeometrySettings::SelectionPath` (`AUTO` по умолчанию). Тип `VirtualGeometrySelectionPath` - это псевдоним `RENDER::SubmissionMode` (`src/engine/renderModule/virtualGeometry/virtualGeometrySelectionPath.h:L1-L6`, `src/engine/renderModule/renderGraph/submissionMode.h:L4`).
- При запросе не-CPU вызывается `unavailableReason`; пустая строка означает, что можно выбирать на GPU (`:L407-L412`). Возможные причины, в порядке проверки: `backend`, `compute`, `draw-indirect-count`, `dispatch-indirect`, `buffer-transfer`, `shaders` (`src/engine/renderModule/virtualGeometry/virtualGeometryGpuSelection.cpp:L253-L274`). Результат логируется один раз при изменении как `VG_SELECTION path=... requested=... reason=...` (`virtualGeometryRenderer.cpp:L413-L418`).

!!! info "Вывод"
    Режим `AUTO` не отличается от `GPU`: оба просто проверяют `unavailableReason` (`:L407`). Значение «авто» не включает никакой оценки стоимости, а лишь означает «GPU, если возможно».

Ассеты, у которых не набралось кластерных буферов, и материалы с `isBlendable()` уходят в fallback (`:L562-L576`). Теневые чанки получают fallback-меш всегда (`:L559`), поэтому тени, трассировка лучей и GI видят грубую модель, а не кластеры (исключение - VG-тени, раздел 4.7 страницы [рантайма](virtual-geometry-runtime.md)).

## 5. Жизненный цикл ключевых объектов

- **Ассет** живёт, пока на него есть `shared_ptr` у компонентов; кэш стриминговых и visibility-ассетов хранит `weak_ptr` и ключуется `generation файловой системы + путь` (`src/engine/resourceModule/virtualMeshLoader.cpp:L46-L50`, `:L78-L82`).
- **Кадровые данные** (`mCandidates`, `mBatches`, `mInstances`) очищаются в `endFrame` (`virtualGeometryRenderer.cpp:L374-L388`).
- **Липкий флаг `mOcclusionBroken`.** Если кадр, в котором фаза 1 могла отбросить кластеры по окклюзии, закончился без фазы 2, окклюзия отключается навсегда с сообщением `VG_OCCLUSION_POST_MISSED` (`:L375-L379`).
- **История HZB** - `mHistoryHzb`, `mHistoryFrame`: пригодна, если предыдущий кадр выполнил фазу 2, камера не прыгала, размер HZB тот же (`:L330-L333`, `:L359-L363`).
- **История трансформаций** - `VirtualMeshRenderer::advanceHistory` хранит предыдущую матрицу мира, чтобы фаза 1 тестировала экземпляр там, где его видел предыдущий HZB (`virtualMeshRenderer.h:L87-L91`).

## 6. Практические примеры

Фрагмент компонента в сцене (поля - ключи `Descriptor`):

```json
{
  "VirtualMeshRendererType": "class IKIGAI::ECS::VirtualMeshRenderer",
  "Path": "meshes/dragon.vmesh",
  "Materials": ["materials/stone.mat"],
  "ErrorThreshold": 1.0,
  "DebugMode": "LOD",
  "FallbackModel": "models/dragon_low.fbx"
}
```

Имена файлов в примере иллюстративны; ключи и значения по умолчанию взяты из `src/engine/coreModule/ecs/components/virtualMeshRenderer.h:L43-L54`. В `assets/` и `assets_packs/` сейчас нет сцен с этим компонентом (поиск по `VirtualMeshRenderer` и `.vmesh` пуст). Типичный кук:

```text
IkigaiEngine --cook-vmesh models/dragon.fbx --cook-output meshes/dragon.vmesh --cook-settings cook.json
```

Флаги определены в `src/engine/coreModule/core/application.cpp:L39-L43`, вызов - в `:L121-L125`. Путь к модели ищется как есть, затем в игровых ассетах, корнях контент-паков и движковых ассетах (`ResolveCookModelPath`: `src/engine/resourceModule/tools/vmeshCookModel.cpp:L92-L112`). Профили конвейеров: `assets_packs/virtual_geometry/renderPipeline/rendering/vg-occlusion.json` (стадии `HZBInit`, `HZBBuild`, `VgOcclusionPost`: `:L18766-L18816`) и `assets_packs/virtual_geometry/renderPipeline/vg-visibility-resident.json` (стадии `VgVisibility`, `VgResolve`: `:L940-L956`).

## 7. Конфигурация

**Матрица совместимости.** Столбец «Чем обеспечено» - строки кода, которые запрещают или отключают сочетание.

| Режим | Требует | Исключает / отключается | Чем обеспечено |
|---|---|---|---|
| GPU-отбор | Vulkan/DX12 + `DrawIndirectCount`, `DispatchIndirect`, `Compute`, `BufferTransfer`; шейдеры `vgInstanceCull`, `vgClusterCull`, `*Post` | Любой стриминговый кандидат кадра, visibility buffer | `virtualGeometryGpuSelection.cpp:L253-L274`; `virtualGeometryRenderer.cpp:L628-L629`, `:L634-L639`; при превышении лимитов GPU - откат на CPU: `:L646-L653`, `:L912-L932` |
| HZB-окклюзия | GPU-отбор; стадия `VIRTUAL_GEOMETRY_POST` после построения HZB; `OcclusionCulling` | Конвейер с visibility-стадиями (валидатор бросает исключение); липкое отключение `post-missed` | `virtualGeometryRenderer.cpp:L292-L351`; `gameRenderer.cpp:L834-L835`, `:L2388-L2392` |
| Пакетный плоский отбор | `BatchedFlatSelection`, не меньше 3 ассетов в кадре, бюджет кластеров 64 МиБ | Иерархия, стриминговые ассеты, превышение лимитов диспатча - откат на отбор по ассетам | `virtualGeometryGpuSelection.cpp:L175-L204` |
| Иерархический обход | `HierarchyTraversal`; для GPU - отдельные шейдеры и буферы узлов | Нет узлов/шейдеров - плоский GPU-отбор для ассета; переполнение очереди - плоский отбор для ассета и фазы | `virtualGeometryGpuSelection.cpp:L157-L173`, `:L335-L371`; `assets_packs/virtual_geometry/shaders/virtualGeometry/vgHierarchyFinalize.comp.glsl:L21-L38` |
| Visibility buffer | Пара стадий `VgVisibility`+`VgResolve` сразу после `Geometry`; `FragmentPrimitiveId`; `VisibilityBuffers` у компонента; нет `FreezeLod`, нет отладки, непрозрачные материалы `gbuffer`/`vgGBuffer` | Стриминг; GPU-отбор и HZB (при активной видимости выбор уходит на CPU) | `virtualGeometryRenderer.cpp:L542-L543`, `:L591-L596`, `:L634-L639`; `gameRenderer.cpp:L2383-L2392`, `:L2498-L2507`; `virtualMeshRenderer.cpp:L28-L30` |
| Software raster | Vulkan, `BufferInt64Atomics`, `Compute`, `DrawIndirectCount`; активная visibility на CPU-пути; цель RG32_INT+D32F не больше 1920x1080 | DX12 (`BufferInt64Atomics = false`); стриминг; GPU-путь; последний батч с отсечением граней | `virtualGeometrySoftwareRaster.cpp:L77-L81`; `virtualGeometryRenderer.cpp:L1082-L1087`; `gpuDrivenDx12.cpp:L91` |
| Стриминг | `StreamPages`, файл v2, влезающие в слот страницы корней | Visibility buffer, software raster, VG-тени, `FreezeLod`; один стриминговый экземпляр переводит **весь кадр** на CPU-выбор | `virtualGeometryRenderer.cpp:L597-L630`, `:L593`; `virtualGeometryShadows.cpp:L64`; `virtualGeometryStreaming.cpp:L288-L311` |
| VG-тени | Стадия directional shadow стандартного вида, непрозрачные материалы gbuffer | Стриминговые ассеты, объекты с `ModelRenderer`, ассеты без кластерных буферов | `virtualGeometryShadows.cpp:L56-L94`; `gameRenderer.cpp:L3238-L3256` |
| `FreezeLod` | Любой путь с резидентным ассетом | Отключает visibility; стриминговые экземпляры уходят в fallback | `virtualGeometryRenderer.cpp:L542`, `:L598-L603`, `:L842-L853` |

Комментарии:

- **Visibility и GPU-отбор.** `mVisibilityActive = true; mActivePath = CPU` (`:L634-L639`). То есть при включении visibility-цепочки отбор делает CPU, а HZB-окклюзия и компоненты GPU-отбора не работают. Дополнительно `visibilityEligible` требует `!input.OcclusionPostStageActive` (`:L542-L543`).
- **Стриминг и GPU.** Если хотя бы один кандидат стриминговый, `gpuSelection = false` для всего кадра (`:L628-L629`), даже для резидентных экземпляров.
- **Иерархия на CPU.** `HierarchyTraversal` влияет и на CPU-путь: вместо плоского `SelectLodCut` вызывается `SelectHierarchyLodCut` с бюджетом посещений (`:L740-L750`).
- **Теневые чанки** получают fallback-меш всегда; VG-тени заменяют его (`replaces`) только для тех экземпляров, чей разрез удалось записать в бюджет (`virtualGeometryShadows.cpp:L119-L161`).

**Поддержка бэкендов.**

| Бэкенд | Кластерный путь | Особенности |
|---|---|---|
| Vulkan | Да | `DrawIndirectCount` = Vulkan 1.2 `drawIndirectCount` + `multiDrawIndirect`; `BufferInt64Atomics` = `shaderBufferInt64Atomics` + `shaderInt64`; `FragmentPrimitiveId` = `geometryShader` (`src/engine/renderModule/backends/vk/gpuDrivenVk.cpp:L82-L98`) |
| DirectX 12 | Да | `FragmentPrimitiveId = true`, `BufferInt64Atomics = false` (шейдеры кросс-компилируются в SM 6.0, для 64-битных атомиков нужен SM 6.6): `src/engine/renderModule/backends/dx12/gpuDrivenDx12.cpp:L76`, `:L91` |
| OpenGL, Metal и прочие | Нет | `IsVirtualGeometryGpuPathSupported()` ложно (`virtualMeshAsset.cpp:L47-L58`); кластерные буферы не создаются, рисуется fallback-модель |

Переменные окружения: `IKIGAI_VG_SELECTION` (`cpu|gpu|auto`, `virtualGeometryRenderer.cpp:L394`), `IKIGAI_VG_OCCLUSION` (`on|off`, `:L295`), `IKIGAI_VG_OCCLUSION_DEBUG` (`none|phase-colors|phase1-only|unsafe-mip`, `:L303`), `IKIGAI_DISABLE_DRAW_INDIRECT_COUNT` (отключает возможность на обоих бэкендах: `gpuDrivenVk.cpp:L88-L90`, `gpuDrivenDx12.cpp:L78`).

Настройки рантайма проверяет `ValidateVirtualGeometrySettings` (лимиты пула, запросов, возраста обратной связи, `ThresholdScale`, диапазоны enum: `virtualGeometryRenderer.cpp:L188-L213`), она вызывается из `setSettings` (`:L228-L250`).

!!! warning "Не подтверждено"
    Загрузка `VirtualGeometrySettings` из JSON в продакшен-коде не найдена: `setSettings` определён (`virtualGeometryRenderer.cpp:L228`), но вызовов в `src/` вне самого рендерера нет (поиск по `setSettings(`). Структура имеет serde-дескриптор (`virtualGeometryRenderer.h:L76-L94`), поэтому, вероятно, настраивается инструментами и тестами через `GameRenderer::virtualGeometry()`.

**Режимы отладки.**

| Механизм | Значения | Эффект | Код |
|---|---|---|---|
| `DebugMode` компонента / `DebugOverride` | `CLUSTER`, `LOD`, `GROUP` | Цвет альбедо по хэшу кластера, уровню LOD, группе | `assets_packs/virtual_geometry/shaders/virtualGeometry/vgGBuffer.vert.glsl:L71-L75`, `virtualGeometryRenderer.cpp:L590` |
| `OcclusionDebug` | `PHASE_COLORS` | Фаза 1 зелёная, фаза 2 красная (режим 4) | `assets_packs/virtual_geometry/shaders/virtualGeometry/vgGBuffer.vert.glsl:L77`, `virtualGeometryRenderer.cpp:L964-L972` |
| `OcclusionDebug` | `PHASE1_ONLY`, `UNSAFE_MIP` | Заведомо неконсервативные «негативные контроли» теста «нет ложных дыр» | `virtualGeometryRenderer.h:L44-L48` |
| Статистика | `VirtualGeometryFrameStatistics` | Счётчики кластеров, треугольников, гистограмма LOD; GPU-часть приходит с задержкой в кадр | `virtualGeometryRenderer.h:L100-L164` |

Любой `DebugMode != NONE` у экземпляра выключает для кадра visibility-путь (`virtualGeometryRenderer.cpp:L594`).

## 8. Ограничения и типичные ошибки

- **Только статические непрозрачные меши.** Нет скининга и деформации (VG-тени и visibility отвергают `DeformationMode != None`: `virtualGeometryShadows.cpp:L38`, `virtualGeometryRenderer.cpp:L42`). `isBlendable()` отправляет экземпляр в fallback (`:L566`).
- **Альфа-тест есть только в G-buffer.** `assets_packs/virtual_geometry/shaders/virtualGeometry/vgGBuffer.frag.glsl:L28` выполняет `discard` при `albedo.a < 0.5`; visibility, resolve и VG-тени требуют непрозрачный материал без текстуры в альфе (`SupportsVisibilityMaterial`, `HasOpaqueAlpha`).
- **Размер команды отрисовки.** Одна команда на кластер (до 128 треугольников) - малая гранулярность для аппаратного растеризатора; объединения команд нет.
- **Память.** Резидентный ассет дублирует вершины и индексы в CPU и GPU, а с `VisibilityBuffers` - ещё две копии (`virtualMeshAsset.cpp:L216-L224`).
- **Лимиты GPU.** Ёмкость сегмента батча (число кластеров среза × число экземпляров) должна быть не больше `MaxDrawIndirectCount`; иначе кадр откатывается на CPU (`virtualGeometryRenderer.cpp:L910-L915`).
- **Равенство разрезов - дисциплина, а не гарантия.** Равенство GPU- и CPU-разреза держится на дисциплине `precise` и одинаковом порядке операций (`assets_packs/virtual_geometry/shaders/virtualGeometry/vgCullCommon.glsl:L1-L4`); менять формулу с одной стороны нельзя.
- **Ассеты и сцены.** Пак `virtual_geometry` не входит в сборки Web/Android/Quest (`pack.json`), поэтому `.vmesh` и его конвейеры - только десктоп.

!!! bug "Подозрение"
    `assets_packs/virtual_geometry/shaders/virtualGeometry/vgCullCommon.glsl:L6` в комментарии указывает размер структуры экземпляра 176 байт, тогда как C++-зеркало проверено `static_assert(sizeof(VirtualGeometryCullInstanceGpu) == 240)` (`src/engine/renderModule/virtualGeometry/virtualGeometryGpuSelection.h:L53`). Структура в шейдере (`:L7-L23`) содержит поля предыдущего кадра, то есть расхождение выглядит как устаревший комментарий. Остаётся, вердикта нет. В `vgCullCommon.glsl:L1-L4` комментарий называет путь `virtualGeometryModule/runtime/virtualGeometrySelection.cpp`; он по-прежнему верен.

!!! bug "Подозрение"
    `src/engine/renderModule/virtualGeometry/virtualGeometryRenderer.cpp:L628-L629`: один стриминговый экземпляр переводит выбор на CPU для всех резидентных экземпляров кадра, при этом `visibilityEligible` уже мог быть обнулён раньше (`:L591-L596`). Это ограничение дизайна, но оно не документировано в комментариях рядом. Остаётся.

## 9. Связанные уроки курса

- [Экранная ошибка и разрез DAG](../../course/c5-virtual-geometry/screen-space-error.md) - формула \( \text{px} = e \cdot S / d \) и предикат разреза; здесь не повторяются.
- [Построение кластерного DAG](../../course/c5-virtual-geometry/cluster-dag-build.md) - теория групп, замков границ и монотонной ошибки.
- [Frustum и BVH](../../course/c5-virtual-geometry/frustum-bvh.md) - отсечение сфер и обход иерархии.
- [GPU culling и indirect draw](../../course/c5-virtual-geometry/gpu-culling-indirect.md) - инстанс/кластер-проходы, `drawIndexedIndirectCount`.
- [HZB-окклюзия](../../course/c5-virtual-geometry/hzb-occlusion.md) - двухфазная схема.
- [Стриминг](../../course/c5-virtual-geometry/streaming.md), [Visibility buffer](../../course/c5-virtual-geometry/visibility-buffer.md), [Software raster](../../course/c5-virtual-geometry/software-raster.md).
- Wiki: [[virtual-geometry-cooker]], [[vmesh-format]], [[virtual-geometry-runtime]], [[virtual-geometry-streaming]], [[screen-space-error-lod-cut]].
