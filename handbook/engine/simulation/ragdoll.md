---
title: Ragdoll
description: Пассивная симуляция, активный ragdoll, управление суставами, баланс, падение и восстановление
verified_at: ebeca4c9
---

# Ragdoll

## 1. Назначение и границы

Ragdoll превращает анимированного персонажа в набор твёрдых тел и суставов основного 3D-мира физики и возвращает результат симуляции как `Pose`. Страница описывает `RagdollDefinition`, `RagdollInstance` и `RagdollSystem`. Сама физика (тела, `ConeTwist`, `Hinge`) - в [E6.1](physics3d.md); базовые анимационные типы - в [анимации](animation.md). Весь модуль компилируется только при `USE_PHYSICS_3D` (`src/engine/ragdollModule/ragdollDefinition.h:L2`).

В `Animated` персонажем управляет аниматор. В `Active` мотор сохраняет управление перемещением,
а физические тела следуют за анимацией и реагируют на импульсы. В `Simulated` мотор уступает
управление физике. Состояние вычисляется по наличию симуляции и флагу `mActive`.
`src/engine/coreModule/ecs/components/ragdollComponent.cpp:L211-L216`,
`src/engine/coreModule/ecs/systems/ragdollSystem.cpp:L56-L83`,
`src/engine/coreModule/ecs/systems/characterSystem.cpp:L143-L144`.

`RagdollLoader` читает типизированный `RagdollDescriptor`, загружает скелет и компилирует определение.
При ошибке горячей перезагрузки сохраняется прежняя версия.
`src/engine/resourceModule/ragdollManager.cpp:L8-L23`,
`src/engine/resourceModule/ragdollManager.cpp:L30-L40`.

## 2. Место в архитектуре

```mermaid
flowchart TD
    json["ragdoll JSON (Version 1)"] --> def["RagdollDefinition::compile"]
    def --> inst["RagdollInstance (на персонажа)"]
    anim["SkeletalAnimationComponent"] -->|"поза + корень"| sys["RagdollSystem"]
    sys -->|"activate"| inst
    inst -->|"приводы, силы и импульсы"| world["PHYSICS::World: тела и суставы"]
    anim -->|"целевая поза"| inst
    world -->|"контакты и скорости"| balance["RagdollBalance"]
    balance -->|"коррекция стойки"| inst
    world -->|"capture"| inst
    inst -->|"setPoseOverride"| skel["SkeletalComponent"]
    skel --> render["skinningPose"]
```

## 3. Основные типы

| Тип | Файл:строки | Роль |
|---|---|---|
| `RagdollDescriptor` | `src/engine/ragdollModule/ragdollDefinition.h:L91-L113` | Типизированный serdepp-дескриптор: `Version`, `Skeleton`, `Pelvis`, `UnitsToMeters`, `Layer`, `Mask`, `Segments`, `Joints`, `FreezeOnRest` |
| `RagdollSegmentDescriptor` | `src/engine/ragdollModule/ragdollDefinition.h:L31-L60` | Кость, форма (`Box`/`Sphere`), смещение, поворот, масса, трение, веса приводов и физики |
| `RagdollJointDescriptor` | `src/engine/ragdollModule/ragdollDefinition.h:L61-L89` | Родитель, ребёнок, `Kind`, якоря, фреймы, пределы swing/twist, демпфирование |
| `RagdollDefinition` | `src/engine/ragdollModule/ragdollDefinition.h:L129-L136` | Скомпилированные сегменты, суставы, `boneSegments`, `pelvis` |
| `RagdollInstance` | `src/engine/ragdollModule/ragdollInstance.h:L39-L69` | Per-character состояние; `IAnimationPlayable` |
| `RagdollFrame` | `src/engine/ragdollModule/ragdollInstance.h:L34-L37` | Положение и поворот в мировом пространстве |
| `RagdollComponent` | `src/engine/coreModule/ecs/components/ragdollComponent.h:L10-L70` | Режимы, настройки, запросы на падение и восстановление |
| `RagdollSystem` | `src/engine/coreModule/ecs/systems/ragdollSystem.cpp:L56-L415` | `beforePhysics`, `afterPhysics`, `afterAnimation`, `update` |
| `ActiveRagdollSettings` | `src/engine/ragdollModule/ragdollInstance.h:L10-L32` | Частота, демпфирование, ограничения, порог падения, баланс |
| `RagdollBalance` | `src/engine/ragdollModule/ragdollBalance.cpp:L139-L257` | Планирование и выполнение шага для восстановления равновесия |

