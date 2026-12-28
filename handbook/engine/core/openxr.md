---
title: OpenXR на Meta Quest
description: Сессия XR, стереорендеринг Vulkan и GLES, контроллеры Touch, руки, меню и passthrough
verified_at: ebeca4c9
---

# OpenXR на Meta Quest

## 1. Назначение и границы

На Quest `Window` связывает Android, OpenXR и рендерер. Среда OpenXR сообщает время показа и выдаёт изображения для глаз. Движок обновляет сцену и записывает команды рисования в эти изображения. Ввод контроллеров проходит через `OxrInput`, а отслеживание рук и дополнительные возможности шлема обслуживает `QuestFeatures`. `src/engine/windowModule/window/window.cpp:L790-L876` `src/engine/windowModule/window/window.cpp:L994-L1021` `src/engine/windowModule/window/window.cpp:L1048-L1095`

## 2. Место в архитектуре

```mermaid
flowchart TD
    android["Android Activity"] --> win["Window"]
    win --> session["OpenXR session"]
    session --> time["predictedDisplayTime"]
    time --> oxr["OxrInput"]
    time --> hands["QuestFeatures"]
    time --> views["xrLocateViews"]
    oxr --> pads["InputManager"]
    pads --> actions["InputActions"]
    hands --> gui["GuiInputSystem"]
    oxr --> gui
    views --> render["GameRenderer"]
    render --> compositor["xrEndFrame"]
```

`App::runMainLoop` вызывает `pollEvent`, `preUpdate`, `update` и `postUpdate`. Ветка Quest синхронизирует позы перед обновлением ECS и рисует через `Window::update`. `src/engine/coreModule/core/app.cpp:L186-L235` `src/engine/coreModule/core/app.cpp:L337-L365` `src/engine/coreModule/core/app.cpp:L440-L464` `src/engine/windowModule/window/window.cpp:L994-L1021`

## 3. Основные типы

| Тип | Что хранит или делает | Код |
|---|---|---|
| `Window` | Сессия, пространства, время показа, поверхности глаз | `src/engine/windowModule/window/window.cpp:L839-L876` |
| `OxrInput` | Набор действий `gameplay`, пути рук, вибрация и позы контроллеров | `src/engine/windowModule/window/oxrInput.cpp:L24-L76` |
| `QuestFeatures` | Поддержка расширений, трекеры рук, passthrough и фиксированная фовеация | `src/engine/windowModule/window/questFeatures.cpp:L19-L68` `src/engine/windowModule/window/questFeatures.cpp:L71-L112` |
| `GuiInputSystem` | Попадание луча в панель, модальное меню, резервирование контролов | `src/engine/guiModule/guiInputSystem.cpp:L394-L440` |
| `DriverVk` | Привязка устройства и очереди, framebuffer для полученного изображения | `src/engine/renderModule/backends/vk/driverVk.cpp:L933-L940` `src/engine/renderModule/backends/vk/questPresentationVk.cpp:L25-L49` |
| `GameRenderer` | Вид и проекция каждого глаза, вторая матрица для multiview | `src/engine/renderModule/gameRenderer.cpp:L2510-L2581` |

## 4. Потоки данных и последовательности вызовов

### 4.1 Создание сессии

На Quest для каждого APK выбирается один графический API. При GLES окно создаёт EGL-контекст и сразу инициализирует сессию. При Vulkan оно ждёт привязки `XrGraphicsBindingVulkan2KHR` от драйвера. `cmake/EngineOptions.cmake:L80-L84` `src/engine/windowModule/window/window.cpp:L813-L839` `platform/quest/oxr/questVulkan.cpp:L81-L90` `src/engine/renderModule/backends/vk/driverVk.cpp:L933-L940`

Vulkan использует `XR_KHR_vulkan_enable2`. Драйвер запрашивает ограничения версии, создаёт экземпляр и устройство через OpenXR и получает физический GPU от среды XR. Нужны Vulkan 1.3, dynamic rendering и synchronization2. `platform/quest/oxr/util_oxr.cpp:L74-L83` `platform/quest/oxr/questVulkan.cpp:L23-L78` `src/engine/renderModule/backends/vk/driverVk.cpp:L458-L465` `src/engine/renderModule/backends/vk/driverVk.cpp:L522-L525` `src/engine/renderModule/backends/vk/driverVk.cpp:L620-L624`

