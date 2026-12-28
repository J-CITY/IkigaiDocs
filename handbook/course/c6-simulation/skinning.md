---
title: "C6.8 Скелетная анимация и skinning"
description: "От иерархии суставов и inverse bind matrices до linear blend skinning на GPU: вывод матрицы скиннинга, нормировка весов, артефакт candy-wrapper, dual quaternion skinning, UBO костей и morph targets"
verified_at: ebeca4c9
---

# C6.8 Скелетная анимация и skinning

До сих пор в курсе двигались твёрдые тела: у каждого одна матрица `Transform`. Персонаж — это один непрерывный меш, части которого движутся по-разному, а на сгибах кожа должна деформироваться плавно. Этот урок объясняет, как иерархия суставов и несколько матриц на вершину решают задачу, почему матрица скиннинга равна \(G\cdot B^{-1}\) и откуда берётся известный дефект linear blend skinning. Справочное описание модуля находится на странице [Скелетная анимация и скиннинг](../../engine/simulation/animation.md).

Предпосылки: C0.1 (матрицы и композиция преобразований) и C0.3 (кватернионы и slerp).

## 1. Задача

Анимированный персонаж состоит из десятков тысяч вершин и из нескольких десятков «костей». Нужно получить положение каждой вершины на каждом кадре, соблюдая четыре требования.

1. **Мало данных на кадр.** Аниматор задаёт ключи только для суставов. Положения вершин из них получаются вычислением, а не хранятся.
2. **Иерархия.** Поворот плеча двигает предплечье и кисть. Ключи суставов хранятся относительно родителя, а в мир их переводит цепочка умножений.
3. **Гладкая кожа.** Вершина около локтя зависит сразу от плеча и предплечья. Жёсткая привязка «вершина к одной кости» даёт видимый излом.
4. **Скорость.** Деформацию делает вершинный шейдер для каждой вершины каждого прохода (GBuffer, тени, motion vectors), поэтому на вершину допустимо только несколько матриц.

В IkigaiEngine CPU считает массив матриц по числу суставов (десятки штук на персонажа), а GPU применяет их к вершинам. Такое разделение стандартно: объём CPU-работы зависит от числа суставов, объём GPU-работы — от числа вершин.

## 2. Базовые понятия

- **Joint (сустав, кость)** — узел иерархии со ссылкой на родителя. В движке: имя, `parentIndex` (−1 у корня), `offsetTransform` и `bindPose` (`src/engine/skeletalModule/skeleton.h:L9-L14`).
- **Skeleton** — массив суставов. Порядок «родитель раньше ребёнка» — инвариант, на котором держится FK.
- **Pose** — набор локальных TRS-значений (`translation`, `rotation`, `scale`) по одному на сустав, не больше `MAXBONES = 128` (`src/engine/skeletalModule/animation.h:L9`, `:L12-L16`, `:L40-L43`).
- **Bind pose** — поза, в которой скелет «надет» на меш в момент моделирования (T-pose или A-pose). Вершины меша хранятся именно в ней.
- **Local и global transform** — матрица сустава относительно родителя и относительно модели.
- **FK (forward kinematics)** — вычисление глобальных матриц по локальным: прямой ход вниз по иерархии.
- **Inverse bind matrix** \(B_j^{-1}\) — матрица, переводящая вершину из пространства модели в пространство сустава \(j\) в bind pose. В движке это `offsetTransform`.
- **Skinning matrix** \(S_j\) — итоговая матрица сустава, переводящая вершину из bind pose в текущую позу.
- **Influence и weight** — пара «индекс сустава, вес» у вершины. Вес показывает, насколько вершина следует за суставом. Типичный предел — 4 влияния на вершину (`MAX_BONE_INFLUENCE = 4`, `src/engine/renderModule/vertex.h:L8`).
- **Linear blend skinning (LBS)** — вершина преобразуется каждой из своих матриц, а результаты складываются с весами. Синонимы: skeletal subspace deformation (SSD), matrix palette skinning.
- **Morph target (blend shape)** — набор векторных смещений вершин, добавляемых с весом. Применяется для мимики и корректирующих форм.

