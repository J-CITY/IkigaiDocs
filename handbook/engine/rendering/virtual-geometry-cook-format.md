---
title: Virtual geometry - кук и формат .vmesh
description: Офлайн-Cooker (clusterize, partition, simplify, DAG), настройки и значения по умолчанию, структуры формата v1 и v2, страницы, переходы и валидация
verified_at: c5ac025c
lines_synced_from: c5ac025c
---

# Virtual geometry - кук и формат `.vmesh`

## 1. Назначение и границы

Страница описывает офлайн-часть: как из обычной модели получается `.vmesh` и что в нём лежит. Рантайм-часть - в [обзоре](virtual-geometry.md), [рантайме](virtual-geometry-runtime.md) и [стриминге](virtual-geometry-streaming.md). Математика предиката разреза (`Error`, `ParentError`, сферы) уже разобрана в [уроке C5.5](../../course/c5-virtual-geometry/screen-space-error.md) и здесь только упоминается.

Теоретическая основа кука - DAG кластеров, как в статье Karis, Stubbe, Wihlidal, «A Deep Dive into Nanite Virtualized Geometry» (SIGGRAPH 2021, Advances in Real-Time Rendering). Код `buildHierarchy` в комментарии сообщает, что построен по мотивам `clusterlod.h` Арсения Капулкина (Arseny Kapoulkine, MIT) (`src/tools/vmeshCooker/vmeshCooker.cpp:L700-L702`), то есть опирается на meshoptimizer: `meshopt_buildMeshletsFlex`, `meshopt_partitionClusters`, `meshopt_simplifyWithAttributes`, `meshopt_simplifySloppy` (версия `MESHOPTIMIZER_VERSION 1030` в `3rd/meshoptimizer/src/meshoptimizer.h:L15`).

!!! info "Вывод"
    Что изменилось в структуре кода с прошлой редакции. Куккер больше не живёт в `src/engine/virtualGeometryModule/cook/` (каталог пуст). Теперь три слоя: (1) формат и IO - `src/engine/virtualGeometryModule/format/` + `vmeshFormat.h`, статическая библиотека `ikigai_vmesh_format` (`cmake/VMeshFormat.cmake:L1-L18`); (2) сам `Cooker`, настройки и защита топологии - `src/tools/vmeshCooker/`, библиотека `ikigai_vmesh_cooker` с приватной зависимостью от `meshoptimizer` (`cmake/VMeshCooker.cmake:L1-L30`); (3) адаптер `ImportedModel` и CLI - в `resourceModule` (`src/engine/resourceModule/tools/vmeshCookModel.cpp`), подключается к манифесту модуля только если цель `ikigai_vmesh_cooker` существует (`cmake/modules/resourceModule.cmake:L79-L84`).

## 2. Место в архитектуре

```mermaid
flowchart TD
    cli["CLI: --cook-vmesh<br/>application.cpp:L121-L125"] --> run["RunVMeshCookCommand"]
    run --> imp["AssimpParser::ImportModel<br/>(+ зависимости файлов)"]
    imp --> inp["MakeCookInput<br/>VMeshCookInput"]
    inp --> ck["CookVMesh → Cooker::run"]
    ck --> data["VMeshData<br/>(плоские массивы + ClusterConsumers)"]
    data --> wr["WriteVMeshPagedFile<br/>v2: метаданные + страницы"]
    wr --> rd["ReadVMeshFile<br/>(проверка чтением)"]
    rd --> stat["ComputeVMeshStatistics → лог"]
```

Куккер собирается только на Windows и только при `IKIGAI_ENABLE_VG_COOKER` (по умолчанию `ON`): опция включает `cmake/VMeshCooker.cmake` (`cmake/windows/CMakeLists.txt:L67-L70`) и для целевого приложения задаёт определение `IKIGAI_VG_COOKER` и линковку `ikigai_vmesh_cooker` (`:L247-L250`). Определение `IKIGAI_VG_COOKER` открывает CLI-опции и реализацию `vmeshCookModel.cpp` (`src/engine/resourceModule/tools/vmeshCookModel.cpp:L3`, `:L196`). Сам `vmeshCooker.cpp` теперь не имеет собственной `#if`-обёртки: на платформах без этой библиотеки он просто не собирается. Формат и функции чтения/записи (`vmeshIO`, `vmeshEncoding`) доступны на всех платформах и не зависят от meshoptimizer.

