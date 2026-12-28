---
title: Освещение и тени (G-buffer, deferred, каскады, GTAO/SSR/SSGI)
description: Живой портативный набор шейдеров, раскладка G-buffer, цикл deferred-освещения, тени (каскады, spot, point), контактные тени, объёмный свет, GTAO/SSR/SSGI и сборка кадра
verified_at: ebeca4c9
---

# Освещение и тени (G-buffer, deferred, каскады, GTAO/SSR/SSGI)

## 1. Назначение и границы

Страница разбирает путь от геометрии до **освещённой HDR-картинки**: какие шейдеры реально используются, как устроен G-buffer, как `lighting.frag.glsl` считает прямой свет, как строятся и сэмплируются карты теней, и как поверх добавляются экранные эффекты (GTAO, контактные тени, SSR, SSGI) и объёмный свет. Постобработка (bloom, tonemap, TAA, FXAA, DoF, motion blur, fog) вынесена в [post-processing](post-processing.md). IBL, атмосфера и облака - в E5.9 ([environment](environment.md)); GI и трассировка лучей - в E5.10 ([gi-raytracing](gi-raytracing.md)); материалы - в [materials](materials.md).

!!! info "Вывод"
    Базовый deferred записывает четыре цветовых цели и глубину, затем освещает видимые пиксели полноэкранным проходом. Для сцен с множеством локальных ламп есть кластерный вариант. См. раздел 5.3.

!!! info "Вывод"
    G-buffer шейдеры построены как «общий исходник + варианты»: `gbufferShared.vert/frag.glsl` и обёртки `gbuffer`, `gbufferGpuMaterials`, `gbufferGpuGeometry` (макросы `IKIGAI_GPU_MATERIALS`, `IKIGAI_GPU_GEOMETRY`). Базовый путь описан ниже; GPU-вариант читает материал из таблицы строк вместо `data_UBO` (см. [materials](materials.md), 6.11) и пишет в те же четыре цели.

## 2. Место в архитектуре

### 2.1 Живой и устаревший наборы шейдеров

Ресурсов теперь два корня: `assets/` (ядро для всех платформ) и `assets_packs/<pack>/` (пакеты, смонтированные в `/`). Пайплайны ссылаются **только** на материалы `/materials/render/portable/*.mat`, которые указывают на шейдеры `/shaders/render/portable/*`. Сами файлы лежат в разных корнях: ядро освещения (`lighting`, `ssao`, `sss`, `ssr`, `ssgi`, `compose`, `volumetricLight`, `taa`, `tonemap`, `gbuffer*`) - в `assets/engine/shaders/render/portable/`, окружение (`environmentLighting`, `environmentCompose`) - в `assets_packs/environment/shaders/render/portable/`, god rays, fog, DoF, FXAA, vignette - в `assets_packs/post/shaders/render/portable/`. Путь `/shaders/render/portable/...` не содержит имени пакета.

В штатном освещении `lighting.frag.glsl` подключает общий код `lightingBody.glsl`. Кластерный вариант использует тот же код с другим источником индексов ламп. `assets/engine/shaders/render/portable/lighting.frag.glsl:L1-L3` `assets/engine/shaders/render/portable/lightingBody.glsl:L91-L97`

Общие соглашения портативных шейдеров: в нескольких шейдерах есть копии `worldPosition()`/`projectWorld()`; `CameraParams = (near, far, depth01, flipY)`, `FrameState = (historyValid, dt, jitterDelta.xy)` (`src/engine/renderModule/gameRenderer.h:L713-L718`, заполнение - `src/engine/renderModule/gameRenderer.cpp:L1082-L1088`; джиттер считается в `src/engine/renderModule/gameRenderer.cpp:L1081-L1087`). Реконструкция мировой позиции. `assets/engine/shaders/render/portable/lightingBody.glsl:L28-L32`

```glsl
vec3 worldPosition(vec2 uv,float depth) {
uv.y=mix(uv.y,1-uv.y,engine_Frame.CameraParams.w);
vec4 h=engine_Frame.InvViewProjection*vec4(uv*2.0-1.0,mix(depth*2.0-1.0,depth,engine_Frame.CameraParams.z),1);
return h.xyz/max(abs(h.w),1e-6)*sign(h.w);
}
```


### 2.2 Типичный порядок кадра (`migrated.json`)

В `migrated.json` описано 36 стадий, включая выключенные. Схема показывает порядок основных проходов. `assets/engine/renderPipeline/migrated.json:L910-L1460`

```mermaid
flowchart LR
    S["DirectionalShadow<br/>SpotShadow<br/>PointShadow"] --> G["Geometry<br/>(G-buffer)"]
    G --> AO["GtaoDepth → GtaoRaw → GtaoFilter"]
    AO --> SSS["ScreenSpaceShadows (0.5x)"]
    SSS --> L["Lighting"]
    L --> SR["SSR (0.5x)"]
    SR --> GI["SSGI (0.5x)"]
    GI --> C["Compose"]
    C --> T["Transparent"]
    T --> O["volumetricLight, godRays,<br/>depthOfField, fog (выкл.)"]
    O --> TAA["TAA + SaveDepth"]
    TAA --> MB["MotionBlur"]
    MB --> B["BloomExtract/H/V"]
    B --> TM["Tonemap"]
    TM --> F["... выкл. эффекты, fxaa"]
    F --> P["Present, GUI"]
```