## 3. Математика

### 3.1 FK

Обозначим \(L_j = T_j R_j S_j\) — локальную матрицу сустава \(j\) (трансляция, поворот, масштаб; векторы-столбцы, как в движке) и \(p(j)\) — индекс родителя. Глобальная матрица:

\[
G_j =
\begin{cases}
L_j, & p(j) = -1,\\
G_{p(j)}\, L_j, & \text{иначе.}
\end{cases}
\]

Порядок вычисления по возрастанию \(j\) корректен только если \(p(j) < j\). Развернув рекурренцию, получаем \(G_j = L_{r}\,L_{c_1}\cdots L_j\), где \(r\) — корень, а \(c_1,\dots\) — потомки на пути к \(j\). Это композиция преобразований «от корня к листу»: матрица ближайшего предка стоит левее, потому что действует на вектор последней.

### 3.2 Матрица скиннинга

Пусть вершина \(\mathbf v\) задана в пространстве модели при bind pose, а \(B_j\) — глобальная матрица сустава \(j\) в bind pose. Вершина, жёстко привязанная к суставу \(j\), в системе координат сустава имеет постоянные координаты

\[
\mathbf v_{\text{joint}} = B_j^{-1}\mathbf v.
\]

При любой другой позе сустав стоит в \(G_j\), и та же точка в пространстве модели равна \(G_j\mathbf v_{\text{joint}}\). Отсюда

\[
S_j = G_j\,B_j^{-1},\qquad \mathbf v' = S_j\,\mathbf v.
\]

Проверка: в bind pose \(G_j = B_j\), поэтому \(S_j = I\) и вершины не сдвигаются. Именно эту единицу ожидает художник: если проиграть bind pose, меш выглядит так, как его смоделировали.

!!! info "Вывод"
    Матрица \(B_j^{-1}\) зависит только от ассета, поэтому её считают один раз при импорте и хранят в суставе. На кадре остаётся только \(S_j = G_j\,B_j^{-1}\): одно умножение 4×4 на сустав.

### 3.3 Linear blend skinning и нормировка весов

Пусть у вершины влияния \((j_k, w_k)\), \(k = 1..4\). Тогда

\[
\mathbf v' = \sum_{k=1}^{4} w_k\, S_{j_k}\,\mathbf v,\qquad \sum_k w_k = 1,\; w_k \ge 0.
\]

Условие \(\sum w_k = 1\) обязательно. Допустим, все матрицы единичные (bind pose), а сумма весов равна \(\sigma\). Тогда \(\mathbf v' = \sigma\mathbf v\): вершина «съезжает» к началу координат при \(\sigma<1\) и раздувается при \(\sigma>1\). Поэтому при \(\sigma \ne 1\) нужна нормировка: \(\mathbf v' = \frac{1}{\sigma}\sum_k w_k S_{j_k}\mathbf v\).

Суммировать можно сами матрицы: \(M = \sum_k w_k S_{j_k}\), и затем \(\mathbf v' = M\mathbf v\). Результат совпадает, так как преобразование линейно по \(M\). Для нормали нужна матрица, обратная транспонированной: \(\mathbf n' \propto (M^{-1})^{T}\mathbf n\). Это строго верно для одной аффинной матрицы \(M\); для смеси она остаётся разумным приближением.

!!! abstract "Теория"
    Идея смешивания матриц костей восходит к skeletal subspace deformation. Для игр её описал J. Lander, "Skin Them Bones: Game Programming for the Web Generation", Game Developer Magazine, May 1998. Алгебраический анализ LBS как линейной формы по параметрам позы: Merry, Marais, Gain, "Animation Space: A Truly Linear Framework for Character Animation", ACM Transactions on Graphics 25(4), 2006.

