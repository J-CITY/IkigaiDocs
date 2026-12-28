---
title: Сериализация и загрузка JSON
description: serdepp-дескрипторы, адаптеры std::array и nlohmann::json, jsonLoader в resourceModule (FromJson/ToJson), наследование ##parent/##patch с защитой от циклов, строгая и мягкая валидация формы
verified_at: 3d53a5a6
---

# Сериализация и загрузка JSON

## 1. Назначение и границы

Страница описывает слой, который превращает JSON-файлы (сцены, материалы, конфигурации) в типизированные C++ структуры и обратно: цепочки полей `serde_struct`, пользовательские адаптеры, `jsonLoader.h` в `resourceModule` (`FromJson`/`ToJson`), механизм наследования файлов `##parent` + `##patch` и две стратегии проверки формы - мягкая (`serde::deserialize`) и строгая (`readDescriptor`).

Что **не** входит: откуда берётся файл (виртуальная файловая система, [E4.1](../resources/vfs.md)), как менеджеры ресурсов кэшируют результат ([E4.2](../resources/resource-managers.md)), рефлексия ([E3.1](reflection.md)).

Правило проекта (`AGENTS.md`): конфигурация сериализуется типизированными дескрипторами serdepp; имена и типы разрешаются при загрузке, во время исполнения используются enum и разрешённые идентификаторы. Эта страница показывает, как это реализовано.

!!! abstract "Теория"
    Идея «описать структуру один раз декларативно и получить и чтение, и запись» - это *bidirectional serialization*. Библиотека serdepp (сторонняя, `3rd/serdepp`) строит её на одной шаблонной функции `serde(Context&, T&)`: контекст определяет направление (чтение или запись). Наследование JSON-файла патчем реализует RFC 6902 "JavaScript Object Notation (JSON) Patch" (Bryan, Nottingham, 2013), а вычисление патча из двух документов - `nlohmann::json::diff`.

## 2. Место в архитектуре

```mermaid
flowchart TD
    FILE["JSON-файл (VFS)"] --> FJ["FromJson&lt;T&gt;(path)"]
    FJ --> RR["JsonDetail::ReadResolvedJson<br/>JsonParentResolver"]
    RR --> AP["process: ##parent + ##patch<br/>(цикл, глубина, зависимости)"]
    AP --> DES["DATA::DeserializeJson&lt;T&gt;<br/>serde::deserialize"]
    DES --> T["дескриптор T"]
    T -->|"ToJson"| SER["serde::serialize&lt;json&gt;"]
    SER --> GP["GetPatches<br/>json::diff + test для массивов"]
    GP --> OUT["JSON для записи"]
    SC["ReadSceneObjectDescriptor"] -->|"ApplyPatches, затем проверка фич"| DES
    RD["readDescriptor&lt;T&gt;<br/>(строгая форма)"] -.->|"не обрабатывает ##parent"| DES
```

Слой разделён по модулям: типы результата и ошибки, адаптеры и строгие атрибуты лежат в `src/engine/utilsModule/serialization/` (без зависимости от VFS), а чтение файлов и наследование `##parent` - в `src/engine/resourceModule/jsonLoader.{h,cpp}` (раньше всё было в `utilsModule/jsonLoader.h`, включая чтение через `ServiceManager`).

## 3. Основные типы

