---
type: concept
title: Автоэкспозиция по гистограмме
summary: Измерение EV100, отсечение долей гистограммы и сглаживание экспозиции
tags: [rendering]
created: 2026-12-26
updated: 2026-12-26
verified_at: ebeca4c9
---

# Автоэкспозиция

## Факты из кода

- В графе `post-volumes` измеритель 32×18 хранит по четыре отсчёта, гистограмма — 64 интервала, итог — один тексель с историей (`assets_packs/post/renderPipeline/post-volumes.json:L13-L65`).
- `ExposureMeter` берёт логарифм яркости до добавления bloom. Для каждого интервала `ExposureHistogram` сохраняет долю и нормированную сумму EV (`assets_packs/post/shaders/render/portable/exposureMeter.frag.glsl:L7-L22`, `assets_packs/post/shaders/render/portable/exposureHistogram.frag.glsl:L7-L25`).
- `Average` берёт всю массу, `Histogram` учитывает пересечение интервала с заданными процентилями. `Manual` записывает коэффициент и обнуляет A. При автоматике RGBA означают множитель, текущий EV, цель EV и флаг 1 (`assets_packs/post/shaders/render/portable/autoExposure.frag.glsl:L25-L67`).
- Смена режима объёмом требует веса ≥ 0.5, непрерывные параметры смешиваются последовательно (`src/engine/coreModule/ecs/systems/postProcessVolumeSystem.cpp:L41-L75`).

## Вывод

Если канал B уже изменился, а G ещё нет, проверьте скорость адаптации и время кадра. Если изменился R при постоянном B, возможна смена компенсации. При сбросе истории G сразу принимает B.

[Урок C3.11](../../handbook/course/c3-shading/auto-exposure.md) · [Пример с двумя объёмами](../../handbook/examples/index.md) · [[game-renderer]]