За порядком проходов удобно следить по именам в GPU-профайлере. `Geometry` и окклюзия предшествуют `Lighting`, затем идут `SSR`, `SSGI`, `Compose`, `Transparent` и постобработка. `assets/engine/renderPipeline/migrated.json:L965-L1125` `src/engine/renderModule/gameRenderer.cpp:L1444`

## 3. Основные типы

| Тип / функция | Файл:строки | Роль |
|---|---|---|
| `GameRenderer::captureShadows` | `src/engine/renderModule/gameRenderer.cpp:L2126-L2332` | Построение матриц и отрисовка кастеров для одной теневой стадии |
| `ShadowUBO` | `src/engine/renderModule/gameRenderer.h:L720-L729` | 11 матриц, `CascadeSplits`, `LightIndices`, `PointPositionRange`, `Settings` |
| `LightOGL`, `MAX_LIGHTS` | `src/engine/renderModule/light.h:L20-L44` | Структура источника света для SSBO, лимит 64 при ES-без-SSBO |
| `Light::generateOGLStruct` | `src/engine/renderModule/light.cpp:L25` | CPU -> GPU структура; тип хранится как `Type - 1` |
| `GameRenderer::updateLights` / `updateLightsInFrustum` | `src/engine/renderModule/gameRenderer.cpp:L2351-L2373` | Заполнение `engine_Lights` |
| `lightingBody.glsl` | `assets/engine/shaders/render/portable/lightingBody.glsl:L72-L141` | Deferred-освещение |
| `gbuffer.frag.glsl`, `gbufferLayered.frag.glsl` | `assets/engine/shaders/render/portable/gbufferShared.frag.glsl:L1-L69`, `assets/engine/shaders/render/portable/gbufferLayeredBody.glsl:L1-L64` | Запись G-buffer |
| `ssao`, `sss`, `ssr`, `ssgi`, `compose` | `assets/engine/shaders/render/portable/{ssao,sss,ssr,ssgi,compose}.frag.glsl` | Экранные эффекты |
| `volumetricLight`, `godRayMask/Integrate/Compose` | `assets/engine/shaders/render/portable/volumetricLight.frag.glsl`, `assets_packs/post/shaders/render/portable/godRayMask.frag.glsl` (+ `godRayIntegrate`, `godRayCompose`) | Объёмный свет, god rays |

## 4. Потоки данных и последовательности вызовов

```mermaid
sequenceDiagram
    participant R as renderScene
    participant U as updateLights
    participant Sh as captureShadows
    participant Gb as Geometry (DEFERRED)
    participant Q as полноэкранные QUAD
    R->>U: engine_Lights SSBO (+ frustum culling света)
    R->>Sh: DirectionalShadow, SpotShadow, PointShadow
    Sh->>Sh: матрицы -> mShadowData; viewport тайла; кастеры
    Sh-->>R: updateUniformBuffer(mShadowUbo)
    R->>Gb: drawDrawable с OverrideMaterial=gbuffer.mat
    R->>Q: GtaoDepth, GtaoRaw, GtaoFilter, ScreenSpaceShadows, Lighting, SSR, SSGI, Compose
```

Источники: `src/engine/renderModule/gameRenderer.cpp:L992-L994` (свет), `src/engine/renderModule/gameRenderer.cpp:L1815-L1823` (вызов `captureShadows`), `src/engine/renderModule/gameRenderer.cpp:L2331` и `src/engine/renderModule/gameRenderer.cpp:L1361` (`mShadowUbo`).

## 5. Жизненный цикл ключевых объектов

### 5.1 G-buffer

Стадия `Geometry` пишет в четыре цели `RGBA_FLOAT` и `DEPTH32_FLOAT` (`migrated.json`: фреймбуфер `Geometry`, текстуры `Velocity, Normals, Albedo, Roughness`, глубина `Depth`). Выходы `gbufferShared.frag.glsl` (базовый вариант без `IKIGAI_GPU_MATERIALS`):

| Цель (location) | Содержимое | Строки |
|---|---|---|
| `Velocity` (0) | `xy = uv - previousUV - jitterDelta`, ноль при невалидной истории. В варианте с lightmap `zw` хранят UV | `assets/engine/shaders/render/portable/gbufferShared.frag.glsl:L63-L68` |
| `Normals` (1) | мировая нормаль (TBN при normal mapping), развёрнутая для обратной грани. В `w` закодированы каналы декалей | `assets/engine/shaders/render/portable/gbufferShared.frag.glsl:L43-L49` `assets/engine/shaders/render/portable/gbufferShared.frag.glsl:L62` |
| `Albedo` (2) | `rgb` = линейный цвет текстуры, умноженный на линейный коэффициент материала, `a` = metallic | `assets/engine/shaders/render/portable/gbufferShared.frag.glsl:L32-L41` `assets/engine/shaders/render/lib/pbrAlbedo.glsl:L4-L11` `assets/engine/shaders/render/portable/gbufferShared.frag.glsl:L59` |
| `Roughness` (3) | `r` = roughness (клэмп 0.04..1), `g` = AO, `b` = линейная view-глубина, `a` = `1 - transmission` | `assets/engine/shaders/render/portable/gbufferShared.frag.glsl:L60` |

