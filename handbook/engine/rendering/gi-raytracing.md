---
title: Аппаратная трассировка лучей, RT-эффекты и DDGI
description: gameRayTracing - выгрузка сцены в TLAS и буферы треугольников, hybrid-пресеты, RT-тени, AO, отражения, шумоподавление, path tracer, DDGI и HistoryValidity
verified_at: ebeca4c9
---

# Аппаратная трассировка лучей, RT-эффекты и DDGI

## 1. Назначение и границы

Страница описывает слой, который превращает видимую геометрию кадра в ускоряющие структуры (BLAS/TLAS) и таблицу треугольников, а затем запускает на ней RT-стадии pipeline JSON: тени, ambient occlusion, глоссические отражения, GI-лучи, path tracer и DDGI-зонды. Здесь же - политика обхода при отсутствии поддержки и учёт валидности временной истории (`HistoryValidity`).

Вне страницы: цепочка screen probes, программная трассировка SDF и surface cache - в [gi-screen-probes-sdf](gi-screen-probes-sdf.md); драйверы Vulkan и DX12 - в [backend-vulkan](backend-vulkan.md) и [backend-dx12](backend-dx12.md); общий граф кадра - [render-graph](render-graph.md).



## 2. Место в архитектуре

```mermaid
flowchart TD
    CH["RenderChunk<br/>opaqueDrawables*"] --> PR["prepareRayTracingScene"]
    PR --> BL["BLAS на меш<br/>(refit для скиннинга)"]
    PR --> TRI["@Triangles<br/>TriangleData 160 B"]
    PR --> INS["@Instances<br/>таблица смещений и albedo-слотов"]
    PR --> HV["HistoryValidity<br/>SceneTopology / Material / DynamicPose"]
    BL --> TL["@Scene = TLAS<br/>по HitGroupOffset"]
    TL --> ST["runRayTracingStage"]
    TRI --> ST
    INS --> ST
    ST --> RT["RAY_TRACE (rgen)<br/>hybrid, ddgi, glossy"]
    ST --> RQ["COMPUTE (ray query)<br/>visibility, SPRayQueryTrace"]
    RT --> DN["rayDenoise / GITemporal"]
    RQ --> DN
```

Путь `RAY_TRACE` требует `caps.Pipeline`, а `COMPUTE` с ray query требует `caps.RayQuery`. Vulkan и DX12 предоставляют полноценную трассировку при поддержке устройства. Metal поддерживает структуры ускорения и ray query на подходящем GPU. При загрузке учитываются свойства драйвера и настройка `Unsupported` у конкретной стадии. `src/engine/renderModule/gameRenderer.cpp:L4024-L4044` `src/engine/renderModule/backends/metal/driverMetal.mm:L1460-L1473` `src/engine/renderModule/backends/metal/rayAsMetal.mm:L190-L284` `src/engine/renderModule/backends/vk/rayTracingVk.cpp:L399-L412` `src/engine/renderModule/backends/dx12/rayTracingDx12.cpp:L311-L321`

## 3. Основные типы

| Тип / функция | Файл:строки | Роль |
|---|---|---|
| `USE_RAY_TRACING` | `cmake/EngineFeatures.cmake:L12-L46` | Опция CMake; выбирает, какой из двух файлов компилируется |
| `gameRayTracingStub.cpp` | `src/engine/renderModule/gameRayTracingStub.cpp:L13-L30` | Все точки входа бросают `UnsupportedRayTracing` |
| `UnsupportedRayTracing` | `src/engine/renderModule/backends/interface/rayTracingInterface.h:L76` | Исключение «RT недоступен» |
| `GameRenderer::RayScene` | `src/engine/renderModule/gameRayTracing.cpp:L124-L146` | Кэш мешей, BLAS, программ скиннинга и построения треугольников |
| `TriangleData` | `src/engine/renderModule/gameRayTracing.cpp:L88-L93` | 160-байтная запись треугольника (P0-P2, N0-N2, Albedo, Properties, UV) |
| `prepareRayTracingScene` | `src/engine/renderModule/gameRayTracing.cpp:L148-L519` | Сбор сцены, BLAS/TLAS, таблицы, учёт истории |
| `runRayTracingStage` | `src/engine/renderModule/gameRayTracing.cpp:L521-L544` | Запуск одной RT-стадии или bypass |
| `buildProgramDispatch` | `src/engine/renderModule/gameRayTracing.cpp:L546-L643` | Разрешение имён привязок (`@Scene`, `@Triangles`, ...) |
| `PlanDdgiScroll` | `src/engine/renderModule/indirectLighting/ddgiScroll.cpp:L20-L74` | План прокрутки DDGI-сетки и бюджета лучей |
| `DdgiScrollGpu` | `src/engine/renderModule/indirectLighting/ddgiScroll.h:L13-L22` | GPU-блок 4144 байта, до 256 зондов |
| `HistoryReason`, `HistoryEffect` | `src/engine/renderModule/historyValidity.h:L11-L30` | Причины и потребители инвалидации истории |
| `HistoryValidity` | `src/engine/renderModule/historyValidity.h:L70-L98` | Маска валидности, счётчики, флаг «сцена двигалась» |

