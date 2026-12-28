---
title: Граф состояний анимации
description: Определение .stategraph в JSON, компиляция в IR в загрузчике ресурсов, порядок обновления рантайма, sync groups, phase matching, root motion, cross-fade и ECS-системы
verified_at: ebeca4c9
---

# Граф состояний анимации

## 1. Назначение и границы

Страница описывает data-driven граф состояний (`.stategraph`): формат JSON и типизированные serdepp-дескрипторы, компиляцию в IR (`SkeletonStateGraphLoader::CompileDefinition` в загрузчике ресурсов), рантайм `StateGraphRuntime`, привязку к ECS. Базовые типы (`Pose`, `AnimSample`, `AnimBlend`) разобраны в [Скелетная анимация и скиннинг](animation.md); ragdoll - в [Ragdoll](ragdoll.md).

!!! info "Вывод"
    Загрузчик подготавливает данные, которые можно разделить между экземплярами. Персонаж хранит собственное время, фазы, очередь событий и позы. Так один ресурс может обслуживать несколько персонажей, движущихся с разной скоростью. `src/engine/skeletalModule/stateGraphRuntime.h:L17-L33`, `src/engine/skeletalModule/stateGraphRuntime.h:L103-L142`.

## 2. Место в архитектуре

```mermaid
flowchart TD
    json[".stategraph JSON (Version 2)"] --> load["SkeletonStateGraphLoader::CreateFromResource"]
    load --> exp["expandBlendspaces (Resource -> Blendspace1D)"]
    exp --> compile["CompileDefinition (serde::deserialize<StateGraphDescriptor>)"]
    compile --> ir["StateGraphDefinition: IR + выражения + bindings"]
    ir --> rt["StateGraphRuntime (per-instance)"]
    ctx["VariableContextComponent"] --> comp["SkeletalStateGraphComponent::update"]
    comp --> inst["SkeletalStateGraphInstance"]
    inst --> rt
    rt --> pose["Поза графа"]
    pose --> match["Motion matching при наличии"]
    match --> adj["Динамика и PoseModifiers"]
    adj --> anim["SkeletalAnimationComponent (playable)"]
    sm["DATA::StateMachineInstance::select"] --> rt
```

Определение неизменяемо и разделяется между экземплярами (`std::shared_ptr<const StateGraphDefinition>`, `src/engine/skeletalModule/stateGraphRuntime.h:L17-L33`); часы, сэмплеры и фазы принадлежат экземпляру (`src/engine/skeletalModule/stateGraphRuntime.h:L103-L142`). Загруженный ресурс - `SkeletalStateGraph { definition, revision }` (`src/engine/skeletalModule/skeletalStateGraph.h:L9-L13`); при горячей перезагрузке загрузчик подменяет `definition` и увеличивает `revision` (`src/engine/resourceModule/skeletonStateGraphManager.cpp:L108-L118`).

## 3. Основные типы

| Тип | Файл:строки | Роль |
|---|---|---|
| `StateGraphDefinition` | `src/engine/skeletalModule/stateGraphRuntime.h:L17-L32` | Символы, выражения, bindings, IR, скелет, клипы, зависимости |
| `StateGraphRuntime` | `src/engine/skeletalModule/stateGraphRuntime.h:L35-L143` | Состояние выполнения; наследует `DATA::StateMachineInstance` |
| `StateGraphIR` | `src/engine/skeletalModule/stateGraphIr.h:L127-L141` | Узлы, клипы, состояния, слои, rig, таблица переходов |
| `StateGraphNode` | `src/engine/skeletalModule/stateGraphIr.h:L92` | variant: `ClipNode`, `BlendNode`, `SelectNode`, `Blendspace1DNode` |
| `CompiledState` | `src/engine/skeletalModule/stateGraphIr.h:L98-L111` | Узел, часовой клип, программы Rate/EntryTime/ExternalTime, флаги, `syncGroup`, `matching`, `inertialize` |
| `CompiledLayer` | `src/engine/skeletalModule/stateGraphIr.h:L113-L119` | Режим, узел, вес, `uint32_t boneMask` |
| `ClipRootMode`, `RootMotionPolicy`, `AnimationLayerMode` | `src/engine/skeletalModule/stateGraphIr.h:L18-L27` | Enum-ы, в которые строки JSON разрешаются при загрузке |
| `RootMotionSample` | `src/engine/skeletalModule/stateGraphIr.h:L143-L147` | Дельта корня за тик в метрах, `valid` |
| `StateGraphDescriptor` и вложенные | `src/engine/skeletalModule/stateGraphDescriptor.h:L14-L232` | Типизированные serdepp-дескрипторы всего документа |
| `StateTransition`, `StateMachineInstance::select` | `src/engine/utilsModule/expressions/stateMachine.h:L6-L54` | Выбор перехода, независимый от скелетов и ECS |
| `SkeletalStateGraphInstance` | `src/engine/skeletalModule/skeletalStateGraph.h:L15-L45` | `IAnimationPlayable`-обёртка, горячая перезагрузка |
| `SkeletalStateGraphComponent` | `src/engine/coreModule/ecs/components/skeletalStateGraphComponent.h:L43-L69` | ECS-компонент, привязка параметров к `VariableContext` |
| `SkeletalStateGraphSystem` | `src/engine/coreModule/ecs/systems/skeletalStateGraphSystem.cpp:L50-L124` | Обход объектов и вызов `update` |

