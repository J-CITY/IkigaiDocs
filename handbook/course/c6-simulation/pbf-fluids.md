---
title: "C6.6 PBF-жидкость"
description: "SPH-ядра, ограничение плотности Position Based Fluids, вывод множителя и поправок позиций, XSPH-вязкость, поиск соседей по сетке и ограничения реализации в PhysicWorld и physics2d"
verified_at: c5ac025c
---

# C6.6 PBF-жидкость

В [C6.5](xpbd.md) мы вывели XPBD и разобрали мягкие тела и ткань. Жидкость решается в том же проходе `stepParticles`, но не как набор длин и объёмов: ограничением здесь служит **плотность**, зависящая от всех соседей. Справочное описание: страница [3D физика](../../engine/simulation/physics3d.md), раздел 6.2, и вики-концепт `xpbd-constraints`.

Предпосылки: урок C6.5 (XPBD, множитель \(\lambda\), податливость), C0.1 ([векторы и матрицы](../c0-math/vectors-matrices.md)).

## 1. Задача

Жидкость в игре должна течь, разбиваться о тела и не «взрываться» при шаге 1/50 с. Две больших семьи методов:

- **Эйлеровы (сеточные).** Скорости и давление хранятся в ячейках, давление находят решением уравнения Пуассона. Хорошо подходят для большого объёма и гладких течений, но плохо отслеживают свободную поверхность и требуют решателя Пуассона и сетки на всю область.
- **Лагранжевы (частицы), SPH.** Жидкость - набор частиц, давление берётся из плотности по уравнению состояния. Свободная поверхность получается «бесплатно», но жёсткое уравнение состояния требует очень малых шагов: явная схема неустойчива.

**Position Based Fluids** (PBF) берёт частицы SPH, но вместо силы давления накладывает на каждую частицу **ограничение несжимаемости** \(\rho_i = \rho_0\) и решает его проекцией позиций, как PBD/XPBD. Результат безусловно устойчив при больших шагах, а вся инфраструктура (предсказание, итерации, коллизии с телами) переиспользуется.

В IkigaiEngine PBF живёт в `PhysicWorld::stepParticles` (`src/engine/physicsModule/particles.cpp:L393-L436`, вязкость `:L671-L693`) и в 2D-мире (`src/engine/physics2dModule/particles.cpp:L222-L277`). Параметры по умолчанию (`src/engine/physicsModule/physicWorld.h:L78-L83`):

| Поле | Значение | Смысл |
|---|---|---|
| `radius` | 0.04 м | радиус для контактов с телами и тканью |
| `smoothingRadius` | 0.16 м | радиус ядра \(h\) |
| `particleMass` | 0.512 кг | масса \(m\) |
| `restDensity` | 1000 кг/м³ | \(\rho_0\) |
| `viscosity` | 0.05 | коэффициент XSPH \(c\) |
| `relaxation` | 0.001 | \(\varepsilon\) в знаменателе множителя |

Числа согласованы: расстояние между соседями на кубической решётке \(s = 2r = 0.08\) м, \(m = \rho_0 s^3 = 1000\cdot 0.08^3 = 0.512\) кг, \(h = 2s\).

## 2. Базовые понятия

- **Частица** хранит позицию, скорость и обратную массу `inverseMass = 1/particleMass` (`src/engine/physicsModule/particles.cpp:L177-L179`). Закрепить жидкую частицу нельзя: у всех она одинакова.
- **Ядро сглаживания** \(W(\mathbf{r},h)\): неотрицательная функция с компактным носителем \(|\mathbf{r}|<h\) и \(\int W\,dV = 1\). Плотность в точке \(i\) оценивается как взвешенная сумма масс соседей:

\[
\rho_i = \sum_j m_j\,W(\mathbf{p}_i-\mathbf{p}_j,\,h).
\]

