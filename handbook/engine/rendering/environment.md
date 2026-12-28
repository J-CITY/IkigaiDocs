---
title: Окружение - время суток, погода, атмосфера, облака, IBL
description: environmentModule - Runtime и GpuState, пресеты, CPU-осадки, LUT атмосферы, объёмные облака, тени облаков и политика обновления IBL
verified_at: c5ac025c
---

# Окружение: время суток, погода, атмосфера, облака, IBL

## 1. Назначение и границы

Страница описывает всё, что делает небо и освещение «живыми»: модуль `environmentModule` (CPU-состояние времени суток и погоды), его передачу в шейдеры через 192-байтный uniform-блок `GpuState`, предрасчёт атмосферных LUT, объёмные облака, карту теней облаков и перепекание IBL (image-based lighting). Поверхность мира - ландшафт, растительность, вода, ветер, мех - вынесена в [отдельную страницу](environment-surface.md). Pipeline JSON описан в E5.4 ([pipeline-json](pipeline-json.md)), граф кадра - в E5.5 ([render-graph](render-graph.md)).

!!! info "Вывод"
    `environmentModule` **не рисует** и не знает про GPU-ресурсы. Он считает компактное состояние (`GpuState`) и политику «что пора перепечь» (`AtmosphereCache`). Стадии, текстуры и шейдеры заданы pipeline JSON и подключаются через `GameRenderer::updateEnvironment`.

## 2. Место в архитектуре

```mermaid
flowchart LR
    EC["EnvironmentComponent<br/>(ECS, один на сцену)"] --> RT["Runtime::update<br/>GpuState 192 B"]
    EC --> PT["PresetTransition"]
    EC --> WR["WeatherRuntime<br/>CPU-частицы осадков"]
    EC --> SW["SurfaceWeatherRuntime<br/>сетка 16x16"]
    RT --> UE["GameRenderer::updateEnvironment"]
    SW --> UE
    UE --> AC["AtmosphereCache<br/>что пора обновить"]
    UE --> UBO["engine_Environment UBO"]
    AC --> ST["стадии pipeline JSON:<br/>Atmosphere*, Environment*, CloudShadowMap"]
    UBO --> SH["шейдеры: sky, clouds, lighting, surfaceWeather"]
```

CPU-часть живёт в `ECS::EnvironmentComponent`, обновляется `EnvironmentSystem::update`; та же система передаёт `WeatherRuntime` и `SurfaceWeatherRuntime` функцию трассировки по физике (`CHARACTER::raycast`) при сборке с `USE_PHYSICS_3D` (`src/engine/coreModule/ecs/systems/environmentSystem.cpp:L24-L44`). В сцене допускается один активный `EnvironmentComponent`, иначе `active()` бросает исключение (`src/engine/coreModule/ecs/systems/environmentSystem.cpp:L9-L23`).

## 3. Основные типы

| Тип | Файл:строки | Роль |
|---|---|---|
| `Settings` | `src/engine/environmentModule/environment.h:L15-L105` | Авторские параметры (время, солнце, облака, ветер, осадки, пороги IBL); serdepp-дескриптор с default'ами |
| `GpuState` | `src/engine/environmentModule/environment.h:L108-L122` | std140-блок из 12 `Vector4f`, `static_assert(sizeof == 192)` |
| `Runtime` | `src/engine/environmentModule/environment.h:L124-L136` | Время суток, ветер, рампы дождя/снега, мокрота и снежный покров |
| `Preset`, `PresetTransition` | `src/engine/environmentModule/environmentPresets.h:L5-L26` | Семь пресетов и плавный переход |
| `QualitySettings`, `QualityTier` | `src/engine/environmentModule/environmentQuality.h:L5-L40` | Бюджеты: шаги облаков, частицы, запросы, шеллы меха |
| `WeatherRuntime` | `src/engine/environmentModule/weather.h:L22-L38` | CPU-частицы дождя, снега, брызг |
| `SurfaceWeatherRuntime` | `src/engine/environmentModule/surfaceWeather.h:L14-L27` | Сетка 16x16: первое попадание, мокрота, снег |
| `AtmosphereCache`, `AtmosphereCacheUpdate` | `src/engine/environmentModule/atmosphereCache.h:L5-L30` | Решает, какие LUT и IBL перепечь |
| `EnvironmentComponent` | `src/engine/coreModule/ecs/components/environmentComponent.h:L12-L66` | Связывает всё и управляет `DirectionalLight` солнца |
| `GameRenderer::updateEnvironment` | `src/engine/renderModule/environmentRenderer.cpp:L14-L147` | Заполняет UBO, ставит флаги перерисовки стадий |

### Раскладка `GpuState`

Поля - упакованные `vec4`; смысл компонент определяется кодом `Runtime::update` и комментариями в `environment.h`.

