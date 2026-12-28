---
title: "C3.3 Shadow mapping"
description: "Теневые карты, каскады в атласе 2×2, стабилизация, смещение по нормали и наклону, PCF и PCSS, spot, point, контактные тени и объёмный свет"
verified_at: ebeca4c9
---

# C3.3 Shadow mapping

В [C3.1](pbr.md) в итоговой формуле освещения стоял множитель `shadow` - число от 0 до 1, видимость источника из точки. Здесь разбираем, откуда оно берётся. Справочные страницы: [Освещение и тени](../../engine/rendering/lighting-shadows-post.md), [Пайплайн JSON](../../engine/rendering/pipeline-json.md); сущность вики `docs/wiki/concepts/cascaded-shadow-atlas.md`. Общая схема кадра - в [C3.2](deferred.md).

Предпосылки: C0.2 ([ортографическая и перспективная проекции](../c0-math/projections.md)), C3.2 (восстановление позиции по глубине).

## 1. Задача

Свет, не учитывающий загораживание, делает сцену плоской: предметы «парят» над землёй, пространство теряет глубину. Точный ответ на вопрос «видна ли точка \(\mathbf p\) из источника» - это трассировка луча от \(\mathbf p\) к источнику. В растеризационном пайплайне дешевле другой способ: **один раз за кадр** отрисовать сцену с точки зрения источника, сохранив глубину ближайшей поверхности (shadow map), а затем при освещении сравнивать глубину точки с сохранённой.

Метод даёт тени за время порядка \(O(\text{геометрия}) + O(P)\) независимо от сложности сцены, но расплачивается артефактами: самозатенением («acne»), отрывом тени от объекта («peter-panning»), ступеньками (aliasing) и мерцанием краёв (shimmer). Весь урок - о том, откуда эти артефакты берутся и чем их лечат.

## 2. Базовые понятия

- **Shadow map** - текстура глубины, отрисованная из источника. Для направленного света (солнце) камера источника ортографическая, для прожектора - перспективная, для точечного - шесть перспективных камер (грани куба).
- **Пространство света** - система координат камеры источника; в ней точка имеет координаты \((u,v,z)\), где \((u,v)\) выбирают тексель, \(z\) - глубину для сравнения.
- **Сравнение глубин.** Точка освещена, если её глубина \(z\) не больше сохранённой \(z_{map}\) (плюс допуск). Иначе между ней и источником есть поверхность.
- **Shadow acne** - полосатое самозатенение: из-за дискретизации глубина поверхности в тексель отличается от глубины в точке внутри текселя, и часть поверхности «затеняет сама себя».
- **Peter-panning** - обратный артефакт: слишком большой допуск сдвигает тень от объекта, и он выглядит висящим над землёй.
- **Perspective aliasing** и **projective aliasing** - два источника ступенек: разрешение карты не совпадает с экранным разрешением по расстоянию до камеры; поверхность под скользящим углом к свету растягивает тексель.
- **PCF (percentage-closer filtering)** - усреднение *результатов сравнения* в окрестности, а не самих глубин. Даёт мягкую границу фиксированной ширины.
- **Cascaded shadow maps (CSM)** - несколько карт разного масштаба для одного источника; ближайшие покрывают малую область с высокой плотностью текселей, дальние - большую с низкой.
- **Shimmer** - мерцание и «ползание» краёв теней при движении камеры из-за того, что сетка текселей карты смещается относительно мира на нецелое число текселей.

## 3. Математика

### 3.1 Принцип и пространство света

Пусть \(M_L = P_L V_L\) - матрица света (вид и проекция). Для мировой точки \(\mathbf p\) получаем clip-координаты \(\mathbf c = M_L[\mathbf p;1]\) и NDC \(\mathbf q=\mathbf c/c_w=(q_x,q_y,q_z)\). Координаты в текстуре и эталонная глубина:

\[
(u,v)=\tfrac12(q_x,q_y)+\tfrac12,\qquad z_{ref}=\tfrac12 q_z+\tfrac12\ \ (\text{GL}),\quad z_{ref}=q_z\ \ (\text{диапазон }[0,1]).
\]

В проходе карты в буфер записывается \(z_{map}(u,v)\) - глубина ближайшего кастера (см. depth test). Видимость:

\[
V(\mathbf p)=\big[\,z_{ref}-\varepsilon\le z_{map}(u,v)\,\big],
\]

где \(\varepsilon\) - bias (допуск, раздел 3.3), а скобки Айверсона дают 1 или 0. Для ортографической камеры (солнце) \(c_w=1\), и глубина в NDC линейна по расстоянию вдоль луча света: \(z_{ref}=(\zeta-n)/(f-n)\), где \(\zeta\) - расстояние от глаза камеры света вдоль её оси, \(n,f\) - ближняя и дальняя плоскости. Для перспективной камеры (spot, point) связь та же нелинейная, что в C3.2.

