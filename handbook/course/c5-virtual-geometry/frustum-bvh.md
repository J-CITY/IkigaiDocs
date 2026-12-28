---
title: "C5.1 Frustum culling и BVH"
description: "Вывод плоскостей пирамиды видимости по Gribb-Hartmann, тесты сферы и AABB, построение и обход BVH с медианным делением, цена обновления дерева и параллельная оценка видимости на CPU"
verified_at: c5ac025c
---

# C5.1 Frustum culling и BVH

Это первый урок модуля C5. Он разбирает самую раннюю ступень отсечения: какие объекты вообще стоит отдавать в draw-список. Следующий урок ([C5.2](gpu-culling-indirect.md)) переносит ту же идею на GPU, а третий ([C5.3](hzb-occlusion.md)) добавляет отсечение по глубине. Справочные описания подсистем: [Культинг и GpuScene](../../engine/rendering/culling.md) и [Пространственные индексы и BVH](../../engine/foundation/spatial.md).

Предпосылки: C0.2 ([проекции и clip space](../c0-math/projections.md)) и базовое знакомство с деревьями.

## 1. Задача

Сцена содержит \(N\) объектов, камера видит из них малую часть. Каждый отправленный, но невидимый draw стоит дорого: CPU-время на подготовку команд, работа вершинного шейдера до клиппинга, место в очередях драйвера. Отсечение по пирамиде видимости (frustum culling) решает простую задачу: выбросить объекты, которые заведомо не пересекают видимый объём, **не пропустив ни одного видимого**.

Требование к алгоритму асимметрично. Ложное «виден» (false positive) стоит лишнего draw. Ложное «не виден» (false negative) оставляет дыру в кадре. Поэтому все тесты ниже **консервативны**: им разрешено ошибаться только в сторону видимости.

В IkigaiEngine два независимых пути отсечения: CPU-путь в `SceneRenderData` (этот урок) и GPU-путь в `GpuScene` и виртуальной геометрии (уроки C5.2 и C5.3). У CPU-пути три режима: линейный перебор, BVH и «без отсечения». Все три флага камеры по умолчанию выключены, поэтому без явной настройки не отсекается ничего (`src/engine/renderModule/camera.h:L58-L60`, выбор режима `src/engine/renderModule/sceneRenderData.cpp:L986-L1003`).

## 2. Базовые понятия

- **Пирамида видимости (frustum)** — усечённая пирамида камеры. В clip space это куб, в мировом пространстве его образ задаётся шестью плоскостями.
- **Плоскость** \(\pi=(A,B,C,D)\). Значение \(\pi\cdot(\mathbf x,1)=\mathbf n\cdot\mathbf x+D\), где \(\mathbf n=(A,B,C)\), положительно по одну сторону плоскости. Мы выбираем знак так, чтобы положительной была сторона «внутри» пирамиды.
- **Ограничивающий объём (bounding volume).** Простая фигура, содержащая объект: сфера (центр и радиус, 16 байт), AABB (минимум и максимум), OBB. Чем проще фигура, тем дешевле тест, чем плотнее прилегает, тем меньше ложных срабатываний.
- **Классификация.** Для объёма и выпуклой области возможны три ответа: `Outside` (целиком снаружи), `Inside` (целиком внутри), `Intersect` (граница области пересекает объём). В движке это `COLLISION::TYPE::{OUTSIDE, INSIDE, INTERSECTION}` и `UTILS::SPATIAL::Intersection::{Outside, Intersect, Inside}`.
- **BVH (bounding volume hierarchy).** Дерево, у которого листья хранят объекты, а у каждого внутреннего узла есть объём, содержащий объёмы обоих потомков. Если узел снаружи пирамиды, то и всё поддерево снаружи: одним тестом отбрасываются сотни объектов.
- **Инвариант вложенности.** Объём родителя содержит объёмы детей. Он нужен и для отбрасывания (`Outside` распространяется вниз), и для принятия (`Inside` распространяется вниз).

## 3. Математика

### 3.1 Вывод плоскостей: метод Gribb-Hartmann

Пусть \(M=P\,V\) — матрица «мир → clip» (\(V\) — вид, \(P\) — проекция), \(\mathbf x=(x,y,z,1)^\top\) — мировая точка, \(\mathbf c=M\mathbf x=(c_x,c_y,c_z,c_w)^\top\) — её clip-координаты. Обозначим строки матрицы \(M\) как \(\mathbf m_0,\dots,\mathbf m_3\), тогда \(c_i=\mathbf m_i\cdot\mathbf x\).

В OpenGL-конвенции точка видима, если \(-c_w\le c_x\le c_w\), \(-c_w\le c_y\le c_w\), \(-c_w\le c_z\le c_w\). Это шесть неравенств, **линейных** по \(\mathbf x\), потому что \(c_i\) линейны. Выпишем каждое:

\[
\begin{aligned}
\text{left:}\;& c_w+c_x\ge 0 \iff (\mathbf m_3+\mathbf m_0)\cdot\mathbf x\ge0, &
\text{right:}\;& c_w-c_x\ge 0 \iff (\mathbf m_3-\mathbf m_0)\cdot\mathbf x\ge0,\\
\text{bottom:}\;& c_w+c_y\ge 0 \iff (\mathbf m_3+\mathbf m_1)\cdot\mathbf x\ge0, &
\text{top:}\;& c_w-c_y\ge 0 \iff (\mathbf m_3-\mathbf m_1)\cdot\mathbf x\ge0,\\
\text{near:}\;& c_w+c_z\ge 0 \iff (\mathbf m_3+\mathbf m_2)\cdot\mathbf x\ge0, &
\text{far:}\;& c_w-c_z\ge 0 \iff (\mathbf m_3-\mathbf m_2)\cdot\mathbf x\ge0.
\end{aligned}
\]