| Тип / функция | Файл:строки | Роль |
|---|---|---|
| `PARENT_KEY`, `PATCH_KEY` | `src/engine/resourceModule/jsonLoader.h:L10-L11` | Служебные ключи `##parent`, `##patch` |
| `JsonError` (`Kind`: PARSE, FILE_NOT_EXIST, SEREALIZE, INVALID_PATH, FILE_READ, INVALID_PARENT, PARENT_CYCLE, PARENT_DEPTH) | `src/engine/utilsModule/serialization/jsonError.h:L7-L17`, `src/engine/utilsModule/serialization/jsonError.cpp:L6-L21` | Ошибка с видом, текстом, путём и цепочкой `##parent` |
| `JsonOk`, `DeserializeJson` | `src/engine/utilsModule/serialization/jsonSerde.h:L11`, `:L16-L31` | Десериализация с превращением исключений в `JsonError::PARSE` |
| `JsonParentResolver` | `src/engine/resourceModule/jsonLoader.cpp:L44-L172` | Чтение предка из VFS, развёртка и генерация патча |
| `ApplyPatches` | `src/engine/resourceModule/jsonLoader.cpp:L183-L185`, декларация `src/engine/resourceModule/jsonLoader.h:L14` | Разворачивает `##parent` и применяет `##patch` |
| `GetPatches`, `DiffInheritedJson` | `src/engine/resourceModule/jsonLoader.cpp:L18-L42`, `:L187-L189` | Обратная операция: `##patch` как diff с `test` для массивов |
| `FromJson<T>`, `FromJsonStr<T>` | `src/engine/resourceModule/jsonLoader.h:L24-L63` | Загрузка из `json&`, из строки, из пути |
| `ToJson`, `ToJsonStr` | `src/engine/resourceModule/jsonLoader.h:L65-L84` | Запись |
| `Result<T,E>`, `Ok`, `Err` | `src/engine/utilsModule/result.h:L9-L150` | Тип результата в стиле Rust |
| `readDescriptor<T>` | `src/engine/utilsModule/serialization/typedDescriptor.h:L10-L18` | Строгая загрузка с проверкой формы |
| `validateDescriptorShape` | `src/engine/utilsModule/serialization/typedDescriptor.cpp:L4-L31` | Рекурсивное сравнение документа и эталона |
| `JsonIntegerRange`, `JsonContainer` | `src/engine/utilsModule/serialization/strictJsonFields.h:L13-L53` | serdepp-атрибуты: диапазон целого и тип/размер коллекции |
| Адаптер `std::array<E,N>` | `src/engine/utilsModule/serialization/jsonAdapters.h:L13-L34` | Массивы как JSON-последовательности (с проверкой длины) |
| Адаптер `nlohmann::json` как значение | `src/engine/utilsModule/serialization/jsonValueAdaptor.h:L10-L19` | Сырой JSON внутри дескриптора |
| `serde_struct`, `default_` | `3rd/serdepp/include/serdepp/serializer.hpp:L306-L347`, `3rd/serdepp/include/serdepp/attribute/default.hpp:L10-L33` | Цепочка полей, значения по умолчанию |

## 4. Потоки данных и последовательности вызовов

### 4.1 Цепочка полей serdepp

Тип становится сериализуемым, если у него есть статический шаблон `serde(Context&, T&)` с цепочкой `serde_struct(context, value).field(&T::m, "Имя"[, default_{...}])`. Пример - материал (`src/engine/renderModule/backends/interface/resourceStruct.h:L444-L462`):

```cpp
serde::serde_struct(context, value)
	.field(&Self::NeedFileWatch, "NeedFileWatch", default_ { true })
	.field(&Self::ShaderPath, "ShaderPath", default_ { "" })
	// ...
	.field(&Self::parentPath, "##parent", default_ { std::string() })
	.field(&Self::PbrLayers, "PbrLayers", default_ { PbrLayersDescriptor {} })
	.field(&Self::Uniforms, "Uniforms");
```

Как это читается (`3rd/serdepp/include/serdepp/serializer.hpp:L306-L347`):

- `field(ptr, name)` без атрибутов при чтении вызывает `serde_serializer<rtype, Context>::from(context, value.*ptr, name)`, при записи - `into` (по константе `Context::is_serialize`).
- `field(ptr, name, default_{v})` оборачивает чтение: если ключа **нет** в объекте, полю присваивается `v` (`3rd/serdepp/include/serdepp/attribute/default.hpp:L18-L24`). Для nlohmann-адаптера `is_null(adaptor, key)` реализован как `!adaptor.contains(key)` (`3rd/serdepp/include/serdepp/adaptor/nlohmann_json.hpp:L34`), то есть проверяется *отсутствие ключа*, а не значение `null`.
- Поле без `default_` обязательно: чтение отсутствующего ключа приводит к исключению nlohmann (`at`/`get_to` для `null`); `FromJson` превратит его в `JsonError::PARSE` (раздел 4.4).

!!! info "Вывод"
    Все поля с `default_ {...}` в `MaterialResource` - необязательные ключи JSON, а `Uniforms` обязательно. Это и есть «схема» файла: она живёт в коде и нигде не дублируется в виде JSON Schema (единственное найденное исключение - `assets/engine/particles/particle.schema.json`, не разбиралось).

