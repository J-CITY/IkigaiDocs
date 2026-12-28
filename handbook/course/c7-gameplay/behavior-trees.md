---
title: "C7.1 Behavior trees: от FSM до event-driven BT"
description: "Чем BT отличается от FSM, HFSM и utility AI, почему движок тикает только активный путь, как работают версии ключей, observer aborts, async-токены с generation и бюджет переходов"
verified_at: ebeca4c9
---

# C7.1 Behavior trees: от FSM до event-driven BT

Урок разбирает модуль `aiModule`: как описать поведение NPC данными и при этом не платить за опрос всего дерева каждый кадр. Справочное описание модуля - на странице [AI](../../engine/gameplay/ai.md), здесь мы сравниваем подходы и выводим, почему рантайм устроен именно так. Предпосылки: цикл кадра (C1.1) и понятие версии данных из [expressions-variables](../../engine/foundation/expressions-variables.md).

## 1. Задача

NPC должен решать, что делать сейчас: идти патрулём, преследовать цель, ждать, перезаряжаться. Решение зависит от мира (цель в радиусе, цель жива), от собственного состояния (кулдаун способности) и от того, что уже выполняется (долгое движение нельзя «перезапускать» каждый кадр). Нужен формализм, который:

1. выражает приоритеты («преследуй, если можешь, иначе патрулируй»);
2. позволяет долгие действия (`Running`) и их прерывание;
3. масштабируется по числу состояний и по числу NPC;
4. описывается данными (в IkigaiEngine - JSON `.btree`, `assets/game/ai/patrol.btree:L1-L28`), а не кодом.

!!! info "Вывод"
    Для NPC главная цена - не логика одного решения, а то, **как часто** решение пересматривается. Отсюда два ключевых вопроса урока: кто инициирует пересмотр (кадр или событие) и что именно пересматривается (всё дерево или активный путь).

## 2. Базовые понятия

### 2.1 Четыре семейства

| Подход | Единица | Переходы | Слабое место |
|---|---|---|---|
| FSM | состояние | явные рёбра `S_i -> S_j` | число рёбер растёт как \(O(n^2)\) |
| HFSM | состояние с подавтоматом | рёбра между уровнями, наследование переходов | переход «наружу» всё равно хардкодится |
| BT | узел (task/composite/decorator) | нет рёбер: порядок и приоритет задаёт структура дерева | реактивность надо строить (re-tick или observer) |
| Utility AI | действие с оценкой | нет: выбирается \(\arg\max\) оценок | настройка кривых, отладка «почему выбрано это» |

**FSM.** Конечный автомат \(M = (S, E, \delta, s_0)\): \(S\) - состояния, \(E\) - события, \(\delta: S \times E \to S\) - функция переходов, \(s_0\) - начальное. Если любое состояние может перейти в любое (например, «Flee» из любого состояния при низком HP), то рёбер \(n(n-1)\): каждое новое состояние требует правки всех остальных. Это «state explosion» в практическом смысле.

**HFSM.** Состояния вкладываются: переход, объявленный на родителе, действует для всех детей. Это Harel statecharts, и это решает часть проблемы (одно ребро «Flee» на родителе вместо \(n\)), но порядок и приоритеты переходов остаются размазаны по рёбрам.

**BT.** Дерево, листья - задачи (`Task`), внутренние узлы - композиты. Каждый узел при исполнении возвращает один из трёх результатов (`TaskResult`, `src/engine/aiModule/behaviorTree/behaviorTree.h:L9`): `Success`, `Failure`, `Running`. Состояние «где мы» - не отдельная переменная, а то, какие узлы сейчас `Running`.

**Utility AI.** Каждому действию \(a\) сопоставляют оценку \(U(a) = \prod_i c_i(x_i)\) (или сумму), где \(x_i\) - входы (расстояние, здоровье), \(c_i\) - кривые отклика. Выбирается действие с максимальной \(U\). В движке utility AI нет (поиск по `src/engine/aiModule` не нашёл ничего похожего) - оно здесь для сравнения.

!!! abstract "Теория"
    Statecharts: D. Harel, «Statecharts: A visual formalism for complex systems», Science of Computer Programming 8(3), 1987. BT в играх - доклады Дж. Ислы «Handling Complexity in the Halo 2 AI» (GDC 2005) и серия материалов А. Чампандара (AIGameDev). Utility AI: D. Mark, «Behavioral Mathematics for Game AI», Cengage, 2009; Mark & Dill, «Improving AI Decision Modeling Through Utility Theory», GDC 2010.

