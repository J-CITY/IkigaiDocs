---
title: Автомобиль и испытательный полигон
description: Подвеска, шины, трансмиссия, помощь при повороте и телеметрия Vehicle workshop
verified_at: ebeca4c9
---

# Автомобиль и испытательный полигон

## 1. Назначение и границы

На полигоне `scenes/vehicle-proving-ground.json` можно менять покрытие, привод, подвеску и помощь водителю. Физический мир хранит одно динамическое шасси. Для четырёх колёс он вычисляет контакт с дорогой, нагрузку и силы, затем передаёт их шасси (`assets_packs/vehicle/scenes/vehicle-proving-ground.json:L30-L44`, `src/engine/physicsModule/physicWorld.cpp:L474-L490`, `src/engine/physicsModule/vehicle.cpp:L406-L451`, `src/engine/physicsModule/vehicle.cpp:L570-L583`).

Сцена находится в паке `vehicle`. Виртуальный путь начинается с `scenes/`. Для запуска и управления см. [практикум по демосценам](../../examples/index.md).

## 2. Место в архитектуре

```mermaid
flowchart TD
    Input["Клавиатура"] --> Driver["VehicleComponent"]
    Workshop["Vehicle workshop"] --> Driver
    Driver --> Physics["Physics3DSystem"]
    Physics --> World["PhysicWorld"]
    World --> Wheels["stepVehicle"]
    Wheels --> Queries["Raycast или SphereSweep"]
    Wheels --> Forces["Сумма сил и моментов"]
    Forces --> Body["Интеграция шасси"]
    Body --> Present["VehicleComponent::present"]
    Present --> Visual["Модели колёс, частицы и звук"]
```

`Scene::simulateFixedStep` вызывает 3D-физику после фазы `FixedUpdate`. Система переносит настройки и ввод из ECS, затем `WaterSystem::stepPhysics` вызывает `world.step(dt)`. Внутри `PhysicWorld::advance` автомобиль обрабатывается на каждом подшаге (`src/engine/sceneModule/scene.cpp:L249-L261`, `src/engine/coreModule/ecs/systems/physics3dSystem.cpp:L404-L431`, `src/engine/coreModule/ecs/systems/physics3dSystem.cpp:L517-L520`, `src/engine/coreModule/ecs/systems/waterSystem.cpp:L129-L139`, `src/engine/physicsModule/physicWorld.cpp:L914-L946`).

## 3. Основные типы

| Тип | Роль |
|---|---|
| `VehicleComponent::Descriptor` | Настраиваемые параметры, управление, трассы и площадки (`src/engine/coreModule/ecs/components/vehicleComponent.h:L34-L54`). |
| `VehicleConfig` | Геометрия, подвеска, шины, двигатель, передаточные числа и дифференциал (`src/engine/physicsModule/vehicle.h:L34-L70`). |
| `Vehicle` | Настройки, команды водителя и состояние в физическом мире (`src/engine/physicsModule/vehicle.h:L145-L170`). |
| `WheelState` | Длина подвески, нагрузка, скольжение, вращение и покрытие (`src/engine/physicsModule/vehicle.h:L73-L83`). |
| `VehicleState` | Передача, обороты, скорость, занос и заряд нитро (`src/engine/physicsModule/vehicle.h:L94-L117`). |
| `RoadResponse` | Коэффициенты сцепления и сопротивления качению для пары шина–дорога (`src/engine/physicsModule/vehicle.cpp:L98-L115`). |

## 4. Потоки данных и последовательности вызовов

### 4.1 Контакт и нагрузка

Индексы 0 и 1 относятся к передней оси, 2 и 3 к задней. Крепления размещены на половине колеи по X и половине колёсной базы по Z (`src/engine/physicsModule/vehicle.cpp:L165-L167`, `src/engine/coreModule/ecs/components/vehicleComponent.cpp:L181-L187`).

`Raycast` проверяет участок под креплением. `SphereSweep` проводит сферу радиуса колеса, начиная на один радиус выше крепления. На горизонтальном полу обе проверки дают одинаковую длину подвески. На бордюре сфера может встретить край раньше. Оба запроса исключают шасси и используют его слой и маску (`src/engine/physicsModule/vehicle.cpp:L415-L445`, `src/engine/editorModule/editorRender.cpp:L504-L508`).

Сжатие и скорость точки контакта определяют нагрузку пружины и демпфера. При превышении предела сжатия добавляется упор. Стабилизатор перераспределяет нагрузку между колёсами одной оси, если оба нагружены (`src/engine/physicsModule/vehicle.cpp:L443-L463`).

### 4.2 Двигатель и привод

