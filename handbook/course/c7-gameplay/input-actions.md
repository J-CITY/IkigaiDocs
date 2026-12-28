---
title: "C7.2 Input action mapping: действия, привязки, interactions"
description: "Почему игровой код читает действия, а не клавиши; composite и processors; hold и tap как конечные автоматы; выборка ввода в кадре и в fixed-шаге; ребайндинг и data-only конфиг"
verified_at: ebeca4c9
---

# C7.2 Input action mapping: действия, привязки, interactions

Урок разбирает слой `InputActions` движка: как «клавиша W нажата» превращается в «игрок хочет идти вперёд» и какие тонкости времени при этом возникают. Справочник по всей цепочке (окно -> `InputManager` -> действия -> ECS) - на странице [Окно, ввод и InputActions](../../engine/core/input.md). Предпосылки: игровой цикл и fixed-шаг (C1.1).

## 1. Задача

Если игровой код пишет `if (isKeyPressed(KEY_SPACE)) jump();`, то к игровой логике прибито железо:

- нельзя переназначить клавишу, не перекомпилировав игру;
- геймпад, тач и клавиатура требуют разветвлений в каждой точке чтения;
- «удержать 0,4 с» и «двойное нажатие» каждый раз пишутся заново и по-разному;
- карты управления (в машине, в меню, в бою) приходится включать флагами по всему коду.

Решение - слой косвенности: код спрашивает **действие** («Jump», «Move»), а соответствие действие -> физический контрол лежит в данных и меняется игроком. Это та же идея, что в аудио-шинах или в BRDF-параметрах материала: логика зависит от смысла, а не от источника.

!!! info "Вывод"
    Граница ответственности: *действие* - это то, что понимает геймплей (булево, число, 2D-вектор и фазы жизни); *привязка* - то, как это получить с устройства. Любой код, знающий слово `Keyboard`, находится по неправильную сторону этой границы.

## 2. Базовые понятия

### 2.1 Сырой ввод и действия

**Raw input** - состояние устройств: набор нажатых клавиш, дельта мыши, значения осей. В движке этим владеет `InputManager`: карты состояний и множества «нажато/отпущено в этом кадре», очищаемые в конце кадра (`src/engine/windowModule/inputManager/inputManager.cpp:L310-L321`).

Различают два вида сигнала:

- **Level** (уровень): «клавиша сейчас зажата» (`isKeyPressed`).
- **Edge** (фронт): «клавиша стала нажатой/отпущенной *в этом кадре*» (`wasKeyPressedThisFrame`).

При дискретной выборке уровней фронт выражается формулой \(e_n = L_n \wedge \neg L_{n-1}\). У этого способа есть предел. Если кнопку нажали и отпустили между выборками, оба уровня равны нулю. `InputManager` записывает фронты по событиям, поэтому два множества могут содержать одну клавишу в одном кадре. `src/engine/windowModule/inputManager/inputManager.cpp:L323-L338` `src/engine/windowModule/inputManager/inputManager.cpp:L310-L321`

### 2.2 Словарь слоя действий

| Понятие | Что это | В движке |
|---|---|---|
| **Map** | именованный набор действий, включается/выключается целиком | `InputMapDesc`, флаг `enabled` |
| **Action** | смысловой сигнал с типом `Button`, `Value` (Float/Vector2) | `InputActionDesc`, `ActionState` |
| **Binding** | строка пути к контролу вида `<Keyboard>/space` | `InputBindingDesc` |
| **Composite** | несколько контролов -> одно значение (`2DVector`, `1DAxis`) | `composite`, `up/down/left/right` |
| **Processor** | преобразование значения (deadzone, scale, invert, normalize, clamp) | `processors[]` |
| **Interaction** | временной паттерн (Press, Hold, Tap) | `interaction`, `duration`, `maxDuration` |
| **Phase** | момент жизни: `Started`, `Performed`, `Canceled` | `InputPhase` |

Типы описаны serde-дескрипторами в `src/engine/windowModule/inputManager/inputActions.h:L59-L178`; файл карт - `/Configs/input.input` (`assets/engine/Configs/input.input:L1-L53`).

