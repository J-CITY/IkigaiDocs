---
title: JSON-описание render pipeline
description: Схема RenderGraphPipeline::Descriptor, поля PipelineStage, значения DrawContent и их обработка в runStage, политики Once/UpdateInterval/Bypass/Unsupported, hot reload настроек
verified_at: c5ac025c
---

# JSON-описание render pipeline

## 1. Назначение и границы

Весь набор проходов кадра (G-buffer, тени, освещение, пост-обработка, GI) задан **данными**: JSON-файлом, который десериализуется в `RenderGraphPipeline::Descriptor` через serdepp. `GameRenderer` лишь интерпретирует этот список. Страница описывает схему файла, поля стадии, то, что делает `runStage` для каждого значения `DrawContent`, и ограничения горячей перезагрузки. Каркас вызовов рендера - в [architecture](architecture.md); компиляция графа зависимостей между стадиями (ключ `Graph`) - в [render-graph](render-graph.md); материалы - в `materials` (E5.6).

## 2. Место в архитектуре

```mermaid
flowchart LR
    CLI["--pipeline / render.json 'pipeline'"] --> INIT["GameRenderer::Init"]
    SCN["scene.json 'RenderPipeline'"] --> RS["GameRenderer::renderScene<br/>(смена pipeline при переходе)"]
    INIT --> PARSE["UTILS::FromJson&lt;Descriptor&gt;"]
    RS --> PARSE
    PARSE --> RES["ResolvePipelineSettings<br/>Settings / SettingsAsset"]
    RES --> CTOR["RenderGraphPipeline ctor<br/>compileGraph, loadStages"]
    CTOR --> RUN["runStage по mGraphPlan.Schedule"]
```

### Как сцена выбирает pipeline

1. Старт: `GameRenderer::Init` создаёт Descriptor с единственной стадией `Forward` (`DrawContent::FORWARD`); если `DriverInterface::settings.pipeline` не пуст (CLI `--pipeline` или `pipeline` в `render.json`), то он заменяется загруженным файлом (`src/engine/renderModule/gameRenderer.cpp:L185-L201`). Путь запоминается как `mStartupPipelineAsset`.
2. Сцена: `Scene::renderPipelineAsset` заполняется из ключа `"RenderPipeline"` JSON сцены (`src/engine/sceneModule/sceneLoading.cpp:L124`, `:L222`).
3. Каждый кадр `renderScene` выбирает `asset`: пустой путь сцены **или** CLI-переопределение pipeline означает «стартовый» (`src/engine/renderModule/gameRenderer.cpp:L226-L228`). Если `asset != mActivePipelineAsset`, pipeline пересоздаётся (пустой путь = одна стадия `Forward`) (`:L229-L247`).
4. Ограничение: `Execution.FramesInFlight` нового pipeline должен совпасть со стартовым значением, иначе `invalid_argument` (`src/engine/renderModule/gameRenderer.cpp:L2479-L2481`).

## 3. Основные типы

| Тип | Файл:строки | Роль |
|---|---|---|
| `RenderGraphPipeline::Descriptor` | `src/engine/renderModule/gameRenderer.h:L361-L399` | Корень JSON |
| `RenderGraphPipeline::TextureDesc` | `src/engine/renderModule/gameRenderer.h:L241-L269` | Элемент `Textures` |
| `RenderGraphPipeline::FrameDesc` | `src/engine/renderModule/gameRenderer.h:L271-L288` | Элемент `FrameBuffers` |
| `RenderGraphPipeline::BufferDescriptor` | `src/engine/renderModule/gameRenderer.h:L290-L311` | Элемент `Buffers` |
| `RenderGraphPipeline::SettingsDescriptor` | `src/engine/renderModule/gameRenderer.h:L313-L337` | Блок `Settings` / файл `SettingsAsset` |
| `RenderGraphPipeline::LightPassDescriptor` | `src/engine/renderModule/gameRenderer.h:L339-L360` | Элемент `LightPasses` |
| `PipelineStage::Descriptor` | `src/engine/renderModule/gameRenderer.h:L103-L195` | Одна стадия |
| `DrawContent` | `src/engine/renderModule/gameRenderer.h:L75-L97` | Что стадия делает |
| `PipelineExecution` | `src/engine/renderModule/renderGraph/pipelineExecution.h:L13-L46` | Блок `Execution` |
| `GRAPH::Descriptor` | `src/engine/renderModule/renderGraph/renderGraphDescriptor.h:L20-L34` | Блок `Graph` |
| `ResolvePipelineSettings` | `src/engine/renderModule/gameRenderer.cpp:L2008-L2188` | Слияние настроек и валидация |
| `RenderGraphPipeline::loadStages` | `src/engine/renderModule/gameRenderer.cpp:L3111-L3261` | Создание рантайм-стадий |

