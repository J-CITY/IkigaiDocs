---
title: "C1.5 Корутины C++20 как планировщик кадра"
description: "Как устроены promise и awaiter, почему движок не использует symmetric transfer, как бюджет времени, таймеры и отмена превращают корутины в кооперативный планировщик главного потока"
verified_at: 1ec2e166
---

# C1.5 Корутины C++20 как планировщик кадра

Предыдущий урок (C1.4) показал параллельное исполнение на пуле потоков. Здесь разберём противоположную модель: кооперативную многозадачность на одном потоке. Справочное описание модуля: [Корутины и Scheduler](../../engine/core/coroutines.md). Утверждения сверены с кодом на коммите `8759b97a`.

Предпосылки: C1.1 (главный цикл) и C1.4 (пул задач и `BackgroundTicket`).

## 1. Задача

Загрузка сцены состоит из сотен шагов: разобрать JSON, создать объекты, дождаться текстур и моделей, активировать компоненты. Если выполнить всё в одном вызове, кадр замирает на секунды. Есть три способа этого избежать.

1. **Отдельный поток.** Тогда сцена, ECS, загрузчики и GPU-ресурсы должны быть потокобезопасны. В движке это не так: `Scheduler` и `ResourceRequest` помечены как «только главный поток» (`src/engine/resourceModule/resourceRequest.h:L32`).
2. **Колбэки и конечные автоматы вручную.** Каждый шаг превращается в отдельную функцию, локальные переменные переезжают в поля структуры. Код теряет линейность.
3. **Корутины.** Функция пишется линейно, а в местах ожидания приостанавливается. Компилятор сам превращает её в конечный автомат с состоянием в куче (frame).

IkigaiEngine выбрал третий путь, и планировщик корутин встроен в кадр: `Scheduler::tick` вызывается один раз за кадр после `Window::pollEvent` и до `preUpdate` (`src/engine/coreModule/core/app.cpp:L132-L147`). Каждому тику выдан **бюджет времени**, по умолчанию 2 мс (`src/engine/coroutineModule/scheduler.h:L12-L15`). Это превращает задачу «не заморозить кадр» из дисциплины автора каждой корутины в свойство планировщика.

## 2. Базовые понятия

- **Корутина** — функция, которую можно приостановить и возобновить. C++20 даёт *stackless* корутины: приостанавливается только сама функция, а не вся цепочка вызовов, поэтому вложенный вызов обычной функции приостановить нельзя.
- **Frame (кадр корутины)** — объект в куче с локальными переменными, точкой возобновления и promise. Его размер известен компилятору.
- **`coroutine_handle`** — указатель на frame, умеющий `resume()` и `destroy()`.
- **Promise** — объект внутри frame, который настраивает поведение корутины через `promise_type`: `get_return_object`, `initial_suspend`, `final_suspend`, `return_value`, `unhandled_exception`.
- **Awaiter** — объект, к которому применяется `co_await`. Три метода: `await_ready` (нужно ли вообще приостанавливаться), `await_suspend` (что делать при приостановке), `await_resume` (что вернуть после возобновления).
- **Ленивая (lazy) задача** — корутина, которая не начинает работу до первого `resume`. Достигается `initial_suspend = suspend_always`.
- **Symmetric transfer** — возврат из `await_suspend` другого `coroutine_handle`, чтобы продолжить его без роста стека.
- **Кооперативная многозадачность** — переключение только по собственной воле корутины (в точке `co_await`), без вытеснения.
- **Бюджет кадра** — предел времени, которое планировщик тратит за один тик.

Как компилятор разворачивает `co_await e` (упрощённо, схема из стандарта):

```text
auto&& a = operator co_await(e);          // или e, если оператора нет
if (!a.await_ready()) {
    // сохранить состояние во frame
    a.await_suspend(handle);              // void, bool или handle
    // return в вызывающий / планировщик
}
// точка возобновления
result = a.await_resume();
```

Значения, которые может вернуть `await_suspend`, определяют поведение: `void` — всегда остаёмся приостановленными; `bool` — `false` означает «возобновись немедленно»; `coroutine_handle` — передать управление ему (symmetric transfer).

