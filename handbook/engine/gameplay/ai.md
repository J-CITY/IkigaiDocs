---
title: AI - behavior tree, blackboard и навигация
description: Data-driven behavior tree (aiModule) - дескрипторы, компиляция, алгоритм update/pump/observe, async-токены, ECS-интеграция, горячая перезагрузка и PathQuery
verified_at: ebeca4c9
---

# AI - behavior tree, blackboard и навигация

## 1. Назначение и границы

`aiModule` - это **data-driven behavior tree (BT)**: дерево описывается JSON-файлом `.btree`, типизированное хранилище состояния - JSON-файлом `.blackboard`. Модуль даёт компилятор дерева в неизменяемый `BehaviorTreeDefinition`, per-NPC рантайм `BehaviorTreeInstance`, набор встроенных задач/декораторов/сервисов и простой интерфейс поиска пути.

Весь модуль и его ECS-обвязка собираются только при опции CMake `USE_AI` (по умолчанию ON): при `USE_AI=OFF` `cmake/EngineFeatures.cmake:L29-L45` исключает из линковки `aiModule` и файлы `characterBehaviorHost.cpp`, `behaviorTreeComponent.cpp`, `blackboardComponent.cpp`, `behaviorTreeSystem.cpp`, `behaviorTreeManager.cpp`, `blackboardManager.cpp`, а вызовы в `core.cpp`, `sceneSimulationHost.cpp` и редакторе обёрнуты в `#if USE_AI` (раздел 4.7, 7).