## 4. Потоки данных и последовательности вызовов

### 4.1 Выгрузка сцены

```mermaid
sequenceDiagram
    participant G as GameRenderer
    participant P as prepareRayTracingScene
    participant D as Driver (Vk/DX12)
    participant C as compute: skinVertices / buildTriangles
    G->>P: chunks (opaqueDrawablesForward + Deferred)
    P->>P: разворачивание instances в одиночные drawable, сортировка
    loop по drawable
        P->>P: albedo-слот (<=64), RayInstanceCapacity 4096
        P->>C: skinVertices (если есть поза и она изменилась)
        P->>D: refitBottomLevelAS / createBottomLevelAS
        P->>P: хэши topology / material / dynamic
    end
    P->>C: buildTriangles для каждого батча
    P->>D: refitTopLevelAS (если dynamicChanged)
    P->>G: history.invalidate(SceneTopology | SceneDynamicPose | SceneMaterial)
```

Что делает `prepareRayTracingScene` (`src/engine/renderModule/gameRayTracing.cpp:L148-L519`):

1. Проверяет `rayTracingCapabilities().AccelerationStructure`, затем создаёт программы `skinVertices.shader` и `buildTriangles.shader` при первом обращении. `src/engine/renderModule/gameRayTracing.cpp:L148-L159`
2. Собирает `opaqueDrawablesForward` и `opaqueDrawablesDeferred`. Инстансированные меши разворачиваются в отдельные записи, затем сортируются по мешу, материалу, смещению анимации и матрице. `src/engine/renderModule/gameRayTracing.cpp:L390-L421`
3. Лимиты — 4096 инстансов и 64 отдельные текстуры albedo. Пропущенные записи учитываются в сообщении `RAY_TRACING_BUDGET`. `src/engine/renderModule/gameRayTracing.cpp:L20-L21` `src/engine/renderModule/gameRayTracing.cpp:L197-L205` `src/engine/renderModule/gameRayTracing.cpp:L229-L235` `src/engine/renderModule/gameRayTracing.cpp:L421-L422`
4. Морф-таргеты вызывают `UnsupportedRayTracing`. Для PBR берётся один слой или основа, см. раздел о материале ниже. `src/engine/renderModule/gameRayTracing.cpp:L237-L239` `src/engine/renderModule/gameRayTracing.cpp:L25-L42`
5. Скиннинг использует `SkinVertex` (80 байт) и `DeformedVertex` (48 байт). При смене хэша позы compute обновляет вершины, существующий BLAS получает refit. `src/engine/renderModule/gameRayTracing.cpp:L102-L106` `src/engine/renderModule/gameRayTracing.cpp:L294-L319`
6. Для каждого батча `buildTriangles` записывает `TriangleData`. Смещения, слоты и порог покрытия помещаются в `@Instances`. `src/engine/renderModule/gameRayTracing.cpp:L88-L93` `src/engine/renderModule/gameRayTracing.cpp:L372-L376` `src/engine/renderModule/gameRayTracing.cpp:L465-L483`

```cpp
// src/engine/renderModule/gameRayTracing.cpp:L179-L184
	// Three independent change classes: topology (what exists), material (how it
	// shades) and dynamic motion (poses and transforms). Only the first two drop
	// temporal history; motion is reported as a "scene moved" signal instead.
	uint64_t topologyHash = 1469598103934665603ull;
	uint64_t materialHash = 1469598103934665603ull;
	uint64_t dynamicHash = 1469598103934665603ull;
```

Хэши топологии, материала и динамики определяют пересборку таблиц и инвалидирование истории. TLAS создаётся при обращении к `@Scene` и хранится по ключу `HitGroupOffset`. `src/engine/renderModule/gameRayTracing.cpp:L445-L448` `src/engine/renderModule/gameRayTracing.cpp:L505-L514` `src/engine/renderModule/gameRayTracing.cpp:L576-L591`

!!! info "Вывод"
    В обычном режиме движение инстансов помечает сцену как изменившуюся. Для DDGI вычисляются грязные объёмы. Для прогрессивного накопления любое движение запускает сброс. `src/engine/renderModule/gameRayTracing.cpp:L448-L462` `src/engine/renderModule/gameRenderer.cpp:L1259-L1274`

#### Материал в точке попадания

`raySurfaceLayer` выбирает последний активный слой с `BlendMode=Linear`, весом 1 и без маски. Выключенные слои, нулевые веса и `Detail` пропускаются. Для частичного смешивания, маски, других режимов смешивания, проекции без обычных UV или параллакса выбрасывается `UnsupportedRayTracing`. `src/engine/renderModule/gameRayTracing.cpp:L22-L42`

Для выбранного слоя используются его цвет, текстура albedo, roughness, metallic и преобразование UV. Для базовой поверхности читаются параметры материала. Если карта отсутствует, используется белая текстура. `buildTriangles` сохраняет roughness и metallic в `Properties.xy`, эмиссию — в `Properties.zw` и `UV2.z`. `src/engine/renderModule/gameRayTracing.cpp:L207-L235` `src/engine/renderModule/gameRayTracing.cpp:L322-L351` `src/engine/renderModule/gameRayTracing.cpp:L358-L375` `assets_packs/raytracing/shaders/raytracing/buildTriangles.comp:L22-L27`

