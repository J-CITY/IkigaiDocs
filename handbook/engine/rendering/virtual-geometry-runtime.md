---
title: Virtual geometry - GPU-отбор, иерархия, visibility buffer
description: Проходы instance/cluster cull, пакетный плоский отбор, двухфазная HZB-окклюзия, иерархический обход BVH, visibility buffer и resolve, software raster, VG-тени, раскладка буферов и статистика
verified_at: c5ac025c
---

# Virtual geometry - GPU-отбор, иерархия, visibility buffer

## 1. Назначение и границы

Страница описывает рантайм-часть конвейера после загрузки ассета: как кластеры отбираются на GPU, как они попадают в G-buffer или в visibility buffer, как устроены экспериментальные ветви (иерархический обход, software raster, тени) и какие буферы для этого заводятся. Общую картину и матрицу совместимости см. в [обзоре](virtual-geometry.md); формат данных - в [куке и формате](virtual-geometry-cook-format.md); стриминг - в [отдельной странице](virtual-geometry-streaming.md). Формулу `proj(Error) <= tau < proj(ParentError)` смотрите в [уроке C5.5](../../course/c5-virtual-geometry/screen-space-error.md) и вики-концепте `screen-space-error-lod-cut`.

!!! info "Вывод"
    Все шейдеры VG теперь закоммичены в пак `assets_packs/virtual_geometry/shaders/virtualGeometry/` (раньше часть была untracked). `vgClusterCull.comp.glsl` лишь определяет размер группы и подключает общее тело `vgClusterCullPass.glsl` (`assets_packs/virtual_geometry/shaders/virtualGeometry/vgClusterCull.comp.glsl:L17-L18`); то же тело используют `vgClusterCullBatched` и `vgHierarchyClusterCull` через макросы `VG_FLAT_BATCHED` и `VG_HIERARCHY_CANDIDATES`. Код C++ этой части переехал в `src/engine/renderModule/virtualGeometry/`.

## 2. Место в архитектуре

```mermaid
flowchart TD
    cand["Кандидаты кадра<br/>(экземпляры × слоты)"] --> ic["vgInstanceCull<br/>1 поток на экземпляр"]
    ic -->|видимые + счётчик = Y dispatch| cc["vgClusterCull<br/>X = кластеры, Y = экземпляры"]
    ic -.->|история и окклюзия| occ["список окклюдированных экземпляров"]
    cc -->|прошедшие| draw["DrawIndexedIndirectCommand + VgDraw record"]
    cc -.->|окклюдированы фазой 1| ocl["список окклюдированных кластеров"]
    hier["Иерархия (опц.):<br/>Traverse → Finalize → ClusterCull(8)"] -.-> cc
    flat["Пакетный плоский отбор (опц.):<br/>vgFlatSchedule → vgClusterCullBatched"] -.-> cc
    draw --> g1["Geometry: drawIndexedIndirectCount"]
    g1 --> hzb["HZBInit/HZBBuild"]
    hzb --> p2["Фаза 2:<br/>vgInstanceCullPost → vgClusterCull(post) → vgClusterCullPost"]
    occ --> p2
    ocl --> p2
    p2 --> g2["Дорисовка в тот же G-buffer"]
```

Все проходы записываются вне render pass (`VirtualGeometryGpuSelection::record`, `recordPost`), а отрисовка - в стадиях конвейера. Диспетчер: `src/engine/renderModule/virtualGeometry/virtualGeometryGpuSelection.cpp:L539-L629` (фаза 1) и `:L631-L689` (фаза 2); выбор кластерного прохода по ассетам, иерархии или пакетному плоскому - `recordClusterSelection` (`:L447-L537`).

## 3. Основные типы

| Тип / шейдер | Файл:строки | Роль |
|---|---|---|
| `VirtualGeometryCullInstanceGpu` | `src/engine/renderModule/virtualGeometry/virtualGeometryGpuSelection.h:L29-L53` | Экземпляр для шейдера, 240 байт |
| `VirtualGeometryCullViewGpu` | `src/engine/renderModule/virtualGeometry/virtualGeometryGpuSelection.h:L73-L95` | Константы прохода (std140), 240 байт |
| `VirtualGeometryGpuFrame` | `src/engine/renderModule/virtualGeometry/virtualGeometryGpuSelection.h:L139-L152` | Таблицы кадра, строятся CPU |
| `vgInstanceCull.comp.glsl` | `assets_packs/virtual_geometry/shaders/virtualGeometry/vgInstanceCull.comp.glsl:L37-L68` | Отсечение экземпляров |
| `vgClusterCullPass.glsl` | `assets_packs/virtual_geometry/shaders/virtualGeometry/vgClusterCullPass.glsl:L73-L236` | Тело отбора кластеров |
| `vgInstanceCullPost`, `vgClusterCullPostPass` | `assets_packs/virtual_geometry/shaders/virtualGeometry/vgInstanceCullPost.comp.glsl:L29-L44`, `assets_packs/virtual_geometry/shaders/virtualGeometry/vgClusterCullPostPass.glsl:L41-L91` | Фаза 2 |
| `vgFlatSchedule`, `vgFlatSelection.glsl` | `assets_packs/virtual_geometry/shaders/virtualGeometry/vgFlatSchedule.comp.glsl:L22-L37`, `assets_packs/virtual_geometry/shaders/virtualGeometry/vgFlatSelection.glsl:L19-L40` | Пакетный плоский отбор |
| `VirtualGeometryHierarchyNode` | `src/engine/virtualGeometryModule/runtime/virtualGeometryHierarchy.h:L13-L26` | Узел BVH, 64 байта |
| `vgHierarchy*` | `assets_packs/virtual_geometry/shaders/virtualGeometry/vgHierarchyTraverse.comp.glsl:L192-L271` и др. | Обход BVH |
| `vgVisibility`, `vgResolve` | `assets_packs/virtual_geometry/shaders/virtualGeometry/vgVisibility.frag.glsl:L5-L7`, `assets_packs/virtual_geometry/shaders/virtualGeometry/vgResolve.frag.glsl:L79-L142` | Visibility buffer |
| `vgSoftware*` | `assets_packs/virtual_geometry/shaders/virtualGeometry/vgSoftwareClassify.comp.glsl`, `vgSoftwareRaster.comp.glsl`, `vgSoftwareMerge.frag.glsl` | Software raster |
| `VirtualGeometryShadows` | `src/engine/renderModule/virtualGeometry/virtualGeometryShadows.cpp:L101-L202` | CPU-выбор кластеров для каскадов |

