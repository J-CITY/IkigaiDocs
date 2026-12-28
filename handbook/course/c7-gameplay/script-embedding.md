---
title: "C7.3 Встраивание скриптовых языков"
description: "Lua через sol2 (стек, окружения, protected calls) и собственный интерпретатор IkigaiScript: AST против байткода, стратегии биндинга, колбэки жизненного цикла, изоляция ошибок, hot reload и цена границы C++/скрипт"
verified_at: ebeca4c9
---

# C7.3 Встраивание скриптовых языков

В движке два независимых скриптовых рантайма: Lua 5.4 через sol2 и собственный язык IkigaiScript. Урок объясняет, что значит «встроить» язык, почему граница C++/скрипт - главное место потери скорости и безопасности, и чем два рантайма движка отличаются в выборе компромиссов. Справочник по компонентам и флагам сборки - страница [Скриптинг](../../engine/gameplay/scripting.md). Предпосылки: ECS-системы и фазы кадра (C1.2), корутины как соседний механизм «пользовательский код по кадрам» (C1.5).

## 1. Задача

C++ хорош для ядра, но плох для итерации геймплея: сборка минуты, падение убивает процесс, дизайнер не пишет C++. Скрипт даёт:

1. **Скорость итерации** - правка файла и hot reload без пересборки.
2. **Изоляцию** - ошибка скрипта не должна ронять кадр.
3. **Данные как код** - поведение объектов задаётся в файле, подключённом к сцене (`assets/engine/scenes/scene.json:L41-L42`).
4. **Песочницу** - моддер видит только то, что движок ему дал.

Цена: каждый переход через границу C++ <-> скрипт стоит дорого, память скрипта и C++ управляется по-разному (GC против владения), а ошибки приходят в рантайме, а не при сборке.

!!! info "Вывод"
    Дизайн встраивания - это набор ответов на четыре вопроса: **как данные пересекают границу** (marshalling), **кто владеет объектами** (lifetime), **что происходит при ошибке** (error isolation), **что происходит при смене кода** (reload). Дальше урок организован ровно по ним.

## 2. Базовые понятия

### 2.1 Embedding и extending

*Extending* - язык (Python) владеет процессом, C++ - модуль. *Embedding* - наоборот: движок владеет процессом и циклом кадра, язык - библиотека внутри. Игровые движки встраивают: тик кадра принадлежит движку, скрипт вызывается колбэками.

### 2.2 Модель стека Lua

Lua C API взаимодействует с VM через **виртуальный стек** `lua_State`. Любое значение (число, строка, таблица, функция, userdata) передаётся через него: C++ кладёт аргументы, вызывает `lua_pcall`, читает результаты, снимает их со стека. Индексы: положительные считают от дна (1 - первый), отрицательные от вершины (-1 - верхний элемент). Инвариант хорошего кода - **баланс стека**: после функции стек такой же, как до неё.

```mermaid
flowchart LR
    cpp["C++ код"] -- "push f, push a, push b" --> st["стек Lua<br/>[f, a, b]"]
    st -- "lua_pcall(2 args, 1 result)" --> vm["VM"]
    vm -- "результат или error object" --> st2["стек: [result]"]
    st2 -- "lua_tonumber(-1); lua_pop" --> cpp
```

Другие понятия C API: **registry** (скрытая таблица для хранения ссылок из C++, `luaL_ref`), **userdata** (блок памяти, управляемый GC, с метатаблицей), **metatable** (таблица методов типа: так C++ класс становится «классом» Lua), **upvalue** (замкнутая переменная функции). Начиная с Lua 5.2 глобальная таблица имён - это upvalue `_ENV` чанка; подменив его, чанк можно выполнить в другом пространстве имён.

!!! abstract "Теория"
    Устройство VM и API: R. Ierusalimschy, «Programming in Lua», 4-е изд., 2016 (разделы о C API и о стеке); Lua 5.4 Reference Manual, раздел 4 «The Application Program Interface»; R. Ierusalimschy, L. H. de Figueiredo, W. Celes, «The Implementation of Lua 5.0», Journal of Universal Computer Science 11(7), 2005 (register-based VM).