### 2.2 Семантика композитов

- **Sequence** - «И». Идёт по детям слева направо; провал любого ребёнка = провал узла; успех всех = успех. Пока ребёнок `Running`, узел `Running`.
- **Selector** (fallback) - «ИЛИ». Пробует детей слева направо; первый успех = успех узла; провал всех = провал.
- **Parallel** - запускает детей одновременно; итог задаёт политика. В движке `RequireAll` (успех при успехе всех, первый Failure абортирует остальных) и `RequireOne` (успех на первом Success) - `src/engine/aiModule/behaviorTree/behaviorTree.h:L14-L16`.

Продолжение/остановка перебора детей в движке - три строки в `childFinished`:

`src/engine/aiModule/behaviorTree/behaviorTreeInstance.cpp:L184-L198`

```cpp
	const auto node = mPath.back();
	auto& state = mStates[node];
	const auto kind = mDefinition->nodes[node].kind;
	const bool continueChildren = kind == NodeKind::Sequence ? result == TaskResult::Success
		: kind == NodeKind::Selector						 ? result == TaskResult::Failure
															 : false;
	if (continueChildren) {
		++state.child;
		if (state.child == mDefinition->nodes[node].children.size()) {
			mPending = result;
		}
	}
	else {
		mPending = result;
	}
```

Sequence и Selector - это один и тот же код с инвертированным условием «продолжать»: Sequence продолжает на Success, Selector на Failure. Это отражение двойственности И/ИЛИ (законы де Моргана для результатов).

### 2.3 Декораторы, сервисы, blackboard

- **Декоратор** - условие на узле (`BehaviorDecorator::test`, `src/engine/aiModule/behaviorTree/behaviorTree.h:L83-L91`). Если оно ложно, вход в узел запрещён и для родителя это Failure ребёнка.
- **Сервис** - периодический побочный эффект, пока узел активен (`BehaviorService`, `src/engine/aiModule/behaviorTree/behaviorTree.h:L92-L98`). Пример: `TargetInRange` раз в `Interval` переписывает ключ `Target` (`src/engine/aiModule/services/builtinServices.cpp:L18-L46`).
- **Blackboard** - типизированная память дерева. В IkigaiEngine это вид поверх общего `DATA::VariableContext` (`src/engine/aiModule/blackboard/blackboard.h:L15-L36`): значения, версии ключей и вычисляемые переменные принадлежат контексту, а дерево имеет таблицу «ключ схемы дерева -> слот контекста».

## 3. Математика

### 3.1 Стоимость кадра: full re-tick против active path

Обозначения: \(N\) - число узлов дерева; \(d\) - глубина активного пути (число узлов от корня до текущего листа); \(b\) - верхняя граница числа детей композита; \(c_n\) - стоимость посещения узла (вызов `test`/`tick`); \(F\) - число кадров в секунду; \(M\) - число NPC.

**Классический full re-tick.** Каждый кадр обход начинается с корня и идёт до первого `Running`. Для Selector с \(k\) левыми более приоритетными детьми посещаются и они (их условия перепроверяются). В худшем случае посещается всё дерево, в среднем - путь плюс левые «сёстры» вдоль пути:

\[
T_{\text{full}} \approx c_n \,(d + \sum_{i=1}^{d} s_i),\qquad s_i = \text{число левых сестёр узла } i \text{ на пути}.
\]

При ограничении числа детей величиной \(b\) и постоянной стоимости проверки каждой левой ветки получаем \(s_i \le b-1\) и оценку \(O(d\,b\,c_n)\). Если требуется обход целых поддеревьев, худший случай достигает \(O(N\,c_n)\).

**Active path.** В упрощённой модели одной активной ветви тикается её лист (`tickPath`), а пересмотр дерева происходит на событиях. Пусть за кадр в среднем происходит \(\lambda\) событий (завершение задачи, смена версии ключа, истечение таймера), каждое стоит до \(O(d\,b\,c_n)\) (повторный `observe`/`pump`). Тогда

\[
T_{\text{path}} \approx c_{\text{leaf}} + c_v\,D + \lambda\,d\,b\,c_n,
\]