| Поле | x | y | z | w | Источник |
|---|---|---|---|---|---|
| `SunDirection` | направление x | y (высота) | z | `SunIntensity * daylight` | `environment.cpp:L103` |
| `SunColor` | 1 | `1-0.42*warm` | `1-0.78*warm` | `SunAngularRadius` | `environment.cpp:L104` |
| `Atmosphere` | 1 (включено) | Turbidity | AtmosphereDensity | FogDensity | `environment.cpp:L105` |
| `CloudLayer` | CloudBottom | CloudTop | CloudCoverage | CloudDensity | `environment.cpp:L106` |
| `CloudShape` | тип облаков | CloudDarkness | CloudShadowStrength | daylight | `environment.cpp:L107` |
| `Wind` | скорость x | скорость z | GustStrength | индекс солнца + 1 | `environment.cpp:L110`, `environmentRenderer.cpp:L31` |
| `CloudOffset` | адвекция x | адвекция z | шаги облаков (рендерер) | шаги света (рендерер) | `environment.cpp:L112-L113`, `environmentRenderer.cpp:L22-L23` |
| `PreviousCloudOffset` | прошлая адвекция x | z | шаги тени (рендерер) | - | `environment.cpp:L111`, `environmentRenderer.cpp:L24` |
| `WeatherState` | дождь | снег | мокрота | снежный покров | `environment.cpp:L119-L125` |
| `Timing` | время, с | dt | часы | Seed | `environment.cpp:L126` |
| `CloudShadowMap` | якорь x | якорь z | полуразмер | включена | `environmentRenderer.cpp:L57` |
| `AtmosphereLut` | есть transmittance | есть sky-view | высота камеры LUT | есть aerial | `environmentRenderer.cpp:L82-L83` |

Пути в колонке «Источник» относительны `src/engine/environmentModule/` (для `environment.cpp`) и `src/engine/renderModule/` (для `environmentRenderer.cpp`).

!!! note "Нюанс"
    Часть полей `GpuState` заполняет не `Runtime`, а рендерер (`CloudOffset.zw`, `PreviousCloudOffset.z`, `Wind.w`, `CloudShadowMap`, `AtmosphereLut`): лимиты шагов зависят от `QualitySettings`, а индекс солнечного света - от списка источников кадра (`src/engine/renderModule/environmentRenderer.cpp:L20-L34`).

## 4. Потоки данных и последовательности вызовов

```mermaid
sequenceDiagram
    participant S as EnvironmentSystem::update
    participant C as EnvironmentComponent::update
    participant R as Runtime::update
    participant W as WeatherRuntime / SurfaceWeatherRuntime
    participant G as GameRenderer::updateEnvironment
    participant A as AtmosphereCache::update
    participant P as RenderPipeline
    S->>C: update(scene, dt)
    C->>C: PresetTransition::update
    C->>R: update(current settings, dt)
    C->>C: повернуть DirectionalLight по SunDirection
    S->>W: update(settings, gpu, camera, dt, trace)
    G->>G: GpuState + CloudOffset.zw / Wind.w из рендерера
    G->>A: update(settings, state, camera.y, forceLuts, force)
    A-->>G: Transmittance/SkyView/Aerial/Environment/ResetHistory
    G->>P: mExecuted=false для LUT, invalidateResources(Environment, SkyEnvironment)
    G->>G: updateUniformBuffer(engine_Environment)
```

Источники: `src/engine/coreModule/ecs/systems/environmentSystem.cpp:L24-L44`, `src/engine/coreModule/ecs/components/environmentComponent.cpp:L79-L101`, `src/engine/renderModule/environmentRenderer.cpp:L14-L112`. `updateEnvironment` вызывается из подготовки кадра (`src/engine/renderModule/gameRenderer.cpp:L657`).

### 4.1 Время суток и солнце

Часы \(h\in[0,24)\) переводятся в угол \(\alpha = (h-6)\cdot 2\pi/24\). Высота солнца \(e=\sin\alpha\), азимут \(\varphi\) - из `SunAzimuth` (градусы). Вектор на солнце: \((\cos\alpha\cos\varphi,\ e,\ \cos\alpha\sin\varphi)\). Дневной множитель и «теплота»:

\[ d = \mathrm{clamp}\!\left(\frac{e+0.06}{0.18},\,0,\,1\right),\qquad w = \mathrm{clamp}(1-3e,\,0,\,1) \]

где \(d\) - множитель интенсивности (плавный восход около горизонта), \(w\) - теплота у горизонта: канал G умножается на \(1-0.42w\), B - на \(1-0.78w\).

```cpp
// src/engine/environmentModule/environment.cpp:L98-L104
const float angle = (mHours - 6) * 6.28318530718f / 24;
const float azimuth = settings.SunAzimuth * 0.01745329252f;
const float elevation = std::sin(angle);
const float daylight = std::clamp((elevation + 0.06f) / 0.18f, 0.0f, 1.0f);
const float warm = std::clamp(1 - elevation * 3, 0.0f, 1.0f);
mGpu.SunDirection = { std::cos(angle) * std::cos(azimuth), elevation, std::cos(angle) * std::sin(azimuth), settings.SunIntensity * daylight };
mGpu.SunColor = { 1, 1 - warm * 0.42f, 1 - warm * 0.78f, settings.SunAngularRadius };
```

Суточный ход включается `AnimateTime`: `mHours = fmod(mHours + dt*24/DayDuration, 24)` (`src/engine/environmentModule/environment.cpp:L94-L96`). Авторское `TimeOfDay` применяется только при изменении относительно прошлого значения (`mAuthoredHours`), иначе внешняя правка `setTimeOfDay` затиралась бы каждый кадр (`environment.cpp:L90-L93`). `dt` зажат в \([0, 0.25]\) с (`environment.cpp:L89`).

`EnvironmentComponent::update` переводит `SunDirection` в поворот связанного `DirectionalLight`: рыскание `atan2(dir.x, dir.z)`, тангаж `-asin(dir.y)`, поправка на поворот родителя; также задаёт цвет и интенсивность света (`src/engine/coreModule/ecs/components/environmentComponent.cpp:L88-L100`). Если ссылка `Sun` не разрешилась - исключение (`:L80-L85`).

### 4.2 Погода: рампы и накопление

Дождь и снег - независимые скаляры \(r,s\in[0,1]\), движущиеся к целям линейно с шагом `dt / TransitionSeconds` (`environment.cpp:L114-L120`). Мокрота \(m\) и снежный покров \(n\):