### 2.3 sol2

sol2 - шаблонная C++ обёртка над стеком. Ключевые типы, используемые движком:

- `sol::state` - владелец `lua_State`, закрывает его в деструкторе.
- `sol::table`, `sol::object`, `sol::protected_function` - типизированные ссылки на значения в registry.
- `sol::environment` - таблица для `_ENV`; с флагом `sol::create` и родителем делает «наследование имён».
- `new_usertype<T>(...)` - привязка C++ типа: конструкторы, методы, операторы, геттеры.
- `safe_script(..., sol::script_pass_on_error)` - выполнить чанк в защищённом режиме и вернуть результат вместо исключения.

Тип `sol::protected_function_result` содержит либо значения, либо объект ошибки (проверка `valid()`).

### 2.4 Три способа исполнить скрипт

| Способ | Как работает | Скорость | Примеры |
|---|---|---|---|
| **AST interpreter** (tree-walk) | рекурсивный обход дерева выражений | самый медленный, самый простой | jlox, ранние Ruby, IkigaiScript по умолчанию |
| **Bytecode VM** | компиляция в плотный массив опкодов, цикл `switch` | быстрее, компактный кеш-локальный код | Lua, CPython, IkigaiScript (режим Bytecode) |
| **JIT** | трассирование и компиляция в машинный код | максимальная | LuaJIT, V8 |

Lua - register-based VM (5.0+), а байткод IkigaiScript - **stack-based** (опкоды `OP_PUSH_CONST`, `OP_GET_LOCAL`, `OP_CALL` в `3rd/IkigaiScript/SimpleScript/Library/bytecode/opcodes.hpp:L1-L60`).

### 2.5 Стратегии биндинга

1. **Вручную через C API:** `lua_pushcfunction`, `lua_newuserdata`, метатаблицы. Полный контроль, много кода.
2. **Шаблонная рефлексия на лету** (sol2, LuaBridge): тип описывается в C++ по указателям на члены, обёртки порождает компилятор. Именно так сделаны `LuaActorBinder` и `LuaMathsBinder` в движке.
3. **Кодогенерация из заголовков** (SWIG, tolua++, UHT в Unreal): отдельный проход. В движке есть собственный `IkigaiHeaderTool` для рефлексии компонентов, но скриптовые биндеры его **не используют** (в `src/engine/coreModule/scripting/` нет обращений к рефлексии - поиск `IKI_`/`Reflection` пуст).
4. **Универсальный dispatch** (`call("Method", args)` по строке): простота ценой скорости.

## 3. Математика

### 3.1 Бюджет границы

Обозначения: \(M\) - число скриптовых компонентов; \(k\) - число fixed-шагов в кадре (0..8, `kMaxFixedStepsPerFrame = 8`, `src/engine/coreModule/core/app.cpp:L317-L322`); \(c_{call}\) - фиксированная стоимость одного вызова колбэка через границу (поиск метода, push аргументов, `lua_pcall`, разбор результата); \(b_i\) - стоимость тела колбэка \(i\) внутри VM; \(T_{frame}\) - бюджет кадра (16,6 мс на 60 FPS).

Для активных компонентов Lua в модели кадра учитываем `OnUpdate` и `OnLateUpdate` один раз и `OnFixedUpdate` \(k\) раз (`src/engine/coreModule/ecs/systems/scriptSystem.cpp:L55-L77`). Суммарная стоимость:

\[
T_{script} = M\,(2 + k)\,c_{call} + \sum_i b_i \;\le\; \alpha\, T_{frame},
\]

где \(\alpha\) - доля бюджета, отданная скриптам (разумно 0,1-0,2). Следствие: **накладной слой** \(M(2+k)c_{call}\) растёт линейно по числу компонентов и **не зависит от того, делает ли скрипт что-то полезное**. Если \(c_{call} \approx 1\) мкс (допущение для порядка величины, не замер), то \(M = 2000\), \(k=1\) дают 6 мс «впустую». Отсюда практические выводы: не вешать скрипт на то, что умеет компонент, и не вызывать пустые колбэки.