```mermaid
stateDiagram-v2
    [*] --> Created: вызов функции-корутины
    Created --> Ready: Scheduler::start / adopt
    Ready --> Running: resume() в tick
    Running --> Suspended: co_await NextFrame / WaitForSeconds / Task
    Suspended --> Ready: следующий кадр / таймер / завершение ребёнка
    Running --> Completed: co_return
    Running --> Failed: unhandled_exception
    Ready --> Cancelled: destroy() без resume
    Suspended --> Cancelled: destroy() без resume
    Completed --> [*]
    Failed --> [*]
    Cancelled --> [*]
```

## 3. Математика

### 3.1 Верхняя граница длины тика

Обозначения: \(B\) — бюджет (`frameBudget`); \(t_0\) — момент начала тика; \(s_i\) — длительность \(i\)-го возобновления; \(s_{\max}\) — максимум \(s_i\); \(o\) — накладные расходы вне возобновлений (перенос очередей, пробуждение таймеров, отмена).

Планировщик проверяет бюджет **перед** каждым возобновлением: он прерывает цикл, если прошедшее время \(\ge B\) (`src/engine/coroutineModule/scheduler.cpp:L272-L275`). Допустим, последнее возобновление началось в момент \(t_0 + a\), где по проверке \(a < B\). Оно закончилось не позже \(t_0 + a + s_{\max}\). Тогда

\[
T_{tick} < o + B + s_{\max}.
\]

Следствие: бюджет **не гарантирует** время тика. Одна неделимая тяжёлая итерация в корутине (например, `createModel` на сотни миллисекунд) ломает кадр, и планировщик может только посчитать её как `stepOverruns` (`src/engine/coroutineModule/scheduler.cpp:L286-L287`). Корутина обязана резать работу на шаги короче \(B\). Кроме того, цикл ограничен числом возобновлений \(R_{\max}=1024\) (`scheduler.h:L14`).

Доля кадра, которую отдаём корутинам: \(B/T_{frame}\). Для 60 Гц \(T_{frame}=16.7\) мс, \(B=2\) мс даёт около 12%.

### 3.2 Задержка опроса

Многие корутины движка ждут результат опросом: `while (!ticket.ready()) co_await NextFrame();` (`src/engine/resourceModule/modelManager.cpp:L67-L70`). Тик происходит раз в \(T_{frame}\). Работа на пуле заканчивается в случайный момент периода. Время, которое пройдёт до того, как корутина это заметит, равномерно распределено на \([0, T_{frame}]\):

\[
\mathbb{E}[d] = \frac{T_{frame}}{2}, \qquad d_{\max} = T_{frame}.
\]

Для 60 Гц среднее добавление 8.3 мс, максимум 16.7 мс на **каждое** опрашиваемое ожидание. Если цепочка из \(k\) последовательно зависимых ожиданий, добавление равно \(k\,T_{frame}/2\) в среднем.

Есть вторая часть оценки. Пусть \(W\) корутин ждут опросом, а один опрос стоит \(c\) (возобновление плюс проверка). Тогда за кадр тратится \(W c\), и условие вмещения в бюджет \(W c \le B\) даёт \(W \le B/c\). При \(c \approx 0.5\) мкс (оценка: два вызова часов, поиск в `unordered_map`, переходы по спискам) предел порядка 4000 ожидающих. Реальный предел раньше задаёт \(R_{\max}=1024\).

### 3.3 Таймеры

Таймер хранится в `std::multimap<double, id>`, ключ — абсолютное время пробуждения \(t_{wake}=t_{now}+\Delta\) (`src/engine/coroutineModule/scheduler.cpp:L428`). Вставка стоит \(O(\log n)\), пробуждение просроченных — \(O(m + \log n)\) для \(m\) сработавших. Два независимых множества часов: игровое \(t_g\) растёт на масштабированную дельту, реальное \(t_r\) — на немасштабированную. Поэтому `WaitForSeconds(x, Clock::Game)` замедляется вместе с `Timer::setScale` и замирает при масштабе 0, а `Clock::Real` нет (`src/engine/utilsModule/time/time.cpp:L15-L17`). Накопление времени идёт в `double`; относительная ошибка \(2^{-53}\) даёт для суток накопления (\(\approx 10^5\) с) абсолютную погрешность порядка \(10^{-11}\) с.

## 4. Алгоритм по шагам

Тик планировщика (`Scheduler::tick`, `src/engine/coroutineModule/scheduler.cpp:L251-L305`):