## 4. Потоки данных и последовательности вызовов

### 4.1 `vgInstanceCull` - первый проход

Один поток на экземпляр (`local_size_x = 64`, диспатч `CeilDiv(InstanceCount, 64)`: `virtualGeometryGpuSelection.cpp:L619`). Алгоритм (`assets_packs/virtual_geometry/shaders/virtualGeometry/vgInstanceCull.comp.glsl:L37-L68`):

1. Сфера ассета (`Bounds`) в мировых координатах с радиусом `Bounds.w * MaxScale` проверяется шестью плоскостями: `distance <= -radius` означает отсечение (`assets_packs/virtual_geometry/shaders/virtualGeometry/vgCullCommon.glsl:L115-L124`). Радиус `<= 0` означает «не отсекать» (`vgInstanceCull.comp.glsl:L44`).
2. Если экземпляр имеет историю (флаг `VG_INSTANCE_OCCLUSION_HISTORY`), его сфера в **предыдущей** позе проверяется по HZB предыдущего кадра; окклюдированные экземпляры дописываются в список (`slot = atomicAdd(Words[0])`), а X-группа индиректного диспатча `vgInstanceCullPost` растёт на 1 при каждом 64-м добавлении (`:L53-L63`).
3. Остальные: `slot = atomicAdd(AssetDispatch[asset*4 + 1])` - это и есть Y-размер индиректного диспатча кластерного прохода данного ассета, - индекс экземпляра пишется в сегмент списка видимых (`:L65-L66`).

!!! info "Вывод"
    Счётчик видимых экземпляров совпадает с размером индиректного диспатча. Благодаря этому не нужно ни CPU-обратной связи, ни отдельного прохода генерации аргументов; цена - атомарное «поле аргументов» в тех же буферах (`mAssetDispatchBuffer` с флагом `INDIRECT`: `virtualGeometryGpuSelection.cpp:L287-L293`).

### 4.2 `vgClusterCull` - плоский путь

Диспатч: X = `ceil(clusters/64)`, Y = число видимых экземпляров ассета (`virtualGeometryGpuSelection.cpp:L464-L483`, начальные аргументы `:L553-L566`). Каждая пара (экземпляр, кластер) выполняет полный тест:

```glsl
// assets_packs/virtual_geometry/shaders/virtualGeometry/vgClusterCullPass.glsl:131-139
cluster = engine_VgClusters.Items[clusterBase + clusterIndex];
if (vgInLodCut(cluster, instance)) {
	uint triangles = cluster.IndexCount / 3u;
	atomicAdd(sStatistics[VG_STAT_LOD_CLUSTERS], 1u);
	atomicAdd(sStatistics[VG_STAT_LOD_TRIANGLES], triangles);
	vec3 center = vgTransformPoint(instance.WorldRow0, instance.WorldRow1, instance.WorldRow2, cluster.Bounds.xyz);
	precise float radius = cluster.Bounds.w * instance.Params.y;
	bool culled = false;
	if (VgCullView.Flags.x != 0u && !vgSphereVisible(center, radius)) {
```

1. **LOD-разрез** `vgInLodCut` (`assets_packs/virtual_geometry/shaders/virtualGeometry/vgCullCommon.glsl:L143-L150`) - зеркало CPU-функции `IsClusterInLodCut`; сначала родитель (раннее отбрасывание). Все операции помечены `precise`, порядок слагаемых слева направо - «операция в операцию» с CPU (`assets_packs/virtual_geometry/shaders/virtualGeometry/vgCullCommon.glsl:L1-L4`, `src/engine/virtualGeometryModule/runtime/virtualGeometrySelection.cpp:L73-L94`). Корень (`error >= FLT_MAX`) проецируется в `+inf` (`assets_packs/virtual_geometry/shaders/virtualGeometry/vgCullCommon.glsl:L127-L130`).
2. **Пирамида видимости** по `Bounds` кластера (`vgClusterCullPass.glsl:L139-L142`).
3. **Конус нормалей** (`:L143-L158`): отсечь, если `dot(center - cam, axis) >= cutoff * |center - cam| + radius`. Включается флагом экземпляра: настройка `ConeCulling`, равномерный масштаб без зеркала, односторонний материал, перспектива (`src/engine/renderModule/virtualGeometry/virtualGeometryRenderer.cpp:L874-L876`, `src/engine/virtualGeometryModule/runtime/virtualGeometrySelection.cpp:L53-L71`).
4. **Окклюзия фазы 1** (только `VG_PASS_MAIN` и экземпляр с историей): сфера кластера в предыдущей позе против предыдущего HZB; при попадании в список `(instanceIndex, clusterIndex)` пишется в окклюдированный список ассета, кластер в этот кадр **не рисуется** (`:L159-L171`). Если список заполнен - кластер рисуется сейчас (консервативно) и растёт `VG_STAT_OCCLUDED_LIST_OVERFLOW` (`:L172-L176`).
5. **Фаза 2 для оживших экземпляров** (`VG_PASS_POST_INSTANCES`): тот же тест, но по текущей позе и текущему HZB; окклюдированные отбрасываются (`:L178-L181`).

