---
title: "C0.3 Кватернионы и slerp"
description: "Группа вращений, axis-angle, алгебра кватернионов и двойное накрытие; вывод матрицы поворота и обратного перехода (Shepperd), slerp против nlerp, углы Эйлера и gimbal lock, порядок компонент (x,y,z,w) в IkigaiEngine и интегрирование ориентации первым порядком"
verified_at: 8759b97a
---

# C0.3 Кватернионы и slerp

В уроках C0.1 и C0.2 вращение было блоком 3x3 внутри матрицы 4x4. Этот урок объясняет, почему движок хранит ориентацию не матрицей, а четырьмя числами `Quaternion{x, y, z, w}`, как из них получить матрицу и обратно, и как интерполировать вращения. По дороге разберём несколько мест в коде движка, где порядок компонент или знак легко перепутать. Справочник по типам: [Математическая библиотека](../../engine/foundation/math.md).

Предпосылки: скалярное и векторное произведения, матрица как набор образов базисных векторов (C0.1).

## 1. Задача

Ориентация есть у каждого `Transform`, у каждого сустава скелета и у каждого твёрдого тела. С ней делают четыре вещи:

1. **Композиция.** Нужно получить «родитель, затем ребёнок» и «старая ориентация плюс приращение за шаг физики».
2. **Применение к вектору.** Сюда относятся направление взгляда камеры, нормали и точки меша.
3. **Интерполяция.** Это промежуточные кадры между ключами клипа, смешивание поз и сглаживание между шагами физики.
4. **Редактирование человеком.** Дизайнеру нужны три «понятных» угла в инспекторе.

Матрица 3x3 хранит 9 чисел при 3 степенях свободы. Линейная интерполяция двух матриц поворота не даёт матрицу поворота (строки укорачиваются и перестают быть ортогональными). После многих умножений матрица «расползается», и её приходится ортогонализовать (Грам — Шмидт). Углы Эйлера компактны, но композиция в них не выражается, а в некоторых положениях теряется степень свободы (gimbal lock, §3.7). Кватернион — компромисс: 4 числа, одно ограничение \(|q|=1\), дешёвая композиция, корректная интерполяция по дуге, и восстановить единичную длину проще, чем ортогональность.

## 2. Базовые понятия

- **Группа вращений SO(3)** — матрицы \(R\) с \(R^{T}R=I\) и \(\det R = 1\). Композиция — умножение, обратный элемент — транспонирование. Группа некоммутативна: повернуть на 90° вокруг X, затем вокруг Y — не то же самое, что в обратном порядке.
- **Теорема Эйлера о вращении**: любой \(R\in SO(3)\) — поворот на угол \(\theta\) вокруг некоторой единичной оси \(\mathbf n\). Отсюда представление **axis-angle** \((\mathbf n,\theta)\) и **вектор вращения** \(\boldsymbol\phi=\theta\mathbf n\) (три числа). У вектора вращения есть особенность при \(\theta=\pi\): \(\boldsymbol\phi\) и \(-\boldsymbol\phi\) задают один и тот же поворот.
- **Кватернион** \(q = w + xi + yj + zk\), где \(i^2=j^2=k^2=ijk=-1\). Удобная запись — пара «скаляр и вектор»: \(q=(w,\mathbf u)\), \(\mathbf u=(x,y,z)\).
- **Единичные кватернионы** образуют трёхмерную сферу \(S^3\subset\mathbb R^4\). Именно они кодируют вращения.
- **Двойное накрытие.** Кватернионы \(q\) и \(-q\) задают одно и то же вращение. Отображение \(S^3\to SO(3)\) переводит две точки в одну (§3.3).
- **Порядок компонент в памяти.** В IkigaiEngine поля идут как `x, y, z, w`, по умолчанию \((0,0,0,1)\) (`src/engine/mathModule/math.h:L2350-L2354`). Конструктор с четырьмя аргументами принимает их **в том же порядке** (`src/engine/mathModule/math.h:L2360-L2364`), а `Identity` равен `Quaternion(0, 0, 0, 1)` (`src/engine/mathModule/math.h:L2936`). Так же устроены glTF, Unity и DirectXMath. В Eigen и в классическом glm конструктор принимает `(w, x, y, z)`, и при переносе кода между библиотеками на этом спотыкаются (см. §5.6).

## 3. Математика

### 3.1 Произведение Гамильтона

Перемножим \(q_1=(w_1,\mathbf u_1)\) и \(q_2=(w_2,\mathbf u_2)\), раскрыв скобки по правилам \(ij=k,\ jk=i,\ ki=j,\ ji=-k\) и т. д.:

\[
q_1q_2=\bigl(w_1w_2-\mathbf u_1\cdot\mathbf u_2,\;\; w_1\mathbf u_2+w_2\mathbf u_1+\mathbf u_1\times\mathbf u_2\bigr).
\]

