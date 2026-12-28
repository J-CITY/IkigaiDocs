---
title: Редактор (ImGui) и JSON views
description: Кадр редактора, выделение, история команд, гизмо, привязки GUI-анимации и перезагрузка JSON-окон
verified_at: ebeca4c9
---

# Редактор и JSON views

## 1. Назначение и границы

`editorModule` предоставляет рабочее пространство для редактирования сцены. Точка входа устанавливает фабрику `EditorRender` при `USE_EDITOR`. Через `PlatformContext` приложение также получает два хука для правки камеры (`src/main.cpp:L12-L21`, `src/engine/coreModule/core/application.h:L38-L46`).

`imguiViewsModule` читает описания окон из JSON и связывает их с контроллерами. Его можно включить отдельно через `USE_JSON_VIEWS`. Ветка с `ViewHost` исключена при `OCULUS` (`cmake/JsonViews.cmake:L2-L6`, `src/engine/imguiViewsModule/viewHost.h:L1-L3`).

Здесь разобраны выделение, команды, инструменты трансформации и окна. Для доступа к текущей сцене из внешнего клиента см. [MCP редактора](editor-mcp.md).

## 2. Место в архитектуре

```mermaid
flowchart TD
    Main["PlatformContext"] --> Core["Core"]
    Core --> Front["EditorFrontend"]
    Front --> Render["EditorRender"]
    Core --> Host["ViewHost"]
    Host --> Controller["Controller"]
    Controller --> Camera["CameraEditing"]
    Render --> Panels["Иерархия, инспектор, файлы"]
    Render --> Tool["SceneTransformTool"]
    Render --> MCP["EditorMcpHost"]
    Panels --> History["CommandHistory"]
    Tool --> History
    Camera --> History
    MCP --> History
```

`Core` создаёт редактор через фабрику, передаёт `ViewHost` функции чтения из VFS и регистрирует контроллер камеры. Если редактор есть, он добавляет собственные представления через `registerViews` (`src/engine/coreModule/core/core.cpp:L566-L599`). В `App::preUpdate` идут `beginFrame`, условный `ViewHost::draw` и `EditorFrontend::draw(frame)`. В режиме Play или при блокировке сцены пропускается обычная отрисовка JSON-окон. Вызов редактора сохранился, чтобы он мог показать состояние перехода или управление воспроизведением (`src/engine/coreModule/core/app.cpp:L231-L271`, `src/engine/editorModule/editorRender.cpp:L1548-L1574`, `src/engine/editorModule/editorRender.cpp:L1629-L1638`).

## 3. Основные типы

| Тип | Роль и код |
|---|---|
| `EditorFrontend` | Граница ядра. На входе режим и текстура viewport, на выходе размер, переключение режима и подтверждение закрытия (`src/engine/coreModule/core/editorFrontend.h:L13-L35`). |
| `EditorRender::GlobalState` | Выделение, параметры viewport, перетаскивание, кэш и общая история (`src/engine/editorModule/editorRender.h:L30-L65`). |
| `ICommand`, `CommandHistory` | Выполнение, отмена, сохранённая позиция и ревизия (`src/engine/editorModule/commandHistory.h:L19-L66`). |
| `ReflectionChangePropertyCommand` | Сохраняет пару значений и адресует поле через метаданные компонента (`src/engine/editorModule/commandHistory.h:L68-L90`). |
| `PREFABS::Command` | Замыкания для применения и отмены, проверка времени жизни сцены (`src/engine/editorModule/prefabEditor.h:L36-L73`). |
| `SceneTransformTool` | Групповые трансформации через ImGuizmo (`src/engine/editorModule/sceneTransformTool.cpp:L427-L470`). |
| `Controller` | Свойства, команды с описанием аргументов и подписки (`src/engine/imguiViewsModule/view.h:L31-L88`). |
| `ViewHost`, `ViewStore` | Чтение исходников, управление окнами, проверка и замена экземпляров (`src/engine/imguiViewsModule/viewHost.h:L14-L52`, `src/engine/imguiViewsModule/viewStore.cpp:L34-L88`). |
| `EditorMcpHost` | Сетевой доступ к сцене и истории при `USE_EDITOR_MCP` (`src/engine/editorModule/editorRender.cpp:L856-L857`). |

## 4. Потоки данных и последовательности вызовов

### 4.1 Кадр редактора

