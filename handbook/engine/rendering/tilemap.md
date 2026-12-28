---
title: Тайловые карты и игровой 2D-рендеринг
description: TileGrid, автотайлинг, физика, навигация по клеткам, Tile painter и импорт Tiled
verified_at: ebeca4c9
---

# Тайловые карты и игровой 2D-рендеринг

## 1. Назначение и границы

Один `TileMapComponent` описывает прямоугольный слой с одним атласом. Для фона, пола и декора создайте отдельные объекты. Игровой код читает и меняет клетки через `TileGrid`. Визуализация, поиск пути и построение коллизий используют одну сетку. `src/engine/coreModule/ecs/components/tileMapComponent.h:L12-L30`, `src/engine/render2dModule/tileGrid.h:L52-L84`, `src/engine/coreModule/ecs/systems/physics2dSystem.cpp:L40-L78`.

В `render2dModule` находятся сетка, проекция на экран, повторение изображения и разрезание спрайтов на участки для NineSlice. Сборку геометрии и отправку в `VectorRenderer` выполняет `renderer2D.cpp` из `renderModule`. `cmake/modules/render2dModule.cmake:L1-L5`, `src/engine/render2dModule/geometry2d.h:L5-L27`, `src/engine/renderModule/renderer2D.cpp:L256-L307`.

## 2. Место в архитектуре

```mermaid
flowchart LR
    Tiled["Tiled JSON"] --> Import["import_tiled.py"]
    Import --> Scene["Сцена JSON"]
    Scene --> Component["TileMapComponent"]
    Component --> Grid["TileGrid"]
    Component --> Atlas["SpriteSheet"]
    Painter["Tile painter"] --> Grid
    Script["Lua / IkigaiScript"] --> Grid
    Grid --> Path["A* по клеткам"]
    Grid --> Physics["Статические тела 2D"]
    Grid --> Draw["drawTiles"]
    Atlas --> Draw
    Draw --> Batch["VectorRenderer"]
```

В начале экранного прохода движок вызывает `drawWorld2D`. Система выбирает активную 2D-камеру с наибольшим `Priority` и собирает видимые карты и спрайты с загруженным изображением. Сортировка стабильная, по `Layer`, затем `Order` и Y. Для карт ключ Y равен нулю. У спрайта с `YSort` берётся мировая координата объекта. `src/engine/renderModule/gameRenderer.cpp:L4328-L4342`, `src/engine/renderModule/renderer2D.cpp:L203-L249`.

## 3. Основные типы

| Тип | Роль |
|---|---|
| `TileMapComponent::Descriptor` | Пути к текстурам, размеры, порядок отрисовки, сетка и флаг коллизий. `src/engine/coreModule/ecs/components/tileMapComponent.h:L12-L53` |
| `Tile`, `TileRule` | Базовый кадр, анимация, проходимость, цена входа и правила выбора кадра. `src/engine/render2dModule/tileGrid.h:L9-L36` |
| `TileGrid` | Состояние клеток, маски соседства, редактирование и путь. `src/engine/render2dModule/tileGrid.h:L52-L84` |
| `TileChunk`, `TileQuad` | Прямоугольная область и список непустых клеток с выбранными кадрами. `src/engine/render2dModule/tileGrid.h:L37-L51` |
| `SpriteSheet` | Загрузка атласа и вычисление UV по номеру кадра. `src/engine/coreModule/ecs/components/spriteSheet.cpp:L7-L45` |

## 4. Потоки данных и последовательности вызовов

### 4.1 Три системы координат

- `Columns × Rows` задаёт число кадров в атласе. Нумерация начинается с нуля и идёт по строкам. Для кадра \(f\) столбец равен остатку от деления на `Columns`, строка — целой части частного. `src/engine/coreModule/ecs/components/spriteSheet.cpp:L36-L45`.
- `Width × Height` задаёт число клеток слоя. В `Cells` индекс равен `y * Width + x`. ID 0 означает пустую клетку, ID 1 выбирает `Tiles[0]`. За границей `get` возвращает 0, а `blocked` возвращает true. `src/engine/render2dModule/tileGrid.cpp:L60-L72`.
- `CellSize` задаёт шаг в локальных единицах. Левый верхний угол клетки находится в точке `(x * CellSize.X, y * CellSize.Y)`. Оси направлены вправо и вниз при единичном масштабе и нулевом повороте. `src/engine/renderModule/renderer2D.cpp:L46-L69`, `src/engine/renderModule/renderer2D.cpp:L155-L170`, `src/engine/render2dModule/geometry2d.cpp:L65-L74`.

