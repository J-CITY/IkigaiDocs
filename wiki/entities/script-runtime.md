---
type: entity
title: Скриптовые рантаймы (Lua/sol2 и IkigaiScript)
tags: [gameplay]
created: 2026-11-08
updated: 2026-12-26
sources: [raw/research/03-resources-assets-scripting-build.md]
verified_at: ebeca4c9
---

# Скриптовые рантаймы

Подробная страница: `handbook/engine/gameplay/scripting.md`. Курс: `handbook/course/c7-gameplay/script-embedding.md`.

## Факты

- Два слоя: чистые рантаймы без ECS в `src/engine/scriptModule/` (`LuaRuntime`, `IkigaiScriptRuntime`, `ContextPredicate`, `ScriptFileWatcher`) и движковые биндинги и интерпретатор в `src/engine/coreModule/scripting/` (`ScriptInterpreter`, `Lua*Binder`, `IkigaiScriptBinder`, `scriptResourceHost`). Рантаймы получают от хоста функцию чтения байтов `ReadScriptBytes` (`src/engine/scriptModule/scriptSource.h:L7`).
- Два независимых компонента: `ScriptComponent` (Lua) и `IkigaiScriptComponent`; ключи JSON `ScriptComponentType` / `IkigaiScriptComponentType`, поле `Path`: `src/engine/coreModule/ecs/components/scriptComponent.h:L28-L37`, `src/engine/coreModule/ecs/components/ikigaiScriptComponent.h:L17-L26`.
- Lua: один общий `sol::state` в `LuaRuntime`, открыты только `base` и `math`: `src/engine/scriptModule/luaRuntime.cpp:L7-L12`.
- Изоляция Lua: `sol::environment(vm, sol::create, sharedBindings)` на скрипт (`src/engine/scriptModule/luaRuntime.cpp:L22-L25`), чанк обязан вернуть таблицу, `object.owner` выставляется системой: `src/engine/coreModule/ecs/systems/scriptSystem.cpp:L79-L141`.
- Колбэки Lua (`OnAwake`...`OnLateUpdate`) вызывает `ScriptSystem` через `sol::protected_function`, ошибка только логируется: `src/engine/coreModule/ecs/systems/scriptSystem.cpp:L23-L77`, `src/engine/coreModule/ecs/systems/scriptSystem.h:L34-L50`.
- `ScriptInterpreter` отслеживает компоненты по `ComponentHandle` (`TrackedScript`), а не по указателю: `src/engine/coreModule/scripting/scriptInterpreter.h:L30-L36`, `scriptInterpreter.cpp:L25-L55`.
- Hot reload Lua: `ScriptFileWatcher` (зависимости внедряются) + `reloadScript` + `OnReload`/`onReload`; требует `USE_FILE_WATCHER` (только с `USE_EDITOR`): `src/engine/coreModule/scripting/scriptInterpreter.cpp:L124-L141`, `:L195-L209`, `src/engine/coreModule/ecs/systems/scriptSystem.cpp:L149-L168`, `src/engine/scriptModule/scriptFileWatcher.cpp:L18-L88`.
- Колбэки `FileWatcher` исполняются на потоке приложения через `applyUpdate`: `src/engine/coreModule/core/app.cpp:L282-L292`.
- IkigaiScript: подмодуль `3rd/IkigaiScript` (`.gitmodules:L102-L104`), линк `IkigaiScriptCore`: `cmake/Scripting.cmake:L36-L57`, `cmake/IkigaiScript.cmake:L4-L19`.
- `IkigaiScriptComponent` создаёт свою VM и передаёт `owner` и снимок параметров. Ошибка загрузки или вызова переводит VM в `healthy=false`. `src/engine/coreModule/ecs/components/ikigaiScriptComponent.cpp:L68-L78`, `src/engine/scriptModule/ikigaiScriptRuntime.cpp:L206-L246`, `src/engine/scriptModule/ikigaiScriptRuntime.cpp:L278-L330`.
- Hot reload IkigaiScript реализован (`reloadScript`, watcher): `src/engine/coreModule/ecs/components/ikigaiScriptComponent.cpp:L128-L216`.
- `ContextPredicate` - предикаты IkigaiScript для вычисляемых ключей `VariableContext` (только скаляры): `src/engine/scriptModule/contextPredicate.cpp:L19-L68`, потребитель `src/engine/coreModule/ecs/components/variableContextComponent.cpp:L128-L140`.
- Для имени `Controller` Lua использует `/scripts/Controller.lua`, IkigaiScript использует `/scripts/Controller.ik`. Явное расширение `.ikbc` выбирает бинарную загрузку. `src/engine/scriptModule/scriptVfsPath.h:L21-L31`.
- Флаги `USE_LUA`, `USE_IKIGAI_SCRIPT` (ON): `cmake/EngineOptions.cmake:L5-L6`; проверка сцены `validateScriptFeatures` - `src/engine/sceneModule/sceneObjectDescriptor.cpp:L13-L36`, `:L86`.
- `ScriptInterpreter` создаётся в `Core` при `USE_LUA`. Регистрация `ScriptSystem` также условна. `src/engine/coreModule/core/core.cpp:L461-L465`, `src/engine/coreModule/core/core.cpp:L534-L537`.
- См. [[ikbc]] для формата, компиляции и загрузки.
- Lua `base` (открывается в `luaRuntime.cpp:L9`) содержит `dofile`, `loadfile`, `load` (`3rd/lua/lbaselib.c:L506-L534`); движок их не убирает - скрипт может читать файлы и выполнять строки мимо VFS.
- Примеры: `assets/game/scripts/Controller.lua`, `Controller.ik`, `PicaPicaCamera.ik`, `ScriptingSmoke.ik`; `script_assets/` больше нет, скрипты лежат прямо в `assets/game/scripts/`.

## История изменений

После c5ac025c появился общий загрузчик исходника и байткода. Два компонента получили типизированные параметры и `OnInitialize`. Lua копирует значения в `self.parameters`, IkigaiScript предоставляет функции `parameterNumber`, `parameterBool`, `parameterString`. `src/engine/coreModule/ecs/components/scriptParameters.cpp:L14-L67`, `src/engine/coreModule/ecs/systems/scriptSystem.cpp:L113-L128`, `src/engine/coreModule/ecs/components/scriptComponent.cpp:L70-L87`, `src/engine/coreModule/ecs/components/ikigaiScriptComponent.cpp:L68-L78`, `src/engine/coreModule/ecs/components/ikigaiScriptComponent.cpp:L183-L216`.

В локальном рабочем дереве поверх `ebeca4c9` добавлена привязка `PlayerProfile`. Слоты разделяются между скриптами выбранного профиля. `src/engine/coreModule/scripting/ikigaiScriptProfileBinder.cpp:L31-L37`, `src/engine/coreModule/scripting/ikigaiScriptProfileBinder.cpp:L113-L165`.

## Открытые вопросы

- Lua-изоляция: `dofile/loadfile/load` доступны скриптам; для сторонних модов потребуется их отключить.
- Подозрение (сохранилось): `reloadScript` делает `checkOk = ok` и перезаписывает флаг неудачи другого скрипта (`src/engine/coreModule/scripting/scriptInterpreter.cpp:L215`).
- Состояние старой Lua-таблицы при reload не переносится (таблица создаётся заново, `scriptSystem.cpp:L102-L128`).
- `ScriptingSmoke.ik` не подключён ни одной сценой в дереве.
- Связи: [[reflection-manager]], [[ikigai-header-tool]], [[json-views]], [[component-catalog]].
