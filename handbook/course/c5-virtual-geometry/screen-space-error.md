---
title: "C5.5 Экранная ошибка и монотонный разрез DAG"
description: "Как перевести объектную ошибку упрощения в пиксели и почему независимый выбор LOD для каждого кластера не даёт трещин"
verified_at: 3d53a5a6
---

# C5.5 Экранная ошибка и монотонный разрез DAG

Предыдущий урок (C5.4) описывал, как cooker строит DAG кластеров. Здесь разберём, как runtime выбирает из этого DAG ровно один набор кластеров на кадр. Выбор идёт параллельно, без обхода графа, и не даёт трещин. Справочное описание подсистемы находится на странице [Virtual geometry](../../engine/rendering/virtual-geometry.md).

Предпосылки: C0.2 (матрица проекции и clip space) и C5.4 (группы, блокировка границ).

## 1. Задача

Классический discrete LOD хранит несколько версий меша и выбирает одну на объект по расстоянию до камеры. Для мешей огромного размера этого недостаточно. Возьмём скалу длиной 200 м: её ближний к камере край требует миллиметровой точности, а дальний край виден в несколько пикселей. Один LOD на весь объект означает выбор из двух плохих вариантов: либо весь меш рисуется детально и мы платим за миллионы невидимо мелких треугольников, либо он рисуется грубо и вблизи заметно мылится.

Решение — выбирать детализацию для каждого кластера, то есть кусочка из ≤128 треугольников. Сразу возникают два вопроса.

1. **Метрика.** Нужна величина, сравнимая между кластерами разного размера, на разном расстоянии и в разных экземплярах. Это экранная ошибка в пикселях.
2. **Согласованность.** Соседние кластеры решают независимо (на GPU это разные потоки). Нужно гарантировать, что вместе они покроют поверхность ровно один раз: без дыр, без двойного покрытия и без T-образных трещин на стыках.

## 2. Базовые понятия

- **Кластер** — до 128 треугольников одного материала (`VMeshMaxClusterTriangles`, `src/engine/virtualGeometryModule/vmeshFormat.h:L34`).
- **Группа** — около 8 соседних кластеров одного уровня (`GroupSize`). Группа сливается в один меш, упрощается примерно вдвое с **заблокированной внешней границей** и снова режется на кластеры. Кластеры, которые группа поглотила, называются её детьми, а кластеры, которые она породила, — её выходами.
- **DAG упрощения.** Рёбра идут от кластера к группе-потребителю и от группы к её выходам. Это не дерево: выходы одной группы на следующем уровне могут попасть в разные группы-потребители (`vmeshFormat.h:L23-L24`).
- **Объектная ошибка** `Error` — абсолютное геометрическое отклонение кластера от исходного меша в единицах модели (опция `meshopt_SimplifyErrorAbsolute`). У листьев она равна 0.
- **`LodBounds`** — сфера, к которой «привязана» ошибка. Для листа это его собственная сфера, для выхода группы — общая сфера группы.
- **`ParentError` / `ParentLodBounds`** — ошибка и сфера группы, которая поглотит кластер на следующем уровне. У корня `ParentError = FLT_MAX`.
- **Разрез (cut) DAG** — множество кластеров, которое пересекает каждый путь «лист → корень» ровно в одном кластере. Такое множество покрывает исходную поверхность ровно один раз.

## 3. Математика

### 3.1 Сколько пикселей занимает отрезок длины e

Обозначения: \(H\) — высота viewport в пикселях; \(\varphi\) — вертикальный угол обзора (fovY); \(P\) — матрица проекции; \(P_{11}\) — её элемент в строке 1 и столбце 1 (нумерация с нуля); \(z\) — глубина точки вдоль оси взгляда.

Симметричная перспективная матрица (`CreateFrustum`, `src/engine/mathModule/math.h:L2320-L2338`) строится по near-плоскости высотой \(t-b = 2 z_n \tan(\varphi/2)\):

\[
P_{11} = \frac{2 z_n}{t-b} = \frac{2 z_n}{2 z_n \tan(\varphi/2)} = \cot\frac{\varphi}{2}.
\]

Точка с координатой \(y\) на глубине \(z\) после деления на \(w=z\) получает \(y_{ndc} = P_{11}\, y / z\). Диапазон NDC \([-1, 1]\) имеет высоту 2 и отображается на \(H\) пикселей, поэтому вертикальный отрезок длины \(e\), перпендикулярный лучу, занимает

