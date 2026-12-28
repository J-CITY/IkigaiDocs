---
title: 2D физика (World2D)
description: Учебный 2D мир - sequential impulses с накоплением, позиционная коррекция, шарниры, острова сна, XPBD/PBF частицы и мост в ECS
verified_at: c5ac025c
---

# 2D физика (World2D)

У динамических тел `Interpolate` включает отдельную позу для отрисовки (`src/engine/coreModule/ecs/systems/physics2dSystem.cpp:L136-L160`). По умолчанию флаг выключен. На паузе система берёт конечную позу. [Расчёт промежуточной позиции](../../course/c1-architecture/game-loop.md).

## 1. Назначение и границы

Страница описывает `PHYSICS2D::World` - отдельное 2D ядро (`src/engine/physics2dModule/physics2d.h:127-207`): твёрдые тела, шарниры Distance и Revolute, soft body / cloth / fluid на частицах, поля сил. Сборка называет его «educational»: опция `USE_PHYSICS_2D` по умолчанию **`OFF`** (`cmake/Physics2D.cmake:6`). Ядро собирается статической библиотекой `ikigai_physics2d` из `collision.cpp`, `world2d.cpp`, `particles.cpp` (`cmake/Physics2D.cmake:49-68`); приложение исключает эти `.cpp` из своих источников, а при `OFF` ещё и `physics2d*`/`forceField2d`/`cloth2d` компоненты, систему и их сгенерированные файлы (`cmake/Physics2D.cmake:9-47`). Список файлов модуля - явный манифест `cmake/modules/physics2dModule.cmake:3-9`. `Scene::physics2d()` и `stepPhysics2D` скомпилированы только под `#if USE_PHYSICS_2D` (`src/engine/sceneModule/scene.cpp:101-109`). При `OFF` сцена с 2D компонентами отвергается при чтении объекта: `validatePhysicsFeatures` в `src/engine/sceneModule/sceneObjectDescriptor.cpp:78-82` (раньше - удалённый `physics2dModule/features.h`).

Сравнение с 3D ядром - в [E6.1](physics3d.md). Общие примитивы (`ForceField`, `DistanceConstraint`, `multiplier`) лежат в `src/engine/physicsCommon/` и общие с 3D. Геометрию 2D (SAT, манифолды) поставляет [collision](collision.md).

Заголовок явно заявляет независимость: «no ECS, renderer or third-party dependencies» (`physics2d.h:3`).

## 2. Место в архитектуре

```mermaid
flowchart TD
    app["App::update<br/>fixed-цикл"] --> fs["Scene::simulateFixedStep"]
    fs --> s3["stepPhysics3D"]
    fs --> s2["Scene::stepPhysics2D<br/>SystemPhase::Physics2D"]
    s2 --> sys["Physics2D.Step -> Physics2DSystem::onFixedUpdate"]
    sys --> w["PHYSICS2D::World::step"]
    w --> pipe["CollisionPipeline 2D<br/>GridIndex + narrowPhase"]
    w --> pr["stepParticles<br/>XPBD / PBF"]
    sys --> tr["Transform: x, y, rotation Z"]
```

Порядок в фиксированном шаге: `Scene::simulateFixedStep` вызывает `stepPhysics3D`, затем `stepPhysics2D` (`src/engine/sceneModule/scene.cpp:201-215`; цикл накопителя - `src/engine/coreModule/core/app.cpp:204-228`, см. [app-lifecycle](../core/app-lifecycle.md)). `stepPhysics2D` запускает стадию `SystemPhase::Physics2D` (`src/engine/sceneModule/scene.cpp:105-108`), в которой зарегистрирован один узел `Physics2D.Step` (`src/engine/coreModule/ecs/sceneSimulationHost.cpp:220-224`). Мир принадлежит сцене через `EngineSceneSimulation` и создаётся лениво (`src/engine/coreModule/ecs/sceneSimulationHost.cpp:276-283`); `PhysicsFactories::physics2d` позволяет подставить настроенный `World` (`src/engine/sceneModule/sceneSimulation.h:24-31`).

## 3. Основные типы

