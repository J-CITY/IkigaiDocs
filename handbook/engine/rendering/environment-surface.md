---
title: Поверхность мира - ландшафт, растительность, вода, ветер, мех
description: surfaceModule - heightfield-ландшафт, слои и coverage-карта, расстановка растительности, плоскость воды, vertex-деформация ветром, оболочки меха и поверхностная погода
verified_at: 3d53a5a6
---

# Поверхность мира: ландшафт, растительность, вода, ветер, мех

## 1. Назначение и границы

`surfaceModule` - это **не** кэш поверхности и не BRDF-модуль (название вводит в заблуждение, ср. SDF surface cache (`wiki/concepts/sdf-surface-cache.md`)). Это процедурная генерация мира: heightfield-ландшафт (`SurfaceComponent`), расстановка растительности (`FoliageComponent`), редактируемый воксельный мир (`ChunkModelRenderer`). Модуль после рефакторинга («Separate surface generation from rendering and task dispatch») **чистый**: генерация геометрии, шум, coverage, расстановка и данные вокселей остаются в `src/engine/surfaceModule/`, а всё, что знает про рендер и задачи (`Terrain` - кэш моделей, `BackgroundJob`, `buildSurfaceMaterial`, `FrameState`, `VoxelWorld`), переехало в `src/engine/coreModule/ecs/surface/`. Реакцию поверхностей на ветер, дождь и снег обеспечивают шейдеры библиотеки `lib/deformation.glsl` и `lib/surfaceWeather.glsl`, питаемые данными из [environmentModule](environment.md). Страница описывает ландшафт, воду, растительность, ветер и мех; воксели упомянуты кратко, редактор кисточек и сериализация правок - вне рамок.

## 2. Место в архитектуре

```mermaid
flowchart TD
    SC["SurfaceComponent<br/>Settings + Terrain"] --> SS["SurfaceSystem::append"]
    FC["FoliageComponent<br/>species -> scatter()"] --> SS
    CM["ChunkModelRenderer<br/>VoxelWorld"] --> SS
    SS --> RC["RenderChunk (дроу-листы)"]
    SC --> GEN["surfaceModule/surfaceGenerator<br/>height, buildTile, buildWater"]
    SC --> COV["surfaceCoverage<br/>buildCoverageMap"]
    COV --> MAT["ecs/surface/surfaceMaterial<br/>vegetation.shader"]
    ENV["EnvironmentComponent<br/>Wind, WeatherState, SurfaceWeather"] --> SH["deformation.glsl / surfaceWeather.glsl"]
    VI["VegetationInteractorComponent"] --> SH
    RC --> SH
```

Каждый кадр `SurfaceSystem::beginFrame` обнуляет бюджеты сборки/загрузки и опрашивает фоновые обновления (`src/engine/coreModule/ecs/systems/surfaceSystem.cpp:L118-L150`), а `append` для каждого видимого тайла выбирает LOD и запрашивает модель у `Terrain` (`src/engine/coreModule/ecs/systems/surfaceSystem.cpp:L151-L183`).

## 3. Основные типы