## 4. Схема Descriptor

### 4.1 Корень

Поля и значения по умолчанию заданы в `serde` (`src/engine/renderModule/gameRenderer.h:L380-L398`):

| Ключ | Тип | По умолчанию | Смысл |
|---|---|---|---|
| `Name` | string | обязателен | Имя pipeline |
| `SettingsAsset` | string | `""` | Путь к отдельному JSON настроек (`SettingsDescriptor`) |
| `Settings` | object | пусто | Встроенные настройки материалов и текстур |
| `TemporalJitter` | bool | `false` | Разрешает jitter проекции (используется, только если есть включённая стадия `TAA`) |
| `Textures` | array | `[]` | Текстуры pipeline |
| `FrameBuffers` | array | `[]` | Наборы вложений |
| `Buffers` | array | `[]` | UBO/SSBO уровня pipeline |
| `StartStages` | array | `[]` | Стадии, выполняемые при (пере)инициализации |
| `Stages` | array | обязателен | Покадровые стадии |
| `LightPasses` | array | `[]` | Группы стадий «на каждый свет» |
| `Graph` | object | `Enabled=false` | Режим явного графа ([render-graph](render-graph.md)) |
| `Execution` | object | пусто | `FramesInFlight`, `DrivenMode`, `AsyncCompute`, `GpuShadowViews`, `GpuMaterialTable`, `GpuGeometryPool` |
| `ScreenProbes`, `TemporalDenoisers` | object/array | выключено | Параметры GI (см. E5.10). Поле `SurfaceCache` есть в `Descriptor`, но в `serde` не объявлено, из JSON не читается (`src/engine/renderModule/gameRenderer.h:L380-L398`) |

`TemporalJitter` читается в `renderScene`: jitter применяется, если `TemporalJitter` и в `mStages` есть включённая стадия с именем `TAA`; при активном upscaler jitter берётся из `IUpscaler::jitter`: SDK задаёт его только для FSR (число фаз и смещение запрашиваются у FFX API, `src/engine/renderModule/backends/fsrUpscalerCommon.h:L99-L119`), а для DLSS (NGX и Streamline) движок использует собственную последовательность Хэлтона с числом фаз `max(8, ceil(8*r^2))` для NGX и `max(8, floor(8*площадь_display/площадь_render))` для Streamline (`src/engine/renderModule/backends/dlssUpscalerCommon.h:L111-L114`, `src/engine/renderModule/backends/streamlineRuntime.cpp:L300-L302`). Без upscaler при `TemporalJitter` и включённой `TAA` jitter - Хэлтон (2, 3) по `mFrameCount % 8` (`src/engine/renderModule/gameRenderer.cpp:L696-L729`).

### 4.2 Textures

`TextureDesc` (`src/engine/renderModule/gameRenderer.h:L241-L269`):

| Ключ | Тип | По умолчанию | Смысл |
|---|---|---|---|
| `Name` | string | обязателен | Идентификатор |
| `Path` | string | `""` | Файл-источник (текстура ассета) |
| `Resource` | `TextureResource` | пусто | `Width/Height/TexType/PixelType/UseMipmap/...` |
| `Scale` | float | 1 | Множитель размера |
| `Size` | `DISPLAY` / `RENDER` / `FIXED` | `DISPLAY` | База размера: размер окна, внутренний размер рендера (при upscaler) или явный |
| `History` | bool | `false` | Двойная буферизация (см. ниже) |
| `Persistent` | bool | `false` | Флаг пользовательского контракта; в рантайме читается как условие неприменимости алиасинга |
| `Transient` | bool | `false` | Кандидат на aliasing в режиме явного графа |
| `FullMipChain` | bool | `false` | Выделить `floor(log2(max(w,h)))+1` мипов для пирамид (HZB) |

