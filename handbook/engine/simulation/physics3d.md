---
title: 3D физика (PhysicWorld)
description: Ядро PhysicWorld - твёрдые тела, шарниры, soft/cloth/fluid, транзакционный шаг, решатель контактов Миллингтона и интеграция с ECS
verified_at: c5ac025c
---

# 3D физика (PhysicWorld)

У динамических тел `Interpolate` включает отдельную позу для отрисовки (`src/engine/coreModule/ecs/systems/physics3dSystem.cpp:L234-L256`). По умолчанию флаг выключен. На паузе система берёт конечную позу. [Расчёт промежуточной позиции](../../course/c1-architecture/game-loop.md).

## 1. Назначение и границы

Страница описывает автономное ядро 3D физики `PHYSICS::PhysicWorld` (псевдоним `World`): твёрдые тела, шарниры, частичные деформируемые объекты (soft body, cloth, fluid), присоединения (attachments), поля сил, запросы персонажа и мост в ECS (`Physics3DSystem`). Общая геометрия и narrowphase (SAT, GJK и т.п.) вынесены в [E6.2 collision](collision.md); разрушение - [E6.4](destruction.md); 2D аналог - [E6.3](physics2d.md). Фиксированный шаг приложения описан в [жизненном цикле приложения](../core/app-lifecycle.md).

!!! info "Вывод"
    Сторонних физических библиотек (Jolt, Bullet, PhysX) в движке нет: всё ядро собственное. Контактный решатель - не sequential impulses, а итеративный «worst-first» резолвер из книги Миллингтона (см. раздел 4.4). Это определяет поведение стопок, сна и стоимость кадра.

Цель сборки: `USE_PHYSICS_3D` по умолчанию `ON` (`cmake/Physics3D.cmake:8`). Ядро собирается статической библиотекой `ikigai_physics3d` (`cmake/Physics3D.cmake:10-45`), которая тянет `ikigai_collision3d`, `ikigai_json_serde` и (приватно) `earcut` для разрушения; приложение исключает эти `.cpp` из своих источников (`cmake/Physics3D.cmake:47-113`). Исходники модулей перечислены явными манифестами (`cmake/modules/physicsModule.cmake:3-26`). При `OFF` сцена, содержащая 3D физические компоненты, отвергается при чтении объекта сцены: проверка `validatePhysicsFeatures` в `src/engine/sceneModule/sceneObjectDescriptor.cpp:78-90` (раньше жила в удалённом `physicsModule/features.h`).

## 2. Место в архитектуре

```mermaid
flowchart TD
    app["App::update<br/>fixed-цикл"] --> scene["Scene::simulateFixedStep<br/>stepPhysics3D"]
    scene --> phase["SystemPhase::Physics3D<br/>(runScheduledPhase)"]
    phase --> sys["Physics3D.Step -> Physics3DSystem::onFixedUpdate<br/>synchronize + step + write-back"]
    sys --> world["PhysicWorld<br/>(shared_ptr)"]
    world --> pipe["CollisionPipeline<br/>broadPhase / narrowPhase / neighbors"]
    world --> res["ContactResolver<br/>(Миллингтон)"]
    world --> js["rigidJointSolver"]
    world --> part["stepParticles<br/>XPBD / PBF"]
    pipe --> coll["collisionModule<br/>(E6.2)"]
    scene --> destr["DestructionSystem / RagdollSystem<br/>before/afterPhysics"]
    world -. impacts .-> destr
    sys --> tr["Transform (write-back)"]
```

Слоистость заявлена в самом заголовке: «ECS and rendering consume handles and snapshots only» (`src/engine/physicsModule/physicWorld.h:2`). ECS знает мир только через `Id` и `Physics3DLease`.

Владение миром изменилось: `Physics3DSystem` больше не создаётся и не вызывается сценой напрямую. Каждая сцена владеет интеграцией `SceneSimulation` (`src/engine/sceneModule/sceneSimulation.h:41-65`); движковая реализация `EngineSceneSimulation` лениво создаёт `Physics3DSystem` в `physics3d(scene)` (`src/engine/coreModule/ecs/sceneSimulationHost.cpp:222-228`), а мир можно подменить фабрикой `PhysicsFactories::physics3d` (`src/engine/sceneModule/sceneSimulation.h:24-31`, `src/engine/coreModule/ecs/sceneSimulationHost.cpp:208-220`: после создания мира фабрики менять нельзя). Порядок физических стадий задан узлами планировщика ECS, а не вызовами в `Scene` (см. 4.1).

## 3. Основные типы

