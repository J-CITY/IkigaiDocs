---
title: Виртуальная файловая система (VFS), пользовательское хранилище и профили
description: Стек монтирований FileSystem, правила разрешения путей, tombstones, ZIP-валидация, RangeFile, монтирование assets/ и assets_packs/, UserStorage и PlayerProfileService
verified_at: ebeca4c9
lines_synced_from: ebeca4c9
---

# Виртуальная файловая система (VFS), пользовательское хранилище и профили

## 1. Назначение и границы

Страница описывает слой `FileSystem` из `resourceModule`: единое дерево виртуальных путей (`/shaders/x.glsl`, `/user/...`, `/cache/...`), собранное из набора **монтирований** (native-каталоги, ZIP-архивы, пользовательское хранилище, SDL IO, Android assets), а также `UserStorage` и `PlayerProfileService`, которые монтируют `/user` и `/cache`. Не входят сюда: кэширование ресурсов и загрузчики ([E4.2](resource-managers.md)), релизы и скачивание ([E4.3](content-delivery.md)), формат активов ([E4.4](asset-pipeline.md)).

!!! info "Вывод"
    VFS в IkigaiEngine - это **стек наложений (overlay stack)**, а не классическая «таблица точек монтирования» Unix. Один и тот же путь может обслуживаться любым из нескольких монтирований, а победителя определяет порядок монтирования и длина alias. Именно это даёт «игра перекрывает пак, пак перекрывает движок» и «патч-архив перекрывает базовый релиз» без единой строки логики в загрузчиках.

## 2. Место в архитектуре

```mermaid
flowchart TD
    core["Core::Core<br/>src/engine/coreModule/core/core.cpp"] --> fs["FileSystem<br/>(ServiceManager)"]
    core --> prof["PlayerProfileService"]
    core --> content["ContentService"]
    prof -->|"mountNative /cache<br/>mountStorage /user"| fs
    content -->|"mountZip /"| fs
    core -->|"MountLooseAssets:<br/>assets/engine, assets_packs/*, assets/game -> /"| fs
    fs --> loaders["Loaders: Texture, Model, Shader, Material..."]
    fs --> watcher["FileWatcher (native paths)"]
    fs --> vg["VirtualMeshLoader: openRange"]
```

`FileSystem` создаётся в конструкторе `Core` и кладётся в `ServiceManager` (`src/engine/coreModule/core/core.cpp:L150-L151`), поэтому любой загрузчик берёт его через `ServiceManager::Get<FileSystem>()`. Сама реализация скрыта pimpl-ом: публичный класс `FileSystem` держит `std::unique_ptr<FileSystemInternal>` (`src/engine/resourceModule/fileSystem/fileSystem.h:L95-L96`).

### Порядок монтирований по умолчанию

```mermaid
flowchart LR
    A["1. /cache<br/>native, writable<br/>(PlayerProfileService ctor)"] --> B["2. /user<br/>storage mount<br/>(select profile)"]
    B --> C{"--content-release<br/>или restore() успешен?"}
    C -->|да| D["3. ZIP-архивы релиза -> /<br/>(ContentService::activate)"]
    C -->|нет| E["3. assets/engine -> /<br/>4. assets_packs/* (по алфавиту) -> /<br/>5. assets/game -> /"]
```

Ветвление - `src/engine/coreModule/core/core.cpp:L225-L232`; loose-монтирование делегируется `MountLooseAssets` (`src/engine/coreModule/core/core.cpp:L177-L188`, реализация `src/engine/resourceModule/contentPacks.cpp:L53-L86`).

!!! info "Вывод"
    Раньше `Core` сам монтировал два каталога (`assets/engine`, `assets/game`). Теперь между ними вставлены **feature-паки** `assets_packs/<id>/`: каждый каталог с `pack.json` монтируется на `/` (`ContentPackRoots`, `src/engine/resourceModule/contentPackRoots.cpp:L5-L23`). Имя пака не входит в виртуальный путь - `/shaders/...` одинаков для `assets/engine` и любого пака.

