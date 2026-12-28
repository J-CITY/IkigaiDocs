---
title: "C1.3 Планирование систем"
description: "Наборы чтения и записи, граф конфликтов, жадные батчи и топологическое расписание runAfter/runBefore по 18 фазам, отложенные структурные правки и проверка доступа во время выполнения"
verified_at: 8759b97a
---

# C1.3 Планирование систем

Урок C1.1 ответил на вопрос «когда запускать фазы», урок C1.2 — «как лежат данные». Теперь вопрос «в каком порядке и какие системы можно запускать одновременно». Справочник: [ECS](../../engine/core/ecs.md), раздел о `SystemManager`, и [Задачи](../../engine/core/tasks.md).

Предпосылки: C1.1, C1.2; базовые графы (ориентированный ациклический граф, топологическая сортировка).

## 1. Задача

Система — функция над набором компонентов («применить скорость к позиции», «обновить layout»). Систем десятки, многие работают с разными данными и могли бы идти параллельно на разных потоках. Но параллелизм нужно доказать, а не предположить:

- две системы, **пишущие** один тип, дают гонку данных;
- система, **читающая** тип, и система, **пишущая** тот же тип, дают недетерминированный результат;
- некоторые системы нужны в строго заданном порядке (сначала layout, потом ввод GUI) независимо от данных;
- структурные правки (создание и удаление сущностей, добавление компонентов) нельзя делать посреди обхода (урок C1.2, 3.4).

Планировщик получает от каждой системы **объявление доступа** и выдаёт расписание: порядок и группы систем, внутри которых конфликтов нет. Затем исполнитель запускает группу параллельно, а правки применяет между группами.

## 2. Базовые понятия

- **Система (system)** — наследник `ECS::System` с обработчиками фаз (`src/engine/ecsModule/systemManager.h:L96-L131`).
- **Фаза (phase)** — значение `SystemPhase`; всего 18: `Awake, Start, SceneStart, BeginFrame, ObjectFixedUpdate, FixedUpdate, Physics3D, Physics2D, FinishFixedUpdate, Update, BeforeObjectUpdate, ObjectUpdate, AfterObjectUpdate, Present, ObjectLateUpdate, LateUpdate, Destroy, Legacy` (`src/engine/ecsModule/systemManager.h:L28-L48`). Фазы запускает вызывающий код (в движке — `Scene`, урок C1.1), расписание строится для каждой фазы отдельно.
- **Набор чтения \(R\) и записи \(W\)** — множества типов компонентов (`mReads`, `mWrites`) и отдельные множества «ресурсов» (`readsResource`, `writesResource`), например менеджер звука.
- **Конфликт** между системами \(a\) и \(b\) — наличие общего элемента, если хотя бы одна его пишет: \(W_a\cap(R_b\cup W_b)\ne\emptyset\) или \(W_b\cap R_a\ne\emptyset\).
- **Граф конфликтов** — неориентированный граф, вершины — системы, рёбра — конфликты.
- **Явные зависимости** `runAfter(name)` и `runBefore(name)` — ориентированные рёбра порядка, не связанные с данными.
- **Батч (batch)** — группа систем фазы, внутри которой нет конфликтов и зависимостей: их можно запускать одновременно. Батчи идут один за другим.
- **Exclusive** — система, которая должна идти одна в своём батче (`mExclusiveBatch`).
- **CommandBuffer** — буфер отложенных структурных команд, которые применяются после батча.

!!! abstract "Теория"
    Построение порядка по явным рёбрам — топологическая сортировка (A. B. Kahn, «Topological sorting of large networks», Communications of the ACM, 5(11), 1962). Разбиение операций с конфликтами на параллельные группы — раскраска графа конфликтов; жадная раскраска описана, например, в D. J. A. Welsh, M. B. Powell, «An upper bound for the chromatic number of a graph and its application to timetabling problems», The Computer Journal, 10(1), 1967. Идею «список задач и свободные процессоры» ввёл R. L. Graham, «Bounds for certain multiprocessing anomalies», Bell System Technical Journal, 45(9), 1966.

## 3. Математика

### 3.1 Условие конфликта

Для системы \(s\) обозначим \(R_s\) и \(W_s\) её множества чтения и записи (отдельно для компонентов, отдельно для ресурсов). Системы \(a,b\) конфликтуют, если

