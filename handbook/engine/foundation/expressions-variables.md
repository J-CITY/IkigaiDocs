---
title: Выражения и переменные
description: Expression (компиляция и вычисление), StateMachineInstance::select, VariableSchema и VariableContext (двойная буферизация, версии, инвалидация зависимостей), legacy Environment
verified_at: 3d53a5a6
---

# Выражения и переменные

## 1. Назначение и границы

Страница описывает «маленький язык условий» и хранилище данных, на котором он работает:

- **`DATA::Expression`** - дерево операций над `Float`, `Int`, `Bool`, `Vector3`; компилируется из JSON один раз, потом исполняется по индексам слотов.
- **`DATA::StateMachineInstance::select`** - выбор перехода конечного автомата по приоритетам и условиям-выражениям.
- **`DATA::VariableSchema` / `VariableContext`** - типизированный набор переменных с версиями, вычисляемыми значениями и снимком (snapshot).
- **`UTILS::Environment`** - более старое хранилище параметров, которое ещё используется графом состояний анимации.

Потребители: деревья поведения ([E7.1](../gameplay/ai.md)), граф состояний скелетной анимации ([E6.5](../simulation/animation.md)), навигация/traversal. Сами деревья поведения и анимационные графы здесь разбираются только в части использования выражений.

!!! abstract "Теория"
    Вычисляемые переменные с автоматической инвалидацией зависимых - это *dirty-flag / pull-based reactive evaluation* (как ячейки в электронной таблице, `computed` в Vue или запросы в salsa/Adapton). Разметка зависимостей позволяет пересчитывать только затронутое и при этом лениво: значение вычисляется при чтении. Для выражений используется классическая схема «компиляция дерева в плоский массив узлов в post-order и интерпретатор по индексам»; обзор - Nystrom, *Crafting Interpreters* (2021), главы о bytecode-интерпретаторе.

## 2. Место в архитектуре

```mermaid
flowchart TD
    JSON["JSON: Operation-дерево<br/>или legacy-массив [op, ...]"] --> EC["Expression::compile<br/>(типы, глубина, символы)"]
    VS["VariableSchema::compile<br/>(readDescriptor, строгая форма)"] --> SYM["Symbols: имя -> slot + тип"]
    SYM --> EC
    EC --> EV["Expression::evaluate(read)"]
    VS --> VC["VariableContext<br/>mCurrent / mSnapshot / versions"]
    VC -->|"read(slot)"| EV
    EV -->|"Computed ключи"| VC
    BT["Blackboard + BehaviorTreeInstance<br/>(ExpressionCondition)"] --> VC
    SG["SkeletalStateGraphComponent<br/>(читает snapshot)"] --> VC
    SG --> ENV["UTILS::Environment<br/>(параметры графа)"]
    ENV --> SM["StateGraphRuntime<br/>StateMachineInstance::select"]
    EV --> SM
```

Порядок в кадре (fixed-шаг) теперь задаёт не жёсткая последовательность вызовов в `Scene`, а граф зависимостей систем фазы `FinishFixedUpdate`: `Scene::finishFixedUpdate` лишь запускает фазу (`src/engine/sceneModule/scene.cpp:L243-L247`), а системы регистрируются в `src/engine/coreModule/ecs/sceneSimulationHost.cpp:L138-L153` с явным «после»: `BehaviorTree.ApplyCommands`, затем (при `USE_PHYSICS_3D`) `Character.FixedUpdate`, затем `VariableContext.Update` (публикация контекста), затем `BehaviorTree.Update`, затем `SkeletalStateGraph.Update`. То есть к моменту, когда дерево поведения и граф анимации читают контекст, снимок уже опубликован; комментарий в коде объясняет порядок тем, что привязки свойств могут указывать на произвольные компоненты (`src/engine/coreModule/ecs/sceneSimulationHost.cpp:L138`).

## 3. Основные типы