\[
\text{px} = \frac{e\,P_{11}}{z}\cdot\frac{H}{2} = \frac{e\,K}{z},\qquad K \equiv \frac{H\,P_{11}}{2} = \frac{H}{2\tan(\varphi/2)}.
\]

\(K\) — это `ProjectionScale`, число пикселей на единицу длины на единичном расстоянии. Например, при \(H = 1080\) и \(\varphi = 60^\circ\) получаем \(P_{11} = \sqrt3 \approx 1.732\) и \(K \approx 935.3\).

Для **ортографической** проекции \(P_{11} = 2/h_o\), где \(h_o\) — высота видимой области в мировых единицах. Деления на \(z\) нет, и \(\text{px} = e\,H P_{11}/2 = e\,H/h_o\). Формула \(K = H P_{11}/2\) годится для обоих случаев, поэтому движок хранит одно число (комментарий `src/engine/virtualGeometryModule/runtime/virtualGeometrySelection.h:L17-L19`).

### 3.2 Консервативное расстояние и масштаб экземпляра

Ошибка кластера может находиться в любой точке внутри `LodBounds`. Поэтому безопасно брать **ближайшую к камере** точку сферы. Обозначения: \(M\) — мировая матрица экземпляра; \(\mathbf c, r\) — центр и радиус сферы в объектном пространстве; \(\mathbf x\) — позиция камеры; \(s\) — максимальная длина столбцов верхнего блока 3×3 матрицы \(M\) (`MaxScale`); \(z_n\) — near-плоскость.

\[
p(e, S) =
\begin{cases}
+\infty, & e \ge E_{root} = \texttt{FLT\_MAX},\\[2pt]
\dfrac{e\,s\,K}{\max\big(\lVert M\mathbf c - \mathbf x\rVert - r s,\; z_n\big)}, & \text{перспектива},\\[8pt]
e\,s\,K, & \text{ортография}.
\end{cases}
\]

Вместо глубины \(z\) здесь стоит евклидово расстояние \(d \ge z\). Отсюда две особенности.

!!! info "Вывод"
    Метрика не зависит от поворота камеры: \(\lVert M\mathbf c - \mathbf x\rVert\) не меняется, когда камера только вращается, поэтому LOD не «дышит» при осмотре на месте. Цена такого выбора: у края экрана, под углом \(\theta\) к оси взгляда, \(z = d\cos\theta\), и ошибка недооценивается примерно в \(1/\cos\theta\) раз. Для \(\varphi=60^\circ\) на верхнем краю это ≈15%. Clamp к \(z_n\) обрабатывает камеру внутри сферы: знаменатель становится минимальным, проекция максимальной, и кластер уточняется до листьев.

### 3.3 Предикат разреза

Пусть \(\tau \ge 0\) — порог в пикселях. Кластер рисуется тогда и только тогда, когда

\[
p(\texttt{Error}, \texttt{LodBounds}) \;\le\; \tau \;<\; p(\texttt{ParentError}, \texttt{ParentLodBounds}).
\]

Словами: «я уже достаточно точен, а мой родитель ещё нет». Предикат локальный: он читает только 96 байт кластера и параметры экземпляра.

### 3.4 Почему выбирается ровно один уровень

Обозначим через \(p_G\) проекцию пары \((e_G, S_G)\) группы \(G\). Cooker гарантирует два инварианта для группы-потребителя \(B\) и любой её дочерней группы \(A\):

- (I1) \(e_B = \max(\max_{A} e_A,\; e^{simp}_B) \ge e_A\);
- (I2) \(S_B \supseteq S_A\), то есть \(\lVert\mathbf c_A - \mathbf c_B\rVert + r_A \le r_B\).

**Лемма (монотонность проекции).** Если выполняются (I1), (I2) и \(\lVert M\mathbf v\rVert \le s\lVert\mathbf v\rVert\) для любого \(\mathbf v\), то \(p_A \le p_B\).

*Доказательство.* Обозначим \(d_X = \lVert M\mathbf c_X - \mathbf x\rVert - r_X s\). По неравенству треугольника

\[
d_B \le \lVert M\mathbf c_A - \mathbf x\rVert + \lVert M(\mathbf c_B-\mathbf c_A)\rVert - r_B s
\le \lVert M\mathbf c_A - \mathbf x\rVert + s\,(r_B - r_A) - r_B s = d_A .
\]