### 3.4 Артефакт candy-wrapper

Почему LBS ломается при скручивании? Рассмотрим сустав, поворачивающий часть меша на угол \(\theta\) вокруг оси \(x\). Вершина лежит в плоскости \(yz\) на расстоянии \(r\) от оси и имеет веса \(1/2\) на неповёрнутую кость \(A\) (матрица \(I\)) и на повёрнутую кость \(B\) (матрица \(R(\theta)\)). В плоскости \(yz\) отождествим точку с комплексным числом \(z = y + iz\). Поворот — умножение на \(e^{i\theta}\), поэтому смешанная матрица действует как

\[
M = \tfrac12\bigl(1 + e^{i\theta}\bigr) = e^{i\theta/2}\cos\tfrac{\theta}{2}.
\]

Итог: вершина поворачивается на \(\theta/2\) (это правильно) и **масштабируется в \(\cos(\theta/2)\) раз**. Радиус кожи вокруг оси уменьшается. При \(\theta = 90^\circ\) множитель равен \(0.71\), при \(\theta = 180^\circ\) равен 0: вершина проваливается на ось и кожа схлопывается в точку. Эту форму и называют «candy wrapper» (фантик). Для весов \((w, 1-w)\) множитель равен \(\lvert w + (1-w)e^{i\theta}\rvert = \sqrt{w^2 + (1-w)^2 + 2w(1-w)\cos\theta}\), то есть он тоже меньше 1 для любого \(\theta \neq 0\) и промежуточного \(w\).

Корень проблемы: множество матриц поворота не замкнуто относительно линейной комбинации. Среднее двух поворотов — не поворот, а сжатие.

### 3.5 Dual quaternion skinning

Жёсткое преобразование (поворот \(q\) и сдвиг \(\mathbf t\)) можно закодировать одним **дуальным кватернионом**

\[
\hat q = q_r + \varepsilon\, q_d,\qquad q_r = q,\quad q_d = \tfrac12\,(0,\mathbf t)\,q,\quad \varepsilon^2 = 0.
\]

Здесь \(\varepsilon\) — дуальная единица, \((0,\mathbf t)\) — чистый кватернион сдвига. Смесь с весами \(w_k\) делается в пространстве \(\hat q\), после чего результат нормируется по норме вещественной части:

\[
\hat q_{\text{blend}} = \frac{\sum_k w_k\,\hat q_k}{\bigl\lVert \sum_k w_k\, q_{r,k}\bigr\rVert},
\]

где перед суммой знак у \(\hat q_k\) выбирается так, чтобы \(q_{r,k}\cdot q_{r,0} \ge 0\) (двойное накрытие, см. C0.3). Из нормированного результата поворот берётся как \(q_r\), а сдвиг как \(\mathbf t = 2\,q_d\,\bar q_r\) (векторная часть).

Проверим на сценарии из 3.4. Для кватернионов вокруг одной оси \(x\): \(q_A = (0,0,0,1)\) и \(q_B = (\sin\frac\theta2, 0,0,\cos\frac\theta2)\) в порядке \((x,y,z,w)\). Нормированное среднее равно повороту на ровно \(\theta/2\) без масштабирования, то есть объём сохраняется. Полученное преобразование жёсткое, поэтому схлопывания нет.

!!! abstract "Теория"
    L. Kavan, S. Collins, J. Žára, C. O'Sullivan, "Skinning with Dual Quaternions", Symposium on Interactive 3D Graphics and Games (I3D), 2007. Авторы показывают устранение candy-wrapper и, отдельно, побочный эффект «bulging» на сильных изгибах. DQS описывает только жёсткие преобразования: масштаб и сдвиг (shear) нужно обрабатывать отдельно, что важно для движка с TRS-позами.

### 3.6 Morph targets и порядок операций

