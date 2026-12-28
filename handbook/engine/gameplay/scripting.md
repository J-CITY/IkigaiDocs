---
title: Скриптинг - Lua (sol2) и IkigaiScript
description: Два опциональных скриптовых рантайма как ECS-компоненты - чистые рантаймы в scriptModule, движковые биндинги в coreModule/scripting, окружение на скрипт, жизненный цикл, hot reload, VFS-пути и флаги сборки
verified_at: ebeca4c9
---

# Скриптинг: Lua (sol2) и IkigaiScript

## 1. Назначение и границы

Скриптинг разделён на два слоя:

- `src/engine/scriptModule/` - **рантаймы без знания об ECS**: `LuaRuntime`, `IkigaiScriptRuntime`, `ContextPredicate`, `ScriptFileWatcher`, помощники путей и текста. Они получают от хоста функции, а не сервисы: `ReadScriptBytes` (читает байты по VFS-пути) и список/фабрику биндингов.
- `src/engine/coreModule/scripting/` - **движковый слой**: `ScriptInterpreter`, биндеры Lua (`Lua*Binder`) и IkigaiScript (`IkigaiScriptBinder`), `scriptResourceHost` (мост к `FileSystem` и `FileWatcher`). Раньше всё это лежало в `scriptModule`.

Модуль даёт два **независимых** скриптовых рантайма, каждый - отдельный ECS-компонент:

- **Lua** через sol2: `ScriptComponent` + `ScriptSystem` + общий `ScriptInterpreter` (один `sol::state` внутри `LuaRuntime` на всё приложение).
- **IkigaiScript** создаёт отдельный интерпретатор для каждого компонента. По умолчанию `Controller` означает `/scripts/Controller.ik`. Для исполнения скомпилированной версии укажите `Controller.ikbc`. `src/engine/coreModule/ecs/components/ikigaiScriptComponent.cpp:L160-L181`, `src/engine/scriptModule/scriptVfsPath.h:L25-L31`.

Что **не** входит: JSON-представления UI со скриптовыми контроллерами (их грузит `imguiViewsModule`, см. [редактор и JSON views](editor.md)), поведенческие деревья ([ai.md](ai.md)). Устройство ECS - E2.2.

!!! info "Вывод"
    У Lua общее состояние VM и отдельное окружение скрипта. У IkigaiScript каждый компонент владеет своей VM. В обоих случаях объекты сцены и сервисы остаются общими.

## 2. Место в архитектуре

```mermaid
flowchart TD
    scene["scene.json<br/>ScriptComponentType / IkigaiScriptComponentType"] --> lc["ScriptComponent"]
    scene --> ic["IkigaiScriptComponent"]
    lc -- "createdEvent" --> si["ScriptInterpreter<br/>(coreModule/scripting, Core владеет)"]
    si --> lr["LuaRuntime<br/>(scriptModule, sol::state)"]
    si --> ss["ScriptSystem::registerToLuaContext"]
    ss --> lr
    lr --> bind["LuaBinder::CallBinders"]
    lr -. "ReadScriptText" .-> host["scriptResourceHost<br/>VFS /scripts/name.lua"]
    ic --> rt["IkigaiScriptRuntime<br/>(на компонент)"]
    rt --> ib["IkigaiScriptBinder<br/>(coreModule/scripting)"]
    rt -. "ReadScriptBytes" .-> host2["scriptResourceHost<br/>VFS /scripts/name.ik или .ikbc"]
    fw["ScriptFileWatcher<br/>(scriptModule)"] --> si
    fw --> ic
```

`Core` создаёт `ScriptInterpreter` только при `USE_LUA`: объект строится рано (`startupInterpreter`, `src/engine/coreModule/core/core.cpp:L534-L537`), чтобы при исключении на старте Lua закрылся до разрушения зависимых членов `Core`, и лишь потом переезжает в поле `scriptInterpreter` (`:L605`, сброс `:L662`). `ScriptSystem` регистрируется под `USE_LUA` в `src/engine/coreModule/core/core.cpp:L461-L465`. Для `IkigaiScriptComponent` отдельной системы нет: его жизненный цикл ведут собственные методы компонента (`onAwake`, `onUpdate` и т.д.).