Правила разрешения размера в `resize`: ширина/высота 0 в `Resource` означают «взять базу и умножить на `Scale`»; для `FIXED` размеры обязательны (`src/engine/renderModule/gameRenderer.cpp:L2894-L2922`). `FullMipChain` допустим только для 2D-рендер-текстуры с `UseMipmap=false`, без `Path` и без `History` (`:L2917-L2921`).

**`History`.** Для текстуры `X` с `History` создаются две: `X` и `XPrevious`; в конце кадра `advanceHistory` меняет их местами и переключает набор framebuffer-ов на «альтернативный» (`src/engine/renderModule/gameRenderer.cpp:L3092-L3109`). Так TAA читает `HistoryPrevious` и пишет `History` (в `migrated.json` см. `Uniforms.History = "HistoryPrevious"` у стадии `TAA`, `assets/engine/renderPipeline/migrated.json:L1103-L1119`).

!!! info "Вывод"
    `History` - это не отдельный тип ресурса, а соглашение об именах: пара `X`/`XPrevious` + swap указателей раз в кадр. В режиме явного графа `XPrevious` объявляется как импортируемый read-only ресурс, а `X` - экспортируемый (`src/engine/renderModule/renderGraph/pipelineGraphAdapter.cpp:L221-L231`).

### 4.3 FrameBuffers и Buffers

- `FrameDesc`: `Name`, `Textures` (список цветовых вложений), `Depth`, `Mip`, `Layer` (по умолчанию 0). Имя framebuffer-а совпадает с полем `FrameBuffer` стадии.
- `BufferDescriptor`: `Name`, `Type` (`UNIFORM`/`STORAGE`, по умолчанию `UNIFORM`), `Size`, `Stride`, `Count`, `Usage` (список `PipelineBufferUsage`: `STORAGE`, `INDIRECT`, `VERTEX`, `INDEX`, `TRANSFER_SRC`, `TRANSFER_DST`, `READBACK`) (`src/engine/renderModule/gameRenderer.h:L290-L311`, `src/engine/renderModule/renderGraph/computeStageDescriptor.h:L11`). Для SSBO `Count` - альтернатива устаревшему `Size`.

### 4.4 Settings и SettingsAsset

`SettingsDescriptor` содержит `Textures` (замена одноимённых текстур целиком), `Materials` (путь материала -> карта uniform-ов) и `Groups` (набор материалов + общие uniforms + `Rename`) (`src/engine/renderModule/gameRenderer.h:L313-L337`). `ResolvePipelineSettings`:

1. Раскрывает `Groups` в `Materials`; затем накладывает `Settings`, затем `SettingsAsset` (позже загруженное перекрывает).
2. Для каждой стадии (`StartStages`, `Stages`, четыре списка каждого `LightPass`) берёт uniforms материала стадии и поверх накладывает **явные** `Uniforms` стадии (явные значения важнее) (`src/engine/renderModule/gameRenderer.cpp:L2008-L2059`).
3. Замена текстуры по неизвестному имени - `runtime_error` (`:L2028`).

Пример из пресета: блок `Settings` в начале `hybrid-gi.json` (`assets_packs/raytracing/renderPipeline/hybrid-gi.json:L3-L15`):

```json
"Settings": {
    "Textures": [],
    "Materials": {
      "/materials/render/portable/environmentCapture.mat": {
        "data_UBOMode": 0,
        "data_UBORotation": 0.0,
        "data_UBOIntensity": 1.0,
        "data_UBOSunDirection": {
          "X": 0.4,
          "Y": 0.75,
          "Z": 0.25,
          "W": 8.0
        },
```

### 4.5 Execution

`PipelineExecution` (`src/engine/renderModule/renderGraph/pipelineExecution.h:L13-L46`): `FramesInFlight` (целое 1..4, иначе исключение при разборе), `DrivenMode` (`AUTO`/`CPU`/`GPU`, `src/engine/renderModule/renderGraph/submissionMode.h:L4`), `AsyncCompute`, `GpuShadowViews`, `GpuMaterialTable`, `GpuGeometryPool` (все bool, по умолчанию `false`). `FramesInFlight > 1` включает режим `PIPELINED` ([architecture](architecture.md), раздел 6.2). **Ни один поставляемый pipeline не задаёт `FramesInFlight`**, поэтому по умолчанию кадр в полёте один; больше - только если запустить с `--render-executor pipelined` (тогда `framesInFlight = 2`, `src/engine/renderModule/backends/driverFactory.cpp:L277`).

