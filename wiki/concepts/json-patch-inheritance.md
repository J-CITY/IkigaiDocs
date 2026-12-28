---
type: concept
title: "Наследование JSON-файлов: ##parent и ##patch"
tags: [foundation]
created: 2026-11-08
updated: 2026-11-23
sources: [raw/research/02-utils-math-reflection-profiler.md]
verified_at: 3d53a5a6
---

# Наследование JSON-файлов: `##parent` и `##patch`

Файл-потомок хранит ссылку на предка и список изменений RFC 6902. Реализовано в `src/engine/resourceModule/jsonLoader.{h,cpp}` на уровне JSON, до serdepp. Подробная страница: `handbook/engine/foundation/serialization.md`.

## Факт (код)

- Ключи: `src/engine/resourceModule/jsonLoader.h:L10-L11`.
- Разбор ведёт `JsonParentResolver` (`src/engine/resourceModule/jsonLoader.cpp:L44-L172`), метод `process` (`:L131-L171`):
  - нет `##parent` - документ без изменений;
  - `##parent` не строка - `INVALID_PARENT`;
  - `##parent == ""` - ключ удаляется; вместе с `##patch` это ошибка `Patch requires a nonempty parent` (`:L141-L148`);
  - непустой `##parent` без `##patch` - `Err("No patch in config")` (`:L149-L151`);
  - иначе предок читается из VFS (`read`, `:L98-L119`), разбирается с `ignore_comments` (`:L124`), рекурсивно разворачивается, к нему применяется `.patch(##patch)` (`:L165`); в результат возвращается `##parent` (`:L166`).
- Защита: цикл по списку активных путей - `PARENT_CYCLE` (`:L104-L106`), глубина не более 64 файлов - `PARENT_DEPTH` (`:L14`, `:L107-L110`). Ошибка несёт путь и цепочку предков (`src/engine/utilsModule/serialization/jsonError.cpp:L6-L21`).
- `GetPatches` (`src/engine/resourceModule/jsonLoader.cpp:L187-L189`, режим Generate `:L157-L164`): `{ "##parent": ..., "##patch": DiffInheritedJson(...) }`; `DiffInheritedJson` (`:L18-L42`) добавляет операции `test` для внешних массивов, чтобы позиционная правка не применялась к изменившемуся предку. Вызывается из `ToJson` (`src/engine/resourceModule/jsonLoader.h:L65-L72`).
- `FromJson` вызывает `ApplyPatches` для любого `T` (`src/engine/resourceModule/jsonLoader.h:L24-L63`), затем `DATA::DeserializeJson` (`src/engine/utilsModule/serialization/jsonSerde.h:L16-L31`). Проверка наличия фич (Lua, Physics2D/3D) вынесена из загрузчика в сцены (`src/engine/sceneModule/sceneObjectDescriptor.cpp:L71-L96`).
- Необязательный выход `parentDependencies`: нормализованные пути предков в порядке обхода, включая отсутствующие (`src/engine/resourceModule/jsonLoader.h:L42-L56`).
- Поле `parentPath` с ключом `##parent` и `default_{""}` объявлено у ресурсов `TextureResource`, `ShaderResource`, `ModelResource`, `SkeletonResource`, `AnimationResource`, `MaterialResource` (`src/engine/renderModule/backends/interface/resourceStruct.h:L87`, `:L256`, `:L299`, `:L322`, `:L345`, `:L458`).
- Примеров `##parent` в файлах `assets/` и `assets_packs/` не найдено.

## Вывод

- Развёртка работает независимо от наличия поля `parentPath`: достаточно ключа в документе. Для типов без этого поля `ToJson` ключ не восстановит.
- `diff` строится между «сырым» предком и полным результатом `serialize`, где присутствуют значения по умолчанию, поэтому патч может содержать `add` для необязательных ключей (не проверено на данных).

## Теория

RFC 6902 "JavaScript Object Notation (JSON) Patch" (Bryan, Nottingham, 2013): операции `add`, `remove`, `replace`, `move`, `copy`, `test` над JSON Pointer (RFC 6901). `nlohmann::json::diff` строит патч из двух документов. Аналог в игровых движках - prefab variants и override-слои; полезное свойство: изменение предка автоматически доходит до потомков, пока патч его не перекрывает.

## История изменений

- Загрузчик перенесён из `utilsModule/jsonLoader.h` в `resourceModule/jsonLoader.{h,cpp}` и переписан как `JsonParentResolver`.
- Подозрение «`unwrap` бросает `JsonError`, не `std::exception`, и `catch` его не ловит» снято для загрузчика: ошибки возвращаются как `Err` (`src/engine/resourceModule/jsonLoader.cpp:L74-L76`, `:L125-L127`, `:L168-L170`). `Result::unwrap` сам по-прежнему бросает значение ошибки (`src/engine/utilsModule/result.h:L116-L121`).
- Подозрение «все сбои сводятся к `"Problem"`» снято: сохраняется текст исключения.
- Подозрение «нет защиты от циклов `##parent`» снято: `PARENT_CYCLE` и `PARENT_DEPTH`.
- Новое: операции `test` в сгенерированных патчах.

## Подозрения

- Нет активных.

## Открытые вопросы

- Какие ресурсы реально используют `##parent`: в поставляемых `assets/` и `assets_packs/` примеров нет.
- Кэширование развёрнутого предка на уровне менеджеров ресурсов не проверялось; на уровне `jsonLoader` кэша нет.

См. также: [[reflection-manager]], [[component-catalog]].