Базовый `gbufferShared.frag.glsl` пишет единицы в `Roughness.g` и `Roughness.a`. В layered-варианте там находятся AO и `1 - transmission`. У базового варианта порог отбрасывания по альфе 0.5, у layered работает `PbrDiscard`. Погодный отклик применяется перед записью результата. `assets/engine/shaders/render/portable/gbufferShared.frag.glsl:L42` `assets/engine/shaders/render/portable/gbufferShared.frag.glsl:L59-L62` `assets/engine/shaders/render/portable/gbufferLayeredBody.glsl:L40-L57`

**Стоимость по памяти.** `RGBA_FLOAT` отображается в 32-битный float на каждый канал на всех живых бэкендах: `R32G32B32A32Sfloat` в Vulkan (`src/engine/renderModule/backends/vk/driverVk.cpp:L139`), `DXGI_FORMAT_R32G32B32A32_FLOAT` в DX12 (`src/engine/renderModule/backends/dx12/textureDx12.cpp:L66`), `MTLPixelFormatRGBA32Float` в Metal (`src/engine/renderModule/backends/metal/textureMetal.mm:L22`). Четыре цветовые цели по 16 байт плюс `DEPTH32_FLOAT` дают 68 байт на пиксель, то есть около 141 МБ при 1920x1080 (1920*1080*68). Это вывод из таблицы форматов и `migrated.json`, замера на GPU нет.

Эмиссивный вариант `gbufferEmissive` и RGBA16F-насыщение 65504 для `Emissive.Intensity` - см. [materials](materials.md).

### 5.2 Источники света

CPU-структура `LightOGL` (`src/engine/renderModule/light.h:L22-L37`): позиция, направление `forward`, конусы `cutoff/outerCutoff`, цвет, коэффициенты затухания `constant/linear/quadratic`, `intensity`, `radius`, `shadowEnabled`, `shadowNear/Far`. Тип записывается как `(int)Type - 1`, так что `NONE = -1` (комментарий `src/engine/renderModule/light.h:L38`):

| Значение `type` в шейдере | `Light::Type` | Назначение |
|---|---|---|
| 0 | `POINT` | точечный |
| 1 | `DIRECTIONAL` | направленный (солнце) |
| 2 | `SPOT` | прожектор |
| 3 | `AMBIENT_BOX` | box-ambient |
| 4 | `AMBIENT_SPHERE` | sphere-ambient |
| 6 | `RECTANGLE` | прямоугольный излучатель |

В записи прямоугольника `constant/linear/quadratic` хранят ось X, а `cutoff/outerCutoff` — половины ширины и высоты. В базовом растровом пути `rectLighting` интегрирует свет через LTC, отбрасывает обратную сторону и плавно гасит вклад у границы `rectangleRange`. `src/engine/renderModule/light.cpp:L60-L70` `src/engine/renderModule/light.cpp:L116-L122` `assets/engine/shaders/render/lib/rectLight.glsl:L59-L77`
`updateLights` или `updateLightsInFrustum` заполняют массив. При пустом списке добавляется `LightOGL::Inactive()`. `src/engine/renderModule/light.h:L38-L48` `src/engine/renderModule/gameRenderer.cpp:L2351-L2373`

### 5.3 Цикл освещения

В `lightingBody.glsl` освещение каждого непрозрачного пикселя проходит следующие шаги. `assets/engine/shaders/render/portable/lightingBody.glsl:L72-L141`

1. Небо: `depth >= 0.999999` -> цвет `data_UBO.Background`.
2. Базовый ambient равен `albedo.rgb * Ambient * (AO.r * Roughness.g)`. Экранная окклюзия и AO материала умножают фоновый свет и вклад ambient-источников. `assets/engine/shaders/render/portable/lightingBody.glsl:L79` `assets/engine/shaders/render/portable/lightingBody.glsl:L98-L105`
3. Для каждого источника:
   - ambient-box/sphere (типы 3, 4): прибавляется `albedo * color * intensity * AO`, если точка внутри объёма (`assets/engine/shaders/render/portable/lightingBody.glsl:L98-L112`);
   - точечный/направленный/spot: вектор `l`, затухание \( 1/(c + l\,d + q\,d^2) \) (для направленного 1), для spot - линейная рампа между \( \cos\theta_{outer} \) и \( \cos\theta_{inner} \) (`assets/engine/shaders/render/portable/lightingBody.glsl:L114-L123`);
   - BRDF Cook-Torrance: \( f_r = \frac{D\,G\,F}{4\,(n\cdot v)(n\cdot l)} + (1-F)\frac{c_{diff}}{\pi}(1-m) \), где \( D \) - GGX с \( \alpha = r^2 \), \( G \) - Smith с Schlick-GGX при \( k=(r+1)^2/8 \) (некоррелированное произведение \( G_1(n\cdot v)G_1(n\cdot l) \)), \( F \) - Шлик с \( F_0 = \operatorname{mix}(0.04, c, m) \); \( r \) - roughness, \( m \) - metallic, \( c \) - albedo (`assets/engine/shaders/render/portable/lightingBody.glsl:L124-L131`, `assets/engine/shaders/render/portable/lightingBody.glsl:L140`);
   - тень `shadowFor(i,p,n)`; для солнца (`environmentIsSunLight`) умножается на тень облаков, для любого направленного - на `ScreenShadow` (контактные тени) (`assets/engine/shaders/render/portable/lightingBody.glsl:L132-L134`);
   - `thinSurfaceLight` вычисляет просвет тонкой поверхности. Пусть \(b=\max(-n\cdot l,0)\), \(a=\max(-v\cdot l,0)\), \(T=1-\mathrm{Roughness.a}\). Тогда вклад равен \(c(1-m)T[(1-a^2)0.45b+a^2 b(2-b)]/\pi\). `assets/engine/shaders/render/lib/thinSurface.glsl:L3-L10`
   - итог: `(((1-F)*albedo*(1-metal)/pi + spec)*nl + transmitted) * environmentSurfaceLight(...) * attenuation * shadow` (`assets/engine/shaders/render/portable/lightingBody.glsl:L140`).

