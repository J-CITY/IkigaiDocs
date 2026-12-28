---
title: "C6.7 Разрушение"
description: "Нарезка выпуклого тела плоскостью, разложение невыпуклого на выпуклые ячейки рекурсивным разбиением плоскостями, крышки через earcut, CSG-вырез, деление массы и скорости, асинхронные задачи с бюджетами и опоры"
verified_at: c5ac025c
---

# C6.7 Разрушение

Предыдущие уроки модуля описывали твёрдые тела и частицы, которые живут в мире с самого начала. Здесь тело **меняет топологию**: один кусок превращается в несколько, и каждый должен стать полноценным твёрдым телом с корректной массой, инерцией, скоростью и коллайдером. Справочные страницы: [разрушение](../../engine/simulation/destruction.md) и [невыпуклое разрушение](../../engine/simulation/destruction-concave.md).

Предпосылки: C6.2 ([SAT-контакты](sat-contacts.md), выпуклые полиэдры), C1.3 ([планирование систем](../c1-architecture/system-scheduling.md)) для асинхронной части.

## 1. Задача

Физика контактов работает с **выпуклыми** формами: SAT и клиппинг предполагают, что полиэдр лежит по одну сторону от каждой своей грани. Поэтому разрушаемое тело движок режет так, чтобы каждый кусок оставался выпуклым или раскладывался на выпуклые ячейки. Две задачи:

1. **Геометрия.** Разрезать меш плоскостью, заделать сечение «крышкой» (cap) с внутренним материалом, не создав трещин и T-junction, и сохранить объём.
2. **Физика и конвейер.** Разделить массу, инерцию, скорость, силы и импульс удара между кусками; сделать это без рывка кадра (разрез - дорогая операция) и без гонок с миром.

Паттерн разрушения в IkigaiEngine **не заготавливается заранее** (нет предварительного Voronoi-дробления и графа связей). Разрез - это плоскость, которую задаёт запрос: удар (`ImpactDamage`), накопленный урон от `radialDamage` или вызов API. Кусок, получивший разрез, режется снова, глубина дерева разрезов ограничена `MaximumDepth` (по умолчанию 8) (`src/engine/destructionModule/destructibleInstance.cpp:L263`).

```mermaid
flowchart TD
    Q["запрос: точка, нормаль, импульс"] --> B["bind: выбрать кусок, перевести в local space"]
    B --> A{"admission"}
    A -->|Wait / ExceedsBudget| Q
    A -->|Ready| SN["snapshot: копия меша + revision"]
    SN --> J["фоновый job: prepareFracture"]
    J --> S1["Convex: sliceMesh"]
    J --> S2["Concave: sliceConcaveMesh / subtractConvexCutter"]
    S1 --> G["prepareGeometry: центр, объём, инерция, hull / compound"]
    S2 --> G
    G --> P["canPublish: строго по очереди"]
    P --> C["commit: проверка revision, createBodies, destroyBody"]
```

## 2. Базовые понятия

- **Плоскость** задаётся точкой \(\mathbf{p}_0\) и единичной нормалью \(\mathbf{n}\). Знаковое расстояние точки \(\mathbf{p}\): \(d = \mathbf{n}\cdot(\mathbf{p}-\mathbf{p}_0)\). «Отрицательная сторона» - \(d<0\), «положительная» - \(d>0\).
- **Выпуклый полиэдр** (`COLLISION::ConvexPolyhedron`): вершины, грани-плоскости, рёбра, объём, центр масс, тензор инерции на единицу массы. Лимиты фрактурных hull: 512 вершин, 64 плоскости, 256 рёбер (`src/engine/destructionModule/planeSlicer.cpp:L68-L70`).
- **Замкнутая поверхность** (`ClosedSurfaceMesh`): триангулированная оболочка без границы, у которой каждое ребро используется ровно двумя треугольниками в противоположных направлениях (`src/engine/collisionModule/closedSurfaceMesh.cpp:L157-L161`).
- **Крышка (cap).** Новые треугольники, закрывающие сечение. У них внутренний материал (индекс = число материалов, [destruction](../../engine/simulation/destruction.md)), нормаль направлена наружу куска.
- **Контур сечения** (section loop): замкнутая ломаная границы сечения. Внешний контур и дыры образуют вложенную структуру.
- **T-junction.** Вершина одного треугольника лежит на ребре соседнего, но не является его вершиной. Геометрически шов закрыт, топологически нет: ребро используется одним треугольником, и меш «открыт».
- **Compound-коллайдер.** Невыпуклый кусок представлен набором выпуклых детей (`CompoundCollider3D`), а масса и инерция берутся с **цельной** поверхности (`src/engine/destructionModule/fracturePreparation.cpp:L45-L54`).
- **`revision`.** Счётчик изменений экземпляра: снимок несёт номер ревизии, и результат, подготовленный по устаревшему снимку, отвергается как `Stale`.

## 3. Математика

### 3.1 Пересечение ребра с плоскостью