1. Проверить поток владельца, запретить повторный вход, проверить, что дельты конечны и неотрицательны.
2. Обнулить статистику, запомнить `tickStart`, прибавить дельты к двум часам.
3. `drainCancelled`: уничтожить помеченные отменённые задачи.
4. Перенести все `nextFrame` в хвост `ready` одной операцией `splice`.
5. Разбудить таймеры: каждый узел с ключом \(\le\) текущему времени отправить в хвост `ready`.
6. Пока `ready` не пуст, число возобновлений меньше предела и бюджет не исчерпан: взять голову, вызвать `frame.resume()`.
7. Разобрать исход: завершена (`Completed` / `Failed`), остановилась без регистрации в очереди (`Failed: Unsupported awaitable`), иначе `Suspended`.
8. Снова `drainCancelled`, возврат к шагу 6.

```mermaid
sequenceDiagram
    autonumber
    participant S as Scheduler::tick
    participant P as transition (родитель)
    participant B as buildScene (ребёнок)
    participant W as Wait (ресурс)
    S->>P: resume()
    P->>S: co_await buildScene: adopt(ребёнок), parent = Child
    S->>B: resume() в том же тике, если хватает бюджета
    B->>S: co_await HoldResource: adopt(...)
    S->>W: resume()
    W->>S: co_await NextFrame: defer в nextFrame
    Note over S: конец тика
    S->>W: следующий тик: resume(), ресурс готов
    W-->>S: finish: уничтожить frame, родитель в ready
```

## 5. Как это сделано в IkigaiEngine

### 5.1 Promise и ленивая задача

`Task<T>` — ленивый, перемещаемый, одноразовый тип. Promise приостанавливается и в начале, и в конце:

`src/engine/coroutineModule/task.h:L25-L41`

```cpp
	struct PromiseBase {
		Scheduler* scheduler = nullptr;
		std::uint64_t id = 0;
		std::shared_ptr<ResultBase> result;

		explicit PromiseBase(std::shared_ptr<ResultBase> value)
			: result(std::move(value)) { }
		std::suspend_always initial_suspend() const noexcept {
			return { };
		}
		std::suspend_always final_suspend() const noexcept {
			return { };
		}
		void unhandled_exception() noexcept {
			result->error = std::current_exception();
		}
	};
```

Три решения стоит запомнить.

1. **`initial_suspend = suspend_always`.** Корутина не стартует, пока её не усыновит планировщик (`Scheduler::start` или `co_await`). Вызывать корутину и забыть о ней нельзя: `Task` помечена `[[nodiscard]]`, а деструктор уничтожает frame (`src/engine/coroutineModule/task.h:L67-L80`).
2. **`final_suspend = suspend_always`.** Frame живёт до `finish`, где планировщик сам вызывает `frame.destroy()` (`src/engine/coroutineModule/scheduler.cpp:L137`). Так результат и состояние задачи под контролем планировщика.
3. **Результат отдельно от frame.** `exception_ptr` и `optional<T>` лежат в `shared_ptr<Result>`, на который ссылаются promise и awaiter. Результат читается после уничтожения frame (`src/engine/coroutineModule/task.h:L17-L28`, `L94-L123`).

Цена: на одну задачу приходится минимум шесть выделений памяти. Frame корутины, `make_shared<Result>` (`src/engine/coroutineModule/task.h:L50`), `make_shared<TaskState>` (`src/engine/coroutineModule/scheduler.cpp:L222`), `make_unique<Node>` (`:L226`), узел `unordered_map` (`:L231`) и узел `std::list` очереди (`:L94`). Подсчёт сделан по коду, не измерен.

!!! warning "Не подтверждено"
    Применяется ли оптимизация HALO (удаление выделения frame), не проверялось. Frame передаётся планировщику через `coroutine_handle` и живёт дольше вызывающего, поэтому компилятору исключить выделение, скорее всего, не удаётся. Это вывод из структуры кода, не из дизассемблирования.

### 5.2 Вложенный `co_await`: ScheduleChild вместо symmetric transfer

В стандартной библиотеке корутин (например, у Lewis Baker) `await_suspend` возвращает `coroutine_handle` ребёнка, и управление переходит к нему без возврата в планировщик. Движок идёт иначе:

`src/engine/coroutineModule/task.h:L108-L112`

```cpp
		template <class P> void await_suspend(std::coroutine_handle<P> parent) {
			static_assert(std::is_base_of_v<detail::PromiseBase, P>);
			detail::ScheduleChild(parent.promise(), mFrame, mFrame.promise());
			mFrame = { };
		}
```