где \(c_{\text{leaf}}\) - тик одного листа (и то только если задача `ticks()` или наступил `wakeTime()`), \(D\) - суммарное число зависимостей декораторов, за которыми следит `observe` (на пути и у левых сестёр селекторов), \(c_v\) - стоимость сравнения двух `uint64_t` версий. Выигрыш \(T_{\text{full}}/T_{\text{path}}\) велик, когда \(\lambda \ll 1\), то есть решения меняются редко. Для патруля частоту событий можно оценить по трассе переходов.

!!! info "Вывод"
    Это не «бесплатно»: версионное сравнение в `observe` всё равно выполняется каждый кадр, но оно \(O(D)\) целочисленных сравнений, а не \(O(D)\) вызовов `test()`, каждый из которых может читать blackboard, вычислять выражения или считать расстояния.

### 3.2 Версионные штампы и корректность кэша

Каждый ключ \(k\) контекста имеет счётчик \(v_k \in \mathbb{N}\), возрастающий при **изменении значения** (запись равного значения не увеличивает: `src/engine/utilsModule/variables/variableContext.cpp:L141-L145`). Декоратор \(\delta\) зависит от набора ключей \(K_\delta\) и хранит снимок \(s_k\) на момент последнего вычисления. Кэш валиден, если

\[
\forall k \in K_\delta:\; v_k = s_k \;\wedge\; t < t_{\text{wake}}(\delta) \;\wedge\; \text{valid}(\delta).
\]

Утверждение: при условии, что `test()` - чистая функция от значений \(K_\delta\) и времени, кэшированный результат равен результату вызова `test()` сейчас. Доказательство: `test` зависит только от \(K_\delta\) и \(t\); \(K_\delta\) не менялись (версии равны, версия возрастает при любом изменении), а зависимость от \(t\) учтена явным моментом пробуждения \(t_{\text{wake}}\) (дедлайн Cooldown/TimeLimit), до которого результат от времени не меняется. Если декоратор зависит от ключа, не заявленного в `dependencies()`, инвариант ломается: это ответственность автора декоратора.

Заметьте асимметрию: версия - счётчик, а не флаг «грязно». Один декоратор и несколько читателей (`relevantChange` в `observe`) могут независимо сравнивать с собственным снимком; сбрасывать флаг некому.

## 4. Алгоритм по шагам

Один тик одного NPC (псевдокод, соответствует `BehaviorTreeInstance::update`):

```
update(dt):
  time += dt;  blackboard.expireEntities()
  if not aborting: services(); observe()          # события мира -> возможный abort
  for msg in inbox.drain():                       # async-завершения
      if msg.node is active leaf and msg.generation == node.generation:
          accept(msg)   else: drop                # устаревшие молча теряются
  if aborting:
      wait for ack or deadline;  finishAbort()
  tickPath(): tick the leaf only if task.ticks() or time >= task.wakeTime()
  budget = TransitionBudget
  pump(budget)                                    # двигаемся по дереву
  while budget > 0:                               # реакция в этом же кадре
      services(); observe()
      if no abort: break
      if ack: finishAbort(); pump(budget)
```

`pump` - автомат над стеком `mPath`:

```
pump(budget):
  while budget > 0 and running and not aborting:
      budget -= 1
      if pending:  leave(top); pop; childFinished(pending)   # вернуть результат родителю
      elif path empty:  enter(root) if allowed(root) else finish(Failure)
      elif top is task:  break                                # ждём тик/завершение
      elif top is Parallel: pumpParallel
      else:  observe(); c = children[state.child]
             if allowed(c): enter(c) else childFinished(Failure)
  if budget == 0: budgetYields += 1
```

**Observer aborts** отвечают на вопрос «что, если условие изменилось, пока мы выполняем долгую задачу?». У Unreal тот же механизм называется Observer Aborts. Три режима (`ObserverAborts`, `behaviorTree.h:L11`; `None` - четвёртый, «не наблюдать»):

- `Self` - если условие декоратора на узле на активном пути стало ложным, прервать этот узел (и всё ниже).
- `LowerPriority` - декоратор на узле \(c\) левее текущей ветки Selector'а: если он стал истинным (и был ложным), прервать текущую ветку и перейти в \(c\).
- `Both` - оба.