Член \(\mathbf u_1\times\mathbf u_2\) и делает произведение некоммутативным. Сопряжение: \(\bar q=(w,-\mathbf u)\). Норма: \(|q|^2=q\bar q=w^2+|\mathbf u|^2\). Норма мультипликативна: \(|q_1q_2|=|q_1||q_2|\), поэтому произведение единичных кватернионов остаётся единичным. Обратный кватернион: \(q^{-1}=\bar q/|q|^2\); для единичного \(q^{-1}=\bar q\).

### 3.2 Вращение вектора: откуда половина угла

Вектор \(\mathbf v\) записывается как чистый кватернион \(p=(0,\mathbf v)\). Утверждается, что

\[
q=\bigl(\cos\tfrac\theta2,\ \mathbf n\sin\tfrac\theta2\bigr),\qquad p' = q\,p\,\bar q
\]

поворачивает \(\mathbf v\) на угол \(\theta\) вокруг \(\mathbf n\). Обозначим \(c=\cos\frac\theta2\), \(s=\sin\frac\theta2\) и разложим \(\mathbf v=\mathbf v_\parallel+\mathbf v_\perp\) относительно \(\mathbf n\).

- **Параллельная часть.** \((0,\mathbf v_\parallel)\) коммутирует с \(q\), так как \(\mathbf n\times\mathbf v_\parallel=0\). Значит, \(q\,\mathbf v_\parallel\,\bar q = \mathbf v_\parallel q\bar q=\mathbf v_\parallel\): ось неподвижна.
- **Перпендикулярная часть.** По формуле §3.1 \(q(0,\mathbf v_\perp)=(0,\ c\mathbf v_\perp+s\,\mathbf n\times\mathbf v_\perp)\) и \((0,\mathbf v_\perp)\bar q=(0,\ c\mathbf v_\perp+s\,\mathbf n\times\mathbf v_\perp)\): скалярные части равны \(-s\,\mathbf n\cdot\mathbf v_\perp=0\). Итак, \(\mathbf v_\perp\bar q=q\mathbf v_\perp\), откуда \(q\mathbf v_\perp\bar q=q^2\mathbf v_\perp\). При этом \(q^2=(\cos\theta,\ \mathbf n\sin\theta)\), и \(q^2\mathbf v_\perp=(0,\ \cos\theta\,\mathbf v_\perp+\sin\theta\,\mathbf n\times\mathbf v_\perp)\). Это поворот на **полный** угол \(\theta\) в плоскости, перпендикулярной \(\mathbf n\).

Половина угла появляется потому, что \(q\) действует на вектор дважды: слева и справа (через \(\bar q\)).

### 3.3 Двойное накрытие

Подставим \(-q\): \((-q)p(-\bar q)=qp\bar q\). Знак сокращается, поэтому \(q\) и \(-q\) — одно вращение. Геометрически \(-q=(\cos\frac{\theta+2\pi}{2},\ \mathbf n\sin\frac{\theta+2\pi}{2})\), то есть это «тот же поворот плюс полный оборот». Практические следствия:

- Сравнивать ориентации через `==` бессмысленно. Мерой близости служит \(|q_1\cdot q_2|\) (модуль 4D-скалярного произведения).
- Интерполяция от \(q_0\) к \(q_1\) и от \(q_0\) к \(-q_1\) идёт разными путями: одна дуга короче \(180^\circ\) вращения, другая длиннее (§3.6).

### 3.4 Быстрое вращение вектора

Раскроем \(q p\bar q\) при \(q=(w,\mathbf u)\), \(|q|=1\) по формуле §3.1 и тождеству \(\mathbf u\times(\mathbf u\times\mathbf v)=\mathbf u(\mathbf u\cdot\mathbf v)-\mathbf v|\mathbf u|^2\):

\[
\mathbf v'=(w^2-|\mathbf u|^2)\mathbf v+2(\mathbf u\cdot\mathbf v)\mathbf u+2w(\mathbf u\times\mathbf v)
=\mathbf v+2w(\mathbf u\times\mathbf v)+2\,\mathbf u\times(\mathbf u\times\mathbf v).
\]