## 3. Основные типы

| Тип | Файл:строки | Роль |
|---|---|---|
| `LuaRuntime` | `src/engine/scriptModule/luaRuntime.h:L7-L19` | Владеет `sol::state vm` и `sharedBindings`; `loadSource`, `execute` |
| `LuaRuntime::LuaRuntime` | `src/engine/scriptModule/luaRuntime.cpp:L7-L12` | Открывает только `base` и `math`, зовёт функцию-установщик биндингов, запоминает `globals()` |
| `ScriptInterpreter` | `src/engine/coreModule/scripting/scriptInterpreter.h:L15-L53` | Владеет `unique_ptr<LuaRuntime>`, списком `TrackedScript` (handle компонента + `fileWatchHandle`), слушателями `createdEvent`/`destroyedEvent` |
| `ScriptInterpreter::createLuaContextAndBindGlobals` | `src/engine/coreModule/scripting/scriptInterpreter.cpp:L77-L93` | Создаёт `LuaRuntime(readScriptFromVfs, LuaBinder::CallBinders)` и перерегистрирует отслеживаемые скрипты |
| `LuaBinder::CallBinders` | `src/engine/coreModule/scripting/luaBinder.cpp:L18-L25` | Maths, Actor, Component, Globals, Script API |
| `LuaActorBinder` | `src/engine/coreModule/scripting/luaActorBinder.cpp:L25-L29` | `new_usertype<Object>("Object", ...)` с методами и геттерами компонентов |
| `LuaGlobalsBinder` | `src/engine/coreModule/scripting/luaGlobalsBinder.cpp:L195-L207` | Таблицы `Debug`, `Inputs` и другие глобальные привязки |
| `ScriptComponent` | `src/engine/coreModule/ecs/components/scriptComponent.h:L20-L68` | `sol::table object`, `sol::environment scriptEnvironment`, `name`, `loadedVfsPath` |
| `ScriptComponentEvents` | `src/engine/coreModule/ecs/components/scriptComponent.h:L82-L85` | Статические события `createdEvent`/`destroyedEvent` |
| `ScriptSystem` | `src/engine/coreModule/ecs/systems/scriptSystem.h:L18-L50` | Система: колбэки жизненного цикла, `luaCall`, `registerToLuaContext(component, LuaRuntime&)` |
| `ScriptFileWatcher` | `src/engine/scriptModule/scriptFileWatcher.h:L11-L42` | Хаб «нативный путь -> колбэки перезагрузки»; зависимости `ResolvePath` и `Subscribe` **внедряются** конструктором |
| `readScriptFromVfs`, `scriptFileWatcher()` | `src/engine/coreModule/scripting/scriptResourceHost.cpp:L11-L17`, `:L45-L48` | Мост к `FileSystem`/`FileWatcher`; единственный синглтон-хаб watcher'а |
| `IkigaiScriptRuntime` | `src/engine/scriptModule/ikigaiScriptRuntime.h:L14-L44` | Интерпретатор + флаг `healthy`; биндинги подставляет вызывающий через `InstallBindings` |
| `IkigaiScriptBinder` | `src/engine/coreModule/scripting/ikigaiScriptBinder.h:L17-L289` | Регистрирует классы через `vm.newClass`; `Handle` с `alive()` (ссылки скрипта не владеют сущностями) |
| `IkigaiScriptComponent` | `src/engine/coreModule/ecs/components/ikigaiScriptComponent.cpp:L160-L326` | Компонент, сам исполняет жизненный цикл |
| `ContextPredicate` | `src/engine/scriptModule/contextPredicate.cpp:L19-L68` | Предикат-функция IkigaiScript для вычисляемых переменных `VariableContext` (раздел 4.5) |
| `LuaScriptVfsPath` / `IkigaiScriptVfsPath` | `src/engine/scriptModule/scriptVfsPath.h:L21-L31` | Имя скрипта → `/scripts/<name>.lua`, `.ik` или `.ikbc` |
| `ReadScriptBytes` | `src/engine/scriptModule/scriptSource.h:L6-L8` | Читает байты с сохранением нулевых символов. `ReadScriptText` — псевдоним |
| `validateScriptFeatures` | `src/engine/sceneModule/sceneObjectDescriptor.cpp:L13-L36` | Отвергает сцену с компонентом отключённого рантайма |

