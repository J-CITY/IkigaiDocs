---
title: Скелетная анимация и скиннинг
description: Skeleton, Pose, сэмплирование клипов, FK, матрицы скиннинга, GPU LBS, morph targets, blending и blend spaces, модификаторы позы и IK
verified_at: ebeca4c9
---

# Скелетная анимация и скиннинг

## 1. Назначение и границы

Страница описывает данные и вычисления модуля `src/engine/skeletalModule/`, которые превращают клип анимации в массив матриц костей для вершинного шейдера: `Skeleton`, `Pose`, `AnimSample`, FK (forward kinematics), матрицы скиннинга, GPU linear blend skinning, morph targets, смешивание поз и blend spaces. Граф состояний вынесен на страницу [Граф состояний анимации](animation-graph.md), ragdoll (теперь отдельный модуль `src/engine/ragdollModule/`) - на [Ragdoll](ragdoll.md). Physics-движок описан в [E6.1](physics3d.md), ECS-инфраструктура - в [E2.2](../core/ecs.md).

!!! info "Вывод"
    Проигрыватели отдают `Pose*` через `IAnimationPlayable`. Выбор источника позы может учитывать ragdoll и динамику волос. Рендер получает готовую позу через общий интерфейс. `src/engine/skeletalModule/iAnimationPlayable.h:L7-L13`, `src/engine/coreModule/ecs/components/skeletalComponent.cpp:L21-L36`.

## 2. Место в архитектуре

```mermaid
flowchart LR
    clip["Animation (клип, ключи TRS)"] --> sample["AnimSample::update"]
    sample --> pose["Pose (TRS по суставам)"]
    bs["Blendspace1D/2D Instance"] --> pose
    sg["SkeletalStateGraphInstance"] --> pose
    rd["RagdollInstance (ragdollModule)"] --> pose
    pose --> local["AnimLocalTransform"]
    local --> global["AnimGlobalTransform (FK)"]
    global --> off["AnimOffset (x inverse bind)"]
    off --> ubo["BonesUBO current + previous"]
    ubo --> vs["gbufferShared.vert.glsl / skinVertices.comp"]
```

`GameRenderer::skinningPose` переводит позу в матрицы при подготовке отрисовки и кэширует результат. Тот же метод вызывается при сборке RT-сцены. Другие потребители, например motion matching, могут считать FK отдельно для получения позиций суставов. `src/engine/renderModule/gameRenderer.cpp:L645-L681`, `src/engine/renderModule/gameRayTracing.cpp:L237-L241`, `src/engine/skeletalModule/characterAnimation.h:L36-L48`.

## 3. Основные типы

| Тип | Файл:строки | Роль |
|---|---|---|
| `Joint` | `src/engine/skeletalModule/skeleton.h:L9-L14` | Имя, `offsetTransform` (inverse bind), `parentIndex`, `bindPose` |
| `Skeleton` | `src/engine/skeletalModule/skeleton.h:L16-L39` | Массив `Joint`, `findJointIndex` линейным поиском (`src/engine/skeletalModule/skeleton.cpp:L9-L16`) |
| `Keyframe` | `src/engine/skeletalModule/animation.h:L12-L16` | TRS одного сустава; поворот по умолчанию `(0,0,0,1)` |
| `Pose` | `src/engine/skeletalModule/animation.h:L40-L43` | `numKeyframes` и фиксированный массив `Keyframe[128]` |
| `PoseTransforms` | `src/engine/skeletalModule/animation.h:L45-L47` | `Matrix4f[128]`, выровнены по 16 |
| `Animation` | `src/engine/skeletalModule/animation.h:L51-L58` | Каналы с ключами, `durationInTicks`, `ticksPerSecond` |
| `IAnimationPlayable` | `src/engine/skeletalModule/iAnimationPlayable.h:L7-L13` | `update(dt)`, `getPose()`, `clone()` |
| `AnimSample` | `src/engine/skeletalModule/animationInstance.h:L8-L41` | Проигрыватель одного клипа |
| `AnimBlend` | `src/engine/skeletalModule/animationBlend.h:L7-L24` | Восемь вариантов смешивания двух поз |
| `AnimLocalTransform`, `AnimGlobalTransform` | `src/engine/skeletalModule/animationTransform.h:L6-L29` | TRS -> матрица и FK |
| `AnimOffset` | `src/engine/skeletalModule/animationOffset.cpp:L9-L15` | `global * offsetTransform` |
| `Blendspace1DInstance`, `Blendspace2DInstance` | `src/engine/skeletalModule/blendspace.h:L51-L130` | Параметрические смеси клипов |
| `BonesUBO` | `src/engine/renderModule/gameRendererInterface.h:L35-L39` | `int use` и `mat4 bones[128]` |
| `MorphTarget` | `src/engine/renderModule/morphTarget.h:L17-L21` | Имя, вес по умолчанию, дельты вершин |
| `IK::Goal`, `IK::solve` | `src/engine/skeletalModule/poseIK.h:L7-L26` | Цель в пространстве модели и решатель для FABRIK, двухзвенной цепи и look-at |