## 4. Потоки данных и последовательности вызовов

### 4.1 Формат определения

Документ читается в `StateGraphDescriptor` (`src/engine/skeletalModule/stateGraphDescriptor.h:L199-L231`); имена строк (`Type`, `RootMode`, `Mode`, `RootMotion` и т.д.) разрешаются в enum-ы на этапе загрузки, а не при выполнении (`src/engine/skeletalModule/stateGraphIr.cpp:L7-L49`).

| Ключ | Назначение | Где |
|---|---|---|
| `Version` | Должен быть `2`; проверяется до дескриптора | `src/engine/resourceModule/skeletonStateGraphManager.cpp:L92-L97` |
| `SkeletonPath` | Путь скелета (`.skeleton` как ресурс, иначе файл); скелет копируется в определение | `src/engine/resourceModule/skeletonStateGraphCompiler.cpp:L94-L103` |
| `Dependencies` | Список зависимостей; к нему добавляются скелет и пути клипов (для file watcher) | `src/engine/resourceModule/skeletonStateGraphCompiler.cpp:L104-L105`, `:L247` |
| `Parameters` | `имя -> {Type, Default}`; типы `float`, `int`, `bool`, `trigger` | `src/engine/resourceModule/skeletonStateGraphCompiler.cpp:L30-L49` |
| `Bindings` | Производные величины: выражение или `{Expression, Smoothing}` | `src/engine/skeletalModule/stateGraphDescriptor.h:L182-L196` |
| `Clips` | `Path`, `Loop`, `PhaseOffset`, `PhaseReference`, `RootMode`, `RootMotion`, `RemoveYaw`, `Events`, `Curves` | `src/engine/skeletalModule/stateGraphDescriptor.h:L47-L70` |
| `Rig` | `Root` (по умолчанию `Hips`), `UnitsToMeters` (0.01), `RootHeight` (90), `Feet`, `Hands`, `PhaseJoints` | `src/engine/skeletalModule/stateGraphDescriptor.h:L161-L179` |
| `States` | `Node`, `Clock`, `Rate`, `EntryTime`, `ExternalTime`, `ApplyPoseOffset`, `PreserveTime`, `LockTransitions`, `SyncGroup`, `Transitions`, `Inertialize` | `src/engine/skeletalModule/stateGraphDescriptor.h:L130-L158` |
| `InitialState` | Имя начального состояния | `src/engine/resourceModule/skeletonStateGraphCompiler.cpp:L250-L252`, `:L414` |
| `AnyState` | Переходы из любого состояния | `src/engine/resourceModule/skeletonStateGraphCompiler.cpp:L445-L447` |
| `Layers` | `Mode`, `Weight`, `WeightExpression`, `Mask`, `MaskJoints`, `Node` | `src/engine/skeletalModule/stateGraphDescriptor.h:L73-L92` |
| `PoseLods`, `PoseBudget`, `SharePoses` | Частота по расстоянию, число плановых выборок за шаг и кэш поз | `src/engine/resourceModule/skeletonStateGraphCompiler.cpp:L107-L116` |