Ребро \((\mathbf{p}_i,\mathbf{p}_j)\) с расстояниями \(d_i, d_j\), \(d_id_j<0\). Точка \(\mathbf{p}(t) = \mathbf{p}_i + t(\mathbf{p}_j-\mathbf{p}_i)\) лежит на плоскости при \(d_i + t(d_j-d_i) = 0\), откуда

\[
t = \frac{d_i}{d_i-d_j}.
\]

В коде `from / (from - to)` (`src/engine/destructionModule/planeSlicer.cpp:L125`). Все остальные атрибуты вершины (UV, нормаль, касательные) интерполируются тем же \(t\), затем нормаль и касательная перенормируются и ортогонализуются (`interpolate`, `:L17-L29`).

### 3.2 Sutherland-Hodgman для одной плоскости

!!! abstract "Теория"
    I. Sutherland, G. Hodgman, «Reentrant Polygon Clipping», Communications of the ACM 17(1), 1974. Многоугольник обходится по рёбрам; каждое ребро \((s\to e)\) даёт на выходе: ничего, если \(s,e\) снаружи; \(e\) и пересечение, если \(s\) снаружи, \(e\) внутри; и так далее.

Для клиппинга против **одной** полуплоскости правило сводится к двум условиям на ребро: если начало внутри (\(d_s\ge0\)), добавить начало; если знаки концов строго различны, добавить точку пересечения. Треугольник даёт на выходе от 0 до 4 вершин, которые веером превращаются в 0-2 треугольника. Движок применяет правило дважды, для стороны \(-1\) и \(+1\), заменяя \(d\) на \(\pm d\) (`src/engine/destructionModule/planeSlicer.cpp:L115-L130`):

```cpp
				for (int side : { -1, 1 }) {
					std::vector<FractureVertex> polygon {};
					for (int edge = 0; edge < 3; ++edge) {
						int next = (edge + 1) % 3;
						float from = distances[edge] * side;
						float to = distances[next] * side;
						if (from >= 0) {
							polygon.push_back(source[edge]);
						}
						if ((from < 0 && to > 0) || (from > 0 && to < 0)) {
							auto intersection = interpolate(source[edge], source[next], from / (from - to));
							intersection.position -= normal * normal.dot(intersection.position - point);
							polygon.push_back(intersection);
							addSection(intersection.position);
						}
					}
```

**Snap.** Вершины с \(|d|\le\varepsilon\) проецируются на плоскость и получают \(d=0\) (`:L108-L114`); значит они остаются у обеих сторон и порождают одну и ту же точку сечения. Треугольник с вершинами \(d = (0,+,+)\) целиком уходит в положительную часть, а для отрицательной стороны даёт один вертекс и отбрасывается (цикл веера `corner + 1 < size` не выполняется). Это и есть защита от «тонких слоёв» и дублирования.

### 3.3 Крышка выпуклого сечения

Сечение выпуклого тела плоскостью - выпуклый многоугольник, потому что это пересечение выпуклых множеств. Точки сечения \(\mathbf{s}_k\) собираются с дедупликацией (`addSection`, расстояние меньше \(\varepsilon\)). Центр \(\mathbf{c}\) - среднее точек: он лежит внутри их выпуклой оболочки, а значит внутри многоугольника. Если упорядочить точки по углу \(\theta_k=\operatorname{atan2}\big((\mathbf{s}_k-\mathbf{c})\cdot\mathbf{t},\ (\mathbf{s}_k-\mathbf{c})\cdot\mathbf{a}\big)\) в плоском базисе \((\mathbf{a},\mathbf{t})\), получится обход по контуру. Крышка - веер \((\mathbf{c},\mathbf{s}_k,\mathbf{s}_{k+1})\).

Базис строится так: \(\mathbf{a} = \widehat{\mathbf{n}\times\mathbf{e}}\), где \(\mathbf{e}\) - ось \(x\) при \(|n_x|<0.8\), иначе \(y\) (избежать почти параллельных векторов), \(\mathbf{t} = \mathbf{n}\times\mathbf{a}\). Тогда \(\mathbf{a}\times\mathbf{t} = \mathbf{a}\times(\mathbf{n}\times\mathbf{a}) = \mathbf{n}\), то есть \((\mathbf{a},\mathbf{t},\mathbf{n})\) - правая тройка, и сортировка по возрастанию \(\theta\) даёт обход против часовой стрелки при взгляде из \(+\mathbf{n}\) (`:L144-L149`). Для отрицательной стороны нормаль крышки равна \(+\mathbf{n}\) (наружу), для положительной \(-\mathbf{n}\); для положительной стороны порядок вершин меняется местами (`:L151-L170`).

!!! info "Вывод"
    Веер от центроида корректен **только** для выпуклого сечения. Если сечение невыпукло (в куске с дырой или вогнутым контуром), веер даст перекрывающиеся или перевёрнутые треугольники. Поэтому для невыпуклых тел используется другой путь (раздел 3.7).

Стоимость сортировки \(O(m\log m)\) по \(m\) точкам сечения. Но `addSection` сравнивает каждую новую точку со всеми накопленными (`std::none_of`), то есть добавление - \(O(m^2)\) (`:L97-L101`). При бюджете 2048 треугольников это допустимо.