Пусть у меша \(m\) целей, у цели \(i\) вектор смещения вершины \(\boldsymbol\delta_i\) и вес \(a_i\). Деформация формы применяется **до** скиннинга, в пространстве модели при bind pose:

\[
\mathbf v^{\text{morph}} = \mathbf v + \sum_{i=1}^{m} a_i\,\boldsymbol\delta_i,\qquad \mathbf v' = M\,\mathbf v^{\text{morph}}.
\]

Причина порядка: смещения были смоделированы в bind pose, а скиннинг поворачивает уже готовую форму вместе с костями. Обратный порядок повернул бы смещения «не туда».

### 3.7 Предыдущие кости и motion vectors

Для TAA и motion blur нужна скорость пикселя в экранных координатах:

\[
\mathbf m = \frac{P V\, \mathbf w_{t}}{w_t} - \frac{P_{\text{prev}} V_{\text{prev}}\, \mathbf w_{t-1}}{w_{t-1}},\qquad
\mathbf w_{t} = Q\,M_t\,\mathbf v,\;\; \mathbf w_{t-1} = Q_{\text{prev}}\,M_{t-1}\,\mathbf v,
\]

где \(Q\) — матрица модели экземпляра, \(M_t\) и \(M_{t-1}\) — матрицы скиннинга текущего и прошлого кадра для **одной и той же вершины**. Если пропустить \(M_{t-1}\), каждая анимированная часть получит нулевую скорость относительно собственной анимации, и TAA начнёт размывать движущиеся конечности. Значит, GPU должен получать два набора костей.

## 4. Алгоритм по шагам

```text
каждый кадр, на каждого видимого персонажа (CPU):
  pose  = playable.getPose()                       // TRS по суставам
  for j in 0..N-1:  L[j] = T(pose[j].t) * R(pose[j].r) * S(pose[j].s)
  for j in 0..N-1:  G[j] = (parent[j] == -1) ? L[j] : G[parent[j]] * L[j]
  for j in 0..N-1:  S[j] = G[j] * inverseBind[j]
  previous = (прошлый кадр был непрерывным) ? прошлые S : S
  upload transpose(S), transpose(previous) в два UBO       // матрицы строка-за-строкой -> столбцы GLSL

на каждую вершину (GPU, vertex shader):
  M = 0; sigma = 0
  for k in 0..3:
    if id[k] валиден and w[k] > 0:  M += bones[id[k]] * w[k];  sigma += w[k]
  M = (sigma < eps) ? I : M / sigma
  v1 = v + sum_i a_i * delta_i(v)                  // morph до скиннинга
  position = Model * M * v1
  normal   = transpose(inverse(mat3(Model * M))) * n
```

## 5. Как это сделано в IkigaiEngine

```mermaid
flowchart LR
    imp["assimpParser: skeleton + inverse bind + веса вершин"] --> sk["Skeleton / Joint"]
    pl["IAnimationPlayable::getPose"] --> l["AnimLocalTransform: T*R*S"]
    l --> g["AnimGlobalTransform: FK"]
    sk --> o["AnimOffset: G * inverseBind"]
    g --> o
    o --> sp["GameRenderer::skinningPose"]
    sp --> ubo["BonesUBO current + previous (128 mat4)"]
    ubo --> vs["gbufferShared.vert.glsl: LBS + morph"]
    ubo --> cs["skinVertices.comp: pre-skin для RT"]
```

### 5.1 Данные: скелет, веса, bind pose

Скелет строится обходом дерева узлов в глубину: узел, чьё имя совпало с костью меша, добавляется в `outSkeleton.joints()`. Для каждого сустава в `bindPose` сохраняется локальное преобразование узла (`mTransformation`), а в `offsetTransform` — матрица `mOffsetMatrix` ассета, то есть \(B_j^{-1}\) (`src/engine/resourceModule/parser/assimpAnimation.cpp:L33-L53`). Родителем становится ближайший предок, уже попавший в список (`:L54-L76`). Обход «сверху вниз» гарантирует \(p(j) < j\) по построению: поэтому `AnimGlobalTransform` может идти циклом по возрастанию индекса без проверки порядка.

