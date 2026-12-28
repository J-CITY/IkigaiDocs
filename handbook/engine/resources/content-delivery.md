---
title: Доставка контента - релизы, ContentService и DownloadManager
description: Манифест релиза (типизированный дескриптор), валидация/verify/stage/download/activate/restore, протокол докачки; релизный сборщик в дереве отсутствует
verified_at: ebeca4c9
lines_synced_from: ebeca4c9
---

# Доставка контента - релизы, ContentService и DownloadManager

## 1. Назначение и границы

Страница описывает путь от набора ZIP-архивов и JSON-манифеста до смонтированного в VFS **неизменяемого релиза**: `ContentService` в движке проверяет, ставит, активирует и при следующем запуске восстанавливает релиз; `DownloadManager` умеет докачивать архивы по HTTP. Что не входит: сама VFS ([E4.1](vfs.md)), формат отдельных ассетов ([E4.4](asset-pipeline.md)), HTTP-клиент и сокеты ([E7.4](../gameplay/network.md)).

!!! warning "Не подтверждено"
    В черновике страницы описывался сборщик `build_content.py` (`build`/`patch`/`verify`) и `serve_content.py`. Они **удалены из дерева** коммитом `6c977892` (`utils/build/resource_builder/` больше нет; остались лишь устаревшие `__pycache__`). Поиск по `utils/`, `testModule/`, `platform/`, `cmake/` не находит ни одного производителя манифестов с `archives/`/`releaseId`. Формат ниже восстановлен по коду потребителя (`ContentService`), а не по генератору; как команда сейчас собирает релизы, в репозитории не определено. Тестовых драйверов `utils/tests/content/*` тоже нет.

!!! info "Вывод"
    Релиз - **content-addressed**: архив называется по SHA-256 своего содержимого (`archives/<sha256>.zip`), а манифест перечисляет архивы и хэш каждого логического файла. Так одна и та же проверка (хэш) служит и контролем целостности, и идентификатором для кэша/докачки.

Не путайте релизы с **контент-паками** `assets_packs/<id>/` ([E4.4](asset-pipeline.md)): паки - это каталоги исходных активов, которые монтируются «как есть» либо раскладываются скриптом `utils/assets/content_packs.py stage` под платформу; релиз - ZIP-слой, проверенный по манифесту.

Сборка через Build Manager публикует каталог поставки с `build-report.json`. Для проверки такого каталога используйте `asset_pipeline.py verify`. Формат `--content-release` требует отдельного манифеста и архивов. [Проверка поставки](asset-validation.md). `utils/assets/asset_delivery.py:L450-L555`, `src/engine/resourceModule/contentService.cpp:L19-L51`.

## 2. Место в архитектуре

```mermaid
flowchart LR
    rel["release dir (внешний производитель)<br/>&lt;releaseId&gt;.json<br/>archives/&lt;sha&gt;.zip"] -->|"HTTP"| dl["DownloadManager"]
    dl --> stage["storageRoot/content/archives"]
    rel -->|"--content-release: stageLocal"| stage
    stage -->|"verify + activate"| vfs["FileSystem: mountZip /"]
    vfs --> act["content/active.json<br/>content/previous.json"]
    act -->|"следующий запуск: restore()"| vfs
```

`ContentService` создаётся в `Core::Core` с корнем `storageRoot / "content"` и платформой (`windows`, `linux`, `android`, `ios`, `macos`, `web`) (`src/engine/coreModule/core/core.cpp:L213-L225`) и регистрируется в `ServiceManager` (`src/engine/coreModule/core/core.cpp:L236`).

## 3. Основные типы