Типы узлов (`compileNode`, `src/engine/resourceModule/skeletonStateGraphCompiler.cpp:L340-L378`): строка - имя клипа; `{"Blend":[A,B],"Weight":expr}`; `{"Select":expr,"True":node,"False":node}`; `{"Blendspace1D":[{"Value":x,"Node":node}...],"Parameter":expr}` (значения строго возрастают, `:L369`). Узел `{"Resource":"x.blendspace1d|2d","X":expr,"Y":expr}` до компиляции раскрывается загрузчиком в `Blendspace1D` (2D - вложенный: строки по `Y`, внутри строки по `X`; `src/engine/resourceModule/skeletonStateGraphManager.cpp:L18-L89`); пути клипов блендспейса добавляются в `Clips`, если их там ещё нет (`:L39-L47`), а скелет блендспейса обязан совпасть со скелетом графа (`:L35-L37`). Глубина вложенности узлов ограничена 32 (`src/engine/resourceModule/skeletonStateGraphCompiler.cpp:L342`), глубина выражений - 64 (`:L148`).

Переход (`StateGraphTransitionDescriptor`, `src/engine/skeletalModule/stateGraphDescriptor.h:L103-L128`) содержит `Target`, `When` (по умолчанию `true`), `Priority`, `Interrupt`, `Force`, `BlendTime` (по умолчанию 0.15) и `Consume` (список триггеров, сбрасываемых при срабатывании; допускаются только объявленные `trigger`, `src/engine/resourceModule/skeletonStateGraphCompiler.cpp:L431-L435`; сброс - `src/engine/skeletalModule/stateGraphRuntime.cpp:L407-L409`).

Для состояния `Idle` манекен использует такой корневой узел. Параметр `Ground` задаёт имя фильтра
профиля. `Fallback` компилируется как обычный узел. При отсутствии профиля граф выдаёт его позу.
`assets_packs/demo_third_person/third-person/game-animation-sample/mannequin/locomotion.stategraph:L371-L376`,
`src/engine/resourceModule/skeletonStateGraphCompiler.cpp:L379-L396`.

```json
{
  "Node": { "MotionMatching": "Ground", "Fallback": "Idle" },
  "Clock": "Idle"
}
```

Узел `MotionMatching` обрабатывается на уровне состояния. Поле `Clock` обязательно и задаёт
источник событий и кривых, даже когда поиск выбрал другой клип.
`src/engine/resourceModule/skeletonStateGraphCompiler.cpp:L253-L255`,
`src/engine/skeletalModule/stateGraphRuntime.cpp:L417-L447`,
`src/engine/coreModule/ecs/components/skeletalStateGraphComponent.cpp:L220-L274`.

### 4.2 Компиляция

Порядок проверок и построения в `CompileDefinition` (`src/engine/resourceModule/skeletonStateGraphCompiler.cpp:L86-L450`):

1. `Parameters`, `Clips`, `States` - объекты; ключ `Action` запрещён (`:L87-L92`); `serde::deserialize<StateGraphDescriptor>` (`:L93`).
2. Скелет: загрузка, число суставов <= `MAXBONES`, порядок «родитель раньше ребёнка», копия скелета (`:L94-L103`).
3. Параметры и зарезервированные имена `StateTime`, `NormalizedTime`, `Duration`, `Finished` (`:L118-L135`).
4. Валидация выражений: массив `[оператор, аргументы...]`; допустимые операторы `+ - * / abs min max clamp > < >= <= == != and or not if` с арностью (`:L26-L29`, `:L145-L181`); циклы bindings запрещены (`:L158-L162`).
5. Rig (`:L185-L199`); клипы: загрузка, длительность > 0, число каналов <= числу суставов, хотя бы один анимированный канал, имена каналов совпадают с суставами (`:L201-L217`).
6. Baking `RootMode` и `RemoveYaw` в ключи корня (см. 4.5, `:L219-L243`).
7. Phase matching (`:L265-L298`).
8. Символы и компиляция bindings (топологически, `:L301-L329`); `Smoothing != 0` требует тип `Float` (`:L323`).
9. Узлы, состояния, слои, таблица переходов (`:L340-L447`); результат узла `Blend`/`Rate` должен быть `Float` или `Int`, условия - `Bool` (`:L331-L339`).

Выражения компилируются в `DATA::Expression` с типизированными символами. Тело компилятора выражений: `src/engine/utilsModule/expressions/expression.cpp` (в этой странице не разбирается).

### 4.3 Порядок обновления рантайма

`StateGraphRuntime::update` (`src/engine/skeletalModule/stateGraphRuntime.cpp:L394-L522`):