Функция \(\max(\cdot, z_n)\) неубывающая, поэтому знаменатель у \(B\) не больше, а числитель \(e_B s K\) не меньше. В ортографии (I2) не нужен. ∎

**Теорема (ровно один кластер на пути).** Возьмём путь \(c_0 \to G_1 \to c_1 \to \dots \to G_k \to c_k\) от листа \(c_0\) к корню \(c_k\), где \(c_i\) — выход \(G_i\), поглощённый \(G_{i+1}\). Положим \(p_0 = 0\) (лист) и \(p_{k+1} = +\infty\) (корень). По лемме \(0 = p_0 \le p_1 \le \dots \le p_k < p_{k+1}\). Кластер \(c_i\) выбран \(\iff p_i \le \tau < p_{i+1}\). Пусть \(i^* = \max\{i : p_i \le \tau\}\); такой индекс существует, потому что \(p_0 = 0 \le \tau\), и \(i^* \le k\). При \(i < i^*\) имеем \(p_{i+1} \le p_{i^*} \le \tau\), а при \(i > i^*\) имеем \(p_i > \tau\). Значит, выбран только \(c_{i^*}\). ∎

**Сиблинги решают одинаково.** Все выходы \(G\) хранят одни и те же биты \((e_G, S_G)\) как `Error`/`LodBounds`. Все дети \(G\) хранят те же биты как `ParentError`/`ParentLodBounds`. Поэтому для группы есть ровно одно число \(p_G\), и решение «заменить детей группы её выходами» принимается целиком: \(p_G \le \tau\) включает все выходы и выключает всех детей.

!!! info "Вывод: почему нет трещин"
    Пусть в разрезе соседствуют выход группы \(B\) и кластер, нарисованный «тоньше», чем \(B\). Их общая кромка проходит по внешней границе \(B\), а эту границу cooker заблокировал при упрощении \(B\) (`lockGroupBorders`). Обратная ситуация, когда сосед тоньше дочерней группы \(A\) группы \(B\) и при этом нарисован выход \(B\), невозможна: она требовала бы \(p_A > \tau \ge p_B\), а это противоречит лемме. Следовательно, стыкуются только кромки, которые были зафиксированы.

### 3.5 Почему слияние сфер должно быть консервативным

(I2) — не косметика. Если родительская сфера не содержит дочернюю, найдётся камера, для которой \(p_B < p_A\). Тогда при \(p_B \le \tau < p_A\) нарисуются и дети \(A\), и выходы \(B\) поверх той же области (двойное покрытие и z-fighting). Похожий сценарий в другом месте DAG даёт дыру. `meshopt_computeSphereBounds` возвращает приближённую сферу, поэтому движок досчитывает радиус в `double` как \(\max_i(\lVert\mathbf c_i - \mathbf c\rVert + r_i)\). Затем результат округляется к `float` **вверх** через `nextafter`. Округление `float(radius)` идёт к ближайшему и может уменьшить радиус на ½ ulp. Шаг `nextafter` возвращает его выше точного значения.

!!! warning "Не подтверждено"
    Строгой монотонности в `float` на runtime нет. \(d_A\) и \(d_B\) считаются от разных центров с разными ошибками округления длины. Нарушение возможно, только если запас \(r_B - r_A - \lVert\mathbf c_A - \mathbf c_B\rVert\) меньше нескольких ulp расстояния, а \(\tau\) попадает в это окно. Валидаторы допускают относительную погрешность 1e-5 (`src/engine/virtualGeometryModule/runtime/virtualGeometrySelection.cpp:L43-L50`), а GPU-тест считает расхождения в пределах 1e-4 от границы «граничными» (см. §5.5). Насколько часто такое бывает на реальных ассетах, не измерялось.

## 4. Алгоритм

```text
cook (на материал):
  clusters = clusterize(leaf triangles); for c: c.Error = 0, c.LodBounds = tight(c)
  while |clusters| > 1:
    groups = partition(clusters, ~8)
    lock vertices shared by ≥2 groups
    for G in groups:
      e_simp, tris = simplify(merge(G), ratio 0.5, locked border)
      if stuck: defer (≤2 раз) или emit G as roots (ParentError = FLT_MAX)
      e_G = max(max c.Error for c in G, e_simp)
      S_G = round_up(MergeSpheres(c.LodBounds for c in G))
      emit c in G with ParentError = e_G, ParentLodBounds = S_G
      new = clusterize(tris); for n in new: n.Error = e_G, n.LodBounds = S_G
    clusters = all new
runtime (на экземпляр, на кластер, параллельно):
  if not (p(ParentError, ParentLodBounds) > τ): reject   // родитель уже точен
  accept iff p(Error, LodBounds) <= τ
```