В базовом `migrated.json` каждый пиксель перебирает массив `engine_Lights`. Чтобы включить отбор на GPU, запустите движок с параметром `--pipeline /renderPipeline/clustered.json` при подключённом паке `clustered_lighting`. Пресет наследует базовый граф и включает `ClusteredLighting` с тайлом 64 пикселя, 24 слоями и бюджетом масок 16 МиБ. `assets_packs/clustered_lighting/renderPipeline/clustered.json:L1-L15`

`GameRenderer` перед стадиями записывает compute-проход `ClusteredLighting`. Для каждой ячейки вида он строит маску индексов ламп в исходном массиве. `Lighting` восстанавливает позицию из глубины, `Transparent` берёт мировую позицию своей поверхности. Оба используют одну сетку. `src/engine/renderModule/gameRenderer.cpp:L1330-L1334` `assets_packs/clustered_lighting/shaders/render/cluster/build.comp.glsl:L28-L46` `assets/engine/shaders/render/portable/lightingBody.glsl:L76-L97` `assets/engine/shaders/render/portable/forwardTransparentBody.glsl:L74-L87`

При превышении бюджета или лимита dispatch сохраняется полный перебор с плавным затуханием point и spot на последних 10% радиуса. Для ортографической камеры используется полный цикл с исходным затуханием. `LightPasses` исключает переключение шейдеров. Подробнее в [C3.10](../../course/c3-shading/clustered-lighting.md). `src/engine/renderModule/renderGraph/clusteredLighting.cpp:L65-L81` `src/engine/renderModule/renderGraph/clusteredLighting.cpp:L107-L134` `assets/engine/shaders/render/portable/lightingBody.glsl:L116-L123`

!!! abstract "Теория"
    Cook-Torrance BRDF с GGX и Smith: R. Cook, K. Torrance, «A Reflectance Model for Computer Graphics», 1982; B. Walter et al., «Microfacet Models for Refraction through Rough Surfaces», EGSR 2007. Выбор \( k=(r+1)^2/8 \) для прямого света и \( r^2/2 \) для IBL - из B. Karis, «Real Shading in Unreal Engine 4», SIGGRAPH 2013. Урок: [c3-shading/pbr](../../course/c3-shading/pbr.md), [c3-shading/deferred](../../course/c3-shading/deferred.md).

Вариант окружения `environmentLighting.frag.glsl` добавляет IBL и выводит `SpecularIBL`, `DiffuseIBL`, `SpecularWeight`. Для тонких поверхностей функция `thinSurfaceIrradiance` смешивает облучённость двух сторон с весом обратной стороны `0.3 * transmission`. `assets_packs/environment/shaders/render/portable/environmentLighting.frag.glsl:L23-L25` `assets/engine/shaders/render/lib/thinSurface.glsl:L12-L18`

## 6. Практические примеры

### 6.1 Тени: настройка стадий

Теневая стадия в JSON (из `assets/engine/renderPipeline/migrated.json:L910-L928`, пересказ полей): `"Draw": "SHADOW"`, `"Material": ".../shadow.mat"`, `"OverrideMaterial": true`, `"ShadowType": "directional" | "spot" | "point"`, `"ShadowRange": 100.0`, очистка цвета и глубины в `1`. Целевые текстуры (`migrated.json`): `DirectionalShadow` 2048x2048, `SpotShadow` 1024x1024, `PointShadow` 1536x1024, глубина `DEPTH32_FLOAT` + цветовая `RGBA_FLOAT` (`assets/engine/renderPipeline/migrated.json:L95`, `assets/engine/renderPipeline/migrated.json:L111`, `assets/engine/renderPipeline/migrated.json:L159`).

### 6.2 Направленный свет: четыре каскада в атласе 2x2

Для обычной стадии `captureShadows` выбирает первый источник заданного типа с `shadowEnabled`, учитывая `ShadowLightId`. В режиме `LIGHT_ACCUMULATION` индекс задаётся через `mCaptureLightIndex`. `src/engine/renderModule/gameRenderer.cpp:L2143-L2151` `src/engine/renderModule/gameRenderer.cpp:L1538-L1552`

В `migrated.json` дальность 100. Доли `CascadeFractions` по умолчанию равны 0.125, 0.25 и 0.5. Получаются радиусы 12.5, 25, 50 и 100. Для каждого каскада строится ортографическая проекция с границами \([-r,r]\) по обеим осям и глубиной от 0 до \(2\,\mathrm{range}\). `assets/engine/renderPipeline/migrated.json:L910-L922` `src/engine/renderModule/gameRenderer.h:L103-L112` `src/engine/renderModule/gameRenderer.cpp:L2179-L2187` `src/engine/renderModule/gameRenderer.cpp:L2203-L2220`

На обычном атласе 2048×2048 каждый из четырёх тайлов занимает 1024×1024. При `Stabilize=true` сдвиг в плоскости света округляется до целого числа текселей. Если включены виртуальные страницы, для первого каскада размер текселя и viewport рассчитываются по страницам. `assets/engine/renderPipeline/migrated.json:L107-L122` `src/engine/renderModule/gameRenderer.cpp:L2210-L2217` `src/engine/renderModule/gameRenderer.cpp:L2251-L2279`