`surface.rchit` интерполирует нормаль и UV по барицентрическим координатам. Для albedo берётся нулевой mip. Цвет карты возводится в степень 2.2 и умножается на линейный коэффициент. Roughness ограничена диапазоном 0.04–1, metallic — 0–1. `assets_packs/raytracing/shaders/raytracing/surface.rchit:L13-L26` `assets/engine/shaders/render/lib/pbrAlbedo.glsl:L4-L11`

!!! info "Вывод"
    При значении канала карты 0.5 и коэффициенте 0.8 результат равен \(0.5^{2.2}\cdot0.8\approx0.174\). Если возвести в степень произведение, выйдет \(0.4^{2.2}\approx0.133\). Это заметно на цветных материалах даже при белом освещении.

`RTInstances.z` хранит порог прозрачности как битовое представление float плюс 1. Ноль означает старый формат с порогом 0.5, единица — полностью непрозрачный PBR. Для `Masked` передаётся `AlphaCutoff`, для другого режима с покрытием — 0.001. В any-hit и ray query сравнивается произведение альфы карты и материала. `src/engine/renderModule/gameRayTracing.cpp:L44-L52` `src/engine/renderModule/gameRayTracing.cpp:L372` `assets_packs/shading_shared/shaders/raytracing/coverage.glsl:L1-L5` `assets_packs/raytracing/shaders/raytracing/alpha.rahit:L12-L19` `assets_packs/raytracing/shaders/raytracing/visibility.comp:L29-L36`

### 4.2 Запуск стадии и привязки

Стадия `RAY_TRACE` вызывает `traceRays`, а `COMPUTE` с ray query — `dispatchRayQueries`. Размер запуска задаётся `LaunchX/Y/Z` или размером `LaunchTexture`. Источники ресурсов включают `@Scene`, `@Triangles`, `@Instances`, `@RayFrame` и `@AlbedoMaps`. `src/engine/renderModule/gameRayTracing.cpp:L521-L539` `src/engine/renderModule/gameRayTracing.cpp:L546-L558` `src/engine/renderModule/gameRayTracing.cpp:L574-L603` `src/engine/renderModule/gameRayTracing.cpp:L637-L645`

Пример стадии (production pipeline `assets_packs/raytracing/renderPipeline/hybrid-gi.json`, стадия `RTGIRawTrace`):

```json
{"Name": "RTGIRawTrace", "Draw": "RAY_TRACE", "Program": "/shaders/raytracing/hybrid.shader",
 "LaunchTexture": "RTGIRaw",
 "Bindings": {"SceneAS": "@Scene", "RTGeometry": "@Triangles", "RTInstances": "@Instances",
              "Output": "RTGIRaw", "RTAlbedoMaps": "@AlbedoMaps"},
 "PushConstants": [3,0,0,0, 4,0,0,0, 10,215,163,60, 10,215,163,59],
 "Unsupported": "BYPASS", "Bypass": {"RTGIRaw": "Indirect"}}
```

(фрагмент сокращён; поля `Reads`, `Writes` и остальные привязки опущены). Push-константы - байты структуры `Options {Mode, Samples, Radius, Bias}`: здесь `Mode = 3`, `Samples = 4`, два float (`assets_packs/raytracing/shaders/raytracing/hybrid.rgen:L20`).

### 4.3 Политика при отсутствии RT

При загрузке pipeline для каждой включённой RT-стадии проверяются возможности драйвера (`Pipeline` для `RAY_TRACE`, `RayQuery` для `COMPUTE`) и тип программы; `UnsupportedRayTracing` обрабатывается по полю `Unsupported`: `ERROR` останавливает загрузку, `BYPASS` требует явной карты `Bypass` для каждого выхода и пишет `RAY_TRACING_FALLBACK` (`src/engine/renderModule/gameRenderer.cpp:L4013-L4044`). `runRayTracingStage` без программы просто подменяет текстуры выхода текстурами входа (`src/engine/renderModule/gameRayTracing.cpp:L523-L528`). В сборке без `USE_RAY_TRACING` все эти вызовы бросают `UnsupportedRayTracing("Ray tracing was not compiled into this binary")` (`src/engine/renderModule/gameRayTracingStub.cpp:L15-L30`), поэтому стадии с `BYPASS` деградируют к SSR/SSGI/IBL, а с `ERROR` - не загружаются.

### 4.4 Пресеты hybrid-*

Пресеты лежат в пакете `assets_packs/raytracing/renderPipeline/` (`hybrid-*.json`); демо `assets/game/renderPipeline/pica-pica-demo.json` тоже содержит RT- и COMPUTE-стадии. Состав по `Draw` стадий.