## 4. Потоки данных и последовательности вызовов

### 4.1 Компиляция определения

`RagdollDefinition::compile` (`src/engine/ragdollModule/ragdollDefinition.cpp:L19-L126`) бросает `std::invalid_argument` с префиксом `Ragdoll:` при нарушении проверок `require`:

- `Version == 1`; скелет от 1 до 128 суставов (`:L20-L22`); `UnitsToMeters` конечен и > 0 (`:L23`); сегменты непусты (`:L24`).
- Скелет копируется (`:L27`), чтобы привязка не менялась при замене ресурса загрузчиком.
- Порядок «родитель раньше ребёнка» и bind-поза: конечные значения, нормированный кватернион, единичный масштаб (допуск .001; `:L31-L38`).
- Сегменты: уникальное непустое имя, существующая кость, одна кость - один сегмент, конечные смещение/поворот, масса > 0, трение >= 0 (`:L39-L51`). Форма `Box` или `Sphere`, иначе ошибка (`:L58-L66`). Тела создаются с `restitution = 0`, `allowSleep = false`, слоями из дескриптора (`:L67-L72`). Веса `DriveWeight` и `PhysicsWeight` ограничены диапазоном [0, 1] (`:L49-L54`).
- `Pelvis` должен быть именем сегмента (`:L76-L77`).
- Суставы: `Parent != Child`, `Child != Pelvis`, у ребёнка единственный родитель (`:L79-L86`); тип `Hinge` или `ConeTwist` (`:L94-L108`); `joint.validate()` (`:L108`); родительская кость обязана быть скелетным предком дочерней (`:L109-L114`). Индексы тел `bodyA`/`bodyB` на этом этапе - заглушки `index + 1`, настоящие `Id` подставляются при активации (`:L88-L89`, `src/engine/ragdollModule/ragdollInstance.cpp:L89-L90`).
- Граф должен быть деревом с корнем в тазе: для каждого сегмента идёт подъём к тазу с проверкой циклов (`:L117-L124`).

### 4.2 Активация и наследование скорости

```mermaid
sequenceDiagram
    participant S as RagdollSystem::beforePhysics
    participant I as RagdollInstance::activate
    participant W as PHYSICS::World
    S->>S: проверки масштаба, Motor, отсутствие Physics3DComponent
    S->>I: activate(world, pose, root, prevPose, prevRoot, dt)
    I->>I: modelFrames (FK в модельном пространстве, метры)
    I->>W: createBody по сегментам (позиция/ориентация из позы)
    I->>I: скорость тела из двух позиций, угловая из дельты кватерниона
    I->>W: createJoint
    I-->>S: при исключении откат: destroyJoint, destroyBody
```

`RagdollInstance::activate` (`src/engine/ragdollModule/ragdollInstance.cpp:L53-L116`):

- Пропускает вызов, если уже симулируется (`:L55-L57`).
- `modelFrames` (`:L33-L52`) считает FK в модельном пространстве в метрах: `base.position + base.rotation * (key.translation * units)` и `normalize(base.rotation * key.rotation)` (`:L49`). Бросает исключение для нефинитных TRS, ненормированного кватерниона и масштаба кости, отличного от единицы (`:L34-L43`).
- Для каждого сегмента позиция тела: `root.position + root.rotation * (bone.position + bone.rotation * segment.offset)`; ориентация: `normalize(root.rotation * bone.rotation * segment.rotation)` (`:L77-L78`).
- Если переданы прошлая поза, прошлый корень и `dt > 0`, линейная скорость \( v = (x - x_{prev}) / \Delta t \) (`:L79-L82`), а угловая - из дельты ориентаций (`angularVelocity`, `:L14-L22`, применение `:L83`):