## 4. Потоки данных и последовательности вызовов

### 4.1 Сэмплирование клипа

`AnimSample::update` (`src/engine/skeletalModule/animationInstance.cpp:L42-L167`):

1. Накапливает `mGlobalTime += dt * mPlaybackRate` (`src/engine/skeletalModule/animationInstance.cpp:L47`).
2. Переводит секунды в тики. При нулевом `ticksPerSecond` берёт 25. При `mLooping` использует `fmod`, иначе ограничивает время длительностью (`src/engine/skeletalModule/animationInstance.cpp:L49-L60`).
3. Для каждого сустава берёт канал с тем же индексом. Отсутствующий канал или пустой трек сохраняет исходное значение из `bindPose` (`src/engine/skeletalModule/animationInstance.cpp:L81-L102`).
4. Для трёх треков ищет пару ключей линейным сканом и ограничивает коэффициент интерполяции диапазоном [0, 1]. Для T и S используется `Vector3f::Lerp`, для R — `QuaternionF::Slerp`. Единственный ключ берётся напрямую. `src/engine/skeletalModule/animationInstance.cpp:L95-L157`, `src/engine/skeletalModule/animationInstance.cpp:L195-L244`.

!!! abstract "Теория"
    Интерполяция вращений через Slerp: \( \mathrm{slerp}(q_0,q_1,t)=\frac{\sin((1-t)\theta)}{\sin\theta}q_0+\frac{\sin(t\theta)}{\sin\theta}q_1 \), где \( \cos\theta=q_0\cdot q_1 \), \( t\in[0,1] \). Ken Shoemake, "Animating Rotation with Quaternion Curves", SIGGRAPH 1985. Движок реализует Slerp в `src/engine/mathModule/math.h:L2799-L2832` с отрицанием `y` при отрицательном скалярном произведении и линейным fallback около `cosTheta ~ 1`.

Для Assimp `importAssimpAnimation` берёт первый клип, требует положительную частоту тиков и раскладывает
каналы по индексу `findJointIndex`. Канал без соответствующего сустава пропускается.
Компилятор графа дополнительно сверяет имена непустых каналов.
`src/engine/resourceModule/parser/assimpAnimation.cpp:L97-L125`,
`src/engine/resourceModule/skeletonStateGraphCompiler.cpp:L211-L215`.

Для `.ikanim` загрузчик вызывает `decodeAnimation`. Декодер проверяет размер и иерархию скелета,
а также bind-позу. При флаге `additive` для обоих путей `makeAdditive` вычисляет дельты относительно
первого ключа опорного трека или самого клипа. Для T берётся разность, для R произведение
`conj(reference) * value`, для S отношение `value / reference`.
`src/engine/resourceModule/skeletonAnimationManager.cpp:L16-L39`,
`src/engine/skeletalModule/animationCodec.cpp:L54-L61`,
`src/engine/skeletalModule/animationCodec.cpp:L132-L151`,
`src/engine/skeletalModule/animation.cpp:L4-L47`.

`seek(seconds)` ограничивает время снизу нулём и сразу вызывает `update(0)`. `setPlaybackRate`
принимает конечные значения от 0 до 8. `src/engine/skeletalModule/animationInstance.cpp:L173-L193`.