!!! abstract "Теория"
    Метод предложен в L. Williams, «Casting Curved Shadows on Curved Surfaces», SIGGRAPH 1978. Обзор техник и ловушек: E. Eisemann, M. Schwarz, U. Assarsson, M. Wimmer, «Real-Time Shadows», CRC Press, 2011.

### 3.2 Разрешение и aliasing

Пусть ортографический бокс стороны \(2r\) отображён в карту \(N\times N\). Размер текселя в мире:

\[
T=\frac{2r}{N}.
\]

Размер пикселя экрана на расстоянии \(z\) вдоль оси взгляда (вертикальный FOV \(\varphi\), высота кадра \(H\) пикселей): \(\delta_{px}(z)=\dfrac{2z\tan(\varphi/2)}{H}\). Отношение размера текселя к размеру пикселя (при \(R>1\) на один тексель приходится больше одного пикселя):

\[
R(z)=\frac{T}{\delta_{px}(z)}=\frac{r}{z}\cdot\frac{H}{N\tan(\varphi/2)}.
\]

Если \(R>1\) - **недостаток разрешения** карты: тексель больше пикселя, граница тени выглядит ступенчатой. Если \(R\ll1\) - избыток, ступенек нет, но карта (и затраты на неё) избыточны. Идеал для всех \(z\) - \(R\approx1\), но для одной карты \(R\propto 1/z\): вблизи камеры пикселей на тексель мало (\(R\) велико - плохо видны ступеньки), вдали - наоборот. Это **perspective aliasing**, из-за которого вводят каскады: каждому диапазону \([z_{i-1},z_i]\) соответствует своя карта с радиусом \(r_i\propto z_i\), и \(R\) меняется в пределах диапазона ограниченно.

**Projective aliasing.** Поверхность с нормалью \(\mathbf n\) под углом \(\theta\) к свету (\(\cos\theta=\mathbf n\cdot\mathbf L\)) занимает на карте площадь, в \(1/\cos\theta\) раз меньшую, чем в мире: один тексель покрывает \(T/\cos\theta\) поверхности. На скользящих углах (\(\theta\to90^\circ\)) разрешение катастрофически падает, и никакие каскады не помогают.

### 3.3 Bias: constant, slope-scale и normal offset

Внутри одного текселя поверхность не горизонтальна относительно света, а наклонена: глубина вдоль луча меняется на \(T\tan\theta\) при смещении на \(T\) вдоль поверхности. Карта хранит глубину в **центре** текселя, а точка может лежать у его края: ошибка глубины до

\[
\Delta z\le \tfrac12\,T\tan\theta\ \ (\text{в одной оси}),\quad\text{до }\tfrac{\sqrt2}{2}T\tan\theta\ \text{по диагонали}.
\]

Отсюда структура корректного bias:

\[
\varepsilon(\theta)=\varepsilon_0+\kappa\,T\tan\theta,
\]

где \(\varepsilon_0\) - константа (компенсирует точность глубины), \(\kappa\sim1\) - множитель наклона (**slope-scale bias**; аппаратный `SlopeScaledDepthBias` делает то же в проходе карты). Константный \(\varepsilon\), не зависящий от \(\theta\) и от \(T\), не может быть одновременно достаточным при больших \(\theta\) и небольшим при малых.