| Пресет | RT-стадии | Что трассируется |
|---|---|---|
| `hybrid-shadows` | `RTShadowRawTrace` (COMPUTE) + `RTShadowFilteredDenoise` в `LightPasses` | Мягкие тени солнца/локальных ламп |
| `hybrid-ao` | `RTAORawTrace` (COMPUTE, `visibility.shader`) | AO |
| `hybrid-reflections` | `RTReflectionRawTrace` (RAY_TRACE, `glossyReflection.shader`) | Глоссические отражения |
| `hybrid-gi` | `RTGIRawTrace` (RAY_TRACE, `hybrid.shader`) | Однокадровый диффузный GI |
| `hybrid-ddgi` | `DDGIProbeTrace` + `DDGIProbeUpdate` | Зонды DDGI |
| `hybrid-all` | AO + отражения + GI | Всё, кроме DDGI |
| `hybrid-ddgi-all` | AO + отражения + DDGI | |

Цепочка screen probes (`hybrid-sp`) лежит в `assets_packs/screen_probes/renderPipeline/rendering/hybrid-sp.json` и описана на [соседней странице](gi-screen-probes-sdf.md). 

## 5. Эффекты

### 5.1 Тени и AO через ray query

Compute-шейдер `visibility.comp` использует группы 8×8 и `rayQueryEXT` с флагом `TerminateOnFirstHit`. Для непрозрачного PBR кандидат подтверждается сразу. Для материала с порогом проверяется произведение альфы материала и карты. `assets_packs/raytracing/shaders/raytracing/visibility.comp:L1-L10` `assets_packs/raytracing/shaders/raytracing/visibility.comp:L21-L39`

- `Mode == 1` — AO. Лучи в косинусном полушарии имеют длину `Radius`. Результат \(\mathrm{AO}=\frac1N\sum v_i\), где \(v_i\in\{0,1\}\) — видимость луча. `assets_packs/raytracing/shaders/raytracing/visibility.comp:L45-L49`
- В режиме теней для прямоугольника берётся случайная точка на площади. Для остальных источников направление смещается внутри диска, размер которого задаёт `Radius` для направленного света и `Radius/dist` для локального. `assets_packs/raytracing/shaders/raytracing/visibility.comp:L50-L64`

Фрагмент выбора направления (тот же приём в `hybrid.rgen`):

```glsl
// assets_packs/raytracing/shaders/raytracing/visibility.comp:L60-L64
            vec3 delta=light.pos-p;float distance=length(delta);vec3 l=light.type==1?normalize(-light.forward):delta/max(distance,.001);
            vec3 t=normalize(cross(abs(l.y)<.99?vec3(0,1,0):vec3(1,0,0),l));
            float r=sqrt(randomFloat()),a=6.2831853*randomFloat();float spread=light.type==1?settings.Radius:settings.Radius/max(distance,.001);
            l=normalize(l+spread*r*(t*cos(a)+cross(l,t)*sin(a)));
            sum+=visible(p,n,l,light.type==1?10000:distance-.002);
```

Шумный сырой результат (`RTShadowRaw`, `RTAORaw`) фильтруется `rayDenoise` (см. 5.4). В `hybrid-shadows` стадия `ScreenSpaceShadows` имеет `Bypass`, а `ShadowedLighting` - `LIGHT_ACCUMULATION` по `LightPasses` (проверено по JSON).

### 5.2 Единый raygen `hybrid.rgen`

`hybrid.rgen` реализует четыре режима одним шейдером (`assets_packs/raytracing/shaders/raytracing/hybrid.rgen:L30-L76`): 0 - тень, 1 - AO, 2 - отражения, прочее - диффузный GI. Для GI и отражений луч трассируется `traceRayEXT` с чтением closest-hit (`surface.rchit`), а при промахе берётся кубмапа `Environment`; попадание освещается `rtAccumulateDirectLight`. Для GI оценка - косинусная выборка \(\hat E/\pi = \frac1N\sum L_i\), т.е. сумма радиансов без явного \(\cos\) и PDF (они сокращаются при косинусной выборке) (`assets_packs/raytracing/shaders/raytracing/hybrid.rgen:L67-L75`). Для отражений каждая выборка взвешивается:

\[ w = \frac{L\cdot F\cdot G\cdot (v\cdot h)}{(n\cdot v)(n\cdot h)} \]

где \(L\) - радианс попадания, \(F\) - Шлик-Френель \(F_0+(1-F_0)(1-v\cdot h)^5\), \(G\) - произведение Смита-Шлика с \(k=(r+1)^2/8\), \(h\) - полувектор. Это стандартный оценщик для выборки по распределению нормалей GGX (`assets_packs/shading_shared/shaders/raytracing/reflectionGgx.glsl:L1-L19`). Направление выбирается выборкой полувектора GGX без учёта видимой нормали (VNDF не используется).
**Прямой свет в точке попадания.** `shadeHit` передаёт в `rtAccumulateDirectLight` эмиссию, положение, нормаль и направление к предыдущей вершине. Для каждого подходящего источника вычисляется BRDF с GGX, Smith-Schlick и Fresnel-Schlick. При включённых тенях проверяется видимость. Для прямоугольника общая функция использует оценку из центра с ограничением веса. `assets_packs/raytracing/shaders/raytracing/hybrid.rgen:L26-L29` `assets_packs/shading_shared/shaders/raytracing/rtLighting.glsl:L14-L27` `assets_packs/shading_shared/shaders/raytracing/rtLighting.glsl:L44-L63`