| Тип | Файл:строки | Роль |
|---|---|---|
| `BodyDef` / `Body : RigidBody` | `src/engine/physicsModule/physicWorld.h:26-45` | Определение тела / тело мира (static или dynamic, layer/mask, трение, упругость) |
| `RigidBody` | `src/engine/physicsModule/body.h`, `src/engine/physicsModule/body.cpp:60-115` | Состояние и интегратор (полунеявный Эйлер), сон |
| `SoftBodyDef`, `ClothDef`, `FluidDef`, `AttachmentDef` | `src/engine/physicsModule/physicWorld.h:56-97` | Частицы: мягкое тело, ткань (флаг `cloth`), жидкость, привязка частицы к телу |
| `Settings` | `src/engine/physicsModule/physicWorld.h:98-103` | Гравитация, `cellSize`, подшаги, итерации, бюджет контактов |
| `PhysicWorld` | `src/engine/physicsModule/physicWorld.h:115-218` | Мир: создание/удаление, силы, `step` |
| `ContactBudgetExceeded` | `src/engine/physicsModule/physicWorld.h:109-114` | Исключение переполнения буфера контактов |
| `TickCheckpoint` | `src/engine/physicsModule/physicWorld.cpp:30-138` | Снимок изменяемого состояния для отката тика |
| `Contact`, `ContactResolver` | `src/engine/physicsModule/contacts.h:10-107` | Контакт и резолвер Миллингтона |
| `RigidJointDef`, `RigidJoint` | `src/engine/physicsModule/rigidJoint.h:8-27` | Hinge / ConeTwist с лимитами swing/twist |
| `ImpactEvent` | `src/engine/physicsModule/impactEvent.h` | Сводка удара пары тел (для разрушения) |
| `DebugDraw` | `src/engine/physicsModule/physicWorld.h:104-108` | Колбэки линий, сфер, треугольников |
| `CollisionPipeline` | `src/engine/physicsModule/collisionPipeline.h:14`, `src/engine/physicsCommon/collisionPipeline.h:5-15` | Три стратегии: broadPhase (по умолчанию `GridIndex`), narrowPhase, neighbors |
| `Capsule`, `sweep`, `raycast`, `Motor` | `src/engine/physicsModule/characterMotor.h:8-127`, `src/engine/physicsModule/characterQueries.cpp:124-152` | Запросы для контроллера персонажа |
| `Physics3DLease` | `src/engine/coreModule/ecs/components/physics3dLease.h:7-32` | RAII-handle компонента на объект мира |
| `Physics3DSystem` | `src/engine/coreModule/ecs/systems/physics3dSystem.h:10-30`, `src/engine/coreModule/ecs/systems/physics3dSystem.cpp:19-47`, `src/engine/coreModule/ecs/systems/physics3dSystem.cpp:158-388` | Синхронизация компонентов, шаг, write-back |
| `SceneSimulation`, `PhysicsFactories`, `PhysicsDebugState` | `src/engine/sceneModule/sceneSimulation.h:24-65` | Владелец мира сцены, фабрики мира, срез состояния для отладочного окна редактора |

### Settings и значения по умолчанию

```cpp
// src/engine/physicsModule/physicWorld.h:98-103
struct Settings {
	Vec3 gravity { 0, -9.81f, 0 };
	float cellSize = 2;
	int substeps = 2, velocityIterations = 12, positionIterations = 12, particleIterations = 6;
	unsigned maximumContacts = 1024;
};
```

`step` проверяет их: `dt` конечен и положителен, `substeps` в 1..128, все счётчики итераций > 0, `maximumContacts` в 1..1048576 (`src/engine/physicsModule/physicWorld.cpp:582-585`). Конструктор принимает ёмкость буфера контактов и `capacity()` отвергает 0 и значения выше 1048576 (`:24-27`, `:143-161`).

### Значения по умолчанию тела

`BodyDef`: `mass = 1`, `friction = 0.5`, `restitution = 0.1`, `linearDamping = angularDamping = 0.05`, `layer = 1`, `mask = ~0u`, `allowSleep = true` (`physicWorld.h:26-37`). `createBody` валидирует конечность, `mass > 0`, `0 <= restitution <= 1` (`physicWorld.cpp:197-204`) и записывает затухание как `exp(-d)` (`:265`).

!!! warning "Ограничения формы"
    Выпуклое тело обязано быть центрировано в центре масс (`require(... center.magnitude() < 1e-3f)`, `physicWorld.cpp:213-215`). Динамический compound требует явный тензор инерции на единицу массы: симметричный и положительно определённый, обращается в `double` (`:216-250`). В `createBody` поддерживаются только Sphere, Box, Convex, Compound (`:205-207`).

## 4. Потоки данных и последовательности вызовов

### 4.1 Фиксированный шаг и порядок в приложении

Накопитель и цикл `while (acc >= fixedDt && fixedSteps < 8)` находятся в приложении, а не в физике (`src/engine/coreModule/core/app.cpp:204-228`; подробности - [app-lifecycle](../core/app-lifecycle.md)). Каждый фиксированный шаг вызывает `Scene::simulateFixedStep`, которая выполняет стадию `FixedUpdate`, затем `stepPhysics3D(dt, false)` и `stepPhysics2D` (`src/engine/sceneModule/scene.cpp:201-215`). `PhysicWorld::step(dt)` ничего не накапливает: он делает ровно один тик, разбитый на подшаги. Метод `startFrame()` пуст, его комментарий про «accumulator lifetime» (`physicWorld.h:187`) вводит в заблуждение.

