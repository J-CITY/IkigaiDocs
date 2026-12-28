---
title: Векторная графика, SDF-текст и GUI
description: vectorGraphicsModule - тесселяция путей, заливки и штрихи, SDF-атлас шрифта FreeType, шейдер sdfText, компоненты GUI, GuiLayoutSystem, Spine и стадия отрисовки GUI
verified_at: c5ac025c
---

# Векторная графика, SDF-текст и GUI

## 1. Назначение и границы

Страница объединяет три связанные вещи: CPU-тесселяцию векторных фигур и путей (`vectorGraphicsModule`), текст на основе знаковых полей расстояний (SDF) и классический ECS-GUI (спрайты, метки, макеты, прокрутка, Spine) вместе с общей стадией отрисовки `GameRenderer::renderGui`. После рефакторингов код разложен так: геометрия и шрифты - `src/engine/vectorGraphicsModule/`; `VectorRenderer` (батчи и отрисовка) - в `src/engine/renderModule/vectorGraphics/`; сервисы GUI (`GuiLayoutSystem`, `GuiHelper`, растровый `Font`, `SpriteBatcher`) - в новом `src/engine/guiModule/`; сами GUI-компоненты остались в `src/engine/coreModule/gui/components/`. Отрисовка идёт через единый упорядоченный поток батчей `VectorRenderer`, которым пользуются и новые векторные компоненты, и старый GUI.

Вне страницы: ImGui-редактор ([editor](../gameplay/editor.md)), 2D-частицы ([particles](../simulation/particles.md)), общий граф кадра ([render-graph](render-graph.md)).

!!! warning "Не подтверждено"
    SVG-импорт, MSDF, текстовый шейпинг (HarfBuzz), радиальные градиенты, пунктир и самопересекающиеся заливки в коде не найдены; текущий парсер путей поддерживает только то, что описано в разделе 4.1.

## 2. Место в архитектуре

```mermaid
flowchart TD
    VC["VectorShape / VectorPath / SdfText<br/>ECS-компоненты"] --> PR["VectorRenderer::prepare<br/>кэш мешей по сигнатуре"]
    PR --> GEO["geometry.cpp<br/>flatten, fill, stroke"]
    PR --> FNT["FontResource<br/>SDF-атлас, layoutText"]
    SP["Sprite / Label / Spine"] --> SUB["submit-лямбда в renderGui"]
    SUB --> EQ["VectorRenderer::enqueue<br/>слияние батчей"]
    PR --> EQ
    EQ --> FL["VectorRenderer::flush<br/>хэш, меш, draw"]
    LAY["GuiLayoutSystem<br/>LayoutComponent"] -. позиции .-> SP
    ST["стадия GUI / VECTOR_WORLD"] --> SUB
```

Стадии pipeline: `GUI` вызывает `renderGui(scene)` (экранные элементы), `VECTOR_WORLD` вызывает `renderGui(scene, true)` (мировые холсты) (`src/engine/renderModule/gameRenderer.cpp:L1392-L1393`, `src/engine/renderModule/gameRenderer.cpp:L1412-L1413`); при желании `GUI` рисует и ImGui-слой редактора (`IncludeEditorUI`) (`src/engine/renderModule/gameRenderer.cpp:L1394-L1397`). Пример pipeline: `assets/engine/renderPipeline/vector-sdf.json` со стадиями `VectorClear` -> `VectorWorld` -> `VectorGUI` -> `Present`.

## 3. Основные типы