## 4. Потоки данных и последовательности вызовов

### 4.1 Lua: регистрация скрипта

```mermaid
sequenceDiagram
    participant C as ScriptComponent
    participant I as ScriptInterpreter
    participant S as ScriptSystem
    participant R as LuaRuntime
    participant V as FileSystem (VFS)
    C->>I: createdEvent (setScript)
    I->>I: consider(): capture(handle), уже отслеживается? reloadScript : emplace_back
    I->>S: registerToLuaContext(component, runtime)
    S->>R: loadSource("/scripts/name.lua")
    R->>V: readScriptFromVfs, NormalizeTextInput
    S->>R: execute(source, "@vfsPath", component.scriptEnvironment)
    R->>R: environment(vm, create, sharedBindings), safe_script
    S->>C: object = returned table; object.owner = Object*
    I->>I: attachFileWatch (USE_FILE_WATCHER)
```

1. При активации загруженного объекта `Object::activateLoaded` отправляет `createdEvent`. При добавлении компонента без отсрочки событие отправляет `Object::addComponent`. Смена непустого пути через `setScript` также инициирует регистрацию вне режима редактирования. `src/engine/coreModule/ecs/object.cpp:L140-L154`, `src/engine/coreModule/ecs/object.h:L116-L127`, `src/engine/coreModule/ecs/components/scriptComponent.cpp:L89-L100`, `src/engine/coreModule/scripting/scriptInterpreter.cpp:L58-L69`.
2. `consider` игнорирует компоненты с пустым именем и без живого handle; «захватывает» identity компонента (`ComponentHandle` + слабая ссылка на `ComponentManager`, `capture` `src/engine/coreModule/scripting/scriptInterpreter.cpp:L34-L39`), чистит протухшие записи (`pruneScripts` `:L46-L56`). Если компонент уже отслеживается - `reloadScript`, иначе `emplace_back` и `registerScript` (`:L154-L173`). Отслеживание по handle, а не по сырому указателю, переживает перемещение компонентов в хранилище.
3. `registerToLuaContext` читает файл через `LuaRuntime::loadSource` по `LuaScriptVfsPath` и вызывает `LuaRuntime::execute`: тот создаёт `sol::environment(vm, sol::create, sharedBindings)` и выполняет `safe_script(..., sol::script_pass_on_error, chunkName)` (`src/engine/scriptModule/luaRuntime.cpp:L14-L25`). Имя чанка - `@/scripts/...`; система требует, чтобы чанк вернул ровно одну таблицу (`src/engine/coreModule/ecs/systems/scriptSystem.cpp:L79-L141`).

!!! info "Вывод"
    `sharedBindings = vm.globals()` (`src/engine/scriptModule/luaRuntime.cpp:L11`), а окружение скрипта создаётся с этой таблицей как **fallback**. Значит скрипт читает глобальные биндинги (`Inputs`, `Vector3`...), но его собственные `function Foo()` и `local` оседают в окружении, а не в общих глобалах. Именно поэтому два компонента с одним `GetCount` не конфликтуют. Это следует из sol2-семантики `environment(state, create, parent)`; прямого теста в репозитории не нашёл.

### 4.2 Lua: колбэки жизненного цикла

`ScriptSystem` обходит пул компонентов. Для `OnStart` и трёх обновлений проверяется активность объекта. `luaCall` делает один поиск поля, вызывает функцию с `self` и журналирует ошибку. Пропускаются отсутствующие методы и поля других типов. `src/engine/coreModule/ecs/systems/scriptSystem.cpp:L23-L77`, `src/engine/coreModule/ecs/systems/scriptSystem.h:L34-L50`.