Как используется `DrivenMode`: если значение не `CPU` (при отсутствии считается `CPU`), `GameRenderer::setPipeline` ищет стадию `Geometry` (`DEFERRED`, `OverrideMaterial`, портативный gbuffer-шейдер) и делает её `mGpuSceneStage`; обычные drawable-ы этой стадии рисуются через GPU scene (`drawGpuScene`) вместо цикла по `RenderChunk`. Без такой стадии печатается `GPU_SCENE_FALLBACK` (`src/engine/renderModule/gameRenderer.cpp:L1790-L1811`). `GpuMaterialTable` и `GpuGeometryPool` работают только на DX12 при достаточных bindless-возможностях (`:L1808-L1829`); `GpuShadowViews` передаёт GPU scene в `captureShadows` (`:L1376-L1384`).

Из 25 production-pipeline блок `Execution` есть только в `assets_packs/virtual_geometry/renderPipeline/rendering/vg-occlusion.json` (`{"DrivenMode": "AUTO"}`, `:L3-L5`). Блока `Graph` нет ни у одного ([render-graph](render-graph.md)). Побочный эффект адаптера графа: `resolveGraphBarriers` печатает в `std::cout` строку `GRAPH_IMAGE_BARRIERS pass=... count=... conservative=...` для каждого прохода с образными барьерами при каждом вызове (создание pipeline и hot reload; не покадрово) (`src/engine/renderModule/renderGraph/pipelineGraphAdapter.cpp:L508-L511`).

!!! info "Вывод"
    `Execution` перестал быть «просто числом кадров»: он решает, какая стадия станет GPU-driven источником геометрии и какие GPU-таблицы материалов создаются.

## 5. Поля стадии (`PipelineStage::Descriptor`)

Источник - `serde` в `src/engine/renderModule/gameRenderer.h:L149-L208`. Обязательны только `Name` и `Draw`.

| Группа | Ключи (по умолчанию) |
|---|---|
| Идентичность | `Name`, `Draw` |
| Ресурсы | `Material` (`""`), `FrameBuffer` (`""` = бэкбуфер), `Bindings` (карта), `Uniforms` (карта: число, вектор, bool или **строка = имя текстуры pipeline**), `BufferLinks` (имя буфера в шейдере -> буфер pipeline), `BufferOverrides` |
| Очистка | `ClearColor` (true), `ClearDepth` (true), `ClearValue` ((0,0,0,1)), `OverrideMaterial` (false) |
| Расписание | `Enabled` (true), `Once` (false), `UpdateInterval` (1), `Bypass` ({}), `Unsupported` ("ERROR") |
| Граф | `Reads`, `Writes`, `ResourceUses` (`{Resource, Version, Access}`), `After`, `SideEffect`, `Queue` (`GRAPHICS`/`ASYNC_COMPUTE`) |
| Compute/RT | `DispatchTexture`, `Program`, `LaunchTexture`, `LaunchX/Y/Z`, `RaygenRecord`, `HitGroupOffset`, `Progressive`, `PushConstants`, `Compute` (блок `ComputeStageDescriptor`) |
| Тени | `ShadowType` (`directional`/`spot`/`pointCube`), `ShadowRange` (100), `ShadowFace` (-1), `ShadowLightId` (-1), `VirtualGeometryShadows` |
| Прочее | `LightPass`, `Additive`, `PresentationSink`, `IncludeEditorUI` |

Уникальность имён внутри группы проверяет `loadStages`: «Duplicate pipeline stage» (`src/engine/renderModule/gameRenderer.cpp:L3114-L3117`). Для `FRAME_GENERATION` и `UPSCALE` дополнительно требуются конкретные ключи `Bindings` (см. ниже).

## 6. `DrawContent`: что делает `runStage`

Перечисление - `src/engine/renderModule/gameRenderer.h:L75-L97`. Тело `runStage` - лямбда в `renderScene` (`src/engine/renderModule/gameRenderer.cpp:L1007-L1472`). Порядок проверок важен: сначала общие ранние выходы, потом ветки по `Draw`.

**Общие ранние выходы** (`:L1008-L1045`):