```mermaid
sequenceDiagram
    participant U as update(dt, updatePose)
    participant B as updateBindings
    participant S as select (state machine)
    participant E as enter
    participant N as sampleNode
    U->>B: bindings (с экспоненциальным сглаживанием)
    U->>S: выбрать переход по приоритету
    S-->>U: edge или null
    U->>E: enter(target, blend)
    U->>U: mTime, mPlaybackTime += dt*rate; фаза sync group
    U->>U: обновить события и кривые Clock
    opt требуется новая поза
        U->>N: sampleNode(корневой узел состояния)
    U->>U: applyLayerStack, PoseOffset, root motion
        U->>N: cross-fade или инерциализация
    end
    U->>U: clearTriggers
```

Шаги:

1. `updateBindings(dt)`: вычисляет выражения bindings по слотам; при `Smoothing = k > 0` применяет \( s \leftarrow s + (x - s)(1 - e^{-k\,\Delta t}) \), где \( x \) - целевое значение, \( s \) - сглаженное, \( \Delta t \) - шаг (`src/engine/skeletalModule/stateGraphRuntime.cpp:L524-L537`). Первое значение берётся без сглаживания (`try_emplace`).
2. `select(...)` (`src/engine/utilsModule/expressions/stateMachine.h:L26-L53`): обходит переходы текущего состояния, затем `AnyState`. Правила: во время активного cross-fade (`mBlendTime < mBlendDuration`) неприемлемы переходы без `Interrupt`; `AnyState` блокируется при `lockTransitions`, если нет `Force`; локальный переход в текущее состояние пропускается; побеждает **строго больший** `Priority`, при равенстве - первый по порядку. У `AnyState` совпадение с текущим состоянием обнуляет выбор при победе по приоритету.
3. `enter(index, blend)` (`src/engine/skeletalModule/stateGraphRuntime.cpp:L141-L171`): сохраняет времена уходящего состояния в `mSavedTimes`; решает, нужен ли snapshot (`mSnapshotBlend = blendWeight() < 1 || PoseOffset != 0`); запоминает `mPreviousPose = mOutput`; сбрасывает часы, затем восстанавливает их при `PreserveTime` либо вычисляет `EntryTime`. Длительность смешивания - `blend`, но 0, если предыдущего состояния нет.
4. Время: `mTime += dt`, `mPlaybackTime += dt * rate` (`rate = max(0, Rate)`, `:L411-L422`).
5. Sync group: `phase += dt*rate/duration`, затем `phase -= floor(phase)` (`:L425-L438`).
6. `dispatchClockEvents` проходит все пересечённые циклы часового клипа. При выходе из состояния активные интервалы получают `Cancel`. Если начало интервала пропущено при входе, `End` пропускается. `sampleCurves` линейно интерполирует значения на часах `Clock`. `src/engine/skeletalModule/stateGraphRuntime.cpp:L229-L296`, `src/engine/skeletalModule/stateGraphRuntime.cpp:L446-L447`.
7. `sampleNode` (`src/engine/skeletalModule/stateGraphRuntime.cpp:L185-L214`): `ClipNode` делает `seek(sampleTime)` и копирует позу; `SelectNode` вычисляет условие; `BlendNode` - два дочерних сэмпла и `blend` с весом, зажатым в [0,1]; `Blendspace1DNode` - линейная смесь пары соседних точек с клэмпом по краям.
8. `applyLayerStack` (`:L325-L341`): для каждого слоя сэмплирует узел, считает вес (`WeightExpression` или `Weight`), пропускает вес <= 0 и применяет `blendMasked` (Override) либо `blendMaskedAdditive` (Additive).
9. `PoseOffset`: добавляется к трансляции корня как `offset / unitsToMeters`, если `ApplyPoseOffset` (`:L342-L351`).
10. Root motion (`applyRootMotionExtraction`, `src/engine/skeletalModule/stateGraphRuntime.cpp:L298-L324`), см. 4.5.
11. Cross-fade (`:L486-L513`): вес `min(1, mBlendTime / mBlendDuration)` (`src/engine/skeletalModule/stateGraphRuntime.h:L67-L69`). Если snapshot не нужен, предыдущее состояние **пересэмплируется вживую**: индекс и времена временно подменяются, продвигается `mPreviousPlaybackTime`, фаза чужой sync group тоже продвигается; затем `blend(previous, pose, weight)`. При `Inertialize` поправка к позе и скорости затухает по кубической кривой (`src/engine/skeletalModule/stateGraphRuntime.cpp:L354-L392`).
12. `clearTriggers` вызывается после обновления или при пропуске выборки (`src/engine/skeletalModule/stateGraphRuntime.cpp:L448-L453`, `src/engine/skeletalModule/stateGraphRuntime.cpp:L518-L522`).