У системы есть методы `onEnable` и `onDisable`. Список фаз их не включает. Система объявляет фазы Awake/Start/FixedUpdate/Update/LateUpdate/Destroy, `mExclusiveBatch = true` и `mWrites` на `ScriptComponent` (`src/engine/coreModule/ecs/systems/scriptSystem.cpp:L13-L21`): то есть скриптовая система не работает параллельно с другими в планировщике (смысл флага - E2.6/tasks).

### 4.3 Lua: hot reload

Если определён `USE_FILE_WATCHER`, `attachFileWatch` вызывает `scriptFileWatcher().watch(vfsPath, ...)` (`src/engine/coreModule/scripting/scriptInterpreter.cpp:L124-L141`); `USE_FILE_WATCHER` включается только вместе с `USE_EDITOR` (`cmake/EngineOptions.cmake:L47-L51`). Хаб сопоставляет **нативный** абсолютный путь (его даёт `FileSystem::getAbsolutePath` через внедрённый `ResolvePath`, `src/engine/coreModule/scripting/scriptResourceHost.cpp:L21-L23`) с набором дескрипторов и один раз подписывается на `FileWatcher` (`src/engine/scriptModule/scriptFileWatcher.cpp:L18-L43`); при `MODIFIED` вызывает копии колбэков вне блокировки (`:L66-L88`).

`reloadScript(tracked, component)` делает: `detachFileWatch` -> `unregisterScript` (обнуляет таблицу и окружение) -> `registerScript` (читает файл заново, снова вешает watch) -> при успехе `invokeOnReload`, который ищет `onReload`, иначе `OnReload` и вызывает его с `self` (`src/engine/coreModule/scripting/scriptInterpreter.cpp:L203-L217`, `src/engine/coreModule/ecs/systems/scriptSystem.cpp:L143-L168`). Новый вход `reloadScriptsAtVfsPath` перезагружает все компоненты, чей путь совпал (`:L219-L233`).

Колбэки `FileWatcher` приходят **не из рабочего потока**: наблюдатель копит события, а `App` вызывает `FileWatcher::applyUpdate()` на потоке приложения, пока сцена не заблокирована для правок (`src/engine/coreModule/core/app.cpp:L282-L292`, комментарий `src/engine/resourceModule/fileWatcher.h:L101`). Поэтому `reloadScript` работает с `sol::state` из главного потока.

!!! warning "Не подтверждено"
    Состояние старой таблицы (поля, например `dragging`) при reload не переносится: таблица создаётся заново из чанка (`scriptSystem.cpp:L102-L128`). Реальный смысл `OnReload` - только «пере-инициализироваться»; сохранить поля можно лишь снаружи таблицы. Отдельного теста на это поведение нет.

### 4.4 IkigaiScript: загрузка и вызов

Исходник `.ik` проходит нормализацию текста и `vm.evaluate`. Бинарный `.ikbc` передаётся напрямую в `runCompiledScriptString`. Выбор зависит от расширения, поэтому ошибка чтения байткода останавливает загрузку. `src/engine/scriptModule/scriptVfsPath.h:L25-L31`, `src/engine/scriptModule/ikigaiScriptLoader.cpp:L9-L26`.

Цель `IkigaiScriptCompiler` создаётся для нативной сборки и исключена из сборки по умолчанию. Компилятор регистрирует имена нативных модулей, чтобы отличить вызов `Inputs.HasFocus()` от метода `owner.GetTransform()`. Реализация функций поступает от хоста при загрузке. `cmake/IkigaiScript.cmake:L22-L30`, `utils/tools/ikigaiScriptCompiler.cpp:L10-L37`, `3rd/IkigaiScript/SimpleScript/Library/bytecode/compiler.cpp:L627-L640`.