Прерывание двухфазное: `beginAbort` запрашивает прерывание у задачи, `finishAbort` снимает узлы с пути. Двухфазность нужна, потому что задача может быть асинхронной (идёт запрос в другой поток) и не может остановиться мгновенно; для этого есть `AbortTimeout` как страховка.

## 5. Как это сделано в IkigaiEngine

### 5.1 Определение и состояние разделены

`BehaviorTreeDefinition` компилируется один раз и неизменяем (`src/engine/aiModule/behaviorTree/behaviorTree.cpp:L114-L238`); `BehaviorTreeInstance` хранит `mPath`, `mPending`, `mAbort`, `NodeState` на каждый узел (`src/engine/aiModule/behaviorTree/behaviorTree.h:L226-L323`). Отличие от «учебного» объектного BT, где узлы - объекты с собственным состоянием и виртуальным `tick()`: здесь состояние отделено, дерево шарится между NPC, а hot reload сводится к замене `shared_ptr`.

Компиляция делает то, что требует `AGENTS.md`: имена типов и ключей разрешаются на загрузке, при любой ошибке бросается исключение (проверки 1-8 перечислены в [ai.md](../../engine/gameplay/ai.md)); в рантайме остаются индексы `BlackboardKeyId`.

### 5.2 Не tick всего дерева, а активный путь

Тик листа и условие пробуждения:

`src/engine/aiModule/behaviorTree/behaviorTreeInstance.cpp:L371-L380`

```cpp
void BehaviorTreeInstance::tickPath(const std::vector<size_t>& path) {
	if (path.empty() || mAbort) {
		return;
	}
	const auto node = path.back();
	auto& task = mStates[node].task;
	if (task && mStates[node].taskEntered && (task->ticks() || mTime >= task->wakeTime())) {
		++mCounters.taskTicks;
		auto ctx = context(node);
		const auto result = task->tick(ctx);
```

Задача сама говорит, хочет ли она тик каждый кадр (`ticks()`), или спит до `wakeTime()`. `Wait` реализован без промежуточных тиков: `enter` ставит дедлайн, `wakeTime()` его отдаёт, `tick` возвращает Success (`src/engine/aiModule/tasks/builtinTasks.cpp:L8-L26`). Для тысячи ожидающих листьев проверяется тысяча дедлайнов. Стоимость сервисов и декораторов учитывается отдельно.

### 5.3 Версии и пересчёт декораторов

`src/engine/aiModule/behaviorTree/behaviorTreeInstance.cpp:L63-L75`

```cpp
bool BehaviorTreeInstance::allowed(size_t node, bool force) {
	bool result = true;
	for (auto& decorator : mStates[node].decorators) {
		bool dirty = force || !decorator.valid || mTime >= decorator.nextWake;
		for (size_t index = 0; index < decorator.keys.size(); ++index) {
			dirty |= decorator.versions[index] != mBlackboard->version(decorator.keys[index]);
		}
		if (dirty) {
			++mCounters.conditionTests;
			decorator.cached = decorator.implementation->test(*mBlackboard, mTime);
			decorator.valid = true;
			const auto wake = decorator.implementation->wakeTime();
			decorator.nextWake = wake > mTime ? wake : std::numeric_limits<double>::infinity();
```

Это точная реализация условия из раздела 3.2: четыре причины «грязности» (`force`, невалидность, момент пробуждения, расхождение версий). Версия берётся из `VariableContext` (`++mVersions[key]` при реальном изменении, `src/engine/utilsModule/variables/variableContext.cpp:L141-L145`). Счётчик `conditionTests` в `BehaviorCounters` (`behaviorTree.h:L219-L225`) считает реальные пересчёты - рядом хранятся счётчики переходов, тиков задач, обновлений сервисов и исчерпания бюджета.

`TimedCondition` показывает, как временная зависимость выражается через `wakeTime()`: `Cooldown` ложен до `exit + Duration`, `TimeLimit` - после `enter + Duration` (`src/engine/aiModule/decorators/builtinDecorators.cpp:L69-L96`).

### 5.4 Observer aborts на практике

`observe()` (`src/engine/aiModule/behaviorTree/behaviorTreeInstance.cpp:L528-L574`) обходит `mPath`. Ветка Self/Both:

`src/engine/aiModule/behaviorTree/behaviorTreeInstance.cpp:L535-L544`

