---
type: entity
title: Screen-probe GI (блок ScreenProbes, цепочка зондов, GIDenoise)
tags: [rendering, experimental]
created: 2026-11-08
updated: 2026-12-26
sources: [raw/research/07-shading-lighting-gi.md, raw/research/04-render-frontend-graph.md]
verified_at: ebeca4c9
---

# Screen-probe GI

Подробно: `handbook/engine/rendering/gi-screen-probes-sdf.md`, аппаратная часть - `handbook/engine/rendering/gi-raytracing.md`.

## Факты

- Блок `ScreenProbes` pipeline JSON: `src/engine/renderModule/renderGraph/screenProbeSettings.h:L36-L149`; GPU-UBO 256 байт: `src/engine/renderModule/renderGraph/screenProbeSettings.h:L153-L190`; биты цепочки SCREEN=1, RAY_QUERY=2, DDGI=4, ENVIRONMENT=8: `src/engine/renderModule/renderGraph/screenProbeSettings.h:L193-L197`, SDF_ACTIVE=16: `assets_packs/screen_probes/shaders/indirectLighting/screenProbes/screenProbeMath.glsl:L15-L20`.
- Поставляемый пайплайн пакета `screen_probes` - только `assets_packs/screen_probes/renderPipeline/rendering/hybrid-sp.json`: стадии SPHZBInit, SPHZBBuild, SPPlace, SPTrace, SPIntegrate, SPProbeTemporal, SPSpatial, SPUpsample, GITemporal, SPTemporal(legacy), Compose; блок `ScreenProbes`: `assets_packs/screen_probes/renderPipeline/rendering/hybrid-sp.json:L6751-L6779`. DDGI, ray query и SDF в нём не включены.
- Размещение: один зонд на тайл (16 px), 4 хэшированных кандидата + грубый скан: `assets_packs/screen_probes/shaders/indirectLighting/screenProbes/spPlace.comp.glsl:L9-L40`.
- Направления: Ширли-Чиу + подъём Малли, страты ячеек, R2-джиттер, поворот на зонд: `assets_packs/screen_probes/shaders/indirectLighting/screenProbes/screenProbeMath.glsl:L78-L119`.
- Экранный трейс по HZB (min-глубина), толщина в линейной глубине, отбраковка своей плоскости и задних граней: `assets_packs/screen_probes/shaders/indirectLighting/screenProbes/spTraceShared.glsl:L30-L101`; мультибаунс подмешиванием предыдущего HDR при валидной истории: `assets_packs/screen_probes/shaders/indirectLighting/screenProbes/spTraceShared.glsl:L122-L135`.
- Ray query (требуется поддержка RayQuery, в hybrid-sp стадия отсутствует): ближайшее попадание, линейный albedo и прямой свет, карточка, DDGI в точке: `assets_packs/screen_probes/shaders/indirectLighting/screenProbes/spRayQueryShared.glsl:L72-L117`; остаток - DDGI на конце луча + окружение: `assets_packs/screen_probes/shaders/indirectLighting/screenProbes/spRayQueryShared.glsl:L142-L157`.
- Интеграция: среднее по ячейкам = оценка E/pi; зонд с невалидной выборкой обнуляется: `assets_packs/screen_probes/shaders/indirectLighting/screenProbes/spIntegrate.comp.glsl:L10-L36`.
- Временной фильтр зондов (V2): репроекция, плоскость/нормаль, зажим mu +- gamma*sigma, alpha = 1/length, anti-lag: `assets_packs/screen_probes/shaders/indirectLighting/screenProbes/spProbeTemporal.comp.glsl:L76-L153`, `assets_packs/screen_probes/shaders/indirectLighting/denoise/temporalCommon.glsl:L45-L75`.
- Пространственный фильтр радиуса <=3 и апсемпл 4 зонда с fallback 3x3, уверенность x clamp(4*sum w): `assets_packs/screen_probes/shaders/indirectLighting/screenProbes/spSpatial.comp.glsl:L20-L50`, `assets_packs/screen_probes/shaders/indirectLighting/screenProbes/spUpsample.comp.glsl:L21-L69`.
- `GIDenoise` (полноразмерный): `assets_packs/screen_probes/shaders/indirectLighting/denoise/giTemporal.comp.glsl:L37-L114`; записи `TemporalDenoisers`: SPProbeDenoise (MaxHistory 8), GIDenoise (MaxHistory 32, ClampStride 16, AntiLagSigma 0 = anti-lag выключен на полном разрешении, он есть только у SPProbeDenoise, AntiLagSigma 2): `assets_packs/screen_probes/renderPipeline/rendering/hybrid-sp.json:L6780-L6808`.
- Валидность истории по эффекту GI: `src/engine/renderModule/indirectLighting/temporalDenoiseStage.cpp:L110-L130`; причины и маски: `src/engine/renderModule/historyValidity.cpp:L85-L101`.
- Загрузка и проверки блока: `src/engine/renderModule/renderGraph/screenProbeStage.cpp:L543-L603`.
- Вид `SP_KIND_SDF/SDF_CACHE` и бит `SP_CHAIN_SDF_ACTIVE`: в программной конфигурации SDF стоит между экранным трейсом и окружением: `assets_packs/screen_probes/shaders/indirectLighting/screenProbes/spTraceShared.glsl:L136-L155`.
- Сторона атласа - `DirectionSide`, ограничена 1..16 (`assets_packs/screen_probes/shaders/indirectLighting/screenProbes/screenProbeMath.glsl:L43`); для 64 направлений 8 (`src/engine/renderModule/renderGraph/screenProbeSettings.h:L155`).

## История изменений

- Пайплайн `hybrid-sp-rt` (с DDGI и `SPRayQueryTrace`) из `assets_packs/` исчез; остался `hybrid-sp.json` в пакете `screen_probes`. Значение `GIDenoise.MaxHistory` в нём 32, а не 64.
- Шейдеры: `production_assets/engine/shaders/indirectLighting/...` -> `assets_packs/screen_probes/shaders/indirectLighting/...`.
- Строки `screenProbeStage.cpp` сдвинулись на +2 (`ResolveScreenProbes` `:L525-L580`, `UpdateSdfTrace` `:L582-L619`, `UpdateSdfCacheLights` `:L673-L688`).
- Ни один поставляемый пайплайн не задаёт `DdgiProbeBudget` (прокрутка DDGI выключена).

- Дальность SDF-луча: `spTraceSdfHit` берёт `min(maxRange, 128)`, где `maxRange` - `CameraParams.y` (закрыто): `assets_packs/screen_probes/shaders/indirectLighting/screenProbes/spSdfMarch.glsl:L205-L207`, `assets_packs/screen_probes/shaders/indirectLighting/screenProbes/spSdfMarch.glsl:L245`.

## Открытые вопросы

- Снято: подозрение «нет проверки числа зондов DDGI <= 256» - проверка есть в `ConfigureScrollingDdgi` (`src/engine/renderModule/renderGraph/screenProbeStage.cpp:L460-L467`), счётчики осей [2, 64] (`src/engine/renderModule/renderGraph/screenProbeSettings.cpp:L68-L70`).
- Подозрение (от автора урока): размер текстур зондов `size * (1 / TileSize)` усекается до целого (67 строк при 1080p и тайле 16): `src/engine/renderModule/renderGraph/screenProbeStage.cpp:L595-L596` `src/engine/renderModule/gameRenderer.cpp:L3748-L3752`.
- `SPTemporal` (legacy) и V2 переключаются `SelectTemporalStages`; реализация не читалась.
- Связанные страницы: [[ddgi]], [[sdf-surface-cache]], [[environment-runtime]].
