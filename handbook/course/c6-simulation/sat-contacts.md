---
title: "C6.2 SAT, клиппинг и контактные многообразия"
description: "Теорема о разделяющей оси и её доказательство, глубина проникновения, клиппинг reference/incident грани, сокращение до 4 контактов и массовые свойства замкнутой сетки через знаковые тетраэдры"
verified_at: c5ac025c
---

# C6.2 SAT, клиппинг и контактные многообразия

Предыдущий урок ([C6.1](integrators.md)) описывал, как тела двигаются. Здесь разберём, как физика узнаёт, что два выпуклых тела соприкоснулись, и в какой форме отдаёт это решателю. Справочные страницы: [Коллизии](../../engine/simulation/collision.md) и [3D физика](../../engine/simulation/physics3d.md).

Предпосылки: C0.1 ([векторы и матрицы](../c0-math/vectors-matrices.md)), понятие выпуклого множества и опорной функции.

## 1. Задача

Решателю контактов (C6.3) нужно **контактное многообразие** (manifold): единичная нормаль \(\mathbf n\), глубина проникновения и от одной до четырёх точек контакта. Одной точки недостаточно: коробка на плоскости, опирающаяся на один угол, будет качаться. Четыре точки по углам опорной грани дают устойчивую опору. Манифолд должен быть дешёвым (строится для каждой пары за каждый подшаг, см. [C6.1](integrators.md)), детерминированным и устойчивым к дрожанию точек между подшагами.

В движке эту задачу решает `collisionModule`: он ничего не знает о телах и импульсах и возвращает `Manifold3D` из нормали, до четырёх точек и их глубин (`src/engine/collisionModule/collision3d.h:L40-L49`). Для выпуклых многогранников применён SAT с клиппингом граней; GJK/EPA в движке нет.

## 2. Базовые понятия

- **Выпуклое тело** \(A\): вместе с любыми двумя точками содержит соединяющий их отрезок.
- **Опорная функция** \(h_A(\mathbf d) = \max_{\mathbf x\in A}\,\mathbf d\cdot\mathbf x\): насколько далеко тело простирается в направлении \(\mathbf d\). Для многогранника максимум достигается в вершине.
- **Интервал проекции** на ось \(\mathbf n\) (\(|\mathbf n| = 1\)): отрезок \([\min_A, \max_A]\) значений \(\mathbf n\cdot\mathbf x\), \(\mathbf x\in A\).
- **Грань, ребро, вершина** (feature). Контакт многогранников состоит из пар таких элементов: грань-грань, грань-вершина, ребро-ребро и так далее.
- **Сумма Минковского** \(A \oplus B = \{\mathbf a + \mathbf b\}\) и **разность** \(C = A \ominus B = A \oplus (-B)\). Тела пересекаются тогда и только тогда, когда \(\mathbf 0 \in C\).
- **Reference и incident грани**: в манифолде с гранью одно тело даёт опорную (reference) плоскость, а другое — грань, которая «лежит» на ней (incident). Контактные точки получаются обрезкой incident-грани по боковым плоскостям reference-грани.
- **Feature id**: идентификатор пары элементов, породивших точку. Нужен для переиспользования накопленных импульсов между кадрами. В `ManifoldPoint3D` только положение и глубина (`src/engine/collisionModule/collision3d.h:L40-L43`), идентификаторов нет.

## 3. Математика

### 3.1 Теорема о разделяющей оси

!!! abstract "Теория"
    Для двух выпуклых многогранников \(A\) и \(B\) верно: они не пересекаются тогда и только тогда, когда существует ось \(\mathbf n\) из конечного набора кандидатов, на которую их проекции не перекрываются. Кандидаты: нормали граней \(A\), нормали граней \(B\) и векторные произведения \(\mathbf e_A \times \mathbf e_B\) всех пар рёбер. Для двух OBB это 3 + 3 + 9 = 15 осей: S. Gottschalk, M. Lin, D. Manocha, «OBBTree: A Hierarchical Structure for Rapid Interference Detection», SIGGRAPH 1996; Ch. Ericson, *Real-Time Collision Detection*, Morgan Kaufmann, 2005, §4.4.1.

**Набросок доказательства.** Пусть \(C = A \ominus B\). Это выпуклый многогранник, поэтому он равен пересечению полупространств своих граней: \(C = \{\mathbf x : \mathbf m_i\cdot\mathbf x \le \eta_i\}\), где \(\mathbf m_i\) — единичные внешние нормали, \(\eta_i\) — расстояния плоскостей от начала координат. Если \(\mathbf 0 \notin C\), то начало нарушает хотя бы одно неравенство, то есть \(\eta_i < 0\) для некоторой грани \(i\). Опорная функция суммы равна сумме опорных функций:

\[
h_C(\mathbf m) = h_A(\mathbf m) + h_B(-\mathbf m) = \max_A \mathbf m\cdot\mathbf x - \min_B \mathbf m\cdot\mathbf y .
\]

Значит, \(\eta_i < 0\) означает \(\max_A < \min_B\) на оси \(\mathbf m_i\): проекции не пересекаются. Остаётся перечислить нормали граней \(C\). Каждая грань суммы многогранников порождена парой «грань и вершина» (нормаль грани \(A\) или \(B\)) или парой «ребро и ребро», не параллельных друг другу (нормаль \(\mathbf e_A\times\mathbf e_B\)). Других граней у суммы Минковского нет. ∎

**Глубина проникновения** получается из той же конструкции. Если \(\mathbf 0\) внутри \(C\), расстояние от начала до границы равно \(\min_i \eta_i\), потому что \(C\) — пересечение полупространств с единичными нормалями. По формуле выше \(\eta_i = h_C(\mathbf m_i)\), то есть

\[
d(\mathbf n) = \min\big(\underbrace{\max_A - \min_B}_{\text{«positive»}},\ \underbrace{\max_B - \min_A}_{\text{«negative»}}\big), \qquad
\text{depth} = \min_{\mathbf n\,\in\,\text{кандидаты}} d(\mathbf n).
\]

Здесь два слагаемых в скобках — это \(h_C(\mathbf n)\) и \(h_C(-\mathbf n)\): ось проверяется в обе стороны. Ось-победитель даёт нормаль контакта, а знак выбирается по меньшему из двух чисел.

!!! info "Вывод"
    Лишние оси безвредны, недостающие опасны. Для любого направления \(\mathbf n\) верно \(h_C(\mathbf n) \ge \min_i \eta_i\), поэтому проверка ложной оси (например, векторного произведения рёбер, которое не является гранью \(C\)) не может дать глубину меньше истинной и не может ошибочно объявить «разделены». Это оправдывает движок, перебирающий **все** пары рёбер (§5.2), хотя часть из них не нужна. Дороже платить, чем пропустить ось.

### 3.2 Радиус OBB на оси

У коробки с центром \(\mathbf c\), ортонормальными осями \(\mathbf u_k\) и полуразмерами \(h_k\) проекция на единичную ось \(\mathbf n\) — отрезок \(\mathbf c\cdot\mathbf n \pm r(\mathbf n)\):

\[
r(\mathbf n) = \sum_{k=1}^{3} h_k\,|\mathbf n\cdot\mathbf u_k| .
\]

Вывод: вершина коробки \(\mathbf c + \sum_k s_k h_k \mathbf u_k\) с \(s_k = \pm1\) даёт проекцию \(\mathbf c\cdot\mathbf n + \sum_k s_k h_k (\mathbf n\cdot\mathbf u_k)\); максимум по знакам достигается при \(s_k = \operatorname{sign}(\mathbf n\cdot\mathbf u_k)\). Глубина на оси \(\mathbf n\) для коробок \(A\), \(B\) с центрами \(\mathbf c_A\), \(\mathbf c_B\):

\[
d(\mathbf n) = r_A(\mathbf n) + r_B(\mathbf n) - |(\mathbf c_B - \mathbf c_A)\cdot\mathbf n| .
\]

Это формула из `projection` и `boxBox` (§5.1). Для не коробок `d` считается проекцией всех вершин (§5.2).

### 3.3 Ближайшие точки двух отрезков (ребро-ребро)

Если победила рёберная ось, контакт один, и его положение — ближайшая пара точек на двух рёбрах. Пусть отрезки \(\mathbf p(s) = \mathbf a + s\,\mathbf u\) и \(\mathbf q(t) = \mathbf c + t\,\mathbf v\), \(s, t \in [0,1]\), и \(\mathbf w = \mathbf a - \mathbf c\). Минимизируем \(|\mathbf p(s) - \mathbf q(t)|^2\). Обозначим \(\alpha = \mathbf u\cdot\mathbf u\), \(\beta = \mathbf u\cdot\mathbf v\), \(\gamma = \mathbf v\cdot\mathbf v\), \(\delta = \mathbf u\cdot\mathbf w\), \(\epsilon = \mathbf v\cdot\mathbf w\). Приравняв производные нулю, получим систему

\[
\alpha s - \beta t = -\delta, \qquad -\beta s + \gamma t = \epsilon
\;\Rightarrow\;
s = \frac{\beta\epsilon - \gamma\delta}{\alpha\gamma - \beta^2},\qquad t = \frac{\beta s + \epsilon}{\gamma}.
\]