1. `EditorRender::beginFrame` обрабатывает состояние MCP и обновляет редакторы материалов, шейдеров и частиц (`src/engine/editorModule/editorRender.cpp:L1361-L1375`).
2. В `draw` ранние ветки Play и загрузки обслуживают запросы MCP до выхода. В Play доступна верхняя панель управления. Во время блокировки редактор отменяет жест и показывает viewport (`src/engine/editorModule/editorRender.cpp:L1537-L1574`, `src/engine/editorModule/editorRender.cpp:L1629-L1638`).
3. В режиме редактирования смена `scene.lifetime` очищает историю и выделение. Затем редактор синхронизирует выбор, завершает отложенные операции с префабами и обслуживает запросы MCP (`src/engine/editorModule/editorRender.cpp:L1672-L1677`, `src/engine/editorModule/editorRender.cpp:L1709-L1713`).
4. Фокус определяет, куда попадут команды Undo/Redo. Для сцены они доступны, когда инструмент трансформации и кисть не заняты (`src/engine/editorModule/editorRender.cpp:L1787-L1804`). Ввод текста, активный виджет или открытый popup блокирует обработку сочетаний через `resourceShortcut` (`src/engine/editorModule/resourceDocument.cpp:L136-L151`).
5. Окна иерархии, инспектора и файлов используют JSON-представления при наличии. Иначе рисуются нативные панели. Отдельно вызываются окна из `mWindows` и редактор графа GUI-анимаций. Окна физики вызываются здесь же в рабочем пространстве или в демо ткани 2D (`src/engine/editorModule/editorRender.cpp:L2014-L2025`, `src/engine/editorModule/editorRender.cpp:L2040-L2057`).

### 4.2 Выделение

`SetSelection` отбрасывает дубликаты, неположительные ID и отсутствующие объекты. Порядок сохраняется в `mSelection`, последний элемент становится основным `mSelectObject`. У пустого выделения указатель равен `nullptr`, а `mSelectionAnchor` равен `-1` (`src/engine/editorModule/sceneEdits.cpp:L41-L66`). `SyncSelection` согласует список с основным объектом и обновляет выбор при изменениях в сцене (`src/engine/editorModule/sceneEdits.cpp:L76-L96`).

### 4.3 Undo/redo

```mermaid
sequenceDiagram
    participant I as Инспектор
    participant O as Компонент
    participant H as CommandHistory
    I->>O: Прочитать исходное значение
    I->>O: Применить изменение
    I->>H: recordApplied с парой значений
    loop Продолжение того же жеста
        I->>O: Обновить поле
        I->>H: setFinalValue для последней команды
    end
    H->>O: Undo восстанавливает исходное значение
```

- `addCommand` вызывает `execute`, затем `recordApplied`. Для уже применённой правки достаточно `recordApplied`. В обоих случаях новая команда отсекает ветку Redo. Если там была сохранённая позиция, `mSavedIndex` сбрасывается (`src/engine/editorModule/commandHistory.cpp:L6-L43`).
- `undo` откатывает текущую команду, `redo` исполняет следующую. Оба успешных шага увеличивают `mRevision`. `markSaved` отмечает текущий индекс и тоже увеличивает ревизию. В меню сохранения этот вызов следует за `saveToFile` (`src/engine/editorModule/commandHistory.cpp:L20-L23`, `src/engine/editorModule/commandHistory.cpp:L45-L59`, `src/engine/editorModule/menuBar.cpp:L234-L245`).
- Для обычного поля инспектор читает исходное значение до сеттера. При первом изменении он записывает команду. Пока совпадают ID поля и ревизия, последующие изменения обновляют её финальное значение. При деактивации поле перестаёт объединять правки (`src/engine/editorModule/componentInspectorWindow.cpp:L591-L609`, `src/engine/editorModule/componentInspectorWindow.cpp:L765-L789`). Для enum в combo выбор сразу вызывает `addCommand`. `std::exception` выводится через `mError` (`src/engine/editorModule/componentInspectorWindow.cpp:L725-L750`, `src/engine/editorModule/componentInspectorWindow.cpp:L850-L854`).
- `PointLight.Intensity` проходит через `changeIntensity`. Объединение возможно для одного объекта, при совпадении предыдущего результата с текущим значением и только у локальной команды (`src/engine/editorModule/componentInspectorWindow.cpp:L610-L632`, `src/engine/editorModule/api/lightEdit.cpp:L155-L166`, `src/engine/editorModule/api/lightEdit.cpp:L186-L198`).
- `ReflectionChangePropertyCommand` при исполнении и отмене ищет объект по ID, затем компонент и сеттер поля. Если сцена истекла или объект исчез, метод возвращается без применения (`src/engine/editorModule/commandHistory.cpp:L61-L106`).

