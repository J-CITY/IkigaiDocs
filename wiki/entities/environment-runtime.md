---
type: entity
title: Окружение - environmentModule (время суток, погода, атмосфера, облака, IBL)
tags: [rendering, simulation]
created: 2026-11-08
updated: 2026-11-22
sources: [raw/research/07-shading-lighting-gi.md]
verified_at: c5ac025c
---

# Окружение (environmentModule)

Подробно: `handbook/engine/rendering/environment.md` и `handbook/engine/rendering/environment-surface.md`. Пути от корня репозитория.

## Факты

- `ENVIRONMENT::Settings` - авторские параметры с serdepp-дескриптором: `src/engine/environmentModule/environment.h:L15-L105`; `validate()` бросает `invalid_argument` при выходе за диапазон: `src/engine/environmentModule/environment.cpp:L43-L87`.
- `GpuState` - 12 `Vector4f`, `static_assert(sizeof == 192)`: `src/engine/environmentModule/environment.h:L108-L122`. Часть полей (`CloudOffset.zw`, `PreviousCloudOffset.z`, `Wind.w`, `CloudShadowMap`, `AtmosphereLut`) пишет рендерер: `src/engine/renderModule/environmentRenderer.cpp:L20-L34`, `src/engine/renderModule/environmentRenderer.cpp:L57`, `src/engine/renderModule/environmentRenderer.cpp:L82-L83`.
- `Runtime::update`: часы -> угол `(h-6)*2pi/24`, `daylight = clamp((e+0.06)/0.18)`, тёплый цвет у горизонта `1-0.42w`, `1-0.78w`: `src/engine/environmentModule/environment.cpp:L88-L127`. `dt` зажат в [0, 0.25]: `src/engine/environmentModule/environment.cpp:L89`.
- Дождь/снег: линейные рампы со скоростью `dt/TransitionSeconds`; мокрота и снег интегрируются по `WetnessRate/DryingRate`, `SnowAccumulationRate/SnowMeltRate`: `src/engine/environmentModule/environment.cpp:L114-L125`.
- Пресеты Custom/Clear/WhiteClouds/Overcast/Storm/Rain/Snow: `src/engine/environmentModule/environmentPresets.cpp:L31-L101`; тип облаков (дискретный) меняется только при нулевом coverage: `src/engine/environmentModule/environmentPresets.cpp:L143-L148`.
- `QualitySettings` (Low/Medium/High) ограничивает шаги облаков, частицы, бюджеты запросов, оболочки меха: `src/engine/environmentModule/environmentQuality.cpp:L41-L85`.
- CPU-осадки: xorshift32, бюджет трассировок `CollisionBudget`, round-robin перепроверка частиц: `src/engine/environmentModule/weather.cpp:L12-L131`. Поверхностная погода - сетка 16x16: `src/engine/environmentModule/surfaceWeather.cpp:L6-L81`.
- `EnvironmentSystem::update` даёт трассировку через `CHARACTER::raycast` при `USE_PHYSICS_3D`; второй активный `EnvironmentComponent` - исключение: `src/engine/coreModule/ecs/systems/environmentSystem.cpp:L9-L44`.
- Атмосфера: Рэлей + Ми (g=0.76), планета 6000, верх 400, без multi-scattering: `assets/engine/shaders/render/lib/atmosphere.glsl:L3-L16`, `assets/engine/shaders/render/lib/atmosphere.glsl:L64-L66`. LUT: transmittance 256x64, sky-view 192x108, aerial 768x128 (32x64x24; направленный объём - азимут от солнца, высота луча, глубина - а не froxel во фрустуме: `assets/engine/shaders/render/lib/atmosphere.glsl:L110-L117`, `assets/engine/shaders/render/lib/atmosphere.glsl:L126-L163`): стадии и текстуры в `assets_packs/weather/renderPipeline/weather.json`, шейдеры `assets_packs/environment/shaders/render/portable/atmosphereTransmittance.frag.glsl`, `assets_packs/environment/shaders/render/portable/atmosphereSkyView.frag.glsl`, `assets_packs/environment/shaders/render/portable/atmosphereAerial.frag.glsl`.
- Облака: плотность `assets/engine/shaders/render/lib/environmentCloudDensity.glsl:L4-L21`; march: число шагов = `clamp(Lighting.w, 8, 96)` и не больше `QualitySettings.CloudSteps` (96 - только граница цикла; материал 48, пайплайны lite/dynamic/weather/environment-demo переопределяют на 24, `environment-clouds.json` оставляет 48: `assets/engine/shaders/render/lib/environment.glsl:L22-L26`), свет до 6: `assets_packs/environment/shaders/render/portable/environmentClouds.frag.glsl:L61-L97`; temporal `assets_packs/environment/shaders/render/portable/environmentCloudHistory.frag.glsl:L32-L45`; composite 2x2 bilateral `assets_packs/environment/shaders/render/portable/environmentCloudCompose.frag.glsl:L17-L26`.
- Тени облаков: `CloudShadowMap` R_FLOAT 256x256, `UpdateInterval` 2 (`assets_packs/weather/renderPipeline/weather.json`); якорь снапится к сетке 4, полуразмер 128: `src/engine/renderModule/environmentRenderer.cpp:L35-L58`; запуск стадии решает цикл `src/engine/renderModule/gameRenderer.cpp:L1033-L1034`.
- Шум облаков: `ShapeNoise`/`DetailNoise` 64^3/32^3 в `assets_packs/environment/renderPipeline/environment-clouds.json:L938-L967`, 32^3/16^3 в `weather.json`, `environment-clouds-lite.json`, `environment-clouds-dynamic.json`; `JitterNoise` 64x64 лежит в JSON как `ColorData` (`assets_packs/environment/renderPipeline/environment-clouds.json:L978-L1000`), равные RGB, плоский спектр - белый шум, не blue noise.
- IBL: BRDF LUT 256x256, Environment-куб 256 (9 mip), Irradiance 32, Prefilter 128: `assets_packs/environment/renderPipeline/environment-clouds.json` (`StartStages`, `Textures`). Каждый мип Environment - отдельная точечная выборка неба (`environmentSky` на каждый тексель), не downsample: `assets_packs/environment/shaders/render/portable/environmentCapture.frag.glsl:L44-L50`.
- Политика обновления: `src/engine/environmentModule/atmosphereCache.cpp:L24-L65`; применение флагов - `src/engine/renderModule/environmentRenderer.cpp:L84-L102`.
- Ветер/мех/интеракторы: `assets/engine/shaders/render/lib/deformation.glsl:L24-L53`; поверхностный отклик на погоду `assets/engine/shaders/render/lib/surfaceWeather.glsl:L38-L67`.