\[ \dot m = r\,k_{wet} - k_{dry}(1-r),\qquad \dot n = s\,k_{acc} - k_{melt}(1-s) \]

где \(k_{wet}\) - `WetnessRate`, \(k_{dry}\) - `DryingRate`, \(k_{acc}\) - `SnowAccumulationRate`, \(k_{melt}\) - `SnowMeltRate`; обе величины зажимаются в \([0,1]\) (`environment.cpp:L121-L125`). Глобальные \(m,n\) служат fallback'ом в шейдерах, когда локальная сетка недоступна ([поверхностная погода](environment-surface.md)).

### 4.3 Пресеты

`presetSettings` берёт базовые `Settings`, сбрасывает облака и осадки в «ясно» и переопределяет их в `switch` (`src/engine/environmentModule/environmentPresets.cpp:L31-L101`):

| Пресет | Облака | Coverage | Density | Низ-верх | Darkness | Ветер | Осадки |
|---|---|---|---|---|---|---|---|
| Clear | Cumulus | 0 | 0.025 | 80-160 | 0 | 1.5 | нет, `FogDensity` 0.00015 |
| WhiteClouds | Cumulus | 0.55 | 0.025 | 80-160 | 0 | 1.5 | нет |
| Overcast | Stratus | 0.9 | 0.04 | 60-130 | 0.35 | 2.5 | нет |
| Snow | как Overcast | 0.9 | 0.04 | 60-130 | 0.35 | 2.5 | Snow 0.7 |
| Storm | Storm | 0.95 | 0.05 | 50-180 | 0.85 | 8, порывы 1.0 | нет |
| Rain | как Storm | 0.95 | 0.05 | 50-180 | 0.85 | 8, порывы 1.0 | Rain 0.8 |

`PresetTransition::update` смешивает непрерывные величины через smoothstep, а **дискретный** тип облаков меняет только при нулевом coverage: до середины перехода coverage старого типа уходит в 0, после - растёт покрытие нового (`src/engine/environmentModule/environmentPresets.cpp:L121-L152`).

```cpp
// src/engine/environmentModule/environmentPresets.cpp:L144-L147
// The cloud model is discrete. Exchange it only while coverage is zero,
// avoiding a density/profile pop in clouds and their shadows.
mCurrent.Clouds = linear < .5f ? mStart.Clouds : mTarget.Clouds;
mCurrent.CloudCoverage = linear < .5f ? mStart.CloudCoverage * (1 - smooth(linear * 2)) : mTarget.CloudCoverage * smooth(linear * 2 - 1);
```

Время, солнце, `Seed` и бюджеты в переходе не смешиваются (комментарий `environmentPresets.cpp:L127-L128`); осадки идут по собственной рампе `Runtime`.

### 4.4 CPU-осадки

`WeatherRuntime` держит частицы `WeatherParticle` трёх видов: 0 - дождь, 1 - снег, 2 - брызги (`src/engine/environmentModule/weather.h:L12-L21`). Алгоритм `update` (`src/engine/environmentModule/weather.cpp:L12-L131`):

1. Камера сместилась дальше \(2R\) (`PrecipitationRadius`) - частицы сбрасываются (`:L19-L22`).
2. Частицы двигаются; удаляются при `Lifetime<=0`, вылете за \(1.5R\) по x/z или при достижении найденной точки удара; дождь по удару порождает `impacts` (`:L25-L40`).
3. Цель: `MaxParticles * WeatherState.x/y`; лишние гасятся постепенно (`:L46-L55`).
4. Спавн ограничен бюджетом трассировок: `CollisionBudget/2` (плюс вторая половина при пустом наборе). Каждая новая частица трассируется сверху вниз; если крыша перехватила траекторию до позиции спавна - частица пропускается (`:L56-L94`).
5. Round-robin-перепроверка живых частиц тем же бюджетом, чтобы движущиеся укрытия закрывали дождь (`:L95-L118`).
6. Удары дождя становятся частицами-брызгами: 0.25 с, размер 0.12 (`:L119-L130`).

ГСЧ - xorshift32, засеянный `Seed` (`weather.cpp:L6-L11`), поэтому осадки воспроизводимы при одинаковой последовательности `dt`.

!!! abstract "Теория"
    Ограничение числа дорогих запросов к миру за кадр с циклическим обходом (budgeted round-robin) - стандартная амортизация. Тот же приём применён в DDGI-стриминге ([gi-raytracing](gi-raytracing.md)).

### 4.5 Атмосферные LUT

Три таблицы запекаются квадами в float-текстуры: `AtmosphereTransmittance` 256x64, `AtmosphereSkyView` 192x108, `AtmosphereAerial` 768x128; соответствующие стадии в `assets_packs/weather/renderPipeline/weather.json` помечены `Once` и перезапускаются по запросу `AtmosphereCache` (см. 4.9).

**Модель.** Коэффициенты рассеяния на высоте \(h\):

\[ \beta_R(h) = (5.8,\,13.5,\,33.1)\cdot 10^{-4}\cdot \rho\, e^{-h/80},\qquad \beta_M(h) = 2\cdot10^{-4}\cdot T\,\rho\, e^{-h/12} \]