При сериализации блок без карты исходного кода получает **IKBC v5**. Если карта есть хотя бы у одной функции, весь блок получает **v6**. Загрузчик принимает версии 1–6, проверяет сигнатуру, размер, структуру и инструкции. `3rd/IkigaiScript/SimpleScript/Library/bytecode/serializer.cpp:L11-L38`, `3rd/IkigaiScript/SimpleScript/Library/bytecode/serializer.cpp:L425-L458`, `3rd/IkigaiScript/SimpleScript/Library/bytecode/verifier.hpp:L6-L10`.

`ensureRuntime` создаёт VM для объекта с непустым путём вне режима редактирования. Компонент передаёт `owner` и снимок параметров. Рантайм устанавливает привязки до чтения файла и запуска скрипта. `src/engine/coreModule/ecs/components/ikigaiScriptComponent.cpp:L68-L78`, `src/engine/coreModule/ecs/components/ikigaiScriptComponent.cpp:L160-L181`, `src/engine/scriptModule/ikigaiScriptRuntime.cpp:L206-L246`.

`callInternal` ищет функцию по имени. Если функция отсутствует, вызов пропускается. Аргументы преобразуются в Int, Float и String. При ошибке `healthy` становится ложным и следующие вызовы пропускаются. `src/engine/scriptModule/ikigaiScriptRuntime.cpp:L278-L330`.

!!! info "Вывод"
    Модель ошибок разная. Lua: ошибка в колбэке логируется, но скрипт остаётся живым и вызывается на следующем кадре (будет спамить лог). IkigaiScript: первая же ошибка «отключает» скрипт до смены `Path` или перезагрузки файла. Для обучения это хороший пример компромисса «fail loud vs fail safe».

Оба языка используют общую часть Script API. Адаптеры проверяют типы аргументов и передают вызов в `InvokeScriptApi`. `src/engine/coreModule/scripting/scriptApiLua.cpp:L64-L83`, `src/engine/coreModule/scripting/scriptApiIkigai.cpp:L63-L83`.

### 4.5 Скрипты-предикаты для `VariableContext`

Третий потребитель IkigaiScript - `ContextPredicate`: свой интерпретатор на предикат, функция находится по имени при создании (отсутствие файла/функции бросает исключение на загрузке), `evaluate` принимает только скаляры `float/int/bool` и возвращает Bool (допускается Int 0/1, так как операторы сравнения IkigaiScript пока возвращают Int) (`src/engine/scriptModule/contextPredicate.cpp:L19-L68`). Предикату **не** передаются владелец, сеттеры компонентов и сервисы сцены. Используется в `VariableContextComponent` для вычисляемых ключей (`src/engine/coreModule/ecs/components/variableContextComponent.cpp:L128-L140`); без `USE_IKIGAI_SCRIPT` создание предиката бросает исключение (`src/engine/scriptModule/contextPredicate.cpp:L33-L38`). Подробнее про контекст - [expressions-variables](../foundation/expressions-variables.md).

## 5. Жизненный цикл ключевых объектов

**ScriptComponent (Lua).** `name` задан дескриптором -> `createdEvent` -> регистрация -> таблица жива до `unregisterFromLuaContext` (`src/engine/coreModule/ecs/systems/scriptSystem.cpp:L143-L147`) или `destroyedEvent` (`unconsider` убирает запись и снимает watch, `scriptInterpreter.cpp:L175-L189`). `destroyLuaContext` снимает все watch и обнуляет таблицы, затем `runtime.reset()`: registry-ссылки должны быть освобождены, пока `sol::state` жив (`scriptInterpreter.cpp:L95-L108`). `refreshAll` = destroy + create, перерегистрирует все известные компоненты (`:L235-L238`).

**IkigaiScriptComponent.** При первом включении или старте вызывается `OnInitialize` до `OnEnable` или `OnStart`. Смена пути сбрасывает флаг инициализации. При успешной перезагрузке того же пути VM создаётся заново, уже пройденные `OnAwake`, `OnEnable` и `OnStart` повторяются по флагам. Если инициализация уже прошла, в конце вызывается `OnReload`. `src/engine/coreModule/ecs/components/ikigaiScriptComponent.cpp:L183-L236`, `src/engine/coreModule/ecs/components/ikigaiScriptComponent.cpp:L237-L289`.

