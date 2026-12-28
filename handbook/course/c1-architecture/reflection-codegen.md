---
title: "C1.6 Рефлексия и кодогенерация"
description: "Почему в C++ нет рефлексии, как её заменяют макросы и кодогенератор, как устроены type id, стирание типов, регистрация и serde-дескрипторы в IkigaiEngine и что принесёт P2996"
verified_at: 1ec2e166
---

# C1.6 Рефлексия и кодогенерация

Предыдущий урок (C1.5) разбирал корутины. Здесь переходим к механизму, который даёт движку знания о собственных типах: списки компонентов, поля для инспектора, имена для JSON. Справочные страницы: [Рефлексия и кодогенерация](../../engine/foundation/reflection.md) и [Сериализация](../../engine/foundation/serialization.md). Утверждения сверены с кодом на коммите `1ec2e166`.

Предпосылки: шаблоны C++ и `constexpr`; понятие компонента ECS (C1.2).

## 1. Задача

Редактору нужно показать в инспекторе поля компонента, а сцене — собрать компонент по строке `"CameraComponentType"` из JSON. Ни то, ни другое не знает типов на этапе компиляции движка: список компонентов растёт при добавлении файла. Нужна **метаинформация о типах во время выполнения**:

- имя типа и его группа («это компонент»);
- список полей с типом, getter, setter и подсказками для UI (диапазон, виджет);
- действия по имени: добавить и удалить компонент на объекте;
- перевод перечисления в строку и обратно.

Язык C++ этого не даёт. `typeid` возвращает имя и позволяет сравнивать типы, но не перечисляет члены класса. Реализации у разных компиляторов дают разные строки, а стандарт не требует читаемого имени. Поэтому индустрия сложилась вокруг трёх подходов: генерация кода по аннотациям, ручная регистрация и трюки компилятора с именами. IkigaiEngine применяет **все три** одновременно, и это хороший учебный материал: можно сравнить их цену на одном проекте.

## 2. Базовые понятия

- **Интроспекция** — чтение структуры типа (поля, методы). **Рефлексия** в узком смысле ещё и меняет её; в C++ обычно речь о первом.
- **Статическая и динамическая рефлексия.** Статическая работает при компиляции (шаблоны, `constexpr`), динамическая хранит данные в таблицах во время выполнения. Движок строит динамическую.
- **Аннотация-макрос.** Макрос, пустой для компилятора, но заметный внешнему инструменту. `IKI_CLASS(...)` раскрывается в ничто (`src/engine/reflectionModule/reflection_macros.h:L12-L15`).
- **Кодогенератор.** Внешняя программа читает исходники и пишет новый C++ (здесь `IkigaiHeaderTool.py`).
- **Type id.** Число, которое идентифицирует тип в таблице. Здесь это хеш имени.
- **Стирание типов (type erasure).** Хранение значения за единым интерфейсом без знания его типа. `Any` и `std::function` — примеры.
- **Явная и статическая регистрация.** Явная: кто-то вызывает `Register()` в известный момент. Статическая: регистрация происходит в инициализаторе глобального объекта.
- **Дескриптор (serde-дескриптор)** — структура, описывающая формат файла, из которой serdepp строит чтение и запись.

```mermaid
flowchart LR
    H["заголовок<br/>IKI_CLASS, IKI_PROPERTY"] --> T["IkigaiHeaderTool.py<br/>tree-sitter C++"]
    T --> GH["*.generated.h<br/>ikigai_serde"]
    T --> GC["*.generated.cpp<br/>ReflectionReg&lt;T&gt;::Register"]
    T --> GR["reflectionRegistry.generated.cpp<br/>RegisterGeneratedReflection"]
    CORE["Core::Core"] -->|"call_once"| GR
    GR --> GC
    GC --> RM["ReflectionManager<br/>TypeInfo, FieldInfo, Any"]
    CAT["ComponentCatalog::enroll&lt;T&gt;<br/>статический инициализатор"] --> RM
    GH --> SD["serdepp: JSON"]
    RM --> ED["редактор, привязки"]
```

## 3. Математика

### 3.1 Хеш FNV-1a

Движок использует хеш Fowler-Noll-Vo (вариант 1a) для type id и ключей метаданных. Для строки байтов \(b_0,\dots,b_{L-1}\):