| Тип / файл | Файл:строки | Роль |
|---|---|---|
| `ContentService` | `src/engine/resourceModule/contentService.h:L9-L28` | Публичные: `stageLocal`, `download`, `activate`, `restore`, `release()`; приватные: `validate`, `verify` |
| `ContentManifestV1`, `ContentArchive` | `src/engine/resourceModule/contentService.cpp:L19-L51` | Типизированные serdepp-дескрипторы манифеста и архива (диапазоны через `DATA::JsonIntegerRange`/`JsonContainer`) |
| `ContentService::validate` | `src/engine/resourceModule/contentService.cpp:L58-L84` | Десериализация дескриптора + проверки платформы, id, архивов, каталога |
| `ContentService::verify` | `src/engine/resourceModule/contentService.cpp:L86-L132` | Полная проверка архивов и каталога файлов |
| `ContentService::stageLocal` | `src/engine/resourceModule/contentService.cpp:L134-L160` | Копирование архивов локального релиза в хранилище |
| `ContentService::download` | `src/engine/resourceModule/contentService.cpp:L162-L180` | Постановка скачивания архивов в `DownloadManager` |
| `ContentService::activate` | `src/engine/resourceModule/contentService.cpp:L182-L216` | Монтирование, запись `active.json`/`previous.json` |
| `ContentService::restore` | `src/engine/resourceModule/contentService.cpp:L218-L234` | Восстановление при старте |
| `DownloadRequest/DownloadHandle` | `src/engine/networkModule/downloadManager.h:L7-L25` | Параметры скачивания и результат (`shared_future<path>`) |
| `DownloadManager` | `src/engine/networkModule/downloadManager.h:L28-L38` | Очередь, рабочий поток, докачка |

## 4. Потоки данных и последовательности вызовов

### 4.1 Схема манифеста релиза

Поля `ContentManifestV1` (`src/engine/resourceModule/contentService.cpp:L33-L51`):

```json
{
  "schemaVersion": 1,
  "releaseId": "development-1",
  "platform": "any",
  "minEngineVersion": 1,
  "archives": [
    { "path": "archives/<sha256>.zip", "sha256": "<sha256>", "size": 123456, "deletedPaths": [] }
  ],
  "files": { "shaders/a.glsl": "<sha256 файла>", "resource-map.json": "<sha256>" }
}
```

Ключи `files` - **логические пути без ведущего `/`**, значения - SHA-256 содержимого. Поле `fromRelease` старых патч-манифестов в типизированном дескрипторе отсутствует (дескриптор его не читает; ошибка при его наличии в коде не предусмотрена).

Правила проверки. Диапазоны задаются в самом дескрипторе, остальное - в `validate` (`src/engine/resourceModule/contentService.cpp:L58-L84`):

| Проверка | Строки |
|---|---|
| `schemaVersion == 1`, `minEngineVersion` в `[0, 1]` (дескриптор) | `:L42-L45` |
| `archives` - массив 1..128 элементов; `files` - объект (дескриптор) | `:L48-L49`, `:L15` |
| `size` архива в `[0, 2^34]` (16 GiB) (дескриптор) | `:L28`, `:L16` |
| `platform` равен `"any"` или платформе сборки | `:L60-L62` |
| `releaseId` по регулярному выражению `[a-zA-Z0-9_-]{1,80}` | `:L63-L65` |
| `sha256` архива - 64 hex; `path == "archives/" + sha256 + ".zip"` | `:L67-L72` |
| каждый `deletedPaths` проходит `FileSystem::normalizePath` | `:L73-L75` |
| ключи `files`: не `/`, не под `/user/` или `/cache/`, значения - 64 hex | `:L77-L82` |

!!! info "Вывод"
    Манифест теперь разбирается типизированным дескриптором с диапазонами на этапе загрузки (правило проекта: serdepp-дескрипторы, проверка на load time). Это заменило прежнюю «ручную» проверку полей JSON.

### 4.2 Раскладка архива