| Тип / функция | Файл:строки | Роль |
|---|---|---|
| `NoiseSettings`, `Layer`, `BlendSettings`, `WaterSettings`, `Settings` | `src/engine/surfaceModule/surfaceSettings.h:L11-L122` | Параметры шума, слоёв материалов, смешивания, воды, сетки тайлов, LOD, бюджетов |
| `VoxelSettings`, `Block` | `src/engine/surfaceModule/surfaceSettings.h:L152-L185` | Воксельный мир (Air, Ground, Rock, Sand, Snow, Water) |
| `height(Settings, x, z)` | `src/engine/surfaceModule/surfaceGenerator.cpp:L70-L108` | FBM-шум + кисти правок |
| `buildTile` | `src/engine/surfaceModule/surfaceGenerator.cpp:L185-L244` | Сетка тайла на заданном LOD + юбки |
| `buildWater` | `src/engine/surfaceModule/surfaceGenerator.cpp:L245-L262` | Плоский квад воды на тайл |
| `project`, `sample` | `src/engine/surfaceModule/surfaceGenerator.cpp:L135-L184` | Точное положение/нормаль на треугольнике LOD, слой, затопленность, coverage |
| `buildCoverageMap`, `coverage` | `src/engine/surfaceModule/surfaceCoverage.cpp:L77-L117` | RGBA8-карта весов слоёв и плотности растительности |
| `validateSurfaceMaterials`, `buildSurfaceMaterial` | `src/engine/coreModule/ecs/surface/surfaceMaterial.cpp:L10-L70` | Проверка и сборка смешанного материала (в `coreModule/ecs/surface`) |
| `Terrain` | `src/engine/coreModule/ecs/surface/surfaceRuntime.h:L21-L48` | Кэш моделей тайлов, очередь фоновых сборок, бюджет загрузки (теперь в `coreModule/ecs/surface`) |
| `BackgroundJob`, `prepareSurface` | `src/engine/coreModule/ecs/surface/surfaceJob.h:L8-L23`, `src/engine/coreModule/ecs/surface/surfaceRuntime.cpp:L99-L127` | Фоновая сборка через `TaskSystem`, подготовка coverage и тайлов для обновления |
| `checkBuildCancellation` | `src/engine/surfaceModule/surfaceCancellation.h:L5-L12` | Кооперативная отмена сборки (генератор больше не знает о задачах) |
| `VoxelData` | `src/engine/surfaceModule/voxelData.h:L7-L20` | Чистое хранилище правок вокселей; `VoxelWorld` (кэш моделей) - в `src/engine/coreModule/ecs/surface/surfaceRuntime.h:L60-L75` |
| `scatter` | `src/engine/surfaceModule/foliage.cpp:L57-L145` | Детерминированная расстановка видов |
| `DeformationDescriptor` | `src/engine/renderModule/materials/deformationDescriptor.h:L10-L30` | Режим деформации материала: None, Grass, Foliage, Fur |
| `deformWorld`, `furShell` | `assets/engine/shaders/render/lib/deformation.glsl:L20-L53` | Вершинный изгиб ветром и интеракторами, оболочки меха |
| `surfaceWeather`, `surfaceCoverage` | `assets/engine/shaders/render/lib/surfaceWeather.glsl:L16-L67` | Мокрота, снег, отбрасывание фрагментов травы/меха |

## 4. Потоки данных и последовательности вызовов

```mermaid
sequenceDiagram
    participant SS as SurfaceSystem::append
    participant T as Terrain::model
    participant J as BackgroundJob
    participant G as buildTile
    participant R as RenderChunk
    SS->>SS: heightBounds, visible(tile) по ViewDistance и frustum
    SS->>SS: сортировка тайлов по расстоянию, selectLod
    SS->>T: model(x, z, lod, budget)
    alt модель в кэше
        T-->>SS: ModelInterface
    else BackgroundUpdates
        T->>J: BackgroundJob(buildTile) если pending < PendingBuilds
        J->>G: buildTile(settings, x, z, lod, cancellation)
        T-->>SS: готовая модель или ближайший доступный LOD
    end
    SS->>T: water(x, z, budget)
    SS->>R: emit(model, materials, previous matrix)
```

Источник: `src/engine/coreModule/ecs/systems/surfaceSystem.cpp:L151-L183`, `src/engine/coreModule/ecs/surface/surfaceRuntime.cpp:L146-L191`.

### 4.1 Heightfield

Высота - сумма \(N\) октав value-noise со степенным затуханием:

\[ h(x,z) = h_0 + A\,\frac{\sum_{i=0}^{N-1} g^i\,\bigl[(1-r)\,v_i + r\,(1-2|v_i|)\bigr]}{\sum_{i=0}^{N-1} g^i} \]

где \(h_0\) - `BaseHeight`, \(A\) - `Amplitude`, \(g\) - `Persistence`, \(r\) - `Ridge`, \(v_i\in[-1,1]\) - value-noise октавы \(i\) (координаты умножаются на `Lacunarity` на каждой октаве). Value-noise берёт целочисленные углы ячейки, хэширует и интерполирует smoothstep'ом; `Warp` смещает вход вторым шумом; `TerraceHeight` ступенчато квантует результат (`src/engine/surfaceModule/surfaceGenerator.cpp:L20-L29`, `:L70-L93`).

