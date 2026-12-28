---
type: entity
title: Редактор и история команд
summary: Общая история Undo/Redo, объединение правок инспектора, сохранённая позиция и ревизия
tags: [gameplay]
created: 2026-11-08
updated: 2026-12-26
sources: [raw/research/09-ai-audio-network-editor-ui.md]
verified_at: ebeca4c9
---

# Редактор и история команд

Руководство — `handbook/engine/gameplay/editor.md`. Урок — `handbook/course/c7-gameplay/editor-commands.md`.

## Факты

- Точка входа передаёт `PlatformContext::createEditor` и хуки камеры. `Core` создаёт `EditorFrontend`. В `App::preUpdate` идут `beginFrame`, условный вызов `ViewHost::draw` и `EditorFrontend::draw(frame)` (`src/main.cpp:L12-L21`, `src/engine/coreModule/core/core.cpp:L566-L599`, `src/engine/coreModule/core/app.cpp:L241-L271`).
- `EditorRender::GlobalState` хранит `mSelection`, основной объект и `mCommandHistory`. При смене `scene.lifetime` редактор очищает историю и выбор (`src/engine/editorModule/editorRender.h:L30-L59`, `src/engine/editorModule/editorRender.cpp:L1672-L1677`). `SetSelection` фильтрует ID и выбирает последнюю цель как основную (`src/engine/editorModule/sceneEdits.cpp:L41-L66`).
- `ICommand` определяет `execute`, `undo` и `getName`. `CommandHistory` хранит вектор команд, индекс последней применённой команды, опциональный индекс сохранения и ревизию (`src/engine/editorModule/commandHistory.h:L19-L66`).
- `addCommand` сначала резервирует место, затем выполняет команду и передаёт её в `recordApplied`. Если действие уже выполнено, вызывающий код может сразу использовать `recordApplied`. После новой записи отсекается хвост Redo, потерянный индекс сохранения сбрасывается (`src/engine/editorModule/commandHistory.cpp:L6-L43`).
- Успешные Undo и Redo сдвигают индекс и увеличивают ревизию. `markSaved` тоже повышает ревизию. Меню вызывает его после `saveToFile`. `dirty` учитывает блокировку записей, отсутствие сохранённой позиции и несовпадение индексов (`src/engine/editorModule/commandHistory.cpp:L20-L23`, `src/engine/editorModule/commandHistory.cpp:L45-L59`, `src/engine/editorModule/menuBar.cpp:L234-L245`, `src/engine/editorModule/commandHistory.h:L49-L57`).
- `ReflectionChangePropertyCommand` хранит старое и новое значения в `Any`, ID объекта и слабую ссылку на время жизни сцены. При исполнении заново ищет компонент и вызывает `field.setter`. Истёкшая сцена или пропавший объект приводят к раннему возврату (`src/engine/editorModule/commandHistory.cpp:L61-L106`).
- В инспекторе первая правка поля записывается через `recordApplied`. Повторные изменения с тем же ID и ревизией обновляют финальное значение последней команды. Для `PointLight.Intensity` используется отдельный путь `changeIntensity` с проверкой объекта и значения (`src/engine/editorModule/componentInspectorWindow.cpp:L610-L632`, `src/engine/editorModule/componentInspectorWindow.cpp:L765-L785`, `src/engine/editorModule/api/lightEdit.cpp:L155-L166`).
- `SceneTransformTool` сохраняет снимок группы. При отпускании ручки записывается одна команда `Scene transform`. При отмене восстанавливаются исходные трансформации (`src/engine/editorModule/sceneTransformTool.cpp:L427-L470`, `src/engine/editorModule/sceneTransformTool.cpp:L924-L937`).
- `PREFABS::Command` хранит пару замыканий и проверяет доступность сцены. `alreadyApplied` пропускает первое исполнение. Так инспектор добавляет изменения привязок GUI-анимации (`src/engine/editorModule/prefabEditor.h:L36-L73`, `src/engine/editorModule/guiAnimationInspector.cpp:L44-L64`). Движение камеры из JSON-окна идёт через `CameraTransformCommand` (`src/engine/editorModule/cameraTransformEdit.cpp:L50-L58`).
- Вызовы MCP используют ту же историю. Дистанционный шаг требует совпадения владельца и `entryId` на текущей границе Undo/Redo (`src/engine/editorModule/editorRender.cpp:L856-L857`, `src/engine/editorModule/api/lightEdit.cpp:L232-L258`).

## История изменений

- `ebeca4c9`. Инспектор использует `mEditingField` и `mLastRevision`. Прежнее наблюдение о пустом `catch (...)` в combo снято. Ошибка `std::exception` теперь отображается через `mError` (`src/engine/editorModule/componentInspectorWindow.cpp:L725-L750`, `src/engine/editorModule/componentInspectorWindow.cpp:L850-L854`).
- `ebeca4c9`. Встроенное гизмо работает через `SceneTransformTool` внутри viewport. `DrawPhysicsDebug` вызывается из `EditorRender::draw` (`src/engine/editorModule/editorRender.cpp:L2014-L2025`, `src/engine/editorModule/editorRender.cpp:L2058-L2068`).
- `c5ac025c`. Добавлены граф GUI-анимаций и инспектор привязок. Редактор подключается к ядру через `EditorFrontend`.

## Связи

[[editor-mcp]], [[reflection-manager]], [[scene-manager]], [[json-views]].
