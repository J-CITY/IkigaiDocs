---
title: Рефлексия и кодогенерация
description: Макросы IKI_*, генератор IkigaiHeaderTool.py (tree-sitter разбор в header_parser.py, вывод в reflection_render.py), ReflectionManager в reflectionModule, Any/Metadata, legacy MemberInfo и связь с ComponentCatalog
verified_at: c5ac025c
---

# Рефлексия и кодогенерация

## 1. Назначение и границы

Страница описывает, как движок получает *runtime-информацию о типах*: имя типа, список полей с getter/setter, методы, группы типов. Источник данных - не компилятор (C++ не имеет рефлексии в языке), а **текст заголовков**: Python-генератор `IkigaiHeaderTool.py` находит в `.h` аннотации `IKI_CLASS`/`IKI_PROPERTY`, привязывает их к объявлениям в синтаксическом дереве C++ (tree-sitter, `header_parser.py`) и порождает `*.generated.h/.cpp` в каталоге сборки. Часть регистраций делает вручную сам шаблон `ComponentCatalog::enroll<T>`.

Рантайм-реестр (`ReflectionManager`, `Any`, `Metadata`, legacy `MemberInfo`) вынесен из `utilsModule` в отдельный модуль `src/engine/reflectionModule/` (файлы `reflection.h` и `reflection_macros.h`); пространство имён по-прежнему `IKIGAI::UTILS`.

Что **не** входит: сериализация в JSON (это [E3.2](serialization.md), хотя генератор участвует и в ней), сами компоненты и ECS ([E2.3](../core/objects-components.md)), редакторский инспектор (E7.5).

!!! abstract "Теория"
    Рефлексия через внешний кодогенератор - классический приём для C++ до P2996 (static reflection). Образцы: Unreal Header Tool (макросы `UCLASS`/`UPROPERTY`, парсер читает заголовки), Qt `moc` (макрос `Q_OBJECT`, метаобъекты в отдельном `.cpp`). IkigaiEngine повторяет схему Unreal: макросы пусты для компилятора и нужны только парсеру. Подробнее о компромиссах - в [уроке курса](../../course/c1-architecture/reflection-codegen.md); о перспективной стандартной рефлексии см. P2996 "Reflection for C++26" (Childers, Dimov, Katz, Revzin, Sutton, Vali, Vandevoorde).

## 2. Место в архитектуре

```mermaid
flowchart LR
    H["заголовок компонента<br/>IKI_CLASS / IKI_PROPERTY"] --> T["IkigaiHeaderTool.py<br/>header_parser (tree-sitter) + reflection_render<br/>(add_custom_command, Codegen.cmake)"]
    T --> GH["build/generated/*.generated.h<br/>ikigai_serde (ADL)"]
    T --> GC["build/generated/*.generated.cpp<br/>ReflectionReg&lt;T&gt;::Register"]
    T --> GR["reflectionRegistry.generated.cpp<br/>RegisterGeneratedReflection"]
    GR -->|"Core::Core, call_once"| RM["ReflectionManager<br/>(Meyers singleton)"]
    GC --> GR
    CAT["ComponentCatalog::enroll&lt;T&gt;"] -->|"registerType, ClassName,<br/>AddComponent, Configuration"| RM
    GH -->|"serde::serde_struct"| SER["serdepp<br/>(E3.2)"]
    RM --> ED["редактор: инспектор,<br/>Add/Remove Component"]
    RM --> REF["ComponentReference:<br/>привязка свойств"]
```

Две независимые ветки заполняют один и тот же `ReflectionManager`:

1. **Сгенерированная** - структуры `ReflectionReg<T>` со статическим `Register()` в `generated/*.generated.cpp`. Раньше их вызывал статический инициализатор в каждом файле; теперь регистрацию запускает **явный вызов** `UTILS::RegisterGeneratedReflection()` в конструкторе `Core` (`src/engine/coreModule/core/core.cpp:L138`), защищённый `std::call_once` в сгенерированном реестре (шаблон - `utils/build/reflection_render.py:L131-L144`).
2. **Шаблонная** - `ComponentCatalog::enroll<T>` из `cpp`-файла каждого компонента (вызовов `enroll<` в `.cpp` под `src` - 77 в 76 строках, статический инициализатор `kRegisterComponents`).

## 3. Основные типы