| Тип | Файл:строки | Роль |
|---|---|---|
| `ValueType`, `Value` | `src/engine/utilsModule/expressions/expression.h:L11-L12` | `Float, Int, Bool, Vector3, EntityRef`; `Value` - `std::variant` в том же порядке |
| `Op` | `src/engine/utilsModule/expressions/expression.h:L18-L45` | 26 опкодов: константа, переменная, логика, сравнения, арифметика, векторные |
| `Symbol`, `Symbols` | `src/engine/utilsModule/expressions/expression.h:L46-L50` | `имя -> {slot, type}` - таблица разрешения при компиляции |
| `Expression` | `src/engine/utilsModule/expressions/expression.h:L54-L76` | Плоский `vector<Node>`, `compile`, `evaluate`, `type`, `dependencies` |
| `LiteralDescriptor`, `ExpressionDescriptor` | `src/engine/utilsModule/expressions/expressionDescriptor.h:L6-L39` | serdepp-описание дерева (рекурсивное) |
| `Expression::compile(json)` | `src/engine/utilsModule/expressions/expression.cpp:L74-L119` | Приём legacy-массивов и объектов |
| `Expression::compile(descriptor)` | `src/engine/utilsModule/expressions/expression.cpp:L135-L216` | Проверка типов, число аргументов, post-order |
| `Expression::run` | `src/engine/utilsModule/expressions/expression.cpp:L217-L308` | Рекурсивный интерпретатор |
| `StateTransition`, `StateMachineDefinition` | `src/engine/utilsModule/expressions/stateMachine.h:L6-L18` | Рёбра автомата |
| `StateMachineInstance::select` | `src/engine/utilsModule/expressions/stateMachine.h:L26-L53` | Выбор перехода |
| `VariableKeyDescriptor`, `VariableSchemaDescriptor` | `src/engine/utilsModule/variables/variableContext.h:L9-L33` | Описание ключей схемы |
| `VariableSchema` | `src/engine/utilsModule/variables/variableContext.h:L34-L43` | Скомпилированная схема |
| `VariableContext` | `src/engine/utilsModule/variables/variableContext.h:L44-L81` | Рантайм-экземпляр |
| `EntityRef` | `src/engine/utilsModule/variables/entityRef.h:L6-L12` | Слабая ссылка на сущность с проверкой живости |
| `Environment` | `src/engine/utilsModule/environment.h:L9-L86` | Legacy-хранилище параметров |

## 4. Потоки данных и последовательности вызовов

### 4.1 Выражение: от JSON к узлам

Вход бывает в двух формах (`src/engine/utilsModule/expressions/expression.cpp:L74-L119`).

**Форма 1 - дескриптор** (объект): `ExpressionDescriptor{Operation, Variable, Constant, Arguments}` (`src/engine/utilsModule/expressions/expressionDescriptor.h:L25-L39`); десериализуется serdepp (`src/engine/utilsModule/expressions/expression.cpp:L85-L88`). Имена операций - идентификаторы enum `Op` (serdepp приводит enum через `magic_enum`, `3rd/serdepp/include/serdepp/serializer.hpp:L99-L111`).

**Форма 2 - legacy-массив** (`src/engine/utilsModule/expressions/expression.cpp:L83-L117`): строка - это имя переменной; число или `bool` - константа (`int` выделяется отдельно от `float`); массив `["op", arg1, ...]` - операция из таблицы `ops` (`src/engine/utilsModule/expressions/expression.cpp:L76-L82`: `and or not == != < <= > >= + - * / abs min max clamp if length horizontalLength dot x y z`). Вложенность ограничена: `check(depth < 64, ...)` (`src/engine/utilsModule/expressions/expression.cpp:L84`).

Формы смешиваются через общий «декодер», возвращающий `ExpressionDescriptor`, поэтому во всех потребителях дальше работает только `compile(const ExpressionDescriptor&, const Symbols&)` (`src/engine/utilsModule/expressions/expression.cpp:L118`).

Компиляция (`src/engine/utilsModule/expressions/expression.cpp:L135-L216`) обходит дерево рекурсивно и добавляет узлы в `result.nodes` **после** обработки аргументов (post-order), возвращая индекс узла; корень - последний (`src/engine/utilsModule/expressions/expression.cpp:L214`). Для операции проверяется:

- **Число аргументов**: `and/or` - от 2 до 32, унарные (`not abs length horizontalLength x y z`) - 1, `clamp` и `if` - 3, остальные - 2 (`src/engine/utilsModule/expressions/expression.cpp:L153-L176`).
- **Типы** (`src/engine/utilsModule/expressions/expression.cpp:L182-L209`): логика требует `Bool`; равенство - одинаковые типы или оба числовых, векторы сравнивать нельзя («vector equality needs explicit tolerance»); `if` - условие `Bool`, ветви одного типа либо обе числовые (результат `Float`); векторные операции требуют `Vector3` и возвращают `Float`; арифметика и сравнения - числа, результат сравнений `Bool`.
- **Переменные**: имя разрешается через `Symbols` в `slot`; неизвестное имя - ошибка «unknown variable»; `EntityRef` в числовых выражениях запрещён (`src/engine/utilsModule/expressions/expression.cpp:L140-L147`).
- **Константы**: `LiteralDescriptor::value()` проверяет конечность чисел (`src/engine/utilsModule/expressions/expression.cpp:L120-L134`).