## 3. Основные типы

| Тип | Файл:строки | Роль |
|---|---|---|
| `VMeshCookSettings` | `src/tools/vmeshCooker/vmeshCookSettings.h:L13-L69` | Настройки кука (serdepp) |
| `VMeshCookInput`, `VMeshCookMesh`, `VMeshCookVertex` | `src/tools/vmeshCooker/vmeshCooker.h:L12-L31` | Вход: меши в пространстве модели |
| `VMeshCookReport` | `src/tools/vmeshCooker/vmeshCooker.h:L33-L50` | Счётчики и тайминги |
| `MakeVMeshCookKey` | `src/tools/vmeshCooker/vmeshCooker.cpp:L19-L24` | Ключ кука (хэш источника, настроек, версий) |
| `Cooker` | `src/tools/vmeshCooker/vmeshCooker.cpp:L95-L906` | Конвейер кука (один поток) |
| `CookVMesh` | `src/tools/vmeshCooker/vmeshCooker.cpp:L910-L918` | Точка входа |
| `MakeCookInput`, `CookImportedModel` | `src/engine/resourceModule/tools/vmeshCookModel.cpp:L60-L90` | Адаптер `ImportedModel` → вход куккера |
| `RunVMeshCookCommand` | `src/engine/resourceModule/tools/vmeshCookModel.cpp:L114-L193` | CLI: импорт, кук, запись, проверка, лог |
| `CheckTopology`, `RemoveFinPairs` | `src/tools/vmeshCooker/vmeshCookTopology.cpp:L121`, `:L43` | Защита топологии упрощения |
| `VMeshHeader`, `VMeshCluster`, `VMeshVertex` | `src/engine/virtualGeometryModule/vmeshFormat.h:L59-L117` | Структуры формата v1 |
| `VMeshPagedHeader`, `VMeshPageEntry`, `VMeshTransition` | `src/engine/virtualGeometryModule/vmeshFormat.h:L120-L153` | Структуры формата v2 |
| `WriteVMeshPaged`, `ReadVMeshPagedMetadata`, `ValidateVMesh` | `src/engine/virtualGeometryModule/format/vmeshIO.cpp:L687`, `:L511`, `:L264` | Запись, чтение, проверка |
| `EncodeNormal`, `EncodeTangent` | `src/engine/virtualGeometryModule/format/vmeshEncoding.cpp:L60`, `:L75` | Октаэдральное кодирование |

## 4. Потоки данных и последовательности вызовов

### 4.1 CLI

Опции `--cook-vmesh`, `--cook-output`, `--cook-settings` существуют только в `IKIGAI_VG_COOKER` (`src/engine/coreModule/core/application.cpp:L39-L43`). `RunApplication` после `applyOptions` вызывает кук и возвращает его код **до** создания `App` (`:L120-L125`). `RunVMeshCookCommand` (`src/engine/resourceModule/tools/vmeshCookModel.cpp:L114`):

1. `--cook-output` обязателен; путь модели ищется как есть, затем в игровых ассетах, корнях контент-паков (`RESOURCES::ContentPackRoots`) и движковых ассетах (`ResolveCookModelPath`, `:L92-L112`).
2. Настройки: файл JSON с любыми полями `VMeshCookSettings` (пропущенные берут значения по умолчанию), затем `ValidateCookSettings` (`src/tools/vmeshCooker/vmeshCookSettings.cpp:L52-L57`).
3. Импорт `AssimpParser::ImportModel` с флагами `ModelLoader::getDefaultFlag()`; пока идёт импорт, собираются отпечатки всех прочитанных файлов (размер + FNV-1a) для `SourceHash` (`vmeshCookModel.cpp:L130-L151`).
4. `CookImportedModel`, затем `cookKey = MakeVMeshCookKey(sourceHash, SettingsHash, флаги импорта, версия Assimp)`; внутри хэшируются `CookToolRevision = 1`, `VMeshPagedVersion`, `VMeshVertexLayoutVersion`, `MESHOPTIMIZER_VERSION`, четыре числа версии Assimp, флаги импорта и `SettingsHash` (`:L154-L158`, `src/tools/vmeshCooker/vmeshCooker.cpp:L19-L24`).
5. `WriteVMeshPagedFile(..., settings.PageBytes)`, перечитывание `ReadVMeshFile` (полная валидация), печать статистики, строка `VMESH_COOK_OK` (`vmeshCookModel.cpp:L159-L186`). При исключении: `VMESH_COOK_FAILED`, код 1 (`:L188-L192`).

