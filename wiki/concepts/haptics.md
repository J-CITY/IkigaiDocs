---
type: concept
title: Тактильная обратная связь
summary: Вибрация телефонов, геймпадов и контроллеров Quest, выбор источника и расписание паттерна
tags: [core]
created: 2026-12-26
updated: 2026-12-26
sources: []
verified_at: ebeca4c9
---

# Тактильная обратная связь

Связанные страницы [[input-actions]], [[openxr]]. Примеры вызовов приведены в `handbook/engine/core/input.md`.

## Факт (код)

### Импульс и паттерн

- `HapticTarget` определяет устройство и ID для геймпада. `HapticPulse` содержит два канала силы, длительность в миллисекундах и флаг отдельных моторов курков. Результат вызова имеет тип `HapticResult`. `src/engine/windowModule/haptics/haptics.h:L5-L24`
- `HapticPattern` хранит последовательность шагов `strength` и `durationMs`. Поля `loop` и `triggers` по умолчанию ложны. Нулевой шаг по силе задаёт паузу. Пустая или полностью тихая последовательность, нулевая длительность и переполнение суммы отклоняются. `src/engine/windowModule/haptics/hapticPattern.h:L7-L20` `src/engine/windowModule/haptics/hapticPattern.cpp:L5-L17` `src/engine/coreModule/core/hapticPatternStorage.cpp:L9-L32` `src/engine/coreModule/core/hapticPatternStorage.cpp:L34-L65`
- `Core` подключает запросы `InputActions` к `HapticSystem::play`. Для `Performed` нужен источник и паттерн либо ненулевая сила. Для клавиатуры и мыши источник пуст. `src/engine/coreModule/core/core.cpp:L387-L395` `src/engine/windowModule/inputManager/inputActions.cpp:L264-L279` `src/engine/windowModule/inputManager/inputControlPath.cpp:L229-L275`
- `HapticSystem::play` проверяет параметры, фокус и общую силу. Одиночный импульс масштабируется до отправки. При потере фокуса или установке силы 0 эффекты останавливаются. `src/engine/windowModule/haptics/hapticSystem.cpp:L15-L55` `src/engine/windowModule/window/window.cpp:L497-L518` `src/engine/windowModule/window/window.cpp:L756-L765` `src/engine/windowModule/window/window.cpp:L994-L1007`
- Для многократных или многошаговых паттернов на контроллерах сервис хранит текущий шаг и время. `App` передаёт фактический интервал без ограничения и масштабирования. Завершённые шаги пропускаются, на текущем шаге отправляется остаток времени с округлением вверх. `src/engine/coreModule/core/app.cpp:L180-L192` `src/engine/utilsModule/time/time.cpp:L15-L21` `src/engine/windowModule/haptics/hapticSystem.cpp:L70-L111` `src/engine/windowModule/haptics/hapticSystem.cpp:L113-L154`
- При `loop = true` время оборачивается по модулю длительности цикла. Отпускание игровой кнопки не вызывает `stop`. Для остановки используйте `stop(target)` или `stopAll()`. `src/engine/windowModule/inputManager/inputActions.cpp:L264-L285` `src/engine/windowModule/haptics/hapticSystem.cpp:L133-L147` `src/engine/windowModule/haptics/hapticSystem.cpp:L226-L247` `src/engine/windowModule/haptics/hapticSystem.cpp:L263-L270`

### Платформы

| Устройство | Выход |
|---|---|
| Геймпад SDL | Доступность обычной и триггерной вибрации проверяется по свойствам устройства. Сила преобразуется в диапазон 0–65535. `src/engine/windowModule/haptics/hapticSystem.cpp:L183-L224` |
| Quest | Отдельный контроллер или обе руки. Амплитуда равна максимуму двух каналов. Длительность переводится из мс в нс. Отдельная вибрация курков не поддерживается. `src/engine/windowModule/haptics/hapticSystem.cpp:L250-L270` `src/engine/windowModule/window/oxrInput.cpp:L79-L107` |
| Телефон | При `IKIGAI_PHONE_HAPTICS` паттерн передаётся целиком в платформенный API. Для импульса используется максимум каналов. `src/engine/windowModule/haptics/hapticSystem.cpp:L70-L89` `src/engine/windowModule/haptics/hapticSystem.cpp:L198-L207` |
| Android | JNI вызывает методы текущей `SDLActivity`. Для паттерна вычисляются уровни до 255. Не поддерживающие настройку амплитуды устройства используют стандартный уровень для всех ненулевых шагов. `src/engine/windowModule/haptics/phoneHapticsAndroid.cpp:L10-L41` `src/engine/windowModule/haptics/phoneHapticsAndroid.cpp:L53-L76` `platform/android/templates/MainActivity.java.in:L24-L65` |
| iOS | Core Haptics формирует непрерывные события по шагам, в том числе паузы для правильной длины цикла. Для готовых эффектов используется UIKit. Нужны главный поток и поддержка оборудования. `src/engine/windowModule/haptics/phoneHapticsIos.mm:L18-L81` `src/engine/windowModule/haptics/phoneHapticsIos.mm:L83-L119` |

При активации виджета касанием `GuiInputSystem` вызывает `playPhone(LightImpact)`. Указатель клавиатуры и лучи контроллеров исключены. `src/engine/guiModule/guiInputSystem.cpp:L475-L480`

## Вывод

Пусть паттерн содержит три шага по 20, 30 и 40 мс с силой 0,7, 0 и 0,4. Границы шагов находятся на 20, 50 и 90 мс. Если следующий вызов `update` произошёл через 65 мс, на контроллере будет отправлен третий шаг с остатком 25 мс. Пауза целиком попала между обновлениями. Для телефона с поддерживаемой платформой вся последовательность уже передана системе.

При проверке отклика сначала разделите два случая. Для `Jump` проверьте активную конфигурацию, фазы и источник. При явном вызове `playPhone` проверьте `HapticResult` и доступность устройства. Возврат `Accepted` означает принятие запроса, ощущение вибрации требует проверки на устройстве.