\[
C(a,b)\;=\;\big(W_a\cap(R_b\cup W_b)\ne\emptyset\big)\;\lor\;\big(R_a\cap W_b\ne\emptyset\big).
\]

Чтение-чтение конфликтом не является. Условие симметрично: первая скобка охватывает «\(a\) пишет, \(b\) читает или пишет», вторая — «\(a\) читает, \(b\) пишет». Отсюда вывод, не зависящий от числа потоков: \(C\) определяется только объявленными множествами, поэтому расписание можно построить один раз и переиспользовать, пока набор систем не изменился.

### 3.2 Расписание как раскраска с порядком

Пусть \(V\) — системы фазы, \(E_o\) — ориентированные рёбра порядка (после транзитивного замыкания через системы, не участвующие в фазе), \(E_c\) — рёбра конфликтов. Нужно разбить \(V\) на последовательность батчей \(B_1,\dots,B_k\) так, чтобы:

1. внутри батча нет рёбер \(E_c\) и \(E_o\);
2. для каждого ребра \((u\to v)\in E_o\) батч \(u\) строго раньше батча \(v\);
3. \(k\) минимально (меньше батчей — больше параллелизма).

Без порядка это раскраска графа \(E_c\) в \(k\) цветов, то есть NP-трудная задача при произвольном \(E_c\). Поэтому на практике применяют жадные эвристики; результат зависит от порядка обработки вершин.

### 3.3 Жадный проход «против последнего батча»

Берём системы в топологическом порядке \(v_1,v_2,\dots\). Для каждой смотрим только **последний** созданный батч \(B_{last}\): если \(v_i\) не конфликтует и не зависит ни от кого из него, добавляем её туда, иначе открываем новый батч. Это раскладка «по интервалам»: каждый батч — непрерывный отрезок топологического порядка.

Пример потери. Три системы без явных рёбер в порядке \(a,b,c\): \(a\) читает \(X\), \(b\) пишет \(X\), \(c\) читает \(X\). Жадный проход даёт \([a],[b],[c]\) — три батча, потому что \(c\) сравнивается только с \(b\). Оптимум — \([a,c],[b]\), два батча. Эвристика платит лишним батчем за простоту: сравнение только с последним батчем ограничивает число проверок пар величиной \(O(|V|\cdot b_{max})\), где \(b_{max}\) — максимальный размер батча.

### 3.4 Сложность

Пусть \(n=|V|\), \(e\) — число рёбер порядка, \(a\) — средний размер множеств \(R\cup W\) (операции с хеш-множествами \(O(1)\) в среднем).

- **Топологическая сортировка с приоритетной очередью:** \(O((n+e)\log n)\) — каждая вершина один раз входит в очередь.
- **Проверка конфликта пары:** \(O(a)\): перебираем один набор и ищем в другом.
- **Жадные батчи:** для каждой системы сравнение с членами последнего батча: \(O(n\,b_{max}\,a)\).
- **Замыкание рёбер через неучаствующие системы** (раздел 5.3): для каждой активной системы обход предшественников: \(O(n\,(n+e))\) в худшем случае.

Перестроение происходит лениво, только когда набор систем изменился (флаг «грязный»), поэтому амортизированная цена на кадр ноль.

## 4. Алгоритм по шагам

```text
rebuild():                                    # при изменении набора систем
  1. собрать predecessors[i] из runAfter и runBefore по именам
     (неизвестное имя -> ошибка)
  2. orderSystems(все системы)                # проверка цикла на всём графе
  3. для каждой фазы p:
       active = системы, участвующие в p
       для каждой active системы: predecessors' = предшественники,
           прошедшие через неактивные узлы (обход вглубь)
       order = topo(active, predecessors', key=(priority, номер регистрации))
       batches = greedy(order)

greedy(order):
  batches = []
  for s in order:
      if s.exclusive or batches.empty or
         any(m in batches.last : m.exclusive or conflict(s,m) or m in s.predecessors):
          batches.push([])
      batches.last.push(s)

runPhase(p):
  for batch in schedule[p]:
      if |batch| == 1: run inline, затем применить CommandBuffer
      else: запустить все системы (пул или inline), каждая пишет в свой CommandBuffer
            дождаться всех, затем применить буферы по порядку расписания
```

Решения, которые стоит обосновать:

- **Приоритет и номер регистрации** разрывают ничьи в топологической сортировке, чтобы расписание было детерминированным.
- **Пустое объявление доступа = конфликт со всеми.** Система, которая ничего не объявила, может трогать что угодно, поэтому безопасно считать её несовместимой с любой другой.
- **Рёбра через неактивные узлы.** Если \(A\to B\to C\), а \(B\) в этой фазе молчит, порядок \(A\to C\) всё равно нужен: он следует из транзитивности.
- **Буферы применяются в порядке расписания,** а не завершения потоков: результат не зависит от гонки потоков.

## 5. Как это сделано в IkigaiEngine

### 5.1 Что описывает система

Поля метаданных (`src/engine/ecsModule/systemManager.h:L120-L131`):

```cpp
// src/engine/ecsModule/systemManager.h:L120-L131
	// Metadata for Graph
	std::string mName;
	std::unordered_set<ComponentType> mReads;
	std::unordered_set<ComponentType> mWrites;
	// Lower values run earlier. Equal values keep registration order.
	int mPriority = 0;
	// Runs alone on the thread invoking the phase.
	bool mExclusiveBatch = false;
	// Avoid submitting a shared batch to the worker pool if every system prefers inline execution.
	bool mPreferInline = false;
	// Shared batches are always checked. Opt in to the same checks when alone.
	bool mValidateAccess = false;
```

Кроме них есть ресурсы (`readsResource<T>`, `writesResource<T>`) и рёбра `runBefore/runAfter` (`src/engine/ecsModule/systemManager.h:L96-L118`). Для систем из `SystemBuilder` и `MultiPhaseSystem<Cs...>` множества выводятся из шаблонных параметров: `Read<T>` и `const T` кладутся в чтения, остальное в записи (`src/engine/ecsModule/systemBuilder.h:L55`, `src/engine/ecsModule/access.h:L5-L41`). В штатных системах движка множества заполняются вручную в конструкторе (раздел 5.5).

### 5.2 Конфликт

```cpp
// src/engine/ecsModule/systemManager.cpp:L358-L361
bool systemsAccessConflict(const SystemScheduleView& left, const SystemScheduleView& right) noexcept {
	return !left.declaresAccess() || !right.declaresAccess() || accessSetsConflict(left.reads, left.writes, right.reads, right.writes)
		|| accessSetsConflict(left.resourceReads, left.resourceWrites, right.resourceReads, right.resourceWrites);
}
```

Это формула 3.1, применённая отдельно к компонентам и ресурсам (`src/engine/ecsModule/systemManager.cpp:L295-L311`), плюс правило «ничего не объявил — конфликтует со всеми» (`declaresAccess`, `src/engine/ecsModule/systemAccessConflict.h:L25-L27`).

### 5.3 Топологический порядок

`orderSystems` — алгоритм Кана с приоритетной очередью: готовые вершины (нет необработанных предшественников) лежат в куче с ключом \((\text{priority},\text{номер регистрации})\); цикл приводит к исключению со списком систем (`src/engine/ecsModule/systemManager.cpp:L313-L354`). Рёбра строятся из имён: `runAfter(x)` добавляет \(x\) в предшественников, `runBefore(x)` добавляет текущую систему предшественником \(x\); неизвестное имя — `logic_error` (`src/engine/ecsModule/systemManager.cpp:L386-L402`). Проверка цикла выполняется на всех системах сразу, даже в неактивных фазах (`:L413-L414`).

Расписание строится для каждой из 18 фаз отдельно (`:L416-L473`). Рёбра через системы, не имеющие обработчика в этой фазе, сохраняются обходом вглубь (`:L441-L460`, комментарий «Preserve ordering through a node that has no callback in this phase»).

### 5.4 Жадные батчи

```cpp
// src/engine/ecsModule/systemManager.cpp:L364-L378
std::vector<std::vector<size_t>> buildSystemBatches(const std::vector<SystemScheduleView>& systems) {
	std::vector<std::vector<size_t>> batches;
	for (const size_t index : orderSystems(systems)) {
		const SystemScheduleView& system = systems[index];
		const auto blocksSameBatch = [&](size_t existing) {
			return systems[existing].exclusiveBatch || systemsAccessConflict(system, systems[existing])
				|| std::ranges::find(system.predecessors, existing) != system.predecessors.end();
		};
		if (system.exclusiveBatch || batches.empty() || std::ranges::any_of(batches.back(), blocksSameBatch)) {
			batches.push_back({});
		}
		batches.back().push_back(index);
	}
	return batches;
}
```