| Тип | Файл:строки | Роль |
|---|---|---|
| `BodyDef`, `Body` | `src/engine/physics2dModule/physics2d.h:31-47` | Тело: форма (круг/полигон), масса, трение, сон (`sleepTime`, `sleeping`) |
| `Contact`, `ContactPoint` | `physics2d.h:48-58` | Нормаль A -> B, до двух точек; `normalImpulse`, `tangentImpulse`, `bounce` по точке |
| `JointDef` / `Joint` | `physics2d.h:61-71` | `Distance` или `Revolute` с локальными якорями |
| `SoftBodyDef`, `ClothDef`, `FluidDef` | `physics2d.h:80-113` | Частичные объекты; `compliance < 0` включает устаревшую «stiffness»-ветку |
| `Settings` | `physics2d.h:114-120` | Гравитация, `substeps`, итерации, сон |
| `World` | `physics2d.h:127-207` | Мир: создание, `step`, `wake`, `debugDraw` |
| `World::step` | `src/engine/physics2dModule/world2d.cpp:384-454` | Один тик |
| `findContacts` | `world2d.cpp:205-246` | Broadphase + narrowphase + бонус отскока |
| `solveContacts` | `world2d.cpp:247-287` | Sequential impulses |
| `solveJoints` | `world2d.cpp:288-335` | Distance и Revolute |
| `updateSleeping` | `world2d.cpp:336-383` | Острова сна |
| `Physics2DSystem` | `src/engine/coreModule/ecs/systems/physics2dSystem.h:11-24`, `src/engine/coreModule/ecs/systems/physics2dSystem.cpp:28-59`, `src/engine/coreModule/ecs/systems/physics2dSystem.cpp:310-321` | Lease-синхронизация, шаг, write-back (без ImGui) |

```cpp
// src/engine/physics2dModule/physics2d.h:114-120
struct Settings {
	Vec2 gravity { 0, -9.81f };
	float cellSize = 2, contactSlop = 0.003f;
	int substeps = 2, velocityIterations = 8, positionIterations = 4, particleIterations = 5;
	bool sleeping = true;
	float sleepLinearSpeed = 0.03f, sleepAngularSpeed = 0.03f, sleepDelay = 0.6f;
};
```

Отличия от 3D по умолчанию: итераций скорости 8 (3D - 12), позиций 4 (3D - 12), частиц 5 (3D - 6). Бюджета контактов и транзакционного отката в 2D нет: `mContacts` - обычный `std::vector`, очищаемый на каждый подшаг (`world2d.cpp:219`).

## 4. Потоки данных и последовательности вызовов

### 4.1 Один тик

`World::step(dt)` (`world2d.cpp:384-454`) проверяет `dt > 0` и настройки (`:385-390`), считает `h = dt / substeps` и для каждого подшага:

```mermaid
sequenceDiagram
    autonumber
    participant W as World::step
    participant B as тела
    participant C as findContacts
    participant S as solve*
    W->>B: силы полей, полунеявный Euler (v, затем x)
    W->>C: reset broadphase, pairs, SAT, bounce
    loop velocityIterations (8)
        W->>S: solveJoints(h, false)
        W->>S: solveContacts()
    end
    loop positionIterations (4)
        W->>S: перенайти контакт, сдвинуть позиции
        W->>S: solveJoints(h, true)
    end
    W->>W: stepParticles(h)
    W->>W: updateSleeping(h), mTime += h
```

1. **Интегрирование** (`:394-422`). Силы и поля складываются; затем `v += (g * gravityScale + F * invMass) * h`, `ω += τ * invI * h`, демпфирование `v *= 1 / (1 + c h)` и `x += v h`, `angle += ω h` (`:415-420`). Пользовательские `force`/`torque` очищаются только после всех подшагов (`:450-453`), иначе сила ослабла бы в `substeps` раз (комментарий `:412-414`).
2. **Контакты** (`:205-246`): `reset` и `upsert` AABB всех тел, `pairs`, канонизация, фильтры (static-static, layer/mask, исключения шарниров, AABB), `detect` (проверка манифолда, `count` 1..2, `:14-36`). Спящее тело будится, если его ударило быстрое (`:231-236`). Отскок `bounce = -restitution * speed` только при закрытии быстрее 1 м/с (`:240-243`).
3. **Скоростные итерации** (`:424-427`): `solveJoints(false)` и `solveContacts()` по очереди, всего `velocityIterations` раз.
4. **Позиционные итерации** (`:428-445`): для каждого контакта повторно вызывается `detect`, затем обе позиции сдвигаются на `0.5 * max(0, penetration - slop) / (invMassA + invMassB)` вдоль нормали; затем позиционный проход шарниров.
5. **Частицы** (`stepParticles`) и **сон** (`updateSleeping`).

