---
type: entity
title: Окно, InputManager и InputActions
summary: От событий SDL и Quest до действий, фаз, профиля игрока и обратной связи
tags: [core, open-question, suspected-defect]
created: 2026-11-08
updated: 2026-12-26
sources: [raw/research/01-core-ecs-lifecycle.md]
verified_at: ebeca4c9
---

# Окно, InputManager и InputActions

Связанные страницы [[app-lifecycle]], [[ecs-world]], [[scene-manager]], [[openxr]], [[haptics]]. Справочник в `handbook/engine/core/input.md`.

## Факты

### События и состояние

- `Window::pollEvent` передаёт событие SDL в `sdlEvent` и затем в специализированные сигналы. `Core` подключает ImGui при `USE_SDL`, без `OCULUS`, с редактором или `USE_CHEATS`. `src/engine/windowModule/window/window.cpp:L370-L408` `src/engine/coreModule/core/core.cpp:L553-L561`
- Мышь и пальцы фильтруются по источнику, чтобы синтетические события SDL не дублировали физические. Координаты пальца умножаются на размер окна. `src/engine/windowModule/window/window.cpp:L409-L463`
- У каждого геймпада отдельная история осей `mAxes[id]`. При отключении она удаляется. Опрос выполняется внутри цикла событий. `src/engine/windowModule/window/window.cpp:L479-L485` `src/engine/windowModule/window/window.cpp:L523-L561`
- `InputManager` подписывается на сигналы окна и снимает подписки в деструкторе. `EKey` и `EMouseButton` объявлены через `IKIGAI_ENUM_NS`. `src/engine/windowModule/inputManager/inputManager.cpp:L16-L72` `src/engine/windowModule/inputManager/inputManager.h:L15-L62` `src/engine/windowModule/inputManager/inputManager.h:L267-L279`
- `endFrame` очищает фронты, дельты мыши и колеса, указатели и текст. Состояния клавиш и кнопок мыши сохраняются. `src/engine/windowModule/inputManager/inputManager.h:L438-L456` `src/engine/windowModule/inputManager/inputManager.cpp:L304-L321`
- `UiCapture` хранит флаги клавиатуры и мыши. Провайдер подключается в редакторе. `src/engine/windowModule/inputManager/inputManager.h:L317-L322` `src/engine/windowModule/inputManager/inputManager.cpp:L112-L118` `src/engine/editorModule/editorRender.cpp:L1278-L1284`
- `pushPointerEvent` проверяет владельца `DragCapture`, затем передаёт событие распознавателю свайпов и виртуальному стику. `src/engine/windowModule/inputManager/inputManager.cpp:L143-L151` `src/engine/windowModule/inputManager/inputGestures.cpp:L16-L62` `src/engine/windowModule/inputManager/inputGestures.cpp:L75-L118`

### Действия

- `Core` создаёт три сервиса, подключает события вибрации и загружает конфигурацию. `src/engine/coreModule/core/core.cpp:L387-L395` `src/engine/coreModule/core/core.cpp:L492-L494`
- `InputConfig` → `InputMapDesc` → `InputActionDesc` → `InputBindingDesc` → `InputProcessorDesc`. Путь карт `/Configs/input.input`. Каждый уникальный `.haptic` загружается до `setConfig`. `src/engine/windowModule/inputManager/inputActions.h:L29-L178` `src/engine/coreModule/core/inputActionStorage.h:L10-L15` `src/engine/coreModule/core/inputActionStorage.cpp:L16-L44`
- Файл `assets/engine/Configs/input.input` задаёт `Player/Jump` с паттерном. Вариант игры задаёт `Jump` без него и добавляет `Downhill`. При индексации контента допустима замена этого пути версией игры. `assets/engine/Configs/input.input:L7-L15` `assets/game/Configs/input.input:L7-L14` `assets/game/Configs/input.input:L53-L96` `utils/assets/asset_delivery.py:L146-L161`
- `ResolveBinding` разбирает одиночный путь, `2DVector` и `1DAxis`. `SampleResolvedPath` выбирает геймпад через `selectedGamepad`. Явный ID имеет приоритет, без него используется первый геймпад. `src/engine/windowModule/inputManager/inputControlPath.cpp:L81-L227` `src/engine/windowModule/inputManager/inputControlPath.cpp:L229-L323` `src/engine/windowModule/inputManager/inputManager.h:L311-L316`
- `resolve` очищает фазы, значения и источник. Затем обрабатывает привязки и их processors. Для `Hold` и `Tap` хранятся таймеры на привязку, при смене источника отсчёт сбрасывается. `src/engine/windowModule/inputManager/inputActions.cpp:L16-L90` `src/engine/windowModule/inputManager/inputActions.cpp:L157-L200` `src/engine/windowModule/inputManager/inputActions.cpp:L215-L251`
- Для `Button` уровень определяется через `anyDown`, для `Value` через пороги значения. `Performed` может запросить вибрацию. Обычная обработка завершает кадр рассылкой фаз подписчикам. `src/engine/windowModule/inputManager/inputActions.cpp:L254-L285`
- При блокировке карты `Canceled` записывается для ранее нажатого действия, затем ранний выход пропускает цикл `subscribe`. `InputSystem` читает список фаз отдельно. `src/engine/windowModule/inputManager/inputActions.cpp:L169-L181` `src/engine/coreModule/ecs/systems/inputSystem.cpp:L29-L41`
- При переназначении ключ состоит из карты, действия и индекса привязки. `input.bindings.json` читается из профиля с резервным чтением из VFS. `SaveInputBindingOverrides` ожидает завершения записи. `src/engine/windowModule/inputManager/inputActions.h:L280-L294` `src/engine/windowModule/inputManager/inputActions.cpp:L400-L417` `src/engine/coreModule/core/inputActionStorage.cpp:L47-L86`