```cpp
		if (self) {
			allowed(node);
			for (size_t index = 0; index < mStates[node].decorators.size(); ++index) {
				const auto mode = mDefinition->nodes[node].decorators[index].aborts;
				if ((mode == ObserverAborts::Self || mode == ObserverAborts::Both) && !mStates[node].decorators[index].cached) {
					beginAbort(depth, std::nullopt);
					return;
				}
			}
		}
```

Ветка LowerPriority/Both (`:L545-L572`) смотрит только детей **левее** текущего (`candidate < child`) и требует тройного условия: `allowed(child)` истинно, раньше было ложно (`lastAllowed`), и входы реально изменились (`relevantChange`). Без последнего условия селектор «дёргался» бы между ветками при постоянном истинном условии.

Сценарий из `assets/game/ai/patrol.btree:L1-L28`: корень - `Selector` с детьми `chase` (декоратор `BlackboardCondition IsAlive(Target)`, `Aborts: Both`) и `patrol`. Сервис `TargetInRange` на корне пишет `Target` -> версия растёт -> следующий `observe` обнаруживает, что `chase` разрешён, а текущая ветка `patrol` правее -> `beginAbort(depth + 1, 0)`. Когда цель уходит, `Self`-часть `Both` абортирует `chase`, и Selector идёт к следующему ребёнку.

```mermaid
stateDiagram-v2
    [*] --> Patrol
    Patrol --> Chase: Target set (LowerPriority abort)
    Chase --> Patrol: Target cleared (Self abort)
    Chase --> [*]: Timeout/Success
```

Диаграмма - это тот же поведенческий контракт, но в виде FSM; в дереве переходов-рёбер нет, их роль играют приоритет детей селектора и режимы abort.

### 5.5 Async-задачи: generation-токены

Задача может завершиться в другом потоке (поиск пути, загрузка). Опасность - сообщение «Success» прилетает уже после того, как узел покинули и вошли снова; результат старого запуска нельзя засчитывать новому. Решение - **generation**:

`src/engine/aiModule/behaviorTree/behaviorTree.cpp:L6-L17`

```cpp
	bool post(const TaskToken& token, TaskResult result, bool aborted) {
		auto inbox = token.inbox.lock();
		if (!inbox || result == TaskResult::Running) {
			return false;
		}
		std::lock_guard lock(inbox->mutex);
		if (inbox->messages.size() >= 4096) {
			return false;
		}
		inbox->messages.push_back({ token.node, token.generation, result, aborted });
		return true;
	}
```

Токен несёт `weak_ptr<CompletionInbox>`, индекс узла и `generation`, снятые в момент `enter` (`context(node)`, `behaviorTreeInstance.cpp:L54-L56`). `generation` увеличивается и при входе, и при выходе из узла (`:L92`, `:L164`). Игровой поток вычерпывает inbox в `update` и принимает сообщение, только если `mStates[node].generation == message.generation` (`:L601`). Устаревшие сообщения отбрасываются без ошибки. Двойной инкремент (вход и выход) означает, что токен, снятый в прошлом запуске, не совпадёт ни с «активным» значением, ни с «между запусками».

Другой вид безопасности - `weak_ptr`: после `stop()` инбокс освобождается, и `complete()` возвращает `false` (`:L7-L9`, `reset` в `stop`).

!!! abstract "Теория"
    Это вариант идиомы **ABA-защиты**: хэндл с поколением (generational index), как в ECS-слотах и в слотмапах (R. Nystrom, «Game Programming Patterns», раздел Object Pool; Т. Mueller / bitsquid, «Managing Decoupling Part 4: The ID Lookup Table», 2010). Идея: ссылка = (индекс, поколение), переиспользование слота меняет поколение и обесценивает старые ссылки.

Сам BT остаётся однопоточным: потокобезопасна только очередь сообщений (мьютекс на `std::vector`), дерево читает её в одном месте.

### 5.6 Transition budget

`pump` расходует общий `TransitionBudget` (по умолчанию 256). При исчерпании бюджета у работающего дерева растёт `budgetYields`. Если корень завершён, `Loop` планирует повторный запуск на следующий тик. `src/engine/aiModule/behaviorTree/behaviorTreeInstance.cpp:L175-L183`, `src/engine/aiModule/behaviorTree/behaviorTreeInstance.cpp:L430-L477`, `src/engine/aiModule/behaviorTree/behaviorTreeInstance.cpp:L652-L669`.