!!! abstract "Теория"
    Терминология и модель повторяют **Unity Input System** (пакет `com.unity.inputsystem`: Action Map, Action, Binding, Composite, Interaction, Processor; фазы `Started/Performed/Canceled`). В **Unreal Enhanced Input** те же роли называются иначе: `UInputAction`, `UInputMappingContext`, *Modifiers* (аналог processors), *Triggers* (аналог interactions: Pressed, Hold, Tap, Pulse...) и события `Triggered/Started/Ongoing/Canceled/Completed`. Общий принцип - **action mapping** - появился ещё в Unreal Engine 3 (`DefaultInput.ini`) и в Source (`bind`/`+alias`), но именно разделение «контекст/действие/триггер/модификатор» оформилось в Unity IS и Unreal EI.

## 3. Математика

### 3.1 Hold: накопление времени в дискретных кадрах

Обозначения: \(\Delta_n\) - `dt`, переданный в `resolve` в кадре \(n\); \(D\) - `duration` привязки; \(h_n\) - накопленное время удержания после кадра \(n\); \(L_n \in \{0,1\}\) - контрол зажат в кадре \(n\).

\[
h_n = \begin{cases} h_{n-1} + \Delta_n, & L_n = 1,\\ 0, & L_n = 0. \end{cases}
\]

Событие `Performed` для Hold срабатывает на **первом** \(n\), где \(h_n \ge D\). Эквивалентная проверка без хранения флага: \(h_n \ge D \;\wedge\; h_n - \Delta_n < D\). Вторая часть - это условие «в предыдущем кадре порог ещё не был достигнут»: \(h_{n-1} = h_n - \Delta_n < D\). Условие истинно ровно на одном кадре, поэтому событие одноразовое без отдельного состояния.

Задержка срабатывания относительно идеального момента \(t^* = t_{press} + D\) ограничена длиной кадра: порог пересекается внутри интервала \((h_{n-1}, h_n]\), и \(0 \le h_n - D < \Delta_n\). На 60 FPS это \(\le 16{,}7\) мс, на 10 FPS - 100 мс. Кроме того, нажатие регистрируется в `pollEvent` в начале кадра, поэтому реальный момент нажатия мог быть раньше на до одного кадра: итоговая ошибка Hold ограничена порядка \(\pm\Delta\).

!!! info "Вывод"
    Кадровая дискретизация вносит ошибку порядка \(\Delta\) в пороги времени. Для \(D=0{,}4\) c, \(\Delta=1/60\) это \(\approx 4\%\). Если нужны точные пороги, нужны метки времени событий ОС (SDL даёт `timestamp` в событии), а не накопление `dt`; движок их не использует.

Кроме того, `dt` не равен wall-clock: он ограничен сверху и масштабируется: `getDeltaTime() = min(dt, maxFrameDt) * scale`, `maxFrameDt = 0.1 c` (`src/engine/utilsModule/time/time.cpp:L15-L17`, `src/engine/utilsModule/time/time.h:L39-L40`). Следствия: при кадре в 0,5 с Hold накопит только 0,1 с (удержание «дольше» по часам); при `scale = 0` время не накапливается вовсе.

### 3.2 Tap: окно допустимой длительности

Tap - противоположный паттерн: действие срабатывает при **отпускании**, если удержание не превысило \(T\) (`maxDuration`):

\[
\text{Performed}_n \iff L_n = 0 \;\wedge\; \text{released}_n \;\wedge\; 0 < h_{n-1}' \le T,
\]