У прямоугольного света в `visibility.comp` выбирается случайная точка на излучателе. В `ddgiTrace.glsl` и `pathTrace.rgen` такая же выборка получает вес по проецируемой площади и квадрату расстояния. В растровом `rectLighting` используется интеграл LTC. `assets_packs/raytracing/shaders/raytracing/visibility.comp:L50-L64` `assets_packs/raytracing/shaders/raytracing/ddgiTrace.glsl:L47-L58` `assets_packs/raytracing/shaders/raytracing/pathTrace.rgen:L20-L40` `assets/engine/shaders/render/lib/rectEmitter.glsl:L11-L22` `assets/engine/shaders/render/lib/rectLight.glsl:L59-L77`

!!! bug "Подозрение"
    Член `G` в отражениях использует форму `k=(r+1)^2/8` (прямое освещение, `assets_packs/shading_shared/shaders/raytracing/reflectionGgx.glsl:L15`), тогда как LUT для IBL построен с `k=r^2/2` (`assets_packs/environment/shaders/render/portable/environmentBrdf.frag.glsl:L24`). Это разные корректные формы для разных контекстов, но при смешении трассированной и IBL-долей (5.3) они не совпадают. Наблюдение, не тест.

### 5.3 Глоссические отражения: цепочка и кэш

`glossyReflectionShared.glsl` объединяет три источника (`assets_packs/raytracing/shaders/raytracing/glossyReflectionShared.glsl:L55-L80`):

1. Если шероховатость \(\ge 0.8\) (`GlossyMaxTracedRoughness`), берётся только IBL (`:L64`).
2. Уверенность SSR \(c\): при \(c<\) `SsrSkipConfidence` трассируется `traceGlossy`, причём доля луча \(1-\mathrm{smoothstep}(0.8, \text{skip}, c)\) (`:L66-L75`).
3. Итог `mix(ibl, mix(fallback, ssr, c), glossyWeight)`, где `glossyWeight = 1 - smoothstep(0.65, 0.8, roughness)` (`:L77-L78`; `assets_packs/shading_shared/shaders/raytracing/glossyReflectionRoughness.glsl:L1-L6`).

В `traceGlossy` лучи без попаданий заполняются предынтегрированным IBL без повторного Френеля: `(reflected + (samples - hits) * ibl) / samples` (`:L31-L53`).

**Кэш направленных отражений.** Определение `GLOSSY_SURFACE_CACHE` (в `glossyCachedReflection.rgen`) заставляет `traceGlossy` сначала читать радианс из карточки поверхности (`:L43-L46`). Кэш хранит для каждой «карточки» 8 азимутов x 4 косинуса угла обзора (минимум 0.25) в тайлах 8x8 (`assets_packs/shading_shared/shaders/raytracing/glossySurfaceDirections.glsl:L1-L13`); compute `glossySurfaceRelight.comp` один раз на текстель проверяет видимость каждой лампы и накапливает `rtDirectBrdf` для всех 32 направлений (`assets_packs/raytracing/shaders/raytracing/glossySurfaceRelight.comp:L13-L63`); чтение билинейно по азимуту и косинусу (`assets_packs/shading_shared/shaders/raytracing/glossySurfaceSample.glsl:L11-L48`). Кэш применим только для диэлектриков с `metallic <= 0.01` и `roughness >= 0.7`, совпадающих с карточкой по albedo (допуск 0.003), emissive и roughness (`assets_packs/shading_shared/shaders/raytracing/glossySurfaceSample.glsl:L12-L18`); поверхность «карточки» определяется набором из `SurfaceCard` (до 16, см. следующую страницу).

!!! warning "Не подтверждено"
    В `glossySurfaceRelight.comp` альфа всегда пишется 1 (`:L60`), то есть критерий «тень на границе» из SDF-релайта ([следующая страница](gi-screen-probes-sdf.md)) здесь не используется. Связана ли разница с тем, что glossy-кэш читает только билинейно внутри тайла, не проверялось.

### 5.4 Шумоподавление RT-эффектов

`rayDenoiseShared.glsl` - один шейдер с вариантами `GLOSSY_REFLECTION_DENOISE` и `RAY_DENOISE_MOTION` (`assets_packs/raytracing/shaders/render/portable/rayDenoiseShared.glsl:L20-L95`):

