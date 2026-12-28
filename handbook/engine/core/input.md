---
title: Окно, ввод и InputActions
description: Цепочка событий SDL - Window - InputManager - InputActions - InputComponent: состояние устройств, жесты, карты действий, interactions и ребайндинг
verified_at: ebeca4c9
---

# Окно, ввод и InputActions

## 1. Назначение и границы

Подсистема ввода состоит из четырёх слоёв, каждый из которых знает только о предыдущем:

1. **Window** (`windowModule/window`) - читает события ОС (SDL3, на Quest - OpenXR) и превращает их в типизированные сигналы `Event<...>`.
2. **InputManager** - подписывается на сигналы окна и хранит «сырое» состояние устройств: что нажато, что нажато/отпущено *в этом кадре*, дельта мыши, геймпады, указатели и жесты.
3. **InputActions** - слой *действий* в духе Unity Input System: карты (maps), действия (actions), привязки (bindings), composite, processors, interactions (press, hold, tap) и пользовательские переопределения (rebinding).
4. **InputComponent / InputSystem** - ECS-слой: включает карты и доставляет фазы действий колбэкам.

Контроллеры Quest используют события геймпада. Отдельно разобраны [кадр OpenXR и ввод в XR](openxr.md). `src/engine/windowModule/window/oxrInput.cpp:L109-L117` `src/engine/windowModule/window/oxrInput.cpp:L270-L366`

## 2. Место в архитектуре

```mermaid
flowchart TD
    sdl["SDL_PollEvent"] --> win["Window::pollEvent<br/>window.cpp:370-565"]
    win -->|"Event&lt;...&gt;: key, mouse, touch, gamepad"| im["InputManager<br/>(подписан в конструкторе)"]
    xr["OxrInput::sync"] -->|"сигналы геймпада"| im
    im --> ptr["pushPointerEvent:<br/>DragCapture, SwipeRecognizer, VirtualStick"]
    im -->|"isKeyPressed, wasKeyPressedThisFrame, ..."| ia["InputActions"]
    ia -->|"resolve(dt)"| st["ActionState: isPressed, value, phases"]
    st -->|"Performed + источник"| hap["HapticSystem"]
    ic["InputComponent (MapName)"] -->|"prepareMaps: включает карту"| ia
    st --> isys["InputSystem::onUpdate"]
    isys -->|"actionCallback(name, phase)"| ic
    st --> lua["Lua: Inputs.IsPressed, ReadValue"]
    app["App::update"] -->|"beginInputFrame, prepareMaps, resolve"| ia
```

В конструкторе `Core` создаются `InputManager`, `HapticSystem` и `InputActions`. Здесь же запросы вибрации связываются с `HapticSystem::play`, загружаются карты и переопределения. Регистрация сервисов происходит позже. `src/engine/coreModule/core/core.cpp:L387-L395` `src/engine/coreModule/core/core.cpp:L492-L494`

## 3. Основные типы

| Тип | Файл:строки | Роль |
|---|---|---|
| `WindowSettings` | `src/engine/windowModule/window/window.h:L29-L63` | serde-настройки окна, читаются из `/Configs/window.json` |
| `Window::pollEvent` (SDL) | `src/engine/windowModule/window/window.cpp:L370-L565` | Опрос очереди SDL и генерация сигналов |
| `WindowManager` | `src/engine/windowModule/windowManager.cpp:1-67` | Карта окон и идентификатор главного; вторичные окна на Quest не поддерживаются (`:17-19`) |
| `EKey`, `EMouseButton` | `src/engine/windowModule/inputManager/inputManager.h:L15-L138`, `src/engine/windowModule/inputManager/inputManager.h:L267-L279` | Коды клавиш (значения - SDL scancode) и кнопок мыши; объявлены макросом `IKIGAI_ENUM_NS` |
| `InputManager` | `src/engine/windowModule/inputManager/inputManager.h:L306-L457`, `src/engine/windowModule/inputManager/inputManager.cpp:L16-L72` | Состояние устройств, события кадра, указатели, провайдер захвата ввода UI `UiCapture` |
| `PointerEvent`, `SwipeRecognizer`, `DragCapture`, `VirtualStick` | `src/engine/windowModule/inputManager/inputGestures.h:11-84` | Жесты и арбитраж указателей |
| `ResolvedControlPath`, `ResolvedBinding`, `ControlSample` | `src/engine/windowModule/inputManager/inputControlPath.h:L14-L61` | Предварительно разобранные пути вида `<Keyboard>/space` и выборка значения |
| `InputBindingDesc`, `InputActionDesc`, `InputMapDesc`, `InputConfig` | `src/engine/windowModule/inputManager/inputActions.h:L59-L178` | serde-описание файла `.input` |
| `InputBindingOverrides` | `src/engine/windowModule/inputManager/inputActions.h:L180-L204` | Описание пользовательских переопределений |
| `InputActions` | `src/engine/windowModule/inputManager/inputActions.h:L206-L309`, `src/engine/windowModule/inputManager/inputActions.cpp:L94-L471` | Карты, действия, state machine, rebinding; данные получает через `setConfig/setBindingOverrides` |
| `HapticSystem` | `src/engine/windowModule/haptics/hapticSystem.h:L15-L37` | Вибрация геймпада, телефона и контроллеров XR |
| `InputComponent` | `src/engine/coreModule/ecs/components/inputComponent.h:13-50` | Привязка объекта к карте и колбэкам |
| `InputSystem` | `src/engine/coreModule/ecs/systems/inputSystem.cpp:7-42` | Доставка фаз действий компонентам |
| `LoadInputActions`, `LoadInputBindingOverrides`, `SaveInputBindingOverrides` | `src/engine/coreModule/core/inputActionStorage.h:15`, `src/engine/coreModule/core/inputActionStorage.cpp:L16-L86` | Чтение и запись карт и переопределений (VFS, профиль игрока) |

