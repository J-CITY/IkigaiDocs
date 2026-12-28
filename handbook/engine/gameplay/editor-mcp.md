---
title: Подключение к редактору через MCP
description: Чтение живой сцены, профили доступа, ссылки на объекты и проверка правок в Ikigai Editor
verified_at: ebeca4c9
---

# Подключение к редактору через MCP

## 1. Назначение и границы

Настольный редактор может принимать запросы Model Context Protocol (MCP) через локальный HTTP-сервер. Клиент читает объекты и компоненты текущей сцены в памяти. Например, после правки интенсивности в инспекторе запрос вернёт новое значение до сохранения файла (`src/engine/editorModule/mcp/editorMcpHost.cpp:L183-L196`, `src/engine/editorModule/api/editorApi.cpp:L301-L324`, `src/engine/editorModule/menuBar.cpp:L234-L245`).

Список доступных действий задаёт каталог инструментов. Для записи через `component_set_property` опубликовано только `PointLight.Intensity`. Структурные изменения и диагностика требуют дополнительных разрешений. Сохранение сцены выполняет пользователь через редактор (`src/engine/editorModule/mcp/toolCatalog.cpp:L107-L190`, `src/engine/editorModule/mcp/toolCatalog.cpp:L220-L298`).

## 2. Место в архитектуре

```mermaid
flowchart LR
    Client["Клиент"] -->|POST /mcp| Http["LocalHttpServer"]
    Http --> Protocol["Protocol"]
    Protocol --> Catalog["ToolSpec"]
    Catalog --> Queue["EditorDispatcher"]
    Frame["EditorRender::draw"] -->|pump| Queue
    Queue --> API["EditorApi"]
    API --> Scene["Сцена в памяти"]
    API --> History["CommandHistory"]
    API --> Diagnostics["EditorDiagnostics"]
```

Сетевая часть проверяет запрос, разбирает JSON-RPC и формирует типизированный `EditorQuery`. Доступ к сцене идёт в потоке редактора. Обработчик ответа передаёт сериализацию обратно в сетевой цикл (`src/engine/editorModule/mcp/mcpProtocol.cpp:L97-L137`, `src/engine/editorModule/api/editorDispatcher.cpp:L150-L198`, `src/engine/networkModule/localHttpServer.cpp:L122-L138`).

## 3. Основные типы

| Тип | Ответственность |
|---|---|
| `EditorMcpHost` | Выбор профиля, запуск и остановка сервера, доступ к общей истории (`src/engine/editorModule/mcp/editorMcpHost.h:L9-L44`). |
| `LocalHttpServer` | Локальный адрес, проверка HTTP и токена, ограничения размеров (`src/engine/networkModule/localHttpServer.cpp:L44-L64`, `src/engine/networkModule/localHttpServer.cpp:L89-L94`, `src/engine/networkModule/localHttpServer.cpp:L181-L201`). |
| `ToolSpec` | Имя инструмента, JSON-схемы, разрешение и декодирование аргументов (`src/engine/editorModule/mcp/toolCatalog.cpp:L98-L113`). |
| `EditorDispatcher` | Проверка доступа, очередь, отмена и журнал результатов (`src/engine/editorModule/api/editorDispatcher.cpp:L13-L60`, `src/engine/editorModule/api/editorDispatcher.cpp:L62-L113`). |
| `EditorApi::Session` | Режим, эпоха сцены, ссылки на объекты и поля, курсоры и диагностика (`src/engine/editorModule/api/editorApi.cpp:L90-L141`). |
| `CommandHistory` | История редактора, позиция сохранения и ревизия (`src/engine/editorModule/commandHistory.h:L27-L65`). |

## 4. Потоки данных и последовательности вызовов

### 4.1 Какие инструменты доступны

| Профиль в меню | Инструменты | Возможности |
|---|---:|---|
| **Read Only** | 6 | Статус, выделение, список объектов, сведения об объекте, описание компонента, чтение поля. |
| **Edit Scene** | 11 | Дополнительно запись `PointLight.Intensity`, пакет изменений, проверка операции, Undo и Redo. |
| **Extended** | 21 | Дополнительно локальные трансформации, создание и удаление объектов, добавление и удаление `PointLight`, логи, проходы рендера, профилирование и снимки сцены. |

Имена и схемы находятся в `src/engine/editorModule/mcp/toolCatalog.cpp:L107-L190`, `src/engine/editorModule/mcp/toolCatalog.cpp:L220-L236` и `src/engine/editorModule/mcp/toolCatalog.cpp:L263-L298`. Профиль **Extended** передаёт `capabilities: ["editScene"]` и отдельный массив `permissions`. Разрешение `render_capture` открывает сразу два инструмента. Число инструментов в меню вычисляется из каталога через `allows` (`src/engine/editorModule/mcp/editorMcpHost.cpp:L157-L161`, `src/engine/editorModule/mcp/editorMcpHost.cpp:L183-L196`, `src/engine/editorModule/mcp/toolCatalog.cpp:L325-L334`).

