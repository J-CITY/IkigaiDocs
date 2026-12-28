---
type: entity
title: ReflectionManager (рантайм-реестр типов)
tags: [foundation, suspected-defect]
created: 2026-11-08
updated: 2026-11-24
sources: [raw/research/02-utils-math-reflection-profiler.md]
verified_at: c5ac025c
---

# ReflectionManager

Синглтон Мейерса, хранящий `TypeInfo` (поля, методы), алиасы, группы типов, enum и глобальные члены. Живёт в модуле `src/engine/reflectionModule/` (вынесен из `utilsModule`). Заполняется из `ReflectionReg<T>::Register()` (код от [[ikigai-header-tool]], вызывается через `RegisterGeneratedReflection()` в `Core::Core`, `src/engine/coreModule/core/core.cpp:L138`) и из `ComponentCatalog::enroll<T>` ([[component-catalog]]). Подробная страница: `handbook/engine/foundation/reflection.md`.

## Факты

- Класс: `src/engine/reflectionModule/reflection.h:L356-L755`; `Instance()` - локальный static (`:L366-L369`).
- `TypeId = size_t`, хеш FNV-1a (32 или 64 бита по `sizeof(size_t)`) от `NAMEOF_TYPE(T)`: `src/engine/reflectionModule/reflection.h:L21-L63`, `:L398-L400`.
- `NAMEOF_TYPE(...)` = `::nameof::nameof_type<__VA_ARGS__>()` в `3rd/nameof/include/nameof.hpp:L1540`; реализация `3rd/nameof/include/nameof.hpp:L1435-L1440`. После выделения модуля `reflection.h` подключает `nameof.hpp` напрямую (`src/engine/reflectionModule/reflection.h:L6`).
- `registerType<T>` создаёт запись и два алиаса: хеш `typeid(T).name()` и хеш короткого имени после последнего `::` (`src/engine/reflectionModule/reflection.h:L402-L425`); `getType(id)` идёт в алиасы при промахе (`:L437-L447`).
- `TypeInfo { mName, mId, mFields, mMethods, mConstructors }`: `src/engine/reflectionModule/reflection.h:L294-L302`. Группы: `unordered_map<string, vector<TypeInfo*>>` (`:L360`), `addTypeToGroup` без дедупликации (`:L379-L383`).
- `FieldInfo`: `typeId`, `Metadata`, `isStatic`, `isConst`, `std::function` getter/setter (`src/engine/reflectionModule/reflection.h:L240-L262`). Три перегрузки `registerField` (`:L477-L545`), статические (`:L550-L615`), `registerProperty` с внутренним хранилищем (`:L618-L642`).
- `MethodInfo::invoke(void*, vector<Any>)`; число аргументов проверяется, иначе `runtime_error` (`src/engine/reflectionModule/reflection.h:L264-L275`, `:L306-L354`).
- `Any`: свой type-erased контейнер; копия move-only значения бросает в `clone()` (`src/engine/reflectionModule/reflection.h:L120-L127`). Указательные `any_cast` возвращают `nullptr`, значимые бросают `std::bad_cast` (`:L137-L173`).
- `Metadata`: `unordered_map<hash(ключ), Any>`; `get<T>` при несовпадении типа возвращает значение по умолчанию (`src/engine/reflectionModule/reflection.h:L182-L234`).
- Legacy-API `MemberInfo`/`MakeMemberInfo`/`Meta_t` и перечисления `MetaParam`, `MetaInfo`, `WidgetType`: `src/engine/reflectionModule/reflection.h:L760-L900`. Потребитель - `bindTimelineFromMembers` (`src/engine/coreModule/ecs/animationTimelineBind.h:L83-L93`).
- Инспектор выбирает виджет по метаданным поля (`src/engine/editorModule/componentInspectorWindow.cpp:L546-L560`). Привязка `ComponentReference` использует рефлексию после явного `PropertyRegistry` (`src/engine/coreModule/ecs/componentReference.cpp:L36-L81`).
- Демо: `src/ReflectionDemo.h:L43-L186` (регистрация без генератора).

## История изменений

- Файлы перенесены из `src/engine/utilsModule/reflection/` в `src/engine/reflectionModule/`; `reflection.h` сдвинулся на одну строку (прямой `#include <nameof.hpp>`), остальное содержимое то же.
- Регистрация сгенерированного кода теперь явная (`RegisterGeneratedReflection`), а не через статические объекты.
- Генератор переписан на tree-sitter (`1ec2e166`), см. [[ikigai-header-tool]]; точка вызова `RegisterGeneratedReflection()` в `Core::Core` сдвинулась на `core.cpp:L132`.
- `ComponentCatalog::enroll` переписан (`componentCatalog.h:L88-L149`): `typeKey`, `read`, `ClassName` из `GetComponentName`.

## Поправки к исходному отчёту

- `NAMEOF_TYPE` найден: `3rd/nameof/include/nameof.hpp:L1540` (отчёт: «не найден»).
- Диапазоны: класс `L355-L754` (не `757`), `Any` `L68-L172`, `registerField` `L476-L544`, статические `L549-L614`.
- Отчёт: «`any_cast` бросает `bad_cast` при несовпадении» - верно только для форм со значением; формы с указателем возвращают `nullptr`.
- `ComponentNames()` читает `ClassName` членов группы `Component`, исключает `TransformComponent`, сортирует имена и удаляет повторы. `drawAddComponent` сохраняет список в локальной `static const` и ищет запись каталога по имени (`src/engine/editorModule/componentInspectorWindow.cpp:L77-L90`, `src/engine/editorModule/componentInspectorWindow.cpp:L208-L224`).

## Подозрения

- Список добавления устраняет дубликаты до показа. Повтор имени в группе сам по себе не доказывает дублирование строк интерфейса.
- Коллизии FNV-1a в `registerType` не обнаруживаются (`src/engine/reflectionModule/reflection.h:L404-L406`).

## Открытые вопросы

- Имя типа, из которого считается хеш, зависит от `__PRETTY_FUNCTION__`/`__FUNCSIG__` компилятора (через `nameof`): совпадают ли TypeId между MSVC, Clang и GCC, не проверено.
- Ветка `COMBO` в инспекторе хранит конкретный тип в `Any`. Она перечисляет варианты `ProjectionMode` и `SoundStatus` через `magic_enum`. Для другого типа виджет показывает `Unsupported enum`. Одна регистрация `IKI_ENUM` здесь не добавит новый список (`src/engine/editorModule/componentInspectorWindow.cpp:L726-L750`).