### 3.4 Объём, центр масс, инерция по замкнутой поверхности

Из теоремы о дивергенции для поля \(\mathbf{F}(\mathbf{x}) = \mathbf{x}/3\) (\(\operatorname{div}\mathbf{F} = 1\)):

\[
V = \frac{1}{3}\oint \mathbf{x}\cdot\mathbf{n}\,dA .
\]

На плоском треугольнике \((\mathbf{a},\mathbf{b},\mathbf{c})\) величина \(\mathbf{x}\cdot\mathbf{n}\) постоянна и равна расстоянию от начала координат до плоскости, а \(\mathbf{n}\,A = \tfrac{1}{2}(\mathbf{b}-\mathbf{a})\times(\mathbf{c}-\mathbf{a})\). Подставляя \(\mathbf{x}=\mathbf{a}\) и учитывая \(\mathbf{a}\cdot(\mathbf{a}\times\cdot)=0\), получаем

\[
V = \sum_{\triangle}\tfrac{1}{6}\,\mathbf{a}\cdot(\mathbf{b}\times\mathbf{c}) .
\]

Это сумма знаковых объёмов тетраэдров «начало координат + треугольник». Именно так считает `cookClosedSurfaceMesh`: тройное произведение/6, первый момент \(V(\mathbf{a}+\mathbf{b}+\mathbf{c})/4\) для центра масс и второй момент с множителем \(V/20\) для ковариации, из которой собирается тензор инерции на единицу массы (`src/engine/collisionModule/closedSurfaceMesh.cpp:L145-L175`). Координаты предварительно сдвигаются на `reference` ради точности в `float`, накопление идёт в `double`.

!!! abstract "Теория"
    B. Mirtich, «Fast and Accurate Computation of Polyhedral Mass Properties», Journal of Graphics Tools 1(2), 1996, и D. Eberly, «Polyhedral Mass Properties (Revisited)», Geometric Tools, 2002: те же интегралы через тетраэдры или проекции граней.

**Проверка сохранения объёма.** Разрез не создаёт и не уничтожает материал, поэтому \(V^- + V^+ = V\). Выпуклый слайсер допускает относительную ошибку 0.1% (`src/engine/destructionModule/planeSlicer.cpp:L181-L183`), иначе бросает `"Slice failed volume conservation"`. Невыпуклые операции сравнивают суммарный объём ячеек и кусков с допуском

\[
\max\big(5\cdot10^{-5}\,V,\ 4\varepsilon\,\ell^2\big),\qquad \ell=\sqrt[3]{V},
\]

(`validateVolume`, `src/engine/destructionModule/concaveDestruction.cpp:L614-L619`): первое слагаемое - относительная ошибка, второе - ошибка позиций вершин \(\varepsilon\) на площади поверхности \(\sim\ell^2\).

### 3.5 Масса, скорость и силы кусков

Постоянная плотность: \(m_i = m\,V_i/V\) (`src/engine/destructionModule/destructibleInstance.cpp:L299`). Скорость центра масс куска - скорость точки родителя в его положении:

\[
\mathbf{v}_i = \mathbf{v} + \boldsymbol\omega\times(\mathbf{x}_i-\mathbf{x}),\qquad \boldsymbol\omega_i=\boldsymbol\omega
\]

(`:L306-L307`). Силы и моменты, накопленные в теле, делятся по долям масс \(w_i=m_i/m\):

\[
\mathbf{F}_i = w_i\mathbf{F},\qquad \boldsymbol\tau_i = w_i\boldsymbol\tau - (\mathbf{x}_i-\mathbf{x})\times\mathbf{F}_i
\]

(`:L313-L315`). Момент пересчитывается к центру масс куска: сила \(\mathbf{F}_i\), приложенная в центре родителя, даёт относительно \(\mathbf{x}_i\) дополнительный момент \(-(\mathbf{x}_i-\mathbf{x})\times\mathbf{F}_i\).

**Что сохраняется.** Пусть \(\mathbf{r}_i=\mathbf{x}_i-\mathbf{x}\) и куски разбивают объём родителя при постоянной плотности. Тогда \(\sum m_i\mathbf{r}_i=0\) (центр масс объединения совпадает с центром родителя), и

\[
\sum_i m_i\mathbf{v}_i = m\mathbf{v} + \boldsymbol\omega\times\sum_i m_i\mathbf{r}_i = m\mathbf{v}.
\]

Момент импульса относительно центра родителя: \(\sum_i\big(I_i\boldsymbol\omega + m_i\mathbf{r}_i\times(\mathbf{v}+\boldsymbol\omega\times\mathbf{r}_i)\big)\). Слагаемое с \(\mathbf{v}\) обнуляется по тому же \(\sum m_i\mathbf{r}_i=0\), а остальное по теореме о параллельных осях равно \(I\boldsymbol\omega\), где \(I\) - тензор инерции родителя. Кинетическая энергия сохраняется по тем же причинам: кусок по-прежнему движется как жёсткое целое.

