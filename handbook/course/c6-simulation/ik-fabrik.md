---
title: "C6.10 IK: FABRIK и look-at"
description: "Обратная кинематика, FABRIK, двухзвенный решатель, look-at и модификаторы позы в IkigaiEngine"
verified_at: ebeca4c9
---

# C6.10 IK: FABRIK и look-at

В C6.8 поза превращалась в матрицы костей прямым ходом (FK): углы суставов известны, положение кисти получается вычислением. Обратная кинематика (IK) решает обратную задачу: положение кисти задано, нужно найти углы. Урок разбирает три семейства решателей, выводит FABRIK и сопоставляет вывод с кодом `IK::solve`. Страница движка: [Скелетная анимация и скиннинг](../../engine/simulation/animation.md) (раздел про позу и IK).

Предпосылки: C0.3 (кватернионы), C6.8 (FK и глобальные матрицы).

## 1. Задача

FK даёт позу из анимации, но анимация не знает о мире. Типичные случаи, где её нужно подправить на лету:

- **Стопы на неровной земле.** Клип ходьбы рассчитан на плоский пол. Ступня должна встать на ступеньку, и колено при этом согнуться иначе.
- **Рука к предмету.** Кисть тянется к ручке двери или оружию в точке, известной только во время игры.
- **Взгляд.** Голова и шея поворачиваются к цели в пределах разумных углов.

Формально: цепочка из \(n\) суставов с длинами костей \(d_1,\dots,d_{n-1}\), корень закреплён в точке \(\mathbf b\), конечный эффектор (end effector) \(\mathbf e(\boldsymbol\theta)\) зависит от углов \(\boldsymbol\theta\). Нужно найти \(\boldsymbol\theta\), при которых \(\mathbf e(\boldsymbol\theta)=\mathbf t\), где \(\mathbf t\) — цель. Задача в общем случае недоопределена (много решений, например при вращении локтя вокруг оси плечо-кисть) или не имеет решений (цель дальше суммарной длины).

Модификаторы позы передают цели решателю `IK::solve`. Тот же интерфейс используют коррекция шага
в motion matching и удержание равновесия при активном ragdoll.
`src/engine/coreModule/ecs/components/poseModifiers.cpp:L323-L346`,
`src/engine/skeletalModule/motionProfile.cpp:L550-L580`,
`src/engine/ragdollModule/ragdollBalance.cpp:L332-L343`.

## 2. Базовые понятия

- **Цепочка (chain)** — путь суставов от корня цепи до эффектора. Длины костей \(d_i=\lVert \mathbf p_{i+1}-\mathbf p_i\rVert\) в жёстком скелете постоянны.
- **Конечный эффектор** — последний сустав цепочки (кисть, стопа).
- **Достижимость** — цель достижима, если \(\lVert\mathbf t-\mathbf b\rVert\le\sum_i d_i\) (и не ближе нижней границы, если у суставов есть ограничения).
- **Якобиан** \(J=\partial\mathbf e/\partial\boldsymbol\theta\) — матрица влияния малого поворота каждого сустава на смещение эффектора.
- **Ограничения суставов (joint limits)** — допустимые диапазоны углов: колено не гнётся назад, шея не крутится на 360 градусов.
- **Аналитический IK** — формула для частного случая, например двухзвенная цепь (бедро-голень) по теореме косинусов.
- **Итеративный IK** — приближения, пока ошибка не станет меньше допуска или не кончится бюджет итераций.

## 3. Математика

### 3.1 Три семейства итеративных решателей

**CCD (cyclic coordinate descent).** Проходим суставы от эффектора к корню. Для сустава \(\mathbf p_j\) поворачиваем его так, чтобы вектор \(\mathbf e-\mathbf p_j\) совпал по направлению с \(\mathbf t-\mathbf p_j\). Угол и ось: \(\cos\alpha=\hat{\mathbf u}\cdot\hat{\mathbf v}\), ось \(\hat{\mathbf u}\times\hat{\mathbf v}\). Просто и устойчиво, но дальние от корня суставы поворачиваются больше всех и цепь получается «скрюченной».