1. Стадия выключена (`Enabled=false`) **или** включён upscaler и имя стадии `TAA` либо `fxaa` -> «пропуск». Для `LIGHT_ACCUMULATION` выполняются только `InitStages` светового прохода. Иначе для каждой пары `Bypass[выход] = вход` в `mTextures` имя `выход` перепривязывается к текстуре `вход` (подмена указателя, копирования нет). Если `Bypass` пуст и есть framebuffer - он просто очищается.
2. `Once && mExecuted` -> уже выполнена.
3. `UpdateInterval < 1` -> `runtime_error`. Для `UpdateInterval > 1` стадия выполняется, когда `mFrameCount % UpdateInterval == 0`, но не в нулевой кадр.
4. Особый случай по имени `CloudShadowMap`: обновляется по флагу `mCloudShadowNeedsUpdate`.

| `Draw` | Что происходит |
|---|---|
| `FORWARD` | Универсальный путь: framebuffer, viewport, clear, `bindStage`, затем отрисовка drawable-ов всех четырёх списков `RenderChunk` (непрозрачные forward+deferred, прозрачные forward+deferred), (drawable-ы, уже принятые GPU scene, пропускаются), плюс `ParticleRenderer::drawWorld` (`:L1413-L1434`, `:L1450-L1454`) |
| `DEFERRED` | Тот же путь; рисует непрозрачные списки (G-buffer). Для стадии `mGpuSceneStage` дополнительно `drawGpuScene`, а для `Geometry` при включённой virtual geometry - `drawGeometry` (`:L1446-L1448`) |
| `TRANSPARENT_GEOMETRY` | Рисует прозрачные списки forward/deferred, затем частицы (`:L1431-L1434`, `:L1450-L1454`) |
| `SHADOW` | `captureShadows(...)`: проекции cascade/spot/point, опционально GPU-driven теневые виды (`:L1375-L1383`) |
| `QUAD` | Полноэкранный треугольник (`mFullscreenMesh`) с материалом стадии; без `Material` - `runtime_error` (`:L1384-L1389`) |
| `UPSCALE` | Если есть `mUpscaler`: `dispatch` SDK-апскейлера над привязками `Color/Depth/MotionVectors/Output` (опц. `Exposure/Reactive/Transparency`); при `UnsupportedUpscaler` и `Unsupported=="BYPASS"` падает в путь `QUAD` со spatial-материалом стадии; при `"ERROR"` исключение пробрасывается (`:L1290-L1360`) |
| `FRAME_GENERATION` | Собирает `FrameGenerationInputs` (цвет, UI, глубина, векторы движения, матрицы, jitter) и вызывает `dispatchFrameGeneration`; при `"ERROR"` и неподдерживаемой технологии - `UnsupportedFrameGeneration` (`:L1249-L1289`). Разрешён только в главном списке `Stages` и обязан быть `PresentationSink` |
| `GUI` | `renderGui(scene)`; при `IncludeEditorUI` - `renderPresentationUI` (`:L1390-L1396`) |
| `COMPUTE` | Три ветки: блок `Compute` -> `runComputeStage`; `Program` -> `runRayTracingStage`; иначе материал + `DispatchTexture` -> `dispatch(ceil(w/lx), ceil(h/ly), ceil(d/lz))` по размеру целевой текстуры и `LocalSize` шейдера (`:L1218-L1244`) |
| `RAY_TRACE` | `runRayTracingStage` (`:L1245-L1248`) |
| `CLEAR` | Общий путь: bind framebuffer + viewport + `clear` без отрисовки; специальной ветки в `runStage` нет |
| `LIGHT_ACCUMULATION` | Для каждого подходящего света запускает `CaptureStages` (теневые стадии под тип света, с учётом `ShadowBudget`), `PrepareStages`, `ResolveStages` (аддитивные); `InitStages` выполняются один раз в начале (`:L1116-L1215`) |
| `VECTOR_WORLD` | `renderGui(scene, true)` - векторная графика в мировом пространстве (`:L1410-L1412`) |
| `PRIMITIVES_WORLD` / `PRIMITIVES_SCREEN` | `mPrimitives.render` с матрицей вида-проекции в соответствующем пространстве (`:L1397-L1400`) |
| `WEATHER` | `ParticleRenderer::drawWeather` по активной `EnvironmentSystem` сцены; нужна текстура `CloudDepth` (`:L1401-L1409`) |
| `VIRTUAL_GEOMETRY_VISIBILITY` / `_RESOLVE` | Visibility buffer: `drawVisibility` с очисткой int-вложения / `resolveVisibility` в G-buffer (`:L1054-L1070`) |
| `VIRTUAL_GEOMETRY_POST`, `GPU_SCENE_OCCLUSION_POST` | Вторая фаза HZB-occlusion: `recordOcclusionPost` + дорисовка (`:L1076-L1115`) |

