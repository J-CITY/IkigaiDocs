---
type: entity
title: ResourceManager и загрузчики ресурсов
tags: [resources, core, open-question]
created: 2026-11-08
updated: 2026-12-26
sources: [raw/research/03-resources-assets-scripting-build.md]
verified_at: ebeca4c9
---

# ResourceManager и загрузчики ресурсов

Перепроверено по коду на коммите ebeca4c9. Подробная страница: `handbook/engine/resources/resource-managers.md`.

## Факты

- Базовый шаблон `ResourceManager<ResourceT, ConfigT>` наследует `IResourceManager` и защищённо `ResourceConfigCache<R,C>`: `src/engine/resourceModule/resourceManager.h:L40-L41`.
- Точки входа: `loadResource` (`:L90-L100`, `loadResourceChecked` `:L103-L182`), `requestResource` (`:L73-L84`), `loadResourceTask` (`:L85-L88`), `loadResourceAsync` (`deprecated`, `:L185-L194`).
- `NormalizePath` срезает `assets/engine/`, `assets/game/`, а также `assets_packs/<id>/` и `packs/<id>/` (паки монтируются на `/`): `src/engine/resourceModule/resourceManager.h:L55-L72`.
- Ключи: кэш `resources`, `inFlight` и `findNormalized` - только по нормализованному пути (`src/engine/resourceModule/resourceManager.h:L136`, `:L147`); тип (`ELoadingType`) входит лишь в ключ запроса `generation:epoch:type:path` (`:L79`) и в `creationKey` цикла (`:L105`). Проверка цикла `"Resource dependency cycle"` (`:L134`, `:L138`) есть только в синхронном `loadResourceChecked`; в асинхронных `createResourceTask` отдельной проверки нет.
- Контент-паки: `platforms`/`requires` из `pack.json` используют валидатор и сборочный скрипт `utils/assets/content_packs.py:L49-L104`, `src/engine/resourceModule/assetDependencyScanner.cpp:L47-L90`; рантайм лишь проверяет наличие `pack.json` (`src/engine/resourceModule/contentPackRoots.cpp:L5-L23`) и монтирует все такие каталоги на `/`.
- Single-flight с номером попытки (`attempt`): один создатель на путь, другие потоки ждут `shared_future`; повтор из того же потока -> `"Resource dependency cycle"`; `creating` - `thread_local` внутри шаблонного члена: `src/engine/resourceModule/resourceManager.h:L103-L182`; `InFlightGuard` `:L508-L526`.
- Кэш: `weak_ptr` + `inFlight` + `requestEpochs` + `watches` + `generation` под `recursive_mutex`: `src/engine/resourceModule/resourceManager.h:L640-L649`; запись стирается `createCacheDeleter` с защитой по `mLifetime`/`mCache` и `live.get() != ptr`: `:L431-L451`.
- Смена `FileSystem::generation` очищает ресурсы, `inFlight` и наборы watch (`syncGeneration`): `src/engine/resourceModule/resourceManager.h:L528-L545`.
- Ключ запроса `generation:epoch:type:path`; `control->valid` зависит от эпохи пути и поколения; `unloadResource` инвалидирует эпоху: `src/engine/resourceModule/resourceManager.h:L73-L84`, `:L196-L211`, `:L460-L480`.
- `ResourceRequests::request` дедуплицирует по ключу, неудачные/отменённые запросы перезапускаются: `src/engine/resourceModule/resourceRequest.h:L9-L146`.
- Базовый `createResourceTask` теперь вызывает `loadResourceChecked` прямо в корутине (раньше уходил в `TaskSystem`); override у Texture, Model, Material, Shader, AudioSource, Particle: `src/engine/resourceModule/resourceManager.h:L236-L243`, `src/engine/resourceModule/textureManager.h:L73`, `src/engine/resourceModule/modelManager.h:L42`, `src/engine/resourceModule/materialManager.h:L27`, `src/engine/resourceModule/shaderManager.h:L33`.
- `ResourceConfigCache<R,C>` переписан: кандидаты `ConfigCandidate` с ревизией/эпохой/поколением, `PublishConfig`, `CommitReload`, список `##parent`-зависимостей, `sConfigMutex`: `src/engine/resourceModule/resourceConfigCache.h:L19-L181`; для `void` пустая специализация `:L184-L191`. JSON с `##parent`/`##patch`: `src/engine/resourceModule/jsonLoader.h`, `src/engine/resourceModule/jsonLoader.cpp:L142-L179`.
- Hot reload: `USE_FILE_WATCHER` (ON на win/mac/linux, OFF на ios/web/android/quest, требует `USE_EDITOR`; `cmake/EngineOptions.cmake:L29-L51`), опрос раз в 5000 мс (`src/engine/resourceModule/fileWatcher.h:L26`), слушатели ресурсов группируются (`WatchSet`) и вызываются один раз за пакет; перезагрузка готовит замену и подменяет под `commitResourceReload`: `src/engine/resourceModule/fileWatcher.cpp:L135-L350`, `src/engine/coreModule/core/app.cpp:L282-L292`, `src/engine/resourceModule/resourceManager.h:L262-L282`, `:L303-L416`.
- Texture: `.texture` или сырой файл, `readAllTask`, `Renderer::createTexture`, `PublishConfig`, подписка: `src/engine/resourceModule/textureManager.cpp:L201-L262`; синхронная ветка возвращает розовую 1x1 при нечитаемом файле: `:L276-L293`.
- Model: Assimp-импорт уходит в `TaskSystem::dispatch`, объект создаётся на потоке корутин; флаги по умолчанию TRIANGULATE | GEN_SMOOTH_NORMALS | FLIP_UVS | GEN_UV_COORDS | CALC_TANGENT_SPACE: `src/engine/resourceModule/modelManager.cpp:L52-L93`, `:L194-L210`.
- Material: последовательно ждёт шейдер и текстуры, затем `createMaterial`: `src/engine/resourceModule/materialManager.cpp:L104-L156`.
- Shader: корутина читает `.shader` кандидатом и вызывает `loadResourceChecked`; watch-набор = все `#include`: `src/engine/resourceModule/shaderManager.cpp:L124-L128`, `:L154-L172`.
- `ResourceResolver::texture` читает `/resource-map.json` (схема 1) один раз на поколение VFS: `src/engine/resourceModule/resourceResolver.cpp:L3-L39`.
- Сервисы регистрируются в `Core::Core`: `src/engine/coreModule/core/core.cpp:L488-L532`; `BehaviorTreeLoader`/`BlackboardLoader` только при `USE_AI`. `ServiceManager` переехал в `utilsModule`: `src/engine/utilsModule/serviceManager.h:L13-L38`.