Для внешней игры с `game.mountContent` при обычном запуске сначала монтируется только слой движка. Игра добавляет свои корни после выбора источника, до чтения конфигурации рендера. Этот вызов выполняется и при активном релизе. `src/engine/coreModule/core/core.cpp:L176-L188`, `src/engine/coreModule/core/core.cpp:L225-L243`.

## 3. Основные типы

| Тип | Файл:строки | Роль |
|---|---|---|
| `FileSystem` | `src/engine/resourceModule/fileSystem/fileSystem.h:L95-L156` | Публичный фасад: `mountNative/mountStorage/mountZip/unmount`, `getFile`, `openRange`, `listDirectory`, `writeAtomic`, `generation`, `lockGeneration` |
| `FileSystem::MountInfo` | `src/engine/resourceModule/fileSystem/fileSystem.h:L101-L106` | `id`, `source`, `alias`, `readOnly`, `deletedPaths` (tombstones) |
| `FileSystemInternal` | `src/engine/resourceModule/fileSystem/fileSystem.cpp:L322-L378` | Вектор монтирований, `recursive_mutex`, атомарный `generation` |
| `Mount` | `src/engine/resourceModule/fileSystem/fileSystem.cpp:L239-L259` | Запись монтирования: `MountInfo`, `vfspp::IFileSystemPtr`, опционально `UserStorage`, `ZipRangeBacking`, мьютексы ZIP/memory |
| `Contains` / `Reserved` | `src/engine/resourceModule/fileSystem/fileSystem.cpp:L233-L238` | Принадлежность пути alias; резерв `/user` и `/cache` |
| `FileInternal` | `src/engine/resourceModule/fileSystem/fileSystem.cpp:L379-L448` | Хранит `owner` (shared_ptr на `Mount`) и `CursorLease` - файл удерживает своё монтирование и защищает курсор от параллельного использования |
| `File` | `src/engine/resourceModule/fileSystem/fileSystem.h:L50-L93` | Дескриптор: `read`, `readChunk`, `readStr`, `readAllTask` |
| `RangeFile` / `RangeFileError` | `src/engine/resourceModule/fileSystem/fileSystem.h:L25-L48` | Неизменяемое окно `[offset, size)` в native-файле или в STORED-записи ZIP; коды ошибок `RangeFileErrorCode` |
| `ZipRangeBacking` | `src/engine/resourceModule/fileSystem/fileSystem.cpp:L124-L231` | Индекс ZIP на miniz, `storedExtent` с проверкой локальных заголовков |
| `LooseRangeBacking` | `src/engine/resourceModule/fileSystem/fileSystem.cpp:L88-L122` | `std::ifstream` для range-чтения native-файла |
| `MountLooseAssets` | `src/engine/resourceModule/contentPacks.h:L25` | Монтирование `assets/engine`, паков и `assets/game` на `/` |
| `UserStorage` | `src/engine/resourceModule/fileSystem/userStorage.h:L10-L38` | Песочница данных приложения (SDL storage или native), атомарная запись, `commit()` |
| `PlayerProfileService` | `src/engine/resourceModule/playerProfile.h:L22-L64` | Профили в `profiles/<id>/`, монтирование `/user` и `/cache` |
| `ProfileHandle` | `src/engine/resourceModule/playerProfile.h:L6-L21` | Работа с файлами выбранного профиля относительными путями |

## 4. Потоки данных и последовательности вызовов

### 4.1 Нормализация виртуального пути

`FileSystem::normalizePath` делегирует работу общей функции `NormalizeVirtualPath` (`src/engine/resourceModule/fileSystem/fileSystem.cpp:L449-L451`, `src/engine/resourceModule/fileSystem/virtualPath.cpp:L7-L25`):

1. `\` заменяется на `/`.
2. Бросает `runtime_error`, если в пути есть `:`, `\0`, он начинается с `//` или содержит компонент `..`.
3. Добавляется ведущий `/`, путь проходит `lexically_normal()`, хвостовые `/` обрезаются.

Следствие: путь `C:\x` или `../x` в VFS **не представим** - выход из виртуального дерева закрыт на входе, а не проверкой после разрешения. Загрузчики дополнительно срезают префиксы `assets/engine/` и `assets/game/` на своём уровне (см. [E4.2](resource-managers.md)).

### 4.2 Разрешение пути: «новейшее и самое специфичное побеждает»