!!! warning "Не подтверждено"
    Номера строк внутри таблицы приведены по чтению последовательности `if` в `runStage`; ветки `LIGHT_ACCUMULATION`, `VIRTUAL_GEOMETRY_*` и `RAY_TRACE` разобраны на уровне структуры, но не по каждому шагу. Точные границы смотрите прямо в `src/engine/renderModule/gameRenderer.cpp:L1007-L1472`.

### 6.1 Политики `Once`, `UpdateInterval`, `Bypass`, `Unsupported`

- **`Once`.** После первого выполнения `mExecuted=true`, дальше стадия пропускается. После горячей перезагрузки, если описание стадии или её выходы изменились, `mExecuted` сбрасывается (`src/engine/renderModule/gameRenderer.cpp:L2661-L2667`).
- **`UpdateInterval`.** Каждые N кадров (по счётчику `mFrameCount`); значения <1 запрещены. Пример: тяжёлые карты окружения.
- **`Bypass`.** Работает только когда стадия выключена (`Enabled=false`, или TAA/fxaa при upscaler). Это **подмена текстуры по имени**: `mTextures["Optional_fog"] = mTextures["Optional_depthOfField"]`. Последующие стадии, читающие `Optional_fog`, увидят вход предыдущей. Так в `migrated.json` построена цепочка «пост-эффектов по выбору».
- **`Unsupported`.** `"ERROR"` (по умолчанию) или `"BYPASS"`. Допустимые значения проверяются для `UPSCALE`, `FRAME_GENERATION`, compute-стадий и VG post-стадий (`src/engine/renderModule/gameRenderer.cpp:L3123`, `:L3142`, `:L3175`; `src/engine/renderModule/renderGraph/computeStage.cpp:L359`, `:L401`; `src/engine/renderModule/virtualGeometry/virtualGeometryPostStage.cpp:L28`). Смысл: при отсутствии аппаратной возможности либо бросить исключение, либо тихо использовать запасной путь.

Пример цепочки `Bypass` из `migrated.json` (`assets/engine/renderPipeline/migrated.json:L1036-L1053`):

```json
"Name": "volumetricLight",
"Draw": "QUAD",
"Material": "/materials/render/portable/volumetricLight.mat",
"FrameBuffer": "Optional_volumetricLight",
"Uniforms": {
  "Scene": "Composed",
  "Depth": "Depth",
  "DirectionalShadow": "DirectionalShadow",
  "SpotShadow": "SpotShadow",
  "PointShadow": "PointShadow"
},
"ClearColor": true,
"ClearDepth": false,
"Enabled": false,
"Bypass": { "Optional_volumetricLight": "Composed" }
```

Здесь `Uniforms` со строкой (`"Composed"`) означает «привязать текстуру pipeline с таким именем к sampler-у `Scene`».

### 6.2 Стадии с жёстко заданными именами

Некоторая логика привязана к **строковому имени** стадии, а не к полю. Переименование сломает поведение без сообщения об ошибке:

| Имя | Где используется |
|---|---|
| `TAA` | Условие jitter (`src/engine/renderModule/gameRenderer.cpp:L696-L699`); пропускается при upscaler (`:L1009`) |
| `fxaa` | Пропускается при upscaler (`:L1008`) |
| `Geometry` (+`DEFERRED`) | VG: `drawGeometry`, пара visibility/resolve, `OverrideMaterial` (`:L831`, `:L1446`, `:L1797`, `:L2382`) |
| `CloudShadowMap` | Расписание обновления, запрет в explicit graph (`:L1032-L1034`, `:L1463`; `src/engine/renderModule/renderGraph/pipelineGraphAdapter.cpp:L269-L270`) |
| `PrepareFrameGenMotion`, `PrepareUpscaleVelocity` | Подстановка jitter-delta и `FrameState` (`:L1048`, `:L1362-L1365`) |
| `AtmosphereTransmittance`, `AtmosphereSkyView`, `AtmosphereAerial` | Привязка LUT атмосферы (`:L1839-L1846`) |