Каждая строка в скобках — четвёрка \((A,B,C,D)\) плоскости, и сторона «внутри» отвечает значению \(\ge0\). Деление на \(c_w\) не понадобилось: все шесть неравенств вместе дают \(c_w\ge|c_x|\ge0\), поэтому точки позади камеры (\(c_w<0\)) никогда не попадают в пересечение и «призрачной» зеркальной пирамиды нет.

**Нормализация.** Подставляя точку в \(\pi\), мы получаем \(\mathbf n\cdot\mathbf x+D\). Это расстояние со знаком, умноженное на \(\lVert\mathbf n\rVert\). Чтобы значение стало расстоянием в мировых единицах, делим всю четвёрку на \(\lVert\mathbf n\rVert\). Тогда тест сферы сводится к сравнению расстояния с радиусом.

**Диапазон глубины D3D/Vulkan/Metal.** Там \(0\le c_z\le c_w\), поэтому near-плоскость — это просто \(\mathbf m_2\), а far — \(\mathbf m_3-\mathbf m_2\).

!!! info "Вывод"
    Движок применяет коррекцию глубины для Vulkan/DX12/Metal как \(c_z'=\tfrac12c_z+\tfrac12c_w\) (`src/engine/renderModule/gameRenderer.cpp:L641-L649`). Тогда \(\mathbf m_2'=\tfrac12(\mathbf m_2+\mathbf m_3)\) и \(\mathbf m_3-\mathbf m_2'=\tfrac12(\mathbf m_3-\mathbf m_2)\): плоскости «D3D-формы» отличаются от GL-плоскостей только множителем \(\tfrac12\), который нормализация убирает. Значит, то, что frustum камеры строится по GL-матрице до коррекции, не ошибка: набор плоскостей тот же.

!!! abstract "Теория"
    Оригинальный метод: G. Gribb, K. Hartmann, «Fast Extraction of Viewing Frustum Planes from the World-View-Projection Matrix», 2001 (технический отчёт-статья в свободном доступе). Тот же приём для произвольной проективной матрицы даёт плоскости в пространстве, из которого матрица переводит: матрица «модель → clip» даёт плоскости в пространстве модели.

### 3.2 Тест сферы

Сфера с центром \(\mathbf c\) и радиусом \(r\), плоскость с единичной нормалью и расстоянием со знаком \(d=\mathbf n\cdot\mathbf c+D\). Ближайшая к плоскости точка сферы находится на расстоянии \(d-r\) (со знаком). Сфера целиком в отрицательном полупространстве тогда и только тогда, когда \(d+r\le 0\), то есть \(d\le -r\). Отсюда тест:

\[
\text{outside}\iff\exists\, i:\; d_i\le -r,\qquad
\text{inside}\iff\forall\, i:\; d_i\ge r,\qquad
\text{иначе intersect.}
\]

Условие «outside» достаточно, но **не необходимо** для отсутствия пересечения с пирамидой: пирамида — пересечение полупространств, и сфера может не лежать целиком ни в одном из «внешних» полупространств, не касаясь самой пирамиды. Оценим этот эффект около ребра, где сходятся две плоскости с прямым двугранным углом (для реальной пирамиды двугранный угол другой, поэтому число даёт лишь порядок величины). В плоскости, перпендикулярной ребру, пирамида — четверть-плоскость \(\{u\ge0,v\ge0\}\), а \(u,v\) — расстояния до двух плоскостей. Центр сферы в «углублении» \(u,v\in(-r,0)\) не вызывает отсечения ни одной плоскостью, но сфера касается пирамиды только при \(u^2+v^2<r^2\). Доля «углубления» с ложным срабатыванием:

\[
1-\frac{\pi r^2/4}{r^2}=1-\frac{\pi}{4}\approx 21\%.
\]

Это цена простоты: ложных срабатываний немного, они сосредоточены у рёбер, и ради их устранения никто не проверяет 12 рёбер пирамиды.

### 3.3 Тест AABB

AABB с центром \(\mathbf c\) и полуразмерами \(\mathbf e=(e_x,e_y,e_z)\). Максимум линейной функции \(\mathbf n\cdot\mathbf x+D\) по ящику достигается в «положительной вершине» \(\mathbf p\) (знак каждой компоненты берётся по знаку \(n_i\)):

\[
\max_{\mathbf x\in\text{box}}(\mathbf n\cdot\mathbf x+D)=\mathbf n\cdot\mathbf c+D+\sum_i e_i\lvert n_i\rvert=d+r_{\text{eff}},\qquad r_{\text{eff}}=\sum_i e_i\lvert n_i\rvert .
\]

Ящик целиком снаружи плоскости, если этот максимум отрицателен: \(d<-r_{\text{eff}}\). Сфера — частный случай с \(r_{\text{eff}}=r\), поскольку \(\lVert\mathbf n\rVert=1\). Для 8 вершин вместо одного скалярного произведения \(\mathbf n\cdot\mathbf p\) получается восемь.

Сравним объёмы: для куба с полуребром \(e\) описанная сфера имеет радиус \(\sqrt3\,e\), объём \(\tfrac43\pi(\sqrt3e)^3=4\sqrt3\pi\,e^3\approx21.8\,e^3\), а сам куб — \(8e^3\). Сфера в \(\approx2.7\) раза «больше» куба того же охвата. Платим этим за цену теста: 1 скалярное произведение и сравнение против \(\sum e_i\lvert n_i\rvert\).

### 3.4 Сфера в мировом пространстве

Объект имеет сферу \((\mathbf c_0,r_0)\) в пространстве модели и мировую матрицу \(W\) с верхним блоком \(A=W_{3\times3}\). Образ сферы — эллипсоид с центром \(W\mathbf c_0\). Консервативная мировая сфера: центр \(W\mathbf c_0\), радиус \(r_0\,\sigma_{\max}(A)\), где \(\sigma_{\max}\) — максимальное сингулярное число (наибольшее растяжение). Его не нужно считать точно: \(\sigma_{\max}^2=\lambda_{\max}(G)\) для матрицы Грама \(G=A^\top A\) (её элементы — скалярные произведения столбцов), а спектральный радиус не превосходит любой операторной нормы, в частности максимальной суммы модулей по строке:

\[
\sigma_{\max}^2=\lambda_{\max}(G)\le\max_i\sum_j\lvert G_{ij}\rvert .
\]

Для вращения с масштабом по осям это равенство, при сдвиге (shear) оценка остаётся верхней. В шейдере GpuScene так и считается (см. §5.4).

### 3.5 Стоимость BVH и SAH

**Построение медианным делением.** Массив из \(n\) элементов делится по медиане координаты центров вдоль выбранной оси, рекурсивно. `nth_element` ставит медиану на место за среднее \(\Theta(m)\) для \(m\) элементов, поэтому

\[
T(n)=2\,T(n/2)+\Theta(n)\;\Rightarrow\;T(n)=\Theta(n\log n).
\]

Дерево строго сбалансировано: глубина \(\lceil\log_2n\rceil\), узлов \(2n-1\) при одном объекте в листе, независимо от распределения данных.

**Обход.** Пусть \(K\) — число найденных листьев, \(B\) — число внутренних узлов, классифицированных как `Intersect`. Предикат вызывается не более \(2B+1\) раз (корень и дети каждого узла-пересечения), а узлы `Inside`-поддеревьев посещаются без предиката, их не больше \(2K\). Итого \(O(B+K)\). Для равномерно распределённых объектов граница пирамиды рассекает порядка \(n^{2/3}\) узлов (эвристическая оценка: поверхность в трёхмерной сетке из \(n\) ячеек задевает \(O(n^{2/3})\) ячеек), поэтому типичная цена \(O(n^{2/3}+K)\), а худшая — \(O(n)\), если все объёмы пересекают границу.

**SAH.** Медианное деление не смотрит на геометрию узлов, только на число элементов. Модель стоимости Surface Area Heuristic оценивает разбиение узла \(P\) на \(L\) и \(R\):

\[
C(P)=C_t+C_i\Big(\frac{A_L}{A_P}N_L+\frac{A_R}{A_P}N_R\Big),
\]

где \(C_t\) — цена шага обхода, \(C_i\) — цена проверки одного объекта, \(N\) — число объектов, \(A\) — площадь поверхности объёма. Дробь \(A_{ch}/A_P\) — это вероятность того, что случайный луч, пересёкший выпуклый родительский объём, пересечёт и дочерний (формула Крофтона). Для запросов-пирамид это эвристика, а не точная вероятность.

Игрушечный пример в одном измерении (длина играет роль площади). Объекты: 6 штук в отрезке \([0,1]\) и 2 штуки около \(x=100\) и \(x=101\). Медианное деление 4/4 даёт левый узел длиной \(\approx1\) и правый длиной \(\approx101\) с четырьмя объектами. Вклад детей: \(4\cdot\tfrac{1}{101}+4\cdot\tfrac{101}{101}\approx4.04\,C_i\). SAH-разбиение 6/2 даёт \(6\cdot\tfrac1{101}+2\cdot\tfrac{1}{101}\approx0.08\,C_i\). Медиана «склеила» два далёких объекта с кластером и получила огромный узел, который почти любой запрос зацепит.

## 4. Алгоритм по шагам

**Плоскости и тест** (на кадр, на камеру):

```text
make(M):                       # M = P*V, строки m0..m3
  planes = [m3-m0, m3+m0, m3+m1, m3-m1, m3-m2, m3+m2]   # right left bottom top back front
  for pl in planes: pl /= |pl.xyz|
classify(sphere):
  for pl in planes:
    d = dot(pl.xyz, c) + pl.w
    if d < -r: return OUTSIDE
    if |d| < r: touched = true            # правильная версия: не возвращаться сразу
  return touched ? INTERSECT : INSIDE
```

**Построение BVH** (медианное деление):

```text
build(order, first, last, depth):
  if last-first == 1: return leaf(order[first])
  mid = first + (last-first)/2
  nth_element(order[first:last], mid, key = center[depth % 3])
  L = build(first, mid, depth+1); R = build(mid, last, depth+1)
  return node(volume = merge(L.volume, R.volume), L, R)
```

**Обход с распространением Inside:**

```text
stack = [(root, inside=false)]
while stack:
  (n, inside) = pop
  cls = inside ? INSIDE : classify(n.volume)
  if cls == OUTSIDE: continue
  if n.leaf: emit(n.object)
  else: push (n.right, cls==INSIDE), (n.left, cls==INSIDE)
```

```mermaid
flowchart TD
    A["Событие: Transform или ModelRenderer изменён"] --> B["pendingUpdates[object]"]
    B --> C["refreshPending() перед запросом"]
    C --> D["remove: O(m·n)"]
    D --> E["upsert: m записей × O(n)"]
    E --> F["mDirty = true"]
    F --> G["query: prepare() → полная пересборка O(n log n)"]
    G --> H["обход с Inside-распространением"]
    H --> I["toDraw → drawable-ы"]
```

## 5. Как это сделано в IkigaiEngine

### 5.1 Извлечение плоскостей

`src/engine/renderModule/frustum.cpp:L21-L30` (остальные четыре плоскости устроены так же, `src/engine/renderModule/frustum.cpp:L32-L65`):

```cpp
void Frustum::make(const MATH::Matrix4f& viewProjection) {
	auto columnMajorViewProjection = MATH::Matrix4f::Transpose(viewProjection);
	const auto clip = columnMajorViewProjection.getData();

	data[RIGHT][A] = clip[3] - clip[0];
	data[RIGHT][B] = clip[7] - clip[4];
	data[RIGHT][C] = clip[11] - clip[8];
	data[RIGHT][D] = clip[15] - clip[12];

	normalizePlane(data, RIGHT);
```

Сверим индексы с выводом §3.1. Матрицы движка хранятся построчно (`data[4*r+c]` — элемент \((r,c)\)), вектор умножается справа: `Matrix4f * Vector3f` берёт `data[0..3]` как первую строку с переносом в `data[3]` (`src/engine/mathModule/math.h:L1805-L1809`). После `Transpose` (`src/engine/mathModule/math.h:L2137-L2146`) элемент `clip[4*i+j]` равен \(M_{ji}\). Значит, `clip[3]-clip[0]` — это \(M_{30}-M_{00}\), `clip[7]-clip[4]` — \(M_{31}-M_{01}\), и так далее: четвёрка \((A,B,C,D)\) равна \(\mathbf m_3-\mathbf m_0\), то есть правая плоскость из §3.1. Порядок в перечислении `RIGHT, LEFT, BOTTOM, TOP, BACK, FRONT` (`src/engine/renderModule/frustum.cpp:L9`) определяет порядок проверок. Камера вызывает `make` с `p_projection * p_view` (`src/engine/renderModule/camera.cpp:L37-L39`), то есть до коррекции глубины и TAA-джиттера (см. §3.1, вывод о \(\tfrac12\); джиттер строится позже, `src/engine/renderModule/gameRenderer.cpp:L701-L722`).

!!! info "Вывод"
    Нормализация делит на длину нормали без проверки нуля (`src/engine/renderModule/frustum.cpp:L13-L19`). Для вырожденной матрицы получатся NaN. Оба теста сферы сравнивают расстояние через `<`, `<=`, `fabs(...) <`, и сравнения с NaN ложны, поэтому NaN-плоскость ничего не отсекает: отказ происходит в сторону видимости, то есть консервативно.

### 5.2 Тесты сферы и подозрение про ранний возврат

Булев тест (`src/engine/mathModule/geometry/frustumPlanes.cpp:L4-L11`):

```cpp
bool SphereIntersectsFrustum(const FrustumPlanes& planes, float x, float y, float z, float radius) {
	for (const auto& [a, b, c, d] : planes) {
		if (a * x + b * y + c * z + d <= -radius) {
			return false;
		}
	}
	return true;
}
```

Он ровно повторяет \(d_i\le-r\) из §3.2. Его использует линейный путь (`Frustum::sphereInFrustum`, `src/engine/renderModule/frustum.cpp:L77-L79`) и GPU-путь по смыслу идентичен (`assets_packs/gpu_cull/shaders/render/ordinary/cullShared.glsl:L71-L81`).

Трёхзначная классификация нужна только BVH (`src/engine/renderModule/frustum.cpp:L157-L169`):

```cpp
		// if this distance is < -sphere.radius, we are outside
		if (fDistance < -scaledRadius) {
			return COLLISION::TYPE::OUTSIDE;
		}

		// else if the distance is between +- radius, then we intersect
		if ((float)fabs(fDistance) < scaledRadius) {
			return COLLISION::TYPE::INTERSECTION;
		}
	}

	// otherwise we are fully in view
	return COLLISION::TYPE::INSIDE;
```

!!! bug "Подозрение"
    Ветка `INTERSECTION` делает `return` внутри цикла по плоскостям, не дойдя до оставшихся. Порядок проверок: `RIGHT, LEFT, BOTTOM, TOP, BACK, FRONT`. Сфера, которая пересекает раннюю плоскость, но целиком лежит снаружи более поздней, получит `INTERSECTION` вместо `OUTSIDE`. Корректный вариант запоминает флаг пересечения и продолжает цикл (псевдокод в §4). Последствия двух уровней. Для внутреннего узла BVH поддерево не отбрасывается и обходится глубже (потеря эффективности). Для **листа** `INTERSECTION` означает «принять»: `Bvh::query` вызывает `visitor` для листа с любым ответом, кроме `Outside` (`src/engine/utilsModule/spatial/bvh.h:L93-L97`), а `findAndSortFrustumCulledBVHDrawables` не делает повторного теста перед созданием drawable (`src/engine/renderModule/sceneRenderData.cpp:L581-L660`). То есть невидимый объект получит лишний draw, который отсечёт уже клиппинг GPU. Результат консервативен, корректность не нарушена. Это наблюдение по коду и модели, а не замер на сцене движка.

Чтобы оценить масштаб, я написал отдельную модель вне движка (Python, не часть репозитория): камера 60° по вертикали, 16:9, near 0.1, far 200; 2 млн сфер с радиусом 0.5-5 и равномерно случайными центрами в коробке вокруг пирамиды; обе версии теста сравнивались на одних данных. Результат: версия с ранним возвратом вернула `INTERSECTION` 156 тыс. раз, из них 34.6 тыс. (22%) для сфер, которые целиком снаружи хотя бы одной плоскости (то есть должны были получить `OUTSIDE`); корректная версия таких ошибок не даёт, другие расхождения отсутствуют. Число зависит от моего распределения и для сцен движка не измерено; упражнение 2 предлагает повторить опыт на реальных данных.

### 5.3 Сфера объекта в мировом пространстве

Функция `getGlobalBoundingSphere` (`src/engine/renderModule/sceneRenderData.cpp:L44-L56`) строит мировую сферу так (`src/engine/renderModule/sceneRenderData.cpp:L49-L53`):

```cpp
	float maxScale = std::max(std::max(std::max(scale.x, scale.y), scale.z), 0.0f);
	float scaledRadius = boundingSphere.radius * maxScale;
	auto sphereOffset = MATH::QuaternionF::RotatePoint(boundingSphere.position, rotation) * maxScale;

	MATH::Vector3f worldCenter = position + sphereOffset;
```

Тот же шаблон повторён в `src/engine/renderModule/frustum.cpp:L112-L121`.

!!! bug "Подозрение"
    Радиус масштабируется максимумом компонент, что консервативно только для положительного масштаба: `std::max(..., 0.0f)` обнуляет масштаб, у которого все компоненты отрицательны (зеркальный объект), а у смешанных знаков игнорирует большую по модулю отрицательную компоненту. Кроме того, центр смещается как \(R(\mathbf c_0)\cdot s_{\max}\), а не как \(R(S\,\mathbf c_0)\). При неравномерном масштабе эти векторы различаются. Пример: масштаб \((1,1,5)\), центр модельной сферы \((10,0,0)\), радиус 1. Истинный центр образа \((10,0,0)\), движок строит сферу в \((50,0,0)\) с радиусом 5: настоящий объект на \(x\in[9,11]\) в неё не попадает. Всё это выводится чтением кода; воспроизводящего теста нет. Сравните с GPU-версией: `worldBounds` переносит центр полной матрицей и оценивает радиус через матрицу Грама (§3.4).

### 5.4 GPU-вариант той же сферы

`assets_packs/gpu_cull/shaders/render/ordinary/cullShared.glsl:L83-L95`:

```glsl
vec4 worldBounds(InstanceCandidate instance) {
    const mat4 world = instance.Transform.Current;
    const vec3 x = world[0].xyz;
    const vec3 y = world[1].xyz;
    const vec3 z = world[2].xyz;
    // The maximum absolute row sum of the Gram matrix bounds the squared
    // largest scale, including transforms with shear.
    const vec3 crossTerms = abs(vec3(dot(x, y), dot(y, z), dot(x, z)));
    const vec3 bounds = vec3(dot(x, x), dot(y, y), dot(z, z)) + crossTerms.xyz + crossTerms.zxy;
    const float radius = instance.LocalBounds.w * sqrt(max(max(bounds.x, bounds.y), bounds.z)) * 1.000001;
    const vec3 center = (world * vec4(instance.LocalBounds.xyz, 1.0)).xyz;
    return vec4(center, radius);
}
```

Это в точности оценка \(\max_i\sum_j\lvert G_{ij}\rvert\) из §3.4: `bounds.x` равно \(G_{00}+|G_{01}|+|G_{02}|\), и так по строкам. Множитель `1.000001` — запас на округление. Хост транспонирует матрицу при упаковке (`Matrix4f::Transpose(transform.World)`, `src/engine/renderModule/gpuScene.cpp:L463`), поэтому `world[0]` в GLSL — образ оси \(x\).

### 5.5 Ящики, куб и параллельный линейный путь

AABB-теста пирамиды в движке нет. Есть `cubeInFrustum` (`src/engine/renderModule/frustum.cpp:L81-L110`): для каждой плоскости перебираются 8 вершин куба, плоскость пропускает, если хотя бы одна вершина впереди. Это тест положительной вершины из §3.3, но реализованный 8 скалярными произведениями вместо одного.

Линейный путь отдаёт работу пулу задач. Каждая запись `FrustumModelQuery` содержит сферу, позу и интервал мешей (`src/engine/renderModule/spatial/frustumVisibility.h:L17-L24`). `evaluateFrustumVisibility` делит модели на не более чем 8 чанков (`src/engine/renderModule/spatial/frustumVisibility.cpp:L59-L80`, начало кода ниже, `src/engine/renderModule/spatial/frustumVisibility.cpp:L59-L62`):

```cpp
	const auto laneCount = std::min({ models.size(), tasks->getThreadCounts() + 1, std::size_t { 8 } });
	const auto chunkSize = 1 + (models.size() - 1) / laneCount;
	auto batch = tasks->createJobBatch();
	const TASK::JobDescriptor job { &cullRange, &work, "Scene Frustum Cull Range", TASK::JobAffinity::AnyCpu };
```

Каждый чанк пишет в свои байты масок `visibleModels`/`visibleMeshes` (по одному байту на запись), поэтому синхронизации между чанками нет: единственное пересечение — граничные байты соседних чанков. Если пул не готов или не завершил батч, тот же `cullRange` выполняется в вызывающем потоке (`:L54-L57`, `:L78-L80`). Режим `Automatic` включает параллельность только от 1024 рендереров и, для проверки мешей, от 16384 проверок (`src/engine/renderModule/sceneRenderData.cpp:L733-L735`); комментарий ссылается на бенчмарк «full Scene», который в репозитории не найден (поиск `frustum`/`bvh` в `testModule/benchmarks` и `utils/tests` пуст).

**SIMD в этом пути нет.** Поиск по `src/engine` находит интринсики только в `mathModule/math.h` (SSE/NEON в `Vector4::operator+`, `src/engine/mathModule/math.h:L1178-L1195`) и в одном заголовке DX12-бэкенда (подключение DirectXMath, `src/engine/renderModule/backends/dx12/d3dUtil.h:L6`); код отсечения использует скалярные `Vector3f::dot`. Параллелизм здесь только по потокам, внутри потока тест идёт сфера за сферой.

!!! abstract "Теория"
    Для тысяч статичных и динамичных сфер часто выигрывает не дерево, а плоский массив в layout SoA (`cx[], cy[], cz[], r[]`), который тестируется вектором из 4 или 8 сфер за раз, плюс разбиение по потокам. Классический разбор на практике: D. Collin, «Culling the Battlefield: Data Oriented Design in Practice», GDC 2011 (DICE). Набросок идеи (не код движка): для четвёрки сфер `d = cx*A + cy*B + cz*C + D`, `outside |= (d < -r)` для каждой из шести плоскостей, затем `movemask`. Ускорение от SIMD ограничено шириной вектора и пропускной способностью памяти.

### 5.6 BVH сцены: построение и обход

`Bvh<Volume, Payload, Traits>` лежит в `src/engine/utilsModule/spatial/bvh.h:L10-L104`. Построение (`src/engine/utilsModule/spatial/bvh.h:L30-L37`):

```cpp
		auto middle = first + (last - first) / 2;
		std::nth_element(order.begin() + first, order.begin() + middle, order.begin() + last, [&](auto a, auto b) {
			auto ca = Traits::center(mEntries[a].volume, depth % Traits::dimensions);
			auto cb = Traits::center(mEntries[b].volume, depth % Traits::dimensions);
			return ca == cb ? a < b : ca < cb;
		});
		auto left = build(order, first, middle, depth + 1), right = build(order, middle, last, depth + 1);
		mNodes[index] = { Traits::merge(mNodes[left].volume, mNodes[right].volume), left, right, 0, false };
```

Обход (`src/engine/utilsModule/spatial/bvh.h:L88-L102`) идёт со стеком из пар `(узел, inside)`, как в §4, и сохраняет флаг `Inside` для детей. Для рендера объём — `BoundingSphere`, слияние — `createFromTwo`, а предикат переводит `COLLISION::TYPE` в `Intersection` (`src/engine/renderModule/spatial/frustumBvh.h:L6-L37`).

Отличия от учебной версии.

1. **Ось циклически** `depth % 3`, а не по самой длинной стороне. Если облако объектов вытянуто вдоль \(x\), то на втором уровне деление по \(y\) разрезает его бесполезно.
2. **Один объект в листе.** Дерево получается из \(2n-1\) узлов, глубокое, и для каждого листа тратится и тест, и переход. В виртуальной геометрии движок использует лист до 8 кластеров и деление по самой длинной оси (`src/engine/virtualGeometryModule/runtime/virtualGeometryHierarchy.cpp:L98-L121`): та же идея, но с иными компромиссами.
3. **Медиана вместо SAH** (§3.5): дерево всегда сбалансировано, но объёмы могут сильно перекрываться.
4. **Один лист на каждый меш.** `SpatialIndex::refresh` вставляет по записи на каждый меш модели с одним и тем же объёмом модели (`src/engine/renderModule/sceneRenderData.cpp:L119-L122`): модель из \(m\) мешей даёт \(m\) идентичных листьев.
5. **Слияние сфер.** `createFromTwo` строит минимальную сферу, содержащую две. Проверим вложенность: при \(d=\lVert\mathbf c_2-\mathbf c_1\rVert\) и \(r=\tfrac12(d+r_1+r_2)\) центр лежит на расстоянии \(r-r_1\) от \(\mathbf c_1\), поэтому \((r-r_1)+r_1=r\), а расстояние до \(\mathbf c_2\) равно \(d-(r-r_1)\), и \(d-r+r_1+r_2=r\) (`src/engine/renderModule/objects/boundingSphere.cpp:L24-L49`). Обе дочерние сферы касаются родительской изнутри, инвариант вложенности выполнен точно в арифметике вещественных чисел. В `float` касание может нарушиться на ulp; в отличие от cooker'а виртуальной геометрии, дерево сцены не округляет радиус вверх. Практическое значение мало: ошибка на ~1e-7 относительной длины, много меньше пикселя.
6. **Распространение Inside — всё или ничего.** Дети наследуют единственный бит. Вариант Assarsson-Möller хранит шесть бит, по одному на плоскость, и пропускает у потомков те плоскости, для которых родитель уже целиком внутри (см. §7).

!!! warning "Не подтверждено"
    Реальный выигрыш BVH-режима против линейного на сценах движка не измерялся. Страница [Пространственные индексы](../../engine/foundation/spatial.md) тоже фиксирует это как открытый вопрос.

### 5.7 Обновление дерева

Дерево принадлежит `SceneRenderData::SpatialIndex` (`src/engine/renderModule/sceneRenderData.cpp:L70-L151`). Оно подписано на события компонентов сцены. Для `ModelRenderer` и `TransformComponent` объект помещается в `pendingUpdates` (`src/engine/renderModule/sceneRenderData.cpp:L125-L141`), а `refreshPending()` перед запросом переставляет каждый объект (`src/engine/renderModule/sceneRenderData.cpp:L143-L151`, вызов `:L587-L590`). Сеттеры `TransformComponent` вызывают `componentChangedEvent` (`src/engine/coreModule/ecs/components/transform.cpp:L64-L100`), поэтому каждое перемещение объекта попадает в очередь.

Переставить объект значит `remove` (по таблице `objectToMeshes`, `:L83-L90`), затем `upsert` на каждый меш (`:L92-L123`). Оба вызова линейны:

- `Bvh::upsert` ищет существующую запись `for` по всему `mEntries` с сравнением `payload ==` (`src/engine/utilsModule/spatial/bvh.h:L61-L71`). Каждая запись — новый `shared_ptr`, совпадений не будет, поиск идёт до конца: \(O(n)\).
- `Bvh::remove` — `find_if` и `vector::erase`: \(O(n)\) (`:L72-L79`).
- Любая мутация ставит `mDirty`, следующий `query` пересобирает всё дерево за \(O(n\log n)\) (`:L40-L50`).

Для \(k\) движущихся объектов с \(m\) мешами каждый кадр стоит \(O(k\,m\,n)+O(n\log n)\). Прикинем порядок величины (оценка, не замер): при \(n=10^4\) и \(k=100\), \(m=1\) выходит \(\approx2\cdot10^6\) сравнений `shared_ptr` плюс \(\approx1.4\cdot10^5\) шагов построения. При \(n=10^5\) и \(k=10^3\) уже \(\approx2\cdot10^8\) сравнений. Поэтому BVH в нынешнем виде подходит для **почти статичной** сцены, а не для массового движения.

!!! bug "Подозрение"
    `Bvh::query` изменяет `mutable` поля (`prepare()` вызывается из `const`-метода), поэтому два параллельных запроса к одному дереву после мутации будут гонкой (`src/engine/utilsModule/spatial/bvh.h:L21-L22`, `:L80-L83`). Сейчас запрос идёт из одного потока, так что это скрытое ограничение, а не наблюдаемая ошибка. Кроме того, каждый `query` выделяет `std::vector` под стек (`:L88`).

## 6. Стоимость

| Операция | Оценка | Комментарий |
|---|---|---|
| Тест сферы против 6 плоскостей | не более 6 × (3 mul + 3 add + 1 compare) ≈ 42 операций | ранний выход при первой плоскости «снаружи» |
| Линейный путь, \(N\) моделей | \(\Theta(N)\) тестов | параллелится по чанкам, §5.5 |
| Построение BVH | \(\Theta(n\log n)\) | медиана, \(2n-1\) узлов, глубина \(\lceil\log_2n\rceil\) |
| Запрос BVH | \(O(B+K)\), худший случай \(O(n)\) | \(B\) — узлы на границе пирамиды |
| `upsert` / `remove` | \(\Theta(n)\) | линейный поиск; без индекса payload → позиция |
| Перемещение \(k\) объектов за кадр | \(O(k\,m\,n+n\log n)\) | полная пересборка при первом запросе |

Движок не имеет счётчиков стоимости этих путей (профайлерные скоупы `Evaluate Scene Frustum Visibility`, `Scene Frustum Cull Range`, `Extract Camera Drawables` есть, `src/engine/renderModule/spatial/frustumVisibility.cpp:L21`, `:L39`; `src/engine/renderModule/sceneRenderData.cpp:L988`), но сводных цифр в репозитории нет.

Память: запись BVH — `shared_ptr` (16 байт) плюс сфера (16 байт), узел — сфера, три индекса `size_t` и флаг, то есть порядка 48 байт (оценка по полям `Node`, `src/engine/utilsModule/spatial/bvh.h:L15-L19`). На \(2n-1\) узлов это около \(100\,n\) байт.

## 7. Альтернативы и современная практика

!!! abstract "Теория"
    - **SAH-строители.** J. D. MacDonald, K. S. Booth, «Heuristics for Ray Tracing Using Space Subdivision», Visual Computer 6(3), 1990, и T. L. Kay, J. T. Kajiya, «Ray Tracing Complex Scenes», SIGGRAPH 1986 (иерархии с «плитами»). Быстрый строитель: I. Wald, «On Fast Construction of SAH-based Bounding Volume Hierarchies», IEEE Symposium on Interactive Ray Tracing, 2007 (биннинг центров, \(O(n\log n)\) с малой константой). Обзор BVH: D. Meister et al., «A Survey on Bounding Volume Hierarchies for Ray Tracing», Eurographics STAR, 2021.
    - **LBVH.** T. Karras, «Maximizing Parallelism in the Construction of BVHs, Octrees, and k-d Trees», High Performance Graphics 2012: центры сортируются по кодам Мортона, иерархия строится параллельно по общим префиксам. Строится за считанные миллисекунды на GPU, но качество ниже SAH.
    - **Динамические деревья.** Вместо полной пересборки: вставка с локальными вращениями и «refit» (пересчёт объёмов вверх от изменённого листа). Динамическое AABB-дерево физики: E. Catto, «Dynamic Bounding Volume Hierarchies», GDC 2019. Эффективное обновление BVH для анимации: D. Kopta et al., «Fast, Effective BVH Updates for Animated Scenes», I3D 2012.
    - **Frustum-тест с маской плоскостей и когерентностью.** U. Assarsson, T. Möller, «Optimized View Frustum Culling Algorithms for Bounding Boxes», Journal of Graphics Tools 5(1), 2000: тест положительной/отрицательной вершины, маска плоскостей, для которых родитель уже «внутри», и временная когерентность («плоскость, отсёкшая объект в прошлом кадре, проверяется первой»).
    - **Плоские массивы, SIMD и потоки.** D. Collin, GDC 2011 (§5.5): для десятков тысяч сфер это часто быстрее иерархии, потому что нет ветвлений и обращений по указателям. Деревья выигрывают, когда большая часть мира заведомо вне пирамиды и мало движется.
    - **Тесты сферы и ящика, подробно.** C. Ericson, «Real-Time Collision Detection», Morgan Kaufmann, 2005: главы 4 (ограничивающие объёмы), 6 (BVH), 5 (тесты пересечений).

**Как выбирать.** Если число динамических объектов велико, а запрос — одна пирамида за кадр, то честный линейный перебор на SoA + SIMD + потоки обычно проще и предсказуемее дерева. Дерево оправдывается статичным миром, сложными запросами (тени, много камер, свет) и необходимостью быстро находить «всё в окрестности». Для обучения нынешняя реализация показательна: она прозрачна, детерминирована (сортировка по индексу при равных центрах) и точно показывает, где ломается цена обновления.

## 8. Упражнения

1. **Плоскости на бумаге.** Для симметричной проекции с \(\varphi=60^\circ\), \(a=16/9\), \(z_n=0.1\), \(z_f=200\) и единичного вида выпишите \(\mathbf m_0,\dots,\mathbf m_3\) матрицы `CreateFrustum` (`src/engine/mathModule/math.h:L2320-L2338`), получите шесть плоскостей по §3.1 и нормализуйте. Проверьте, что нормаль правой плоскости пропорциональна \((-\cos\alpha, 0, -\sin\alpha)\), где \(\alpha\) — полуугол обзора по горизонтали. Затем повторите с `clipCorrection` из `src/engine/renderModule/gameRenderer.cpp:L641-L649` и убедитесь, что после нормализации плоскости те же.
2. **Ложные INTERSECTION (эксперимент в `testModule/`).** В отдельном временном тесте скопируйте тело `boundingSphereInFrustumCollide` и его исправленный вариант, сгенерируйте случайные сферы вокруг пирамиды камеры сцены из `assets/` и посчитайте долю ложных `INTERSECTION`. Сравните с моей оценкой 22% из §5.2. Не правьте код движка; правку оформляйте как отдельное предложение.
3. **Сфера при неравномерном масштабе (на бумаге и в тесте).** Для масштаба \((1,1,5)\) и модельной сферы с центром \((10,0,0)\) и радиусом 1 вычислите истинный образ и сферу, которую строит `getGlobalBoundingSphere`. Покажите, что исходный объект вне построенной сферы, и найдите положение камеры, при котором объект исчезает. Предложите исправление, использующее оценку из §3.4.
4. **Цена обновления.** Предскажите по формуле из §5.7 время перестановки \(k=500\) объектов при \(n=2\cdot10^4\). Затем измерьте в тесте на шаблоне `FrustumBvh<int>`: сначала `upsert` \(n\) раз, затем \(k\) повторных `upsert` и один `query`. Постройте график времени от \(n\) и найдите точку, где линейный перебор `evaluateFrustumVisibility` становится дешевле «перестановка + запрос».

## См. также

- [Культинг и GpuScene (E5.7)](../../engine/rendering/culling.md): режимы камеры, GpuScene, HZB.
- [Пространственные индексы и BVH](../../engine/foundation/spatial.md): сетка, BVH, `FrustumBvh`.
- [Контейнеры и память](../../engine/foundation/containers-memory.md) и [математика движка](../../engine/foundation/math.md).
- C0.2 [Проекции и clip space](../c0-math/projections.md), C1.4 [Пул потоков и work stealing](../c1-architecture/work-stealing.md).
- Дальше в модуле: [C5.2 GPU culling и indirect draw](gpu-culling-indirect.md), [C5.3 HZB и двухфазный occlusion culling](hzb-occlusion.md), [C5.5 Экранная ошибка и монотонный разрез DAG](screen-space-error.md).