\[ \Delta q = q_{now}\, q_{prev}^{*},\qquad \omega = \frac{2\,\mathrm{atan2}(\lVert \vec{\Delta q}\rVert,\ \Delta q_w)}{\Delta t}\,\frac{\vec{\Delta q}}{\lVert \vec{\Delta q}\rVert} \]

где \( q^* \) - сопряжённый кватернион, \( \vec{\Delta q} \) - векторная часть. Перед этим знак дельты выравнивается так, чтобы \( \Delta q_w \ge 0 \) (кратчайший путь, `:L16-L18`). Так ragdoll наследует импульс анимации в момент активации. При длине векторной части до `1e-7` угловая скорость равна нулю (`:L19-L21`).

- После создания суставов запоминаются `mPelvisOffset` (разница таза и корня), текущие и предыдущие кадры тел, вызывается `interpolate(1)` (`:L102-L115`).
- Любое исключение откатывает созданные суставы и тела (`:L93-L101`).

### 4.3 Фиксированный шаг и интерполяция

В фазе `Physics3D` система вызывает `beforePhysics` перед реальным шагом, затем `afterPhysics`
после успешного шага. В `FinishFixedUpdate` после `SkeletalStateGraph.Update` вызывается
`afterAnimation`. Переменный `Ragdoll.Update` работает в `BeforeObjectUpdate`, его шаг
ограничен 0,1 с.
`src/engine/coreModule/ecs/sceneSimulationHost.cpp:L127-L133`,
`src/engine/coreModule/ecs/sceneSimulationHost.cpp:L182-L193`,
`src/engine/coreModule/ecs/sceneSimulationHost.cpp:L208-L222`.

1. `beforePhysics` проверяет совместимость скелетов. Для активации использует последнюю
   сохранённую позу, затем при её отсутствии текущий playable или bind-позу. При двух
   отсчётах доступны начальные скорости. Результат становится `PoseOverride`.
   `src/engine/coreModule/ecs/systems/ragdollSystem.cpp:L35-L54`,
   `src/engine/coreModule/ecs/systems/ragdollSystem.cpp:L231-L265`.
2. До расчёта приводов применяются накопленные импульсы. Демпфирование учитывает скорость
   после удара уже на этом шаге. `src/engine/coreModule/ecs/systems/ragdollSystem.cpp:L281-L325`.
3. `capture` переносит текущие кадры тел в предыдущие и считывает новые. При исчезновении
   тела симуляция сбрасывается. В `Active` система отслеживает ошибку позы, в `Simulated`
   переносит корень на основе положения таза или восстановления.
   `src/engine/ragdollModule/ragdollInstance.cpp:L172-L191`,
   `src/engine/coreModule/ecs/systems/ragdollSystem.cpp:L329-L369`.
4. `afterAnimation` сохраняет две последние позы и положения корня. Для инициализированного
   мотора используются стопы капсулы и курс. В пассивной симуляции без восстановления,
   приводов или смешивания этот этап пропускается.
   `src/engine/coreModule/ecs/systems/ragdollSystem.cpp:L20-L22`,
   `src/engine/coreModule/ecs/systems/ragdollSystem.cpp:L373-L395`.
5. `update` вызывает `interpolate(mRemainder / mFixedDt)`. Интерполяция ограничивает коэффициент
   диапазоном [0, 1], применяет Lerp и Slerp к кадрам тел и восстанавливает локальные ключи.
   У костей без сегмента сохраняется локальная опорная поза. После смешивания пересчитываются
   габариты. `src/engine/coreModule/ecs/systems/ragdollSystem.cpp:L397-L414`,
   `src/engine/ragdollModule/ragdollInstance.cpp:L412-L481`.