### 4.2 Шаги `Cooker::run`

```cpp
// src/tools/vmeshCooker/vmeshCooker.cpp:103-114
void run() {
	const auto start = Clock::now();
	m_output = VMeshData {};
	prepare();
	m_report.PrepareSeconds = SecondsSince(start);
	for (MaterialGeometry& material : m_materials) {
		buildMaterial(material);
	}
	finalizeHeader();
	m_report.TotalSeconds = SecondsSince(start);
	ValidateVMesh(m_output);
}
```

Всё работает **в одном потоке**, материалы строятся последовательно. Обработка каждого слота материала независима: кластер никогда не смешивает материалы.

| Шаг | Функция | Что делает |
|---|---|---|
| 1. Склейка (weld) | `weldMaterial` (`:L172-L213`) | `meshopt_generateVertexRemap` по ключу: позиция (при `WeldPositionEpsilon > 0` округляется к сетке), октаэдральная нормаль, UV, **только знак** битангента; `-0` сводится к `+0` (`:L52-L54`). Касательный вектор в ключ не входит |
| 2. Вырожденные | `removeDegenerates` (`:L215-L248`) | Отбрасывает треугольники с совпадающими индексами или позициями; строит массивы позиций и «атрибутов» `normal*NormalWeight, uv*UvWeight` (5 float) |
| 3. Блокировки | `prepare` (`:L144-L170`) | `lockCrossMaterialVertices` (`:L252`), `protectSeams` (`:L374`), `lockNonManifoldVertices` (`:L290`), затем `emitVertices` (`:L392`) |
| 4. Кластеризация | `clusterize` (`:L416-L441`) | `meshopt_buildMeshletsFlex`, затем `meshopt_optimizeMeshletLevel` (уровень 1) |
| 5. Разбиение | `partition` (`:L526-L556`) | `meshopt_partitionClusters` на группы размером около `GroupSize` |
| 6. Упрощение группы | `simplifyGroup` (`:L586-L630`), `simplifyWithTopologyCheck` (`:L635-L691`) | Упрощение с замком границы группы, защита топологии, «залипание» |
| 7. DAG | `buildHierarchy` (`:L703-L781`) | Цикл «partition → lock → merge → simplify → clusterize» до одного кластера |
| 8. Fallback | `buildCutFallback` (`:L786-L833`) или `buildSimplifiedFallback` (`:L852-L871`) | Грубая модель для теней/RT |
| 9. Заголовок | `finalizeHeader` (`:L873-L896`) | AABB, ограничивающая сфера, `LodLevelCount` |

**Блокировки (шаг 3).** Три источника замков, записываемых в `BaseLocks`:

- Позиции, общие для нескольких слотов материалов, блокируются (`meshopt_SimplifyVertex_Lock`): слоты упрощаются независимо, и их общая граница не должна «поползти» (`:L250-L285`).
- Вершины на швах атрибутов (одинаковая позиция, но разные нормаль/UV) получают флаг `meshopt_SimplifyVertex_Protect` (`:L372-L390`).
- Вершины, где поверхность «защемлена» (несколько отдельных вееров треугольников в одной позиции) или где ребро используют более двух треугольников, блокируются через связность «кольца» вершины (union-find, `:L287-L370`).

**Упрощение группы** (`simplifyGroup`). Параметры: `meshopt_SimplifySparse | ErrorAbsolute | ErrorClamped | Permissive`; веса атрибутов все `1.0` (`weights` на `:L588`), потому что масштабирование нормалей и UV на `NormalWeight`/`UvWeight` выполнено заранее в `removeDegenerates` (`:L241-L245`). Эта деталь важна: поле `NormalWeight` управляет весом **через предварительно масштабированные атрибуты**, а не через массив весов `meshopt`.