### 4.2 Как прочитать значение

1. Вызовите `editor_get_status` с пустым объектом аргументов. Для обхода сцены дождитесь `mode: "editing"` и сохраните `sceneRef`. В Play, Pause и при загрузке доступны сведения о состоянии редактора, запросы сцены получают `scene_busy` (`src/engine/editorModule/api/editorApi.cpp:L64-L74`, `src/engine/editorModule/api/editorApi.cpp:L560-L584`).
2. Для текущего выбора передайте `sceneRef` в `editor_get_selection`. Поле `primary` содержит последнюю ссылку или `null`. При большом выделении остаются последние 100 объектов (`src/engine/editorModule/api/editorApi.cpp:L192-L218`, `src/engine/editorModule/mcp/toolCatalog.cpp:L336-L339`).
3. Для поиска по имени используйте `scene_list_objects` с `nameContains`. Фильтр учитывает регистр. Передавайте `nextCursor` в `cursor` с прежними фильтрами до `nextCursor: null`. Лимит выдачи по умолчанию 50, максимум 100. Одна страница просматривает до 512 объектов, поэтому пустая выдача может иметь продолжение (`src/engine/editorModule/mcp/toolCatalog.cpp:L117-L125`, `src/engine/editorModule/api/editorApi.cpp:L221-L253`).
4. Передайте `objectRef` в `scene_get_object`, чтобы получить список компонентов. `component_describe` описывает опубликованные поля. `component_get_property` возвращает значение, `propertyRef`, `writable` и `reason` (`src/engine/editorModule/mcp/toolCatalog.cpp:L135-L148`, `src/engine/editorModule/mcp/toolCatalog.cpp:L388-L389`).
5. Для `PointLight` доступны `Intensity` и `Color`. Для `TransformComponent` доступны `LocalPosition`, `LocalScale` и `LocalRotation` в градусах. В `scene_get_object.localTransform.rotation` хранится кватернион. Для `transform_set_local` берите полный `localTransform` из `scene_get_object` (`src/engine/editorModule/api/editorApi.cpp:L32-L36`, `src/engine/editorModule/api/editorApi.cpp:L301-L340`, `src/engine/editorModule/mcp/toolCatalog.cpp:L92-L97`, `src/engine/editorModule/mcp/toolCatalog.cpp:L347-L353`).

### 4.3 Проверка перед записью

Убедитесь, что `writable` истинно, `transient` ложно, а `sceneRef` и `historyRevision` совпадают у всех прочитанных полей. Для вызова `component_set_property` передайте `instanceId`, `sceneRef`, свежий `operationId`, `propertyRef`, строку `expectedRevision`, ожидаемое число `expectedValue` и новое `value`. Новый уровень интенсивности должен попасть в диапазон от 0 до 1 включительно. Старый уровень может быть выше (`src/engine/editorModule/mcp/toolCatalog.cpp:L75-L81`, `src/engine/editorModule/mcp/toolCatalog.cpp:L149-L160`, `src/engine/editorModule/api/editorApi.cpp:L365-L401`).

`scene_apply_edits` принимает от 1 до 32 разных полей. `dryRun: true` возвращает `preview` с массивом `changes`. Для применения нужен новый `operationId` и `dryRun: false`. Сервер заново проверит весь пакет, затем запишет одну команду. При совпадении всех значений возвращается `unchanged` без записи истории (`src/engine/editorModule/mcp/toolCatalog.cpp:L166-L182`, `src/engine/editorModule/api/editorApi.cpp:L404-L457`, `src/engine/editorModule/api/lightEdit.cpp:L193-L198`).

`editor_undo` и `editor_redo` требуют текущую ревизию, новый `operationId` и `entryId` нужной команды. Редактор проверяет соседнюю запись истории и её владельца. Один запуск сервера создаёт одного владельца для всех подключённых клиентов (`src/engine/editorModule/api/editorApi.cpp:L460-L484`, `src/engine/editorModule/api/lightEdit.cpp:L232-L258`, `src/engine/editorModule/api/editorDispatcher.cpp:L13-L16`).

### 4.4 Диагностика и снимки

`render_list_passes` показывает последний записанный список проходов на CPU. `profiler_get_frame` возвращает отчёт CPU и отдельные средние GPU. Для снимка вызовите `render_capture` с `source: "scene"` и передайте полученный `jobId` в `capture_get_result` в течение 30 секунд. Готовый снимок возвращается как PNG в `result.content` (`src/engine/editorModule/mcp/toolCatalog.cpp:L274-L297`, `src/engine/editorModule/mcp/mcpProtocol.cpp:L51-L56`, `src/engine/editorModule/mcp/mcpProtocol.cpp:L127-L133`).