**Пакетирование в shared memory.** Все потоки группы относятся к одному экземпляру (`gl_WorkGroupID.y`), поэтому группа сначала считает прошедшие кластеры по слотам материалов в `sSlotCount[32]` (`atomicAdd` на shared), затем один поток на слот делает **один** глобальный `atomicAdd` в счётчик батча и получает базу; после барьера каждый поток пишет команду в `base + local` (`assets_packs/virtual_geometry/shaders/virtualGeometry/vgClusterCullPass.glsl:L68-L71`, `:L182-L192`, `:L195-L229`). Слотов > 32 идут по медленному пути (глобальный атомик на кластер, `:L189-L191`).

Команда записывается пятью словами (`IndexCount, 1, IndexOffset, 0, FirstInstance = draw`), а запись `VgDraw {instance, cluster, lodLevel, groupId}` лежит в отдельном буфере (`:L203-L215`). Индекс записи попадает в вершинный шейдер как **instance-rate вершинный поток**, а не как `gl_DrawID`/`SV_InstanceID`: на DX12 `SV_InstanceID` не учитывает `StartInstanceLocation`, а instance-rate выборка учитывает `FirstInstance` (`assets_packs/virtual_geometry/shaders/virtualGeometry/vgGBuffer.vert.glsl:L2-L5`, `src/engine/renderModule/virtualGeometry/virtualGeometryRenderer.cpp:L216-L224`).

Переполнение сегмента не приводит к записи за границы: команда отбрасывается, `VG_STAT_OVERFLOW` увеличивается (`vgClusterCullPass.glsl:L224-L228`). Ёмкость сегмента - доказанная верхняя граница размера разреза на слот, умноженная на число экземпляров батча (`ComputeSlotCutBounds`: `src/engine/virtualGeometryModule/runtime/virtualGeometrySelection.cpp:L144-L205`; использование: `virtualGeometryRenderer.cpp:L907-L920`). Если граница не доказана (группа с «лишними» родителями или немонотонные ошибки), берётся число всех кластеров слота (`virtualGeometrySelection.cpp:L202`).

### 4.3 Пакетный плоский отбор (`BatchedFlatSelection`, опционально)

Новое по сравнению с первой редакцией. В обычном плоском режиме на каждый ассет кадра выполняется свой `dispatchIndirect` (`recordClusterSelection`, цикл по ассетам: `virtualGeometryGpuSelection.cpp:L464-L483`), то есть при сотнях различных ассетов растёт число диспатчей. При `BatchedFlatSelection = true` (`virtualGeometryRenderer.h:L66`) все ассеты кадра обслуживает один пакетный проход:

1. `prepareFlatBatch` (`virtualGeometryGpuSelection.cpp:L175-L251`) допускает пакет, если выбор плоский (нет иерархии), в кадре не меньше 3 ассетов, ни один не стриминговый, суммарный буфер кластеров не больше 64 МиБ (`FlatClusterBudget`), а число групп влезает в лимиты диспатча; иначе возвращает `false` и кадр идёт по ассетам. Кластеры всех ассетов копируются в один общий буфер `mFlatClusters`, который перестраивается только при смене набора ассетов (`:L215-L231`); таблица ассетов `FlatAssetGpu` (32 байта: база кластеров, число, база видимых, база окклюдированных, ёмкость: `:L78-L86`).
2. `recordFlatBatch` (`:L408-L445`): `vgFlatSchedule` (один поток) просматривает маленькую таблицу ассетов и записывает префиксные суммы групп `Ends[asset]` и два индиректных диспатча: по кластерам видимых экземпляров и по спискам фазы 2 (`vgFlatSchedule.comp.glsl:L22-L37`). Затем **один** `dispatchIndirect` запускает `vgClusterCullBatched`, а в фазе 2 ещё один - `vgClusterCullPostBatched` (`virtualGeometryGpuSelection.cpp:L424-L444`).
3. В шейдере каждая рабочая группа по двоичному поиску в префиксах находит свой ассет и номер группы внутри него (`vgFlatWorkgroup`: `assets_packs/virtual_geometry/shaders/virtualGeometry/vgFlatSelection.glsl:L19-L40`); дальше работает то же тело `vgClusterCullPass.glsl` (ветка `VG_FLAT_BATCHED`: `:L92-L104`).
4. Фаза 2 в пакетном режиме полностью покрывается пакетными шейдерами: `recordPost` после `recordClusterSelection` сразу выходит (`virtualGeometryGpuSelection.cpp:L666-L670`).

Статистика кадра показывает флаг `BatchedFlatSelection` и число диспатчей `SelectionDispatches` (`virtualGeometryRenderer.h:L124-L125`, `virtualGeometryRenderer.cpp:L658-L659`).

!!! warning "Не подтверждено"
    Выигрыш пакетного режима и его эквивалентность разреза обычному плоскому пути по этому коду не проверялись (по умолчанию режим выключен). Тесты, которые могли бы это подтверждать, в `testModule/` для VG не найдены (поиск по `virtualGeometry`/`vmesh` в `testModule/` пуст).

### 4.4 Двухфазная HZB-окклюзия

Схема из двух фаз (общеизвестна по докладу Aaltonen, «GPU-Driven Rendering Pipelines», SIGGRAPH 2015, Advances in Real-Time Rendering; детальнее - [урок C5.3](../../course/c5-virtual-geometry/hzb-occlusion.md)): фаза 1 проверяет по HZB **прошлого** кадра и рисует то, что не отброшено; затем строится HZB из глубины фазы 1, и фаза 2 перепроверяет только отброшенное по HZB **текущего** кадра.

