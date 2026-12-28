---
title: Screen probes, программный SDF-трейс и surface cache
description: Цепочка экранных зондов ScreenProbes, цепочка трассировки (screen, ray query, DDGI, environment, SDF), temporal/spatial/upsample, GIDenoise, загрузка запечённого SDF-атласа и SDF surface cache с отбраковкой теневых границ
verified_at: ebeca4c9
---

# Screen probes, программный SDF-трейс и surface cache

## 1. Назначение и границы

Страница описывает «Lumen-подобный» диффузный GI движка: блок `ScreenProbes` в pipeline JSON, шейдерную цепочку от размещения зондов до полноразмерного временного денойзера (`GIDenoise`), программную трассировку расстояний (SDF), которая работает без аппаратного RT, и SDF surface cache с релайтом карточек. Аппаратная часть (TLAS, hybrid-пресеты, DDGI) - в [gi-raytracing](gi-raytracing.md). Уроки: [screen-probes](../../course/c4-rt-gi/screen-probes.md) и [sdf-tracing](../../course/c4-rt-gi/sdf-tracing.md).

!!! info "Вывод"
    Один и тот же набор стадий (`SPPlace` - `SPTrace` - `SPIntegrate` - `SPProbeTemporal` - `SPSpatial` - `SPUpsample` - `GITemporal`) обслуживает три конфигурации: чистый экранный GI, экранный GI плюс ray query и DDGI и программный вариант с SDF. Различие задаётся только блоком `ScreenProbes` и материалами стадий `SPTrace`. **Поставляется только первая конфигурация**: единственный пайплайн пакета `screen_probes` - `hybrid-sp.json`, а `hybrid-sp-rt` из прежнего черновика в `assets_packs/` больше нет; ray query/DDGI/SDF-звенья остаются кодом рантайма и шейдерами, но не включены ни в одном поставляемом JSON.

## 2. Место в архитектуре

```mermaid
flowchart LR
    G["G-buffer: Depth, Normals, Velocity"] --> HZ["SPHZBInit / SPHZBBuild<br/>пирамида ближайшей глубины"]
    HZ --> PL["SPPlace<br/>1 зонд на тайл 16x16"]
    PL --> TR["SPTrace<br/>screen -> SDF -> environment"]
    TR --> RQ["SPRayQueryTrace<br/>ray query -> DDGI -> env"]
    RQ --> IN["SPIntegrate<br/>E/pi на зонд"]
    TR --> IN
    IN --> PT["SPProbeTemporal"]
    PT --> SP["SPSpatial"]
    SP --> UP["SPUpsample<br/>до полного разрешения"]
    UP --> GT["GITemporal (GIDenoise)"]
    GT --> CM["Indirect -> compose с IBL"]
```

Порядок стадий GI в поставляемом пайплайне `hybrid-sp` (`assets_packs/screen_probes/renderPipeline/rendering/hybrid-sp.json`, список `Stages`, выгружен скриптом): `SPHZBInit`, `SPHZBBuild`, `SPPlace`, `SPTrace`, `SPIntegrate`, `SPProbeTemporal`, `SPSpatial`, `SPUpsample`, `GITemporal`, `SPTemporal` (устаревший вариант, `LegacyTemporalStages`), затем `Compose`. В нём **нет** `DDGIProbeTrace`/`DDGIProbeUpdate` и `SPRayQueryTrace`; стадии `SPRayQueryTrace` и `DDGI*` по-прежнему обслуживаются кодом и шейдерами пакета `raytracing`/`screen_probes`, но к цепочке подключаются только если пайплайн их объявит.

## 3. Основные типы

| Тип / функция | Файл:строки | Роль |
|---|---|---|
| `ScreenProbeSettings` | `src/engine/renderModule/renderGraph/screenProbeSettings.h:L36-L149` | Блок `ScreenProbes` pipeline JSON (serdepp) |
| `ScreenProbeGpuSettings` | `src/engine/renderModule/renderGraph/screenProbeSettings.h:L153-L190` | 256-байтный UBO для шейдеров (`static_assert`) |
| `ScreenProbeChainBit` | `src/engine/renderModule/renderGraph/screenProbeSettings.h:L193-L197` | Биты звеньев цепочки |
| `ResolveScreenProbes` | `src/engine/renderModule/renderGraph/screenProbeStage.cpp:L543-L603` | Проверки и достройка pipeline на этапе загрузки |
| `LoadSdfAtlas` | `src/engine/renderModule/renderGraph/screenProbeStage.cpp:L96-L198` | Валидация запечённого атласа SDF |
| `UpdateSdfTrace` | `src/engine/renderModule/renderGraph/screenProbeStage.cpp:L605-L642` | Покадровые смещения движущихся регионов SDF |
| `ConfigureSdfSurfaceCache` | `src/engine/renderModule/renderGraph/screenProbeStage.cpp:L338-L365` | Подмена `SPTrace` на кэширующий вариант |
| `UpdateSdfCacheLights` | `src/engine/renderModule/renderGraph/screenProbeStage.cpp:L696-L711` | Загрузка до 8 ламп для релайта |
| `TemporalDenoiseSettings` | `src/engine/renderModule/indirectLighting/temporalDenoiseSettings.h:L17-L37` | Параметры `TemporalDenoisers` |
| `UpdateTemporalDenoiseBuffers` | `src/engine/renderModule/indirectLighting/temporalDenoiseStage.cpp:L110-L120` | Флаг `HistoryValid` на эффект |

