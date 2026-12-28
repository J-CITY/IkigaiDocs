---
type: entity
title: ContentService, релизы контента и DownloadManager
tags: [resources, foundation, open-question]
created: 2026-11-08
updated: 2026-12-26
sources: [raw/research/03-resources-assets-scripting-build.md, raw/research/09-ai-audio-network-editor-ui.md]
verified_at: ebeca4c9
---

# ContentService, релизы контента и DownloadManager

Перепроверено по коду на коммите ebeca4c9. Подробные страницы: `handbook/engine/resources/content-delivery.md`, `handbook/engine/resources/asset-pipeline.md`.

## Факты

- `ContentService(FileSystem&, root, platform)` создаётся в `Core::Core` с корнем `storageRoot/content`; платформа - `windows/linux/android/ios/macos/web`: `src/engine/coreModule/core/core.cpp:L213-L225`. API - `stageLocal`, `download`, `activate`, `restore`, `release`; `validate`/`verify` приватные: `src/engine/resourceModule/contentService.h:L9-L28`.
- Манифест - типизированные serdepp-дескрипторы `ContentManifestV1`/`ContentArchive` с диапазонами (`schemaVersion=1`, `minEngineVersion` 0..1, `archives` 1..128, `size <= 2^34`): `src/engine/resourceModule/contentService.cpp:L13-L51`. `validate` дополнительно проверяет платформу (`any` или своя), `releaseId` `[a-zA-Z0-9_-]{1,80}`, `path == archives/<sha256>.zip`, `deletedPaths`, ключи `files` (не `/`, не под `/user/`, `/cache/`): `:L58-L84`.
- `verify` монтирует архивы в отдельный `FileSystem`, сверяет размер и SHA-256, читает каждый видимый файл и сверяет хэш, требует `/resource-map.json` и проверяет привязки текстур: `src/engine/resourceModule/contentService.cpp:L86-L132`.
- `stageLocal`: копирует архивы через `.install` + rename, `verify`, пишет `content/releases/<id>.json`: `src/engine/resourceModule/contentService.cpp:L134-L160`.
- `activate`: `verify`, монтирование новых архивов до размонтирования старых, `previous.json`, `active.json`, откат при исключении, `CommitPersistent`: `src/engine/resourceModule/contentService.cpp:L182-L216`.
- `restore`: `active.json`, затем `previous.json`; при наличии, но негодности файлов - `runtime_error`; без файлов `false` и loose-монтирование: `src/engine/resourceModule/contentService.cpp:L218-L234`, `src/engine/coreModule/core/core.cpp:L226-L232`.
- `--content-release FILE` -> `stageLocal` + `activate`, loose-активы (в том числе паки) не монтируются: `src/engine/coreModule/core/core.cpp:L226-L229`, `src/engine/coreModule/core/application.cpp:L39`.
- `download` ставит задачу на архив (`destination = content/archives/<sha>.zip`, `identity = sha256`); манифест должен быть доверенным: `src/engine/resourceModule/contentService.cpp:L162-L180`, `src/engine/resourceModule/contentService.h:L7-L8`.
- `DownloadManager`: один рабочий поток (native) или кооперативные вызовы (Web), очередь до 64, ретраи `min(retries,5)` с паузой `250ms << attempt`: `src/engine/networkModule/downloadManager.cpp:L205-L240`, `:L329-L330`.
- Протокол докачки: `*.part` + `*.part.meta`, `Range: bytes=<offset>-`, 206 с точным `Content-Range`, 200 перезапускает с нуля, `Accept-Encoding: identity`, публикация rename после `verify`: `src/engine/networkModule/downloadManager.cpp:L39-L133`.
- Контент-паки `assets_packs/<id>/pack.json` (`id`, `platforms`, `requires`) - отдельный механизм от релизов: `src/engine/resourceModule/contentPacks.cpp:L53-L86`, `utils/assets/content_packs.py:L49-L104`.

- Внешняя игра может дополнить VFS через `game.mountContent` после восстановления или активации релиза. `src/engine/coreModule/core/core.cpp:L225-L235`.

## История изменений

- **Сборщик релизов удалён.** `utils/build/resource_builder/` (`build_content.py`, `serve_content.py`, `content.example.json`) удалён коммитом `6c977892`; производителя манифестов в дереве нет, формат известен только по потребителю. Тестовых драйверов `utils/tests/content/*` тоже нет.
- Манифест переведён на типизированный дескриптор; `fromRelease` в нём не читается.
- Потребителей `ContentService::download` и `DownloadManager` в `src/` по-прежнему нет.

## Подозрения и открытые вопросы

- Сохраняется: `validate` не отвергает ключ ровно `user`/`cache` (`src/engine/resourceModule/contentService.cpp:L79`); защиту даёт `mountZip` (`src/engine/resourceModule/fileSystem/fileSystem.cpp:L677-L678`).
- Нет подписи манифеста: целостность по хэшам, подлинность не проверяется.
- Как продукт получает манифест и собирает релизы - в репозитории не определено.
- Стоимость старта: `restore -> activate -> verify` читает и хэширует весь релиз при каждом запуске.

Связанные: [[virtual-file-system]], [[resource-manager]], asset-pipeline, [[network-runtime]].