- **Сумма включает саму частицу** (\(j=i\), \(W(\mathbf{0})\)). В коде это условие `i != j` стоит только у градиентов (`src/engine/physicsModule/particles.cpp:L413-L418`), а плотность суммируется по всем соседям, включая себя.
- **Окрестность.** Соседи - частицы в шаре радиуса \(h\). Искать их полным перебором стоит \(O(N^2)\), поэтому используется пространственная сетка (раздел 5).
- **Свободная поверхность.** У частицы на границе соседей меньше, и оценка плотности занижена. Это не ошибка схемы, а «дефицит частиц» (particle deficiency).

## 3. Математика

### 3.1 Ядра

!!! abstract "Теория"
    Ядра poly6 и spiky предложены в M. Müller, D. Charypar, M. Gross, «Particle-Based Fluid Simulation for Interactive Applications», Symposium on Computer Animation (SCA) 2003.

**poly6** в 3D:

\[
W_{p6}(r,h) = \frac{315}{64\pi h^9}\,(h^2-r^2)^3,\quad 0\le r\le h .
\]

Нормировка выводится интегрированием по шару: \(\int_0^h (h^2-r^2)^3\,4\pi r^2\,dr = 4\pi h^9\int_0^1 (1-x^2)^3x^2\,dx = 4\pi h^9\cdot\tfrac{16}{315}\), откуда константа \(c = 315/(64\pi h^9)\). Градиент по \(\mathbf{r}\):

\[
\nabla W_{p6} = -6c\,(h^2-r^2)^2\,\mathbf{r} = -\frac{945}{32\pi h^9}(h^2-r^2)^2\,\mathbf{r}.
\]

**spiky** (для давления):

\[
W_{sp}(r,h) = \frac{15}{\pi h^6}(h-r)^3,\qquad \nabla W_{sp} = -\frac{45}{\pi h^6}(h-r)^2\,\hat{\mathbf{r}}.
\]

(Нормировка: \(\int_0^h (h-r)^3 r^2\,dr = h^6\,B(3,4) = h^6/60\), отсюда \(c = 15/(\pi h^6)\).)

**Почему два ядра.** Модуль градиента poly6 пропорционален \(r\,(h^2-r^2)^2\) и обращается в ноль при \(r\to 0\). Максимум достигается при \(r^* = h/\sqrt5\), поскольку \(\tfrac{d}{dr}[r(h^2-r^2)^2] = (h^2-r^2)(h^2-5r^2)\). Для очень близких частиц \(r<r^*\) поправка, пропорциональная градиенту, **падает**, и частицы слипаются. У spiky модуль градиента \(\propto (h-r)^2\) максимален при \(r=0\), поэтому он надёжнее разводит близкие частицы. Для самой плотности подходит гладкий poly6.

!!! info "Вывод"
    Движок использует градиент **poly6** (`src/engine/physicsModule/particles.cpp:L80-L83`), а не spiky: в `gradient` стоит множитель \((h^2-r^2)^2\) и константа \(945/(32\pi h^9)\). Для параметров по умолчанию \(h = 0.16\), \(r^* = 0.0716\) м, а расстояние покоя \(s = 0.08\) м лежит чуть правее максимума. Значит, в покое поправка близка к наибольшей, а при сильном сжатии (\(r<0.072\)) отталкивание ослабевает, и слипание возможно. Измерений нет.

**2D.** В двух измерениях нормировка другая: \(\int_0^h (h^2-r^2)^3\,2\pi r\,dr = \tfrac{\pi h^8}{4}\), откуда \(c_{2D} = 4/(\pi h^8)\), градиент \(-24/(\pi h^8)\,(h^2-r^2)^2\,\mathbf{r}\). Движок делает именно так (`src/engine/physics2dModule/particles.cpp:L24-L35`), с комментарием, что 3D-константа дала бы плотность «с неправильными единицами»: в 2D \(\rho\) измеряется в кг/м², а не в кг/м³.

### 3.2 Ограничение плотности

\[
C_i(\mathbf{p}_1,\dots,\mathbf{p}_N) = \frac{\rho_i}{\rho_0} - 1 .
\]