Все ошибки - `std::runtime_error("Expression: ...")` (`src/engine/utilsModule/expressions/expression.cpp:L11-L15`). После компиляции исполнение не знает ни имён, ни JSON: только `Op`, тип и номер слота (`src/engine/utilsModule/expressions/expression.h:L52`, комментарий «Authoring names and JSON are resolved once; execution only uses opcodes and slots»).

Пример (иллюстрация). Выражение `["and", [">", "Speed", 0.1], ["not", "Jumping"]]` при символах `Speed: Float`, `Jumping: Bool` даёт массив узлов:

| idx | Op | тип | аргументы |
|---|---|---|---|
| 0 | Variable `Speed` | Float | - |
| 1 | Constant `0.1` | Float | - |
| 2 | Greater | Bool | 0, 1 |
| 3 | Variable `Jumping` | Bool | - |
| 4 | Not | Bool | 3 |
| 5 | And (корень) | Bool | 2, 4 |

`dependencies()` вернёт слоты `Speed` и `Jumping` в порядке первого появления (`src/engine/utilsModule/expressions/expression.cpp:L309-L317`).

### 4.2 Вычисление

`Expression::evaluate(read)` вызывает `run(root, read)` (`src/engine/utilsModule/expressions/expression.h:L69-L71`). `read` - любая функция `size_t slot -> Value`; благодаря ей одно скомпилированное выражение работает над `VariableContext`, над `Blackboard`, над параметрами графа анимации. Особенности `run` (`src/engine/utilsModule/expressions/expression.cpp:L217-L308`):

- `Variable`: проверка `typeOf(v) == n.type`, иначе «runtime variable type changed» (`src/engine/utilsModule/expressions/expression.cpp:L224-L227`) - защита от подмены схемы.
- `And`/`Or` - **короткое замыкание** по аргументам (`src/engine/utilsModule/expressions/expression.cpp:L229-L242`); `Select` вычисляет только выбранную ветвь (`src/engine/utilsModule/expressions/expression.cpp:L245-L248`).
- Арифметика проходит через `finite()` (`src/engine/utilsModule/expressions/expression.cpp:L19-L22`): NaN или Inf вызывают исключение «non-finite value».
- Деление: если `|y| <= 1e-5`, возвращается `0` вместо ошибки (`src/engine/utilsModule/expressions/expression.cpp:L278-L281`).
- Сравнения `< <= > >=` выполняются в `double`, равенство `Int`-`Int` - по `int`, остальное по `float` (`src/engine/utilsModule/expressions/expression.cpp:L249-L271`).
- `Clamp(x, lo, hi) = max(lo, min(hi, x))` (`src/engine/utilsModule/expressions/expression.cpp:L288-L289`).

!!! info "Вывод"
    Интерпретатор - рекурсивный обход по индексам с `std::function` для чтения (косвенный вызов на каждую переменную) и `std::variant` для значений. Для сотен выражений в кадр это дёшево, для горячих циклов (тысячи агентов) стоит смотреть на стоимость `std::function` и копирования `Value`. Измерений в репозитории для этого слоя не найдено.

### 4.3 `StateMachineInstance::select`

Класс не знает про скелеты, физику, ввод и ECS (в `StateTransition` вместо прежнего `json metadata` теперь `consumeSlots` и `displayText`, `src/engine/utilsModule/expressions/stateMachine.h:L12-L13`; комментарий `src/engine/utilsModule/expressions/stateMachine.h:L19`). Функция `select(definition, locked, read)` возвращает указатель на выбранное ребро или `nullptr` (`src/engine/utilsModule/expressions/stateMachine.h:L26-L53`). Правила `consider(edge, any)`:

1. Для рёбер `anyState`: если `locked` и ребро не `force` - пропуск (`src/engine/utilsModule/expressions/stateMachine.h:L30-L32`).
2. Если идёт смешивание (`mBlendTime < mBlendDuration`) и ребро не `interrupt` - пропуск (`src/engine/utilsModule/expressions/stateMachine.h:L33-L35`).
3. Обычное ребро к текущему состоянию пропускается (`src/engine/utilsModule/expressions/stateMachine.h:L36-L38`).
4. Ребро выигрывает, если его `priority` **строго больше** текущего лучшего и условие истинно (`src/engine/utilsModule/expressions/stateMachine.h:L39-L42`).

Сначала рассматриваются рёбра из текущего состояния (по порядку), затем `anyState` (`src/engine/utilsModule/expressions/stateMachine.h:L44-L51`). Условие вычисляется только для рёбер, прошедших фильтры и приоритет (порядок в `&&`), так что дорогие выражения не считаются зря.