!!! info "Вывод"
    В момент разреза фрагменты имеют поле скоростей родителя, то есть **никакой энергии на разрушение не тратится и не высвобождается**. Куски разлетаются только за счёт импульса запроса: он делится по массе, \(\mathbf{J}_i = (m_i/m)\mathbf{J}\), каждый кусок получает \(\Delta\mathbf{v} = \mathbf{J}/m\) (одинаковую) и угловую добавку \(I_i^{-1}(\mathbf{r}_{pt}\times\mathbf{J}_i)\) (`src/engine/destructionModule/destructibleInstance.cpp:L360-L365`). Если импульс нулевой, свежие грани касаются без относительного движения, и куски расходятся лишь под действием внешних сил.

### 3.6 Разбиение невыпуклого тела плоскостями

Замкнутая полиэдральная поверхность выпукла тогда и только тогда, когда для каждой грани все вершины лежат по одну сторону от её плоскости. Причина невыпуклости - **рефлексные рёбра** (двугранный внутренний угол \(\theta>\pi\)).

**Лемма.** Плоскость одной из граней, смежных с рефлексным ребром, разрезает тело так, что в обеих частях это ребро перестаёт быть рефлексным.
*Доказательство.* Ребро \(e\) между гранями \(f_1\) и \(f_2\), внутренний угол \(\theta>\pi\). Продолжение плоскости \(f_1\) за ребро уходит внутрь тела (иначе угол был бы меньше \(\pi\)). Разрез делит угол \(\theta\) на \(\pi\) (на стороне \(f_1\): грань и её продолжение лежат в одной плоскости) и \(\theta-\pi<\pi\) (на стороне \(f_2\)). Ни один из них не рефлексный. ∎

Поэтому в качестве кандидатов берутся плоскости **граней самой поверхности**. Новые рёбра на пересечении плоскости с гранями имеют внутренний угол, равный углу между плоскостью и гранью, то есть строго меньше \(\pi\) в каждой из частей. Рефлексные рёбра, которые плоскость пересекает **поперёк**, лишь делятся на два отрезка и остаются рефлексными; поэтому число шагов зависит от формы, а не гарантированно мало.

Эвристика отбора: у плоскости должны быть вершины по обе стороны глубже \(4\varepsilon\), а сортировка идёт по

\[
\text{balance} = \min(-d_{\min},\ d_{\max}),
\]

где \(d_{\min},d_{\max}\) - минимальное и максимальное знаковое расстояние вершин до плоскости (`src/engine/destructionModule/concaveDestruction.cpp:L644-L675`): чем глубже плоскость уходит в обе стороны, тем «сбалансированнее» разрез.

!!! abstract "Теория"
    Минимальное число выпуклых частей для полиэдра с \(r\) рефлексными рёбрами в худшем случае квадратично: B. Chazelle, «Convex Partitions of Polyhedra: A Lower Bound and Worst-Case Optimal Algorithm», SIAM Journal on Computing 13(3), 1984. Плоскостное разбиение через BSP: W. Thibault, B. Naylor, «Set Operations on Polyhedra Using Binary Space Partitioning Trees», SIGGRAPH 1987.

### 3.7 Крышка невыпуклого сечения: контуры, вложенность, earcut

Сечение невыпуклого тела может состоять из нескольких контуров и содержать дыры. Движок строит их так (`src/engine/destructionModule/concaveDestruction.cpp:L190-L270`).

1. **Открытые рёбра.** После клиппинга экстерьера каждое ребро границы сечения используется одним треугольником (`count != 2`). Оно обязано лежать в плоскости (допуск \(2\varepsilon\)), иначе «branched or nonplanar boundary». Рёбра связываются в цикл как `next[to] = from`: **противоположное** направление, нужное крышке (`:L195-L206`), потому что в замкнутой ориентированной поверхности ребро используется дважды в разных направлениях (`edgesOf`, `:L139-L160`).
2. **Знаковая площадь** контура: \(A=\sum_i \operatorname{orient}(P_0,P_i,P_{i+1})\), где \(\operatorname{orient}(a,b,c) = (b-a)\times(c-a)\) в 2D (`:L161-L163`, `:L225-L227`). Это удвоенная площадь: внешний контур положителен, дыра отрицательна.
3. **Вложенность** по правилу чёт-нечёт (ray casting): точка внутри контура, если горизонтальный луч пересекает его границу нечётное число раз (`insideLoop`, `:L179-L189`). Родитель - охватывающий контур с наименьшей площадью, глубина - число охватывающих (`:L256-L265`). Чётная глубина - внешний контур, нечётная - дыра. Знак площади должен совпадать с чётностью глубины, иначе «winding disagrees with loop containment» (`:L266-L268`).
4. **Триангуляция.** Для каждого внешнего контура с его дырами вызывается `mapbox::earcut<unsigned>(rings)` (`:L306-L320`).

!!! abstract "Теория"
    Триангуляция отсечением «ушей» опирается на теорему о двух ушах: G. H. Meisters, «Polygons Have Ears», American Mathematical Monthly 82(6), 1975. Практика: D. Eberly, «Triangulation by Ear Clipping», Geometric Tools, 2002; реализация Mapbox earcut (V. Agafonkin, github.com/mapbox/earcut) добавляет мосты к дырам и z-order индексирование для больших контуров. Асимптотика отсечения ушей в худшем случае \(O(n^2)\).