### 3.2 Окружение как цепочка поиска

Окружение \(E\) с родителем \(G\) (глобальные биндинги) - это таблица с метатаблицей \(\{\texttt{\_\_index} = G\}\). Чтение имени \(n\):

\[
\text{lookup}(n) = \begin{cases} E[n], & E[n] \ne \text{nil},\\ G[n], & \text{иначе}, \end{cases}
\]

запись всегда идёт в \(E\) (`__newindex` не задан, поэтому присваивание кладёт в сам \(E\)). Следствие: два скрипта \(E_1, E_2\) с одинаковым `function GetCount()` пишут в разные таблицы и не конфликтуют, а оба читают один и тот же \(G\). Но если \(G[\text{"Inputs"}]\) - таблица, то выражение `Inputs.IsPressed = nil` изменит **общий** объект: окружение изолирует *имена*, а не *граф объектов*.

!!! info "Вывод"
    Это изоляция от случайных коллизий, а не песочница. Чтобы получить песочницу, надо ещё ограничить `G` (не класть опасные функции) и закрыть пути обхода (`getmetatable`, `load`, `dofile`).

### 3.3 Дерево или байткод: оценка

Пусть выражение имеет \(n\) узлов AST. Постфиксный обход дерева даёт ровно порядка \(n\) опкодов стековой машины. Тогда \(T_{ast} \approx n\,c_a\), \(T_{vm} \approx n\,c_b\), где \(c_a\) - стоимость посещения узла (виртуальный вызов, разыменование указателя, потеря кеш-локальности), \(c_b\) - стоимость диспетчеризации одного опкода (индексирование массива байт, переход по таблице). Выигрыш байткода \(\approx c_a/c_b\); он определяется в основном кеш-промахами (узлы AST рассыпаны по куче) и предсказанием переходов, а не числом операций.

!!! abstract "Теория"
    Сравнение tree-walk и bytecode с кодом и замерами: R. Nystrom, «Crafting Interpreters», 2021 (часть II jlox - AST, часть III clox - байткод). Выигрыш зависит от языка и нагрузки; универсального числа нет.

## 4. Алгоритм по шагам

**Загрузка Lua-скрипта и вызов колбэка** (псевдокод; реальные места - раздел 5):

```
register(component):
    src  = readText("/scripts/<name>.lua")          # VFS, нормализация BOM/CRLF
    env  = environment(vm, create, parent = vm.globals())
    res  = vm.safe_script(src, env, pass_on_error, chunkName = "@" + path)
    if not res.valid():  log(error); return fail
    if res has exactly one table result:  component.table = result; table.owner = object
    else: log("missing return expression"); return fail

each frame, for each component, for callback in {Update, FixedUpdate, LateUpdate}:
    f = component.table[callback]
    if f is valid:
        r = protected_call(f, component.table, dt)
        if error: log(error)                        # скрипт остаётся живым
```

**Hot reload:** watcher -> копит события -> `applyUpdate()` на главном потоке -> `detach watch` -> `unregister` (таблица и окружение в nil) -> `register` заново -> `OnReload(self)`.

## 5. Как это сделано в IkigaiEngine

### 5.1 Слои: чистый рантайм и движковые биндинги

`src/engine/scriptModule/` - рантаймы без знания об ECS: они получают функцию-читатель `ReadScriptText` и установщик биндингов (`src/engine/scriptModule/luaRuntime.h:L7-L19`). Биндинги и ECS-компоненты - в `src/engine/coreModule/scripting/` и `coreModule/ecs/`. Результат: рантайм тестируется без движка, а подмена источника скриптов (VFS, файл, строка) не затрагивает ядро. Это внедрение зависимостей на уровне функций, а не синглтонов.