| Тип | Файл:строки | Роль |
|---|---|---|
| `Path`, `PathCommand`, `Contour` | `src/engine/vectorGraphicsModule/vectorTypes.h:L79-L113` | Команды пути и плоские контуры |
| `Paint`, `StrokeStyle`, `Vertex`, `Mesh` | `src/engine/vectorGraphicsModule/vectorTypes.h:L35-L73` | Градиент/цвет, параметры штриха, вершина с цветом и границами UV |
| `GeometryOptions` | `src/engine/vectorGraphicsModule/vectorTypes.h:L115-L118` | `tolerance` 0.35 px, `aaWidth` 1 px, `maxVertices` 65536 |
| `parsePath`, `flatten`, `fill`, `stroke` | `src/engine/vectorGraphicsModule/geometry.cpp:L129-L376` | Парсер SVG-подобных команд, аппроксимация кривых, заливка, штрих |
| `VectorContext` | `src/engine/vectorGraphicsModule/vectorContext.h:L17-L37` | Список команд рисования со стеком клипов |
| `VectorRenderer` | `src/engine/renderModule/vectorGraphics/vectorRenderer.h:L33-L105` | Кэш геометрии и текста, слияние батчей, отрисовка |
| `FontResource`, `layoutText` | `src/engine/vectorGraphicsModule/text/fontResource.h:L20-L79` | SDF-атлас FreeType и раскладка текста |
| `SdfTextComponent` | `src/engine/coreModule/gui/components/vectorComponents.h:L9-L132` | Текст с обводкой и тенью (раскладка берёт `displayText()`, а не сырое `Text`, `src/engine/renderModule/vectorGraphics/vectorRenderer.cpp`) |
| `VectorShapeComponent`, `VectorPathComponent` | `src/engine/coreModule/gui/components/vectorComponents.h:L133-L417` | Фигуры (прямоугольник, эллипс, сектор) и произвольные пути |
| `VectorCanvasComponent` | `src/engine/coreModule/gui/components/vectorComponents.h:L418-L480` | Холст: мировое/экранное пространство, порядок, DPI |
| `LayoutComponent` | `src/engine/coreModule/gui/components/spriteComponent.h:L722-L788` | Автомакет детей (горизонтальный/вертикальный) |
| `GuiLayoutSystem` | `src/engine/guiModule/guiLayoutSystem.h:L6-L10` | ECS-система решателя макета (перенесена из `coreModule/ecs/systems`) |
| `SpriteBatcher` | `src/engine/guiModule/spriteBatcher.h:L23-L60` | Пакетная отправка спрайтовых квадов (отдельный от `VectorRenderer` путь, вынесенный из `spriteComponent`) |
| `SpineComponent`, `SpineController` | `src/engine/coreModule/gui/components/spriteComponent.h:L454-L516`, `src/engine/renderModule/spine/spineDrawable.h:L56-L98` | Спайновая анимация |
| `GameRenderer::renderGui` | `src/engine/renderModule/gameRenderer.cpp:L3333-L3529` | Обход объектов, сортировка, клипы, отправка батчей |
| `sdfText.frag.glsl`, `sdfText.vert.glsl`, `vector.frag.glsl` | `assets/engine/shaders/render/portable/` | Шейдеры SDF-текста и векторной геометрии |

## 4. Потоки данных и последовательности вызовов

```mermaid
sequenceDiagram
    participant R as renderGui
    participant P as VectorRenderer::prepare
    participant G as geometry (flatten/fill/stroke)
    participant F as FontResource/layoutText
    participant E as enqueue
    participant X as flush
    R->>R: sort(объекты по (SortingLayer, Order))
    loop по объектам
        R->>R: клип по предкам (ClipComponent) -> Scissor
        R->>R: Sprite/Label/Spine -> submit -> enqueue
        R->>P: prepare(object, pixelScale)
        P->>G: если сигнатура изменилась
        P->>F: layoutText + pageTexture (SDF)
        P-->>R: PreparedDraw[]
        R->>E: вершины в мировом/экранном пространстве
    end
    R->>X: flush: хэш батча -> меш -> draw
```

### 4.1 Геометрия

**Парсер.** `parsePath(text)` заменяет запятые пробелами и читает SVG-подобные операторы через `istringstream` (`src/engine/vectorGraphicsModule/geometry.cpp:L129-L177`); команды `Move/Line/Quadratic/Cubic/Close` (`src/engine/vectorGraphicsModule/vectorTypes.h:L79`). Фигуры строятся хелперами `rectangle`, `roundedRectangle`, `ellipse` (`src/engine/vectorGraphicsModule/geometry.cpp:L378-L461`).

**Flatten.** Квадратичные кривые конвертируются в кубические с контрольными точками на \(2/3\), кубика рекурсивно делится по де Кастельжо до достижения допуска. Критерий остановки - расстояние контрольных точек до хорды не более `tolerance` **и** «избыток длины» ломаной над хордой не более `tolerance` (последнее ловит коллинеарные кривые с разворотом), либо глубина 16 (`src/engine/vectorGraphicsModule/geometry.cpp:L37-L48`, `:L179-L220`). Превышение `maxVertices` бросает `std::length_error`.