где \(\rho\) - `AtmosphereDensity`, \(T\) - `Turbidity`; 80 и 12 - шкалы высот Рэлея и Ми в мировых единицах (`assets/engine/shaders/render/lib/atmosphere.glsl:L9-L16`). Фазовые функции: Рэлея \(\frac{3}{16\pi}(1+\mu^2)\) и Хеньи-Гринстейна \(\frac{1-g^2}{4\pi(1+g^2-2g\mu)^{3/2}}\), \(g=0.76\), \(\mu\) - косинус угла между лучом и солнцем (`assets/engine/shaders/render/lib/atmosphere.glsl:L64-L66`). Интегрирование - 32 отрезка (`assets/engine/shaders/render/lib/atmosphere.glsl:L61-L70`). Планета: радиус 6000, верх 400 (`assets/engine/shaders/render/lib/atmosphere.glsl:L5-L6`); в шапке файла прямо указано, что многократного рассеяния, озона и переотражения нет (`assets/engine/shaders/render/lib/atmosphere.glsl:L3-L4`).

!!! abstract "Теория"
    Схема Transmittance LUT + Sky-View LUT + Aerial-Perspective volume - Hillaire, *A Scalable and Production Ready Sky and Atmosphere Rendering Technique*, EGSR 2020; базовая параметризация предрасчёта восходит к Bruneton and Neyret, *Precomputed Atmospheric Scattering*, EGSR 2008. Здесь реализована упрощённая версия без multi-scattering LUT. Урок: [atmosphere](../../course/c3-shading/atmosphere.md).

**Три таблицы.**

- Transmittance: \(u=\tfrac12(\cos\theta+1)\), \(v=\sqrt{h/H}\), \(H=400\); шейдер обращает параметризацию: `height = v*v*AtmosphereTop` (`assets_packs/environment/shaders/render/portable/atmosphereTransmittance.frag.glsl:L6-L10`).
- Sky-view: азимут отсчитывается **от направления на солнце**, элевация кодируется квадратично \(\mathrm{elev}=\mathrm{sign}(c)\,c^2\,\pi/2\), \(c=2v-1\) - плотная выборка у горизонта (`assets/engine/shaders/render/lib/atmosphere.glsl:L104-L117`; шейдер `assets_packs/environment/shaders/render/portable/atmosphereSkyView.frag.glsl:L6-L9`).
- Aerial perspective 32x64x24 - это **направленный объём** (азимут относительно солнца x высота луча x глубина), а не froxel-сетка во фрустуме камеры: координаты берутся из `atmosphereSkyCoordinates(ray)`, то есть тот же сфероидальный адрес, что у sky-view, плюс экспоненциальный срез по расстоянию (`assets/engine/shaders/render/lib/atmosphere.glsl:L110-L117`, `assets/engine/shaders/render/lib/atmosphere.glsl:L155-L162`). Объём упакован в атлас 768x128: верхняя полоса (64 строки) - in-scattering, нижняя - спектральная прозрачность; срезы глубины экспоненциальные до 8000: \(d(s)=4\,(2^{\,s\log_2(1+8000/4)/23}-1)\) (`assets/engine/shaders/render/lib/atmosphere.glsl:L126-L163`; шейдер `assets_packs/environment/shaders/render/portable/atmosphereAerial.frag.glsl:L6-L13`).

```glsl
// assets/engine/shaders/render/lib/atmosphere.glsl:L155-L162
AtmosphereSegment atmosphereAerialPerspective(vec3 ray,float distance) {
    vec2 coordinates=atmosphereSkyCoordinates(ray);
    float slice=log2(1+clamp(distance,0,AtmosphereAerialMaxDistance)/4)/log2(1+AtmosphereAerialMaxDistance/4)*float(AtmosphereAerialDepth-1);
    float first=floor(slice),last=min(first+1,float(AtmosphereAerialDepth-1)),weight=fract(slice);
    AtmosphereSegment result;
    result.Radiance=mix(atmosphereAerialTexel(coordinates,first,0),atmosphereAerialTexel(coordinates,last,0),weight);
    result.Transmittance=clamp(mix(atmosphereAerialTexel(coordinates,first,1),atmosphereAerialTexel(coordinates,last,1),weight),0,1);
    return result;
}
```

Если `AtmosphereLut.x < .5`, `atmosphereTransmittance` вызывает прямое интегрирование (`assets/engine/shaders/render/lib/atmosphere.glsl:L56`). Ветвление «LUT или аналитика» в `assets/engine/shaders/render/lib/environment.glsl` подробно не разбиралось.

### 4.6 Объёмные облака: шум и плотность

`ShapeNoise` и `DetailNoise` (RGBA32F, 3D) генерируются один раз compute-стадиями `ShapeNoiseInit` и `DetailNoiseInit` (`StartStages`; seed материалов 17 и 29 в `weather.json`). Размеры зависят от пайплайна: в `environment-clouds.json` - `ShapeNoise` 64^3 и `DetailNoise` 32^3 (`assets_packs/environment/renderPipeline/environment-clouds.json:L938-L967`), в `weather.json`, `environment-clouds-lite.json` и `environment-clouds-dynamic.json` - 32^3 и 16^3 (`assets_packs/weather/renderPipeline/weather.json:L938-L967`).

- Форма: R - Perlin-Worley (`remap(perlin, 0, 1, worley0, 1)`), G/B/A - Worley FBM на частотах 4/8/16; группа 8x8x8, выход за размер - ранний `return` (`assets_packs/environment/shaders/render/portable/environmentShapeNoise.comp.glsl:L108-L131`).
- Детали: Worley FBM, `environmentDetailNoise.comp.glsl` (по структуре аналогичен; частоты 8/16/32 взяты из отчёта и в рамках этой страницы не перепроверены построчно).
- `CurlNoise` **не генерируется**: это файловая текстура `/textures/environment/curl.texture` с `Persistent` (поле `Path` в `environment-clouds-dynamic.json`). Это закрывает неопределённость исходного отчёта.
- `JitterNoise` 64x64 `RGBA_INT` - **не генерируется**: значения лежат прямо в pipeline JSON как `ColorData` (`assets_packs/environment/renderPipeline/environment-clouds.json:L978-L1000`). Все три цветовых канала в каждом пикселе равны, альфа 255; гистограмма по 8 корзинам ровная (512 в каждой), а спектр мощности плоский (отношение низкочастотной мощности к высокочастотной около 1.15 по моей проверке), то есть это белый шум, а не blue noise. Для стратифицированного джиттера луча blue noise дал бы заметно меньше зернистости при том же числе шагов.