Движок ожидает ZIP, смонтируемый через `FileSystem::mountZip` ([E4.1](vfs.md)): уникальные имена без учёта регистра, без `..`, без резервных путей, ≤100000 записей. Для потоковых `.vmesh` нужны записи `STORED` без ZIP64 (`ZipRangeBacking::storedExtent`, `src/engine/resourceModule/fileSystem/fileSystem.cpp:L176-L230`); остальные файлы читаются обычным путём и могут быть сжаты. Файл `resource-map.json` **обязателен**: `verify` требует его и прогоняет `ResourceResolver::texture` по всем ключам (`src/engine/resourceModule/contentService.cpp:L124-L131`); его схема - `{"schemaVersion":1,"textures":{<logical>:{"kind":"file"|"atlas","path":...,"metadata":...,"region":...}}}` ([E4.2](resource-managers.md)).

### 4.3 Патчи и порядок слоёв

Патч-релиз - это обычный список `archives`, где поздние архивы перекрывают ранние, а `deletedPaths` позднего архива закрывают нижние слои. Архивы монтируются в порядке массива (`src/engine/resourceModule/contentService.cpp:L188-L190`), поэтому порядок в манифесте семантически значим. Отдельного формата диффа нет: «удаление» и «перекрытие» полностью реализуются стеком VFS ([E4.1](vfs.md)).

```mermaid
flowchart TD
    v2["Релиз v2<br/>archives: [A, B]<br/>B = изменённые файлы<br/>B.deletedPaths = исчезнувшие"] --> mount["mountZip в порядке списка:<br/>B смонтирован позже => перекрывает A"]
```

### 4.4 Движок: проверка `verify`

`ContentService::verify` (`src/engine/resourceModule/contentService.cpp:L86-L132`):

1. Создаёт **отдельный** `FileSystem candidate` и монтирует в него все архивы на `/` вместе с их `deletedPaths` (`:L87-L94`) - живая VFS не затрагивается.
2. Для каждого архива сверяет размер и SHA-256 (`STORAGE::Sha256(path)`) (`:L90`).
3. Рекурсивно обходит `candidate` через `listDirectory` и собирает видимые файлы; их число обязано равняться размеру `files`, каждое имя должно быть в `files` (`:L96-L114`).
4. Читает **каждый** видимый файл целиком (проверка CRC ZIP и распаковки) и сравнивает SHA-256 с манифестом (`:L115-L122`).
5. Требует `/resource-map.json` и прогоняет `ResourceResolver::texture` по всем ключам: любая битая привязка текстуры отвергает релиз (`:L124-L131`).

Проверка - O(суммарный размер релиза): весь релиз читается с диска и хэшируется.

### 4.5 Постановка и активация

```mermaid
sequenceDiagram
    participant C as Core::Core
    participant S as ContentService
    participant F as FileSystem
    participant D as Диск (storageRoot/content)
    alt --content-release FILE
        C->>S: stageLocal(FILE)
        S->>S: validate(manifest)
        S->>D: copy archives/&lt;sha&gt;.zip (.install, rename)
        S->>S: verify(manifest)
        S->>D: releases/&lt;id&gt;.json
        C->>S: activate(manifest)
    else обычный запуск
        C->>S: restore()
        S->>S: activate(active.json) или previous.json
    end
    S->>S: verify(manifest)
    S->>F: mountZip(path, "/", deletedPaths) для каждого архива
    S->>D: previous.json = прежний active.json (если проверен и отличается)
    S->>D: active.json = manifest
    S->>F: unmount старые mMounts
    S-->>C: shared_future (CommitPersistent)
```

`stageLocal` (`src/engine/resourceModule/contentService.cpp:L134-L160`): валидирует манифест, затем для каждого архива берёт источник `manifest_dir / archives/<sha>.zip`, проверяет его размер и хэш, пропускает копирование, если целевой файл уже совпадает, иначе копирует в `<target>.install`, удаляет прежний файл и переименовывает. После `verify` пишет `releases/<releaseId>.json` атомарно. **Активации не выполняет.**

`activate` (`:L182-L216`): сначала `verify`, затем **монтирует новые архивы до размонтирования старых** (чтобы не оставить VFS без контента при ошибке), записывает `previous.json` (только если прежний `active.json` сам проходит `verify` и отличается от нового), пишет `active.json` и лишь после этого размонтирует прежние `mMounts` (`:L210-L213`). При исключении откатывает новые монтирования (`:L204-L209`). Возвращает `CommitPersistent()` (на Web - после синхронизации IndexedDB).