Также имена текстур `CloudDepth`, `ShapeNoise`, `DetailNoise`, `CurlNoise`, `CloudShadowMap`, `Display` используются движком неявно, поэтому исключены из aliasing (`src/engine/renderModule/renderGraph/pipelineGraphAdapter.cpp:L53-L58`).

## 7. Практические примеры

### 7.1 Состав `migrated.json`

`assets/engine/renderPipeline/migrated.json` - базовый deferred-pipeline: 38 текстур, набор framebuffer-ов, 34 стадии, без `StartStages`, `LightPasses`, `Graph`, `Execution`. Верхние ключи: `Name`, `TemporalJitter` (true), `Textures`, `FrameBuffers`, `Buffers` (пуст), `Stages`. Последовательность стадий:

`DirectionalShadow`, `SpotShadow`, `PointShadow` (`SHADOW`) -> `Geometry` (`DEFERRED`) -> `SSAO`, `ScreenSpaceShadows`, `Lighting`, `SSR`, `SSGI`, `Compose` (`QUAD`) -> `Transparent` (`TRANSPARENT_GEOMETRY`) -> цепочка опциональных (`volumetricLight`, `godRays`, `depthOfField`, `fog`, все с `Enabled:false` + `Bypass`) -> `TAA` -> `SaveDepth` -> `MotionBlur` -> `BloomExtract/Horizontal/Vertical` -> `Tonemap` -> опциональные пост-эффекты (`chromaticAbberation` ... `fxaa`) -> `Present` -> `GUI`.

Текстуры с `History: true` - `History` и `DepthHistory` (`assets/engine/renderPipeline/migrated.json:L310-L342`). G-buffer-framebuffer (`assets/engine/renderPipeline/migrated.json:L614-L625`):

```json
{
  "Name": "Geometry",
  "Textures": ["Velocity", "Normals", "Albedo", "Roughness"],
  "Depth": "Depth"
}
```

(в файле массив развёрнут построчно). Стадия G-buffer (`assets/engine/renderPipeline/migrated.json:L899-L915`) использует `OverrideMaterial: true` и `ClearValue` (0,0,0,0). Финал кадра: `Present` (`QUAD`, `FrameBuffer: ""` = бэкбуфер, материал `copy.mat`) и `GUI` (`Draw: GUI`, без очистки) (`assets/engine/renderPipeline/migrated.json:L1354-L1369`).

### 7.2 Остальные пресеты

Pipeline-файлы лежат в `assets/engine/renderPipeline/` (7 файлов) и в `assets_packs/<pack>/renderPipeline/` (18 файлов в пакетах `environment`, `presentation`, `raytracing`, `screen_probes`, `virtual_geometry`, `weather`); всего 25. Пакет монтируется в `/`, поэтому путь `/renderPipeline/...` не содержит имени пакета. Числа - количество стадий в `Stages`.

| Файл | Стадий | Назначение |
|---|---|---|
| `assets/engine/renderPipeline/migrated.json` | 34 | Базовый deferred (см. выше) |
| `migrated-lite.json` | 34 | Те же стадии с другими `Enabled` у `ScreenSpaceShadows`, `SSR`, `SSGI`, `TAA`, `MotionBlur` |
| `migrated-all-post.json` | 34 | Те же стадии с включёнными опциональными пост-эффектами |
| `lighting-demo.json`, `-lite.json`, `-clouds.json` | 37/29/33 | Демо освещения: многосветовая тень через `LightPasses`, облака |
| `vector-sdf.json` | 4 | Векторный/SDF-текст UI |
| `assets_packs/presentation/renderPipeline/migrated-upscale.json` | 38 | Базовый + `UPSCALE` |
| `assets_packs/presentation/renderPipeline/migrated-frame-generation.json` | 41 | Базовый + upscale + `FRAME_GENERATION` |
| `assets_packs/virtual_geometry/renderPipeline/vg-visibility-resident.json` | 36 | Базовый + `VgVisibility`/`VgResolve` |
| `assets_packs/virtual_geometry/renderPipeline/rendering/vg-occlusion.json` | 46 | VG + HZB-occlusion, единственный с `Execution` |
| `assets_packs/environment/renderPipeline/environment-ibl.json`, `-hdr.json` | 35/35 | Захват окружения и IBL/HDR |
| `environment-clouds.json`, `-lite.json`, `-dynamic.json` | 39/39/123 | Объёмные облака |
| `assets_packs/raytracing/renderPipeline/hybrid-shadows/-ao/-gi/-reflections.json` | 38/39/39/40 | Гибрид растеризации и трассировки |
| `hybrid-ddgi.json`, `hybrid-ddgi-all.json`, `hybrid-all.json` | 40/46/45 | DDGI и комбинации RT-эффектов |
| `assets_packs/screen_probes/renderPipeline/rendering/hybrid-sp.json` | 47 | Screen-probe GI (блоки `ScreenProbes`, `TemporalDenoisers`) |
| `assets_packs/weather/renderPipeline/weather.json` | 42 | Погода: облака, `WEATHER`, `CLEAR` |