```mermaid
flowchart TD
    sc["ScriptComponent / IkigaiScriptComponent"] --> si["ScriptInterpreter / компонент"]
    si --> rt["LuaRuntime / IkigaiScriptRuntime<br/>(scriptModule)"]
    rt --> read["ReadScriptText -> VFS /scripts/..."]
    rt --> inst["installBindings (coreModule/scripting)"]
    inst --> eng["Object, Transform, Inputs, Debug, ..."]
```

### 5.2 Lua: одно состояние, окружение на скрипт

`src/engine/scriptModule/luaRuntime.cpp:L7-L25`

```cpp
LuaRuntime::LuaRuntime(ReadScriptText& readText, void (*installBindings)(sol::state&))
	: readText(readText) {
	vm.open_libraries(sol::lib::base, sol::lib::math);
	installBindings(vm);
	sharedBindings = vm.globals();
}
// ...
sol::protected_function_result LuaRuntime::execute(const std::string& source, const std::string& chunkName, sol::environment& environment) {
	environment = sol::environment(vm, sol::create, sharedBindings);
	return vm.safe_script(source, environment, sol::script_pass_on_error, chunkName);
}
```

(Фрагмент сокращён: пропущен `loadSource`, строки 14-19.) Реализация совпадает с моделью 3.2: окружение с родителем `sharedBindings`. Открыты только библиотеки `base` и `math` - нет `io`, `os`, `string`, `table`, `package`.

!!! bug "Подозрение"
    Библиотека `base` в Lua 5.4 содержит `dofile`, `loadfile` и `load` (`3rd/lua/lbaselib.c:L509-L514`; версия Lua - 5.4.9, `3rd/lua/lua.h:L19-L24`). Значит скрипт по-прежнему может читать произвольные файлы и исполнять строки, что противоречит «песочнице без `io`/`os`». Отдельно: `string` не открыта, поэтому привычный `string.format` в скрипте недоступен (это отмечено на странице [Скриптинг](../../engine/gameplay/scripting.md)). Закрытие `dofile`/`loadfile` не проверялось; вердикт зависит от модели угроз (свои скрипты или моды).

Привязки через `new_usertype` по указателям на члены и лямбдам:

`src/engine/coreModule/scripting/luaActorBinder.cpp:L25-L29`

```cpp
	p_luaState.new_usertype<Object>(
		"Object",
		/* Methods */
		"GetName", &Object::getName, "SetName", &Object::setName, "GetTag", &Object::getTag, "GetChildren", &Object::getChildren, "SetTag",
		&Object::setTag, "GetID", &Object::getID, "GetParent", &Object::getParent, "SetParent", &Object::setParent, "DetachFromParent",
```

Геттеры компонентов возвращают **сырые указатели**: `GetTransform` -> `TransformComponent*` (`src/engine/coreModule/scripting/luaActorBinder.cpp:L35-L37` с лямбдой, возвращающей `.get()`), а `owner` кладётся в таблицу скрипта как `component.obj.getPtr()` (`src/engine/coreModule/ecs/systems/scriptSystem.cpp:L115`).

!!! bug "Подозрение"
    Сырой указатель, сохранённый скриптом в поле (`self.cached = owner:GetTransform()`), переживёт уничтожение объекта: Lua GC не знает о владении ECS. Сам `owner` обнуляется при снятии регистрации (таблица -> nil), но произвольные ссылки, взятые у объекта и хранимые между кадрами, не защищены. Воспроизведения нет; сравните с IkigaiScript в 5.5.

### 5.3 Lua: вызов колбэка и ошибки

`src/engine/coreModule/ecs/systems/scriptSystem.h:L38-L49`

```cpp
		auto& object = component.getTable();
		if (object.valid()) {
			const sol::object callback = object[functionName];
			if (callback.get_type() == sol::type::function) {
				sol::protected_function pfr = callback;
				auto pfrResult = pfr.call(object, std::forward<Args>(args)...);
				if (!pfrResult.valid()) {
					sol::error err = pfrResult;
					LOG_ERROR << (err.what());
				}
			}
		}
```

Что здесь важно:

1. `protected_function` + проверка `valid()` - это `lua_pcall` по сути: ошибка не выходит за границу, а превращается в запись лога. Скрипт остаётся живым и **будет вызван на следующем кадре снова**: ошибка в `OnUpdate` спамит лог каждый кадр.
2. Метод извлекается один раз по строковому ключу. Полученный `sol::object` проверяется на тип `function`. Для отсутствующего метода остаётся стоимость поиска.
3. Система обходит пул, проверяя активность объекта для обновлений. `mExclusiveBatch = true` и `mWrites` задают ограничения для планировщика. `src/engine/coreModule/ecs/systems/scriptSystem.cpp:L13-L21`, `src/engine/coreModule/ecs/systems/scriptSystem.cpp:L55-L77`.

!!! info "Вывод"
    Улучшение, согласующееся с правилом проекта «разрешать имена при загрузке»: после `registerToLuaContext` кэшировать `sol::protected_function` для каждого из восьми колбэков (или `nullopt`, если метода нет). Тогда отсутствующий метод стоит одну проверку `optional`, а присутствующий - вызов без строкового поиска. Не реализовано; выигрыш не измерен.

### 5.4 Lua: чанк, который возвращает таблицу

Протокол: скрипт-файл исполняется в окружении и **обязан вернуть одну таблицу**; система делает её «объектом» компонента и добавляет поле `owner`:

`src/engine/coreModule/ecs/systems/scriptSystem.cpp:L113-L127`

```cpp
	if (result.return_count() == 1 && result[0].is<sol::table>()) {
		object = result[0];
		object["owner"] = component.obj.getPtr();
		auto parameters = sol::state_view(object.lua_state()).create_table();
		const auto& values = component.getParameters();
		for (const auto& [name, value] : values.Numbers) {
			parameters[name] = value;
		}
		for (const auto& [name, value] : values.Booleans) {
			parameters[name] = value;
		}
		for (const auto& [name, value] : values.Strings) {
			parameters[name] = value;
		}
		object["parameters"] = std::move(parameters);
```

Это шаблон «модуль как класс»: состояние скрипта - поля таблицы (`mouseSensitivity`, `dragging` в `assets/game/scripts/Controller.lua:L1-L16`), методы - функции с `self`. Он естественно ложится на колбэки жизненного цикла `OnAwake`, `OnStart`, `OnEnable`, `OnDisable`, `OnDestroy`, `OnUpdate`, `OnFixedUpdate`, `OnLateUpdate` (аналог `MonoBehaviour` в Unity).

### 5.5 IkigaiScript: интерпретатор на компонент

Каждый `IkigaiScriptComponent` создаёт собственный `IkigaiScriptRuntime`. Движок вставляет `owner` и функции чтения параметров. Обработчик ищется по имени в глобальной области. `src/engine/coreModule/ecs/components/ikigaiScriptComponent.cpp:L68-L78`, `src/engine/coreModule/ecs/components/ikigaiScriptComponent.cpp:L160-L181`.

`src/engine/scriptModule/ikigaiScriptRuntime.cpp:L278-L287`

```cpp
void IkigaiScriptRuntime::callInternal(const char* method, std::initializer_list<Argument> arguments) {
	if (!healthy) {
		return;
	}
	auto& functions = state->vm.getGlobalScope()->functions;
	auto it = functions.find(method);
	if (it == functions.end()) {
		return;
	}
	auto fn = it->second;
```

После поиска рантайм преобразует аргументы и вызывает `callFunction`. Исключение или диагностический флаг VM переводят компонент в `healthy = false`. Восстановление требует повторной загрузки. `src/engine/scriptModule/ikigaiScriptRuntime.cpp:L293-L330`.

Безопасность ссылок: биндер IkigaiScript хранит для каждой ссылки на объект `Handle` с функцией `alive()` и `weak_ptr` (`src/engine/coreModule/scripting/ikigaiScriptBinder.h:L23-L30`); обращение к уничтоженному объекту бросает `Object has been destroyed` / `Engine reference has expired` (`:L155-L170`). То есть на границе проверяется время жизни - в отличие от сырых указателей Lua-биндеров.