`ReadMeshBones` сопоставляет индекс сустава по имени, а `SetVertexBoneData` кладёт пару индекс и вес в первый свободный из четырёх слотов. Слоты заполняются в порядке обхода костей, лишние влияния пропускаются. `src/engine/resourceModule/parser/assimpParser.cpp:L177`, `src/engine/resourceModule/parser/assimpParser.cpp:L229-L236`, `src/engine/resourceModule/parser/assimpParser.cpp:L246-L270`.

!!! info "Вывод"
    При числе влияний больше четырёх порядок костей в файле влияет на итоговую форму. Если веса идут в порядке 0,1, 0,1, 0,1, 0,1, 0,6, шейдер получит четыре равных влияния по 0,25. Сравните с выбором четырёх самых больших весов в упражнении 3.

### 5.2 FK на CPU: три прохода

Локальная, глобальная матрицы и итоговая матрица скиннинга строятся тремя отдельными проходами:

`src/engine/skeletalModule/animationTransform.cpp:L39-L52`

```cpp
PoseTransforms* AnimGlobalTransform::generateTransforms(PoseTransforms* localTransforms) {
	auto& joints = mSkeleton->joints();

	for (uint32_t i = 0; i < mSkeleton->getNumJolts(); i++) {
		if (joints[i].parentIndex == -1) {
			mTransforms.transforms[i] = localTransforms->transforms[i];
		}
		else {
			mTransforms.transforms[i] = mTransforms.transforms[joints[i].parentIndex] * localTransforms->transforms[i];
		}
	}

	return &mTransforms;
}
```

Это ровно рекуррентная формула из 3.1. Локальная матрица собирается как `translation * rotation * scale` (`src/engine/skeletalModule/animationTransform.cpp:L20-L28`), а итоговая — как `global * offsetTransform` (`src/engine/skeletalModule/animationOffset.cpp:L9-L15`), то есть \(S_j = G_j B_j^{-1}\) из 3.2.

!!! info "Вывод"
    `QuaternionF::ToMatrix4` проверяет, что длина кватерниона отличается от 1 меньше чем на \(10^{-4}\), иначе бросает `std::logic_error` (`src/engine/mathModule/math.h:L2554-L2558`, `src/engine/mathModule/math.h:L2590-L2592`). Для диагностики ошибки проверьте длины поворотов в позе перед сборкой локальных матриц.

### 5.3 Матрицы на кадр и предыдущий кадр

`GameRenderer::skinningPose` вызывается лениво при подготовке отрисовки и кэширует результат по ключу `mAnimOffset` (`src/engine/renderModule/gameRenderer.cpp:L645-L681`). Он:

- отказывается скиннить, если нет любого из объектов FK или playable (`:L646-L649`); бросает исключение при числе суставов больше 128 (`:L650-L652`);
- возвращает кэш при совпадении кадра, скелета и playable для того же `mAnimOffset` (`:L653-L657`);
- хранит `Previous` как прошлый `Current`, если кадр непрерывен (тот же скелет, тот же playable, номер кадра на единицу больше), иначе `Previous = Current` (`:L658-L668`);
- транспонирует матрицы при записи (`:L669-L674`) и создаёт два uniform-буфера (`:L675-L676`).

Транспонирование нужно потому, что `Matrix4f` хранит данные построчно (`data[4 * row + column]`, `src/engine/mathModule/math.h:L1887-L1892`), а GLSL читает 16 `float` как столбцы. Каждый кадр на каждого скиннингового персонажа создаются два новых UBO.

Формат буфера: `int use` и `mat4 bones[128]` (`src/engine/renderModule/gameRendererInterface.h:L35-L39`). Размер 16 байт заголовка плюс \(128\cdot 64\) байт, всего 8208 байт.

