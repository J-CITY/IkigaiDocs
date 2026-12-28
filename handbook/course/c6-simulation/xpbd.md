---
title: "C6.5 XPBD: ткань и мягкие тела"
description: "Вывод XPBD из неявного Эйлера, distance- и volume-ограничения, bending, коллизии частица-треугольник и ребро-ребро, привязки к твёрдым телам и как всё это устроено в PhysicWorld"
verified_at: c5ac025c
---

# C6.5 XPBD: ткань и мягкие тела

Предыдущие уроки модуля разбирали твёрдые тела: интеграторы (C6.1), контакты (C6.2-C6.3) и шарниры (C6.4). Здесь мы переходим к деформируемым объектам, которые движок моделирует **частицами и ограничениями на позиции**. Справочное описание подсистемы находится на странице [3D физика](../../engine/simulation/physics3d.md) (раздел 6.2), а математика вики-концепта `xpbd-constraints` проверяется здесь по коду.

Предпосылки: C0.1 ([векторы и матрицы](../c0-math/vectors-matrices.md)), C6.1 ([интеграторы](integrators.md)): полунеявный Эйлер и подшаги.

## 1. Задача

Ткань, желе и мягкие тела можно считать конечными элементами или массо-пружинными системами. У силового подхода два известных недостатка. Жёсткая пружина требует крошечного шага: явная схема неустойчива при \(h > 2\sqrt{m/k}\). Неявная схема устойчива, но требует решать большую разреженную линейную систему в каждом кадре.

**Position Based Dynamics** (PBD) отказывается от сил. Он сначала предсказывает позиции без учёта ограничений, затем **проецирует** позиции так, чтобы ограничения выполнялись, и только потом пересчитывает скорости. Схема безусловно устойчива и удобна для коллизий, потому что с позициями можно просто «работать руками». Её главный недостаток в классической форме: жёсткость зависит от числа итераций и шага. **XPBD** вводит в проекцию физическую величину, податливость (compliance), и устраняет эту зависимость.

В IkigaiEngine XPBD отвечает за три вещи (`src/engine/physicsModule/particles.cpp:L286-L694`): мягкие тела из тетраэдров и связей, ткань на регулярной сетке и привязки частиц к твёрдым телам. Жидкость решается в том же проходе, но другим методом, см. урок [C6.6](pbf-fluids.md).

### 1.1 Что осталось от прототипа ткани

Страница физики сообщает, что прототип ткани удалён. Проверка в текущем дереве (`c5ac025c`):

- Коммит `2415b934` («Remove the superseded cloth prototype») удалил шесть файлов `cloth.*`, `clothParticle.*`, `spring.*` (849 строк) и 9 строк из двух CMake-файлов (`git show --stat 2415b934`).
- Каталог `src/engine/physicsModule/cloth/` на диске существует, но **пуст** и не отслеживается git (`git ls-files` по нему ничего не возвращает). Ни CMake, ни исходники на него не ссылаются. Это безобидный остаток после удаления файлов.
- Живая 3D-ткань - не отдельная подсистема, а способ построения `SoftBody` с флагом `cloth = true`: `PhysicWorld::createCloth` (`src/engine/physicsModule/particles.cpp:L116-L163`). Её 2D-аналог лежит в `src/engine/physics2dModule/particles.cpp:L83-L117`.
- Общий для 2D и 3D код ограничений называется `PHYSICS_COMMON` и лежит в `src/engine/physicsCommon/constraints.h:L1-L33`.

!!! info "Вывод"
    Удалённый прототип был самостоятельной реализацией (классы частицы и пружины). Нынешняя ткань использует ту же частицу `Particle` (`src/engine/physicsModule/physicWorld.h:L50-L53`), те же связи и тот же решатель, что и мягкое тело. Из-за этого ткань автоматически получает коллизии, привязки и проекцию на твёрдые тела.

## 2. Базовые понятия

- **Частица** `Particle`: позиция, скорость и **обратная масса** `inverseMass` (`src/engine/physicsModule/physicWorld.h:L50-L53`). Значение 0 означает «закреплена»: частица не двигается, а проекция умножает поправку на 0. Обратная масса удобнее массы тем, что бесконечная масса записывается нулём.
- **Ограничение** \(C(\mathbf{x})\): скалярная функция позиций. «Выполнено» значит \(C = 0\) (равенство) или \(C \ge 0\) (неравенство, контакты).
- **Податливость** \(\alpha\) (compliance): величина, обратная жёсткости, \(\alpha = 1/k\). Единица измерения: м/Н для distance-связи. \(\alpha = 0\) задаёт абсолютно жёсткое ограничение.
- **Подшаг** (substep) длиной \(h = \Delta t / n_{sub}\) и **итерация** (iteration) внутри подшага. Подшаг повторяет предсказание, итерация повторяет только проекцию.
- **Множитель** \(\lambda\): накопленная за подшаг «сила» ограничения. В коде это `linkLambda[i]`, `volumeLambda[i]`, `Attachment::lambda`.
- **Gauss-Seidel и Jacobi.** Если поправка применяется к позициям сразу и следующее ограничение видит уже обновлённые позиции, это Gauss-Seidel. Если все поправки считаются по одному снимку и применяются разом, это Jacobi. Distance- и volume-ограничения движка решаются по Gauss-Seidel (меняют `s.particles` на месте), жидкость - по Jacobi.