Исходник `.ik` проходит нормализацию текста и `vm.evaluate`. Бинарный `.ikbc` передаётся напрямую в `runCompiledScriptString`. Выбор зависит от расширения, поэтому ошибка чтения байткода останавливает загрузку. `src/engine/scriptModule/scriptVfsPath.h:L25-L31`, `src/engine/scriptModule/ikigaiScriptLoader.cpp:L9-L26`.

Цель `IkigaiScriptCompiler` создаётся для нативной сборки и исключена из сборки по умолчанию. Компилятор регистрирует имена нативных модулей, чтобы отличить вызов `Inputs.HasFocus()` от метода `owner.GetTransform()`. Реализация функций поступает от хоста при загрузке. `cmake/IkigaiScript.cmake:L22-L30`, `utils/tools/ikigaiScriptCompiler.cpp:L10-L37`, `3rd/IkigaiScript/SimpleScript/Library/bytecode/compiler.cpp:L627-L640`.

При сериализации блок без карты исходного кода получает **IKBC v5**. Если карта есть хотя бы у одной функции, весь блок получает **v6**. Загрузчик принимает версии 1–6, проверяет сигнатуру, размер, структуру и инструкции. `3rd/IkigaiScript/SimpleScript/Library/bytecode/serializer.cpp:L11-L38`, `3rd/IkigaiScript/SimpleScript/Library/bytecode/serializer.cpp:L425-L458`, `3rd/IkigaiScript/SimpleScript/Library/bytecode/verifier.hpp:L6-L10`.

!!! info "Вывод"
    Вызов `Inputs.HasFocus()` требует разрешить имя модуля. Вызов `owner.GetTransform()` требует вычислить объект и передать его методу. Одинаковая точка в синтаксисе скрывает разные операции VM. При добавлении нативного модуля проверьте список имён в компиляторе и привязку хоста.

!!! warning "Не подтверждено"
    Будет ли режим `Bytecode` быстрее для скриптов движка, не измерялось, как и то, проходят ли все скрипты `assets/game/scripts/*.ik` в этом режиме. Теоретическая оценка выигрыша - раздел 3.3.

### 5.6 Два рантайма: сравнение

| Критерий | Lua (sol2) | IkigaiScript |
|---|---|---|
| Состояний VM | одно на приложение | по одному на компонент |
| Изоляция скриптов | окружение (`_ENV`) | отдельная VM, общие сервисы |
| Память | дёшево | дороже на каждый компонент |
| Ссылки на объекты движка | сырые указатели | `Handle` + `alive()` |
| Ошибка в колбэке | лог, скрипт жив | `healthy = false`, скрипт выключен |
| Hot reload | новое окружение, поля теряются, `OnReload` | пересоздание `State`, повтор пройденных `OnAwake/OnEnable/OnStart`, затем `OnReload` после инициализации |
| Реализация VM | Lua 5.4.9, C, register VM | AST (по умолчанию) + stack bytecode |

### 5.7 Hot reload

Файловый watcher копит события, а `App` применяет их на **главном потоке** (`FileWatcher::applyUpdate`, `src/engine/coreModule/core/app.cpp:L282-L292`): поэтому `sol::state` не трогается из чужого потока. Для Lua `reloadScript` делает `detachFileWatch -> unregisterScript -> registerScript -> invokeOnReload` (`src/engine/coreModule/scripting/scriptInterpreter.cpp:L203-L217`). Таблица создаётся заново из чанка, поэтому **поля старого объекта теряются**; `OnReload` - только повод пере-инициализироваться.

!!! abstract "Теория"
    Для сохранения состояния при reload используют: (1) вынос состояния в C++ (ECS-компоненты), скрипт - чистая логика; (2) сериализацию полей старой таблицы и их повторное применение (Unreal «hot reload», Unity `ISerializationCallbackReceiver`); (3) патч функций на месте (замена upvalue-значений в существующих closure, приём в Lua-фреймворках типа Lume/LÖVE). Первый вариант - самый надёжный.