```cpp
// src/engine/surfaceModule/surfaceGenerator.cpp:L80-L87
for (unsigned octave = 0; octave < settings.Octaves; ++octave) {
	const float value = noise(x, z, hash(settings.Seed + octave));
	sum += std::lerp(value, 1 - 2 * std::abs(value), settings.Ridge) * weight;
	totalWeight += weight;
	weight *= settings.Persistence;
	x *= settings.Lacunarity;
	z *= settings.Lacunarity;
}
```

Нормаль считается центральными разностями \(n = \mathrm{norm}(h_{x-\delta}-h_{x+\delta},\,2\delta,\,h_{z-\delta}-h_{z+\delta})\), \(\delta = \text{TileSize}/\text{Resolution}\) (`src/engine/surfaceModule/surfaceGenerator.cpp:L30-L34`). Правки кистей `AddHeight` и `FlattenHeight` запекаются прямо в `height()` (`surfaceGenerator.cpp:L94-L108`), поэтому нормали и coverage автоматически видят правки.

### 4.2 Тайлы, LOD, юбки

Поверхность - сетка `TilesX x TilesZ` тайлов размера `TileSize`; на LOD \(k\) разрешение тайла `Resolution >> k` (`surfaceGenerator.cpp:L185-L204`). Номер LOD - `upper_bound` по возрастающему списку `LodDistances` (`src/engine/surfaceModule/surfaceSettings.cpp:L52-L54`; валидатор строго возрастающих положительных значений - `src/engine/surfaceModule/surfaceSettings.cpp:L45-L51`). Трещины между соседними тайлами с разными LOD прячутся вертикальными **юбками** глубины `SkirtDepth`, пристыкованными к краям (`surfaceGenerator.cpp:L208-L240`). Модель тайла кэшируется по ключу \((x,z,\text{lod})\) с лимитом `CacheMegabytes`; при нехватке бюджета или не готовой фоновой сборке возвращается ближайший уже загруженный LOD (`src/engine/coreModule/ecs/surface/surfaceRuntime.cpp:L146-L191`; запасной LOD ищется перебором `LodDistances.size()+1` вариантов, `src/engine/coreModule/ecs/surface/surfaceRuntime.cpp:L171-L176`).

### 4.3 Материалы слоёв и coverage

Два режима, переключаемые `Blend.Enabled`:

- **Классификация по треугольнику** (по умолчанию): каждый треугольник получает слой по высоте и уклону центра; побеждает последний подходящий слой, слой 0 - базовый (`surfaceGenerator.cpp:L35-L44`, `:L58-L68`). Резкие границы, по одному `MeshPart` на слой.
- **Coverage-смешивание**: одна часть меша, веса до 4 слоёв хранятся в RGBA8-карте `MapResolution`^2. Вес слоя \(i\) - произведение окон по высоте и уклону: \(w_i=\mathrm{range}(h; h_{min},h_{max},\Delta_h)\cdot\mathrm{range}(s; s_{min},s_{max},\Delta_s)\), где \(\mathrm{range}=\mathrm{smooth}(\text{low}-\Delta,\text{low},v)\,(1-\mathrm{smooth}(\text{high},\text{high}+\Delta,v))\), а высота получает добавку граничного шума (`BoundaryNoise`, `NoiseFrequency`) (`src/engine/surfaceModule/surfaceCoverage.cpp:L9-L48`). Новый слой вытесняет предыдущие: веса домножаются на \(1-w_i\) (`:L43-L46`); кисти `PaintLayer` и `FoliageDensity` применяются поверх (`:L49-L66`). В кодировании хранятся **условные** веса `W_i / cumulative` для каналов R,G,B, а альфа - плотность растительности (`:L67-L74`).

!!! warning "Не подтверждено"
    `coverage()` (CPU-запрос для `sample`) не читает карту, а заново считает `gridPoint` в четырёх узлах и билинейно интерполирует (`surfaceCoverage.cpp:L90-L117`). Что именно уходит в GPU-текстуру и как это сводится в `buildSurfaceMaterial` (`src/engine/coreModule/ecs/surface/surfaceMaterial.cpp:L38-L70`), дальше строки 70 не читалось.