```cpp
// src/engine/vectorGraphicsModule/geometry.cpp:L40-L43
		// Distance to the chord alone misses collinear curves that reverse direction.
		float excess = length(b - a) + length(c - b) + length(d - c) - length(d - a);
		if (depth >= 16 || (std::max(distanceToLine(b, a, d), distanceToLine(c, a, d)) <= o.tolerance && excess <= o.tolerance)) {
			p.push_back(d);
```

**Заливка.** `fill` триангулирует замкнутый контур отсечением ушей: для каждой вершины проверяется, что угол выпуклый и ни одна другая вершина не лежит внутри треугольника; вырожденные коллинеарные вершины удаляются. Если ухо не найдено, бросается `std::invalid_argument("Unsupported self-intersecting or degenerate fill contour")` (`src/engine/vectorGraphicsModule/geometry.cpp:L222-L270`). Сложность \(O(n^3)\) в худшем случае (поиск уха по \(n\) вершинам, проверка по \(n\)), что приемлемо для UI-фигур, но не для тысяч вершин. Антиалиасинг - геометрический: по контуру строится внешняя «бахрома» шириной `aaWidth` с нулевой альфой; смещение вершины по биссектрисе \(\mathbf n_1+\mathbf n_2\) с делителем \(\mathbf n_2\cdot(\mathbf n_1+\mathbf n_2)\) и ограничением \(4\,\text{aa}\) (`:L271-L290`).

**Штрих.** `stroke` строит левую и правую стороны обхода со скруглениями и мitr-соединениями, добавляет круглые/квадратные колпачки; замкнутый выпуклый контур использует внутреннее смещение `convexInset`, иначе кольцо «сшивается» перемычкой между границами (без AA на перемычке), и добавляются бахромы на обеих границах (`src/engine/vectorGraphicsModule/geometry.cpp:L292-L376`). Если внутренний контур вырождается, штрих заменяется заливкой.

!!! abstract "Теория"
    Отсечение ушей - Meisters, *Polygons have ears*, American Mathematical Monthly, 1975; адаптивное деление кривых Безье - классический алгоритм де Кастельжо. Геометрический AA через бахрому - распространённая альтернатива MSAA для UI.

### 4.2 `VectorRenderer`

`prepare(object, pixelScale, renderer)` для объекта с `VectorShapeComponent`, `VectorPathComponent` или `SdfTextComponent` возвращает `PreparedDraw` (меш, текстура, признак SDF, эффекты). Ключевые решения (`src/engine/renderModule/vectorGraphics/vectorRenderer.cpp:L81-L244`):

- Допуск зависит от масштаба: `GeometryOptions { .35f / pixelScale, 1.f / pixelScale }` - в экранных пикселях допуск постоянен (`src/engine/renderModule/vectorGraphics/vectorRenderer.cpp:L84`); сам `pixelScale` зажимается в `[0.001, 10000]` (`src/engine/renderModule/vectorGraphics/vectorRenderer.cpp:L83`). Масштаб входит в сигнатуру кэша, поэтому при непрерывном зуме геометрия перестраивается.
- Кэш по указателю на компонент: `mComponents[component]` с ключом-сигнатурой (параметры + масштаб, для `PathAsset` ещё и время записи файла) (`src/engine/renderModule/vectorGraphics/vectorRenderer.cpp:L116-L170`); устаревшие записи удаляются через 2 кадра (`flush`, `src/engine/renderModule/vectorGraphics/vectorRenderer.cpp:L330-L331`).
- Ошибки ввода (плохая команда пути) печатаются один раз на сигнатуру, а последняя валидная геометрия остаётся (`src/engine/renderModule/vectorGraphics/vectorRenderer.cpp:L114`, `src/engine/renderModule/vectorGraphics/vectorRenderer.cpp:L148-L156`).
- Размер объекта (`setLocalSize`) обновляется по ограничивающему прямоугольнику меша (`src/engine/renderModule/vectorGraphics/vectorRenderer.cpp:L109-L110`), что позволяет `GuiLayoutSystem` работать с векторами.