**Normal offset.** Вместо сдвига *глубины* сдвигают *точку*: перед проецированием \(\mathbf p'=\mathbf p+\delta\,\mathbf n\). Сдвиг на \(\delta\) вдоль нормали приближает точку к источнику на \(\delta\cos\theta\) по глубине. Приравнивая это глубинной ошибке \(\tfrac12T\tan\theta\), получаем \(\delta=\dfrac{T\sin\theta}{2\cos^2\theta}\). На практике берут \(\delta=s\,T\sin\theta\) с \(s\) порядка 1: множитель \(\sin\theta\) обнуляет сдвиг у поверхностей, обращённых к свету (где acne нет), и растёт на наклонных. Достоинство перед константным bias: не вносит peter-panning на ортогональных поверхностях.

!!! abstract "Теория"
    Constant/slope-scale bias, texel snapping и fitting описаны в документации Microsoft «Common Techniques to Improve Shadow Depth Maps» (Direct3D 11 docs).

!!! warning "Не подтверждено"
    Первоисточник приёма normal offset (доклады GDC около 2011 года) я не смог привязать к точной ссылке и не привожу её; вывод \(\delta\) выше - собственная оценка, а не цитата.

### 3.4 PCF: фильтрация сравнений

Если билинейно усреднять **глубины** \(z_{map}\) и затем сравнивать, результат бессмыслен: среднее между 0.1 и 0.9 не соответствует никакой поверхности. Reeves, Salesin и Cook предложили сначала сравнить, затем усреднить результаты:

\[
V_{PCF}(u,v)=\frac1{K}\sum_{k=1}^{K}\big[z_{ref}-\varepsilon\le z_{map}(u+\Delta u_k,\,v+\Delta v_k)\big],
\]

где \(K\) - число выборок (обычно сетка \(3\times3\) или круг Пуассона), \((\Delta u_k,\Delta v_k)\) - смещения. Результат - доля освещённых выборок, то есть гладкая функция от \(z_{ref}\) около границы. Ширина полутени равна размеру окна фильтра: для \(3\times3\) около \(3T\) в мире. Значит, PCF с фиксированным окном: (а) скрывает ступеньки величиной в 1-2 текселя, (б) размывает границу независимо от расстояния до кастера, то есть физически неверно (реальная полутень растёт с расстоянием от кастера до приёмника), и (в) требует \(K\) выборок на пиксель и источник.

!!! abstract "Теория"
    W. Reeves, D. Salesin, R. Cook, «Rendering Antialiased Shadows with Depth Maps», SIGGRAPH 1987. Аппаратный PCF по сравнивающему сэмплеру (`sampler2DShadow`, `texture(..., ref)`) выполняет сравнение для 4 тексельных соседей и билинейную интерполяцию результатов за одну выборку.

### 3.5 Каскады: схемы разбиения

Пусть \(n\) и \(f\) - ближняя и дальняя границы покрываемого диапазона глубины, \(m\) - число каскадов. Равномерное и логарифмическое разбиения:

\[
C_i^{uni}=n+(f-n)\frac im,\qquad C_i^{log}=n\Big(\frac fn\Big)^{i/m},\qquad C_i=\lambda\,C_i^{log}+(1-\lambda)\,C_i^{uni},\ \ i=1..m.
\]

Логарифмическое разбиение выравнивает \(R\) между каскадами (соседние диапазоны отличаются по ширине в постоянное число раз), равномерное - лучше при малой дальности. Смесь с \(\lambda\) (practical split scheme) - стандартный компромисс.

!!! abstract "Теория"
    Каскадные карты теней: W. Engel, «Cascaded Shadow Maps», ShaderX5, 2006; R. Dimitrov, «Cascaded Shadow Maps», NVIDIA whitepaper, 2007; разбиение: F. Zhang, H. Sun, L. Xu, L. K. Lun, «Parallel-Split Shadow Maps for Large-Scale Virtual Environments», ACM VRCIA 2006.

### 3.6 Shimmer и texel snapping

Пусть камера света выровнена по направлению \(\mathbf L\) и имеет ортографический бокс с центром в точке \(\mathbf e\) (проекция центра в плоскость, перпендикулярную \(\mathbf L\)). Сетка текселей карты - это сетка с шагом \(T\), привязанная к \(\mathbf e\). Когда камера движется, \(\mathbf e\) сдвигается непрерывно, и сетка скользит относительно мира на дробное число текселей. Поверхность, ранее приходившаяся на центр текселя, при следующем кадре приходится на его край, и глубина на границе кастера меняется: край тени «ползёт» и мерцает, хотя ни источник, ни объект не двигались.

Решение - **привязка к сетке**. Пусть \(\mathbf e_{L}=(e_x,e_y,e_z)\) - позиция центра в пространстве света (по осям, ортогональным лучу - \(x,y\)). Тогда

\[
e_x'=T\,\Big\lfloor\frac{e_x}{T}\Big\rfloor,\qquad e_y'=T\,\Big\lfloor\frac{e_y}{T}\Big\rfloor .
\]

Центр бокса перемещается только скачками по \(T\), поэтому каждый тексель всегда соответствует одному и тому же квадрату мира: при движении камеры содержимое карты **целиком сдвигается на целое число текселей**, а не пересэмплируется. Условие корректности: размер бокса и направление света постоянны. Если бокс подгоняется (fit) под фрустум камеры, его радиус меняется при повороте камеры, и snapping перестаёт устранять мерцание (приходится брать радиус как радиус описанной сферы фрустума, а не как ограничивающий бокс). Снаппинг стоит нескольких операций на CPU и не требует памяти.

!!! abstract "Теория"
    M. Valient, «Stable Rendering of Cascaded Shadow Maps», ShaderX6, 2008 (стабилизация: сферы, привязка к сетке); тот же приём изложен в документации Microsoft «Common Techniques to Improve Shadow Depth Maps».

### 3.7 Точечные источники: атлас или cubemap

Для точечного света нужны все направления: 6 граней с FOV 90°. Два способа хранения.

- **Cubemap** хранит 6 граней в одном ресурсе; выборка по направлению \(\mathbf d=\mathbf p-\mathbf x_L\) без явного выбора грани, фильтрация через рёбра граней (seamless) обеспечивается железом. Можно хранить не нелинейную глубину, а **расстояние** \(\lVert\mathbf d\rVert/f\) в цветовом канале: сравнение \(\lVert\mathbf d\rVert\le z_{map}f\) не зависит от грани и линейно (bias задаётся в метрах).
- **Атлас** упаковывает 6 карт в одну 2D-текстуру (например, 3x2). Грань выбирается по доминирующей оси \(\mathbf d\), затем матрица грани проецирует точку. Плюсы: те же обычные 2D-карты и тот же код PCF, что для остальных источников; минусы: на стыках граней фильтр не может заглянуть в соседнюю грань - приходится клэмпить в тайл, и PCF около рёбер куба даёт жёсткую границу или просвет.

### 3.8 Контактные тени и объёмный свет

**Контактные тени (screen-space shadows).** Карта теней не разрешает детали меньше \(T\) около точек контакта. Эффект добавляют ray marching в экранной глубине: из точки \(\mathbf p\) выпускается короткий луч к источнику, на каждом шаге сравнивается глубина луча и значение из depth buffer; если луч оказывается за поверхностью на величину в пределах \(\text{Thickness}\) - точка в тени. Разрешение метода определяется шагом \(\Delta=D/K\) (\(D\) - длина луча, \(K\) - число шагов).

**Объёмный свет** - однократное рассеяние в однородной среде. Для луча камеры из \(\mathbf x_0\) в точку поверхности длиной \(\ell\), разбитого на \(K\) отрезков \(\Delta t=\ell/K\), яркость, рассеянная в направлении камеры:

\[
L_{vol}\approx\sigma_s\,\phi(\cos\vartheta)\,E\sum_{k=1}^{K}V(\mathbf x_k)\,e^{-\sigma_t t_k}\,\Delta t,\qquad t_k=\big(k-\tfrac12\big)\Delta t,\ \ \mathbf x_k=\mathbf x_0+t_k\hat{\mathbf r},
\]

где \(\sigma_s\) и \(\sigma_t\) - коэффициенты рассеяния и экстинкции среды (1/м), \(E\) - облучённость от источника, \(V(\mathbf x_k)\) - видимость источника из точки (то есть та же shadow map), \(e^{-\sigma_t t_k}\) - ослабление на пути от камеры, \(\phi\) - фазовая функция Henyey-Greenstein:

\[
\phi_g(\cos\vartheta)=\frac{1-g^2}{4\pi\,(1+g^2-2g\cos\vartheta)^{3/2}},
\]

\(g\in(-1,1)\) - анизотропия (\(g>0\) - рассеяние вперёд), \(\vartheta\) - угол между направлением взгляда и направлением на источник. Сумма - квадратура интеграла по лучу, поэтому качество определяется \(K\); без пошагового смещения (jitter) на малых \(K\) возникает полосатость.

!!! abstract "Теория"
    L. Henyey, J. Greenstein, «Diffuse radiation in the Galaxy», Astrophysical Journal 93, 1941. Объёмный свет в реальном времени: B. Wronski, «Volumetric Fog: Unified Compute Shader-Based Solution to Atmospheric Scattering», SIGGRAPH 2014 course «Advances in Real-Time Rendering»; S. Hillaire, «Towards Unified and Physically-Based Volumetric Lighting in Frostbite», SIGGRAPH 2015 course.

## 4. Алгоритм по шагам

**Построение карт (CPU, раз в кадр на источник):**

```text
для направленного света, каскад c = 0..3:
    r_c = CascadeSplits[c]                         // доля ShadowRange или весь диапазон
    eye   = cameraPos - L * range;  target = cameraPos
    view  = lookAt(eye, target, up)
    proj = ortho(-r_c, r_c, -r_c, r_c, 0, 2*range)
    viewport = тайл c атласа (2x2)
    записать M[c] = proj * view; отрисовать кастеров (depth only)
```

**Выборка (в проходе освещения, для источника с тенью):**

```text
для пикселя с мировой позицией p:
    d = length(p - cameraPos)
    если d >= range: вернуть 1
    c = первый индекс с d < CascadeSplits[c]
    V = filter(c, p, n)  // PCSS или 3×3 PCF
    если V недоступна: вернуть видимость следующего каскада
    если d в конце интервала: смешать V с видимостью следующего каскада
```

**Стабилизация в плоскости света при включённом Stabilize:**

```text
T   = 2 * r_c / N                                  // размер текселя
e_L = (V_L0 * target).xy                          // центр в пространстве света, V_L0 - вид с фиксированным началом
e_L = round(e_L / T) * T                          // квантование
target = V_L0^{-1} * (e_L.x, e_L.y, target_L.z)   // вернуть в мир
```

```mermaid
flowchart LR
    subgraph Pass["Shadow pass (до G-buffer)"]
      C0["cascade 0<br/>r = range/8"]
      C1["cascade 1<br/>r = range/4"]
      C2["cascade 2<br/>r = range/2"]
      C3["cascade 3<br/>r = range"]
    end
    Pass --> Atlas["DirectionalShadow<br/>2048x2048, D32F<br/>атлас 2x2"]
    SP["SpotShadow 1024^2"] --> Lt
    PT["PointShadow 1536x1024<br/>атлас 3x2"] --> Lt
    Atlas --> Lt["Lighting: PCSS или PCF"]
    SSS["ScreenShadow<br/>(24 шага)"] --> Lt
    Lt --> Out["Lighting HDR"]
```

## 5. Как это сделано в IkigaiEngine

### 5.1 Построение каскадов

В `migrated.json` тени снимаются до `Geometry`. Для направленного света `captureShadows` задаёт радиусы через `CascadeFractions` и дальность `range`. В обычном атласе тайл занимает четверть карты 2048×2048, то есть 1024×1024. `assets/engine/renderPipeline/migrated.json:L107-L122` `assets/engine/renderPipeline/migrated.json:L910-L965` `src/engine/renderModule/gameRenderer.cpp:L2170-L2187` `src/engine/renderModule/gameRenderer.cpp:L2273-L2279`

Камера света смотрит вдоль направления источника. Сдвиг в пространстве света определяется положением камеры наблюдателя. Для каждого каскада строится ортографическая проекция от 0 до `2 * range`. Матрица получателя сохраняется в `ShadowUBO.Matrices[face]`. `src/engine/renderModule/gameRenderer.cpp:L2203-L2220` `src/engine/renderModule/gameRenderer.cpp:L2238-L2254`

Если включён режим виртуальных страниц, для первого каскада меняется масштаб текселя, а при отрисовке кастеров используются обрезанные матрицы. Далее рассматриваем базовый атлас. `src/engine/renderModule/gameRenderer.cpp:L2212-L2216` `src/engine/renderModule/gameRenderer.cpp:L2251-L2279`

!!! info "Вывод"
    Разбиение `range/8, /4, /2, 1` - это ровно логарифмическое разбиение (\(\lambda=1\), \(m=4\)) на диапазоне \(n=\text{range}/16\), \(f=\text{range}\): \(C_i^{log}=n\,16^{i/4}=n\,2^i\), то есть \(\text{range}/8,\,/4,\,/2,\,1\). Первый каскад покрывает не от камеры, а от нуля до `range/8`, так что отдельной ближней границы нет. Размер текселя удваивается от каскада к каскаду: для `range = 100` и \(N=1024\) на каскад \(T_c=2r_c/N=\{0.024,\ 0.049,\ 0.098,\ 0.195\}\) м.

### 5.2 Разрешение и aliasing в числах движка

Подставим в формулу 3.2 \(\varphi=60^\circ\), \(H=1080\), \(N=1024\). Множитель \(H/(N\tan(\varphi/2))\approx1.83\). Для каскадов 1–3 вдоль оси взгляда \(r_c/2\le z<r_c\), поэтому \(R=1.83\,r_c/z\) лежит между 1.83 и 3.66. У первого каскада нижнюю границу задаёт ближняя плоскость камеры. На краю экрана глубина \(z\) меньше расстояния до камеры, так что при том же каскаде экранный размер текселя увеличивается.

!!! info "Вывод"
    Это расчёт для заданного FOV. При \(N=2048\) на границе каскада \(R\approx0.91\), а вблизи его начала \(R\approx1.83\). Удвоение стороны атласа увеличит число текселей в четыре раза.

!!! info "Вывод"
    Ортобокс покрывает сферу вокруг камеры. Какая часть карты попадает в кадр, зависит от направления света и FOV. Например, у солнца вдоль оси взгляда проекции точек перед камерой и за ней могут перекрываться.

### 5.3 Выборка: каскад, PCF, bias

Направленный свет использует `directionalVisibility`. Для каскада с размером текселя \(T\) и \(u=|n\cdot l|\) шейдер вычисляет допустимую ошибку по глубине и сдвиг вдоль нормали. Коэффициенты находятся в `CascadeFilter`. `assets/engine/shaders/render/lib/cascadedShadow.glsl:L12-L24` `src/engine/renderModule/gameRenderer.cpp:L2180-L2186`

\[
s=\sqrt{1-u^2},\qquad
\epsilon_{world}=T\left(0.5+0.5\min(3,s/\max(u,0.1))\right),\qquad
\delta=0.75T s.
\]

Для сравнения с глубиной карты \(\epsilon_{world}\) делится на \(2\,\mathrm{range}\). При \(\theta=60^\circ\) наклон равен примерно 1.73, допуск составляет \(1.366T\), а сдвиг по нормали — \(0.65T\). Коэффициенты 0.5 и 0.75 заданы по умолчанию. `src/engine/renderModule/gameRenderer.h:L103-L112` `assets/engine/shaders/render/lib/cascadedShadow.glsl:L20-L24`

Для первых двух каскадов `migrated.json` задаёт PCSS и угловой радиус 0.5°. Если радиус поиска больше одного текселя, восемь выборок оценивают среднюю глубину блокеров. При попадании шейдер делает ещё 16 сравнений на диске. Для остальных случаев применяется PCF 3×3. `assets/engine/renderPipeline/migrated.json:L918-L920` `assets/engine/shaders/render/lib/cascadedShadow.glsl:L45-L78`

!!! info "Вывод"
    Пусть блокер находится в 2 м от получателя. Радиус полутени в мире равен \(2\tan(0.5^\circ)\approx 0.0175\) м. Для каскада 0 это \(0.0175/0.0244\approx0.72\) текселя. В шейдере радиус итогового фильтра ограничен диапазоном от 0.5 до `MaxRadiusTexels` (12 по умолчанию). `assets/engine/shaders/render/lib/cascadedShadow.glsl:L48-L64` `src/engine/renderModule/gameRenderer.h:L110-L112`

Для **точечных источников с кубической картой** (`pointCube`) нормальный offset реализован: `shadowSurface` сдвигает точку вдоль нормали на `NormalBias` перед выборкой (`assets/engine/shaders/render/portable/lightingCube.frag.glsl:L94-L96`, `point_UBONormalBias = 0.035` в `lightingCube.mat`). Сдвиг постоянный (не зависит от \(\sin\theta\) и расстояния), но это уже половина решения. Для направленного и spot-света в `lighting.frag.glsl` такого сдвига нет.

### 5.4 Переход между каскадами

`directionalVisibility` выбирает первый каскад, радиус которого больше расстояния до камеры. При границах 12.5 и 25 м и `BlendFraction=0.1` переход между каскадами 1 и 2 начинается на \(25-0.1(25-12.5)=23.75\) м. На расстоянии 24.375 м `smoothstep` даёт вес 0.5. Если первый тайл недоступен, используется следующий. За последним каскадом видимость равна 1. `assets/engine/shaders/render/lib/cascadedShadow.glsl:L82-L103` `src/engine/renderModule/gameRenderer.h:L104-L106`

### 5.5 Shimmer: что в коде

При `Stabilize=true` для двух осей света округляется сдвиг матрицы вида с шагом \(2r_c/N\). В обычном атласе \(N\) равен половине размера карты по соответствующей оси. Базис вычисляется из направления света независимо от камеры. `src/engine/renderModule/gameRenderer.cpp:L2203-L2217` `src/engine/renderModule/gameRenderer.h:L103-L105`

!!! warning "Не подтверждено"
    Эффект стабилизации на конкретной сцене требует проверки. Джиттер TAA меняет проекцию камеры, а движущиеся кастеры меняют содержимое теневой карты. `src/engine/renderModule/gameRenderer.cpp:L1056-L1066`

### 5.6 Spot и point (атлас)

Spot: одна перспективная карта 1024x1024, `fov = clamp(outerCutoff*2, 1, 175)`, `near = 0.1`, `far = range`, матрица в `Matrices[4]` (`src/engine/renderModule/gameRenderer.cpp:L2223-L2228`, `base = 4` в `src/engine/renderModule/gameRenderer.cpp:L2172`). Point (атлас): шесть граней 90° в атласе 3x2 `Matrices[5..10]` (`src/engine/renderModule/gameRenderer.cpp:L2170-L2172`), в карте 1536x1024 (`assets/engine/renderPipeline/migrated.json:L171-L186`), то есть грань - **512x512**. Грань выбирается по доминирующей оси `p - lightPos` (`assets/engine/shaders/render/portable/lightingBody.glsl:L62-L67`):

```glsl
vec3 v=p-engine_ShadowData.PointPositionRange.xyz,a=abs(v); int face;
if(a.x>=a.y&&a.x>=a.z) face=v.x>=0?0:1;
else if(a.y>=a.z) face=v.y>=0?2:3;
else face=v.z>=0?4:5;
return shadowPCF(5+face,p,PointShadow,vec2(face%3,face/3),vec2(3,2));
```

На стыках граней PCF клэмпится внутри тайла, то есть соседняя грань не участвует (3.7).

Кубическая альтернатива (`pointCube`) уже есть: шесть стадий пишут **радиальное расстояние** `d/far` в цветовой канал (`assets/engine/shaders/render/portable/pointShadowCube.frag.glsl:L14-L16`), а `lightingCube.frag.glsl` читает `samplerCube` по направлению и усредняет до 32 выборок по спирали Фогеля (золотой угол `2.39996323`) с радиусом `Radius`, сравнивая `d - Bias <= stored` (`assets/engine/shaders/render/portable/lightingCube.frag.glsl:L50-L65`). Это реализация предложения из 3.7: линейный bias в метрах, нет швов; параметры `Bias = 0.025`, `Radius = 0.04`, `Samples = 12` (`assets/engine/materials/render/portable/lightingCube.mat`).

### 5.7 Контактные тени и объёмный свет

Контактные тени - стадия `ScreenSpaceShadows` в половинном разрешении: 24 шага луча к **первому** направленному источнику на длину `Distance = 1.0`, попадание при `Bias < delta < Thickness` (`assets/engine/shaders/render/portable/sss.frag.glsl:L40-L50`, `assets/engine/materials/render/portable/sss.mat`: `Thickness = 0.15`, `Bias = 0.02`). Результат умножается на тень каждого направленного света (`assets/engine/shaders/render/portable/lightingBody.glsl:L134`). Шаг луча \(\Delta=1.0/24\approx4.2\) см: он мельче текселя дальнего каскада (19.5 см), поэтому контактные тени дополняют каскад 3 на мелких деталях, но видны только в пределах метра от поверхности.

Стадия `volumetricLight` в `migrated.json` выключена. При включении она интегрирует свет вдоль луча. В базовом варианте `jitter=0.5`, в варианте `IKIGAI_WEATHER_SUN` смещение зависит от пикселя. `assets/engine/renderPipeline/migrated.json:L1126-L1144` `assets/engine/shaders/render/lib/volumetricLight.glsl:L72-L84` `assets/engine/shaders/render/lib/volumetricLight.glsl:L106-L121`

При `MaxDistance = 40` и `Samples = 24` шаг на максимальной дальности составляет около 1.67 м. Для объёма `IKIGAI_VOLUME_SHADOW` выполняет одно сравнение на каскад за шаг. В зоне перехода нужны две выборки. `assets/engine/materials/render/portable/volumetricLight.mat:L8-L13` `assets/engine/shaders/render/lib/cascadedShadow.glsl:L40-L43` `assets/engine/shaders/render/lib/cascadedShadow.glsl:L91-L102`

### 5.8 Выбор источника

Стандартная стадия выбирает первый источник нужного типа с включёнными тенями и учитывает `ShadowLightId`. Для нескольких источников есть отдельный путь `LIGHT_ACCUMULATION` с бюджетом теней. `src/engine/renderModule/gameRenderer.cpp:L2143-L2151` `src/engine/renderModule/gameRenderer.cpp:L1540-L1558`
Для spot и point в атласе `shadowPCF` использует фиксированный допуск `Settings.x=0.001` в нормализованной глубине и девять сравнений. При перспективной проекции его величина в мире зависит от расстояния. `assets/engine/shaders/render/portable/lightingBody.glsl:L41-L51` `src/engine/renderModule/gameRenderer.h:L720-L729`

## 6. Стоимость

- **Проход карт.** Верхняя оценка для обычных каскадов — четыре прохода по кастерам, для point — шесть, для spot — один. CPU проверяет пересечение с объёмом направленного света, а GPU-путь получает фрустум кастера. Число фактических отрисовок зависит от отсечения. `src/engine/renderModule/gameRenderer.cpp:L2255-L2265` `src/engine/renderModule/gameRenderer.cpp:L2290-L2327`
- **Память карт.** Глубина `DEPTH32_FLOAT`: \(2048^2\cdot4=16\) МиБ (направленная), \(1024^2\cdot4=4\) МиБ (spot), \(1536\cdot1024\cdot4=6\) МиБ (point). К каждой в framebuffer добавлена цветовая цель `RGBA_FLOAT` того же размера (`DirectionalShadowColor`, `SpotShadowColor`, `PointShadowColor`, `assets/engine/renderPipeline/migrated.json:L91-L106`, `assets/engine/renderPipeline/migrated.json:L676-L682`), то есть по 16 байт на тексель: 64, 16 и 24 МиБ. Итого около 130 МиБ, из них 104 МиБ - цветовые вложения, в которые `shadow.frag.glsl` пишет константу `Color=vec4(1)` (`assets/engine/shaders/render/portable/shadow.frag.glsl:L10`). Кому они нужны, не выяснялось.
- **Выборка.** На один каскад приходится 9 сравнений PCF или до 24 чтений при PCSS. Переход между первыми двумя каскадами даёт до 48 чтений, а 24 шага объёмного света — до 48 сравнений с картой. Для point cube предел 32 выборки. `assets/engine/shaders/render/lib/cascadedShadow.glsl:L40-L78` `assets/engine/shaders/render/lib/cascadedShadow.glsl:L91-L102` `assets/engine/shaders/render/portable/lightingCube.frag.glsl:L57-L64`
- **Контактные тени.** 24 шага на пиксель половинного разрешения.
- **Измерения.** Движок оборачивает каждую стадию в GPU-таймер с её именем (`src/engine/renderModule/gameRenderer.cpp:L1444`), так что `DirectionalShadow`, `SpotShadow`, `PointShadow`, `ScreenSpaceShadows` и `Lighting` измеримы раздельно; готовых цифр в документации нет (упражнение 4).

!!! bug "Подозрение"
    Цветовые цели теневых стадий (104 МиБ из 130 МиБ в `migrated.json`) принимают константу `1`, которую никто не читает: освещение читает именно глубину (`textureLod(DirectionalShadow,...).r`, `assets/engine/shaders/render/lib/cascadedShadow.glsl:L53-L68`; `DirectionalShadow` в `Uniforms` стадии `Lighting` - это глубинная текстура). Если фреймбуфер можно собрать только с глубиной, цветовые вложения лишние. Вердикт не выношу: возможно, бэкенд требует хотя бы одно цветовое вложение.

## 7. Альтернативы и современная практика

- **Fitting и сферы.** Бокс каскада подгоняется под срез фрустума (tight AABB) или описанную сферу; сфера даёт постоянный радиус и поэтому позволяет snapping без смены размера (Valient 2008). Этим занимаются все современные CSM.
- **Мягкие тени.** PCSS: сначала поиск средней глубины кастеров в окне (blocker search), затем оценка ширины полутени \(w=(d_{recv}-d_{blk})\,w_{light}/d_{blk}\), затем PCF с окном нужной ширины - физически верная полутень, дороже PCF в разы. R. Fernando, «Percentage-Closer Soft Shadows», SIGGRAPH 2005 Sketches.
- **Предфильтруемые карты.** VSM хранит \(E[z]\) и \(E[z^2]\) и по неравенству Чебышёва оценивает видимость - можно фильтровать аппаратно (blur, mipmaps), но страдает от light bleeding: W. Donnelly, A. Lauritzen, «Variance Shadow Maps», I3D 2006. ESM хранит \(e^{cz}\): A. Annen, T. Mertens, P. Bekaert, H.-P. Seidel, J. Kautz, «Convolution Shadow Maps», EGSR 2007; T. Annen et al., «Exponential Shadow Maps», Graphics Interface 2008. EVSM комбинирует оба; Lauritzen, McCool, «Layered Variance Shadow Maps», GI 2008 борется с bleeding.
- **Warping.** Perspective, trapezoidal и light-space perspective shadow maps перераспределяют текселя в проекции: M. Stamminger, G. Drettakis, «Perspective Shadow Maps», SIGGRAPH 2002; M. Wimmer, D. Scherzer, W. Purgathofer, «Light Space Perspective Shadow Maps», EGSR 2004. На практике вытеснены каскадами.
- **Virtual shadow maps.** Одна огромная виртуальная карта с постраничной подкачкой и отрисовкой только страниц, нужных видимым пикселям (Unreal Engine 5). Движок идёт в ту же сторону для геометрии: [виртуальная геометрия](../../engine/rendering/virtual-geometry.md) уже умеет рисовать кастеры в каскады (`vgDirectionalShadow`).
- **Аппаратная трассировка.** Тени лучами из G-buffer'а точнее и не требуют bias (см. [gi-raytracing](../../engine/rendering/gi-raytracing.md)); цена - BVH и поддержка RT-железа.
- **Объёмный свет.** Froxel-сетка с накоплением по глубине (Wronski 2014, Hillaire 2015) вместо ray march на пиксель: стоимость от числа ячеек, а не пикселей, плюс временное накопление и jitter.

## 8. Упражнения

1. **Размеры текселей и \(R\).** Пересчитайте таблицу из 5.2 для `ShadowRange = 50`, \(H=1440\), \(\varphi=90^\circ\). При какой стороне карты \(N\) (на каскад) \(R\) на границе каскада опускается до 1? Сколько памяти займёт такой атлас в `DEPTH32_FLOAT` и в `RGBA_FLOAT`?
2. **Bias по каскадам.** Для каскадов 0 и 3 и углов \(\theta=30^\circ,60^\circ,80^\circ\) вычислите \(\varepsilon_{need}=\tfrac12T\tan\theta\). Сравните с \(\epsilon_{world}+\delta\cos\theta\) из §5.3. В каком случае ограничение наклона до 3 меняет ответ?
3. **Snapping на бумаге.** Камера движется по оси \(x\) света со скоростью 0.9 текселя на кадр. Нарисуйте положения центра бокса для 6 кадров без snapping и со snapping; на сколько текселей меняется «фаза» сетки в каждом случае и как это связано с shimmer? Затем в `testModule/` (локально, без правок движка) напишите CPU-проверку: вычислите матрицу каскада для последовательности позиций камеры и убедитесь, что при квантовании \((\mathbf M\mathbf p)_{xy}\) мировой точки на границе тени меняется на целое число текселей.
4. **Измерение.** В локальном сценарии из `testModule/` снимите время `DirectionalShadow` и `Lighting` через `enableGpuProfiling` и `gpuProfile`. При неизменной камере сравните `PcssCascades=0` и `PcssCascades=2`. Затем увеличьте `ShadowRange` и проверьте, сколько кастеров попало в каждый каскад.

## См. также

- Engine: [Освещение и тени](../../engine/rendering/lighting-shadows-post.md), [Пайплайн JSON](../../engine/rendering/pipeline-json.md), [Culling](../../engine/rendering/culling.md), [Виртуальная геометрия](../../engine/rendering/virtual-geometry.md), [Постобработка](../../engine/rendering/post-processing.md)
- Вики: `docs/wiki/concepts/cascaded-shadow-atlas.md`, `docs/wiki/entities/deferred-lighting.md`
- Уроки: [C3.1 PBR](pbr.md), [C3.2 Deferred shading и G-buffer](deferred.md), [C3.4 SSAO, SSR, SSGI](ssao-ssr-ssgi.md), [C0.2 Проекции](../c0-math/projections.md), [C5.1 Frustum и BVH](../c5-virtual-geometry/frustum-bvh.md)