Это ровно «жадный проход против последнего батча» из раздела 3.3, и потеря из примера \(a,b,c\) в нём присутствует. Проверка `predecessors` нужна потому, что зависимость без конфликта данных (например, `GuiInputSystem` после `GuiLayoutSystem`) тоже обязана развести системы по разным батчам.

!!! info "Вывод"
    Жадность против последнего батча теряет параллелизм по сравнению с более общей раскраской, но даёт простую гарантию: порядок батчей совместим с топологическим порядком, а каждый батч — непрерывный отрезок. Сколько параллелизма движок реально теряет, не измерялось; ниже, в разделе 5.5, видно, что на штатном наборе систем эта проблема вторична.

### 5.5 Какие системы реально зарегистрированы

Регистрация в `Core::Core` (`src/engine/coreModule/core/core.cpp:L374-L384`): `ScriptSystem` (при `USE_LUA`), `GuiLayoutSystem`, `GuiInputSystem`, `GuiWidgetSystem`, `GuiFieldSystem`, `GuiAnimationSystem`, `PropertyAnimationSystem`, `InputSystem` и три аудио-системы. Параметры каждой читаются из конструктора:

| Система | Фазы | priority | exclusive | Чтение | Запись | runAfter | Источник |
|---|---|---|---|---|---|---|---|
| `ScriptSystem` | Awake, Start, FixedUpdate, Update, LateUpdate, Destroy | 0 | да | `ScriptComponent` | — | — | `src/engine/coreModule/ecs/systems/scriptSystem.cpp:L13-L19` |
| `GuiLayoutSystem` | Update | 5 | да | `LayoutComponent` | `LayoutComponent` | — | `src/engine/guiModule/guiLayoutSystem.cpp:L146-L154` |
| `GuiInputSystem` | Update | 11 | да | не объявлено | не объявлено | `GuiLayoutSystem` | `src/engine/guiModule/guiInputSystem.cpp:L110-L116` |
| `GuiWidgetSystem` | Update | 12 | да | `ClipComponent`, `LayoutComponent` | Checkbox, Slider, ProgressBar, LoadingSpinner, ScrollView, Transform, VectorShape, Interaction | `GuiInputSystem` | `src/engine/guiModule/guiWidgetSystem.cpp:L54-L66` |
| `GuiFieldSystem` | Update, Destroy | 13 | да | — | TextInput, ComboBox, Interaction, SdfText | `GuiInputSystem` | `src/engine/guiModule/guiFieldSystem.cpp:L39-L50` |
| `GuiAnimationSystem` | Update | 14 | да | `InteractionComponent` | GuiAnimation, Transform, VectorShape, SdfText, Sprite, SpriteAnimate, Label | — | `src/engine/guiModule/guiAnimationSystem.cpp:L10-L25` |
| `PropertyAnimationSystem` | Update | 15 | да | — | `PropertyAnimationComponent` | — | `src/engine/coreModule/ecs/systems/propertyAnimationSystem.cpp:L9-L17` |
| `InputSystem` | Update | 20 | да | `InputComponent` | — | — | `src/engine/coreModule/ecs/systems/inputSystem.cpp:L7-L15` |
| `AudioListenerGatherSystem` | LateUpdate | 30 | нет, `mPreferInline` | `AudioListenerComponent`, `TransformComponent`; ресурс `ListenerFrame` на запись | — | — | `src/engine/coreModule/ecs/systems/audioSystem.cpp:L40-L52` |
| `AudioSourceGatherSystem` | LateUpdate | 30 | нет, `mPreferInline` | `AudioComponent`, `TransformComponent`; ресурс `SourceFrame` на запись | — | — | `src/engine/coreModule/ecs/systems/audioSystem.cpp:L72-L84` |
| `AudioSystem` | LateUpdate | 30 | да, `mValidateAccess` | `AudioComponent`; ресурсы `ListenerFrame`, `SourceFrame` чтение, `AudioManagerAL` запись | — | оба gather | `src/engine/coreModule/ecs/systems/audioSystem.cpp:L101-L116` |