```mermaid
sequenceDiagram
    autonumber
    participant A as App::update
    participant S as Scene::stepPhysics3D
    participant D as Destruction / Ragdoll
    participant P as Physics3DSystem
    participant W as PhysicWorld
    A->>S: simulateFixedStep(fixedDt)
    S->>D: runScheduledPhase(Physics3D): Destruction.BeforePhysics, Ragdoll.BeforePhysics (если physics3dWillStep)
    S->>P: Physics3D.Step -> onFixedUpdate(world, commands, dt)
    P->>P: synchronize компонентов (leases)
    P->>W: step(dt)
    W->>W: capture checkpoint, advance(dt)
    alt ContactBudgetExceeded
        W->>W: restore checkpoint
        W-->>P: throw
        P->>P: paused = true, LOG_ERROR
    else успех
        P->>P: write-back в Transform
        S->>D: afterPhysics (если lastStepSucceeded)
    end
```

Опорные места: `src/engine/sceneModule/scene.cpp:78-89` (`stepPhysics3D`: `physics3d()` + `runScheduledPhase(SystemPhase::Physics3D, dt)`), узлы стадии `Physics3D` с явным порядком `runAfter` в `src/engine/coreModule/ecs/sceneSimulationHost.cpp:165-191` (`Destruction.BeforePhysics` -> `Ragdoll.BeforePhysics` -> `Physics3D.Step` -> `Ragdoll.AfterPhysics` -> `Destruction.AfterPhysics`), `src/engine/coreModule/ecs/systems/physics3dSystem.cpp:354-388`. До- и после-физические узлы выполняются только если шаг действительно состоится: `physics3dWillStep() = !paused || singleStep` (`src/engine/coreModule/ecs/sceneSimulationHost.cpp:229-231`), а after-узлы дополнительно требуют `lastStepSucceeded()` (`src/engine/coreModule/ecs/sceneSimulationHost.cpp:181-190`).

### 4.2 Порядок `advance`

`step` (`physicWorld.cpp:581-600`) валидирует настройки и поля сил, делает `capture` в `TickCheckpoint`, вызывает `advance(dt)`, при `ContactBudgetExceeded` восстанавливает снимок и пробрасывает исключение; `++mTick` происходит только при успехе. Сам `advance` (`:601-668`):

1. Очистить `mImpacts`, перенести аккумуляторы унаследованного `RigidBody` в `force`/`torque` (`:602-609`).
2. `h = dt / substeps`. Для каждого подшага (`:610-663`):
   1. Для каждого динамического тела: суммировать силы полей (`forces.fields()`), записать ускорение `gravity * gravityScale + extraAcceleration` и вызвать `b.integrate(h)` (`:612-637`).
   2. Если шарниров нет - `solveRigid(h)` (`:638-640`).
   3. Иначе: `warmStartJoint` для всех, затем `max(velocityIterations, positionIterations)` итераций; на каждой - скоростное и позиционное решение шарниров, затем `solveRigid(h, true)` (`:641-660`).
   4. `stepParticles(h)`, `mTime += h` (`:661-662`).
3. Обнулить `force` и `torque` тел (`:664-667`).

!!! info "Вывод"
    При наличии шарниров `solveRigid` (а с ним `refreshBroadPhase`, `pairs`, narrowphase всех пар) выполняется до `max(12,12) = 12` раз за подшаг, то есть до 24 раз за тик при настройках по умолчанию. Мир без шарниров делает один проход на подшаг. Оценка стоимости из кода (`:638-660`), не измерение.

### 4.3 Интегратор

`RigidBody::integrate` (`src/engine/physicsModule/body.cpp:60-115`) - полунеявный Эйлер: `v += a*h` (`:76`), `ω += I⁻¹ τ h` (`:79`), затем затухание `v *= pow(damping, h)` (`:82-83`), `x += v h` (`:88`), `q += ½ (ω, 0) q h` через `addScaledVector` и нормализация в `calculateDerivedData` (`:92-96`). Ориентация обновляется первым порядком по малому углу и затем нормируется.

Подробности схемы - в уроке [integrators](../../course/c6-simulation/integrators.md).

### 4.4 Контакты: `solveRigid` и резолвер Миллингтона

`solveRigid` (`physicWorld.cpp:497-580`):

1. `refreshBroadPhase()` - `reset(cellSize)` и `upsert` AABB каждого тела (`:302-308`). Инкрементального обновления нет.
2. `broadPhase->pairs`, канонизация и дедупликация (`:499-501`, `src/engine/physicsCommon/collisionPipeline.h:16-23`).
3. Фильтры: static-static, `layer/mask`, исключения шарниров `collisionEnabled`, пересечение AABB (`:509-514`).
4. Compound: отсев пар листьев по AABB листьев (`:517-533`).
5. `detect` на пару листьев: `Unsupported` приводит к исключению, манифолд проверяется на конечность, единичную нормаль и `count <= 4` (`:165-184`).
6. Контакты пишутся в `mContacts`; превышение `maximumContacts` бросает `ContactBudgetExceeded` (`:535-538`). Нормаль инвертируется (`-manifold.normal`, «legacy solver uses B-to-A», `:546`).
7. `mResolver.setIterations(...)` (`1/1` при `jointIteration`, иначе из `Settings`) и `resolveContacts` (`:554-555`).
8. Сводка `ImpactEvent` по парам с `normalImpulse > 0` (`:557-576`) и `calculateDerivedData` всех тел (`:577-579`).