Облако - слой между сферами радиусов \(R+b\) и \(R+t\) (\(R=6000\), \(b,t\) - `CloudBottom/Top`). Нормированная высота \(\eta\in(0,1)\); точка сдвигается на адвекцию ветра, XZ искажается curl-шумом (амплитуда 12):

\[ s = \mathrm{clamp}\!\left(\frac{S_r-(1-c)}{c},0,1\right),\qquad \rho = \max\bigl(s - D\,e,\,0\bigr)\,P(\eta)\,k \]

где \(S_r\) - канал R шума формы, \(c\) - `CloudCoverage`, \(D=\langle \mathrm{detail}, (0.625,0.25,0.125)\rangle\), \(e\) - сила эрозии (0.18 / 0.08 / 0.09 для Cumulus / Stratus / Storm), \(k\) - `CloudDensity`, \(P(\eta)=\mathrm{smoothstep}(0,b_\eta,\eta)\,(1-\mathrm{smoothstep}(t_\eta,1,\eta))\) - профиль по высоте с константами по типу (`assets/engine/shaders/render/lib/environmentCloudDensity.glsl:L4-L21`).

### 4.7 Объёмные облака: march, temporal, composite, тени

`marchClouds` пересекает луч с внешней сферой, вычитает внутреннюю и планету и делает `count` шагов (`assets_packs/environment/shaders/render/portable/environmentClouds.frag.glsl:L61-L97`). Число 96 - только верхняя граница цикла и клэмп: `environmentCloudViewSteps` берёт авторское `data_UBOLighting.w`, зажимает его в `[8, 96]` и, если рендерер передал `QualitySettings.CloudSteps`, берёт минимум с ним (`assets/engine/shaders/render/lib/environment.glsl:L22-L26`). Умолчание материала `environmentClouds.mat` - `48`; пайплайны `environment-clouds-lite.json`, `environment-clouds-dynamic.json`, `weather.json` и сцена `environment-demo.json` переопределяют его на стадиях значением `24`, а `environment-clouds.json` оставляет `48`.

- Джиттер: `fract(JitterNoise(gl_FragCoord + FrameCount*(7,13)) + (FrameCount%8)*0.618034)` (`:L77-L78`).
- Свет: до 6 выборок к солнцу, шаг `lightStep*(6/count)` - оптический путь сохраняется при меньшем числе выборок (`:L80-L87`).
- Beer-Lambert: \(\alpha = 1-e^{-\rho\,\Delta s\,\sigma}\), \(T \mathrel{*}= 1-\alpha\), \(L \mathrel{+}= T\,\alpha\,\ell\) (`:L88-L93`); \(\sigma\) - множитель экстинкции (`Lighting.y`), \(\ell\) - освещённость точки.
- Фаза `mix(HG(-0.15), HG(g), 0.8)` (`:L75`); \(\ell = (a\,k_a + L_{sun}\,e^{-\tau}\,\phi)\cdot\mathrm{mix}(1,0.3,\text{dark})\) (`:L90`), где \(a\) - небесный ambient из sky-view (`assets/engine/shaders/render/lib/environmentCloudLighting.glsl:L4-L8`).
- Репрезентативная дистанция - среднее расстояний, взвешенное \(T\alpha\), второй выход `CloudDistance` для reprojection (`:L92-L94`, `:L103`).
- Aerial perspective применяется только к доле, закрытой облаком: `L*A.T + A.L*(1-T)` (`assets/engine/shaders/render/lib/environmentCloudLighting.glsl:L12-L18`).

Модель однократного рассеяния; powder-члена и аппроксимации многократного рассеяния нет.

!!! abstract "Теория"
    Профили высоты, Perlin-Worley и эрозия детальным шумом - Schneider and Vos, *The Real-time Volumetric Cloudscapes of Horizon: Zero Dawn*, SIGGRAPH 2015 (Advances in Real-Time Rendering). Урок: [volumetric-clouds](../../course/c3-shading/volumetric-clouds.md).

Облака считаются в половинном разрешении (`Scale 0.5` у `Clouds`, `CloudDistance`, `CloudHistory`, `CloudDepth`). Цепочка стадий: `CloudDepth` -> `CloudRaymarch` -> `CloudHistory` -> `CloudComposite` -> `Transparent` (pipeline `environment-clouds.json`).

1. `CloudHistory` репроецирует точку `ViewPos + ray*distance - (CloudOffset - PreviousCloudOffset)` через `PreviousViewProjection`; отвергает историю при расхождении расстояний более \(\max(4, 0.15d)\); зажимает в AABB 3x3; смешивает с весом `HistoryWeight` не более 0.9 (`assets_packs/environment/shaders/render/portable/environmentCloudHistory.frag.glsl:L32-L45`).
2. `CloudComposite`: билатеральный апсемпл 2x2 с весом \(\exp(-4096\,|\Delta z|)\) и `rgb + T * scene` (`assets_packs/environment/shaders/render/portable/environmentCloudCompose.frag.glsl:L17-L26`).