Кроме ручных цепочек существует генераторная ветка: `ikigai_serde` из `*.generated.h` ([E3.1](reflection.md), раздел 4.2). `IKI_GENERATED_BODY` добавляет в класс статический `serde`, который вызывает ADL-функцию `ikigai_serde` (`src/engine/reflectionModule/reflection_macros.h:L17-L21`). Для сериализации это то же самое, что ручная цепочка, но порождённая из `SEREALIZE(...)`.

### 4.2 Пользовательские адаптеры

serdepp разделяет типы по категориям (`type::seq_t`, `type::map_t`, `type::struct_t`, ...) и ищет специализацию `serde_adaptor<Format, T, Category>`. Движок добавляет два адаптера.

**`std::array<E, N>`** (`src/engine/utilsModule/serialization/jsonAdapters.h:L13-L34`; адаптер вынесен из `math.h` в отдельный заголовок, математика больше не включает JSON). Его используют матрицы: `Matrix3` и `Matrix4` сериализуют поле `data` под ключом `Data` (`src/engine/utilsModule/serialization/jsonAdapters.h:L53-L61`). Чтение теперь проверяет форму до цикла: не массив или длина, отличная от `N`, дают `std::invalid_argument("Expected an array with exactly N elements")` (`:L16-L18`), затем идёт цикл по элементам (`:L19-L23`).

!!! info "Вывод"
    Прежнее подозрение о записи за пределы `std::array` при длинном JSON-массиве снято: проверка размера добавлена (`src/engine/utilsModule/serialization/jsonAdapters.h:L16-L18`).

Тот же заголовок содержит serde-цепочки векторов, матриц и `CURVES::Curve` (`:L37-L71`).

**Строгие атрибуты** (`src/engine/utilsModule/serialization/strictJsonFields.h:L12-L53`). serdepp делегирует числа nlohmann, который допускает приведение и сужение; `JsonIntegerRange` отвергает не-целые и отрицательные значения и числа вне `[minimum, maximum]`, `JsonContainer` проверяет JSON-тип и размер коллекции (и пишет пустую коллекцию как `[]`/`{}`, а не `null`, `:L49-L52`).

**`nlohmann::json` как значение** (`src/engine/utilsModule/serialization/jsonValueAdaptor.h:L10-L19`). Комментарий в файле поясняет проблему: `nlohmann::json` итерируем, поэтому serdepp относит его к `seq_t`, и общий адаптер уходит в бесконечную рекурсию, когда дескриптор хранит `std::vector<nlohmann::json>`. Специализация `serde_adaptor<json, json, seq_t>` просто копирует значение (`from`: `value = key.empty() ? source : source.at(key)`).

### 4.3 Наследование файлов: `##parent` и `##patch`

Идея, знакомая по prefab variants и CSS-каскаду: файл-потомок хранит только изменения относительно предка.

Формат: в корне документа два ключа. `##parent` - путь к файлу-предку в VFS, `##patch` - массив операций RFC 6902.

```mermaid
sequenceDiagram
    autonumber
    participant C as FromJson(path)
    participant R as JsonParentResolver
    participant FS as FileSystem (VFS)
    C->>R: read(path): normalize, проверка цикла и глубины
    R->>FS: getFile(path), readStr
    FS-->>R: текст
    R->>R: parse (комментарии разрешены), process(Apply)
    alt нет "##parent"
        R-->>C: документ как есть
    else ##parent == ""
        R-->>C: документ без ключа ##parent
    else ##parent = путь
        R->>R: требуется "##patch", иначе Err
        R->>R: read(предок) рекурсивно, запись в parentDependencies
        R->>R: result = предок.patch(##patch)
        R->>R: result["##parent"] = путь
        R-->>C: итоговый документ
    end
```

Реализация - класс `JsonParentResolver` (`src/engine/resourceModule/jsonLoader.cpp:L44-L172`); раньше это была одна рекурсивная функция с `catch (std::exception&)`. Подробно:

1. Нет ключа `##parent` - документ возвращается без изменений (`src/engine/resourceModule/jsonLoader.cpp:L132-L135`).
2. `##parent` не строка - `INVALID_PARENT` (`:L136-L138`).
3. `##parent` равен пустой строке - явный «отрыв» от предка: ключ удаляется. Если при этом задан `##patch`, это ошибка `Patch requires a nonempty parent` (`:L141-L148`).
4. Иначе `##patch` обязателен (`:L149-L151`); предок читается методом `read` (`:L98-L119`): путь нормализуется через `FileSystem::normalizePath` (`:L58-L64`), текст читается из VFS (`:L66-L77`), разбирается с разрешением комментариев (`parse(..., allow_exceptions = true, ignore_comments = true)`, `:L124`), рекурсивно разворачивается, затем к нему применяется `.patch(*patch)` (nlohmann реализует RFC 6902, `:L165`).
5. В результат возвращается ключ `##parent` (`:L166`), поэтому поле `parentPath` в структуре (`.field(&Self::parentPath, "##parent", ...)`) заполняется при десериализации.

**Защита, которой не было в черновике.** Список активных файлов `mActivePaths` ловит циклы: повторный вход в уже открытый путь даёт `PARENT_CYCLE` (`:L104-L106`); глубина ограничена `MaxActiveJsonFiles = 64` (`:L14`, `:L107-L110`) и даёт `PARENT_DEPTH`. Сообщение об ошибке несёт путь и всю цепочку `a -> b -> c` (`src/engine/utilsModule/serialization/jsonError.cpp:L6-L21`). `FromJson`/`FromJsonStr` принимают необязательный выходной список `parentDependencies`: нормализованные пути предков в порядке обхода, включая отсутствующие, чтобы вызывающий мог повторить загрузку, когда файл появится (`src/engine/resourceModule/jsonLoader.h:L42-L56`, сброс - `src/engine/resourceModule/jsonLoader.cpp:L80-L85`).

Обратное направление - `ToJson` (`src/engine/resourceModule/jsonLoader.h:L65-L72`): сначала `serde::serialize<json>(obj)`, затем `GetPatches` (`src/engine/resourceModule/jsonLoader.cpp:L187-L189`): если `##parent` задан, читается предок, разворачивается его цепочка, из данных удаляется `##parent`, а результатом становится `{ "##parent": ..., "##patch": DiffInheritedJson(предок, данные) }` (`:L157-L164`). `DiffInheritedJson` (`:L18-L42`) строит `json::diff` и **добавляет в начало операции `test`** для каждого внешнего массива, по которому идёт позиционная правка: патч сломается явной ошибкой, если массив предка изменился (`src/engine/resourceModule/jsonLoader.h:L15`). Так редактор сохраняет материал-вариант как набор дельт.

!!! info "Вывод"
    Предок в `GetPatches` берётся «сырым» (после развёртки, но без прогона через serdepp), а `data` - результат `serialize`, где присутствуют **все** поля структуры, включая значения по умолчанию. Поэтому `json::diff` может включать операции `add` для необязательных ключей, которых нет в исходном файле предка. Это вывод из чтения кода, на практическом материале не проверялся.

Где `##parent` объявлен как поле: `TextureResource`, `ShaderResource`, `ModelResource`, `SkeletonResource`, `AnimationResource`, `MaterialResource` (`src/engine/renderModule/backends/interface/resourceStruct.h:L87`, `:L256`, `:L299`, `:L322`, `:L345`, `:L458`). Сама развёртка работает на уровне JSON до serdepp, поэтому лишний ключ `##parent` в сцене или любом другом файле также будет развёрнут, а поле для него в структуре не обязательно (serdepp неизвестные ключи игнорирует). Сцены вызывают `ApplyPatches` напрямую (`src/engine/sceneModule/sceneObjectDescriptor.cpp:L72`).

!!! info "Вывод"
    Прежнее подозрение про `Result::unwrap()` снято как неактуальное: `unwrap()` при `Err` по-прежнему бросает значение `JsonError`, не наследующее `std::exception` (`src/engine/utilsModule/result.h:L116-L121`), но в загрузчике ошибки теперь возвращаются как `Err` без `unwrap` внутри `try`, а все `std::exception` из чтения, парсинга и `patch` превращаются в `JsonError` с исходным текстом (`src/engine/resourceModule/jsonLoader.cpp:L74-L76`, `:L125-L127`, `:L168-L170`) вместо прежней заглушки `"Problem"`.

Реальных файлов с `##parent` в `assets/` и `assets_packs/` не найдено (поиск по `*.json`, `*.mat`, `*.md`); механизм доступен, но в поставляемом контенте не используется. Поэтому ниже - иллюстративный (не лежащий в репозитории) потомок реального материала.