!!! bug "Подозрение"
    `ScriptInterpreter::reloadScript` присваивает `checkOk = ok` (`src/engine/coreModule/scripting/scriptInterpreter.cpp:L215`): успешный reload одного скрипта сбрасывает флаг, ранее выставленный `false` другим неудавшимся скриптом. Наблюдение, не вердикт.

У IkigaiScript смена пути сбрасывает инициализацию. При повторной загрузке того же пути после успешной инициализации движок вызывает `OnReload` и пропускает повторный `OnInitialize`. Новая VM получает свежие глобальные переменные. `src/engine/coreModule/ecs/components/ikigaiScriptComponent.cpp:L183-L236`, `src/engine/scriptModule/ikigaiScriptRuntime.cpp:L206-L219`.

### 5.8 Исключения через границу

На Windows, Linux, macOS и iOS движок собирается с `SOL_EXCEPTIONS_SAFE_PROPAGATION=1` (`cmake/windows/CMakeLists.txt:L230`), а на Web - с `SOL_NO_EXCEPTIONS=1` (`cmake/web/CMakeLists.txt:L167`); библиотека `lua` собирается из `.c` файлов как статическая C-библиотека (`cmake/windows/CMakeLists.txt:L142-L146`).

!!! warning "Не подтверждено"
    Как задумано в sol2: при `SOL_EXCEPTIONS_SAFE_PROPAGATION` C++ исключение, выброшенное в привязанной функции, **не перехватывается** sol2 и проходит через Lua-фреймы. Для Lua, скомпилированного как C, ошибки реализованы на `longjmp`, а раскрутка C++-исключения через C-фреймы формально не определена стандартом (на практике зависит от ABI/платформы). Бросают ли привязанные функции движка исключения (например, `ServiceManager::Get` при отсутствии сервиса) и что происходит в этом случае, не проверялось; это стоило бы сделать в `testModule/`.

## 6. Стоимость

- **Вызов Lua-колбэка:** \(c_{call}\) = один поиск по строковому ключу + `lua_pcall` + разбор результата (3.1, 5.3). Масштабируется как \(M(2+k)\). Не измерялось.
- **Привязки `Vector3` и др.:** `new_usertype<Vector3f>` с конструкторами и операторами (`src/engine/coreModule/scripting/luaMathsBinder.cpp:L27-L34`): значения-объекты создаются как userdata под управлением GC; тяжёлая математика в `OnUpdate` порождает мусор и давление на GC общего состояния (одно `sol::state` для всех скриптов).
- **Память:** Lua - одно состояние (дёшево); IkigaiScript - интерпретатор на компонент (`State` с `ValuePool` и глобальной областью, `3rd/IkigaiScript/SimpleScript/Library/ikigaiScript.h:L70-L80`), стоимость растёт с числом компонентов.
- **Старт.** Для `.ik` нужны чтение, нормализация и разбор текста. Для `.ikbc` нужны чтение, десериализация, проверка и исполнение. При загрузке каждого компонента создаётся новое состояние. `src/engine/scriptModule/ikigaiScriptRuntime.cpp:L206-L246`, `src/engine/scriptModule/ikigaiScriptLoader.cpp:L9-L26`.
- Оценки в этой главе модельные. В редакторской сборке рантайм создаёт `ExecutionTrace` при загрузке и вызове. `src/engine/scriptModule/ikigaiScriptRuntime.cpp:L209-L228`, `src/engine/scriptModule/ikigaiScriptRuntime.cpp:L287-L307`.

## 7. Альтернативы и современная практика