!!! info "Вывод"
    Бюджет ограничивает число переходов внутри шага. Длинная последовательность мгновенных задач может занять несколько тиков. Даже короткий цикл `Loop` с одной задачей `Succeed` ждёт следующего тика перед перезапуском.

### 5.7 Что отличается от учебника, и почему

| Учебный BT | IkigaiEngine | Причина |
|---|---|---|
| `tick()` от корня каждый кадр | тик активного листа, пересмотр по событиям | дорогие проверки ограничены активными ветвями и наблюдаемыми условиями |
| условия пересчитываются на каждом тике | кэш по версиям ключей | условия дороже сравнения целых |
| прерывание = выход из `tick` | двухфазный abort с таймаутом | асинхронные задачи не останавливаются мгновенно |
| состояние в узлах | `Definition` общее + `Instance` на NPC | hot reload и память |
| Blackboard - словарь строк | типизированная схема, ключи-индексы | ошибки на загрузке, а не в рантайме |

### 5.8 От наблюдения к маршруту

В первом проходе фиксированного шага хост применяет накопленную команду. Позже система собирает препятствия, обновляет восприятие и передаёт запрос навигации дереву. На следующем шаге мотор получит результат решения. `src/engine/coreModule/ecs/sceneSimulationHost.cpp:L143-L188`, `src/engine/coreModule/ecs/systems/behaviorTreeSystem.cpp:L28-L45`, `src/engine/coreModule/ecs/components/behaviorTreeComponent.cpp:L163-L169`.

!!! info "Вывод"
    Если сенсор и сервис `TargetInRange` пишут в один ключ, порядок вызовов влияет на выбор ветки. Сенсор публикует контакт до тика, а сервис может перезаписать его во время тика. Для независимых условий заведите два ключа.

## 6. Стоимость

- **Память на NPC.** `mStates` - по одному `NodeState` на узел определения (задача, декораторы, сервисы создаются в конструкторе один раз, `behaviorTreeInstance.cpp:L6-L47`): \(O(N)\) независимо от активности. Для 4096 узлов (потолок компилятора, `behaviorTree.cpp:L118-L126`) это существенно, для патруля с 8 узлами - ничтожно. Задачи переиспользуются между входами в узел, поэтому состояние инициализируется в `enter`.
- **CPU на шаг.** Формула 3.1 оценивает активный путь. В движке `tickParallelTasks` и `services` также перебирают массив `mStates`, даже если параллельных ветвей нет. Этот проход добавляет линейную по числу узлов работу. `src/engine/aiModule/behaviorTree/behaviorTreeInstance.cpp:L403-L415`, `src/engine/aiModule/behaviorTree/behaviorTreeInstance.cpp:L478-L488`.
- **Диагностика.** кольцо трассы - 128 событий (`src/engine/aiModule/behaviorTree/behaviorTreeInstance.cpp:L57-L63`), `snapshot()` отдаёт JSON; счётчики `BehaviorCounters` (`behaviorTree.h:L219-L225`).
- **Проверки.** В `testModule/unit/ai/main.cpp` есть сценарии `basics`, `selector`, `paths`. Они проверяют поведение, порядок выбора и маршруты. Оценки стоимости здесь модельные. `testModule/unit/ai/main.cpp:L186-L204`, `testModule/CMakeLists.txt:L113-L115`.

!!! warning "Не подтверждено"
    Выигрыш «active path против full re-tick» в этом движке не измерялся. Утверждения о \(\lambda \ll 1\) - предположение о типичном поведении, а не результат профилирования.

## 7. Альтернативы и современная практика