### Ключевые поля `ScreenProbes`

Умолчания структуры (`src/engine/renderModule/renderGraph/screenProbeSettings.h:L36-L103`): `TileSize` 16, `DirectionsPerProbe` 64, `MaxSteps` 48, `Thickness` 0.25, `MaxHistory` 32, `SpatialRadius` 1, `HzbMaxLevel` 6, `DepthSigma` 0.05, `NormalPower` 8, `ClampSigma` 1.5, `ConfidenceHistory` 4, `UseRayQuery` true, `UseDdgi` false, `DdgiProbeBudget` 0, `RayQueryMaxDistance` 30, `RayQueryConfidence` 0.9. Блок `ScreenProbes` пайплайна `hybrid-sp` переопределяет только `MaxSteps` 64, `Thickness` 0.3, `Intensity` 1, включает `UseHistory` и `UseTemporalV2` (стадии `SPProbeTemporal`, `GITemporal`), задаёт `ProbeTextures` (`SPProbeInfo`, `SPIrradianceRaw`, `SPIrradiance`, `SPProbeHistory`, `SPProbeMeta`, `SPProbeGeometry`) и `AtlasTextures` (`SPRadiance`) (`assets_packs/screen_probes/renderPipeline/rendering/hybrid-sp.json:L6751-L6779`); `UseDdgi`, ray query, SDF и surface cache в нём не включены. `ChainMask` по умолчанию - все четыре звена (`SCREEN`, `RAY_QUERY`, `DDGI`, `ENVIRONMENT`) = 15, пятый бит `SdfTraceActiveBit = 16` включается рантаймом (`src/engine/renderModule/renderGraph/screenProbeStage.cpp:L27`, `src/engine/renderModule/renderGraph/screenProbeStage.cpp:L609`).

## 4. Потоки данных и последовательности вызовов

```mermaid
sequenceDiagram
    participant L as pipeline load
    participant R as ResolveScreenProbes
    participant U as per frame
    participant S as шейдеры
    L->>R: descriptor.ScreenProbes
    R->>R: AddSdfAtlas / ConfigureSdfTrace / ConfigureSurfaceCache
    R->>R: ScaleTextures(ProbeTextures 1/Tile, AtlasTextures Side/Tile)
    R->>R: SelectTemporalStages (V2 или legacy)
    U->>U: UpdateSdfTrace (смещения регионов, бит SdfActive)
    U->>U: UpdateSurfaceCache / UpdateSdfCacheLights
    U->>U: UpdateScrollingDdgi (если DdgiProbeBudget > 0)
    U->>S: UBO ScreenProbeSettings
    S->>S: HZB -> Place -> Trace -> Integrate -> Temporal -> Spatial -> Upsample -> GITemporal
```

### 4.1 Загрузка и проверки

`ResolveScreenProbes` проверяет согласованность настроек: `SdfScene`, `SdfReflections` и `SdfMovingRegions` требуют `SdfAtlas`; зарезервированные имена буферов запрещены; если блок включён, хотя бы одна стадия обязана ссылаться на буфер `ScreenProbeSettings`, и наоборот (`src/engine/renderModule/renderGraph/screenProbeStage.cpp:L543-L586`). Текстуры `ProbeTextures` масштабируются на \(1/\text{TileSize}\), текстуры `AtlasTextures` - на \(\text{Side}/\text{TileSize}\), где \(\text{Side}\) - сторона квадратной сетки направлений, при 64 направлениях она равна 8 (`src/engine/renderModule/renderGraph/screenProbeStage.cpp:L587-L601`); `DirectionSide` ограничен диапазоном 1..16 (`assets_packs/screen_probes/shaders/indirectLighting/screenProbes/screenProbeMath.glsl:L43`). В отчёте сторона принималась «по предположению»; код подтверждает расчёт \(\text{Side}=\sqrt{\text{DirectionsPerProbe}}\) только через `GpuSettings.DirectionSide` (`src/engine/renderModule/renderGraph/screenProbeSettings.h:L155`).