`directionalVisibility` выбирает каскад по расстоянию до камеры. На последних 10% ширины интервала по умолчанию он смешивает видимость с соседним каскадом. При выходе из тайла используется следующий каскад, за пределами последнего возвращается 1. `assets/engine/shaders/render/lib/cascadedShadow.glsl:L82-L103`

### 6.3 Spot и point

- **Spot**: одна перспективная карта, `fov = clamp(outerCutoff * 2, 1, 175)`, near `0.1`, far `range`; матрица в `Matrices[4]` (`src/engine/renderModule/gameRenderer.cpp:L2223-L2228`, `base = 4`, `src/engine/renderModule/gameRenderer.cpp:L2172`).
- **Point (атлас)**: шесть граней 90° в атласе 3x2, `Matrices[5..10]`; направления `+X, -X, +Y, -Y, +Z, -Z` (`src/engine/renderModule/gameRenderer.cpp:L2170-L2172`, `src/engine/renderModule/gameRenderer.cpp:L2196-L2197`). Выбор грани в шейдере - по доминирующей оси `p - lightPos` (`assets/engine/shaders/render/portable/lightingBody.glsl:L62-L67`). Между гранями фильтрация клэмпится внутрь тайла (`assets/engine/shaders/render/portable/lightingBody.glsl:L47-L48`).
- **Point (cube)**: стадии с `"ShadowType": "pointCube"` (по одной на грань, `assets/engine/renderPipeline/lighting-demo.json:L5857` и далее) пишут в кубическую цель **радиальное расстояние** `d / far`: `Color=vec4(d/engine_PointShadowPass.LightPositionFar.w,0,0,1)` (`assets/engine/shaders/render/portable/pointShadowCube.frag.glsl:L14-L16`); near/far берутся из `data_UBONear/Far` материала, либо из `light.shadowNear/shadowFar` при `LIGHT_ACCUMULATION` (`src/engine/renderModule/gameRenderer.cpp:L2158-L2163`). Валидация набора стадий - `ValidatePointCube` (`src/engine/renderModule/gameRenderer.cpp:L2592-L2681`). Сэмплирование куба в основном проходе освещения (`lightingCube.frag.glsl`) - `pointVisibility`: до 32 выборок по спирали Фогеля вокруг луча от света, каждая сравнивает `d` с сохранённым радиальным расстоянием через `step(d - Bias, stored)` (`assets/engine/shaders/render/portable/lightingCube.frag.glsl:L50-L65`). Здесь есть **normal offset**: `shadowSurface` сдвигает точку на `n * NormalBias` перед выборкой (`assets/engine/shaders/render/portable/lightingCube.frag.glsl:L94-L96`); в `lightingCube.mat` задано `point_UBONormalBias = 0.035` (`assets/engine/materials/render/portable/lightingCube.mat:L20`). Вариации для `streamedDirect`/`streamedVolume` - в E5.10.

### 6.4 Сэмплирование: PCF и bias

```glsl
float visibility=0;
for(int y=-1;y<=1;++y) for(int x=-1;x<=1;++x) visibility+=step(depth-engine_ShadowData.Settings.x,texture(atlas,clamp(uv+vec2(x,y)*texel,low,high)).r);
return visibility/9;
```

(`assets/engine/shaders/render/portable/lightingBody.glsl:L49-L51`). Для spot и point в атласе это фиксированный 3x3 box-PCF без аппаратного сравнения (`step`, а не `sampler2DShadow`): девять выборок глубины, смещение \( \varepsilon \) из `ShadowData.Settings.x`:

\[ V = \frac{1}{9}\sum_{i,j\in\{-1,0,1\}} \big[\, z_{ref} - \varepsilon \le z_{map}(u + (i,j)\,\delta) \,\big], \]

Для spot и point `Settings.x = 0.001` задаёт допуск по нормализованной глубине. Выборки ограничены центрами крайних текселей тайла. `src/engine/renderModule/gameRenderer.h:L720-L729` `assets/engine/shaders/render/portable/lightingBody.glsl:L41-L51`

Направленный свет использует `CascadeFilter`, где первые три компоненты задают смещения в текселях. При размере текселя \(T=2r/N\) и \(u=|n\cdot l|\) сдвиг вдоль нормали равен \(0.75T\sqrt{1-u^2}\), а допуск по глубине в мировых единицах равен \(T(0.5+0.5\min(3,\sqrt{1-u^2}/\max(u,0.1)))\). Для сравнения с картой этот допуск делят на \(2\,\mathrm{range}\). `src/engine/renderModule/gameRenderer.h:L103-L112` `src/engine/renderModule/gameRenderer.cpp:L2183-L2186` `assets/engine/shaders/render/lib/cascadedShadow.glsl:L12-L24`

В `migrated.json` первые два каскада используют PCSS с угловым радиусом 0.5°. При радиусе поиска больше одного текселя шейдер ищет блокирующую поверхность по восьми выборкам. Если есть блокеры, он вычисляет полутень по разности глубин и делает 16 сравнений. В остальных случаях применяется PCF 3×3. `assets/engine/renderPipeline/migrated.json:L918-L920` `assets/engine/shaders/render/lib/cascadedShadow.glsl:L45-L78`