### Порядок кадра

- `App` опрашивает главное окно, обновляет вибрацию по немасштабированному времени, вызывает `preUpdate`. `src/engine/coreModule/core/app.cpp:L180-L219` `src/engine/coreModule/core/app.cpp:L231-L235`
- Внешний `game.update` и фиксированные шаги идут раньше `beginInputFrame`, `prepareMaps`, `resolve`. Кадровая симуляция идёт после них. В конце кадра очищается сырой ввод. `src/engine/coreModule/core/app.cpp:L306-L365` `src/engine/coreModule/core/app.cpp:L505-L507`
- Карта активна при `assetEnabled` или при наличии её имени в списке активных компонентов. Захват клавиатуры в режиме viewport исключает сбор имён. На Quest GUI резервирует контролы перед `resolve`. `src/engine/windowModule/inputManager/inputActions.cpp:L139-L155` `src/engine/coreModule/core/app.cpp:L342-L355`
- `InputSystem` работает в `Update` с приоритетом 20 и эксклюзивным batch. Активный компонент получает `inputEventFun(dt)` и, при наличии подписки, `actionCallback(name, phase)`. `src/engine/coreModule/ecs/systems/inputSystem.cpp:L7-L41` `src/engine/coreModule/ecs/components/inputComponent.h:L17-L43`
- Lua и IkigaiScript предоставляют `Inputs.IsPressed`, `WasPressedThisFrame`, `WasReleasedThisFrame`, `ReadValue`. Отдельный API `InputIsHeld` и `InputWasPressed` проверяет фокус и захват ввода. `src/engine/coreModule/scripting/luaGlobalsBinder.cpp:L217-L231` `src/engine/coreModule/scripting/ikigaiScriptBinder.cpp:L360-L375` `src/engine/coreModule/scripting/scriptApiInput.cpp:L21-L55` `src/engine/coreModule/scripting/scriptApiInput.cpp:L74-L79`

## История изменений

После `3d53a5a6` появились выбор геймпада, источник вибрации и загрузка паттернов. Прежнее наблюдение об общем состоянии осей SDL устарело. В `Hold` результат теперь накапливается через `||`, поэтому последняя привязка не затирает предыдущую. `src/engine/windowModule/inputManager/inputManager.h:L311-L316` `src/engine/windowModule/inputManager/inputActions.cpp:L197-L221` `src/engine/windowModule/window/window.cpp:L523-L525` `src/engine/coreModule/core/inputActionStorage.cpp:L16-L44`

## Открытые вопросы

- `getTriggerValue` читает противоположный триггер. Действия берут значения прямо из `Gamepad::getData` без перестановки. `src/engine/windowModule/inputManager/inputManager.cpp:L267-L280` `src/engine/windowModule/inputManager/inputManager.cpp:L424-L439` `src/engine/windowModule/inputManager/inputControlPath.cpp:L304-L311`
- `KEY_APOSTROPHE` и `KEY_BACKSLASH` имеют одинаковый код 49. `src/engine/windowModule/inputManager/inputManager.h:L18` `src/engine/windowModule/inputManager/inputManager.h:L62` `src/engine/windowModule/inputManager/inputManager.h:L146` `src/engine/windowModule/inputManager/inputManager.h:L190`
- `Tap` может выдавать `Canceled` на каждом кадре сверх порога. `src/engine/windowModule/inputManager/inputActions.cpp:L231-L236` `src/engine/windowModule/inputManager/inputActions.cpp:L261-L285`
- Список свайпов очищается в `beginInputFrame` после опроса окна. Проверьте доступность жеста в `Update`. `src/engine/coreModule/core/app.cpp:L186-L219` `src/engine/coreModule/core/app.cpp:L337-L340` `src/engine/windowModule/inputManager/inputManager.cpp:L138-L151` `src/engine/windowModule/inputManager/inputGestures.cpp:L12-L14`
- `ActionId` зависит от порядка обхода карт. Поиск по строке учитывает только имя действия. Неразрешённые привязки пропускаются. `src/engine/windowModule/inputManager/inputActions.cpp:L425-L432` `src/engine/windowModule/inputManager/inputActions.cpp:L447-L458`
- `ApplyProcessors` дублирует обработку из `SampleResolvedBinding`. Поиск по `src/` находит только определение. `src/engine/windowModule/inputManager/inputControlPath.cpp:L33-L79` `src/engine/windowModule/inputManager/inputActions.cpp:L46-L90`