!!! info "Вывод"
    Число 128, вероятно, выбрано из-за лимита UBO. Спецификации гарантируют только 16 KiB на блок (минимум `maxUniformBufferRange` в Vulkan; минимум `GL_MAX_UNIFORM_BLOCK_SIZE` в OpenGL). 128 матриц занимают 8 KiB и укладываются с запасом, а 256 уже нет (16 KiB плюс заголовок). Комментариев, подтверждающих мотивацию, в коде нет, поэтому это гипотеза.

### 5.4 Шейдер: LBS с нормировкой

Вершинный шейдер читает `BoneIds` (`ivec4`) и `Weights` (`vec4`) и держит два UBO: `Bones` и `PreviousBones` (`assets/engine/shaders/render/portable/gbufferShared.vert.glsl:L12-L15`):

`assets/engine/shaders/render/portable/gbufferShared.vert.glsl:L46-L58`

```glsl
mat4 skin=mat4(1),previousSkin=mat4(1);
if(engine_Bones.use!=0) {
skin=mat4(0); float sum=0;
for(int i=0;i<4;++i) if(BoneIds[i]>=0 && BoneIds[i]<128 && Weights[i]>0) {
skin+=engine_Bones.bones[BoneIds[i]]*Weights[i]; sum+=Weights[i];
} if(sum<1e-5) skin=mat4(1); else skin/=sum;
}
if(engine_PreviousBones.use!=0) {
previousSkin=mat4(0); float sum=0;
for(int i=0;i<4;++i) if(BoneIds[i]>=0 && BoneIds[i]<128 && Weights[i]>0) {
previousSkin+=engine_PreviousBones.bones[BoneIds[i]]*Weights[i]; sum+=Weights[i];
} if(sum<1e-5) previousSkin=mat4(1); else previousSkin/=sum;
}
```

Это формула 3.3. Суммируются матрицы с весами, затем результат делится на \(\sigma\). При \(\sigma<10^{-5}\) применяется единичная матрица. Нормаль преобразуется через `transpose(inverse(mat3(instanceModel()*skin)))` (`assets/engine/shaders/render/portable/gbufferShared.vert.glsl:L74-L75`). Для текущей позиции используются `skin` и `instanceModel()`, для предыдущей — `previousSkin` и `instancePreviousModel()`. После этого применяется деформация в мировом пространстве. `assets/engine/shaders/render/portable/gbufferShared.vert.glsl:L60-L75`, `assets/engine/shaders/render/portable/gbufferShared.vert.glsl:L83-L90`.

Для ray tracing вершины скиннятся заранее в compute-шейдере (пак `raytracing`), чтобы построить BLAS из деформированной геометрии: тот же цикл с нормировкой (`assets_packs/raytracing/shaders/raytracing/skinVertices.comp:L9-L19`). Матрицы для него берёт тот же `skinningPose` (`src/engine/renderModule/gameRayTracing.cpp:L240`).

### 5.5 Morph targets

Данные цели: `MorphTarget { Name, DefaultWeight, Deltas }`, на вершину три `Vector4f` (позиция, нормаль, тангент), всего 48 байт (`src/engine/renderModule/morphTarget.h:L10-L21`). Веса идут в UBO `MorphWeightsGpu` размером 528 байт: `Meta[4]` плюс `Current[16]` и `Previous[16]` как `vec4`, то есть до 64 весов (`src/engine/renderModule/gameRenderer.cpp:L324-L329`). Дельты лежат в storage buffer, привязка делается при отрисовке (`:L886-L904`).

Шейдер суммирует дельты ненулевых весов (`assets/engine/shaders/render/lib/morph.glsl:L15-L26`) и подключается из `gbufferShared.vert.glsl` до скиннинга (`assets/engine/shaders/render/portable/gbufferShared.vert.glsl:L60-L68`): `morphPosition(...)` даёт \(\mathbf v^{\text{morph}}\), затем `skin * vec4(shellPosition, 1)`. Порядок совпадает с 3.6. Для ray tracing морф не поддерживается: сцена бросает `UnsupportedRayTracing` (`src/engine/renderModule/gameRayTracing.cpp:L237-L239`).