Знаменатель \(\alpha\gamma - \beta^2 = |\mathbf u\times\mathbf v|^2\) обращается в нуль для параллельных рёбер. Затем \(s\) и \(t\) зажимают в \([0,1]\) и пересчитывают по очереди (Ericson, §5.1.9).

### 3.4 Клиппинг Sutherland-Hodgman и сокращение до четырёх

Полигон обрезается плоскостью по одному ребру за проход. Пусть \(f(\mathbf x) = \mathbf m\cdot(\mathbf x - \mathbf p)\) — знаковое расстояние до плоскости с внутренней нормалью \(\mathbf m\). Для ребра полигона \(\mathbf s \to \mathbf e\) с \(f_s = f(\mathbf s)\), \(f_e = f(\mathbf e)\):

- оба внутри: оставить \(\mathbf e\);
- переход наружу или внутрь: добавить точку пересечения \(\mathbf s + (\mathbf e - \mathbf s)\dfrac{f_s}{f_s - f_e}\) (из условия \(f(\mathbf s + \lambda(\mathbf e - \mathbf s)) = 0\), то есть \(\lambda = f_s/(f_s - f_e)\));
- оба снаружи: ничего.

!!! abstract "Теория"
    I. Sutherland, G. Hodgman, «Reentrant polygon clipping», CACM 17(1), 1974. Для выпуклых клип-полигонов результат корректен, число вершин растёт не более чем на 1 за плоскость.

Сколько точек оставлять? Контакт определяет четыре степени свободы связи, и больше четырёх точек на грань дают только стоимость решателя: каждая точка — одна строка якобиана. Классическая эвристика (Gregorius, 2015): взять самую глубокую точку, затем наиболее удалённую от неё, затем точку, максимизирующую площадь треугольника, затем точку, максимизирующую площадь четырёхугольника с другой стороны. Движок использует упрощённую жадную схему (§5.5).

### 3.5 Массовые свойства замкнутой сетки через знаковые тетраэдры

Вычисление масс-свойств нужно для `ConvexPolyhedron`: объём, центр масс (COM) и тензор инерции хранятся в нём на единицу массы. Сетка — замкнутая, ориентированная нормалями наружу. Выберем опорную точку \(\mathbf r\) (ниже она — центроид вершин) и для каждого треугольника \((\mathbf a, \mathbf b, \mathbf c)\), смещённого на \(-\mathbf r\), построим тетраэдр с вершинами \(\mathbf 0, \mathbf a, \mathbf b, \mathbf c\).

**Объём.** Тетраэдр натянут на три ребра \(\mathbf a, \mathbf b, \mathbf c\) из начала, значит его знаковый объём равен одной шестой определителя:

\[
V_T = \frac{\mathbf a\cdot(\mathbf b\times\mathbf c)}{6}.
\]

Знак положителен, если нормаль треугольника \((\mathbf b - \mathbf a)\times(\mathbf c - \mathbf a)\) смотрит от начала, и отрицателен иначе. Сумма \(V = \sum_T V_T\) равна объёму тела независимо от положения \(\mathbf r\): по теореме о дивергенции \(V = \tfrac13\oint \mathbf x\cdot\mathbf n\,dS\), и объёмы тетраэдров снаружи тела компенсируются знаком. Именно поэтому опорная точка не обязана лежать внутри.

**Центр масс.** Центроид тетраэдра — среднее четырёх вершин, \(\mathbf g_T = (\mathbf a + \mathbf b + \mathbf c)/4\) (четвёртая вершина — начало). Тогда первый момент \(\sum_T V_T\,\mathbf g_T\), и

\[
\boldsymbol\mu = \frac{1}{V}\sum_T V_T\,\mathbf g_T .
\]

**Второй момент.** Нужен интеграл \(\int_T x_i x_j\,dV\). Барицентрические координаты \(\lambda_0, \dots, \lambda_3\) тетраэдра удовлетворяют формуле Дирихле \(\int \lambda_0^{a_0}\dots\lambda_3^{a_3}\,dV = 6V\,\prod a_k!/(\sum a_k + 3)!\). Для \(\int \lambda_p\lambda_q\,dV\) отсюда \(V/10\) при \(p = q\) и \(V/20\) при \(p \ne q\), то есть \(V(1 + \delta_{pq})/20\). Положив \(\mathbf x = \sum_p \lambda_p \mathbf v_p\) (\(\mathbf v_0 = \mathbf 0\)), получаем