Смешанный материал собирается из материалов-источников слоёв (`/shaders/render/portable/vegetation.shader`, `IsDeferred = true`); источник обязан быть непрозрачным PBR без деформации и не более чем с одним слоем, иначе `std::invalid_argument` (`src/engine/coreModule/ecs/surface/surfaceMaterial.cpp:L10-L37`, `src/engine/coreModule/ecs/surface/surfaceMaterial.cpp:L53-L57`). Шейдер потребляет их через слоёвый PBR (`gbufferLayered`, высотное смешивание).

### 4.4 Растительность

`scatter(surface, species)` строит jittered-сетку со шагом \(\Delta=1/\sqrt{\rho}\) (\(\rho\) - `Density`, экземпляров на единицу площади): ячейка \((x,z)\) получает точку со смещением \(0.1+0.8\,u\) от угла внутри ячейки, где \(u\) - хэш-случайное число (`src/engine/surfaceModule/foliage.cpp:L77-L90`). Кандидат отбрасывается по границам поверхности, высоте, уклону, затопленности (`AllowUnderwater`), слою и по вероятности `Σ weights * FoliageDensity` (`foliage.cpp:L91-L109`). Лимит кандидатов 500 000 (`foliage.cpp:L80-L82`) - защита от Density, при котором сетка огромна.

Чтобы выбор был **детерминирован и не зависел от порядка**, каждому выжившему назначается `Rank = hash(seed)`; в `priority_queue` (max-heap по рангу) остаются `MaxInstances` с наименьшими рангами (`foliage.cpp:L83-L84`, `:L118-L126`). Затем для каждого экземпляра высота корня проецируется на **настоящий треугольник каждого LOD** (`project`), чтобы растение не «висело» или не тонуло при смене LOD ландшафта (`foliage.cpp:L134-L141`). Итог сортируется по тайлу и рангу для инстансинга по тайлам (`:L142-L143`).

### 4.5 Вода

Шейдера воды в `surfaceModule` нет. `buildWater` строит плоский квад на тайл на высоте `Water.Level` с нормалью вверх (`surfaceGenerator.cpp:L245-L262`); материал `assets_packs/surface/materials/surface/water.mat` - обычный PBR с `AlphaMode: Blend`, `DepthWriting: false`, шероховатостью 0.16 и шейдером `vegetation.shader`. Нет волн, рефракции, пены и собственных отражений; вода получает отражения от общего конвейера (SSR/RT/IBL).

!!! info "Вывод"
    «Вода» здесь - плоскость с полупрозрачным материалом, а `Submerged` - просто сравнение высоты с `Level` (`surfaceGenerator.cpp:L172`), используемое для фильтрации растительности.

### 4.6 Ветер, интеракторы и мех (вершинная сторона)

Шейдерный блок `SurfaceState` (binding 41) несёт режим, жёсткость, максимальный изгиб, силу ветра, высоту, флаттер, параметры меха и pivot (`assets/engine/shaders/render/lib/deformation.glsl:L4-L9`). Изгиб в `deformWorld` (`:L24-L53`):

\[ \mathbf b = \mathbf w\,k_w\,\bigl(1+G\sin(1.7t+\varphi)\bigr)\bigl(0.45+0.55\sin(t+\varphi)\bigr) + \mathbf f + \sum_i \hat{\mathbf d}_i\,(1-\mathrm{smoothstep}(0,R_i,d_i))\,s_i \]

где \(\mathbf w\) - ветер из `engine_Environment.Wind` (xz), \(k_w\) - `WindStrength` материала, \(G\) - сила порыва, \(t\) - время (для предыдущего кадра сдвигается на \(\Delta t\) - нужно для motion vector), \(\varphi=\langle \text{root}_{xz},(0.13,0.17)\rangle\) - фаза по положению корня, \(\mathbf f\) - флаттер (для Foliage), \(d_i\) - расстояние до отрезка интерактора \(i\), \(R_i\) и \(s_i\) - его радиус и сила. Затем \(\mathbf b\) умножается на \((1-\text{stiffness})\,\text{weight}^2\) и обрезается по `MaxBend`; направление корень-вершина поворачивается с **сохранением длины** (`:L43-L52`). Вес — нормированная высота над корнем (`deformationWeight`, `:L54-L56`), поэтому основание неподвижно.