## 4. Потоки данных и последовательности вызовов

### 4.1 Порядок внутри кадра

```mermaid
sequenceDiagram
    autonumber
    participant L as App::runMainLoop
    participant W as Window
    participant IM as InputManager
    participant U as App::update
    participant IA as InputActions
    participant IS as InputSystem
    participant P as App::postUpdate

    L->>W: pollEvent() (app.cpp:186)
    W->>IM: key/mouse/gamepad/touch сигналы
    Note over IM: заполняются множества "pressed/released this frame"
    L->>W: preUpdate() — на Quest синхронизация действий OpenXR
    L->>U: update(dt)
    U->>U: fixed-шаги (ввод ещё не разрешён)
    U->>IM: beginInputFrame(dt) (app.cpp:340)
    Note over U: На Quest prepareControllers резервирует ввод для GUI
    U->>IA: prepareMaps(имена карт InputComponent) (app.cpp:354)
    U->>IA: resolve(dt) (app.cpp:355)
    U->>IS: simulateFrame: фаза Update - InputSystem::onUpdate (app.cpp:364)
    IS->>IS: actionCallback(name, phase)
    L->>P: postUpdate
    P->>IM: endFrame() - очистка per-frame множеств (app.cpp:506)
```

При активной симуляции фиксированные шаги и внешний `game.update` видят результат последнего `resolve`. В текущем кадре `resolve` запускается после них, перед `simulateFrame`. При паузе без одиночного шага и во время недоступности симуляции новый расчёт пропускается. Сырые фронты очищаются в `postUpdate`, а флаги действий сохраняются до следующего `resolve`. `src/engine/coreModule/core/app.cpp:L300-L365` `src/engine/coreModule/core/app.cpp:L505-L507` `src/engine/windowModule/inputManager/inputActions.cpp:L157-L167`

В `resolve` и `beginInputFrame` передаётся `dt` кадра (`frameDt`, обрезанный до 0,1 с и умноженный на time scale, `src/engine/utilsModule/time/time.cpp:15-17`). Значит, время удержания `hold` зависит от time scale: при `scale = 0` оно не накапливается.

### 4.2 Window и сигналы

`Window::pollEvent` в цикле `SDL_PollEvent` ретранслирует каждое событие сигналом `sdlEvent` (`src/engine/windowModule/window/window.cpp:373`; на него подписывает ImGui-бэкенд `Core` в сборках с редактором или `USE_CHEATS`, `src/engine/coreModule/core/core.cpp:L553-L561`) и затем в `switch` генерирует сигналы: `keyPressedEvent(scancode)`, `mouseButtonPressedEvent`, `mouseMovedEvent(dx, dy)`, `touchFingerEvent` (координаты пальца переводятся в пиксели окна через `getSize()`), события геймпада, `appPauseEvent`/`appResumeEvent`. `SDL_EVENT_QUIT` ставит `mIsClose` (`src/engine/windowModule/window/window.cpp:375-376`), и `App::isRunning` завершает цикл. `src/engine/windowModule/window/window.cpp:L370-L518` `src/engine/coreModule/core/app.cpp:L227-L229`

Аналоговые оси опрашиваются в конце каждой итерации `SDL_PollEvent`. История значений хранится отдельно по ID геймпада, при отключении запись удаляется. `src/engine/windowModule/window/window.cpp:L479-L485`

`src/engine/windowModule/window/window.cpp:L523-L535`