\[
\int_T x_i x_j\,dV = \sum_{p,q} v_{p,i}\,v_{q,j}\,\frac{V_T(1+\delta_{pq})}{20}
= \frac{V_T}{20}\Big(S_i S_j + a_i a_j + b_i b_j + c_i c_j\Big), \quad \mathbf S = \mathbf a + \mathbf b + \mathbf c .
\]

Здесь \(i, j \in \{x, y, z\}\), \(\mathbf S\) — сумма вершин. Пусть \(M_{ij} = \sum_T\int_T x_i x_j\,dV\). Ковариация относительно центра масс для однородного тела: \(C_{ij} = M_{ij}/V - \mu_i\mu_j\). Тензор инерции на единицу массы получается из \(\int(|\mathbf x|^2\,\mathbb 1 - \mathbf x\mathbf x^{\mathsf T})\,dm\):

\[
I = \operatorname{tr}(C)\,\mathbb 1 - C .
\]

**Проверка на единичном кубе.** Ковариация куба \(C = \tfrac1{12}\mathbb 1\), поэтому \(\operatorname{tr}C = \tfrac14\) и \(I = (\tfrac14 - \tfrac1{12})\mathbb 1 = \tfrac16\mathbb 1\), что совпадает с \(m s^2/6\) для куба со стороной \(s\) и массой \(m\).

!!! abstract "Теория"
    D. Eberly, «Polyhedral Mass Properties (Revisited)», Geometric Tools, 2002; B. Mirtich, «Fast and Accurate Computation of Polyhedral Mass Properties», Journal of Graphics Tools 1(2), 1996. Mirtich получает те же величины через сведение объёмных интегралов к поверхностным и к контурным; подход через тетраэдры эквивалентен и проще в коде.

### 3.6 Почему GJK и EPA были бы альтернативой

Опорную функцию суммы Минковского легко вычислить: \(s_C(\mathbf d) = s_A(\mathbf d) - s_B(-\mathbf d)\), где \(s\) — опорная **точка**. GJK строит симплекс внутри \(C\), стремящийся охватить начало; если начало вне \(C\), он находит ближайшую точку. EPA для проникшей пары раздувает многогранник внутри \(C\) к ближайшей грани и получает ту же глубину \(\min_i\eta_i\), что и SAT, но через итерации и с погрешностью. Обе схемы возвращают **одну** точку и нормаль, поэтому манифолд в Bullet-подобных движках набирается из нескольких кадров (persistent manifold) или достраивается тем же клиппингом.

## 4. Алгоритм по шагам

```text
collideConvex(A, B):                              // выпуклые A и B (Box → hull)
  1. axes = {нормали граней A} ∪ {нормали граней B} ∪ {e_A × e_B для всех пар рёбер}
  2. для каждой оси n (нормализованной, с удалением почти параллельных дублей):
         positive = max_A(n) - min_B(n);  negative = max_B(n) - min_A(n)
         если positive < 0 или negative < 0:  вернуть «разделены»
         overlap = min(positive, negative)
         если overlap < depth: запомнить ось, owner (A, B или ребро), знак нормали
  3. если победило ребро-ребро:
         найти опорные рёбра, параллельные победившим;  точка = ближайшие точки;  count = 1
  4. иначе (победила грань):
         reference = грань, наиболее сонаправленная с нормалью контакта
         incident  = грань другого тела, наиболее противоположная
         polygon = вершины incident
         для каждого бокового ребра reference: polygon = clip(polygon, боковая плоскость)
         оставить точки под reference-плоскостью, сместить на depth/2
         reduceContacts(polygon, ≤4)
  5. если ничего не осталось: одна точка между опорными вершинами
```

```mermaid
flowchart TD
    S["collide(a, b)"] --> K{"Compound?"}
    K -- да --> U["Unsupported<br/>(обход по листьям в мире)"]
    K -- нет --> H{"есть handler?"}
    H -- да --> HH["handler"]
    H -- нет --> T{"пара видов"}
    T -- "sphere-sphere" --> SS["закрытая форма, 1 точка"]
    T -- "box-sphere" --> BS["закрытая форма, 1 точка"]
    T -- "box-box" --> BB["15 осей, 1 точка"]
    T -- "любое с Convex" --> CC["collideConvex: SAT + клиппинг"]
    CC --> E{"победил"}
    E -- "ребро-ребро" --> E1["1 точка"]
    E -- "грань" --> F1["clip incident по reference<br/>reduce до 4"]
```

## 5. Как это сделано в IkigaiEngine

### 5.1 Диспетчеризация и box-box

`DefaultNarrowPhase3D::collide` возвращает `Unsupported` для compound и отдаёт пару в таблицу обработчиков 3x3; без обработчика любая пара с Convex уходит в `collideConvex`, пары sphere-sphere, box-sphere, box-box идут по закрытым формулам (`src/engine/collisionModule/collision3d.cpp:L224-L252`). Box-box реализован как SAT по 15 осям в форме из §3.2:

```cpp
// src/engine/collisionModule/collision3d.cpp:L145-L160
	auto test = [&](Vec3 axis, int index) {
		auto length = axis.squareMagnitude();
		if (length < 0.0001f) {
			return true;
		}
		axis *= 1 / std::sqrt(length);
		float penetration = projection(a, axis) + projection(b, axis) - std::abs(delta.dot(axis));
		if (penetration < 0) {
			return false;
		}
		if (penetration < depth) {
			depth = penetration;
			best = index;
			normal = delta.dot(axis) > 0 ? axis : -axis;
		}
		return true;
	};
```

Сначала проверяются 3 + 3 оси граней, затем 9 произведений рёбер (`src/engine/collisionModule/collision3d.cpp:L162-L179`). Строгое `<` значит, что при равной глубине побеждает ось, проверенная раньше, то есть грань. Параллельные рёбра дают \(|\mathbf a_i\times\mathbf b_j|^2 < 10^{-4}\) и пропускаются (по умолчанию «оси нет»). Точка контакта для граневой оси — вершина другого тела, дальше всего заходящая против нормали (`src/engine/collisionModule/collision3d.cpp:L119-L127`, `:L184-L189`), для рёберной — результат `edgeContact` (`:L128-L139`, `:L190-L207`). Результат всегда **одна** точка: `out.count = 1` (`:L209-L211`).

!!! bug "Подозрение"
    У box-box один контакт на пару, и это вершина `vertex(b, -normal)`: знаки полуразмеров меняются только если проекция оси на `-normal` отрицательна (`src/engine/collisionModule/collision3d.cpp:L119-L127`), а для точно плоского касания она равна нулю, и выбирается один и тот же угол. Коробка, лежащая на плоскости, получает точку в одном углу, а не по периметру опорной грани. Если угол будет вдавлен решателем, коробка чуть наклонится и следующий подшаг выберет другой угол. Это объясняет, почему устойчивость стопок коробок в движке опирается на подшаги и пересоздание контактов, но прямого эксперимента нет. Проверка: упражнение 4.

### 5.2 Convex-convex: оси и тест

`collideConvex` (`src/engine/collisionModule/convexCollision.cpp:L120-L293`) переводит Box в hull (`boxHull`, каждый вызов заново, `:L23-L29`, `:L139-L140`) и перебирает оси лямбдой `test` (`:L149-L188`). Оси: нормали граней A (владелец 0), нормали граней B (владелец 1) и \(\mathbf e_A\times\mathbf e_B\) для **всех** пар рёбер (владелец 2) (`:L189-L206`). Внутри `test`:

1. Отбрасывает оси короче \(10^{-6}\) и нормализует (`:L150-L154`).
2. Дедуплицирует оси линейным поиском по уже проверенным: \(|\mathbf n_i\cdot\mathbf n| > 1 - 10^{-6}\) (`:L155-L158`). Так противоположные нормали граней коробки (6 штук) сворачиваются в 3 оси.
3. Проецирует **все** вершины обоих hull на ось (`:L159-L172`) и считает `positive`, `negative` из §3.1. Если любое из них меньше \(-10^{-6}\), ось разделяющая.
4. Принимает ось, если `overlap < depth - (owner == 2 ? 1e-5f : 0.f)` (`:L178-L186`): рёберная ось должна выиграть минимум \(10^{-5}\), иначе остаётся грань. Это устойчивая замена гистерезиса: грани дают манифолд из 4 точек, рёберный контакт всего из одной.

### 5.3 Победа ребра

Если выиграла рёберная ось, из рёбер каждого тела, параллельных победившему (по малому векторному произведению), выбирается рёбро с наибольшей (у A) или наименьшей (у B) опорой по нормали, и `closestSegments` из §3.3 даёт точку (`src/engine/collisionModule/convexCollision.cpp:L208-L237`, функция `closestSegments` `:L7-L22`). Порог «параллельности» \(10^{-8}\) применяется к **неотнормированным** рёбрам (`:L215`, `:L224`), поэтому масштаб модели влияет на выбор: на длинных рёбрах порог слишком мягок, на коротких слишком жёсток. Это наблюдение по коду; воспроизведения нет, оно уже отмечено в [collision](../../engine/simulation/collision.md).

### 5.4 Победа грани: клиппинг и сокращение

Reference-грань — наиболее сонаправленная с `outward`, incident — наиболее противоположная:

```cpp
// src/engine/collisionModule/convexCollision.cpp:L243-L246
auto face = std::max_element(rh.faces.begin(), rh.faces.end(),
	[&](const auto& x, const auto& y) { return direction(ref, x.normal).dot(outward) < direction(ref, y.normal).dot(outward); });
auto other = std::min_element(ih.faces.begin(), ih.faces.end(),
	[&](const auto& x, const auto& y) { return direction(incident, x.normal).dot(outward) < direction(incident, y.normal).dot(outward); });
```

Полигон incident-грани обрезается по боковым плоскостям reference-грани: нормаль плоскости `inward = outward × (q - p)`, один проход — это шаг из §3.4:

```cpp
// src/engine/collisionModule/convexCollision.cpp:L259-L271
		std::vector<Vec3> clipped {};
		for (size_t vertex = 0; vertex < polygon.size(); ++vertex) {
			auto from = polygon[vertex];
			auto to = polygon[(vertex + 1) % polygon.size()];
			float fd = inward.dot(from - p);
			float td = inward.dot(to - p);
			if (fd >= -1e-6f) {
				clipped.push_back(from);
			}
			if ((fd < 0 && td > 0) || (fd > 0 && td < 0)) {
				clipped.push_back(from + (to - from) * (fd / (fd - td)));
			}
		}
```

Это та же схема, что в справочной формуле \(\lambda = f_s/(f_s - f_e)\). Затем остаются точки не выше reference-плоскости (`penetration >= -1e-5`), каждая сдвигается вдоль `outward` на половину глубины, чтобы лечь между поверхностями (`:L274-L281`).

`reduceContacts` (`:L33-L59`) берёт самую глубокую точку и затем в цикле добавляет ту, у которой минимальное расстояние до уже выбранных максимально, пока не наберётся 4 или расстояние не упадёт ниже \(10^{-6}\) (\(10^{-12}\) для квадрата). Это farthest-point sampling, а не максимизация площади: при равных расстояниях выигрывает первая точка списка (`distance > best`, строгое сравнение).

Если клиппинг опустошил полигон (вырождение), выдаётся одна точка между опорными вершинами, чтобы доказанное перекрытие не превратилось в разделение (`:L283-L291`).

### 5.5 Сфера и hull; compound

Сфера против hull решается через `convexSegmentSeparation` с вырожденным отрезком: Cyrus-Beck-отсечение отрезка плоскостями граней определяет «внутри/снаружи», затем ближайшая точка по треугольникам, \(O(T)\) на вызов (`src/engine/collisionModule/convexCollision.cpp:L62-L118`, `:L125-L138`). Compound не обрабатывается узким уровнем: мир обходит листья сам (`src/engine/physicsModule/physicWorld.cpp:L517-L533`).

### 5.6 Cooking: от треугольников к грани и массам

`buildConvexPolyhedron` (`src/engine/collisionModule/convexPolyhedron.cpp:L10-L107`) вызывает `cookClosedSurfaceMesh`, группирует копланарные треугольники в грани и проверяет выпуклость: любая вершина дальше плоскости грани, чем на `4 * epsilon`, отвергает сетку (`:L70-L75`). Массовые свойства считаются в `cookClosedSurfaceMesh` по формулам §3.5:

```cpp
// src/engine/collisionModule/closedSurfaceMesh.cpp:L145-L149
const double volume = double(a.x) * (double(b.y) * c.z - double(b.z) * c.y) / 6 + double(a.y) * (double(b.z) * c.x - double(b.x) * c.z) / 6
	+ double(a.z) * (double(b.x) * c.y - double(b.y) * c.x) / 6;
mesh.volume += volume;
for (int row = 0; row < 3; ++row) {
	first[row] += volume * (double(a[row]) + b[row] + c[row]) / 4;
```

Строка 145 — раскрытый \(\mathbf a\cdot(\mathbf b\times\mathbf c)/6\); строка 149 — \(V_T\,\mathbf g_T\), первый момент. Второй момент накапливается формулой \(V_T/20\,(S_iS_j + \dots)\) (`src/engine/collisionModule/closedSurfaceMesh.cpp:L150-L155`), а центр, ковариация и инерция \(I = \operatorname{tr}(C)\mathbb 1 - C\) — в `:L166-L175`. Все суммы в `double`, опорная точка — среднее вершин (`:L92-L110`), чтобы не терять точность при сдвинутой сетке. Нормали внутрь дают отрицательный объём и отказ (`:L163-L165`). `createBody` берёт `polyhedron->inertia * mass` (`src/engine/physicsModule/physicWorld.cpp:L277-L279`), а для Sphere и Box использует готовые формулы \(\tfrac25 m r^2\) и \(\tfrac m3(h_y^2 + h_z^2)\) (`:L270-L276`); для Convex требует COM в начале координат с допуском \(10^{-3}\) (`:L213-L215`).