`restore` (`:L218-L234`): по очереди пробует `active.json`, `previous.json`; первая успешно активированная версия возвращает `true`. Если файлы релизов существуют, но ни один не активировался, **бросает** `runtime_error("No valid installed content release")`; если файлов нет вовсе - возвращает `false`, и `Core::Core` монтирует loose-активы (`src/engine/coreModule/core/core.cpp:L230-L232`).

### 4.6 Скачивание

`ContentService::download(manager, trustedManifest, baseUrl, allowLocalhost)` (`src/engine/resourceModule/contentService.cpp:L162-L180`) для каждого архива формирует `DownloadRequest`:

- `destination = mRoot/archives/<sha>.zip`, `size`, `identity = sha256`;
- URL = `baseUrl + "/" + path` (слэш добавляется при необходимости), `allowInsecureLocalhost` берётся из аргумента;
- `verify = SHA-256 файла равен ожидаемому`, `commit = CommitPersistent`.

Манифест сервис **сам не скачивает**: параметр называется `trustedManifest`, а комментарий в заголовке уточняет, что вызывающий обязан предоставить доверенный манифест (`src/engine/resourceModule/contentService.h:L7-L8`). Цепочка доверия (подпись манифеста, TLS-пиннинг) в проверенном коде отсутствует.

!!! warning "Не подтверждено"
    В `src/` нет вызовов `ContentService::download` и нет создания `DownloadManager` вне собственных файлов; тестовых драйверов в `testModule/` и `utils/tests/` тоже нет. Как продукт будет получать манифест и вызывать скачивание, в коде не определено.

## 5. Жизненный цикл ключевых объектов

- **Релиз на устройстве**: `archives/<sha>.zip` (общие для релизов, переиспользуются, если хэш совпал) -> `releases/<id>.json` (после `stageLocal`) -> `active.json` (текущий) и `previous.json` (прежний известно-хороший).
- **Скачивание**: `queued -> prepare (.part, .part.meta) -> headers -> body... -> finish (verify) -> publish (rename) -> commit -> promise`.
- **Монтирования релиза**: `mMounts` живут до следующего `activate`; деструктор `ContentService` не определён, VFS разрушается позже в `~Core`.

## 6. Практические примеры

### Протокол докачки `DownloadManager`

Основной цикл рабочего потока (`src/engine/networkModule/downloadManager.cpp:L205-L240`) для каждой работы: `prepare()` -> при `true` `getAsync(...).get()` (потоковое получение через `IHttpClient`) -> `finish()` -> `commit().get()` -> `promise.set_value(destination)`. При исключении - `retries` повторов (по умолчанию 2, не более 5: `std::min(request.retries, 5u)`) с экспоненциальной паузой `250ms << attempt` (`:L226-L231`). Очередь ограничена 64 заданиями, при переполнении `download` бросает исключение (`:L329-L330`).

`prepare()` (`:L39-L88`) реализует **возобновляемую** загрузку:

1. Если целевой файл уже существует, его размер равен `size` и `verify` проходит - загрузка не нужна (`:L43-L47`).
2. Рядом с `destination` лежат `*.part` (данные) и `*.part.meta` (sidecar). Sidecar содержит `url \n identity \n size` (`:L53`).
3. Если sidecar совпал с текущим запросом и `*.part` существует - `offset = размер .part`, иначе 0 (`:L59`); `offset > size` сбрасывается в 0.
4. Если `.part` уже полный и проходит `verify`, он публикуется без сети (`:L62-L65`); полный, но битый - стартуем с нуля.
5. Sidecar переписывается; повреждённый sidecar приводит к полному перезапуску, а не к принятию повреждённых данных (комментарий `:L73`).
6. Заголовки: `Range: bytes=<offset>-` при `offset > 0`, `Accept-Encoding: identity`, `maxBodyBytes = size` (`:L81-L86`).