| Тип / файл | Файл:строки | Роль |
|---|---|---|
| Макросы `IKI_CLASS/IKI_PROPERTY/IKI_FUNCTION/IKI_ENUM` | `src/engine/reflectionModule/reflection_macros.h:L12-L15` | Раскрываются в ничто; читаются только парсером |
| `IKI_GENERATED_BODY(Class)` | `src/engine/reflectionModule/reflection_macros.h:L17-L21` | `friend ReflectionReg<Class>` + статический `serde`, делегирующий в ADL-функцию `ikigai_serde` |
| `RegisterGeneratedReflection()` | `src/engine/reflectionModule/reflection_macros.h:L7-L9` | Точка входа сгенерированной регистрации; реализация генерируется в `reflectionRegistry.generated.cpp` |
| `IkigaiHeaderTool.py` | `utils/build/IkigaiHeaderTool.py:L1-L100` | Драйвер: обход `src`, план выходных файлов, запись «только если изменилось», чистка осиротевших |
| `header_parser.py` | `utils/build/header_parser.py:L1-L212` | Маскирование макросов, разбор tree-sitter, привязка аннотаций к объявлениям |
| `reflection_annotations.py` | `utils/build/reflection_annotations.py:L1-L186` | Лексер, разбор аргументов `IKI_*(...)`, вывод C++-типа значений метаданных |
| `reflection_model.py` | `utils/build/reflection_model.py:L1-L60` | Модель: `Header`, `ReflectedClass`, `Property`, `Method`, `ReflectedEnum` |
| `reflection_render.py` | `utils/build/reflection_render.py:L1-L144` | Вывод `.generated.h/.cpp` и реестра |
| `fnv1a_traits`, `string_hash` | `src/engine/reflectionModule/reflection.h:L21-L63` | constexpr FNV-1a, 32 или 64 бита по `sizeof(size_t)` |
| `Any` | `src/engine/reflectionModule/reflection.h:L69-L173` | Собственный type-erased контейнер с `clone()` |
| `Metadata` | `src/engine/reflectionModule/reflection.h:L182-L234` | `unordered_map<hash(ключ), Any>` |
| `FieldInfo` / `MethodInfo` / `ConstructorInfo` / `EnumInfo` | `src/engine/reflectionModule/reflection.h:L240-L292` | Описания членов |
| `TypeInfo` | `src/engine/reflectionModule/reflection.h:L294-L302` | Имя, id, поля, методы, конструкторы |
| `ReflectionManager` | `src/engine/reflectionModule/reflection.h:L356-L755` | Реестр типов, групп, enum, глобальных членов |
| `MetaParam`, `MetaInfo`, `WidgetType`, `Meta_t` | `src/engine/reflectionModule/reflection.h:L760-L793` | Словарь метаданных legacy-API |
| `MemberInfo`, `MakeMemberInfo` | `src/engine/reflectionModule/reflection.h:L795-L900` | Legacy-API: типизированный указатель на член |
| `ComponentCatalog::enroll<T>` | `src/engine/coreModule/ecs/componentCatalog.h:L88-L149` | Вторая регистрация, уже без Python |
| `NAMEOF_TYPE` | `3rd/nameof/include/nameof.hpp:L1540` | Имя типа как `constexpr` строка (сторонняя библиотека) |

## 4. Потоки данных и последовательности вызовов

### 4.1 Генератор: от заголовка к `.generated.*`

Генератор переписан (коммит `1ec2e166`): прежний лексер с ручным разбором объявлений заменён **разбором синтаксического дерева C++ через tree-sitter**, а один большой скрипт разделён на пять модулей в `utils/build/`:

| Модуль | Что делает |
|---|---|
| `IkigaiHeaderTool.py` (100 строк) | CLI, обход `src`, план выходных файлов, запись, чистка |
| `header_parser.py` | маскирует макросы, строит дерево tree-sitter, привязывает аннотации к узлам дерева |
| `reflection_annotations.py` | лексер и разбор аргументов `IKI_*(...)`, вывод C++-типа значения метаданных |
| `reflection_model.py` | dataclass-модель: `Header`, `ReflectedClass`, `Property`, `Method`, `ReflectedEnum` |
| `reflection_render.py` | превращает модель в текст `.generated.h/.cpp` и реестра |

Зависимости парсера - `tree-sitter>=0.26.1` и `tree-sitter-cpp>=0.23.4` (`pyproject.toml:L9-L10`); интерпретатор берётся из проектного `.venv`, если он есть (`cmake/Python.cmake:L5-L14`), а `uv.lock` входит в зависимости custom command (`cmake/Codegen.cmake:L14-L19`, `:L52`). Скрипт вызывается как `IkigaiHeaderTool.py <src_dir> <output_dir> [--list-outputs]` (`utils/build/IkigaiHeaderTool.py:L75-L79`). Вызов **один на дерево сборки** и живёт не в `PRE_BUILD` каждой платформы, а в `cmake/Codegen.cmake`: функция `ikigai_add_reflection` (`cmake/Codegen.cmake:L7-L56`) на этапе конфигурации запускает скрипт с `--list-outputs`, чтобы получить манифест выходных файлов (`:L31-L34`), и создаёт `add_custom_command(OUTPUT ...)` с `DEPENDS` на все заголовки модулей и на все пять файлов генератора (`:L49-L53`). Выходной каталог - `${CMAKE_BINARY_DIR}/generated` (`cmake/Codegen.cmake:L12`). `ikigai_configure_reflection(target)` (`cmake/Codegen.cmake:L58-L65`) добавляет сгенерированные `.cpp` в цель и `${CMAKE_BINARY_DIR}` в include-пути; её вызывают `cmake/windows/CMakeLists.txt:L216`, `cmake/linux/CMakeLists.txt:L181`, `cmake/mac/CMakeLists.txt:L206`, `cmake/ios/CMakeLists.txt:L227`, `cmake/web/CMakeLists.txt:L162`, `cmake/IkigaiEngineAndroid.cmake:L165`, `cmake/IkigaiEngineQuest.cmake:L159`. `cmake/PhysicsReflection.cmake:L4-L10` оставлен как совместимая обёртка над той же целью.

```mermaid
sequenceDiagram
    autonumber
    participant CM as CMake (custom command)
    participant D as discover / output_plan
    participant P as header_parser.parse
    participant TS as tree-sitter (C++)
    participant R as reflection_render
    participant FS as build/generated
    CM->>D: python IkigaiHeaderTool.py src build/generated
    D->>D: os.walk(src), *.h и *.hpp (каталог generated пропускается)
    loop каждый заголовок
        D->>P: parse(текст, путь)
        P->>P: lex + поиск IKI_*, разбор аргументов
        P->>P: заменить макросы пробелами (длина и \n сохранены)
        P->>TS: Parser(CPP).parse(очищенный текст)
        TS-->>P: дерево
        P->>P: аннотация -> узел дерева, Header(classes, enums)
    end
    D->>D: output_plan: уникальность basename
    D->>R: render_serde_header / render_registration_source / render_registry
    R->>FS: записать файл, только если текст изменился
    D->>FS: удалить осиротевшие .generated.* с маркером AUTO GENERATED
```

Шаги:

