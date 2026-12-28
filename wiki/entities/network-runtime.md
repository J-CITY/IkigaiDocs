---
type: entity
title: NetworkRuntime (транспорт на Asio/Beast)
tags: [gameplay, open-question]
created: 2026-11-08
updated: 2026-11-23
sources: [raw/research/09-ai-audio-network-editor-ui.md]
verified_at: c5ac025c
---

# NetworkRuntime

Подробная страница: `handbook/engine/gameplay/network.md`.

## Факты

- Режимы: `IKIGAI_NETWORK_ASIO` (native), `IKIGAI_NETWORK_WEB` (Emscripten), `IKIGAI_NETWORK_TLS` (OpenSSL); опции `USE_NETWORK`, `IKIGAI_NETWORK_TLS` (ON) объявлены в `cmake/EngineOptions.cmake:L10-L11`; `cmake/Networking.cmake`: выход при OFF `:L5-L7`, WEB `:L9`, ASIO `:L29`, TLS `:L31`, `:L62`.
- Без ASIO и WEB `CreateHttpClient` возвращает `OfflineHttpClient` (ошибка `unsupported`): `src/engine/networkModule/httpClient.cpp:L46-L60`.
- `AsioState`: `io_context`, `work_guard`, один поток `worker`, очередь `completions`, `activeOperations`: `src/engine/networkModule/networkAsioInternal.h:L31-L48`; `stop`/`post` реализованы в `src/engine/networkModule/networkRuntime.cpp:L17-L58`.
- `Start`/`Run`/`Watch`: C++20 корутина `asio::awaitable`; дедлайн - один `steady_timer::async_wait`, отмена доставляется колбэком из `TransferControl` и `cancellation_signal` (`src/engine/networkModule/networkAsioInternal.h:L49-L126`, `src/engine/networkModule/networkRuntime.cpp:L63-L116`).
- `TransferControl` - необратимая отмена со списком слабых колбэков: `src/engine/networkModule/httpClient.h:L18-L31`, `src/engine/networkModule/httpClient.cpp:L4-L37`. `Operation<T>` = `shared_future` + `TransferControl`: `src/engine/networkModule/networkRuntime.h:L16-L22`.
- Мост в главный поток: `dispatch` (очередь до 1024) и `poll(64)`: `src/engine/networkModule/networkRuntime.cpp:L277-L291`; `App::runMainLoop` зовёт `network->poll()`: `src/engine/coreModule/core/app.cpp:L119`.
- TCP/UDP: одно чтение и одна запись одновременно (`Busy`), лимиты 1 MiB TCP и 65536 UDP: `src/engine/networkModule/networkRuntime.cpp:L121-L128`, `:L220`, `:L231`, `:L268-L270`.
- HTTP: `HttpUrl` запрещает userinfo, HTTP только при `allowInsecureLocalhost` и loopback: `src/engine/networkModule/httpUrl.h:L18-L39`. TLS: `verify_peer` + `host_name_verification`, `caBundle`: `src/engine/networkModule/httpClientBeast.cpp:L67-L89`, `:L129-L132`.
- WebSocket: пользовательские заголовки запрещены, `read_message_max` 1 MiB: `src/engine/networkModule/webSocket.cpp:L59-L94`.
- `DownloadManager`: `.part` + `.part.meta`, `Range`, `rename`, `commit`, `retries` 2 (макс. 5): `src/engine/networkModule/downloadManager.cpp:L43-L130`, `:L312-L338`.
- `Core::Core` регистрирует рантайм в `ServiceManager`: `src/engine/coreModule/core/core.cpp:L189-L190`; остановка - `:L503-L504`.
- Деструктор из io-потока отдаёт `stop()` отдельному detached-потоку: `src/engine/networkModule/networkRuntime.cpp:L156-L163`.
- `ContentService::download` строит запросы на архивы манифеста (`src/engine/resourceModule/contentService.cpp:L162-L178`), вызовов нет ни в `src/`, ни в отслеживаемых тестах.

## История изменений

- c5ac025c: код `networkModule` не менялся. Исправлено: опции `USE_NETWORK`/`IKIGAI_NETWORK_TLS` объявлены в `cmake/EngineOptions.cmake:L10-L11` (в `Networking.cmake` их нет, прежняя ссылка `L5-L7` указывала на проверку `USE_NETWORK`); строки `core.cpp` сдвинулись на +6 (создание `NetworkRuntime`) и +13 (остановка) из-за GUI-систем и `USE_AI`. Потребителей вне `networkModule`/`contentService`/`core`/`app` по-прежнему нет; юнит-тестов сети в `testModule/` нет.
- Опрос дедлайна таймером 10 мс заменён событийной отменой (`TransferControl::cancel` + `Watch::interrupt`); `Watch`/`AsioState::stop` переехали из заголовка в `networkRuntime.cpp`; булев флаг `cancelled` стал методами `cancel()`/`isCancelled()`.
- `poll()` перенесён в `App::runMainLoop` на `app.cpp:L119`. Прежние тесты `utils/tests/content/*` в дереве отсутствуют.

## Поправки к отчёту (черновик)

- Прямых потребителей `dispatch`, `CreateHttpClient`, `CreateWebSocketClient` и TCP/UDP вне модуля в `src/` не найдено (подтверждено повторно).

## Открытые вопросы

- Единственный живой production-путь - создание рантайма и пустой `poll()`.
- `docs/profile-network*.md` отсутствуют в рабочем дереве, связь с профилями не проверена.
- Связи: [[content-service]], [[app-lifecycle]], [[coroutine-scheduler]].
