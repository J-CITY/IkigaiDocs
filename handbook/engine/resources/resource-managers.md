---
title: Менеджеры ресурсов (ResourceManager), кэш, асинхронные запросы и hot reload
description: Шаблон ResourceManager<R,C>, дедупликация загрузок, weak_ptr-кэш, ResourceRequest, ResourceConfigCache с публикацией кандидатов, FileWatcher и сквозной путь загрузки текстуры
verified_at: ebeca4c9
lines_synced_from: ebeca4c9
---

# Менеджеры ресурсов (ResourceManager), кэш, асинхронные запросы и hot reload

## 1. Назначение и границы

Страница описывает шаблонный базовый класс `ResourceManager<ResourceT, ConfigT>`, от которого унаследованы все загрузчики ресурсов (`TextureLoader`, `ModelLoader`, `MaterialLoader`, `ShaderLoader`, аудио, скелеты, частицы, виртуальные меши...). Разобраны: точки входа загрузки, кэш на `weak_ptr`, защита от дублей и циклов, инвалидация по `FileSystem::generation`, жизненный цикл `ResourceRequest`, кэш разобранных дескрипторов `ResourceConfigCache` (теперь с «кандидатами» и атомарной публикацией), hot reload через `FileWatcher`, а также сквозной путь загрузки текстуры. Файловая система - в [E4.1](vfs.md), шейдеры подробнее - в [E4.5](shader-pipeline.md), форматы ассетов - в [E4.4](asset-pipeline.md).

!!! info "Вывод"
    Движок использует **две модели владения одновременно**: кэш не владеет ресурсом (хранит `weak_ptr`), а владельцем является тот, кто держит `shared_ptr` (сцена, компонент, зависящий материал). Пока на ресурс нет сильных ссылок, он освобождается, а его запись в кэше убирается кастомным deleter-ом. Это проще, чем явный `unload`, но означает: «загрузил и выбросил указатель» = «загрузил зря».

## 2. Место в архитектуре

```mermaid
flowchart TD
    scene["sceneResourcePreparation.cpp<br/>requestSprite / HoldResource"] --> mgr["ResourceManager&lt;R,C&gt;<br/>resourceManager.h"]
    mgr --> req["ResourceRequests&lt;R&gt;<br/>корутина Produce на Scheduler"]
    req --> task["createResourceTask (virtual)"]
    task -->|"по умолчанию: loadResourceChecked в корутине"| load["createResource (virtual)"]
    task -->|"загрузчики: своя корутина<br/>(readAllTask, TaskSystem, GPU на main thread)"| gpu["Renderer::createTexture / createModel / createMaterial / createShader"]
    load --> cache["Cache: weak_ptr + inFlight + epochs + watches + generation"]
    gpu --> cache
    mgr --> cfg["ResourceConfigCache&lt;R,C&gt;<br/>static map: path -> descriptor + parents + revision"]
    mgr --> fw["FileWatcher::addResourceWatch (группа WatchSet)"]
    cache --> fs["FileSystem::generation / lockGeneration / getFile"]
```

`ResourceManager` наследует `IResourceManager` (виртуальный `unloadResource`) и **защищённо** `ResourceConfigCache<ResourceT, ConfigT>` (`src/engine/resourceModule/resourceManager.h:L40-L41`). Все менеджеры регистрируются в статическом service locator `ServiceManager`: теперь он живёт в `utilsModule` (карта `type_index -> std::any` с `mutex`; `Get` через `.at()`, есть также `Check` и `Remove`: `src/engine/utilsModule/serviceManager.h:L13-L38`), а `src/engine/resourceModule/serviceManager.h` - лишь заголовок совместимости (`:L3-L4`).

## 3. Основные типы

| Тип | Файл:строки | Роль |
|---|---|---|
| `ResourceManager<R,C>` | `src/engine/resourceModule/resourceManager.h:L40-L657` | Базовый шаблон: кэш, загрузка, hot reload |
| `ELoadingType` | `src/engine/resourceModule/resourceManager.h:L26-L30` | `RESOURCE` (JSON-дескриптор), `FILE` (сырой файл), `MEMORY` |
| `ELoadingPolicy` | `src/engine/resourceModule/resourceManager.h:L32` | `Synchronous/Asynchronous/OnDemand`; используется только `ResourcePackManager` |
| `ResourceManager::Cache` | `src/engine/resourceModule/resourceManager.h:L640-L649` | `resources` (`weak_ptr`), `inFlight`, `requestEpochs`, `watches`, `generation` под `recursive_mutex` |
| `RequestEpoch` | `src/engine/resourceModule/resourceManager.h:L460-L480` | Эпоха запроса по пути: `unloadResource` помечает её `invalidated` и отменяет уже выданные запросы |
| `ResourceRequest<T>` | `src/engine/resourceModule/resourceRequest.h:L33-L84` | Подписка потребителя на запрос; `status/cancel/wait` |
| `ResourceRequests<T>` | `src/engine/resourceModule/resourceRequest.h:L86-L146` | Реестр запросов менеджера; дедуп по ключу; корутина `Produce` |
| `ResourceLoadControl` | `src/engine/resourceModule/resourceRequest.h:L15-L22` | Флаг `cancelled` и предикат `valid`; `check()` бросает `ResourceLoadCancelled` |
| `ResourceConfigCache<R,C>` | `src/engine/resourceModule/resourceConfigCache.h:L19-L181` | Статическая карта дескрипторов с `ConfigCandidate`, ревизиями и публикацией; специализация `void` - `:L184-L191` |
| `FileWatcher` | `src/engine/resourceModule/fileWatcher.h:L23-L107` | Опрос mtime/size native-файлов, очередь событий, слушатели с группой |
| `ResourceResolver` | `src/engine/resourceModule/resourceResolver.cpp:L3-L39` | Логический путь текстуры -> файл или регион атласа по `/resource-map.json` |
| `ResourcePackManager` | `src/engine/resourceModule/resourcePackManager.h:L14-L57` | Загрузка `.pack` (по-прежнему без потребителей, см. раздел 8) |