**Коллинеарные вершины.** earcut может выбросить вершину, лежащую на отрезке между соседями, а соседний экстерьер использует её как вершину своего ребра: получится T-junction и открытое ребро. Движок поступает так: перед earcut удаляет почти коллинеарные вершины (допуск \(0.1\varepsilon\), `addRing`, `:L271-L294`), а после триангуляции для каждого ребра треугольника ищет неиспользованные точки на нём, сортирует по расстоянию и вставляет в границу (`:L331-L349`). Если граница больше треугольника, добавляется центр веером (`:L350-L360`). Так шов закрыт до вершины.

### 3.8 CSG-вырез выпуклым резаком

Выпуклый резак \(B=\bigcap_{k=1}^n H_k\) - пересечение полупространств, внутренность которых \(d_k\le 0\). Разность без перекрытий:

\[
A\setminus B = \bigsqcup_{k=1}^{n}\Big(A\cap H_k^{c}\cap H_1\cap\dots\cap H_{k-1}\Big),\qquad A\cap B = A\cap H_1\cap\dots\cap H_n .
\]

Это ровно то, что делает `clipExterior`: каждый треугольник последовательно режется плоскостями резака. На шаге \(k\) часть **снаружи** плоскости \(k\) (но внутри плоскостей \(1..k-1\)) уходит в `remaining`, а часть внутри продолжает путь (`src/engine/destructionModule/concaveDestruction.cpp:L909-L939`, `splitPolygon` `:L829-L863`). Остаток после всех плоскостей - `removed`. Стенки выреза добавляет `addCutterFaces`: крышка сечения оболочки каждой плоскостью резака, обрезанная остальными плоскостями (`:L940-L962`). Затем `conformBoundary` лечит T-junction, возникшие из-за независимого клиппинга.

## 4. Алгоритм по шагам

```text
request(piece, point, normal, impulse):
  bind:      pick piece (explicit id, or nearest piece the plane separates); convert to local space
  admission: reservation = mesh + maxTri * 3 * (88 + 64) * (16 | 48)
             Ready | Wait (jobs / bytes) | ExceedsBudget
  snapshot:  copy of mesh + settings + point/normal + revision        // job owns no pointers to the world
  job (worker): prepareFracture(snapshot, cancelled)
    convex:  sliceMesh -> {negative, positive}
    concave: sliceConcaveMesh | subtractConvexCutter -> pieces
    for each piece:  prepareGeometry (center, volume, inertia, hull | compound), prepareUploads
  publish:   head-of-queue job only (successes), failures at once
  commit (main thread, safe point of physics step):
    stale? piece vanished / revision changed -> Stale
    budgets: depth, pieces, bodies
    for each piece: mass = m V_i/V,  v_i = v + omega x r_i,  F_i, tau_i
    world.createBodies(batch)  -- atomic;  destroyBody(source);  ++revision
```

## 5. Как это сделано в IkigaiEngine

### 5.1 Выпуклая нарезка

`sliceMesh` (`src/engine/destructionModule/planeSlicer.cpp:L73-L190`) работает по цепочке «проверка → тривиальный отказ → snap → клиппинг каждого треугольника → крышка → проверки результата». Входной меш **обязан быть выпуклым**: `validateMesh` строит `ConvexPolyhedron` через cooker коллизий и отвергает невыпуклый вход исключением (`:L51-L72`). Если плоскость не заходит в тело глубже \(\varepsilon\) (`minimum >= -epsilon || maximum <= epsilon`), возвращается `NoSplit` (`:L93-L95`). Любое исключение превращается в `SliceStatus::UnsupportedMesh` с текстом ошибки (`:L185-L188`). После разреза `validateMesh` вызывается ещё дважды (для обеих частей), и проверяется, что объём каждой части не меньше `minimumVolume` (`:L175-L180`).

После разреза **центр масс куска** переносится в начало координат: `centerMesh` сдвигает вершины и грани hull без повторного cooking (`src/engine/destructionModule/fracturePreparation.cpp:L20-L35`).

### 5.2 Невыпуклое тело

`cookConcaveMesh` (`src/engine/destructionModule/concaveDestruction.cpp:L1012-L1028`): проверка настроек, cook замкнутой поверхности, запрет пересечений и касаний, бюджет работы `workRemaining = maximumConvexChildren * 8`, затем `decompose`.

`decompose` (`:L695-L763`) делает так: сначала пробует принять поверхность одной выпуклой ячейкой; при `invalid_argument` от cooker берёт до 16 кандидатов плоскостей и для каждого пробует:

```cpp
				try {
					const auto pieces = splitMeshes(mesh, candidates[candidate].plane, epsilon, settings);
					if (pieces[0].empty() || pieces[1].empty()) {
						continue;
					}
```

