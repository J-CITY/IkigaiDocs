---
title: Практикум на сценах движка
description: Проверка импорта, лампы, автомобиля, границ постобработки и активного ragdoll
verified_at: ebeca4c9
---

# Практикум на сценах движка

Выберите один эксперимент. Для работы с JSON достаточно PowerShell из корня репозитория. Для визуальной части понадобится [собранный редактор](../engine/getting-started.md). Команды ниже предполагают OpenGL и Release на Windows. Для другой сборки замените путь к программе и имя бэкенда.

| Что проверить | Что понадобится | Что считать результатом |
|---|---|---|
| [Интенсивность источника](#light) | Основные ресурсы, без демопаков | Значение в JSON и в инспекторе совпадает |
| [Граница двух цветовых профилей](#volumes) | Desktop, `material_studio` и зависимости | Значение в промежутке вычисляется по весу |
| [Сцепление в повороте](#vehicle) | Пак `vehicle`, 3D-физика | При переходе от C к V меняется помощь |
| [Потеря равновесия](#ragdoll) | Локальные данные `demo_third_person`, 3D-физика | Видно, когда анимация уступает управление физике |
| [Карта Lantern Terrace](../engine/rendering/tilemap.md) | `demo_render2d`, редактор | Маска соседей объясняет выбранный тайл |
| [Частицы](../engine/simulation/particles.md) | `demo_vfx` | Сопоставить обработку искр на CPU и GPU |
| [Проверка PNG](../engine/resources/asset-validation.md) | Python через `run.cmd --content` | Есть положительная проверка и ожидаемый код ошибки |
| [Свой main на C++](external-game.md) | Desktop, CMake и подготовленное окружение | Консоль сообщает о первом вызове обновления |

## 1. Лампа с известной интенсивностью { #light }

Проверьте исходные данные до запуска. Для поиска компонента используйте его поле типа. Порядок компонентов в массиве может измениться.

```powershell
$scene = Get-Content -Raw assets/engine/scenes/multi-light-demo.json | ConvertFrom-Json
$lamp = $scene.Objects | Where-Object Name -eq OmniLamp
$lamp.Components | Where-Object PointLightType | Select-Object PointLightType, Intensity
```

Ожидается значение **24** (`assets/engine/scenes/multi-light-demo.json:L73-L105`). Соседние Sun и Spot имеют другие типы и интенсивности. Откройте сцену и выберите **OmniLamp** в иерархии.

```powershell
.\out\windows\Release\IkigaiEngine.exe --render-backend=opengl --scene=scenes/multi-light-demo.json
```

Прочитайте значение через [MCP в режиме Read Only](../engine/gameplay/editor-mcp.md). Если вы уже меняли свойство в инспекторе, значение в памяти может отличаться от файла. Сохранение для проверки не требуется. Проследите путь запроса в [уроке о командах редактора](../course/c7-gameplay/editor-commands.md).

## 2. Где начинается холодная зона { #volumes }

Проверьте наличие подмодуля и зависимостей через `.\run.cmd utils/assets/sync_packs.py status`. У `material_studio` есть зависимости `material_optics`, `decals`, `post`, `surface` (`assets_packs/material_studio/pack.json:L1-L5`). Оба цветовых профиля находятся в `post`.

```powershell
.\out\windows\Release\IkigaiEngine.exe --render-backend=opengl --scene=scenes/material-studio.json
```

В сцене есть `Studio camera` в точке \((0,2.4,-8.6)\), глобальный объём `Base grade` и локальный `Cool zone` с центром \((2.1,2,-8.6)\). Полуширина по X равна 0.8, ширина перехода — 2 (`assets_packs/material_studio/scenes/material-studio.json:L5-L9`, `assets_packs/material_studio/scenes/material-studio.json:L26-L36`).

Зафиксируйте Y и Z исходной камеры. Для этой прямой расстояние за границей коробки \(d=\max(0, |x-2.1|-0.8)\). При единичном `Weight` получаем \(w=\max(0,1-d/2)\). Глобальная насыщенность равна 1.1, локальная — 0.8, поэтому результат равен \(1.1-0.3w\).

| X камеры | Расстояние \(d\) | Вес локального профиля | Насыщенность | Компенсация EV |
|---:|---:|---:|---:|---:|
| −0.7 | 2 | 0 | 1.1 | 0 |
| 0 | 1.3 | 0.35 | 0.995 | −0.0875 |
| 0.3 | 1 | 0.5 | 0.95 | −0.125 |
| 1.3 | 0 | 1 | 0.8 | −0.25 |

Проверьте значения на выходе `PostProcessVolumeSystem::evaluate` с игровой камерой. В режиме редактирования положение камеры редактора может отличаться. Таблица описывает параметры до тональной компрессии. Итоговый RGB зависит ещё от освещения и LUT.

Формулы и параметры взяты из `src/engine/coreModule/ecs/systems/postProcessVolumeSystem.cpp:L8-L23`, `src/engine/coreModule/ecs/systems/postProcessVolumeSystem.cpp:L34-L68`, `src/engine/coreModule/ecs/systems/postProcessVolumeSystem.cpp:L91-L96`, `src/engine/coreModule/ecs/components/postProcessVolumeComponent.h:L65-L70`, `assets_packs/post/profiles/warm.json:L1-L10` и `assets_packs/post/profiles/cool.json:L1-L11`.

**Проверка понимания.** Почему при X = 0 влияние `Cool zone` уже есть? За границей коробки срабатывает `BlendDistance`. Локальный профиль не задаёт `Mode`. Глобальный режим `Histogram` сохраняется. [Как из яркости получается экспозиция](../course/c3-shading/auto-exposure.md).

## 3. Один поворот с помощью и без неё { #vehicle }

```powershell
.\out\windows\Release\IkigaiEngine.exe --render-backend=opengl --scene=scenes/vehicle-proving-ground.json
```

1. Проверьте `Profile = Simulation` и `Assistance = 0.85` у объекта `Vehicle` (`assets_packs/vehicle/scenes/vehicle-proving-ground.json:L69-L78`). Явное значение помощи важнее предположения по имени профиля.
2. Нажмите F5, дайте фокус игре, нажмите C. Разгонитесь клавишей W и войдите в поворот с помощью A или D. Кратко нажмите пробел.
3. Остановите Play и запустите заново. Выберите V и повторите тот же манёвр с близкой скоростью входа. Сравните направление машины после отпускания руля. C задаёт помощь 1, V задаёт 0, пробел включает ручник, левый Ctrl — рабочий тормоз (`src/engine/coreModule/ecs/components/vehicleComponent.cpp:L216-L234`).
4. Объясните, почему при разгруженной оси результат будет другим. Посмотрите условия входа в управляемый занос (`src/engine/physicsModule/vehicle.cpp:L235-L256`). Не делайте вывод по одному повороту, если различались скорость или покрытие.

[Компонент автомобиля](../engine/simulation/vehicle.md) · [Расчёт подвески и сцепления](../course/c6-simulation/vehicle.md)

## 4. Когда анимация перестаёт удерживать позу { #ragdoll }

Это дополнительный опыт с тяжёлым паком. Сначала проверьте наличие данных по [инструкции для ragdoll](../engine/simulation/ragdoll.md). Статус `local` требует локального архива.

```powershell
.\out\windows\Release\IkigaiEngine.exe --render-backend=opengl --scene=third-person/game-animation-sample/mannequin/active-ragdoll.json
```

Найдите `FallDistance` и `FallDelay` в `assets_packs/demo_third_person/third-person/game-animation-sample/mannequin/active-ragdoll.json:L400-L420`. Сравните краткое отклонение с длительным. На паузе используйте пошаговое продвижение. Кнопка запрашивает один такт симуляции (`src/engine/editorModule/editorRender.cpp:L1160-L1174`, `src/engine/coreModule/core/app.cpp:L294-L314`). Для задержки в 0.06 с при шаге 0.02 с потребуется три интервала. Проверьте в [разборе ragdoll](../engine/simulation/ragdoll.md), какие ещё условия влияют на переход.

[Поиск позы по траектории](../course/c6-simulation/motion-matching.md) объясняет выбор опорной анимации. [Фиксированный шаг](../course/c1-architecture/game-loop.md) объясняет, почему три интервала симуляции могут занять разное число кадров.