### 4.2 Размещение зондов

`spPlace.comp.glsl`: один зонд на тайл `TileSize^2`. Для тайла пробуются 4 хэшированных кандидата (со сдвигом R2 по номеру кадра, либо фиксированным 0.5 при `StablePlacement`), затем грубый скан с шагом `tile/4`; пиксель принимается, если глубина меньше `SP_SKY_DEPTH`; в `ProbeInfo` пишется смещение внутри тайла и флаг валидности (`assets_packs/screen_probes/shaders/indirectLighting/screenProbes/spPlace.comp.glsl:L9-L40`). Глубина и нормаль зонда позже читаются из G-buffer, а не копируются (`assets_packs/screen_probes/shaders/indirectLighting/screenProbes/spPlace.comp.glsl:L4`).

### 4.3 Направления лучей

Каждый зонд владеет атласом \(S\times S\) направлений. Направление ячейки \((i,j)\):

\[ \mathbf d = \mathrm{normalize}\bigl(T\,x' + B\,y' + \mathbf n\,z\bigr),\quad (x,y,z)=\mathrm{CosineHemisphere}\!\left(\frac{(i,j)+\mathbf u}{S}\right) \]

где \(T,B,\mathbf n\) - базис зонда, \((x',y')\) - \((x,y)\), повёрнутые на кадровый угол, \(\mathbf u\) - R2-джиттер внутри ячейки. Полусфера строится концентрическим отображением Ширли-Чиу квадрата в диск и подъёмом Малли \(z=\sqrt{1-x^2-y^2}\): равновеликие страты квадрата дают равновесные страты косинусного лепестка (`assets_packs/screen_probes/shaders/indirectLighting/screenProbes/screenProbeMath.glsl:L78-L119`). Базис - безветвевой ортобазис Даффа и др. 2017 (`assets_packs/screen_probes/shaders/indirectLighting/screenProbes/screenProbeMath.glsl:L97-L104`). Угол поворота и джиттер декоррелированы по зонду хэшем (`assets_packs/screen_probes/shaders/indirectLighting/screenProbes/screenProbeMath.glsl:L108-L118`); все стадии трассировки получают одну и ту же функцию `spProbeDirection`.

### 4.4 Цепочка трассировки

Каждой выборке атласа присваивается «вид» (`SP_KIND_*`) в альфа-канале, из которого выводятся источник и уверенность (`assets_packs/screen_probes/shaders/indirectLighting/screenProbes/screenProbeMath.glsl:L22-L60`):

| Вид | Значение | Источник |
|---|---|---|
| `SP_KIND_HIT` | 1.0 | экранное попадание, уверенность 1 |
| `SP_KIND_RAY_QUERY` | 0.875 | попадание ray query |
| `SP_KIND_SURFACE_CACHE` | 0.8125 | попадание ray query с чтением карточки |
| `SP_KIND_SDF_CACHE` / `SP_KIND_SDF` | 0.765625 / 0.75 | SDF с карточкой / без |
| `SP_KIND_DDGI(_AFTER_RAY)` | 0.625 / 0.6875 | DDGI на конце луча |
| `SP_KIND_MISS(_AFTER_RAY)` | 0.5 / 0.5625 | окружение |

Звенья по порядку:

1. **Экранный трейс** (`SPTrace`, `traceScreen`). Луч маршируется по пирамиде ближайшей глубины (HZB): пока весь отрезок внутри ячейки находится перед поверхностью, уровень повышается; при возможном пересечении уровень понижается; на уровне 0 проверяется толщина \(\text{linear}(z_{ray})-\text{linear}(z_{surf})\le \text{Thickness}\) и отвергаются собственная плоскость зонда и задние грани (`assets_packs/screen_probes/shaders/indirectLighting/screenProbes/spTraceShared.glsl:L30-L101`). Попадание читает освещённую сцену текущего кадра; при валидной истории подмешивается предыдущий HDR-кадр в точке репроекции (`PreviousSceneWeight`) - дешёвый многократный отскок (`assets_packs/screen_probes/shaders/indirectLighting/screenProbes/spTraceShared.glsl:L122-L135`).
2. **SDF** - только в программной конфигурации и после промаха по экрану (`assets_packs/screen_probes/shaders/indirectLighting/screenProbes/spTraceShared.glsl:L136-L150`), см. раздел 5.
3. **Окружение** при промахе (`assets_packs/screen_probes/shaders/indirectLighting/screenProbes/spTraceShared.glsl:L152-L155`); в пайплайне с ray query стадия `SPRayQueryTrace` (шейдеры `spRayQueryTrace.comp`, пакет `screen_probes`) продолжала бы цепочку для выборок с источником «окружение».
4. **Ray query** (`SPRayQueryTrace`): ближайшее альфа-тестовое попадание в TLAS на дистанции не более `RayQueryMaxDistance`, восстановление поверхности по таблице треугольников и декодирование albedo через `pbrLinearAlbedo`, прямой свет `rtAccumulateDirectLight`, опционально карточка surface cache, плюс DDGI в точке попадания: \(L \mathrel{+}= c\,\rho\,(1-m)\,E_{ddgi}\) (`assets_packs/screen_probes/shaders/indirectLighting/screenProbes/spRayQueryShared.glsl:L72-L117`).
5. **DDGI на конце луча**: если попаданий нет, берётся освещённость зондов в точке `origin + dir*maxDistance` с нормалью, равной направлению луча, а остаток уверенности заполняет окружение: \(L=c\,E+(1-c)\,L_{env}\) (`assets_packs/screen_probes/shaders/indirectLighting/screenProbes/spRayQueryShared.glsl:L142-L157`).

### 4.5 Интегрирование и временные фильтры

`SPIntegrate` усредняет радианс по \(S^2\) ячейкам зонда. Поскольку ячейки - равновесные страты косинусного лепестка, среднее есть монте-карло-оценка \(E/\pi\), как и в DDGI. Уверенность зонда - среднее уверенностей выборок; если хотя бы одна выборка невалидна, зонд обнуляется (`assets_packs/screen_probes/shaders/indirectLighting/screenProbes/spIntegrate.comp.glsl:L2-L36`).

`SPProbeTemporal` (при `UseTemporalV2`) накапливает освещённость на сетке зондов до пространственного фильтра (порядок SVGF: сначала время, затем пространство). Шаги (`assets_packs/screen_probes/shaders/indirectLighting/screenProbes/spProbeTemporal.comp.glsl:L2-L12`, `:L76-L153`): репроекция пикселя зонда по `Velocity` и дельте джиттера; отбраковка по глубине и нормали предыдущего кадра; билинейная выборка четырёх прошлых зондов, каждый обязан лежать в плоскости текущего (`DepthTolerance`) и иметь близкую нормаль; зажим истории в коробку \(\mu\pm\gamma\sigma\) по зондам 3x3 той же поверхности; коэффициент смешивания \(\alpha=1/\text{длина истории}\) с потолком `MaxHistory`; anti-lag: если быстрое среднее яркости вышло из полосы шума длинной истории, длина сбрасывается до `FastHistory` (`assets_packs/screen_probes/shaders/indirectLighting/denoise/temporalCommon.glsl:L57-L75`).

```glsl
// assets_packs/screen_probes/shaders/indirectLighting/denoise/temporalCommon.glsl:L67-L74
float tdAntiLag(float historyLength,float variance,float historyLuma,float fastLuma) {
    float k=Denoise.Clamp.y;
    float fastFrames=max(Denoise.Clamp.z,1.0);
    if(k<=0.0||historyLength<=fastFrames)return historyLength;
    float fastAlpha=1.0/fastFrames;
    // Standard deviation of an EMA with weight a over white noise: sigma * sqrt(a / (2 - a)); 2% relative floor.
    float sigma=sqrt(max(variance,0.0)*fastAlpha/(2.0-fastAlpha))+0.02*abs(historyLuma)+1e-5;
    return abs(fastLuma-historyLuma)>k*sigma?fastFrames:historyLength;
```