```cpp
// src/tools/vmeshCooker/vmeshCooker.cpp:588-595
const float weights[AttributeCount] = { 1.0f, 1.0f, 1.0f, 1.0f, 1.0f };
const unsigned int options
	= meshopt_SimplifySparse | meshopt_SimplifyErrorAbsolute | meshopt_SimplifyErrorClamped | meshopt_SimplifyPermissive;
result.resize(merged.size());
float error = 0.0f;
result.resize(meshopt_simplifyWithAttributes(result.data(), merged.data(), merged.size(), material.Positions.data(),
	material.Vertices.size(), PositionStride, material.Attributes.data(), AttributeStride, weights, AttributeCount, locks.data(),
	targetIndexCount, FLT_MAX, options, &error));
```

Замки границ групп (`lockGroupBorders`, `:L560-L582`): вершина (по позиции, через `meshopt_generatePositionRemap`) блокируется, если встречается в нескольких группах, либо «заморожена» (раньше попала в застрявшую группу), плюс `BaseLocks`. Это то условие, из-за которого соседние группы не расходятся по границе - DAG без трещин.

**Защита топологии и «залипание»** (`simplifyWithTopologyCheck`, `:L635-L691`). До `ratioSteps = 3` шагов цели и до `lockRounds = 6` раундов блокировок на шаг. Цель на шаге `s`: \( r_s = r_0 + (r_{stuck} - r_0)\,s/3 \), где \( r_0 \) - `SimplifyRatio`, \( r_{stuck} \) - `SimplifyStuckThreshold`. Каждый раунд: `simplifyGroup`, `RemoveFinPairs`; если результат пуст или превышает \( r_{stuck} \) от входа, шаг считается неудачным; иначе при `PreserveTopology` вызывается `CheckTopology`. При провале функция возвращает список канонических вершин для блокировки (или `0xFFFFFFFF`, если локального средства нет) и раунд повторяется. Временные замки снимаются перед возвратом (`:L681-L683`).

`CheckTopology` проверяет (комментарий и реализация: `src/tools/vmeshCooker/vmeshCookTopology.cpp:L114-L125`): ни одно ребро не принадлежит более чем двум треугольникам; нет новых открытых рёбер, кроме границ исходного входа; каждое заблокированное граничное ребро использовано ровно один раз; нет новых рёбер, соединяющих две заблокированные граничные вершины.

Если упрощение с топологией застряло, `simplifyGroup` пробует `meshopt_simplifySloppy` на подмножестве вершин группы, масштабируя его ошибку на `meshopt_simplifyScale` и `SloppyErrorFactor` (по умолчанию `2.0`) (`:L596-L625`).

**Что происходит, когда группа не упрощается** (`buildHierarchy`, `:L731-L758`):

1. Если у всех участников `Deferrals < MaxStuckDeferrals` (2, `:L37`), кластеры переносятся на следующий уровень без изменений и перегруппировываются с другими соседями (`DeferredGroupCount`).
2. Иначе группа «застряла навсегда»: её вершины помечаются `frozen` (замок на все последующие уровни), а кластеры выпускаются **корнями** с `ParentError = VMeshRootError` (`StuckGroupCount`).

**Что именно измеряет `Error`.** Стоимость коллапса ребра в `meshopt` - это сумма позиционной квадрики и **атрибутных** членов (нормаль и UV участвуют, раз `AttributeCount` > 0): `ei = quadricError(позиция) + quadricError(атрибуты)` (`3rd/meshoptimizer/src/simplifier.cpp:L1427-L1433`). Значение `error`, которое возвращает `meshopt_simplifyWithAttributes` при `ErrorAbsolute`, поэтому не чисто геометрическое расстояние, а позиционная ошибка плюс атрибутная добавка. Кук сохраняет его как «длину в пространстве модели» (`Error`), и рантайм проецирует эту величину как экранный размер. `groupError = max(childError, simplifyError)` гарантирует **монотонность** `Error` вверх по DAG (родитель не точнее ребёнка, что и нужно предикату `Error <= tau < ParentError`), но не является верхней границей фактического геометрического отклонения от исходного меша: ошибки уровней не суммируются.