`await_suspend` возвращает `void`. `ScheduleChild` вызывает `adopt(child, ..., parent.id)`: ребёнок ставится в хвост `ready`, у родителя `location = Child` (`src/engine/coroutineModule/scheduler.cpp:L212-L249`, `L399-L407`). Когда ребёнок завершается, `finish` уничтожает его frame и возвращает родителя в `ready` (`:L113-L140`).

!!! abstract "Теория"
    Без symmetric transfer глубокая цепочка корутин, завершающихся синхронно, растёт по стеку: `resume()` родителя вызывается изнутри `final_suspend` ребёнка. Чтобы избежать этого, P0913R1 «Add symmetric coroutine control transfer» (G. Nishanov) разрешает `await_suspend` вернуть `coroutine_handle`, и компилятор выполняет хвостовой вызов. Разбор: Lewis Baker, «C++ Coroutines: Understanding Symmetric Transfer», lewissbaker.github.io, 2020.

Сравнение двух подходов.

| Критерий | Symmetric transfer | `ScheduleChild` движка |
|---|---|---|
| Глубина стека | константа | константа (всё идёт через цикл `tick`) |
| Переключение родитель-ребёнок | прямой переход | через очередь `ready`, один лишний круг |
| Точка контроля бюджета и отмены | нет, только у корня | на каждом возобновлении |
| Учёт задач (`tasks()`, `resumes`) | усложнён | свободен |
| Отмена цепочки | сложнее: надо знать, где ребёнок | `markCancelled` проходит по `child` |

!!! info "Вывод"
    Планировщик, который отвечает за бюджет, должен видеть каждое возобновление, иначе тяжёлая цепочка вложенных корутин потратила бы бюджет без проверки. Цена — один проход очереди на `co_await` (\(O(1)\) в `list`) и переключение через `unordered_map` (поиск по `id`). Для задач, измеряемых миллисекундами, этим можно пренебречь.

### 5.3 Три точки приостановки

`NextFrame`, `WaitForSeconds` и `YieldIfBudgetExceeded` — единственные допустимые awaitables (`src/engine/coroutineModule/awaitables.h:L10-L55`).

- `NextFrame` кладёт узел в `nextFrame`; возобновится в следующем тике (`src/engine/coroutineModule/scheduler.cpp:L408-L414`).
- `WaitForSeconds(s, clock)` вставляет узел в таймеры; ноль вырождается в `NextFrame`; отрицательное и нечисло дают `invalid_argument` (`:L415-L430`, `awaitables.h:L34-L38`).
- `YieldIfBudgetExceeded` — единственный, у кого `await_suspend` возвращает `bool`:

`src/engine/coroutineModule/scheduler.cpp:L431-L442`

```cpp
	bool SuspendIfBudgetExceeded(PromiseBase& promise) {
		if (!promise.scheduler)
			throw std::logic_error("Coroutine has no scheduler");
		promise.scheduler->checkThread();
		auto& impl = *promise.scheduler->mImpl;
		auto& node = impl.running(promise);
		if (node.state->cancelRequested || !impl.accepting || impl.now() - impl.tickStart >= impl.config.frameBudget) {
			impl.defer(node);
			return true;
		}
		return false;
	}
```

Возврат `false` означает «продолжай без приостановки»: если бюджет цел, `co_await YieldIfBudgetExceeded()` стоит одну проверку часов. Поэтому его ставят в каждую итерацию цикла (`src/engine/sceneModule/sceneLoading.cpp:L165`, `L187`, `L206`, `L226`). Заметьте, что условие учитывает и отмену, и остановку.

Любой чужой awaiter (например `std::future`) не попадёт в очередь. Тогда `tick` помечает задачу `Failed` с текстом «Unsupported awaitable» (`src/engine/coroutineModule/scheduler.cpp:L293-L296`), а `running()` бросает, если awaitable использован вне возобновления (`:L68-L73`).

### 5.4 Почему только главный поток

Каждый метод планировщика начинается с `checkThread`, который бросает `logic_error` на чужом потоке (`src/engine/coroutineModule/scheduler.cpp:L203-L206`). Причины, выведенные из кода:

1. **Структуры без синхронизации.** `ready`, `nextFrame`, таймеры, `unordered_map` узлов не защищены мьютексами и атомиками (`:L45-L60`). Блокировка превратила бы дешёвые операции в дорогие.
2. **Клиенты не потокобезопасны.** Корутины сцены меняют ECS, создают модели через `Renderer`, держат ссылки на загрузчики (`src/engine/sceneModule/sceneLoading.cpp:L266-L300`).
3. **Детерминизм.** Порядок возобновления — FIFO одного потока, поведение воспроизводимо.
4. **Awaiter на другом потоке возобновит корутину там.** Именно поэтому комментарий в `task.h` запрещает произвольные awaiters (`src/engine/coroutineModule/task.h:L65-L66`).

Связь с пулом потоков идёт через опрос, а не через возобновление с воркера: корутина отдаёт работу в `TaskSystem` и раз в кадр проверяет тикет (`src/engine/resourceModule/modelManager.cpp:L64-L70`; для файлов `src/engine/resourceModule/fileSystem/fileSystem.cpp:L576-L587`). Опрос стоит половины кадра задержки (раздел 3.2), но ничего не требует от потокобезопасности.

!!! info "Вывод"
    В движке есть и второй вид корутин: сетевые (`asio::awaitable`), которые возобновляются на потоке `io_context` (`src/engine/networkModule/networkRuntime.cpp:L176-L179`). Это независимая система, не `COROUTINE::Task`. Планировщик кадра их не видит, и смешивать типы нельзя.

### 5.5 Реальные `co_await` при загрузке

Ожидание ресурса — цикл с опросом (`src/engine/resourceModule/resourceRequest.h:L56-L70`):

```cpp
	static COROUTINE::Task<std::shared_ptr<T>> Wait(std::shared_ptr<Subscription> subscription) {
		if (!subscription)
			throw ResourceLoadCancelled();
		while (subscription->active) {
			auto& state = *subscription->state;
			if (state.status == ResourceLoadStatus::Ready)
				co_return state.value;
			if (state.status == ResourceLoadStatus::Failed)
				std::rethrow_exception(state.error);
			if (state.status == ResourceLoadStatus::Cancelled)
				break;
			co_await COROUTINE::NextFrame();
		}
		throw ResourceLoadCancelled();
	}
```

Обратите внимание, что `Wait` принимает `shared_ptr` **по значению**, а не по ссылке. Параметры корутины копируются во frame, ссылочный параметр остался бы висеть после возврата из создающей функции `wait()` (`src/engine/resourceModule/resourceRequest.h:L81-L83`). Это классическая ловушка: ссылки на временные объекты и локальные переменные вызывающего функции — главный источник ошибок времени жизни в корутинах.

Сцена собирается последовательностью `co_await`:

`src/engine/sceneModule/sceneLoading.cpp:L197-L207`

```cpp
	for (std::size_t i = 0; i < context.descriptors.size(); ++i) {
		for (const auto& component : context.descriptors[i].Components) {
			state->control->check();
			const auto& record = ComponentRecord(component);
			if (record.prepare) {
				co_await record.prepare(*component.value, state, context.resources);
			}
		}
		state->progress = .1 + .4 * double(i + 1) / std::max<std::size_t>(1, context.descriptors.size());
		co_await YieldIfBudgetExceeded();
	}
```

А `HoldResource` внутри `prepare` сперва запрашивает ресурс и ждёт его (`src/engine/coreModule/core/sceneResourcePreparation.cpp:L40-L51`).

!!! info "Вывод"
    Запросы ресурсов в этом цикле идут **последовательно**: следующий `requestResource` вызывается только после того, как предыдущий `co_await` вернулся. Если ресурс не готов, ожидание стоит минимум один тик (раздел 3.2). Поэтому время загрузки сцены с \(N\) независимыми ресурсами не меньше \(\sum_i \max(L_i,\,T_{frame}\cdot[\text{не готов}])\), а не \(\max_i L_i\), как было бы при одновременном запросе. Параллельного `when_all` в `coroutineModule` нет. Это оценка по коду, на реальных сценах не замерялась. Нужно учесть, что загрузчик может сам запускать зависимые запросы заранее, это не проверено.

### 5.6 Отмена: уничтожение, а не возобновление

Отмена — флаг на узле и всей цепочке детей (`markCancelled`, `src/engine/coroutineModule/scheduler.cpp:L103-L110`). `drainCancelled` находит помеченный узел, спускается к самому глубокому ребёнку и уничтожает frames **снизу вверх** без рекурсии (`:L149-L168`).