!!! abstract "Теория"
    Интерполяция состояния физики между фиксированными шагами для плавного рендера: Glenn Fiedler, "Fix Your Timestep!" (Gaffer on Games, 2004). Здесь `alpha = remainder / fixedDt`, как в классической схеме.

### 4.4 Приводы и активный ragdoll

`drive` получает целевую позу. Для каждого сустава он вычисляет желаемый относительный поворот
дочернего сегмента, ошибку относительно текущего положения и разность угловых скоростей.
`DriveFrequencyHz` и `DampingRatio` задают жёсткость и демпфирование. Момент ограничен `MaxTorque`
и масштабируется весом `DriveWeight`. Дочернее и родительское тела получают равные по величине
противоположные моменты. При нулевой частоте остаётся только обновление опорной позы и веса.
`src/engine/ragdollModule/ragdollInstance.cpp:L236-L288`.

`follow` в активной симуляции дополнительно прикладывает силу к каждому телу и выравнивающий
момент к тазу. Цель включает скорость, вычисленную по двум последовательным положениям.
Ускорение ограничено `Active.MaxAcceleration` с учётом веса сегмента. При быстром перемещении
корня вклад физики уменьшается. `src/engine/ragdollModule/ragdollInstance.cpp:L298-L371`.

!!! info "Вывод"
    `DriveWeight` влияет на поведение тел. `PhysicsWeight` определяет, какая часть физической
    позы попадёт на экран. Поэтому снижение `PhysicsWeight` может уменьшить видимую реакцию
    при неизменном импульсе.

При реакции на удар \(r\) итоговый вес физики равен \((b+(1-b)r)w\), где \(b\) — текущий
`mPhysicsBlend`, \(w\) — `PhysicsWeight` сегмента. При активном слежении длины конечностей
сохраняются из анимации. Импульс усиливает видимую реакцию и временно ослабляет привод.
`src/engine/ragdollModule/ragdollInstance.cpp:L268-L269`,
`src/engine/ragdollModule/ragdollInstance.cpp:L449-L462`,
`src/engine/ragdollModule/ragdollBalance.cpp:L56-L75`,
`src/engine/ragdollModule/ragdollBalance.cpp:L109-L128`.

### 4.5 Равновесие и падение

`Balance.Feet` задаёт две стопы с физическими сегментами и отдельными цепями по три сустава.
Для стоящего на земле персонажа вычисляется прогноз центра масс. Расстояние от прогноза
до отрезка между лодыжками уменьшается на `SupportRadius`. Если остаток достигает
`StepThreshold`, система проверяет доступность шага и опоры. При превышении двух
`MaxStep` попытка отклоняется. Первая нога ловит равновесие в фазе `Catch`, вторая догоняет её в `Gather`, затем следует `Settle`. Поза корректируется через IK.
`src/engine/ragdollModule/ragdollBalance.cpp:L24-L51`,
`src/engine/ragdollModule/ragdollBalance.cpp:L139-L174`,
`src/engine/ragdollModule/ragdollBalance.cpp:L182-L212`,
`src/engine/ragdollModule/ragdollBalance.cpp:L214-L257`,
`src/engine/ragdollModule/ragdollBalance.cpp:L334-L340`.

Порог падения измеряется по центру масс. Для сегмента \(i\) с массой \(m_i\), фактическим
положением \(x_i\) и целью \(g_i\) ошибка равна

\[
e=\frac{\left\|\sum_i m_i(x_i-g_i)\right\|}{\sum_i m_i}.
\]

Если \(e\) превышает `FallDistance` непрерывно в течение `FallDelay` и закончился льготный
интервал прыжка, система запрашивает падение. На следующем физическом шаге отключается
слежение, а тела сохраняют скорости и контакты.
`src/engine/ragdollModule/ragdollInstance.cpp:L382-L393`,
`src/engine/coreModule/ecs/systems/ragdollSystem.cpp:L269-L279`,
`src/engine/coreModule/ecs/systems/ragdollSystem.cpp:L338-L349`,
`src/engine/coreModule/ecs/systems/ragdollSystem.cpp:L163-L171`.

## 5. Жизненный цикл ключевых объектов