При `SharePoses` сэмплеры графа используют локальный для потока кэш на четыре записи.
Ключ включает клип, скелет и точное время в тиках. При попадании копируются активные ключи в
собственную позу экземпляра, поэтому её можно изменить модификаторами.
`src/engine/skeletalModule/stateGraphRuntime.cpp:L42-L47`,
`src/engine/skeletalModule/animationInstance.cpp:L10-L30`,
`src/engine/skeletalModule/animationInstance.cpp:L72-L80`,
`src/engine/skeletalModule/animationInstance.cpp:L159-L166`.

### 4.2 FK и матрицы скиннинга

```mermaid
sequenceDiagram
    participant GR as GameRenderer::skinningPose
    participant P as IAnimationPlayable
    participant L as AnimLocalTransform
    participant G as AnimGlobalTransform
    participant O as AnimOffset
    GR->>P: getPose()
    GR->>L: generateTransforms(pose)
    L-->>GR: local[i] = T*R*S
    GR->>G: generateTransforms(local)
    G-->>GR: global[i] = global[parent]*local[i]
    GR->>O: offset(global)
    O-->>GR: final[i] = global[i]*inverseBind[i]
    GR->>GR: заполнить Current и Previous, транспонировать для UBO
```

Локальная матрица: `translation * rotation * scale` (`src/engine/skeletalModule/animationTransform.cpp:L20-L28`). Глобальная: корень (`parentIndex == -1`) берёт локальную, остальные - `global[parent] * local` (`src/engine/skeletalModule/animationTransform.cpp:L39-L52`); цикл идёт по возрастанию индекса, поэтому скелет обязан быть упорядочен «родитель раньше ребёнка». Импортёр обеспечивает этот порядок: `buildSkeletonImpl` обходит дерево узлов assimp в глубину и для каждой кости ищет родителя среди уже добавленных суставов (поднимаясь по `mParent` до первого найденного, иначе `parentIndex = -1`) (`src/engine/resourceModule/parser/assimpAnimation.cpp:L33-L76`). Проверяют это и компилятор графа (`src/engine/resourceModule/skeletonStateGraphCompiler.cpp:L97-L100`) и `RagdollDefinition::compile` (`src/engine/ragdollModule/ragdollDefinition.cpp:L31-L38`), но не `AnimGlobalTransform`.