1. **Обход.** `discover` (`utils/build/IkigaiHeaderTool.py:L18-L30`) обходит `src` через `os.walk` в отсортированном порядке, пропуская каталоги с именем `generated` (`:L23`), и парсит каждый `.h`/`.hpp`; в список попадают только заголовки, где найден хотя бы один `IKI_CLASS` или `IKI_ENUM`. Порядок обхода задаёт и порядок вызовов регистрации (`:L34`).
2. **Ранний выход и маскирование.** `parse` (`utils/build/header_parser.py:L200-L212`) сразу возвращает пустую модель, если в тексте нет ни одной из строк `IKI_CLASS`/`IKI_PROPERTY`/`IKI_FUNCTION`/`IKI_ENUM` (`:L202-L203`). Иначе `annotated_source` (`:L27-L59`) лексером (`utils/build/reflection_annotations.py:L14-L74`) находит эти макросы, парным сопоставлением скобок (`matching`, `:L77-L89`) определяет конец вызова, разбирает аргументы в словарь опций и запоминает `Annotation(kind, options, offset, following, line)` с байтовыми смещениями макроса и *следующего за ним токена* (`header_parser.py:L18-L24`, `:L41-L51`). После этого текст макроса (и `IKI_GENERATED_BODY(...)`, и экспортный макрос `*_API` сразу после `class`/`struct`/`enum`, `:L39-L40`) заменяется пробелами: байты `\n`/`\r` остаются, поэтому длина текста и смещения не меняются (`:L57-L58`). Причина, судя по докстрингу и коду, в том, что tree-sitter - синтаксический разбор *без препроцессора*: незнакомый вызов-макрос перед объявлением поля иначе сломал бы дерево. Лексер при этом пропускает строки препроцессора (`reflection_annotations.py:L33-L43`), поэтому обе ветви `#if/#else` остаются видимыми (`utils/README.md:L158`), а tree-sitter сам разбирает их как `preproc_*`-узлы.
3. **Разбор.** `Parser(CPP).parse(data)` (`utils/build/header_parser.py:L205`; грамматика - `tree_sitter_cpp`, `:L12`) строит дерево по очищенному тексту.
4. **Классы и enum.** `read_annotation` (`:L164-L181`) для `IKI_CLASS`/`IKI_ENUM` находит узел `class_specifier`/`struct_specifier`/`enum_specifier`, который *начинается ровно с токена после макроса* (`declaration_at`, `:L79-L84`; иначе `ValueError("expected an annotated C++ declaration")`), требует тело (`:L170-L171`), берёт пространство имён из объемлющих `namespace_definition` и полное имя вложенного класса из цепочки объемлющих классов (`enclosing_names`, `:L87-L88`, `:L172-L173`). Вложенный `IKI_CLASS` получает собственную запись; `Name=` обязан совпадать с вложенным C++-именем (`CameraComponent::Descriptor`), иначе ошибка (`:L135-L137`). Значения по умолчанию: `TypeName` = `"class <NS::T>"`, `ClassName` = `"<T>"`, `Groups` - одно имя или список в `[...]` (`:L138-L151`).
5. **Члены.** Для `IKI_PROPERTY`/`IKI_FUNCTION` ищется объемлющий `field_declaration_list` (узлы `preproc_*` пропускаются, `:L184-L186`), чей родитель уже зарегистрирован как отражаемый класс; иначе `ValueError("member annotation outside a reflected class body")` (`:L187-L188`). Свойство с `Name=`/`Type=` берёт тип и имя из аннотации и **не требует объявления** (`:L190-L192`; указывать нужно оба, `:L117-L122`). Иначе (`:L193-L197`) берётся объявление, начинающееся на следующем токене (`field_declaration`, `function_definition` или `declaration`); `field_declaration` (`:L103-L114`) принимает ровно один декларатор без ошибок разбора, снимает `pointer_declarator`/`reference_declarator` и требует `field_identifier`, а тип собирает из листьев дерева до идентификатора, отбрасывая комментарии, атрибуты, `static`/`constexpr` (`type_tokens`, `:L91-L100`); `static` определяется по `storage_class_specifier` (`:L113`). Нераспознанное объявление - ошибка «use explicit Name and Type» вместо тихого неверного результата. Для `IKI_FUNCTION` имя берётся из `function_declarator` (`:L154-L161`). `SEREALIZE(...)` выделяется из опций отдельным словарём, `Getter`/`Setter` - строками, остальное - метаданными (`:L117-L132`).
6. **Вывод типов метаданных.** `cpp_value` (`utils/build/reflection_annotations.py:L126-L152`) превращает текст значения в C++: для ключа `EditWidget` - `IKIGAI::UTILS::WidgetType::<значение>` (`:L129-L130`), `true/false` - `bool`, строка в кавычках - `std::string`, `[a, b]` - `std::vector<...>`, `[a | b]` - `std::set<...>` (`sequence_value`, `:L155-L167`), `{k: v}` - `std::map<...>` (`map_value`, `:L170-L182`), голый идентификатор - `std::string("идентификатор")`, число - `int`/`float`, прочее - `decltype(...)`. Пустая последовательность или map - ошибка (`:L162-L163`, `:L171-L172`).
7. **План выходных файлов и запись.** `output_plan` (`utils/build/IkigaiHeaderTool.py:L33-L44`) строит словарь «имя файла -> заголовок»: реестр `reflectionRegistry.generated.cpp` (`:L15`) плюс пара `<basename заголовка>.generated.h/.cpp` на каждый заголовок. `main` рендерит содержимое (`:L86-L93`) и вызывает `write_outputs` (`:L59-L71`); `write_if_changed` пишет через временный файл и `replace` и **только если текст отличается** (`:L47-L56`), чтобы не трогать времена модификации. Ошибки `ValueError`/`OSError` печатаются и дают код выхода 1 (`:L95-L96`); ошибки разбора содержат `путь:строка: ИМЯ_МАКРОСА: сообщение` (`header_parser.py:L207-L211`).
8. **Чистка.** Затем `write_outputs` удаляет в выходном каталоге файлы `*.generated.h/.cpp`, которых нет в плане, но только если первая строка (после возможной `#if USE_...`) равна `// AUTO GENERATED FILE. DO NOT MODIFY.` (`utils/build/IkigaiHeaderTool.py:L63-L71`; маркер - `utils/build/reflection_render.py:L3`).