### 5.7 2D: пересечение полигонов вместо reference/incident

В 2D `detect` ищет SAT-ось по нормалям рёбер (и, для круга, по оси «центр-ближайшая вершина») и берёт `min(forward, backward)` (`src/engine/collisionModule/collision2d.cpp:L125-L172`). Манифолд строится иначе, чем в 3D: полигоны пересекаются Sutherland-Hodgman друг с другом (`:L29-L50`, `:L192`), из патча берутся две крайние точки по касательной и проецируются на плоскость посередине между поверхностями (`:L195-L205`). Манифолд 2D всегда `count <= 2`, а решатель 2D хранит накопленные импульсы в точках (`src/engine/physics2dModule/physics2d.h:L48-L51`).

## 6. Стоимость

- **Convex-convex, число осей.** Для hull с \(F_A, F_B\) гранями и \(E_A, E_B\) рёбрами кандидатов \(F_A + F_B + E_AE_B\). Для двух коробок через `collideConvex` это \(6 + 6 + 12\cdot12 = 156\) кандидатов, из которых после дедупликации остаются около 15 уникальных осей; каждый кандидат стоит нормализацию, а линейный поиск по уже принятым добавляет до \(O(N_{axes}^2)\) скалярных произведений (`src/engine/collisionModule/convexCollision.cpp:L155-L158`).
- **Проекции.** На каждую уникальную ось все вершины обоих тел переводятся в мир заново: `a.world(vertex)` внутри цикла (`:L163-L172`). Для двух коробок это \(\approx 15\cdot 16 = 240\) преобразований вместо одного предварительного перевода 16 вершин. Это возможность для оптимизации (кэшировать мировые вершины), наблюдение по коду.
- **Box-box по закрытой форме.** Всего 15 осей по \(\approx 20\) FLOP, без аллокаций (`src/engine/collisionModule/collision3d.cpp:L140-L213`). Оценка: на порядок дешевле пути через `collideConvex` для коробок (вывод по числу операций, не замер).
- **`boxHull` на каждый вызов**: аллокация вершин и треугольников плюс `buildConvexPolyhedron` с weld \(O(V^2)\) и `std::map` рёбер (`src/engine/collisionModule/convexCollision.cpp:L23-L29`). Это самая дорогая часть пары Box-Convex.
- **Память:** `testedAxes`, `polygon`, `clipped`, `contacts` — `std::vector` без `reserve` и без арены; в горячем пути это аллокации на кучу.
- **Клиппинг.** \(O(V_f)\) на боковую плоскость, \(O(V_f \cdot E_f)\) на грань, при \(V_f, E_f \le 8\) пренебрежимо мало.
- **Что движок измеряет:** профилирующих счётчиков в `collisionModule` нет; число контактов ограничено `maximumContacts` (1024 по умолчанию, `src/engine/physicsModule/physicWorld.h:L98-L103`), а переполнение откатывает тик (`src/engine/physicsModule/physicWorld.cpp:L535-L538`). Бенчмарков узкой фазы в `testModule/` нет.

## 7. Альтернативы и современная практика

!!! abstract "Теория"
    - **SAT с Gauss-map обрезкой.** D. Gregorius, «The Separating Axis Test between Convex Polyhedra», GDC 2013: из \(E_AE_B\) пар рёбер только те дают грань суммы Минковского, чьи дуги на гауссовой сфере пересекаются; проверка пересечения дуг стоит несколько скалярных произведений. Плюс поддержка hill climbing по топологии для опорных вершин. Это принятая сегодня форма SAT для hull в игровых движках.
    - **Robust contact creation.** D. Gregorius, «Robust Contact Creation for Physics Simulations», GDC 2015: выбор четырёх точек с максимальной площадью, фильтрация по глубине.
    - **GJK и EPA.** E. Gilbert, D. Johnson, S. Keerthi, «A fast procedure for computing the distance between complex objects in three-dimensional space», IEEE J. Robotics and Automation 4(2), 1988; G. van den Bergen, «A Fast and Robust GJK Implementation for Collision Detection of Convex Objects», Journal of Graphics Tools 4(2), 1999; его же «Proximity Queries and Penetration Depth Computation on 3D Game Objects», GDC 2001. Достоинство: работает по опорной функции, не требует перечисления граней, масштабируется на квадрики и меши с тысячами вершин. Недостаток: одна точка, итерации, EPA хрупок для почти касающихся тел.
    - **Persistent manifold.** Bullet накапливает до 4 точек между кадрами и отбрасывает дальние; Box2D использует feature id и хранит накопленные импульсы для warm starting (C6.3). Решение зависит от того, нужен ли warm starting.
    - **Mass properties.** Eberly (2002), Mirtich (1996); для точных формул инерции тетраэдра F. Tonon, «Explicit exact formulas for the 3-D tetrahedron inertia tensor in terms of its vertex coordinates», J. Math. Stat. 1(1), 2004.
    - **Книги.** Ch. Ericson, *Real-Time Collision Detection*, 2005; D. Eberly, *Game Physics*, 2nd ed., 2010; для суммы Минковского M. de Berg et al., *Computational Geometry: Algorithms and Applications*, 3rd ed., 2008.

