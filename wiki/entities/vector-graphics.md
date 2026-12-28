---
type: entity
title: Векторная графика, SDF-текст и GUI
tags: [rendering, gameplay]
created: 2026-11-08
updated: 2026-11-24
sources: [raw/research/07-shading-lighting-gi.md, raw/research/04-render-frontend-graph.md]
verified_at: c5ac025c
---

# Векторная графика и GUI

Подробно: `handbook/engine/rendering/vector-graphics-gui.md`.

## Факты

- Типы пути/заливки/штриха и `GeometryOptions` (tolerance 0.35, aaWidth 1, maxVertices 65536): `src/engine/vectorGraphicsModule/vectorTypes.h:L35-L118`.
- Кубика делится по де Кастельжо до допуска и избытка длины, глубина <= 16: `src/engine/vectorGraphicsModule/geometry.cpp:L37-L48`; `flatten`: `src/engine/vectorGraphicsModule/geometry.cpp:L179-L220`.
- Заливка - отсечение ушей с бахромой AA шириной `aaWidth`; самопересечение -> `invalid_argument`: `src/engine/vectorGraphicsModule/geometry.cpp:L222-L290`. Штрих (колпачки, соединения, кольцо с перемычкой): `src/engine/vectorGraphicsModule/geometry.cpp:L292-L376`.
- `VectorRenderer` теперь в `renderModule/vectorGraphics`: `prepare` кэширует меш по сигнатуре (параметры + pixelScale), допуск `0.35/pixelScale`, pixelScale зажат в [0.001, 10000]: `src/engine/renderModule/vectorGraphics/vectorRenderer.cpp:L81-L244`. `enqueue` склеивает последовательные батчи (`src/engine/renderModule/vectorGraphics/vectorRenderer.cpp:L246-L279`), `flush` держит отдельный кэш батчей для экранного и мирового проходов, хэширует вершины и пересоздаёт меш при изменении: `src/engine/renderModule/vectorGraphics/vectorRenderer.cpp:L281-L339`.
- Обводка и тень ограничены `spread - 2` (`src/engine/renderModule/vectorGraphics/vectorRenderer.cpp:L225-L231`); раскладка использует `displayText()`.
- SDF-шрифт: FreeType `FT_RENDER_MODE_SDF`, при неудаче - растр, затем SDF; `spread` 2..32, страница 64..4096, до 128 страниц, R8: `src/engine/vectorGraphicsModule/text/fontResource.cpp:L25-L49`, `src/engine/vectorGraphicsModule/text/fontResource.cpp:L71-L149`. Раскладка: кернинг, перенос слов, выравнивание: `src/engine/vectorGraphicsModule/text/fontResource.cpp:L227-L333`.
- Шейдер: расстояние \(d=(255t-128)/128\cdot s\), \(a=\max(\tfrac12\mathrm{fwidth}(d),0.001)\), заливка/обводка/тень, премультиплированный выход: `assets/engine/shaders/render/portable/guiSdf.glsl:L2-L17`. Векторная геометрия: `assets/engine/shaders/render/portable/vector.frag.glsl:L6-L9`.
- `GameRenderer::renderGui` рисует спрайты, метки, Spine и векторные компоненты в одном потоке батчей; стадии `GUI` и `VECTOR_WORLD`: `src/engine/renderModule/gameRenderer.cpp:L1392-L1413`, `src/engine/renderModule/gameRenderer.cpp:L3333-L3529`.
- `GuiLayoutSystem` (теперь `src/engine/guiModule/`): измерение снизу вверх, расстановка сверху вниз, подпись по размерам детей; приоритет 5: `src/engine/guiModule/guiLayoutSystem.cpp:L146-L199`; `LayoutComponent`: `src/engine/coreModule/gui/components/spriteComponent.h:L722-L788`. Геометрия холстов/клипов/порядка - `src/engine/guiModule/guiGeometry.cpp:L12-L102`; новые системы `GuiInputSystem/WidgetSystem/FieldSystem/AnimationSystem` регистрируются в `src/engine/coreModule/core/core.cpp:L379-L383` (не разбирались). Рядом в `guiModule`: `GuiHelper` (`src/engine/guiModule/guiObject.h:L9-L21`), `Font`, `SpriteBatcher` (`src/engine/guiModule/spriteBatcher.h:L23-L60`).
- Компоненты: `SdfTextComponent`, `VectorShapeComponent`, `VectorPathComponent`, `VectorCanvasComponent`: `src/engine/coreModule/gui/components/vectorComponents.h:L9-L480`.
- Шрифт `.font` читает `FontLoader` (`PixelSize`, `Spread`, `PageSize`): `src/engine/resourceModule/fontManager.cpp:L25-L27`.

## История изменений

- Повторная сверка (HEAD `c5ac025c`): номера строк внутри `renderGui` уточнены (`:L3392-L3401`, `:L3407-L3413`, `:L3414-L3483`), `GuiLayoutSystem` в `core.cpp` на `:L379`.

- Коммит `8759b97a` («Update engine GUI», после снимка `3d53a5a6`) переписал начало `renderGui` (размер из окна, `GUI::canvasGeometry/drawOrder/clipBounds`) и добавил GUI-системы ввода/виджетов; страница сверена с ним по `renderGui` и строкам `gameRenderer.cpp`/`spriteComponent.h`/`vectorComponents.h`/`core.cpp`.
- `VectorRenderer` переехал из `vectorGraphicsModule/render` в `renderModule/vectorGraphics`; `GuiLayoutSystem`, `GuiHelper`, `Font`, `SpriteBatcher` вынесены из `coreModule` в `guiModule`; компоненты остались в `coreModule/gui/components`.
- `flush` получил раздельные кэши экранного/мирового прохода; `LayoutComponent` сместился с `L732-L798` на `L687-L753`.
- Шейдеры `sdfText`/`vector` лежат в `assets/engine/shaders/render/portable/`, а не в `production_assets`.
- В коде `spread` задаётся обоим модулям FreeType (`sdf` и `bsdf`), запасной путь - растр с SDF-конверсией: `src/engine/vectorGraphicsModule/text/fontResource.cpp:L47-L48`, `src/engine/vectorGraphicsModule/text/fontResource.cpp:L99-L107`.

## Открытые вопросы

- Подозрение (сохраняется): сигнатура кэша содержит `std::to_string(pixelScale)` (`src/engine/renderModule/vectorGraphics/vectorRenderer.cpp:L116`, `src/engine/renderModule/vectorGraphics/vectorRenderer.cpp:L161`) - при плавном зуме геометрия перестраивается каждый кадр.
- Подозрение (производительность): `positionLayout` выполняется каждый кадр для всех макетов (`src/engine/guiModule/guiLayoutSystem.cpp:L192-L197`).
- Хэш вершин батча считается каждый кадр (`src/engine/renderModule/vectorGraphics/vectorRenderer.cpp:L287-L297`).
- Связанные страницы: [[environment-runtime]], [[shader-pipeline]].