\[
h_0 = \text{offset}, \qquad h_{i+1} = (h_i \oplus b_i)\cdot p \pmod{2^{w}},
\]

где \(w\) — разрядность (32 или 64), \(\oplus\) — побитовое исключающее ИЛИ, \(p\) — простое число (16777619 для 32 бит, 1099511628211 для 64 бит), `offset` — начальная константа. Порядок «сначала XOR, потом умножение» (1a, а не 1) лучше перемешивает последний байт. Размер \(w\) выбирается по `sizeof(std::size_t)` (`src/engine/reflectionModule/reflection.h:L21-L43`). Стоимость хеширования \(O(L)\), и вычисление `constexpr`.

### 3.2 Вероятность коллизии (парадокс дней рождения)

Пусть в таблице \(n\) различных имён, а хеш \(w\)-битный и ведёт себя как случайный. Число пар \(\binom n2\), вероятность совпадения одной пары \(2^{-w}\). Вероятность хотя бы одной коллизии

\[
p \approx 1-\exp\!\left(-\frac{n(n-1)}{2^{w+1}}\right) \approx \frac{n^2}{2^{w+1}} \quad (p \ll 1).
\]

Вывод: ожидаемое число совпадающих пар \(\binom n2 2^{-w}\); по приближению Пуассона вероятность нулевого числа пар равна \(e^{-\lambda}\), отсюда формула. Подставим \(n=300\) (типы плюс алиасы, оценка порядка):

| \(w\) | \(p\) |
|---|---|
| 64 | \(\approx 4.5\cdot10^{4}/3.7\cdot10^{19}\approx 1.2\cdot10^{-15}\) |
| 32 | \(\approx 4.5\cdot10^{4}/8.6\cdot10^{9}\approx 5\cdot10^{-6}\) |

Для настольной сборки риск ничтожен, для 32-битной сборки (WebAssembly, где `size_t` равен 4) уже заметен как класс ошибок. Принципиальнее другое: в `registerType` нет проверки, что запись с таким id принадлежит другому типу (`src/engine/reflectionModule/reflection.h:L402-L407`). Коллизия молча склеила бы два типа.

!!! abstract "Теория"
    Хеш FNV описан авторами G. Fowler, L. C. Noll, K.-P. Vo (страница isthe.com/chongo/tech/comp/fnv). Это некриптографический хеш: он быстр и просто реализуется, но не защищён от целенаправленных коллизий. Парадокс дней рождения: D. Knuth, *TAOCP* т. 3, §6.4.

### 3.3 Стоимость одного поля

Чтение поля через рефлексию: вызов `std::function` (косвенный вызов), построение `Any` (выделение в куче + копирование значения), `any_cast` (сравнение `typeid`). Для `Vector3f` это одно выделение на чтение. Если инспектор читает \(f\) полей \(c\) выбранных объектов за кадр, затраты линейны, \(O(f\,c)\) выделений. Для UI это приемлемо, для горячих циклов нет.

## 4. Алгоритм по шагам

**Генерация (сборка).**

1. CMake при конфигурации запускает `IkigaiHeaderTool.py ... --list-outputs` и получает манифест выходных файлов (`cmake/Codegen.cmake:L31-L36`).
2. `add_custom_command` с зависимостью от всех заголовков и всех файлов инструмента запускает генератор перед сборкой (`cmake/Codegen.cmake:L49-L53`).
3. Генератор обходит `src/`, пропуская каталог `generated`, и разбирает каждый `.h/.hpp` (`utils/build/IkigaiHeaderTool.py:L18-L30`).
4. Парсер находит `IKI_CLASS`, `IKI_PROPERTY`, `IKI_FUNCTION`, `IKI_ENUM`, получает из синтаксического дерева имя, пространство имён, тип поля.
5. Рендер пишет `.generated.h` (serde), `.generated.cpp` (регистрация) и один общий реестр.
6. Файлы переписываются только при изменении содержимого, осиротевшие удаляются по маркеру в первой строке (`utils/build/IkigaiHeaderTool.py:L47-L71`).

**Выполнение (запуск).**

