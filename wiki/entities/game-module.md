---
type: entity
title: Внешняя игра и GameModule
summary: Точка входа игры, монтирование, регистрация систем и вызов обновления
tags: [core]
created: 2026-12-26
updated: 2026-12-26
verified_at: ebeca4c9
---

# GameModule

- Для внешнего приложения настольной платформы `IKIGAI_GAME_PROJECT` заменяет `src/main.cpp` в цели `IkigaiEngine`. Отдельная точка входа тестов несовместима с этим вариантом (`CMakeLists.txt:L60-L70`).
- Контракт `GameModule` определяет `initialScene`, `mountContent`, `update`, `registerSystems` и `showDefaultViews` (`src/engine/coreModule/core/platformStartup.h:L21-L27`). `--scene` может изменить начальную сцену (`src/engine/coreModule/core/application.cpp:L111-L134`).
- В ветке loose assets наличие `mountContent` меняет набор стандартных корней. Обработчик вызывается после выбора источника контента, до чтения `render.json` (`src/engine/coreModule/core/core.cpp:L176-L188`, `src/engine/coreModule/core/core.cpp:L225-L244`).
- `registerSystems` вызывается для основного мира и для мира Play (`src/engine/coreModule/core/core.cpp:L477-L484`, `src/engine/coreModule/core/core.cpp:L607-L609`).
- Игра получает кадровое время в секундах. Отдельные ветки для обычной игры и Play видны в `src/engine/coreModule/core/app.cpp:L249-L258` и `src/engine/coreModule/core/app.cpp:L294-L324`.

**Вывод.** Система, которой важна частота физики, должна следовать фазе симуляции. Один вызов `update` не задаёт число таких шагов.

[Два файла внешней игры](../../handbook/examples/external-game.md) · [[app-lifecycle]] · [[virtual-file-system]] · [[ecs-world]]