Небольшой DAG. Порог выбран так, что \(p_{G_1} \le \tau < p_{G_2} \le p_{G_3}\). Зелёные кластеры образуют разрез.

```mermaid
flowchart BT
    c0["c0 (лист)"] --> G1(["G1: e1, S1"])
    c1["c1 (лист)"] --> G1
    c2["c2 (лист)"] --> G1
    c3["c3 (лист)"] --> G2(["G2: e2, S2"])
    c4["c4 (лист)"] --> G2
    c5["c5 (лист)"] --> G2
    G1 --> c6["c6"]
    G1 --> c7["c7"]
    G2 --> c8["c8"]
    G2 --> c9["c9"]
    c6 --> G3(["G3: e3 = max(e1, e2, simp), S3 ⊇ S1 ∪ S2"])
    c7 --> G3
    c8 --> G3
    c9 --> G3
    G3 --> c10["c10 (корень, ParentError = FLT_MAX)"]
    classDef drawn fill:#2e7d32,color:#ffffff,stroke:#1b5e20
    class c3,c4,c5,c6,c7 drawn
```

Кластеры c0–c2 отбрасываются, потому что их родитель G1 уже точен. Выходы G2 (c8, c9) отбрасываются, потому что \(p_{G_2} > \tau\). Корень отбрасывается по той же причине. Граница между c6/c7 и c3–c5 — это граница групп G1 и G2, заблокированная на уровне 0.

## 5. Как это сделано в IkigaiEngine

### 5.1 Контракт формата

`src/engine/virtualGeometryModule/vmeshFormat.h:L19-L28` фиксирует инварианты прямо в заголовке: `ParentError >= Error`, `ParentLodBounds` содержит `LodBounds`, и предикат имеет вид `ProjectedError(Error, LodBounds) <= Threshold < ProjectedError(ParentError, ParentLodBounds)`. Корень помечен как `VMeshRootError = 3.402823466e+38f`, то есть `FLT_MAX` (`:L35`). Сам `VMeshCluster` занимает 96 байт (`:L67-L82`): шесть `uint32`, два `float` ошибок и четыре `vec4`-сферы/конуса.

### 5.2 Cooker: ошибка и сфера группы

`src/tools/vmeshCooker/vmeshCooker.cpp:L759-L772`:

```cpp
const VMeshSphere bounds = MergeSpheres(spheres);
const float groupError = std::max(childError, simplifyError);
uint32_t generation = 0;
for (size_t i = 0; i < memberCount; ++i) {
	generation = std::max(generation, members[i].Generation + 1u);
}
const uint32_t groupId = m_nextGroupId++;
emitGroup(material, members, memberCount, pool, groupError, bounds, groupId);
const size_t firstNew = pending.size();
clusterize(material, simplified.data(), simplified.size(), groupId, pending, pendingPool);
for (size_t i = firstNew; i < pending.size(); ++i) {
	pending[i].LodBounds = bounds;
	pending[i].Error = groupError;
	pending[i].Generation = generation;
}
```

Одни и те же переменные `groupError`/`bounds` уходят и детям (через `emitGroup` они становятся `ParentError`/`ParentLodBounds`), и выходам (`Error`/`LodBounds`). Из этого и следует побитовое совпадение из §3.4. Его проверяет загрузчик paged-формата: `fine.ParentError != coarse.Error || !SameSphere(...)` (`src/engine/virtualGeometryModule/format/vmeshIO.cpp:L424-L426`). `childError` — максимум по членам группы (`src/tools/vmeshCooker/vmeshCooker.cpp:L728`).

`MergeSpheres` (`src/tools/vmeshCooker/vmeshCooker.cpp:L509-L522`):

```cpp
static VMeshSphere MergeSpheres(const std::vector<VMeshSphere>& spheres) {
	const meshopt_Bounds merged
		= meshopt_computeSphereBounds(&spheres[0].Center[0], spheres.size(), sizeof(VMeshSphere), &spheres[0].Radius, sizeof(VMeshSphere));
	VMeshSphere result = ToSphere(merged);
	double radius = result.Radius;
	for (const VMeshSphere& sphere : spheres) {
		const double dx = double(sphere.Center[0]) - result.Center[0];
		const double dy = double(sphere.Center[1]) - result.Center[1];
		const double dz = double(sphere.Center[2]) - result.Center[2];
		radius = std::max(radius, std::sqrt(dx * dx + dy * dy + dz * dz) + sphere.Radius);
	}
	result.Radius = std::nextafter(float(radius), FLT_MAX);
	return result;
}
```