Параметры мягкого тела (`src/engine/physicsModule/physicWorld.h:L56-L64`): списки `links` (distance-связи), `triangles` (поверхность), `tetrahedra` (объёмные элементы), а также `compliance`, `volumeCompliance`, `damping`, `friction`, `radius`, `selfCollision`, `cloth`, `impermeable`, `layer`, `mask`. Параметры ткани (`:L70-L77`): сетка до 256×256, `stretchCompliance = 0`, `shearCompliance = 1e-5`, `bendCompliance = 0.001`, масса частицы 0.01 кг, шаг сетки 0.1 м, самоколлизии по умолчанию включены.

## 3. Математика

### 3.1 Проекция PBD (напоминание)

Пусть \(\mathbf{x}\in\mathbb{R}^{3N}\) - позиции всех частиц, \(M\) - диагональная матрица масс, \(w_i = 1/m_i\). Ограничение \(C(\mathbf{x}) = 0\) линеаризуем в окрестности предсказанных позиций: \(C(\mathbf{x}+\Delta\mathbf{x}) \approx C(\mathbf{x}) + \nabla C\cdot\Delta\mathbf{x} = 0\). Коррекцию ищем в виде \(\Delta\mathbf{x} = M^{-1}\nabla C^{T}\,\Delta\lambda\): она направлена вдоль градиента и сохраняет линейный и угловой импульс, потому что \(\sum_i \nabla_i C = 0\) для ограничений, инвариантных к сдвигу, и аналогично для вращения. Подстановка даёт скалярное уравнение:

\[
C + \nabla C\,M^{-1}\nabla C^{T}\Delta\lambda = 0
\;\Rightarrow\;
\Delta\lambda = \frac{-C}{w},\qquad w \equiv \sum_i w_i\,\lVert\nabla_i C\rVert^2,\qquad \Delta\mathbf{x}_i = w_i\nabla_i C\,\Delta\lambda.
\]

Недостаток: если выполнить это за \(k\) итераций, то «эффективная жёсткость» растёт с \(k\), и уменьшение \(h\) тоже меняет поведение. Мягкость нельзя задать физической величиной.

### 3.2 Вывод XPBD

!!! abstract "Теория"
    Вывод следует статье M. Macklin, M. Müller, N. Chentanez, «XPBD: Position-Based Simulation of Compliant Constrained Dynamics», Motion in Games (MIG) 2016.

Упругая энергия ограничения с податливостью \(\alpha\): \(U = \tfrac{1}{2}\alpha^{-1}C^2\). Упругая сила \(\mathbf{f} = -\nabla U = -\alpha^{-1}C\,\nabla C^{T}\). Введём \(\lambda_f = -\alpha^{-1}C\). Тогда уравнения движения и ограничения принимают вид

\[
M\ddot{\mathbf{x}} = \mathbf{f}_{ext} + \nabla C^{T}\lambda_f,\qquad C(\mathbf{x}) + \alpha\,\lambda_f = 0 .
\]

Для \(\alpha = 0\) это жёсткое ограничение с множителем Лагранжа, для \(\alpha > 0\) - пружина. Применим неявный Эйлер с шагом \(h\) и обозначим \(\tilde{\mathbf{x}} = \mathbf{x}_n + h\mathbf{v}_n + h^2 M^{-1}\mathbf{f}_{ext}\) (предсказание). Переопределив \(\lambda \equiv h^2\lambda_f\) и \(\tilde\alpha \equiv \alpha/h^2\), получаем нелинейную систему относительно \((\mathbf{x},\lambda)\):

\[
\mathbf{g}(\mathbf{x},\lambda) = M(\mathbf{x}-\tilde{\mathbf{x}}) - \nabla C(\mathbf{x})^{T}\lambda = 0,\qquad
\mathbf{r}(\mathbf{x},\lambda) = C(\mathbf{x}) + \tilde\alpha\,\lambda = 0 .
\]

Ньютоновский шаг по паре \((\Delta\mathbf{x},\Delta\lambda)\) с отбрасыванием члена \(\lambda\,\nabla^2 C\) (геометрическая жёсткость):

\[
\begin{pmatrix} M & -\nabla C^{T}\\ \nabla C & \tilde\alpha\end{pmatrix}
\begin{pmatrix}\Delta\mathbf{x}\\ \Delta\lambda\end{pmatrix}
= -\begin{pmatrix}\mathbf{g}\\ \mathbf{r}\end{pmatrix}.
\]

