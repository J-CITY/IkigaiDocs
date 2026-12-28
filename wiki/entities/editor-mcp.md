---
type: entity
title: MCP в настольном редакторе
summary: Локальный сервер, типизированные запросы, ссылки на сцену, очередь и журнал операций
tags: [gameplay]
created: 2026-12-26
updated: 2026-12-26
sources: []
verified_at: ebeca4c9
---

# MCP в настольном редакторе

Руководство — `handbook/engine/gameplay/editor-mcp.md`. Урок — `handbook/course/c7-gameplay/editor-commands.md`. Источники здесь — текущий код и конфигурация из репозитория.

## Факты

- `USE_EDITOR_MCP` вычисляется при конфигурации приложения с редактором для `win`, `linux` или `mac`. Сетевой модуль подключается и для локального сервера при выключенном `USE_NETWORK` (`cmake/EngineOptions.cmake:L39-L46`, `cmake/Networking.cmake:L5-L22`).
- `EditorRender::Internal` владеет `EditorMcpHost`, которому передаёт сетевой runtime, менеджер сцен и общую историю. Исходный профиль — `ReadOnly`. `IKIGAI_EDITOR_MCP_CONFIG` задаёт путь к файлу и инициирует запуск при создании хоста (`src/engine/editorModule/editorRender.cpp:L856-L870`, `src/engine/editorModule/mcp/editorMcpHost.h:L34-L44`, `src/engine/editorModule/mcp/editorMcpHost.cpp:L71-L80`).
- `EditorMcpHost::start` создаёт `EditorApi`, диспетчер и HTTP-сервер. По умолчанию используется `127.0.0.1:8765/mcp`. Без файла и переменной токена создаётся временный секрет из 32 случайных байтов. При конфигурации через файл нужна переменная `tokenEnv` (`src/engine/editorModule/mcp/editorMcpHost.cpp:L32-L67`, `src/engine/editorModule/mcp/editorMcpHost.cpp:L164-L196`).
- `LocalHttpServer` слушает IPv4 loopback и проверяет `Host`, отсутствие `Origin`, Bearer, путь, метод `POST` и `application/json`. Заголовки ограничены 8 КиБ, тело запроса 64 КиБ, ответ 256 КиБ, активных соединений до 32 (`src/engine/networkModule/localHttpServer.cpp:L44-L64`, `src/engine/networkModule/localHttpServer.cpp:L89-L94`, `src/engine/networkModule/localHttpServer.cpp:L145-L147`, `src/engine/networkModule/localHttpServer.cpp:L181-L201`).
- `Protocol` обрабатывает `2025-11-25` и `2026-07-28`. Второй вариант требует метаданные клиента и согласованные заголовки. `tools/list` фильтруется по профилю. `tools/call` повторно проверяет права, валидирует аргументы и декодирует запрос (`src/engine/editorModule/mcp/mcpProtocol.cpp:L167-L187`, `src/engine/editorModule/mcp/mcpProtocol.cpp:L215-L225`, `src/engine/editorModule/mcp/mcpProtocol.cpp:L97-L119`).
- `EditorDispatcher::submit` добавляет запрос в очередь на 32 элемента с дедлайном 3 с. `pump` принимает до восьми запросов за проход и проверяет мягкий бюджет в 1 мс до начала каждого. После обработки операции записи проход завершается (`src/engine/editorModule/api/editorDispatcher.cpp:L93-L107`, `src/engine/editorModule/api/editorDispatcher.cpp:L150-L198`).
- `EditorRender::draw` вызывает `pumpEditorRequests` в Play и при блокировке, а в Edit после синхронизации выделения. В запрос передаются выделение, ревизия, `dirty` и `transient`. `EditorApi` проверяет поток исполнения и режим (`src/engine/editorModule/editorRender.cpp:L955-L966`, `src/engine/editorModule/editorRender.cpp:L1548-L1552`, `src/engine/editorModule/editorRender.cpp:L1709-L1713`, `src/engine/editorModule/api/editorApi.cpp:L560-L584`).

## Профили и разрешения