**Якобиан.** Линеаризуем \(\mathbf e(\boldsymbol\theta+\Delta\boldsymbol\theta)\approx\mathbf e+J\Delta\boldsymbol\theta\) и решаем \(J\Delta\boldsymbol\theta=\mathbf t-\mathbf e\). Для вращающего сустава \(j\) с осью \(\hat{\mathbf a}_j\) столбец \(J_j=\hat{\mathbf a}_j\times(\mathbf e-\mathbf p_j)\). Решение через псевдообратную \(\Delta\boldsymbol\theta=J^{+}(\mathbf t-\mathbf e)\) неустойчиво около сингулярностей (рука выпрямлена), поэтому используют демпфированный метод наименьших квадратов (damped least squares):

\[
\Delta\boldsymbol\theta=J^{T}\bigl(JJ^{T}+\lambda^{2}I\bigr)^{-1}(\mathbf t-\mathbf e),
\]

где \(\lambda\) — коэффициент демпфирования. Обращается матрица 3×3, но нужно собирать \(J\) и делать несколько шагов с контролем длины шага.

**FABRIK (Forward And Backward Reaching Inverse Kinematics).** Работает не с углами, а с **позициями** суставов. Идея: длина кости — ограничение «точка на сфере вокруг соседней точки». Две точки можно сдвинуть так, чтобы длина восстановилась, не трогая углов.

!!! abstract "Теория"
    CCD: L.-C. T. Wang, C. C. Chen, "A combined optimization method for solving the inverse kinematics problems of mechanical manipulators", IEEE Transactions on Robotics and Automation 7(4), 1991. Игровое применение: J. Lander, "Making Kine More Flexible", Game Developer Magazine, November 1998. Якобиан и демпфирование: S. R. Buss, "Introduction to Inverse Kinematics with Jacobian Transpose, Pseudoinverse and Damped Least Squares methods", 2004 (обзор Калифорнийского университета в Сан-Диего); Y. Nakamura, H. Hanafusa, "Inverse kinematic solutions with singularity robustness for robot manipulator control", Journal of Dynamic Systems, Measurement, and Control 108, 1986. FABRIK: A. Aristidou, J. Lasenby, "FABRIK: A fast, iterative solver for the Inverse Kinematics problem", Graphical Models 73(5), 2011, pp. 243-260. Обзор: A. Aristidou, J. Lasenby, Y. Chrysanthou, A. Shamir, "Inverse Kinematics Techniques in Computer Graphics: A Survey", Computer Graphics Forum 37(6), 2018.

### 3.2 Вывод проходов FABRIK

Пусть позиции суставов \(\mathbf p_0,\dots,\mathbf p_m\) (корень \(\mathbf p_0=\mathbf b\), эффектор \(\mathbf p_m\)), длины \(d_i=\lVert\mathbf p_{i+1}-\mathbf p_i\rVert\) зафиксированы. Нужно \(\mathbf p_m=\mathbf t\), \(\mathbf p_0=\mathbf b\) и все длины сохранены.

Ограничения конфликтуют, поэтому по очереди выполняем часть из них, а остальное восстанавливаем.

**Backward (от эффектора к корню).** Ставим эффектор в цель: \(\mathbf p'_m=\mathbf t\). Теперь длина кости \((m-1,m)\) нарушена. Ближайшая к старому \(\mathbf p_{m-1}\) точка, удовлетворяющая \(\lVert\mathbf p'_{m-1}-\mathbf p'_m\rVert=d_{m-1}\), лежит на луче от \(\mathbf p'_m\) к \(\mathbf p_{m-1}\) (проекция точки на сферу вокруг центра — шаг вдоль радиуса):

\[
\mathbf p'_{i}=\mathbf p'_{i+1}+d_i\,\frac{\mathbf p_i-\mathbf p'_{i+1}}{\lVert\mathbf p_i-\mathbf p'_{i+1}\rVert},\qquad i=m-1,\dots,0 .
\]