`lockGroupBorders` (`src/tools/vmeshCooker/vmeshCooker.cpp:L560-L582`) помечает вершины, у которых **позиция** (через `remap`) встречается в двух и более группах, а также «замороженные» вершины застрявших групп. Застрявшая группа после двух отсрочек (`MaxStuckDeferrals`) становится набором корней с `VMeshRootError` (`src/tools/vmeshCooker/vmeshCooker.cpp:L750-L756`). Её вершины замораживаются навсегда, иначе соседи, упрощённые позже, сдвинули бы общую кромку. Последний оставшийся кластер тоже становится корнем (`src/tools/vmeshCooker/vmeshCooker.cpp:L778-L780`).

Тот же предикат в объектном пространстве (\(\tau\) в единицах модели) cooker применяет для fallback-меша: `cluster.Error <= threshold && threshold < cluster.ParentError` (`src/tools/vmeshCooker/vmeshCooker.cpp:L798-L799`). Получается частный случай \(p(e) = e\), то есть ортография с \(sK = 1\).

### 5.3 CPU-эталон

`src/engine/virtualGeometryModule/runtime/virtualGeometrySelection.cpp:L73-L85`:

```cpp
float ProjectedErrorPixels(
	float error, const VMeshSphere& sphere, const VirtualGeometryInstanceTransform& instance, const VirtualGeometryView& view) {
	if (error >= VMeshRootError) {
		return std::numeric_limits<float>::infinity();
	}
	const float worldError = error * instance.MaxScale;
	if (view.Orthographic) {
		return worldError * view.ProjectionScale;
	}
	const auto center = TransformPoint(instance.World, sphere.Center);
	const float distance = MATH::Vector3f::Length(center - view.CameraPosition) - sphere.Radius * instance.MaxScale;
	return worldError * view.ProjectionScale / std::max(distance, view.ZNear);
}
```

`IsClusterInLodCut` (`src/engine/virtualGeometryModule/runtime/virtualGeometrySelection.cpp:L87-L94`) сначала проверяет родителя: `if (!(Proj(Parent) > threshold)) return false;`. Запись через `!(>)` вместо `<=` выбрана намеренно: NaN-проекция родителя даёт «отказ», а не «принять». Сначала родитель потому, что в глубоком DAG большинство кластеров — мелкие уровни, которые отсекаются уже на этой проверке (комментарий на `src/engine/virtualGeometryModule/runtime/virtualGeometrySelection.cpp:L89`). `MaxScale` — максимальная длина столбца матрицы (`src/engine/virtualGeometryModule/runtime/virtualGeometrySelection.cpp:L56-L62`).

!!! bug "Подозрение"
    Лемма из §3.4 требует \(\lVert M\mathbf v\rVert \le s\lVert\mathbf v\rVert\), то есть \(s \ge \lVert M_{3\times3}\rVert_2\). Максимальная длина столбца совпадает со спектральной нормой только при ортогональных столбцах (TRS без сдвига). Сдвиг возникает, например, у дочернего объекта, повёрнутого внутри неравномерно масштабированного родителя. Для \(\begin{psmallmatrix}1&1\\0&1\end{psmallmatrix}\) столбцы имеют длины 1 и \(\sqrt2 \approx 1.414\), а спектральная норма равна \(\approx 1.618\). Тогда и радиус для frustum culling, и монотонность разреза формально не гарантированы. Для сравнения, BVH-обход использует оценку через норму Фробениуса (`src/engine/virtualGeometryModule/runtime/virtualGeometryHierarchy.cpp:L126-L154`). Вердикта нет: нужен тест со сдвиговой матрицей.

### 5.4 Откуда берётся ProjectionScale

`src/engine/renderModule/gameRenderer.cpp:L822`:

```cpp
virtualGeometryInput.View.ProjectionScale = float(renderSize.y) * unjitteredProjection.getData()[1 * 4 + 1] * 0.5f;
```