(`:L725-L729`). Откат при неудаче - `children.resize(initialChildren)` и восстановление счётчика треугольников (`:L754-L756`). Каждая компонента каждой стороны рекурсивно раскладывается; сумма объёмов детей сверяется с объёмом родителя (`validateVolume`, `:L748-L752`). Неудача кандидата откатывает список детей и счётчик треугольников и переходит к следующему.

!!! info "Вывод"
    Это не V-HACD и не CoACD: разбиение **точное** (по плоскостям самой оболочки), поэтому ячейки покрывают объём ровно, с проверкой сохранения объёма. Цена: существование разбиения в пределах 16 кандидатов на узел и бюджета не гарантировано. Форма вроде спирали завершится ошибкой `"No supported convex partition was found within the candidate limit"` (`:L762`) и статусом `UnsupportedMesh`.

Разрез невыпуклого куска (`sliceConcaveMesh`, `:L1030-L1060`) возвращает несколько связных компонент с каждой стороны: `connectedMeshes` делит набор треугольников на компоненты по общим рёбрам и бросает ошибку «Cut output is open», если ребро встречается лишь однажды (`:L452-L459`). Вырез `subtractConvexCutter` описан в разделе 3.8; в `prepareFracture` резак строится из бокса шестью плоскостями (`src/engine/destructionModule/fracturePreparation.cpp:L70-L84`).

### 5.3 Деление массы и скорости, атомарность

`commit` (`src/engine/destructionModule/destructibleInstance.cpp:L247-L392`) сначала проверяет, не устарел ли результат (`:L254-L258`):

```cpp
	auto found = std::find_if(mPieces.begin(), mPieces.end(), [&](const auto& piece) { return piece.id == prepared.source; });
	if (found == mPieces.end() || !world->body(found->body) || prepared.revision != mRevision || request.piece != prepared.source
		|| !request.localSpace) {
		return SliceStatus::Stale;
	}
```

Затем проверяет бюджеты: `count < 2` (кроме выреза), `depth >= MaximumDepth`, число кусков `> MaximumPieces`, число тел `> maximumBodies` (`:L263-L266`). Кусок с шарниром, привязкой частицы или целевым полем сил не режется: `UnsupportedMesh` (`:L267-L272`). Дальше для каждого куска считаются масса, поза, скорость и силы (`:L299-L318`), все тела создаются **одним пакетом** `world->createBodies(definitions)`, и при исключении все созданные уничтожаются (`:L352`, `:L367-L373`). Только потом исходное тело удаляется, а `mRevision` растёт (`:L374-L390`).

Статичность кусков: для режима `StaticCutMode::KeepNegativeStatic` / `KeepPositiveStatic` статичной остаётся выбранная сторона, для выреза - все (`:L308-L312`).

### 5.4 Асинхронность, бюджеты, устаревание

Работа вынесена в фоновые job'ы (`src/engine/destructionModule/destructionRuntime.cpp:L96-L143`). Job получает **копию** меша и настроек (`FractureSnapshot`), и не имеет указателей на мир; результат хранит `revision` исходного состояния.

- **Допуск (`admission`, `:L85-L95`).** Резерв памяти \(R = \text{meshBytes} + T_{max}\cdot 3\cdot(\text{sizeof}(\text{FractureVertex}) + 64)\cdot f\), где \(f=16\) для выпуклого и \(48\) для невыпуклого (`:L8-L13`). Для настроек по умолчанию (\(T_{max}=2048\), `FractureVertex` = 88 байт): выпуклый \(\approx 14.25\) МиБ, невыпуклый \(\approx 42.75\) МиБ при бюджете `MaximumWorkingBytes` 64 МиБ ([destruction](../../engine/simulation/destruction.md), раздел 7). Значит, два невыпуклых job'а максимального размера одновременно не помещаются (одному придётся ждать, `Wait`), хотя `MaximumJobs = 2`. Это вывод из арифметики, не измерение.
- **Порядок публикации (`canPublish`, `:L144-L161`).** Успешные результаты публикуются строго в порядке подачи: готовность проверяется у **головного** неотменённого job. Неуспешные завершения (отказ диспетчера, сбой, отмена) публикуются сразу. Медленная голова задерживает остальных.
- **Бюджеты кадра:** операции за кадр, миллисекунды главного потока, байты загрузки в GPU (`src/engine/destructionModule/destructionRuntimeSettings.h:L8-L34`).
- **Отмена.** Рабочая функция подписывается на `std::stop_token`, `prepareFracture` проверяет флаг после нарезки и перед каждым куском (`src/engine/destructionModule/fracturePreparation.cpp:L109-L114`, `:L124-L129`), деструктор runtime взводит `cancelled` у всех job'ов (`destructionRuntime.cpp:L78-L84`).

Исполнитель - пул задач движка ([tasks](../../engine/core/tasks.md), [work-stealing](../c1-architecture/work-stealing.md)): система кладёт работу как `"Destruction::Prepare"`, а при отсутствии `TaskSystem` отказывает с `BackgroundRejection::Unavailable` (`src/engine/coreModule/ecs/systems/destructionSystem.cpp:L95-L106`).

### 5.5 Триггеры