1. `Animated` накапливает историю поз. `StartSimulated` или `activate()` запрашивает
   симуляцию. Для `Active` нужна положительная `Active.FrequencyHz`, готовый мотор с владельцем
   `Motor` и хотя бы одна поза. `ActiveSecondsAfterImpulse` ограничивает время физической
   реакции после удара. При нуле слежение доступно постоянно.
   `src/engine/coreModule/ecs/systems/ragdollSystem.cpp:L95-L103`,
   `src/engine/coreModule/ecs/systems/ragdollSystem.cpp:L172-L205`.
2. В `Simulated` возможен пассивный режим и управление суставами через `DriveFrequencyHz`.
   При `FreezeOnRest` пассивный ragdoll может освободить тела и сохранить позу.
   Условие — опора на статическое тело, среднеквадратичная скорость ниже 0,23 м/с
   и накопленное время покоя 0,45 с. Скорость выше 0,85 м/с у одного сегмента сбрасывает
   таймер. При импульсе тела создаются снова.
   `src/engine/ragdollModule/ragdollInstance.cpp:L189-L234`,
   `src/engine/ragdollModule/ragdollInstance.cpp:L138-L151`,
   `src/engine/ragdollModule/ragdollInstance.cpp:L483-L493`.
3. `tryGetUp()` проверяет землю под тазом, наклон и свободное место для капсулы.
   Затем для каждого `GetUpClips` подбирает поворот вокруг вертикали по положениям
   сегментов относительно таза. Выбирает минимум суммы квадратов ошибок положения
   с поправкой за ориентацию таза.
   `src/engine/coreModule/ecs/components/ragdollComponent.cpp:L90-L150`.
4. `recoverAt` задаёт место, курс и длительность восстановления. Для клипа вставания
   первые `RecoveryBlend` секунд отводятся на переход от физики к клипу, последние —
   к текущей анимации. После завершения `release(true)` снимает override и возвращает
   управление мотору. `src/engine/coreModule/ecs/components/ragdollComponent.cpp:L72-L80`,
   `src/engine/coreModule/ecs/systems/ragdollSystem.cpp:L303-L325`,
   `src/engine/coreModule/ecs/systems/ragdollSystem.cpp:L351-L366`,
   `src/engine/coreModule/ecs/components/ragdollComponent.cpp:L220-L264`.
5. При замене совместимого ресурса симуляция сбрасывается на границе физического шага.
   При несовместимой замене прежнего пути сохраняется старое определение и записывается ошибка.
   `src/engine/coreModule/ecs/systems/ragdollSystem.cpp:L120-L160`.

## 6. Практические примеры

### Манекен с активным ragdoll

В `demo_third_person` сцена `active-ragdoll.json` связывает визуальный объект 4 с мотором
объекта 3. Путь определения в VFS — `/third-person/game-animation-sample/mannequin/mannequin.ragdoll.json`.
Первые строки определения задают таз, единицы и физическое тело массой 10 кг.
`assets_packs/demo_third_person/third-person/game-animation-sample/mannequin/active-ragdoll.json:L318-L322`,
`assets_packs/demo_third_person/third-person/game-animation-sample/mannequin/active-ragdoll.json:L400-L420`,
`assets_packs/demo_third_person/third-person/game-animation-sample/mannequin/mannequin.ragdoll.json:L1-L22`.

1. Откройте сцену в сборке с 3D-физикой, запустите симуляцию и включите `Character motion`
   в окне `3D Physics`. В `Active ragdoll` наблюдайте `Mass centre error` и `Outside support`.
2. Нажмите `Nudge (H)`. Команда передаёт импульс `(250, 0, 0)`, распределяемый по массам
   тел. В `Segment impulses` кнопки `+X` и `-X` действуют на отдельное тело. Сравните
   реакцию и счётчики `Steps` и `Blocked`.
3. Нажмите `Fall (G)` для явного запроса падения. В `Simulated` появится `Get up (G)`.
   При достаточном месте под капсулу движок выберет один из четырёх клипов вставания.
   Если персонаж остаётся лежать, проверьте точку опоры и пересечение капсулы с окружением.