Сам резолвер (`src/engine/physicsModule/contacts.cpp:462-479`) делает три фазы: `prepareContacts`, `adjustPositions`, `adjustVelocities`. Позиции решаются **до** скоростей.

```cpp
// src/engine/physicsModule/contacts.cpp:472-478
prepareContacts(contacts, numContacts, duration);

// Resolve the interpenetration problems with the contacts.
adjustPositions(contacts, numContacts, duration);

// Resolve the velocity problems with the contacts.
adjustVelocities(contacts, numContacts, duration);
```

- **`adjustVelocities`** (`:490-540`): на каждой итерации линейным поиском выбирается контакт с максимальным `desiredDeltaVelocity > velocityEpsilon (0.01)`, применяется импульс, затем скорости всех контактов, делящих тело, пересчитываются. Нет подходящего контакта - выход из цикла.
- **`adjustPositions`** (`:542-593`): выбирается контакт с максимальным `penetration > positionEpsilon (0.01)`, тела раздвигаются пропорционально обратной инерции; затем обновляется проникновение у соседей.
- **Трение**: полная матрица 3x3 в базисе контакта, обращается матрица `deltaVelocity`; если касательный импульс превышает `μ * нормальный`, применяется динамическое трение (`:254-322`).
- **Упругость**: ниже порога закрытия 0,25 м/с отскок обнуляется (`velocityLimit`, `:119`, `:134-136`).
- **Ограничение вращения при раздвижке**: `angularLimit = 0.2` (`:325`, `:376-387`).
- Накопленный нормальный импульс контакта считается в `applyVelocityChange` (`:195`) и затем используется для `ImpactEvent`.

!!! abstract "Теория"
    Резолвер «worst-first» описан в Ian Millington, *Game Physics Engine Development* (2nd ed., Morgan Kaufmann, 2010), гл. «Contact resolution». Он итеративен и локален; стандарт индустрии - sequential impulses с накоплением и зажимом (Erin Catto, «Iterative Dynamics With Temporal Coherence», GDC 2005). См. урок [contact-resolution](../../course/c6-simulation/contact-resolution.md) и вики-концепт `millington-contact-resolver`.

!!! info "Вывод"
    Стоимость фазы - `O(iterations x contacts)` потому что каждая итерация сканирует все контакты и затем все пары «контакт-тело» для обновления (`contacts.cpp:498-505`, `:519-537`). Контакты пересобираются с нуля на каждый подшаг: прогрева (warm starting) и персистентности между кадрами нет. Устойчивость стопок достигается подшагами и числом итераций.

### 4.5 Шарниры

`RigidJointDef` (`rigidJoint.h:8-22`) задаёт два тела, якоря, кадры, вид (`Hinge`, `ConeTwist`), `swingLimit`, `twistMin/Max`, `damping`, `collideConnected`. `validate` отсеивает нулевые и совпадающие тела, неединичные кватернионы, `swingLimit >= PI` и т.д. (`rigidJoint.cpp:13-20`). Ось X шарнира - ось hinge/twist (`rigidJoint.h:7`).

Решатель (`src/engine/physicsModule/rigidJointSolver.cpp`):

- `warmStartJoint` (`:50-57`): накопленный `anchorImpulse` затухает с коэффициентом `0.75 * ratio` и только если `dt/previousStep` в `[0.5, 2]`, иначе обнуляется; затем применяется к телам.
- `solveJointVelocity` (`:58-95`): три линейные оси (импульс гасит относительную скорость якоря, без bias) и три угловые оси кадра A. Для угловых осей, если ось «заперта» (hinge, либо `twistMin == twistMax`) или предел нарушен и скорость его углубляет, гасится вся относительная скорость; иначе только доля `damping`. К этому добавляется bias `clamp(0.1 * error / dt, -2, 2)` (`:85-91`).
- `solveJointPosition` (`:96-124`): позиционная коррекция - линейная `clamp(0.7 * err, -0.1, 0.1)`, угловая `clamp(0.5 * err, -0.1, 0.1)`; вращение за одну коррекцию ограничено 0,2 рад (`turn`, `:12-20`).
- Угловая ошибка (`jointAngularError`, `rigidJoint.cpp:21-37`) раскладывает относительный кватернион на twist вокруг X и swing; превышение swing считается относительно `swingLimit` (0 для hinge).

Ссылка на теорию: урок [joints](../../course/c6-simulation/joints.md).

### 4.6 Сон и пробуждение

Сон реализован в `RigidBody`: скользящее среднее `motion = bias*motion + (1-bias)*(v² + ω²)` с `bias = 0.5^h`; ниже `SLEEP_EPS = 0.3` тело засыпает, выше `10*SLEEP_EPS` значение усекается (`body.cpp:101-113`, `src/engine/mathModule/math.h:26`). `setAwake(true)` выставляет `motion = 2*SLEEP_EPS` (`body.cpp:379-385`).