`VectorContext::drawPath` последовательно добавляет заливку замкнутых контуров и штрих в единый `DrawCommand`, соблюдая стек клипов (`src/engine/vectorGraphicsModule/vectorContext.cpp:L21-L41`).

### 4.3 SDF-шрифт

`FontResource` создаётся из байтов TTF с `FontOptions {pixelSize 48, spread 8, pageSize 512, fallback 0xFFFD}`; допустимы `pixelSize` 8..512, `spread` 2..32, `pageSize` 64..4096; шрифт обязан быть масштабируемым (`src/engine/vectorGraphicsModule/text/fontResource.cpp:L25-L49`). Параметры `spread` задаются обоим модулям FreeType (`sdf` и `bsdf`).

Растеризация глифа (`glyph`, `src/engine/vectorGraphicsModule/text/fontResource.cpp:L71-L149`):

1. Поиск индекса по символу, затем по `fallback`, затем по `?`.
2. `FT_Load_Glyph` без хинтинга и растров, `FT_Render_Glyph(FT_RENDER_MODE_SDF)`. Если рендер из контуров не удался (перекрывающиеся контуры), глиф рендерится обычным растром и затем конвертируется в SDF (`src/engine/vectorGraphicsModule/text/fontResource.cpp:L99-L107`). Пробельные глифы без контура получают метрики без места в атласе (`src/engine/vectorGraphicsModule/text/fontResource.cpp:L94-L98`).
3. Укладка в «полки» страниц одноканального атласа (`R_INT`); страница расширяется до 128 страниц, глиф шире страницы - `std::length_error` (`src/engine/vectorGraphicsModule/text/fontResource.cpp:L110-L145`). Первый ряд и столбец страницы сдвинуты на 1 пиксель, между глифами 1 пиксель.
4. Кэш по кодовой точке и по индексу глифа; доступ под `std::mutex` (`src/engine/vectorGraphicsModule/text/fontResource.cpp:L72`).

Текстуры страниц на GPU создаются заново при смене ревизии страницы, а не изменяются на месте, чтобы не трогать текстуры, на которые ссылаются команды прошлых кадров (`src/engine/renderModule/vectorGraphics/vectorRenderer.cpp:L51-L79`).

`layoutText` декодирует UTF-8, применяет кернинг (`FT_Get_Kerning`), перенос по словам с откатом к переносу по символам для слишком длинных слов, выравнивание Left/Center/Right и межстрочный интервал; результат - набор `TextRun` (по странице атласа) с квадами (`src/engine/vectorGraphicsModule/text/fontResource.cpp:L227-L333`).

### 4.4 Шейдер `sdfText`

Значение текстуры кодирует расстояние до контура: \(d=\dfrac{255\,t-128}{128}\cdot s\), где \(t\in[0,1]\) - канал R, \(s\) - spread в пикселях генерации; 128 соответствует контуру (`assets/engine/shaders/render/portable/guiSdf.glsl:L2-L5`). Ширина сглаживания \(a=\max(\tfrac12\,\mathrm{fwidth}(d),0.001)\), заливка \(\mathrm{smoothstep}(-a,a,d)\), обводка \(\mathrm{smoothstep}(-a,a,d+w_o)\), тень - то же поле, смещённое в UV (`assets/engine/shaders/render/portable/guiSdf.glsl:L7-L11`). Композиция премультиплицированная: заливка, обводка (разность масок) и тень под ними (`assets/engine/shaders/render/portable/guiSdf.glsl:L12-L16`). Вне границ глифа (`GlyphBounds` из `uvMin/uvMax`, передаются через атрибуты `AtlasMin/AtlasMax`) расстояние принудительно «далеко снаружи», что исключает проникновение соседних глифов атласа (`assets/engine/shaders/render/portable/guiSdf.glsl:L2-L5`; `assets/engine/shaders/render/portable/sdfText.vert.glsl:L10`).

```glsl
// assets/engine/shaders/render/portable/guiSdf.glsl:L7-L11
    float d = distanceAt(uv, metrics.x);
    float aa = max(fwidth(d) * 0.5, 0.001);
    float fill = smoothstep(-aa, aa, d);
    float outline = smoothstep(-aa, aa, d + metrics.y);
    float shadow = smoothstep(-aa, aa, distanceAt(uv - metrics.zw, metrics.x));
```