`SPSpatial` - билатеральный фильтр радиуса \(\le 3\) по зондам: вес \(e^{-\tfrac12 d^2/r^2}\cdot e^{-|\mathbf n\cdot(\mathbf p'-\mathbf p)|/s}\cdot (\mathbf n\cdot\mathbf n')_+^{\text{NormalPower}}\) (`assets_packs/screen_probes/shaders/indirectLighting/screenProbes/spSpatial.comp.glsl:L20-L50`). `SPUpsample` восстанавливает полное разрешение: билинейно по четырём ближайшим зондам с теми же весами по плоскости и нормали; при нулевом суммарном весе - окрестность 3x3 тайлов; уверенность умножается на \(\mathrm{clamp}(4\sum w,0,1)\), так что на углах и тонких деталях композиция больше опирается на IBL (`assets_packs/screen_probes/shaders/indirectLighting/screenProbes/spUpsample.comp.glsl:L21-L69`).

### 4.6 `GIDenoise` (полноразмерный временной шаг)

`giTemporal.comp.glsl` - общий для GI и (в перспективе) отражений: репроекция по `Velocity` и джиттеру, билинейные 2x2 тапы с проверкой `tdSameSurface`, зажим истории в коробку по 3x3 текущим пикселям с шагом `ClampStride` (в `GIDenoise` это 16 - тайл зонда), \(\alpha=1/\text{length}\), уверенность \(=\text{validity}\cdot\min(1,\text{length}/\text{ConfidenceHistory})\) и защита от NaN/Inf (`tdSanitize`) (`assets_packs/screen_probes/shaders/indirectLighting/denoise/giTemporal.comp.glsl:L1-L14`, `:L37-L114`). Параметры - из записи `TemporalDenoisers` с именем, привязанным через `BufferLinks {"Denoise": <Name>}`; в `hybrid-sp` две записи: `SPProbeDenoise` (`MaxHistory` 8, `ClampSigma` 2, `AntiLagSigma` 2) и `GIDenoise` (`MaxHistory` 32, `ClampSigma` 1.5, `ClampStride` 16, `AntiLagSigma` 0) (`assets_packs/screen_probes/renderPipeline/rendering/hybrid-sp.json:L6780-L6808`). `AntiLagSigma = 0` у `GIDenoise` означает, что `tdAntiLag` возвращает длину истории без изменений (`k <= 0`): на полном разрешении anti-lag **выключен**, он работает только в фильтре зондов `SPProbeDenoise` (`AntiLagSigma` 2.0, `assets_packs/screen_probes/renderPipeline/rendering/hybrid-sp.json:L6795-L6808`).

В поставляемом `hybrid-sp` значение `GIDenoise.MaxHistory` равно 32 (`assets_packs/screen_probes/renderPipeline/rendering/hybrid-sp.json:L6797`); прежнее наблюдение о коммите, поднявшем его до 64 в `hybrid-sp-rt`, потеряло актуальность вместе с самим пайплайном.

Валидность истории по эффекту (`HistoryEffect::GlobalIllumination`) записывается в GPU-структуру покадрово: `valid = frameHistoryValid && history.isValid(effect)` (`src/engine/renderModule/indirectLighting/temporalDenoiseStage.cpp:L110-L120`); смена набора ламп поднимает `LightChange` (`src/engine/renderModule/indirectLighting/temporalDenoiseStage.cpp:L122-L130`). Причины и маски - в [gi-raytracing](gi-raytracing.md).

## 5. Программный SDF-трейс

### 5.1 Офлайн-запекание

Скрипты запекания `utils/assets/cook_scene_sdf.py` и `utils/assets/cook_surface_cache.py`, которые разбирал черновик, **из дерева удалены** (в `utils/assets/` остались `content_packs.py` и `sync_assets.py`; сохранились только кеш `__pycache__`); запекатели есть только в истории git (коммит `6c977892`). Формат атласа (16-битное расстояние, раскладка узлов BVH) поэтому **восстановлен по загрузчику** `LoadSdfAtlas` (раздел 5.2) и по шейдеру-потребителю, а не по спецификации запекателя; карточки surface cache читаются из JSON-ассета (`SurfaceCache.Cards`, не более 16 карточек и 64 КиБ файла; `src/engine/renderModule/renderGraph/screenProbeStage.cpp:L272-L336`); описание алгоритма запекания (знак по чётности пересечений, усечение расстояний, кодирование 16 бит в каналах R/G, индекс материала в B, таблица материалов в последней строке, BVH регионов) здесь не подтверждено кодом и снято.

!!! warning "Не подтверждено"
    Нет автоматического способа получить SDF-атлас или карточки surface cache из репозитория: ни скрипта запекания, ни поставляемого ассета (`SdfAtlas` в JSON пайплайнов `assets/` и `assets_packs/` не встречается). Всё, что ниже в разделах 5.2-5.6, описывает код загрузки и шейдеры, а не проверенный сквозной сценарий.

### 5.2 Загрузка и проверка

`LoadSdfAtlas` принимает только текстуру RGBA8 без мипов (`texType = TEXTURE_2D`, не float), не более 8 МиБ JSON и 2 МиБ данных вокселей (этот бюджет ограничивает число регионов: сетка 64^3 занимает 1 МиБ RGBA8, то есть помещается не более двух таких регионов); ширина должна быть \(R^2\) с \(R\in[16,64]\); в мультирегиональной форме заголовок содержит маркер `S`,`D`,`F` и число регионов 1..8; проверяются конечность начала и шага (0.0001..128), допустимость таблицы материалов, байты материала (< 32) и A = 255, а затем структура BVH: границы, листья, потомки, достижимость всех узлов (`src/engine/renderModule/renderGraph/screenProbeStage.cpp:L96-L198`). `AddSdfAtlas` требует линейный пайплайн без графа, при `UseRayQuery = false` и `UseDdgi = false`, добавляет текстуру `SPSdfAtlas` и проверяет движущиеся регионы (`src/engine/renderModule/renderGraph/screenProbeStage.cpp:L200-L224`).

!!! info "Вывод"
    Программный SDF и аппаратный RT взаимоисключающи в одном кадре: `SdfAtlas` запрещает `UseRayQuery` и `UseDdgi`, а `SPRayQueryTrace` в `hybrid-sp` отсутствует. Это упрощает пайплайн, но SDF-вариант не получает DDGI.

### 5.3 Марш

Сферическая трассировка по атласу: максимум 96 шагов, дальность 128 (`assets_packs/screen_probes/shaders/indirectLighting/screenProbes/spSdfMarch.glsl:L7-L8`). Шаг

\[ s = \max(d - 0.867,\ 0.125) \]

в вокселях, где \(d\) - расстояние ближайшего вокселя, \(0.867\approx\sqrt3/2\) - радиус описанной сферы вокселя (точка внутри вокселя удалена от его центра не более чем на \(\sqrt3/2\)), с учётом ошибки квантования; у поверхности (\(d-0.867\le 0.125\)) выборка переключается на трилинейную, а попадание фиксируется при интерполированном \(d\le 0.2\) (`assets_packs/screen_probes/shaders/indirectLighting/screenProbes/spSdfMarch.glsl:L69-L77`). Начало луча смещается по нормали на \(0.65\) вокселя (`assets_packs/screen_probes/shaders/indirectLighting/screenProbes/spSdfMarch.glsl:L142`). Для многорегиональной сцены обход идёт по BVH с малым стеком, для движущихся регионов границы BVH обходятся: каждый бокс клипуется по текущему положению (`assets_packs/screen_probes/shaders/indirectLighting/screenProbes/spSdfMarch.glsl:L145-L154`). Нормаль попадания - градиент SDF по шести трилинейным выборкам с шагом 0.5 вокселя (`assets_packs/screen_probes/shaders/indirectLighting/screenProbes/spSdfMarch.glsl:L228-L235`). Дальность луча `spTraceSdfHit` равна `min(maxRange, 128)` (`SP_SDF_MAX_RANGE`, `:L202-L204`), поэтому дальняя теневая трасса направленного света (длина 10000 в релайте) обрезается до 128. Без кэша попадание освещается только эмиссией плюс окружением, умноженным на albedo (`spTraceSdf`, `assets_packs/screen_probes/shaders/indirectLighting/screenProbes/spSdfMarch.glsl:L242-L255`) - прямого света нет.

### 5.4 Движущиеся регионы

`UpdateSdfTrace` для каждого региона из `SdfMovingRegions` ищет единственный активный объект по имени, проверяет `ModelRenderer` и совпадение пути модели, затем сравнивает матрицу 3x3 с запечённой `BakeWorld`: допускается только перенос (допуск \(10^{-5}\)); смещение пишется в `SdfRegionOffsets[region]`, а `w = -1` отключает регион (`src/engine/renderModule/renderGraph/screenProbeStage.cpp:L605-L642`). Изменение смещений возвращается как `moved` и сбрасывает релайт surface cache.

### 5.5 Surface cache карточек

Идея: при SDF-попадании дорогой расчёт прямого света с теневым SDF-трейсом заменяется чтением из 8x8-текстурной «карточки» (прямоугольник поверхности), заранее освещённой в отдельном проходе.

- **Карточки** до 16 штук, описываются JSON-файлом карточек (`SurfaceCache.Cards`; ранее собирался удалённым скриптом); для каждой хранятся albedo, emissive, шероховатость и толщина (GPU-структура `SurfaceCard` - `assets_packs/screen_probes/shaders/indirectLighting/screenProbes/spSurfaceCards.glsl:L1-L20`, тайл `SP_SURFACE_TILE = 8`).
- **Релайт** `spSdfSurfaceRelight.comp.glsl`: один workgroup 8x8 на карточку; каждый поток освещает свой текстель `rtAccumulateDiffuseLight`, причём видимость лампы определяется SDF-трассировкой `spTraceSdfHit` (`assets_packs/screen_probes/shaders/indirectLighting/screenProbes/spSdfSurfaceLighting.glsl:L9-L12`), а не лучами RT. Лампы - до 8 (`SdfCacheMaxLights`, `src/engine/renderModule/renderGraph/screenProbeStage.cpp:L26`).
- **Чтение** `spTraceCachedSdf`: точка попадания смещается к нулевому уровню градиента \(\mathbf p' = \mathbf p - \nabla d\cdot d/|\nabla d|^2\), если коррекция не превышает 0.5 вокселя; затем карточка ищется перебором по совпадению albedo (допуск 0.003), emissive (0.01), расстоянию до плоскости (допуск карточки) и \(\mathbf n\cdot\mathbf n_{card}\ge 0.999\) (`assets_packs/screen_probes/shaders/indirectLighting/screenProbes/spSdfCacheSample.glsl:L4-L23`, `assets_packs/screen_probes/shaders/indirectLighting/screenProbes/spSdfCacheSample.glsl:L25-L48`). Нет совпадения - `rtAccumulateDiffuseLight` на лету (`assets_packs/screen_probes/shaders/indirectLighting/screenProbes/spSdfCacheSample.glsl:L43`).
- **Подмена трассировки**: `ConfigureSdfSurfaceCache` вставляет стадию релайта перед `SPTrace` и заменяет её материал на `spSdfCachedTrace.mat`; требует, чтобы `SPTrace` был стандартным SDF-вариантом (`src/engine/renderModule/renderGraph/screenProbeStage.cpp:L338-L365`).

Фрагмент отбраковки теневых границ (коммит `2a06d0f`, «Reject cached SDF lighting across shadow edges»):

```glsl
// assets_packs/screen_probes/shaders/indirectLighting/screenProbes/spSdfSurfaceRelight.comp.glsl:L34-L39
    bool continuous=visibleShadowLights==visibilityAt(local+ivec2(1,0))
        &&visibleShadowLights==visibilityAt(local+ivec2(-1,0))
        &&visibleShadowLights==visibilityAt(local+ivec2(0,1))
        &&visibleShadowLights==visibilityAt(local+ivec2(0,-1));
    // An interpolated footprint touching a shadow edge uses per-hit lighting.
    if(inBounds)imageStore(SurfaceRadiance,texel,vec4(clamp(radiance,vec3(0.0),vec3(65504.0)),continuous?1.0:0.0));
```

`rtAccumulateDiffuseLight` возвращает радианс и через выходной параметр — маску видимых теневых источников с индексами меньше 32. Если у одного из четырёх соседей маска отличается, альфа = 0. Такой текстель пропускается, и освещение рассчитывается в точке попадания. `assets_packs/shading_shared/shaders/raytracing/rtLighting.glsl:L29-L40` `assets_packs/screen_probes/shaders/indirectLighting/screenProbes/spSdfCacheSample.glsl:L18`

### 5.6 Глоссические отражения по SDF

`glossySdfReflection.frag.glsl` повторяет логику RT-версии: 4 GGX-луча через `spTraceSdf`, заполнение IBL, пропуск при высокой уверенности SSR (`assets_packs/screen_probes/shaders/render/portable/glossySdfReflection.frag.glsl:L52-L106`). Ветка включается флагом `SdfReflections`, а при другой сцене (путь не равен `SdfScene`) используется исходный контракт SSR (`assets_packs/screen_probes/shaders/render/portable/glossySdfReflection.frag.glsl:L71-L75`).

## 6. Жизненный цикл ключевых объектов

- `SPSdfAtlas` создаётся при загрузке pipeline и не меняется; `SurfaceCacheSettings`-UBO создаётся неактивным и включается только когда путь текущей сцены совпадает с `SurfaceCache.Scene` (`src/engine/renderModule/renderGraph/screenProbeStage.cpp:L644-L668`, `src/engine/renderModule/renderGraph/screenProbeStage.cpp:L670-L694`).
- Релайт карточек помечается невыполненным (`mExecuted = false`) при смене сцены или `history.sceneMoved()`, иначе выполняется единожды (`src/engine/renderModule/renderGraph/screenProbeStage.cpp:L683-L691`).
- `UpdateSdfCacheLights` пересоздаёт буфер ламп только когда массив ламп изменился побайтово (`src/engine/renderModule/renderGraph/screenProbeStage.cpp:L696-L711`).

## 7. Конфигурация

Ключи блока `ScreenProbes` (полный список - `src/engine/renderModule/renderGraph/screenProbeSettings.h:L105-L148`): `Enabled`, `TileSize`, `DirectionsPerProbe`, `MaxSteps`, `Thickness`, `Intensity`, `UseHistory`, `DebugMode` (`OFF`, `PROBES`, `HIT_MISS`, `CONFIDENCE`, `RAW`, `FILTERED`, `SOURCE`), `MissConfidence`, `PreviousSceneWeight`, `MaxHistory`, `SpatialRadius`, `HzbMaxLevel`, `DepthSigma`, `NormalPower`, `ClampSigma`, `ConfidenceHistory`, `UseRayQuery`, `UseDdgi`, `DdgiProbeBudget`, `DdgiStage`, `SdfAtlas`, `SdfScene`, `SdfReflections`, `SdfMovingRegions[]` (`Region`, `Object`, `Model`, `BakeWorld` из 12 чисел), `SurfaceCache`, `ReflectionSurfaceCache`, `ChainMask`, `ProbeTextures`, `AtlasTextures`, `UseTemporalV2`, `StableTemporalPlacement`, `TemporalV2Stages`, `LegacyTemporalStages`.

Скрипты запекания (`cook_scene_sdf.py`, `cook_surface_cache.py`) в репозитории отсутствуют, см. 5.1.

## 8. Ограничения и типичные ошибки

- В `assets/` и `assets_packs/` нет ни одного pipeline с `SdfAtlas`, а прежние тестовые `gi4-test-*.json` в дереве отсутствуют; путь SDF/surface cache представлен только кодом (`LoadSdfAtlas`, `UpdateSdfTrace`, шейдеры `spSdf*.glsl` пакета `screen_probes`) и нигде не включён в поставке.
- SDF-карточки сопоставляются перебором до 16 штук на каждое попадание; допуски по albedo жёсткие (0.003), поэтому материал карточки обязан точно совпадать с запечённым материалом SDF (`assets_packs/screen_probes/shaders/indirectLighting/screenProbes/spSdfCacheSample.glsl:L7-L8`).
- Поддерживаются только переносы регионов: поворот или масштаб отключает регион (`src/engine/renderModule/renderGraph/screenProbeStage.cpp:L621-L634`).
- Разрешение SDF-сетки 16..64 вокселей на регион и дальность 128: на больших сценах нужен BVH регионов.
- SDF-GI не даёт directional-эффектов глоссических карточек RT-варианта ([gi-raytracing](gi-raytracing.md), раздел 5.3).

!!! info "Вывод"
    Прежнее открытое место закрыто: `spTraceSdf` передаёт в `spTraceSdfHit` дальнюю плоскость камеры `engine_Frame.CameraParams.y` (`assets_packs/screen_probes/shaders/indirectLighting/screenProbes/spSdfMarch.glsl:L245`), а `spTraceSdfHit` берёт `min(maxRange, SP_SDF_MAX_RANGE)` (`:L202-L204`), то есть фактическая дальность - 128 единиц, меньшая из двух.

!!! bug "Подозрение"
    Размер текстур зондов получается умножением размера экрана на `Scale = 1 / TileSize` и приведением к целому (`ScaleTextures`, `src/engine/renderModule/renderGraph/screenProbeStage.cpp:L595-L596` `src/engine/renderModule/gameRenderer.cpp:L3748-L3752`): при высоте 1080 и тайле 16 выходит 67 строк вместо 68 тайлов. Если хвостовой неполный тайл остаётся без зонда, нижние пиксели берут чужие зонды при `SPUpsample`. Сообщено автором урока, мной по шейдеру не проверено.

!!! bug "Подозрение"
    `spSdfAmbient` умножает окружение на albedo без проверки видимости неба (`assets_packs/screen_probes/shaders/indirectLighting/screenProbes/spSdfMarch.glsl:L237-L240`): внутренние помещения получают столько же «небесного» света, как и открытые поверхности.

!!! bug "Подозрение"
    Сферическая трасса ограничена 96 шагами (`SP_SDF_MAX_STEPS`, `:L4`), а минимальный шаг в 0.125 вокселя замедляет скольжение вдоль поверхности: при углах падения порядка 6 градусов и меньше луч может исчерпать шаги, не дойдя до пересечения, и считаться промахом. Оценка по формуле марша, не измерение.

## 9. Связанные уроки курса

- [Экранные зонды](../../course/c4-rt-gi/screen-probes.md)
- [SDF-трассировка](../../course/c4-rt-gi/sdf-tracing.md)
- [DDGI](../../course/c4-rt-gi/ddgi.md)
- [Шумоподавление RT-эффектов](../../course/c4-rt-gi/rt-effects-denoise.md)
- [SSAO, SSR, SSGI](../../course/c3-shading/ssao-ssr-ssgi.md)