Пример трассировки (иллюстрация). Состояние `Idle`; рёбра из `Idle`: `A -> Run` (priority 1, `Speed > 0.1` - истинно), `B -> Jump` (priority 5, `Jump` - истинно); `anyState`: `Hit` (priority 10, истинно, не `force`).

| Ситуация | Результат |
|---|---|
| `locked = false`, нет смешивания | `Hit` (10 > 5 > 1) |
| `locked = true` | `Jump` (`Hit` пропущен как any-state без `force`) |
| идёт смешивание, ни у кого `interrupt` | `nullptr` |
| `A` и `B` оба priority 5 | побеждает первый в списке (строгое `>`) |

!!! bug "Подозрение"
    В `consider` при выигрыше присваивается `selected = edge.target == mState ? nullptr : &edge` (`src/engine/utilsModule/expressions/stateMachine.h:L41`), но `priority` обновляется в любом случае (`src/engine/utilsModule/expressions/stateMachine.h:L40`). Для any-state ребра, указывающего на текущее состояние, это значит: оно «заглушает» рёбра с меньшим приоритетом, но само перехода не вызывает. Возможно, это намеренный приём (удержание состояния), но в коде это не объяснено. Тест на такой граф не запускался.

### 4.4 Схема и контекст переменных

**Схема** (`src/engine/utilsModule/variables/variableContext.cpp:L26-L81`). `VariableSchema::compile(json)` читает документ строго через `readDescriptor<VariableSchemaDescriptor>` (`src/engine/utilsModule/variables/variableContext.cpp:L26-L35`; см. [E3.2](serialization.md)), добавляя путь файла к сообщению об ошибке. Затем `compile(descriptor)`:

- `Version` должна быть `1`, ключей не больше 4096 (`src/engine/utilsModule/variables/variableContext.cpp:L37-L39`);
- имя не пустое и уникально (`src/engine/utilsModule/variables/variableContext.cpp:L43-L45`);
- ключ с `Expression` автоматически становится `Computed` (`src/engine/utilsModule/variables/variableContext.cpp:L46-L48`);
- `Event` допустим только для `Bool` с доступом `Local` (`src/engine/utilsModule/variables/variableContext.cpp:L49-L51`);
- `Default` проверяется на совпадение типа и конечность (`src/engine/utilsModule/variables/variableContext.cpp:L53-L59`); у `Event` значение по умолчанию `false` (`src/engine/utilsModule/variables/variableContext.cpp:L60-L62`);
- в `symbols` попадают все ключи, **кроме** `EntityRef` (`src/engine/utilsModule/variables/variableContext.cpp:L63-L65`);
- после регистрации ключей каждое выражение компилируется против `symbols`, и тип результата обязан совпадать с типом ключа (`src/engine/utilsModule/variables/variableContext.cpp:L69-L78`);
- в конце создаётся временный `VariableContext validation(result)` (`src/engine/utilsModule/variables/variableContext.cpp:L79`): его конструктор биндит вычисления и тем самым прогоняет проверку циклов.

Виды доступа `VariableAccess`: `Local` (пишется владельцем), `Input` (подаётся снаружи через `setInput`), `Computed` (считается выражением или внешним вычислителем) (`src/engine/utilsModule/variables/variableContext.h:L8`).

**Контекст.** Хранилище (`src/engine/utilsModule/variables/variableContext.h:L72-L80`):

| Поле | Роль |
|---|---|
| `mCurrent` | текущие значения (`optional<Value>`; `nullopt` = «не задано») |
| `mSnapshot` | значения, опубликованные в конце последнего `publish` |
| `mVersions` | счётчик изменений на ключ, стартует с 1 |
| `mComputations` | для вычисляемых ключей: зависимости, вычислитель, флаг `poll` |
| `mDependents` | обратный граф: для ключа - кто от него зависит |
| `mDirty`, `mEvaluating` | флаги «надо пересчитать» и «считается сейчас» (обнаружение рекурсии) |
| `mTick` | номер публикации |

Конструктор (`src/engine/utilsModule/variables/variableContext.cpp:L82-L108`) копирует значения по умолчанию в `mCurrent` и `mSnapshot`, помечает все ключи грязными и для каждого ключа с выражением вызывает `bindComputation`. Вычислитель выражения возвращает `nullopt`, если любая зависимость не задана (`src/engine/utilsModule/variables/variableContext.cpp:L98-L105`).