Исключим \(\Delta\mathbf{x} = M^{-1}\nabla C^{T}\Delta\lambda - M^{-1}\mathbf{g}\) из второй строки: \((\nabla C M^{-1}\nabla C^{T} + \tilde\alpha)\Delta\lambda = -\mathbf{r} + \nabla C M^{-1}\mathbf{g}\). Первая итерация начинается с \(\mathbf{x}_0 = \tilde{\mathbf{x}}\), \(\lambda_0 = 0\), поэтому \(\mathbf{g} = 0\). Если шаг делается как \(\Delta\mathbf{x} = M^{-1}\nabla C^{T}\Delta\lambda\) и градиент не меняется, то \(\mathbf{g}' = \mathbf{g} + M\Delta\mathbf{x} - \nabla C^{T}\Delta\lambda = \mathbf{g}\), то есть \(\mathbf{g}\) остаётся нулём. Это допущение, а не точное равенство: для нелинейных ограничений градиент меняется, и \(\mathbf{g}\) отклоняется от нуля. Остаётся рабочая формула XPBD:

\[
\boxed{\;\Delta\lambda = \frac{-C(\mathbf{x}_i) - \tilde\alpha\,\lambda_i}{w + \tilde\alpha},\quad \lambda \leftarrow \lambda + \Delta\lambda,\quad \Delta\mathbf{x}_j = w_j\nabla_j C\,\Delta\lambda,\quad \tilde\alpha = \frac{\alpha}{h^2}\;}
\]

Это в точности формула из `multiplier` (`src/engine/physicsCommon/constraints.h:L13-L20`). Три наблюдения.

1. При \(\alpha = 0\) получается \(\Delta\lambda = -C/w\): обычный PBD. Но теперь \(\lambda\) накапливается, а **физически осмысленная** мягкость задаётся через \(\alpha\).
2. Член \(-\tilde\alpha\lambda\) возвращает ограничение к компромиссу между «выполнить» и «не слишком сильно давить». Положение равновесия: \(C = -\tilde\alpha\lambda\), то есть \(\lambda_f = -C/\alpha\): закон Гука.
3. Деление на \(h^2\): чем меньше подшаг, тем больше \(\tilde\alpha\) и тем мягче ведёт себя тот же \(\alpha\) на итерацию, зато итераций нужно меньше. Именно поэтому `dt` в `multiplier` - это **длина подшага** \(h\), а не тика: движок вызывает `stepParticles(h)` внутри цикла по подшагам (`src/engine/physicsModule/physicWorld.cpp:L610-L662`).

**Лемма (одна итерация достаточна для одного линейного ограничения).** Пусть градиент постоянен и \(\Delta\mathbf{x} = M^{-1}\nabla C^{T}\Delta\lambda\). Тогда \(C_{k+1} = C_k + w\Delta\lambda_k\), \(\lambda_{k+1} = \lambda_k + \Delta\lambda_k\). Обозначим невязку \(r_k = C_k + \tilde\alpha\lambda_k\). Тогда
\(r_{k+1} = r_k + (w+\tilde\alpha)\Delta\lambda_k = r_k - r_k = 0\). Итерации нужны только из-за **связи между ограничениями** (общие частицы) и нелинейности.

**Почему податливости складываются.** Две пружины, включённые последовательно, дают \(1/k = 1/k_1 + 1/k_2\), то есть складываются именно податливости \(\alpha = 1/k\). Движок делает это в `c.compliance += s.compliance` (`src/engine/physicsModule/particles.cpp:L371-L374`): податливость материала тела добавляется к податливости самой связи.

### 3.3 Distance-ограничение

\(C = \lVert\mathbf{x}_b-\mathbf{x}_a\rVert - L\), где \(L\) - длина покоя. Обозначим \(\mathbf{n} = (\mathbf{x}_b-\mathbf{x}_a)/\lVert\mathbf{x}_b-\mathbf{x}_a\rVert\). Градиенты: \(\nabla_a C = -\mathbf{n}\), \(\nabla_b C = \mathbf{n}\), поэтому \(w = w_a + w_b\) и

\[
\Delta\mathbf{x}_a = -w_a\mathbf{n}\,\Delta\lambda,\qquad \Delta\mathbf{x}_b = +w_b\mathbf{n}\,\Delta\lambda .
\]

Это `solveDistance` (`src/engine/physicsCommon/constraints.h:L21-L32`). Для \(\lVert\cdot\rVert < 10^{-8}\) направление не определено, и функция выходит без поправки.

**Числа для ткани по умолчанию.** Фиксированный шаг приложения - 1/50 с (`src/engine/utilsModule/time/time.h:L38`), `substeps = 2` (`src/engine/physicsModule/physicWorld.h:L101`), значит \(h = 0.01\) с и \(\tilde\alpha = \alpha\cdot 10^4\). Для двух свободных частиц массой 0.01 кг \(w = 200\).

| Связь | \(\alpha\) | \(\tilde\alpha\) | доля коррекции за первую итерацию \(w/(w+\tilde\alpha)\) |
|---|---|---|---|
| stretch | 0 | 0 | 1.000 |
| shear | \(10^{-5}\) | 0.1 | 0.9995 |
| bend | \(10^{-3}\) | 10 | 0.952 |

Разную жёсткость на растяжение, сдвиг и изгиб задают разные \(\alpha\) при одном и том же решателе. Это прямая практическая выгода XPBD перед PBD с «коэффициентом жёсткости \(k\in[0,1]\)».

### 3.4 Объёмное ограничение тетраэдра

Тетраэдр с вершинами \(\mathbf{a},\mathbf{b},\mathbf{c},\mathbf{d}\). Положим \(\mathbf{u}=\mathbf{b}-\mathbf{a}\), \(\mathbf{v}=\mathbf{c}-\mathbf{a}\), \(\mathbf{t}=\mathbf{d}-\mathbf{a}\). Знаковый объём

\[
V = \tfrac{1}{6}\,\mathbf{u}\cdot(\mathbf{v}\times\mathbf{t}),\qquad C = V - V_0 .
\]

Производные тройного произведения: \(\nabla_{\mathbf{u}}[\mathbf{u}\cdot(\mathbf{v}\times\mathbf{t})] = \mathbf{v}\times\mathbf{t}\), \(\nabla_{\mathbf{v}} = \mathbf{t}\times\mathbf{u}\), \(\nabla_{\mathbf{t}} = \mathbf{u}\times\mathbf{v}\). Так как \(\mathbf{u},\mathbf{v},\mathbf{t}\) зависят от частиц как \(\mathbf{x}_j - \mathbf{a}\):

\[
\nabla_b V = \tfrac{1}{6}(\mathbf{c}-\mathbf{a})\times(\mathbf{d}-\mathbf{a}),\quad
\nabla_c V = \tfrac{1}{6}(\mathbf{d}-\mathbf{a})\times(\mathbf{b}-\mathbf{a}),\quad
\nabla_d V = \tfrac{1}{6}(\mathbf{b}-\mathbf{a})\times(\mathbf{c}-\mathbf{a}),
\]
\[
\nabla_a V = -(\nabla_b V + \nabla_c V + \nabla_d V)\quad\text{(инвариантность к сдвигу)}.
\]

Геометрический смысл: \(\lVert\nabla_b V\rVert = \tfrac{1}{3}\,\mathrm{Area}(\mathbf{a}\mathbf{c}\mathbf{d})\): вершина двигает объём пропорционально площади противоположной грани. Знаменатель \(w = \sum_j w_j\lVert\nabla_j V\rVert^2\), и далее подставляется общая формула XPBD с \(\alpha = \) `volumeCompliance`.

!!! info "Вывод"
    Ограничение \(C = V - V_0\) знаковое. Вывернутый наизнанку тетраэдр имеет \(V<0\), ошибка \(C<-V_0\) большая, и решатель стремится вернуть объём к \(V_0\), то есть пройти через плоское состояние \(V=0\). Гарантии, что он вернётся в правильную ориентацию, у такого ограничения нет: оно описывает только значение объёма, а не форму деформации. Если все четыре точки сошлись в одну (\(\nabla V = 0\), \(w < 10^{-12}\)), `multiplier` возвращает 0 (`src/engine/physicsCommon/constraints.h:L15-L16`), и исправление не выполняется. Материалы, устойчивые к инверсии, строятся на Neo-Hookean ограничениях, см. раздел 7. Поведение движка при инверсии не проверялось.

### 3.5 Bending

Классический изгиб PBD задаёт ограничение на двугранный угол между двумя соседними треугольниками: \(C = \arccos(\mathbf{n}_1\cdot\mathbf{n}_2) - \varphi_0\) (Müller et al., 2007, раздел 4.5). Движок так **не делает**: bending у ткани - обычные distance-связи через клетку (`src/engine/physicsModule/particles.cpp:L153-L159`):

```cpp
				// Distance bending across two adjacent cells; compliance is independent of stretch.
				if (x + 2 < d.width) {
					link(i, i + 2, d.bendCompliance);
				}
				if (y + 2 < d.height) {
					link(i, i + 2 * d.width, d.bendCompliance);
				}
```

Свойство такой схемы выводится геометрией. Пусть три подряд идущие частицы цепочки образуют два звена длины \(L\), и средняя частица смещена поперёк на \(\delta\). При неизменных длинах звеньев расстояние между концами сокращается: \(d = 2\sqrt{L^2-\delta^2}\approx 2L - \delta^2/L\). Значит \(C_{bend} \approx -\delta^2/L\), энергия \(\tfrac{1}{2}k C^2\propto\delta^4\), возвращающая сила \(\propto\delta^3\).

!!! info "Вывод"
    Distance-bending практически не сопротивляется малым искривлениям (кубический закон) и сильно сопротивляется только складкам. Для ткани это приемлемо и даёт характерное «мягкое драпирование», но параметр `bendCompliance` не связан с реальной изгибной жёсткостью материала. Двугранный угол даёт линейный по углу закон ценой дополнительного вычисления градиента для четырёх частиц.

### 3.6 Контакты как ограничения-неравенства

Для пары частиц радиусов \(r_a, r_b\) ограничение \(C = \lVert\mathbf{x}_b-\mathbf{x}_a\rVert - (r_a + r_b)\ge 0\) срабатывает только при \(C<0\). В движке контакты **не накапливают** \(\lambda\) и решаются как PBD с \(\alpha = 0\): поправка \((r-d)/(w_a+w_b)\) (`src/engine/physicsModule/particles.cpp:L468-L476`).

**Частица против треугольника.** Для ближайшей точки \(\mathbf{q} = \sum_k b_k\mathbf{x}_k\) с барицентрическими весами \(b_k\) (\(\sum b_k = 1\), веса фиксируем при линеаризации) градиент расстояния по вершине \(k\) равен \(b_k\mathbf{n}\), по частице \(\mathbf{n}\). Тогда

\[
w = w_p + \sum_{k=1}^{3} w_k b_k^2 ,\qquad \Delta\mathbf{x}_p = w_p\,\frac{R-\ell}{w}\,\mathbf{n},\quad \Delta\mathbf{x}_k = -w_k b_k\,\frac{R-\ell}{w}\,\mathbf{n},
\]

где \(\ell\) - расстояние от частицы до \(\mathbf{q}\), \(R = r_p + r_{tri}\). Это `den` и `correction` в `src/engine/physicsModule/particles.cpp:L538-L547`. Веса считает функция `weights` (`:L39-L75`), которая различает области Вороного: внутри грани, у ребра и у вершины (подход из Ericson, *Real-Time Collision Detection*, 2004).

**Ребро против ребра.** Нужны для случаев, когда рёбра двух тканей пересеклись, но ни одна вершина не оказалась рядом с чужим треугольником. Точки \(\mathbf{P}(s)=\mathbf{a}+s\mathbf{u}\) и \(\mathbf{Q}(t)=\mathbf{c}+t\mathbf{v}\), \(s,t\in[0,1]\). Минимизируем \(\lVert\mathbf{r}+s\mathbf{u}-t\mathbf{v}\rVert^2\), где \(\mathbf{r}=\mathbf{a}-\mathbf{c}\). Введём \(aa=\mathbf{u}\cdot\mathbf{u}\), \(bb=\mathbf{u}\cdot\mathbf{v}\), \(cc=\mathbf{v}\cdot\mathbf{v}\), \(dd=\mathbf{u}\cdot\mathbf{r}\), \(ee=\mathbf{v}\cdot\mathbf{r}\). Условия стационарности:

\[
\partial_s:\; dd + aa\,s - bb\,t = 0,\qquad \partial_t:\; -ee - bb\,s + cc\,t = 0
\;\Rightarrow\; t = \frac{bb\,s+ee}{cc},\quad s = \frac{bb\,ee - cc\,dd}{aa\,cc - bb^2}.
\]

Дальше \(s\) зажимается в \([0,1]\), \(t\) пересчитывается, затем зажимается \(t\), и \(s\) пересчитывается заново (`src/engine/physicsModule/particles.cpp:L600-L614`). Веса частиц \((1-s, s, 1-t, t)\) играют ту же роль, что \(b_k\): \(w = \sum_j w_j\,\mathrm{weight}_j^2\) (`:L629-L634`). Если рёбра пересеклись настолько, что \(\ell<10^{-8}\), знак нормали берётся по предыдущим позициям (`:L625-L628`), чтобы вытолкнуть ткань обратно туда, откуда она пришла.

### 3.7 Привязка к твёрдому телу

Привязка - distance-ограничение нулевой длины между частицей и точкой \(\mathbf{p}_b = \mathbf{x}_{body} + R\mathbf{r}_{loc}\) тела (или точкой мира). Для тела градиент по положению равен \(-\mathbf{n}\), а по вращению \(-\mathbf{r}\times\mathbf{n}\), поэтому

\[
w = w_p + w_b + (\mathbf{r}\times\mathbf{n})^{T} I^{-1} (\mathbf{r}\times\mathbf{n}),
\]

где \(\mathbf{r}\) - плечо точки привязки, \(I^{-1}\) - обратный тензор инерции в мире. В коде этому соответствует `angular = I⁻¹(r×n)` и `den = w_p + w_b + (angular × r)·n` (`src/engine/physicsModule/particles.cpp:L206-L210`); скалярное тройное произведение \((\mathbf{A}\times\mathbf{r})\cdot\mathbf{n} = \mathbf{A}\cdot(\mathbf{r}\times\mathbf{n})\) даёт требуемую квадратичную форму. После получения \(\Delta\lambda\) тело сдвигается, поворачивается на малый угол \(I^{-1}(\mathbf{r}\times\mathbf{n})\Delta\lambda\) и получает **скорость** \(\Delta\mathbf{x}/h\): так обычный PBD передаёт импульс (`:L211-L222`).

!!! abstract "Теория"
    Сопряжение XPBD с твёрдыми телами в общем виде: M. Müller, M. Macklin, N. Chentanez, S. Jeschke, T. Kim, «Detailed Rigid Body Simulation with Extended Position Based Dynamics», SCA 2020 (Computer Graphics Forum 39(8)).

### 3.8 Подшаги и итерации

!!! abstract "Теория"
    M. Macklin, K. Storey, M. Lu, P. Terdiman, N. Chentanez, S. Jeschke, M. Müller, «Small Steps in Physics Simulation», SCA 2019. Главный вывод: при фиксированном бюджете \(n\) подшагов с **одной** итерацией сходятся к неявному решению лучше, чем один шаг с \(n\) итерациями. Причины: ошибка линеаризации ограничений падает с \(h\), а множители \(\lambda\) обнуляются заново на каждом подшаге, и стартовое предсказание точнее.

Движок по умолчанию использует `substeps = 2`, `particleIterations = 6` (`src/engine/physicsModule/physicWorld.h:L101`), то есть 12 проходов по ограничениям за тик. Сравнивать с рекомендацией статьи нужно осторожно, потому что **подшаги в движке дороже итераций**: подшаг повторяет и решение твёрдых тел (`solveRigid`), а итерация повторяет только частицы (разделы 5 и 6).

## 4. Алгоритм по шагам

```text
stepParticles(h):                       // h = dt / substeps
  reset lambda: links, tetrahedra, attachments
  for each soft body:
    wind loads per triangle (cloth)
    save previous[i] = x[i]
    v = (v + (g + F/m) h) / (1 + damping h);  x += v h        // prediction
  for each fluid: v += (g + F/m) h;  x += v h
  repeat particleIterations times:
    for each soft body:
      for each link: solveDistance(compliance = link + body)   // Gauss-Seidel
      for each tetrahedron: volume constraint
    fluid density constraint (PBF, see C6.6)
    particle-particle contacts          (uniform grid)
    particle-triangle contacts          (barycentric projection)
    edge-edge contacts
    solveAttachments(h)
    project particles on rigid bodies + friction
  v = (x - previous) / h                // soft bodies and fluid
  XSPH viscosity (fluid)
```

```mermaid
flowchart TD
    A["Physics tick (dt = 1/50)"] --> S["substep h = dt/2"]
    S --> R["integrate + solveRigid (rigid bodies)"]
    R --> P["stepParticles(h)"]
    P --> PR["predict x, v"]
    PR --> IT{"iteration 1..6"}
    IT --> C1["distance + volume (XPBD)"]
    C1 --> C2["contacts: p-p, p-tri, edge-edge"]
    C2 --> C3["attachments + rigid projection"]
    C3 --> IT
    IT --> V["v = (x - previous)/h"]
    V --> S
```

## 5. Как это сделано в IkigaiEngine

### 5.1 Предсказание и скорость

Предсказание для мягкого тела (`src/engine/physicsModule/particles.cpp:L336-L337`):

```cpp
				p.velocity = (p.velocity + (settings.gravity + force * p.inverseMass) * dt) / (1 + s.damping * dt);
				p.position += p.velocity * dt;
```

Деление на \((1 + d\,h)\) - **неявное линейное демпфирование**: из \(v' = v + (a - d\,v')h\) следует \(v'(1+dh) = v + ah\). Оно безусловно устойчиво при любом \(d\,h\), в отличие от явного \(v(1 - dh)\). Закреплённые частицы получают нулевую скорость (`:L324-L327`).

Скорость возвращается из позиций \(\mathbf{v} = (\mathbf{x}-\mathbf{x}_{prev})/h\) для всех подвижных частиц (`:L660-L665`). Поэтому всё, что сдвинуло частицу (связи, контакты, проекция на тела), автоматически отражается в скорости, а явного трения «в скорости» для самих частиц нет.

Ветер ткани считается по **треугольникам**, а не по вершинам (`:L297-L319`). Для каждой грани берётся сила поля \(\mathbf{F}\), которая у `Wind` вычисляется как сопротивление \(\mathbf{F} = \mathbf{v}_{rel}\,(c_{lin} + \tfrac{1}{2}\rho\,C_d A\,\lVert\mathbf{v}_{rel}\rVert)\), где \(c_{lin}\), \(\rho\), \(C_d\), \(A\) - поля `linear`, `density`, `quadratic`, `area` (`src/engine/physicsCommon/forces.h:L72-L83`). Нагрузка на каждую из трёх вершин равна \(\mathbf{F}\cdot|\cos\theta|\cdot A_{tri}/3\), где \(\theta\) - угол между направлением силы и нормалью (`:L312-L316`): проецируемая площадь обращается в ноль для потока вдоль ткани.

!!! bug "Подозрение"
    Нагрузка направлена **вдоль относительной скорости потока**, а не вдоль нормали к ткани. В типичных моделях ветра для ткани сила берётся нормальной к поверхности и пропорциональной проекции относительной скорости на нормаль. Если ткань на ветру должна «надуваться» и «хлопать», то сила вдоль потока даёт другую картину: трепыхание вдоль направления ветра вместо давления на полотно. Намерение автора не проверялось, вердикта нет.

### 5.2 Ограничения

`multiplier` (`src/engine/physicsCommon/constraints.h:L13-L20`):

```cpp
inline float multiplier(float error, float weightedGradient, float compliance, float dt, float& lambda) {
	float alpha = compliance / (dt * dt);
	if (weightedGradient < 1e-12f)
		return 0;
	float delta = (-error - alpha * lambda) / (weightedGradient + alpha);
	lambda += delta;
	return delta;
}
```

Комментарий в заголовке подтверждает схему: «Lambda belongs to a constraint for one substep, and is reset at its start» (`:L12`). Сброс выполняет `std::fill(...)` в начале `stepParticles` (`src/engine/physicsModule/particles.cpp:L290-L295`). Ограничения идут в порядке хранения в векторе (Gauss-Seidel); итерация обходит `links`, затем `tetrahedra` каждого тела (`:L369-L392`).

Volume-ограничение (`:L377-L390`):

```cpp
					auto a = s.particles[t[0]].position, b = s.particles[t[1]].position, c = s.particles[t[2]].position, d = s.particles[t[3]].position;
					std::array<Vec3, 4> g;
					g[1] = (c - a).cross(d - a) / 6;
					g[2] = (d - a).cross(b - a) / 6;
					g[3] = (b - a).cross(c - a) / 6;
					g[0] = -(g[1] + g[2] + g[3]);
					float den = 0;
					for (int j = 0; j < 4; ++j) {
						den += s.particles[t[j]].inverseMass * g[j].squareMagnitude();
					}
					float dl = PHYSICS_COMMON::multiplier(volume(s.particles, t) - s.restVolumes[i], den, s.volumeCompliance, dt, s.volumeLambda[i]);
					for (int j = 0; j < 4; ++j) {
						s.particles[t[j]].position += g[j] * (dl * s.particles[t[j]].inverseMass);
					}
```

Код совпадает с выводом раздела 3.4: градиенты по формулам из вывода, \(g_0\) как минус сумма остальных. Эталонный объём \(V_0\) хранится в `restVolumes` и считается при создании; тетраэдр с объёмом \(\le 10^{-10}\) отвергается (`:L102-L108`).

### 5.3 Ткань

`createCloth` (`src/engine/physicsModule/particles.cpp:L116-L163`) строит сетку \(W\times H\). Частица \((x,y)\) находится в точке `position + axisU·x·spacing + axisV·y·spacing`, ось \(V\) по умолчанию направлена вниз \((0,-1,0)\), поэтому первая строка (`y = 0`) - верхняя, и `pinTop` закрепляет её (`:L129-L134`, `src/engine/physicsModule/physicWorld.h:L75`). Связи для сетки 16×16:

| Тип | Формула | Число |
|---|---|---|
| stretch, горизонталь + вертикаль | \(2\cdot 16\cdot 15\) | 480 |
| shear, две диагонали клетки | \(2\cdot 15^2\) | 450 |
| bend, через клетку | \(2\cdot 16\cdot 14\) | 448 |
| всего | | 1378 |

В поверхность попадает по два треугольника на клетку (450), уникальных рёбер треугольников 705 (240 + 240 + 225 антидиагоналей).

!!! info "Вывод"
    Порядок связей влияет на сходимость Gauss-Seidel. Связи сохраняются построчно сверху вниз, а закреплена верхняя строка, поэтому за один проход по списку поправка от закреплённых частиц может пройти вниз по нескольким рядам. В противоположном направлении информация движется в худшем случае на одно звено за **итерацию**. Это гипотеза о влиянии порядка обхода для проверки в упражнении 3, а не измерение.

### 5.4 Контакты и самоколлизии

В одной итерации выполняются подряд (`src/engine/physicsModule/particles.cpp:L437-L640`):

1. **Частица-частица.** Сетка с ячейкой \(\max(0.1,\,2r_{max})\) (`:L437-L444`). Пары внутри одного тела пропускаются, если нет `selfCollision`, и **всегда** пропускаются для связанных связью вершин (`:L458-L467`). Пара «жидкость-жидкость» пропускается: жидкость разводит плотностное ограничение (`:L452-L454`).
2. **Частица-треугольник.** Грани заносятся в сетку только для тел с `impermeable || selfCollision`. Жидкость проходит сквозь не-impermeable поверхность (`:L505-L507`). Для частицы своего же тела пропускаются грани, содержащие её индекс, и грани с общей связью (`:L508-L525`).
3. **Ребро-ребро** (`:L550-L640`), формулы раздела 3.6. Список уникальных рёбер строится из треугольников через `std::set` **заново на каждой итерации** (`:L559-L571`).
4. **Привязки** `solveAttachments(h)` (`:L641`).
5. **Проекция на твёрдые тела** (`:L642-L658`): для каждой частицы запрашиваются тела из индекса, строится манифольд «сфера против формы», частица выталкивается, а динамическое тело получает позиционную и скоростную реакцию; трение ограничено кулоновским пределом \(j \le \sqrt{\mu_p\mu_b}\,\Delta\lambda/h\) (`:L225-L285`, строка трения `:L271`).

Привязки создаёт `createAttachment`: частица обязана быть подвижной («Unpin particle before attaching it to a moving body», `:L185-L195`), а множитель `Attachment::lambda` обнуляется в начале подшага (`:L290-L292`).

Порядок взаимодействия с твёрдыми телами важен. В подшаге сначала интегрируются и решаются **твёрдые тела** (`src/engine/physicsModule/physicWorld.cpp:L612-L660`), и только потом `stepParticles(h)` (`:L661`). То есть связь «ткань - тело» решается последовательно, а не совместно: тело, к которому привязана ткань, не знает о её натяжении до следующего подшага.

### 5.5 Чем отличается от учебника

| Аспект | Учебник (Macklin 2016) | IkigaiEngine |
|---|---|---|
| Контакты | неравенства с \(\lambda \ge 0\) | жёсткая проекция без \(\lambda\), внутри цикла итераций |
| Bending | двугранный угол | distance-связь через клетку |
| Податливость | у ограничения | сумма податливости связи и тела (`src/engine/physicsModule/particles.cpp:L372`) |
| Трение частиц между собой | не специфицировано | отсутствует; есть только трение о твёрдые тела |
| Подшаги | \(h\) целиком | \(h = dt/2\), вместе с твёрдыми телами |
| Демпфирование | глобальное по скорости | неявное линейное при предсказании (`:L336`) |
| Параметры итераций | на ограничение | единое `particleIterations` для всех тел |

Тестов для мягких тел в `testModule/` нет: `testModule/unit/physics/main.cpp:L140` регистрирует только случаи `basics` и `hinge` для твёрдых тел.

## 6. Стоимость

**Ограничения.** Каждая итерация: \(O(L + T)\) для \(L\) связей и \(T\) тетраэдров, то есть для ткани 16×16 это 1378 distance-решений с `sqrt` и делением. За тик: умножить на `substeps × particleIterations = 12`.

**Контакты.** Это доминирующая часть, потому что на **каждой итерации** строятся заново четыре структуры: сетка частиц, сетка граней, сетка рёбер и пространственный индекс твёрдых тел с `upsert` каждого тела (`src/engine/physicsModule/particles.cpp:L437-L444`, `:L487-L497`, `:L558-L571`, `:L642-L648`). Для одной ткани 16×16 это 256 частиц, 450 граней и 705 рёбер, умноженные на 12 перестроений за тик, плюс `std::set` из 1350 вставок на ребро-ребро на итерацию.

**Самоколлизии.** Проверка «вершина смежна с гранью» выполняет линейный проход по `s.links` для каждого кандидата (`:L512-L521`), аналогично для рёбер (`:L591-L594`). Стоимость растёт как \(O(\text{кандидаты}\cdot L)\).

!!! info "Вывод (оценка, не замер)"
    Если на каждую частицу ткани приходится порядка 10 кандидатов-граней, а \(L = 1378\), то один проход по граням даёт порядка \(256\cdot 10\cdot 1378 \approx 3.5\cdot 10^6\) сравнений индексов за итерацию и до \(4\cdot 10^7\) за тик. Эффективный размер кандидатного набора зависит от сетки и не измерялся. Решение: заменить линейный поиск смежности предвычисленной таблицей смежности (упражнение 4).

Измерений времени для мягких тел и ткани в репозитории не найдено.

**Память.** Частицы хранятся в `std::vector<Particle>` внутри `SoftBody` (`src/engine/physicsModule/physicWorld.h:L56-L69`); сами тела лежат в `std::map<Id, SoftBody>` (`src/engine/physicsModule/physicWorld.h:L200`), то есть между телами локальности нет. Внутри тела данные плотные.

## 7. Альтернативы и современная практика

!!! abstract "Теория"
    - **PBD.** M. Müller, B. Heidelberger, M. Hennix, J. Ratcliff, «Position Based Dynamics», Journal of Visual Communication and Image Representation 18(2), 2007. Исходная схема «предсказать, спроецировать, пересчитать скорость».
    - **XPBD.** M. Macklin, M. Müller, N. Chentanez, «XPBD: Position-Based Simulation of Compliant Constrained Dynamics», MIG 2016. Добавляет \(\lambda\) и податливость.
    - **Обзор.** J. Bender, M. Müller, M. Macklin, «A Survey on Position Based Dynamics, 2017», Eurographics Tutorials 2017.
    - **Малые шаги.** M. Macklin et al., «Small Steps in Physics Simulation», SCA 2019.
    - **Неоупругие материалы.** M. Macklin, M. Müller, «A Constraint-based Formulation of Stable Neo-Hookean Materials», MIG 2021. Устойчивы к инверсии тетраэдров.
    - **Неявные силы.** D. Baraff, A. Witkin, «Large Steps in Cloth Simulation», SIGGRAPH 1998: неявный Эйлер для ткани с линейной системой на кадр. Точнее физически, дороже и сложнее в коллизиях.
    - **Projective Dynamics.** S. Bouaziz, S. Martin, T. Liu, L. Kavan, M. Pauly, «Projective Dynamics: Fusing Constraint Projections for Fast Simulation», SIGGRAPH 2014: глобальный линейный шаг с предфакторизацией.
    - **Vertex Block Descent.** A. H. Chen, Z. Liu, Y. Yang, C. Yuksel, «Vertex Block Descent», SIGGRAPH 2024: блочный метод Gauss-Seidel по вершинам, хорошо ложится на GPU.
    - **Коллизии ткани.** R. Bridson, R. Fedkiw, J. Anderson, «Robust Treatment of Collisions, Contact and Friction for Cloth Animation», SIGGRAPH 2002.
    - **Единая система частиц.** M. Macklin, M. Müller, N. Chentanez, T.-Y. Kim, «Unified Particle Physics for Real-Time Applications», SIGGRAPH 2014 (NVIDIA Flex).

Как выбирать. Для интерактивной ткани и мягких тел в играх XPBD с малыми шагами остаётся лучшим компромиссом: он безусловно устойчив, прост, параллелится раскраской графа ограничений (графитовая Gauss-Seidel) и естественно сочетается с позиционными контактами. Когда нужна **физическая** точность (реальные материалы, FEM), берут неявные методы или Neo-Hookean XPBD. В учебных целях движок ценен тем, что весь решатель умещается в одной функции и виден целиком.

## 8. Упражнения

1. **Бумага: эквивалентность итераций.** Выведите, что для одного линейного ограничения достаточно одной итерации (лемма из §3.2), и покажите, почему для цепочки из \(n\) звеньев с закреплённым концом результат после одной проекции Gauss-Seidel не равен точному решению. Посчитайте для ткани по умолчанию, сколько звеньев успевает «увидеть» закреплённую строку за один тик (12 проходов).
2. **Бумага: податливость и подшаг.** Пусть материал имеет жёсткость \(k\) (Н/м) и \(\alpha = 1/k\). Выразите \(\tilde\alpha\) через \(h\) и найдите, при каком \(k\) связь двух свободных частиц по 0.01 кг даёт долю коррекции 0.5 за первую итерацию. Подтвердите таблицу из §3.3.
3. **Эксперимент в `testModule/` (временная программа, движок не менять).** Создайте мир `PHYSICS::PhysicWorld`, добавьте ткань через `createCloth` и измерьте провисание верхнего ряда при `particleIterations = 1, 3, 6, 12` и `substeps = 1, 2, 4`. Затем постройте то же `SoftBodyDef` вручную с `links`, переставленными в обратном порядке, и сравните. Проверьте гипотезу из §5.3 о влиянии порядка обхода. Готового теста для мягких тел сейчас нет.
4. **Профилирование смежности.** Создайте ткань 32×32 с `selfCollision = true`, прогоните 200 тиков с замером времени `step`. Оцените долю времени, которую занимают проверки смежности через `std::any_of` по `links` (`src/engine/physicsModule/particles.cpp:L512-L521`), заменив её в вашей копии кода на таблицу смежности. Это эксперимент в отдельной ветке, в основной ветви движок трогать нельзя.

## См. также

- [3D физика](../../engine/simulation/physics3d.md): раздел 6.2 про XPBD/PBF.
- [Столкновения](../../engine/simulation/collision.md) и [2D физика](../../engine/simulation/physics2d.md): 2D-аналог частиц.
- Предыдущие уроки модуля: [интеграторы](integrators.md), [SAT-контакты](sat-contacts.md), [разрешение контактов](contact-resolution.md), [шарниры](joints.md).
- Следующие: [PBF-жидкость](pbf-fluids.md), [разрушение](fracture.md).
- Математика: [векторы и матрицы](../c0-math/vectors-matrices.md), [кватернионы](../c0-math/quaternions.md).