!!! abstract "Теория"
    1. **Unreal Engine Behavior Trees** - наиболее близкий аналог: Blackboard, Decorators с Observer Aborts (`None/Self/Lower Priority/Both`), Services, event-driven исполнение (дерево пересматривается по событиям blackboard, а не каждый кадр). Документация Epic Games, раздел Behavior Tree User Guide. IkigaiEngine берёт эту модель, но добавляет версионные штампы и generation-токены явно.
    2. **Colledanchise M., Ögren P.** «Behavior Trees in Robotics and AI: An Introduction», CRC Press, 2018 (arXiv:1709.00084). Формализуют BT как динамическую систему, сравнивают с FSM и показывают, что BT с `Running` в классической трактовке - **реактивны** (перепроверяют условия слева направо при каждом тике). Отсюда прямое различие: классический full re-tick даёт реактивность «бесплатно» ценой \(O(d\,b)\) в кадр, event-driven даёт её через observers.
    3. **Обзор:** M. Iovino, E. Scukins, J. Styrud, P. Ögren, C. Smith, «A Survey of Behavior Trees in Robotics and AI», Robotics and Autonomous Systems 154, 2022.
    4. **Utility AI** выбирает действие \(\arg\max_a U(a)\): мягкие приоритеты, нет жёстких порядков; хорошо для «симулянтов» (The Sims-подобные потребности). Часто гибрид: BT как скелет, utility в селекторе.
    5. **GOAP** (J. Orkin, «Three States and a Plan: The AI of F.E.A.R.», GDC 2006): планирование цепочки действий по предусловиям и эффектам; тяжелее, но гибче, когда комбинации заранее неизвестны.
    6. **Behavior-tree ECS-friendly** варианты (данные узлов в плоских массивах, состояния в компонентах) - близко к тому, что делает `BehaviorTreeComponent::State` + `Definition`.

**Что рекомендую для обучения.** Реализуйте сначала наивный full re-tick (30 строк) и сравните число `test()` вызовов с `conditionTests` движка на патруле; затем поймите, какой класс ошибок (ложная реактивность, дёргание) возникает, если убрать `relevantChange`. Так видно, почему каждая «лишняя» деталь event-driven версии появилась.

!!! bug "Подозрение"
    `tickPath` определяет, какой `Parallel`-ветке принадлежит путь, сравнением `branch.path.data() == path.data()` (`src/engine/aiModule/behaviorTree/behaviorTreeInstance.cpp:L388-L398`): это сравнение адресов буфера `std::vector`, которое держится, пока вектор не перевыделён. Сбоев не наблюдалось, наблюдение о хрупкости.

## 8. Упражнения

1. **На бумаге.** Дано дерево `Selector(A[cond X, Aborts=LowerPriority], Sequence(B, C))`. NPC выполняет `C` (Running); `X` переходит false -> true. Опишите вызовы `observe`, `beginAbort`, `finishAbort`, значения `mPath` и `child` на каждом шаге. Что изменится, если `X` будет истинным всё время, пока NPC уже в ветке `A`? (Подсказка: условие `!previouslyAllowed`.)
2. **Модель.** Для дерева глубины \(d=6\), \(b=3\) оцените \(T_{\text{full}}\) и \(T_{\text{path}}\) по формулам 3.1 при \(\lambda = 0{,}5\) событий/кадр и \(\lambda = 5\). При каком \(\lambda\) преимущество исчезает? Какие допущения вы сделали о \(c_v\)?
3. **Эксперимент в `testModule/` (без правки движка).** Напишите отдельный драйвер, который компилирует `assets/game/ai/patrol.btree` через `BehaviorTreeDefinition::compile`, создаёт `BehaviorTreeInstance` с фиктивными `ExecutionHost` и blackboard, 1000 раз вызывает `update(0.016)` и печатает `BehaviorCounters`. Сравните `taskTicks`, `conditionTests` и `transitions` в режимах: цель всегда пуста / цель мигает каждые 10 кадров. Драйвер - временный, в репозиторий не коммитить.
4. **Гонка.** Задача отдала `TaskToken` потоку, узел был прерван и затем вновь введён. Выпишите `generation` узла на каждом шаге (enter, abort, leave, enter) и покажите, что сообщение первого запуска будет отброшено. Что произойдёт, если бы `generation` увеличивался только при входе?

## См. также

- [A* и следование по маршруту](navigation.md)

- [AI: behavior tree, blackboard и навигация](../../engine/gameplay/ai.md) - справочник модуля, формат `.btree`, ECS-обвязка и hot reload.
- [Выражения и переменные](../../engine/foundation/expressions-variables.md) - `VariableContext`, версии и вычисляемые ключи.
- [ECS](../../engine/core/ecs.md) и [корутины](../../engine/core/coroutines.md) - соседний механизм «код по кадрам».
- [Игровой цикл](../c1-architecture/game-loop.md) - в какой фазе кадра исполняется `BehaviorTreeSystem`.
- Следующий урок: [C7.2 Input action mapping](input-actions.md); [C7.3 Встраивание скриптов](script-embedding.md).