1. `Core::Core` вызывает `RegisterGeneratedReflection()`, защищённую `std::call_once`.
2. Для каждого класса `ReflectionReg<T>::Register()` вызывает `registerType`, `addTypeToGroup`, `registerField`.
3. Статические инициализаторы компонентов вызывают `ComponentCatalog::enroll<T>`, который дополняет те же таблицы.
4. Потребители ищут `getType(имя)` и обращаются к `FieldInfo::get/set`.

## 5. Как это сделано в IkigaiEngine

### 5.1 Макросы, пустые для компилятора

`src/engine/reflectionModule/reflection_macros.h:L12-L21`

```cpp
#define IKI_CLASS(...)
#define IKI_PROPERTY(...)
#define IKI_FUNCTION(...)
#define IKI_ENUM(...)

#define IKI_GENERATED_BODY(ClassName)                                                                                                                \
	friend struct IKIGAI::UTILS::ReflectionReg<ClassName>;                                                                                           \
	template <class Context> constexpr static auto serde(Context& context, ClassName& value) {                                                       \
		return ikigai_serde(context, value);                                                                                                         \
	}
```

Подход тот же, что у Unreal Header Tool (макросы `UCLASS`, `UPROPERTY`). Единственный макрос с телом — `IKI_GENERATED_BODY`: он делает `ReflectionReg<T>` другом (чтобы регистрация видела приватные поля) и добавляет статический `serde`, который через ADL вызывает сгенерированную функцию `ikigai_serde`.

!!! abstract "Теория"
    Unreal Engine: `UCLASS`/`UPROPERTY` читает Unreal Header Tool, сгенерированные файлы подключаются как `*.generated.h`. Qt: макрос `Q_OBJECT` и `moc`, который выпускает метаобъекты. Оба подхода платят за рефлексию отдельным шагом сборки и ограниченным подмножеством C++, которое понимает инструмент.

### 5.2 Парсер: от самодельного лексера к синтаксическому дереву

Генератор недавно переписан. Ранее разбор вёл самописный лексер со сканированием скобок; сейчас аннотации ищет лексер, а объявления разбирает **tree-sitter C++** (`utils/build/header_parser.py:L1-L15`, зависимости `tree-sitter`, `tree-sitter-cpp` в `uv.lock`). Приём называется *blanking*: макросы аннотаций заменяются пробелами **той же длины в байтах**, а файл целиком отдаётся настоящему C++-парсеру.

`utils/build/header_parser.py:L55-L59`

```python
        else:
            continue
        start_byte, end_byte = offsets[token.start], offsets[end]
        data[start_byte:end_byte] = bytes(c if c in (10, 13) else 32 for c in data[start_byte:end_byte])
    return bytes(data), annotations
```

Смещения в тексте остаются теми же, поэтому по смещению аннотации находится узел дерева, который она описывает (`declaration_at`, `utils/build/header_parser.py:L79-L84`). Тип поля парсер собирает из дерева (`field_declaration`, `:L103-L114`), а не из регулярного выражения. Результат — не тихое «примерно верное», а явная ошибка вида «use explicit Name and Type» (`:L105-L111`).

Что это даёт и что стоит. Парсер понимает шаблоны, вложенные пространства имён и классы без своего подсчёта скобок. Платой стала зависимость сборки от Python-пакетов с нативным кодом (в CMake добавлен `uv.lock` как входной файл, `cmake/Codegen.cmake:L14-L19`). Язык аннотаций остаётся ограниченным: аннотации по-прежнему не должны зависеть от раскрытия макросов, потому что blanking их стирает до разбора.

!!! warning "Не подтверждено"
    Справочная страница `engine/foundation/reflection.md` описывает прежний лексер (функции `scope`, `matching`, диапазон строк прежней версии файла). После рефакторинга эти номера и описание не соответствуют коду. Сборка с tree-sitter здесь не запускалась, поведение проверено только чтением.

### 5.3 Что порождает рендер

Для каждого `IKI_CLASS` генерируется специализация `ReflectionReg<T>` со статическим `Register()`. Логика на Python:

`utils/build/reflection_render.py:L71-L85`

