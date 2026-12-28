---
title: Конвейер ассетов - источники, паки, кукеры и форматы
description: Откуда берутся assets/ и assets_packs/, как паки монтируются в тот же виртуальный корень и как сборка выбирает их по платформе
verified_at: ebeca4c9
lines_synced_from: ebeca4c9
---

# Конвейер ассетов - источники, паки, кукеры и форматы

## 1. Назначение и границы

Страница отвечает на вопрос «откуда в рантайме берутся файлы и в каком формате движок их ждёт». Корни ресурсов - только `assets/` и `assets_packs/` (правило проекта, `AGENTS.md`, раздел «Resources»). Загрузка в память - [E4.2](resource-managers.md); упаковка в релиз - [E4.3](content-delivery.md); компиляция шейдеров - [E4.5](shader-pipeline.md).

!!! info "Вывод"
    `assets/` пакуется на все платформы и содержит только то, что нужно Web, Android и Quest для старта: `assets/engine` (ядро рендерера, конфиги, шрифты) и небольшой `assets/game`. Фича, в том числе общая для всех платформ, может жить в `assets_packs/<пак>/`. Пак монтируется в `/` так же, как `assets/engine`, поэтому виртуальный путь остаётся `/shaders/...`: имя пака в адрес и в C++-строки не входит. `pack.json` задаёт `id`, `platforms` и `requires`. Шейдеры по-прежнему грузятся из исходников во время выполнения.

## 2. Место в архитектуре

```mermaid
flowchart LR
    Base["assets/engine + assets/game"] --> Mount["VFS /"]
    Git["Подмодуль assets_packs"] --> Packs["Паки с pack.json"]
    Binary["ZIP по binaries.lock.json"] --> Packs
    Packs --> Mount
    Base --> Select["Выбор платформы"]
    Packs --> Select
    Select --> Stage["stage: repo или apk"]
    Stage --> Delivery["Проверка и публикация"]
```

Обычная сборка через `run_vs.py` готовит окружение, а для настольных сборок создаёт ссылки на контент. Подключение дополнительных паков и установка архивов выполняются отдельно. `run_vs.py:L68-L89`, `run_vs.py:L92-L110`, `utils/setup_env.py:L250-L251`.

## 3. Основные типы

| Что нужно получить | Инструмент | Результат |
|---|---|---|
| Исходники паков | `utils/assets/sync_packs.py:L8-L22` | Подмодуль на ревизии, которую фиксирует движок |
| Бинарные данные | `assets_packs/tools/sync.py:L130-L184` | Установленные файлы из ZIP, сверенные с манифестом |
| Дерево платформы | `utils/assets/content_packs.py:L115-L176` | Копия выбранных слоёв |
| Проверка и конвертация PNG | `utils/assets/asset_pipeline.py:L148-L213` | Диагностика, кеш текстур или готовая поставка |
| Путь к файлу во время выполнения | `src/engine/resourceModule/contentPacks.cpp:L53-L86` | Монтирования под общим alias `/` |

## 4. Потоки данных и последовательности вызовов

### 4.1 Подключение паков

Из корня проекта под Windows выполните команды по очереди. В Linux и macOS замените `.\run.cmd` на `sh ./run.sh`.

```powershell
.\run.cmd utils/assets/sync_packs.py init
.\run.cmd utils/assets/sync_packs.py status demo_sponza
.\run.cmd utils/assets/sync_packs.py install demo_sponza
.\run.cmd utils/assets/sync_packs.py verify demo_sponza
```

`init` выполняет `git submodule update --init --checkout -- assets_packs`. Если скрипта подмодуля ещё нет, `install` сам запускает этот шаг. `setup_env.py --with-packs` подключает исходники, `--with-binaries` устанавливает все архивы. `utils/assets/sync_packs.py:L8-L22`, `utils/setup_env.py:L250-L251`.

`status` показывает два независимых признака. `Drive` или `local` говорит о наличии идентификатора удалённого архива. `available`, `not installed` и `outdated or incomplete` описывают локальные файлы. `no archive` означает отсутствие записи в `binaries.lock.json`. `verify` вернёт код 1 при несовпадении файлов с записью. `assets_packs/tools/sync.py:L223-L281`.

При `local` передайте `--cache PATH` с готовым архивом `<id>-<sha256>.zip`. Каталог по умолчанию — `utils/.pack/binaries/`. При отсутствии подходящего ZIP загрузка возможна только с `driveFileId`. Скрипт сверяет SHA-256 архива, имена и хэши файлов. При конфликте с локальной правкой операция останавливается. `assets_packs/tools/sync.py:L21-L27`, `assets_packs/tools/sync.py:L71-L75`, `assets_packs/tools/sync.py:L130-L207`.