Для снимков нужна сборка с `USE_CAPTURE` и доступная камера. Если захват выключен, в `reason` возвращается `capture_disabled`. Для незавершённого захвата повторный запрос может дать `capture_busy` (`src/engine/editorModule/api/editorDiagnostics.cpp:L239-L280`).

## 5. Жизненный цикл

- При запуске сервера создаются `EditorApi`, `EditorDispatcher` и HTTP-слушатель. После **Stop MCP** диспетчер закрывает очередь. Завершение слушателя проверяется в следующих кадрах. Новый запуск сервера создаёт новый экземпляр API и новый журнал операций (`src/engine/editorModule/mcp/editorMcpHost.cpp:L183-L196`, `src/engine/editorModule/mcp/editorMcpHost.cpp:L204-L232`).
- Смена режима, загрузка и выгрузка сцены меняют эпоху. Таблицы `objectRef`, `propertyRef` и курсоров очищаются. В пределах эпохи ссылки могут вытесняться при заполнении таблицы на 4096 объектов (`src/engine/editorModule/api/editorApi.cpp:L112-L141`, `src/engine/editorModule/api/editorApi.cpp:L146-L187`).
- Диспетчер хранит до 256 завершённых операций, записи старше 10 минут удаляются при поиске. Повтор с теми же аргументами возвращает прежний результат или `pending`. Смена аргументов при прежнем `operationId` даёт `operation_id_reused` (`src/engine/editorModule/api/editorDispatcher.cpp:L36-L59`, `src/engine/editorModule/api/editorDispatcher.cpp:L116-L144`).

## 6. Практические примеры

### Подключение к открытому редактору

1. Запустите настольную сборку и откройте `scenes/multi-light-demo.json` в режиме редактирования. В верхнем меню выберите **Read Only** и нажмите **Start MCP**. Кнопка **…** покажет URL и число инструментов (`src/engine/editorModule/editorRender.cpp:L866-L880`, `src/engine/editorModule/editorRender.cpp:L901-L945`).
2. Если показано **Copy session token**, выберите этот пункт. В PowerShell из корня проекта передайте токен в окружение текущего терминала.

```powershell
$env:IKIGAI_EDITOR_MCP_TOKEN = (Get-Clipboard -Raw).Trim()
```

Если меню показывает **Token from …**, используйте терминал с уже заданной переменной. После перезапуска с временным токеном получите новый. Токен даёт доступ к инструментам выбранного профиля. Храните его в окружении процесса (`src/engine/editorModule/mcp/editorMcpHost.cpp:L164-L182`, `src/engine/editorModule/editorRender.cpp:L930-L945`).

### Чтение лампы без модели

Следующий пример рассчитан на стандартный порт 8765 и Python 3. Скопируйте блок целиком в тот же PowerShell. Клиент использует тот же вариант `tools/call`, что и `utils/tools/editor_mcp.py:L19-L36`. Он проверяет профиль, находит объект с точным именем и читает поле. Запросы выполняются только с правами чтения.

```powershell
@'
import http.client
import json
import os
from itertools import count

ids = count(1)
headers = {
    "Authorization": "Bearer " + os.environ["IKIGAI_EDITOR_MCP_TOKEN"],
    "Content-Type": "application/json",
    "MCP-Protocol-Version": "2025-11-25",
}

def call(name, **args):
    request = {"jsonrpc": "2.0", "id": next(ids), "method": "tools/call",
               "params": {"name": name, "arguments": args}}
    connection = http.client.HTTPConnection("127.0.0.1", 8765, timeout=6)
    try:
        connection.request("POST", "/mcp", json.dumps(request), headers)
        response = connection.getresponse()
        if response.status != 200:
            raise SystemExit(f"HTTP {response.status}")
        reply = json.loads(response.read())
    finally:
        connection.close()
    if "error" in reply:
        raise SystemExit(reply["error"])
    data = reply["result"]["structuredContent"]
    if "error" in data:
        raise SystemExit(data["error"]["code"])
    return data

status = call("editor_get_status")
if status["mode"] != "editing" or status["capabilities"] != ["readOnly"]:
    raise SystemExit("Откройте сцену в Edit и выберите Read Only.")
scene = status["sceneRef"]
filters = {"sceneRef": scene, "nameContains": "OmniLamp"}
while True:
    page = call("scene_list_objects", **filters)
    lamp = next((obj for obj in page["objects"] if obj["name"] == "OmniLamp"), None)
    if lamp is not None:
        break
    if page["nextCursor"] is None:
        raise SystemExit("OmniLamp отсутствует в открытой сцене.")
    filters["cursor"] = page["nextCursor"]

field = call("component_get_property", sceneRef=scene, objectRef=lamp["objectRef"],
             component="PointLight", property="Intensity")
print(lamp["name"], field["value"], field["writable"], field["reason"])
'@ | python -
```