```cpp
		for (auto [id, gp] : mContext->mGamepads) {
			if (gp) {
				auto& [lxstick, lystick, rxstick, rystick, rtrigger, ltrigger] = mContext->mAxes[id];

				float x = (float)SDL_GetGamepadAxis(gp, SDL_GAMEPAD_AXIS_LEFTX) / (float)INT16_MAX;
				float y = (float)SDL_GetGamepadAxis(gp, SDL_GAMEPAD_AXIS_LEFTY) / (float)INT16_MAX;
				if (!MATH::CMP(lxstick, x)) {
					gamepadAxisEvent.run(id, INPUT::Gamepad::GAMEPAD_AXIS::leftStick_X, x);
				}
				if (!MATH::CMP(lystick, y)) {
					gamepadAxisEvent.run(id, INPUT::Gamepad::GAMEPAD_AXIS::leftStick_Y, y);
				}
				lxstick = x;
```

Вызов `gamepadAxisEvent` происходит при изменении значения относительно предыдущей выборки. Если очередь SDL пуста, этот цикл не выполняется. `src/engine/windowModule/window/window.cpp:L523-L561`

### 4.3 InputManager: состояние устройства

Конструктор подписывает методы-обработчики на сигналы окна и запоминает идентификаторы подписок, деструктор их снимает (`src/engine/windowModule/inputManager/inputManager.cpp:L16-L72`). Состояние хранится в нескольких структурах (`src/engine/windowModule/inputManager/inputManager.h:L438-L456`):

| Данные | Тип | Сбрасывается |
|---|---|---|
| Текущее состояние клавиш и кнопок мыши | `unordered_map<EKey, EKeyState>` и аналог для мыши | никогда (до `clearEvents`) |
| «Нажато/отпущено в этом кадре» | `unordered_set<EKey>`, `<EMouseButton>`, `<uint64_t>` для геймпада (ключ - `id << 32 | кнопка`) | `endFrame()` |
| Дельта мыши | `Vector2f`, копится в `onMouseMoved` | `endFrame()` |
| Список геймпадов | `vector<Gamepad>` | при `removeGamepad` |
| События указателей | `vector<PointerEvent>` | `endFrame()` |

`isKeyPressed` читает карту состояния, `wasKeyPressedThisFrame` - множество кадра (`src/engine/windowModule/inputManager/inputManager.cpp:L198-L211`). Позиция мыши запрашивается у окна в момент вызова с последующим применением необязательного преобразования. `src/engine/windowModule/inputManager/inputManager.cpp:L287-L290`

!!! bug "Подозрение"
    `InputManager::getTriggerValue` возвращает перепутанные значения: для `rightTrigger` читается `mLeftTrigger`, для `leftTrigger` - `mRightTrigger` (`src/engine/windowModule/inputManager/inputManager.cpp:L267-L280`). Обработчик `onGamepadTrigger` кладёт значения без перестановки (`src/engine/windowModule/inputManager/inputManager.cpp:L424-L439`). `InputActions` этот метод не использует (триггеры читаются прямо из `getData()` в `src/engine/windowModule/inputManager/inputControlPath.cpp:L304-L311`), а вызовов `InputManager::getTriggerValue` вне собственного класса в `src/` и `testModule/` нет (`Gamepad::getTriggerValue` - другой метод). Вердикта нет.

!!! bug "Подозрение"
    В `enum class EKey` для SDL значения `KEY_APOSTROPHE` и `KEY_BACKSLASH` совпадают и равны 49 (`src/engine/windowModule/inputManager/inputManager.h:L18`, `:L62`; то же в ветке `OCULUS`, `:L146`, `:L190`). Так как `EKey` - ключ `unordered_map` и `unordered_set`, нажатие одной из этих клавиш неотличимо от другой. 

Колесо мыши и события текстового ввода (включая IME) тоже очищаются в конце кадра. Текстовый ввод включается через `setTextInputEnabled`. `src/engine/windowModule/inputManager/inputManager.cpp:L34-L50` `src/engine/windowModule/inputManager/inputManager.cpp:L120-L135` `src/engine/windowModule/inputManager/inputManager.cpp:L310-L321`

### 4.4 Жесты

Все указатели (левая кнопка мыши и пальцы) приводятся к `PointerEvent{pointerId, phase, source, position, delta}`; мышь имеет `kMousePointerId = 0` (`src/engine/windowModule/inputManager/inputManager.h:L304`). `pushPointerEvent` (`src/engine/windowModule/inputManager/inputManager.cpp:L143-L151`) делает три вещи:

1. **Арбитраж.** Если есть захват (`DragCapture`) и событие не от владельца и не `Ended/Cancelled`, оно отбрасывается. Так UI-слайдер или камера «забирают» палец.
2. Событие сохраняется в `mPointerEvents` до `endFrame`.
3. Подаётся `SwipeRecognizer` и `VirtualStick`.

