---
type: concept
title: Программный SDF-трейс и SDF surface cache
tags: [rendering, experimental]
created: 2026-11-08
updated: 2026-12-26
sources: [raw/research/07-shading-lighting-gi.md]
verified_at: ebeca4c9
---

# SDF-трейс и surface cache

Подробно: `handbook/engine/rendering/gi-screen-probes-sdf.md` (раздел 5). Урок: `handbook/course/c4-rt-gi/sdf-tracing.md`.

## Факты

- Загрузка и проверка атласа (RGBA8 без мипов, 8 МиБ JSON, 2 МиБ вокселей, заголовок `SDF`, BVH из 2n-1 узлов): `src/engine/renderModule/renderGraph/screenProbeStage.cpp:L96-L198`.
- `SdfAtlas` несовместим с `UseRayQuery`/`UseDdgi` и графом: `src/engine/renderModule/renderGraph/screenProbeStage.cpp:L200-L224`.
- Дальность `spTraceSdfHit` = `min(maxRange, 128)` (`SP_SDF_MAX_RANGE`): `assets_packs/screen_probes/shaders/indirectLighting/screenProbes/spSdfMarch.glsl:L205-L207`; `spTraceSdf` передаёт `CameraParams.y`, поэтому дистанция ограничена меньшим из двух значений. Для теневых лучей релайта длина 10000 ограничивается 128.
- Марш: 96 шагов, дальность 128, шаг `max(d-0.867, 0.125)` вокселей, переход на трилинейную выборку у поверхности, попадание при d <= 0.2, сдвиг начала 0.65 вокселя: `assets_packs/screen_probes/shaders/indirectLighting/screenProbes/spSdfMarch.glsl:L7-L8`, `assets_packs/screen_probes/shaders/indirectLighting/screenProbes/spSdfMarch.glsl:L69-L77`, `assets_packs/screen_probes/shaders/indirectLighting/screenProbes/spSdfMarch.glsl:L142`.
- Движущиеся регионы: только перенос относительно `BakeWorld`, смещения `SdfRegionOffsets[8]`, отключение с `w=-1`: `src/engine/renderModule/renderGraph/screenProbeStage.cpp:L605-L642`; клиппинг боксов в марше: `assets_packs/screen_probes/shaders/indirectLighting/screenProbes/spSdfMarch.glsl:L145-L154`.
- Без кэша попадание светится только эмиссией + окружение x albedo: `assets_packs/screen_probes/shaders/indirectLighting/screenProbes/spSdfMarch.glsl:L242-L255`.
- Карточки читаются из JSON-ассета (`SurfaceCache.Cards`, до 16 карточек, файл до 64 КиБ): `src/engine/renderModule/renderGraph/screenProbeStage.cpp:L272-L336`. Формат SDF-атласа (16-битное расстояние, раскладка BVH) восстановлен по загрузчику и шейдеру, запекатели есть только в истории git (`6c977892`).
- Surface cache: до 16 карточек, тайл 8x8 (`assets_packs/screen_probes/shaders/indirectLighting/screenProbes/spSurfaceCards.glsl:L1-L20`); чтение с проекцией точки к нулевой изоповерхности (коррекция <= 0.5 вокселя) и сопоставлением по albedo/emissive/плоскости/нормали: `assets_packs/screen_probes/shaders/indirectLighting/screenProbes/spSdfCacheSample.glsl:L4-L23`.
- Релайт карточек: `assets_packs/screen_probes/shaders/indirectLighting/screenProbes/spSdfSurfaceRelight.comp.glsl:L17-L40`; видимость ламп - `spTraceSdfHit`: `assets_packs/screen_probes/shaders/indirectLighting/screenProbes/spSdfSurfaceLighting.glsl:L9-L12`; ламп не более 8: `src/engine/renderModule/renderGraph/screenProbeStage.cpp:L26`, `src/engine/renderModule/renderGraph/screenProbeStage.cpp:L696-L711`.
- Отбраковка теневых границ: если маска видимых теневых ламп отличается у любого из 4 соседей, альфа = 0 и читатель переходит на расчёт на попадание: `assets_packs/screen_probes/shaders/indirectLighting/screenProbes/spSdfSurfaceRelight.comp.glsl:L34-L39`, `assets_packs/screen_probes/shaders/indirectLighting/screenProbes/spSdfCacheSample.glsl:L18`.
- Глоссические отражения по SDF: 4 GGX-луча, как RT-вариант: `assets_packs/screen_probes/shaders/render/portable/glossySdfReflection.frag.glsl:L52-L106`.

## История изменений

- Закрыт вопрос о дальности `spTraceSdfHit` (см. Факты).

- Скрипты запекания `utils/assets/cook_scene_sdf.py` и `utils/assets/cook_surface_cache.py` удалены из дерева (коммит `6c977892`); их описание (кодирование расстояния, бюджеты 16384 треугольника/64 млн проверок, усечение 8 вокселями, знак по чётности пересечений) снято как не подтверждаемое кодом. Другого генератора SDF-атласа или карточек в `utils/`, `testModule/`, `src/engine` не найдено.
- Тестовые пайплайны `gi4-test-*.json` отсутствуют; ни один пайплайн в `assets/` и `assets_packs/` не задаёт `SdfAtlas`.
- Шейдеры: `production_assets/engine/shaders/indirectLighting/...` -> `assets_packs/screen_probes/shaders/indirectLighting/...`.
- Glossy-кэш RT не имеет отбраковки теневых границ: альфа всегда 1 (`assets_packs/raytracing/shaders/raytracing/glossySurfaceRelight.comp:L60`).

## Открытые вопросы

- Не подтверждено: как сегодня создаётся SDF-атлас и JSON карточек (формат известен только по загрузчику).
- Подозрения: `spSdfAmbient` не проверяет видимость неба (`assets_packs/screen_probes/shaders/indirectLighting/screenProbes/spSdfMarch.glsl:L237-L240`); бюджет 2 МиБ данных атласа ограничивает число регионов (сетка 64^3 = 1 МиБ); 96 шагов не хватает на скользящих лучах (порядка 6 градусов и меньше, оценка по формуле).
- Связанные страницы: [[screen-probe-gi]], [[ddgi]].