**Тени облаков.** `CloudShadowMap` - `R_FLOAT` 256x256, стадия с `UpdateInterval = 2` (`assets_packs/weather/renderPipeline/weather.json`). Шейдер для каждого текселя берёт мировую точку \(w=\text{anchor}+(uv-0.5)\cdot 2\cdot\text{halfExtent}\) и считает пропускание вдоль солнца (`assets_packs/environment/shaders/render/portable/environmentCloudShadowMap.frag.glsl:L5-L10`). Потребитель (`assets/engine/shaders/render/lib/cloudShadow.glsl:L4-L17`) проецирует точку вдоль солнца на плоскость \(y=0\): \(p' = p_{xz} - \hat s_{xz}\,p_y/\hat s_y\), плавно гасит у границы карты и использует прямой расчёт (`cloudShadowDirect`), если карта отключена, солнце низко (`sun.y < .1`) или точка выше нижней границы облаков.

На CPU `updateEnvironment` держит **якорь** карты, снапнутый к сетке 4 единицы (полуразмер 128), и запрашивает обновление при смене вьюпорта, разрыве непрерывности (качество, часы более 0.5, солнце, параметры слоя), уходе камеры от якоря более чем на 64 и по интервалу `max(UpdateInterval, CloudShadowUpdateFrames)` (`src/engine/renderModule/environmentRenderer.cpp:L35-L58`). Запуск стадии решает цикл стадий (`src/engine/renderModule/gameRenderer.cpp:L1033-L1034`, `src/engine/renderModule/gameRenderer.cpp:L1464-L1465`).

### 4.8 IBL: стадии запекания

Стадии IBL лежат в `StartStages` - квадовые проходы по (мип, грань) (`assets_packs/environment/renderPipeline/environment-clouds.json`). Каждый мип `Environment` - **отдельная точечная выборка неба**: шейдер `environmentCapture` для каждого текселя заново вычисляет `environmentSky(direction)` (`assets_packs/environment/shaders/render/portable/environmentCapture.frag.glsl:L44-L50`), а не сводит предыдущий мип вниз (downsample). Тонкие детали вроде диска солнца поэтому не усредняются на меньших мипах:

| Стадия | Шейдер | Выход | Метод |
|---|---|---|---|
| `BrdfBake` | `environmentBrdf.frag.glsl` | `Brdf` 256x256 | split-sum LUT, \(k=r^2/2\), Хаммерсли 32-1024 выборок (`:L25-L37`) |
| `EnvironmentMip{0..8}Face{0..5}` | `environmentCapture.frag.glsl` | `Environment` куб 256 | процедурное небо `environmentSky()` или equirect HDR (`:L35-L52`) |
| `IrradianceMip0Face*` | `environmentIrradiance.frag.glsl` | `Irradiance` куб 32 | косинусная выборка, хранится \(E/\pi\) (`:L39-L47`) |
| `PrefilterMip{0..7}Face*` | `environmentPrefilter.frag.glsl` | `Prefilter` куб 128 | GGX importance sampling, N=V=R, mip по PDF (`:L39-L54`) |

Шейдеры лежат в `assets_packs/environment/shaders/render/portable/` (пакет `environment`, виртуальный путь `/shaders/render/portable/`). Разделённая сумма:

\[ L_o(\mathbf v)\approx \underbrace{\frac{\int L_i\,D\,\cos\theta\,d\omega}{\int D\,\cos\theta\,d\omega}}_{\text{prefilter}}\cdot\underbrace{(F_0\,A + B)}_{\text{BRDF LUT}} \]

где \(A,B\) - два канала LUT (масштаб и смещение Френеля), \(F_0\) - отражательная способность при нормальном падении. LUT накапливает \((1-f)g\) и \(fg\), где \(f=(1-v\cdot h)^5\), \(g=G_{vis}\,(v\cdot h)/(n\cdot h\;n\cdot v)\) (`assets_packs/environment/shaders/render/portable/environmentBrdf.frag.glsl:L32-L34`). Mip префильтра: \(\mathrm{lod}=\tfrac12\log_2(\Omega_s/\Omega_p)\), \(\Omega_s=1/(N\,\mathrm{pdf})\) - телесный угол выборки, \(\Omega_p\) - телесный угол текселя (`assets_packs/environment/shaders/render/portable/environmentPrefilter.frag.glsl:L42-L49`). При шероховатости \(<0.001\) выдаётся прямое чтение (`:L40`).

!!! abstract "Теория"
    Split-sum: Karis, *Real Shading in Unreal Engine 4*, SIGGRAPH 2013 (course notes). Урок: [ibl-split-sum](../../course/c3-shading/ibl-split-sum.md).

### 4.9 Политика обновления: `AtmosphereCache`

`AtmosphereCache::update` возвращает пять флагов (`src/engine/environmentModule/atmosphereCache.cpp:L24-L65`):

```cpp
// src/engine/environmentModule/atmosphereCache.cpp:L35-L39
AtmosphereCacheUpdate result;
result.Transmittance = gas || forceLuts;
result.SkyView = result.Transmittance || discontinuity || heightChanged
	|| (skyElapsed && sunlightChanged(state, mSkyState, settings.AtmosphereSunThreshold));
result.AerialPerspective = result.SkyView || state.Atmosphere.w != mAerialFogDensity || settings.AerialPerspective != mAerialEnabled;
```

- Разрыв (`discontinuity`): кэш невалиден, сменился флаг атмосферы, часы прыгнули более чем на 0.5 ч (с учётом полуночи) либо время пошло назад (`:L29-L30`).
- Transmittance зависит только от газов (Turbidity, Density) (`:L11-L13`).
- SkyView - по разрыву, смене высоты камеры на `AtmosphereHeightThreshold` (2.0) либо по таймеру `AtmosphereUpdateSeconds` (0.1 с) **и** изменению света (квадрат разности направления солнца \(\ge\) порог\(^2\), интенсивность, цвет) (`:L14-L17`, `:L32-L38`).
- Environment (IBL) - по разрыву, принудительно либо по таймеру `IblUpdateSeconds` (2 с) и одному из: газы, солнце (порог `IblSunThreshold` 0.025, около 1.4 градуса), радиус солнца, облака (слой, тип, тёмность, адвекция более 2 единиц), туман, `AerialPerspective`, высота (`:L18-L22`, `:L40-L45`).

Рендерер применяет флаги (`src/engine/renderModule/environmentRenderer.cpp:L84-L102`): для LUT - `stage->mExecuted = false` и `mRenderPipeline->mIsInitialized = false`; для IBL - `invalidateResources({"Environment","SkyEnvironment"}, resetHistory)`, после чего все шесть граней и свёртки выполняются вместе до потребителей кадра. `presetSettled` форсирует IBL, когда переход пресета завершён и параметры изменились (`:L71-L81`).

!!! info "Вывод"
    Политика двухуровневая: дешёвые LUT (около 0.1 с по изменению света) отвязаны от дорогого IBL (около 2 с). Порог `IblSunThreshold` и интервал - главные регуляторы нагрузки; `QualitySettings.MinimumIblUpdateSeconds` поднимает нижнюю границу интервала (`src/engine/environmentModule/environmentQuality.cpp:L83`).

`bindEnvironment` подставляет `engine_Environment`, `engine_Interactions`, `engine_SurfaceWeather` и текстуры `ShapeNoise`, `DetailNoise`, `CurlNoise`, `CloudShadowMap` и три LUT; при отсутствии - пустые заглушки (`src/engine/renderModule/environmentRenderer.cpp:L150-L171`).

## 5. Жизненный цикл ключевых объектов

- `EnvironmentComponent` строится от `Settings`; `presetSettings` применяется к дескриптору, `PresetTransition::reset` и `Runtime::update(…, 0)` задают начальное состояние (`src/engine/coreModule/ecs/components/environmentComponent.cpp:L15-L23`). `Settings::validate` и `QualitySettings::validate` бросают `std::invalid_argument` при выходе за диапазон (`src/engine/environmentModule/environment.cpp:L43-L87`).
- `applyPreset(preset, seconds)` стартует переход от `current()` к цели; `apply(Settings)` сбрасывает пресет в `Custom` (`environmentComponent.cpp:L27-L41`).
- `simulationSettings()` - текущие настройки, урезанные `QualitySettings::limit` (`MaxParticles`, `CollisionBudget`, `SurfaceWeatherQueryBudget`, `IblUpdateSeconds`) (`environmentComponent.cpp:L51-L53`; `src/engine/environmentModule/environmentQuality.cpp:L77-L85`).
- Если компонента нет, а раньше `Atmosphere.x > .5`, `updateEnvironment` инвалидирует `Environment` и `SkyEnvironment`, историю `Presentation` и сбрасывает `AtmosphereCache` (`src/engine/renderModule/environmentRenderer.cpp:L107-L111`).

Уровни качества (`QualitySettings::resolved`, `src/engine/environmentModule/environmentQuality.cpp:L41-L74`):

| Tier | CloudSteps | LightSteps | ShadowSteps | ShadowUpdate | Particles | Collision | SurfaceQuery | Interaction | FurShell | MinIbl, с |
|---|---|---|---|---|---|---|---|---|---|---|
| Low | 24 | 2 | 4 | 4 | 512 | 16 | 4 | 8 | 8 | 4 |
| Medium | 48 | 4 | 6 | 2 | 2048 | 64 | 16 | 16 | 16 | 2 |
| High | 96 | 6 | 8 | 1 | 8192 | 128 | 32 | 32 | 32 | 0.5 |

Ветка `High` меняет лишь `ParticleLimit`, `CollisionLimit`, `SurfaceQueryLimit`, `MinimumIblUpdateSeconds`; остальные значения - умолчания структуры (96/6/8/1/32/32) (`environmentQuality.cpp:L66-L71`, `environmentQuality.h:L9-L20`).

## 6. Практические примеры

Дескриптор компонента в сцене (serdepp, `src/engine/coreModule/ecs/components/environmentComponent.h:L14-L29`):

```json
{
  "EnvironmentComponentType": "class IKIGAI::ECS::EnvironmentComponent",
  "Sun": { "ObjectId": 2, "Component": "DirectionalLight" },
  "Environment": { "TimeOfDay": 12, "AnimateTime": false, "SunAzimuth": 25.0,
                   "Precipitation": "Rain", "PrecipitationIntensity": 1,
                   "MaxParticles": 64, "CollisionBudget": 16 },
  "Preset": "WhiteClouds"
}
```

Структура совпадает с компонентом в демо-сцене `assets/game/scenes/environment-demo.json:L100-L114` (значения в примере упрощены). Переключение в рантайме: `component->applyPreset(ENVIRONMENT::Preset::Storm, 8.0f)` (`environmentComponent.cpp:L34-L41`).

## 7. Конфигурация

Ключи `Environment` - в `Settings::serde` (`src/engine/environmentModule/environment.h:L59-L104`), диапазоны - в `validate` (`environment.cpp:L43-L87`): `TimeOfDay` \([0,24]\), `Turbidity` \([1,20]\), `CloudTop > CloudBottom`, `IblUpdateSeconds` \([0.1, 3600]\), `MaxParticles <= 32768`. Тип облаков `Cumulus | Stratus | Storm`, осадки `Clear | Rain | Snow` (`environment.cpp:L7-L42`). Пресеты: `Custom, Clear, WhiteClouds, Overcast, Storm, Rain, Snow` (`src/engine/environmentModule/environmentPresets.cpp:L10`). Ключ `Quality` - `QualitySettings` (`environmentQuality.h:L25-L39`).

## 8. Ограничения и типичные ошибки

- Только однократное рассеяние Рэлея и Ми; ни multi-scattering, ни озона, ни земного переотражения (`assets/engine/shaders/render/lib/atmosphere.glsl:L3-L4`).
- Радиус планеты 6000 и верх 400 зашиты в шейдеры (`assets/engine/shaders/render/lib/atmosphere.glsl:L5-L6`) и продублированы в `assets/engine/shaders/render/lib/environmentCloudDensity.glsl:L5`; `CloudBottom/Top` меряются от этой сферы.
- Без именованных текстур и стадий (`AtmosphereTransmittance`, `AtmosphereSkyView`, `AtmosphereAerial`, `CloudShadowMap`) рендерер выставляет нулевые флаги в `AtmosphereLut` и `CloudShadowMap`, а шейдеры идут в аналитический путь (`src/engine/renderModule/environmentRenderer.cpp:L63-L69`, `:L82-L83`).
- Стадия `CloudShadowMap` ищется на каждом кадре линейным `find_if` по строковому имени (`environmentRenderer.cpp:L35-L36`).

### 8.1 Подозрения (прочитано в коде, не измерено)

!!! bug "Подозрение"
    **Каналы G, B, A шума формы не читаются.** Генератор пишет в них Worley FBM (4.6), но во всех шейдерах, которые сэмплируют `ShapeNoise`, используется только `.r` (`assets/engine/shaders/render/lib/environmentCloudDensity.glsl:L12-L13`, `assets_packs/environment/shaders/render/portable/environmentClouds.frag.glsl:L54-L55`). Три канала `RGBA32F` занимают память и время генерации без пользы (при 64^3 это 12 МиБ из 16).

!!! bug "Подозрение"
    **`environmentSkyDirect` использует коэффициенты Рэлея в 10 раз больше, чем LUT.** В аналитическом пути `betaR = (0.0058, 0.0135, 0.0331)` (`assets/engine/shaders/render/lib/environment.glsl:L47-L48`), а в `atmosphereRayleigh` для LUT `(0.00058, 0.00135, 0.00331)` (`assets/engine/shaders/render/lib/atmosphere.glsl:L7-L12`). Комментарий в `atmosphere.glsl` объясняет, что коэффициенты LUT подобраны под увеличенные шкалы высот 80/12; почему аналитическая ветка (с эвристикой пути `80/horizon`) использует другой масштаб, в коде не сказано - возможно, это отдельная калибровка, а не ошибка. Следствие: при отсутствии LUT (4.5, `AtmosphereLut.y < .5`) небо заметно отличается от варианта с LUT. Скриншотами не сравнивалось.

!!! bug "Подозрение"
    **`AtmosphereCache` перепекает sky-view при смене азимута солнца, хотя LUT от него не зависит.** Таблицы строятся для «канонического» солнца `(sqrt(1-y^2), y, 0)` (`assets/engine/shaders/render/lib/atmosphere.glsl:L83-L85`), то есть зависят только от высоты, а азимут применяется при чтении. `sunlightChanged` сравнивает квадрат разности **всего** вектора `SunDirection` (`src/engine/environmentModule/atmosphereCache.cpp:L7-L10`, `src/engine/environmentModule/atmosphereCache.cpp:L14-L16`), так что вращение солнца по азимуту при постоянной высоте запускает лишнюю перепечку sky-view и aerial.

!!! bug "Подозрение"
    **Солнечный диск и 128 выборок irradiance на мипе 0.** Угловой радиус `SunAngularRadius = 0.00465` (`src/engine/environmentModule/environment.h:L21`) даёт телесный угол диска \( \pi r^2 \approx 6.8\cdot10^{-5} \) ср, а `Environment` мип 0 имеет около \( 3\cdot10^{-5} \) ср на тексель (куб 256 на грань), то есть диск - 2-3 текселя. `environmentIrradiance` берёт `Samples = 128` косинусных выборок (`assets_packs/environment/shaders/render/portable/environmentIrradiance.frag.glsl:L37-L45`, `assets_packs/environment/materials/render/portable/environmentIrradiance.mat:L10`): вероятность попадания хотя бы одной выборки в диск мала, и вклад солнца в диффузный IBL может мерцать или пропадать при перепечке. Не проверено визуально; на практике солнце обычно закрывает прямой источник, поэтому эффект ограничен IBL.
- `environment-clouds.json` не содержит стадий LUT и `CloudShadowMap`; они есть в `assets_packs/weather/renderPipeline/weather.json` (проверено по списку стадий). В таком pipeline `environmentRenderer.cpp:L64-L69` даст нулевые флаги LUT.

!!! warning "Не подтверждено"
    Нативные проверки новых LUT на DX12 и Metal в планах отмечены как не сделанные; в коде это не отражено и в рамках страницы не проверялось.

## 9. Связанные уроки курса

- [Атмосфера](../../course/c3-shading/atmosphere.md)
- [Объёмные облака](../../course/c3-shading/volumetric-clouds.md)
- [IBL и split-sum](../../course/c3-shading/ibl-split-sum.md)
- Смежное: [TAA](../../course/c3-shading/taa.md), [HDR и постобработка](../../course/c3-shading/hdr-post.md), [PBR](../../course/c3-shading/pbr.md)