```mermaid
sequenceDiagram
    autonumber
    participant S as VirtualGeometryRenderer
    participant G as VirtualGeometryGpuSelection
    participant P as Конвейер (vg-occlusion.json)
    S->>G: record(frame): InstanceCull, ClusterCull (HZB прошлого кадра)
    P->>P: Geometry: drawIndexedIndirectCount (сегменты фазы 1)
    P->>P: HZBInit, HZBBuild из глубины Geometry
    P->>S: VgOcclusionPost: recordOcclusionPost(hzb)
    S->>G: recordPost: InstanceCullPost, ClusterCull(post), ClusterCullPost
    S->>P: drawOcclusionPost: сегменты фазы 2 в тот же G-buffer
```

Коды: `recordOcclusionPost` - `src/engine/renderModule/virtualGeometry/virtualGeometryRenderer.cpp:L353-L372`; стадии конвейера - `assets_packs/virtual_geometry/renderPipeline/rendering/vg-occlusion.json:L18766-L18816`; обработка стадии - `src/engine/renderModule/gameRenderer.cpp:L1099-L1114`.

Три вида проходов фазы 2 (`virtualGeometryGpuSelection.cpp:L631-L689`):

- `vgInstanceCullPost` по списку окклюдированных экземпляров (индиректный диспатч): текущая поза против текущего HZB, выжившие дописываются в список «ожившие» (`assets_packs/virtual_geometry/shaders/virtualGeometry/vgInstanceCullPost.comp.glsl:L29-L44`).
- `vgClusterCull` в режиме `POST_INSTANCES` для оживших экземпляров (полный тест кластеров).
- `vgClusterCullPost` по списку окклюдированных кластеров: повторяется **только** тест окклюзии (`assets_packs/virtual_geometry/shaders/virtualGeometry/vgClusterCullPostPass.glsl:L41-L91`); команды пишутся в «пост-сегменты» (`batch + SegmentOffset`), чьи диапазоны отрисовки идут после диапазонов фазы 1, поэтому один кластер рисуется ровно одной фазой (`virtualGeometryGpuSelection.cpp:L567-L575`).

**Тест сферы по HZB** (`assets_packs/gpu_cull/shaders/gpuDriven/hzb/hzbOcclusion.glsl:L5-L69`, общий для GPU Scene): проецируются 8 углов мирового AABB сферы; если у любого `clip.w <= 1e-5` или ближайшая NDC-глубина `< 0` - «видим» (`:L18-L28`); прямоугольник расширяется на пиксель; уровень mip берётся как `ceil(log2(max extent))` и повышается (до 16 попыток), пока прямоугольник не займёт не более 2x2 текселей (`:L40-L55`); берётся **максимум** по этим текселям (HZB хранит MAX, стандартная глубина, 0 - ближе); окклюдирован, если `farthest < 1.0 && nearest > farthest + 1e-6` (`:L69`).

Условия активности (`resolveOcclusion`, `virtualGeometryRenderer.cpp:L292-L351`): настройка (или `IKIGAI_VG_OCCLUSION`), нет липкого `mOcclusionBroken`, активна стадия `VIRTUAL_GEOMETRY_POST`, есть HZB и запасная текстура (`:L314-L329`). История для фазы 1 (`History`) требует, чтобы предыдущий кадр дошёл до фазы 2 (`mHistoryFrame + 1 == input.Frame`), камера не прыгала и размер HZB совпал (`:L330-L333`). Если ёмкость списков не помещается в лимиты GPU, окклюзия отключается только на этот кадр (`VG_OCCLUSION_GPU_LIMIT`: `:L935-L959`).

!!! info "Вывод"
    Окклюзия безопасна к «ложным дырам» за счёт структуры, а не только за счёт точности теста: всё, что фаза 1 отбросила по старому HZB, обязательно перепроверяется фазой 2; если фаза 2 не отработала, окклюзия отключается навсегда (`virtualGeometryRenderer.cpp:L375-L379`). Режимы `PHASE1_ONLY` и `UNSAFE_MIP` нарушают именно эти гарантии как «негативные контроли» и предназначены для тестов.

### 4.5 Иерархический обход (опционально)

Включается `HierarchyTraversal`; по умолчанию выключен с комментарием «Opt-in until traversal has demonstrated a full-frame benefit» (`virtualGeometryRenderer.h:L64-L65`).

**BVH.** Строится на CPU при загрузке ассета для **всех** кластеров всех уровней (не для групп): `BuildVirtualGeometryHierarchy` (`src/engine/virtualGeometryModule/runtime/virtualGeometryHierarchy.cpp:L190-L203`). Узел делится по медиане (`nth_element`) вдоль самой длинной оси центров `Bounds`, но **сначала** по `LodLevel`: близкие уровни держатся вместе, чтобы листья с нулевой ошибкой и корни с бесконечной родительской ошибкой не мешали отсечению (`:L98-L121`). Лист - не более 8 кластеров (`LeafCapacity`, `:L11`). Узел хранит (`virtualGeometryHierarchy.h:L13-L26`):

| Поле | Смысл |
|---|---|
| `Bounds` | сфера, содержащая сферы `Bounds` кластеров (радиус округляется вверх) |
| `LodCenters` | сфера, ограничивающая **центры** `LodBounds` (достаточно для нижней оценки собственной ошибки) |
| `MinError`, `MaxParentError` | минимум `Error` и максимум `ParentError` по кластерам узла |
| `FirstCluster`, `ClusterCount` | срез в перестановке `ClusterIds` |
| `Escape` | индекс следующего узла после поддерева (полное бинарное дерево в префиксном порядке; лист: `Escape == index + 1`) |