!!! info "Вывод"
    У поля инспектора с исходным значением 2 и промежуточными значениями 3, 4 и 5 один шаг Undo возвращает 2. Ревизия может остаться прежней между значениями 3 и 5, поскольку инспектор уточняет уже записанную команду.

### 4.4 Префабы и блокировка

`PREFABS::Locked` проверяет принадлежность к префабу или стримингу и исключает корень префаба. Эту проверку использует камера (`src/engine/editorModule/prefabEditor.h:L18-L27`, `src/engine/editorModule/cameraTransformEdit.cpp:L50-L52`). `PREFABS::Command` хранит замыкания `apply` и `revert`. При смене или уничтожении сцены `Run` возвращается, при блокировке бросает исключение. Флаг `alreadyApplied` пропускает первое выполнение (`src/engine/editorModule/prefabEditor.h:L36-L73`).

### 4.5 Гизмо и групповая трансформация

`EditorRender` вызывает `SceneTransformTool::draw` для сцены с параметрами viewport (`src/engine/editorModule/editorRender.cpp:L2058-L2068`). В режиме редактирования при доступных сочетаниях W выбирает перенос, E вращение, R масштабирование, если оно разрешено (`src/engine/editorModule/sceneTransformTool.cpp:L804-L817`).

`begin` сохраняет локальные трансформации корней выбранной группы и матрицы родителей. `ImGuizmo::Manipulate` обновляет матрицу ручки. При отпускании `finish(false)` записывает одну команду `Scene transform` для изменённых объектов. При отмене `finish(true)` возвращает исходные трансформации (`src/engine/editorModule/sceneTransformTool.cpp:L427-L470`, `src/engine/editorModule/sceneTransformTool.cpp:L713-L716`, `src/engine/editorModule/sceneTransformTool.cpp:L923-L937`).

### 4.6 JSON views: загрузка и транзакционная перезагрузка

```mermaid
sequenceDiagram
    participant H as ViewHost::draw
    participant S as ViewStore::reload
    participant F as FileSystem (live, через лямбды Core)
    participant P as ViewDefinition::parse
    participant C as Controller
    H->>H: pollSources: таймер или запрос
    H->>F: listLiveDirectory("/ui/windows")
    loop каждый .json
        H->>S: reload(path, read, force)
        S->>F: read(json) (+ read(script))
        S->>S: исходник не менялся? -> false
        S->>P: parse
        S->>S: проверка уникальности id
        S->>C: фабрика native / CreateScriptController
        S->>S: checkWidgets, definition.validate(controller)
        S->>S: finishEdits(старый), candidate.activate(), замена
    end
```

- `Core` передаёт `ViewHost` список `.json` в `/ui/windows` и функцию чтения через `getLiveFile`. При включённом `USE_FILE_WATCHER` вне Web и Android доступен исполнитель `UI::ScanViews` (`src/engine/coreModule/core/core.cpp:L569-L593`).
- `pollSources` запускает периодическую проверку с интервалом в секунду. При наличии исполнителя чтение путей и содержимого уходит в задачу. Разбор JSON и операции с контроллерами остаются в потоке UI. Явная перезагрузка выполняется сразу (`src/engine/imguiViewsModule/viewHost.cpp:L83-L138`).
- `scan` пропускает исключённые представления, сообщает о новых ошибках и удаляет исчезнувшие окна, завершая активные правки исправных экземпляров (`src/engine/imguiViewsModule/viewHost.cpp:L52-L80`).
- `ViewStore::reload` пропускает неизменённые исходники, проверяет уникальность `id`, создаёт контроллер и проверяет виджеты, привязки и аргументы. Перед заменой переносит `open`, завершает правки прежнего экземпляра и вызывает `activate`. Если возникло исключение `std::exception`, старый экземпляр остаётся и заполняется `entry.error` (`src/engine/imguiViewsModule/viewStore.cpp:L34-L88`).
- F8 переключает менеджер **UI Views**. Кнопка **Reload views** запрашивает перезагрузку. У управляемых окон владелец выбирает момент отрисовки (`src/engine/imguiViewsModule/viewHost.cpp:L140-L178`, `src/engine/imguiViewsModule/viewHost.h:L43-L50`). Если отрисовка бросает `std::exception`, экземпляр помечается `faulted`. Окно показывает сообщение о необходимости перезагрузки (`src/engine/imguiViewsModule/viewHost.cpp:L194-L207`, `src/engine/imguiViewsModule/viewRenderer.cpp:L177-L190`).

### 4.7 Протокол `finishEdit`

