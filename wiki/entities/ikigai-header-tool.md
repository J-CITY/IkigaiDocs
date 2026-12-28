---
type: entity
title: IkigaiHeaderTool (кодогенератор рефлексии)
tags: [foundation]
created: 2026-11-08
updated: 2026-11-24
sources: [raw/research/02-utils-math-reflection-profiler.md, raw/research/03-resources-assets-scripting-build.md]
verified_at: c5ac025c
---

# IkigaiHeaderTool

Python-генератор в `utils/build/`: драйвер `IkigaiHeaderTool.py` (100 строк) и четыре модуля `header_parser.py` (212), `reflection_annotations.py` (186), `reflection_model.py` (60), `reflection_render.py` (144). Читает `.h/.hpp` под `src`, находит аннотации `IKI_CLASS`, `IKI_PROPERTY`, `IKI_FUNCTION`, `IKI_ENUM`, разбирает их через tree-sitter C++ и пишет `*.generated.h/.cpp` и `reflectionRegistry.generated.cpp` в `${CMAKE_BINARY_DIR}/generated`. Результат регистрирует типы в [[reflection-manager]]. Подробная страница: `handbook/engine/foundation/reflection.md`.

## Факты

- Макросы пусты для компилятора: `src/engine/reflectionModule/reflection_macros.h:L12-L15`; `IKI_GENERATED_BODY(C)` делает `friend ReflectionReg<C>` и статический `serde`, переадресующий в ADL `ikigai_serde` (`src/engine/reflectionModule/reflection_macros.h:L17-L21`). Там же объявлен `RegisterGeneratedReflection()` (`:L8`).
- Конвейер разбора (коммит `1ec2e166`): `parse` (`utils/build/header_parser.py:L200-L212`) -> `annotated_source` (`:L27-L59`) лексером находит макросы `IKI_*`, запоминает опции и байтовые смещения, затем **заменяет текст макросов (а также `IKI_GENERATED_BODY` и `*_API` после `class/struct/enum`) пробелами**, сохраняя длину и переводы строк -> `Parser(CPP).parse(...)` (tree-sitter-cpp, `:L12`, `:L205`) -> `read_annotation` (`:L164-L197`) привязывает каждую аннотацию к узлу дерева, начинающемуся ровно на токене после макроса (`declaration_at`, `:L79-L84`). Зависимости - `tree-sitter`, `tree-sitter-cpp` (`pyproject.toml:L9-L10`).
- Лексер, парные скобки и разбор аргументов: `lex` (`utils/build/reflection_annotations.py:L14-L74`; строки препроцессора пропускаются, `:L33-L43`, поэтому обе ветви `#if` видны), `matching` (`:L77-L89`), `split_top`/`arguments` (`:L92-L124`).
- Классы: пространство имён из объемлющих `namespace_definition`, вложенное имя из цепочки объемлющих классов (`enclosing_names`, `utils/build/header_parser.py:L87-L88`, `:L172-L173`); `Name=` обязан совпадать с C++-именем (`:L135-L137`); `TypeName` по умолчанию `"class NS::T"`, `ClassName` - `"T"` (`:L148-L149`).
- Формы `IKI_PROPERTY`: `Name+Type` (обе или ни одной, `utils/build/header_parser.py:L117-L122`, объявление не нужно, `:L190-L192`) либо тип, имя и `static` из `field_declaration` (`:L103-L114`; один декларатор, без ошибок разбора, иначе `ValueError`).
- Вывод типов метаданных `cpp_value` (`utils/build/reflection_annotations.py:L126-L152`): bool, string, float/int, `[..]` в vector, `[a | b]` в set (`:L155-L167`), `{k: v}` в map (`:L170-L182`), голый идентификатор в `std::string`; `EditWidget` в `IKIGAI::UTILS::WidgetType::<v>`.
- `.generated.h` (`render_serde_header`, `utils/build/reflection_render.py:L40-L52`): `ikigai_serde` для **каждого** класса; `.field(...)` только для свойств с `SEREALIZE(name=..., default=...)` (`:L20-L37`). `.generated.cpp` (`:L94-L128`): `ReflectionReg<T>` со статическим `Register()` (`registerType`, `TypeName`, `ClassName`, группы, `AddComponent/RemoveComponent`, поля, методы; `class_registration`, `:L71-L91`); enum - `:L108-L118`; `RegisterReflection_<файл>()` - `:L126-L127`.
- `reflectionRegistry.generated.cpp` собирается `render_registry` в `RegisterGeneratedReflection()` под `std::call_once` (`utils/build/reflection_render.py:L131-L144`); **вызывается из `Core::Core`** (`src/engine/coreModule/core/core.cpp:L132`). Статических экземпляров `_is_registered_*` нет.
- Условная компиляция по имени файла (Lua, IkigaiScript, Physics2D/3D): `FEATURES`/`guarded`, `utils/build/reflection_render.py:L4-L17`; применяется к `.generated.cpp` и строкам реестра, не к `.generated.h`.
- Драйвер: `discover` (`utils/build/IkigaiHeaderTool.py:L18-L30`, каталог `generated` пропускается), `output_plan` с проверкой уникальности basename (`:L33-L44`), `write_if_changed` через временный файл (`:L47-L56`), `write_outputs` и удаление осиротевших файлов с маркером `// AUTO GENERATED FILE. DO NOT MODIFY.` (`:L59-L71`), `--list-outputs` (`:L78`, `:L83-L85`). Ошибки `ValueError/OSError` дают код выхода 1 (`:L95-L96`), сообщения разбора - `путь:строка: МАКРОС: текст` (`utils/build/header_parser.py:L207-L211`).
- Запуск: один раз на дерево сборки из `cmake/Codegen.cmake:L7-L56` (`add_custom_command(OUTPUT ...)` с `DEPENDS` на заголовки, скрипт, четыре модуля и `uv.lock`, `:L14-L19`, `:L49-L53`); интерпретатор - проектный `.venv` (`cmake/Python.cmake:L5-L14`). `ikigai_configure_reflection(target)` - `cmake/Codegen.cmake:L58-L65`, вызывается из `cmake/windows/CMakeLists.txt:L216`, `cmake/linux/CMakeLists.txt:L181`, `cmake/mac/CMakeLists.txt:L206`, `cmake/ios/CMakeLists.txt:L227`, `cmake/web/CMakeLists.txt:L162`, `cmake/IkigaiEngineAndroid.cmake:L165`, `cmake/IkigaiEngineQuest.cmake:L159`. `cmake/PhysicsReflection.cmake:L4-L10` - совместимая обёртка.
- Рабочее дерево: `--list-outputs` по `src` даёт 51 имя (25 рефлексируемых заголовков, по два файла, плюс реестр); `IKI_FUNCTION` и `IKI_ENUM` в `src` не используются.