`src/engine/editorModule/physicsDebugWindow.cpp:L303-L332`,
`src/engine/editorModule/physicsDebugWindow.cpp:L345-L361`,
`src/engine/ragdollModule/ragdollInstance.cpp:L395-L410`,
`src/engine/coreModule/ecs/components/ragdollComponent.cpp:L90-L113`.

!!! info "Вывод"
    В этой сцене `FallDistance = 0.32` и `FallDelay = 0.06`. При шаге 0,02 с и отсутствии
    льготного интервала три последовательных отсчёта выше 32 см дают запрос падения.
    Один отсчёт на уровне порога или ниже обнуляет накопленное время.
    `assets_packs/demo_third_person/third-person/game-animation-sample/mannequin/active-ragdoll.json:L413-L420`,
    `src/engine/utilsModule/time/time.h:L38`,
    `src/engine/coreModule/ecs/systems/ragdollSystem.cpp:L338-L349`.

## 7. Конфигурация

- Компонент содержит `Definition`, `Motor`, `StartSimulated`, `Active`, `ActiveSecondsAfterImpulse`, `JumpLandingGrace`, `DriveFrequencyHz`, `PhysicsBlend`, `GetUpClips`, `GetUpDuration` и `RecoveryBlend`. `src/engine/coreModule/ecs/components/ragdollComponent.h:L13-L53`.
- Определение: поля `RagdollDescriptor` (`src/engine/ragdollModule/ragdollDefinition.h:L91-L112`); значения по умолчанию - swing и twist по +-45 градусов (`.78539816` рад), `Damping = .05`, `CollideConnected = false` (`:L69-L73`).
- Для активной симуляции обязательны `Motor` и `Definition`. Нулевая `Active.FrequencyHz` отключает слежение. `src/engine/coreModule/ecs/components/ragdollComponent.cpp:L20-L37`, `src/engine/ragdollModule/ragdollInstance.h:L9-L19`.

## 8. Ограничения и типичные ошибки

- Масштаб визуального объекта обязан быть равным `UnitsToMeters` на каждой оси, масштаб предков - единичным; иначе исключение при активации (`src/engine/coreModule/ecs/systems/ragdollSystem.cpp:L210-L219`).
- На одном объекте нельзя одновременно иметь ragdoll и `Physics3DComponent` (`:L207-L209`).
- При отдельном объекте мотора ссылка `Visual` должна указывать на объект ragdoll. `src/engine/coreModule/ecs/systems/ragdollSystem.cpp:L220-L230`.
- `RagdollInstance::update` пуст (`src/engine/ragdollModule/ragdollInstance.cpp:L495`), а `clone()` не копирует тела и суставы (`:L499-L504`): клон - это неактивный экземпляр с копией опорной и выходной поз.
- Для вставания длительность должна превышать два интервала `RecoveryBlend`. При `GetUpDuration = 0` используется длина клипа. `src/engine/coreModule/ecs/systems/ragdollSystem.cpp:L140-L153`.
- `beforePhysics` выполняется только когда физика реально будет шагать (`physics3dWillStep`), поэтому `mFixedDt`, активация и импульсы привязаны к шагам физики, а не к каждому фиксированному тику (`src/engine/coreModule/ecs/sceneSimulationHost.cpp:L208-L213`).
- Совместимость скелета проверяется допусками .001 (трансляция, масштаб) и `abs(dot) >= .999` для поворота (`src/engine/coreModule/ecs/systems/ragdollSystem.cpp:L35-L54`).

## 9. Связанные уроки курса

- [Суставы и ограничения](../../course/c6-simulation/joints.md)
- [Скиннинг](../../course/c6-simulation/skinning.md)
- [Интеграторы (фиксированный шаг)](../../course/c6-simulation/integrators.md)
- [Кватернионы](../../course/c0-math/quaternions.md)
- [Motion matching](../../course/c6-simulation/motion-matching.md)