Во втором равенстве использовано \(w^2+|\mathbf u|^2=1\). Если ввести \(\mathbf t=2(\mathbf u\times\mathbf v)\), получится \(\mathbf v'=\mathbf v+w\mathbf t+\mathbf u\times\mathbf t\): два векторных произведения, примерно 15 умножений. Для сравнения, полное \(qp\bar q\) требует около 28.

### 3.5 Кватернион в матрицу и обратно

**Вывод матрицы.** Первое выражение из §3.4 линейно по \(\mathbf v\). Запишем его через внешнее произведение \(\mathbf u\mathbf u^T\) и матрицу векторного произведения \([\mathbf u]_\times\):

\[
R=(w^2-|\mathbf u|^2)I+2\mathbf u\mathbf u^{T}+2w[\mathbf u]_\times,\qquad
[\mathbf u]_\times=\begin{pmatrix}0&-z&y\\ z&0&-x\\ -y&x&0\end{pmatrix}.
\]

При \(|q|=1\) коэффициент \(w^2-|\mathbf u|^2=1-2(x^2+y^2+z^2)\). Поэлементно:

\[
R=\begin{pmatrix}
1-2(y^2+z^2) & 2(xy-wz) & 2(xz+wy)\\
2(xy+wz) & 1-2(x^2+z^2) & 2(yz-wx)\\
2(xz-wy) & 2(yz+wx) & 1-2(x^2+y^2)
\end{pmatrix}.
\]

**Обратный переход.** Из этой матрицы прочитаем четыре комбинации:

\[
\operatorname{tr}R = 4w^2-1,\qquad 1+R_{00}-R_{11}-R_{22}=4x^2\ \ (\text{и циклически для }y,z),
\]
\[
R_{21}-R_{12}=4wx,\quad R_{02}-R_{20}=4wy,\quad R_{10}-R_{01}=4wz,\qquad
R_{01}+R_{10}=4xy,\quad R_{02}+R_{20}=4xz,\quad R_{12}+R_{21}=4yz.
\]

Наивный путь — \(w=\frac12\sqrt{1+\operatorname{tr}R}\), а остальные компоненты получить делением антисимметричных разностей на \(4w\). Он ломается при \(\theta\to\pi\): \(w\to0\), и деление усиливает ошибку округления. **Метод Shepperd** выбирает наибольшую из \(\{w^2,x^2,y^2,z^2\}\), то есть наибольшее из \(\{\operatorname{tr}R,\ R_{00},R_{11},R_{22}\}\). Эта компонента считается через корень, а остальные три — делением на неё. Так как сумма четырёх квадратов равна 1, наибольший квадрат не меньше \(1/4\). Тогда наибольшая компонента по модулю не меньше \(\frac12\), а делитель \(4\cdot|\text{компонента}|\ge2\), то есть деление всегда хорошо обусловлено.

!!! abstract "Теория"
    S. W. Shepperd, «Quaternion from Rotation Matrix», *Journal of Guidance and Control* 1(3), 1978. Обзор представлений вращений и их численных свойств: J. Diebel, «Representing Attitude: Euler Angles, Unit Quaternions, and Rotation Vectors», Stanford technical report, 2006.

### 3.6 Slerp и nlerp

**Геодезическая на \(S^3\).** Пусть \(q_0,q_1\) — единичные кватернионы и \(\cos\Omega=q_0\cdot q_1\) (4D-скалярное произведение). Тогда \(\Omega\) — угол между ними в \(\mathbb R^4\), а угол между ориентациями равен \(2\Omega\). Нам нужна кривая в плоскости \(\mathrm{span}(q_0,q_1)\), которая проходит дугу с постоянной угловой скоростью. Построим ортонормированный базис этой плоскости: \(q_0\) и \(q_\perp=(q_1-\cos\Omega\,q_0)/\sin\Omega\). Точка на дуге под углом \(t\Omega\) от \(q_0\):

\[
q(t)=\cos(t\Omega)\,q_0+\sin(t\Omega)\,q_\perp
=\frac{\sin\Omega\cos t\Omega-\cos\Omega\sin t\Omega}{\sin\Omega}\,q_0+\frac{\sin t\Omega}{\sin\Omega}\,q_1
=\frac{\sin((1-t)\Omega)}{\sin\Omega}q_0+\frac{\sin(t\Omega)}{\sin\Omega}q_1 .
\]

Эквивалентная алгебраическая форма: \(q(t)=q_0\,(q_0^{-1}q_1)^t\). Это равномерный поворот вокруг одной фиксированной оси.

**Кратчайший путь.** Если \(q_0\cdot q_1<0\), то \(\Omega>90^\circ\), и дуга соответствует вращению больше \(180^\circ\). Заменив \(q_1\to-q_1\) (это то же вращение, §3.3), получаем \(\Omega\le90^\circ\) и путь не длиннее \(180^\circ\).

**Nlerp** — нормированная линейная интерполяция: \(\hat q(t)=\frac{(1-t)q_0+tq_1}{|(1-t)q_0+tq_1|}\). Хорда, спроецированная на сферу, лежит в той же плоскости, поэтому путь тот же, меняется только скорость. Угол \(\varphi(t)\) от \(q_0\) удовлетворяет \(\tan\varphi=\frac{t\sin\Omega}{(1-t)+t\cos\Omega}\). Дифференцируя (или через \(|p\times p'|/|p|^2\) для \(p(t)=(1-t)q_0+tq_1\)), получаем

\[
\frac{d\varphi}{dt}=\frac{\sin\Omega}{(1-t)^2+t^2+2t(1-t)\cos\Omega}.
\]

На концах знаменатель равен 1, в середине \(\cos^2(\Omega/2)\). Отношение скоростей «середина / края» равно \(1/\cos^2(\Omega/2)\). Для поворота на \(90^\circ\) (\(\Omega=45^\circ\)) это \(\approx1.17\), для соседних ключей анимации на 30 Гц обычно меньше \(1.01\). Зато nlerp коммутативен по весам и обобщается на взвешенную сумму многих поз.

!!! abstract "Теория"
    K. Shoemake, «Animating Rotation with Quaternion Curves», SIGGRAPH 1985 — slerp и сплайны на \(S^3\). J. Blow, «Understanding Slerp, Then Not Using It», *Game Developer*, 2004 — аргументы за nlerp в анимации.

### 3.7 Углы Эйлера и gimbal lock

Тройка углов \((\alpha,\beta,\gamma)\) задаёт \(R=R_a(\gamma)R_b(\beta)R_c(\alpha)\) при фиксированном **порядке осей**. Кватернионная форма — произведение трёх «осевых» кватернионов. Для порядка Z·Y·X с \(c_\ast=\cos\frac{\ast}{2}\), \(s_\ast=\sin\frac{\ast}{2}\):

\[
q=q_z(\gamma)\,q_y(\beta)\,q_x(\alpha):\quad
\begin{aligned}
w&=c_\alpha c_\beta c_\gamma+s_\alpha s_\beta s_\gamma, & x&=s_\alpha c_\beta c_\gamma-c_\alpha s_\beta s_\gamma,\\
y&=c_\alpha s_\beta c_\gamma+s_\alpha c_\beta s_\gamma, & z&=c_\alpha c_\beta s_\gamma-s_\alpha s_\beta c_\gamma .
\end{aligned}
\]

Проверка: \(q_y(\beta)q_x(\alpha)=(c_\beta c_\alpha,\ (c_\beta s_\alpha,\ s_\beta c_\alpha,\ -s_\beta s_\alpha))\), затем умножение слева на \((c_\gamma,(0,0,s_\gamma))\) по §3.1.

**Gimbal lock.** При \(\beta=\pm90^\circ\) средний поворот переводит ось первого поворота (X) в ось последнего (\(\mp Z\)). Тогда \(\alpha\) и \(\gamma\) крутят вокруг одной оси, и из трёх углов остаются две независимые степени свободы. Обратная функция (матрица в углы) в этой точке неоднозначна: определена только сумма или разность \(\alpha\pm\gamma\). Кватерниону это не грозит, потому что отображение \(S^3\to SO(3)\) гладкое и локально обратимое всюду.

## 4. Алгоритм по шагам

Шаг сэмплирования вращения клипа и его превращение в матрицу:

```text
1. найти ключи k, k+1 с t_k <= t < t_{k+1}; u = (t - t_k) / (t_{k+1} - t_k)
2. c = dot(q_k, q_{k+1}); если c < 0: q_{k+1} = -q_{k+1}, c = -c      // кратчайший путь
3. если c > 1 - eps: q = lerp(q_k, q_{k+1}, u)                      // sin Ω ≈ 0
   иначе: Ω = acos(c); q = (sin((1-u)Ω) q_k + sin(uΩ) q_{k+1}) / sin Ω
4. (по желанию) q = q / |q|
5. R = формула §3.5 (9 произведений + 12 сложений/умножений на 2)
6. M = T · R · S   (вектор-столбец, C0.1)
```

Матрица в кватернион по Shepperd:

```text
tr = R00 + R11 + R22
если tr > 0:        s = 2 sqrt(1 + tr);  w = s/4; x = (R21-R12)/s; y = (R02-R20)/s; z = (R10-R01)/s
иначе если R00 max: s = 2 sqrt(1 + R00 - R11 - R22); x = s/4; w = (R21-R12)/s; y = (R01+R10)/s; z = (R02+R20)/s
иначе если R11 max: s = 2 sqrt(1 + R11 - R00 - R22); y = s/4; w = (R02-R20)/s; x = (R01+R10)/s; z = (R12+R21)/s
иначе:              s = 2 sqrt(1 + R22 - R00 - R11); z = s/4; w = (R10-R01)/s; x = (R02+R20)/s; y = (R12+R21)/s
```

```mermaid
flowchart LR
    eul["Эйлер, градусы<br/>Quaternion(Vector3)"] --> q["Quaternion x,y,z,w"]
    m3["Matrix3<br/>(decompose Transform)"] -->|"Quaternion(Matrix3): Shepperd, ok"| q
    m4["Matrix4"] -->|"Quaternion(Matrix4): подозрение §5.4"| q
    look["forward, up"] -->|"LookAt: Shepperd, ok"| q
    q -->|"ToMatrix3 / ToMatrix4 (бросает при |q|≠1)"| mat["R в TRS"]
    q -->|"operator*(Vector3), RotatePoint"| vec["повёрнутый вектор"]
    q -->|"ToEulerAngles, радианы"| ui["инспектор, скрипты"]
    q -->|"Slerp"| anim["клипы, blend, ragdoll, destruction"]
    phys["ω, dt"] -->|"addScaledVector + normalise"| q
```

## 5. Как это сделано в IkigaiEngine

### 5.1 Произведение и вращение вектора

`operator*` — произведение Гамильтона из §3.1, записанное покомпонентно (`src/engine/mathModule/math.h:L2672-L2677`):

```cpp
	Quaternion operator*(const Quaternion& otherQuat) const {
		return Quaternion(x * otherQuat.w + y * otherQuat.z - z * otherQuat.y + w * otherQuat.x,
			-x * otherQuat.z + y * otherQuat.w + z * otherQuat.x + w * otherQuat.y,
			x * otherQuat.y - y * otherQuat.x + z * otherQuat.w + w * otherQuat.z,
			-x * otherQuat.x - y * otherQuat.y - z * otherQuat.z + w * otherQuat.w);
	}
```

Сверка с формулой: компонента x равна \(w_1x_2+w_2x_1+(y_1z_2-z_1y_2)\), то есть совпадает. `operator*=` делегирует этому оператору (`src/engine/mathModule/math.h:L2679-L2682`). Вращение вектора реализовано двумя способами. `RotatePoint` — ровно формула §3.4 с \(\mathbf t=2\,\mathbf u\times\mathbf v\) (`src/engine/mathModule/math.h:L2593-L2598`). `operator*(Vector3)` строит те же девять коэффициентов матрицы \(R\) и умножает (`src/engine/mathModule/math.h:L2684-L2702`). Этот путь не проверяет нормировку, в отличие от `ToMatrix3`. Единственный тест на согласование кватерниона и `Matrix4::Rotation` поворачивает \(+X\) на 90° вокруг \(+Y\) и ожидает \(-Z\) (`testModule/unit/math/quaternion.cpp:L36-L45`). Это правая система координат, вектор-столбец.

### 5.2 В матрицу

`ToMatrix4` выписывает матрицу §3.5 в row-major `data[4*row+col]`: `data[1] = 2xy - 2wz`, `data[4] = 2xy + 2wz` (`src/engine/mathModule/math.h:L2569-L2580`). Перед этим он печатает сообщение и бросает `std::logic_error`, если \(||q|-1|\ge10^{-4}\) (`src/engine/mathModule/math.h:L2553-L2557`, `:L2589-L2591`). Учебники обычно просто нормируют внутри, так что здесь сделан другой выбор. Он делает ошибку накопления громкой, но превращает дрейф длины в падение кадра.

!!! info "Вывод"
    Проверка \(10^{-4}\) по длине означает \(\approx2\cdot10^{-4}\) по \(|q|^2\). Slerp единичных входов даёт единичный выход с ошибкой порядка \(10^{-7}\), поэтому в анимации порог не срабатывает. Опасны пути без нормировки: накопление `addScaledVector` без `normalise` или ручная сборка `Quaternion(x,y,z,w)` из ненормированных данных.

### 5.3 Из матрицы: две реализации

`Quaternion(const Matrix3&)` — корректный вариант Shepperd: ветка `trace > 0` и затем наибольший диагональный элемент. Индексация `data[3*row+col]`, так что `data[7]-data[5]` — это \(R_{21}-R_{12}=4wx\) (`src/engine/mathModule/math.h:L2376-L2409`). Им пользуется разложение мировой и локальной матриц трансформа, после того как из столбцов убран масштаб (`src/engine/coreModule/ecs/components/transform.cpp:L405-L408`, `:L437-L439`). `LookAt` тоже реализует Shepperd, но над матрицей, у которой **строки** — `right, up, forward` (это \(R^T\)). Поэтому разности записаны «наоборот»: `m12 - m21`. Знак при этом верный (`src/engine/mathModule/math.h:L2729-L2779`).

### 5.4 `Quaternion(const Matrix4&)`: подозрение сохраняется

!!! bug "Подозрение"
    В ветке `trace > 0` код берёт `x = (data[6] - data[9]) * halfSquare` (`src/engine/mathModule/math.h:L2417-L2425`). В row-major `data[6]` = \(R_{12}\), `data[9]` = \(R_{21}\), и по §3.5 \(R_{12}-R_{21}=-4wx\). При `halfSquare` \(=\frac{1}{4w}\) получается \(-x\), аналогично \(-y,-z\). Результат — сопряжённый кватернион, то есть **обратное** вращение. В ветке `trace <= 0` значение `halfSquare`, вычисленное из диагонали, перезаписывается, а корень снова берётся из `trace + 1` (`:L2442-L2449`). Для поворота на \(180^\circ\) \(\operatorname{tr}+1=0\), и множитель `1/sqrt(0)` бесконечен. Кроме того, выбор опорного индекса использует `||` и сравнивает `data[10]` с обоими диагональными элементами, а не с текущим максимумом (`:L2430-L2436`). Ветка `i = 2` может выбрать не наибольший элемент. В актуальном FABRIK этот пример больше не воспроизводится. Обёртка передаёт цель в `IK::solve`, а `arc` строит кватернион по оси и половинному углу (`src/engine/skeletalModule/animFabrikIK.cpp:L9-L25`, `src/engine/skeletalModule/poseIK.cpp:L21-L31`).

### 5.5 Slerp

Реализация (`src/engine/mathModule/math.h:L2798-L2831`) делает шаги 2–3 из §4: отрицает `y` при отрицательном скалярном произведении (`:L2805-L2808`) и переходит на lerp без нормировки при `cosTheta > 1 - FLT_EPSILON` (`:L2811-L2814`). Порог очень жёсткий: \(1-\cos\Omega<1.19\cdot10^{-7}\) означает \(\Omega\lesssim\sqrt{2\cdot1.19\cdot10^{-7}}\approx4.9\cdot10^{-4}\) рад. В таком диапазоне хорда отличается от дуги на \(\sim\Omega^2/8\approx3\cdot10^{-8}\), поэтому отсутствие нормировки безопасно. В ветке slerp остались мёртвые `xsin1`, `zsin2`, `res`, `res2`, а итог пересчитывает три синуса заново (`:L2823-L2829`).

!!! info "Вывод"
    Чуть выше порога \(\cos\Omega\) вычислен с абсолютной ошибкой \(\sim6\cdot10^{-8}\), и `acos` усиливает её до \(\sim3\cdot10^{-4}\) рад в \(\Omega\). Коэффициенты \(\sin(t\Omega)/\sin\Omega\approx t\) при этом почти не страдают, потому что ошибка в \(\Omega\) входит в числитель и знаменатель одинаково. Гонка за более мягким порогом (glm использует тот же `epsilon`, Unreal — порог около \(1-10^{-4}\) и nlerp) — вопрос производительности, а не корректности. Сколько из трёх лишних `sin` убирает компилятор, зависит от `-fno-math-errno`/`/fp:fast`. Это не проверялось.

Потребители: сэмплер клипа (`src/engine/skeletalModule/animationInstance.cpp:L158-L160`), `AnimBlend::blend` (`src/engine/skeletalModule/animationBlend.cpp:L14`), интерполяция ragdoll с последующей нормировкой (`src/engine/ragdollModule/ragdollInstance.cpp:L156-L157`) и сглаживание осколков разрушения (`src/engine/coreModule/ecs/systems/destructionSystem.cpp:L579`).

### 5.6 Порядок компонент: проверка подозрений из анимации

Сравните, как два участка анимационного кода задают нулевой поворот.

1. **Аддитивное смешивание.** Все пять аддитивных методов начинают slerp с `QuaternionF(1.0f, 0.0f, 0.0f, 0.0f)` (`src/engine/skeletalModule/animationBlend.cpp:L59`, `:L84`, `:L108`, `:L138`, `:L173`):

    `src/engine/skeletalModule/animationBlend.cpp:L56-L60`:

    ```cpp
    	for (uint32_t i = 0; i < base->numKeyframes; i++) {
    		mPose.keyframes[i].translation = base->keyframes[i].translation + secondary->keyframes[i].translation * t;
    		mPose.keyframes[i].rotation
    			= base->keyframes[i].rotation * MATH::QuaternionF::Slerp(MATH::QuaternionF(1.0f, 0.0f, 0.0f, 0.0f), secondary->keyframes[i].rotation, t);
    ```

    По конструктору `(x, y, z, w)` это \(x=1,w=0\), то есть \((\cos\frac\pi2,\ \mathbf e_x\sin\frac\pi2)\): поворот на \(180^\circ\) вокруг X. При \(t=0\) поза получает лишний переворот, при \(t=1\) результат верен (slerp вернёт \(\pm\)secondary), в промежутке путь неверен. Задумано было `QuaternionF::Identity`.

2. **FABRIK.** Если направления совпадают, `arc` возвращает `Quat::Identity`. В общем случае векторная часть стоит первой, а последняя компонента равна \(\cos(\theta/2)\) (`src/engine/skeletalModule/poseIK.cpp:L21-L31`). Для поворота с X на Y с допустимым углом хотя бы 90° получается \((0,0,\sqrt{2}/2,\sqrt{2}/2)\).

!!! bug "Подозрение"
    Для `AnimBlend::blendAdditive` проверьте равенство результата базовой позе при нулевом весе (`src/engine/skeletalModule/animationBlend.cpp:L53-L62`). Из конструктора в этой функции нельзя сделать вывод о поведении решателя IK.

### 5.7 Углы Эйлера в движке

Конструктор `Quaternion(const Vector3&)` принимает **градусы**, `x` = roll, `y` = pitch, `z` = yaw. Формулы совпадают с §3.7 при \(\alpha=x,\beta=y,\gamma=z\), то есть \(q=q_zq_yq_x\) (`src/engine/mathModule/math.h:L2474-L2491`). `ToEulerAngles` — обратная функция в **радианах**. Pitch она считает через `2*atan2(sqrt(1+2(wy-xz)), sqrt(1-2(wy-xz))) - π/2`, а не через `asin`: так результат не выходит за область определения при \(|2(wy-xz)|\) чуть больше 1 (`src/engine/mathModule/math.h:L2833-L2852`).

!!! info "Вывод"
    Имена roll/pitch/yaw взяты из авиационной системы (Z вверх), а у движка вверх смотрит Y (`Vector3::Up = (0,1,0)`, `Forward = (0,0,1)`, `src/engine/mathModule/math.h:L2921-L2924`). Значит, средний угол разложения Z·Y·X — поворот вокруг **вертикальной** оси, то есть курс. Gimbal lock наступает при курсе \(\pm90^\circ\), а не при взгляде вверх. Это видно и в API трансформа: `setLocalRotationY` и `setLocalRotationDeg` обрезают Y до \(\pm89^\circ\) (`src/engine/coreModule/ecs/components/transform.cpp:L526-L536`, `:L562-L568`). Выразительность от этого не теряется: любая ориентация представима с \(\beta\in[-90^\circ,90^\circ]\), например курс \(120^\circ\) = \((180^\circ,60^\circ,180^\circ)\). Но это неинтуитивно. Unity использует порядок Z, X, Y с Y-вверх именно для того, чтобы особенность попала на pitch \(\pm90^\circ\) (взгляд строго вверх или вниз), где она редко мешает.

`ToQuaternion(Vector3)` читает `x` как yaw, а `z` как roll (`src/engine/mathModule/math.h:L2854-L2872`), то есть не обращает `ToEulerAngles`. Вызовов в `src/` нет, подозрение со [страницы математики](../../engine/foundation/math.md) остаётся в силе.

### 5.8 Интегрирование ориентации первым порядком

Если тело вращается с мировой угловой скоростью \(\boldsymbol\omega\), то за малый шаг \(h\) приращение равно \(\Delta q\approx(1,\ \tfrac h2\boldsymbol\omega)\), и \(q(t+h)=\Delta q\,q\). Отсюда \(\dot q=\frac12(0,\boldsymbol\omega)\,q\) и явный шаг Эйлера

\[
q_{n+1}=q_n+\tfrac h2\,(0,\boldsymbol\omega)\,q_n .
\]

`addScaledVector` — ровно это. Он строит `(ω·scale, 0)` в порядке `x,y,z,w`, умножает справа на `*this` и прибавляет половину (`src/engine/mathModule/math.h:L2785-L2792`):

```cpp
	void addScaledVector(const Vector3<T>& vector, float scale) {
		Quaternion q(vector.x * scale, vector.y * scale, vector.z * scale, 0);
		q *= *this;
		w += q.w * 0.5f;
		x += q.x * 0.5f;
		y += q.y * 0.5f;
		z += q.z * 0.5f;
	}
```

Вызывается в `RigidBody::integrate` после обновления \(\boldsymbol\omega\) (`src/engine/physicsModule/body.cpp:L79`, `:L92`), а затем `calculateDerivedData` нормирует ориентацию (`src/engine/physicsModule/body.cpp:L50-L51`). Шаг мира вызывает `integrate` для каждого динамического тела (`src/engine/physicsModule/physicWorld.cpp:L635`). Второй вызов — позиционная коррекция контактов с `scale = 1`; там нормирует `setOrientation` (`src/engine/physicsModule/contacts.cpp:L419-L422`, `src/engine/physicsModule/body.cpp:L226-L229`).

**Какую ошибку даёт нормировка.** \((0,\boldsymbol\omega)q\) ортогонален \(q\) в \(\mathbb R^4\), потому что \(\mathrm{Re}((0,\boldsymbol\omega)q\bar q)=0\). Поэтому \(|q_{n+1}|=\sqrt{1+(\theta/2)^2}\), где \(\theta=|\boldsymbol\omega|h\). После нормировки \(\Delta q=(1,\ \mathbf n\theta/2)/\sqrt{1+\theta^2/4}\) — точный поворот на угол \(\varphi\) с \(\tan\frac\varphi2=\frac\theta2\):

\[
\varphi=2\arctan\frac\theta2=\theta-\frac{\theta^3}{12}+O(\theta^5).
\]

Направление оси сохраняется точно, а угол систематически **занижен**. При \(|\boldsymbol\omega|=10\) рад/с и \(h=1/60\) с получаем \(\theta\approx0.167\) и недоворот \(\approx3.9\cdot10^{-4}\) рад за шаг, то есть \(0.23\%\) скорости вращения. Для игровой физики это незаметно, но для волчка или турбины это уже наблюдаемая потеря энергии.

## 6. Стоимость

| Операция | Умножения / сложения | Примечание |
|---|---|---|
| \(q_1q_2\) | 16 / 12 | против 27 / 18 у \(3\times3\) матриц |
| `RotatePoint` | 15 / 15 | два cross + масштабирования |
| `operator*(Vector3)` | 21 / 18 | строит \(R\) и умножает |
| `ToMatrix4` | 9 + 18 / 12 | плюс `sqrt` в `IsNormalized` |
| `Slerp` (в коде) | 8 + 4 / 4 + `acos` + 3–6 `sin` + деление | без мёртвого кода можно обойтись 3 `sin` |
| nlerp | 8 / 4 + `rsqrt` | без трансцендентных функций |

Память: `Quaternion<float>` — 16 байт против 36 у `Matrix3`. В `Pose` ключ сустава занимает 40 байт (vec3 + quat + vec3), см. [анимацию](../../engine/simulation/animation.md). На скелете из 100 костей при 30 Гц slerp стоит примерно \(100\times(\sim60\text{ нс})\approx6\) мкс на персонажа. Это оценка, а не замер: профилирования этой операции в движке не найдено. Для сотен персонажей разумный путь — nlerp или SIMD-пакетирование.

## 7. Альтернативы и современная практика

!!! abstract "Теория"
    - **Nlerp вместо slerp** для соседних ключей и для смешивания многих поз (взвешенная сумма плюс нормировка). J. Blow, *Game Developer*, 2004. В Unreal Engine `FQuat::FastLerp` + `Normalize` используется в смешивании поз.
    - **Выбор полусферы при смешивании многих поз**: перед суммированием каждую позу умножают на \(\mathrm{sign}(q_i\cdot q_{ref})\), иначе \(q\) и \(-q\) гасят друг друга.
    - **Экспоненциальное отображение** \(\Delta q=\exp(\tfrac h2\boldsymbol\omega)=(\cos\frac\theta2,\mathbf n\sin\frac\theta2)\) даёт точный поворот при постоянной \(\boldsymbol\omega\) и не требует нормировки. F. S. Grassia, «Practical Parameterization of Rotations Using the Exponential Map», *Journal of Graphics Tools* 3(3), 1998.
    - **Сжатие ориентаций**: «smallest three» хранит три наименьшие компоненты и индекс наибольшей. Двойное накрытие позволяет считать наибольшую положительной. Применяется в сетевом коде и сжатии клипов (ACL, N. Frechette).
    - **Dual quaternions** — вращение плюс перенос в 8 числах для скиннинга без «сминания» суставов: L. Kavan et al., «Skinning with Dual Quaternions», I3D 2007.
    - **Rotors геометрической алгебры** — тот же объект в другой записи, без «мнимых» \(i,j,k\). Обзор: L. Dorst, D. Fontijne, S. Mann, *Geometric Algebra for Computer Science*, Morgan Kaufmann, 2007.
    - **Порядок Эйлера в редакторах**: Unity — Z, X, Y (документация `Transform.eulerAngles`), Maya позволяет выбрать порядок на узел. Общий вывод: в инспекторе показывать углы, а хранить и интерполировать кватернион.

Как выбирать. Slerp нужен там, где важна постоянная угловая скорость на больших дугах (камера, процедурные повороты). Для ключей клипа и смешивания поз почти всегда достаточно nlerp. Для физики явный шаг из §5.8 с нормировкой — индустриальный стандарт (Millington, Box2D-подобные 3D-движки). Экспоненциальный шаг полезен, когда важна точность вращения.

## 8. Упражнения

1. **Матрица из кватерниона (на бумаге).** Для \(q=(\frac12,\frac12,\frac12,\frac12)\) в порядке `x,y,z,w` посчитайте \(R\) по §3.5 и покажите, что это циклическая перестановка осей \(X\to Y\to Z\to X\) (поворот на \(120^\circ\) вокруг \((1,1,1)/\sqrt3\)). Затем подставьте \(R\) в формулу ветки `trace > 0` из `Quaternion(const Matrix4&)` (`src/engine/mathModule/math.h:L2417-L2425`) и в `Quaternion(const Matrix3&)` (`:L2378-L2385`) и сравните знаки.
2. **Эксперимент в `testModule/`.** Во временном тесте рядом с `testModule/unit/math/quaternion.cpp` проверьте пары: `ToMatrix4` → `Quaternion(Matrix4)` → сравнение с исходным с учётом \(\pm q\); то же для поворотов на \(179^\circ\) и \(180^\circ\); `ToMatrix3` → `Quaternion(Matrix3)`. Подтвердите или опровергните §5.4. Движок не меняйте.
3. **Nlerp против slerp.** Для \(\Omega=60^\circ\) (поворот на \(120^\circ\)) постройте \(\varphi(t)\) для обоих методов при \(t\in\{0,0.25,0.5,0.75,1\}\) и найдите максимальную угловую ошибку nlerp. Сравните с формулой \(d\varphi/dt\) из §3.6.
4. **Недоворот интегратора.** Смоделируйте 600 шагов `addScaledVector` + `normalise` при \(\boldsymbol\omega=(0,10,0)\) рад/с и \(h=1/60\) и сравните накопленный угол с \(100\) рад. Должно получиться около \(100\cdot(1-\theta^2/12)\). Повторите с \(\Delta q=\exp(\frac h2\boldsymbol\omega)\).

## См. также

- [Математическая библиотека](../../engine/foundation/math.md) — API `Quaternion`, единицы углов, список подозрений.
- [Скелетная анимация](../../engine/simulation/animation.md), [Граф состояний анимации](../../engine/simulation/animation-graph.md), [Ragdoll](../../engine/simulation/ragdoll.md), [Физика 3D](../../engine/simulation/physics3d.md).
- Соседние уроки: [C0.1 Векторы и матрицы](vectors-matrices.md), [C0.2 Проекции](projections.md), [C0.4 Кривые Безье и easing](curves.md).
- Дальше: [интеграторы](../c6-simulation/integrators.md), [скиннинг](../c6-simulation/skinning.md), [FABRIK IK](../c6-simulation/ik-fabrik.md), [графы анимации](../c6-simulation/animation-graphs.md).