**Консервативное отсечение узла** (`assets_packs/virtual_geometry/shaders/virtualGeometry/vgHierarchyTraverse.comp.glsl:L57-L119`; CPU-аналог `RejectLod`: `virtualGeometryHierarchy.cpp:L156-L183`):

- по пирамиде видимости: узел отбрасывается, если расстояние центра до плоскости меньше `-(reach + roundoff)`; `reach` учитывает сдвиг и неравномерный масштаб матрицы (`:L57-L79`);
- по родителю: если `MaxParentError`, спроецированный с **нижней** границей знаменателя (`zNear`), не превосходит порога, ни один лист узла не может быть выбран (`:L89-L95`);
- по собственной ошибке: если `MinError`, поделённая на **наибольшее** возможное расстояние (норма Фробениуса матрицы плюс запас округления `1e-5`), всё равно больше порога, то узел и все листья ниже слишком «грубы» (`:L96-L117`).

**Маршрутизация и обход.** Не персистентные потоки и не рабочая очередь: для пары (экземпляр, ассет) запускается до 64 групп обхода (`VG_HIERARCHY_MAX_TRAVERSAL_GROUPS`, `:L44`; число групп - степень двойки по числу узлов, `HierarchyTraversalGroupCount`: `virtualGeometryGpuSelection.cpp:L112-L120`, зеркало в шейдере `:L155-L163`). Каждая группа по двоичному пути `gl_WorkGroupID.x` спускается в непересекающееся поддерево (`vgRouteSubtree`, `:L165-L190`), затем короткая кооперативная раскладка (до 64 «полос», `sFrontier`) и обход каждой полосой своего диапазона префиксного порядка через `Escape` (`:L222-L263`). Листья записываются как диапазоны `(instance, firstId, count)` в буфер кандидатов (`vgQueueLeaf`, `:L140-L152`; ёмкость `HierarchyQueueCapacity = 65535`, максимум `1 << 20`: `virtualGeometryGpuSelection.cpp:L69`). Бюджет посещений - атомарный compare-and-swap (`vgAcquireVisit`, `vgHierarchyTraverse.comp.glsl:L121-L138`).

Дальше (`virtualGeometryGpuSelection.cpp:L486-L535`):

1. `vgHierarchyFinalize` (1 поток): если поставлен бит переполнения очереди/бюджета, весь ассет и фаза переходят на плоский путь: `candidateCount = 0`, `fallbackInstances = число видимых экземпляров`; иначе плоский диспатч нулевой (`assets_packs/virtual_geometry/shaders/virtualGeometry/vgHierarchyFinalize.comp.glsl:L21-L38`).
2. `vgHierarchyClusterCull` (`VG_CLUSTER_GROUP_SIZE 8`, `VG_HIERARCHY_CANDIDATES`): одна группа на диапазон-кандидат, один поток на кластер листа, **то же** тело `vgClusterCullPass.glsl` (`assets_packs/virtual_geometry/shaders/virtualGeometry/vgHierarchyClusterCull.comp.glsl:L1-L5`).
3. Плоский диспатч для ассетов, откатившихся при переполнении.

Статистика: `HierarchyVisitedNodes`, `HierarchyLeafTests`, `HierarchyQueueOverflow`, `HierarchyFallbacks`, `HierarchyVisitOverflow`. С иерархией счётчики `LodClusters`/`FrustumCulledClusters` считают только проверенные листья: целые отброшенные поддеревья не учитываются (`virtualGeometryRenderer.h:L104-L105`).

!!! warning "Не подтверждено"
    Фактическая выгода обхода и корректность end-to-end на реальных сценах кодом не доказывается (в `HierarchyTraversal` комментарий требует показать выигрыш на полном кадре). Тестов VG в `testModule/` в текущем дереве не найдено.

### 4.6 Visibility buffer и resolve

Конвейер `vg-visibility-resident.json` содержит текстуру `VgVisibilityIds` формата `RG32_INT` (`assets_packs/virtual_geometry/renderPipeline/vg-visibility-resident.json:L614-L620`) и пару стадий `VgVisibility` (`VIRTUAL_GEOMETRY_VISIBILITY`) и `VgResolve` (`VIRTUAL_GEOMETRY_RESOLVE`) сразу после `Geometry` (`:L940-L956`). Валидатор `ConfigureVgVisibility` требует ровно одну пару в этом порядке, на общей глубине и без стадий `VIRTUAL_GEOMETRY_POST`/`GPU_SCENE_OCCLUSION_POST` (`src/engine/renderModule/gameRenderer.cpp:L2362-L2454`). Если бэкенд не умеет выделять нужные цели (не Vulkan и не DX12), пара стадий вместе с их буферами **автоматически удаляется** из конвейера, а при явном графе - исключение (`:L2442-L2452`); шейдер `vgVisibility.shader` загружается только при `FragmentPrimitiveId` (`:L2498-L2507`).