### 4.4 Sync groups и phase matching

`sampleTime` (`src/engine/skeletalModule/stateGraphRuntime.cpp:L172-L184`): при `ExternalTime` часовой клип берёт время из выражения; если клип зациклен и у состояния есть `SyncGroup`, время клипа = `frac(phase + clip.phaseOffset) * duration` (иначе локальное время). Так клипы разной длины (walk, run) идут синхронно по нормированной фазе.

`PhaseReference` у клипа запускает автоподбор смещения при компиляции (`src/engine/resourceModule/skeletonStateGraphCompiler.cpp:L265-L298`): для опорного и текущего клипов строится сигнатура из 32 отсчётов \( d_i = y_{L}(t_i) - y_{R}(t_i) \) (разность высот левой и правой стопы, `PhaseJoints`, по умолчанию `LeftFoot`/`RightFoot`) на равномерной сетке по длительности. Затем `CHARACTER::strideOffset` ищет циклический сдвиг, максимизирующий корреляцию:

\[ \mathrm{shift}^* = \arg\max_{s\in[0,32)} \sum_{i=0}^{31} r_i\, c_{(i+s)\bmod 32} \]

где \( r \) - сигнатура опорного клипа, \( c \) - кандидата, и возвращает `shift/32` (`src/engine/skeletalModule/characterAnimation.h:L21-L35`). Итоговый `PhaseOffset` = найденный сдвиг + `PhaseOffset` опорного + собственный (`src/engine/resourceModule/skeletonStateGraphCompiler.cpp:L291-L292`). Рекурсия по ссылкам с обнаружением цикла (`phaseStack`, `src/engine/resourceModule/skeletonStateGraphCompiler.cpp:L271`).

!!! abstract "Теория"
    Это циклическая взаимная корреляция дискретных сигналов (аналог phase correlation). Для locomotion синхронизации через foot-contact см. также Kovar, Gleicher, "Flexible Automatic Motion Blending with Registration Curves", SCA 2003. Сравнение: движок использует одномерную сигнатуру и 32 отсчёта, без time-warping.

### 4.5 Root motion

- `RootMode` клипа применяется на этапе компиляции к ключам трансляции корня (`src/engine/resourceModule/skeletonStateGraphCompiler.cpp:L219-L236`): `InPlace` (и любой режим, кроме `Traversal`/`Authored`) обнуляет X и Z; `Stairs` дополнительно вычитает линейный подъём по Y; `Flat` фиксирует Y в `RootHeight`. `RemoveYaw` поворачивает ключи вращения корня на угол `-atan2(forward.x, forward.z)` в градусах (`:L237-L242`).
- `RootMotion` клипа: `in-pose` (`in_pose`) или `extract` (`src/engine/skeletalModule/stateGraphIr.cpp:L31-L39`). При `extract` `applyRootMotionExtraction` выдаёт дельту трансляции `(joint.t - last.t) * unitsToMeters` и `rotationDelta`, затем **фиксирует корень в позе первого кадра** (`src/engine/skeletalModule/stateGraphRuntime.cpp:L318-L323`). Первый кадр после входа в состояние даёт `valid = false` (`:L310-L315`).
- При пересечении границы зацикленного прямого клипа `Clock` движок корректирует предыдущую позу корня на число пройденных циклов. Это убирает скачок назад при возврате к началу. `src/engine/skeletalModule/stateGraphRuntime.cpp:L455-L482`.
- Компонент с `ApplyRootMotion` передаёт дельту трансляции через `queueRootMotion` мотору `RootMotionMotor`. Мотор применяет её на следующем тике. `src/engine/coreModule/ecs/components/skeletalStateGraphComponent.cpp:L312-L327`, `src/engine/coreModule/ecs/systems/characterSystem.cpp:L262-L268`.

### 4.6 Горячая перезагрузка и клонирование