### 4.2 Автотайлинг

`TileGrid::mask` сравнивает ID центральной клетки с соседями. Каждый совпавший сосед устанавливает свой бит. Режим `Cardinal` проверяет четыре стороны. В режиме `Blob` диагональ остаётся только при совпадении обеих примыкающих сторон. `src/engine/render2dModule/tileGrid.cpp:L9-L18`, `src/engine/render2dModule/tileGrid.cpp:L73-L86`.

| Направление | Вверх | Вправо | Вниз | Влево | Вверх вправо | Вниз вправо | Вниз влево | Вверх влево |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Бит | 1 | 2 | 4 | 8 | 16 | 32 | 64 | 128 |

При загрузке для каждого тайла строится таблица на 256 элементов. Правило `Mask` выбирает начальный `Frame` при точном совпадении. Остальные записи получают базовый кадр. Дубликаты и недопустимые маски отклоняются. `src/engine/render2dModule/tileGrid.cpp:L34-L53`, `src/engine/render2dModule/tileGrid.cpp:L87-L100`.

!!! info "Вывод"
    Пусть совпали верхний, правый и верхний правый соседи. Для `Cardinal` получаем 1 + 2 = 3. Для `Blob` получаем 1 + 2 + 16 = 19. Если убрать правый сосед, диагональный бит также исчезнет. Останется маска 1. Так край дорожки сохраняется даже при касании другой дорожки углом.

### 4.3 Редактирование и отрисовка

Сетка хранится целиком. При изменении клетки `set` увеличивает ревизию и пересобирает чанки, пересекающие окрестность 3×3. Размер чанка равен 32×32. Изменение в точке (31, 31) на карте 33×33 затрагивает четыре чанка. `paint` помечает затронутые чанки и пересобирает каждый один раз за вызов. `src/engine/render2dModule/tileGrid.h:L52-L70`, `src/engine/render2dModule/tileGrid.cpp:L101-L144`.

Рендерер пропускает пустые и невидимые чанки, а затем проверяет отдельные клетки. Видимый тайл добавляет четыре вершины и шесть индексов. Для анимации выбирается кадр по времени карты и `FPS`. Все экземпляры одного тайла на слое используют общую фазу. `src/engine/renderModule/renderer2D.cpp:L71-L91`, `src/engine/renderModule/renderer2D.cpp:L155-L170`, `src/engine/render2dModule/tileGrid.cpp:L145-L148`, `src/engine/coreModule/ecs/components/tileMapComponent.cpp:L36-L38`.

### 4.4 Свет и камера

`Camera2DComponent` задаёт центр и масштаб. При положительном `ReferenceHeight` масштаб равен `Zoom * viewportHeight / ReferenceHeight`. `PixelPerfect` округляет экранные координаты и масштаб при увеличении. `src/engine/renderModule/renderer2D.cpp:L228-L247`, `src/engine/render2dModule/geometry2d.cpp:L65-L71`.

Для `Lit=true` карта использует освещение своей группы `LightLayer`. В группу помещаются до восьми источников и 64 рёбер заслоняющей геометрии. `NormalMap` и `EmissionMap` должны совпадать с основным атласом по размеру и раскладке. `src/engine/renderModule/renderer2D.cpp:L33-L44`, `src/engine/renderModule/renderer2D.cpp:L172-L200`, `src/engine/renderModule/renderer2D.cpp:L264-L296`, `src/engine/coreModule/ecs/components/spriteSheet.cpp:L22-L34`.

### 4.5 Физика и поиск пути

Для физики включите `USE_PHYSICS_2D` при сборке и `Collision` у слоя. На фиксированном шаге последовательность соседних твёрдых клеток одной строки превращается в один статический прямоугольник. При смене ревизии, мира или позиции пересоздаются тела всего слоя. Требуется корневой объект без параллакса с единичным масштабом и осями вдоль X и Y. `cmake/Physics2D.cmake:L6-L10`, `src/engine/coreModule/ecs/systems/physics2dSystem.cpp:L40-L78`, `src/engine/coreModule/ecs/systems/physics2dSystem.cpp:L161-L181`.

`TileGrid::path` использует A* независимо от флага `Collision`. Клетки `Solid` блокируют маршрут. Стоимость входа равна `Cost` для обычного шага и `Cost × √2` для диагонального. Пустая клетка имеет цену 1. Диагональ требует свободных клеток по обе стороны угла. Поиск учитывает только выбранный слой. `src/engine/render2dModule/tileGrid.cpp:L69-L72`, `src/engine/render2dModule/tileGrid.cpp:L149-L197`.