### 4.4 Рабочий пример JSON

Предок - реальный файл `assets/engine/materials/lighting-demo/Metal.mat:L1-L28` (сокращено):

```json
{
  "ShaderPath": "/shaders/render/portable/gbuffer.shader",
  "DepthTest": true,
  "Uniforms": {
    "data_UBOu_Albedo": { "X": 0.85, "Y": 0.85, "Z": 0.85, "W": 1 },
    "data_UBOu_Metallic": 0.9,
    "data_UBOu_Roughness": 0.18,
    "u_AlbedoMap": "/textures/render-smoke/white.texture"
  }
}
```

Потомок (иллюстрация, например `/materials/lighting-demo/MetalRough.mat`):

```json
{
  "##parent": "/materials/lighting-demo/Metal.mat",
  "##patch": [
    { "op": "replace", "path": "/Uniforms/data_UBOu_Roughness", "value": 0.6 },
    { "op": "replace", "path": "/Uniforms/data_UBOu_Metallic",  "value": 0.5 }
  ]
}
```

Что произойдёт при `FromJson<RENDER::MaterialResource>("/materials/lighting-demo/MetalRough.mat")`:

1. `ReadResolvedJson` создаёт `JsonParentResolver`, читает и разбирает файл (`src/engine/resourceModule/jsonLoader.cpp:L192-L194`).
2. Из VFS читается предок, к нему применяются две операции `replace`; в итоговый документ добавляется `"##parent"`.
3. `DATA::DeserializeJson<MaterialResource>` собирает структуру; `parentPath` получит путь предка (`src/engine/resourceModule/jsonLoader.h:L56-L63`). Проверки возможностей сборки (Lua, Physics2D/3D) в `FromJson` больше нет: она перенесена в сцены (`src/engine/sceneModule/sceneObjectDescriptor.cpp:L71-L96`), где файл с ключами вроде `Physics3DComponentType` при `USE_PHYSICS_3D=OFF` отвергается с понятным сообщением. Прежний заголовок `physicsModule/features.h` удалён.

Операция `replace` по несуществующему пути завершится ошибкой nlohmann; она превращается в `JsonError::SEREALIZE` с текстом `##patch against <предок>: ...` (`src/engine/resourceModule/jsonLoader.cpp:L168-L170`).

Чтобы убрать предка, достаточно `"##parent": ""` (раздел 4.3, пункт 3).

### 4.5 Строгая форма: `readDescriptor` против мягкой `deserialize`

Два способа загрузить дескриптор.

| | `serde::deserialize<T>(json)` | `DATA::readDescriptor<T>(json)` |
|---|---|---|
| Неизвестные ключи | молча игнорируются | `runtime_error("Unknown descriptor field: ...")` |
| Несовпадение типа (число вместо строки и т. п.) | исключение nlohmann, если доходит до `get_to` | сравнение `type()`: `runtime_error("Descriptor field type mismatch: ...")` |
| Размер массива | без проверки | `Descriptor array mismatch` |
| Целые числа | как есть | должны точно совпасть после круга десериализация-сериализация |
| `##parent`/`##patch` | не обрабатывает (делает `FromJson`) | не обрабатывает |
| Где используется | `FromJson`, `ComponentCatalog::read` для большинства компонентов | `ComponentCatalog::read` для `SurfaceComponent`, `FoliageComponent`, `ChunkModelRenderer`, `VirtualMeshRenderer`; `VariableSchema::compile` (`src/engine/utilsModule/variables/variableContext.cpp:L31`); настройки разрушений сцены (`src/engine/sceneModule/sceneManager.cpp:L41`); `TimelineAnimationDescriptor` (`src/engine/coreModule/ecs/components/propertyAnimationComponent.cpp:L59`); дескрипторы узлов BT (`src/engine/aiModule/behaviorTree/behaviorTree.cpp:L121`) |

Алгоритм `readDescriptor` (`src/engine/utilsModule/serialization/typedDescriptor.h:L10-L18`):

```cpp
// src/engine/utilsModule/serialization/typedDescriptor.h:L10-L18
template <class T> T readDescriptor(nlohmann::json document) {
	if (!document.is_object()) {
		throw std::runtime_error("Expected descriptor object");
	}
	auto result = serde::deserialize<T>(document);
	auto shape = serde::serialize<nlohmann::json>(result);
	validateDescriptorShape(document, shape);
	return result;
}
```