- **Read Only** открывает шесть инструментов. **Edit Scene** добавляет пять, включая `editor_get_operation` и Undo/Redo. **Extended** добавляет десять. Профиль `Extended` кодируется как `editScene` и набор дополнительных разрешений. `render_capture` разрешает также `capture_get_result` (`src/engine/editorModule/mcp/toolCatalog.cpp:L107-L190`, `src/engine/editorModule/mcp/toolCatalog.cpp:L220-L236`, `src/engine/editorModule/mcp/toolCatalog.cpp:L263-L298`, `src/engine/editorModule/mcp/toolCatalog.cpp:L325-L334`).
- `EditorDispatcher::allows` проверяет базовые права и дополнительные возможности. Пользовательский файл может разрешить диагностику при `readOnly`. Структурные изменения требуют `editScene` и соответствующего разрешения (`src/engine/editorModule/api/editorDispatcher.cpp:L17-L25`, `src/engine/editorModule/mcp/editorMcpHost.cpp:L142-L151`).
- `scene_delete_subtree` требует предварительного просмотра и подтверждения с `previewId` в течение 30 секунд. Ограничение — 64 объекта с `TransformComponent` и необязательным `PointLight`. Права, состав, сцена и ревизия проверяются повторно (`src/engine/editorModule/api/sceneCommands.cpp:L444-L493`).
- Для получения PNG нужны `USE_CAPTURE` и доступная камера. При запросе создаётся задача на 30 секунд. Второй вызов читает результат по `jobId` (`src/engine/editorModule/api/editorDiagnostics.cpp:L239-L280`).

## Ссылки и история

- `EditorApi::Session` увеличивает эпоху при смене режима, времени жизни сцены, загрузке или выгрузке. Таблицы ссылок и курсоров очищаются. `sceneRef` формируется для режима редактирования (`src/engine/editorModule/api/editorApi.cpp:L112-L141`).
- `objectRef` связан с объектом и `EntityHandle`. `propertyRef` обновляется при смене дескриптора компонента. Таблица объектов ограничена 4096 записями. Курсор зависит от фильтров и ревизий истории и иерархии (`src/engine/editorModule/api/editorApi.cpp:L146-L188`, `src/engine/editorModule/api/editorApi.cpp:L221-L253`, `src/engine/editorModule/api/editorApi.cpp:L355-L362`).
- Для чтения опубликованы `PointLight.Intensity`, `PointLight.Color` и три локальные трансформации. Правка интенсивности проверяет доступ к объекту, текущую ревизию и ожидаемое значение. Пакет из 1–32 полей предварительно проверяется целиком (`src/engine/editorModule/api/editorApi.cpp:L32-L36`, `src/engine/editorModule/api/editorApi.cpp:L365-L401`, `src/engine/editorModule/api/editorApi.cpp:L404-L457`, `src/engine/editorModule/api/editorApi.h:L27`).
- При ошибке применения компенсация идёт в обратном порядке. Если восстановление не удалось подтвердить, `blockWrites` блокирует запись. Успешная операция добавляет одну команду (`src/engine/editorModule/api/lightEdit.cpp:L79-L127`, `src/engine/editorModule/api/lightEdit.cpp:L193-L198`).
- Журнал операций принадлежит диспетчеру. Он хранит до 256 завершённых результатов. При поиске удаляются результаты старше 10 минут. Повтор идентичной операции возвращает квитанцию. При несовпадении аргументов возвращается `operation_id_reused` (`src/engine/editorModule/api/editorDispatcher.cpp:L36-L59`, `src/engine/editorModule/api/editorDispatcher.cpp:L116-L144`).
- Остановка закрывает очередь и освобождает API. История принадлежит редактору. Новый сервер получает нового владельца, поэтому у него нет прав на дистанционный Undo старой записи (`src/engine/editorModule/mcp/editorMcpHost.cpp:L204-L222`, `src/engine/editorModule/api/editorDispatcher.cpp:L13-L16`, `src/engine/editorModule/api/lightEdit.cpp:L232-L245`).

## Практический пример

`utils/tools/editor_mcp.py:L19-L46` запрашивает `editor_get_status` и сверяет `capabilities` и `permissions`. Флаг `--connect-only` использует запущенный редактор. В остальных случаях скрипт может запустить свой экземпляр с конфигурацией из `src/engine/editorModule/mcp/` (`utils/tools/editor_mcp.py:L55-L109`).

## Связи

[[editor-command-history]], [[scene-manager]], [[json-views]].