```python
def class_registration(cls):
    owner = cls.qualified_name
    yield "auto& m = IKIGAI::UTILS::ReflectionManager::Instance();"
    yield f"m.registerType<{owner}>();"
    for key, value in (("TypeName", cls.type_name), ("ClassName", cls.class_name)):
        yield f'm.registerStaticField<{owner}, std::string>("{key}", [](){{ return std::string({value}); }}, nullptr);'
    for group in cls.groups:
        yield f'm.addTypeToGroup<{owner}>("{group}");'
    if "Component" in cls.groups:
        for name, method in (("AddComponent", "addComponent"), ("RemoveComponent", "removeComponent")):
            yield f'm.registerStaticMethod<{owner}>("{name}", static_cast<void(*)(std::shared_ptr<IKIGAI::ECS::Object>)>('
            yield "    [](std::shared_ptr<IKIGAI::ECS::Object> obj) {"
            yield f"        obj->{method}<{owner}>();"
            yield "    }"
            yield "));"
```

Схема: **модель** (`reflection_model.py`: `ReflectedClass`, `Property`) отделена от **рендера** (`reflection_render.py`). Одна и та же модель даёт и регистрацию, и serde (`utils/build/reflection_model.py:L12-L60`). Это пример разделения «что разобрано» и «что напечатано».

Для сериализации рендер выпускает шаблонную функцию, которую находит ADL:

`utils/build/reflection_render.py:L20-L33`

```python
def render_serde(cls):
    fields = []
    for prop in cls.properties:
        if prop.serde is None:
            continue
        key = prop.serde.get("name", f'"{prop.name}"')
        default = f", default_{{{prop.serde['default']}}}" if "default" in prop.serde else ""
        fields.append(f"            .field(&{cls.name}::{prop.name}, {key}{default})")
    chain = "".join("\n" + field for field in fields)
    function = f"""    template<class Context>
    constexpr auto ikigai_serde(Context& context, {cls.name}& value) {{
        using namespace serde::attribute;
        serde::serde_struct(context, value){chain};
    }}
"""
```

В serde попадают только свойства с тегом `SEREALIZE(...)` (опечатка движка сохранена как часть словаря, `utils/build/header_parser.py:L127`). Реальный пример: `CameraComponent::Descriptor` помечает каждое поле `IKI_PROPERTY(SEREALIZE(name = "Fov"))` (`src/engine/coreModule/ecs/components/cameraComponent.h:L23-L44`). Напротив, `TransformComponent::Descriptor` написан вручную (`src/engine/coreModule/ecs/components/transform.h:L110-L125`): оба подхода сосуществуют.

Файл-реестр собирает вызовы всех `RegisterReflection_<файл>()` под `std::call_once` (`utils/build/reflection_render.py:L131-L144`).

### 5.4 Type id и стирание типов в рантайме

`GetTypeId<T>()` — хеш строки, которую даёт библиотека `nameof` (разбор `__PRETTY_FUNCTION__` / `__FUNCSIG__` во время компиляции):

`src/engine/reflectionModule/reflection.h:L398-L425`

```cpp
	template <typename T> static constexpr TypeId GetTypeId() {
		return string_hash(NAMEOF_TYPE(T));
	}

	template <class CLASS> void registerType() {
		auto newType = NAMEOF_TYPE(CLASS);
		auto newId = string_hash(newType);
		if (mTypes.find(newId) == mTypes.end()) {
			mTypes[newId] = TypeInfo { std::string(newType), newId };
		}

		// RTTI alias
		std::string_view rttiName = typeid(CLASS).name();
		auto rttiId = string_hash(rttiName);
		if (rttiId != newId) {
			mTypeAliases[rttiId] = newId;
		}
```

Вместе с алиасом по `typeid` регистрируется ещё алиас по короткому имени после последнего `::` (`src/engine/reflectionModule/reflection.h:L416-L424`), поэтому работает `getType("CameraComponent")`.

!!! bug "Подозрение"
    Алиас по короткому имени записывается как `mTypeAliases[shortId] = newId` без проверки на повторение (`src/engine/reflectionModule/reflection.h:L416-L424`). Классы с одинаковым хвостом имени, например вложенные `Descriptor` (в `src/` 23 заголовочных вхождения `IKI_CLASS(Name`), будут перезаписывать алиас друг друга; поиск по голому слову `"Descriptor"` вернёт последний зарегистрированный. Поиск по полному имени не пострадает. Вердикта нет: что поиск по короткому имени используется в таком виде, не проверялось.

Хранение полей через стирание типов:

`src/engine/reflectionModule/reflection.h:L477-L496`