- **`SwipeRecognizer`** (`src/engine/windowModule/inputManager/inputGestures.cpp:16-44`): на `Began` запоминает старт; на `Moved` копит время `deltaSeconds`; на `Ended` выдаёт `SwipeEvent`, если расстояние не меньше `mMinDistance` (48 px) и время не больше `mMaxDuration` (0,35 с); оба значения меняются `configure`. Время считается как сумма `dt` кадров, в которых пришли `Moved`, а не как разница меток (`beginInputFrame` запоминает `dt`, `src/engine/windowModule/inputManager/inputManager.cpp:L138-L141`).
- **`DragCapture`** (`:46-62`): один владелец указателя; `tryCapture` возвращает успех, если указатель свободен или уже принадлежит запросившему. Отпускание левой кнопки мыши снимает захват автоматически (`src/engine/windowModule/inputManager/inputManager.cpp:L364-L372`).
- **`VirtualStick`** (`:75-118`): на `Began` внутри `hitRadius` от центра захватывает палец; значение - смещение, нормированное на радиус, с мёртвой зоной, перемасштабированной в диапазон 0..1 (`:96-116`).

В `InputActions` жесты не участвуют: пути вида `<Touch>/...` не поддерживаются (см. `ResolveControlPath`, раздел 4.5); жесты читаются напрямую у `InputManager` (`pointerEventsThisFrame`, `swipesThisFrame`, `getVirtualStickValue`).

!!! bug "Подозрение"
    События указателей поступают во время `pollEvent`. Затем `beginInputFrame` очищает список свайпов через `SwipeRecognizer::beginFrame`. Проверьте `swipesThisFrame()` до и после этого вызова, если жест исчезает к началу `Update`. `src/engine/coreModule/core/app.cpp:L186-L219` `src/engine/coreModule/core/app.cpp:L337-L340` `src/engine/windowModule/inputManager/inputManager.cpp:L138-L151` `src/engine/windowModule/inputManager/inputGestures.cpp:L12-L14`

### 4.5 InputActions: от файла к состоянию

**Загрузка.** `LoadInputActions` читает `InputConfig` через `UTILS::FromJson`, загружает уникальные паттерны вибрации и передаёт их вместе с картами в `setConfig`. Неудачная загрузка паттерна прерывает загрузку конфигурации. `src/engine/coreModule/core/inputActionStorage.cpp:L16-L44` `src/engine/windowModule/inputManager/inputActions.cpp:L97-L120`

`rebuildActions` присваивает `ActionId` по порядку обхода карт. По умолчанию тип `Button`, для `Value` выбирается `Vector2` по имени `Vector2` или `Vec2`, иначе `Float`. Неразрешённая привязка пропускается без сообщения. `src/engine/windowModule/inputManager/inputActions.cpp:L418-L457`

**Пути (`ResolveControlPath`, `src/engine/windowModule/inputManager/inputControlPath.cpp:81-205`).** Строка приводится к нижнему регистру и делится по последней `/` на устройство и контрол; устройство ищется подстрокой (`keyboard`, `mouse`, `gamepad`).

| Устройство | Поддерживаемые контролы |
|---|---|
| Keyboard | `space`, `w a s d q e r f g z x c v`, `escape enter tab backspace`, `leftshift rightshift leftcontrol rightcontrol leftalt rightalt`, `up down left right`, цифры `0-9` (`src/engine/windowModule/inputManager/inputControlPath.cpp:16-31`) |
| Mouse | `leftbutton rightbutton middlebutton`, `delta`, `position` |
| Gamepad | `buttonsouth/east/west/north` (а также `a b x y`), `leftshoulder rightshoulder`, `dpadup/down/left/right`, `start back`, `leftstick rightstick`, `lefttrigger righttrigger` |

Всё остальное (например, клавиши `b`, `h`..`p`, `t`, `y`, F-клавиши) не разрешается, и привязка пропадает без сообщения. По умолчанию используется первый геймпад. Вызов `input.selectGamepad(id)` выбирает конкретный ID для всех привязок этого экземпляра. При отсутствии устройства с таким ID результат пустой. Возврат к первому устройству через `selectGamepad(std::nullopt)`. `src/engine/windowModule/inputManager/inputManager.h:L311-L316` `src/engine/windowModule/inputManager/inputManager.cpp:L300-L302` `src/engine/windowModule/inputManager/inputControlPath.cpp:L258-L285`

**Формы привязки (`ResolveBinding`, `src/engine/windowModule/inputManager/inputControlPath.cpp:207-227`).** Одиночный `path`; composite `2DVector` (`up/down/left/right`, значение `(right - left, up - down)`); composite `1DAxis` (`positive/negative`, значение `positive - negative`). Любой другой `composite` - отказ.

**`resolve(dt)`** выполняется для каждого действия.