!!! info "Вывод"
    Порядок «сначала ребёнок» обязателен. Ребёнок может хранить ссылку на локальную переменную родителя: у `HoldResource` есть параметр `std::vector<std::shared_ptr<void>>& resources` (`src/engine/coreModule/core/sceneResourcePreparation.cpp:L40`). Если сначала уничтожить родителя, деструкторы ребёнка обратились бы к уже мёртвому объекту. Движок вводит инвариант: *потомок всегда умирает раньше предка*, то же самое утверждает structured concurrency.

Следствие для автора: отменённый frame **не возобновляется**. Блоки `catch` и код после `co_await` не выполняются, исполняются только деструкторы локальных объектов. Поэтому очистка пишется RAII-обёртками. Два примера из кода: структура `Reset` сбрасывает `cancelResource` (`src/engine/coreModule/core/sceneResourcePreparation.cpp:L43-L48`), а `CancelOnExit` при уничтожении frame просит воркер I/O остановиться (`src/engine/resourceModule/fileSystem/fileSystem.cpp:L561-L566`).

Для случая, когда корутине нужна **асинхронная** уборка (сцене надо `co_await clearScene`), движок добавил второй механизм: `ResourceLoadControl::check()` бросает `ResourceLoadCancelled`, а `transition` ловит его и сама выполняет уборку (`src/engine/resourceModule/resourceRequest.h:L15-L22`, `src/engine/sceneModule/sceneLoading.cpp:L311-L343`). Деструктор не может выполнить `co_await`, а исключение внутри корутины может.

`CoroutineScope` отменяет свои задачи в деструкторе; вектор сначала забирается `std::move`, потому что деструкторы локальных переменных могут повторно войти в scope (`src/engine/coroutineModule/coroutineScope.cpp:L13-L23`). При завершении `Core` вызывает `shutdownLoading`, затем `shutdown` планировщика (`src/engine/coreModule/core/core.cpp:L507-L512`); `shutdown` не блокирует, он ставит `accepting = false` и помечает все узлы (`src/engine/coroutineModule/scheduler.cpp:L317-L328`).

!!! bug "Подозрение"
    `Scene::coroutines()` создаёт `CoroutineScope`, но вызовов `.coroutines()` в `src/` нет, а `cancelTasks()` его только сбрасывает (`src/engine/sceneModule/scene.cpp:L117-L125`). Механизм «задачи живут со сценой» есть, пользователей нет. Вердикта нет.

## 6. Стоимость

| Операция | Асимптотика | Источник |
|---|---|---|
| `resume` одной корутины | \(O(1)\) средняя: поиск `id` в `unordered_map`, `unlink` из `list`, два вызова часов | `src/engine/coroutineModule/scheduler.cpp:L272-L283` |
| `NextFrame` | \(O(1)\) | `:L98-L102` |
| `WaitForSeconds` | \(O(\log n)\) на вставку в `multimap` | `:L428` |
| `drainCancelled` | \(O(n)\) на каждый вызов при наличии отмены: линейный поиск по всем узлам | `:L153` |
| Старт задачи | не менее шести выделений | раздел 5.1 |

Квадратичная оценка: при массовой отмене \(m\) задач каждое удаление ищет помеченный узел линейно, итого \(O(n\,m)\). Это оценка по коду, не замер.

Что движок измеряет: `SchedulerStats` содержит `resumes`, `stepOverruns`, `budgetExceeded`, `longestStep`, `elapsed` (`src/engine/coroutineModule/scheduler.h:L17-L30`). Тик обёрнут в профильную зону «Coroutine Scheduler» (`src/engine/coreModule/core/app.cpp:L141-L145`). Вне модуля `stats()` и `tasks()` не вызываются (поиск по `src/`), то есть данные собираются, но не показываются.

!!! bug "Подозрение"
    `frameBudget = 0` проходит проверку `ValidateConfig` (`src/engine/coroutineModule/scheduler.cpp:L15`), но тогда условие `before - tickStart >= frameBudget` истинно сразу (`:L274`), и ни одна готовая корутина не возобновляется. Значение 0 в коде нигде не используется; вердикта нет.

## 7. Альтернативы и современная практика