```cpp
	template <typename C, typename T> void registerField(const std::string& fieldName, T C::* fieldPtr, Metadata meta = { }) {
		TypeId typeId = GetTypeId<C>();
		TypeInfo* info = getType(typeId);
		if (!info) {
			registerType<C>();
			info = getType(typeId);
		}

		FieldInfo fieldInfo;
		fieldInfo.name = fieldName;
		fieldInfo.typeId = GetTypeId<T>();
		fieldInfo.metadata = std::move(meta);
		fieldInfo.isStatic = false;
		fieldInfo.isConst = std::is_const_v<T>;

		fieldInfo.getter = [fieldPtr](void* instance) -> Any { return static_cast<C*>(instance)->*fieldPtr; };
		fieldInfo.setter = [fieldPtr](void* instance, Any value) { static_cast<C*>(instance)->*fieldPtr = any_cast<T>(std::move(value)); };
```

Здесь два слоя стирания. Лямбда-замыкание хранит указатель на член \(T\,C::*\) и прячет оба типа за `std::function<Any(void*)>` (`src/engine/reflectionModule/reflection.h:L248-L250`). Значение прячется за `Any`, у которого внутри виртуальный базовый класс `Base` с `clone()` и `type()`, а потомок `Model<T>` хранит значение (`src/engine/reflectionModule/reflection.h:L69-L135`). `any_cast` сравнивает `typeid` на точное равенство: неявных преобразований нет, запись `int` в `float`-поле даст `std::bad_cast` (`:L151-L157`).

Зачем собственный `Any`, а не `std::any`: он допускает move-only значения, копирование которых бросает исключение только при вызове `clone()` (`src/engine/reflectionModule/reflection.h:L120-L127`), то есть ошибка возникает во время выполнения. `std::any` требует копируемости при компиляции.

### 5.5 Явная регистрация и ловушки статической

Сгенерированная часть регистрируется **явным вызовом** в начале конструктора `Core`:

`src/engine/coreModule/core/core.cpp:L132`

```cpp
	UTILS::RegisterGeneratedReflection();
```

Раньше регистрацию запускали статические объекты в каждом сгенерированном файле. Такой способ страдает двумя классическими проблемами.

1. **Static initialization order fiasco.** Порядок инициализации глобальных объектов в разных единицах трансляции не определён. Если регистратор обратится к реестру, который ещё не создан, будет неопределённое поведение. Движок обходит это для самого реестра через *Meyers singleton* (`ReflectionManager::Instance()` создаёт локальный `static`, `src/engine/reflectionModule/reflection.h:L366-L369`).
2. **Потерянная регистрация в статической библиотеке.** Линкер включает объектный файл из `.a/.lib` только если на него есть ссылка. Файл, в котором есть лишь статический регистратор, может быть отброшен вместе с регистрацией.

Вторая ловушка в IkigaiEngine предотвращена сборкой: модули собираются как `OBJECT`-библиотеки, чьи объектные файлы передаются прямо в исполняемый файл (`cmake/EngineModules.cmake:L48`, `L68`). Поэтому `kRegisterComponents` в каждом `.cpp` компонента гарантированно исполняется:

`src/engine/coreModule/ecs/components/transform.cpp:L572-L577`

```cpp
namespace {
[[maybe_unused]] const bool kRegisterComponents = [] {
	IKIGAI::ECS::ComponentCatalog::enroll<IKIGAI::ECS::TransformComponent>(IKIGAI::ECS::StorageType::Sparse, true);
	return true;
}();
}
```

!!! info "Вывод"
    Движок использует **оба** способа сразу: явный для сгенерированной части и статический для `enroll`. Безопасность второго держится на двух неявных условиях: Meyers singleton у `ComponentCatalog::instance()` (`src/engine/coreModule/ecs/componentCatalog.cpp:L8-L11`) и линковке объектными файлами. Если модуль когда-нибудь станет статической библиотекой, компоненты начнут пропадать без диагностики. Для обучения стоит запомнить правило: регистрацию лучше делать явной и в одном месте, а статическую оставлять только там, где она уже окружена тестом на полноту.

Дубликаты регистрации каталог ловит: `ComponentCatalog::add` бросает `logic_error` при повторе имени, ключа или типа (`src/engine/coreModule/ecs/componentCatalog.cpp:L13-L17`). А `ReflectionManager::addTypeToGroup` дубликаты не отсекает (`src/engine/reflectionModule/reflection.h:L379-L383`).