```mermaid
sequenceDiagram
    autonumber
    participant S as VariableContextSystem
    participant C as VariableContextComponent::update
    participant V as VariableContext
    S->>C: update(scene)
    C->>C: прочитать входы (property / entity)
    C->>V: setInput(slot, value)
    V->>V: assign: тип, конечность, сравнение
    V->>V: ++version, invalidateDependents
    C->>V: publish()
    V->>V: expireEntities, poll-вычисления -> dirty
    V->>V: evaluate(все ключи)
    V->>V: mSnapshot = mCurrent, ++mTick
    V->>V: события -> false (после снимка)
```

Ключевые операции:

- **`assign`** (`src/engine/utilsModule/variables/variableContext.cpp:L134-L147`): проверяет тип и конечность; если значение равно текущему (включая «оба `nullopt`»), выходит без изменений - версия не растёт и зависимые не инвалидируются (*early cutoff* по версиям). Иначе записывает значение, увеличивает версию и рекурсивно помечает зависимых грязными (`invalidateDependents`, `src/engine/utilsModule/variables/variableContext.cpp:L126-L133`; рекурсия идёт только по ещё не грязным узлам).
- **`evaluate`** (`src/engine/utilsModule/variables/variableContext.cpp:L148-L176`): ленивое вычисление. Если ключ чист - выход. Если `mEvaluating` - ошибка «Recursive context evaluator». Иначе сначала вычисляются зависимости, затем вызывается вычислитель и результат записывается через `assign`. При исключении флаг `mEvaluating` сбрасывается.
- **`readCurrent`/`version`** вызывают `evaluate` перед чтением (`src/engine/utilsModule/variables/variableContext.cpp:L112-L122`), поэтому читатель всегда видит актуальное значение вычисляемого ключа.
- **`readSnapshot`** возвращает значение, зафиксированное в `publish` (`src/engine/utilsModule/variables/variableContext.cpp:L116-L118`), и не вычисляет ничего.
- **`write`/`clear`** разрешены только для `Local`-ключей, не событий (`src/engine/utilsModule/variables/variableContext.cpp:L177-L190`); **`setInput`** - только для `Input` (`src/engine/utilsModule/variables/variableContext.cpp:L197-L202`); **`fire`** - только для событий (`src/engine/utilsModule/variables/variableContext.cpp:L191-L196`).
- **`bindComputation`** (`src/engine/utilsModule/variables/variableContext.cpp:L222-L244`): подменяет вычислитель; если возникает цикл - откатывается на предыдущий (`try/catch`); затем полностью перестраивает `mDependents` и помечает ключ и зависимых грязными.
- **`validateComputations`** (`src/engine/utilsModule/variables/variableContext.cpp:L203-L221`): DFS с метками 0/1/2; цикл или глубина более 128 дают исключение «Cyclic context computation or depth exceeds 128».
- **`publish`** (`src/engine/utilsModule/variables/variableContext.cpp:L245-L263`): (1) `expireEntities` - мёртвые `EntityRef` становятся `nullopt` (`src/engine/utilsModule/variables/variableContext.cpp:L264-L272`); (2) вычисления с `poll` помечаются грязными, чтобы перечитать внешний мир; (3) вычисляются все ключи; (4) `mSnapshot = mCurrent`, `++mTick`; (5) события сбрасываются в `false` **уже после** снимка. Следствие: в снимке событие видно ровно один тик, а в `mCurrent` после `publish` оно уже `false`.
- **`migrate`** (`src/engine/utilsModule/variables/variableContext.cpp:L273-L282`): при перезагрузке схемы переносит значения `Local`, не событий, с тем же именем и типом из предыдущего контекста.

!!! abstract "Теория"
    Сочетание «версия на ключ» и «инвалидация зависимых» повторяет модель *incremental computation*: потребитель хранит версии, которые он видел, и пересчитывается, только если версия изменилась. Строгого теоретического эталона для именно этой реализации в коде нет; близкие описания - статья Acar, "Self-Adjusting Computation" (диссертация CMU, 2005) и документация salsa (rust-lang).

!!! info "Вывод"
    Конструктор `VariableContext` вызывает `bindComputation` для каждого ключа с выражением, а каждый такой вызов проходит `validateComputations` по **всем** ключам и перестраивает `mDependents` по всем вычислениям (`src/engine/utilsModule/variables/variableContext.cpp:L229`, `src/engine/utilsModule/variables/variableContext.cpp:L234-L241`). Для схемы из `n` вычисляемых ключей конструирование контекста - порядка `O(n^2)`. Верхняя граница схемы - 4096 ключей; на практических схемах это не проверялось.

!!! bug "Подозрение"
    В `migrate` значение переносится как `assign(key, previous.readCurrent(...))`, а `readCurrent` возвращает `optional` (`src/engine/utilsModule/variables/variableContext.cpp:L279`). Если в старом контексте значение было «не задано», оно перезапишет значение по умолчанию нового контекста значением `nullopt`. Возможно, это намеренно (сохранить состояние «не задано»); тест не запускался.