Параметры обводки и тени кладутся в UBO `engine_Sdf` и ограничены `spread - 2` в единицах атласа, чтобы эффект не выходил за поле расстояний (`src/engine/renderModule/vectorGraphics/vectorRenderer.cpp:L225-L231`). Фигуры рисуются шейдером `vector.frag.glsl` (`texture * Tint`, премультиплицирование) (`assets/engine/shaders/render/portable/vector.frag.glsl:L6-L9`) с блендингом `ONE, ONE_MINUS_SRC_ALPHA` (`src/engine/renderModule/gameRenderer.cpp:L3522-L3525`).

!!! abstract "Теория"
    Текст через поля расстояний - Green, *Improved Alpha-Tested Magnification for Vector Textures and Special Effects*, SIGGRAPH 2007 (Valve). Урока в курсе нет; тема смежная с [sdf-tracing](../../course/c4-rt-gi/sdf-tracing.md) только по названию.

Пример `.font` (путь `assets/engine/fonts/default-sdf.font`; ключи читает `FontLoader`, `src/engine/resourceModule/fontManager.cpp:L25-L27`):

```json
{"File":"/fonts/a_AlternaSw.TTF","PixelSize":48,"Spread":8,"PageSize":512,"Fallback":65533}
```

### 4.5 Отрисовка и слияние батчей

`enqueue` присоединяет геометрию к последнему батчу, если совпадают текстура, шейдер, проекция, блендинг, глубина, клип, признак SDF и эффекты; иначе открывает новый батч (`src/engine/renderModule/vectorGraphics/vectorRenderer.cpp:L246-L279`). Такая «упорядоченная» склейка сохраняет порядок рисования, но означает, что чередование текстур ломает батчи. `flush` держит отдельный кэш батчей для экранного и мирового проходов (`mBatchCaches[mWorld ? 1 : 0]`), хэширует вершины, индексы, проекцию и эффекты каждого батча (FNV-1a) и пересоздаёт GPU-меш и UBO только при изменении хэша, затем выставляет шейдер, глубину, culling `NONE`, блендинг, ножницы и рисует (`src/engine/renderModule/vectorGraphics/vectorRenderer.cpp:L281-L326`).

!!! note "Нюанс"
    Хэш считается по всем вершинам каждого батча каждый кадр (`src/engine/renderModule/vectorGraphics/vectorRenderer.cpp:L287-L297`): это \(O(V)\) на CPU независимо от того, менялась ли геометрия. Для небольшого UI дёшево, для тысяч вершин - заметно.

`renderGui` (`src/engine/renderModule/gameRenderer.cpp:L3333-L3529`) последовательно:

1. Выбирает размер GUI: для экранного прохода - размер окна в пикселях (`mContext.window->getPixelSize()`), для мирового - `ViewportSize`; строит ортографическую проекцию по нему и коэффициент `targetScale` (render size / размер окна); для не-OpenGL бэкендов корректирует глубину `correction(2,2) = correction(2,3) = .5` (`src/engine/renderModule/gameRenderer.cpp:L3342-L3354`).
2. Для каждого активного объекта получает `GUI::canvasGeometry` (ближайший `VectorCanvasComponent`: мировое/экранное пространство, `DepthTest`, слой, порядок, поправка `DpiScale`) и `GUI::drawOrder` (`(SortingLayer, Order холста + Order компонента)`), затем `stable_sort` (`src/engine/renderModule/gameRenderer.cpp:L3392-L3401`, `src/engine/guiModule/guiGeometry.cpp:L12-L57`). Эти функции вынесены в `src/engine/guiModule/guiGeometry.cpp`.
3. Для каждого объекта `GUI::clipBounds` пересекает прямоугольники всех `ClipComponent` предков (с проекцией в экран для мировых холстов); пустое пересечение пропускает объект, иначе формируется `Scissor`, масштабированный на `targetScale` (`src/engine/renderModule/gameRenderer.cpp:L3407-L3413`, `src/engine/guiModule/guiGeometry.cpp:L67-L102`).
4. Рисует 2D-частицы (с `flushPending`, чтобы сохранить порядок), затем спрайт, метку (растровая `Font` из `guiModule` через FreeType), Spine (`src/engine/renderModule/gameRenderer.cpp:L3414-L3483`).
5. Для векторных компонентов вычисляет `pixelScale`, зовёт `prepare`, преобразует вершины матрицей объекта (с инверсией Y в мировом пространстве) и кладёт цвет в `m_Weights`, границы UV - в `normal` и `tangent` (`src/engine/renderModule/gameRenderer.cpp:L3487-L3527`); в конце `flush` (`src/engine/renderModule/gameRenderer.cpp:L3528`).