```glsl
// assets/engine/shaders/render/lib/deformation.glsl:L43-L52
float flexibility=1-engine_Surface.Parameters.y;
float maximum=engine_Surface.Parameters.z;
bend*=flexibility*weight*weight;
float magnitude=length(bend);
if(magnitude>maximum) bend*=maximum/max(magnitude,1e-6);
vec3 offset=world-root;
float radius=length(offset);
if(radius<1e-5) return world;
// Rotate the root-to-tip direction and preserve its length.
return root+deformationSafeUnit(offset+bend,offset/radius)*radius;
```

Интеракторы (`VegetationInteractorComponent`: `Radius` 0.5, `Height` 1.8, `Strength` 1, `RecoverySeconds` 0.5 по умолчанию, `src/engine/coreModule/ecs/components/vegetationInteractorComponent.h:L9-L14`) упакованы `updateEnvironment` в UBO `engine_Interactions` до `InteractionSamples` отрезков (ближайшие к камере - первыми), с парой текущих/предыдущих сэмплов (`src/engine/renderModule/environmentRenderer.cpp:L113-L146`). Владелец отрезка пропускается в шейдере (`assets/engine/shaders/render/lib/deformation.glsl:L33`).

**Мех - оболочки (shell fur).** Режим `Fur` рисует `FurShells` инстансов одного меша; `furShell()` даёт нормированный индекс оболочки из `gl_InstanceIndex`, `deformLocal` смещает вершину вдоль нормали на `shell * FurLength` (`assets/engine/shaders/render/lib/deformation.glsl:L20-L23`). Число оболочек падает с расстоянием: делится на 4 дальше 40 единиц и на 2 дальше 15, не больше `FurShellLimit` качества (`src/engine/renderModule/gameRenderer.cpp:L516-L527`). Во фрагментном шейдере прядь отбрасывается шумом: `strand > Fur.z*(1 - shell*0.75)` (`assets/engine/shaders/render/lib/surfaceWeather.glsl:L26-L29`), цвет затемняется к корню `mix(.45,1,shell)` (`:L66`).

### 4.7 Поверхностная погода (фрагментная сторона)

`SurfaceWeatherRuntime` держит сетку 16x16 вокруг камеры; ячейка хранит высоту первого попадания луча осадков сверху, мокроту, снег и флаг «известно» (`src/engine/environmentModule/surfaceWeather.h:L5-L12`). Каждый кадр делается не более `SurfaceWeatherQueryBudget` трассировок по кругу (`surfaceWeather.cpp:L52-L71`); при смещении сетки на целые ячейки накопленные значения переносятся (`:L26-L39`); при смене направления осадков (ветер) флаги «известно» сбрасываются (`:L40-L46`). Затем влажность и снег интегрируются по тем же формулам, что и глобальные (`:L72-L80`). Луч наклонён ветром: проекция смещения по высоте `wind*response/speed`, `response` = 0.5 для дождя и 0.9 для снега (`:L17-L19`).

В шейдере `surfaceWeatherAmount` билинейно смешивает 4 ячейки, умножает на *консервативную* экспозицию - минимум по четырём (граница укрытия закрывается, а не размывается) - и плавно возвращается к глобальным значениям у края сетки (`assets/engine/shaders/render/lib/surfaceWeather.glsl:L38-L54`). Затем `surfaceWeather` применяет отклик: мокрота затемняет цвет на 35% и снижает шероховатость до \(\max(0.06, 0.3r)\); снег - цвет \((0.82, 0.88, 0.95)\) и шероховатость 0.85, взвешенные \(\mathrm{smoothstep}(0.25, 0.85, n_y)\) (`:L55-L67`).

## 5. Жизненный цикл ключевых объектов

- `Terrain` создаётся с `Settings`; конструктор валидирует настройки, деструктор очищает очередь `mPending` (`src/engine/coreModule/ecs/surface/surfaceRuntime.cpp:L71-L78`). `beginFrame` сбрасывает окно загрузки и вычищает упавшие сборки (`src/engine/coreModule/ecs/surface/surfaceRuntime.cpp:L79-L82`), `canUpload` открывает окно на `UploadMilliseconds` при первой загрузке кадра (`src/engine/coreModule/ecs/surface/surfaceRuntime.cpp:L83-L88`); `install` кладёт готовые тайлы в кэш (`src/engine/coreModule/ecs/surface/surfaceRuntime.cpp:L96-L98`). `FrameState` (бюджет кадра и предыдущая матрица) живёт там же (`src/engine/coreModule/ecs/surface/surfaceRuntime.cpp:L59-L70`).
- Правки `Settings.Edits` меняют ревизию: `SurfaceSystem::beginFrame` ждёт, пока все `FoliageComponent` подготовятся к запрошенной ревизии, и только потом публикует обновление (`src/engine/coreModule/ecs/systems/surfaceSystem.cpp:L128-L143`).
- Деформация материала и режим меха задаются `DeformationDescriptor` в `.mat`; `FurShells` ограничены 2..32 в валидаторе (`src/engine/renderModule/materials/deformationDescriptor.cpp:L34`).