### 4.5 Как контекст поставляется в ECS

`VariableContextComponent::prepare` (`src/engine/coreModule/ecs/components/variableContextComponent.cpp:L51-L175`) собирает схему из файла (`readDescriptor`, `src/engine/coreModule/ecs/components/variableContextComponent.cpp:L58`) и ключей, объявленных в компоненте, компилирует её, создаёт `VariableContext` и привязывает источники: свойство (`PropertyRegistry::bind`), сущность (`EntityRef` с лямбдой `isAlive`), скриптовый предикат (`ContextPredicate`, `bindComputation(..., poll = true)`, `src/engine/coreModule/ecs/components/variableContextComponent.cpp:L143-L156`). Каждый `Input`-ключ обязан иметь источник, иначе «Unbound context Input» (`src/engine/coreModule/ecs/components/variableContextComponent.cpp:L160-L163`). При перезагрузке вызывается `candidate->migrate(*mRuntime)` (`src/engine/coreModule/ecs/components/variableContextComponent.cpp:L172`).

`VariableContextComponent::update` (`src/engine/coreModule/ecs/components/variableContextComponent.cpp:L177-L194`) читает входы, вызывает `setInput` и в конце `publish()`. Чтение для внешних потребителей идёт из **снимка**: `read(key)` использует `readSnapshot` и бросает исключение для не заданного значения (`src/engine/coreModule/ecs/components/variableContextComponent.cpp:L26-L32`).

## 5. Жизненный цикл ключевых объектов

- **`VariableSchema`**: неизменяемый `shared_ptr<const>`; создаётся при `prepare` или загрузке дерева поведения; делится между контекстами.
- **`VariableContext`**: владеется компонентом (`mRuntime`) либо `Blackboard`. При перезагрузке схемы создаётся *кандидат*, переносятся значения (`migrate`), кандидат заменяет рабочий контекст (`src/engine/coreModule/ecs/components/variableContextComponent.cpp:L172-L174`) - при ошибке старый остаётся.
- **`Expression`**: значение (копируется вместе с вектором узлов); хранится в схеме, в декораторах BT, в рёбрах графа состояний.
- **`Environment`** (legacy): `shared_ptr` внутри компонента анимации и графа; `snapshot()` создаёт независимую копию, в которой подписки заменены значениями (`src/engine/utilsModule/environment.h:L78-L85`).

## 6. Практические примеры

### 6.1 Деревья поведения: `ExpressionCondition`

`Blackboard` - это тонкая обёртка над `VariableContext`: `BlackboardSchema` - синоним `DATA::VariableSchema`, `KeyAccess` - `VariableAccess` (`src/engine/aiModule/blackboard/blackboard.h:L5-L13`). Конструктор создаёт собственный контекст (`src/engine/aiModule/blackboard/blackboard.cpp:L8-L14`), а второй конструктор строит *view* на общий контекст с отображением слотов и проверкой типов и прав записи (`src/engine/aiModule/blackboard/blackboard.cpp:L15-L35`).

Декоратор `ExpressionCondition` компилирует выражение один раз при построении дерева (`src/engine/aiModule/decorators/builtinDecorators.cpp:L109-L116`): параметры читаются строго (`readDescriptor<ExpressionParameters>`), результат обязан быть `Bool`. Выполнение (`src/engine/aiModule/decorators/builtinDecorators.cpp:L50-L68`): если любая зависимость не задана - `false`, иначе `evaluate` с чтением `blackboard.expressionValue` (бросает на `Unset` и `EntityRef`, `src/engine/aiModule/blackboard/blackboard.cpp:L45-L51`).

Эффективность обеспечивает **кэш по версиям** в `BehaviorTreeInstance::allowed`: декоратор пересчитывается, только если истёк `nextWake`, ещё не вычислялся, форсирован или изменилась версия хотя бы одного ключа из `dependencies()` (`src/engine/aiModule/behaviorTree/behaviorTreeInstance.cpp:L63-L84`, условие - `src/engine/aiModule/behaviorTree/behaviorTreeInstance.cpp:L66-L68`). Ключи берутся из `Expression::dependencies()` (`src/engine/aiModule/decorators/builtinDecorators.cpp:L54-L56`), версии - из `Blackboard::version` -> `VariableContext::version` (`src/engine/aiModule/blackboard/blackboard.cpp:L42-L44`). Так связываются все три слоя: выражение сообщает зависимости, контекст ведёт версии, дерево пересчитывает условие по изменению версий.

Параметры декоратора в JSON описываются дескриптором (иллюстрация формата):