где \(h'\) - накопленное время (в движке \(h\) растёт только пока \(L=1\)). Число кадров, укладывающихся в окно: \(N = \lfloor T/\Delta \rfloor\). При \(T = 0{,}2\) c: \(N = 12\) на 60 FPS, \(N = 2\) на 10 FPS. Если нажатие и отпускание произошли внутри **одного** кадра (оба фронта в множествах), то \(L_n = 0\) и \(h = 0\): Tap «не видит» такой жест (см. раздел 5.3).

### 3.3 Deadzone: вырезание и пересчёт

Пусть \(\mathbf v\) - 2D значение стика, \(m\) - порог. **Вырезающая** deadzone:

\[
f_{cut}(\mathbf v) = \begin{cases} \mathbf 0, & \lVert\mathbf v\rVert < m,\\ \mathbf v, & \text{иначе}. \end{cases}
\]

Она разрывна: на границе \(\lVert\mathbf v\rVert = m\) значение прыгает от \(0\) до \(m\). **Масштабированная радиальная** deadzone убирает разрыв:

\[
f_{scaled}(\mathbf v) = \begin{cases} \mathbf 0, & \lVert\mathbf v\rVert < m,\\ \dfrac{\lVert\mathbf v\rVert - m}{1-m}\cdot\dfrac{\mathbf v}{\lVert\mathbf v\rVert}, & \text{иначе}. \end{cases}
\]

Проверка: при \(\lVert\mathbf v\rVert = m\) числитель \(0\), при \(\lVert\mathbf v\rVert = 1\) модуль результата \((1-m)/(1-m) = 1\), то есть диапазон \([m, 1]\) линейно переводится в \([0, 1]\).

### 3.4 Composite `2DVector` и диагональ

Composite собирает \(\mathbf v = (r - l,\; u - d)\), где \(u,d,l,r \in \{0,1\}\) - состояния четырёх клавиш. Если нажаты W и D, \(\mathbf v = (1, 1)\), и \(\lVert\mathbf v\rVert = \sqrt 2 \approx 1{,}414\). Без нормализации персонаж по диагонали на 41% быстрее. Лечится processor-ом `normalize` (\(\mathbf v/\lVert\mathbf v\rVert\)) либо нормализацией в потребителе.

## 4. Алгоритм по шагам

Кадр (порядок задан `App::update`, `src/engine/coreModule/core/app.cpp:L300-L365`, `postUpdate`: `src/engine/coreModule/core/app.cpp:L505-L507`):

1. `Window::pollEvent` -> сигналы -> `InputManager` обновляет уровни и множества фронтов.
2. На Quest `Window::preUpdate` синхронизирует контроллеры. Затем проходят 0–8 фиксированных шагов. Новый результат `resolve` ещё не готов. `src/engine/windowModule/window/window.cpp:L994-L1021` `src/engine/coreModule/core/app.cpp:L317-L337`
3. `InputManager::beginInputFrame(dt)`; сбор имён карт активных `InputComponent`; `prepareMaps`.
4. `InputActions::resolve(dt)`: для каждого действия - выборка всех привязок, interaction, итог, фазы.
5. `InputSystem::onUpdate`: рассылка фаз колбэкам компонентов.
6. `postUpdate`: `InputManager::endFrame()` очищает фронты.

Внутри `resolve` для одного действия:

```
reset per-frame flags; value = 0; phases = []; source = none
if map inactive or XR blocks actions: reset timers; if pressed -> Canceled; continue
for each binding i:
    s = sample(binding)  (path | composite) |> processors
    track best-magnitude value
    if source changed: h[i] = 0
    switch interaction:
        press: anyDown |= s.down; performed |= s.pressedThisFrame; canceled |= s.releasedThisFrame
        hold : if s.down: h[i] += dt; anyDown |= (h[i] >= D); performed |= crossed(h[i], D)
               else: canceled |= (0 < h[i] < D); h[i] = 0
        tap  : if s.down: h[i] += dt; canceled |= (h[i] > T)
               elif s.released and 0 < h[i] <= T: performed = true; h[i] = 0
               else h[i] = 0
isPressed = Button ? anyDown : (|value| > 0.1 or |value2|^2 > 0.01)
wasPressed  = performed or (not prevPressed and isPressed)
wasReleased = canceled  or (prevPressed and not isPressed)
phases: Started (rising isPressed), Performed (wasPressed), Canceled (wasReleased)
```

## 5. Как это сделано в IkigaiEngine

### 5.1 Данные, не код

Карты, привязки и processors - JSON, разбираемый через serdepp-дескрипторы (`src/engine/windowModule/inputManager/inputActions.h:L59-L168`). Загрузку делает `Core`, а не `InputActions`: функции `LoadInputActions`/`LoadInputBindingOverrides` читают VFS и профиль и передают готовые структуры в `setConfig`/`setBindingOverrides` (`src/engine/coreModule/core/inputActionStorage.cpp:L16-L70`). Поэтому сам `InputActions` не зависит ни от ECS, ни от файловой системы, и его можно тестировать на синтетических данных.

Строки путей разбираются **один раз** при `rebuildActions` в `ResolvedBinding` (`src/engine/windowModule/inputManager/inputControlPath.cpp:L207-L227`), а `ActionId` - целочисленный (`src/engine/windowModule/inputManager/inputActions.cpp:L417-L473`). Это соответствует правилу проекта «имена разрешаются при загрузке».

`src/engine/windowModule/inputManager/inputControlPath.cpp:L207-L219`

```cpp
bool ResolveBinding(const InputBindingDesc& binding, ResolvedBinding& out) {
	out = {};
	out.interaction = binding.interaction.empty() ? "Press" : binding.interaction;
	out.duration = binding.duration;
	out.maxDuration = binding.maxDuration;
	if (!binding.composite.empty()) {
		const auto composite = ToLower(binding.composite);
		if (composite == "2dvector") {
			out.shape = BindingShape::Vector2;
			return ResolveControlPath(binding.up, out.up) && ResolveControlPath(binding.down, out.down) && ResolveControlPath(binding.left, out.left)
				&& ResolveControlPath(binding.right, out.right);
		}
		if (composite == "1daxis") {
```

Однако `interaction` остаётся **строкой** и сравнивается в рантайме на каждый кадр и каждую привязку (`ToLower(binding.interaction...)`, `src/engine/windowModule/inputManager/inputActions.cpp:L201`); то же для `processor.type` (`src/engine/windowModule/inputManager/inputActions.cpp:L47`). Число таких сравнений растёт с числом привязок и processors.

!!! bug "Подозрение"
    Привязка, которую не удалось разобрать (неизвестная клавиша, неподдерживаемый composite), **молча отбрасывается** (`src/engine/windowModule/inputManager/inputActions.cpp:L447-L455`); список поддерживаемых клавиш короток (`ParseKey`, `src/engine/windowModule/inputManager/inputControlPath.cpp:L16-L31`: нет `b`, `h..p`, `t`, `y`, F-клавиш). Для data-driven слоя диагностика на загрузке - ключевое требование, здесь её нет. Это наблюдение, не вердикт.

### 5.2 Выборка и composite

`SampleResolvedBinding` (`src/engine/windowModule/inputManager/inputActions.cpp:L16-L90`) строит значение: для `Vector2`-composite - `(right - left, up - down)`, для `1DAxis` - `positive - negative`, для одиночного пути - прямое чтение контрола; затем применяет цепочку processors.

`src/engine/windowModule/inputManager/inputActions.cpp:L46-L58`

```cpp
		for (const auto& processor : processors) {
			const auto type = ToLower(processor.type);
			if (type == "deadzone") {
				if (sample.hasVec2) {
					const float len = std::sqrt(sample.value2.x * sample.value2.x + sample.value2.y * sample.value2.y);
					if (len < processor.min) {
						sample.value2 = {};
						sample.value = 0.0f;
						sample.down = false;
					}
				}
				else if (std::abs(sample.value) < processor.min) {
					sample.value = 0.0f;
```

Это **вырезающая** deadzone из раздела 3.3: пересчёта диапазона нет, и на границе есть скачок. Реальный конфиг для WASD не содержит `normalize`, поэтому диагональ длиннее единицы (`assets/engine/Configs/input.input:L16-L35`). Это факт по конфигу и коду; увидит ли игрок разницу, зависит от потребителя `Move`.

Выбор между привязками зависит от величины `sample.value`. У стика это евклидова длина, у `2DVector` максимум модулей координат. При равных значениях остаётся первая привязка. `src/engine/windowModule/inputManager/inputActions.cpp:L26-L34` `src/engine/windowModule/inputManager/inputControlPath.cpp:L312-L315` `src/engine/windowModule/inputManager/inputActions.cpp:L201-L210`

!!! info "Вывод"
    Сравните W+D и стик с координатами (0,8, 0,8). Клавиатура даёт (1, 1), но её оценка равна 1. Оценка стика равна примерно 1,13, поэтому в этом примере выигрывает стик. Числа выбраны для разбора алгоритма.

### 5.3 Interactions как конечные автоматы

У каждой привязки свой таймер `holdTimes[i]` и сохранённый источник `holdSources[i]`. При смене источника таймер начинает отсчёт заново. `src/engine/windowModule/inputManager/inputActions.cpp:L193-L200`

Для одиночной привязки `Hold` переходы выглядят так.

```mermaid
stateDiagram-v2
    [*] --> Idle
    Idle --> Charging: down (h += dt)
    Charging --> Charging: down and h < D
    Charging --> Idle: up -> Canceled
    Charging --> Held: h >= D -> Performed (+Started)
    Held --> Held: down
    Held --> Idle: up -> Canceled (release)
```

Порог проверяется после прибавления `delta`.

`src/engine/windowModule/inputManager/inputActions.cpp:L215-L229`

```cpp
			if (interaction == "hold") {
				if (sample.down) {
					action.holdTimes[i] += delta;
					anyDown = anyDown || action.holdTimes[i] >= binding.duration;
					if (action.holdTimes[i] >= binding.duration && action.holdTimes[i] - delta < binding.duration) {
						action.source = sample.source;
						performed = true;
					}
				}
				else {
					if (action.holdTimes[i] > 0.0f && action.holdTimes[i] < binding.duration) {
						canceled = true;
					}
					action.holdTimes[i] = 0.0f;
				}
```

При одновременном удержании двух кнопок результат `anyDown` сохраняет истину, если хотя бы один таймер достиг порога. После отпускания второй кнопки сравните `isPressed` и фазы. `src/engine/windowModule/inputManager/inputActions.cpp:L215-L229` `src/engine/windowModule/inputManager/inputActions.cpp:L254-L279`

Для одиночного `Tap` с типом `Button` состояние просроченного жеста сохраняется до отпускания.

```mermaid
stateDiagram-v2
    [*] --> Idle
    Idle --> Counting: down (h += dt)
    Counting --> Counting: down and h <= T
    Counting --> Idle: up and h <= T -> Performed
    Counting --> Expired: h > T -> Canceled
    Expired --> Expired: down -> Canceled
    Expired --> Idle: up
```

`src/engine/windowModule/inputManager/inputActions.cpp:L231-L245`

```cpp
			else if (interaction == "tap") {
				if (sample.down) {
					action.holdTimes[i] += delta;
					if (action.holdTimes[i] > binding.maxDuration) {
						canceled = true;
					}
				}
				else if (sample.releasedThisFrame && action.holdTimes[i] > 0.0f && action.holdTimes[i] <= binding.maxDuration) {
					action.source = sample.source;
					performed = true;
					action.holdTimes[i] = 0.0f;
				}
				else {
					action.holdTimes[i] = 0.0f;
				}
```

Наблюдения по коду (проверьте их упражнением 3):

- **Одиночный `Tap` у `Button`** оставляет `isPressed` ложным, поскольку `anyDown` не изменяется. Для проверки `Performed` читайте `WasPressedThisFrame`. `src/engine/windowModule/inputManager/inputActions.cpp:L231-L245` `src/engine/windowModule/inputManager/inputActions.cpp:L254-L268`
- **Hold без `Started` при раннем отпускании**: `Started` выдаётся при переходе `isPressed` в true, а он для Hold становится true только в кадр достижения порога; при раннем отпускании колбэки получают `Canceled` без предшествующего `Started` (вывод из кода `resolve`, `src/engine/windowModule/inputManager/inputActions.cpp:L254-L279`).
- **Жест короче кадра**: если нажатие и отпускание пришли в одном кадре, `sample.down` ложен и `holdTimes` равен 0, поэтому Tap не срабатывает, а Press срабатывает (`pressedThisFrame` истинно). Вывод из кода, на практике воспроизводить на очень низком FPS.

!!! bug "Подозрение"
    В ветке `Tap` флаг `canceled` поднимается на каждом кадре удержания после превышения `maxDuration`. Колбэки могут получать повторные `Canceled` до отпускания. `src/engine/windowModule/inputManager/inputActions.cpp:L231-L236` `src/engine/windowModule/inputManager/inputActions.cpp:L261-L285`

### 5.4 Per-frame и fixed-step

Порядок в `App::update`: сначала цикл фиксированных шагов, **потом** `resolve` (`src/engine/coreModule/core/app.cpp:L306-L365`). Следствия:

1. Fixed-код читает состояние действий **предыдущего** кадра: латентность на кадр.
2. Если за кадр прошло \(k\) fixed-шагов, все \(k\) шагов видят **один и тот же** `wasPressedThisFrame`: одно нажатие может быть обработано \(k\) раз (при \(k>1\) под нагрузкой) - классическая проблема «edge в fixed-шаге».
3. Если в кадре после вычисления фронта нет ни одного фиксированного шага, следующий `resolve` успеет его стереть. При коротком кадре учитывайте остаток накопителя.
4. `resolve` вызывается только при `simulate` (`app.cpp:L337-L356`), поэтому событие, пришедшее во время загрузки сцены, чистится в `endFrame` и теряется.

!!! abstract "Теория"
    Стандартная рекомендация: **уровни читать в fixed-шаге, фронты - в кадре**; либо превращать фронт в команду и класть в очередь (command buffer), которую fixed-шаг разбирает ровно один раз. Подробно - Glenn Fiedler, «Fix Your Timestep!», gafferongames.com, 2004; о буферизации ввода для детерминированных симуляций - его же серия «Networked Physics». Unity для этого предлагает `InputSystem.settings.updateMode` (Dynamic/Fixed/Manual), Unreal - обработку ввода на game thread в тике `PlayerController`.

### 5.5 Ребайндинг и персистентность

Пользовательские переопределения хранятся **отдельно** от ассета по ключу `(map, action, bindingIndex)` и заменяют привязку целиком (`src/engine/windowModule/inputManager/inputActions.h:L280-L294`). Поток:

```mermaid
flowchart LR
    asset["input.input (VFS, read-only)"] --> cfg["setConfig"]
    prof["input.bindings.json (профиль игрока)"] --> ovr["setBindingOverrides"]
    cfg --> rebuild["rebuildActions: bindingFor = override или asset"]
    ovr --> rebuild
    ui["UI ребайндинга"] --> rb["rebindBinding(map, action, i, desc)"]
    rb --> rebuild
    rb --> save["SaveInputBindingOverrides -> профиль"]
```

- `rebindBinding` кладёт запись и пересобирает действия, всегда возвращая `true` (`src/engine/windowModule/inputManager/inputActions.cpp:L400-L404`): ни существование действия, ни разрешимость пути не проверяются, и конфликтов («две команды на одной клавише») не ищет.
- `LoadInputBindingOverrides` сначала читает профиль, затем (если пусто) тот же путь из VFS (`src/engine/coreModule/core/inputActionStorage.cpp:L47-L70`); `SaveInputBindingOverrides` пишет JSON в профиль и блокируется на `.wait()` (`src/engine/coreModule/core/inputActionStorage.cpp:L72-L86`).
- Состояние нажатий при пересборке переносится по `ActionId` при совпадении имени карты (`src/engine/windowModule/inputManager/inputActions.cpp:L461-L467`), но `holdTimes` обнуляются (`src/engine/windowModule/inputManager/inputActions.cpp:L468-L469`): ребайнд посреди удержания сбрасывает Hold.

!!! bug "Подозрение"
    `ActionId` назначаются в порядке обхода `unordered_map` карт (`src/engine/windowModule/inputManager/inputActions.cpp:L425-L432`), а `mActionIds` индексируется только именем действия (`src/engine/windowModule/inputManager/inputActions.cpp:L457-L458`): одноимённые действия в разных картах затирают друг друга в поиске по имени. Перенос состояния по индексу при другом порядке обхода мог бы приписать состояние не тому действию (проверка `mapName` частично это страхует). Без воспроизведения.

### 5.6 Потребители

ECS-слой: `InputComponent` включает карту и принимает фазы; `InputSystem` вызывает `actionCallback(name, phase)` для всех действий карты (`src/engine/coreModule/ecs/systems/inputSystem.cpp:L25-L41`). Скрипты читают состояние через `Inputs.IsPressed`, `Inputs.ReadValue` (`src/engine/coreModule/scripting/luaGlobalsBinder.cpp:L217-L231`); каждый вызов ищет `ActionId` по строке.

### 5.7 Откуда берётся вибрация

`ControlSample` хранит необязательный источник. Клавиатура его не устанавливает. Выбранный геймпад передаёт свой ID, а Quest для объединённого контроллера определяет сторону по кнопке. `src/engine/windowModule/inputManager/inputControlPath.cpp:L229-L275`

В кадре `Performed` система запрашивает паттерн либо одиночный импульс. Для `Player/Jump` в конфигурации движка нажатие пробела и кнопки A приводит к одному игровому действию. При отдельном нажатии A ожидается запрос на 45 мс с силой 0,35, при пробеле источник пуст. В конфигурации игры `Jump` задан без паттерна. `src/engine/windowModule/inputManager/inputActions.cpp:L212-L221` `src/engine/windowModule/inputManager/inputActions.cpp:L264-L275` `assets/engine/Configs/input.input:L7-L15` `assets/engine/Configs/haptics/jump.haptic:L1-L5` `assets/game/Configs/input.input:L7-L14`

!!! info "Вывод"
    При одновременных нажатиях важен порядок привязок. В конфигурации движка сначала идёт пробел. Он устанавливает `performed` и оставляет источник пустым. Следующая привязка `Press` уже не меняет источник. Проверьте результат через `hapticSource(id)`. `src/engine/windowModule/inputManager/inputActions.cpp:L212-L214` `src/engine/windowModule/inputManager/inputActions.cpp:L247-L250` `src/engine/windowModule/inputManager/inputActions.cpp:L289-L292`

## 6. Стоимость

- **CPU.** Пусть \(A\) — число действий, \(B\) — общее число привязок активных карт, \(P\) — число их processors. При фиксированной длине строк и среднем постоянном времени поиска в хеш-таблице выборка стоит \(O(A+B+P)\). Доставка подписчикам добавляет \(O(F C)\) для \(F\) фаз и \(C\) глобальных колбэков. `src/engine/windowModule/inputManager/inputActions.cpp:L157-L167` `src/engine/windowModule/inputManager/inputActions.cpp:L193-L201` `src/engine/windowModule/inputManager/inputActions.cpp:L281-L285`
- **Память.** На действие хранятся фазы, а на каждую привязку приходится таймер и необязательный источник. `src/engine/windowModule/inputManager/inputActions.h:L249-L260`
- **Латентность.** В обычном кадровом `Update` доступен результат текущего `resolve`. До ближайшего фиксированного шага может пройти несколько коротких кадров. `src/engine/coreModule/core/app.cpp:L317-L365`

## 7. Альтернативы и современная практика

!!! abstract "Теория"
    1. **Unity Input System** (пакет `com.unity.inputsystem`): `InputAction` с фазами `Disabled/Waiting/Started/Performed/Canceled`, интерактивный ребайндинг (`PerformInteractiveRebinding`), оверрайды сериализуются в JSON (`SaveBindingOverridesAsJson`). IkigaiEngine повторяет структуру, но без `Waiting`/`Disabled` и без интерактивного захвата клавиши.
    2. **Unreal Enhanced Input**: `UInputMappingContext` образуют **стек с приоритетами**, `UInputModifier` и `UInputTrigger` применяются цепочкой, у действия есть тип значения (Bool/Axis1D/2D/3D), события `Triggered/Started/Ongoing/Canceled/Completed`. В IkigaiEngine карты равноправны и включаются по флагу; приоритетов нет, поэтому два действия на одной клавише в разных картах срабатывают оба.
    3. **Steam Input** и **SDL**: абстракция «игровых действий» на уровне платформы; игра запрашивает действия, пользователь привязывает в оверлее.
    4. **Rewired, InControl, GLFW-коллбэки**: другой уровень компромисса - от готовых карт до сырых событий.
    5. **Rollback-ориентированные игры** (файтинги): ввод = «слово» бит за кадр, а Hold/Tap выводятся уже из истории слов (GGPO, Tony Cannon). Такой подход детерминирован и хранит историю бесплатно.

**Что рекомендую для обучения.** Сначала внедрить в мысленной модели «слово ввода за fixed-шаг» (битовая маска нажатых контролов), затем вывести из неё Press/Hold/Tap как функции истории слов: тогда проблемы 5.4 пункты 2-3 исчезают. Это хороший пример, как смена представления (события -> история состояний) убирает целый класс ошибок.

## 8. Упражнения

1. **На бумаге.** Привязка `Hold`, \(D = 0{,}4\) c. Кадры идут с \(\Delta = 0{,}1\) c (кламп `maxFrameDt`), клавиша зажата в кадрах 1-6 и отпущена в кадре 7. Выпишите \(h_n\), кадр `Performed`, кадр `Canceled`, значения `isPressed` и список фаз. Повторите для отпускания в кадре 3.
2. **Математика.** Реализуйте на бумаге масштабированную deadzone \(f_{scaled}\) для \(m=0{,}2\) и сравните с `f_{cut}` для векторов длины 0,19; 0,2; 0,6; 1,0. Какая будет `isPressed` (порог \(|\mathbf v|^2 > 0{,}01\))? Где вырезающая версия даёт скачок?
3. **Эксперимент в `testModule/` (без правки движка).** В тестовой сцене возьмите `InputManager` и `InputActions` из сервисов. Передайте в `setConfig` отдельную карту с одним `Tap` без паттерна. Подайте `window.keyPressedEvent.run` и `window.keyReleasedEvent.run` с кодом `EKey::KEY_SPACE`, приведённым к `int`. После каждого `resolve` запишите `getPhasesThisFrame` и вызовите `endFrame`. Затем прогоните сценарии «нажатие и отпускание в одном кадре» и «зажато дольше `maxDuration`» и посчитайте фазы. Подтвердите или опровергните три наблюдения раздела 5.3. Драйвер в репозиторий не коммитить.
4. **Fixed-шаг.** Fixed-шаг 1/50 c, кадры по 1/30 c и 1/144 c. Для каждого режима найдите, сколько раз за нажатие fixed-код увидит `wasPressedThisFrame == true`. Предложите схему «фронт -> очередь команд», которая гарантирует ровно одну обработку, и оцените, где в `App::update` её пришлось бы ставить.

## См. также

- [Окно, ввод и InputActions](../../engine/core/input.md) - полный справочник: цепочка событий, жесты, формат файла карт, ребайндинг.
- [Жизненный цикл приложения](../../engine/core/app-lifecycle.md) и [ECS](../../engine/core/ecs.md) - где в кадре живёт `InputSystem`.
- [Скриптинг](../../engine/gameplay/scripting.md) - чтение действий из Lua и IkigaiScript.
- [Игровой цикл](../c1-architecture/game-loop.md) - fixed-шаг и накопитель.
- Кадр в XR рассмотрен в [C7.6 OpenXR](xr-frame.md).
- Соседние уроки: [C7.1 Behavior trees](behavior-trees.md), [C7.3 Встраивание скриптов](script-embedding.md).