`ordered()` перебирает монтирования **с конца** (новейшие первыми), оставляет те, чей alias содержит путь, и затем делает `stable_sort` по убыванию длины alias:

`src/engine/resourceModule/fileSystem/fileSystem.cpp:L341-L349`

```cpp
	std::vector<std::shared_ptr<Mount>> ordered(const std::string& path) const {
		std::lock_guard lock(mutex);
		std::vector<std::shared_ptr<Mount>> result;
		for (auto it = mounts.rbegin(); it != mounts.rend(); ++it)
			if (Contains((*it)->info.alias, path))
				result.push_back(*it);
		std::stable_sort(result.begin(), result.end(), [](const auto& a, const auto& b) { return a->info.alias.size() > b->info.alias.size(); });
		return result;
	}
```

Так как сортировка **устойчивая**, среди монтирований с одинаковой длиной alias сохраняется порядок «новейшее первым». Итого приоритет: (1) длиннее alias, (2) позже смонтировано. Для loose-набора по умолчанию все монтирования лежат на `/`, значит порядок такой: `assets/game` > паки в обратном алфавитном порядке > `assets/engine`.

`resolve()` идёт по этому списку и возвращает первое монтирование, в котором есть запись (`Entry`):

`src/engine/resourceModule/fileSystem/fileSystem.cpp:L350-L363`

```cpp
	std::optional<ResolvedEntry> resolve(const std::string& path) const {
		for (const auto& mount : ordered(path)) {
			if (Reserved(path) && mount->info.alias == "/") {
				return {};
			}
			if (mount->info.deletedPaths.empty() && !Reserved(path) && MissingNativePath(*mount, path)) {
				continue;
			}
			if (auto entry = Entry(*mount, path)) {
				return ResolvedEntry { mount, std::move(*entry) };
			}
			for (const auto& deleted : mount->info.deletedPaths)
				if (Contains(deleted, path))
					return { };
			// …
```

Для отсутствующего компонента обычного пути на диске `MissingNativePath` позволяет пропустить слой без полного поиска. Ссылки, ошибки доступа и файл в позиции родителя требуют обычной проверки. `src/engine/resourceModule/fileSystem/fileSystem.cpp:L264-L293`.

Правила остановки (`:L364-L375`): если **родитель** пути внутри этого монтирования - файл, а не каталог, поиск прекращается (файл «закрывает» поддерево), и для резервных путей поиск не проваливается в нижние монтирования.

```mermaid
sequenceDiagram
    participant L as Loader
    participant F as FileSystem
    participant O as ordered()
    participant M as Mount (по очереди)
    L->>F: getFile("/shaders/a.glsl")
    F->>F: normalizePath
    F->>O: ordered(key)
    O-->>F: [mount_k, ..., mount_1] (длинный alias, потом новейший)
    loop по списку
        F->>M: Entry(mount, key)
        alt запись есть
            M-->>F: победитель
        else путь в deletedPaths (tombstone)
            M-->>F: пусто, нижние монтирования закрыты
        end
    end
    F-->>L: shared_ptr<File> (владеет Mount)
```

### 4.3 Tombstones (`deletedPaths`)

Это механизм **удаления в патч-слое**. ZIP-архив может быть смонтирован со списком `deletedPaths`; если путь (или префикс каталога) совпадает с tombstone и в этом архиве записи нет, `resolve` возвращает «не найдено», не заглядывая в более старые монтирования. В `mountZip` каждая запись проверяется: не `/`, не резервный путь и обязана лежать внутри alias (`src/engine/resourceModule/fileSystem/fileSystem.cpp:L655-L660`). Откуда берутся tombstones - см. [E4.3](content-delivery.md): в дереве больше нет `build_content.py`, а `ContentService` читает `deletedPaths` из манифеста.

!!! info "Вывод"
    Tombstone срабатывает только на монтировании, до которого дошла очередь. Если новее есть монтирование, содержащее этот путь, оно выигрывает раньше - tombstone «удаляет» лишь то, что лежит ниже. Это согласуется с тем, что в `activate` архивы монтируются по порядку манифеста и патч идёт последним.

### 4.4 Резерв `/user` и `/cache`