**События.** `OnUpdate` обеспечивает ленивое создание VM. Фиксированное и позднее обновления используют готовую VM. Для активного компонента поддерживаются события триггера, создания prefab, именованные события и `OnAnimationEvent(name, clip, timeSeconds, phase, value, text)`. `src/engine/coreModule/ecs/components/ikigaiScriptComponent.cpp:L290-L326`.

## 6. Практические примеры

Скрипты лежат в `assets/game/scripts/` и попадают в VFS как `/scripts/...` (`Config::USER_ASSETS_PATH = ASSETS_PATH + "game/"`, `src/engine/coreModule/config.h:L22`). Прежних `script_assets/` и копирования из CMake нет: ресурсы живут только в `assets/` и `assets_packs/`.

Lua-контроллер камеры: скрипт возвращает таблицу, `self.owner` выставлен системой.

`assets/game/scripts/Controller.lua:L1-L16`
```lua
local Controller = {
    mouseSensitivity = 0.2,
    previousMouse = Vector2.new(0, 0),
    dragging = false,
}

function Controller:OnDisable()
    self.dragging = false
end

function Controller:OnUpdate(deltaTime)
    if not Inputs.HasFocus() then
        self.dragging = false
        return
    end
    self:HandleMovement(deltaTime)
```

Та же логика на IkigaiScript - состояние в глобальных `var`, `owner` приходит из движка:

`assets/game/scripts/Controller.ik:L1-L12`
```
// One private runtime per IkigaiScriptComponent; owner is supplied by the engine.
var mouseSensitivity = 0.2;
var previousMouse = Vector2(0.0, 0.0);
var dragging = false;

fun OnDisable() { dragging = false; }

fun OnUpdate(deltaTime) {
    if (!Inputs.HasFocus()) { dragging = false; return; }
    var transform = owner.GetTransform();
    var velocity = Vector3(0.0, 0.0, 0.0);
    var forward = transform.GetLocalForward();
```

Пример основных колбэков (`OnAwake`, `OnEnable`, `OnStart`, `OnUpdate`, `OnDisable`, `OnDestroy`, с `Debug.Assert`, `owner.SetTag`): `assets/game/scripts/ScriptingSmoke.ik:L1-L15`. Сцены `scripting-smoke.json`, которая раньше его подключала, в дереве больше нет, ни один JSON сейчас на него не ссылается.

Подключение к сцене - в JSON сцены достаточно ключа типа и `Path` (имя без папки и расширения; `NormalizeScriptVfsPath` добавит `scripts/` и расширение, `src/engine/scriptModule/scriptVfsPath.h:L7-L20`). IkigaiScript, `assets/game/scenes/environment-demo.json:L37-L38`:

```json
          "IkigaiScriptComponentType": "class IKIGAI::ECS::IkigaiScriptComponent",
          "Path": "PicaPicaCamera"
```

Lua использует `Path: Controller` в `assets/engine/scenes/scene.json:L41-L42`. Контроллеры JSON views используют другую привязку `Host` и тот же загрузчик IkigaiScript. `src/engine/imguiViewsModule/scriptViewController.cpp:L241-L257`.

### 6.1 Скомпилировать контроллер на Windows

В уже настроенной нативной сборке из корня проекта выполните две команды.

```powershell
cmake --build build/windows --config Release --target IkigaiScriptCompiler
./build/windows/tools/Release/IkigaiScriptCompiler.exe assets/game/scripts/Controller.ik build/windows/stage/scripts/Controller.ikbc
```

Компилятор создаёт каталог вывода и возвращает 0 при успехе, 2 при ошибке аргументов или расширений, 1 при ошибке компиляции или записи. Включите результат в подключённый контент игры по виртуальному пути `/scripts/Controller.ikbc`. Каталог `stage` сам по себе недоступен загрузчику. Для проверки в копии сцены измените `Path` у компонента на `Controller.ikbc` и сравните управление камерой с исходником. Для перезагрузки пересоберите и обновите именно подключённый бинарный файл. `utils/tools/ikigaiScriptCompiler.cpp:L24-L55`, `src/engine/coreModule/ecs/components/ikigaiScriptComponent.cpp:L128-L149`, `src/engine/scriptModule/scriptVfsPath.h:L25-L31`.