**Ошибка и границы.** Для упрощённой группы: `groupError = max(childError, simplifyError)` (`:L760`); `bounds = MergeSpheres(...)` - сфера, гарантированно содержащая все сферы-члены, с радиусом, округлённым вверх `nextafter` (`:L509-L522`); `generation` = 1 + максимум поколений членов (`:L761-L764`). Новые кластеры группы получают общие `Error`, `LodBounds`, `Generation` (`:L769-L773`), а дети группы получают её `ParentError` и `ParentLodBounds` в `emitGroup` (`:L766`). Для каждого кластера `emitCluster` (`:L448-L477`) считает `meshopt_computeClusterBounds`; конус нормалей записывается только при `cone_cutoff < 1` (`:L465-L470`). Для уровня 0 `LodBounds = Bounds` (`:L462`).

**Fallback-меш** (`buildCutFallback`): бинарный поиск наибольшего порога ошибки, при котором разрез DAG содержит не менее \( \max(\lceil N\cdot ratio \rceil, MinFallbackTriangles) \) треугольников (не более общего числа треугольников) на слот (`fallbackTargetTriangles`, `:L835-L838`); критерий «выбран» совпадает с GPU: `Error <= t < ParentError` (`:L798-L799`). При `BuildLodHierarchy = false` используется обычное упрощение всего слота (`buildSimplifiedFallback`), а каждый кластер выпускается корнем (`:L490-L498`).

## 5. Жизненный цикл ключевых объектов

- `VMeshData` - плоское представление: общий массив вершин (вершины слотов идут друг за другом, `VertexBase`), массив индексов, кластеры всех уровней, диапазоны fallback и **cook-only** `ClusterConsumers` (для каждого кластера - id группы, которая его «потребляет» на следующем уровне, или `UINT32_MAX` для корня) (`src/engine/virtualGeometryModule/format/vmeshIO.h:L23-L31`, `src/tools/vmeshCooker/vmeshCooker.cpp:L448-L477`).
- Из `VMeshData` `WriteVMeshPaged` строит страницы и таблицу переходов; обратно `MaterializeVMeshPages` собирает `VMeshData`, восстанавливая `ClusterConsumers` из переходов (`vmeshIO.cpp:L452-L484`).
- Инкрементального кука нет; `CookKey` записывается в заголовок (`vmeshIO.cpp:L695`), а проверки на его совпадение в коде кука не найдено.

## 6. Практические примеры

Файл настроек для кука (все поля необязательны):

```json
{
  "ClusterMaxTriangles": 128,
  "GroupSize": 8,
  "SimplifyRatio": 0.5,
  "PreserveTopology": true,
  "PageBytes": 65536
}
```

Ключи и значения по умолчанию взяты из `src/tools/vmeshCooker/vmeshCookSettings.h:L48-L67`. Вывод кука содержит строки `[vmesh-cook] clusters/triangles per level: L0=.../... L1=...` и счётчики `stuck groups`, `deferred groups`, `sloppy groups`, `retried groups`, `topology-rejected attempts` (`src/engine/resourceModule/tools/vmeshCookModel.cpp:L164-L186`), по которым видно, насколько «тяжёлая» модель.

Декодирование вершины в шейдере повторяет формулы C++ (`src/engine/virtualGeometryModule/format/vmeshEncoding.cpp:L49-L102`, GLSL: `assets_packs/virtual_geometry/shaders/virtualGeometry/vgGBuffer.vert.glsl:L31-L49`).

## 7. Конфигурация

### 7.1 Настройки кука