`PhysicWorld::wake(id)` (`physicWorld.cpp:420-455`) обходит граф: из тела по шарнирам и по контактам **последнего** тика; статические тела, кроме исходного, не распространяют пробуждение. `applyForce`, `applyImpulse`, `teleport`, `setVelocity`, создание и удаление шарниров вызывают `wake`. Внутри резолвера `matchAwakeState` будит спящее тело, касающееся бодрствующего (`contacts.cpp:24-42`).

### 4.7 Broadphase

Стратегия выбирается в `CollisionPipeline` (`src/engine/physicsCommon/collisionPipeline.h:5-15`): по умолчанию `GridIndex` с `cellSize = 2` (`physicWorld.h:100`). Доступны `BvhIndex` и `BruteForceIndex` (`src/engine/physicsModule/collisionPipeline.h:14`, псевдонимы рядом). Реализации - в `src/engine/utilsModule/spatial/` и описаны в [spatial](../foundation/spatial.md). Так как мир каждый раз делает `reset` и полный `upsert` (`physicWorld.cpp:302-308`), смена индекса меняет стоимость построения, но не архитектуру.

## 5. Жизненный цикл ключевых объектов

- **Тело**: `createBody` -> запись в `std::map<Id, Body>` (`physicWorld.cpp:283`). `Id` монотонен (`mNextId++`, `:251`). `destroyBody` (`:366-392`) будит соседей, удаляет из broadphase, снимает привязки, шарниры и поля, убирает контакты тела из текущего буфера.
- **Партия тел**: `createBodies` создаёт кандидатов атомарно: при исключении все созданные откатываются (`:286-301`).
- **Шарнир**: `createJoint` требует существующие тела и хотя бы одно динамическое (`:319-323`); счётчик исключений столкновений ведётся в `mJointCollisionExclusions` (`:328-330`).
- **Transactional tick**: `TickCheckpoint` создаётся лениво и переиспользует память. `capture` (`:63-105`) копирует `RigidBody` каждого тела (и `force`, `torque`), импульсы и `previousStep` шарниров, текущие контакты, `mImpacts`, `mTime`. Состояния soft/fluid/attachments сохраняются только при `substeps > 1` с обоснованием в комментарии: при одном подшаге частицы решаются после твёрдых контактов и не успевают измениться до переполнения (`:75-100`). `restore` (`:107-137`) копирует состояние обратно *в те же* узлы `std::map` и векторы, чтобы не инвалидировать указатели в контактах, затем `refreshBroadPhase()`.
- **Очистка**: `clear()` сбрасывает всё, включая чекпойнт и поля (`:405-419`).

!!! bug "Подозрение"
    Откат срабатывает только для `ContactBudgetExceeded` (`physicWorld.cpp:595-598`). Другие исключения внутри `advance` (`Invalid 3D collision manifold`, `Broad phase returned unknown proxy`, `detect`, `:165-184`, `:505`) пробрасываются без восстановления, и мир остаётся частично продвинутым; `++mTick` при этом не выполняется. Намерение не проверялось.

!!! bug "Подозрение"
    `ContactResolver(unsigned velocityIterations, unsigned positionIterations, ...)` вызывает `setIterations(velocityIterations)` и теряет `positionIterations` (`src/engine/physicsModule/contacts.cpp:443-446`). В мире этот конструктор не используется: `solveRigid` явно вызывает `setIterations(v, p)` каждый раз (`physicWorld.cpp:555`), а мир создаёт резолвер однопараметрическим конструктором (`:145`, `:155`).

### 4.8 Подозрения по решателю и симуляции (код, не замеры)

!!! bug "Подозрение"
    **Подтверждено чтением:** конструктор `ContactResolver(v, p, ...)` вызывает `setIterations(v)` и теряет `p` (`src/engine/physicsModule/contacts.cpp:L443-L446`); в мире это безвредно, потому что `solveRigid` явно вызывает `setIterations(v, p)` (`src/engine/physicsModule/physicWorld.cpp:L554`).

!!! bug "Подозрение"
    **Нет гироскопического члена.** `RigidBody::integrate` считает угловое ускорение только как `I^-1 * torque` (`src/engine/physicsModule/body.cpp:L60-L72`), без \( \omega 	imes I\omega \). Для несимметричных тел (длинный стержень, вращающийся вокруг не главной оси) прецессия не воспроизводится, это допущение книги Миллингтона.

!!! bug "Подозрение"
    **Метрика сна смешивает единицы.** `currentMotion = v·v + ω·ω` складывает м²/с² и рад²/с² (`src/engine/physicsModule/body.cpp:L101-L106`), порог `SLEEP_EPS = 0.3` общий. Для длинных тел одна и та же угловая скорость даёт разную линейную скорость концов, а порог не масштабируется по размеру.