!!! abstract "Теория"
    - **Unity coroutines.** `yield return null` и `WaitForSeconds` — те же идеи на `IEnumerator`; вся работа идёт на главном потоке. Бюджета времени в самой модели нет.
    - **Stackful корутины и файберы.** C. Gyrling, «Parallelizing the Naughty Dog Engine Using Fibers», GDC 2015: задание можно приостановить из любой глубины вызовов, но нужен отдельный стек на каждый файбер.
    - **cppcoro, folly::coro.** Библиотеки Lewis Baker и Facebook: ленивые `task<T>`, `when_all`, `sync_wait`, symmetric transfer. Решают структурированное ожидание нескольких задач, которого нет в `coroutineModule`.
    - **Boost.Asio `awaitable`.** Корутины для асинхронного ввода-вывода; возобновляются на потоке `io_context` (используются в сетевой подсистеме движка).
    - **`std::execution` (P2300).** Модель senders/receivers: описание асинхронных графов и планировщиков как значений. Принята в C++26 (авторы: M. Dominiak, G. Evtushenko, L. Baker, L. Teodorescu, L. Howes, K. Shoop, E. Niebler и др.).
    - **Structured concurrency.** N. J. Smith, «Notes on structured concurrency, or: Go statement considered harmful», 2018: ребёнок не переживает родителя. Движок следует этому принципу при отмене (раздел 5.6).
    - **Историческая основа.** M. E. Conway, «Design of a Separable Transition-Diagram Compiler», *CACM* 6(7), 1963 — исходное понятие корутины; D. Knuth, *TAOCP* т. 1, §1.4.2.
    - **Стандарт.** P0912R5 «Merge Coroutines TS into C++20 working draft» (G. Nishanov); G. Nishanov, «C++ Coroutines: Under the covers», CppCon 2016.

Как выбирать. Для работы, привязанной к состоянию игры и к главному потоку (загрузка, катсцены, туториалы, анимации), кооперативные корутины с бюджетом просты и безопасны. Для параллельных вычислений они бесполезны: нужен пул (C1.4). Для структурированного ожидания нескольких событий не хватает комбинатора `when_all`; его реализация поверх `ScheduleChild` потребует поддержки нескольких детей у одного узла, тогда как сейчас `child` у `Node` одно (`src/engine/coroutineModule/scheduler.cpp:L39`).

## 8. Упражнения

1. **Граница тика (на бумаге).** Пусть \(B=2\) мс, а корутины делают шаги по 0.3 мс и один шаг в 6 мс. Каким может быть максимальное время тика? Сколько тиков нужно, чтобы выполнить 100 шагов по 0.3 мс? Сравните с \(R_{\max}=1024\).
2. **Задержка опроса.** Сцена загружает 40 ресурсов последовательно, каждый на пуле занимает 3 мс при 60 Гц. Оцените общее время по формуле раздела 3.2 с учётом, что корутина замечает готовность на следующем тике. Затем оцените время при одновременном запросе всех 40 при двух потоках I/O. Какая из оценок ближе к минимуму?
3. **Эксперимент на `Scheduler` (временный файл в `testModule/`).** Конструктор `Scheduler(config, Now)` принимает инъектируемые часы (`src/engine/coroutineModule/scheduler.h:L45`). С искусственными часами, которые растут на 1 мс за каждый вызов, запустите 10 корутин с `co_await YieldIfBudgetExceeded()` в цикле и сосчитайте возобновления за тик при \(B=2\) мс. Проверьте формулу раздела 3.1, затем установите `frameBudget = 0` и убедитесь в подозрении из раздела 6.
4. **Порядок уничтожения.** Напишите корутину-родителя, которая держит локальный `std::vector<int>`, и ребёнка, принимающего ссылку на него. Отмените родителя в середине. Добавьте в деструкторы вывод и убедитесь, что ребёнок уничтожается первым. Затем объясните, что произошло бы при обратном порядке.

## См. также

- Страницы движка: [Корутины и Scheduler](../../engine/core/coroutines.md), [Задачи и пул потоков](../../engine/core/tasks.md), [Сцены](../../engine/core/scenes.md), [Жизненный цикл приложения](../../engine/core/app-lifecycle.md), [Менеджеры ресурсов](../../engine/resources/resource-managers.md).
- Соседние уроки: [C1.4 Пул потоков и work stealing](work-stealing.md), [C1.1 Игровой цикл](game-loop.md), [C1.8 Управление ресурсами](resource-management.md), [C1.6 Рефлексия и кодогенерация](reflection-codegen.md).