Плюс системы **сцены**, которые `Scene` регистрирует лениво при первом `runScheduledPhase`: объектные коллбэки (`Scene.Object.FixedUpdate`, `.Update`, `.LateUpdate`) и системы `EngineSceneSimulation` (физика, ragdoll, дерево поведения, частицы, разрушение, окружение и другие) (`src/engine/sceneModule/scene.cpp:L177-L195`, `src/engine/coreModule/ecs/sceneSimulationHost.cpp:L111-L207`). Все они созданы через `SceneSystem`, у которого вызван `setLegacyImmediateExecution()` (`src/engine/sceneModule/scene.cpp:L21-L28`), а `makeView` трактует такую систему как exclusive (`src/engine/ecsModule/systemManager.cpp:L404-L407`). Расписание фазы строится из них по цепочкам `runAfter` (пример `FinishFixedUpdate`: `BehaviorTree.ApplyCommands` затем `Character.FixedUpdate`, `VariableContext.Update`, `BehaviorTree.Update`, `SkeletalStateGraph.Update`, `Ragdoll.AfterAnimation`, `Scene.AfterAnimationHook`, `sceneSimulationHost.cpp:L139-L161`).

!!! info "Вывод"
    На штатном наборе систем параллельный батч встречается ровно один: пара gather-систем аудио в `LateUpdate`, и обе помечены `mPreferInline`, а у батча `preferInline` по умолчанию `true`, так что исполнитель в пул их не отправляет (`src/engine/ecsModule/systemManager.h:L156-L159`, `src/engine/ecsModule/systemManager.cpp:L227`, `:L469`). Все остальные системы — одиночки. Механизм конфликтов и пул готовы, но в production-наборе почти ничего не распараллеливается: это вывод из таблицы, а не результат профилирования.

!!! warning "Не подтверждено"
    Документация движка (`docs/handbook/engine/core/ecs.md`, wiki `access-based-system-batching`) перечисляет штатные системы без четырёх GUI-систем (`GuiInput`, `GuiWidget`, `GuiField`, `GuiAnimation`) и ссылается на `core.cpp:L370-L376`; сейчас регистрация находится на строках 374-384. Здесь использован список из кода. Запуск с реальным пулом, где батч из нескольких систем уходит в `TaskSystem`, не выполнялся.

### 5.6 Исполнение батча

```mermaid
flowchart TD
    A["runPhase(phase)"] --> B{"перестроить?<br/>mIsDirty"}
    B -- да --> C["rebuildBatches()"]
    B -- нет --> D
    C --> D["для батча"]
    D --> E{"систем в батче"}
    E -- "1" --> F["inline: runSystem"]
    F --> G["buffer.execute(world)"]
    E -- ">1" --> H{"executor есть, не preferInline,<br/>нет структурной брони?"}
    H -- да --> I["JobBatch: по заданию на систему"]
    H -- нет --> J["последовательно inline"]
    I --> K["ждать все"]
    J --> K
    K --> L["buffer.execute по порядку расписания"]
    G --> D
    L --> D
```

Исполнитель в `Core` — `makeTaskSystemBatchExecutor`: для батча из двух и более систем создаёт `JobBatch`, подаёт по заданию на систему и ждёт с помощью; если пул не готов или поток уже рабочий, возвращает `false` и `SystemManager` исполняет батч inline (`src/engine/coreModule/ecs/systemBatchExecutor.cpp:L31-L74`). Живёт он на стороне `Core`, а `ecsModule` об `TaskSystem` ничего не знает: инъекция при создании мира (`src/engine/coreModule/core/core.cpp:L356-L357`).

### 5.7 Структурные правки: CommandBuffer

Каждой системе общего батча выдаётся собственный `CommandBuffer` (`std::vector<SystemJobResult>` с полем `buffer`, `src/engine/ecsModule/systemManager.cpp:L20-L24`, `:L214-L224`). Структурная правка, записанная в буфер, ставится в очередь по `EntityHandle` (`addComponent`, `removeComponent`, `destroyEntity`), а сущность, созданная прямо в буфере, адресуется `PendingEntity` (`src/engine/ecsModule/commandBuffer.h:L17-L60`). Применяются буферы в порядке расписания после завершения батча, **даже если соседняя система упала** (`src/engine/ecsModule/systemManager.cpp:L250-L272`); потом выбрасывается первое исключение по приоритету «система, затем диспетчеризация, затем воспроизведение» (`:L273-L285`). Устаревшие handle при воспроизведении пропускаются (`commandBuffer.h:L58-L60`). Такой порядок гарантирует, что результат не зависит от порядка завершения потоков.