- **Visibility-проход:** вертексный шейдер читает только позицию и индекс записи (`assets_packs/virtual_geometry/shaders/virtualGeometry/vgVisibility.vert.glsl:L13-L20`), фрагментный пишет `ivec2(drawIndex, gl_PrimitiveID)` (`assets_packs/virtual_geometry/shaders/virtualGeometry/vgVisibility.frag.glsl:L5-L7`); цель очищается значением `-1` (`src/engine/renderModule/gameRenderer.cpp:L1065`). Нужен `FragmentPrimitiveId` (на Vulkan - возможность `geometryShader`).
- **Resolve:** полноэкранный треугольник на каждый батч `(ассет, слот, материал)` (`virtualGeometryRenderer.cpp:L1137-L1160`), то есть **bindless-таблицы материалов нет**: свойства поверхности копируются из материала батча в материал resolve (`copySurfaceUniforms`, `:L475-L505`). Шейдер читает `(draw, triangle)`, перезагружает три вершины из storage-буферов `ResolveVertices`/`ResolveIndices` (копии вершин/индексов, создаваемые при `VisibilityBuffers`: `virtualMeshAsset.cpp:L218-L224`), и считает **аналитические барицентрики с учётом перспективы**: \( \lambda_i \) из реберных функций в экранных пикселях, затем \( w_i = (\lambda_i / W_i) / \sum_j (\lambda_j / W_j) \), где \( W_i \) - clip-w вершины (`assets_packs/virtual_geometry/shaders/virtualGeometry/vgResolve.frag.glsl:L100-L111`). UV-градиенты вычисляются аналитически из той же дроби (`:L113-L126`), что позволяет `textureGrad` работать при соседних фрагментах из разных треугольников. Нормаль, альбедо, шероховатость и скорость записываются в тот же формат G-buffer, что и `vgGBuffer.frag` (`:L138-L141`).
- **Допуск батча к visibility** (`SupportsVisibilityMaterial`, `src/engine/renderModule/virtualGeometry/virtualGeometryRenderer.cpp:L39-L63`): шейдер `gbuffer` или `vgGBuffer`, один GPU-экземпляр, не blendable, без деформации и PBR-слоёв, без альфы < 0.5 в альбедо и **без непустой текстуры albedo**: если `u_AlbedoMap`/`u_DiffuseMap` содержит текстуру, батч отвергается (`src/engine/renderModule/virtualGeometry/virtualGeometryRenderer.cpp:L46-L52`). Следствие: выборка albedo через `textureGrad` с аналитическими UV-градиентами в `vgResolve` (`assets_packs/virtual_geometry/shaders/virtualGeometry/vgResolve.frag.glsl:L128`) выполняется только с пустой текстурой, то есть текстурированный albedo в visibility-пути не поддерживается (normal map той же проверкой не охвачена).

!!! info "Вывод"
    Resolve не делает отсечение по альфа-каналу и не пишет глубину, поэтому прозрачные в альфе материалы в этой ветке запрещены (`SupportsVisibilityMaterial`). Выбор кластеров при активной visibility выполняется на CPU (обзор, раздел 7).

### 4.7 Software raster (экспериментально, Vulkan)

Включается `SoftwareRaster = false` по умолчанию и работает только внутри `drawVisibility` для **последнего** батча CPU-пути (`virtualGeometryRenderer.cpp:L1082-L1087`). Условия: Vulkan, `Compute`, `BufferInt64Atomics`, `BufferUsageFlags`, `BufferTransfer`, `DrawIndirectCount`, размер цели до 1920x1080, формат `RG32_INT` + `DEPTH32_FLOAT` (`virtualGeometrySoftwareRaster.cpp:L77-L81`, `virtualGeometryRenderer.cpp:L1082-L1085`).

Алгоритм - «хвост» из последних `TailDraws = 64` команд (`virtualGeometrySoftwareRaster.cpp:L15`):

1. `vgSoftwareClassify`: для каждого треугольника кластера из хвоста проверяет, что его можно безопасно растеризовать на compute. Допуск строг: `clip.w == 1.0`, одинаковые биты глубины у трёх вершин, строго внутри объёма отсечения, ограничивающий прямоугольник не больше 8x8 пикселей и нет неоднозначности покрытия по защитным интервалам (`assets_packs/virtual_geometry/shaders/virtualGeometry/vgSoftwareClassify.comp.glsl:L43-L103`). Если **любой** треугольник draw небезопасен, весь draw (и все более ранние в хвосте) остаётся на аппаратном пути: в `Count` пишется `max(batchDraw + 1)` (`:L140`).
2. `vgSoftwareRaster`: каждому проекту треугольнику соответствует поток; для пикселей внутри треугольника выполняется `atomicMin` 64-битного ключа `depthBits << 32 | (draw << 7 | triangle)` в буфер `keys[w*h]` (`assets_packs/virtual_geometry/shaders/virtualGeometry/vgSoftwareRaster.comp.glsl:L12-L33`, нужно `GL_EXT_shader_atomic_int64`).
3. `vgSoftwareMerge`: полноэкранный проход пишет `ids` и `gl_FragDepth` из выигравшего ключа (`assets_packs/virtual_geometry/shaders/virtualGeometry/vgSoftwareMerge.frag.glsl:L9-L17`).

Цена software raster не зависит от числа принятых треугольников: каждый кадр, когда ветка активна, `fillBuffer` заполняет весь буфер ключей (`width * height * 8` байт, до 16.6 МБ при 1920x1080) и `merge` рисует полноэкранный треугольник поверх него (`src/engine/renderModule/virtualGeometry/virtualGeometrySoftwareRaster.cpp:L93-L94`, `src/engine/renderModule/virtualGeometry/virtualGeometrySoftwareRaster.cpp:L119-L137`).

Аппаратная часть последнего батча рисуется `drawIndexedIndirectCount` со счётчиком из буфера `mCount`, инициализированным `tailStart` и затем поднимаемым классификатором, поэтому аппаратно рисуется только префикс (`virtualGeometrySoftwareRaster.cpp:L92-L93`, `virtualGeometryRenderer.cpp:L1232-L1235`).

!!! info "Вывод"
    Классификатор требует **обоих** условий сразу: `clip.w == 1.0` (`assets_packs/virtual_geometry/shaders/virtualGeometry/vgSoftwareClassify.comp.glsl:L58`) и одинаковые биты глубины у трёх вершин (`assets_packs/virtual_geometry/shaders/virtualGeometry/vgSoftwareClassify.comp.glsl:L77-L79`). Для перспективной проекции `clip.w` равен глубине вида и редко ровно 1, а равенство глубины трёх вершин означает треугольник строго постоянной глубины (параллельный плоскости экрана). Проходят практически только такие треугольники. Это согласуется с тем, что комментарий в шейдере называет допуск «initial prototype» (`:L57`). Классификации «аппаратный/программный» по размеру кластера на экране нет: единственная маршрутизация - безопасность всего draw.