`ViewRenderer` запоминает `before` при активации или первом изменении. Пока пользователь меняет значение, вызываются `set` и `onChange`. Когда виджет перестаёт быть активным, `finishEdit` сравнивает результаты и при отличии вызывает заданный `commit(before, after)`, затем `onCommit` (`src/engine/imguiViewsModule/viewRenderer.cpp:L151-L160`, `src/engine/imguiViewsModule/viewStore.cpp:L5-L18`). Закрытие и сворачивание окна также завершают правки исправного экземпляра (`src/engine/imguiViewsModule/viewRenderer.cpp:L163-L167`, `src/engine/imguiViewsModule/viewRenderer.cpp:L177-L183`).

### 4.8 Скриптовые контроллеры и камера

`CreateScriptController` выбирает `lua` или `ikigai`, проверяя соответствующий флаг сборки. Каждый контроллер имеет собственное состояние. Lua получает библиотеки `base`, `math`, `string`, `table`, а IkigaiScript модуль `Host` с `Get`, `Set`, `Call`. Изменяющие вызовы хоста при загрузке и проверке окна запрещены (`src/engine/imguiViewsModule/scriptViewController.cpp:L20-L25`, `src/engine/imguiViewsModule/scriptViewController.cpp:L81`, `src/engine/imguiViewsModule/scriptViewController.cpp:L138-L140`, `src/engine/imguiViewsModule/scriptViewController.cpp:L229-L245`, `src/engine/imguiViewsModule/scriptViewController.cpp:L264-L285`).

Нативный контроллер `camera` предоставляет свойства `camera.speed`, `camera.canMove`, `camera.status` и команды `camera.move`, `camera.rotate`, `debug.log`. Начальный шаг равен 0.3, допустимый диапазон составляет 0.01–100 (`src/engine/coreModule/core/cameraUiBindings.cpp:L49-L103`).

Через `CameraEditing` точка входа передаёт проверку блокировки и функцию `RecordCameraTransform`. Она добавляет `CameraTransformCommand` в общую историю. Если хук записи отсутствует, контроллер меняет локальную позицию и поворот напрямую (`src/main.cpp:L15-L19`, `src/engine/editorModule/cameraTransformEdit.cpp:L50-L58`, `src/engine/coreModule/core/cameraUiBindings.cpp:L26-L48`).

### 4.9 Редактор GUI-анимаций

Инспектор `GuiAnimationComponent` показывает привязки и кнопку **Open node editor**. `applyBindings` сначала вызывает `setBindings`, а после успеха записывает `PREFABS::Command` с флагом `alreadyApplied` (`src/engine/editorModule/componentInspectorWindow.cpp:L437-L439`, `src/engine/editorModule/guiAnimationInspector.cpp:L44-L64`, `src/engine/editorModule/guiAnimationInspector.cpp:L108-L119`).

Окно **GUI Animation Graph** хранит отдельное состояние документа. Оно поддерживает `Open`, `New`, `Save` и `Save as` через виртуальный путь. Пока активен `shared_future` сохранения, управление файлом отключено (`src/engine/editorModule/guiAnimationGraphEditor.cpp:L24-L57`, `src/engine/editorModule/guiAnimationGraphEditor.cpp:L401-L432`).

## 5. Жизненный цикл ключевых объектов

- `ViewInstance` создаётся как кандидат, активируется и заменяет прежний экземпляр. Скрипт при успешной перезагрузке получает новое состояние (`src/engine/imguiViewsModule/viewStore.cpp:L57-L81`).
- `Controller::Connection` владеет подпиской. При уничтожении он удаляет запись из таблицы слушателей, если таблица ещё существует (`src/engine/imguiViewsModule/view.h:L30-L63`).
- Команда истории живёт до очистки документа или удаления ветки Redo (`src/engine/editorModule/commandHistory.cpp:L12-L18`, `src/engine/editorModule/commandHistory.cpp:L30-L43`).
- `EditorMcpHost` создаёт отдельный `EditorApi` и диспетчер при запуске сервера. Остановка уничтожает их, сохраняя историю редактора (`src/engine/editorModule/mcp/editorMcpHost.cpp:L183-L196`, `src/engine/editorModule/mcp/editorMcpHost.cpp:L204-L213`).

## 6. Практические примеры

### Камера через JSON-окно

В режиме редактирования откройте F8 → **UI Views** и включите **Camera Tools**. Если видите **Camera ready**, установите **Step** в 0.5 и нажмите **UP**. Кнопка передаёт в `camera.move` вектор `(0, 1, 0)`. Контроллер умножает его на шаг и прибавляет к локальной позиции. Ожидаемое изменение по Y равно +0.5. Нажмите **Undo** на панели редактора, чтобы вернуть исходную позицию (`assets/engine/ui/windows/camera-tools.json:L4-L16`, `src/engine/coreModule/core/cameraUiBindings.cpp:L49-L82`, `src/engine/editorModule/editorRender.cpp:L1461-L1466`).