- **Пространственный фильтр** радиуса \(\le 3\): вес \(e^{-r^2/2}\cdot e^{-\Delta z/\sigma_z}\cdot (n\cdot n')_+^{32}\) (`:L35-L45`); \(\Delta z\) - разность нелинейной глубины.
- **Временной** шаг: репроекция по `Velocity` плюс дельта джиттера `FrameState.zw` (`:L50`), ручная билинейная выборка с отбраковкой по глубине (`2*DepthSigma`) и нормали (порог 0.9), зажим в AABB 3x3, вес истории \(\le 0.95\) (`:L65-L94`).
- `RAY_DENOISE_MOTION` умножает вес истории на геометрическую уверенность тапов (`:L82-L92`), для глоссических отражений дополнительно требуется совпадение шероховатости (`glossySameRoughness`, `:L39`, `:L58`, `:L76`).

### 5.5 Path tracer

`pathTrace.rgen` выполняет до 16 итераций. В режиме 0 выводится `albedo * (N * 0.35 + 0.65)`. В остальных режимах к эмиссии добавляется прямой свет с GGX. Следующее направление выбирается зеркально с вероятностью `metallic` или по косинусному распределению. Оба пути умножают `throughput` на albedo. Русская рулетка включается после обработки попадания с индексом 2, считая от нуля. `assets_packs/raytracing/shaders/raytracing/pathTrace.rgen:L20-L41` `assets_packs/raytracing/shaders/raytracing/pathTrace.rgen:L50-L60`

!!! warning "Не подтверждено"
    Шаблон `assets_packs/raytracing/shaders/raytracing/pathTrace.shader` существует, но ни один **отслеживаемый** JSON-пайплайн, материал или исходник (`src/engine`, `utils`, `testModule`) на него не ссылается. Утверждение верно только для tracked-файлов: в git-игнорируемом `local/asset-archive/assets_packs/legacy/renderPipeline/` лежат smoke-пайплайны (`path-tracing-smoke.json`, `ray-tracing-primary-smoke.json`, `ray-tracing-fallback-smoke.json`), которые используют `pathTrace.shader` (стадия `Program`, `Progressive`, `rayAccumulate`), так что в поставляемых пресетах он не используется, но как учебный/отладочный путь существует. По коду это упрощённый эталон: металл не делит на PDF, диффузное отражение умножает на albedo (весовой множитель корректен для косинусной выборки), эмиссия добавляется один раз на вершину.

## 6. DDGI

DDGI (dynamic diffuse global illumination) хранит облако зондов с осреднённой освещённостью и моментами расстояния.

!!! abstract "Теория"
    Majercik, Guertin, Nowrouzezahrai, McGuire, *Dynamic Diffuse Global Illumination with Ray-Traced Irradiance Fields*, JCGT 8(2), 2019. Урок: [ddgi](../../course/c4-rt-gi/ddgi.md).

### 6.1 Трассировка

Один запуск `ddgi.rgen` обслуживает пары (луч, зонд): координата `x` - индекс луча, `y` - зонд (в режиме прокрутки - строка, сопоставленная зонду планом). Направление луча - сфера Фибоначчи со случайным поворотом по кадру: \(z=1-2(i+0.5)/N\), \(\varphi=i\cdot 2.39996+\rho\) (`assets_packs/raytracing/shaders/raytracing/ddgiTrace.glsl:L38-L40`). Попадание освещается прямым светом с теневыми лучами (`assets_packs/raytracing/shaders/raytracing/ddgiTrace.glsl:L45-L58`), затем добавляется один многократный отскок из предыдущего атласа, умноженный на `Options.x` и на уверенность (`assets_packs/raytracing/shaders/raytracing/ddgiTrace.glsl:L60-L67`). Результат - радианс и (направление, расстояние) в двух текстурах (`assets_packs/raytracing/shaders/raytracing/ddgiTrace.glsl:L70-L71`). В пайплайнах `assets_packs/raytracing/renderPipeline/hybrid-ddgi.json` и `hybrid-ddgi-all.json` запуск 64 x 75 (64 луча, 75 зондов = сетка 5 x 3 x 5) (`LaunchX`, `LaunchY` стадии `DDGIProbeTrace`); прежняя ссылка на `hybrid-sp-rt.json` устарела, файла в дереве нет.

### 6.2 Обновление атласа

`ddgiUpdate.glsl` (compute 8x8) хранит на каждый зонд тайл 10x10 текселей: внутренние 8x8 октаэдрической карты и рамка 1 тексель, заполняемая зеркальным внутренним направлением (`assets_packs/raytracing/shaders/render/portable/ddgiUpdate.glsl:L52-L56`). Для каждого текселя с направлением \(\mathbf n\):

\[ \hat E = \frac{4}{N}\sum_{i} L_i\max(0,\mathbf n\cdot\mathbf d_i),\qquad \hat m = \frac{\sum_i w_i\,(t_i, t_i^2)}{\sum_i w_i},\ w_i=\max(0,\mathbf n\cdot\mathbf d_i)^{16} \]

где \(L_i, \mathbf d_i, t_i\) - радианс, направление и расстояние луча \(i\), \(N\) - число лучей. Множитель \(4/N\) даёт \(E/\pi\): среднее \(L\cos\theta\) по равномерной сфере равно \(E/(4\pi)\), поэтому \(\frac4N\sum L\cos\theta = E/\pi\) (`assets_packs/raytracing/shaders/render/portable/ddgiUpdate.glsl:L57-L63`). Затем смешивание с историей `mix(next, previous, h)` при \(h\le 0.98\) (`assets_packs/raytracing/shaders/render/portable/ddgiUpdate.glsl:L65-L71`); поставляемые материалы `ddgiUpdate.mat` и `ddgiScrollUpdate.mat` задают `Hysteresis = 0.9` (`assets_packs/raytracing/materials/render/portable/ddgiUpdate.mat:L10`, `assets_packs/raytracing/materials/render/portable/ddgiScrollUpdate.mat:L4`).

### 6.3 Сэмплирование

`probeIrradiance` делает трилинейную выборку 8 ближайших зондов; вес каждого умножается на \(\max(0.05,\mathbf n\cdot(-\mathbf d))\) и на видимость по Чебышёву:

\[ v=\begin{cases}1,& d\le \mu+0.05\\[2pt] \left(\dfrac{\sigma^2}{\sigma^2+(d-\mu)^2}\right)^3,& \text{иначе}\end{cases} \]

где \(\mu\) и \(\sigma^2=\max(m_2-\mu^2,10^{-4})\) - среднее и дисперсия расстояния из моментов, \(d\) - расстояние от точки до зонда с нормальным смещением 0.03 (`assets_packs/shading_shared/shaders/raytracing/ddgiSample.glsl:L2-L29`). В режиме `scrolling` альфа атласа несёт покрытие: недоступные ячейки пропускаются, а их вес достаётся вызывающему коду как fallback (`assets_packs/shading_shared/shaders/raytracing/ddgiSample.glsl:L16-L21`).

### 6.4 Прокрутка и бюджет

`PlanDdgiScroll` (`src/engine/renderModule/indirectLighting/ddgiScroll.cpp:L20-L74`) ведёт сетку, центрированную на камере, со сдвигом целыми ячейками:

1. Для каждой оси ячейка = `round((camera - anchor)/spacing) - (count-1)/2`; `Delta` - сдвиг в ячейках относительно прошлого кадра; история переиспользуется только если сдвиг меньше размера сетки по всем осям и нет сброса (`:L29-L39`).
2. Зонды, пересекающие «грязные» объёмы (движущиеся меши, +spacing), помечаются как недействительные (`:L8-L17`, `:L49-L55`).
3. Бюджет `DdgiProbeBudget` лучевых строк на кадр: зонды обходятся по кругу с курсором `NextProbe`; **сначала недействительные, затем действительные** (`for (bool valid : {false, true})`, `:L57-L71`). Выбранному зонду назначается строка `Rows[probe].x`, и он помечается действительным.
4. `Delta.w` кодирует режим: -1 нет трассировки, 0 сброс, 1 переиспользование (`src/engine/renderModule/indirectLighting/ddgiScroll.h:L15`).

`UpdateScrollingDdgi` выставляет `reset`, когда счётчик сброса GI-истории по причинам `PipelineReload`, `SceneLoading`, `SceneTopology`, `SceneMaterial`, `LightChange`, `EnvironmentChange`, `ResourceUpdate`, `UserReset` изменился (`src/engine/renderModule/renderGraph/screenProbeStage.cpp:L713-L745`). Если стадия трассировки недоступна (`BYPASS`), состояние сбрасывается и `Delta.w = -1` (`src/engine/renderModule/renderGraph/screenProbeStage.cpp:L734-L737`). Не-прокручиваемый DDGI тоже не копит историю при смене света: `GameRenderer` при изменении набора ламп вызывает `history.invalidate(HistoryReason::LightChange)` независимо от режима (`src/engine/renderModule/gameRenderer.cpp:L1252-L1258`).

!!! warning "Не подтверждено"
    Ни один pipeline в `assets/` и `assets_packs/` не задаёт `DdgiProbeBudget` (поиск по `*.json`; значение по умолчанию 0, `src/engine/renderModule/renderGraph/screenProbeSettings.h:L72`, трекинг движения включается только при `> 0`, `src/engine/renderModule/gameRayTracing.cpp:L165`), а значит прокручиваемый DDGI в поставляемых пайплайнах не активен.

## 7. HistoryValidity

`HistoryReason` перечисляет 12 причин, `HistoryEffect` - 5 потребителей: GlobalIllumination, Reflections, Shadows, Presentation, Upscaler (`src/engine/renderModule/historyValidity.h:L11-L26`). `historyEffectsInvalidatedBy` отображает причину на маску (`src/engine/renderModule/historyValidity.cpp:L85-L101`): `LightChange`, `SceneTopology`, `ProgressiveMotion` - все RT-эффекты; `SceneMaterial` - GI и отражения (сброс теней в эту маску не входит); `EnvironmentChange` - свою маску (`EnvironmentEffects`); `ResourceUpdate` - RT плюс апскейлер; `SceneLoading` - всё; `SceneDynamicPose` - пустая маска. Вместо этого `invalidate(SceneDynamicPose)` поднимает `mSceneMoved` (`src/engine/renderModule/historyValidity.cpp:L123-L126`), который читают денойзеры и `UpdateSurfaceCache` (`src/engine/renderModule/renderGraph/screenProbeStage.cpp:L670-L694`).

## 8. Конфигурация

- CMake: `USE_RAY_TRACING` (по умолчанию ON для настольных платформ, `FATAL_ERROR` для Android/Quest/Emscripten) (`cmake/EngineFeatures.cmake:L5-L16`).
- Стадии RT: `Program`, `LaunchX/Y/Z` или `LaunchTexture`, `RaygenRecord`, `HitGroupOffset`, `Bindings`, `PushConstants` (байты 0..255), `Unsupported` (`ERROR | BYPASS`), `Bypass` (`src/engine/renderModule/gameRayTracing.cpp:L546-L562`, `src/engine/renderModule/gameRenderer.cpp:L4013-L4021`).
- Консольные маркеры: `RAY_TRACING_SCENE`, `RAY_TRACING_TLAS`, `RAY_TRACING_BUDGET`, `RAY_TRACING_FALLBACK` (`src/engine/renderModule/gameRayTracing.cpp:L422`, `src/engine/renderModule/gameRayTracing.cpp:L514`, `src/engine/renderModule/gameRayTracing.cpp:L589`; `src/engine/renderModule/gameRenderer.cpp:L4043`).

## 9. Ограничения и типичные ошибки

- В RT-сцену входят непрозрачные очереди. Морфы и частичное смешивание слоёв вызывают исключение. Полный слой с простыми UV поддерживается. `src/engine/renderModule/gameRayTracing.cpp:L390-L407` `src/engine/renderModule/gameRayTracing.cpp:L25-L42` `src/engine/renderModule/gameRayTracing.cpp:L237-L239`
- Для вторичного попадания используются одна карта albedo и скалярные параметры материала. Карты нормали и ORM в таблицу треугольников не передаются. `src/engine/renderModule/gameRayTracing.cpp:L322-L351` `assets_packs/raytracing/shaders/raytracing/surface.rchit:L18-L26`
- Пределы — 4096 инстансов и 64 текстуры albedo. `src/engine/renderModule/gameRayTracing.cpp:L20-L21`
- Для DDGI в режиме прокрутки до 256 зондов (`src/engine/renderModule/indirectLighting/ddgiScroll.h:L11`); `Rows` и `Valid` имеют фиксированный размер 256, превышение отсекается валидацией (раздел 6.4).

!!! info "Вывод"
    Проверка размера сетки DDGI **есть**: `ConfigureScrollingDdgi` требует сетку не более 256 зондов, бюджет в `[1, размер сетки]`, линейный pipeline и шаг не более 1024 единиц (`src/engine/renderModule/renderGraph/screenProbeStage.cpp:L460-L467`), а разбор push-констант ограничивает счётчики `[2, 64]` по оси и лучи `[1, 1024]` (`src/engine/renderModule/renderGraph/screenProbeSettings.cpp:L68-L70`). Прежнее подозрение «нет проверки `count <= 256`» снято: `PlanDdgiScroll` вызывается только после этой валидации.

!!! bug "Подозрение"
    Параметры сетки DDGI заданы в **трёх местах** без общей точки правды: push-константы стадии `DDGIProbeTrace` (origin, spacing, counts, rays), `data_UBOCounts` в `ddgiUpdate.mat` и `data_UBOOriginSpacing` / `data_UBOCounts` в `ddgiSample.mat` (`assets_packs/raytracing/renderPipeline/hybrid-ddgi.json`, `assets_packs/raytracing/materials/render/portable/ddgiUpdate.mat:L3-L8`, `assets_packs/raytracing/materials/render/portable/ddgiSample.mat:L7-L18`). Правка одного значения без остальных молча даст неверную выборку.

!!! bug "Подозрение"
    Таблица треугольников (`TriangleData`, 160 байт на треугольник) пересоздаётся **целиком** (новый `StorageBuffer` и `buildTriangles` по всем батчам), как только изменился любой из трёх хэшей, в том числе `dynamicHash` от простого движения инстанса (`src/engine/renderModule/gameRayTracing.cpp:L469-L480`). Для скиннинга BLAS только обновляется (`refitBottomLevelAS`), без перестройки, поэтому качество дерева деградирует при больших деформациях (`src/engine/renderModule/gameRayTracing.cpp:L301-L319`).

!!! bug "Подозрение"
    `rayDenoise` сравнивает глубину в нелинейном виде с фиксированной сигмой и не хранит длину истории или дисперсию (`assets_packs/raytracing/shaders/render/portable/rayDenoiseShared.glsl:L35-L94`): при разных расстояниях до камеры допуск по глубине неодинаков, а вес истории не зависит от того, сколько кадров она накоплена.

!!! info "Вывод"
    `glossyCachedReflection.shader` подключается через `ReflectionSurfaceCache` при создании пайплайна. Код заменяет программу `RTReflectionRawTrace` и вставляет этап освещения карточек. `src/engine/renderModule/renderGraph/screenProbeStage.cpp:L431-L457`

## 10. Связанные уроки курса

- [Ускоряющие структуры](../../course/c4-rt-gi/acceleration-structures.md)
- [RT-эффекты и шумоподавление](../../course/c4-rt-gi/rt-effects-denoise.md)
- [DDGI](../../course/c4-rt-gi/ddgi.md)
- [Path tracing](../../course/c4-rt-gi/path-tracing.md)
- Смежные: [Экранные зонды](../../course/c4-rt-gi/screen-probes.md), [SDF-трассировка](../../course/c4-rt-gi/sdf-tracing.md)