Прежние варианты `*-legacy`, `hybrid-sp-rt`, `hybrid-*-emissive`, `*-motion` в дереве больше не найдены. Назначение выведено из имён, ключей и числа стадий; содержимое отдельных стадий не проверялось.

## 8. Ограничения и типичные ошибки

- **Горячая перезагрузка только настроек.** `pollSettings` раз в 60 кадров (`mFrameCount % 60 == 0`, `src/engine/renderModule/gameRenderer.cpp:L665-L667`) сравнивает время записи pipeline-файла и `SettingsAsset`. `reloadSettings` перечитывает файл и сравнивает JSON «структуры» (всё, кроме `Settings` и `SettingsAsset`); при различии бросает «Pipeline graph changed; restart to apply resource/stage changes. Only Settings/SettingsAsset can reload live.» (`:L2580-L2597`). Ошибка печатается один раз на правку, прежние настройки остаются активными (`:L2560-L2578`).
- При успешной перезагрузке изменённые текстуры пересоздаются (`resize`), стадии с изменённым описанием получают `mExecuted=false`, история сбрасывается (`HistoryReason::PipelineReload`), а `mIsInitialized=false` заставляет повторить `StartStages` (`:L2660-L2696`).
- Явные `Uniforms` стадии перекрывают `Settings`: при правке `Settings` значение «не работает», если оно же задано в стадии.
- `Bypass` без `Enabled:false` не делает ничего; цепочки `Bypass` надо строить последовательно (каждый выход ссылается на предыдущий, иначе пост-цепочка разорвётся).
- Переименование стадий с жёсткими именами (раздел 6.2) ломает поведение молча.
- В light pass запрещены дочерние стадии с `Once`, `UpdateInterval != 1`, `Enabled=false` и вложенный `LIGHT_ACCUMULATION`; нужны ровно 6 point-граней, 1 spot и 1 directional capture (`src/engine/renderModule/gameRenderer.cpp:L2063-L2103`).
- Если устройство не умеет RG32_INT-вложения, `ConfigureVgVisibility` удаляет пару `VgVisibility`/`VgResolve` и их ресурсы из дескриптора (при `Graph.Enabled` - исключение) (`src/engine/renderModule/gameRenderer.cpp:L2363-L2455`).
- `FRAME_GENERATION` допустим только в главном списке `Stages` (`src/engine/renderModule/gameRenderer.cpp:L2114-L2118`, `:L3119-L3129`).

!!! bug "Подозрение"
    При `Enabled=false` и непустом `Bypass` стадия `LIGHT_ACCUMULATION` обрабатывается раньше проверки `Bypass`: выполняются только её `InitStages` (`src/engine/renderModule/gameRenderer.cpp:L1010-L1015`). Если автор рассчитывал на подмену текстур для такой стадии, она не произойдёт. Наблюдение по порядку проверок, не вердикт.

## 9. Связанные уроки курса

- [Render graph](../../course/c2-gpu/render-graph.md)
- [Кадры в полёте](../../course/c2-gpu/frames-in-flight.md)
- Соседние страницы: [architecture](architecture.md), [render-graph](render-graph.md), [материалы](materials.md), [lighting-shadows-post](lighting-shadows-post.md).
