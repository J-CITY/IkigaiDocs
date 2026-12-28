---
type: entity
title: TileMapComponent и TileGrid
tags: [rendering]
created: 2026-12-26
updated: 2026-12-26
sources: []
verified_at: ebeca4c9
---

# Тайловые карты

Справочник `handbook/engine/rendering/tilemap.md`. Связано с [[game-renderer]], [[physics-world-2d]], [[script-runtime]] и [[navigation-astar]].

## Факты

- `render2dModule` содержит `geometry2d` и `tileGrid`. Экранный проход вызывает `drawWorld2D` в `renderModule`. `cmake/modules/render2dModule.cmake:L1-L5`, `src/engine/renderModule/gameRenderer.cpp:L4328-L4337`.
- `TileMapComponent` хранит атлас и сетку. Размер атласа задают `Columns` и `Rows`, размер сетки — `Width` и `Height`. `getDescriptor` возвращает актуальный массив клеток. `src/engine/coreModule/ecs/components/tileMapComponent.h:L12-L30`, `src/engine/coreModule/ecs/components/tileMapComponent.cpp:L12-L34`.
- ID 0 обозначает пустоту. Положительный ID выбирает `Tiles[id-1]`. `get` возвращает 0 за пределами карты, `blocked` считает такие координаты непроходимыми. `src/engine/render2dModule/tileGrid.cpp:L60-L72`.
- Маска соседей сравнивает ID. Биты 1, 2, 4, 8 соответствуют верху, правой стороне, низу и левой стороне. `Blob` учитывает диагонали при совпадении обеих примыкающих сторон. `src/engine/render2dModule/tileGrid.cpp:L9-L18`, `src/engine/render2dModule/tileGrid.cpp:L73-L86`.
- При загрузке для каждого тайла строится таблица выбора кадра на 256 масок. При изменении клетки пересобираются затронутые чанки 32×32. `paint` объединяет повторные запросы на пересборку. `src/engine/render2dModule/tileGrid.h:L52-L84`, `src/engine/render2dModule/tileGrid.cpp:L34-L58`, `src/engine/render2dModule/tileGrid.cpp:L87-L144`.
- `drawTiles` отсекает невидимые чанки и клетки, затем создаёт четырёхугольники с UV выбранного кадра. `src/engine/renderModule/renderer2D.cpp:L155-L170`, `src/engine/coreModule/ecs/components/spriteSheet.cpp:L36-L45`.
- `TileGrid::path` реализует A* с ценой входа в клетку. При разрешённых диагоналях используется октильная эвристика и запрещено срезать заблокированный угол. При движении по четырём сторонам используется манхэттенская эвристика. `src/engine/render2dModule/tileGrid.cpp:L149-L197`.
- `Collision=true` при включённой 2D-физике создаёт статические прямоугольники из горизонтальных серий твёрдых клеток. Ревизия сетки участвует в проверке актуальности тел. `src/engine/coreModule/ecs/systems/physics2dSystem.cpp:L40-L78`.
- Импортёр Tiled принимает конечную ортогональную карту с одним встроенным атласом. Для ненулевого GID вычисляется `gid - firstgid + 1`. Каждый слой становится отдельным объектом. `utils/tools/import_tiled.py:L22-L35`, `utils/tools/import_tiled.py:L58-L79`.

## Проверка

В слое **Stone terrace** сцены Lantern Terrace клетка (27, 0) имеет ID 1. Её соседи снизу и слева дают маску 12. Если кистью 1 заполнить (28, 0), маска станет 14. Подсказка в Tile painter показывает координаты, ID и маску. `assets_packs/demo_render2d/scenes/lantern-terrace.json:L540-L555`, `assets_packs/demo_render2d/scenes/lantern-terrace.json:L622-L630`, `assets_packs/demo_render2d/scenes/lantern-terrace.json:L670-L678`, `src/engine/editorModule/tilePainter.cpp:L143-L153`.

## Вывод

Выбор кадра меняет внешний вид клетки без изменения её ID и проходимости. Поэтому для диагностики маршрута проверьте ID и `Solid`, даже если две клетки выглядят одинаково.