## 6. Практические примеры

Дескриптор деформации с умолчаниями (`src/engine/renderModule/materials/deformationDescriptor.h:L10-L23`): `Mode` None, `Stiffness` 0.5, `MaxBend` 0.8, `WindStrength` 0.15, `Flutter` 0.05, `FurLength` 0.08, `FurShells` 12, `FurDensity` 0.7, `WeatherResponse` 1.0. Для травы в `.mat` задаётся блок деформации с `Mode: "Grass"`; расстановка видов - через `FoliageComponent` и список `FoliageSpecies` (`Density` 0.1, `MaxInstances` 4096, `MaxSlope` 35, `ViewDistance` 150 по умолчанию; `src/engine/surfaceModule/foliage.h:L27-L48`). Готовые сцены с ландшафтом лежат в `assets/engine/scenes/` (`surface-garden.json`, `surface-meadow.json`, `weather-garden.json`), материалы поверхности - в пакете `assets_packs/surface/` (`materials/surface/`, `shaders/`); скрипт сборки сцен `utils/assets/build_surface_garden.py` здесь не разбирался.

## 7. Конфигурация

Все ключи `Settings` (`TilesX/TilesZ` 1..64 при `TilesX*TilesZ <= 1024`, `TileSize`, `Resolution` — степень двойки 2..256, `LodDistances`, `ViewDistance`, `SkirtDepth`, `BuildBudget`, `CacheMegabytes`, `BackgroundUpdates`, `PendingBuilds` 1..16, `UploadMilliseconds`) проверяет `Settings::validate` (`src/engine/surfaceModule/surfaceSettings.cpp:L55-L62`). Качество окружения ограничивает `SurfaceQueryLimit`, `InteractionSamples`, `FurShellLimit` ([environment](environment.md)).

## 8. Ограничения и типичные ошибки

- Нет гидродинамики воды, волн, преломления, пены (`assets_packs/surface/materials/surface/water.mat`, `surfaceGenerator.cpp:L245-L262`).
- Воксельный мир: отсутствие greedy meshing и LOD взято из документации отчёта; `buildVoxelChunk` в этой странице не разбирался.
- Каждый запрос `coverage()` вычисляет 4 узла `gridPoint`, каждый из которых вызывает `height()` 5 раз с октавами - для расстановки десятков тысяч экземпляров это ощутимая CPU-стоимость, и она выполняется в фоновом потоке (`src/engine/surfaceModule/surfaceCoverage.cpp:L22-L36`, `src/engine/surfaceModule/surfaceCoverage.cpp:L90-L117`).
- Лимит 500 000 кандидатов расстановки жёсткий (`foliage.cpp:L80-L82`); при превышении `std::invalid_argument`.
- Ветер в шейдере зависит от `engine_Environment`; без `EnvironmentComponent` `Wind` нулевой и деформация сведётся к флаттеру и интеракторам.

!!! bug "Подозрение"
    В `gridPoint` вес окна `range` при `transition == 0` дискретный (`src/engine/surfaceModule/surfaceCoverage.cpp:L17-L19`), а в `classify` границы включающие по обеим сторонам (`src/engine/surfaceModule/surfaceGenerator.cpp:L39`); поведение на точной границе в двух режимах различается. Наблюдение, не тест.

## 9. Связанные уроки курса

- [PBR](../../course/c3-shading/pbr.md) (слоёвый материал)
- [Протяжённые облака и атмосфера](../../course/c3-shading/atmosphere.md) (источник ветра и осадков)
- [Скиннинг](../../course/c6-simulation/skinning.md) (вершинные деформации в целом)