`advanceDrivetrain` получает обороты от ведущих колёс. Автоматический выбор передачи опирается на скорость по дороге, чтобы пробуксовка не провоцировала лишние переключения. При переключении часть шага проходит с разомкнутой трансмиссией. Момент двигателя интерполируется по кривой (`src/engine/physicsModule/vehicle.cpp:L116-L120`, `src/engine/physicsModule/vehicle.cpp:L261-L318`).

Момент делится между двумя или четырьмя ведущими колёсами. При помощи водителю ограничитель учитывает доступное сцепление на оси. Полная блокировка дифференциала уравнивает угловые скорости, промежуточная постепенно уменьшает их разность (`src/engine/physicsModule/vehicle.cpp:L464-L470`, `src/engine/physicsModule/vehicle.cpp:L493-L520`, `src/engine/physicsModule/vehicle.cpp:L590-L607`).

### 4.3 Сцепление и управление

У каждого колеса строится базис на плоскости дороги. Продольную силу определяет разность между скоростью протектора и скоростью контакта. Поперечную силу задаёт угол увода. Обе силы масштабируются вместе при превышении доступного сцепления. Затем к поперечной силе применяется кривая соответствующей оси (`src/engine/physicsModule/vehicle.cpp:L521-L569`).

Кривая сохраняет полное сцепление до `BreakawayDegrees`. Между этим углом и его удвоенным значением плавно переходит к `RemainingGrip`. У передней и задней оси независимые кривые (`src/engine/coreModule/ecs/components/vehicleComponent.h:L15-L20`, `src/engine/physicsModule/vehicle.cpp:L179-L187`).

`Assistance` влияет на стартовую тягу, сцепление и скорость поворота руля. При включённом **Arcade drift** короткое нажатие ручника в повороте может включить помощь при заносе. Когда режим выключен, **Anti-skid assist** регулирует коррекцию рыскания в пределах доступного сцепления (`src/engine/physicsModule/vehicle.cpp:L200-L215`, `src/engine/physicsModule/vehicle.cpp:L235-L257`, `src/engine/physicsModule/vehicle.cpp:L493-L498`, `src/engine/physicsModule/vehicle.cpp:L609-L641`, `src/engine/editorModule/editorRender.cpp:L368-L381`).

### 4.4 Трассы и площадки

В меню **Track** можно выбрать одну из четырёх трасс. При переключении компонент сбрасывает физическое тело, скорость и ввод, переносит машину к `Start`. Новое тело создаётся на следующем тике (`src/engine/coreModule/ecs/components/vehicleComponent.cpp:L90-L145`, `src/engine/editorModule/editorRender.cpp:L121-L145`).

| Трасса | Начальное покрытие | Площадки |
|---|---|---|
| Proving Ground | Asphalt | Нет (`assets_packs/vehicle/scenes/vehicle-proving-ground.json:L74-L78`, `assets_packs/vehicle/scenes/vehicle-proving-ground.json:L1164-L1176`) |
| Neon Docks | WetAsphalt | Boost и RollLeft (`assets_packs/vehicle/scenes/vehicle-proving-ground.json:L79-L132`, `assets_packs/vehicle/scenes/vehicle-proving-ground.json:L6005-L6009`) |
| Redline Speedway | Asphalt | Boost и Random (`assets_packs/vehicle/scenes/vehicle-proving-ground.json:L132-L201`, `assets_packs/vehicle/scenes/vehicle-proving-ground.json:L8475-L8479`) |
| Dust Valley | DirtRoad | Boost, RollRight и RollLeft (`assets_packs/vehicle/scenes/vehicle-proving-ground.json:L201-L270`, `assets_packs/vehicle/scenes/vehicle-proving-ground.json:L9838-L9842`) |

Площадка реагирует на въезд с опорой и положительной скоростью вдоль её направления. `Boost` добавляет скорость. Для трюка задаются скорость прыжка и время поворота. `occupiedPad` предотвращает повторный запуск при непрерывном нахождении на площадке (`src/engine/physicsModule/vehicle.cpp:L351-L403`).

## 5. Жизненный цикл

- Конструктор `VehicleComponent` проверяет конфигурацию, трассы и настройки управления. `onStart` ищет визуальные колёса, камеру и источники эффектов (`src/engine/coreModule/ecs/components/vehicleComponent.cpp:L28-L46`, `src/engine/coreModule/ecs/components/vehicleComponent.cpp:L167-L193`).
- `attachVehicle` требует динамическое тело. При изменении настройки `configureVehicle` пересчитывает параметры шасси и учитывает смещение центра масс (`src/engine/physicsModule/physicWorld.cpp:L474-L490`, `src/engine/physicsModule/physicWorld.cpp:L499-L552`).
- После шага физики система публикует позу шасси и вызывает `present`. Положение колеса зависит от длины подвески, поворот от угла руления и накопленного вращения. Звук получает `RPM` и `Load`, частицы зависят от покрытия и скольжения (`src/engine/coreModule/ecs/systems/physics3dSystem.cpp:L536-L550`, `src/engine/coreModule/ecs/components/vehicleComponent.cpp:L311-L318`, `src/engine/coreModule/ecs/components/vehicleComponent.cpp:L334-L378`).