Навигация поддерживает треугольную поверхность и объёмную сетку. В обоих случаях агент ищет путь с помощью A*. Динамические препятствия влияют на маршрут и видимость независимо. См. [раздел 4.8](#48-pathquery) и [урок C7.5](../../course/c7-gameplay/navigation.md). `src/engine/aiModule/navigation/navMesh.cpp:L298-L319`, `src/engine/aiModule/navigation/voxelGrid.cpp:L77-L106`, `src/engine/coreModule/ecs/systems/navigationSystem.cpp:L7-L35`.

!!! info "Вывод"
    Вместо полного обхода дерева каждый кадр рантайм проверяет только нужные ветви. Рантайм хранит **активный путь** от корня к листу (`mPath`) и тикает листья активных ветвей; дерево пересматривается лишь на событиях: завершение задачи, смена версии ключа blackboard, истечение таймера декоратора. Подробности - раздел 4.4.

## 2. Место в архитектуре

```mermaid
flowchart TD
    json[".btree + .blackboard<br/>(JSON, VFS)"] --> loader["BehaviorTreeLoader<br/>resourceModule"]
    loader --> compile["BehaviorTreeDefinition::compile<br/>+ BehaviorRegistry::defaults"]
    compile --> def["BehaviorTreeDefinition<br/>(immutable, shared)"]
    sys["BehaviorTreeSystem"] --> comp["BehaviorTreeComponent"]
    comp --> inst["BehaviorTreeInstance<br/>(per NPC)"]
    def --> inst
    bbc["BlackboardComponent"] --> bb["Blackboard (view)"]
    vcc["VariableContextComponent"] --> ctx["DATA::VariableContext"]
    bb --> ctx
    inst --> bb
    inst --> host["CharacterBehaviorHost<br/>(ExecutionHost, coreModule/ecs)"]
    host --> motor["CharacterMotorComponent"]
    inst -. "findPath" .-> pq["PathQuery<br/>(сцена или сервис)"]
    sys --> nav["NavigationSystem"]
    nav --> pq
    nav --> sensor["PerceptionSystem"]
    sensor --> bb
    sensor --> steering["SteeringSystem"]
```

Ключевая идея разделения: **определение** (`BehaviorTreeDefinition`) общее для всех NPC и неизменяемое; **состояние** (`NodeState`, `mPath`, версии декораторов) живёт в `BehaviorTreeInstance`. Поэтому горячая перезагрузка - это замена `shared_ptr` на определение, а не мутация живых объектов.

## 3. Основные типы

| Тип | Файл:строки | Роль |
|---|---|---|
| `TaskResult`, `ExitReason`, `ObserverAborts`, `NodeKind`, `ParallelPolicy` | `src/engine/aiModule/behaviorTree/behaviorTree.h:L9-L16` | Перечисления результатов, причин выхода и режимов abort |
| `TaskToken`, `CompletionInbox`, `CompletionMessage` | `src/engine/aiModule/behaviorTree/behaviorTree.h:L25-L42` | Потокобезопасный канал асинхронного завершения задачи |
| `ExecutionHost`, `PathQuery`, `TaskContext` | `src/engine/aiModule/behaviorTree/behaviorTree.h:L44-L71` | Мост к миру (позиции, движение) и контекст вызова |
| `BehaviorTask`, `BehaviorDecorator`, `BehaviorService` | `src/engine/aiModule/behaviorTree/behaviorTree.h:L72-L98` | Интерфейсы расширения |
| `BehaviorTreeDescriptor` и вложенные дескрипторы | `src/engine/aiModule/behaviorTree/behaviorTree.h:L100-L161` | Формат JSON через serdepp |
| `AuthoringParameters` | `src/engine/aiModule/descriptor.h:L9-L27` | Сырой JSON параметров узла, сохраняется только на этапе загрузки |
| `BehaviorRegistry` | `src/engine/aiModule/behaviorTree/behaviorTree.h:L166-L183` | Карта «имя типа -> компилятор параметров» для задач, декораторов, сервисов |
| `BehaviorTreeDefinition::compile` | `src/engine/aiModule/behaviorTree/behaviorTree.cpp:L114-L238` | Валидация JSON и сборка неизменяемого дерева |
| `BehaviorTreeInstance` | `src/engine/aiModule/behaviorTree/behaviorTree.h:L226-L323` | Рантайм одного NPC |
| `BehaviorTreeInstance::update` | `src/engine/aiModule/behaviorTree/behaviorTreeInstance.cpp:L575-L675` | Один тик дерева |
| `Blackboard` | `src/engine/aiModule/blackboard/blackboard.h:L15-L36` | Типизированный вид поверх `DATA::VariableContext` |
| `registerBuiltinTasks` | `src/engine/aiModule/tasks/builtinTasks.cpp:L194-L243` | Wait, Succeed, Fail, SetBlackboardValue, ClearBlackboardValue, MoveDirectlyTo, MoveTo, FaceTarget |
| `registerBuiltinDecorators` | `src/engine/aiModule/decorators/builtinDecorators.cpp:L98-L126` | BlackboardCondition, ExpressionCondition, Cooldown, TimeLimit |
| `registerBuiltinServices` | `src/engine/aiModule/services/builtinServices.cpp:L48-L59` | TargetInRange |
| `CharacterBehaviorHost` | `src/engine/coreModule/ecs/characterBehaviorHost.h:L6-L31` | `ExecutionHost` поверх `CharacterMotorComponent`; класс остался в `namespace IKIGAI::AI`, но файлы лежат в `coreModule/ecs` |
| `StraightLinePathQuery`, `GridPathQuery` | `src/engine/aiModule/navigation/pathQuery.h:L7-L19` | Реализации `PathQuery` |
| `BehaviorTreeComponent` | `src/engine/coreModule/ecs/components/behaviorTreeComponent.h:L7-L49` | ECS-компонент, владеет `State` (ресурс, host, instance) |
| `BehaviorTreeSystem` | `src/engine/coreModule/ecs/systems/behaviorTreeSystem.cpp:L12-L45` | Вызывает `update` и `applyCommands` у компонентов |
| `BehaviorTreeLoader` | `src/engine/resourceModule/behaviorTreeManager.cpp:L5-L51` | Загрузка, компиляция, hot reload |

## 4. Потоки данных и последовательности вызовов

### 4.1 Форматы: `.btree` и `.blackboard`

Пример патруля лежит в `assets/game/ai/patrol.btree` и `patrol.blackboard`. Дерево: корневой `Selector` с двумя детьми. Первый (`chase`) разрешён только пока в `Target` лежит живая сущность; второй (`patrol`) - последовательность «идти в A, ждать, идти в B, ждать».

`assets/game/ai/patrol.btree:L1-L28` (фрагмент):

```json
{
  "Version": 1,
  "Blackboard": "/ai/patrol.blackboard",
  "Root": "root",
  "Mode": "Loop",
  "Nodes": [
    { "Id": "root", "Type": "Selector", "Children": ["chase", "patrol"],
      "Services": [
        { "Type": "TargetInRange", "Interval": 0.2, "Parameters": { "Candidate": "Candidate", "Target": "Target", "Range": 8.0 } } ] },
    { "Id": "chase", "Type": "MoveDirectlyTo",
      "Parameters": { "Target": "Target", "Speed": 4.0, "AcceptanceRadius": 0.5, "Timeout": 20.0 },
      "Decorators": [ { "Type": "BlackboardCondition", "Aborts": "Both", "Parameters": { "Key": "Target", "Test": "IsAlive" } } ] },
    { "Id": "patrol", "Type": "Sequence", "Children": ["move-a", "wait-a", "move-b", "wait-b"] }
  ]
}
```

(выше сокращены узлы `move-a`, `wait-a`, `move-b`, `wait-b`; они в файле на строках 24-27.) Схема blackboard, `assets/game/ai/patrol.blackboard:L1-L8`:

```json
{
  "Version": 1,
  "Keys": [
    { "Name": "Candidate", "Type": "EntityRef", "Access": "Input" },
    { "Name": "Target", "Type": "EntityRef" },
    { "Name": "PatrolA", "Type": "Vector3", "Default": { "Type": "Vector3", "Vector3": { "X": -3.0, "Y": 0.0, "Z": 0.0 } } },
```

Корневые ключи `BehaviorTreeDescriptor` и значения по умолчанию: `Mode = Loop`, `TransitionBudget = 256`, `AbortTimeout = 1.0` (`src/engine/aiModule/behaviorTree/behaviorTree.h:L142-L161`). Узел: `Id`, `Type`, `Parameters`, `Children`, `Decorators`, `Services` (`:L124-L141`). Декоратор: `Type`, `Aborts` (`None|Self|LowerPriority|Both`), `Parameters` (`:L100-L111`). Сервис: `Type`, `Interval` (по умолчанию 0.2 с), `Parameters` (`:L112-L123`).

Типы ключей blackboard: Float, Int, Bool, Vector3, EntityRef; режимы доступа `Local` (пишется деревом), `Input` (пишется снаружи через `setInput`), `Computed` (выражение) - `src/engine/utilsModule/variables/variableContext.h:L8`. Это общий механизм `VariableContext`, не специфичный для AI.

### 4.2 Компиляция и валидация

`BehaviorTreeDefinition::compile` (`src/engine/aiModule/behaviorTree/behaviorTree.cpp:L114-L238`) выполняется на загрузке и **бросает исключение** при любой структурной или типовой ошибке; сообщение префиксируется путём файла и `NodeId`. Проверки по порядку:

1. `Nodes` - массив; `Version == 1`; схема не пуста; узлов от 1 до 4096; `TransitionBudget` в 1..65536; `AbortTimeout` конечно и > 0; `Blackboard` не пусто (`:L118-L126`).
2. Id не пусты и уникальны; `Root` существует (`:L135-L143`).
3. `Children`, `Decorators`, `Services` обязаны быть массивами (`:L148-L153`).
4. Композит (`Sequence`/`Selector`/`Parallel`) требует детей; у `Sequence`/`Selector` не бывает `Parameters`; `Parallel` читает `Policy` (`:L156-L170`).
5. Всё остальное - задача: детей быть не может, имя разрешается в `BehaviorRegistry::task`, где компилятор параметров **сам проверяет типы** ключей по схеме (`:L171-L179`). Неизвестный тип - `Unknown task: ...` (`:L82-L88`).
6. Дочерний Id существует и имеет ровно одного родителя (`:L180-L189`).
7. Декораторы и сервисы разрешаются через реестр; `TimeLimit` требует `Aborts` = `Self` или `Both` (`:L190-L211`).
8. Корень без родителя; обход в глубину: глубина <= 128, нет циклов, **нет недостижимых узлов** (`:L215-L233`).

!!! info "Вывод"
    Принцип из `AGENTS.md` («имена разрешаются и типы проверяются при загрузке, в рантайме - идентификаторы») выполнен буквально: рантайм оперирует `BlackboardKeyId` (индексом), а строки имён живут только в компиляторах параметров. Пример: `BlackboardCondition` отвергает `IsTrue` для не-Bool ключа ещё в `compile` (`src/engine/aiModule/decorators/builtinDecorators.cpp:L99-L108`).

Определение, построенное `BehaviorTreeLoader::compileFile`, берёт реестр `BehaviorRegistry::defaults()` (`src/engine/resourceModule/behaviorTreeManager.cpp:L6-L17`). `defaults()` - статический синглтон, собираемый из трёх `registerBuiltin*` (`src/engine/aiModule/behaviorTree/behaviorTree.cpp:L103-L112`). Регистрация дубликата или пустого имени бросает исключение (`:L18-L22`).

### 4.3 Встроенные типы

**Задачи** (`src/engine/aiModule/tasks/builtinTasks.cpp`):

| Имя | Классы/строки | Поведение |
|---|---|---|
| `Wait` | `:L8-L26`, регистрация `:L195-L201` | `enter` ставит дедлайн; `wakeTime()` отдаёт дедлайн; по пробуждению `tick` возвращает Success. `Duration == 0` - Success сразу |
| `Succeed`, `Fail` | `:L27-L37`, `:L202-L207` | Мгновенный результат |
| `SetBlackboardValue`, `ClearBlackboardValue` | `:L38-L56`, `:L208-L221` | Пишет/очищает **Local** ключ; тип литерала сверяется со схемой (`:L212-L214`) |
| `MoveDirectlyTo`, `FaceTarget` | `MoveTask :L85-L137`, регистрация `:L240`, `:L242` | Скорость к цели в плоскости XZ, `heading = atan2(x, z)`; `FaceTarget` только поворачивает (допуск 2 градуса) |
| `MoveTo` | `MoveToTask :L138-L185`, `:L241` | То же, но по маршруту из `PathQuery` (раздел 4.8) |

Цель движения - ключ типа Vector3 или EntityRef (`:L225-L227`). Позицию сущности даёт `ExecutionHost::position`.

**Декораторы** (`src/engine/aiModule/decorators/builtinDecorators.cpp`):

- `BlackboardCondition`: тесты `IsSet`, `IsUnset`, `IsTrue`, `IsFalse`, `IsAlive` (`:L21-L49`). Зависимость - один ключ.
- `ExpressionCondition`: выражение `DATA::Expression::compile` по `schema.symbols`, обязано возвращать Bool; зависимости берутся из выражения (`:L50-L68`, `:L109-L116`). Если хотя бы один ключ Unset, условие ложно (`:L56-L60`).
- `Cooldown` и `TimeLimit` - один класс `TimedCondition` с флагом (`:L69-L96`, регистрация `:L117-L125`). `Cooldown` ложен до `exit + Duration`; `TimeLimit` ложен после `enter + Duration`. Оба сообщают `wakeTime()`, чтобы кэш декоратора протух вовремя.

**Сервис** `TargetInRange` (`src/engine/aiModule/services/builtinServices.cpp:L18-L46`): раз в `Interval` читает `Candidate` (EntityRef), сравнивает квадрат расстояния до владельца с `Range^2` и копирует кандидата в `Target`, иначе очищает `Target`. Ключ `Target` обязан быть `Local` (`:L51-L54`).

### 4.4 Алгоритм `BehaviorTreeInstance::update`

Основные структуры состояния: `mPath` (стек активных узлов от корня), `mPending` (результат завершившегося листа/композита, ещё не «отданный» родителю), `mAbort`, `mStates[i]` (`NodeState`: задача, декораторы, сервисы, `child`, `generation`) - `src/engine/aiModule/behaviorTree/behaviorTree.h:L245-L323`.

```mermaid
sequenceDiagram
    participant S as BehaviorTreeSystem
    participant C as BehaviorTreeComponent
    participant I as BehaviorTreeInstance
    participant B as Blackboard
    participant T as active Task
    S->>C: update(scene, dt)
    C->>I: update(dt)
    I->>B: expireEntities()
    I->>I: services() then observe()
    I->>I: drain CompletionInbox (generation match)
    alt mAbort
        I->>I: wait ack or AbortTimeout then finishAbort()
    end
    I->>T: tick() if ticks() or time >= wakeTime()
    I->>I: pump(budget = TransitionBudget)
    I->>I: services(), observe() loop in same budget
```

Шаги `update` (`src/engine/aiModule/behaviorTree/behaviorTreeInstance.cpp:L575-L675`):

1. Проверка `dt` (конечно, >= 0), выход при `!mRunning || mPaused`; `mTime += dt`; `expireEntities()` (мёртвые `EntityRef` становятся Unset) (`:L576-L585`).
2. Если запланирован рестарт `Loop` - сбросить `mResult` (`:L586-L589`).
3. Если нет abort: `services()` и `observe()` (`:L590-L593`).
4. Вычерпать `CompletionInbox` под мьютексом (`:L594-L598`). Сообщение принимается, только если узел - лист активного пути и **`generation` совпадает** (`:L601`), либо если это лист ветки `Parallel` (`:L615-L637`). Устаревшие сообщения молча отбрасываются.
5. Если идёт abort: ждать `abortComplete` до дедлайна `mTime + AbortTimeout`; по таймауту пишется трасса `abort-timeout`; затем `finishAbort()` (`:L639-L647`).
6. Иначе тикается лист: только если `task->ticks()` или `mTime >= task->wakeTime()` (`tickPath`, `:L371-L402`), затем листья всех веток `Parallel` (`:L403-L415`).
7. `pump(budget)` - перемещение по дереву (ниже).
8. Пост-цикл: сервисы и `observe` ещё раз, чтобы запись в blackboard из задачи привела к abort в **этом же** кадре; весь цикл делит один бюджет (`:L652-L669`).

Любое исключение останавливает дерево (`stop()`) и пробрасывается (`:L670-L675`).

**`pump`** (`:L430-L477`) - цикл-конечный автомат над `mPath`; каждая итерация стоит 1 единицу бюджета:

- `mPending` есть: `leave(узел)`, `pop`, `childFinished(результат)` (`:L433-L441`, `:L175-L199`). `Sequence` продолжает на Success, `Selector` - на Failure; иначе результат становится `mPending` родителя. Если дети кончились, результат композита = последний результат.
- Путь пуст: войти в корень (если декораторы разрешают) либо завершить с Failure. Результат корня пишется в `mResult`; в режиме `Loop` рестарт откладывается на следующий тик (`:L442-L450`, `:L175-L183`).
- Верхний узел - задача: выйти из цикла (ждать тика/завершения) (`:L451-L454`).
- Верхний узел - `Parallel`: запустить и прокачать ветки (`:L455-L461`).
- Иначе: `observe()` и вход в очередного ребёнка, если `allowed(child)`; не разрешён - это Failure ребёнка (`:L462-L472`).

Если бюджет исчерпан у работающего дерева, растёт `budgetYields` (`:L474-L476`). Это ограничивает число переходов за шаг. `Loop` отдельно откладывает повторный запуск корня до следующего тика (`:L175-L183`).

!!! abstract "Теория"
    Идея «тикать только активный путь и реагировать на события» - вариант event-driven BT. Условные «observer aborts» и сервисы взяты из дизайна Unreal Engine Behavior Trees. Обзор BT в играх: Iovino M., Scukins E., Styrud J., Ögren P., Smith C. «A Survey of Behavior Trees in Robotics and AI», Robotics and Autonomous Systems, 2022.

**`Parallel`** (`:L237-L370`): каждый ребёнок - отдельная ветка со своим `path`; ветка может сама содержать `Sequence`/`Selector`. Политики (`src/engine/aiModule/behaviorTree/behaviorTree.h:L14-L16`): `RequireAll` - успех, когда все успешны, первый Failure абортирует остальные; `RequireOne` - успех на первом Success, остальные абортируются, иначе Failure. Агрегация - `aggregateParallel` (`behaviorTreeInstance.cpp:L221-L236`), прерывание сестёр - `abortParallelBranch` (`:L277-L293`).

**Кэш декораторов по версиям** (`allowed`, `:L63-L84`). Каждый `DecoratorState` хранит `keys` (из `dependencies()`), снимок `versions`, `nextWake` и закэшированный `cached`. Декоратор пересчитывается, только если выполнено хоть одно: принудительно (`force`), результат невалиден, `mTime >= nextWake`, или версия любого зависимого ключа в `VariableContext` отличается от снимка. Иначе возвращается кэш. Это замена опросу: стоимость - сравнение нескольких `uint64_t`. Счётчик `conditionTests` считает реальные пересчёты.

**Observer aborts** (`observe`, `:L528-L574`) - см. также wiki: observer-aborts (`wiki/concepts/observer-aborts.md`). Для каждого узла активного пути:

- *Self/Both*: если у узла есть декоратор с `Aborts` Self или Both и после `allowed(node)` он стал ложным - `beginAbort(depth, nullopt)`: обрезать путь до этого узла (`:L529-L544`).
- *LowerPriority/Both* (только для родителя-`Selector`): просматриваются дети **левее** текущего (более приоритетные). Если такой ребёнок раньше был запрещён (`lastAllowed == false`), теперь разрешён **и** его входы действительно изменились (`relevantChange`: невалиден, просрочен или версия ключа сдвинулась), то `beginAbort(depth + 1, candidate)` - прервать текущую ветку и перейти в `candidate` (`:L545-L572`).

`beginAbort` (`:L489-L513`) сбрасывает `mPending`, создаёт `AbortState{cut, nextChild, deadline}`, деактивирует сервисы узлов от `cut`, освобождает хост (`release`) и зовёт `task->abort(ctx)` у листа. Возвращённое `true` означает «прервано синхронно»; `false` - задача обязана позже вызвать `token.abortComplete()`. `finishAbort` (`:L514-L527`) снимает узлы с пути с `ExitReason::Aborted` и либо выставляет `child = nextChild` у селектора, либо завершает ветку Failure.

**Пример на `patrol.btree`.** NPC идёт патрулём (`patrol` - второй ребёнок корня, `child == 1`). Сервис `TargetInRange` на корне раз в 0.2 с пишет `Target` -> растёт версия ключа. На следующем `observe` кандидат `chase` (индекс 0 < 1) имеет декоратор `Aborts: Both` -> `lower = true`; `lastAllowed` был ложен, `allowed(chase)` теперь истинно, версия изменилась -> `beginAbort(depth + 1, 0)`. `MoveDirectlyTo` патруля освобождает мотор, дерево входит в `chase`. Когда цель выходит из радиуса, сервис очищает `Target`, декоратор `chase` (Self-часть `Both`) становится ложным -> абортируется `chase`, и селектор возвращается к `patrol` как к следующему доступному ребёнку.

**Исключения.** `leave` (`:L123-L174`) выполняет все очистки (сервисы, `task->exit`, `host->release`, декораторы) даже при исключении, запоминает первое и перебрасывает в конце. `stop` (`:L676-L710`) абортирует ветки и задачу, снимает путь с `ExitReason::Stopped` и сбрасывает `mInbox` (после этого `TaskToken::complete` возвращает `false`, т.к. `weak_ptr` протух).

### 4.5 Async-задачи: `TaskToken` и `CompletionInbox`

`TaskContext.token` содержит `weak_ptr<CompletionInbox>`, индекс узла и его `generation` (`src/engine/aiModule/behaviorTree/behaviorTree.h:L35-L42`, создаётся в `behaviorTreeInstance.cpp:L54-L56`). `generation` увеличивается при входе и выходе из узла (`:L92`, `:L164`). Задача может отдать копию токена другому потоку; тот вызывает `token.complete(result)` (`behaviorTree.cpp:L24-L26`): сообщение кладётся в inbox под мьютексом (лимит 4096 сообщений, `Running` отвергается) (`:L6-L17`). Вычерпывается inbox только в `update` на игровом потоке, так что сам BT однопоточен, а потокобезопасна лишь очередь.

Токен также идентифицирует «владельца» мотора: `CharacterBehaviorHost::move` принимает команды только от текущего токена (`sameRun`, `behaviorTree.cpp:L30-L32`).

### 4.6 Blackboard как view над `VariableContext`

`Blackboard` не хранит значения сам. Он держит `shared_ptr<const BlackboardSchema>` (схему дерева), `shared_ptr<VariableContext>` и таблицу `mSlots` «ключ схемы дерева -> слот контекста» (`src/engine/aiModule/blackboard/blackboard.h:L31-L35`). Таким образом дерево и скрипты видят **одни и те же** переменные, а имена ключей дерева можно переименовать (alias) через `BlackboardComponent::Descriptor::Bindings`.

Конструктор view (`src/engine/aiModule/blackboard/blackboard.cpp:L15-L35`) проверяет: число слотов равно числу ключей схемы; тип совпадает; целевой слот не `Event`; один слот не используется дважды; `Local`-ключ не может указывать на не-Local переменную контекста. `write`/`clear` бросают исключение для не-Local ключа (`:L52-L63`); `setInput` допускается только для `Input` (`:L64-L69`). `version(key)` делегирует контексту (`:L42-L44`), на этом построено кэширование декораторов. `migrate` (`:L84-L99`) переносит значения совпавших по имени и типу Local-ключей при горячей замене схемы.

Подготовка view - `BlackboardComponent::prepare` (`src/engine/coreModule/ecs/components/blackboardComponent.cpp:L20-L39`): найти `VariableContextComponent` (свой или по `Context`), применить `Bindings`, создать `Prepared`. `Prepared::current()` проверяет, что контекст не был заменён (`:L17-L19`).

### 4.7 ECS-обвязка и `CharacterBehaviorHost`

Компонент в сцене: `BehaviorTreeComponent::Descriptor` с полями `Tree` (путь `.btree`) и `Motor` (ссылка на `CharacterMotorComponent`) (`src/engine/coreModule/ecs/components/behaviorTreeComponent.h:L9-L20`). Требует соседних `BlackboardComponent` и `VariableContextComponent` и совпадения путей схемы (`src/engine/coreModule/ecs/components/behaviorTreeComponent.cpp:L116-L134`).

Порядок в `BehaviorTreeComponent::update` (`src/engine/coreModule/ecs/components/behaviorTreeComponent.cpp:L106-L175`):

1. Найти `BlackboardComponent` на объекте, получить ресурс дерева (кэшируется в `State`).
2. Если state нет, дерево/ревизия/целевой компонент изменились - собрать **кандидата**: `Prepared` view, `CharacterBehaviorHost`, `host->bind`, `BehaviorTreeInstance`; затем остановить старый instance и подменить (`:L127-L152`).
3. `BlackboardComponent::synchronize` обновляет связи. Хост получает запрос сцены. Затем компонент публикует данные восприятия в blackboard и вызывает `instance->update(dt)` (`:L163-L169`).


Движение применяется **отдельным проходом**. `BehaviorTreeSystem::applyCommands` вызывает `component->applyCommands`, который делает `host->apply()` либо `host->clear()`, если компонент неактивен, поставлен на паузу или остановлен (`src/engine/coreModule/ecs/components/behaviorTreeComponent.cpp:L95-L105`, `src/engine/coreModule/ecs/systems/behaviorTreeSystem.cpp:L12-L27`). Задача только **ставит в очередь** `move(token, velocity, heading)`; фактическая запись в `motor.wish` и `motor.desiredHeading` - в `apply()` (`src/engine/coreModule/ecs/characterBehaviorHost.cpp:L65-L111`).

**Порядок фиксированного шага.** В `FinishFixedUpdate` сначала выполняются `BehaviorTree.ApplyCommands`, `Character.FixedUpdate` при включённой 3D-физике и `VariableContext.Update`. Затем `BehaviorTree.Update` обновляет навигацию, восприятие, steering и деревья. После него идёт `SkeletalStateGraph.Update`. Команда движения из дерева попадёт в мотор на следующем шаге. `src/engine/coreModule/ecs/sceneSimulationHost.cpp:L143-L188`, `src/engine/coreModule/ecs/systems/behaviorTreeSystem.cpp:L28-L45`.

Пустая ссылка на мотор допустима. Для движения нужен собственный `CharacterMotorComponent` и `USE_PHYSICS_3D`. Хост отклоняет мотор, которым уже управляет `ThirdPersonController`. `src/engine/coreModule/ecs/characterBehaviorHost.cpp:L13-L36`, `src/engine/coreModule/ecs/characterBehaviorHost.cpp:L65-L77`.

**Горячая перезагрузка.** Файловый вотчер (зависит от сборки) вызывает `BehaviorTreeLoader::reloadResource`: компилируется новый кандидат (дерево + схема blackboard из одного снимка, чтобы не опубликовать новую схему в живой instance до проверки дерева), при успехе `resource->definition` заменяется и растёт `revision`; при ошибке остаётся старое определение, ошибка пишется в `cerr` (`src/engine/resourceModule/behaviorTreeManager.cpp:L32-L45`); после успешной замены `reloadResource` сам заново подписывает вотчер на дерево и путь blackboard (`:L38`, `addFileWatchSubscribe` `:L24-L31`), а `reload` больше не отписывается вручную (`:L46-L50`). Зависимости вотчера включают путь blackboard. Компонент замечает `observedRevision != resource->revision` и пересобирает state; если сборка падает на сцене (например, схема не совпала с `BlackboardComponent`), **остаётся предыдущий instance**, а `mError` заполняется (`behaviorTreeComponent.cpp:L153-L161`). Любое иное исключение останавливает компонент (`:L170-L174`).

### 4.8 PathQuery

`NavigationSystem::update` собирает мировые AABB активных `NavObstacleComponent` с трансформом. Флаг `BlocksPath` добавляет коробку к препятствиям, `BlocksSight` — к заслоняющим объектам. Один активный `NavMeshComponent` получает список препятствий. `src/engine/coreModule/ecs/systems/navigationSystem.cpp:L7-L35`, `src/engine/coreModule/ecs/components/navObstacleComponent.cpp:L22-L31`.

| Запрос | Как строится путь |
|---|---|
| `Surface` | Без `Vertices` и `Indices` создаётся прямоугольник из двух треугольников. Иначе используются заданные треугольники. Вершины переходят в мировые координаты. `src/engine/coreModule/ecs/components/navMeshComponent.cpp:L43-L57` |
| `Volume` | Вокруг позиции владельца строится `VoxelGrid` с размерами `Size` в мировых единицах и шагом `CellSize`. Поворот и масштаб не меняют границ. Лимит 2 097 152 ячейки. `src/engine/coreModule/ecs/components/navMeshComponent.cpp:L28-L42`, `src/engine/aiModule/navigation/voxelGrid.cpp:L5-L26` |
| `GridPathQuery` | Совместимый запрос по плоскости XZ. A* с манхэттенской эвристикой и четырьмя соседями. Вне радиуса поиска возвращается прямая. `src/engine/aiModule/navigation/pathQuery.cpp:L36-L109` |
| `StraightLinePathQuery` | Возвращает пару конечных точек. При отсутствии сервиса `PathQuery` движок регистрирует этот вариант. `src/engine/aiModule/navigation/pathQuery.cpp:L22-L28`, `src/engine/aiModule/navigation/pathQuery.cpp:L111-L116`, `src/engine/coreModule/core/core.cpp:L525-L529` |

У поверхности `MaxSlope` задаёт допустимый наклон. `Projection` ограничивает перенос по Y на ближайшую грань под заданными XZ. Препятствия расширяются на `Radius` по XZ и на `Height` вниз. Поиск A* проходит через общие отрезки граней. `src/engine/aiModule/navigation/navMesh.cpp:L175-L210`, `src/engine/aiModule/navigation/navMesh.cpp:L213-L237`, `src/engine/aiModule/navigation/navMesh.cpp:L246-L296`, `src/engine/aiModule/navigation/navMesh.cpp:L298-L339`.

`MoveTo` сначала спрашивает хост о локальной навигации. Если хост никогда не получал запроса сцены, используется сервис или прямая. После отключения поверхности и при объёмном запросе наземный хост возвращает недоступный маршрут. Отсутствие пути даёт Failure. `MoveDirectlyTo` направляет мотор прямо к цели по XZ. `src/engine/coreModule/ecs/characterBehaviorHost.cpp:L79-L97`, `src/engine/aiModule/tasks/builtinTasks.cpp:L74-L84`, `src/engine/aiModule/tasks/builtinTasks.cpp:L113-L179`.

### 4.9 Восприятие и steering

`PerceptionSystem` собирает стимулы один раз за шаг. Зрение учитывает дальность, угол и заслоняющие коробки. Слух проверяет расстояние до источника шума. Видимый объект имеет приоритет перед услышанным. При равном типе контакта побеждает ближайший. `src/engine/coreModule/ecs/systems/perceptionSystem.cpp:L8-L38`, `src/engine/aiModule/perception.cpp:L5-L40`.

Настройте в `PerceptionComponent` имена выходных ключей. Непустые имена должны ссылаться на разные подходящие ключи `Local`. `TargetKey` получает `EntityRef` только при видимости, `PositionKey` хранит `Vector3` даже при воспоминании. `SeenKey` и `HeardKey` — разные `Bool`. После потери контакта оба становятся ложными. `src/engine/coreModule/ecs/components/behaviorTreeComponent.cpp:L23-L76`.

У `SteeringComponent` явный вызов `setGoal` перекрывает `UsePerception` и `TargetId`. Режим `FollowPath` требует доступного запроса. Режим `Arrive` по умолчанию движется прямо. `Drive=Transform` перемещает корневой объект, `Manual` только вычисляет скорость, `Motor` задаёт горизонтальную скорость персонажу. Активный привод нельзя совмещать с деревом, управляющим мотором. `src/engine/coreModule/ecs/components/steeringComponent.cpp:L26-L35`, `src/engine/coreModule/ecs/components/steeringComponent.h:L6-L34`, `src/engine/coreModule/ecs/systems/steeringSystem.cpp:L12-L62`, `src/engine/coreModule/ecs/systems/steeringSystem.cpp:L95-L147`.

!!! bug "Подозрение"
    `GridCellHash` вычисляет `hash(x) ^ (hash(z) << 1)` (`src/engine/aiModule/navigation/pathQuery.cpp:L13-L17`). Для `std::hash<int>` на типичных реализациях это тождество, поэтому разные пары ячеек могут давать равный хэш. Корректность `unordered_map` не страдает (есть `operator==`), возможна лишь деградация производительности. Без замеров не проверялось.

### 4.9 Юнит-тесты

Модуль покрыт автономными тестами `testModule/unit/ai/main.cpp` (сценарии `basics`, `selector`, `paths`): запись/версии/`takeChanges` blackboard, запрет записи в `Input`, `Sequence`, декоратор, `Wait`, `pause`, отрицательный `dt`, порядок `Selector`, `StraightLinePathQuery` и `GridPathQuery` (радиус, откат на прямую, невалидная сетка) (`testModule/unit/ai/main.cpp:L82-L198`, `:L202-L204`). Цель сборки `ikigai_ai_under_test` линкует `aiModule` с `expression.cpp`, `variableContext.cpp` и др. без ECS и редактора (`testModule/CMakeLists.txt:L67-L87`, регистрация `:L113-L115`).

## 5. Жизненный цикл ключевых объектов

- **Definition**: создаётся `BehaviorTreeLoader::createResource` (`src/engine/resourceModule/behaviorTreeManager.cpp:L18-L23`), заменяется при reload (новая `revision`), разделяется всеми instance (`shared_ptr<const>`).
- **Instance**: конструктор создаёт задачи, декораторы и сервисы из фабрик для каждого узла **один раз** (`behaviorTreeInstance.cpp:L6-L47`); объекты-задачи переиспользуются между входами в узел, поэтому состояние задачи нужно инициализировать в `enter`. Деструктор вызывает `stop()`, подавляя исключения (`:L48-L53`).
- **Узел**: `enterOnPath` (`generation++`, `decorator.enter`, `service.activate` + первый `update`, `task->enter`) -> активен -> `leave` (`task->exit(reason)`, `host->release`, `decorator.exit`, `generation++`) (`:L88-L174`).
- **Pause/restart**: `pause(true)` освобождает мотор для всех узлов пути; `pause(false)` инвалидирует кэши декораторов (`:L724-L741`). `restart()` = `stop()` + новый inbox + сброс кэшей (`:L712-L723`).
- **Диагностика**: `snapshot()` отдаёт JSON (активный путь, blackboard, счётчики, кольцо трассы до 128 событий) (`:L760-L808`); `BehaviorTreeComponent::diagnostics` добавляет `Revision` и `Error` (`behaviorTreeComponent.cpp:L196-L201`).

## 6. Практические примеры

### 6.1 Подключить дерево к NPC

На NPC с ID 10 и собственным мотором задайте следующие компоненты. В сцене должен существовать объект с ID 20. Для ключа `Candidate` укажите этот ID как источник входного значения. `src/EcsDemo.cpp:L38-L52`, `src/engine/coreModule/ecs/components/variableContextComponent.cpp:L114-L126`, `src/engine/coreModule/ecs/components/variableContextComponent.cpp:L159-L163`.

```json
[
  { "VariableContextComponentType": "VariableContextComponent",
    "Schema": "/ai/patrol.blackboard",
    "Variables": { "Candidate": { "Type": "EntityRef", "ObjectId": 20 } } },
  { "BlackboardComponentType": "BlackboardComponent",
    "Schema": "/ai/patrol.blackboard" },
  { "BehaviorTreeComponentType": "BehaviorTreeComponent",
    "Tree": "/ai/patrol.btree",
    "Motor": { "ObjectId": 10, "Component": "CharacterMotorComponent" } }
]
```

Убедитесь, что у объектов есть трансформы. Сравните `ActivePath` из `diagnostics()` при удалении кандидата от NPC на расстояние больше 8 и при его приближении. В первом случае ожидается `patrol`, во втором — `chase`. `assets/game/ai/patrol.btree:L7-L27`, `src/engine/coreModule/ecs/components/behaviorTreeComponent.cpp:L196-L201`, `src/engine/aiModule/behaviorTree/behaviorTreeInstance.cpp:L760-L767`.

### 6.2 Зарегистрировать собственную задачу

`src/EcsDemo.cpp:L10-L37` показывает полный цикл: класс задачи, компилятор параметров, регистрация в `BehaviorRegistry::defaults()`.

!!! warning "Не подтверждено"
    `src/EcsDemo.cpp` исключён из обычной сборки движка. В тестовой цели используются отдельные файлы `ecsDemo/example.cpp` и `ecsDemo/systems.cpp`. Для собственного примера зарегистрируйте задачу до компиляции дерева. `cmake/EngineFeatures.cmake:L25-L26`, `testModule/CMakeLists.txt:L58-L61`, `src/EcsDemo.cpp:L23-L37`.

`src/EcsDemo.cpp:L10-L21` (задача) и `:L25-L33` (регистрация, фрагмент):

```cpp
class MarkAlertTask final : public IKIGAI::AI::BehaviorTask {
public:
	explicit MarkAlertTask(IKIGAI::AI::BlackboardKeyId key) : mKey(key) { }
	IKIGAI::AI::TaskResult enter(IKIGAI::AI::TaskContext& context) override {
		context.blackboard.write(mKey, true);
		return IKIGAI::AI::TaskResult::Success;
	}
};
// registry.addTask("Example.MarkAlert", [](const nlohmann::json& document, const BlackboardSchema& schema) -> TaskFactory {
//   const auto parameters = readDescriptor<KeyParameters>(document);
//   const auto key = schema.key(parameters.Key);  // имя -> id на загрузке
//   if (type != Bool || access != Local) throw ...; return [key] { return std::make_unique<MarkAlertTask>(key); }; });
```

(Второй блок сокращён комментариями; точный код - в файле.) Шаблон того, что требует контракт: компилятор параметров получает `json` и схему, **бросает** на невалидных данных, возвращает фабрику, а не объект. Для долгих задач вернуть `Running` из `enter`, а завершать через `tick` (при `ticks() == true` либо по `wakeTime()`) или через `context.token.complete(...)` из другого потока.

Минимальный JSON-узел под эту задачу: `{ "Id": "alert", "Type": "Example.MarkAlert", "Parameters": { "Key": "Alerted" } }` (схематичный пример; ключа `Alerted` в `patrol.blackboard` нет, его нужно добавить как `Bool`).

## 7. Конфигурация

| Ключ / опция | Где | По умолчанию |
|---|---|---|
| `Mode` (`Once`/`Loop`) | `.btree` | `Loop` |
| `TransitionBudget` | `.btree` | 256, допустимо 1..65536 |
| `AbortTimeout` (с) | `.btree` | 1.0 |
| `Interval` сервиса (с) | `.btree` | 0.2 |
| `Tree`, `Motor` | `BehaviorTreeComponent::Descriptor` | пусто; пустой `Tree` останавливает компонент |
| `Schema`, `Context`, `Bindings` | `BlackboardComponent::Descriptor` | `Context` пусто = свой `VariableContextComponent` |
| `USE_AI` | CMake (`cmake/EngineOptions.cmake:L7`) | ON; при OFF модуль, компонент, система, загрузчики и редакторские хуки не собираются (`cmake/EngineFeatures.cmake:L29-L45`, определение `USE_AI=0/1` - `:L70`) |
| `USE_PHYSICS_3D` | CMake | без него `CharacterBehaviorHost::bind` бросает исключение |

### 7.1 Проверка в сцене с дверью

Подключите пак `demo_navigation` и передайте движку `--scene=scenes/navigation-gate.json`. Нажмите F5. У двери есть `NavObstacleComponent` и собственный `SteeringComponent` в режиме `Seek`. У разведчика `Scout` включены `FollowPath` и `UsePerception`. Проследите, как движение двери меняет доступность прохода, и сравните момент появления контакта с началом движения разведчика. `assets_packs/demo_navigation/scenes/navigation-gate.json:L304-L364`, `assets_packs/demo_navigation/scenes/navigation-gate.json:L587-L627`.

Для полёта откройте `--scene=scenes/navigation-flight.json`. Если агент стоит, проверьте наличие запроса, контакта и маршрута по отдельности. `FollowPath` возвращает нулевую скорость при отсутствии любого обязательного входа. `src/engine/coreModule/ecs/systems/steeringSystem.cpp:L15-L62`.

## 8. Ограничения и типичные ошибки

- В одной сцене допустим только один активный `NavMeshComponent` с трансформом. `GridPathQuery` игнорирует препятствия. `src/engine/coreModule/ecs/systems/navigationSystem.cpp:L7-L35`, `src/engine/aiModule/navigation/pathQuery.cpp:L52-L56`.
- Дерево и `BlackboardComponent` должны ссылаться на **один и тот же** путь схемы (сравнение после нормализации), иначе ошибка `different schemas`.
- Задачу нельзя писать в `Input`/`Computed` ключ: компилятор `SetBlackboardValue` бросит исключение на загрузке (`builtinTasks.cpp:L186-L192`).
- `TimeLimit` без `Self`/`Both` не компилируется. Для `Cooldown` это не требуется.
- Один `CharacterMotorComponent` нельзя делить с `ThirdPersonController`.
- Задача, возвращающая `false` из `abort`, обязана позвать `abortComplete()`, иначе дерево ждёт `AbortTimeout` и обрывает задачу принудительно (запись `abort-timeout`).
- Трасса хранит только 128 событий; `snapshot()` - JSON, не бинарный.

!!! bug "Подозрение"
    `tickPath` определяет, какой `Parallel`-ветке принадлежит путь, сравнением `branch.path.data() == path.data()` (`src/engine/aiModule/behaviorTree/behaviorTreeInstance.cpp:L388-L398`). Это сравнение адресов буфера `std::vector`; оно полагается на то, что вектор не перевыделяется между вызовами. Фактического сбоя не наблюдалось, это замечание о хрупкости.

## 9. Связанные уроки курса

- [Behavior trees в игровом AI](../../course/c7-gameplay/behavior-trees.md)
- [A*, навигационные поверхности и объёмы](../../course/c7-gameplay/navigation.md)
- Смежные страницы: [expressions-variables](../foundation/expressions-variables.md), [ecs](../core/ecs.md), [скриншоты](screenshots.md), [аудио](audio.md).