### 5.6 Чем движок отличается от учебника

- **Нормировка в шейдере.** Учебная формула предполагает \(\sum w_k=1\) из данных. Движок не гарантирует этого на импорте (5.1), поэтому делит на сумму в шейдере каждой вершины каждого прохода. Цена — лишний `mat4` и деление; выигрыш — устойчивость к плохим ассетам.
- **Смесь матриц.** Смешанная матрица применяется к позиции и участвует в расчёте базиса поверхности. Предыдущая позиция использует отдельную смесь из `PreviousBones`. `assets/engine/shaders/render/portable/gbufferShared.vert.glsl:L46-L58`, `assets/engine/shaders/render/portable/gbufferShared.vert.glsl:L68-L75`, `assets/engine/shaders/render/portable/gbufferShared.vert.glsl:L83-L85`.
- **Растеризация и трассировка.** В GBuffer деформация выполняется в вершинном шейдере. Для RT вычислительный шейдер пишет деформированные вершины в отдельный буфер. `assets/engine/shaders/render/portable/gbufferShared.vert.glsl:L46-L68`, `assets_packs/raytracing/shaders/raytracing/skinVertices.comp:L9-L19`.
- **LBS.** В разобранном пути используются матрицы костей и скалярные веса, как в разделе 3.3.

## 6. Стоимость

**CPU, на персонажа и кадр.** На каждый из \(N\) суставов: сборка \(L_j\) (два умножения 4×4 плюс преобразование кватерниона в матрицу), глобальное умножение и умножение на inverse bind: порядка четырёх умножений 4×4. Одно умножение 4×4 — 64 умножения и 48 сложений. Для \(N = 60\) это около 15 тыс. умножений на персонажа и кадр (оценка по структуре кода, не замер). Асимптотика \(O(N)\). Нагрузка растёт линейно по числу персонажей: 200 персонажей по 60 суставов — около 3 млн умножений на кадр. Кроме этого на каждого персонажа создаются два UBO (по 8208 байт).

**GPU, на вершину.** До четырёх чтений `mat4` из UBO (64 байта каждое), 4 умножения матрицы на скаляр, сложения, деление. Для нормали — `inverse(mat3)`: в шейдере она вычисляется на **каждую вершину**.

!!! info "Вывод"
    `transpose(inverse(mat3(instanceModel()*skin)))` в вершинном шейдере (`gbufferShared.vert.glsl:L74`) — заметная доля ALU. Типичная альтернатива — вычислять матрицу нормали на CPU для жёстких объектов или использовать cofactor-матрицу. Для смеси костей нужна своя матрица на вершину, поэтому здесь обратная матрица неизбежна, пока нет равномерности масштабов.

**Память.** Кадровые данные: \(2\times 8208\) байт на скиннингового персонажа. Данные вершин: 4 индекса (`int`) и 4 веса (`float`), 32 байта (`src/engine/renderModule/vertex.h:L22`, `:L27`). Морфы: 48 байт на вершину на цель; меш в 50 тыс. вершин и 40 целей занимает \(50000\cdot 40\cdot 48\approx 96\) МБ дельт (оценка по формуле). Шейдер читает все ненулевые цели на вершину, поэтому время пропорционально числу активных целей.

**Позу копируют целиком.** `Pose` занимает около 5 КБ (128 ключей по 40 байт плюс счётчик, `src/engine/skeletalModule/animation.h:L40-L43`) независимо от числа суставов в скелете.

Числа выше описывают объём вычислений и данных. Время выполнения зависит от архитектуры GPU и повторного использования данных.

## 7. Альтернативы и современная практика