Все длины верны, эффектор в цели, но корень уехал: \(\mathbf p'_0\ne\mathbf b\).

**Forward (от корня к эффектору).** Возвращаем корень: \(\mathbf p''_0=\mathbf b\), и по цепочке

\[
\mathbf p''_{i+1}=\mathbf p''_i+d_i\,\frac{\mathbf p'_{i+1}-\mathbf p''_i}{\lVert\mathbf p'_{i+1}-\mathbf p''_i\rVert},\qquad i=0,\dots,m-1 .
\]

Длины и корень верны, а эффектор может чуть не дойти до цели. Повторяем пару проходов, пока ошибка \(\lVert\mathbf p''_m-\mathbf t\rVert\) не станет мала. Каждая операция — проекция на допустимое множество одной связи: на сферу радиуса \(d_i\) вокруг соседа. Поэтому итерация состоит из дешёвых шагов (одна нормировка вектора), без якобианов и тригонометрии.

**Пример (проверен вручную).** Корень \((0,0)\), \(d_0=d_1=1\), стартовая поза \(\mathbf p=((0,0),(1,0),(2,0))\), цель \(\mathbf t=(1,1)\) (расстояние 1.41 меньше 2, достижима). Backward: \(\mathbf p'_2=(1,1)\); \(\mathbf p_1-\mathbf p'_2=(0,-1)\), поэтому \(\mathbf p'_1=(1,0)\); \(\mathbf p_0-\mathbf p'_1=(-1,0)\), поэтому \(\mathbf p'_0=(0,0)\). Forward: \(\mathbf p''_0=(0,0)\), \(\mathbf p''_1=(1,0)\), \(\mathbf p''_2=(1,0)+(0,1)=(1,1)\). Цель достигнута за одну итерацию.

**Недостижимая цель.** Если \(\lVert\mathbf t-\mathbf b\rVert>\sum d_i\), точки выстраиваются в луч. Проверим, что прямая цепь \(\mathbf p_i=\mathbf b+\bigl(\sum_{k<i}d_k\bigr)\mathbf u\), \(\mathbf u=(\mathbf t-\mathbf b)/\lVert\mathbf t-\mathbf b\rVert\), является неподвижной точкой пары проходов. В backward вектор \(\mathbf p_{m-1}-\mathbf t\) направлен против \(\mathbf u\), поэтому \(\mathbf p'_i=\mathbf t-\bigl(\sum_{k\ge i}d_k\bigr)\mathbf u\): цепь лежит на том же луче. Так как \(\lVert\mathbf t-\mathbf b\rVert>\sum d_k\), все \(\mathbf p'_i\) для \(i\ge1\) лежат на луче дальше корня и вектор \(\mathbf p'_{i+1}-\mathbf p''_i\) в forward сонаправлен с \(\mathbf u\); получаем исходную цепь. Это согласуется с ожидаемым поведением: рука тянется в сторону цели полностью выпрямленной.

!!! info "Вывод"
    Строгого доказательства монотонного убывания ошибки в этом уроке нет: в статье сходимость показана экспериментально, обычно за 2-10 итераций. На практике используют ограничение числа итераций и допуск ошибки.

### 3.3 Ограничения суставов

Чистый FABRIK оперирует позициями, а у суставов есть ориентации и допустимые диапазоны. Ограничение вводят в проходах: после вычисления направления кости \(\hat{\mathbf d}_i\) проверяют его угол с осью родителя, и если угол больше допустимого \(\alpha_{max}\), направление проецируют на границу конуса. Скручивание (twist) вокруг оси кости позициями не определяется, поэтому для него нужны дополнительные данные.

!!! abstract "Теория"
    A. Aristidou, Y. Chrysanthou, J. Lasenby, "Extending FABRIK with model constraints", Computer Animation and Virtual Worlds 27(1), 2016: ограничения по ориентации и конусам суставов, учёт скручивания.

### 3.4 Из позиций в повороты

Решатель выдаёт новые позиции. Для скиннинга нужны повороты суставов. Для каждой кости берут старое направление \(\hat{\mathbf u}\) и новое \(\hat{\mathbf v}\) и ищут кратчайший поворот \(\hat{\mathbf u}\to\hat{\mathbf v}\). Ось \(\mathbf n=\hat{\mathbf u}\times\hat{\mathbf v}/\sin\theta\), угол \(\cos\theta=\hat{\mathbf u}\cdot\hat{\mathbf v}\), кватернион \(q=(\mathbf n\sin\frac\theta2,\cos\frac\theta2)\) в порядке \((x,y,z,w)\). Тригонометрию можно убрать. Рассмотрим ненормированный кватернион

\[
\tilde q=\bigl(\hat{\mathbf u}\times\hat{\mathbf v},\ 1+\hat{\mathbf u}\cdot\hat{\mathbf v}\bigr)=\bigl(\mathbf n\sin\theta,\ 1+\cos\theta\bigr)=2\cos\tfrac\theta2\,\bigl(\mathbf n\sin\tfrac\theta2,\ \cos\tfrac\theta2\bigr),
\]

где использованы \(\sin\theta=2\sin\frac\theta2\cos\frac\theta2\) и \(1+\cos\theta=2\cos^2\frac\theta2\). Значит достаточно нормировать \(\tilde q\). Вырожденный случай \(\hat{\mathbf u}=-\hat{\mathbf v}\): векторная часть и \(w\) равны нулю, берут произвольную перпендикулярную ось и поворот на 180 градусов.

!!! abstract "Теория"
    S. Melax, "The Shortest Arc Quaternion", Game Programming Gems 1, 2000. Полученный поворот применяют как коррекцию в мировом пространстве: \(R_{new}=\Delta R\cdot R_{old}\), затем из новых мировых поворотов восстанавливают локальные, умножая на обратную матрицу родителя.

### 3.5 Look-at

Look-at — вырожденный IK из одного сустава: повернуть кость так, чтобы её передняя ось \(\hat{\mathbf f}\) смотрела на цель, ограничив угол \(\alpha\le\alpha_{max}\). Ось и угол берутся из векторного и скалярного произведений \(\hat{\mathbf f}\) и направления на цель \(\hat{\mathbf g}\), а угол обрезается: \(\alpha=\min(\arccos(\hat{\mathbf f}\cdot\hat{\mathbf g}),\alpha_{max})\).

## 4. Алгоритм по шагам

```text
solve(chain, local, global, target):
  m = размер(chain) - 1
  P[k] = позиция(global[chain[k]]) для k = 0..m
  d[k] = |P[k] - P[k+1]| для k = 0..m-1
  reach = сумма d[k]
  если цель на границе или дальше, вытянуть цепь к ней
  иначе повторить не более min(N, 64) раз:
    backward: P[m] = target, восстановить длины от конца к началу
    forward: P[0] = исходный корень, восстановить длины от начала к концу
    если |P[m] - target| <= 0.0001 * reach, завершить
  для каждой кости вычислить поправку в пространстве родителя
  смешать локальные повороты и пересчитать затронутые ветви
```

```mermaid
flowchart LR
    s["исходные позиции суставов"] --> b["backward: эффектор в цель, длины назад"]
    b --> f["forward: корень на место, длины вперёд"]
    f --> c{"Достигнут допуск или исчерпан бюджет?"}
    c -->|нет| b
    c -->|да| r["позиции -> повороты (shortest arc)"]
    r --> g["пересчёт матриц потомков"]
```

## 5. Как это сделано в IkigaiEngine

### 5.1 От компонента до решателя

В `SkeletalStateGraphComponent` модификаторы применяются к обновлённой позе после поиска движения
и динамики тела. При подготовке модификатора проверяются имена, типы слотов и порядок суставов.
`Mode` выбирает `Fabrik`, `TwoBone` или `LookAt`. Поле `Weight` умножается на значения
`WeightParameter` и `WeightCurve`, если они заданы. Итоговый вес ограничивается диапазоном от 0 до 1.
`src/engine/coreModule/ecs/components/skeletalStateGraphComponent.cpp:L295-L303`,
`src/engine/coreModule/ecs/components/poseModifiers.cpp:L37-L108`,
`src/engine/coreModule/ecs/components/poseModifiers.cpp:L143-L161`.

Позиции `Goal` заданы в пространстве модели. Ось прицеливания `axis` локальна относительно сустава.
Модификатор переводит мировые точки `Target` и `Pole` через обратную матрицу модели. При постановке
стопы он может получить цель лучом в физическом мире.
`src/engine/skeletalModule/poseIK.h:L7-L20`,
`src/engine/coreModule/ecs/components/poseModifiers.cpp:L205-L214`,
`src/engine/coreModule/ecs/components/poseModifiers.cpp:L245-L264`.

### 5.2 Цепочка и длины

`resolveChain` идёт от конца к началу по `parentIndex` и разворачивает список. Если начальный
сустав не является предком конечного, возвращается пустой список.
`src/engine/skeletalModule/poseIK.cpp:L80-L97`.

!!! info "Вывод"
    Пусть индексы плеча, локтя и запястья равны 2, 5 и 8. Если у запястья родитель 5,
    а у локтя 2, цепочка будет `[2, 5, 8]`. Промежуточные индексы могут принадлежать другой ветви.

Решатель проверяет длину цепочки, соответствие позы скелету и связь соседних суставов.
Для каждой кости вычисляется длина в текущей позе. Нулевая длина останавливает расчёт.
`src/engine/skeletalModule/poseIK.cpp:L125-L149`.

`src/engine/skeletalModule/poseIK.cpp:L140-L148`

```cpp
		positions[i] = global.transforms[index] * Vec {};
		if (i) {
			lengths[i - 1] = Vec::Length(positions[i] - positions[i - 1]);
			if (!(lengths[i - 1] > epsilon)) {
				return;
			}
			reach += lengths[i - 1];
		}
	}
```

### 5.3 Проходы backward и forward

При расстоянии до цели не меньше суммы длин движок сразу выстраивает цепочку вдоль луча.
Если прямая цепочка должна сложиться на той же оси, решатель слегка смещает первый внутренний
сустав поперёк направления. Величина смещения равна одному проценту длины цепи.
`src/engine/skeletalModule/poseIK.cpp:L51-L63`.

`src/engine/skeletalModule/poseIK.cpp:L64-L76`

```cpp
		for (uint32_t step = 0; step < std::min(goal.iterations, 64u); ++step) {
			points.back() = goal.target;
			for (size_t i = points.size() - 1; i > 0; --i) {
				points[i - 1] = points[i] - normalized(points[i] - points[i - 1], forward) * lengths[i - 1];
			}
			points.front() = origin;
			for (size_t i = 1; i < points.size(); ++i) {
				points[i] = points[i - 1] + normalized(points[i] - points[i - 1], forward) * lengths[i - 1];
			}
			if (Vec::Length(points.back() - goal.target) <= reach * .0001f) {
				break;
			}
		}
```

`normalized` при нулевой длине возвращает запасное направление. `Goal::iterations` по умолчанию
равно 16. Даже при большем значении выполняется максимум 64 итерации. Допуск зависит от длины
цепочки. Для руки длиной 0,8 м он равен 0,08 мм.
`src/engine/skeletalModule/poseIK.cpp:L13-L16`,
`src/engine/skeletalModule/poseIK.cpp:L64-L76`,
`src/engine/skeletalModule/poseIK.h:L10-L20`.

!!! info "Вывод"
    При совпадении двух точек запасное направление сохраняет длину кости. При этом выбор
    направления может изменить сторону сгиба. Для локтя или колена удобно задавать `Pole`
    в аналитическом двухзвенном решателе.

### 5.4 Из позиций в повороты

В `arc` нормированные направления дают скалярное произведение, ограниченное диапазоном
от −1 до 1. Максимальный угол задан в градусах. При противоположных направлениях ось
строится через перпендикуляр. Кватернион записывается в порядке XYZW.
`src/engine/skeletalModule/poseIK.cpp:L13-L32`.

`src/engine/skeletalModule/poseIK.cpp:L24-L31`

```cpp
		const float dot = std::clamp(Vec::Dot(from, to), -1.f, 1.f);
		if (dot >= 1.f || Vec::Dot(from, from) < epsilon) {
			return Quat::Identity;
		}
		const Vec axis = normalized(Vec::Cross(from, to), perpendicular(from));
		const float half = .5f * std::min(std::acos(dot), MATH::TO_RADIANS(std::clamp(maxDegrees, 0.f, 180.f)));
		const Vec imaginary = axis * std::sin(half);
		return { imaginary.x, imaginary.y, imaginary.z, std::cos(half) };
```

Для каждой кости целевое направление переводится в пространство родителя через обратную
матрицу с нулевой однородной координатой. Движок сначала строит цепочку с полной поправкой.
Локальный поворот для выдачи смешивается отдельно через `Slerp` с единичным кватернионом.
`src/engine/skeletalModule/poseIK.cpp:L33-L36`,
`src/engine/skeletalModule/poseIK.cpp:L157-L187`.

!!! info "Вывод"
    При весе 0,5 ребёнок должен получить половину собственной поправки. Если рассчитывать её
    относительно уже частично повёрнутого родителя, ребёнок начнёт компенсировать остаточную
    ошибку родителя. Раздельные расчёт и смешивание устраняют эту зависимость.

При `preserveTipRotation` решатель компенсирует изменение ориентации последнего сустава.
Затем он пересчитывает глобальные матрицы всех затронутых потомков, включая боковые ветви.
`src/engine/skeletalModule/poseIK.cpp:L189-L203`.

### 5.5 Look-at и двухзвенный IK

Для `LookAt` цепочка состоит из одного сустава. Решатель поворачивает локальную ось `axis`
в сторону вектора `goal.target - points[i]`. Поэтому цель задаётся точкой в модели.
`src/engine/skeletalModule/poseIK.cpp:L125-L130`,
`src/engine/skeletalModule/poseIK.cpp:L166-L180`.

Для `TwoBone` заданы три сустава. Пусть \(a\) и \(b\) — длины костей, \(d\) — расстояние
до цели, ограниченное диапазоном от \(\max(10^{-6},|a-b|)\) до \(a+b\). Координата колена
вдоль направления к цели равна \(x\). По теореме Пифагора поперечная координата \(y\)
удовлетворяет двум равенствам.

\[
x^2+y^2=a^2,\qquad (d-x)^2+y^2=b^2.
\]

Вычитая второе равенство из первого, получаем \(2dx-d^2=a^2-b^2\).
Значит, \(x=(a^2-b^2+d^2)/(2d)\), а \(y=\sqrt{\max(0,a^2-x^2)}\).
Направление сгиба задаётся проекцией `pole` на плоскость поперёк оси к цели.
При отсутствии `pole` используется исходное положение среднего сустава.
`src/engine/skeletalModule/poseIK.cpp:L37-L50`.

### 5.6 Как проверить настройки

При `FootPlacement` сравните мировую позицию стопы с точкой попадания луча и прибавкой
`SoleOffset`. Попадание с нормалью, у которой \(n_y<0.7\), отвергается. При `Lock`
модификатор запоминает мировую точку. Если стопа отрывается слишком поздно, проверьте,
когда сбрасывается `Lock` и какой вес даёт `WeightCurve`.
`src/engine/coreModule/ecs/components/poseModifiers.cpp:L152-L161`,
`src/engine/coreModule/ecs/components/poseModifiers.cpp:L191-L212`,
`src/engine/coreModule/ecs/components/poseModifiers.cpp:L245-L264`.

Обёртка `AnimFabrikIK` переводит мировую цель в пространство модели и передаёт цепочку
в общий решатель. `AnimLookAtIK` передаёт одно звено и цель в модели. В обоих случаях
`Pose*` равен `nullptr`, поэтому результат читается из матриц.
`src/engine/skeletalModule/animFabrikIK.cpp:L9-L25`,
`src/engine/skeletalModule/animationLookatIK.cpp:L9-L24`.

## 6. Стоимость

**FABRIK.** Для \(m\) костей и \(N\) итераций позиционные проходы требуют \(O(Nm)\) операций. После них выполняются до \(m\) обращений матрицы родителя и обход оставшихся суставов. При \(J\) суставах в скелете верхняя оценка для решателя \(O(Nm+J)\). Временные массивы имеют ёмкость `MAXBONES = 128`. `src/engine/skeletalModule/poseIK.cpp:L132-L154`, `src/engine/skeletalModule/poseIK.cpp:L166-L203`, `src/engine/skeletalModule/animation.h:L9`.

**CCD.** Один обход — \(O(m)\) поворотов, каждый требует пересчёта положения эффектора по оставшейся цепи, то есть \(O(m^2)\) на проход при наивной реализации.

**Якобиан.** Построение \(J\) стоит \(O(m)\) на итерацию, обращение матрицы 3×3 — константа; зато сходимость требует контроля шага и учёта сингулярностей.

!!! info "Вывод"
    Для трёх костей и 16 итераций достаточно не более 96 перестановок точек. При недостижимой цели решатель выстраивает три точки за один проход. Это оценки по коду.

## 7. Альтернативы и современная практика

!!! abstract "Теория"
    - **Аналитический двухзвенный IK.** Для бедро-голень и плечо-предплечье угол сгиба находят по теореме косинусов: \(\cos\gamma=(a^2+b^2-c^2)/(2ab)\), где \(a,b\) — длины костей, \(c\) — расстояние до цели; плоскость задаёт целевая «полюсная» (pole) точка колена. Работает без итераций; в Unreal Engine есть узел Two Bone IK, в Unity Animation Rigging есть Two Bone IK Constraint.
    - **FABRIK-цепочки с ограничениями** (Aristidou et al., 2016) для щупалец, позвоночника и хвостов.
    - **Full-body IK и control rig.** Совместное решение для нескольких эффекторов с приоритетами (стопы, кисти, взгляд). Используется в движках с процедурной анимацией (Unreal Control Rig, Full Body IK).
    - **Физический IK.** Ragdoll и position based dynamics решают ту же задачу как систему связей (см. [Ragdoll](../../engine/simulation/ragdoll.md) и урок про XPBD): FABRIK родственен одному шагу PBD по ограничениям расстояния между соседними точками.
    - **Learning-based IK.** Нейросетевые решатели поз по малому числу эффекторов; для игровой практики пока редки.

Как выбирать. Для ног и рук с известной плоскостью сгиба аналитический двухзвенный IK быстрее и предсказуемее. FABRIK подходит для длинных цепей (позвоночник, хвост, щупальца), где важна скорость и простота. Якобиан нужен, когда есть жёсткие ограничения и несколько эффекторов.

## 8. Упражнения

1. **Одна итерация на бумаге.** Для корня \((0,0)\), \(d_0=1\), \(d_1=1.5\), стартовой позы \(((0,0),(1,0),(2.5,0))\) и цели \((0.5,1.2)\) выполните backward и forward. Достигнута ли цель за одну итерацию? Сколько итераций понадобится до ошибки меньше 0.01 (оцените)?
2. **Недостижимая цель.** Для трёх костей длиной 1 и цели \((5,0)\) вычислите конечную ошибку. Сколько итераций требуется при такой цели?
3. **Ось поворота.** Для \(\hat{\mathbf u}=(1,0,0)\), \(\hat{\mathbf v}=(0,0,1)\) найдите ось и кватернион `arc`. Повторите при `maxAngle = 45`. Как изменится результат при половинном весе?
4. **Эксперимент в `testModule/`.** Постройте цепочку из четырёх суставов. Вызовите `IK::solve` с `Solver::Fabrik`, доступной целью вне исходной оси и `iterations` от 1 до 16. Для каждого запуска восстановите начальную позу и матрицы. Сравните ошибку эффектора с допуском из 5.3.

## См. также

- Страницы движка: [Скелетная анимация и скиннинг](../../engine/simulation/animation.md), [Граф состояний анимации](../../engine/simulation/animation-graph.md), [Ragdoll](../../engine/simulation/ragdoll.md).
- Уроки: [Кватернионы и slerp](../c0-math/quaternions.md), [Скелетная анимация и skinning](skinning.md), [Анимационные графы](animation-graphs.md), [XPBD](xpbd.md).