Для публикации `pack` создаёт архив и обновляет `binaries.lock.json`. `push` также загружает новый архив и записывает `driveFileId`. В подмодуле фиксируют манифест, затем в движке обновляют ссылку на коммит подмодуля. `assets_packs/tools/sync.py:L78-L125`, `assets_packs/tools/sync.py:L255-L265`.

### 4.2 Старые выгрузки game

`sync_assets.py` поддерживает прежние выгрузки. `ensure` сравнивает штамп с `utils/assets.source.json`, при `current` и `local-newer` пропускает загрузку. `pull` импортирует содержимое, `pack` обновляет версию и SHA-256. `utils/assets/sync_assets.py:L586-L614`, `utils/assets/sync_assets.py:L616-L644`, `utils/assets/sync_assets.py:L520-L540`.

При наличии `assets_packs/binaries.lock.json` старый механизм ограничен `assets/game`. Без этого файла он также обрабатывает известные `demo_*`. `pull-mirror` удаляет отсутствующие в выгрузке файлы из управляемых каталогов. `utils/assets/content_packs.py:L179-L193`, `utils/assets/content_packs.py:L211-L234`, `utils/assets/content_packs.py:L265-L269`.

### 4.3 Выбор по платформе

`pack.json` задаёт `id`, `platforms` и `requires`. Имя каталога совпадает с `id`. `select_packs` начинает с паков для целевой платформы и `*`, затем добавляет все зависимости, даже если в их собственном `platforms` нет этой платформы. Цикл и отсутствующий пак вызывают ошибку. Для staging итог сортируется по имени. `utils/assets/content_packs.py:L49-L104`.

Например, `post` доступен всем платформам. `virtual_geometry` выбран для Windows, Linux и macOS и требует `gpu_cull`. Выполните из корня проекта в подготовленном Python-окружении:

```python
from pathlib import Path
from utils.assets.content_packs import read_packs, select_packs

packs = read_packs(Path.cwd())
for platform in ("windows", "web"):
    print(platform, select_packs(packs, platform))
```

В списке Windows найдите `virtual_geometry` и `gpu_cull`. В обоих списках должен быть `post`. При отсутствии подмодуля список пуст. `assets_packs/post/pack.json:L1-L7`, `assets_packs/virtual_geometry/pack.json:L1-L11`, `utils/assets/content_packs.py:L49-L55`.

### 4.4 Подготовка дерева и монтирование

```powershell
.\run.cmd utils/assets/content_packs.py stage --platform windows --layout repo --dest build/staged-windows
.\run.cmd utils/assets/content_packs.py stage --platform android --layout apk --dest build/staged-android
```

`repo` сохраняет дерево `assets/engine`, `assets/game` и `assets_packs/<id>`. `apk` кладёт паки в `packs/<id>` и записывает список в `engine/content_packs.json`. Назначение должно быть пустым или иметь маркер предыдущей стадии. Скрипт отвергает ссылки, собирает временную копию и заменяет каталог переименованием. `utils/assets/content_packs.py:L20-L46`, `utils/assets/content_packs.py:L115-L171`.

Web и iOS используют `repo`, Android и Quest — `apk`. При обычном десктопном запуске `ContentPackRoots` находит все каталоги с `pack.json` и сортирует их без фильтра по платформе. Поэтому проверяйте целевую платформу через [валидатор](asset-validation.md). `cmake/web/CMakeLists.txt:L222-L229`, `cmake/ios/CMakeLists.txt:L232-L239`, `utils/build/generate_android.py:L123-L129`, `utils/build/generate_quest.py:L115-L121`, `src/engine/resourceModule/contentPackRoots.cpp:L5-L23`.

### 4.5 Кукеры

`asset_pipeline.py cook` обрабатывает рецепты PNG. В редакторе их можно создавать через Build Manager. Для анимации предусмотрен отдельный инструмент с проверкой обратного декодирования. `utils/assets/asset_import.py:L494-L519`, `src/engine/editorModule/buildManagerWindow.cpp:L3-L29`, `utils/tools/animationCooker.cpp:L727-L737`.

В Windows при `IKIGAI_ENABLE_VG_COOKER=ON` движок поддерживает `--cook-vmesh MODEL --cook-output OUT.vmesh [--cook-settings JSON]`. Вход ищется как путь на диске, затем в `assets/game`, в паках по алфавиту и в `assets/engine`. Выход записывается и перечитывается для проверки. Признак успеха — `VMESH_COOK_OK`. `cmake/windows/CMakeLists.txt:L68-L69`, `cmake/windows/CMakeLists.txt:L251-L253`, `src/engine/coreModule/core/application.cpp:L42-L46`, `src/engine/coreModule/core/application.cpp:L136-L141`, `src/engine/resourceModule/tools/vmeshCookModel.cpp:L92-L112`, `src/engine/resourceModule/tools/vmeshCookModel.cpp:L154-L187`.