!!! abstract "Теория"
    - **Dual quaternion skinning.** Kavan et al., I3D 2007: сохраняет объём при скручивании, цена — 8 `float` на кость и нормировка в шейдере, но нет масштаба и shear. В движках используется там, где скручивание критично (предплечья, шея).
    - **Spherical blend skinning.** L. Kavan, J. Žára, "Spherical Blend Skinning: A Real-time Deformation of Articulated Models", I3D 2005. Интерполирует центры вращения, нужны дополнительные данные на вершину.
    - **Pose space deformation и корректирующие blendshapes.** J. P. Lewis, M. Cordner, N. Fong, "Pose Space Deformation: A Unified Approach to Shape Interpolation and Skeleton-Driven Deformation", SIGGRAPH 2000. Скиннинг даёт грубую форму, а корректирующие морфы, управляемые позой, исправляют локти и плечи. Это практический путь в киноиндустрии и в играх с высоким бюджетом.
    - **Дополнительные «twist»-кости.** Предплечье делят на несколько суставов с долями скручивания — самый дешёвый способ скрыть candy-wrapper без смены алгоритма.
    - **Compute skinning и skin cache.** Скиннинг один раз в compute-проходе, результат переиспользуется всеми проходами (Unreal Engine "GPU Skin Cache", опция compute skinning в Unity). Движок уже делает так для RT (5.4), но не для растеризации.
    - **Матрицы 3×4.** Последняя строка аффинной матрицы всегда \((0,0,0,1)\), поэтому на кость хватает 12 `float`: на 25 процентов меньше трафика UBO.
    - **Много персонажей.** Для толп позы запекают в текстуру (vertex animation textures) или считают скиннинг на GPU по буферу всех костей. UBO на 128 костей не масштабируется на тысячи экземпляров без инстансинга.

Как выбирать. LBS остаётся стандартом из-за простоты, векторизации и совместимости с форматами. Если персонаж скручивается заметно, сначала добавляют twist-кости и корректирующие морфы, и только потом меняют алгоритм.

## 8. Упражнения

1. **Candy-wrapper на бумаге.** Для весов \((0.3, 0.7)\) и \(\theta = 120^\circ\) вычислите масштаб радиуса по формуле из 3.4. Затем найдите угол, при котором радиус падает ниже 50 процентов при весах \((0.5, 0.5)\).
2. **Bind pose даёт единицу.** Выведите на бумаге, что \(S_j = I\) при \(G_j = B_j\) для цепочки из трёх суставов, и проверьте, где в движке может нарушиться это равенство, если `bindPose` суставов и `offsetTransform` получены из разных узлов ассета (подсказка: `src/engine/resourceModule/parser/assimpAnimation.cpp:L43-L52`). Затем соберите в `testModule/` временную программу, которая строит `Skeleton` из двух суставов и проверяет, что `AnimOffset::offset` для позы bind возвращает единичные матрицы.
3. **Влияния за пределами четырёх.** Вершина имеет шесть влияний в порядке \((0.15, 0.12, 0.10, 0.08, 0.30, 0.25)\). Найдите веса после нормировки первых четырёх и четырёх самых больших. Если только пятая кость повёрнута на \(90^\circ\) вокруг оси на расстоянии 0,3 м от вершины, насколько различаются положения вершины?
4. **Бюджет UBO.** Если перейти на матрицы 3×4, сколько костей поместится в 16 KiB с заголовком из 16 байт? А в 64 KiB? Какое решение вы предпочли бы для толпы и почему.

## См. также

- Страницы движка: [Скелетная анимация и скиннинг](../../engine/simulation/animation.md), [Граф состояний анимации](../../engine/simulation/animation-graph.md), [Ragdoll](../../engine/simulation/ragdoll.md).
- Уроки: [Векторы и матрицы](../c0-math/vectors-matrices.md), [Кватернионы и slerp](../c0-math/quaternions.md), [Анимационные графы](animation-graphs.md), [IK: FABRIK](ik-fabrik.md).