Для решения нужны градиенты по позициям всех частиц, от которых зависит \(\rho_i\). Пусть \(\mathbf{g}_{ij} = \tfrac{m_j}{\rho_0}\nabla W(\mathbf{p}_i-\mathbf{p}_j)\). Тогда

\[
\nabla_{\mathbf{p}_i} C_i = \sum_{j} \mathbf{g}_{ij},\qquad
\nabla_{\mathbf{p}_j} C_i = -\mathbf{g}_{ij}\quad (j\ne i),
\]

(для \(j=i\) слагаемое равно нулю: градиент poly6 в нуле нулевой). Квадрат нормы полного градиента:

\[
S_i \equiv \sum_k \lVert\nabla_{\mathbf{p}_k} C_i\rVert^2 = \Big\lVert\sum_j \mathbf{g}_{ij}\Big\rVert^2 + \sum_{j\ne i}\lVert\mathbf{g}_{ij}\rVert^2 .
\]

Это в точности `den` в коде: сначала \(\sum_{j\ne i}\lVert g\rVert^2\), потом добавляется \(\lVert\sum g\rVert^2\) (`src/engine/physicsModule/particles.cpp:L414-L420`).

### 3.3 Множитель

По формуле XPBD из урока C6.5 для одного ограничения: \(\Delta\lambda = -C/(w+\tilde\alpha)\) (при \(\lambda=0\)). Все частицы жидкости имеют одинаковую массу, и в PBF обратные массы выносятся (\(w_k = 1\), масса уже внутри ядра), поэтому

\[
\lambda_i = -\frac{C_i}{S_i + \varepsilon}.
\]

\(\varepsilon\) - это то же \(\tilde\alpha\) из XPBD (relaxation, она же constraint force mixing, CFM). Она нужна, когда \(S_i\) мал (изолированная частица без соседей): иначе деление на ноль даст взрыв. В движке \(\varepsilon\) задана числом `relaxation = 0.001`, **без** деления на \(h^2\) (`src/engine/physicsModule/physicWorld.h:L81`), то есть эффективная податливость зависит от шага.

В 3D-мире \(C_i\) дополнительно зажимается снизу нулём (`src/engine/physicsModule/particles.cpp:L421`):

\[
\lambda_i = -\frac{\max\big(0,\ \rho_i/\rho_0 - 1\big)}{S_i+\varepsilon}.
\]

То есть исправляется только **сжатие**. Расширение не исправляется: у свободной поверхности \(\rho_i<\rho_0\), и без зажима отрицательное давление стягивало бы частицы в комки. В 2D-коде это прямо написано в комментарии (`src/engine/physics2dModule/particles.cpp:L254-L258`).

### 3.4 Поправка позиции

Позиция частицы \(i\) входит в ограничение \(C_i\) (как центр) и в ограничения \(C_j\) всех соседей (как соседка). Поправка из обобщённой формулы \(\Delta\mathbf{p}_i = \sum_k \nabla_{\mathbf{p}_i}C_k\,\lambda_k\):

\[
\Delta\mathbf{p}_i = \lambda_i\sum_j\mathbf{g}_{ij} + \sum_{j\ne i}\lambda_j\,\nabla_{\mathbf{p}_i}C_j .
\]

Так как \(\nabla W\) нечётна, \(\nabla_{\mathbf{p}_i}C_j = -\tfrac{m_i}{\rho_0}\nabla W(\mathbf{p}_j-\mathbf{p}_i) = +\tfrac{m_i}{\rho_0}\nabla W(\mathbf{p}_i-\mathbf{p}_j)\), и при равных массах

\[
\boxed{\;\Delta\mathbf{p}_i = \frac{m}{\rho_0}\sum_{j\ne i}(\lambda_i+\lambda_j)\,\nabla W(\mathbf{p}_i-\mathbf{p}_j,h)\;}
\]

Смысл знака: \(\nabla W\) направлен к соседу \(j\) (ядро убывает с расстоянием), а при сжатии \(\lambda<0\). Произведение \((\lambda_i+\lambda_j)\nabla W\) даёт сдвиг **от** соседа.