`Reserved` = `Contains("/user", p) || Contains("/cache", p)` (`src/engine/resourceModule/fileSystem/fileSystem.cpp:L236-L238`). Следствия:

- корневое монтирование `/` **никогда** не обслуживает эти пути (`resolve` `:L352-L354`, `getFile` `:L833`, `writeAtomic` `:L918-L920`);
- `mountZip` отказывается монтировать архив поверх резерва и отвергает архив, в котором есть записи по резервным путям (`:L653-L654`, `:L677-L678`);
- в манифесте релиза запрещены пути под `/user/` и `/cache/` ([E4.3](content-delivery.md)).

Для корневого монтирования контента резервные пути недоступны.

### 4.5 Валидация ZIP при монтировании

`mountZip` (`src/engine/resourceModule/fileSystem/fileSystem.cpp:L651-L689`) строит индекс и отвергает архив при:

| Условие | Строки |
|---|---|
| более 100000 записей | `:L667-L668` |
| пустое имя, ведущий `/`, `\` в имени | `:L674-L675` |
| имя, не проходящее `normalizePath` (`..`, `:`) | `:L676` |
| резервный путь | `:L677-L678` |
| дубликат без учёта регистра (`tolower`) | `:L680-L682` |
| одна запись больше 4 GiB (`1<<32`) или сумма больше 32 GiB (`1<<35`) | `:L683-L684` |

Проверка регистра важна для переносимости: ZIP, собранный на Linux с `A.png` и `a.png`, на Windows/macOS молча превратился бы в одно имя.

### 4.6 Генерация (`generation`) и `lockGeneration`

`FileSystemInternal::add` и `FileSystem::unmount` увеличивают атомарный счётчик (`src/engine/resourceModule/fileSystem/fileSystem.cpp:L338`, `:L719`), а `FileSystem::generation()` его отдаёт (`:L729-L731`). Любая смена набора монтирований инвалидирует кэши ресурсов и in-flight запросы - подробности в [E4.2](resource-managers.md). Это дешёвый аналог «версии файловой системы» (epoch): потребителю достаточно сравнить число.

Новое в API: `lockGeneration(expected)` (`:L732-L738`) возвращает пустой `unique_lock`, если поколение уже не совпадает, и держит `recursive_mutex` монтирований, если совпадает. Менеджеры используют это, чтобы публиковать подготовленное состояние ресурса атомарно относительно монтирования/размонтирования.

### 4.7 Чтение: `File`, `readAllTask`, `RangeFile`

- `getFile` (`:L821-L858`) возвращает `File` даже при неудаче (с пустым `file` внутри), поэтому везде в коде идёт проверка `file->isValid()`. Native-файлы открываются через `NativeDiskFile` (`src/engine/resourceModule/fileSystem/nativeFile.h`).
- Для storage-монтирования чтение копирует байты в `MemoryFile`; запись через `getFile` для storage намеренно не поддерживается - комментарий предписывает `writeAtomic` (`:L834-L844`).
- `File::readAllTask` - корутина (`readFileTask`, `src/engine/resourceModule/fileSystem/fileSystem.cpp:L559-L632`). **Это изменилось**: на нативных платформах чтение блоками по 64 KiB выполняется в пуле ввода-вывода `TaskSystem` (`dispatchIo`, `:L605`), а корутина лишь ждёт готовности билета через `co_await NextFrame()` и проверяет `control->check()` (`:L611-L615`). При полной очереди она повторяет постановку на следующем кадре (`:L606-L610`). Только под Emscripten (один поток) остаётся прежняя схема «блок 64 KiB - один кадр» (`:L577-L584`). Цена прежней схемы (160 кадров на 10 MiB) на десктопе ушла.
- Параллельное использование одного `File` защищено `CursorLease`: операции с курсором во время чтения бросают `std::logic_error` (`:L381-L397`, заголовок `src/engine/resourceModule/fileSystem/fileSystem.h:L76-L77`).
- `openRange` (`src/engine/resourceModule/fileSystem/fileSystem.cpp:L801-L820`) отдаёт `RangeFile` для native-файла (через `LooseRangeBacking`) или для STORED-записи ZIP. Любой другой backing даёт `UnsupportedBacking`. Пример потребителя — `src/engine/resourceModule/virtualMeshLoader.cpp:L54` (потоковая загрузка страниц `.vmesh`) и `:L98` (резидентная загрузка с откатом при `UnsupportedBacking`).

`ZipRangeBacking::storedExtent` отвергает ZIP64, любые методы сжатия кроме 0 (STORED), расхождение локального и центрального заголовков, `extra`-поля ZIP64 и выход полезной нагрузки за границу (`src/engine/resourceModule/fileSystem/fileSystem.cpp:L176-L230`). Поэтому `sync_assets.py pack` пишет `.vmesh` и аудио `.wav`, `.ogg`, `.flac`, `.mp3` как STORED, остальное как DEFLATED (`utils/assets/sync_assets.py:L520-L528`) ([E4.4](asset-pipeline.md)).

## 5. Жизненный цикл ключевых объектов

- **Mount.** Создаётся в `FileSystemInternal::add` (инициализирует `vfspp`-файловую систему, бросает исключение при неудаче: `src/engine/resourceModule/fileSystem/fileSystem.cpp:L328-L338`), живёт до `unmount`. Монтирование хранится как `shared_ptr`, а каждый `File` держит на него `owner` (`src/engine/resourceModule/fileSystem/fileSystem.cpp:L399-L405`), чтобы ZIP не закрылся, пока файл читается - в комментарии сказано, что `vfspp::ZipFile` хранит лишь weak-ссылку на архив.
- **File.** Создаётся на каждый `getFile`; закрывается `close()` или деструктором. Дескрипторы недолговечны и не кэшируются.
- **RangeFile.** Держит `shared_ptr<RangeFileBacking>`; параллельные чтения имеют независимые смещения (комментарий в заголовке `:L46`), но сам backing сериализует чтение `mReadMutex` (`src/engine/resourceModule/fileSystem/fileSystem.cpp:L51-L68`).
- **PlayerProfileService.** Конструктор создаёт каталоги `profiles` и `cache` и монтирует `/cache`; деструктор размонтирует `/user` и `/cache` (`src/engine/resourceModule/playerProfile.cpp:L89-L100`).

## 6. Практические примеры

### Типы монтирований и их источники

| Метод | Назначение | Где вызывается |
|---|---|---|
| `mountNative` / `addNativeFileSystem` | каталог диска | `src/engine/resourceModule/contentPacks.cpp:L79-L84` (assets, паки), `PlayerProfileService` (`/cache`, `src/engine/resourceModule/playerProfile.cpp:L95`) |
| `mountStorage` | каталог внутри `UserStorage`, alias `/user` | `PlayerProfileService::select` (`src/engine/resourceModule/playerProfile.cpp:L142`) |
| `mountZip` / `addZipFileSystem` | ZIP с валидацией | `ContentService::activate` |
| `addSdlFileSystem` | SDL IO (Android, iOS read-only); без `USE_SDL` бросает исключение | `src/engine/resourceModule/contentPacks.cpp:L42-L44`, `:L74-L77` |
| `addAndroidAssetFileSystem` | `AAssetManager`, только `OCULUS`; иначе исключение | `src/engine/resourceModule/contentPacks.cpp:L37-L41` |
| `addMemoryFileSystem` | `vfspp::MemoryFileSystem` | в `src/engine` и `testModule` вызовов не найдено |

Код: `src/engine/resourceModule/fileSystem/fileSystem.cpp:L636-L712`.

!!! info "Вывод"
    `addMemoryFileSystem` объявлен и реализован (`src/engine/resourceModule/fileSystem/fileSystem.cpp:L696-L698`), но поиск по `src/engine` и `testModule` вызовов не нашёл - вероятно, неиспользуемый API. По правилам проекта удаление «подозрительного легаси» требует явного выбора владельца, поэтому здесь это лишь наблюдение. Сам `memory`-код в `Mount` (`memoryMutex`, `lockMemory`) нужен и для storage-монтирования (оно построено на `MemoryFileSystem`, `:L644`).

### Монтирование loose-активов по умолчанию

`src/engine/resourceModule/contentPacks.cpp:L79-L84`

```cpp
#else
	for (const auto& pack : ContentPackRoots(root)) {
		files.addNativeFileSystem(pack.generic_string(), "/");
	}
	files.addNativeFileSystem(root + "assets/game/", "/");