Идея - *round trip*: документ десериализуется, результат снова сериализуется в «эталонную форму» `shape`, и затем `validateDescriptorShape` сверяет исходный документ с эталоном (`src/engine/utilsModule/serialization/typedDescriptor.cpp:L4-L31`):

- пустой контейнер: serdepp пишет пустые контейнеры как `null`; если эталон `null`, а документ `null` или пустой объект/массив, проверка пропускается (`:L5-L8`);
- тип: целое должно совпасть по значению, число с плавающей точкой - принимает любое число, остальное - совпадение `type()` (`:L9-L14`);
- объект: каждый ключ документа обязан присутствовать в эталоне (отсюда «Unknown descriptor field: путь/ключ»), затем рекурсия (`:L15-L22`);
- массив: размеры должны совпадать, затем поэлементно (`:L23-L30`).

!!! info "Вывод"
    Строгость достигается без отдельной схемы: единственная «схема» - сам тип `T`. Побочный эффект - ключи, которые serdepp **читает, но не пишет** (асимметричные адаптеры), получили бы ошибку `Unknown descriptor field`; для таких типов `readDescriptor` непригоден. Такие типы в рамках этой задачи не искались.

Комментарий в заголовке формулирует принцип: «JSON ограничен границей авторинга; зарегистрированные расширения используют ту же типизированную границу, скомпилированные коллбеки JSON не интерпретируют» (`src/engine/utilsModule/serialization/typedDescriptor.h:L8-L9`).

### 4.6 Ошибки через `Result`

`Result<T, E>` (`src/engine/utilsModule/result.h:L9-L150`) - вариант из `Ok<T>` и `Err<E>`: `isOk/isErr`, `unwrap`, `unwrapOr`, `andThen`, `orElse`. `FromJson` и `ToJson` возвращают `Result<..., JsonError>`; `JsonError` теперь несёт `kind`, `text`, `path` и `inheritanceChain` (`src/engine/utilsModule/serialization/jsonError.h:L7-L17`):

| `Kind` | Когда | Источник |
|---|---|---|
| `FILE_NOT_EXIST` | файла нет в VFS или он не валиден | `src/engine/resourceModule/jsonLoader.cpp:L70-L72` |
| `FILE_READ` | исключение при чтении из VFS | `src/engine/resourceModule/jsonLoader.cpp:L74-L76` |
| `INVALID_PATH` | `normalizePath` отверг путь | `src/engine/resourceModule/jsonLoader.cpp:L58-L64` |
| `PARSE` | ошибка парсинга JSON или исключение serdepp при десериализации | `src/engine/resourceModule/jsonLoader.cpp:L125-L127`, `src/engine/utilsModule/serialization/jsonSerde.h:L16-L22` |
| `INVALID_PARENT`, `PARENT_CYCLE`, `PARENT_DEPTH` | нестроковый `##parent`, цикл, глубина больше 64 | `src/engine/resourceModule/jsonLoader.cpp:L136-L138`, `:L104-L110` |
| `SEREALIZE` | ошибки патчей и `ToJson` | `src/engine/resourceModule/jsonLoader.cpp:L143`, `:L150`, `:L169`, `src/engine/resourceModule/jsonLoader.h:L70` |

Типичное использование на вызывающей стороне - `core.cpp`: конфигурация `render.json` загружается как `UTILS::FromJson<RENDER::RenderSettings>("/Configs/render.json")` (`src/engine/coreModule/core/core.cpp:L212`), `window.json` - там же (`:L245`).

## 5. Жизненный цикл ключевых объектов

- **`JsonError`** - значение, живёт внутри `Result` (`std::variant`); текст ошибки собирается в конструкторе вместе с путём и цепочкой.
- **Документ JSON** - `FromJson(json& data)` **перезаписывает** переданный объект результатом `ApplyPatches` (`src/engine/resourceModule/jsonLoader.h:L24-L31`): вызывающий получает уже развёрнутый документ.
- **Предок** читается из VFS при каждом `FromJson`; кэширования результата в этом слое нет, но список `parentDependencies` позволяет вызывающему отслеживать зависимости (например, для горячей перезагрузки).
- **Дескриптор** - обычная структура по значению; движок хранит его в компоненте/менеджере.