## 5. Жизненный цикл

1. Подготовка сцены запрашивает изображения для основного атласа, нормалей и свечения. `src/engine/coreModule/core/sceneResourcePreparation.cpp:L123-L129`.
2. Компонент загружает атлас, проверяет параметры и перемещает `Cells` в `TileGrid`. Для пустого массива создаётся сетка из нулей. `src/engine/coreModule/ecs/components/tileMapComponent.cpp:L12-L28`.
3. Текущее состояние доступно через `grid().cells()`. При сохранении `getDescriptor()` копирует живой массив обратно в дескриптор. `src/engine/coreModule/ecs/components/tileMapComponent.cpp:L31-L34`.
4. Уничтожение `TileColliders` удаляет созданные тела, если физический мир ещё существует. `src/engine/coreModule/ecs/systems/physics2dSystem.cpp:L15-L27`.

## 6. Практические примеры

### 6.1 Закрыть разрыв в Lantern Terrace

Подключите настольный пак `demo_render2d` и его зависимость `render2d`. Запустите редактор с `--scene=scenes/lantern-terrace.json`. В сцене есть обычная камера и `Camera2DComponent`. Объект **Stone terrace** содержит сетку 48×6 с шагом 16 и атласом из двух кадров. `assets_packs/demo_render2d/pack.json:L1-L5`, `assets_packs/demo_render2d/scenes/lantern-terrace.json:L1-L50`, `assets_packs/demo_render2d/scenes/lantern-terrace.json:L515-L555`.

1. Откройте **Window → Tile painter**. Выберите **Stone terrace** и установите **Tile ID** в 1. Отключите **Flood fill**. При масштабе от 18 в клетках видны номера. `src/engine/editorModule/editorRender.cpp:L1956-L1960`, `src/engine/editorModule/tilePainter.cpp:L95-L118`, `src/engine/editorModule/tilePainter.cpp:L129-L140`.
2. Наведите курсор на клетку (27, 0). В подсказке ожидаются ID 1 и маска 12. Щёлкните левой кнопкой в (28, 0). Для (27, 0) ожидается маска 14, а для новой клетки — 8. `assets_packs/demo_render2d/scenes/lantern-terrace.json:L622-L630`, `assets_packs/demo_render2d/scenes/lantern-terrace.json:L670-L678`, `src/engine/editorModule/tilePainter.cpp:L143-L153`.
3. Заполните столбцы 28–30 в строках 0–3. Для клетки (28, 1) маска станет 15 и правило выберет кадр 1. Правой кнопкой можно взять ID под курсором. Кисть 0 стирает. Для отмены используйте **Ctrl+Z**. `assets_packs/demo_render2d/scenes/lantern-terrace.json:L552-L595`, `assets_packs/demo_render2d/scenes/lantern-terrace.json:L596-L886`, `src/engine/editorModule/tilePainter.cpp:L13-L38`, `src/engine/editorModule/tilePainter.cpp:L110-L115`.

!!! info "Вывод"
    До правки у (27, 0) есть соседи снизу и слева, поэтому маска равна 4 + 8. После первого мазка добавится бит 2. На верхней границе обе маски дают базовый кадр 0. Внутри мостовой правило 15 выбирает кадр 1, хотя ID клетки остаётся равным 1.

### 6.2 Управление из скрипта

В таблице `actor` обозначает объект с картой. Последний аргумент поиска разрешает диагональные переходы. Lua возвращает таблицу точек с полями `x` и `y`, IkigaiScript — список векторов. `src/engine/coreModule/scripting/luaGlobalsBinder.cpp:L80-L98`, `src/engine/coreModule/scripting/ikigaiScriptBinder.cpp:L122-L140`.

| Операция | Lua | IkigaiScript |
|---|---|---|
| Прочитать клетку | `Tiles.Get(actor, x, y)` | `actor.GetTile(x, y)` |
| Изменить клетку | `Tiles.Set(actor, x, y, id)` | `actor.SetTile(x, y, id)` |
| Найти путь | `Tiles.FindPath(actor, x, y, tx, ty, true)` | `actor.FindTilePath(x, y, tx, ty, true)` |

### 6.3 Проверить путь из C++