| Поле | По умолчанию | Диапазон проверки (`ValidateCookSettings`, `src/tools/vmeshCooker/vmeshCookSettings.cpp:L21-L41`) | Смысл |
|---|---|---|---|
| `ClusterMaxTriangles` | 128 | [4, 128] | Максимум треугольников кластера |
| `ClusterMaxVertices` | 128 | [3, 256] | Максимум вершин |
| `ClusterMinTriangleFraction` | 1/3 | (0, 1] | Нижняя граница заполнения (`meshopt` `min_triangles`) |
| `ConeWeight` | 0.25 | [0, 1] | Вес компактности конуса нормалей |
| `GroupSize` | 8 | [2, 64] | Цель размера группы (фактически до +1/3) |
| `SimplifyRatio` | 0.5 | (0, 1) | Доля треугольников группы после упрощения |
| `SimplifyStuckThreshold` | 0.85 | (0, 1), строго больше `SimplifyRatio` | Порог «залипания» |
| `NormalWeight`, `UvWeight` | 0.5, 0.25 | >= 0 | Масштаб атрибутов упрощения |
| `SloppyErrorFactor` | 2.0 | >= 1 | Множитель ошибки для sloppy |
| `FallbackTriangleRatio` | 0.02 | (0, 1) или ровно 1 | Доля треугольников fallback |
| `MinFallbackTriangles` | 64 | >= 1 | Минимум треугольников fallback на слот |
| `WeldPositionEpsilon` | 0 | >= 0 | Сетка слияния позиций |
| `BuildLodHierarchy` | true | - | `false` - только уровень 0 (все кластеры корни) |
| `PreserveTopology` | true | - | Проверка `CheckTopology` |
| `PageBytes` | 65536 | [1, 16 777 216] | Цель размера страницы |

Константы внутри `Cooker`, не вынесенные в настройки: `ClusterSplitFactor = 2.0`, `ClusterOptimizeLevel = 1`, `MaxStuckDeferrals = 2` (`src/tools/vmeshCooker/vmeshCooker.cpp:L35-L37`), `ratioSteps = 3`, `lockRounds = 6` (`:L637-L638`).

### 7.2 Формат v1 (плоский)

Все структуры - little-endian, выровнены на 4 байта, без скрытого заполнения (`static_assert`):

| Структура | Размер, байт | Поля (кратко) | Источник |
|---|---|---|---|
| `VMeshSphere` | 16 | `Center[3]`, `Radius` | `src/engine/virtualGeometryModule/vmeshFormat.h:L47-L51` |
| `VMeshVertex` | 28 | `Position[3]`, `Normal` (snorm16x2), `Tangent` (snorm15x2 + бит знака), `Uv[2]` | `:L59-L65` |
| `VMeshCluster` | 96 | `IndexOffset`, `IndexCount`, `MaterialSlot`, `GroupId`, `LodLevel`, `Flags`, `Error`, `ParentError`, три сферы (`Bounds`, `LodBounds`, `ParentLodBounds`), `ConeAxis[3]`, `ConeCutoff` | `:L67-L82` |
| `VMeshFallbackRange` | 16 | `MaterialSlot`, `IndexOffset`, `IndexCount`, `Reserved` | `:L84-L90` |
| `VMeshSection` | 24 | `Offset`, `Size`, `Count`, `Stride` | `:L92-L98` |
| `VMeshHeader` | 208 | Magic `VMSH`, `Version`, `VertexLayoutVersion`, `Flags`, `SourceHash`, `SettingsHash`, `MaterialSlotCount`, `LodLevelCount`, AABB, сфера, 4 секции, `Reserved[8]` | `:L100-L118` |

Порядок секций: `Vertices`, `Indices`, `Clusters`, `FallbackRanges`, каждая выровнена на 16 байт (`src/engine/virtualGeometryModule/format/vmeshIO.cpp:L276-L282`). Флаги кластера: `VMESH_CLUSTER_LEAF` (уровень 0) и `VMESH_CLUSTER_ROOT` (`ParentError == VMeshRootError`, то есть `FLT_MAX`) (`vmeshFormat.h:L42-L45`). Для уровня 0 `GroupId = 0xFFFFFFFF` (`VMeshLeafGroupId`, `vmeshIO.h:L16`).

Кодирование нормали: октаэдр, два snorm16, масштаб 32767; касательная: октаэдр, два 15-битных значения (дополнительный код), масштаб 16383, бит 31 - знак битангента, бит 30 зарезервирован и обязан быть нулём (`src/engine/virtualGeometryModule/format/vmeshEncoding.h:L20-L24`, `:L31-L36`; проверка: `vmeshIO.cpp:L100-L102`).