### 5.6 Каталог компонентов и serde-дескрипторы

`ComponentCatalog::enroll<T>` сохраняет в `Record` замыкания `read`, `apply`, `write`, `create`, `remove`, `resolve` (`src/engine/coreModule/ecs/componentCatalog.h:L40-L57`, `L88-L123`). Это третий слой стирания типов: запись одного вида, внутри которой спрятано знание конкретного `T`. Поиск по имени строкового ключа выполняется в `unordered_map`, а по типу — по `std::type_index` (`:L82-L85`).

Правило проекта (`AGENTS.md`): имена разрешаются и типы проверяются при загрузке, во время исполнения используются enum и разрешённые идентификаторы. В коде это выглядит так: строка `"CameraComponentType"` превращается в индекс записи каталога один раз при чтении сцены, а дальше работают `std::type_index` и замыкания. Для строгой проверки формы есть `readDescriptor`: десериализует, сериализует обратно и сверяет документ с эталоном, отвергая неизвестные ключи и несовпадение типов (`src/engine/utilsModule/serialization/typedDescriptor.h:L10-L18`, `src/engine/utilsModule/serialization/typedDescriptor.cpp:L4-L31`).

Перечисления в serde идут через ещё один механизм: serdepp использует `magic_enum` для перевода значения в имя и обратно, а неизвестное имя бросает `enum_error` на этапе загрузки (`3rd/serdepp/include/serdepp/serializer.hpp:L100-L113`, `L494-L506`). В самом движке макрос `IKIGAI_ENUM_NS` строит таблицу имён через раскрытие `#__VA_ARGS__` и `consteval`-токенизатор (`src/engine/utilsModule/enum.h:L43-L51`, `L45-L61`). Итого в проекте четыре независимых способа получить имя: `nameof` и `magic_enum` (трюк с именем функции), строкование макроса и генератор.

!!! bug "Подозрение"
    В макросе `DEFINE_ENUM_CLASS_BITWISE_OPERATORS` составные операторы `|=`, `&=`, `^=` используют `Lhs` дважды вместо `Rhs` (`src/engine/utilsModule/enum.h:L125-L133`): `|=` и `&=` оставляют значение без изменений, `^=` обнуляет. Макрос применён к одному перечислению `Color` (`src/engine/renderModule/backends/interface/renderEnums.h:L139`); использований его `|=` не найдено. Вердикта о влиянии нет, но ошибка видна из текста.

## 6. Стоимость

| Что | Стоимость |
|---|---|
| Генерация | запускается при изменении заголовка; весь `src/` разбирается заново, выходные файлы пишутся только при изменении (`utils/build/IkigaiHeaderTool.py:L47-L56`) |
| Регистрация при старте | один раз; \(O(F)\) вставок в `unordered_map` по числу полей \(F\) |
| Память | на поле: `FieldInfo` с двумя `std::function`, `Metadata` (карта из `Any`), строка имени; порядок сотен байт (оценка) |
| Поиск типа | \(O(1)\) средняя; хеш имени \(O(L)\), либо на этапе компиляции |
| Чтение поля | косвенный вызов + выделение `Any` + копия |
| Размер кода | по два файла на заголовок плюс реестр, всё в каталоге сборки |

В движке 25 заголовков содержат аннотации (поиск по `IKI_CLASS` в `src/**/*.h` даёт 26 файлов, один из них — сам файл макросов). Замеров времени генерации или стоимости рефлексии движок не выполняет; единственный пример использования без генератора — `src/ReflectionDemo.h:L43-L187`, демонстрация API, не бенчмарк.

## 7. Альтернативы и современная практика