При создании сессии требуется пространство `LOCAL`. `VIEW` используется для размещения меню относительно головы. `STAGE` запрашивается отдельно. В текущем `renderSceneOculus` параметр `stagePose` не используется. `src/engine/windowModule/window/window.cpp:L839-L850` `src/engine/windowModule/window/window.cpp:L916-L931` `src/engine/windowModule/window/window.cpp:L1116-L1120` `src/engine/renderModule/gameRenderer.cpp:L2479-L2481`

### 4.2 Кадр и вывод

1. `READY` запускает сессию с `PRIMARY_STEREO`, `STOPPING` завершает её. `EXITING` и `LOSS_PENDING` ведут к выходу. При потере сессии окно сообщает о необходимости перезапуска. `platform/quest/oxr/util_oxr.cpp:L778-L839` `src/engine/windowModule/window/window.cpp:L994-L1003`
2. `xrWaitFrame` и `xrBeginFrame` дают движку прогноз времени показа. Для поз рук и контроллеров используется это время при наличии фокуса и разрешённой отрисовки. `platform/quest/oxr/util_oxr.cpp:L534-L549` `src/engine/windowModule/window/window.cpp:L994-L1021`
3. `xrLocateViews` проверяет валидность позиции и ориентации. При отсутствии валидных поз или неверном числе видов движок пропускает проекцию. `platform/quest/oxr/util_oxr.cpp:L264-L285` `src/engine/windowModule/window/window.cpp:L1097-L1112`
4. Для каждой поверхности окно получает индекс изображения и ждёт готовности. Затем запускает рендер и общий `submit`, освобождает полученные изображения и передаёт слои в `xrEndFrame`. `platform/quest/oxr/util_oxr.cpp:L411-L426` `src/engine/windowModule/window/window.cpp:L1122-L1170` `platform/quest/oxr/util_oxr.cpp:L553-L561`
5. Когда `shouldRender` ложен, начатый кадр завершается с пустым списком слоёв. Если активный кадр рендера сохранился, `App` всё равно отправляет накопленные команды загрузки ресурсов. `src/engine/windowModule/window/window.cpp:L1048-L1068` `src/engine/coreModule/core/app.cpp:L440-L463`

### 4.3 От Touch до игрового действия

`Window::pollEvent` получает события Android через `ALooper`, а `Window::preUpdate` синхронизирует действия OpenXR. Оба пути могут порождать сигналы геймпада. `src/engine/windowModule/window/window.cpp:L726-L745` `src/engine/windowModule/window/window.cpp:L806-L811` `src/engine/windowModule/window/window.cpp:L941-L966` `src/engine/windowModule/window/window.cpp:L1012-L1021` `src/engine/windowModule/window/oxrInput.cpp:L119-L210` `src/engine/windowModule/window/oxrInput.cpp:L270-L297`

`OxrInput` объявляет три логических устройства. Геймпад 0 объединяет Touch, 1 соответствует левой руке, 2 правой. События кнопки A одновременно идут в 0 и 2. По умолчанию `InputActions` читает первый геймпад. `src/engine/windowModule/window/oxrInput.cpp:L109-L117` `src/engine/windowModule/window/oxrInput.cpp:L309-L324` `src/engine/windowModule/inputManager/inputManager.h:L311-L316` `src/engine/windowModule/inputManager/inputManager.cpp:L300-L302`

| Контрол | Устройство 0 | Устройство руки |
|---|---|---|
| A, B | `btn_a`, `btn_b` | 2, те же кнопки |
| X, Y, Menu | `btn_x`, `btn_y`, `btn_start` | 1, те же кнопки |
| Правый хват | `btn_rb` | 2, `btn_lb` |
| Правый триггер и стик | `rightTrigger`, `rightStick` | 2, `leftTrigger`, `leftStick` |

Имена в таблице относятся к сигналам `Gamepad` и путям `<Gamepad>/…`. Для правой руки на отдельном устройстве используются левые оси. Нажатие хвата определяется порогом 0,7. `src/engine/windowModule/window/oxrInput.cpp:L15-L22` `src/engine/windowModule/window/oxrInput.cpp:L309-L366` `src/engine/windowModule/inputManager/inputControlPath.cpp:L128-L205`

### 4.4 Луч, руки и меню

`Window::guiAim(right)` отдаёт приоритет валидному лучу контроллера. Для него требуется активное действие позы, активный триггер и отслеживаемые позиция и ориентация. Если луч недоступен, используется оптическая рука. Направление получается поворотом локальной оси −Z, щипок даёт значение триггера 1. `src/engine/windowModule/window/oxrInput.cpp:L257-L268` `src/engine/windowModule/window/window.cpp:L1023-L1046`