`replace` (`src/engine/skeletalModule/stateGraphRuntime.cpp:L541-L610`) собирает кандидата, переносит состояние по имени, времена, фазы и сглаженные bindings, затем подменяет. Изменение числа или раскладки суставов отвергается (`:L543-L549`). Конструктор копирования клонирует `AnimSample`-ы (`:L56-L89`). `SkeletalStateGraphInstance` проверяет раскладку суставов визуального скелета при создании (`src/engine/skeletalModule/skeletalStateGraph.cpp:L8-L30`) и по умолчанию перезагружается сам, если у активного состояния не включён `lockTransitions` (`:L38-L52`); политика `OwnerValidated` отдаёт решение владельцу (компоненту). Загрузчик при ошибке компиляции сохраняет прежнее определение и пишет в `stderr` (`src/engine/resourceModule/skeletonStateGraphManager.cpp:L108-L118`). Список файлов под наблюдением включает клипы и (для `.animation`) исходный `PathAnimation` (`:L127-L143`).

## 5. Жизненный цикл ключевых объектов

1. Компонент резолвит `Animator` и `Context` (`src/engine/coreModule/ecs/components/skeletalStateGraphComponent.cpp:L83-L91`), загружает ресурс графа (`:L93-L97`), при первом вызове создаёт `SkeletalStateGraphInstance` с `OwnerValidated` (`:L98-L109`).
2. Каждое поле `Parameters` графа должно иметь запись в `Bindings` компонента (`имя параметра -> имя переменной контекста`), типы сверяются, иначе исключение (`:L128-L143`). При смене ресурса привязки перекомпилируются до подмены определения (`:L152-L172`).
3. Экземпляр становится playable аниматора (`claimPlayback`, `setPlayable`, `:L195-L199`); аниматор отдаёт `getPose()` рендеру. Пауза или повторный `context->tick()` останавливают этот шаг (`:L200-L202`).

### Порядок в кадре

В `FinishFixedUpdate` после мотора обновляется `VariableContext`, затем при `USE_AI` работает дерево поведения.
`SkeletalStateGraph.Update` выполняется перед `Ragdoll.AfterAnimation` при `USE_PHYSICS_3D`.
Шаг симуляции по умолчанию составляет 1/50 с.
`src/engine/coreModule/ecs/sceneSimulationHost.cpp:L144-L193`,
`src/engine/sceneModule/scene.cpp:L293-L296`,
`src/engine/utilsModule/time/time.h:L38`.

После обновления всех графов система доставляет `AnimationEvent` через ECS. При включённых
скриптовых модулях доступны Lua `OnAnimationEvent` и `IkigaiScriptComponent::onAnimationEvent`.
`src/engine/coreModule/ecs/systems/skeletalStateGraphSystem.cpp:L15-L46`,
`src/engine/coreModule/ecs/systems/skeletalStateGraphSystem.cpp:L113-L123`.

### Выборка позы

`PoseLods` задаёт возрастающие дистанции и частоты в герцах. При наличии камеры используется
последний достигнутый порог. `PoseBudget` ограничивает число плановых выборок для одного IR за шаг.
Приоритет выше у персонажей, которые дольше ждут обновления. При нулевом бюджете ограничение отключено.
`src/engine/resourceModule/skeletonStateGraphCompiler.cpp:L107-L116`,
`src/engine/coreModule/ecs/systems/skeletalStateGraphSystem.cpp:L77-L112`.

При пропуске позы граф сохраняет часы, события и кривые. Переход, активное смешивание или `extract`
требуют расчёта позы независимо от бюджета. `SharePoses` включает кэш исходных выборок отдельных клипов.
`src/engine/skeletalModule/stateGraphRuntime.cpp:L44-L49`,
`src/engine/skeletalModule/stateGraphRuntime.cpp:L446-L454`,
`src/engine/skeletalModule/animationInstance.cpp:L72-L80`.

## 6. Практические примеры

Разбор перехода по приоритету из `select`:

`src/engine/utilsModule/expressions/stateMachine.h:L29-L39`

```cpp
		auto consider = [&](const StateTransition& edge, bool any) {
			if (any && locked && !edge.force) {
				return;
			}
			if (mBlendTime < mBlendDuration && !edge.interrupt) {
				return;
			}
			if (!any && edge.target == mState) {
				return;
			}
			if (edge.priority > priority && boolean(edge.condition.evaluate(read))) {
```

Практическое следствие: переходы с одинаковым `Priority` разрешаются порядком в массиве `Transitions`, а `AnyState` проверяется после переходов состояния и может перебить их только строго большим приоритетом.