!!! info "Вывод"
    Выходное имя - basename заголовка, поэтому два рефлексируемых заголовка с одинаковым именем перезаписали бы друг друга. Это проверяется в `output_plan`: бросается `ValueError("<путь> and <путь> both produce <имя>")` (`utils/build/IkigaiHeaderTool.py:L38-L42`). Прежний текст ошибки (`Reflected headers must have unique basenames`) заменён.

!!! abstract "Теория"
    Почему «маскируем и разбираем дерево», а не «регулярками по тексту». Макросы `IKI_*` пусты для компилятора, но tree-sitter не запускает препроцессор и не знает, что пустой макрос - это ничто. Приём: заменить макрос пробелами того же размера, а *позиции* аннотаций запомнить отдельно; затем «аннотация» превращается в вопрос к дереву: «какой узел начинается ровно на этом смещении?». Так тип поля, `static` и вложенность классов определяет настоящая грамматика, а не эвристика по скобкам. Цена - зависимость от Python-пакетов `tree-sitter`/`tree-sitter-cpp` на хосте сборки (в том числе при кросс-компиляции под Android/Web, `cmake/Python.cmake:L3`) и то, что язык аннотаций остаётся ограниченным: условные ветки видны обе, значения опций - не C++-выражения, а текст, который `cpp_value` угадывает по виду.

### 4.2 Что порождает генератор

Для каждого `IKI_CLASS` создаются два артефакта (рендер - `utils/build/reflection_render.py`).

**`.generated.h`** (`render_serde_header`, `utils/build/reflection_render.py:L40-L52`) - подключает `reflectionModule/reflection.h` и сам исходный заголовок (путь относительно `src`, без префикса `engine/`, `:L49-L50`), затем для каждого класса шаблонную функцию `ikigai_serde` в пространстве имён класса (`render_serde`, `:L20-L37`). Она вызывает `serde::serde_struct(context, value)` и добавляет `.field(&T::x, "имя"[, default_{...}])` **только** для свойств с тегом `SEREALIZE(...)` (опечатка сохранена в словаре макросов; `:L22-L28`, `header_parser.py:L126-L129`). Если таких свойств нет, функция всё равно создаётся с пустой цепочкой (`:L29-L34`) - это нужно, чтобы `IKI_GENERATED_BODY` всегда находил ADL-функцию (`src/engine/reflectionModule/reflection_macros.h:L17-L21`).

**`.generated.cpp`** (`render_registration_source`, `utils/build/reflection_render.py:L94-L128`) - специализация `template<> struct ReflectionReg<T>` со **статическим методом `Register()`** (`:L98-L105`), тело которого собирает `class_registration` (`:L71-L91`):

- `registerType<T>()` (`:L74`);
- статические поля `TypeName` и `ClassName` (`:L75-L76`);
- `addTypeToGroup<T>("<группа>")` для каждого элемента `Groups=[...]` (`:L77-L78`);
- для группы `Component` - статические методы `AddComponent` и `RemoveComponent`, которые вызывают `obj->addComponent<T>()` / `obj->removeComponent<T>()` (`:L79-L85`);
- остальные аргументы `IKI_CLASS` - статические поля с выведенным типом (`:L86-L87`);
- по одному `registerField` / `registerStaticField` на каждое свойство (`register_property`, `:L60-L68`); при `Getter=`/`Setter=` создаются лямбды, иначе берётся `&T::member`;
- `registerMethod` на каждую `IKI_FUNCTION` (`:L90-L91`).

Для каждого файла генерируется функция `RegisterReflection_<basename>()`, вызывающая `Register()` всех его классов и enum (`:L126-L127`). Enum идут через структуру `ReflectionReg_Enum_<имя>` и `registerEnum` (`:L108-L118`). Затем `reflectionRegistry.generated.cpp` объявляет все такие функции и собирает их в `UTILS::RegisterGeneratedReflection()` под `std::call_once` (`render_registry`, `utils/build/reflection_render.py:L131-L144`). Объявление функции - `src/engine/reflectionModule/reflection_macros.h:L8`, единственный вызов - в конструкторе `Core` (`src/engine/coreModule/core/core.cpp:L138`). Статического экземпляра `_is_registered_<T>` и зависимости от порядка инициализации статиков больше нет: порядок и момент регистрации задаёт этот вызов. `ReflectionManager::Instance()` остаётся Meyers-singleton (`src/engine/reflectionModule/reflection.h:L366-L369`), что нужно и для статических инициализаторов `ComponentCatalog::enroll`.

Для нескольких заголовков с условной компиляцией `.generated.cpp` и строки реестра оборачиваются в `#if USE_LUA` / `USE_IKIGAI_SCRIPT` / `USE_PHYSICS_2D` / `USE_PHYSICS_3D` по жёстко заданной таблице basename (`FEATURES` и `guarded`, `utils/build/reflection_render.py:L4-L17`, применение - `:L128`, `:L133-L134`). Сам `.generated.h` не оборачивается.

!!! info "Вывод"
    Ветка `COMBO` в инспекторе хранит конкретный тип в `Any`. Она перечисляет варианты `ProjectionMode` и `SoundStatus` через `magic_enum`. Для другого типа виджет показывает `Unsupported enum`. Одна регистрация `IKI_ENUM` здесь не добавит новый список (`src/engine/editorModule/componentInspectorWindow.cpp:L726-L750`).

