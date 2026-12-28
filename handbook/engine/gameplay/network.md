---
title: Игровая сеть и транспорт
description: Авторитетный сервер, репликация по UDP, интерполяция, предсказание и сверка с сервером. NetworkRuntime, HTTP, WebSocket и загрузки.
verified_at: c5ac025c
---

# Сетевой слой

## 1. Назначение и границы

`networkModule` объединяет игровую сеть, транспорт и доставку контента. Сервер рассчитывает движение по командам игроков и рассылает снимки. Клиент сразу предсказывает своё движение и интерполирует чужое. [Пример подключения](#replication) показывает, как передать результат в сцену.

Транспорт поддерживает TCP, UDP, DNS, таймеры, HTTP GET со стримингом и WebSocket-клиент. `DownloadManager` возобновляет прерванные загрузки и проверяет файлы.

Что не входит: загрузка ассетов из VFS (E4.1), `ContentService` как таковой (E4.3).

## 2. Место в архитектуре

```mermaid
flowchart TD
    core["Core::Core<br/>make_shared NetworkRuntime"] --> sm["ServiceManager::Set"]
    app["App::runMainLoop<br/>network->poll()"] --> rt
    core --> rt["NetworkRuntime"]
    rt --> st["AsioState: io_context + worker thread"]
    sim["ReplicationServer или ReplicationClient"] <--> channel["ReplicationChannel"]
    channel <--> udp["UdpSocket::exchange"]
    udp --> st
    http["BeastHttpClient"] --> st
    ws["IWebSocketClient (Beast)"] --> st
    dm["DownloadManager<br/>свой поток-воркер"] --> http
    cs["ContentService::download"] --> dm
```

Режимы сборки задаёт `cmake/Networking.cmake`: опции `USE_NETWORK` (ON) и `IKIGAI_NETWORK_TLS` (ON) объявлены в `cmake/EngineOptions.cmake:L10-L11`; при `USE_NETWORK=OFF` функция `ikigai_configure_network` сразу выходит (`cmake/Networking.cmake:L5-L7`). Под Emscripten определяется `IKIGAI_NETWORK_WEB` и подключается `platform/web/network.js` (`:L8-L12`); иначе `IKIGAI_NETWORK_ASIO` (`:L29`), а при TLS - `IKIGAI_NETWORK_TLS` с OpenSSL (`:L31`, `:L62`). Если не определён ни ASIO, ни WEB, `CreateHttpClient` возвращает `OfflineHttpClient`, где любой запрос завершается ошибкой `unsupported` (`src/engine/networkModule/httpClient.cpp:L46-L60`).

## 3. Основные типы

| Тип | Файл:строки | Роль |
|---|---|---|
| `NetworkRuntime` | `src/engine/networkModule/networkRuntime.h:L73` | connect/listen/bindUdp/resolve/delay, `dispatch`, `poll`, `stop` |
| `ReplicationServer`, `ReplicationClient`, `ReplicationChannel` | `src/engine/networkModule/replication.h` | Серверная симуляция, клиентское представление мира и обмен через UDP |
| `Operation<T>` | `src/engine/networkModule/networkRuntime.h:L16-L22` | `shared_future<T>` + `TransferControl`; `cancel()` вызывает `control->cancel()` |
| `TransferControl` | `src/engine/networkModule/httpClient.h:L18-L31`, `src/engine/networkModule/httpClient.cpp:L4-L37` | Атомарный флаг отмены + список слабых колбэков отмены; `cancel()` необратим и будит нативный ввод-вывод |
| `NetworkError` / `NetworkErrorCode` | `src/engine/networkModule/networkRuntime.h:L10-L15` | `unsupported, cancelled, timeout, invalidArgument, io, tls` |
| `TcpStream`, `TcpListener`, `UdpSocket` | `src/engine/networkModule/networkRuntime.h:L34-L72` | Реализации в `networkRuntime.cpp` |
| `AsioState` | `src/engine/networkModule/networkAsioInternal.h:L31-L48`, `stop`/`post` - `src/engine/networkModule/networkRuntime.cpp:L17-L58` | `io_context`, `work_guard`, поток `worker`, очередь `completions`, реестр `activeOperations` (только io-поток) |
| `Watch` | `src/engine/networkModule/networkAsioInternal.h:L49-L64`, реализация `src/engine/networkModule/networkRuntime.cpp:L63-L116` | Deadline на `steady_timer` и подписка на отмену; `interrupt` шлёт `cancellation_signal` и вызывает `cancel` |
| `Run` / `Start` | `src/engine/networkModule/networkAsioInternal.h:L65-L126` | Корутина-обёртка и запуск `co_spawn` с promise и слотом отмены |
| `HttpUrl` | `src/engine/networkModule/httpUrl.h:L7-L44` | Разбор и проверка URL |
| `HttpRequest`, `IHttpClient` | `src/engine/networkModule/httpClient.h:L32-L55` | Запрос и интерфейс GET со стримингом |
| `BeastHttpClient` | `src/engine/networkModule/httpClientBeast.cpp:L93-L160` | Нативная реализация (`CreateHttpClient` - `:L162-L164`) |
| `IWebSocketClient` | `src/engine/networkModule/webSocket.h:L8-L16` | connect/read/write/close, все через `Operation` |
| `DownloadManager` | `src/engine/networkModule/downloadManager.h:L28-L38` | Очередь загрузок и воркер |

## 4. Потоки данных и последовательности вызовов

### 4.1 Асинхронная операция: Start -> Run -> Watch

```mermaid
sequenceDiagram
    participant Caller as Вызывающий поток
    participant S as Start()
    participant IO as io-поток (io_context)
    participant W as Watch
    Caller->>S: Start<T>(state, timeout, job, cancel)
    S->>S: promise + Operation{future, control}
    S->>IO: co_spawn(Run(watch, job), слот отмены watch->signal)
    S-->>Caller: Operation (сразу)
    IO->>W: check(); arm()
    W->>W: timer.async_wait(deadline); control подписан на cancel
    IO->>IO: co_await job()
    alt deadline или control.cancel() или stop()
        W->>IO: interrupt(): signal.emit(terminal) + cancel()
    end
    IO->>W: check(); finish()
    IO-->>Caller: promise.set_value / set_exception
```

- `AsioState` владеет `io_context`, `executor_work_guard`, потоком `worker { io.run() }`; `ioThread` запоминает его id (`src/engine/networkModule/networkAsioInternal.h:L31-L38`).
- `Watch::arm` регистрирует операцию в `activeOperations`, подписывает колбэк на `TransferControl` (`subscribeToCancellation`) и взводит `steady_timer::async_wait` на **один** момент дедлайна (`src/engine/networkModule/networkRuntime.cpp:L70-L90`). Колбэк отмены через `AsioState::post` переносит `interrupt` на io-поток (`:L52-L58`).
- `Watch::interrupt` (один раз) шлёт `cancellation_signal` с типом `terminal` в корутину и вызывает переданный `cancel` (обычно закрывает сокет) (`:L92-L101`). `TransferControl::cancel` необратим и зовёт слабо удерживаемые колбэки вне мьютекса (`src/engine/networkModule/httpClient.cpp:L4-L18`).
- `Watch::check` после возврата из `job` превращает состояние в исключение: `cancelled` (флаг control или `stopping`) либо `timeout` (прошёл `deadline`) (`src/engine/networkModule/networkRuntime.cpp:L110-L116`).
- `Run` ловит `boost::system::system_error` и переводит в `NetworkErrorCode::io`, но сначала зовёт `watch->finish()` и `watch->check()`, чтобы отмену не выдать за ошибку ввода-вывода (`src/engine/networkModule/networkAsioInternal.h:L65-L90`).
- `Start` под `submissionMutex` проверяет `stopping` и сразу отдаёт future с исключением, если рантайм остановлен (`src/engine/networkModule/networkAsioInternal.h:L91-L126`).
- `AsioState::stop` под тем же мьютексом ставит `stopping`, постит в io-поток прерывание всех `activeOperations`, сбрасывает `work_guard`, отменяет все отслеживаемые `TransferControl` и `join`-ит воркер, если вызов не из io-потока (`src/engine/networkModule/networkRuntime.cpp:L17-L50`).

!!! info "Вывод"
    Раньше дедлайн реализовывался опросом таймером раз в 10 мс. Теперь это один `async_wait` на момент дедлайна, а отмена доставляется **событием**: `TransferControl::cancel` будит операцию сразу, без задержки опроса. Тот же `interrupt` обслуживает таймаут, пользовательскую отмену и остановку рантайма; цена - чуть более сложный протокол (список колбэков отмены, `cancellation_signal`, реестр активных операций только на io-потоке).

### 4.2 Мост в главный поток: dispatch / poll

`App::runMainLoop` в начале каждого кадра вызывает `core.network->poll()` (`src/engine/coreModule/core/app.cpp:L117`). `poll(limit = 64)` вынимает до `limit` завершений из очереди `completions` под мьютексом и выполняет их **в вызывающем потоке** (`src/engine/networkModule/networkRuntime.cpp:L331-L340`). `dispatch` кладёт замыкание в очередь, ограниченную 1024 элементами, иначе бросает `NetworkError(io)` (`:L326-L330`).

!!! warning "Не подтверждено"
    Вне самого модуля нет вызовов `NetworkRuntime::dispatch` (поиск по `src` и `utils/tests`). Значит в текущем коде `poll()` в каждом кадре обходит пустую очередь: мост подготовлен, но потребителей нет. Результаты `Operation` читаются через `shared_future` напрямую.

### 4.3 HTTP-клиент: правила URL и проверка TLS

`HttpUrl` отвергает: URL без `://` или с пробельными символами; схему не `http(s)` (для WebSocket `ws(s)`); пустой authority или authority с `@` (userinfo запрещён); некорректные IPv6-скобки; порт не из цифр, 0 или больше 65535 (`src/engine/networkModule/httpUrl.h:L18-L37`). Правило безопасности (`httpUrl.h:L38-L39`):

```cpp
if (!tls && !(request.allowInsecureLocalhost && (host == "127.0.0.1" || host == "localhost" || host == "::1")))
    throw NetworkError(NetworkErrorCode::invalidArgument, "HTTPS required except for explicit loopback tests");
```

Нешифрованный HTTP допустим только при явном `allowInsecureLocalhost` **и** loopback-хосте. Фрагмент `#` из target отбрасывается (`:L40-L42`).

TLS (только при `IKIGAI_NETWORK_TLS`): `verify_peer`, `host_name_verification(url.host)`, SNI через `SSL_set_tlsext_host_name` (`src/engine/networkModule/httpClientBeast.cpp:L129-L132`). Доверенные корни: `caBundle` из запроса, иначе `set_default_verify_paths`, а на Windows ещё импорт из системного хранилища `ROOT` (`ConfigureTrust`, `src/engine/networkModule/httpClientBeast.cpp:L67-L89`). Без TLS-бэкенда HTTPS-запрос даёт `unsupported`.

`IHttpClient::getAsync` стримит: колбэки `headers` и `body` вызываются на транспортном исполнителе и **не должны трогать ECS/UI** (`src/engine/networkModule/httpClient.h:L48-L51`). Синхронный `get` - обёртка над `getAsync(...).get()` и в браузере бросает `unsupported` (`src/engine/networkModule/httpClient.cpp:L38-L45`). `HttpRequest::maxBodyBytes` ограничивает размер тела (`httpClient.h:L39`).

### 4.4 Текущие потребители (проверено)

- `Core::Core` создаёт `NetworkRuntime` и регистрирует в `ServiceManager` (`src/engine/coreModule/core/core.cpp:L189-L190`); при остановке - `Remove` и `stop()` (`:L503-L504`).
- `ContentService::download` строит `DownloadRequest` на каждый архив манифеста и отдаёт в `DownloadManager` (`src/engine/resourceModule/contentService.cpp:L162-L178`). **Вызовов этой функции нет ни в `src/`, ни в отслеживаемых тестах**: прежних `utils/tests/content/*` в дереве нет. `ContentService` создаётся `Core` (`src/engine/coreModule/core/core.cpp:L203`, `:L211`), но `download` никто не вызывает.
- Прямых пользователей `CreateHttpClient`, `CreateWebSocketClient`, `connect`, `bindUdp` вне `networkModule` в `src/` не найдено.

Игровая сессия запускается явно. `ReplicationChannel` проверяет готовность предыдущего обмена на игровом потоке. Если ввод-вывод ещё выполняется, симуляция продолжает идти, а отправка этого тика пропускается. Вызов `poll()` сам по себе сессию не продвигает.

### 4.5 TCP/UDP

`TcpStream::readSome` / `writeAll`, `UdpSocket::receive` / `sendTo`, `accept` возвращают `Operation`. Ограничения: одна незавершённая операция чтения и одна записи на поток (`Busy`-guard, исключение `invalidArgument`) (`src/engine/networkModule/networkRuntime.cpp:L121-L128`); размер чтения TCP не более 1 MiB, отправка не более 1 MiB (`:L220`, `:L231`); дейтаграмма читается не более 65536 байт (`:L268-L270`).

### 4.6 WebSocket

`connect(HttpRequest)` разбирает URL с `websocket = true`, **запрещает любые пользовательские заголовки** (переносимость в браузер), создаёт plain или TLS-сокет, выставляет `read_message_max(1 MiB)` и делает handshake (`src/engine/networkModule/webSocket.cpp:L59-L94`). `ws://` - только loopback (тот же `HttpUrl`). Веб-вариант: `webSocketWeb.cpp`.

### 4.7 DownloadManager

Один поток-воркер (на Web - кооперативный `pump` без потоков), очередь не более 64 (`src/engine/networkModule/downloadManager.cpp:L312-L338`). Алгоритм попытки (`prepare` и `headers`, `downloadManager.cpp:L36-L110`):

1. Если целевой файл существует, размер совпал и `verify` прошёл - пропуск (`:L43-L47`).
2. Иначе пишем в `<dest>.part`; в `<dest>.part.meta` лежит идентичность `url\nidentity\nsize` (`:L50-L53`).
3. Если метаданные совпали и `.part` существует - возобновление заголовком `Range: bytes=<offset>-` (`:L81-L85`); принудительно `Accept-Encoding: identity`, `maxBodyBytes = size` (`:L85-L86`).
4. Ответ принимается только со статусом 200/206 без `Content-Encoding`; для 206 валидируется `Content-Range` (`:L90-L103`).
5. По завершении проверяется размер и `verify(partial)`, затем `rename(partial, destination)` (`:L123-L130`) и необязательный `commit` (барьер персистентности, например IndexedDB).
6. Повторы: по умолчанию `retries = 2`, жёсткий потолок 5 (`downloadManager.h:L16`, `downloadManager.cpp:L226`).

## 5. Жизненный цикл ключевых объектов

- **NetworkRuntime**: создан в `Core::Core`, живёт до `~Core`. Деструктор, вызванный **из io-потока**, не может `join` самого себя, поэтому отдаёт `stop()` в отдельный detached-поток, а `io_context` удерживает через `shared_ptr` состояния (`src/engine/networkModule/networkRuntime.cpp:L156-L163`).
- **AsioState::stop**: под `submissionMutex` ставит `stopping`, постит прерывание активных `Watch`, сбрасывает `work_guard`, отменяет все отслеживаемые `TransferControl` (`cancel()` будит их колбэки), затем `join` воркера, если вызов не из io-потока (`src/engine/networkModule/networkRuntime.cpp:L17-L50`).
- **Operation**: `shared_future` можно копировать; отмена - `TransferControl::cancel()`, которая сразу прерывает `Watch` через подписанный колбэк.
- **DownloadHandle**: `result` (путь или исключение) + `control`; `cancel()` вызывает `control->cancel()` (`src/engine/networkModule/downloadManager.h:L20-L25`).

## 6. Практические примеры

<a id="replication"></a>

### 6.1 Игровая сессия

Публичный API находится в `networkModule/replication.h`. Для локального запуска нужны два сокета. Ниже обе стороны используют один `NetworkRuntime`. В отдельных процессах у каждой стороны свой рантайм, а клиенту передают числовой адрес и порт сервера.

```cpp
#include "networkModule/replication.h"
#include <random>

using namespace IKIGAI::NETWORK;

// Инициализация до входа в цикл. В движке можно взять уже созданный NetworkRuntime.
NetworkRuntime runtime;
auto listener = runtime.bindUdp({ "127.0.0.1", 0 }).result.get();
auto peer = runtime.bindUdp({ "127.0.0.1", 0 }).result.get();
ReplicationServer server;
ReplicationChannel serverChannel(listener);
std::random_device randomDevice;
const auto session = std::uniform_int_distribution<uint64_t>(1)(randomDevice);
ReplicationClient client(listener->localEndpoint(), session);
ReplicationChannel clientChannel(peer);
```

Вызывайте обе стороны один раз за фиксированный шаг 20 мс. При раздельном запуске оставьте в каждом процессе только его сторону. Если шаг физики изменён, заведите для сети отдельный аккумулятор времени. Внутри кадра канал проверяет готовность результата без ожидания.

```cpp
serverChannel.step(server);
clientChannel.step(client, { 1.0f, 0.0f, 0.0f });
```

В рендере вызовите `client.sample(fixedStepAlpha)`, где `fixedStepAlpha` лежит в диапазоне от 0 до 1. Сопоставление сетевого `NetworkId` с объектом сцены хранит игра. Для корневых объектов можно применить позу так, если в `objects` уже есть соответствующие `ECS::Object::ObjPtr`.

```cpp
const auto view = client.sample(fixedStepAlpha);
for (const auto& [id, state] : view) {
    if (auto it = objects.find(id); it != objects.end() && it->second->isAlive()) {
        it->second->getTransform()->setLocalPose(state.position, state.rotation);
    }
}
```

Сервер выделяет игроку ID при подключении. `client.localId()` вернёт его после первого снимка. Для остальных объектов есть `server.spawn(initial)`, `server.setState(id, state)` и `server.despawn(id)`. Игра выбирает префаб при появлении нового ID в `view` и убирает его при исчезновении. Не записывайте позу одновременно из сетевого представления и локальной физики в один и тот же объект.

#### Почему локальный и удалённый игроки движутся по-разному

- **Локальный игрок.** Клиент применяет ввод сразу. Сервер ограничивает длину вектора направления единицей и выполняет максимум одну команду игрока за тик. Встроенный `MoveKinematic` задаёт скорость до пяти единиц в секунду. Можно передать в оба конструктора свою функцию `MovementStep`. Она должна воспроизводить шаг по состоянию и направлению без побочных эффектов, поскольку клиент может вызвать её повторно.
- **Сверка.** Пусть клиент уже выполнил команды 41–44, а сервер прислал состояние после 42. Клиент принимает серверную позу и скорость, удаляет команды по 42 включительно и заново применяет 43 и 44. Так сохранится движение, которое сервер ещё не видел. Повторный или старый снимок игнорируется.
- **Другие объекты.** Сервер отправляет полные снимки раз в два тика. Клиент хранит до 16 снимков и целится на четыре тика (80 мс) позади последнего при получении пакета. Между двумя снимками он линейно интерполирует позицию и скорость, а кватернион поворота интерполирует через SLERP. При нехватке данных объект остаётся в последней известной позе. Создание и удаление видны на границе снимка.

#### Потери и пределы

Каждый пакет ввода повторяет до 64 неподтверждённых команд. При заполнении очереди предсказание приостанавливается до подтверждения. Если клиент 250 тиков не получает свежих снимков, он переходит в `TimedOut` и очищает локальный мир. Сервер удаляет неактивного игрока через тот же интервал. Для нового подключения создайте клиента с новым номером сессии и новым сокетом.

Снимок версии 1 содержит 33 байта заголовка и 44 байта на объект. Лимит в 24 объекта вместе с игроками даёт 1089 байт на снимок при бюджете 1200. Протокол использует little-endian и проверяет размер, версию, идентификаторы и числовые значения. Сериализация и проверка пакетов находятся в `replicationProtocol.cpp`.

### 6.2 Загрузка контента

Фактическое использование из `ContentService` (единственный код в `src/`, собирающий `DownloadRequest`):

`src/engine/resourceModule/contentService.cpp:L172-L178`
```cpp
		request.destination = STORAGE::Child(mRoot, relative);
		request.size = archive.size;
		request.identity = hash;
		request.http.url = baseUrl + (baseUrl.ends_with('/') ? "" : "/") + relative;
		request.http.allowInsecureLocalhost = allowLocalhost;
		request.verify = [hash](const auto& path) { return STORAGE::Sha256(path) == hash; };
		request.commit = [] { return STORAGE::CommitPersistent(); };
		result.push_back(manager.download(std::move(request)));
```

Идея: `identity = sha256` делает `.part` привязанным к конкретному содержимому; если манифест сменил хэш, старый частичный файл не будет «доклеен».

## 7. Конфигурация

| Параметр | Где | Эффект |
|---|---|---|
| `USE_NETWORK` | `cmake/EngineOptions.cmake:L10`, проверка `cmake/Networking.cmake:L5-L7` | OFF: функция конфигурации выходит, остаётся `OfflineHttpClient` |
| `IKIGAI_NETWORK_TLS` | `cmake/EngineOptions.cmake:L11`, `cmake/Networking.cmake:L31`, `:L62` | HTTPS/WSS через OpenSSL; без него `capabilities().tls == false` |
| `IKIGAI_NETWORK_ASIO` / `IKIGAI_NETWORK_WEB` | `cmake/Networking.cmake:L29`, `:L9` | Нативный или браузерный бэкенд |
| `HttpRequest.timeoutSeconds`, `caBundle`, `allowInsecureLocalhost`, `maxBodyBytes` | `src/engine/networkModule/httpClient.h:L32-L40` | Параметры запроса |
| `DefaultTimeout` | `src/engine/networkModule/networkRuntime.h:L31` | 30 000 мс |

## 8. Ограничения и типичные ошибки

- UDP-канал требует `runtime.capabilities().udp`. В браузере и при `USE_NETWORK=OFF` доступны функции симуляции и кодек. Сторонний транспорт может передавать пакеты прямо в `server.step` и `client.step`.
- Сессия рассчитана на доверенную сеть. Связка адреса, порта, ID и номера сессии отсеивает чужие и устаревшие команды, но не обеспечивает аутентификацию или шифрование. TLS для HTTP и WebSocket на игровой UDP не распространяется.
- Для `ReplicationChannel` выделите отдельный сокет. `UdpSocket::exchange` занимает оба направления и обрабатывает до 64 дейтаграмм в каждую сторону за вызов. Ошибки транспорта приходят через `NetworkError` при получении результата.
- Одно чтение и одна запись одновременно на сокет; вторая вызовет `invalidArgument`.
- `IHttpClient::get` запрещён на Web; используйте `getAsync`.
- Колбэки `getAsync` выполняются на io-потоке; тяжёлую работу и доступ к ECS переносите через `dispatch` + `poll`.
- Отмена и таймаут доставляются событием (таймер дедлайна + колбэк отмены); опроса с шагом 10 мс больше нет.

!!! bug "Подозрение"
    `NetworkRuntime::dispatch` бросает исключение при переполнении очереди (1024), а `poll` по умолчанию забирает 64 за кадр. Если когда-нибудь завершения будут генерироваться быстрее 64 за кадр, очередь будет расти до исключения. Сейчас потребителей нет, поэтому только наблюдение.

## 9. Связанные уроки курса

- [Корутины](../../course/c1-architecture/coroutines.md) - `asio::awaitable` как корутина с суспендом на io-поток; сравнение с планировщиком корутин движка.
- [Загрузка ресурсов](../../course/c1-architecture/resource-management.md) - возобновляемые загрузки и атомарная публикация (`rename`).
- Смежные страницы: [Скриптинг](scripting.md), [Редактор](editor.md).