## 6. Практические примеры

### Как проверить подвеску

Для исходного автомобиля масса равна 1500 кг, жёсткость одной пружины 35 000 Н/м. В покое на ровном покрытии при равной нагрузке на колёса ожидается \(1500\cdot9.81/4=3678.75\) Н на колесо. Сжатие составит \(3678.75/35000\approx0.105\) м. Проверка в `vehicle_proving_ground` допускает отклонение 2 мм по сжатию и 25 Н по нагрузке (`assets_packs/vehicle/scenes/vehicle-proving-ground.json:L30-L44`, `src/engine/physicsModule/vehicle.h:L47-L57`, `testModule/scenarios/vehicle/main.cpp:L34-L58`).

### Как сравнить две поверхности

1. В **Window → Vehicle workshop** выберите **Proving Ground**, шины **Road** и 0% помощи. В **Track surface** выберите **Asphalt**.
2. Разгонитесь по прямой. При выбранной скорости нажмите левый Ctrl. Следите за скоростью и продольным скольжением ведущих колёс в **Corner telemetry**.
3. Повторите с той же скоростью и теми же шинами на **Ice**. Коэффициент сцепления уменьшится с 1 до 0.1. В тестовом сценарии проверяется, что тормозной путь на льду больше трёх асфальтовых (`src/engine/editorModule/editorRender.cpp:L137-L173`, `src/engine/editorModule/editorRender.cpp:L430-L462`, `src/engine/physicsModule/vehicle.cpp:L98-L108`, `testModule/scenarios/vehicle/main.cpp:L733-L743`).

## 7. Конфигурация

| Параметр | Начальное значение |
|---|---|
| `USE_PHYSICS_3D` | ON. Собирает физику и компонент автомобиля (`cmake/Physics3D.cmake:L8-L19`, `src/engine/coreModule/ecs/components/vehicleComponent.h:L1-L7`). |
| `Profile`, `Assistance` | `Simulation` и `0.85` в сцене. Клавиша C задаёт 1, V задаёт 0 (`assets_packs/vehicle/scenes/vehicle-proving-ground.json:L69-L75`, `src/engine/coreModule/ecs/components/vehicleComponent.cpp:L229-L234`). |
| `WheelContact`, `Drive`, `Tires` | `Raycast`, `Rear`, `Road` (`src/engine/physicsModule/vehicle.h:L34-L44`). |
| `WheelBase`, `TrackWidth`, `Radius` | 2.7, 1.6 и 0.33 м (`src/engine/physicsModule/vehicle.h:L47-L49`). |
| `RestLength`, `MaxCompression`, `MaxDroop` | 0.35, 0.15 и 0.15 м (`src/engine/physicsModule/vehicle.h:L50-L52`). |
| `Steering`, `Transmission` | `AutoCenter`, `Direct` (`src/engine/coreModule/ecs/components/vehicleComponent.h:L45-L52`). |

## 8. Ограничения и типичные ошибки

- Если автомобиль не реагирует на ввод, проверьте `Keyboard`, фокус окна и захват клавиатуры интерфейсом (`src/engine/coreModule/ecs/components/vehicleComponent.cpp:L194-L205`).
- Если трасса не загружается, проверьте уникальность дочерних объектов `Start` и `Circuit road` и наличие ровно одного активного корня трассы (`src/engine/coreModule/ecs/components/vehicleComponent.cpp:L90-L113`).
- **No contact** у оси означает отсутствие нагрузки на обоих колёсах. В графике история такого угла прерывается. Панель показывает последние пять секунд (`src/engine/physicsModule/vehicle.cpp:L169-L177`, `src/engine/coreModule/ecs/components/vehicleComponent.h:L123-L133`, `src/engine/editorModule/editorRender.cpp:L214-L229`).
- Коэффициент `Friction` коллайдера масштабирует сцепление только для `RoadSurface::Collider`. Для именованных покрытий используется таблица шин (`src/engine/physicsModule/vehicle.cpp:L98-L115`).

## 9. Связанные уроки курса

- [Подвеска, сцепление и управление заносом](../../course/c6-simulation/vehicle.md)
- [Интеграторы](../../course/c6-simulation/integrators.md)
- [3D-физика](physics3d.md)