### Проверка частоты выборки

Для эксперимента добавьте в корень графа эти поля. Выберите зацикленное состояние без переходов
и без извлечения root motion. Поставьте персонажа на расстоянии 12 единиц от главной камеры.

```json
{
  "PoseLods": [{ "Distance": 10, "Frequency": 10 }],
  "PoseBudget": 1,
  "SharePoses": true
}
```

При шаге 0,02 с после начальной выборки один персонаж получает новую позу примерно раз в пять тиков.
На промежуточных тиках часы продолжают идти. Для двух персонажей с общим IR и одинаковой
дистанцией при одновременной готовности один ждёт следующий тик. Чтобы увидеть разницу,
сравните `stateTime()` и результат `StateGraphRuntime::update(dt, updatePose)`.
`src/engine/skeletalModule/stateGraphRuntime.h:L39-L43`,
`src/engine/skeletalModule/stateGraphRuntime.h:L64-L66`,
`src/engine/coreModule/ecs/systems/skeletalStateGraphSystem.cpp:L87-L117`,
`src/engine/skeletalModule/stateGraphRuntime.cpp:L411-L454`.

### Событие шага и окно контакта

Добавьте в описание часового клипа длительностью больше 0,4 с следующие поля.

```json
{
  "Events": [
    { "Name": "Step", "Time": 0.1, "Text": "left" },
    { "Name": "Contact", "Time": 0.1, "EndTime": 0.4 }
  ],
  "Curves": {
    "FootWeight": [{ "Time": 0.1, "Value": 1 }, { "Time": 0.4, "Value": 0 }]
  }
}
```

При обычном проигрывании в 0,1 с ожидайте `Step/Instant` и `Contact/Begin`. В 0,25 с
`Curve.FootWeight` равна 0,5. В 0,4 с приходит `Contact/End`. Если выйти из состояния
в 0,3 с, вместо конца интервала поступит `Contact/Cancel`. При повторном цикле события
срабатывают заново. Кривую можно использовать в выражении или передать модификатору
как `WeightCurve` со значением `FootWeight`.
`src/engine/resourceModule/skeletonStateGraphCompiler.cpp:L58-L79`,
`src/engine/resourceModule/skeletonStateGraphCompiler.cpp:L136-L143`,
`src/engine/skeletalModule/stateGraphRuntime.cpp:L229-L296`,
`src/engine/coreModule/ecs/components/poseModifiers.cpp:L103-L108`.

### Включение motion matching

В `active-ragdoll.json` поле `MotionMatching.Motor` ссылается на мотор объекта 3,
а `Database` указывает на `/third-person/game-animation-sample/mannequin/motion.json`.
Фильтр `Ground` требует тег `ground`. Для работы нужен `USE_PHYSICS_3D`.
Оставьте `ApplyRootMotion` выключенным. При ошибке загрузки компонент пишет
`Motion Matching disabled` и сохраняет обычное проигрывание графа.
`assets_packs/demo_third_person/third-person/game-animation-sample/mannequin/active-ragdoll.json:L391-L397`,
`assets_packs/demo_third_person/third-person/game-animation-sample/mannequin/motion.json:L153-L161`,
`src/engine/coreModule/ecs/components/skeletalStateGraphComponent.cpp:L110-L124`.

При успешном поиске новая поза заменяет выход графа. Затем могут применяться коррекция боя,
динамика тела и `PoseModifiers`. Если состояние больше не использует поиск, проигрыватель
плавно возвращает управление графу.
`src/engine/coreModule/ecs/components/skeletalStateGraphComponent.cpp:L241-L303`,
`src/engine/skeletalModule/motionMatchingPlayer.cpp:L143-L155`.

## 7. Конфигурация