!!! abstract "Теория"
    Выводы из этого раздела и общая схема изложены в M. Macklin, M. Müller, «Position Based Fluids», ACM Transactions on Graphics 32(4), SIGGRAPH 2013. Там к \(\lambda_i+\lambda_j\) добавляется искусственное давление \(s_{corr} = -k\,(W(r)/W(\Delta q))^n\) против tensile instability (авторы берут \(k=0.1\), \(n=4\), \(|\Delta q|\in[0.1h,\,0.3h]\)) и, отдельно, vorticity confinement.

В 3D-движке \(s_{corr}\) нет (`src/engine/physicsModule/particles.cpp:L423-L435`); в 2D есть, с \(k = 0.001\), \(n=4\), \(\Delta q = 0.3h\) (`src/engine/physics2dModule/particles.cpp:L262-L270`), а также ограничение длины сдвига величиной \(h/4\) (`:L271-L274`). Vorticity confinement в движке отсутствует: поиск слова `vorticity` по `src/` не даёт совпадений.

### 3.5 Скорость и XSPH-вязкость

После итераций скорость пересчитывается из позиций, как в PBD: \(\mathbf{v}_i = (\mathbf{p}_i^* - \mathbf{p}_i^n)/h\) (`src/engine/physicsModule/particles.cpp:L666-L670`). XSPH сглаживает скорости, добавляя вязкость:

\[
\mathbf{v}_i' = \mathbf{v}_i + c\,\frac{\sum_{j\ne i}(\mathbf{v}_j-\mathbf{v}_i)\,W_{ij}}{\sum_{j\ne i}W_{ij}} = (1-c)\,\mathbf{v}_i + c\,\bar{\mathbf{v}}_i ,
\]

где \(\bar{\mathbf{v}}_i\) - взвешенное по \(W\) среднее скоростей соседей. В статье формула без нормировки на \(\sum W\); в движке сумма нормирована, поэтому \(c\) становится коэффициентом смешивания, а условие \(c\le 1\) гарантирует выпуклую комбинацию и устойчивость. Именно это условие проверяет `createFluid` (`viscosity <= 1`, `src/engine/physicsModule/particles.cpp:L166-L168`).

### 3.6 Параметры решётки в покое (расчёт)

Подставим кубическую решётку с шагом \(s=0.08\) м в формулы выше. Внутри шара \(r<h=2s\) попадают узлы с \(|\mathbf{n}|^2 = 1,2,3\) (по 6, 12 и 8 штук), узлы с \(|\mathbf{n}|^2=4\) лежат ровно на границе, где ядро равно нулю и код их отбрасывает (`r.squareMagnitude() >= h * h`, `src/engine/physicsModule/particles.cpp:L409-L411`). Итого 26 соседей. Сумма значений \((4-|\mathbf{n}|^2)^3\) по узлам равна \(64+6\cdot27+12\cdot8+8\cdot1 = 330\), поэтому

\[
\frac{\rho}{\rho_0} = \frac{315\cdot 330}{64\pi\cdot 512} \approx 1.0098 .
\]

Численное суммирование (разовый расчёт при подготовке урока, не код движка) даёт то же \(\rho/\rho_0 = 1.0098\), \(S\approx 47.1\) и \(\lambda\approx -2.1\cdot10^{-4}\).

!!! info "Вывод"
    На кубической решётке с шагом \(2r\) плотность уже на 1% выше \(\rho_0\): решатель слегка раздвинет такую решётку. Малость \(\varepsilon = 10^{-3}\) относительно \(S\approx 47\) показывает, что релаксация влияет только на частицы с очень малым \(S\) (почти изолированные).

## 4. Алгоритм по шагам