Как выбирать. SAT выгоден, когда у тел десятки граней и нужен манифолд из 4 точек без накопления; GJK/EPA выгоден для гладких или очень многогранных форм и когда порядок вершин не важен. Движок выбрал SAT, и это согласуется с его набором форм (коробки, сферы, выпуклые осколки из разрушения). Непрерывной коллизии (CCD) у него нет, поэтому от туннелирования защищают подшаги и ограничение скорости на стороне пользователя (вывод: поиска `ccd`/`sweep` в узком уровне нет, `sweep` есть только для персонажа в `src/engine/physicsModule/characterQueries.cpp:L87-L108`).

## 8. Упражнения

1. **SAT на бумаге.** Куб \(A\) с полуразмерами 0.5 в начале координат и такой же куб \(B\) с центром \((0.9, 0, 0)\), повёрнутый на 45° вокруг Z. Посчитайте \(d(\mathbf n)\) для осей \(x\), \(y\), \(z\), \(\mathbf u_1 = (\tfrac{\sqrt2}{2}, \tfrac{\sqrt2}{2}, 0)\) и двух рёберных осей. Ответ: наименьшая — ось \(x\), глубина \(\approx 0.307\). Объясните, какая вершина `vertex(b, -normal)` попадёт в `boxBox`, и сколько точек даст ту же пару через `collideConvex`: подсказка: у \(B\) две грани одинаково противоположны нормали, `min_element` берёт первую, остаются две точки на общем ребре (`:L274-L281`).
2. **Масс-свойства тетраэдра.** Для вершин \((0,0,0),(1,0,0),(0,1,0),(0,0,1)\): \(V = 1/6\), \(\boldsymbol\mu = (\tfrac14,\tfrac14,\tfrac14)\). По формуле §3.5 найдите \(\int x^2\,dV = 1/60\) и \(\int xy\,dV = 1/120\), затем \(C_{xx} = 3/80\), \(C_{xy} = -1/80\) и \(I_{xx} = 3/40\), \(I_{xy} = 1/80\) (на единицу массы). Проверьте в локальном драйвере в `testModule/` (не коммитить), подав в `cookClosedSurfaceMesh` четыре треугольника с наружной ориентацией, и сравните `mesh.inertia`.
3. **Жадный выбор четырёх точек.** Подайте в алгоритм `reduceContacts` пять точек: углы квадрата \((\pm4,\pm4)\) с глубиной 0.1 и центр \((0,0)\) с глубиной 0.3. Выполните шаги вручную (порядок точек: центр, затем углы по часовой стрелке от \((4,4)\)). Какие четыре попадут в манифолд? Сравните площадь опорного многоугольника с площадью квадрата. Как изменится ответ при другом порядке углов в списке?
4. **Коробка как Box или как Convex.** В локальном драйвере создайте мир с `Settings` по умолчанию, статический пол и стопку из трёх динамических коробок один раз с `Shape::box`, другой раз с `Shape::convex(buildConvexPolyhedron(...))` для тех же коробок (вершины и треугольники кубика). Напечатайте `manifold.count` для пары «коробка на полу» и измерьте через `PhysicWorld::step` число тиков до сна всех тел и максимальное смещение верхней коробки. Образец сборки мира: `testModule/unit/physics/main.cpp:L19-L29`. Подтверждается ли подозрение из §5.1?

## См. также

- [Коллизии: формы, narrow phase, hull cooking](../../engine/simulation/collision.md), разделы 5-6
- [3D физика (PhysicWorld)](../../engine/simulation/physics3d.md), раздел 4.4
- [2D физика (World2D)](../../engine/simulation/physics2d.md)
- [Разрушение](../../engine/simulation/destruction.md): использует тот же cooker и клиппинг
- Соседние уроки: [Интеграторы (C6.1)](integrators.md), [Разрешение контактов (C6.3)](contact-resolution.md), [Joints (C6.4)](joints.md), [Фрактура](fracture.md)