Для рук проверяются `XR_EXT_hand_tracking` и `XR_FB_hand_tracking_aim`. Жест системного меню обрабатывается отдельно. При системном жесте или невалидном наведении луч для виджета отбрасывается. `src/engine/windowModule/window/questFeatures.cpp:L46-L61` `src/engine/windowModule/window/questFeatures.cpp:L89-L112` `src/engine/windowModule/window/questFeatures.cpp:L114-L143`

Перед `InputActions::resolve` система GUI проверяет попадания. Луч над панелью забирает триггер, при перетаскивании захват продолжается до отпускания. Наведение контроллера на прокручиваемую область резервирует стик. Модальное меню блокирует все действия и ещё один кадр после закрытия. `src/engine/coreModule/core/app.cpp:L351-L355` `src/engine/guiModule/guiInputSystem.cpp:L394-L440` `src/engine/windowModule/window/window.h:L279-L288` `src/engine/windowModule/inputManager/inputControlPath.cpp:L286-L294` `src/engine/windowModule/inputManager/inputActions.cpp:L169-L181`

## 5. Жизненный цикл ключевых объектов

Изображение принадлежит среде OpenXR. В Vulkan запись команд чередуется по собственным слотам кадров, а framebuffer кэшируется по `target.image`. При MSAA изображение OpenXR служит целью resolve. Совместимые буферы глубины и мультисэмплинга могут переиспользоваться. `src/engine/renderModule/backends/vk/questPresentationVk.cpp:L8-L18` `src/engine/renderModule/backends/vk/questPresentationVk.cpp:L25-L81`

При уходе приложения в фон или потере фокуса окно посылает `inputSuspendedEvent`. `HapticSystem` останавливает эффекты. При уничтожении окна освобождаются ресурсы XR. `src/engine/windowModule/window/window.cpp:L756-L765` `src/engine/windowModule/window/window.cpp:L994-L1007` `src/engine/windowModule/haptics/hapticSystem.cpp:L15-L28` `src/engine/windowModule/window/window.cpp:L878-L914`

## 6. Практические примеры

### 6.1 Сборка и проверка стерео

Из корня проекта с подготовленным Android SDK, NDK и JDK выполните команду для отладочной сборки Quest. Для GLES замените `-g vulkan` на `-g opengl`. `run_vs.py:L452-L484` `cmake/EngineOptions.cmake:L80-L84`

```powershell
.\run.cmd run_vs.py -p quest -g vulkan -t Debug -D USE_NETWORK=OFF -o out/quest-vulkan --build
```

При запуске APK на устройстве проследите последовательность сообщений.

```powershell
adb logcat | Select-String 'SessionState|OpenXR|FFR|Swapchain for view'
```

В базовой конфигурации ожидается `OpenXR first projection submitted: 2 views, 2 swapchains`. При успешном multiview ожидаются два вида и одна цепочка. Сверьте фактические `layers`, `MSAA` и `FFR` в сообщении Vulkan. `platform/quest/oxr/util_oxr.cpp:L778-L819` `src/engine/windowModule/window/window.cpp:L1086-L1091` `src/engine/renderModule/backends/vk/questPresentationVk.cpp:L33-L46` `platform/quest/oxr/util_oxr.cpp:L475-L492`

### 6.2 Экранное меню в XR

У корневого экранного холста с интерактивными дочерними элементами задайте `XrMenuSize`. Ниже фрагмент дескриптора `VectorCanvasComponent`. Обе стороны должны быть положительными и не превышать 16384. `src/engine/guiModule/guiInputSystem.cpp:L401-L414` `src/engine/coreModule/gui/components/vectorComponents.h:L425-L434` `src/engine/coreModule/gui/components/vectorComponents.cpp:L173-L177`

```json
{
  "VectorCanvasComponentType": "class IKIGAI::ECS::VectorCanvasComponent",
  "WorldSpace": false,
  "XrMenuSize": { "X": 960, "Y": 600 },
  "DepthTest": false
}
```

Нажмите **Menu** на левом контроллере. При доступной позе головы панель появится в 1,4 м перед ней. Наведите луч на виджет и нажмите триггер. Кнопка **B** закрывает панель. Для оптического ввода используйте жест меню и щипок. `src/engine/windowModule/window/window.cpp:L916-L931` `src/engine/guiModule/guiInputSystem.cpp:L394-L440` `src/engine/windowModule/window/oxrInput.cpp:L325-L328` `src/engine/windowModule/window/questFeatures.cpp:L133-L142`

### 6.3 Passthrough