В одиночном батче система исполняется сразу, а затем применяется её буфер (`systemManager.cpp:L207-L211`). При этом структурные правки допускаются в самом коллбэке, если система не проверяется (`allowImmediateStructuralChanges`, `:L190-L203`); для остальных `StorageScope` из C1.2 бросает ошибку.

### 5.8 Проверка доступа во время выполнения

Объявленные множества — это обещание, и движок проверяет его. `SystemAccessScope` создаётся вокруг вызова системы и включён, если система в общем батче (`!allowImmediateStructuralChanges`) или имеет `mValidateAccess` (`src/engine/ecsModule/systemManager.cpp:L196-L197`). Любой доступ к компоненту или ресурсу, которого нет в множествах, бросает `logic_error`:

```cpp
// src/engine/ecsModule/componentManager.cpp:L673-L681
void SystemAccessScope::requireComponent(const ComponentManager& manager, ComponentType type, AccessMode mode) {
	requireWorld(manager);
	if (const auto* scope = sCurrent; scope && scope->mChecked) {
		if (!scope->mWrites.contains(type) && (mode == AccessMode::Write || !scope->mReads.contains(type))) {
			throw std::logic_error(
				"ECS system " + std::string(scope->mSystem) + " has undeclared component access for type " + std::to_string(type.value()));
		}
	}
}
```

Тип в записи разрешает и чтение; тип только в чтении не разрешает запись. Аналогично для ресурсов (`:L683-L692`). Каждый вход в `forEach` и `getComponentsArray` вызывает `requireComponent` (`src/engine/ecsModule/componentManager.h:L1256-L1258`, `:L1400`). Система сцены (legacy) и система в одиночном батче без `mValidateAccess` не проверяются.

!!! info "Вывод"
    Проверка делает разрешимой задачу, которую статически не решить: код системы вызывает произвольные функции, и объявление могло устареть. Цена — исключение в рантайме, и только в тех путях кода, которые реально исполнились. Это страховка от гонки, но не её доказательство.

## 6. Стоимость

- **Построение.** Один раз при изменении набора систем: \(O((n+e)\log n)\) на сортировку и до \(O(n(n+e))\) на замыкание рёбер (раздел 3.4). В штатном наборе \(n\) не больше десятка на фазу, то есть порядка микросекунд (оценка, измерений нет). Перестроение лениво, при первом `runPhase` после регистрации (`src/engine/ecsModule/systemManager.cpp:L146-L150`).
- **На кадр.** Для каждой фазы: проход по батчам, на каждую систему — `SystemAccessScope` (если включён), `StorageScope` Query, при единственной системе — создание `CommandBuffer` на стеке. `runPhase` также берёт мьютекс расписания дважды (вход и выход, `systemManager.cpp:L144-L161`).
- **Параллелизм.** Фактическое ускорение определяется только размером батчей: по таблице 5.5 это почти всегда 1, поэтому накладные расходы пула не окупаются и не платятся (inline).
- **Потенциал.** Если снять `mExclusiveBatch` у GUI-систем (упражнение 1), число батчей в фазе `Update` падает с 8 до 5. Но `GuiInputSystem` не объявляет доступ вовсе, а `PropertyAnimationSystem` и `GuiAnimationSystem` по комментариям в коде могут писать произвольные компоненты (`src/engine/coreModule/ecs/systems/propertyAnimationSystem.cpp:L13-L14`, `src/engine/guiModule/guiAnimationSystem.cpp:L14-L15`); значит, потенциал мнимый, пока объявление неполное.

## 7. Альтернативы и современная практика

!!! abstract "Теория"
    - **Unity DOTS.** Каждая система объявляет запросы; планировщик строит зависимости заданий (`JobHandle`) по типам компонентов, а структурные правки идут через `EntityCommandBuffer` и точки синхронизации. Параллелизм задаётся заданиями (`IJobEntity`, `IJobChunk`) внутри системы, а не группами систем.
    - **Bevy.** Расписание (`Schedule`) строит граф систем по их параметрам (`Query`, `Res`, `ResMut`), явные порядки задаются `before`/`after`/`chain`, структурные правки идут в `Commands` и применяются в точках синхронизации. Исполнитель многопоточный, запускает систему, как только её зависимости и доступы свободны (не по батчам).
    - **flecs.** Конвейер (`pipeline`) собирает системы по фазам, внутри фазы порядок по объявлению; многопоточность запускает системы по очереди, а запросы дробят на потоки; структурные правки откладываются на время итерации (`defer`).
    - **Frame graph / task graph** (рендер, C2.6) — тот же граф зависимостей по ресурсам, но на уровне проходов GPU.