1. Сбрасываются флаги кадра, значения, фазы и источник вибрации. Для неактивной карты или заблокированного ввода Quest обнуляются таймеры. Ранее нажатое действие получает `Canceled` и обработка переходит к следующему действию. `src/engine/windowModule/inputManager/inputActions.cpp:L157-L182`
2. Каждая привязка обрабатывается независимо. После processors выбирается наибольшая величина. Для стика это длина вектора, для клавиатурного `2DVector` берётся максимум модулей координат. При равенстве остаётся первая выборка. `src/engine/windowModule/inputManager/inputActions.cpp:L16-L46` `src/engine/windowModule/inputManager/inputControlPath.cpp:L312-L315` `src/engine/windowModule/inputManager/inputActions.cpp:L193-L210`
3. Для `Button` состояние задаёт `anyDown`. Для `Value` достаточно `|value| > 0.1` или `|value2|² > 0.01`. `src/engine/windowModule/inputManager/inputActions.cpp:L254-L262`
4. В порядке `Started`, `Performed`, `Canceled` формируется список фаз. При `Performed` возможен запрос вибрации. После этого `subscribe` получает каждую фазу. При раннем выходе из пункта 1 список доступен через `getPhasesThisFrame`, но цикл вызовов `subscribe` пропускается. `src/engine/windowModule/inputManager/inputActions.cpp:L174-L181` `src/engine/windowModule/inputManager/inputActions.cpp:L264-L285` `src/engine/windowModule/inputManager/inputActions.cpp:L326-L329`

**Interactions** (`binding.interaction`, регистр не важен):

| Interaction | Условие `Performed` | `Started` | `Canceled` |
|---|---|---|---|
| `Press` (по умолчанию) | `pressedThisFrame` контрола | при переходе в нажатое | `releasedThisFrame` контрола |
| `Hold` (`duration` = 0,4 с) | один раз, когда накопленное время пересекает `duration` | в тот же кадр (нажатым действие становится только после `duration`) | если отпустили раньше `duration`; после `duration` - обычное отпускание |
| `Tap` (`maxDuration` = 0,2 с) | при отпускании, если удержание не превысило `maxDuration` | никогда (`isPressed` для tap не взводится) | если удержание превысило `maxDuration` |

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

**Processors** (`type`, регистр не важен, `src/engine/windowModule/inputManager/inputActions.cpp:L46-L90`): `deadzone` (`min`: ниже порога значение и `down` обнуляются; для Vector2 - по длине), `invert` (знак значения, X и/или Y), `scale` (`scale`), `normalize` (только Vector2, длина 1), `clamp` (`min`..`max`).

!!! abstract "Теория"
    Карты, действия, привязки, composite и interactions повторяют модель Unity Input System (пакет `com.unity.inputsystem`, понятия *Action Map*, *Binding*, *Composite*, *Interaction*, *Processor*); отсюда и синтаксис путей `<Keyboard>/space`. Так принято разделять «что игрок хочет» (действие) и «чем он это делает» (привязка), чтобы ребайндинг не затрагивал игровой код.

!!! bug "Подозрение"
    1. В `Tap` после превышения `maxDuration` флаг `canceled` устанавливается на каждом кадре удержания. Проверьте число вызовов `Canceled` при длинном нажатии. `src/engine/windowModule/inputManager/inputActions.cpp:L231-L236` `src/engine/windowModule/inputManager/inputActions.cpp:L261-L285`
    2. Поиск по имени действия глобален. При одинаковом имени в двух картах одна запись перезапишет другую. Используйте `getActionIds(mapName)` и `getActionName(id)`. `src/engine/windowModule/inputManager/inputActions.cpp:L354-L362` `src/engine/windowModule/inputManager/inputActions.cpp:L427-L432` `src/engine/windowModule/inputManager/inputActions.cpp:L456-L458`
    3. `ApplyProcessors` в `inputControlPath.cpp` дублирует цепочку в `SampleResolvedBinding`. Поиск по `src/` находит только определение первого. `src/engine/windowModule/inputManager/inputControlPath.cpp:L33-L79` `src/engine/windowModule/inputManager/inputActions.cpp:L46-L90`

При нескольких `Hold` теперь используется логическое ИЛИ. При смене источника у отдельной привязки её таймер обнуляется. `src/engine/windowModule/inputManager/inputActions.cpp:L197-L200` `src/engine/windowModule/inputManager/inputActions.cpp:L215-L221`

### 4.6 Ребайндинг

Пользовательские переопределения хранятся отдельно от ассета, по ключу `(map, action, bindingIndex)` (`src/engine/windowModule/inputManager/inputActions.h:L280-L294`). Методы:

- `rebindBinding(map, action, index, InputBindingDesc)` кладёт переопределение и пересобирает действия; всегда возвращает `true`, не проверяя ни существование действия, ни разрешимость пути (`src/engine/windowModule/inputManager/inputActions.cpp:L401-L405`);
- `resetBinding`, `clearBindingOverrides` удаляют переопределения (`src/engine/windowModule/inputManager/inputActions.cpp:L407-L416`);
- `getBindingOverrides` отдаёт переопределения как данные (`src/engine/windowModule/inputManager/inputActions.cpp:L131-L137`), а `SaveInputBindingOverrides` в `Core` пишет их JSON в профиль игрока через `PlayerProfileService::profile().writeFile(...)` и блокируется на `.wait()` (`src/engine/coreModule/core/inputActionStorage.cpp:L72-L86`);
- `LoadInputBindingOverrides` сначала читает файл профиля (если он существует), и только потом пытается прочитать тот же путь из VFS, затем зовёт `setBindingOverrides` (`src/engine/coreModule/core/inputActionStorage.cpp:L47-L70`, `src/engine/windowModule/inputManager/inputActions.cpp:L123-L129`). `Core` вызывает его сразу после `LoadInputActions` (`src/engine/coreModule/core/core.cpp:L394-L395`).

Состояние нажатий при перестройке сохраняется по `ActionId`, если имя карты совпало (`src/engine/windowModule/inputManager/inputActions.cpp:L461-L469`). Путь по умолчанию - `input.bindings.json` (`src/engine/coreModule/core/inputActionStorage.h:11`).

### 4.7 InputComponent и InputSystem

`InputComponent` хранит имя карты, флаг активности, колбэк на покадровое событие (`inputEventFun`, по умолчанию пустой) и колбэк на действия `actionCallback(name, phase)` (`src/engine/coreModule/ecs/components/inputComponent.h:17-20`). Сериализуется единственное поле `MapName` с ключом типа `InputComponentType` (`:24-30`).

Карта считается активной в кадре, если её флаг `enabled` в ассете (или `enableMap`) истинен **или** на сцене есть активный `InputComponent` с этим `MapName` (`prepareMaps`, `src/engine/windowModule/inputManager/inputActions.cpp:L139-L155`; список имён карт активных компонентов собирает `App::update`, `src/engine/coreModule/core/app.cpp:L342-L355`, поэтому `InputActions` не зависит от ECS). `InputSystem` (приоритет 20, эксклюзивный batch, `src/engine/coreModule/ecs/systems/inputSystem.cpp:7-15`) для каждого активного компонента вызывает `getEventFunc()(dt)`, затем для всех действий его карты рассылает накопленные за кадр фазы колбэку (`:29-41`).

Скрипты читают результат через Lua (`src/engine/coreModule/scripting/luaGlobalsBinder.cpp:L217-L231`): `Inputs.IsPressed(name)`, `Inputs.WasPressedThisFrame(name)`, `Inputs.WasReleasedThisFrame(name)`, `Inputs.ReadValue(name)` (возвращает `Vector2`, если он ненулевой, иначе число). Аналогичные вызовы есть в `src/engine/coreModule/scripting/ikigaiScriptBinder.cpp:L360-L375`.

## 5. Жизненный цикл ключевых объектов

- **`InputManager`** создаётся в `Core::Core` после окна, подписывается на сигналы, отписывается в деструкторе (`src/engine/windowModule/inputManager/inputManager.cpp:L16-L72`). Состояние кадра заполняется событиями в начале кадра и очищается в `postUpdate`.
- **`InputActions`** создаётся после `HapticSystem`; `LoadInputActions` и `LoadInputBindingOverrides` выполняются в конструкторе `Core`. При любом `rebind*` все `ActionRecord` пересоздаются, а `ActionState` переносится по индексу.
- **`ActionState`** живёт между кадрами: `isPressed` и `holdTimes` сохраняются, `wasPressedThisFrame`, `wasReleasedThisFrame`, `value`, `phases` сбрасываются в начале `resolve` для каждого действия.
- **`InputComponent`** живёт как обычный компонент; `InputSystem` читает его только пока `getActive()`.

## 6. Практические примеры

### 6.1 Реальный конфиг карт

У двух файлов один виртуальный путь. В сборке контента для него предусмотрено исключение, при котором версия игры может заменить версию движка. Перед отладкой посмотрите, какой файл открыл VFS. `assets/engine` задаёт `Player/Jump` с вибрацией. `assets/game` добавляет карту `Downhill` и задаёт `Jump` без паттерна. `assets/engine/Configs/input.input:L1-L53` `assets/game/Configs/input.input:L1-L84` `utils/assets/asset_delivery.py:L146-L161`

В обеих версиях `Move` объединяет WASD и левый стик с мёртвой зоной 0,2. Карта `UI` изначально выключена. Включите её через `enableMap("UI", true)` или активный `InputComponent` с `MapName = "UI"`. `assets/engine/Configs/input.input:L16-L51` `src/engine/windowModule/inputManager/inputActions.cpp:L139-L155`

### 6.2 Файл переопределений (схема по serde)

Реального файла `input.bindings.json` в рабочей копии нет (он создаётся в профиле игрока); ниже схема, собранная из полей `InputBindingOverrideEntry` (`src/engine/windowModule/inputManager/inputActions.h:L180-L194`):