!!! abstract "Теория"
    Матрица скиннинга сустава \( j \): \( S_j = G_j \, B_j^{-1} \), где \( G_j = G_{p(j)} L_j \) - глобальная матрица (FK), \( L_j = T R S \) - локальная, \( B_j^{-1} \) - inverse bind (`offsetTransform`), \( p(j) \) - родитель. Вершина: \( v' = \sum_{k=1}^{4} w_k S_{j_k} v \), \( \sum w_k = 1 \). См. Lander, "Skin Them Bones", Game Developer, 1998; Kavan et al., "Skinning with Dual Quaternions", I3D 2007 (для сравнения; движок DQS не использует).

### 4.3 Загрузка в GPU

`skinningPose` (`src/engine/renderModule/gameRenderer.cpp:L645-L681`):

- Требует все скелет, три объекта преобразований и playable; иначе скиннинг отключён (`:L646-L649`).
- Бросает исключение, если суставов больше 128 (`:L650-L652`).
- Кэширует результат по `mAnimOffset` с проверкой кадра, скелета и playable (`:L653-L657`).
- При непрерывном кадре сохраняет предыдущий `Current` в `Previous`. После разрыва последовательности или смены скелета либо playable делает `Previous = Current` (`:L658-L668`).
- Транспонирует матрицы и создаёт два uniform-буфера (`:L669-L676`).

Контракт UBO: `use` и `bones[128]` (`src/engine/renderModule/gameRendererInterface.h:L35-L39`). Вершинный шейдер скиннинга теперь общий для GBuffer-вариантов (`gbufferShared.vert.glsl`); он читает `BoneIds` (ivec4) и `Weights` (vec4) и держит два UBO: `Bones` (binding 2) и `PreviousBones` (binding 10):

`assets/engine/shaders/render/portable/gbufferShared.vert.glsl:L46-L52`

```glsl
mat4 skin=mat4(1),previousSkin=mat4(1);
if(engine_Bones.use!=0) {
skin=mat4(0); float sum=0;
for(int i=0;i<4;++i) if(BoneIds[i]>=0 && BoneIds[i]<128 && Weights[i]>0) {
skin+=engine_Bones.bones[BoneIds[i]]*Weights[i]; sum+=Weights[i];
} if(sum<1e-5) skin=mat4(1); else skin/=sum;
}
```

Шейдер суммирует до четырёх влияний, пропускает невалидные индексы и неположительные веса и нормирует матрицу на сумму весов. При сумме меньше `1e-5` используется единичная матрица. Аналогично строится `previousSkin` для motion vectors. Нормаль преобразуется через обратную транспонированную матрицу. `assets/engine/shaders/render/portable/gbufferShared.vert.glsl:L46-L58`, `assets/engine/shaders/render/portable/gbufferShared.vert.glsl:L74-L75`.

`SetVertexBoneData` помещает влияние в первый свободный слот. После заполнения четырёх слотов очередное влияние пропускается. Учитывайте порядок костей при экспорте меша. `src/engine/resourceModule/parser/assimpParser.cpp:L177`, `src/engine/resourceModule/parser/assimpParser.cpp:L229-L236`, `src/engine/resourceModule/parser/assimpParser.cpp:L246-L270`.

Трассировка лучей скиннит вершины compute-шейдером перед построением BLAS: `assets_packs/raytracing/shaders/raytracing/skinVertices.comp:L9-L19`. Он суммирует валидные влияния, делит на сумму весов (`:L15`), нормаль преобразует `transpose(inverse(mat3(skin)))` (`:L17`).

### 4.4 Morph targets

Morph targets живут в render-слое, а не в `skeletalModule`:

- Данные: `MorphVertexDelta` (position, normal, tangent как `Vector4f`), `MorphTarget`, `MorphAnimationClip` (`src/engine/renderModule/morphTarget.h:L10-L38`).
- Веса передаются в `MorphWeightsGpu` (размер 528 байт: `Meta[4]`, `Current[16]`, `Previous[16]` как vec4; `src/engine/renderModule/gameRenderer.cpp:L324-L329`), то есть вмещаются до 64 весов (16 vec4 x 4 компоненты). Источник весов `FacialAnimationComponent` хранит ровно `std::array<float, 64>` на меш (`src/engine/coreModule/ecs/components/facialAnimationComponent.cpp:L231-L238`).
- Привязка при отрисовке: uniform `engine_MorphWeights` и storage buffer `engine_MorphDeltas`; веса `Current`/`Previous` берутся из `weightsFor`/`previousWeightsFor`, иначе `DefaultWeight` (`src/engine/renderModule/gameRenderer.cpp:L886-L904`).
- Применение дельт: `assets/engine/shaders/render/lib/morph.glsl:L1-L43` (суммирование `base += deltas[index].xyz * weight`, индекс `(target * vertexCount + gl_VertexIndex) * 3 + attribute`). Библиотека подключается из `assets/engine/shaders/render/portable/gbufferShared.vert.glsl:L24`; morph применяется к позиции/нормали/тангенту до скиннинга (`:L60-L68`).
- Ray tracing не поддерживает геометрию с morph targets: бросается `UnsupportedRayTracing` (`src/engine/renderModule/gameRayTracing.cpp:L237-L239`).
- `onUpdate` сохраняет предыдущие веса с учётом overrides, сэмплирует треки активного клипа по времени и обновляет все связанные слоты (`src/engine/coreModule/ecs/components/facialAnimationComponent.cpp:L240-L268`).

## 5. Жизненный цикл ключевых объектов

- `SkeletalComponent` создаёт три объекта преобразования при загрузке скелета. `finalPlayable` отдаёт приоритет `mPoseOverride`, затем позе волос, затем аниматору. Второй владелец override вызывает исключение. `src/engine/coreModule/ecs/components/skeletalComponent.cpp:L21-L42`, `src/engine/coreModule/ecs/components/skeletalComponent.cpp:L44-L63`.
- `SkeletalAnimationComponent::setAnimation` выбирает `.stategraph`, `.blendspace1d/2d` или клип. При отсутствии playable `onUpdate` повторяет загрузку после появления скелета. `src/engine/coreModule/ecs/components/skeletalAnimationComponent.cpp:L37-L43`, `src/engine/coreModule/ecs/components/skeletalAnimationComponent.cpp:L79-L142`.
- `onUpdate` продвигает свободный playable переменным шагом. При заданном определении ragdoll используется фиксированный шаг. Если владелец уже захватил проигрывание, `advanceFixed` пропускает обновление. `src/engine/coreModule/ecs/components/skeletalAnimationComponent.cpp:L44-L73`, `src/engine/coreModule/ecs/systems/ragdollSystem.cpp:L373-L395`.
- `AnimSample::clone` создаёт экземпляр с теми же ресурсами и восстанавливает время через `seek` (`src/engine/skeletalModule/animationInstance.cpp:L246-L252`).

## 6. Практические примеры

Три прохода преобразования позы в `skinningPose` (`src/engine/renderModule/gameRenderer.cpp:L661-L663`):

```cpp
	auto* local = drawable.mAnimLocalTransform->generateTransforms(drawable.animationPlayable->getPose());
	auto* global = drawable.mAnimGlobalTransform->generateTransforms(local);
	auto* final = drawable.mAnimOffset->offset(global);
```

### Смешивание поз

`AnimBlend` держит выходной `Pose` как поле, поэтому один экземпляр нельзя использовать для двух одновременных результатов (blend space 2D создаёт три экземпляра, `src/engine/skeletalModule/blendspace.cpp:L106-L111`).

| Метод | Строки | Что делает |
|---|---|---|
| `blend` | `src/engine/skeletalModule/animationBlend.cpp:L9-L19` | Покостный Lerp/Slerp/Lerp |
| `blendPartial` | `:L21-L51` | То же в поддереве от `rootJoint` |
| `blendAdditive` | `:L53-L64` | Суммирует T и S с весом, для R умножает базовый поворот на результат `Slerp` |
| `blendPartialAdditive` | `:L66-L96` | Аддитив в поддереве |
| `blendAdditiveWithReference` | `:L98-L113` | Считает дельты относительно reference-позы (`src/engine/skeletalModule/animation.cpp:L37-L47`) |
| `blendPartialAdditiveWithReference` | `:L115-L150` | То же в поддереве |
| `blendMasked` | `:L152-L165` | Маска `uint32_t` по битам суставов |
| `blendMaskedAdditive` | `:L167-L181` | Аддитив по маске |

Граф использует `blend` в узлах смешивания и при переходе, `blendMasked` и `blendMaskedAdditive` в слоях. `src/engine/skeletalModule/stateGraphRuntime.cpp:L185-L214`, `src/engine/skeletalModule/stateGraphRuntime.cpp:L325-L341`, `src/engine/skeletalModule/stateGraphRuntime.cpp:L486-L513`.

### Blend spaces

- 1D: узлы сортируются по значению, дубликаты отвергаются (`src/engine/skeletalModule/blendspace.cpp:L25-L30`); значение зажато в `[min, max]` (`:L41-L45`). Общая фаза `mPhase` нормируется длительностью **первого** узла (`:L71-L72`), каждый сэмплер делает `seek(phase * duration)` (`:L73-L75`), затем линейная смесь двух соседних узлов (`:L76-L92`).
- 2D: строки по значению Y, узлы строки по X; сначала смесь внутри строки (`blendedPoseFromRow`, `:L244-L266`), потом между двумя строками третьим `AnimBlend` (`:L223-L240`).
- Горячая перезагрузка: сравнение `mRevision` и `resource->revision`, пересборка через временный экземпляр (`:L62-L70`, `:L202-L215`).
- Внешний `.blendspace1d/2d` можно вставить и узлом графа состояний (`"Resource"`). Загрузчик раскрывает его во вложенные узлы `Blendspace1D`. `src/engine/resourceModule/skeletonStateGraphManager.cpp:L29-L69`.

!!! info "Вывод"
    Синхронизация фаз в blend space - упрощённый вариант phase matching: клипы должны быть одного цикла шагов (нога вперёд в одной и той же фазе). Для клипов разной «стопной» фазы граф состояний умеет считать `PhaseOffset` автоматически, см. [граф](animation-graph.md).

## 7. Конфигурация

- `MAXBONES = 128` - макрос (`src/engine/skeletalModule/animation.h:L9`), дублируется `MAX_BONES` в C++ (`src/engine/renderModule/gameRendererInterface.h:L35`) и литералом `128` в GLSL (`assets/engine/shaders/render/portable/gbufferShared.vert.glsl:L14-L15`, `assets_packs/raytracing/shaders/raytracing/skinVertices.comp:L6`). Изменение требует правки всех мест и размера UBO.
- Дескриптор использует `SkeletalPlayablePath`. Методы `onDeserialize` и `onSerialize` самого компонента работают с `GraphPath`. `src/engine/coreModule/ecs/components/skeletalAnimationComponent.h:L19-L20`, `src/engine/coreModule/ecs/components/skeletalAnimationComponent.cpp:L145-L159`.
- Расширения ресурсов: `.stategraph`, `.blendspace1d`, `.blendspace2d` (`src/engine/coreModule/ecs/components/skeletalAnimationComponent.cpp:L79-L86`).

## 8. Ограничения и типичные ошибки

### Обратная кинематика

`PoseModifiers` разрешает цепочку по родителям, проверяет типы параметров и выбирает решатель.
`IK::solve` поддерживает двухзвенную цепочку, FABRIK и поворот одного сустава к цели.
Мировая цель переводится в пространство модели перед вызовом. Если задан `WeightCurve`,
его значение умножается на вес модификатора.
`src/engine/coreModule/ecs/components/poseModifiers.cpp:L62-L108`,
`src/engine/coreModule/ecs/components/poseModifiers.cpp:L152-L161`,
`src/engine/coreModule/ecs/components/poseModifiers.cpp:L253-L264`,
`src/engine/coreModule/ecs/components/poseModifiers.cpp:L345-L346`.

При FABRIK число итераций ограничено 64. Решатель завершает поиск при ошибке до 0,01% длины
цепи. Для недостижимой цели он сразу вытягивает цепь. Угловая поправка ограничивается
`maxAngle`, а после изменения локальных поворотов пересчитываются затронутые ветви.
`src/engine/skeletalModule/poseIK.cpp:L51-L76`,
`src/engine/skeletalModule/poseIK.cpp:L157-L203`.

Прежние замечания к `AnimFabrikIK` и `AnimLookAtIK` сняты. Сейчас обе обёртки используют
общий `IK::solve`. Он строит цепь по `parentIndex`, ограничивает аргумент `acos` и записывает
кватернион в порядке XYZW.
`src/engine/skeletalModule/animFabrikIK.cpp:L9-L25`,
`src/engine/skeletalModule/animationLookatIK.cpp:L9-L24`,
`src/engine/skeletalModule/poseIK.cpp:L21-L32`,
`src/engine/skeletalModule/poseIK.cpp:L80-L97`.

### Подозрительные места

!!! bug "Подозрение"
    Аддитивные методы смешивают от `QuaternionF(1.0f, 0.0f, 0.0f, 0.0f)` (`src/engine/skeletalModule/animationBlend.cpp:L59`, `:L84`, `:L108`, `:L138`, `:L173`). Конструктор `Quaternion` принимает `(x, y, z, w)` (`src/engine/mathModule/math.h:L2361-L2365`), а единичный кватернион в самом коде - `(0,0,0,1)` (`src/engine/skeletalModule/animation.h:L14`, `src/engine/skeletalModule/stateGraphIr.h:L145`). Значение `(1,0,0,0)` - поворот на 180 градусов вокруг X. `Slerp` при `a = 0` возвращает первый аргумент (`src/engine/mathModule/math.h:L2799-L2832`), то есть при `t = 0` результат умножается на этот поворот. Особой обработки этого значения в `Slerp` нет. Следствие для нулевой дельты (identity `(0,0,0,1)`, то есть «ничего не добавлять»): `Slerp((1,0,0,0), (0,0,0,1), t)` даёт поворот на \(\pi(1-t)\) вокруг X, и сустав без дельты разворачивается на 180 градусов при `t = 0`, плавно возвращаясь к нейтрали только при `t = 1` (расчёт по формуле, не измерено). Проверка на реальном клипе остаётся открытой.

!!! bug "Подозрение"
    Аддитивный масштаб считается как `base.scale + secondary.scale * t` (`src/engine/skeletalModule/animationBlend.cpp:L60`, `:L85`, `:L109`, `:L139`, `:L174`), но дельта масштаба при импорте - отношение `additive / reference` с нейтралью `1` (`src/engine/skeletalModule/animation.cpp:L41-L43`). Нейтральная дельта `(1,1,1)` при `t = 1` даёт `base + 1`, а не `base`: масштаб суставов без изменения прибавляет единицу. Для трансляции (разность, нейтраль `0`) формула верна. Не проверено на реальном аддитивном клипе.

!!! bug "Подозрение"
    Маска костей - `uint32_t`, выбор бита `1u << i` (`src/engine/skeletalModule/animationBlend.cpp:L155`, `:L170`). Скелет допускает до 128 суставов. `compileBoneMask` отвергает именованные суставы с индексом >= 32 (`src/engine/skeletalModule/stateGraphIr.cpp:L56-L58`), но цикл `blendMasked` идёт по всем `numKeyframes`, и для `i >= 32` сдвиг на 32 и более бит у 32-битного типа - неопределённое поведение в C++. Слой с маской по умолчанию `~0u` (`src/engine/skeletalModule/stateGraphDescriptor.h:L86`) тоже проходит этот цикл.

!!! bug "Подозрение"
    В `blendPartial*` индекс корня имеет тип `uint32_t`, а условие `if (idx >= 0)` (`src/engine/skeletalModule/animationBlend.cpp:L28`, `:L73`, `:L122`) для беззнакового значения всегда истинно; `findJointIndex` возвращает `-1` при отсутствии сустава (`src/engine/skeletalModule/skeleton.cpp:L15`), которое превращается в `0xFFFFFFFF`.


!!! bug "Подозрение"
    `AnimSample::update` приводит накопленное время `mGlobalTime` (double) к `float` перед `fmod` (`float timeInTicks = ticksPerSecond * static_cast<float>(mGlobalTime)`, `src/engine/skeletalModule/animationInstance.cpp:L54`), а `fmod` затем выполняется уже над float-значением, преобразованным обратно в double (`:L55`). `mGlobalTime` не сворачивается по длительности клипа и растёт без ограничения, а шаг `float` растёт вместе с ним: около 0,24 мс при 3600 с и около 8 мс при 86 400 с (оценка по размеру мантиссы 24 бита, не измерено), то есть у долгоживущего проигрывателя фаза анимации дрожит на уровне половины кадра 60 FPS.


- Поиск ключей линейный. При пустом треке сэмплер оставляет значение из bind-позы. `src/engine/skeletalModule/animationInstance.cpp:L87-L103`, `src/engine/skeletalModule/animationInstance.cpp:L207-L244`.
- `Pose` содержит 128 ключей. При размере ключа 40 байт это 5120 байт плюс счётчик. `sampleNode` возвращает позу по значению. `src/engine/skeletalModule/animation.h:L9-L16`, `src/engine/skeletalModule/animation.h:L40-L43`, `src/engine/skeletalModule/stateGraphRuntime.cpp:L185-L201`.
- `AnimBlend::blend` использует `numKeyframes` первого аргумента. Перед смешиванием проверьте соответствие обеих поз одному скелету. `src/engine/skeletalModule/animationBlend.cpp:L9-L19`.

## 9. Связанные уроки курса

- [Скиннинг: LBS и FK](../../course/c6-simulation/skinning.md)
- [Графы анимации](../../course/c6-simulation/animation-graphs.md)
- [IK: FABRIK](../../course/c6-simulation/ik-fabrik.md)
- [Motion matching](../../course/c6-simulation/motion-matching.md)
- [Кватернионы](../../course/c0-math/quaternions.md)
- [Суставы и ограничения](../../course/c6-simulation/joints.md)