Матрица хранится построчно, поэтому `getData()[5]` — это \(P_{11}\). Её задаёт `Frustum.data[5] = maxView / height` в `src/engine/mathModule/math.h:L2329`. Clip-коррекция для VK/DX12/Metal (`src/engine/renderModule/gameRenderer.cpp:L638-L647`) меняет только строку 2 (z), а Y-flip делается viewport'ом, поэтому \(P_{11} > 0\). `unjitteredProjection` — копия до TAA-джиттера (`src/engine/renderModule/gameRenderer.cpp:L681`).

!!! info "Вывод"
    \(H\) берётся из `renderSize` (`src/engine/renderModule/gameRenderer.cpp:L678`), то есть это **внутреннее** разрешение рендера, а не разрешение вывода. С апскейлером порог «1 пиксель» означает пиксель внутреннего разрешения, и LOD огрубляется вместе с dynamic resolution. Это логично: мельче внутреннего пикселя растеризатор всё равно ничего не различит.

### 5.5 GPU-зеркало

`assets_packs/virtual_geometry/shaders/virtualGeometry/vgCullCommon.glsl:L126-L141` (файл теперь закоммичен целиком, прежняя оговорка о сдвиге строк относительно HEAD снята):

```glsl
float vgProjectedError(float error, vec4 sphere, VgCullInstance instance) {
	if (error >= 3.402823466e+38) {
		return uintBitsToFloat(0x7f800000u);
	}
	precise float worldError = error * instance.Params.z;
	if ((instance.Indices.w & VG_INSTANCE_LOD_ORTHOGRAPHIC) != 0u) {
		precise float orthographic = worldError * instance.LodCamera.w;
		return orthographic;
	}
	vec3 center = vgTransformPoint(instance.LodRow0, instance.LodRow1, instance.LodRow2, sphere.xyz);
	precise float distance = vgLength(center - instance.LodCamera.xyz) - sphere.w * instance.Params.z;
	precise float scaled = worldError * instance.LodCamera.w;
	precise float pixels = scaled / max(distance, instance.Params.w);
	return pixels;
}
```

`vgInLodCut` (`assets_packs/virtual_geometry/shaders/virtualGeometry/vgCullCommon.glsl:L143-L150`) повторяет порядок «сначала родитель» и форму `!(> threshold)`. В заголовке файла (`:L1-L4`) сказано, что математика повторяет CPU «operation by operation» и помечена `precise`, чтобы компилятор не делал contraction (FMA) и не переставлял операции. Помощники `vgTransformPoint` и `vgLength` (`:L90-L107`) повторяют порядок сумм `Matrix4f * Vector3f` (`src/engine/mathModule/math.h:L1805-L1809`) и `Vector3f::Length` (`src/engine/mathModule/math.h:L279-L281`).

Зачем нужна побитовая идентичность? Причин две, и вторая важнее первой.

1. **Тестируемость.** CPU-путь — эталон: движок хранит `lastGpuFrame()` и умеет снимать результат GPU-выбора (`captureGpuSelection`/`collectGpuSelection`: `src/engine/renderModule/virtualGeometry/virtualGeometryRenderer.h:L263-L270`), чтобы сравнить множества пар (экземпляр, кластер) с CPU-разрезом. Пока формулы совпадают до бита, любое расхождение означает баг, а не шум. Сами тесты, которые это делали (раньше в `testModule/`), в текущем дереве не найдены: проверка эквивалентности сейчас не подтверждена.
2. **Корректность разреза на GPU.** `vgProjectedError` встраивается в `vgInLodCut` дважды: для родителя и для себя. Дети группы \(G\) вычисляют \(p_G\) в одной точке встраивания, выходы \(G\) — в другой. Без `precise` компилятор вправе сжать `a*b + c` в FMA в одном месте и не сжать в другом. Тогда «\(p_G > \tau\)» у детей и «\(p_G \le \tau\)» у выходов перестают быть строгими дополнениями, и у самой границы \(\tau\) получится дыра или двойное покрытие.

### 5.6 Порог и FreezeLod