Для сетки 3×2 с `Cells = [1, 2, 1, 1, 1, 1]` задайте тайлу 1 цену 1, а тайлу 2 свойство `Solid=true`. Переменная `map` ссылается на такой `TileMapComponent`.

```cpp
auto& grid = map.grid();
const auto detour = grid.path({0, 0}, {2, 0});
grid.set({1, 0}, 1);
const auto direct = grid.path({0, 0}, {2, 0});
const auto saved = map.getDescriptor();
```

Ожидается пять точек в первом пути и три во втором. В `saved.Cells[1]` будет 1. Путь включает оба конца. Если цель заблокирована, возвращается пустой список. `src/engine/render2dModule/tileGrid.cpp:L149-L179`, `src/engine/coreModule/ecs/components/tileMapComponent.cpp:L31-L34`.

## 7. Конфигурация и импорт Tiled

### 7.1 Подготовка карты

Экспортируйте конечную ортогональную карту в JSON. Встройте один прямоугольный атлас без отступов, промежутков и смещения тайлов. Размер тайла должен совпадать с размером клетки. Используйте плоские слои `tilelayer` с массивами целых GID. `utils/tools/import_tiled.py:L22-L35`, `utils/tools/import_tiled.py:L58-L67`.

Из корня проекта запустите импорт. В примере используется атлас из `demo_render2d` с двумя кадрами по 16×16 пикселей. Передайте отдельный путь для новой сцены.

```powershell
python utils/tools/import_tiled.py map.tmj level.json --texture /textures/terrace/masonry.texture
```

Импортёр записывает виртуальный путь в поле `Texture`. Изображение и его дескриптор должны быть доступны через VFS. Укажите в `--texture` путь к ресурсу движка. Подключите сцену и атлас через подходящий пак. `utils/tools/import_tiled.py:L70-L91`, `assets_packs/demo_render2d/textures/terrace/masonry.texture:L1-L8`.

### 7.2 Что переносится

| Данные Tiled | Результат |
|---|---|
| `gid = 0` | Пустая клетка |
| `gid > 0` | ID равен `gid - firstgid + 1` |
| Свойства тайла `Solid`, `Cost` | Проходимость и цена входа |
| Последовательные кадры одинаковой длительности | `Frame`, `Frames`, `FPS = 1000 / duration` при длительности в миллисекундах |
| Свойство слоя `Collision` | Включение построения тел |
| Порядок, видимость, прозрачность и смещение слоя | `Layer`, `IsVisible`, `Tint.W` и позиция объекта |

Импортёр создаёт две камеры на одном объекте и по объекту на слой. В результате задан конвейер `/renderPipeline/vector-sdf.json`. `utils/tools/import_tiled.py:L36-L57`, `utils/tools/import_tiled.py:L58-L79`.

!!! info "Вывод"
    Для `firstgid=10` и двух кадров входной массив `[10, 11, 10, 10, 0, 10]` превращается в `[1, 2, 1, 1, 0, 1]`. Второй тайл имеет ID 2 и базовый кадр 1. Автотайлинг задаётся вручную в `Rules` после импорта.

## 8. Ограничения и типичные ошибки

- Передавайте `Cells` целиком или явно укажите `[]`. При пропуске поля дескриптор подставляет `[0]`, что подходит только для сетки 1×1. Лимит карты — 16 777 216 клеток, набора — 65 535 тайлов. `src/engine/coreModule/ecs/components/tileMapComponent.h:L47-L52`, `src/engine/render2dModule/tileGrid.cpp:L20-L33`.
- Для анимации проверьте `Frame + Frames <= Columns * Rows` и положительный `FPS` при нескольких кадрах. Это ограничение действует и для начального кадра каждого правила. `src/engine/render2dModule/tileGrid.cpp:L34-L47`.
- Импортёр отклоняет внешние наборы, групповые и объектные слои, перевёрнутые GID и анимации с разными длительностями. `utils/tools/import_tiled.py:L22-L35`, `utils/tools/import_tiled.py:L43-L51`, `utils/tools/import_tiled.py:L58-L67`.
- При большой карте учитывайте стоимость поиска. На каждый запрос A* выделяются массивы цен и родителей по числу клеток. `src/engine/render2dModule/tileGrid.cpp:L149-L165`.

## 9. Связанные уроки и страницы

- [Векторная графика и GUI](vector-graphics-gui.md)
- [Физика 2D](../simulation/physics2d.md)
- [Встраивание скриптов](../../course/c7-gameplay/script-embedding.md)
- [A* на поверхности и в объёме](../../course/c7-gameplay/navigation.md)