!!! info "Вывод"
    Каталог `src/engine/generated` по-прежнему перечислен в `.gitignore` (строка 41) и не версионируется, но реальный вывод генератора лежит в `${CMAKE_BINARY_DIR}/generated` (`cmake/Codegen.cmake:L12`). Каталог `generated` внутри `src` на диске - остаток старых сборок; сам генератор его пропускает при обходе (`utils/build/IkigaiHeaderTool.py:L23`). Текущий прогон `--list-outputs` по `src` даёт 51 имя: 25 рефлексируемых заголовков, по два файла на каждый, и реестр.

### 4.3 Рантайм-реестр `ReflectionManager`

**TypeId.** `GetTypeId<T>() = string_hash(NAMEOF_TYPE(T))` (`src/engine/reflectionModule/reflection.h:L398-L400`), т.е. 32- или 64-битный FNV-1a от имени типа. FNV-1a - простой побайтовый хеш: `h = (h XOR byte) * prime`, где `offset` и `prime` зависят от разрядности (`src/engine/reflectionModule/reflection.h:L23-L33`, `:L35-L43`).

!!! abstract "Теория"
    Fowler-Noll-Vo hash (FNV-1a) описан на сайте авторов (isthe.com/chongo/tech/comp/fnv). Это не криптографический хеш: коллизии возможны, и в этой реализации разные типы с одним хешем молча объединились бы в одну запись `mTypes` (проверки в `registerType` нет, `src/engine/reflectionModule/reflection.h:L405-L407`).

**Откуда берётся `NAMEOF_TYPE`.** Макрос определён в стороннем `3rd/nameof/include/nameof.hpp:L1540` как `::nameof::nameof_type<__VA_ARGS__>()`; реализация `nameof_type` - `3rd/nameof/include/nameof.hpp:L1435-L1440`, с `static_assert`, что компилятор поддерживается. После выделения модуля `reflection.h` подключает заголовок явно (`src/engine/reflectionModule/reflection.h:L6`), а не через цепочку `math.h` -> serdepp, как было раньше. Каталог `3rd/nameof/include` добавлен в include-пути, например в `cmake/windows/CMakeLists.txt:L265`.

!!! info "Вывод"
    Строка, из которой считается TypeId, формируется библиотекой `nameof` из текста компилятора (`__PRETTY_FUNCTION__`/`__FUNCSIG__`), поэтому формат имени (например, наличие `class `) может зависеть от компилятора. Генератор жёстко пишет `"class IKIGAI::ECS::TransformComponent"` только в *статическое поле* `TypeName` (`utils/build/header_parser.py:L148`, `utils/build/reflection_render.py:L75`), а не в TypeId. Стабильность TypeId между компиляторами в коде не проверяется и не используется для сохранения на диск.

**Алиасы.** `registerType` (`src/engine/reflectionModule/reflection.h:L402-L425`) создаёт запись `mTypes[id]`, после чего добавляет два алиаса: хеш `typeid(CLASS).name()` и хеш короткого имени после последнего `::`. `getType(id)` при промахе идёт в `mTypeAliases` (`:L437-L447`). Именно поэтому работает `getType("CameraComponent")` для типа `IKIGAI::ECS::CameraComponent`.

**Хранилище.** `unordered_map<TypeId, TypeInfo>`; `TypeInfo` держит `unordered_map<FieldName, FieldInfo>` и `unordered_map<MethodName, MethodInfo>` (`:L294-L302`). Группы - `unordered_map<string, vector<TypeInfo*>>` (`:L360`); указатели на элементы `unordered_map` остаются валидными при rehash.

**Поля.** `FieldInfo` (`:L240-L262`) хранит `typeId`, `Metadata`, флаги `isStatic/isConst` и два `std::function`: `getter(void*) -> Any` и `setter(void*, Any)`. Три перегрузки `registerField`: указатель на член (`:L477-L496`), пара методов `T (C::*)() const` / `void (C::*)(T)` (`:L499-L519`), лямбды (`:L522-L545`). Статические аналоги - `:L550-L615`. `registerProperty` (`:L618-L631`) создаёт «глобальное» свойство с собственным хранилищем `mInternalProperties`.

**Методы.** `MethodInfo::invoke(void*, vector<Any>)` (`:L264-L275`). Вызов члена разворачивается шаблоном `DETAILS::invoke_member` (`:L323-L336`): проверяет число аргументов (иначе `runtime_error`) и приводит каждый `Any` через `any_cast<ArgType>`.

**Any.** Собственный аналог `std::any` (`:L69-L135`). Внутри `unique_ptr<Base>` и шаблонный `Model<T>`. Копирование делается через виртуальный `clone()`; для move-only типа `clone` бросает `runtime_error` (`:L120-L127`), то есть ошибка выявляется во время выполнения, а не компиляции. `any_cast` проверяет `typeid` на точное равенство: форма с указателем возвращает `nullptr` (`:L137-L149`), формы со значением бросают `std::bad_cast` (`:L151-L173`). Неявных преобразований нет: запись `Any(int)` в поле `float` завершится `bad_cast` в сеттере.

**Metadata.** Ключи хешируются тем же FNV-1a (`:L189-L193`, `:L202-L204`), значения - `Any`. `get<T>(key, default)` возвращает значение по умолчанию и при отсутствии ключа, и при несовпадении типа (`:L210-L217`).