!!! abstract "Теория"
    Каскадные карты теней: Engel, «Cascaded Shadow Maps», ShaderX5, 2006; Dimitrov, «Cascaded Shadow Maps», NVIDIA, 2007. PCF: Reeves, Salesin, Cook, «Rendering Antialiased Shadows with Depth Maps», SIGGRAPH 1987. Урок: [c3-shading/shadow-mapping](../../course/c3-shading/shadow-mapping.md).

### 6.5 Кастеры теней

Для каждого drawable проверяется `isCastShadow()`. Если объект уже обрабатывается через VG или GPU-путь, его пропускают. Для направленного света CPU дополнительно проверяет пересечение с объёмом каскада. В варианте со штатным теневым материалом также отбираются отдельные инстансы. `src/engine/renderModule/gameRenderer.cpp:L2174-L2176` `src/engine/renderModule/gameRenderer.cpp:L2290-L2326`

### 6.6 Контактные тени (screen-space shadows)

Стадия `ScreenSpaceShadows` (половинное разрешение) делает 24 шага луча к источнику `LightIndices.x` и сравнивает линейную глубину. `assets/engine/shaders/render/portable/sss.frag.glsl:L40-L50`

```glsl
for(int i=1;i<=24;++i) {
vec3 ray=p+direction*(float(i)/24)*data_UBO.Distance;
vec3 q=projectWorld(ray); if(!inside(q.xy)||q.z<=0) break;
float sd=texture(Depth,q.xy).r; if(sd>=0.999999) continue;
float delta=viewDepth(ray)-viewDepth(worldPosition(q.xy,sd));
if(delta>data_UBO.Bias && delta<data_UBO.Thickness) { visibility=0; break; }
} Color=vec4(vec3(visibility),1);
```

(`assets/engine/shaders/render/portable/sss.frag.glsl:L44-L50`). Параметры `sss.mat`: `Distance = 1.0`, `Thickness = 0.15`, `Bias = 0.02`. Результат (`ScreenShadow.r`) умножается на тень *каждого направленного света* в `assets/engine/shaders/render/portable/lightingBody.glsl:L134`.

### 6.7 Объёмный свет и god rays

**Volumetric light** (`assets/engine/shaders/render/lib/volumetricLight.glsl:L72-L121`) - ray march от камеры до поверхности (но не дальше `MaxDistance`), до 64 шагов, только для направленного света с индексом `LightIndices.x`:

\[ L_{vol} = \rho\,\phi(g,\cos\theta)\,\sum_{k} V(x_k)\,e^{-\rho t_k}\,\Delta t\cdot E_{sun}\,S, \qquad \phi=\frac{1-g^2}{4\pi(1+g^2-2g\cos\theta)^{3/2}}, \]

где \( \rho \) - `Density`, \( g \) - `Anisotropy` (клэмп `[-0.9, 0.9]`), \( V \) - видимость из `shadowFor` (те же каскады), \( t_k \) - расстояние до k-й выборки, \( E_{sun} \) - цвет*интенсивность, \( S \) - `Strength`. Умолчания `volumetricLight.mat`: `MaxDistance=40`, `Density=0.02`, `Anisotropy=0.4`, `Strength=1`, `Samples=24`. Стадия выключена в `migrated.json` (`assets/engine/renderPipeline/migrated.json:L1126`). В базовом варианте позиция выборки \( t_k=(k+0.5)\,d/N \) не джиттерится (нет шума по пикселю или по кадру), поэтому при малом `Samples` возможны полосы вдоль луча. Вариант для кубических теней - `volumetricCube.frag.glsl` (в деталях не читался).

**God rays** - три стадии `godRayMask -> godRayIntegrate -> godRayCompose`, используются в hybrid/lighting-demo пайплайнах, не в `migrated.json` (там одиночный `godRays.mat`, `assets/engine/renderPipeline/migrated.json:L1145-L1147`):

- маска: диск солнца в экранных координатах с поправкой на aspect, умноженный на «небо видно» (`depth == 1`) и прозрачность облаков (`assets_packs/post/shaders/render/portable/godRayMask.frag.glsl:L31-L38`);
- интеграл: до 96 шагов радиального размытия к экранной позиции солнца с геометрическим затуханием `Decay` (`assets_packs/post/shaders/render/portable/godRayIntegrate.frag.glsl:L30-L37`);
- композит: `scene + Tint * Strength * (Rays + Mask)` (`assets_packs/post/shaders/render/portable/godRayCompose.frag.glsl:L17-L18`).

### 6.8 GTAO, SSR, SSGI и сборка

В `migrated.json` окклюзию рассчитывают три стадии GTAO. `GtaoDepth` сохраняет ближайшую глубину из блока 2×2 и UV исходного пикселя. `GtaoRaw` ищет горизонты по обе стороны каждого сечения. `GtaoFilter` восстанавливает полноразмерную `AO` по соседям 3×3 с весами по расстоянию, глубине и нормали. `assets/engine/renderPipeline/migrated.json:L981-L1022` `assets/engine/shaders/render/portable/gtaoDepth.frag.glsl:L8-L18` `assets/engine/shaders/render/portable/gtao.frag.glsl:L52-L74` `assets/engine/shaders/render/portable/gtaoFilter.frag.glsl:L10-L24`

Отдельный шейдер `ssao.frag.glsl` использует до 32 выборок по полусфере с золотым углом. В `ssao.mat` заданы `Radius=0.5`, `Bias=0.025`, `Samples=16`. `assets/engine/shaders/render/portable/ssao.frag.glsl:L38-L49` `assets/engine/materials/render/portable/ssao.mat:L9-L11`