```text
stepParticles(h):                                  // один подшаг
  for fluid particle p:
    previous = x;  v += (g + F/m) h;  x += v h
  repeat particleIterations times:
    ... soft-body constraints ...                  // см. C6.5
    G = grid(cell = h);  insert every fluid particle
    for i in fluid:
      for j in G.query(x_i, h):
        if x_i - x_j in ball(h) and layers match:  neighbours[i] += j
        rho_i += m * W(x_i - x_j)
        if j != i:  g_ij = (m / rho0) * gradW(x_i - x_j);  S += |g|^2;  sumg += g
      S += |sumg|^2
      lambda_i = -max(0, rho_i / rho0 - 1) / (S + eps)
    for i in fluid:                                // Jacobi: all lambdas known
      corr_i = sum_{j in neighbours[i], j != i} gradW(x_i - x_j) * (lambda_i + lambda_j) * m / rho0
    for i in fluid:  x_i += corr_i
    ... contacts, attachments, projection onto rigid bodies ...
  v = (x - previous) / h
  v_i += c * (mean_j v_j - v_i)                    // XSPH
```

```mermaid
flowchart LR
    X["positions x*"] --> GR["uniform grid, cell = h"]
    GR --> NB["neighbours within h"]
    NB --> RHO["rho_i = sum m W"]
    RHO --> LAM["lambda_i = -max(0, rho/rho0 - 1) / (S + eps)"]
    LAM --> DP["dp_i = m/rho0 * sum (lambda_i + lambda_j) gradW"]
    DP --> UP["x += dp (Jacobi)"]
    UP --> RHO
    UP --> V["v = (x - x_prev)/h; XSPH"]
```

## 5. Как это сделано в IkigaiEngine

### 5.1 Ядра

`src/engine/physicsModule/particles.cpp:L76-L83`:

```cpp
		float kernel(Vec3 r, float h) {
			float q = std::max(0.0f, h * h - r.squareMagnitude());
			return 315.0f / (64 * Pi * std::pow(h, 9)) * q * q * q;
		}
		Vec3 gradient(Vec3 r, float h) {
			float q = std::max(0.0f, h * h - r.squareMagnitude());
			return r * (-945.0f / (32 * Pi * std::pow(h, 9)) * q * q);
		}
```

Функции безразмерны относительно позиции: `std::max(0, h²-r²)` обеспечивает компактный носитель без ветвления. Константы пересчитываются через `std::pow(h, 9)` на каждый вызов.

### 5.2 Плотность и множитель

Фрагмент `src/engine/physicsModule/particles.cpp:L408-L421`:

```cpp
						auto r = liquid[i].p->position - liquid[j].p->position;
						if (r.squareMagnitude() >= h * h) {
							continue;
						}
						neighbours[i].push_back(j);
						density += f.particleMass * kernel(r, h);
						if (i != j) {
							auto g = gradient(r, h) * (f.particleMass / f.restDensity);
							den += g.squareMagnitude();
							self += g;
						}
					}
					den += self.squareMagnitude();
					lambdas[i] = -std::max(0.0f, density / f.restDensity - 1) / (den + f.relaxation);
```

Переменная `self` - это \(\sum_j\mathbf{g}_{ij}\) (градиент по собственной позиции), а `den` - \(S_i\). Код совпадает с выводом раздела 3.2-3.3.

### 5.3 Поправки (Jacobi)

`src/engine/physicsModule/particles.cpp:L423-L435`: сначала в вектор `corrections` собираются поправки всех частиц по одному и тому же снимку позиций и множителей, и только потом они применяются:

```cpp
				for (std::size_t i = 0; i < liquid.size(); ++i) {
					Vec3 correction;
					for (auto j : neighbours[i]) {
						if (i != j) {
							correction += gradient(liquid[i].p->position - liquid[j].p->position, h)
								* ((lambdas[i] + lambdas[j]) * f.particleMass / f.restDensity);
						}
					}
					corrections[i] = correction;
				}
				for (std::size_t i = 0; i < liquid.size(); ++i) {
					liquid[i].p->position += corrections[i];
				}
```

Здесь нет глобального упорядочения, поэтому цикл параллелится без блокировок (а в мягких телах Gauss-Seidel зависит от порядка связей).

### 5.4 Поиск соседей