### 6.2 Параметры экземпляра

Сохраните сценарий как `Tag.ik` в каталоге `scripts` монтируемого контента и добавьте компонент в массив `Components` объекта.

```text
fun OnInitialize() {
    owner.SetTag(parameterString("label", "npc"));
}
```

```json
{
  "IkigaiScriptComponentType": "IkigaiScriptComponent",
  "Path": "Tag.ik",
  "Parameters": { "Strings": { "label": "guard" } }
}
```

При первой инициализации ожидается тег `guard`. Без параметра будет `npc`. Для Lua используйте `self.parameters.label` внутри метода таблицы. Числа, флаги и строки задаются в `Numbers`, `Booleans`, `Strings`. Одно имя не может принадлежать двум группам. `src/engine/coreModule/ecs/components/scriptParameters.cpp:L14-L67`, `src/engine/coreModule/ecs/components/ikigaiScriptComponent.cpp:L30-L78`, `src/engine/coreModule/ecs/components/ikigaiScriptComponent.cpp:L183-L188`, `src/engine/coreModule/ecs/systems/scriptSystem.cpp:L113-L128`, `assets/game/scripts/ScriptingSmoke.ik:L2-L4`.

### Локальная доработка профилей игрока

В рабочем дереве поверх `ebeca4c9` добавлена привязка `PlayerProfile` для IkigaiScript. `GetId()` возвращает идентификатор выбранного профиля или пустую строку. `Load(key, fallback)` использует тип значения по умолчанию при чтении. При отсутствии слота или ошибке возвращается `fallback`. `Save(key, value)` принимает Bool, Int, String, конечный Float или массив Float. Ключ длиной 1–64 символа составляют из строчных латинских букв, цифр, `_` и `-`. Размер JSON ограничен 4 МиБ. `src/engine/coreModule/scripting/ikigaiScriptBinder.cpp:L41-L49`, `src/engine/coreModule/scripting/ikigaiScriptProfileBinder.cpp:L18-L37`, `src/engine/coreModule/scripting/ikigaiScriptProfileBinder.cpp:L43-L109`, `src/engine/coreModule/scripting/ikigaiScriptProfileBinder.cpp:L113-L165`.

!!! info "Вывод"
    Для счётчика используйте `PlayerProfile.Load("wins", 0)`. Значение `0.0` запросит Float. Успех `Save` при незавершённой операции означает принятие записи. В частности, Web может завершить синхронизацию позже. В списке модулей компилятора пока нет `PlayerProfile`, поэтому для этой локальной привязки используйте исходник `.ik`. `utils/tools/ikigaiScriptCompiler.cpp:L17-L24`, `src/engine/coreModule/scripting/ikigaiScriptProfileBinder.cpp:L150-L163`.

## 7. Конфигурация

| Параметр | Где | Эффект |
|---|---|---|
| `USE_LUA` (по умолчанию ON) | `cmake/EngineOptions.cmake:L5`, `cmake/Scripting.cmake:L15-L35` | Определение `USE_LUA=<bool>`; линк `lua` и include sol; при OFF из исходников целевой цели вырезаются `scriptComponent`, `scriptSystem`, `coreModule/scripting/lua*Binder`, `scriptInterpreter` через `ikigai_exclude_sources` |
| `USE_IKIGAI_SCRIPT` (по умолчанию ON) | `cmake/EngineOptions.cmake:L6`, `cmake/Scripting.cmake:L36-L57`, `cmake/IkigaiScript.cmake:L4-L30` | Линк `IkigaiScriptCore` (`add_subdirectory(3rd/IkigaiScript/SimpleScript ... EXCLUDE_FROM_ALL)`); при OFF вырезаются `ikigaiScriptComponent`, `ikigaiScriptBinder`, `ikigaiScriptMathsBinder`, `ikigaiScriptRuntime` |
| `USE_FILE_WATCHER` | `cmake/EngineOptions.cmake:L47-L51`, платформенные `CMakeLists.txt` | Без него hot reload отсутствует; опция принудительно OFF без `USE_EDITOR`, определение ставится только при `USE_EDITOR AND USE_FILE_WATCHER` (например `cmake/linux/CMakeLists.txt:L207-L208`) |
| Генерация рефлексии | `cmake/Scripting.cmake:L25,L33,L47,L55` | Сгенерированные `*.generated.cpp` обоих компонентов исключаются вместе с компонентами при отключении рантайма |
| Загрузка сцены | `src/engine/sceneModule/sceneObjectDescriptor.cpp:L13-L36`, `:L86` | `validateScriptFeatures` (рекурсивно по JSON); сцена с отключённым компонентом даёт `runtime_error` |