!!! info "Вывод"
    Тела интегрируются **до** поиска контактов: сначала `x += v h`, затем контакты строятся на новых позициях и решаются скорости (в отличие от схемы «решить скорости, потом сдвинуть»). Контакты пересоздаются каждый подшаг, поэтому импульсы накапливаются только внутри одного подшага: прогрева (warm starting) между подшагами и тиками нет.

### 4.2 Sequential impulses с накоплением и зажимом

Для каждой точки контакта (`world2d.cpp:259-285`):

\[
j_n \leftarrow \max\bigl(0,\; j_n + \tfrac{b - v_{rel}\cdot n}{k_n}\bigr),\qquad
j_t \leftarrow \operatorname{clamp}\bigl(j_t - \tfrac{v_{rel}\cdot t}{k_t},\; -\mu j_n,\; \mu j_n\bigr)
\]

где \(j_n, j_t\) - накопленные нормальный и касательный импульсы точки; \(b\) - добавка отскока; \(v_{rel}\) - относительная скорость точки; \(n, t\) - нормаль и касательная; \(\mu = \sqrt{\mu_a \mu_b}\) - трение пары; \(k = m_a^{-1} + m_b^{-1} + (r_a \times n)^2 I_a^{-1} + (r_b \times n)^2 I_b^{-1}\) - эффективная масса (`:46-49`).

```cpp
// src/engine/physics2dModule/world2d.cpp:269-273
float old = p.normalImpulse;
p.normalImpulse = std::max(0.0f, old + (p.bounce - dot(relative, c.normal)) / k);
Vec2 push = c.normal * (p.normalImpulse - old);
impulse(a, -push, ra);
impulse(b, push, rb);
```

Зажим применяется к **накопленному** импульсу, а в тела уходит только приращение; благодаря этому контакт не может «тянуть» (импульс неотрицателен), но итерация может уменьшить уже выданный импульс. Контакт пропускается, если оба тела спят или не динамичны (`:251-252`); спящее тело будится (`:253-256`).

!!! abstract "Теория"
    Схема - sequential impulses Эрина Катто («Iterative Dynamics With Temporal Coherence», GDC 2005; также Box2D). Классический вариант добавляет warm starting из прошлого кадра; здесь он отсутствует. Сравнение с резолвером Миллингтона в 3D - в уроке [contact-resolution](../../course/c6-simulation/contact-resolution.md).

### 4.3 Шарниры

`solveJoints` (`world2d.cpp:288-335`) вызывается дважды за итерацию-слой: скоростной (`position=false`) и позиционный (`true`).

- **Distance**: ошибка зажимается в `[-0.2, 0.2]`; скорость - импульс с bias `0.1 * error / dt`; позиция - `-0.5 * error / k` (`:301-310`).
- **Revolute**: X и Y решаются вместе через эффективную массу 2x2 (`xx, yy, xy`, `det`), чтобы повёрнутые якоря вели себя одинаково (`:311-323`); bias `0.1 / dt`.
- В позиционном режиме коррекция меняет `position` и `angle` напрямую (`:324-329`).

Для обоих видов `collideConnected = false` исключает столкновение пары (`:215-218`). Подробности об устройстве - урок [joints](../../course/c6-simulation/joints.md).

### 4.4 Острова сна

`updateSleeping` (`world2d.cpp:336-383`) строит граф только из **динамических** тел (рёбра: контакты и шарниры, `:340-349`). Статическое тело не вершина графа: иначе пол склеил бы все объекты в один остров (комментарий `:337-338`). Для каждой связной компоненты: остров «тих», если все тела `allowSleep` и их скорости ниже `sleepLinearSpeed/AngularSpeed` (0,03); `sleepTime` растёт на `h`, и остров засыпает, когда у всех `sleepTime >= sleepDelay` (0,6 с) (`:351-381`). Спящему телу обнуляются скорости. `wake` (`:128-172`) обходит остров по шарнирам и контактам и не проходит *сквозь* статические тела.

### 4.5 Частицы: отличия от 3D

