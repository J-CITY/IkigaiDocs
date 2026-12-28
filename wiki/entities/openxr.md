---
type: entity
title: OpenXR на Meta Quest
summary: Сессия, синхронизация ввода и стереопроекции, Vulkan и GLES, расширения Quest
tags: [core]
created: 2026-12-26
updated: 2026-12-26
sources: []
verified_at: ebeca4c9
---

# OpenXR на Meta Quest

Связанные страницы [[input-actions]], [[haptics]], [[app-lifecycle]]. Практическое описание в `handbook/engine/core/openxr.md`.

## Факты

### Инициализация

- `Window::init` загружает OpenXR, создаёт экземпляр и получает систему. GLES создаёт EGL-контекст и сразу запускает `initializeSession`. Для Vulkan этот вызов отложен до `bindVulkan`. `src/engine/windowModule/window/window.cpp:L813-L839` `platform/quest/oxr/questVulkan.cpp:L81-L90`
- Для Vulkan используется `XR_KHR_vulkan_enable2`. `Window` запрашивает требования, создаёт экземпляр и устройство через OpenXR и получает выбранный средой GPU. `platform/quest/oxr/util_oxr.cpp:L74-L83` `platform/quest/oxr/questVulkan.cpp:L23-L78`
- Драйвер требует Vulkan 1.3, dynamic rendering и synchronization2. В привязку сессии передаются экземпляр, физическое и логическое устройство, семейство очередей и индекс очереди 0. `src/engine/renderModule/backends/vk/driverVk.cpp:L458-L465` `src/engine/renderModule/backends/vk/driverVk.cpp:L555-L559` `src/engine/renderModule/backends/vk/driverVk.cpp:L620-L624` `src/engine/renderModule/backends/vk/driverVk.cpp:L933-L940`
- Пространство `LOCAL` обязательно. `VIEW` используется для размещения меню, `STAGE` запрашивается отдельно. `src/engine/windowModule/window/window.cpp:L839-L850` `src/engine/windowModule/window/window.cpp:L916-L931` `src/engine/windowModule/window/window.cpp:L1116-L1120`
- `QuestFeatures` опрашивает расширения, проверяет поддержку системы и при отказе может повторить создание экземпляра с сокращённым набором расширений. `src/engine/windowModule/window/questFeatures.cpp:L19-L68` `src/engine/windowModule/window/questFeatures.cpp:L71-L112`

### Порядок кадра

- `READY` вызывает `xrBeginSession` с `PRIMARY_STEREO`, `STOPPING` вызывает `xrEndSession`. Фокус требует состояния `FOCUSED` и возобновлённого Android-приложения. `platform/quest/oxr/util_oxr.cpp:L778-L839` `src/engine/windowModule/window/window.cpp:L972-L974`
- `App` вызывает `Window::preUpdate` до `App::update`. После `xrWaitFrame` и `xrBeginFrame` окно хранит `predictedDisplayTime`. При отсутствии фокуса или разрешения на рендер в обработку поз передаётся 0. `src/engine/coreModule/core/app.cpp:L186-L235` `platform/quest/oxr/util_oxr.cpp:L534-L549` `src/engine/windowModule/window/window.cpp:L994-L1021`
- `Window::update` завершается сразу, если кадр не начат. При `shouldRender == false` или неудачном построении проекции вызывается `xrEndFrame` с пустым списком слоёв. `src/engine/windowModule/window/window.cpp:L1048-L1069` `platform/quest/oxr/util_oxr.cpp:L553-L561`
- Для проекции `xrLocateViews` получает предполагаемое время показа, пространство `LOCAL` и массив видов. Проверяются флаги валидности позиции и ориентации. `platform/quest/oxr/util_oxr.cpp:L264-L285` `src/engine/windowModule/window/window.cpp:L1097-L1112`
- Идентификатор изображения возвращает `xrAcquireSwapchainImage`. Далее идёт `xrWaitSwapchainImage`. После записи для всех поверхностей вызываются `submit` и освобождение полученных изображений. `platform/quest/oxr/util_oxr.cpp:L411-L426` `platform/quest/oxr/util_oxr.cpp:L502-L526` `src/engine/windowModule/window/window.cpp:L1122-L1170` `src/engine/coreModule/core/app.cpp:L440-L464`