!!! bug "Подозрение"
    **«Итерация» резолвера - один импульс.** В `adjustVelocities` каждая итерация применяет импульс к **одному** худшему контакту (`src/engine/physicsModule/contacts.cpp:L490-L540`), поэтому при `velocityIterations = 12` за подшаг выполняется не более 12 импульсов независимо от числа контактов; сцена из сотен контактов не сойдётся за такое число. Это чтение, не измерение. Дополнительно `solveRigid` не проверяет сон тел (экономия сна - только в `integrate`), а `box-box` возвращает один контакт на пару (`src/engine/physicsModule/narrowPhase.cpp:L335-L345`), поэтому плоская стопка опирается на единственную точку и держится на подшагах.

!!! bug "Подозрение"
    **Допуск проникновения.** В 3D `positionEpsilon = 0.01` (1 см, `src/engine/physicsModule/contacts.h:L84-L87`), в 2D `contactSlop = 0.003` (3 мм, `src/engine/physics2dModule/physics2d.h:L116`), то есть при одинаковой геометрии 3D оставляет тела проникшими втрое глубже. Заметно на малых объектах.

!!! bug "Подозрение"
    **PBF-жидкость в 3D проще, чем в 2D.** В 3D нет искусственного давления (анти-кластеризации) и ограничения смещения `h/4`, которые есть в 2D (`src/engine/physics2dModule/particles.cpp:L262-L274`; 3D-цикл - `src/engine/physicsModule/particles.cpp:L412-L437`): жидкость может слипаться на свободной поверхности и получать большие поправки при плотных контактах.

## 6. Практические примеры

### 6.1 Мир напрямую

Из кода видно API создания (`src/engine/physicsModule/physicWorld.h:128-186`). Минимальная сборка сцены (набросок по сигнатурам, не из репозитория):

```cpp
PHYSICS::World world;                       // Settings по умолчанию
PHYSICS::BodyDef ground;
ground.type = PHYSICS::BodyType::Static;
ground.shape = PHYSICS::Shape::box({ 20, 0.5f, 20 });
world.createBody(ground);
PHYSICS::BodyDef ball;
ball.shape = PHYSICS::Shape::sphere(0.5f);
ball.position = { 0, 5, 0 };
auto id = world.createBody(ball);
world.step(1.0f / 50.0f);                   // может бросить ContactBudgetExceeded
auto p = world.body(id)->getPosition();
```

!!! warning "Не подтверждено"
    Фрагмент выше составлен по заголовку и не компилировался. В `testModule/` есть модульные тесты `testModule/unit/physics/main.cpp` (твёрдые тела `basics` и шарнир `hinge`; зарегистрированы в `testModule/CMakeLists.txt:L138-L139`), а также `testModule/unit/physics2d/main.cpp` для 2D; тестов soft body, cloth, fluid и разрушения нет. Других обращений к `PhysicWorld`/`PHYSICS::World` вне `src/engine` - только скрипты `utils/tests/create_physics_demos.py` и `utils/tests/validate_physics_demos.py`, которые работают со сценами, а не с C++ API).

### 6.2 Деформируемые объекты (XPBD / PBF)

Реализация - `src/engine/physicsModule/particles.cpp`, `PhysicWorld::stepParticles` (`:286-694`). Общая математика ограничений - `src/engine/physicsCommon/constraints.h:12-32`:

```cpp
// src/engine/physicsCommon/constraints.h:13-20
inline float multiplier(float error, float weightedGradient, float compliance, float dt, float& lambda) {
	float alpha = compliance / (dt * dt);
	if (weightedGradient < 1e-12f)
		return 0;
	float delta = (-error - alpha * lambda) / (weightedGradient + alpha);
	lambda += delta;
	return delta;
}
```

Порядок внутри одного подшага (`h`):

1. Для каждого soft-тела обнулить `linkLambda`/`volumeLambda` (`:293-295`). Лямбды живут один подшаг.
2. Ветер на ткань считается по треугольникам: нагрузка пропорциональна проекции площади `|v·n|/|v| * 2A/6`, раздаётся трём вершинам (`:297-319`). Направление нагрузки - **вдоль относительного потока** (`full * (|full·n| / speed * 2A/6)`), а не вдоль нормали, как в «давлении» на полотно: нормальная составляющая не выделяется.
3. Предсказание: `v = (v + (g + F/m) h) / (1 + damping h)`, `x += v h`, предыдущее положение сохраняется; частицы с `inverseMass == 0` закреплены (`:321-338`).
4. `particleIterations` (по умолчанию 6) раз (`:368`): distance-связи со сложением податливости связи и тела (`:369-374`); тетраэдральные ограничения объёма XPBD (`:375-391`); жидкость PBF (`:393-436`); контакты частица-частица, частица-треугольник и ребро-ребро; привязки `solveAttachments`; проекция частиц на твёрдые тела с трением (`:641-658`).
5. Скорость пересчитывается как `(x - previous) / h`; для жидкости применяется XSPH-подобная вязкость (`:660-693`).

Ткань создаёт `createCloth` (`:116-163`): сетка частиц, structural/shear/bend связи, верхняя строка закреплена (`pinTop`). Рендер поверхности - `src/engine/renderModule/physics/deformableRenderer.cpp`.

