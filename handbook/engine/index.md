# Справочник движка

Для первого запуска откройте [инструкцию по сборке](getting-started.md). Если программа уже запускается, выберите подсистему по тому, что хотите изменить или проверить.

## Подготовить приложение и данные

| Задача | Материалы |
|---|---|
| Выбрать конфигурацию и платформу | [CLI и CMake](reference/cli-cmake-env.md) · [Внешняя игра](../examples/external-game.md) · [OpenXR](core/openxr.md) |
| Найти файл и проверить поставку | [VFS](resources/vfs.md) · [Паки и форматы](resources/asset-pipeline.md) · [Валидация и импорт](resources/asset-validation.md) · [Доставка контента](resources/content-delivery.md) |
| Загрузить данные без остановки кадра | [Менеджеры ресурсов](resources/resource-managers.md) · [Задачи](core/tasks.md) · [Корутины](core/coroutines.md) |
| Создать компонент | [ECS](core/ecs.md) · [Объекты](core/objects-components.md) · [Рефлексия](foundation/reflection.md) · [Сериализация](foundation/serialization.md) |

## Проследить кадр

1. [App и Core](core/app-lifecycle.md) выбирают сцену и организуют шаги симуляции. [Сцены и префабы](core/scenes.md) задают состав мира.
2. [Ввод](core/input.md), [скрипты](gameplay/scripting.md), [ИИ и навигация](gameplay/ai.md) определяют действия. События можно услышать через [аудио](gameplay/audio.md).
3. [Физика 2D](simulation/physics2d.md), [физика 3D](simulation/physics3d.md), [автомобиль](simulation/vehicle.md) и [разрушение](simulation/destruction.md) меняют состояние. За позу отвечают [скелет](simulation/animation.md), [граф анимации](simulation/animation-graph.md) и [ragdoll](simulation/ragdoll.md).
4. [Рендер](rendering/architecture.md) исполняет [граф проходов](rendering/render-graph.md). Изучите [освещение](rendering/lighting-shadows-post.md), [GI и RT](rendering/gi-raytracing.md), [частицы](simulation/particles.md), [тайловые карты](rendering/tilemap.md) и [постобработку](rendering/post-processing.md).

## Проверить результат

- [Редактор](gameplay/editor.md) и [MCP](gameplay/editor-mcp.md) позволяют сопоставить данные файла с текущей сценой.
- [Профилирование](foundation/profiling.md) и [снимки кадра](gameplay/screenshots.md) помогают проверить измеримые последствия.
- [Практикум](../examples/index.md) содержит сценарии для самостоятельной работы. [Реестр подозрений](reference/suspected-defects.md) хранит наблюдения, которые ещё требуют воспроизведения.