- `setFileWatches` добавляет транзитивные зависимости из `AssetDependencyGraph::scanLive`. `applyUpdate` ставит производителей перед потребителями в пределах пакета событий. `src/engine/resourceModule/resourceManager.h:L322-L345`, `src/engine/resourceModule/fileWatcher.cpp:L149-L157`, `src/engine/resourceModule/fileWatcher.cpp:L198-L275`.
- `StreamMips` загружает самый маленький уровень первым и регистрирует все уровни для наблюдения. `src/engine/resourceModule/textureManager.cpp:L228-L260`, `src/engine/resourceModule/textureStreaming.cpp:L39-L73`.

## История изменений

- С черновика: `NormalizePath` понимает паки; добавлены эпохи запросов, номера попыток, `lockGeneration`-публикация; `ResourceConfigCache` переписан; базовый `createResourceTask` больше не использует пул; `VirtualMeshLoader` теперь в `resourceModule`; потребитель текстур сцены - `src/engine/coreModule/core/sceneResourcePreparation.cpp:L133`.
- Закрыто: двойная подписка watcher при reload материала (регистрации переиспользуются, `src/engine/resourceModule/resourceManager.h:L391-L395`); немаркированная гонка статической карты дескрипторов (теперь `sConfigMutex`); вводящие в заблуждение `ASSERT` в `LoadConfig`.
- Неактуально: `file->close()` в reload текстуры - код переписан.

## Подозрения и открытые вопросы

- `PROJECT_ASSETS_PATH`/`ENGINE_ASSETS_PATH` записываются `SetAssetPaths`, но не читаются (`src/engine/resourceModule/resourceManager.h:L229-L233`, `:L654-L655`; вызовы `src/engine/coreModule/core/core.cpp:L239-L242`).
- `ResourcePackManager` не создаётся в `Core` и не имеет вызовов `registerResourceType`: `src/engine/resourceModule/resourcePackManager.h:L14-L57`; единственное упоминание - комментарий `src/engine/resourceModule/skeletonAnimationManager.h:L22`. Мёртвый код или нет - решает владелец.
- Потребители `ELoadingPolicy` помимо `ResourcePackManager` не искались.

Связанные: [[asset-validation]], [[virtual-file-system]], [[shader-pipeline]], [[content-service]], [[app-lifecycle]], [[coroutine-scheduler]], [[task-system]].