```json
{
  "Expression": {
    "Operation": "Greater",
    "Arguments": [
      { "Operation": "Variable", "Variable": "Health" },
      { "Operation": "Constant", "Constant": { "Type": "Float", "Float": 0.0 } }
    ]
  }
}
```

Живая схема blackboard в репозитории (`assets/game/ai/patrol.blackboard:L1-L8`) использует `Input`-ключ `Candidate: EntityRef`, локальный `Target: EntityRef` и два `Vector3` по умолчанию; `EntityRef` не попадает в `symbols`, поэтому в выражениях недоступен. `TraversalSystem` использует тот же компилятор с набором «фактов» (`facts`) (`src/engine/coreModule/ecs/systems/traversalSystem.cpp:L56`).

### 6.2 Граф состояний анимации

Граф состояний скелетной анимации использует выражения в трёх местах. Компиляция вынесена из `skeletalModule` в `src/engine/resourceModule/skeletonStateGraphCompiler.cpp`, рантайм - `src/engine/skeletalModule/stateGraphRuntime.cpp`:

1. **Символы**: параметры графа (`Parameters`) и четыре встроенных - `StateTime`, `NormalizedTime`, `Duration`, `Finished` - получают слоты (`src/engine/resourceModule/skeletonStateGraphCompiler.cpp:L247-L256`).
2. **Bindings**: именованные производные значения компилируются в порядке зависимостей с обнаружением цикла («binding cycle», `src/engine/resourceModule/skeletonStateGraphCompiler.cpp:L257-L290`), могут сглаживаться экспоненциально (`Smoothing`; `src/engine/skeletalModule/stateGraphRuntime.cpp:L328-L341`: \( v \leftarrow v + (t - v)\,(1-e^{-k\,\Delta t}) \), где \( t \) - новая цель, \( k \) - `response`, \( \Delta t \) - шаг; сглаживание только для `Float`, `src/engine/resourceModule/skeletonStateGraphCompiler.cpp:L280`).
3. **Переходы**: `edge` компилирует `When` в `StateTransition` (`Priority`, `Interrupt`, `Force`, `BlendTime` с валидацией, `Consume` - только объявленные триггеры; `src/engine/resourceModule/skeletonStateGraphCompiler.cpp:L369-L382`); значение `BlendTime` по умолчанию 0.15 задано в дескрипторе (`src/engine/skeletalModule/stateGraphDescriptor.h:L83`, `:L99`). `StateGraphRuntime::update` вызывает `updateBindings` и затем `select(mDefinition->ir.machine, active.lockTransitions, readExpressionSlot)` (`src/engine/skeletalModule/stateGraphRuntime.cpp:L258-L262`). Рантайм наследует `DATA::StateMachineInstance` (`src/engine/skeletalModule/stateGraphRuntime.h:L34`).

Чтение слота (`readExpressionSlot`, `src/engine/skeletalModule/stateGraphRuntime.cpp:L86-L107`): слоты параметров идут в `Environment`, встроенные считаются на лету (время состояния, нормированное время воспроизведения, длительность клипа, признак завершения нециклического клипа), остальные берутся из `mExpressionValues`.

Реальное условие перехода (`assets_packs/demo_third_person/third-person/player.stategraph:L593-L627`; демо-пак, состояние `Land` возвращается в `Idle`):

```json
"When": ["or",
  [">=", "StateTime", ["min", 0.32, ["/", "Duration", 1.2]]],
  [">",  "InputSpeed", 0.1]
],
"Priority": 1000, "BlendTime": 0.15, "Interrupt": true
```

Здесь используется legacy-форма массива (в файле она записана в развёрнутом виде); `Interrupt` позволяет переходу прервать идущее смешивание (правило 2 в разделе 4.3).

**Связь с `VariableContext`.** Параметры графа получают значения из контекста: `SkeletalStateGraphComponent::update` связывает каждый параметр с ключом контекста (`bindings`), сравнивает тип (`Graph binding type mismatch`, `src/engine/coreModule/ecs/components/skeletalStateGraphComponent.cpp:L76-L80`) и, **только если тик контекста изменился** (`context->tick() == lastTick` - выход), копирует значения `float/int/bool` из снимка в `Environment` (`src/engine/coreModule/ecs/components/skeletalStateGraphComponent.cpp:L111-L125`), при заданном `PoseOffset` отдельно передаёт `Vector3` в рантайм (`:L126-L128`) и вызывает `instance->update(dt)` (`:L129`). Таким образом `Environment` служит буфером между двумя системами; `Vector3` в него не попадает (`VarValue` - `variant<float,int,bool>`, `src/engine/utilsModule/environment.h:L10`).