### 4.8 VG-тени направленного света

Стадия тени должна быть стандартной directional (`desc.Draw == SHADOW`, `ShadowType == "directional"`, шейдер `/shaders/render/portable/shadow.shader`, без `Uniforms`, `BufferOverrides`, `BufferLinks`) и иметь `VirtualGeometryShadows.Enabled` (`src/engine/renderModule/gameRenderer.cpp:L3238-L3256`). На каждый каскад CPU делает **плоский** `SelectLodCut` с ортографической `ProjectionScale = size.y / rows * proj(1,1) * 0.5` (`gameRenderer.cpp:L1680-L1689`), `CullClusters` (пирамида, без конуса), затем формирует индиректные команды (`src/engine/renderModule/virtualGeometry/virtualGeometryShadows.cpp:L119-L161`). Бюджеты: `MaxClusterTests = 65536`, `MaxDraws = 4096`, `ThresholdScale = 1` (`virtualGeometryShadows.h:L30-L44`). При превышении бюджета объект остаётся на fallback-меше (`BudgetFallbacks`). Кандидаты - статические непрозрачные меши с `isCastShadow()`, без `ModelRenderer`, не стриминговые (`virtualGeometryShadows.cpp:L56-L94`; `AllowClusterShadows` задаёт `src/engine/renderModule/virtualGeometry/virtualGeometryScene.cpp:L33`). Спот/точечные тени, RT и GI всегда используют fallback (`virtualGeometryRenderer.cpp:L558-L559`). Отдельного HZB для теней и GPU-отбора для них нет.

## 5. Жизненный цикл ключевых объектов

- **Буферы GPU-отбора** создаются и растут удвоением (`GrowCapacity`, минимум 256, `virtualGeometryGpuSelection.cpp:L88-L97`, `:L276-L333`); пересоздаются по необходимости каждый кадр. Загрузка в буферы разбита на куски по 2 МиБ из-за страниц upload ring DX12 по 4 МиБ (`:L73-L74`, `:L99-L105`). Сброс счётчиков делается загрузкой нулей, а не `fillBuffer`, потому что на DX12 `fillBuffer` создаёт committed upload-ресурс на каждый вызов (комментарий `:L583-L584`).
- **Статистика** возвращается неблокирующим readback и отстаёт на 1+ кадр (`GpuStatisticsLatency`, `virtualGeometryRenderer.h:L100-L103`); до 8 заявок одновременно (`MaxPendingStatistics`, `virtualGeometryGpuSelection.cpp:L67`).
- **Униформы вида**: пул по одному буферу на диспатч, чтобы не полагаться на версионирование `setData` в бэкенде (`virtualGeometryGpuSelection.h:L285-L288`, `.cpp:L373-L380`).
- **Пакетный режим**: общий буфер кластеров `mFlatClusters` живёт, пока не изменится набор ассетов кадра (`virtualGeometryGpuSelection.cpp:L215-L231`).

## 6. Практические примеры

Разбор числа групп для ассета с `N = 129` узлами иерархии (из `HierarchyTraversalGroupCount`): `nodes = 128` → `128 >= 128`, `groups = 2`, `nodes = 64` → цикл завершается; групп 2 (`virtualGeometryGpuSelection.cpp:L112-L120`). При 2 группах каждая получает один бит пути: группа 0 идёт в левое поддерево, группа 1 - в правое (`vgRouteSubtree`, `route >= branchWidth` → `Escape`).

Поиск причин, почему экземпляр не рисуется кластерами: смотреть строки `VG_SELECTION path=... reason=...` (причина выбора пути), `VG_OCCLUSION active=... reason=...` (`setting`, `post-missed`, `no-post-stage`, `no-hzb`), `VG_SELECTION_GPU_LIMIT ...` (откат на CPU), `VG_CLUSTER_PATH_DISABLED reason=material` (не загрузился `vgGBuffer.mat`), `VG_GPU_FLAT_BATCH_UNAVAILABLE` (пакетный режим недоступен): `virtualGeometryRenderer.cpp:L345-L350`, `:L413-L418`, `:L913`, `:L433`, `virtualGeometryGpuSelection.cpp:L248`.

## 7. Конфигурация

**Раскладка основных буферов GPU.**