`SpatialGrid grid(*mPipeline.neighbors, h)` (`src/engine/physicsModule/particles.cpp:L396`) - обёртка над фабрикой индекса из конвейера коллизий (`src/engine/physicsModule/spatialGrid.h:L5-L18`), по умолчанию однородная сетка. Размер ячейки равен радиусу ядра \(h\), частицы вставляются как точки `grid.insert(i, p, p)` (`:L397-L399`). Запрос `grid.query(position, h)` превращается в AABB-запрос \([\mathbf{p}-h,\mathbf{p}+h]\), а результат канонизируется (сортировка и удаление дубликатов, `src/engine/utilsModule/spatial/spatialIndex.h:L159-L171`, `:L184-L187`). Точный фильтр \(r^2<h^2\) делает вызывающий код.

**Сетка перестраивается на каждой итерации** внутри цикла по `particleIterations` (`:L393-L399`), хотя в статье PBF соседей ищут один раз за шаг. Причина понятна: позиции за итерации меняются, но стоимость высока.

### 5.5 Параметры жидкости общие

В решателе используется `mFluids.begin()->second` для \(h\), \(m\), \(\rho_0\), \(\varepsilon\) (`src/engine/physicsModule/particles.cpp:L394`) и вязкости \(c\) (`:L672`). Это не скрытая ошибка, а ограничение, защищённое при создании: `createFluid` отвергает жидкость, у которой отличаются `smoothingRadius`, `particleMass`, `restDensity`, `viscosity` или `relaxation` от уже существующей (`:L170-L174`, сообщение «This world supports one interacting fluid material»). Различаться могут только `radius`, `layer`, `mask` и сами частицы. Комментарий там же: «Regions of one material share a pressure solve, including separate emitters» (`:L169`). То же сделано в 2D (`src/engine/physics2dModule/particles.cpp:L69-L74`), с замечанием, что PBF предполагает частицы равной массы.

!!! info "Вывод"
    Единый набор параметров - прямое следствие формул 3.2-3.4: градиент и плотность используют общие \(m\), \(\rho_0\), \(h\) и общую сумму по всем жидким частицам. Для масел и воды нужны разные \(\rho_0\) и массы, а ограничение \(C_i\) пришлось бы строить с учётом пары фаз. Страница физики подаёт это как «особенность» (параметры первой жидкости для всех); с учётом проверки в `createFluid` расхождения быть не может.

Частицы жидкости между собой в общем проходе контактов не сталкиваются (`:L452-L454`): их разводит только плотностное ограничение. С твёрдыми телами жидкость взаимодействует через `projectParticle` с трением 0.2 (`:L654-L658`). С тканью - только если ткань `impermeable` (`:L505-L507`).

### 5.6 Вязкость

XSPH применяется после пересчёта скорости (`src/engine/physicsModule/particles.cpp:L671-L693`), результат пишется в отдельный массив `velocities`, поэтому порядок частиц не важен:

```cpp
				for (auto j : grid.query(liquid[i].p->position, f.smoothingRadius)) {
					if (i != j && (liquid[i].layer & liquid[j].mask) && (liquid[j].layer & liquid[i].mask)) {
						float w = kernel(liquid[i].p->position - liquid[j].p->position, f.smoothingRadius);
						sum += (liquid[j].p->velocity - liquid[i].p->velocity) * w;
						weight += w;
					}
				}
				velocities[i] = liquid[i].p->velocity + (weight > 1e-8f ? sum * (f.viscosity / weight) : Vec3 {});
```

(`:L681-L688`; сетка строится заново по финальным позициям, `:L673-L677`).

!!! bug "Подозрение"
    3D-версия не содержит ни искусственного давления \(s_{corr}\), ни ограничения длины сдвига \(h/4\), которые есть в 2D-версии (`src/engine/physics2dModule/particles.cpp:L262-L274`). Если 2D-вариант добавлялся как исправление слипания частиц, то 3D его не получил. Причина различия не выяснялась.

## 6. Стоимость

На одну итерацию на \(N\) частиц:

- Построение сетки: \(O(N)\) вставок (`:L396-L399`).
- Проход по соседям: \(O(N\cdot k)\), где \(k\) - число кандидатов в 27 ячейках. При шаге решётки \(s=h/2\) в ячейке \(h^3\) помещается \(h^3/s^3 = 8\) частиц, то есть \(\approx 216\) кандидатов, если индекс возвращает содержимое ячеек целиком (предположение, внутренности `GridIndex` не разбирались), при 26 реальных соседях. Около 8 из 9 проверок расстояния отбрасываются.
- За частицу за итерацию: до 27 вычислений `kernel` и около 52 `gradient` (первый проход и поправки), то есть \(\approx 80\) обращений к ядрам.
- Выделения памяти: `std::vector<std::vector<size_t>> neighbours` создаётся на каждой итерации, \(N\) вложенных векторов растут через `push_back`.

За тик (2 подшага × 6 итераций = 12 итераций, `src/engine/physicsModule/physicWorld.h:L101`) для \(N = 10^4\) это порядка \(10^7\) вычислений ядер на тик. Стоимость `std::pow(h, 9)` внутри каждого вызова зависит от того, вынесет ли компилятор её из цикла. Профиль не снимался.

!!! info "Вывод (оценка, не замер)"
    Помимо PBF-прохода, на каждой итерации строится ещё одна сетка по **всем** частицам (мягким и жидким) для контактов (`src/engine/physicsModule/particles.cpp:L437-L444`). Пары «жидкость-жидкость» из неё перечисляются и тут же пропускаются (`:L452-L454`), то есть для чисто жидкой сцены это лишний \(O(N\cdot k')\) проход. Исправление: не вставлять в эту сетку жидкость, если нет мягких тел (упражнение 3).

**Память.** Жидкость хранится как `Fluid : FluidDef` в `std::map<Id, Fluid>` (`src/engine/physicsModule/physicWorld.h:L84-L87`, `:L201`) с `std::vector<Particle>` и `previous`. Частицы плотно лежат в векторе; указатели `Ref{ Particle*, ...}` собираются на каждый подшаг (`src/engine/physicsModule/particles.cpp:L340-L364`).

Тестов для жидкости нет: `testModule/unit/physics/main.cpp:L140` регистрирует только `basics` и `hinge`, `testModule/unit/physics2d/main.cpp:L113` - `basics` и `distance_joint`.

## 7. Альтернативы и современная практика

!!! abstract "Теория"
    - **Исходный SPH для графики.** M. Müller, D. Charypar, M. Gross, «Particle-Based Fluid Simulation for Interactive Applications», SCA 2003: poly6, spiky, viscosity-ядра, уравнение состояния \(p = k(\rho-\rho_0)\).
    - **PBF.** M. Macklin, M. Müller, «Position Based Fluids», ACM TOG 32(4), SIGGRAPH 2013.
    - **Слабо сжимаемый SPH.** M. Becker, M. Teschner, «Weakly Compressible SPH for Free Surface Flows», SCA 2007 (уравнение состояния Тэйта).
    - **Предиктор-корректор.** B. Solenthaler, R. Pajarola, «Predictive-Corrective Incompressible SPH», SIGGRAPH 2009 (PCISPH).
    - **Неявное давление.** M. Ihmsen, J. Cornelis, B. Solenthaler, C. Horvath, M. Teschner, «Implicit Incompressible SPH», IEEE TVCG 2014 (IISPH). **Divergence-free SPH:** J. Bender, D. Koschier, SCA 2015.
    - **Граничные условия.** N. Akinci, M. Ihmsen, G. Akinci, B. Solenthaler, M. Teschner, «Versatile Rigid-Fluid Coupling for Incompressible SPH», ACM TOG 31(4), SIGGRAPH 2012: частицы-границы вместо проекции на стенку.
    - **Обзор.** M. Ihmsen, J. Orthmann, B. Solenthaler, A. Kolb, M. Teschner, «SPH Fluids in Computer Graphics», Eurographics STAR 2014.
    - **Единая система частиц.** M. Macklin, M. Müller, N. Chentanez, T.-Y. Kim, «Unified Particle Physics for Real-Time Applications», SIGGRAPH 2014.
    - **Эйлеровы схемы.** J. Stam, «Stable Fluids», SIGGRAPH 1999; R. Bridson, *Fluid Simulation for Computer Graphics*, 2nd ed., CRC Press, 2015.
    - **Поверхность жидкости.** W. J. van der Laan, S. Green, M. Sainz, «Screen Space Fluid Rendering with Curvature Flow», I3D 2009.

Что отсутствует в реализации движка, по сравнению с обычной практикой PBF: искусственное давление (в 3D), vorticity confinement, граничные частицы (стенки решаются проекцией), несколько фаз, адаптивный шаг. У стенки при проекции частиц на тело частица теряет часть соседей, \(\rho\) занижается, и плотностное ограничение у стены не включается; такие жидкости обычно слегка «липнут» и сжимаются у границы (вывод из структуры, не измерение).

Как выбирать. Для небольших объёмов игровой воды и брызг PBF разумен: стабильность и простота важнее точности. Для океана, больших водоёмов и точной гидродинамики используют высотные поля, грид-методы или IISPH/DFSPH. Для учёбы движок удобен тем, что PBF занимает около 40 строк (`src/engine/physicsModule/particles.cpp:L393-L436`) и подробно виден.

## 8. Упражнения

1. **Решётка в покое (бумага + скрипт).** Воспроизведите расчёт раздела 3.6: число соседей (26), сумму \(\sum (4-|\mathbf{n}|^2)^3 = 330\), \(\rho/\rho_0 = 1.0098\). Затем найдите шаг \(s^*\), при котором \(\rho/\rho_0 = 1\), и подтвердите, что он на несколько десятых процента больше \(2r\). Учтите, что при уменьшении шага в шар радиуса \(h\) входят узлы следующей оболочки (\(|\mathbf{n}|^2=4\)).
2. **Нормировка в 2D (бумага).** Выведите \(c_{2D} = 4/(\pi h^8)\) и \(\nabla W_{2D}\). Покажите, что использование 3D-константы в 2D даёт \(\rho\) с размерностью, отличной от кг/м², и оцените, во сколько раз ошибётся плотность для \(h = 0.16\). Сверьтесь с `src/engine/physics2dModule/particles.cpp:L24-L35`.
3. **Столб воды (эксперимент в `testModule/`, движок не менять).** Создайте `PHYSICS::PhysicWorld`, добавьте дно и стенки статическими телами и столб жидкости 10×10×20 частиц на решётке с шагом \(2r\) (`createFluid`). Прогоните 200 тиков и на каждом считайте \(\max_i\rho_i/\rho_0\) собственным кодом по `world.fluids()`. Повторите для `particleIterations = 1, 3, 6, 12`. Постройте кривые, определите, при каком числе итераций \(\max\rho/\rho_0\) перестаёт заметно падать. Затем замерьте время `step` в чисто жидкой сцене и оцените, какую долю занимает сетка контактов по всем частицам (§6); проверку делайте на копии кода вне основной ветви.
4. **Слипание.** Запустите ту же конфигурацию в 2D-мире (`PHYSICS2D::World::createFluid`, где есть \(s_{corr}\)) и в 3D, в тонком слое шириной в одну частицу. Сравните форму свободной поверхности и наличие кластеров. Проверьте гипотезу из §3.1 о слабом отталкивании при \(r < h/\sqrt5\). Результат зафиксируйте как наблюдение, не как вердикт.

## См. также

- [3D физика](../../engine/simulation/physics3d.md), раздел 6.2: XPBD и PBF; [2D физика](../../engine/simulation/physics2d.md): 2D-версия с нормированным ядром.
- [Пространственные индексы](../../engine/foundation/spatial.md): `GridIndex` и `SpatialQuery`.
- Соседние уроки: [XPBD](xpbd.md) (множитель, податливость), [интеграторы](integrators.md), [разрушение](fracture.md).