```json
{ "overrides": [
  { "map": "Player", "action": "Jump", "bindingIndex": 0,
    "binding": { "path": "<Keyboard>/e", "interaction": "Press" } }
] }
```

Переопределение заменяет привязку целиком, а не поле; значения по умолчанию подставляет serde (`interaction = "Press"`, `duration = 0.4`, `maxDuration = 0.2`).

### 6.3 Чтение действий из Lua

`src/engine/coreModule/scripting/luaGlobalsBinder.cpp:L217-L222`

```cpp
	p_luaState["Inputs"]["IsPressed"]
		= [](const std::string& action) { return IKIGAI::RESOURCES::ServiceManager::Get<InputActions>().isPressed(action); };
	p_luaState["Inputs"]["WasPressedThisFrame"]
		= [](const std::string& action) { return IKIGAI::RESOURCES::ServiceManager::Get<InputActions>().wasPressedThisFrame(action); };
	p_luaState["Inputs"]["WasReleasedThisFrame"]
		= [](const std::string& action) { return IKIGAI::RESOURCES::ServiceManager::Get<InputActions>().wasReleasedThisFrame(action); };
```

В кадровом обработчике `Inputs.WasPressedThisFrame("Jump")` проверяет фронт. Для удержания используйте `Inputs.IsPressed("Jump")`. Для кнопки с `Press` первый вызов возвращает true в кадре нажатия, второй остаётся истинным до отпускания. `src/engine/windowModule/inputManager/inputActions.cpp:L247-L268` `src/engine/windowModule/inputManager/inputActions.cpp:L331-L345`

### 6.4 Вибрация при прыжке

В конфигурации движка нажмите пробел и затем южную кнопку выбранного геймпада. В обоих случаях ожидается `Performed`. Только у кнопки геймпада есть `HapticTarget`, поэтому именно она запускает `jump.haptic` силой 0,35 на 45 мс. На Quest кнопка A объединённого геймпада указывает на правый контроллер. `assets/engine/Configs/input.input:L7-L15` `assets/engine/Configs/haptics/jump.haptic:L1-L5` `src/engine/windowModule/inputManager/inputControlPath.cpp:L238-L275` `src/engine/windowModule/inputManager/inputActions.cpp:L264-L275`

Для собственного действия вместо пути к паттерну можно задать `"hapticStrength": 0.5, "hapticDurationMs": 60`. Ненулевая сила вместе с путём вызывает ошибку конфигурации. Длительность от 1 до 60000 мс, сила от 0 до 1. `src/engine/windowModule/inputManager/inputActions.h:L114-L126` `src/engine/windowModule/inputManager/inputActions.cpp:L97-L110`

### 6.5 Отклик телефона

Для Android и iOS в обработчике игрового события на главном потоке можно запросить отклик через сервис. Подключите `resourceModule/serviceManager.h` и `windowModule/haptics/hapticSystem.h`. `src/engine/coreModule/core/core.cpp:L492-L494` `src/engine/windowModule/haptics/hapticSystem.cpp:L156-L171`

```cpp
using namespace IKIGAI::HAPTICS;
auto& haptics = IKIGAI::RESOURCES::ServiceManager::Get<HapticSystem>();
const auto result = haptics.playPhone(HapticEffect::Success);
```

Проверьте `result` и `haptics.capabilities({HapticDevice::Phone}).rumble`. Для встроенного в GUI отклика достаточно касания, которое активирует виджет. `GuiInputSystem` выбирает `LightImpact` и исключает лучи контроллеров и клавиатуру. `src/engine/guiModule/guiInputSystem.cpp:L475-L480` `src/engine/windowModule/haptics/hapticSystem.cpp:L183-L195` `src/engine/windowModule/haptics/haptics.h:L5-L10`

Android работает через SDL, JNI и `MainActivity`. В шаблоне есть разрешение `VIBRATE`. С API 31 используется `VibratorManager`, с API 26 доступен `VibrationEffect`. На устройстве без управления амплитудой ненулевые шаги используют стандартную силу. `src/engine/windowModule/haptics/phoneHapticsAndroid.cpp:L10-L46` `platform/android/templates/MainActivity.java.in:L24-L65` `platform/android/templates/AndroidManifest.xml.in:L13`

На iOS паттерны идут в Core Haptics, а готовые эффекты в UIKit. Требуются поддержка оборудования и главный поток. Шаг паттерна длиннее 30 с отклоняется. `src/engine/windowModule/haptics/phoneHapticsIos.mm:L18-L44` `src/engine/windowModule/haptics/phoneHapticsIos.mm:L83-L119`

## 7. Конфигурация