### 7.3 Формат v2 (постраничный)

`VMeshPagedHeader` - 368 байт (`vmeshFormat.h:L139-L153`): `Magic`, `Version = 2`, `FileSize`, `MetadataSize`, `MetadataChecksum`, `CookKey`, вложенный `VMeshHeader Asset`, пять секций `ClusterPages`, `Transitions`, `TransitionClusters`, `Roots`, `Pages`. Файл состоит из **префикса метаданных** и страниц.

```mermaid
flowchart LR
    subgraph prefix["Префикс (MetadataSize, контрольная сумма)"]
        h["VMeshPagedHeader 368"]
        fv["fallback Vertices"]
        fi["fallback Indices"]
        cl["Clusters 96*N"]
        fr["FallbackRanges"]
        cp["ClusterPages u32*N"]
        tr["Transitions 16*G"]
        tc["TransitionClusters"]
        ro["Roots"]
        pg["Pages 32*P"]
    end
    prefix --> p0["Страница 0<br/>VMeshVertex[] + uint32[] (локальные индексы)"]
    p0 --> p1["Страница 1 ... (выравнивание 16)"]
```

| Структура | Размер | Назначение |
|---|---|---|
| `VMeshPageEntry` | 32 | `Offset`, `Size`, `Checksum`, `VertexCount`, `IndexCount` |
| `VMeshTransition` | 16 | `CoarseFirst/Count`, `FineFirst/Count` - диапазоны в `TransitionClusters` |

Секции префикса идут подряд в порядке: fallback-вершины, fallback-индексы, кластеры, диапазоны fallback, `ClusterPages`, `Transitions`, `TransitionClusters`, `Roots`, `Pages` (`vmeshIO.cpp:L703-L713`, проверка порядка и выравнивания `CheckPagedSections`, `:L324-L351`). Следовательно, **fallback-геометрия и все данные выбора всегда лежат в префиксе**, а геометрия кластеров - в страницах.

**Упаковка страниц** (`PackPages`, `vmeshIO.cpp:L624-L651`):

- Два прохода: сначала страницы корней (`roots = true`), потом остальные - корневые страницы никогда не содержат необязательных кластеров.
- Кластеры идут по порядку id; в страницу добавляются, пока текущий размер страницы плюс худший случай добавления `IndexCount*28 + IndexCount*4` байт (все вершины новые; `PageSize(cluster.IndexCount, cluster.IndexCount)`, `:L638`) не превысит `PageBytes`. Кластер, превышающий цель, получает собственную страницу.
- У страницы свой массив вершин: вершины внутри страницы дедуплицируются (`remap` сбрасывается на каждой странице), `IndexOffset` кластера становится локальным для страницы.
- Контрольная сумма страницы - FNV-1a 64 бит (`HashVMeshBytes`, `:L817-L825`): сначала вершины, затем индексы (`:L720-L721`). Это не криптографический хэш.
- Контрольная сумма метаданных: FNV-1a от заголовка (с обнулённой суммой) и остального префикса (`:L315-L318`).

**Переходы** (`BuildTransitionDirectory`, `:L581-L622`): для каждой группы `g` (индекс = id группы) собираются «грубая сторона» (кластеры, созданные упрощением группы: их `GroupId == g`) и «тонкая сторона» (кластеры, которые группа «потребляет»: `ClusterConsumers == g`). Это единица стриминга: замена грубой стороны на тонкую (уточнение) и обратно (огрубление) обязана происходить целиком, иначе в разрезе появятся дыры или перекрытия.