## 5. Жизненный цикл ключевых объектов

- При редактировании файла на диске `FileWatcher` отслеживает изменение метаданных у зарегистрированных ресурсов. `src/engine/resourceModule/fileWatcher.cpp:L305-L350`.
- При `stage` создаётся снимок выбранных файлов. После правок повторите подготовку. `utils/assets/content_packs.py:L130-L171`.
- Сборка через Build Manager добавляет к снимку приготовленные текстуры и проверяет его до публикации. `utils/assets/asset_delivery.py:L505-L535`.

## 6. Практические примеры

### Форматы дескрипторов

Дескрипторы ресурсов ниже используют JSON. `UTILS::FromJson<T>` разрешает наследование через `##parent` и `##patch`. Для непустого родительского пути требуется патч. `src/engine/resourceModule/jsonLoader.h:L55-L63`, `src/engine/resourceModule/jsonLoader.cpp:L141-L178`.

| Расширение | Структура | Ключевые ключи | Реальный пример |
|---|---|---|---|
| `.shader` | `ShaderResource` (`src/engine/renderModule/backends/interface/resourceStruct.h:L149-L288`) | `Paths{СТАДИЯ:путь}`, `SupportsPbrLayers`, `PbrLayerVariant`, `BindingMode`, `VertexFetchMode`, `BindlessCapacity`, `UseBinary`, `Shaders`/`Groups` (RT) (`:L255-L269`) | `assets/engine/shaders/render/portable/gbuffer.shader` |
| `.mat` | `MaterialResource` (`src/engine/renderModule/backends/interface/resourceStruct.h:L425-L475`) | `ShaderPath`, `Blendable`, `BackfaceCulling`, `FrontfaceCulling`, `DepthTest`, `DepthWriting`, `ColorWriting`, `GpuInstances`, `IsDeferred`, `DepthFunc`, `PbrLayers`, `Emissive`, `Deformation`, `Uniforms` (`:L452-L467`) | `assets/engine/materials/render/portable/gbuffer.mat` |
| `.texture` | `TextureResource` (`src/engine/renderModule/backends/interface/resourceStruct.h:L39-L91`) | `TexType`, `MinFilter/MagFilter`, `PathTexture[]`, `StreamMips`, `ColorData`, `Width/Height/Depth/Channels`, `PixelType`, `Storage`, `UseMipmap`, `MipMapCount`, `IsFloat`, `WrapS/T/R` (`:L73-L91`) | `assets/engine/textures/pbr-color.texture`, `assets/engine/textures/environment/test.texture` |
| `.model` | `ModelResource` (`src/engine/renderModule/backends/interface/resourceStruct.h:L290-L314`) | `PathModel`, `Flags[]` (имена `ModelParserFlags`), `NeedFileWatch` | см. `src/engine/resourceModule/modelManager.cpp:L25-L45` |
| `.atlas` | JSON `{"Files":{имя:{X,Y,W,H}},"Path":...}` | регионы страницы атласа | см. `src/engine/resourceModule/resourceResolver.cpp:L30-L38` |
| `.pack` | `ResourcePackDef` (`src/engine/resourceModule/resourcePackDescriptor.h:L8-L32`) | `packs[]`, `resources{тип:[{path,method,atlas}]}` | см. `src/engine/resourceModule/assetDependencyScanner.cpp:L240-L256` |
| `resource-map.json` | читается `ResourceResolver` | `schemaVersion:1`, `textures{логический_путь:{kind,path,metadata,region}}` | генератора в дереве нет ([E4.3](content-delivery.md)) |

`.shader` (растровый, `assets/engine/shaders/render/portable/gbuffer.shader`):

```json
{
  "Paths": {
    "VERTEX": "/shaders/render/portable/gbuffer.vert.glsl",
    "FRAGMENT": "/shaders/render/portable/gbuffer.frag.glsl"
  },
  "PbrLayerVariant": "/shaders/render/portable/gbufferLayered.shader"
}
```

Ключи стадий - имена `ShaderType` в верхнем регистре (`VERTEX`, `FRAGMENT`, `COMPUTE`, `RAYGEN`...). Слоистый вариант - отдельный `.shader` с `"SupportsPbrLayers": true` (`assets/engine/shaders/render/portable/gbufferLayered.shader`), на который ссылается базовый через `PbrLayerVariant`. Ray tracing описывается списками `Shaders` (`Name`, `Stage`, `Path`) и `Groups` (`assets_packs/raytracing/shaders/raytracing/hybrid.shader`); при этом нельзя смешивать `Shaders` и `Paths/sources` (`src/engine/renderModule/backends/interface/resourceStruct.h:L222-L224`).

`.mat` (`assets/engine/materials/render/portable/gbuffer.mat`, фрагмент):