### 4.6 GUI-компоненты

Классический GUI - набор компонентов (`src/engine/coreModule/gui/components/spriteComponent.h`): `RootGuiComponent` (L40), `ColorComponent` (L71), `SpriteComponent` (L111), `LabelComponent` (L397), `SpineComponent` (L454), `InteractionComponent` (L517), `ClipComponent` (L613), `ScrollComponent` (L664), `LayoutComponent` (L722). Хелперы создания объектов - `GuiHelper::CreateSprite/Label/Scroll/Clip/Layout/Button/SdfLabel/VectorShape/VectorPath/VectorCanvas` (`src/engine/guiModule/guiObject.h:L9-L21`). Спрайт рисуется как квад с UV из атласа; UV по Y инвертируется, так как декодеры хранят изображения снизу вверх (`src/engine/renderModule/gameRenderer.cpp:L3436-L3440`).

**Spine.** `SpineController` владеет скелетом, атласом и `SkeletonDrawable`; `renderGui` подставляет в `drawable->submit` лямбду, которая собирает вершины с PMA-цветом (`alpha` умножается только при `usePremultipliedAlpha`) и отправляет их через `submit` с блендингом из состояния Spine (`src/engine/renderModule/gameRenderer.cpp:L3465-L3483`; `src/engine/renderModule/spine/spineDrawable.h:L101-L153`).

### 4.7 `GuiLayoutSystem`

После коммита «Update engine GUI» рядом с ней в `Core::Core` регистрируются `GuiInputSystem`, `GuiWidgetSystem`, `GuiFieldSystem`, `GuiAnimationSystem` (`src/engine/coreModule/core/core.cpp:L379-L383`; виджеты, ввод, поля и анимации GUI на странице не разбираются). `GuiLayoutSystem` зарегистрирована в `Core::Core` (`src/engine/coreModule/core/core.cpp:L379`), приоритет 5, эксклюзивный батч, читает и пишет `LayoutComponent` (`src/engine/guiModule/guiLayoutSystem.cpp:L146-L154`). Алгоритм `onUpdate` (`src/engine/guiModule/guiLayoutSystem.cpp:L156-L199`):

1. Собрать видимые `LayoutComponent` с глубиной в иерархии.
2. **Снизу вверх** (по убыванию глубины): если макет «грязный» или изменилась сигнатура (хэш типа, выравнивания, смещений, числа и размеров видимых детей) - перемерить: сумма размеров вдоль главной оси плюс зазоры `(n-1)*gap`, максимум по поперечной (`measureLayout`, `src/engine/guiModule/guiLayoutSystem.cpp:L79-L109`).
3. **Сверху вниз** (по возрастанию глубины): при расхождении сигнатуры перемерить, затем разложить детей `positionLayout`: курсор вдоль главной оси, поперечное смещение по `Alignment` (START/CENTER/END) плюс сдвиг; результат записывается в `setLocalPosition` (`src/engine/guiModule/guiLayoutSystem.cpp:L111-L143`, `src/engine/guiModule/guiLayoutSystem.cpp:L192-L197`).

Размер дочернего элемента определяется каскадом: содержимое вложенного макета -> `LocalSize` трансформа -> размер `InteractionComponent` -> `ScrollComponent` -> `VectorShapeComponent::Size` (`src/engine/guiModule/guiLayoutSystem.cpp:L14-L34`).

!!! note "Нюанс"
    `positionLayout` выполняется для всех макетов каждый кадр, даже если ничего не изменилось (`src/engine/guiModule/guiLayoutSystem.cpp:L192-L197`): кэшируется только измерение, но не расстановка. Для статических UI это лишние записи `setLocalPosition`.