**Валидация.** `ValidateVMesh` (`:L264-L274`) проверяет заголовок, вершины (бит 30 касательной), индексы, кластеры (`ValidateClusters`, `:L120-L194`: размер <= 128 треугольников, диапазон слота и уровня, флаги LEAF/ROOT согласованы, `Error >= 0`, `ParentError >= Error`, у уровня 0 `Error == 0` и `GroupId == VMeshLeafGroupId`, конечность сфер, общий `Error` и `LodBounds` в группе, `maxLevel + 1 == LodLevelCount`), диапазоны индексов кластера и fallback. Для v2 дополнительно: `ValidatePageDirectory` (контрольные размеры, выравнивание, непрерывность, соответствие `IndexOffset`), `ValidateTransitions` (`:L391-L450`: уникальный производитель и потребитель каждого кластера, согласование `ParentError == Error` грубой стороны, `ContainsSphere` с допуском `1e-5`, корни совпадают с `Roots`). Страница при чтении проверяется на размер и контрольную сумму (`ReadVMeshPage`, `:L537-L555`). Лимит префикса: 512 МиБ (`:L503`, `:L729`), рантайм-источник страниц дополнительно ограничивает его 256 МиБ (`src/engine/virtualGeometryModule/runtime/virtualMeshPageSource.cpp:L5`, `:L39-L41`).

## 8. Ограничения и типичные ошибки

- **Нет сжатия.** Страница - сырые `VMeshVertex[]` и `uint32[]`; кодека meshopt для вершин/индексов нет (`vmeshIO.cpp:L745-L752`).
- **Нет METIS и собственного разбиения графа.** Разбиение - `meshopt_partitionClusters`.
- **Один поток, нет инкрементального кука.** `Cooker::run` последовательно обходит материалы (`src/tools/vmeshCooker/vmeshCooker.cpp:L108-L110`).
- **Вершинный формат фиксирован.** Позиции в `float`, нормали и касательные в октаэдре; UV не квантуются; атрибутов, кроме одного набора UV, нет.
- **Больше корней вокруг тонких деталей.** `PreserveTopology` ценой дополнительных корневых кластеров (комментарий `src/tools/vmeshCooker/vmeshCookSettings.h:L39-L42`): корни имеют `ParentError = FLT_MAX` и поэтому никогда не огрубляются.
- **Версия 1** принимается как резидентный совместимый формат; только версия 2 стримится (`src/engine/resourceModule/virtualMeshLoader.cpp:L56-L59`).
- **Замороженные вершины** - монотонный «храповик» на материал: однажды застрявшая группа блокирует вершины на всех последующих уровнях (`src/tools/vmeshCooker/vmeshCooker.cpp:L750-L755`).
- **Платформы.** Куккер доступен только в Windows-сборке с `IKIGAI_ENABLE_VG_COOKER`; на остальных платформах формат читается, но кук недоступен.

!!! bug "Подозрение"
    `src/engine/virtualGeometryModule/vmeshFormat.h:L6` в шапке файла называет формат «версии 1», хотя в файле определены и `VMeshPagedVersion = 2` (`:L32`), и структуры v2 (`:L120-L153`); комментарий устарел относительно кода. Заодно комментарий на `:L8-L9` называет каталоги `virtualGeometryModule/cook` и `virtualGeometryModule/runtime`: первого больше нет (куккер переехал в `src/tools/vmeshCooker/`), а часть «runtime» ушла в `renderModule/virtualGeometry`. Остаётся, вердикта нет.

!!! bug "Подозрение"
    `src/engine/virtualGeometryModule/vmeshFormat.h:L19` и `:L58`, `src/engine/virtualGeometryModule/format/vmeshEncoding.h:L6` ссылаются на `docs/rendering/m2-virtual-geometry-spec.md`, которого нет в текущем рабочем дереве. Из-за этого формулы кодирования можно проверить только по коду (`vmeshEncoding.cpp`). Остаётся.

!!! warning "Не подтверждено"
    Влияние `MaxStuckDeferrals` и «застрявших» корней на качество тонких деталей не измерялось; в коде нет метрик качества после кука, кроме счётчиков отчёта.

## 9. Связанные уроки курса

- [Построение кластерного DAG](../../course/c5-virtual-geometry/cluster-dag-build.md) - группировка, замок границ, монотонная ошибка, топологические проверки.
- [Экранная ошибка и разрез](../../course/c5-virtual-geometry/screen-space-error.md) - как `Error`/`ParentError` превращаются в предикат; не дублируется здесь.
- [Стриминг](../../course/c5-virtual-geometry/streaming.md) - зачем нужны переходы (transitions) и страницы.
- Wiki: [[virtual-geometry-cooker]], [[vmesh-format]], [[screen-space-error-lod-cut]].