## История изменений

- C++ окружения почти не менялся (только include-ы в `environment.h` и `environmentRenderer.cpp`); номера строк C++ прежние.
- Шейдеры окружения переехали из `production_assets/engine/shaders/render/portable/` в пакет `assets_packs/environment/`, общие `lib/*.glsl` - в `assets/engine/shaders/render/lib/`; пайплайны - в `assets_packs/environment/renderPipeline/` и `assets_packs/weather/renderPipeline/`.
- Пример компонента в сцене - `assets/game/scenes/environment-demo.json:L100-L114` (прежний `preset-smoke.json` не существует).
- `CurlNoise` - не генерируется, а загружается как файл `/textures/environment/curl.texture` (поле `Path`, `Persistent`) в `environment-clouds-dynamic.json`.
- Стадии LUT и `CloudShadowMap` есть в `weather.json` и `assets/game/renderPipeline/environment-demo.json`; `environment-clouds.json` их не содержит.
- Авторское `TimeOfDay` применяется только при изменении (`mAuthoredHours`): `src/engine/environmentModule/environment.cpp:L90-L93`.

## Открытые вопросы

- Подозрения (прочитано в коде, не измерено): (1) каналы G/B/A `ShapeNoise` не читаются (`assets/engine/shaders/render/lib/environmentCloudDensity.glsl:L12-L13`); (2) `environmentSkyDirect` использует Rayleigh `(0.0058, 0.0135, 0.0331)` против `(0.00058, 0.00135, 0.00331)` у LUT (`assets/engine/shaders/render/lib/environment.glsl:L47-L48`, `assets/engine/shaders/render/lib/atmosphere.glsl:L7-L12`); (3) `sunlightChanged` сравнивает весь вектор солнца, поэтому смена азимута перепекает sky-view, хотя LUT строится для канонического солнца и зависит только от высоты (`src/engine/environmentModule/atmosphereCache.cpp:L14-L16`, `assets/engine/shaders/render/lib/atmosphere.glsl:L83-L85`); (4) диск солнца (около 6.8e-5 ср, `SunAngularRadius` 0.00465) против 128 выборок irradiance на мипе 0 может давать нестабильный солнечный вклад в IBL.
- Нативная проверка LUT на DX12/Metal не подтверждена (в планах помечена как не сделанная).
- Подозрение: `find_if` по стадии `CloudShadowMap` выполняется каждый кадр: `src/engine/renderModule/environmentRenderer.cpp:L35-L36`.
- Связанные страницы: [[screen-probe-gi]], [[ddgi]], [[vector-graphics]], [[shader-pipeline]].