Общий вывод: все варианты строят граф по чтению/записи, различаются точкой параллелизма. IkigaiEngine выбрал самую простую форму — батчи («барьеры» между группами) — и положил на неё проверку доступа во время выполнения. Динамический вариант (запускать систему при готовности зависимостей, как Bevy) убирает барьеры и теряет меньше параллелизма, но усложняет планировщик и отладку детерминизма.

## 8. Упражнения

1. **Батчи для штатных систем (основное).** Для фазы `Update` постройте расписание движка по таблице 5.5.
   - a) Определите порядок по алгоритму Кана с ключом (priority, регистрация). Ответ: `ScriptSystem`, `GuiLayoutSystem`, `GuiInputSystem`, `GuiWidgetSystem`, `GuiFieldSystem`, `GuiAnimationSystem`, `PropertyAnimationSystem`, `InputSystem` (`GuiInput` ждёт `GuiLayout`, `GuiWidget` и `GuiField` ждут `GuiInput`, остальные готовы сразу).
   - b) Раскройте батчи при фактических флагах: все системы exclusive, значит, 8 батчей по одной системе.
   - c) Контрфактический вариант: снимите `exclusive` у всех восьми. Посчитайте по жадному проходу с учётом правила «пустое объявление конфликтует со всеми». Проверьте себя: должно получиться 5 батчей `[Script, GuiLayout]`, `[GuiInput]`, `[GuiWidget]`, `[GuiField]`, `[GuiAnimation, PropertyAnimation, Input]`. Объясните каждую границу (какой общий тип или какое отсутствие объявления её вызвало).
   - d) Повторите (a)-(c) для `LateUpdate` (`ScriptSystem`, два gather, `AudioSystem`). Должно получиться `[Script]`, `[Listener, Source]`, `[Audio]`. Назовите две независимые причины, по которым `AudioSystem` не попадает в средний батч (флаг exclusive и конфликт по ресурсам `ListenerFrame`/`SourceFrame`: gather пишет, он читает).
2. **Потеря жадности.** Приведите набор из четырёх систем с объявлениями, для которого `buildSystemBatches` даёт 3 батча, а оптимум равен 2, и без явных рёбер. Подсказка: пример \(a,b,c\) из 3.3 с дополнительной системой, независимой от всех. Проверьте на бумаге и затем юнит-тестом в `testModule/` (вызов `buildSystemBatches` на `SystemScheduleView`, объявленном в `src/engine/ecsModule/systemAccessConflict.h:L15-L33`).
3. **Проверка доступа.** В тестовом мире зарегистрируйте две неэксклюзивные системы без объявления записи `T`, из каждой вызовите `forEach<Write<T>>`. Какое исключение выбросится и в каком порядке применятся буферы? Сверьтесь с `systemManager.cpp:L250-L285`. Движок не менять.
4. **Дизайн.** Предложите схему, при которой `GuiInputSystem` объявляет настоящий доступ вместо «ничего»: какие компоненты он читает и пишет по коду `src/engine/guiModule/guiInputSystem.cpp`? Что нужно сделать с `PropertyAnimationSystem`, чтобы безопасно снять `exclusive`, если биндинги вызывают сеттеры произвольных компонентов? Подсказка: объявить доступ нельзя, потому что набор типов заранее неизвестен; обсудите, оставить ли флаг, или записывать изменения в `CommandBuffer`.

## См. также

- Страницы движка: [ECS: расписание систем](../../engine/core/ecs.md), [Сцены](../../engine/core/scenes.md), [Задачи и JobBatch](../../engine/core/tasks.md), [Жизненный цикл приложения](../../engine/core/app-lifecycle.md).
- Предыдущие уроки: [C1.1 Игровой цикл](game-loop.md), [C1.2 Хранение компонентов в ECS](ecs-storage.md). Дальше: [C1.4 Work-stealing](work-stealing.md).
- Родственная тема на GPU: [C2.6 Render graph](../c2-gpu/render-graph.md).