## 6. Практические примеры

Загрузка материала-дескриптора из редактора (`src/engine/editorModule/editorRender.cpp:L191`):

```cpp
auto res = UTILS::FromJson<RENDER::MaterialResource>(GlobalState.mResPath);
```

Сохранение: `UTILS::ToJson(material.getDescriptor())` в `src/engine/editorModule/pbrMaterialEditor.cpp:L89` и `ToJsonStr(mResourceData)` в `src/engine/editorModule/resourceEditorWindow.h:L333`.

Сцена загружается как набор объектов, каждый читается `ReadSceneObjectDescriptor` (`src/engine/sceneModule/sceneManager.cpp:L103`, `src/engine/sceneModule/sceneLoading.cpp:L149`), а каждый компонент затем уходит в `ComponentCatalog::read` и `apply` (`src/engine/coreModule/ecs/componentCatalog.h:L100-L112`, `src/engine/sceneModule/sceneObjectDescriptor.cpp:L66`). Ключ типа компонента строится как `<Имя>Type` (`record.typeKey = record.name + "Type"`, `src/engine/coreModule/ecs/componentCatalog.h:L92`), например `CameraComponentType` в `assets/engine/scenes/lighting-demo.json:L26`.

Минимальный собственный дескриптор по образцу кода:

```cpp
struct MyConfig {
	float Gain = 1.f;
	std::string Name;
	template <class C> static auto serde(C& context, MyConfig& value) {
		using namespace serde::attribute;
		serde::serde_struct(context, value)
			.field(&MyConfig::Gain, "Gain", default_ { 1.f })
			.field(&MyConfig::Name, "Name");
	}
};
// auto cfg = UTILS::FromJson<MyConfig>("/Configs/my.json");
```

## 7. Конфигурация

| Ключ / параметр | Где | Смысл |
|---|---|---|
| `##parent` | корень JSON-документа любого типа | Путь предка в VFS; `""` - отключить наследование |
| `##patch` | корень JSON-документа | Массив операций RFC 6902; обязателен при непустом `##parent` |
| Комментарии в JSON | `src/engine/resourceModule/jsonLoader.cpp:L124` | `parse(..., ignore_comments = true)` разрешает `//` и `/* */` |
| Предел глубины `##parent` | `src/engine/resourceModule/jsonLoader.cpp:L14` | 64 одновременно открытых файла |
| `USE_LUA`, `USE_PHYSICS_2D`, `USE_PHYSICS_3D` | сборка, `src/engine/sceneModule/sceneObjectDescriptor.cpp:L77-L90` | Сцены с ключами недоступных возможностей отвергаются при загрузке |

## 8. Ограничения и типичные ошибки

- **Опечатка в имени поля с `default_`** не обнаруживается при мягкой загрузке: поле тихо останется значением по умолчанию. Для критичных дескрипторов используйте `readDescriptor`.
- **`unwrap()` на `Err`** бросает `JsonError`, не `std::exception` (`src/engine/utilsModule/result.h:L116-L121`); вызывающему нужно проверять `isErr()` либо ловить именно `JsonError`.
- **Циклы и глубина `##parent`** теперь проверяются (`PARENT_CYCLE`, `PARENT_DEPTH`); прежнее замечание о бесконечной рекурсии снято.
- **Сообщения об ошибках патча** больше не сводятся к `"Problem"`: текст исключения, путь и цепочка предков сохраняются.
- **Пустой контейнер** в serdepp сериализуется как `null` (комментарий в `src/engine/utilsModule/serialization/typedDescriptor.cpp:L5`), что надо учитывать при сравнении JSON; атрибут `JsonContainer` пишет `[]`/`{}`.
- **`std::array`**: длина проверяется (`src/engine/utilsModule/serialization/jsonAdapters.h:L16-L18`); подозрение снято.
- **Патч с позиционной правкой массива** хрупок: `test` в `GetPatches` отвергнет его, если предок изменился, и патч нужно сгенерировать заново.

## 9. Связанные уроки курса

- [Рефлексия и кодогенерация](../../course/c1-architecture/reflection-codegen.md) - как `ikigai_serde` соотносится с ручными `serde`.
- Далее: [Рефлексия](reflection.md), [Выражения и переменные](expressions-variables.md) (там `ExpressionDescriptor` - рекурсивный serdepp-дескриптор).