`World::stepParticles` (`src/engine/physics2dModule/particles.cpp:154-…`) использует тот же `PHYSICS_COMMON::solveDistance` и `multiplier`, но:

- **Нет привязок, нет тетраэдров.** Вместо объёма - ограничение **площади** по граничному контуру (`boundary`, CCW): XPBD при `areaCompliance >= 0`, иначе устаревшая ветка (`src/engine/physics2dModule/particles.cpp:211-214`).
- **Две ветки жёсткости.** `compliance < 0` (по умолчанию `-1`, `physics2d.h:89`) выбирает устаревшую `stiffness`, пересчитанную в жёсткость итерации `1 - (1 - s)^(1/iters)`, чтобы число итераций не меняло жёсткость (`src/engine/physics2dModule/particles.cpp:182-200`).
- **Жидкость - PBF** с 2D-нормированным ядром poly6: интеграл по диску равен 1 (`src/engine/physics2dModule/particles.cpp:24-35`, комментарий «Using the usual 3D constant here would give density the wrong units»). В 3D используется константа `315/(64πh⁹)` (`src/engine/physicsModule/particles.cpp:76-79`). Плотность покоя по умолчанию 100 (3D - 1000), `smoothingRadius = 0.2` (`physics2d.h:103-110`).
- Метод Jacobi для плотности (комментарий `src/engine/physics2dModule/particles.cpp:260`).
- **Искусственное давление и зажим сдвига.** Сдвиг частицы включает слагаемое `antiClump = -0.001 * (W/W(0.3h))^4` (искусственное давление против слипания) и ограничен длиной `h/4` (`src/engine/physics2dModule/particles.cpp:L262-L274`); в 3D-версии этих двух приёмов нет (`src/engine/physicsModule/particles.cpp`, см. [E6.1](physics3d.md)).
- **Один материал жидкости на мир.** `createFluid` отвергает жидкость, у которой `smoothingRadius`, `particleMass`, `restDensity`, `viscosity` или `relaxation` отличаются от уже созданной (`src/engine/physics2dModule/particles.cpp:L69-L74`): PBF-решатель предполагает равные массы и общие параметры.

Теория: [xpbd](../../course/c6-simulation/xpbd.md), [pbf-fluids](../../course/c6-simulation/pbf-fluids.md). Вики-концепт `xpbd-constraints`.

## 5. Жизненный цикл ключевых объектов

- **Мир**: создаётся лениво при первом обращении `Scene::physics2d()` (`src/engine/sceneModule/scene.cpp:102-104`) через `EngineSceneSimulation::physics2d` (`src/engine/coreModule/ecs/sceneSimulationHost.cpp:277-283`). `World()` использует `Settings{}` и `CollisionPipeline{}` (`world2d.cpp:7-13`).
- **Тело**: `createBody` валидирует массу, трение, упругость (`world2d.cpp:70-90`), считает `inverseInertia = 1 / shape.inertia(mass)` (`:82`). `Id` монотонен и не переиспользуется (`physics2d.h:191`).
- **Lease**: компонент хранит `runtime` с `world` (weak), `signature` и `id`; при смене подписи пересоздаётся (`src/engine/coreModule/ecs/systems/physics2dSystem.cpp:28-59`). Шарнир проверяется через `world->joints().contains(...)` (`:46`), а если у шарнира исчезло одно из тел - lease сбрасывается (`:286-289`).
- **Write-back**: `Transform` получает `x, y` тела, сохраняя прежнюю `z`, и вращение вокруг Z (`src/engine/coreModule/ecs/systems/physics2dSystem.cpp:314-319`).
- **Пауза**: `if (!paused || singleStep)` вызывает `step` (`:310-311`); в отличие от 3D, исключений бюджета и отката нет.

## 6. Практические примеры

Поведение шага можно проверить без движка; ключевые числа - `h = dt / 2` (при 50 Гц это 10 мс), 8 скоростных и 4 позиционных итерации на каждый подшаг. Для сцены в редакторе включите `-DUSE_PHYSICS_2D=ON` и добавьте `Physics2DComponent`; поля `Physics2DComponent` описаны через `IKI_GENERATED_BODY` и дескриптор (`src/engine/coreModule/ecs/components/physics2dComponent.h:21-22`), а регистрацию генерирует reflection-инструмент в `${CMAKE_BINARY_DIR}/generated` (`cmake/Codegen.cmake:12`; каталог `src/engine/generated` теперь в `.gitignore`), подробности - [reflection](../foundation/reflection.md).