| Буфер | Элемент | Источник |
|---|---|---|
| Кластеры ассета | `VMeshCluster` 96 Б | `virtualMeshAsset.cpp:L209` |
| Вершины / индексы | `VMeshVertex` 28 Б, `uint32` (все уровни + fallback) | `virtualMeshAsset.cpp:L207-L208` |
| Узлы иерархии / перестановка | `VirtualGeometryHierarchyNode` 64 Б / `uint32` | `virtualMeshAsset.cpp:L210-L215` |
| Resolve-копии (visibility) | `uint32[7*N]`, `uint32[]` | `virtualMeshAsset.cpp:L218-L224` |
| Экземпляры отбора | `VirtualGeometryCullInstanceGpu` 240 Б | `virtualGeometryGpuSelection.h:L29-L53` |
| Видимые экземпляры | `uint32` на экземпляр (фаза 1 и пост) | `virtualGeometryGpuSelection.cpp:L282-L283` |
| Диспатч ассетов | 4 слова на ассет (X, Y, Z, резерв) | `:L61`, `:L287-L293` |
| Сегменты батчей | `uvec4` `(FirstDraw, Capacity)` (+ копии для фазы 2) | `:L62`, `:L567-L575` |
| Счётчики сегментов | `uint32` на сегмент (+ пост) | `:L304-L305` |
| Команды отрисовки | `DrawIndexedIndirectCommand`, 5 слов | `:L311-L312`, `assets_packs/virtual_geometry/shaders/virtualGeometry/vgClusterCullPass.glsl:L207-L214` |
| Записи отрисовки | `uvec4(instance, cluster, lod, group)`, 16 Б | `:L63`, `assets_packs/virtual_geometry/shaders/virtualGeometry/vgClusterCullPass.glsl:L215` |
| Окклюдированные кластеры | `uvec2`, 8 Б | `:L64`, `:L321-L324` |
| Статистика | 30 слов (буфер 32) | `:L65-L66`, `assets_packs/virtual_geometry/shaders/virtualGeometry/vgCullCommon.glsl:L62-L87` |
| Очередь иерархии | `uvec4` (4 слова) на кандидата; состояние 4 слова на (ассет, фаза) | `:L68`, `:L356-L366` |
| Пакетный режим | `mFlatClusters` (96 Б на кластер), таблица ассетов 32 Б, префиксы `uvec2` на ассет | `:L78-L86`, `:L218-L243` |
| Цель visibility | `RG32_INT` + глубина `D32` | `assets_packs/virtual_geometry/renderPipeline/vg-visibility-resident.json:L614-L620` |
| Software raster | `Projected` 64x128x48 Б; `keys` `uint64` на пиксель; `count` | `virtualGeometrySoftwareRaster.cpp:L20-L21`, `:L45-L71` |

**Статистика кадра** (`VirtualGeometryFrameStatistics`, `virtualGeometryRenderer.h:L100-L164`): экземпляры (всего, кластерные, fallback, отсечённые), `LodClusters`/`LodTriangles` (разрез до отсечений), `VisibleClusters`/`VisibleTriangles`, `FrustumCulledClusters`, `ConeCulledClusters`, `LodHistogram[8]`, `Batches`, `IndirectCalls`, `BatchedFlatSelection`, `SelectionDispatches`, счётчики окклюзии и иерархии, `OverflowDraws` (ожидается 0), `DrawCapacity`, байты GPU. Слова GPU-статистики: `VG_STAT_*` (`assets_packs/virtual_geometry/shaders/virtualGeometry/vgCullCommon.glsl:L62-L87`).

## 8. Ограничения и типичные ошибки

- **O(кластеры x экземпляры) в плоском режиме.** Каждая пара (экземпляр, кластер) проверяется полностью (`assets_packs/virtual_geometry/shaders/virtualGeometry/vgClusterCullPass.glsl:L106-L109`, `:L127-L139`); иерархия может уменьшить работу, но выключена по умолчанию. Пакетный режим уменьшает число диспатчей, но не число тестов.
- **Одна команда на кластер.** Нет merge-draw, нет mesh shaders. 128 треугольников на команду мало для аппаратной эффективности растеризатора.
- **Согласованность CPU/GPU.** Менять формулы проекции ошибки нужно одновременно в `src/engine/virtualGeometryModule/runtime/virtualGeometrySelection.cpp:L73-L94` и `assets_packs/virtual_geometry/shaders/virtualGeometry/vgCullCommon.glsl:L126-L150`; расхождение приводит к разным разрезам и переполнениям сегментов.
- **Ограничение ёмкости сегмента.** Сегмент не больше `MaxDrawIndirectCount` (на Vulkan - лимит устройства при `multiDrawIndirect`, иначе 1; на DX12 - `UINT32_MAX`): `src/engine/renderModule/backends/vk/gpuDrivenVk.cpp:L85`, `src/engine/renderModule/backends/dx12/gpuDrivenDx12.cpp:L80`. На превышении кадр уходит на CPU.
- **Окклюзия без истории** (первый кадр, смена размера, камера-скачок): фаза 1 фильтрует только пирамидой и конусом (`virtualGeometryRenderer.cpp:L330-L335`).
- **Software raster** почти никогда не принимает перспективные треугольники (см. вывод в 4.7).
- **Платформы.** Пак `virtual_geometry` (шейдеры, конвейеры) поставляется только для windows/linux/macos (`assets_packs/virtual_geometry/pack.json:L3-L7`).

!!! bug "Подозрение"
    `assets_packs/virtual_geometry/shaders/virtualGeometry/vgCullCommon.glsl:L29-L31` объявляет только `VG_PASS_MAIN` и `VG_PASS_POST_INSTANCES`, а C++-перечисление имеет третий режим `POST_CLUSTERS = 2` (`src/engine/renderModule/virtualGeometry/virtualGeometryGpuSelection.h:L64`). Шейдер `vgClusterCullPost` значение `Pass.x` не читает (используются `Asset`, `Pass.z/w`, `Occlusion.y`), поэтому расхождение на вид косметическое. Остаётся, вердикта нет.

## 9. Связанные уроки курса

- [GPU culling и indirect draw](../../course/c5-virtual-geometry/gpu-culling-indirect.md) - паттерн «счётчик = размер диспатча», shared-memory batching, `drawIndexedIndirectCount`.
- [HZB-окклюзия](../../course/c5-virtual-geometry/hzb-occlusion.md) - двухфазная схема и консервативный тест сферы.
- [Frustum и BVH](../../course/c5-virtual-geometry/frustum-bvh.md) - отсечение сфер, консервативные границы узлов.
- [Visibility buffer](../../course/c5-virtual-geometry/visibility-buffer.md) - аналитические барицентрики и UV-градиенты.
- [Software raster](../../course/c5-virtual-geometry/software-raster.md) - 64-битный `atomicMin`, консервативная классификация.
- [Экранная ошибка и разрез](../../course/c5-virtual-geometry/screen-space-error.md).
- Wiki: [[virtual-geometry-runtime]], [[screen-space-error-lod-cut]].