## 4. Потоки данных и последовательности вызовов

### 4.1 Точки входа

| Метод | Файл:строки | Поведение |
|---|---|---|
| `loadResource(path[, type[, any]])` | `src/engine/resourceModule/resourceManager.h:L90-L100`, `loadResourceChecked` `:L103-L182` | Синхронная: найти в кэше -> защита от дублей -> `createResource` -> положить в кэш |
| `requestResource(path, type)` | `src/engine/resourceModule/resourceManager.h:L73-L84` | Вернуть `ResourceRequest` (корутина на `Scheduler`), основной способ |
| `loadResourceTask(path, type)` | `src/engine/resourceModule/resourceManager.h:L85-L88` | Корутина-обёртка: `co_await request.wait()` |
| `loadResourceAsync(...)` | `src/engine/resourceModule/resourceManager.h:L185-L194` | `[[deprecated]]`, возвращает `std::future` через `scheduleAsyncLoad` (`:L607-L638`); future выполняется планировщиком владельца |

`NormalizePath` (`:L55-L72`) срезает префиксы `assets/engine/` и `assets/game/`, а также **`assets_packs/<id>/` и `packs/<id>/`** (корни паков монтируются на `/`, имя пака в виртуальный путь не входит), переводит `\` в `/` и делает путь корневым. Поэтому `"assets/game/textures/a.png"`, `"assets_packs/post/shaders/x.glsl"` и `"/textures/a.png"` приводятся к одному виртуальному ключу.

### 4.2 Синхронная загрузка: дедупликация и циклы

`loadResourceChecked` решает две разные задачи одной структурой. Комментарий над блоком (`src/engine/resourceModule/resourceManager.h:L118-L120`) формулирует контракт: у одного нормализованного пути один создатель, остальные потоки ждут его попытку без удержания мьютекса, а повторный вход из того же потока определяется по множеству `creating` и не должен ждать собственный promise.

`src/engine/resourceModule/resourceManager.h:L121-L148`

```cpp
			std::promise<ResourcePtr<ResourceT>> promise;
			std::shared_future<ResourcePtr<ResourceT>> pending;
			uint64_t attempt = 0;
			{
				std::lock_guard<std::recursive_mutex> lock(mCache->mutex);
				if (control) {
					control->check();
				}
				if (auto resource = findNormalized(_path)) {
					return resource;
				}
				const auto self = std::this_thread::get_id();
				if (creating.contains(creationKey)) {
					throw std::runtime_error("Resource dependency cycle: " + _path);
				}
				if (const auto inFlight = mCache->inFlight.find(_path); inFlight != mCache->inFlight.end()) {
					if (inFlight->second.creator == self) {
```

- **Другие потоки** ждут `shared_future` единственного «создателя» (`pending.get()`, `:L150-L152`), не удерживая мьютекс кэша.
- **Тот же поток**, повторно запросивший путь, который он сам создаёт, получает `runtime_error("Resource dependency cycle: ...")`: ждать собственный promise = взаимная блокировка (`:L133-L139`).
- `creating` - `static thread_local std::unordered_set<std::string>` **внутри члена шаблона** (`:L106`), поэтому набор свой у каждой инстанциации `ResourceManager<R,C>` и у каждого потока.
- **Новое:** у каждой попытки есть номер `attempt` (`mCache->nextAttempt`, `:L146-L147`). `InFlightGuard` (`:L508-L526`) снимает запись `inFlight` только если она всё ещё принадлежит этой попытке, а публикация результата (`:L159-L173`) выполняется после `syncGeneration()` и `control->check()` и только пока запись `inFlight` активна - смена поколения VFS между созданием и публикацией не даст положить «старый» ресурс в новый кэш.
- Исключение создателя пробрасывается всем ожидающим через `promise.set_exception` (`:L176-L181`).
- **Что входит в ключ.** Кэш `resources`, карта `inFlight` и `findNormalized` индексируются **только нормализованным путём** (`mCache->inFlight.find(_path)`, `:L136`, `:L147`); тип загрузки (`ELoadingType`) в них не участвует. Тип входит лишь в ключ запроса `requestResource` (`generation:epoch:type:path`, `:L79`) и в ключ защиты от циклов `creationKey = type:path` (`:L105`). Следствие (по чтению кода, не проверялось запуском): один и тот же путь, запрошенный как `FILE` и как `RESOURCE`, даёт два разных `ResourceRequest`, но в кэше ресурсов у них одна запись - выигрывает тот, кто опубликовал первым.
- **Цикл ловится только здесь.** Проверка `"Resource dependency cycle"` (`:L134`, `:L138`) живёт в синхронном `loadResourceChecked`. В переопределённых `createResourceTask` (материал ждёт шейдер и текстуры, частицы ждут материалы) отдельной проверки циклов нет (в `src/engine/resourceModule` строка встречается только в `resourceManager.h`, а `ResourcePackManager` и `src/engine/resourceModule/shaderManager.cpp:L24` имеют свои независимые проверки). Циклическая зависимость двух асинхронных запросов в таком случае ждала бы друг друга через `request.wait()` без диагностики; это вывод из чтения кода.

!!! abstract "Теория"
    Это вариант паттерна *single-flight* (известен по пакету `singleflight` языка Go): конкурентные запросы одного ключа схлопываются в одно выполнение, остальные получают тот же результат или ту же ошибку. Номер попытки - классический приём против ABA: идентичность «записи» определяется не только ключом, но и поколением владельца. См. также: Herlihy, Shavit, «The Art of Multiprocessor Programming».

### 4.3 Кэш на `weak_ptr` и `createCacheDeleter`

Кэш: `unordered_map<string, weak_ptr<ResourceT>>` (`src/engine/resourceModule/resourceManager.h:L640-L649`). Как запись убирается, когда умирает последний владелец? **Кастомный deleter**, который загрузчик передаёт при создании ресурса:

`src/engine/resourceModule/resourceManager.h:L431-L451`

```cpp
		virtual ResourceDeleter createCacheDeleter(const std::string& path) {
			const auto key = NormalizePath(path);
			return [key, lifetime = std::weak_ptr<int>(mLifetime), cache = std::weak_ptr<Cache>(mCache)](ResourceT* ptr) {
				// Hold both tokens for the whole erase. expired() then using the manager was a race.
				const auto alive = lifetime.lock();
				const auto state = cache.lock();
				if (!alive || !state) {
					return;
				}
				std::lock_guard<std::recursive_mutex> lock(state->mutex);
				const auto it = state->resources.find(key);
				if (it == state->resources.end()) {
					return;
				}
				const auto live = it->second.lock();
				if (live && live.get() != ptr) {
					return;
				}
				state->resources.erase(it);
			};
		}
```

Три защиты в одном замыкании: (1) токены `mLifetime` и `mCache` - менеджер мог быть уничтожен раньше ресурса; (2) запись стирается, только если она ещё указывает на **этот** объект (`live.get() != ptr` - в кэше уже может лежать новая версия под тем же ключом); (3) удерживается и lifetime, и cache на всё время стирания (в комментарии - причина: проверка `expired()` с последующим использованием была гонкой).

`unloadResource` (`:L196-L211`) теперь делает больше, чем стирает запись: помечает эпоху запроса `invalidated` (отменяя выданные `ResourceRequest` этого пути), стирает ресурс, `inFlight`, наборы watch и запись кэша дескрипторов. Память освобождается, когда уйдёт последний `shared_ptr`.

### 4.4 Инвалидация по поколению файловой системы

`findNormalized` перед поиском вызывает `syncGeneration`, который сравнивает `FileSystem::generation()` с `mCache->generation` и при расхождении очищает **ресурсы, `inFlight` и наборы watch** (`src/engine/resourceModule/resourceManager.h:L528-L545`). Начальное значение `~uint64_t{0}` (`:L646`) гарантирует очистку при первом обращении. Кэш дескрипторов `ResourceConfigCache` сверяет то же поколение отдельно при каждом `BeginConfigLoad` (`src/engine/resourceModule/resourceConfigCache.h:L42-L56`) и увеличивает `sConfigEpoch`. Любое монтирование/размонтирование ([E4.1](vfs.md)) таким образом «забывает» всё, что могло прийти из прежнего набора слоёв. Уже выданные `shared_ptr` остаются валидными - инвалидируется только способность найти их по пути.

### 4.5 Жизненный цикл `ResourceRequest`

```mermaid
stateDiagram-v2
    [*] --> Pending: request() создаёт State
    Pending --> Loading: Produce стартовала
    Loading --> Ready: фабрика вернула значение
    Loading --> Failed: исключение (кроме отмены)
    Loading --> Cancelled: ResourceLoadCancelled
    Pending --> Cancelled: shutdown()
    Ready --> [*]
    Failed --> [*]
    Cancelled --> [*]
```

- `requestResource` берёт `Scheduler` и `FileSystem` из `ServiceManager`, формирует ключ `generation:epoch:type:path` (добавилась эпоха запроса) и привязывает `control->valid = [эпоха не инвалидирована && generation совпадает]` (`src/engine/resourceModule/resourceManager.h:L73-L84`, `:L478-L480`). Значит, смена монтирований **или** `unloadResource` пути **отменяет** незавершённые запросы: следующий `control->check()` бросит `ResourceLoadCancelled`.
- `ResourceRequests::request` (`src/engine/resourceModule/resourceRequest.h:L93-L112`): если по ключу есть живое `State`, не отменённое и не `Failed/Cancelled`, возвращается **новая подписка на то же состояние**; иначе создаётся новое состояние и стартует `Produce(state, factory)` как задача планировщика с именем `"Resource: <key>"`. Неудачный запрос поэтому *повторяется* при следующем обращении.
- Подписки считаются в `State::consumers`. Отмена последнего потребителя до `Ready` выставляет `control->cancelled` (`:L41-L47`). Деструктор подписки тоже отменяет.
- `ResourceRequest::wait()` - корутина: каждый кадр читает статус и делает `co_await NextFrame()` (`:L56-L70`). Комментарий над классом: «Main-thread only» (`:L32`).
- `Produce` ловит `ResourceLoadCancelled` -> `Cancelled`, любое другое исключение -> `Failed` с сохранённым `exception_ptr`, пустой результат -> `runtime_error("Resource loader returned an empty resource")` (`:L127-L143`).
- Деструктор менеджера отменяет и устаревшие `loadResourceAsync`-задачи, вызывает `mRequests.shutdown()` и сбрасывает `mLifetime` (`src/engine/resourceModule/resourceManager.h:L47-L53`).

### 4.6 `createResourceTask`: стратегии

Базовая реализация (`src/engine/resourceModule/resourceManager.h:L236-L243`) **изменилась**: проверка отмены, `YieldIfBudgetExceeded`, затем `loadResourceChecked` вызывается прямо в корутине. Раньше синхронная загрузка целиком уходила в пул `TaskSystem`; теперь в комментарии сказано, что дефолтные загрузчики могут обращаться к рендеру или аудио, поэтому каждый загрузчик сам задаёт границу своей CPU-подготовки. Переопределяют метод: `TextureLoader`, `ModelLoader`, `MaterialLoader`, `ShaderLoader`, `AudioSourceLoader`, `ParticleLoader` (`src/engine/resourceModule/textureManager.h:L73`, `src/engine/resourceModule/modelManager.h:L42`, `src/engine/resourceModule/materialManager.h:L27`, `src/engine/resourceModule/shaderManager.h:L33`, `src/engine/resourceModule/audioSourceManager.h:L27`, `src/engine/resourceModule/particleManager.h:L32`).

Общий рисунок у переопределений: `BeginConfigLoad` -> при отсутствии дескриптора `getFile` + `co_await readAllTask(control)` (чтение в пуле ввода-вывода, см. [E4.1](vfs.md)) -> `ParseConfigCandidate` -> подготовка -> `Renderer::create*` на потоке корутин -> `PublishConfig` -> `registerResource(path, res, control)` -> `addFileWatchSubscribe`.

```mermaid
sequenceDiagram
    participant S as sceneResourcePreparation.cpp
    participant T as TextureLoader
    participant RR as ResourceRequests
    participant P as Produce (корутина)
    participant F as FileSystem
    participant R as Renderer
    participant W as FileWatcher
    S->>T: requestSprite("/textures/a.png")
    T->>T: resolveSprite -> ResourceResolver::texture
    T->>RR: requestResource(path, FILE|RESOURCE)
    RR->>P: scheduler.start(Produce)
    P->>T: createResourceTask(path, type, control)
    T->>F: getFile + readAllTask (пул IO)
    T->>T: YieldIfBudgetExceeded
    T->>R: createTexture(descriptor, data, nullptr, createCacheDeleter)
    T->>T: PublishConfig, registerResource
    T->>W: addFileWatchSubscribe -> addResourceWatch
    T-->>P: published
    P-->>S: status=Ready, wait() вернёт shared_ptr
```

### 4.7 Сквозной путь: текстура от сцены до GPU

1. Подготовка сцены на каждый `SpriteComponent::Descriptor` вызывает `TextureLoader::requestSprite(descriptor.TexturePath)` и удерживает запрос через `HoldResource` (`src/engine/coreModule/core/sceneResourcePreparation.cpp:L133`). Путь переехал: раньше это был `sceneModule/sceneLoading.cpp`. Частицы тоже берут текстуры через `requestSprite`/`requestAtlas` (`src/engine/resourceModule/particleManager.cpp:L107-L113`).
2. `resolveSprite` лениво создаёт `ResourceResolver` и вызывает `texture(NormalizePath(path))` (`src/engine/resourceModule/textureManager.cpp:L152-L157`). Резолвер читает `/resource-map.json` (схема 1) один раз на поколение VFS и возвращает `{path}` для логического пути, которого нет в карте, `{path}` для `kind: "file"` либо `{path, metadata, region, atlas=true}` для `kind: "atlas"` (`src/engine/resourceModule/resourceResolver.cpp:L3-L39`). Для атласа проверяется, что `.atlas` лежит рядом с картинкой (`:L36-L37`).
3. `requestSprite` для атласа идёт в `requestAtlas`, иначе - в `requestResource(resolved.path, ".texture" ? RESOURCE : FILE)` (`src/engine/resourceModule/textureManager.cpp:L158-L162`). Атласы имеют отдельный ключ `atlas:<generation>:<path>` и кэш `mAtlases` (`:L169-L199`).
4. `TextureLoader::createResourceTask` (`src/engine/resourceModule/textureManager.cpp:L201-L262`): если путь оканчивается `.texture` и тип `RESOURCE` - `BeginConfigLoad`, чтение через `readAllTask`, разбор `ParseConfigCandidate`; иначе дескриптор синтетический (`pathTexture = {path}`, `isFloat` для `.hdr`, `useMipmap = true`). Затем читает каждый исходный файл, формируя множество путей для наблюдателя.
5. `YieldIfBudgetExceeded` и `Renderer::createTexture(descriptor, data, nullptr, createCacheDeleter(path))` - загрузка на GPU в выбранном бэкенде. Ошибка создания -> исключение -> статус `Failed`. Если у `PublishConfig` устарел кандидат (сменилось поколение) - `ResourceLoadCancelled`.
6. `registerResource(path, texture, control)` и `addFileWatchSubscribe(path, watches, published)` - ресурс в кэше и под наблюдением.
7. Потребитель получает значение из `request.wait()`.

!!! info "Вывод"
    При недоступном исходном изображении `CreateFromFile` возвращает розовую заглушку, а `createResourceTask` бросает исключение. У потоковой текстуры отсутствие нужного mip или неверный размер вызывают исключение в `openMip`. `src/engine/resourceModule/textureManager.cpp:L237-L244`, `src/engine/resourceModule/textureManager.cpp:L268-L291`, `src/engine/resourceModule/textureStreaming.cpp:L39-L54`.

При загрузке `StreamMips` через менеджер сначала читается последний, самый маленький уровень. Все уровни входят в подписку. Для самостоятельного вызова `CreateFromResource` без менеджера берётся уровень 0, поскольку дальнейшая подгрузка требует регистрации в `TextureStreaming`. `src/engine/resourceModule/textureManager.cpp:L228-L260`, `src/engine/resourceModule/textureManager.cpp:L299-L308`, `src/engine/resourceModule/textureManager.cpp:L422-L450`. [Пример импорта PNG](asset-validation.md).

### 4.8 `ResourceConfigCache`: кандидаты, ревизии, публикация

Кэш дескрипторов **переписан**. Раньше это была простая карта `path -> ConfigT`. Теперь (`src/engine/resourceModule/resourceConfigCache.h:L19-L181`):

- Запись `ConfigEntry` хранит `shared_ptr<const ConfigT>`, список родительских путей `parents` (`##parent`-наследование, см. ниже), `attemptedParents` и `revision` (`:L161-L166`). Кэш изолирован по паре `<ResourceT, ConfigT>` (комментарий `:L18`) и защищён статическим `sConfigMutex` (`:L176`).
- Загрузчик получает **кандидата** `ConfigCandidate {descriptor, parents, generation, epoch, revision}`: `BeginConfigLoad` (`:L42-L56`) для асинхронного пути (корутина сама читает байты и разбирает их через `ParseConfigCandidate`, `:L77-L84`) или `ReadConfigCandidate` (`:L58-L75`) для синхронного/перезагрузки (читает через `UTILS::FromJson<ConfigT>(path, &parents)`).
- `PublishConfig` (`:L100-L119`) кладёт дескриптор в кэш **только** если кандидат актуален: поколение VFS и эпоха совпадают, ревизия записи та же (`FindCurrentConfig`, `:L168-L174`). Публикация берёт `FileSystem::lockGeneration`, поэтому не гоняется с монтированием.
- `CommitReload` (`:L123-L147`) атомарно связывает смену состояния владельца (`swapPreparedState`, `noexcept`) и публикацию нового дескриптора при hot reload.
- `LoadConfig`/`CheckConfig` (`:L29-L40`) превращают ошибку в `runtime_error("Resource descriptor <path>: ...")` с путём - прежние сообщения про «TextureLoader: cannot open .res file» ушли.
- Для `ConfigT = void` осталась пустая специализация (`:L184-L191`): `ConfigParents` возвращает пусто, остальное - заглушки. Её используют загрузчики без отдельного JSON-дескриптора (`BehaviorTreeLoader`, `BlackboardLoader`, `RagdollLoader`, `DestructibleLoader`, `SkeletonStateGraphLoader`, `VirtualMeshLoader`).

Чтение JSON вынесено в `UTILS::FromJson` (`src/engine/resourceModule/jsonLoader.h:L55-L63`, реализация `jsonLoader.cpp`). Он поддерживает наследование документов: ключи `##parent` и `##patch` (RFC 6902) разрешаются `JsonParentResolver` с защитой от циклов и глубины 64 файла (`src/engine/resourceModule/jsonLoader.cpp:L15`, `:L109-L130`, `:L142-L179`). Список прочитанных родителей возвращается в `parentDependencies`, и `ResourceManager::setFileWatches` добавляет их в набор наблюдения: правка родителя перезагружает наследника (`src/engine/resourceModule/resourceManager.h:L327-L336`).

## 5. Жизненный цикл ключевых объектов

- **Ресурс (`shared_ptr<T>`)**: создан загрузчиком с deleter-ом `createCacheDeleter` -> запись в кэше (`weak_ptr`) -> живёт, пока есть владельцы -> deleter стирает запись.
- **Запись `inFlight`**: появляется у создателя в `loadResourceChecked` с номером попытки, исчезает в `InFlightGuard` (`src/engine/resourceModule/resourceManager.h:L154`, `:L558-L563`).
- **`WatchSet`**: на ресурс - один набор регистраций watch (`generation`, `resource`, `group`, `sourcePaths`, `configPath`, `registrations`; `:L493-L500`); `WatchRegistration` в деструкторе снимает слушателя из `FileWatcher` (`:L482-L491`).
- **Менеджер**: деструктор отменяет запросы и обнуляет `mLifetime`, после чего «переживающие» ресурсы безопасно игнорируют deleter-запись.

## 6. Практические примеры

### Hot reload

Условия: сборка с `USE_FILE_WATCHER`. Заголовок `fileWatcher.h` прямо запрещает его без редактора: `#error "USE_FILE_WATCHER requires USE_EDITOR"` (`src/engine/resourceModule/fileWatcher.h:L3-L5`). В CMake опция объявлена в `cmake/EngineOptions.cmake:L47` с умолчанием `ON` для `win|mac|linux` и `OFF` для `ios|web|android|quest` (`cmake/EngineOptions.cmake:L29-L35`); без `USE_EDITOR` опция принудительно сбрасывается в `OFF` (`cmake/EngineOptions.cmake:L47-L51`), на Quest сочетание с редактором/вочером - фатальная ошибка (`cmake/EngineOptions.cmake:L83-L84`). Без макроса все методы `FileWatcher` - пустые заглушки (`src/engine/resourceModule/fileWatcher.cpp:L11-L48`).

Цикл на кадре (`src/engine/coreModule/core/app.cpp:L282-L292`):

```cpp
#ifdef USE_FILE_WATCHER
	static std::chrono::duration<double> fwwait = std::chrono::milliseconds(0);
	fwwait += TIME::Timer::GetInstance().getDeltaTimeUnscaled();
	if (fwwait > std::chrono::milliseconds(RESOURCES::FileWatcher::DELAY_UPDATE)) {
		fwwait = std::chrono::milliseconds(0);
		RESOURCES::FileWatcher::getInstance()->requestUpdate();
	}
	if (!core.sceneManager->isEditingLocked() && !core.sceneManager->isPreparingLoadingScene()) {
		RESOURCES::FileWatcher::getInstance()->applyUpdate();
	}
#endif
```

1. Раз в `DELAY_UPDATE = 5000` мс (`src/engine/resourceModule/fileWatcher.h:L26`) главный поток вызывает `requestUpdate`, который лениво создаёт рабочий поток и будит его (`src/engine/resourceModule/fileWatcher.cpp:L135-L147`).
2. Рабочий поток в `update()` сравнивает существование, `last_write_time` и размер с запомненными (`:L306-L350`). Он **не обращается к VFS**: native-путь закэширован при регистрации; для ресурсов из ZIP `mNativePath` пуст, и они пропускаются (`:L319-L323`) - упакованные ассеты считаются неизменяемыми. Новое: удаление файла даёт событие `DEL` (`:L347`), а `getNativeWatchPath` позволяет наблюдать зависимость, которой на диске ещё нет (`src/engine/resourceModule/fileSystem/fileSystem.cpp:L763-L782`).
3. `applyUpdate` на главном потоке объединяет изменения по группе. Группы с событиями `DEL` пропускаются для удалённого файла. Для остальных строится порядок по подпискам, чтобы сначала обновить ресурс, затем его потребителей. При цикле оставшиеся группы вызываются в порядке пакета. `src/engine/resourceModule/fileWatcher.cpp:L179-L275`.
4. Колбэк (`setFileWatches`, `src/engine/resourceModule/resourceManager.h:L347-L384`) на изменение вызывает чисто виртуальный `reloadResource`; затем **в любом исходе** пересобирает набор наблюдения (`refresh(failed)`): при неудаче сохраняются и прежние зависимости, и «попытавшиеся» родители, чтобы следующая валидная правка не потерялась. Регистрации для неизменившейся зависимости переиспользуются (`sameResource`, `:L391-L395`), поэтому повторная подписка из самого `reloadResource` не плодит слушателей.

`setFileWatches` объединяет явные пути загрузчика, родителей и транзитивные зависимости из `scanLive`. Дескриптор материала теперь связывает его подписку с файлами шейдера и текстур. `src/engine/resourceModule/resourceManager.h:L322-L345`, `src/engine/resourceModule/fileWatcher.cpp:L149-L157`.

Перезагрузка по загрузчикам (общий приём: подготовить замену вне блокировок, затем `commitResourceReload` под `lockGeneration` + мьютекс кэша):

| Загрузчик | Что делает reload | Строки |
|---|---|---|
| Texture | `ReadConfigCandidate(path, true)` для `.texture`, `readTextureSources`, `validateTextureReload`, новая текстура и `res->adoptReloadedTexture` в `CommitReload` | `src/engine/resourceModule/textureManager.cpp:L532-L572` |
| Material | `createMaterial(*candidate.descriptor)` и `mat->adoptReloadedMaterial` в `commitResourceReload` | `src/engine/resourceModule/materialManager.cpp:L193-L205` |
| Shader | `CreateFromResource(config)`, `prepareReloadedShader`, `adoptReloadedShader` + обмен `mSourceDependencies` в `commitResourceReload`; нельзя убрать layered-PBR контракт | `src/engine/resourceModule/shaderManager.cpp:L212-L236` |
| Model | `prepareModelReload` (повторный импорт), `swapImportedState` в `CommitReload` | `src/engine/resourceModule/modelManager.cpp:L103-L116`, `:L251-L283` |

`ShaderLoader` переопределяет `addFileWatchSubscribe`, чтобы наблюдать **полный набор** `#include`-зависимостей актуального шейдера (`src/engine/resourceModule/shaderManager.cpp:L124-L128`, подробности - [E4.5](shader-pipeline.md)).

### Загрузчики: заметки

- **Texture** (`TextureLoader`, `ResourceManager<TextureInterface, TextureResource>`): умеет `.texture` (дескриптор: `src/engine/renderModule/backends/interface/resourceStruct.h`), сырые PNG/JPG/HDR и атласы (`createAtlasTask`, `src/engine/resourceModule/textureManager.cpp:L179-L199`).
- **Model** (`ModelLoader`): для `.model` читает `PathModel` и список `Flags` через кандидата дескриптора, для остальных расширений берёт флаги по умолчанию `TRIANGULATE | GEN_SMOOTH_NORMALS | FLIP_UVS | GEN_UV_COORDS | CALC_TANGENT_SPACE` (`src/engine/resourceModule/modelManager.cpp:L25-L45`, `:L194-L210`). **Изменилось:** байты читаются корутиной, а разбор Assimp (`AssimpParser::ImportModel`) уходит в `TaskSystem::dispatch("Import model", ...)`; корутина опрашивает билет (`:L52-L82`). На WebAssembly - прежний путь на владельце (`:L58-L62`). Затем на потоке корутин создаётся `ModelInterface` и вызывается `AssimpParser::CreateModelResources` (`:L87-L93`).
- **Material** (`MaterialLoader`): `src/engine/resourceModule/materialManager.cpp:L104-L156`: читает `.mat`, проверяет `PbrLayers.validate`, затем **последовательно ожидает зависимости**: шейдер (`ShaderLoader.loadResourceTask`), текстуры из `Uniforms` (значения-строки) и текстуры каждого PBR-слоя (`AlbedoMap, NormalMap, OrmMap, HeightMap, MaskMap`), и только потом `Renderer::createMaterial`. Список `dependencies` типа `shared_ptr<void>` удерживает зависимости живыми до конца создания (`:L121-L122`). Отсутствующий файл слоя - немедленная ошибка (`:L136-L138`).
- **Shader** (`ShaderLoader`): корутина читает `.shader`, разбирает `ShaderResource` как кандидата и делегирует `loadResourceChecked` с кандидатом в `std::any` (`src/engine/resourceModule/shaderManager.cpp:L154-L172`, `:L198-L210`). Компиляция и кросс-компиляция - [E4.5](shader-pipeline.md). Отдельный вход `loadMaterialShader(path, additionalLayers)` строит ключ `path@pbr-layers-N` и компилирует вариант с N дополнительными PBR-слоями (`:L130-L152`).
- **Particle** (`ParticleLoader`): `ResourceManager<ParticleAsset, PARTICLES::Definition>`; корутина читает файл, разбирает `ReadParticleDefinition` (типизированный дескриптор `EffectDescriptor`, `src/engine/resourceModule/particleDefinition.cpp:L927-L936`), затем последовательно ждёт текстуры/атласы, материал и меш каждого эмиттера (`src/engine/resourceModule/particleManager.cpp:L87-L141`).
- **VirtualMeshLoader** переехал в `resourceModule` (`src/engine/resourceModule/virtualMeshLoader.h:L10`) и использует `openRange` ([E4.1](vfs.md)).

### Регистрация сервисов

`Core::Core` после создания менеджеров вызывает `ServiceManager::Set<...>` для: `ModelLoader, TextureLoader, ParticleLoader, ShaderLoader, MaterialLoader` (`src/engine/coreModule/core/core.cpp:L488-L492`), `AudioSourceLoader` (`:L498`), `FontLoader` (`:L505`), `RagdollLoader` (`:L515`) и `DestructibleLoader` (`:L517`) - оба только при `USE_PHYSICS_3D` (`:L513-L518`), `VirtualMeshLoader` (`:L521`), `SkeletonLoader`, `SkeletonStateGraphLoader`, `SkeletonBlendspaceLoader`, `SkeletonAnimationLoader` (`:L524-L532`); `BehaviorTreeLoader` и `BlackboardLoader` создаются и регистрируются только при `USE_AI` (`:L509-L512`, `:L526-L530`). Пути ассетов передаются четырём основным загрузчикам через `SetAssetPaths` (`:L239-L242`).

!!! info "Вывод"
    `PROJECT_ASSETS_PATH` и `ENGINE_ASSETS_PATH` записываются в `SetAssetPaths` (`src/engine/resourceModule/resourceManager.h:L229-L233`) и объявлены как `private inline static` (`:L654-L655`), но поиск по `src/engine/resourceModule` чтений этих полей не нашёл: `NormalizePath` использует литералы префиксов. Вызовы `SetAssetPaths` в `Core::Core` (`src/engine/coreModule/core/core.cpp:L239-L242`) выглядят как пережиток прежней схемы путей. Модель паков (`assets_packs/<id>`) эти поля не учитывает вовсе.

## 7. Конфигурация

| Параметр | Где | Эффект |
|---|---|---|
| `USE_EDITOR`, `USE_FILE_WATCHER` | `cmake/EngineOptions.cmake:L35-L49` | Включают hot reload (подробности - [справочник CLI/CMake](../reference/cli-cmake-env.md)) |
| `FileWatcher::DELAY_UPDATE` | `src/engine/resourceModule/fileWatcher.h:L26` | 5000 мс между опросами |
| `ELoadingType` | аргумент `requestResource/loadResource` | Выбор формата источника |
| `--profile-loading` | `src/engine/coreModule/core/application.cpp:L54` | Таймеры загрузки (`LoadTimer`) |

## 8. Ограничения и типичные ошибки

- `ResourceRequest` - **только главный поток** (`src/engine/resourceModule/resourceRequest.h:L32`); `loadResource` потокобезопасна, `requestResource` - нет.
- `requestResource` бросает `logic_error`, если планировщик корутин остановлен (`src/engine/resourceModule/resourceRequest.h:L94-L95`) - актуально при завершении.
- Не вызывайте синхронный `loadResource` GPU-ресурса из потока пула: GPU-загрузчики намеренно имеют собственные корутины.
- `loadResourceAsync` помечен устаревшим; новый код обязан использовать `requestResource/loadResourceTask`.
- Хрупкая зависимость от `Cache` и `mLifetime`: ресурсы, пережившие менеджер, корректно не трогают кэш, но и не будут найдены по пути.
- Исправлено с момента черновика: двойная подписка watcher при reload материала (теперь регистрации переиспользуются по `sameResource`), немаркированная гонка на статической карте `ResourceConfigCache` (теперь `sConfigMutex`), вводящие в заблуждение сообщения `LoadConfig` (теперь `Resource descriptor <path>: ...`).

!!! warning "Не подтверждено"
    `ResourcePackManager` в `src/` не имеет вызовов `registerResourceType` и не создаётся в `Core`; единственное упоминание вне собственных файлов - комментарий в `src/engine/resourceModule/skeletonAnimationManager.h:L22` («Context passed via std::any when loading through ResourcePackManager»). Поиск по `testModule` совпадений не дал. Возможно, мёртвый код, но вывод об удалении должен принять владелец. Не путать с контент-паками `assets_packs/` ([E4.3](content-delivery.md)): `.pack`-файлы `ResourcePackManager` - списки предзагрузки.

О контент-паках: поля `platforms` и `requires` из `pack.json` читают валидатор и сборочный скрипт (`utils/assets/content_packs.py:L49-L104`, `src/engine/resourceModule/assetDependencyScanner.cpp:L47-L90`: проверка полей, `select_packs` выбирает паки под платформу и раскрывает `requires`). Рантайм движка их не читает: `ContentPackRoots` лишь проверяет, что в каталоге `assets_packs/<id>/` есть обычный файл `pack.json` (`src/engine/resourceModule/contentPackRoots.cpp:L5-L23`) и монтирует такие каталоги на `/` в алфавитном порядке. На Android и Quest список паков берётся из `/content_packs.json` (`src/engine/resourceModule/contentPacks.cpp:L17-L34`, `:L64-L85`). Поэтому на десктопе из исходного дерева монтируются **все** паки с `pack.json`, независимо от `platforms`.

## 9. Связанные уроки курса

- [Управление ресурсами](../../course/c1-architecture/resource-management.md) - handle/кэш/weak_ptr, single-flight, асинхронная загрузка.
- [Корутины](../core/coroutines.md) и [Задачи](../core/tasks.md) - планировщик, `NextFrame`, `TaskSystem`.

Wiki: `wiki/entities/resource-manager.md`.