```cpp
// src/engine/coreModule/ecs/systems/physics2dSystem.cpp:310-312
if (!paused || singleStep) {
	mSimulation->step(static_cast<float>(dt.count()));
```

Редакторное окно «2D Physics» и панель паузы вынесены из ECS-системы в редакторский модуль: `drawPhysics2D` (`src/engine/editorModule/physicsDebugWindow.cpp:62-119`) получает срез `PhysicsDebugState<PHYSICS2D::World>` (мир, `paused`, `singleStep`) через `SceneSimulation::physics2dDebug()` (`src/engine/sceneModule/sceneSimulation.h:59-64`, `src/engine/coreModule/ecs/sceneSimulationHost.cpp:285-290`); точка входа `EDITOR::DrawPhysicsDebug` вызывается из `App::preUpdate` под `USE_EDITOR` (`src/engine/coreModule/core/app.cpp:170-174`, `src/engine/editorModule/physicsDebugWindow.cpp:124-139`). `Physics2DSystem::drawDebug` больше не существует. Отладочный рендер мира - `World::debugDraw` (`world2d.cpp:455-486`): тела серым/зелёным/синим (статика/активные/спящие), нормали контактов, шарниры, связи и частицы.

## 7. Конфигурация

| Параметр | Где | По умолчанию |
|---|---|---|
| `USE_PHYSICS_2D` | `cmake/Physics2D.cmake:6` | `OFF` |
| `substeps / velocityIterations / positionIterations / particleIterations` | `physics2d.h:117` | 2 / 8 / 4 / 5 |
| `contactSlop` | `physics2d.h:116` | 0,003 |
| `sleepLinearSpeed / sleepAngularSpeed / sleepDelay` | `physics2d.h:119` | 0,03 / 0,03 / 0,6 с |

## 8. Ограничения и типичные ошибки

- **Нет warm starting и нет персистентности контактов** между подшагами (`mContacts.clear()` на каждый подшаг, `world2d.cpp:219`).
- **Позиционная коррекция повторно запускает narrowphase** для каждого контакта на каждой позиционной итерации (`:434-435`): 4 итерации = 4 дополнительных `detect` на контакт за подшаг.
- **`std::map<Id,...>`** для тел и шарниров (`physics2d.h:196-199`), как в 3D.
- **Write-back пишет вращение только вокруг Z** и перезаписывает `Transform` целым кватернионом `(0, 0, sin, cos)` (`src/engine/coreModule/ecs/systems/physics2dSystem.cpp:318`): наклон объекта по другим осям будет потерян.
- **Нет бюджета контактов** - теоретически неограниченный вектор.
- **В стандартной сборке 2D мира нет** (`USE_PHYSICS_2D=OFF`): 2D компоненты не компилируются, это не ошибка, а выключенная опция.

!!! warning "Не подтверждено"
    Не проверялись: совпадение поведения в мобильных и веб-сборках; профилирование стоимости.

Тесты: опция `IKIGAI_PHYSICS_2D_TESTS` и подключение `utils/tests/cmake/Physics2D.cmake` удалены из `cmake/Physics2D.cmake`; 2D-тесты теперь живут в `testModule/unit/physics2d/main.cpp` (цель `physics2d_module` линкуется с `ikigai_physics2d`, `testModule/CMakeLists.txt:L136-L137`). Покрыты тела и гравитация, статика, пересечение/разделение через `collide`, импульс, телепорт, неверный шаг и Distance-шарнир с удалением (`testModule/unit/physics2d/main.cpp:L23-L108`). Revolute, сон, soft body, cloth и fluid тестами не покрыты (в файле проверок на них нет).

## 9. Связанные уроки курса

- [Интеграторы](../../course/c6-simulation/integrators.md) и [разрешение контактов](../../course/c6-simulation/contact-resolution.md).
- [SAT-контакты](../../course/c6-simulation/sat-contacts.md) - как получаются манифолды `count <= 2`.
- [Шарниры](../../course/c6-simulation/joints.md), [XPBD](../../course/c6-simulation/xpbd.md), [PBF](../../course/c6-simulation/pbf-fluids.md).
- [Игровой цикл](../../course/c1-architecture/game-loop.md).