- **Удар.** При включённом `ImpactDamage` перебираются `world->impacts()`; порог `closingSpeed >= ImpactSpeed && normalImpulse >= ImpactImpulse`, плоскость идёт с нормалью удара через **середину** между точкой удара и центром масс (`src/engine/coreModule/ecs/systems/destructionSystem.cpp:L546-L564`). Комментарий в коде: касательная плоскость в точке удара часто даёт `NoSplit`.
- **Урон по области.** `radialDamage` находит ближайший кусок и накапливает урон с затуханием \(1-\text{nearest}/\text{radius}\); разрез ставится, когда накопленное значение достигает `DamageThreshold` (`:L593-L636`, `src/engine/coreModule/ecs/components/destructibleMeshComponent.cpp:L186-L209`).

### 5.6 Опоры: union-find и пустой список связей

`analyzeSupportGraph` (`src/engine/destructionModule/supportGraph.cpp:L30-L98`) - чистая функция: куски и якоря получают индексы, связи `bonds` объединяют куски в островки через union-find, островок поддержан, если к нему прикреплён хотя бы один включённый якорь. Union-find использует «половинение путей» (path halving) и объединение по минимальному индексу (`:L64-L77`):

```cpp
	std::vector<std::size_t> parent(pieces.size());
	std::iota(parent.begin(), parent.end(), 0);
	const auto root = [&](std::size_t node) {
		while (parent[node] != node) {
			parent[node] = parent[parent[node]];
			node = parent[node];
		}
		return node;
	};
	for (const auto& [a, b] : bonds) {
		const auto rootA = root(a);
		const auto rootB = root(b);
		parent[std::max(rootA, rootB)] = std::min(rootA, rootB);
	}
```

Но единственный вызывающий передаёт **пустой список связей**: `analyzeSupportGraph({ pieces, {}, anchors, attachments })` (`src/engine/destructionModule/destructibleInstance.cpp:L46`), а комментарий рядом объясняет, что фрактура выдаёт один связный твёрдый кусок и «separated solids have no intact bonds» (`:L44-L45`). Следовательно, каждый кусок - отдельный островок, и «поддержан» означает «кусок напрямую касается включённого якоря» (SAT в `double`, перекрытие \(>10^{-6}\) на каждой оси: `src/engine/destructionModule/supportAnchors.cpp:L32-L83`).

!!! abstract "Теория"
    Union-find со сжатием или половинением путей и объединением по рангу или индексу: R. E. Tarjan, «Efficiency of a Good But Not Linear Set Union Algorithm», Journal of the ACM 22(2), 1975. Амортизированная стоимость операции почти константна.

!!! bug "Подозрение"
    `supportedPieces` из каждого поддержанного островка добавляет только `island.pieces.front()` (`src/engine/destructionModule/destructibleInstance.cpp:L47-L52`). Пока связей нет и каждый островок состоит из одного куска, это эквивалентно «все поддержанные куски». При непустых связях (то есть при будущем использовании графа) остальные куски островка потерялись бы. Наблюдение по коду.

### 5.7 Чем отличается от литературы

!!! abstract "Теория"
    Подход M. Müller, N. Chentanez, T.-Y. Kim, «Real Time Dynamic Fracture with Volumetric Approximate Convex Decompositions», ACM Transactions on Graphics 32(4), SIGGRAPH 2013, строится вокруг приближённого **выпуклого разложения** (VACD) тела и динамического разлома на выпуклых элементах. Он делает разрушение управляемым в реальном времени, потому что вся геометрия сводится к выпуклым кускам.

В движке нет разложения с приближением, нет заранее посчитанного паттерна, нет графа связей кусков и модели напряжений. Вместо этого: разрез задаёт запрос, геометрия считается точно, а ячейки получаются плоскостями самой оболочки. Это проще и даёт строгие инварианты (замкнутость, объём), но не умеет «разрушать по прочности».

## 6. Стоимость

- **Выпуклый разрез.** Клиппинг \(O(T)\) по числу треугольников, сортировка сечения \(O(m\log m)\), дедупликация точек \(O(m^2)\), три вызова cooker'а (`validateMesh` для исходника и двух частей, `src/engine/destructionModule/planeSlicer.cpp:L83`, `:L175-L176`). При лимите hull 512 вершин всё это миллисекунды.
- **Невыпуклый cook.** Проверка пересечений: сортировка по оси \(x\) и перебор пар с перекрытием, \(O(T\log T + P)\) по числу пар (`src/engine/destructionModule/concaveDestruction.cpp:L583-L603`). `partitionCandidates` - \(O(T\cdot V)\) на узел, `BooleanBoundary::weld` и `conformBoundary` используют линейный поиск вершин, \(O(V^2)\) (`:L880-L891`). Работа ограничена: не более \(8\cdot\)`maximumConvexChildren` шагов `decompose` (то есть 256 при 32 детях), 16 кандидатов на узел, scratch-треугольников \(4T_{max}\).
- **Память.** Резерв 14-43 МиБ на job при настройках по умолчанию (раздел 5.4); оценка консервативная, фактическое использование не измерялось.
- **Главный поток.** `commit` делает \(k\) вызовов `createBody` (пакетом), перераспределение сил и загрузку вершин; бюджет по умолчанию 2 мс на кадр и 1 МиБ загрузки (`destructionRuntimeSettings.h`, см. [destruction](../../engine/simulation/destruction.md), раздел 7).