### Стерео и дополнительные возможности

- Vulkan выбирает первый доступный формат среди `R8G8B8A8_UNORM` и `B8G8R8A8_UNORM`. В multiview нужны два вида с одинаковым рекомендуемым размером. Создаётся одна цепочка с двумя слоями. `platform/quest/oxr/util_oxr.cpp:L443-L499`
- Для второго глаза `Window` копирует `subImage` первого и задаёт `imageArrayIndex = 1`. Оба вида входят в слой проекции. Количество вызовов рендера равно числу поверхностей. `src/engine/windowModule/window/window.cpp:L1097-L1105` `src/engine/windowModule/window/window.cpp:L1132-L1169`
- `DriverVk` кэширует framebuffer по изображению. При multiview маска глаз равна 3 для прямого вывода. При MSAA изображение OpenXR служит целью resolve. `src/engine/renderModule/backends/vk/questPresentationVk.cpp:L21-L48` `src/engine/renderModule/backends/vk/questPresentationVk.cpp:L67-L84`
- `GameRenderer` строит матрицы по FOV и позе, для второго глаза сохраняет `RightViewProjection`. Стартовый вершинный шейдер выбирает её по `gl_ViewIndex`. `src/engine/renderModule/gameRenderer.cpp:L2552-L2581` `assets/engine/shaders/render/portable/startup.vert.glsl:L23-L30`
- Фовеация фиксирована. При отказе окно переходит на обычные поверхности, затем при необходимости на отдельные цепочки для глаз. `src/engine/windowModule/window/questFeatures.cpp:L145-L164` `src/engine/windowModule/window/window.cpp:L851-L874`
- При активном passthrough фоновый слой передаётся первым, проекция учитывает альфа-канал. `src/engine/windowModule/window/window.cpp:L1070-L1079` `src/engine/windowModule/window/questFeatures.cpp:L167-L208`

### Ввод

- `OxrInput` создаёт набор `gameplay`, действия для обеих рук и привязки профилей Touch. Android-события обрабатываются через `handleAndroidInput`, OpenXR через `sync`. `src/engine/windowModule/window/oxrInput.cpp:L24-L76` `src/engine/windowModule/window/oxrInput.cpp:L119-L210` `src/engine/windowModule/window/oxrInput.cpp:L270-L297`
- Геймпад 0 объединяет обе стороны, 1 и 2 представляют левую и правую. У устройства 2 аналоговые оси правой руки передаются в левые поля. `src/engine/windowModule/window/oxrInput.cpp:L109-L117` `src/engine/windowModule/window/oxrInput.cpp:L309-L366`
- `guiAim` отдаёт предпочтение лучу контроллера. При его отсутствии доступен луч отслеживаемой руки. Проверяются активность трекера, системные жесты и флаг валидности. `src/engine/windowModule/window/oxrInput.cpp:L257-L268` `src/engine/windowModule/window/questFeatures.cpp:L114-L143` `src/engine/windowModule/window/window.cpp:L1023-L1046`
- `prepareControllers` резервирует триггер и стик до обработки игровых действий. Модальное меню блокирует действия на время показа и в кадре закрытия. `src/engine/guiModule/guiInputSystem.cpp:L394-L440` `src/engine/windowModule/window/window.h:L279-L288` `src/engine/windowModule/inputManager/inputActions.cpp:L169-L181` `src/engine/windowModule/inputManager/inputControlPath.cpp:L286-L294`

## Вывод

При отладке стерео сравнивайте число видов, число поверхностей и число вызовов рендера раздельно. Для multiview ожидаются два вида и одна поверхность. При отсутствии второй матрицы в вершинном шейдере оба слоя могут получить одну проекцию.