Порог экземпляра равен `ErrorThreshold × ThresholdScale` (`src/engine/renderModule/virtualGeometry/virtualGeometryRenderer.cpp:L589`). По умолчанию `ErrorThreshold = 1.0f` пиксель (`src/engine/coreModule/ecs/components/virtualMeshRenderer.h:L37-L38`). Порог 0 даёт листья, потому что для листа \(p = 0 \le 0\). `ThresholdScale = 1.0f` — глобальный регулятор качества (`src/engine/renderModule/virtualGeometry/virtualGeometryRenderer.h:L61-L62`). `FreezeLod` (`:L55-L56`) запоминает трансформ, вид и порог экземпляра в момент заморозки (`src/engine/renderModule/virtualGeometry/virtualGeometryRenderer.cpp:L842-L853`) и передаёт их в `LodRow*`/`LodCamera`/`Params.zw` (`:L857-L870`). Culling при этом продолжает использовать текущие `WorldRow*`. Это отладочный инструмент: можно облететь замороженный разрез и посмотреть на него со стороны.

**Отличия от «учебной» версии.** (1) Используется евклидово расстояние до ближайшей точки сферы, а не глубина. (2) Один `MaxScale` вместо полной матрицы. (3) Застрявшие группы становятся корнями, поэтому DAG — лес с корнями на разных уровнях. (4) Предикат применяется плоско ко всем кластерам, без обхода графа.

## 6. Стоимость

**На один тест (GPU).** Одна проекция — это примерно 9 mul + 9 add на `vgTransformPoint`, 3 mul + 2 add + `sqrt` на длину и ещё около 5 операций плюс одно деление. Итого около 30 FLOP, один `sqrt` и одно деление. `precise` запрещает FMA, так что инструкций чуть больше. `vgInLodCut` выполняет одну или две проекции. Когда родитель уже точен, срабатывает ранний выход после первой. Обе проекции считаются, когда родитель неточен: это и выбранные кластеры, и кластеры грубее разреза. Чтение: `engine_VgClusters.Items[clusterIndex]` загружает `VgCluster` целиком (96 байт, `assets_packs/virtual_geometry/shaders/virtualGeometry/vgClusterCullPass.glsl:L131`), хотя LOD-тесту нужны 40 байт (две ошибки и две сферы). Компилятор может сузить загрузку, но это не гарантировано. `VgCullInstance` (240 байт в C++) одинаков для всех потоков workgroup и читается из кэша.

**Асимптотика.** Плоский путь по умолчанию — это один поток на пару (видимый экземпляр, кластер всех уровней): dispatch X = кластеры, Y = экземпляры (`assets_packs/virtual_geometry/shaders/virtualGeometry/vgClusterCull.comp.glsl:L2-L5`). Работа равна \(O(N_{inst}\cdot N_{clusters})\). Если каждый уровень вдвое меньше предыдущего, \(N_{clusters} \approx 2N_{leaf}\), то есть тестируются и все уровни, которые заведомо не попадут в разрез.

!!! info "Вывод (оценка, не замер)"
    Меш из 1M треугольников даёт около 8k листьев по 128 треугольников и около 16k кластеров. 100 экземпляров дают 1.6M потоков и около 150 МБ запросов к кэшу (16k × 96 Б × 100). Это мало по ALU и заметно по памяти, если буфер кластеров ассета (≈1.5 МБ) вытесняется из L2.

**Альтернатива в движке.** Opt-in `HierarchyTraversal` (по умолчанию `false`, `src/engine/renderModule/virtualGeometry/virtualGeometryRenderer.h:L64-L65`) строит BVH над кластерами и отбрасывает узел целиком по консервативным границам. Если даже максимальная родительская ошибка узла при знаменателе \(z_n\) не превышает \(\tau\), узел отбрасывается (`src/engine/virtualGeometryModule/runtime/virtualGeometryHierarchy.cpp:L164-L170`). То же происходит, если минимальная собственная ошибка при максимально возможном расстоянии уже больше \(\tau\) (`:L172-L180`). Это тема урока C5.1. Здесь важно одно: отсечение там консервативно, поэтому разрез тот же, что у плоского пути.

## 7. Альтернативы и современная практика

