---
type: entity
title: JSON views (imguiViewsModule)
summary: Загрузка окон из VFS, контроллеры, состояние редактирования и перезагрузка
tags: [gameplay]
created: 2026-11-08
updated: 2026-12-26
sources: [raw/research/09-ai-audio-network-editor-ui.md]
verified_at: ebeca4c9
---

# JSON views

Руководство — `handbook/engine/gameplay/editor.md`, разделы 4.6–4.8.

## Факты

- `USE_JSON_VIEWS` по умолчанию включён и задаётся независимо от `USE_EDITOR`. `ViewHost` компилируется при `USE_JSON_VIEWS && !defined(OCULUS)` (`cmake/JsonViews.cmake:L2-L6`, `src/engine/imguiViewsModule/viewHost.h:L1-L3`).
- `Core` внедряет в `ViewHost` перечисление файлов `/ui/windows/*.json`, чтение через `getLiveFile` и опциональный исполнитель. Если присутствует редактор, он регистрирует собственные представления (`src/engine/coreModule/core/core.cpp:L566-L599`). В `App::preUpdate` отрисовка требует редактора или стандартных окон без пользовательского `game.update`, а также отсутствия Play и блокировки редактирования (`src/engine/coreModule/core/app.cpp:L241-L253`).
- `ViewHost::pollSources` планирует периодическую проверку с интервалом в одну секунду. При наличии исполнителя задача собирает пути и содержимое. UI-поток разбирает JSON и меняет контроллеры. Явный запрос перезагрузки выполняется синхронно (`src/engine/imguiViewsModule/viewHost.cpp:L83-L138`).
- `scan` пропускает исключённые представления и удаляет исчезнувшие окна. Новая ошибка открывает менеджер. F8 переключает **UI Views**, кнопка **Reload views** запрашивает перечитывание. Владелец управляемого окна сам выбирает момент отрисовки (`src/engine/imguiViewsModule/viewHost.cpp:L52-L80`, `src/engine/imguiViewsModule/viewHost.cpp:L140-L178`, `src/engine/imguiViewsModule/viewHost.h:L43-L50`).
- `ViewStore::reload` сравнивает JSON и скрипт, проверяет уникальность `id` и создаёт контроллер. После проверки виджетов и привязок переносит `open`, завершает активные правки исправного экземпляра, вызывает `activate` и заменяет окно. При `std::exception` сохраняется старый экземпляр и записывается ошибка (`src/engine/imguiViewsModule/viewStore.cpp:L34-L88`). Формат требует `version: 1` (`src/engine/imguiViewsModule/view.cpp:L243-L249`).
- `ViewRenderer` запоминает `before` при активации или первом изменении. Каждое изменение вызывает `set` и `onChange`. При завершении `finishEdit` сравнивает значения и при различии вызывает заданный `commit` и `onCommit` (`src/engine/imguiViewsModule/viewRenderer.cpp:L151-L160`, `src/engine/imguiViewsModule/viewStore.cpp:L5-L18`).
- `Controller` содержит свойства, команды с типизированными аргументами и подписки с RAII (`src/engine/imguiViewsModule/view.h:L31-L88`). Lua получает собственный `sol::state` и таблицу `Host`. IkigaiScript получает модуль `Host` с `Get`, `Set` и `Call`. Каждый backend требует соответствующего флага сборки (`src/engine/imguiViewsModule/scriptViewController.cpp:L81`, `src/engine/imguiViewsModule/scriptViewController.cpp:L138-L140`, `src/engine/imguiViewsModule/scriptViewController.cpp:L229-L245`, `src/engine/imguiViewsModule/scriptViewController.cpp:L264-L285`).
- Нативный контроллер `camera` предоставляет `camera.move` и `camera.rotate`. В editor-сборке точка входа подключает проверку блокировки и запись трансформации в историю (`src/engine/coreModule/core/cameraUiBindings.cpp:L26-L103`, `src/main.cpp:L15-L19`, `src/engine/editorModule/cameraTransformEdit.cpp:L50-L58`).

## Примеры

- `assets/engine/ui/windows/camera-tools.json:L4-L16` — окно Camera Tools с привязкой шага к `camera.speed` и кнопкой `UP`.
- `assets/engine/ui/examples/lua-tools.json:L8-L28` — декларация Lua-контроллера с хостом `camera`. Реализация `MoveUp` вызывает `Host.Call("camera.move", ...)` в `assets/game/scripts/ui/tools.lua:L10`. Чтобы загрузить пример автоматически, нужна копия JSON в `/ui/windows`.

## История изменений

- `ebeca4c9`. Периодическое чтение поддерживает фоновую задачу. Добавлены управляемые окна и встроенные панели. Для редактора `registerViews` связывает с хостом инструменты трансформации, анимации и графов (`src/engine/editorModule/editorRender.cpp:L1112-L1135`).
- `c5ac025c`. Выделен `imguiViewsModule`, привязки камеры перенесены в `coreModule`.

## Связи

[[editor-command-history]], [[script-runtime]], [[virtual-file-system]].