## История изменений

- Черновик описывал регулярные выражения, маскирование вложенных классов, `PRE_BUILD` в каждом платформенном CMake, статический `ReflectionReg` и вывод в `src/engine/generated`. Всё заменено: `Codegen.cmake`, `RegisterGeneratedReflection`, вывод в build-каталог.
- Промежуточная версия (на `3d53a5a6`) была одним `IkigaiHeaderTool.py` на 399 строк с самописным лексером и ручным разбором объявлений в `header_parser.py`. В `1ec2e166` генератор переписан: макросы маскируются, текст разбирает tree-sitter, вывод и модель вынесены в `reflection_render.py` и `reflection_model.py`, лексер аргументов - в `reflection_annotations.py`; `IkigaiHeaderTool.py` сократился до ~100 строк. Прежние ссылки на `infer_cpp_type_and_val` и `generate_headers` недействительны.
- Подозрение «namespace по последнему `namespace X`» снято: пространство имён берётся из предков узла в синтаксическом дереве.
- Подозрение «одинаковые basename перезапишут друг друга» снято: `ValueError` в `output_plan` (`utils/build/IkigaiHeaderTool.py:L38-L42`).
- Отладочная печать `root_dir` / путей файлов удалена; скрипт молчит, кроме `--list-outputs`.
- `ikigai_serde` создаётся для каждого `IKI_CLASS`, пустая цепочка при отсутствии `SEREALIZE` (`utils/build/reflection_render.py:L29-L34`).

## Подозрения

- Нет новых.

## Открытые вопросы

- Расхождение набора заголовков (добавление `IKI_CLASS`) требует повторной конфигурации CMake: заголовки и файлы генератора лежат в `CMAKE_CONFIGURE_DEPENDS` (`cmake/Codegen.cmake:L30`); на практике не прогонялось.