### 6.3 Legacy `Environment`

`UTILS::Environment` (`src/engine/utilsModule/environment.h:L11-L86`) - таблица `имя -> slot` с `vector<variant<float,int,bool>>`, триггерами (`fire`/`clearTriggers`, `:L57-L68`) и подписками-геттерами (`addSubscription`, `:L69-L74`; `get` вызывает подписку вместо значения, `:L44-L47`). Используют его компонент `SkeletalAnimationComponent` (`src/engine/coreModule/ecs/components/skeletalAnimationComponent.cpp:L23`, `:L29`) и граф состояний (`src/engine/coreModule/ecs/components/skeletalStateGraphComponent.cpp:L59`, `src/engine/skeletalModule/stateGraphRuntime.cpp:L17-L36`). В рантайме графа триггеры сбрасываются в конце `update` (`src/engine/skeletalModule/stateGraphRuntime.cpp:L326`).

| | `Environment` | `VariableContext` |
|---|---|---|
| Типы | `float`, `int`, `bool` | + `Vector3`, `EntityRef` |
| Версии, зависимости, вычисляемые ключи | нет | да |
| События | триггеры, сброс в `clearTriggers` | `Event`-ключи, сброс в `publish` после снимка |
| Снимок | `snapshot()` - копия с вычисленными подписками | `mSnapshot` и `tick()` |
| Схема | объявляется в коде/JSON графа | компилируется из `VariableSchemaDescriptor`, строгая форма |

!!! info "Вывод"
    Два хранилища перекрываются по функциям, а мост между ними - ручной цикл копирования в `SkeletalStateGraphComponent`. Миграция графа на `VariableContext` напрашивается, но в коде не сделана. Без явного решения автора считаем `Environment` активным, а не мёртвым: он используется на пути анимации.

## 7. Конфигурация

| Ключ | Где | Значение |
|---|---|---|
| `Version` | `src/engine/utilsModule/variables/variableContext.cpp:L37` | Только `1` |
| Лимит ключей | `src/engine/utilsModule/variables/variableContext.cpp:L37` | 4096 |
| Лимит вложенности выражения | `src/engine/utilsModule/expressions/expression.cpp:L84`, `src/engine/utilsModule/expressions/expression.cpp:L138` | `depth < 64` |
| Лимит глубины зависимостей | `src/engine/utilsModule/variables/variableContext.cpp:L206` | 128 |
| `Name`, `Type`, `Access`, `Default`, `Expression`, `Event` | `src/engine/utilsModule/variables/variableContext.h:L16-L25` | Поля ключа; тип - имена `ValueType`, доступ - `Local/Input/Computed` |
| `Type` параметров графа | `src/engine/utilsModule/expressions/expression.cpp:L27-L41` | `float`, `int`, `bool`, `trigger`, `event`, `Vector3` (`defaultValue`) |
| `Smoothing` binding | `src/engine/resourceModule/skeletonStateGraphCompiler.cpp:L129`, `:L280` | Неотрицательное конечное число; ненулевое только для `Float` |

## 8. Ограничения и типичные ошибки

- **`EntityRef` не участвует в выражениях.** Для проверки живости используйте `BlackboardCondition` с `IsAlive` (`src/engine/aiModule/decorators/builtinDecorators.cpp:L103-L106`).
- **Читать контекст нужно после `publish`.** Потребители, работающие с `readSnapshot`, видят состояние прошлой публикации; события живут один тик.
- **Неупорядоченный `Unset`.** Вычисляемый ключ с не заданной зависимостью сам становится `nullopt`; `VariableContextComponent::read` на таком значении бросает исключение.
- **Деление на почти ноль даёт `0`**, а не ошибку (`src/engine/utilsModule/expressions/expression.cpp:L280`): легко скрыть деление на выключенный счётчик.
- **Нет векторного сложения и скалярных умножений** в `Op`: только `length`, `horizontalLength`, `dot`, `x`, `y`, `z`.
- **Проверка типов статическая.** Менять тип ключа без пересборки схемы нельзя; иначе сработает «runtime variable type changed».
- **Cycle-безопасность** гарантирует `validateComputations` при привязке, а не рантайм: `mEvaluating` - вторая линия защиты.

## 9. Связанные уроки курса

- [Behavior Trees](../../course/c7-gameplay/behavior-trees.md) - декораторы, блэкборд, наблюдатели.
- [Графы анимации](../../course/c6-simulation/animation-graphs.md) - конечный автомат, блендинг, переходы с приоритетами.
- См. также: [Сериализация](serialization.md) (`readDescriptor`, `ExpressionDescriptor`), [Рефлексия](reflection.md).
