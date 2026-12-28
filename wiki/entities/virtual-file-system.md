---
type: entity
title: Виртуальная файловая система (FileSystem, UserStorage, PlayerProfileService)
tags: [resources, foundation, suspected-defect]
created: 2026-11-08
updated: 2026-12-26
sources: [raw/research/03-resources-assets-scripting-build.md]
verified_at: ebeca4c9
---

# Виртуальная файловая система

Перепроверено по коду на коммите ebeca4c9. Подробная страница: `handbook/engine/resources/vfs.md`.

## Факты

- `FileSystem` - фасад над вектором монтирований `FileSystemInternal` (pimpl): `src/engine/resourceModule/fileSystem/fileSystem.h:L95-L156`, `src/engine/resourceModule/fileSystem/fileSystem.cpp:L322-L378`.
- Монтирования: `mountNative` (`src/engine/resourceModule/fileSystem/fileSystem.cpp:L636-L638`), `mountStorage` (`:L639-L650`), `mountZip` (`:L651-L689`), `addSdlFileSystem` (`:L699-L705`, нужен `USE_SDL`), `addAndroidAssetFileSystem` (`:L706-L712`, нужен `OCULUS`), `unmount` (`:L713-L721`).
- Порядок: `ordered()` идёт по монтированиям с конца и делает `stable_sort` по убыванию длины alias; `resolve()` берёт первое, где есть `Entry`: `src/engine/resourceModule/fileSystem/fileSystem.cpp:L341-L377`. Позже смонтированное и длиннее alias побеждает.
- Tombstones (`MountInfo::deletedPaths`) останавливают поиск в нижних монтированиях (`:L361-L363`); проверяются в `mountZip` (`:L655-L660`). Файл в позиции родителя блокирует поддерево (`:L364-L372`).
- `/user` и `/cache` зарезервированы: корневой alias `/` их не обслуживает, `mountZip` их отвергает: `src/engine/resourceModule/fileSystem/fileSystem.cpp:L236-L238`, `:L352-L360`, `:L653-L654`, `:L677-L678`.
- Валидация ZIP при монтировании: до 100000 записей, без `\`/ведущего `/`, без дублей без учёта регистра, запись <= 4 GiB, сумма <= 32 GiB: `src/engine/resourceModule/fileSystem/fileSystem.cpp:L667-L684`.
- Счётчик `generation` растёт при каждом mount/unmount (`:L338`, `:L719`, `:L729-L731`). Новое: `lockGeneration(expected)` держит мьютекс монтирований, если поколение совпало (`:L732-L738`).
- `normalizePath` отвергает `:`, `\0`, `//` в начале и `..`: `src/engine/resourceModule/fileSystem/virtualPath.cpp:L7-L25`.
- `File` удерживает `owner` (shared_ptr на `Mount`) и `CursorLease`; параллельное использование курсора - `std::logic_error`: `src/engine/resourceModule/fileSystem/fileSystem.cpp:L379-L448`.
- `File::readAllTask` теперь читает блоками по 64 KiB в пуле ввода-вывода `TaskSystem` (`dispatchIo`), корутина лишь опрашивает билет; кадр-на-блок остался только под Emscripten: `src/engine/resourceModule/fileSystem/fileSystem.cpp:L559-L632`.
- `RangeFile` / `openRange`: окно в native-файле или в STORED-записи ZIP (без ZIP64, без сжатия): `src/engine/resourceModule/fileSystem/fileSystem.h:L36-L48`, `src/engine/resourceModule/fileSystem/fileSystem.cpp:L124-L231`, `:L801-L820`. Потребитель - `src/engine/resourceModule/virtualMeshLoader.cpp:L54`, `:L98` (загрузчик переехал в `resourceModule`).
- Loose-монтирование по умолчанию делает `MountLooseAssets`: `assets/engine`, затем каждый `assets_packs/<id>` с `pack.json` (по алфавиту), затем `assets/game`, всё на `/`; Android/Quest читают `/content_packs.json`: `src/engine/resourceModule/contentPacks.cpp:L53-L86`. В `Core::Core`: `/cache` и `/user` профилем, затем релиз ContentService либо loose: `src/engine/coreModule/core/core.cpp:L177-L232`.
- `UserStorage`: SDL storage или native, `writeAtomic` через tmp+rename, `read` до 64 MiB, `commit()` ждёт IndexedDB на Web: `src/engine/resourceModule/fileSystem/userStorage.h:L10-L38`, `src/engine/resourceModule/fileSystem/userStorage.cpp:L77-L118`, `:L206-L241`.
- `PlayerProfileService`: `profiles/<id>/profile.json` со схемой `{schemaVersion:1,data}` через serdepp-дескриптор `ProfileDescriptorV1`, id `[a-z0-9_-]{1,64}`, резерв `.bak`, монтирует `/cache` в конструкторе и `/user` в `select`: `src/engine/resourceModule/playerProfile.cpp:L19-L36`, `:L80-L100`, `:L128-L146`.
- Запись нового файла через `getFile(WRITE)` при пустом `resolve` идёт в самое новое самое специфичное монтирование: `src/engine/resourceModule/fileSystem/fileSystem.cpp:L826-L832`.

- `getNativeWatchPath` для отсутствующего файла ищет ближайший существующий родительский каталог на диске. Это позволяет заметить создание зависимости после неудачной перезагрузки. `src/engine/resourceModule/fileSystem/fileSystem.cpp:L763-L782`.

## История изменений

- С черновика: `readAllTask` перешёл на пул ввода-вывода; появились `lockGeneration`, `getLiveFile`/`listLiveDirectory` (тонкие обёртки), `CursorLease`; loose-монтирование вынесено в `MountLooseAssets` и включает паки `assets_packs/`; `VirtualMeshLoader` переехал в `resourceModule`.
- `getFile` по-прежнему возвращает непустой `shared_ptr<File>` (`src/engine/resourceModule/fileSystem/fileSystem.cpp:L821-L858`), так что подозрение о `nullptr` в `TextureLoader::reloadResource` неактуально (этот код переписан).
- `addMemoryFileSystem` по-прежнему без вызовов (`src/engine/resourceModule/fileSystem/fileSystem.cpp:L696-L698`).

## Подозрения и открытые вопросы

- Исправлена повторная выборка `Entry` в `isFileExist` и `isDir`. Оба метода используют запись из результата `resolve`. `src/engine/resourceModule/fileSystem/fileSystem.cpp:L350-L360`, `src/engine/resourceModule/fileSystem/fileSystem.cpp:L742-L749`.
- Сохраняется: `ProfileHandle::writeFile` совпадает с `writeFileAtomic` (`src/engine/resourceModule/playerProfile.cpp:L56-L58`).
- Поведение обычного `getFile` для ZIP64-архивов (через vfspp/miniz) не проверялось.

Связанные: [[resource-manager]], [[content-service]], [[app-lifecycle]], [[virtual-geometry-runtime]].