## 8. Ограничения и типичные ошибки

- Lua открывает только `base` и `math` (`src/engine/scriptModule/luaRuntime.cpp:L9`): нет `string`, `table`, `io`, `os`. Скрипт, использующий `string.format`, упадёт при загрузке. Но библиотека `base` в Lua 5.4 включает `dofile`, `loadfile` и `load` (`3rd/lua/lbaselib.c:L506-L534`), и `sol::lib::base` их открывает: скрипт может прочитать произвольный файл через `dofile`/`loadfile` и выполнить произвольный текст через `load`, минуя VFS и окружение. Движок их не отключает (в `src/` нет ни `dofile`, ни `loadfile`, кроме списка подсветки синтаксиса в `src/engine/editorModule/imguiHelper/TextEditor.cpp:L3183`). Для доверенных скриптов проекта это приемлемо; для сторонних модов это дыра изоляции, которую нужно закрывать (обнулить имена в `vm.globals()` до `sharedBindings`).
- Чанк обязан вернуть таблицу; иначе в лог «missing return expression» и скрипт не активен (`src/engine/coreModule/ecs/systems/scriptSystem.cpp:L113-L140`).
- Опечатка `LogIngo` в списке биндингов сохранена как алиас рядом с `LogInfo` (`src/engine/coreModule/scripting/luaGlobalsBinder.cpp:L198-L199`).
- В `luaCall` ошибка в `OnUpdate` логируется каждый кадр.
- IkigaiScript: `healthy=false` после первой ошибки; восстановление - правка файла при активном watcher или смена `Path`.
- Hot reload Lua не сохраняет поля старой таблицы (см. 4.3).
- Скрипт `ScriptingSmoke.ik` присутствует в `assets/game/scripts/`, но ни сцена, ни тест в дереве на него не ссылаются.

!!! bug "Подозрение"
    `ScriptInterpreter::reloadScript` присваивает `checkOk = ok` (`src/engine/coreModule/scripting/scriptInterpreter.cpp:L215`): успешный reload одного скрипта сбрасывает в `true` флаг, ранее выставленный `false` из-за другого неудавшегося скрипта. Только наблюдение.

При изменении параметров вызовите перезагрузку. Lua копирует параметры в таблицу при регистрации, а IkigaiScript создаёт снимок при установке привязок. `src/engine/coreModule/ecs/systems/scriptSystem.cpp:L113-L128`, `src/engine/coreModule/ecs/components/ikigaiScriptComponent.cpp:L68-L78`, `src/engine/coreModule/ecs/components/ikigaiScriptComponent.cpp:L118-L124`.

## 9. Связанные уроки курса

- [Встраивание скриптов](../../course/c7-gameplay/script-embedding.md) - sol2, окружения, изоляция, модель ошибок.
- [Reflection и кодогенерация](../../course/c1-architecture/reflection-codegen.md) - `IKI_CLASS` и `IkigaiHeaderTool` для компонентов.
- [Корутины](../../course/c1-architecture/coroutines.md) - соседний механизм «пользовательского кода по кадрам».
- Смежные страницы: [Сеть](network.md), [Редактор и JSON views](editor.md).