!!! abstract "Теория"
    - **Discrete LOD.** Несколько версий меша, переключение по расстоянию или размеру на экране. Даёт «popping» и один LOD на объект: для больших мешей это проблема из §1. Обзор: D. Luebke et al., *Level of Detail for 3D Graphics*, Morgan Kaufmann, 2002.
    - **Progressive meshes.** H. Hoppe, «Progressive Meshes», SIGGRAPH 1996: последовательность edge collapse и обратимых vertex split. «View-Dependent Refinement of Progressive Meshes», SIGGRAPH 1997: иерархия вершин и экранный критерий для каждой вершины. Это гранулярность на уровне вершины, поэтому обход последовательный и плохо ложится на GPU.
    - **Террейн.** P. Lindstrom et al., «Real-Time, Continuous Level of Detail Rendering of Height Fields», SIGGRAPH 1996. M. Duchaineau et al., «ROAMing Terrain», IEEE Visualization 1997. T. Ulrich, «Rendering Massive Terrains using Chunked Level of Detail Control», SIGGRAPH 2002 course. В Chunked LOD экранная ошибка равна \(\rho = \delta\,K/D\) — та же формула, что в §3.1. Трещины там закрываются «юбками» (skirts), а не блокировкой границ.
    - **Кластерный DAG с заблокированными границами.** P. Cignoni et al., «Batched Multi Triangulation», IEEE Visualization 2005. Исходная идея: упрощать группы патчей с фиксированной границей и выбирать разрез по монотонной ошибке.
    - **Nanite.** B. Karis, R. Stubbe, G. Wihlidal, «A Deep Dive into Nanite Virtualized Geometry», SIGGRAPH 2021 Advances in Real-Time Rendering. Это тот же предикат «своя ошибка ≤ τ < ошибка родителя» с монотонными ошибкой и сферами. Вместо плоского перебора там иерархический обход BVH групп с persistent threads.
    - **meshoptimizer `clusterlod.h`.** A. Kapoulkine, header-only эталон построения DAG в репозитории meshoptimizer. Cooker движка прямо ссылается на него (`src/tools/vmeshCooker/vmeshCooker.cpp:L700-L702`).

Как выбирать. Discrete LOD всё ещё дешевле и проще для мелких пропов и skinned-мешей: их VG-путь движка и не поддерживает. Кластерный DAG оправдан для статики с огромным числом треугольников. В учебных целях плоский путь движка удобен: его корректность проверяется одной строкой предиката, а не корректностью обхода.

## 8. Упражнения

1. **Дистанция переключения (на бумаге).** Из \(p = \tau\) выведите расстояние до центра сферы, на котором группа с ошибкой \(e\) и радиусом \(r\) сменяется своими детьми: \(D^* = rs + esK/\tau\). Посчитайте \(D^*\) для \(e = 1\) мм и 1 см, \(r = 0.5\) м, \(s = 1\), \(H = 1080\), \(\varphi = 60^\circ\), \(\tau = 1\). Повторите для 4K (\(H = 2160\)). Подсказка: \(K \approx 935\), и \(D^*\) растёт линейно по \(H\) и обратно пропорционально \(\tau\). Проверьте результат численно на CPU-функции `ProjectedErrorPixels` (`src/engine/virtualGeometryModule/runtime/virtualGeometrySelection.cpp:L73-L85`); готового теста в `testModule/` для этого сейчас нет.
2. **Контрпример без вложенности сфер.** Постройте вручную две группы: \(A\) с \(e_A = 1\), \(S_A = (\mathbf 0, 1)\) и потребителя \(B\) с \(e_B = 1.2\), \(S_B = ((10,0,0), 1)\). Здесь (I1) выполнен, а (I2) нарушен. Найдите позицию камеры и \(\tau\), при которых \(p_B < p_A\), и перечислите, какие кластеры попадут в разрез: должно получиться двойное покрытие. Затем в своём временном тесте подайте такой синтетический DAG в `ComputeSlotCutBounds` и убедитесь, что он помечен `Proven = false` (`src/engine/virtualGeometryModule/runtime/virtualGeometrySelection.cpp:L177-L180`).
3. **Порог и FreezeLod.** В тестовой сцене с `.vmesh` измените `ErrorThreshold` (0, 0.5, 1, 4) и снимите статистику `LodTriangles` из `VirtualGeometryGpuSelection`. Оцените показатель \(k\) в \(N_{tri} \propto \tau^{-k}\) и сравните с двумя моделями. Для гладкой поверхности ошибка хорды пропорциональна \(h^2\), где \(h\) — длина ребра, а \(N_{tri} \propto h^{-2}\); отсюда \(k \approx 1\). Для поверхности с шумовым рельефом ошибка пропорциональна \(h\), и \(k \approx 2\). Затем включите `FreezeLod`, отлетите камерой и опишите, почему culling продолжает работать, а разрез — нет (§5.6).
4. *(Дополнительно)* Сравните \(p\) для кластера в центре и у края экрана при \(\varphi = 90^\circ\). Предложите, как сохранить независимость от поворота, но учесть угол, и объясните, почему это может нарушить побитовое совпадение CPU/GPU.