Подробнее о математике - вики-концепт `xpbd-constraints` и уроки [xpbd](../../course/c6-simulation/xpbd.md), [pbf-fluids](../../course/c6-simulation/pbf-fluids.md).

!!! warning "Особенности жидкости"
    Параметры плотности берутся у первой жидкости (`mFluids.begin()->second`, `src/engine/physicsModule/particles.cpp:L394`, `:672`), и это безопасно: `createFluid` отвергает жидкость, чьи `smoothingRadius`, `particleMass`, `restDensity`, `viscosity` или `relaxation` отличаются от уже созданных (`This world supports one interacting fluid material`, `src/engine/physicsModule/particles.cpp:L170-L174`). Мир поддерживает ровно один материал жидкости (несколько эмиттеров допустимы). Ядро - poly6 (`:76-79`); функция `gradient` - это градиент poly6 (`(h²-r²)²`, `:80-83`), а не spiky, как предполагал отчёт. Частицы жидкости между собой не сталкиваются в общем проходе контактов (`:452-454`): их разводит только плотностное ограничение.

### 6.3 Запросы персонажа

`characterMotor.h` / `characterQueries.cpp` - запросы без динамического тела: вертикальная капсула (отрезок + радиус), `sweep` по консервативному продвижению до 48 итераций с шагом `(gap - skin) / closing` (`characterQueries.cpp:87-108`), `raycast` как sweep с радиусом 0 (`:150-152`).

!!! info "Вывод"
    `sweep` и `overlaps` перебирают **все** тела мира (`for (const auto& [id, body] : world.bodies())`, `characterQueries.cpp:127-138`, `:143-148`) без обращения к broadphase. Для сцен с тысячами тел это линейная стоимость на каждый запрос.

### 6.4 ECS-интеграция

`Physics3DSystem::onFixedUpdate` на каждом тике сначала синхронизирует компоненты. `synchronize` (`src/engine/coreModule/ecs/systems/physics3dSystem.cpp:19-47`) сериализует дескриптор компонента в JSON-строку `signature`; если подпись изменилась, мир другой или объект исчез, старый lease сбрасывается и создаётся новый через `create()`.

```cpp
// src/engine/coreModule/ecs/components/physics3dLease.h:13-20
~Physics3DLease() {
	if (!id)
		return;
	if (auto w = world.lock())
		switch (kind) {
		case Kind::Body:
			w->destroyBody(id);
			break;
```

Деструктор lease снимает объект из мира; мир хранится по `weak_ptr`, поэтому порядок разрушения безопасен. На один объект допускается ровно один из rigid/soft/cloth/fluid компонентов (`src/engine/coreModule/ecs/systems/physics3dSystem.cpp:229-231`).

После `step` динамические тела записываются в `Transform` (`:369-376`); для унаследованного `PhysicsComponent` тело копируется обратно в компонент (`:377-388`). При `ContactBudgetExceeded` система ставит `paused = true`, логирует `required/limit` и выходит без write-back (`:354-366`). Пользователь снимает паузу, изменив бюджет или плотность сцены.

### 6.5 Отладочная отрисовка

`PhysicWorld::debugDraw` (`physicWorld.cpp:669-735`) принимает три колбэка и рисует шарниры (линия якорей и локальные оси), рёбра/сферы/рёбра боксов тел, связи/треугольники/частицы soft и сферы жидкости. Окно «3D Physics» больше не часть системы ECS: код ImGui удалён из `Physics3DSystem` и живёт в редакторском модуле. `EDITOR::DrawPhysicsDebug(scene)` (`src/engine/editorModule/physicsDebugWindow.cpp:124-139`, вызывается из `App::preUpdate`, `src/engine/coreModule/core/app.cpp:170-174`) берёт у сцены срез `PhysicsDebugState` (мир + ссылки на `paused`/`singleStep`) через `SceneSimulation::physics3dDebug()` (`src/engine/sceneModule/sceneSimulation.h:55-57`, `src/engine/coreModule/ecs/sceneSimulationHost.cpp:243-250`) и рисует ортографический предпросмотр с кнопками Paused, Step, Reset (`src/engine/editorModule/physicsDebugWindow.cpp:19-58`). Ядро и ECS-система не зависят от ImGui.

## 7. Конфигурация

| Параметр | Где | По умолчанию |
|---|---|---|
| `USE_PHYSICS_3D` | `cmake/Physics3D.cmake:8` | `ON` |
| `Settings::substeps` | `physicWorld.h:101` | 2 |
| `velocityIterations`, `positionIterations` | `physicWorld.h:101` | 12, 12 |
| `particleIterations` | `physicWorld.h:101` | 6 |
| `maximumContacts` | `physicWorld.h:102` | 1024 (макс. 1048576) |
| `cellSize` | `physicWorld.h:100` | 2 |
| Фиксированный шаг приложения | `src/engine/utilsModule/time/time.h:38` | 1/50 с |
| `SLEEP_EPS` | `src/engine/mathModule/math.h:26` | 0,3 |