`headers()` (`:L89-L112`) принимает только 200 и 206; `Content-Encoding` отличный от `identity` отвергается; для 206 `Content-Range` обязан иметь вид `bytes A-B/T` с `A == offset`, `T == size` и `B + 1 == size`; ответ 200 означает «сервер игнорирует Range» - `offset` сбрасывается в 0 и файл перезаписывается. `body()` не пускает превышение объявленного размера (`:L113-L119`). `finish()` закрывает файл, проверяет `offset == size` и `verify(partial)`, затем `publish()` переименовывает `.part` в целевой файл и удаляет sidecar (`:L120-L133`).

На Web (`__EMSCRIPTEN__`) вместо потока работает кооперативный планировщик `Later`/`emscripten_async_call` (`src/engine/networkModule/downloadManager.cpp:L135-L158`, `:L242-L308`) - блокирующего ожидания нет.

### Запуск с локальным релизом

```text
IkigaiEngine --content-release path/to/release/<releaseId>.json
```

При `--content-release` стандартный запуск вызывает `stageLocal` и `activate`. Релиз сам должен содержать нужные ресурсы, включая `/Configs/render.json`. Настройки окна читаются при наличии `/Configs/window.json`. У внешней игры есть дополнительный вызов `game.mountContent` после активации. `src/engine/coreModule/core/application.cpp:L39`, `src/engine/coreModule/core/core.cpp:L225-L250`, `src/engine/coreModule/core/core.cpp:L314-L315`.

## 7. Конфигурация

| Параметр | Где | Эффект |
|---|---|---|
| `--content-release FILE` | `src/engine/coreModule/core/application.cpp:L39` | Локальный релиз: stage + activate |
| `--storage-root DIR` | `src/engine/coreModule/core/application.cpp:L37` | Меняет корень `content/` |
| `retries` | `src/engine/networkModule/downloadManager.h:L16` | Число повторов (максимум 5) |
| `allowInsecureLocalhost` | `src/engine/networkModule/httpClient.h` (поле `HttpRequest`) | Разрешает http для localhost |

## 8. Ограничения и типичные ошибки

- **Двойная верификация при старте**: `restore -> activate -> verify` читает и хэширует весь релиз; кроме того `activate` повторно верифицирует прежний `active.json` (`src/engine/resourceModule/contentService.cpp:L191-L199`). Для больших релизов это заметная стоимость запуска (O(размер релиза)).
- **Нет отката на loose-активы**, если установленный релиз повреждён: `Core::Core` получит исключение из `restore` (`src/engine/resourceModule/contentService.cpp:L230-L232`).
- Платформа манифеста `any` подходит всем; конкретное имя должно точно совпадать со строкой `contentPlatform` (`src/engine/coreModule/core/core.cpp:L213-L224`).
- Манифест не подписан: целостность гарантируется хэшами, **подлинность** - нет.
- Исправлено с момента черновика: `validate` больше не «ручной» разбор полей JSON, а типизированный дескриптор с диапазонами.

!!! bug "Подозрение"
    `ContentService::validate` отвергает ключи каталога, начинающиеся с `/user/` и `/cache/` (`src/engine/resourceModule/contentService.cpp:L79`), но ключ ровно `user` или `cache` даёт нормализованный путь `/user`, который `starts_with("/user/")` не ловит. Дальше защиту обеспечивает `mountZip` (запись по резервному пути вызывает исключение: `src/engine/resourceModule/fileSystem/fileSystem.cpp:L677-L678`), так что эксплуатации нет, но два слоя проверок не идентичны. Подозрение сохраняется.

## 9. Связанные уроки курса

- [Управление ресурсами](../../course/c1-architecture/resource-management.md) - content-addressed хранилища, overlay-патчи, воспроизводимые сборки.

Wiki: `wiki/entities/content-service.md`, `wiki/entities/virtual-file-system.md`.