Замеров времени разреза в репозитории нет: `testModule/unit/physics/main.cpp:L140` проверяет только твёрдые тела и шарнир, тестов `destructionModule` в `testModule/` не найдено.

## 7. Альтернативы и современная практика

!!! abstract "Теория"
    - **Voronoi-дробление.** Паттерн заранее строится диаграммой Вороного по семенам (около точки удара плотнее), куски получают графы связей и ломаются по порогам напряжений. Это основа Chaos Destruction в Unreal Engine (Geometry Collection с кластерами и strain) и NVIDIA Blast (граф связей и stress solver). Преимущество: художественный контроль и дешёвый рантайм; недостаток: паттерн фиксирован до игры.
    - **FEM-дробление.** J. O'Brien, J. Hodgins, «Graphical Modeling and Animation of Brittle Fracture», SIGGRAPH 1999: трещины следуют из тензора напряжений. Физически правдоподобно, но дорого.
    - **Выпуклое разложение (приближённое).** Y. Mamou, F. Ghorbel, «A Simple and Efficient Approach for 3D Mesh Approximate Convex Decomposition», ICIP 2009 (V-HACD, вокселизация); X. Wei et al., «Approximate Convex Decomposition for 3D Meshes with Collision-Aware Concavity and Tree Search», SIGGRAPH 2022 (CoACD). Они дают малое число выпуклых тел для коллайдера, но объём покрывается приближённо, и непригодны, когда нужно резать **саму** геометрию.
    - **Точное разложение плоскостями.** Thibault, Naylor (1987), раздел 3.6: BSP-подход, ровно тот, что выбрал движок.
    - **Триангуляция полигонов с дырами.** Ear clipping (Eberly 2002, Mapbox earcut), либо ограниченная триангуляция Делоне (Shewchuk, «Triangle»), которая даёт лучшее качество треугольников и больше работы.
    - **Класс задач.** Разрушение в реальном времени, оно же fracture, обычно разделяют на три слоя: геометрия (разрез), кинематика (разделение скоростей) и управление (когда ломать). Движок реализует первые два точно и третий простейшими триггерами.

Как выбирать. Если нужен «фильмовый» результат с художественным паттерном, берут Voronoi с заранее подготовленными кусками. Если важна точность геометрии и произвольный разрез по запросу (отрезать угол, пробить вырез), ближе подход движка, но он платит за универсальность лимитами сложности и невозможностью строить разбиение для любой формы.

## 8. Упражнения

1. **Куб плоскостью (бумага).** Разрежьте единичный куб плоскостью \(x+y+z=1.5\). Найдите вершины сечения (шестиугольник), порядок обхода по углу \(\theta\) и проверьте \(V^-+V^+=1\) (каждая часть \(=\tfrac12\) по симметрии). Определите, какие пары знаков \(d\) приводят к каждой из трёх вершин сечения на ребре и сколько треугольников даёт клиппинг грани куба. Сравните число треугольников крышки (веер из 6 точек) с числом после earcut для того же шестиугольника.
2. **Где ломается веер (бумага).** Приведите пример невыпуклого куска (форма «L» без дыр), у которого плоскость даёт невыпуклое сечение, и покажите, что веер от центроида даёт треугольник, выходящий за контур. Какая часть кода `capSection` решает эту проблему (`src/engine/destructionModule/concaveDestruction.cpp:L295-L364`)?
3. **Разбиение «L» (бумага + эксперимент в `testModule/`, движок не менять).** Для L-образной призмы найдите все плоскости граней с вершинами по обе стороны глубже \(4\varepsilon\) и их `balance`. Предскажите результат `decompose`: порядок кандидатов и число детей. Затем во временной программе вызовите `DESTRUCTION::cookConcaveMesh` на таком меше и сравните. Попробуйте спираль и убедитесь в ошибке про кандидатов.
4. **Опоры (эксперимент).** Подайте в `analyzeSupportGraph` цепочку из трёх кусков, где только крайний касается якоря, один раз с пустыми `bonds` (как в движке), другой раз с двумя связями. Объясните различие островков и покажите, как проявилась бы проблема `island.pieces.front()` из §5.6.

## См. также

- Страницы движка: [разрушение](../../engine/simulation/destruction.md), [невыпуклое разрушение](../../engine/simulation/destruction-concave.md), [столкновения](../../engine/simulation/collision.md), [3D физика](../../engine/simulation/physics3d.md), [задачи](../../engine/core/tasks.md).
- Соседние уроки: [SAT-контакты](sat-contacts.md), [разрешение контактов](contact-resolution.md), [XPBD](xpbd.md), [PBF-жидкость](pbf-fluids.md).
- Конкурентность: [work-stealing](../c1-architecture/work-stealing.md).