!!! info "Вывод"
    `ComponentNames()` читает `ClassName` членов группы `Component`, исключает `TransformComponent`, сортирует имена и удаляет повторы. `drawAddComponent` сохраняет список в локальной `static const` и ищет запись каталога по имени (`src/engine/editorModule/componentInspectorWindow.cpp:L77-L90`, `src/engine/editorModule/componentInspectorWindow.cpp:L208-L224`). Даже при нескольких регистрациях одного имени в списке будет одна строка. Тип, зарегистрированный после первого открытия списка, автоматически в него не попадёт.

### 4.4 Связь с `ComponentCatalog`

`ComponentCatalog::enroll<T>` (`src/engine/coreModule/ecs/componentCatalog.h:L88-L149`) - вторая, вручную поддерживаемая ветка. Она:

- собирает `Record` (`src/engine/coreModule/ecs/componentCatalog.h:L38-L58`) с именем, устойчивым ключом дискриминатора `typeKey = name + "Type"` и лямбдами `read` (разбор JSON в `T::Descriptor`, `:L100-L111`), `apply` (`addComponent` по дескриптору, `:L112`), `write` (сериализация дескриптора и запись имени компонента в дискриминатор, `:L113-L117`), `create`, `remove`, `resolve` (`:L118-L123`);
- регистрирует тип в `ReflectionManager`: `registerType`, `addTypeToGroup("Component")`, статическое поле `ClassName` (значение - `GetComponentName<T>()`), статические методы `AddComponent`/`RemoveComponent` (`:L125-L130`);
- добавляет метод `Configuration`, возвращающий дескриптор как JSON через `UTILS::ToJson` (`:L131-L142`);
- привязывает временную шкалу анимации через `ANIMATION::detail::bindTimelineFromMembers<T>` (`:L143-L146`). Прежний вызов `BindComponentEditor<T>` из шаблона убран.

Для четырёх типов (`SurfaceComponent`, `FoliageComponent`, `ChunkModelRenderer`, `VirtualMeshRenderer`) `read` использует строгий `readDescriptor`, для остальных - обычный `serde::deserialize` (`:L104-L110`; различие описано в [E3.2](serialization.md)). Каталог требует непустые `GetComponentName` и `GetType`, иначе `logic_error` (`:L96-L98`), и отклоняет дубликаты имени, `typeKey` и `typeName` (`src/engine/coreModule/ecs/componentCatalog.cpp:L14`).

Распределение ролей:

| Задача | Кто решает | Источник |
|---|---|---|
| Отбор для добавления | `ClassName` из группы `Component`, без дубликатов | `src/engine/editorModule/componentInspectorWindow.cpp:L77-L90` |
| Поиск записи в `drawAddComponent` | `ComponentCatalog::findByName` | `src/engine/editorModule/componentInspectorWindow.cpp:L208-L224` |
| Создание из JSON сцены | каталог (`read`, `apply`) | `src/engine/coreModule/ecs/componentCatalog.h:L100-L112` |
| Инспектор полей (`FieldInfo` + `EditWidget`) | рефлексия | `src/engine/editorModule/componentInspectorWindow.cpp:L546-L560` |
| Привязка свойства `ComponentReference` | сначала явный `PropertyRegistry` (например `CharacterMotorComponent`), затем рефлексия-fallback (только float, int, bool, Vector3f; без сеттера) | `src/engine/coreModule/ecs/componentReference.cpp:L36-L81`, `src/engine/coreModule/ecs/systems/characterSystem.cpp:L214` |

!!! info "Вывод"
    Рефлексия в IkigaiEngine - это не единый механизм, а два наложенных. Каталог владеет *жизненным циклом и JSON* компонента, рефлексия - *интроспекцией полей для UI и привязок*. Для нового компонента нужны оба шага: `IKI_CLASS`+`IKI_GENERATED_BODY` в заголовке и `ComponentCatalog::enroll<T>` в `.cpp`.

### 4.5 Legacy API: `MemberInfo` и `Meta_t`

Параллельно с `FieldInfo` живёт старый типизированный интерфейс: `MemberInfo<Class, T>` хранит указатель на член или пару методов или лямбды (`src/engine/reflectionModule/reflection.h:L795-L857`), фабрики `MakeMemberInfo` / `MakeMemberInfoLambda` (`:L859-L900`). Метаданные - `std::map<MetaParam, variant<bool,int,float,string,MetaInfo,WidgetType,Vector2f>>` (`:L793`) с ключами `FLAGS, EDIT_RANGE, EDIT_STEP, EDIT_WIDGET, FILE_EXTENSION` (`:L760-L766`).

Компонент отдаёт набор через статический `GetMembers()`, возвращающий `std::tuple` из `MakeMemberInfo` (например в `transform.h` сразу после `IKI_PROPERTY`, `src/engine/coreModule/ecs/components/transform.h:L222`). Потребитель - привязка треков анимации: `bindTimelineFromMembers<T>` вызывает `T::GetMembers()` (`src/engine/coreModule/ecs/animationTimelineBind.h:L83-L93`).

!!! info "Вывод"
    У одного свойства `LocalPosition` получается три описания: `IKI_PROPERTY` (для генератора), `MakeMemberInfo` в `GetMembers` (для таймлайна) и дескриптор для JSON. Они синхронизируются вручную; автоматической проверки согласованности в коде не найдено.

## 5. Жизненный цикл ключевых объектов

- **`ReflectionManager`**: создаётся лениво при первом `Instance()` (при первом вызове из статических инициализаторов `kRegisterComponents` либо из `RegisterGeneratedReflection()` в `Core::Core`), живёт до конца процесса. Данные никогда не удаляются, кроме `removeProperty`.
- **`TypeInfo`/`FieldInfo`**: заполняются один раз при старте. Повторная регистрация того же поля перезаписывает запись (`info->mFields[fieldName] = ...`, например `src/engine/reflectionModule/reflection.h:L495`).
- **`ReflectionReg<T>`**: пустая структура-«триггер» с единственным статическим `Register()`; экземпляров нет, вызовы идут из сгенерированных `RegisterReflection_<файл>()` один раз за процесс.
- **`Any`**: владеет значением в куче (`make_unique<Model<T>>`), поэтому каждый `getter` возвращает копию (для `Vector3f` это аллокация на каждое чтение).