```json
{
  "ShaderPath": "/shaders/render/portable/gbuffer.shader",
  "DepthTest": true,
  "DepthWriting": true,
  "BackfaceCulling": true,
  "Blendable": false,
  "GpuInstances": 1,
  "Uniforms": {
    "data_UBOu_Albedo": { "X": 1, "Y": 1, "Z": 1, "W": 1 },
    "data_UBOu_Metallic": 0.0,
    "data_UBOu_Roughness": 0.6
  }
}
```

`Uniforms`: значения - векторы (`X/Y/Z/W`), скаляры, булевы или строки-пути текстур; именно строки превращаются в зависимости в `MaterialLoader` ([E4.2](resource-managers.md)). Слоистый материал добавляет `"PbrLayers": {"Layers":[{...}]}`.

`.texture`: HDR (`assets/engine/textures/environment/test.texture`) и «сырой» цвет без файла (`assets/engine/textures/environment/curl.texture`: `Width/Height/Channels`, `PixelType` и массив `ColorData`):

```json
{
  "PathTexture": [ "/textures/environment/test.hdr" ],
  "IsFloat": true,
  "UseMipmap": false,
  "PixelType": "RGBA_FLOAT",
  "WrapS": "REPEAT",
  "WrapT": "CLAMP_TO_EDGE"
}
```

`.model`: `PathModel` и список флагов Assimp по именам (`TRIANGULATE`, `GEN_SMOOTH_NORMALS`, `FLIP_UVS`, `CALC_TANGENT_SPACE`, `PRE_TRANSFORM_VERTICES`...). Подробности флагов - [E4.2](resource-managers.md).

`.atlas`: `Files` -> `{X, Y, W, H}` в пикселях и `Path`. `ResourceResolver` требует, чтобы `.atlas` лежал рядом с картинкой и имел то же имя ([E4.2](resource-managers.md)).

Конфигурации запуска (`/Configs/render.json`, `/Configs/window.json`) читаются через VFS: `assets/engine/Configs/render.json` лежит в git; `window.json` необязателен (`src/engine/coreModule/core/core.cpp:L243-L250`, `src/engine/coreModule/core/core.cpp:L314-L315`); см. [справочник CLI/CMake](../reference/cli-cmake-env.md).

`.pack` задаёт список предзагрузки ресурсов. Для выбора контента платформы используется `pack.json`. `src/engine/resourceModule/resourcePackDescriptor.h:L8-L32`, `utils/assets/content_packs.py:L49-L72`.

## 7. Конфигурация

| Параметр | Где | Эффект |
|---|---|---|
| `mode`, `driveFolderId`, `localPath`, `zipFileName`, `version`, `sha256` | `utils/assets.source.json:L2-L9` | Источник внешних ассетов |
| `IKIGAI_RCLONE_REMOTE`, `utils/assets.remote.json` | `utils/assets/sync_assets.py:L377-L416` | Remote для `push` |
| `-S/--skip-setup` | `run_vs.py:L503` | Не запускать автонастройку окружения |
| `--platform`, `--layout`, `--dest` | `utils/assets/content_packs.py:L272-L283` | Параметры `stage` |
| `--assets DIR` | `src/engine/coreModule/core/application.cpp:L28` | Корень `assets/` (каталог с `engine/` и `game/`) |
| `IKIGAI_ENABLE_VG_COOKER` (-> `IKIGAI_VG_COOKER`) | `cmake/windows/CMakeLists.txt:L68`, `:L251-L253` | Встраивает CLI кукера `.vmesh` |

## 8. Ограничения и типичные ошибки

- После смены ревизии подмодуля сверяйте необходимые архивы через `sync_packs.py verify`. `assets_packs/tools/sync.py:L273-L281`.
- Совпадение относительных путей при обычном запуске приводит к перекрытию слоёв. При проверке поставки большинство дублей блокируют сборку. `src/engine/resourceModule/contentPacks.cpp:L64-L85`, `utils/assets/asset_delivery.py:L146-L161`.
- Если шейдер включает файл из другого пака, проверьте его доступность на каждой платформе. `stage` выбирает паки, валидатор проверяет ссылки. `utils/assets/content_packs.py:L101-L104`, `src/engine/resourceModule/assetDependencyScanner.cpp:L214-L230`.

- Кукер `.vmesh` доступен только в Windows-сборке (`IKIGAI_VG_COOKER`).

## 9. Связанные уроки курса

- [Проверка ресурсов и импорт PNG](asset-validation.md) — от исходника до диагностики поставки.

- [Управление ресурсами](../../course/c1-architecture/resource-management.md) - слои контента и воспроизводимые сборки.
- [Кластерный DAG](../../course/c5-virtual-geometry/cluster-dag-build.md) - вход для `.vmesh`-кукера.

Wiki: `wiki/entities/asset-validation.md`, `wiki/entities/content-service.md`, `wiki/entities/resource-manager.md`.