| Что | Где | Значение |
|---|---|---|
| Файл карт | `DefaultInputResourcePath` | `/Configs/input.input` (`src/engine/coreModule/core/inputActionStorage.h:10`) |
| Расширение | `InputResourceExtension` | `.input` (`src/engine/windowModule/inputManager/inputActions.h:L20`) |
| Файл переопределений | `DefaultBindingOverridesPath` | `input.bindings.json`, в профиле игрока (`src/engine/coreModule/core/inputActionStorage.h:11`, `src/engine/coreModule/core/inputActionStorage.cpp:L47-L86`) |
| Настройки окна | `/Configs/window.json` | ключи `IsFullscreen`, `IsCursorVisible`, `IsCursorLock`, `DepthBits`, `StencilBits`, `AntialiasingLevel`, `MajorVersion`, `MinorVersion`, `Title`, `RefreshRate`, `Size` (`src/engine/windowModule/window/window.h:L47-L61`) |
| Жесты | `SwipeRecognizer::configure`, `VirtualStick::configure` | минимальная дистанция 48, максимальное время 0,35 с (`src/engine/windowModule/inputManager/inputGestures.h:39-40`); радиус 120, мёртвая зона 0,15 (`:79-81`) |

Ключи JSON карт: `maps[].name/enabled/actions[]`, `actions[].name/type/valueType/hapticPattern/hapticStrength/hapticDurationMs/bindings[]`, `bindings[].path/composite/up/down/left/right/positive/negative/interaction/duration/maxDuration/processors[]`, `processors[].type/min/max/scale/invertX/invertY` (`src/engine/windowModule/inputManager/inputActions.h:L29-L178`).

## 8. Ограничения и типичные ошибки

- **Мёртвые привязки без диагностики.** Неподдерживаемая клавиша или `composite` не даёт ни предупреждения, ни записи в лог (`src/engine/windowModule/inputManager/inputActions.cpp:380-387`). Если действие «не срабатывает», проверьте имя контрола по таблице раздела 4.5.
- **Выбранный геймпад.** После отключения устройства с явно указанным ID вызовите `selectGamepad(std::nullopt)` для возврата к выбору по умолчанию. `src/engine/windowModule/inputManager/inputManager.h:L311-L316` `src/engine/windowModule/inputManager/inputManager.cpp:L441-L456`
- **Имена действий глобальны:** поиск по строке не учитывает карту.
- **Fixed-update читает прошлый кадр,** а время `hold` зависит от time scale.
- **`InputActions::subscribe` и `InputComponent::setActionCallback` не имеют вызовов** в `src/` и `testModule/` (поиск по именам); колбэки доступны для скриптов или внешнего кода, но движок сам их не регистрирует.
- **Захват ввода UI.** В режиме игрового viewport при захвате клавиатуры редактором `App` пропускает сбор карт из компонентов. Карты с `assetEnabled` остаются активны. Для прямого чтения проверьте `getUiCapture()` и `hasWindowFocus()`. `src/engine/coreModule/core/app.cpp:L342-L355` `src/engine/windowModule/inputManager/inputActions.cpp:L146-L155` `src/engine/windowModule/inputManager/inputManager.cpp:L112-L118`
- **Quest.** При открытом меню блокируются все действия. Для отдельного указателя GUI может забрать триггер или стик. `src/engine/guiModule/guiInputSystem.cpp:L394-L440` `src/engine/windowModule/window/window.h:L279-L288` `src/engine/windowModule/inputManager/inputActions.cpp:L169-L181` `src/engine/windowModule/inputManager/inputControlPath.cpp:L286-L294`
- **Повтор клавиши.** В ветке SDL `KEY_DOWN` передаётся без проверки `repeat`. Повтор может снова поднять `wasPressedThisFrame`. `src/engine/windowModule/window/window.cpp:L383-L396` `src/engine/windowModule/inputManager/inputManager.cpp:L323-L333`
- **Вибрация отсутствует.** Проверьте путь к конфигурации, наличие источника в `hapticSource(id)`, возможности устройства и фокус. `setStrength(0)` останавливает эффекты. `src/engine/windowModule/inputManager/inputActions.cpp:L289-L292` `src/engine/windowModule/haptics/hapticSystem.cpp:L30-L55`

!!! warning "Не подтверждено"
    Поведение физических устройств, редакторского захвата и мобильной вибрации проверено по коду. Наблюдения на оборудовании отсутствуют.

## 9. Связанные уроки курса

- [Кадр OpenXR](../../course/c7-gameplay/xr-frame.md) — синхронизация поз, контроллеров и изображений для двух глаз.

- [Input Actions: карты, привязки, interactions](../../course/c7-gameplay/input-actions.md) - теория разделения действия и привязки, hold/tap как конечные автоматы.
- [Игровой цикл](../../course/c1-architecture/game-loop.md) - почему ввод разрешается один раз за кадр и какие задержки это вносит в fixed-update.
- Страницы движка: [жизненный цикл приложения](app-lifecycle.md), [ECS](ecs.md), [объекты и компоненты](objects-components.md).