В коде Quest вызовите `window.setPassthrough(true)` и проверьте результат. Успешный вызов сохраняет запрос. После следующего `preUpdate` проверьте `window.passthroughActive()`. Активный слой добавляется перед проекцией, у которой включается смешивание по альфа-каналу. `src/engine/windowModule/window/window.cpp:L933-L939` `src/engine/windowModule/window/window.h:L289-L296` `src/engine/windowModule/window/window.cpp:L1008-L1011` `src/engine/windowModule/window/window.cpp:L1070-L1079`

## 7. Конфигурация

Поля задаются в `/Configs/render.json` при запуске. Для теста сохраните существующие `backend` и `pipeline`. Стартовый шейдер поддерживает выбор матриц по `gl_ViewIndex`. `src/engine/coreModule/core/core.cpp:L243-L251` `assets/engine/Configs/render.json:L1-L4` `assets/engine/shaders/render/portable/startup.vert.glsl:L23-L30`

```json
{
  "backend": "VULKAN",
  "pipeline": "/renderPipeline/startup.json",
  "xrMultiview": true,
  "xrSamples": 2,
  "foveation": "Off",
  "passthrough": false
}
```

| Поле | Значения и ограничения |
|---|---|
| `xrMultiview` | Только Vulkan, по умолчанию `false`. Нужны поддержка GPU, два вида одинакового размера и шейдер для обоих глаз. `src/engine/renderModule/backends/vk/driverVk.cpp:L780-L790` `platform/quest/oxr/util_oxr.cpp:L475-L492` |
| `xrSamples` | Только Vulkan, 1, 2 или 4. По умолчанию 1. Драйвер выбирает поддерживаемое цветом и глубиной число выборок до заданного предела. `src/engine/renderModule/backends/vk/driverVk.cpp:L776-L779` `src/engine/renderModule/backends/vk/questPresentationVk.cpp:L33-L46` |
| `foveation` | `Off`, `Low`, `Medium`, `High`. Именованный профиль переопределяет верхний уровень. Для Vulkan нужны расширения OpenXR и карты плотности фрагментов. `src/engine/coreModule/core/core.cpp:L275-L285` `src/engine/coreModule/core/core.cpp:L359-L375` `src/engine/windowModule/window/questFeatures.cpp:L31-L45` `src/engine/renderModule/backends/vk/driverVk.cpp:L792-L803` |
| `passthrough` | По умолчанию выключен. Нужны расширение и поддержка системы. `src/engine/windowModule/window/questFeatures.cpp:L71-L86` |

Описание полей и значений по умолчанию находится в `RenderSettings`. `src/engine/renderModule/backends/interface/driverInterface.h:L72-L82` `src/engine/renderModule/backends/interface/driverInterface.h:L97-L129`

## 8. Ограничения и типичные ошибки

- **Нет проекции.** Проверьте `SessionState`, затем `shouldRender` и валидность поз. Сообщение `OpenXR skipping projection: no valid stereo poses yet` печатается один раз. `src/engine/windowModule/window/window.cpp:L1097-L1112`
- **Неверная глубина в одном глазу.** Отключите multiview и сравните изображение. Проверьте выбор второй матрицы в вершинном шейдере. `src/engine/renderModule/gameRenderer.cpp:L2567-L2578` `assets/engine/shaders/render/portable/startup.vert.glsl:L23-L30`
- **FFR не включилась.** При ошибке создания или настройки фовеированных поверхностей движок пробует обычные. При недоступности массива он переходит к отдельным глазам. `src/engine/windowModule/window/window.cpp:L851-L874`
- **Нет события `Jump`.** Проверьте `window.blocksActions()`, выбранный геймпад и активную карту. Для вибрации укажите цель `LeftHand`, `RightHand` или `BothHands`. Ветка Quest отвергает `Phone`, `Gamepad` и отдельные моторы курков. `src/engine/windowModule/inputManager/inputActions.cpp:L169-L181` `src/engine/windowModule/inputManager/inputManager.h:L311-L316` `src/engine/windowModule/window/oxrInput.cpp:L86-L107`
- **За панелью чёрный фон.** Сверьте `passthroughActive()`, очистку цвета с альфой 0 и сохранение альфа-канала на пути до изображения глаза. `src/engine/renderModule/gameRenderer.cpp:L2533-L2549` `src/engine/windowModule/window/window.cpp:L1070-L1079`

!!! warning "Не подтверждено"
    Примеры и ожидаемые результаты сверены по коду. Запуск на шлеме и измерения времени кадра не проводились.

## 9. Связанные уроки курса

- [C7.6 Кадр OpenXR](../../course/c7-gameplay/xr-frame.md)
- [C7.2 Карты действий](../../course/c7-gameplay/input-actions.md)
- [Ввод и вибрация](input.md)