!!! abstract "Теория"
    - **Unreal Header Tool.** Парсит заголовки и пишет `*.generated.h`; даёт `UObject`, сборку мусора, сериализацию и Blueprint. Платит языком-диалектом.
    - **Qt moc.** Генерирует метаобъекты для сигналов и слотов. Отдельный компилятор метаданных, а не парсер всего C++.
    - **Ручные таблицы.** Boost.Describe, Boost.PFR (для агрегатов без аннотаций), `serdepp` и `cereal` строят описание на шаблонах: `BOOST_DESCRIBE_STRUCT` перечисляет члены, `PFR` извлекает поля агрегата структурным связыванием.
    - **Трюки с компилятором.** `nameof`, `magic_enum`: имя типа и значения enum извлекаются из текста `__PRETTY_FUNCTION__`. Работают без инструмента, но зависят от формата строки компилятора и перебирают диапазон значений (по умолчанию от -128 до 127 для enum).
    - **C++26 static reflection (P2996).** «Reflection for C++26», авторы W. Childers, P. Dimov, D. Katz, B. Revzin, A. Sutton, F. Vali, D. Vandevoorde. Оператор `^^T` превращает тип или член в значение типа `std::meta::info`, функции `nonstatic_data_members_of`, `identifier_of` и «splice» `[: ... :]` позволяют читать и порождать код на этапе компиляции. Рефлексия принята для C++26 (голосование в Сент-Луисе, июнь 2024, за предложением P2996R5 и сопутствующие), но использовать её можно только с компиляторами, реализовавшими экспериментальные ветки (например Clang-форк Bloomberg).
    - **Сопутствующие предложения.** P3294 «Code Injection with Token Sequences» (генерация объявлений), P1306 «Expansion statements» (цикл `template for`).
    - **Описание на данных.** Flatbuffers и Protobuf: схема во внешнем IDL, код генерируется по ней. Движок идёт обратным путём: источник правды — C++.

Как выбирать. Для проекта, где аннотируются сотни компонентов и нужен редактор, внешний генератор оправдан и сегодня. Он требует инфраструктуры сборки (Python, зависимости), зато даёт полный контроль над результатом. Когда P2996 станет доступна на всех целевых компиляторах (Windows, Android, Quest, Web), значительная часть `reflection_render.py` превратится в `consteval`-код: цикл по `nonstatic_data_members_of(^^T)` заменит генерацию текста, а `IKI_PROPERTY` — в атрибут-аннотацию. Метаданные для UI (диапазон, виджет) придётся хранить в аннотациях C++26, а не в строках макроса. Для обучения полезно: механика регистрации (`registerField`, `Any`, группы) останется, уйдёт только способ получить список членов.

Пара совет-предостережение из этого проекта. Три описания одного свойства (аннотация, `MakeMemberInfo` и дескриптор) синхронизируются вручную (раздел 4.5 справочной страницы), и это та цена, которую рефлексия обязана устранять, а не умножать.

## 8. Упражнения

1. **Коллизия (на бумаге).** Пусть движок содержит 800 имён (типы, алиасы). Посчитайте вероятность коллизии для \(w=32\) и \(w=64\) по формуле раздела 3.2. При каком \(n\) вероятность для 32 бит достигает 1%? Решите \(n^2/2^{33}=0.01\).
2. **Генератор вручную.** Возьмите `CameraComponent::Descriptor` (`src/engine/coreModule/ecs/components/cameraComponent.h:L23-L44`) и по `render_serde` из раздела 5.3 запишите, какой текст получится в `ikigai_serde`. Сравните с рукописным `serde` у `TransformComponent::Descriptor`. В какой из версий добавление нового поля потребует правки в одном месте?
3. **Эксперимент с алиасами (временный файл в `testModule/`).** Создайте два временных типа во вложенных пространствах имён с общим коротким именем `Descriptor`, вызовите `registerType` для обоих и проверьте результат `getType("Descriptor")`. Подтвердится ли подозрение из раздела 5.4? Движок не менять.
4. **Статическая библиотека.** Опишите, что произойдёт с `kRegisterComponents`, если модуль компонентов вынести в `STATIC`-библиотеку, а на объектный файл не будет внешних ссылок. Предложите два способа исправить (явный вызов, `--whole-archive`) и оцените, чем они хуже или лучше текущего решения.

## См. также

- Страницы движка: [Рефлексия и кодогенерация](../../engine/foundation/reflection.md), [Сериализация и загрузка JSON](../../engine/foundation/serialization.md), [Объекты и компоненты](../../engine/core/objects-components.md), [ECS](../../engine/core/ecs.md).
- Соседние уроки: [C1.2 Хранилище ECS](ecs-storage.md), [C1.5 Корутины C++20 как планировщик кадра](coroutines.md), [C1.7 Аллокаторы](allocators.md), [C1.8 Управление ресурсами](resource-management.md).