**SSR** (`assets/engine/shaders/render/portable/ssr.frag.glsl:L31-L47`): линейный march 64 шага по `reflect(normalize(p - viewPos), n)` в мировом пространстве; попадание при `0 < delta < Thickness`; `confidence = edgeFade * (1 - i/64) * (1 - roughness)`; выход `rgb = scene * confidence`, `a = confidence`. Иерархического трейса и конус-трассировки нет. `ssr.mat`: `Step=0.15`, `Thickness=0.2`, `Bias=0.03`.

**SSGI** (`assets/engine/shaders/render/portable/ssgi.frag.glsl:L30-L45`): 16 выборок по золотой спирали в экранном радиусе; вес \( \max(n\cdot\omega,0)\,\max(n'\cdot(-\omega),0)/(1+d^2) \), где \( \omega \) - направление на соседнюю точку, \( n' \) - её нормаль, \( d \) - расстояние; выход `rgb`, `a = clamp(sum weights)`. `ssgi.mat`: `Radius=48` px, `Strength=1`.

**Compose** в `migrated.json` - простое сложение: `Color=vec4(Scene + Reflection + Indirect, 1)` (`assets/engine/shaders/render/portable/compose.frag.glsl:L15`). Версия с окружением (`assets_packs/environment/shaders/render/portable/environmentCompose.frag.glsl:L21-L29`) вычитает IBL-вклад по доверию и заменяет его трассированным/экранным: `scene - spec*conf - diff*giW + reflection*weight + indirect*diffuseWeight*giW`, где \( \text{diffuseWeight}=\text{albedo}\,(1-m)/\pi \). Эта версия используется в пайплайнах с окружением и гибридных (E5.9, E5.10).

Важно (вывод из `assets/engine/shaders/render/portable/lightingBody.glsl:L79`, `assets/engine/shaders/render/portable/compose.frag.glsl:L15`): Экранная окклюзия влияет только на ambient и IBL (через `AO.r * Roughness.g`); SSR и SSGI не имеют отдельного множителя AO.

!!! abstract "Теория"
    SSAO: Crytek (Mittring, «Finding Next Gen», SIGGRAPH 2007); hemisphere-версия - Bavoil, Sainz, «Screen Space Ambient Occlusion», NVIDIA 2008. SSR: McGuire, Mara, «Efficient GPU Screen-Space Ray Tracing», JCGT 2014. SSGI/ray marching по глубине - тот же класс методов. Урок: [c3-shading/ssao-ssr-ssgi](../../course/c3-shading/ssao-ssr-ssgi.md).

## 7. Конфигурация

| Ключ | Где | Значение / эффект |
|---|---|---|
| `ShadowType` | стадия `SHADOW` | `directional`, `spot`, `point`, `pointCube` (`src/engine/renderModule/gameRenderer.cpp:L2143-L2144`) |
| `ShadowRange`, `ShadowFilter` | стадия | дальность, доли каскадов, стабилизация, допуски, PCSS |
| `ShadowLightId` / `ShadowFace` | стадия | выбор конкретного источника / грани куба |
| `Execution.GpuShadowViews` | пайплайн | GPU-отсечение кастеров (см. [culling](culling.md)); в `captureShadows` GPU-путь отключается, если материал стадии не `shadow.shader`/`pointShadowCube.shader` (`src/engine/renderModule/gameRenderer.cpp:L2134-L2142`) |
| `LightCulling` | `CameraComponent` | `updateLightsInFrustum` |
| `Scale` текстур | пайплайн | 0.5 для GtaoDepth, GtaoRaw, ScreenShadow, Reflection, Indirect и Bloom. Для AO — 1 |
| uniform-ы `data_UBO*` | `.mat` стадий | параметры эффектов (см. выше) |
| `TemporalJitter` | пайплайн | `true` в `assets/engine/renderPipeline/migrated.json:L3`; включает Halton-джиттер при активной стадии `TAA` |

## 8. Ограничения и типичные ошибки

Линейная глубина из `Roughness.b` участвует в оценке контактных теней и в расчёте радиуса и границ диффузии в паке `material_optics`. `assets/engine/shaders/render/lib/contactVisibility.glsl:L27-L32` `assets_packs/material_optics/shaders/render/optics/diffusion.glsl:L23-L45`

- **Стабилизация** работает по двум осям света. При изменении направления света меняется сам базис, поэтому стабильность сетки при движении камеры не гарантирует стабильность при вращении солнца. `src/engine/renderModule/gameRenderer.cpp:L2203-L2217`
- **Тайлы** имеют разный размер текселя в мировых единицах. Для направленного света смещения задаются в текселях, для spot и point в атласе — в нормализованной глубине. `assets/engine/shaders/render/lib/cascadedShadow.glsl:L20-L24` `assets/engine/shaders/render/portable/lightingBody.glsl:L48-L51`
- **Полный перебор** в базовом пресете растёт линейно с числом источников. В кластерном режиме выгодность зависит от числа ламп в одной ячейке. `assets/engine/shaders/render/portable/lightingBody.glsl:L91-L97`
- **Тени только для первого источника каждого типа**: `captureShadows` берёт первый подходящий `mLights[i].type == lightType` (`src/engine/renderModule/gameRenderer.cpp:L2145-L2152`); многосветовая схема - стадия `LIGHT_ACCUMULATION` с бюджетом (`src/engine/renderModule/gameRenderer.cpp:L1518-L1620`; индекс света задаётся через `mCaptureLightIndex`, `src/engine/renderModule/gameRenderer.cpp:L2145`), отдельный путь.
- **Имена стадий важны**: `Geometry`, `TAA`, `fxaa` обрабатываются особо (`src/engine/renderModule/gameRenderer.cpp:L1047-L1048` для `TAA`, `src/engine/renderModule/gameRenderer.cpp:L1397` для `TAA`/`fxaa` при апскейлере, `src/engine/renderModule/gameRenderer.cpp:L1204` для `Geometry`).
- **AO** (экранная окклюзия и материал) влияет на фоновое освещение (5.3).
- **Контактные тени** учитывают только источник с индексом `LightIndices.x` (`assets/engine/shaders/render/portable/sss.frag.glsl:L40-L42`), но маска затем умножается на каждый направленный.
- **MAX_LIGHTS = 64** применяется при заполнении UBO для ES без SSBO. Для Metal есть исключение. `src/engine/renderModule/gameRenderer.cpp:L2335-L2348`

### 8.1 Подозрения (прочитано в коде, не измерено)

!!! bug "Подозрение"
    **GGX-защита пика гасит D при малой roughness.** В `lighting.frag.glsl` знаменатель `max(3.14159265*denom*denom, 1e-5)` (`assets/engine/shaders/render/portable/lightingBody.glsl:L126-L127`). В пике (`nh = 1`) `denom = alpha2`, и защита срабатывает при \( \pi\,\alpha^4 < 10^{-5} \), то есть при \( \alpha < 0.042 \), roughness примерно меньше `0.2`. Roughness клэмпится снизу `0.04` (5.1), поэтому для диапазона `0.04..0.2` блик получается усечённым и «плоским» вместо узкого яркого пика. Не проверено визуально.

!!! bug "Подозрение"
    **Цветовые цели теневых карт, по-видимому, не читаются.** `shadow.frag.glsl` пишет `Color=vec4(1)` (`assets/engine/shaders/render/portable/shadow.frag.glsl:L10`), а в `migrated.json` текстуры `DirectionalShadowColor` 2048x2048, `SpotShadowColor` 1024x1024, `PointShadowColor` 1536x1024 в формате `RGBA_FLOAT` (16 байт на пиксель) существуют только как цветовые вложения фреймбуферов (`assets/engine/renderPipeline/migrated.json:L91`, `assets/engine/renderPipeline/migrated.json:L123`, `assets/engine/renderPipeline/migrated.json:L155`). Это 64 + 16 + 24 = 104 МиБ видеопамяти; семплирует теневой проход только глубину. Поиск по `assets/` и `assets_packs/` не находит шейдера, читающего `*ShadowColor`.

!!! bug "Подозрение"
    **SSGI не проверяет видимость и использует фиксированный экранный радиус.** Вес выборки - только косинусы нормалей и затухание \( 1/(1+d^2) \); луча или теста глубины между точкой и соседом нет (`assets/engine/shaders/render/portable/ssgi.frag.glsl:L35-L43`), так что свет «просачивается» сквозь преграды. Радиус `Radius = 48` задан в пикселях и не зависит от расстояния до поверхности (`assets/engine/materials/render/portable/ssgi.mat:L9`), поэтому далёкие объекты собирают непропорционально большую мировую область.

!!! bug "Подозрение"
    **God rays исчезают, когда солнце уходит за край кадра.** `sunSource` возвращает `false`, если экранная проекция солнца вне `[0,1]^2` (`assets_packs/post/shaders/render/portable/godRayMask.frag.glsl:L15-L24`, то же в `godRayIntegrate.frag.glsl`), и маска и интеграл обнуляются целиком: лучи пропадают скачком, а не затухают, хотя в реальности они видны и при солнце чуть вне кадра.

!!! bug "Подозрение"
    **MSAA зашит в `1` в Vulkan-пайплайне.** `PipelineMultisampleStateCreateInfo` всегда создаётся с `SampleCountFlagBits::e1` (`src/engine/renderModule/backends/vk/driverVk.cpp:L1412`), хотя в драйвере есть `setMSAA` (`src/engine/renderModule/backends/vk/driverVk.cpp:L2903`). Для deferred это ожидаемо (сглаживание делают TAA/FXAA/апскейлер), но флаг `mMSAA` выглядит неиспользуемым на этой ветке.

## 9. Связанные уроки курса

- [c3-shading/pbr](../../course/c3-shading/pbr.md) - BRDF Cook-Torrance
- [c3-shading/deferred](../../course/c3-shading/deferred.md) - G-buffer и цикл освещения
- [C3.10 Кластерное освещение](../../course/c3-shading/clustered-lighting.md) — построение и чтение масок источников
- [c3-shading/shadow-mapping](../../course/c3-shading/shadow-mapping.md) - каскады, PCF, bias
- [c3-shading/ssao-ssr-ssgi](../../course/c3-shading/ssao-ssr-ssgi.md) - экранные эффекты
- [c3-shading/taa](../../course/c3-shading/taa.md), [c3-shading/hdr-post](../../course/c3-shading/hdr-post.md) - см. [post-processing](post-processing.md)
- Вики: deferred-lighting (`wiki/entities/deferred-lighting.md`), cascaded-shadow-atlas (`wiki/concepts/cascaded-shadow-atlas.md`)