- Компонент: `SkeletalStateGraphComponentType`, `Graph`, `Context`, `Animator`, `Bindings`, `PoseOffset`, `MotionMatching`, `PoseModifiers`, `RootMotionMotor`, `ApplyRootMotion` (`src/engine/coreModule/ecs/components/skeletalStateGraphComponent.h:L43-L69`).
- Маски слоёв: `MaskJoints` (имена) или `Mask` (битовая маска, по умолчанию все биты) (`src/engine/skeletalModule/stateGraphDescriptor.h:L73-L92`); именованные суставы с индексом >= 32 отвергаются (`src/engine/skeletalModule/stateGraphIr.cpp:L56-L58`).
- Ограничение скорости: `Rate` зажат снизу нулём; в `AnimSample::setPlaybackRate` допустим диапазон [0, 8], но граф продвигает время напрямую через `seek`, поэтому этот диапазон к нему не относится. `src/engine/skeletalModule/stateGraphRuntime.cpp:L418-L421`, `src/engine/skeletalModule/animationInstance.cpp:L173-L179`.
- `RootMode` и `RootMotion` используют строки нижнего регистра. Для горизонтальной дельты `extract` сохраните исходное движение корня через `authored` или `traversal`. `src/engine/skeletalModule/stateGraphIr.cpp:L7-L39`, `src/engine/resourceModule/skeletonStateGraphCompiler.cpp:L219-L236`.

## 8. Ограничения и типичные ошибки

!!! bug "Подозрение"
    Маска слоя - `uint32_t` (`src/engine/skeletalModule/stateGraphIr.h:L118`), а `blendMasked` сдвигает `1u << i` для всех `i < numKeyframes` (`src/engine/skeletalModule/animationBlend.cpp:L155`). Для скелета с более чем 32 суставами это сдвиг на >= 32 бит. Подробности и контекст - на странице [анимации](animation.md).

!!! bug "Подозрение"
    При живом cross-fade уходящий узел проходит через `sampleNode` без повторного применения слоёв, `PoseOffset` и извлечения root motion. Проверьте, не меняется ли положение корня скачком при выходе из состояния. Прежнее замечание о перезаписи `mPreviousPlaybackTime` снято. Теперь время событий хранится отдельно в локальной переменной. `src/engine/skeletalModule/stateGraphRuntime.cpp:L149-L160`, `src/engine/skeletalModule/stateGraphRuntime.cpp:L411-L425`, `src/engine/skeletalModule/stateGraphRuntime.cpp:L486-L513`.

!!! bug "Подозрение"
    Аддитивный слой использует `blendMaskedAdditive`, который смешивает вращение от `QuaternionF(1,0,0,0)` вместо `(0,0,0,1)` (`src/engine/skeletalModule/animationBlend.cpp:L173`); конструктор принимает `(x,y,z,w)` (`src/engine/mathModule/math.h:L2361-L2365`). Для нулевой дельты вращения получается поворот на \(\pi(1-t)\) вокруг X, а аддитивный масштаб считается как `base + delta * t`, хотя дельта масштаба при импорте - отношение с нейтралью 1 (подробности на странице [анимации](animation.md)). Каким образом аддитивные слои ведут себя на реальных ассетах - не проверено.

- Исправлено с первого черновика: молчаливый откат `readClipMeta` к ручному чтению без `Events` исчез; события читаются типизированным `ClipEventDescriptor`, ошибка формата - исключение при загрузке (`src/engine/resourceModule/skeletonStateGraphCompiler.cpp:L50-L69`).
- `Action` в состоянии не поддерживается: загрузка падает (`src/engine/resourceModule/skeletonStateGraphCompiler.cpp:L90-L92`).
- Фаза `mPhases[group]` продвигается только активным состоянием (и предыдущим при cross-fade, если у него другая группа); если ни одно состояние группы не активно, фаза замораживается. `src/engine/skeletalModule/stateGraphRuntime.cpp:L425-L438`, `src/engine/skeletalModule/stateGraphRuntime.cpp:L500-L506`.
- Для `ExternalTime` часовой клип игнорирует sync group и `PhaseOffset` (`src/engine/skeletalModule/stateGraphRuntime.cpp:L176-L178`).
- `consumeAnimationEvents` отдаёт и очищает очередь (`src/engine/skeletalModule/stateGraphRuntime.cpp:L538-L540`); события, не забранные потребителем, накапливаются.
- Версия проверяется до компиляции и до `expandBlendspaces` (`src/engine/resourceModule/skeletonStateGraphManager.cpp:L92-L97`); ошибки выражений теперь выбрасываются при загрузке ресурса, а не при создании экземпляра.

## 9. Связанные уроки курса

- [Графы анимации](../../course/c6-simulation/animation-graphs.md)
- [Motion matching](../../course/c6-simulation/motion-matching.md)
- [Скиннинг](../../course/c6-simulation/skinning.md)
- [Кривые и интерполяция](../../course/c0-math/curves.md)
- [Выражения и переменные (E3.5)](../foundation/expressions-variables.md)