Для исходной сцены ожидается `OmniLamp 24.0 False read_only`. В сцене есть также `OmniLampSecondary` с интенсивностью 16. Проверка точного имени отделяет эти две строки при поиске по подстроке (`assets/engine/scenes/multi-light-demo.json:L73-L104`, `assets/engine/scenes/multi-light-demo.json:L1151-L1182`, `src/engine/editorModule/mcp/toolCatalog.cpp:L355-L373`).

### Подключение Codex CLI

Если установлен Codex CLI, в том же терминале выполните

```powershell
python utils/tools/editor_mcp.py --connect-only
```

Скрипт проверяет профиль и разрешения через `editor_get_status`, затем запускает текущую сессию CLI с сервером `ikigai`. Без `--connect-only` он пытается открыть собственный редактор. Для профилей с записью укажите `--profile editScene` или `--profile extended` (`utils/tools/editor_mcp.py:L19-L46`, `utils/tools/editor_mcp.py:L55-L109`).

## 7. Конфигурация

| Параметр | Назначение |
|---|---|
| `USE_EDITOR_MCP` | Внутренняя переменная CMake для приложения с `USE_EDITOR` на Windows, Linux и macOS. Локальный сервер может собираться при `USE_NETWORK=OFF` (`cmake/EngineOptions.cmake:L39-L46`, `cmake/Networking.cmake:L5-L22`). |
| `IKIGAI_EDITOR_MCP_CONFIG` | Путь к JSON настроек. При наличии файла конструктор сразу пробует запуск и блокирует выбор профиля в меню (`src/engine/editorModule/mcp/editorMcpHost.cpp:L71-L80`, `src/engine/editorModule/mcp/editorMcpHost.cpp:L94-L100`). |
| `enabled`, `port`, `access`, `tokenEnv` | Поля файла. Примеры `src/engine/editorModule/mcp/readOnly.json:L1-L6` и `src/engine/editorModule/mcp/editScene.json:L1-L6`. В режиме с файлом обязательна переменная окружения с токеном (`src/engine/editorModule/mcp/editorMcpHost.cpp:L120-L154`, `src/engine/editorModule/mcp/editorMcpHost.cpp:L164-L182`). |
| `permissions` | Список дополнительных разрешений. Пример `src/engine/editorModule/mcp/extended.json:L1-L16`. Неизвестное или повторное разрешение блокирует запуск (`src/engine/editorModule/mcp/editorMcpHost.cpp:L142-L151`). |

## 8. Ограничения и типичные ошибки

| Симптом | Что проверить |
|---|---|
| HTTP 401 | Токен в окружении клиента и заголовок `Authorization: Bearer …`. |
| HTTP 403 | Заголовок `Origin`. Сервер принимает нативные клиенты без него. |
| HTTP 400, 404, 405, 415 | Нужен `POST` на `http://127.0.0.1:8765/mcp` для стандартного порта, с соответствующим `Host` и типом `application/json`. |
| `scene_changed`, `stale_ref`, `stale_cursor` | Запросите статус заново, повторите поиск объекта или начните обход с первой страницы. |
| `editor_busy`, `scene_busy` | Завершите жест или переход, вернитесь в Edit и перечитайте состояние. |
| `edit_conflict`, `history_conflict` | Сверьте актуальное значение, ревизию и нужную запись истории. |
| `forbidden` | Проверьте профиль, свойство и владельца команды. |
| `rollback_failed` | Дальнейшая запись через API блокируется. Проверьте документ и заново загрузите сохранённую сцену. |

Коды HTTP заданы в `src/engine/networkModule/localHttpServer.cpp:L44-L64`. Ошибки инструментов передаются в `result.structuredContent.error` с рекомендацией `recovery`, даже если HTTP-запрос успешен (`src/engine/editorModule/mcp/mcpProtocol.cpp:L51-L60`, `src/engine/editorModule/mcp/toolCatalog.cpp:L583-L633`).

При потере ответа на запись вызовите `editor_get_operation` с исходными `instanceId` и `operationId`. Если получен `unknown`, сначала перечитайте состояние сцены. Сохранённая квитанция описывает результат операции в момент её исполнения (`src/engine/editorModule/api/editorDispatcher.cpp:L36-L59`, `src/engine/editorModule/api/editorDispatcher.cpp:L81-L90`).

## 9. Связанные уроки курса

- [Команды редактора, история и MCP](../../course/c7-gameplay/editor-commands.md) — путь пакета правок через очередь, проверки и Undo.
- [Редактор и JSON views](editor.md) — как работают инспектор, гизмо и окна.
- [Сетевой слой](network.md) — сетевой runtime.