## 6. Практические примеры

### 6.1 Трассировка: `TransformComponent` против `CameraComponent::Descriptor`

**Transform** - рефлексия через аксессоры, сериализация вручную.

Заголовок (`src/engine/coreModule/ecs/components/transform.h:L106-L108`):

```cpp
IKI_CLASS(Groups = [Component])
class TransformComponent : public ComponentBase {
	IKI_GENERATED_BODY(TransformComponent)
public:
```

Свойства описаны через `Name/Type/Getter/Setter` (`src/engine/coreModule/ecs/components/transform.h:L215-L220`), атрибута `SEREALIZE` у них нет:

```cpp
IKI_PROPERTY(Name = LocalPosition, Type = MATH::Vector3f, Getter = getLocalPosition_, Setter = setLocalPosition_,
	Flags = [USE_IN_EDITOR_COMPONENT_INSPECTOR], EditRange = MATH::Vector2f { 0.0f, 10000.0f }, EditStep = 0.1f, EditWidget = DRAG_FLOAT_3)
```

Результат в `build/generated/transform.generated.h` (пустая `ikigai_serde`) и `build/generated/transform.generated.cpp` (результат прогона генератора по текущему заголовку; в репозитории не хранится) - `registerType`, `TypeName`, `ClassName`, группа `Component`, `AddComponent`/`RemoveComponent` и три `registerField<TransformComponent, MATH::Vector3f>` с лямбдами и `Metadata{ Flags, EditRange, EditStep, EditWidget }`. Значение `LocalRotation` читается через `getLocalRotationDeg` (в градусах) - см. вызов `getLocalRotationDeg` в сгенерированном `transform.generated.cpp`.

Реальная JSON-сериализация идёт через вложенный рукописный `Descriptor::serde` (`src/engine/coreModule/ecs/components/transform.h:L110-L125`) с ключами `TransformComponentType`, `LocalPosition`, `LocalScale`, `LocalRotation`. В сцене это выглядит так (`assets/engine/scenes/lighting-demo.json:L7-L22`; `assets/` теперь версионируется):

```json
{
  "TransformComponentType": "class IKIGAI::ECS::TransformComponent",
  "LocalPosition": { "X": 0, "Y": 6, "Z": -8 },
  "LocalRotation": { "X": 30, "Y": 0, "Z": 0 },
  "LocalScale":    { "X": 1, "Y": 1, "Z": 1 }
}
```

Рантайм-чтение: `ReflectionManager::Instance().getType("TransformComponent")->mFields.at("LocalPosition").get<Vector3f>(&component)` возвращает копию вектора из `Any`; редактор выбирает виджет по `metadata.get<WidgetType>("EditWidget")`.

**Camera** - обратный случай: сериализацию ведёт генератор. Вложенный `Descriptor` помечен собственным `IKI_CLASS(Name = CameraComponent::Descriptor)`, а поля - `IKI_PROPERTY(SEREALIZE(name = "Fov"))` (`src/engine/coreModule/ecs/components/cameraComponent.h:L19-L44`). Благодаря рекурсивному разбору вложенных классов (раздел 4.1, шаг 3) эти поля не попадают в свойства внешнего `CameraComponent`.

Генератор выпускает в сгенерированном `build/generated/cameraComponent.generated.h` (по текущему заголовку):

```cpp
template<class Context>
constexpr auto ikigai_serde(Context& context, CameraComponent::Descriptor& value) {
    using namespace serde::attribute;
    serde::serde_struct(context, value)
        .field(&CameraComponent::Descriptor::Type, "CameraComponentType")
        .field(&CameraComponent::Descriptor::Fov, "Fov")
        // ... Size, Near, Far, GeometryCulling, GeometryBVHCulling, LightCulling
        .field(&CameraComponent::Descriptor::Mode, "Mode");
}
```

и в `build/generated/cameraComponent.generated.cpp` - `ReflectionReg<CameraComponent::Descriptor>`, регистрирующую те же поля с пустыми `Metadata{ }` (`registerField<..., float>("Fov", &Descriptor::Fov, ...)`). Связующее звено - `IKI_GENERATED_BODY(CameraComponent::Descriptor)` в теле структуры (`src/engine/coreModule/ecs/components/cameraComponent.h:L25`): статический `serde` переадресует в `ikigai_serde` через ADL.

| Аспект | `TransformComponent` | `CameraComponent::Descriptor` |
|---|---|---|
| Кто пишет `serde` | вручную (`Descriptor::serde`) | генератор (`ikigai_serde`) |
| Поля в `ReflectionManager` | аксессоры компонента с метаданными UI | члены `Descriptor` без метаданных; для самого компонента - отдельные свойства (`Fov`, `Far`, ...) |
| `SEREALIZE` | нет | на каждом поле |
| Зачем рефлексия | инспектор | «побочный» эффект; JSON идёт через serdepp |

!!! info "Вывод"
    Генератор умеет заменить рукописные `serde`-цепочки, но на `TransformComponent` это не использовано: оба подхода сосуществуют. Для обучения полезно сравнить: рукописный код читаем и отлаживаем, зато требует правки в двух местах при добавлении поля; генерируемый - один источник правды на поле, цена - сложный Python-генератор с зависимостью от tree-sitter.

### 6.2 `src/ReflectionDemo.h` - ручная регистрация без генератора

`src/ReflectionDemo.h:L43-L187` - самодостаточная демонстрация API (запуск `ReflectionDemo::run()`). Что показывает:

```cpp
// src/ReflectionDemo.h:L54-L67
manager.registerType<InnerStruct>();
manager.registerField<InnerStruct>("innerVal", &InnerStruct::innerVal);
manager.registerType<TestReflectable>();
manager.registerField<TestReflectable>("simpleField", &TestReflectable::simpleField);
manager.registerField<TestReflectable>("nested", &TestReflectable::nested);
manager.registerField<TestReflectable>("floatProp", &TestReflectable::getFloat, &TestReflectable::setFloat);
```

- поле через указатель на член (`:L61`), вложенная структура как значение (`:L62`, чтение копии - `:L112`), пара get/set-методов (`:L65-L67`), виртуальное поле через лямбды (`:L70-L75`, строковое представление `int`);
- статическое поле (`:L78`) и статический метод (`:L85`), доступ с `instance == nullptr` (`:L135-L136`);
- глобальная переменная и функция (`:L88-L89`, `:L141-L154`);
- «автохранимое» свойство `registerProperty` + `property<int>("AutoProp")` (`:L159-L172`) и исключение после `removeProperty` (`:L175-L183`).

В файле закомментирован вызов `registerStaticField` с парой статических функций (`src/ReflectionDemo.h:L80-L82`) с пометкой о том, что шаблон ожидает указатели на функции. Сборка и запуск `ReflectionDemo::run()` в рамках этой работы не выполнялись, вывод программы не проверен.

### 6.3 Как добавить рефлексируемый компонент

1. В заголовке: `#include "reflectionModule/reflection_macros.h"`, `IKI_CLASS(Groups = [Component])` перед классом, `IKI_GENERATED_BODY(MyComponent)` в теле.
2. Для редактируемых полей: `IKI_PROPERTY(Flags = [USE_IN_EDITOR_COMPONENT_INSPECTOR], EditWidget = DRAG_FLOAT)` над полем.
3. В `.cpp`: `ComponentCatalog::enroll<MyComponent>()` в статическом инициализаторе, по образцу `src/engine/coreModule/ecs/components/transform.cpp:L574`.
4. Пересобрать: custom command из `cmake/Codegen.cmake` перегенерирует код; изменение набора заголовков меняет манифест и требует повторной конфигурации CMake (заголовки и файлы генератора добавлены в `CMAKE_CONFIGURE_DEPENDS`, `cmake/Codegen.cmake:L30`).

## 7. Конфигурация

| Что | Где | Значение |
|---|---|---|
| Аргументы генератора | `utils/build/IkigaiHeaderTool.py:L75-L79` | `<src_dir> <output_dir> [--list-outputs]` |
| Ключи `IKI_CLASS` | `utils/build/header_parser.py:L135-L151`, `utils/build/reflection_render.py:L75-L87` | `Name`, `TypeName`, `ClassName`, `Groups`; прочие - статические поля |
| Ключи `IKI_PROPERTY` | `utils/build/header_parser.py:L103-L132`, `utils/build/reflection_render.py:L60-L68` | `Name`+`Type` (вместе), `Getter`, `Setter`, `SEREALIZE(name=..., default=...)`, остальное - `Metadata` |
| Условная компиляция `.generated.cpp` | `utils/build/reflection_render.py:L4-L17` | по имени файла: Lua, IkigaiScript, Physics2D/3D |
| Каталог результата | `${CMAKE_BINARY_DIR}/generated` (`cmake/Codegen.cmake:L12`) | порождается при сборке |

Переменных окружения и CLI-флагов движка у рефлексии нет. Скрипт молчит при обычном запуске; с `--list-outputs` он печатает только имена выходных файлов, по одному в строке (`utils/build/IkigaiHeaderTool.py:L83-L85`), и CMake превращает их в список (`cmake/Codegen.cmake:L35-L36`). Прежней печати `root_dir` и путей файлов нет.

## 8. Ограничения и типичные ошибки

- **Разбор дерева, но не компиляция.** tree-sitter видит синтаксис, а не типы: макросы (кроме `IKI_*` и `*_API`) не раскрываются, обе ветви `#if` видны одновременно (`utils/README.md:L158`). Неподдерживаемое объявление (несколько деклараторов в одной строке, ошибка разбора, нераспознанный декларатор) даёт явный `ValueError` с просьбой указать `Name` и `Type` (`utils/build/header_parser.py:L103-L114`), а не молчаливый неверный результат. Значения опций - текст, тип которого угадывает `cpp_value` (`utils/build/reflection_annotations.py:L126-L152`).
- **`SEREALIZE` с опечаткой** - это часть словаря; `SERIALIZE` будет проигнорирован как обычный метаданный ключ.
- **`Any` без неявных преобразований.** `field.set(&obj, 5)` для `float` поля бросит `std::bad_cast` (`src/engine/reflectionModule/reflection.h:L151-L157`).
- **Копии при каждом `get`.** Для тяжёлых типов это аллокация и копия; рефлексия не предназначена для горячих циклов.
- **TypeId по строке компилятора.** Не использовать как постоянный идентификатор в файлах.
- **Дубликаты в группе** (см. подозрение в 4.3).
- **Исправлено с момента черновика:** определение пространства имён по «последнему `namespace`» заменено рекурсивным разбором с парными скобками (`enclosing_names`, `utils/build/header_parser.py:L87-L88`); подозрение снято. После `1ec2e166` само дерево C++ разбирает tree-sitter, а прежняя связка «лексер + ручной разбор объявлений» исчезла.
- **Два источника правды** для списка компонентов (каталог и группа `Component`).

## 9. Связанные уроки курса

- [Рефлексия и кодогенерация](../../course/c1-architecture/reflection-codegen.md) - зачем нужна рефлексия, сравнение с UHT, moc и P2996.
- Далее по теме: [Сериализация](serialization.md), [Объекты и компоненты](../core/objects-components.md).