#endif
```

`assets/game/` монтируется последним, поэтому он **новее** и перекрывает паки и `assets/engine/` на том же alias `/`. Паки идут по алфавиту (`src/engine/resourceModule/contentPackRoots.cpp:L15-L22`), поэтому при совпадении относительного пути в двух паках побеждает алфавитно более поздний. Правило проекта: один относительный путь живёт в одном месте (`AGENTS.md`, раздел «Resources») - перекрытие допустимо, но не должно быть нормой.

Варианты платформ: Android и Quest монтируют APK-дерево: `engine`, затем `packs/<id>` для каждого id из `/content_packs.json`, затем `game` (`src/engine/resourceModule/contentPacks.cpp:L64-L72`; чтение списка `:L17-L34`); iOS - те же три слоя через SDL read-only (`:L74-L78`). `FindLooseAsset` повторяет приоритет «game, потом паки с конца, потом engine» для инструментов, которым нужен путь на диске (`:L88-L109`).

### Хранилище и профили

`UserStorage` (`src/engine/resourceModule/fileSystem/userStorage.h:L10-L38`) - все пути относительны корню и UTF-8. Конструкторы: `UserStorage(root)` и `UserStorage(org, app)`; во втором случае при `USE_SDL` операции идут через `SDL_OpenUserStorage` (`src/engine/resourceModule/fileSystem/userStorage.cpp:L24-L26`). Ключевые свойства:

- `read` ограничен лимитом по умолчанию 64 MiB (`src/engine/resourceModule/fileSystem/userStorage.h:L26`);
- `writeAtomic` пишет во временный файл `key.tmp-<ticks>-<seq>` и переименовывает (`src/engine/resourceModule/fileSystem/userStorage.cpp:L98-L118`); без SDL вызывается `STORAGE::WriteAtomic`;
- каждая операция открывает короткоживущий `StorageSession` и берёт `mMutex`, т.е. операции с хранилищем сериализованы;
- `commit()` на native уже «готов» (`ReadyCommit`), на Emscripten резолвится после синхронизации IndexedDB (`src/engine/resourceModule/fileSystem/userStorage.cpp:L206-L241`).

`PlayerProfileService` хранит профиль как `profiles/<id>/profile.json` со схемой `{"schemaVersion":1,"data":...}`; разбор идёт через типизированный serdepp-дескриптор `ProfileDescriptorV1` с диапазоном версии (`src/engine/resourceModule/playerProfile.cpp:L19-L36`). Идентификатор: 1-64 символа `[a-z0-9_-]` (`:L80-L86`). `save()` сначала копирует прежний `profile.json` в `.bak`, потом пишет новый атомарно (`:L163-L173`); `select()` и `load()` при порче основного файла читают `.bak` (`:L128-L146`, `:L153-L162`). Если схема не поддерживается, откат на `.bak` не выполняется - `UnsupportedProfileSchema` пробрасывается (`:L135-L136`, `:L157-L158`), чтобы будущая схема не затиралась резервной копией.

`Core::Core` выбирает корень хранилища (`--storage-root` либо `AppDataPath(org, app)`), создаёт профиль `--profile` (по умолчанию `default`) если его нет и выбирает его (`src/engine/coreModule/core/core.cpp:L189-L210`).

```mermaid
sequenceDiagram
    participant C as Core::Core
    participant P as PlayerProfileService
    participant S as UserStorage
    participant F as FileSystem
    C->>S: UserStorage(storageRoot)
    C->>P: PlayerProfileService(fs, storage)
    P->>S: createDirectories("profiles"), ("cache")
    P->>F: mountNative(root/cache, "/cache")
    C->>P: list(), create(id) если нет
    C->>P: select(id)
    P->>S: read profile.json (fallback .bak)
    P->>F: mountStorage(storage, "profiles/id", "/user")
    P->>F: unmount(прежний /user)