### Та же команда из Lua

В образце `assets/engine/ui/examples/lua-tools.json:L8-L28` кнопка **Move camera up** вызывает `moveUp` с контроллером `lua`. Нативный хост задан как `camera`. Зависимый файл `assets/game/scripts/ui/tools.lua:L8-L11` содержит следующие функции.

```lua
function CanMove() return Host.Get("camera.canMove") end
function Increment(args) count = count + args.amount end
function MoveUp(args) Host.Call("camera.move", {x = 0, y = 1, z = 0}) end
function Log(args) Host.Call("debug.log", {message = message}) end
```

Для эксперимента в отдельном паке разместите копию JSON в `ui/windows/`, сохранив путь `/scripts/ui/tools.lua` доступным через VFS. Автоматический поиск ограничен `/ui/windows`. Для Lua нужен `USE_LUA` (`src/engine/coreModule/core/core.cpp:L575-L591`, `src/engine/imguiViewsModule/scriptViewController.cpp:L264-L272`).

## 7. Конфигурация

| Параметр | Эффект |
|---|---|
| `USE_EDITOR` | Подключает встроенный редактор в главной точке входа (`cmake/EngineOptions.cmake:L39`, `src/main.cpp:L15-L20`). |
| `USE_JSON_VIEWS` | Включает JSON-окна, по умолчанию ON (`cmake/JsonViews.cmake:L2-L6`). |
| `USE_FILE_WATCHER` | Без редактора принудительно выключен для текущей конфигурации. При включении может передать периодическое чтение представлений системе задач (`cmake/EngineOptions.cmake:L47-L51`, `src/engine/coreModule/core/core.cpp:L569-L574`). |
| `USE_EDITOR_MCP` | Вычисляется CMake для настольных сборок приложения с редактором (`cmake/EngineOptions.cmake:L40-L46`). |
| F5, F10, F8 | Play/Stop, переключение viewport, менеджер JSON-окон (`src/engine/editorModule/editorRender.cpp:L1383-L1395`, `src/engine/editorModule/editorRender.cpp:L1488`, `src/engine/imguiViewsModule/viewHost.cpp:L146-L154`). |
| Ctrl+Z, Ctrl+Y, Ctrl+Shift+Z | Undo, Redo, Redo при подходящем фокусе (`src/engine/editorModule/resourceDocument.cpp:L136-L151`, `src/engine/editorModule/editorRender.cpp:L1797-L1804`). |

## 8. Ограничения и типичные ошибки

- Звёздочка у **Save** отражает `dirty()`. Важны текущая и сохранённая позиции истории, доступность сохранённой ветки и флаг блокировки после неудачного отката (`src/engine/editorModule/editorRender.cpp:L1453-L1457`, `src/engine/editorModule/commandHistory.h:L49-L57`).
- При смене сцены история очищается. Если у команды рефлексии объект уже исчез, её `applyValue` завершится без сеттера, а история всё равно передвинет индекс при успешном возврате `undo` или `execute` (`src/engine/editorModule/editorRender.cpp:L1672-L1677`, `src/engine/editorModule/commandHistory.cpp:L45-L59`, `src/engine/editorModule/commandHistory.cpp:L84-L93`).
- Если окно не появилось, проверьте каталог `/ui/windows`, уникальность `id`, `version: 1` и наличие фабрики контроллера. Сообщения об ошибках видны в F8 (`src/engine/coreModule/core/core.cpp:L575-L584`, `src/engine/imguiViewsModule/view.cpp:L243-L249`, `src/engine/imguiViewsModule/viewStore.cpp:L54-L70`, `src/engine/imguiViewsModule/viewHost.cpp:L146-L169`).
- **Reload views** сбрасывает состояние скрипта. Состояние открытости окна переносится (`src/engine/imguiViewsModule/viewStore.cpp:L72-L81`).

## 9. Связанные уроки курса

- [Команды редактора, история и MCP](../../course/c7-gameplay/editor-commands.md) — проверка ревизий и атомарные пакеты правок.
- [Рефлексия и кодогенерация](../../course/c1-architecture/reflection-codegen.md) — метаданные полей.
- [Встраивание скриптов](../../course/c7-gameplay/script-embedding.md) — контроллеры и хост.
- [Подключение к редактору через MCP](editor-mcp.md) — чтение сцены и диагностика.