!!! abstract "Теория"
    1. **LuaJIT** - JIT для Lua 5.1/2.1: FFI вызывает C функции без биндингов, скорость близка к C на числовом коде; ограничения - архитектуры (нет iOS JIT) и застывшая версия языка. Автор M. Pall; документация luajit.org.
    2. **Luau** (Roblox) - форк Lua с типами, песочницей и оптимизированным VM; выделенный `lua_State` на скрипт.
    3. **C# в Unity (Mono/IL2CPP)**, **Blueprint в Unreal**, **GDScript в Godot** - скрипт-язык тесно связан с редактором и рефлексией движка; границу C++/скрипт скрывает кодогенерация, а не ручные биндеры.
    4. **WebAssembly как скриптовый рантайм** (WAMR, Wasmtime, wasm3): песочница по построению, языки на выбор, граница - линейная память и импорт/экспорт функций; цена - сериализация данных на границе.
    5. **Эффективная граница:** кэшировать ссылки на функции, передавать «толстые» вызовы вместо «тонких» (один вызов `MoveAll(list)` вместо тысячи `Move(id)`), держать горячие циклы в C++; **ECS-подход**: скрипт работает с данными компонентов пачками (data-oriented scripting).
    6. **Корутины как модель скрипта:** вместо `OnUpdate` с флагами состояния - `yield`-подобные последовательности (Lua coroutines, Unity coroutines, IkigaiScript имеет coroutines и `OP_YELD`, `3rd/IkigaiScript/SimpleScript/Library/bytecode/opcodes.hpp:L1-L60`). В движке для C++ есть собственные [корутины](../c1-architecture/coroutines.md).

**Что рекомендую для обучения.** Реализуйте мини-рантайм вокруг Lua на «голом» C API (без sol2) для одной функции `OnUpdate(self, dt)` и сравните число строк и поведение при ошибках с `luaCall`. После этого шаблоны sol2 перестанут быть магией, а границы потери скорости станут очевидны.

## 8. Упражнения

1. **На бумаге (модель).** Для \(M = 500\) компонентов, \(k = 2\) fixed-шагов и \(c_{call} = 0{,}5\) мкс посчитайте накладной слой \(T_{script}\) без тел колбэков и долю от 16,6 мс. При каком \(M\) эта доля превысит 10%? Как изменится ответ, если кэшировать функции (задайте новую стоимость вызова 0,4 мкс)?
2. **Окружения.** Два скрипта объявляют `function Foo() return 1 end` и `function Foo() return 2 end`, оба читают `Debug.Log`. Объясните по формуле 3.2, почему конфликта нет, и приведите пример кода, при котором один скрипт сломает другой (подсказка: запись в таблицу из родительского окружения).
3. **Эксперимент в `testModule/` (без правки движка).** Напишите временный драйвер: создайте `sol::state`, откройте `base`+`math`, выполните чанк с `return dofile("assets/game/scripts/Controller.lua")` (или `load`) в `sol::environment` с родителем `vm.globals()`. Подтвердите или опровергните подозрение из 5.2. Затем замерьте `protected_function::call` для пустого метода таблицы 1 млн раз с поиском по строке и с кэшированной функцией; сравните с моделью 3.1. Драйвер в репозиторий не коммитить.
4. **Ошибки.** В обоих рантаймах колбэк `OnUpdate` бросает ошибку на каждом кадре. Опишите, что увидит пользователь в логе через 1000 кадров в Lua и в IkigaiScript, и предложите политику «N ошибок подряд -> отключить скрипт» с логом первой ошибки и счётчика. Куда её встроить с минимальными изменениями?

## См. также

- [Скриптинг: Lua (sol2) и IkigaiScript](../../engine/gameplay/scripting.md) - справочник: компоненты, VFS-пути, флаги сборки, hot reload.
- [Выражения и переменные](../../engine/foundation/expressions-variables.md) - `ContextPredicate`: третий потребитель IkigaiScript.
- [Окно, ввод и InputActions](../../engine/core/input.md) - `Inputs.*` в Lua и IkigaiScript.
- [AI: behavior tree](../../engine/gameplay/ai.md) - соседний способ описывать поведение данными.
- Курс: [Корутины](../c1-architecture/coroutines.md), [Reflection и кодогенерация](../c1-architecture/reflection-codegen.md); [C7.1 Behavior trees](behavior-trees.md), [C7.2 Input action mapping](input-actions.md).