```

Кэш SPIR-V лежит в `<storageRoot>/cache/spirv/<hash>.bin` (`src/engine/renderModule/backends/interface/shaderInterface.cpp:L612`), то есть физически внутри каталога, который монтируется как `/cache` ([E4.5](shader-pipeline.md)).

## 7. Конфигурация

| Ключ / опция | Где | Эффект |
|---|---|---|
| `--assets DIR` | `src/engine/coreModule/core/application.cpp:L28`, `:L67-L75` | Каталог, содержащий `engine/` и `game/`; задаёт `Config::ROOT` и `ASSETS_PATH`. Каталог `assets_packs` ищется рядом (`root + "assets_packs"`, `src/engine/resourceModule/contentPackRoots.cpp:L5-L23`) |
| `--storage-root DIR` | `src/engine/coreModule/core/application.cpp:L37` -> `Config::STORAGE_ROOT` | Корень `UserStorage`; пустой - `AppDataPath(Ikigai, IkigaiEngine)` |
| `--profile ID` | `src/engine/coreModule/core/application.cpp:L38` | Профиль; по умолчанию `default` (`src/engine/coreModule/config.h:L16`) |
| `--content-release FILE` | `src/engine/coreModule/core/application.cpp:L39` | Включает путь ContentService вместо loose-активов |
| `Config::ENGINE_ASSETS_PATH`, `USER_ASSETS_PATH` | `src/engine/coreModule/config.h:L20-L22` | `assets/engine/`, `assets/game/` |
| `USE_SDL`, `OCULUS`, `__ANDROID__` | препроцессор | Выбор типа монтирования и реализации `UserStorage` |

## 8. Ограничения и типичные ошибки

- **Нет «изоляции» по тому, что смонтировано**: loose-каталоги и паки на `/` - общий namespace; одинаковые имена молча перекрываются. Для отладки используйте `FileSystem::mounts()` (`src/engine/resourceModule/fileSystem/fileSystem.cpp:L722-L728`).
- `isFileExist` и `isDir` проверяют тип записи, которую вернул `resolve`. В прежнем варианте второй поиск мог вернуть пустой результат после удаления файла. Теперь `ResolvedEntry` хранит запись вместе с монтированием. `src/engine/resourceModule/fileSystem/fileSystem.cpp:L350-L360`, `src/engine/resourceModule/fileSystem/fileSystem.cpp:L742-L749`.
- **Запись нового файла** (`getFile` с WRITE, если `resolve` пуст) идёт в `candidates.front()`, то есть в самое новое самое специфичное монтирование (`src/engine/resourceModule/fileSystem/fileSystem.cpp:L821-L833`). Для набора по умолчанию это `assets/game/`, а не `/user`: пользовательские данные нужно писать явно по `/user/...` или через `PlayerProfileService`.
- **Относительные хранилище/профиль зависят от SDL**: без `USE_SDL` `UserStorage(org, app)` просто использует `AppDataPath`; поведение `commit()` на Web существенно отличается.
- **`generation` не отслеживает содержимое**: `FileSystem` считает только add/unmount; изменение содержимого native-файла поколение не меняет (это забота `FileWatcher`, [E4.2](resource-managers.md)).
- **`listLiveDirectory`/`getLiveFile`** (`src/engine/resourceModule/fileSystem/fileSystem.h:L149-L152`) сейчас - тонкие обёртки над `listDirectory`/`getFile` (`src/engine/resourceModule/fileSystem/fileSystem.cpp:L859-L862`, `:L900-L902`): отдельной «live»-семантики в реализации нет.

!!! bug "Подозрение"
    `ProfileHandle::writeFile` просто вызывает `writeFileAtomic` (`src/engine/resourceModule/playerProfile.cpp:L56-L58`) - то есть «неатомарной» записи в профиле нет вообще. Это скорее упрощение API, чем дефект; отмечено, потому что имя метода обещает иное.

## 9. Связанные уроки курса

- [Управление ресурсами](../../course/c1-architecture/resource-management.md) - overlay-стек, generation как epoch, владение через shared_ptr.
- [Виртуальная геометрия: streaming](../../course/c5-virtual-geometry/streaming.md) - зачем нужен `RangeFile` и почему страницы хранятся STORED.

Wiki: `wiki/entities/virtual-file-system.md`.