Настройки мира не читаются из JSON напрямую в ядре; компоненты ECS задают поля тел через дескрипторы (`src/engine/coreModule/ecs/systems/physics3dSystem.cpp:265-284`). Типизированный блок настроек симуляции сцены сейчас один и относится к разрушению: верхнеуровневый ключ `Destruction` документа сцены читается в `DESTRUCTION::RuntimeSettings` через serdepp-дескриптор с `default_` и проверяется `validate()` (`src/engine/sceneModule/sceneManager.cpp:36-45`, `src/engine/destructionModule/destructionRuntimeSettings.h:8-34`, `src/engine/coreModule/ecs/sceneSimulationHost.cpp:89-92`); см. [destruction](destruction.md). Физические `Settings` мира (`gravity`, `substeps`, `maximumContacts`...) из файла сцены не читаются: изменить их можно фабрикой `PhysicsFactories::physics3d`, возвращающей настроенный `PhysicWorld`, или прямой записью в `world.settings`.

## 8. Ограничения и типичные ошибки

- **Хранилище `std::map<Id,...>`** (`physicWorld.h:197-208`): не cache-friendly, итерация и поиск по дереву.
- **Нет прогрева и персистентности контактов.** Манифолды строятся заново на каждый подшаг и каждую joint-итерацию.
- **Стоимость миров с шарнирами.** См. 4.2: полный broadphase+narrowphase до 12 раз за подшаг.
- **Переполнение контактов.** `maximumContacts = 1024` легко превысить плотной кучей; результат - откат тика и пауза физики в ECS, а не деградация.
- **`ImpactEvent` суммируется по подшагам и joint-итерациям** (`mImpactLookup` очищается раз в `advance`, `:602-603`, `:565-570`), поэтому `normalImpulse` - сумма за тик, а не за один подшаг.
- **Выпуклые тела должны быть центрированы в COM; динамические compound требуют тензор инерции** (раздел 3).
- **Один материал жидкости на мир.** Второй `createFluid` с другими параметрами бросает исключение (6.2); это ограничение, а не скрытая подмена параметров.
- **Нет масштабирования статического `Transform`:** для статических тел ECS телепортирует тело при изменении позы (`src/engine/coreModule/ecs/systems/physics3dSystem.cpp:294-299`), масштаб форм задаётся дескриптором.
- **Пропуск шагов при перегрузке.** Приложение отбрасывает целые шаги сверх 8 за кадр ([app-lifecycle](../core/app-lifecycle.md)).

### Статус унаследованного кода

- `src/engine/physicsModule/narrowPhase.h/.cpp` (`CollisionDetector`, `CollisionBox`, `CollisionSphere`): **не мёртвый код**. `physicWorld.h:7` включает `narrowPhase.h`, `cmake/Physics3D.cmake:22` компилирует `narrowPhase.cpp`, а `Physics3DSystem` использует `P::CollisionSphere`/`CollisionBox` для адаптера унаследованного `PhysicsComponent` (`src/engine/coreModule/ecs/systems/physics3dSystem.cpp:185-196`). Живой narrowphase мира - в `collisionModule` ([E6.2](collision.md)). Отчёт о том, что `narrowPhase.h` ссылается только `physicsComponent.h`, неполон.
- `src/engine/physicsModule/cloth/*` (прототип ткани): коммит `2415b934` («Remove the superseded cloth prototype») удалил файлы; каталог `src/engine/physicsModule/cloth/` остался пустым и не отслеживается git. Живая ткань - `createCloth` в `src/engine/physicsModule/particles.cpp:L116-L163`.
- `src/engine/physicsModule/forceGenerator.h/.cpp` (и пара `joint.h/.cpp`): других включений `forceGenerator.h` в `src/` нет, кроме собственного `.cpp` (`src/engine/physicsModule/forceGenerator.cpp:3`); в список источников библиотеки `ikigai_physics3d` (`cmake/Physics3D.cmake:19-26`) они не входят. Но они перечислены в явном манифесте модуля (`cmake/modules/physicsModule.cmake:12-13`, `:15-16`), поэтому компилируются в приложение, а при `USE_PHYSICS_3D=OFF` исключаются (`cmake/Physics3D.cmake:87-98`).

!!! warning "Не подтверждено"
    Нужны ли эти файлы платформенным сборкам и отражению, не проверялось. Удаление без явного выбора пользователя запрещено правилами проекта (`AGENTS.md`); проверьте регистрации и платформенные потребители до любого решения.

## 9. Связанные уроки курса

- [Интеграторы](../../course/c6-simulation/integrators.md) - полунеявный Эйлер, подшаги.
- [SAT-контакты](../../course/c6-simulation/sat-contacts.md) - как строятся манифолды.
- [Разрешение контактов](../../course/c6-simulation/contact-resolution.md) - резолвер Миллингтона против sequential impulses.
- [Шарниры](../../course/c6-simulation/joints.md) - лимиты swing/twist.
- [XPBD](../../course/c6-simulation/xpbd.md) и [PBF-жидкости](../../course/c6-simulation/pbf-fluids.md).
- [Игровой цикл](../../course/c1-architecture/game-loop.md) - accumulator и фиксированный шаг.