## 5. Жизненный цикл ключевых объектов

- Запись `ComponentCache` создаётся при первом `prepare` и живёт, пока компонент рисуется; не виденная 2 кадра - удаляется (`src/engine/renderModule/vectorGraphics/vectorRenderer.cpp:L330-L331`). `FontCache` держит страницы GPU по ревизиям.
- `FontResource::reload` увеличивает ревизию, что сбрасывает страницы и заставляет `SdfTextComponent` перекладывать текст (`src/engine/vectorGraphicsModule/text/fontResource.cpp:L51-L61`; ключ кэша содержит `font->revision()`, `src/engine/renderModule/vectorGraphics/vectorRenderer.cpp:L203-L206`).
- `LayoutComponent` хранит `mContentSize`, `mDirty` и `mLastSignature`; `markDirty()` принудительно запускает пересчёт (`src/engine/coreModule/gui/components/spriteComponent.h:L722-L740`).

## 6. Практические примеры

Создание векторной фигуры из C++ через хелпер: `GuiHelper::CreateVectorShape(name, size, shape)`; создание SDF-метки: `GuiHelper::CreateSdfLabel(name, text, "/fonts/default-sdf.font")` (`src/engine/guiModule/guiObject.h:L16-L18`). Дескриптор `SdfTextComponent` в JSON: ключи `Text`, `Font`, `Size`, `WrapWidth`, `Alignment`, `LetterSpacing`, `LineSpacing`, `Color`, `OutlineWidth`, `OutlineColor`, `ShadowOffset`, `ShadowColor`, `Order` (`src/engine/coreModule/gui/components/vectorComponents.h:L30-L43`). Команды пути: `"M 0 60 C 30 -40 90 160 140 60"` (значение по умолчанию `VectorPathComponent`, `src/engine/coreModule/gui/components/vectorComponents.h:L298`).

## 7. Конфигурация

- Параметры шрифта: `PixelSize`, `Spread`, `PageSize`, `Fallback` в `.font`.
- Холст: `WorldSpace`, `DepthTest`, `SortingLayer`, `Order`, `DpiScale` (`src/engine/coreModule/gui/components/vectorComponents.h:L423-L427`). `DpiScale` масштабирует содержимое вокруг корня холста (экранный холст - в плоскости экрана, мировой - `root * scale * inverse(root)`) (`src/engine/guiModule/guiGeometry.cpp:L23-L39`).
- Форма `Shape`: 0 прямоугольник, 1 скруглённый, 2 круг, 3 эллипс, 4 сектор/дуга, 5 произвольный путь из `Points` (`src/engine/renderModule/vectorGraphics/vectorRenderer.cpp:L121-L145`).
- Переменная окружения `IKIGAI_VECTOR_STATS` - печать статистики батчей.

## 8. Ограничения и типичные ошибки

- Заливка не поддерживает самопересечения и отверстия (бросается исключение, ошибка печатается один раз) (`src/engine/vectorGraphicsModule/geometry.cpp:L267-L270`).
- Нет пунктира, радиальных градиентов и MSDF; градиент линейный (`Paint::at`, `src/engine/vectorGraphicsModule/vectorTypes.h:L35-L44`).
- Шрифт ограничен 128 страницами атласа и размером глифа не более страницы (`src/engine/vectorGraphicsModule/text/fontResource.cpp:L110-L121`).
- Фоновый поток не используется: тесселяция и раскладка текста выполняются в кадре рендера при изменении сигнатуры.

!!! bug "Подозрение"
    Сигнатура кэша включает `std::to_string(pixelScale)` (`src/engine/renderModule/vectorGraphics/vectorRenderer.cpp:L116`, `src/engine/renderModule/vectorGraphics/vectorRenderer.cpp:L161`), то есть шестизначное десятичное округление масштаба. При плавном зуме или анимации масштаба геометрия перестраивается на каждом кадре; допустимо ли это для крупных путей - не измерялось.

## 9. Связанные уроки курса

- [Вектора и матрицы](../../course/c0-math/vectors-matrices.md) (проекции, обход пространств)
- [Кривые](../../course/c0-math/curves.md) (Безье, де Кастельжо)
- [Скиннинг](../../course/c6-simulation/skinning.md) (смежно со Spine)
