---
title: "C3.4 SSAO, SSR, SSGI"
description: "Как из G-buffer получить локальную окклюзию (SSAO и GTAO), отражения и однократный диффузный отскок: полусферные выборки с золотым углом, линейный ray march по глубине, confidence и смешивание с IBL и трассировкой лучей"
verified_at: ebeca4c9
---

# C3.4 SSAO, SSR, SSGI

Предыдущие уроки модуля (C3.1 PBR и C3.2 deferred) дали нам G-buffer и цикл прямого освещения. Здесь разберём три «экранных» эффекта, которые достраивают то, чего в этом цикле нет: локальное затенение ambient-света, зеркальные отражения окружающей геометрии и один диффузный отскок. Справочное описание стадий находится на странице [Освещение и тени](../../engine/rendering/lighting-shadows-post.md), сборка с окружением — на странице [Окружение](../../engine/rendering/environment.md).

Предпосылки: C0.2 (clip space, `worldPosition` через `InvViewProjection`) и C3.2 (что лежит в G-buffer).

## 1. Задача

Прямой свет из `lightingBody.glsl` знает только про источники и тени. Окружающий свет (ambient и IBL, урок C3.5) приходит «из бесконечности» и в любой точке сцены одинаков: он не знает, что точка стоит в щели между двумя стенами. Результат: предметы «парят» над полом, углы светятся так же, как открытые поверхности, а блестящий пол отражает только небо, но не стоящий рядом объект.

Честное решение каждой из трёх проблем — трассировка лучей по всей сцене. На растеризационном пайплайне она недоступна, но у нас есть то, что уже посчитано для кадра: глубина, нормали и освещённый цвет видимых поверхностей. Идея screen-space методов в том, чтобы использовать этот 2.5D-срез как приближение сцены и трассировать лучи по нему.

В `migrated.json` окклюзию рассчитывают три стадии GTAO. Первый этап выбирает ближайшие глубины, второй оценивает видимость, третий восстанавливает AO в полном разрешении. Отражения и диффузный отскок рассчитываются в половинном разрешении. `assets/engine/renderPipeline/migrated.json:L187-L236` `assets/engine/renderPipeline/migrated.json:L273-L306` `assets/engine/renderPipeline/migrated.json:L981-L1110`

```mermaid
flowchart LR
    G["G-buffer<br/>Depth, Normals,<br/>Roughness"] --> AO["GtaoDepth → GtaoRaw → GtaoFilter"]
    AO --> L["Lighting<br/>AO множит ambient"]
    G --> L
    L --> SSR["SSR<br/>rgb=цвет*c, a=c"]
    L --> SSGI["SSGI<br/>rgb=сбор, a=c"]
    G --> SSR
    G --> SSGI
    SSR --> C["Compose"]
    SSGI --> C
    L --> C
```

Здесь рассматриваются два способа оценить окклюзию. Для изучения полусферной выборки есть отдельный шейдер SSAO. В базовом графе `GtaoFilter` передаёт результат в `Lighting` через текстуру `AO`. `assets/engine/shaders/render/portable/ssao.frag.glsl:L38-L49` `assets/engine/renderPipeline/migrated.json:L1005-L1013` `assets/engine/renderPipeline/migrated.json:L1041-L1054`

## 2. Базовые понятия

- **Depth buffer как карта высот.** Для каждого пикселя мы знаем проекционную глубину *первой* поверхности. Всё, что дальше (включая обратные стороны предметов) и всё, что вне экрана, для эффектов не существует. Из `uv` и глубины мировая позиция восстанавливается обратной матрицей: `worldPosition(uv, depth)` (`assets/engine/shaders/render/portable/ssao.frag.glsl:L17-L21`). Обратное преобразование `projectWorld` даёт `uv` и `w` точки (`assets/engine/shaders/render/portable/ssao.frag.glsl:L22-L26`). `viewDepth(p)` — расстояние вдоль оси взгляда (`assets/engine/shaders/render/portable/ssao.frag.glsl:L27`).
- **Ambient occlusion (AO)** — доля окружающего света, которая доходит до точки: 1 на открытой плоскости, 0 в полностью закрытой полости.
- **Ray march по глубине.** Луч дискретизируется на шаги; на каждом шаге точка проецируется на экран, и её глубина сравнивается с глубиной в буфере. «Попадание» — луч оказался *за* поверхностью, но не слишком далеко за ней (thickness).
- **Confidence (доверие)** — число от 0 до 1 в альфа-канале результата: насколько можно верить screen-space оценке. Всё, во что мы не верим, добирается из запасного источника (IBL), а сам вклад смешивается по этому весу.
- **Фундаментальное ограничение.** Метод видит только то, что на экране и спереди. Это ограничение у всех трёх эффектов общее, и из него вытекают почти все артефакты (§3.3, §3.7).

## 3. Математика

### 3.1 Что такое AO

Пусть \(\mathbf p\) — точка, \(\mathbf n\) — нормаль, \(\Omega^+\) — полусфера над поверхностью, \(V(\mathbf p,\omega)\in\{0,1\}\) — видимость: 1, если луч из \(\mathbf p\) в направлении \(\omega\) не встречает геометрию на расстоянии до \(R\), иначе 0. Ambient occlusion по определению Зукова и др. и Лэндиса (см. §7) это косинус-взвешенная видимость:

\[
A(\mathbf p,\mathbf n)=\frac1\pi\int_{\Omega^+}V(\mathbf p,\omega)\,\cos\theta\,d\omega,\qquad \theta=\angle(\omega,\mathbf n).
\]

Нормировка \(1/\pi\) выбрана так, что \(A=1\) на полностью открытой поверхности: \(\int_{\Omega^+}\cos\theta\,d\omega=\pi\). Физический смысл: при равномерном небе яркости \(L_a\) освещённость точки равна \(E=\pi A\,L_a\), то есть \(A\) — множитель к ambient-освещённости.

Оценка методом Монте-Карло с плотностью \(p(\omega)\):

\[
A\approx\frac1N\sum_{i=1}^{N}\frac{V_i\cos\theta_i}{\pi\,p(\omega_i)}.
\]

Два стандартных выбора:

- равномерная плотность на полусфере \(p=1/(2\pi)\) даёт \(A\approx\frac2N\sum V_i\cos\theta_i\);
- косинусная плотность \(p=\cos\theta/\pi\) сокращает косинус и даёт просто \(A\approx\frac1N\sum V_i\).

Шейдер SSAO делает третью вещь: направления распределены равномерно, а суммируется просто \(V_i\) без косинуса (`assets/engine/shaders/render/portable/ssao.frag.glsl:L48-L49`). Для бинарной видимости без поправки на расстояние это оценка доли телесного угла \(\bar V=\frac1{2\pi}\int_{\Omega^+}V\,d\omega\).

!!! info "Вывод"
    \(\bar V\) и \(A\) совпадают на открытой поверхности (оба 1) и в глухой полости (оба 0), но различаются между ними. Пусть видимая часть неба — конус с полууглом \(\alpha\) вокруг нормали. Тогда \(\bar V=1-\cos\alpha\), а \(A=\frac1\pi\int_0^{2\pi}\!\!\int_0^{\alpha}\cos\theta\sin\theta\,d\theta\,d\varphi=\sin^2\alpha\). При \(\alpha=60^\circ\) получаем \(\bar V=0.5\) против \(A=0.75\): у полусферной оценки без косинусного веса результат темнее. В §5.1 посмотрим, как GTAO учитывает косинус.

### 3.2 Равномерные направления на полусфере и золотой угол

В сферических координатах \(d\omega=\sin\theta\,d\theta\,d\varphi\). Подстановка \(z=\cos\theta\) даёт \(d\omega=dz\,d\varphi\). Значит, чтобы направления были равномерны по телесному углу, достаточно брать \(z\) равномерно на \([0,1]\) и \(\varphi\) равномерно на \([0,2\pi)\) (теорема Архимеда о площади шарового пояса). Шейдер делает это детерминированно, без случайных чисел:

\[
z_i=\frac{i+\tfrac12}{N},\qquad \varphi_i=\left(i+\tfrac12\right)\psi,\qquad \psi=\pi\,(3-\sqrt5)\approx 2.399963\ \text{рад}\ (137.5^\circ),
\]

\[
\omega_i=\sqrt{1-z_i^2}\,\cos\varphi_i\;\mathbf t+\sqrt{1-z_i^2}\,\sin\varphi_i\;\mathbf b+z_i\,\mathbf n.
\]

Здесь \(\mathbf t,\mathbf b,\mathbf n\) — ортонормированный базис в точке. Слои \(z_i\) разбивают полусферу на \(N\) поясов равной площади (стратификация по \(z\)), а золотой угол \(\psi\) разводит точки по азимуту: отношение \(\psi/2\pi=1-1/\Phi\approx0.382\) иррационально и «хуже всего» приближается рациональными числами, поэтому никакие две точки не оказываются на одном меридиане, а соседние по индексу уходят друг от друга на почти максимальный угол. Это то же построение, что «решётка Фибоначчи» на сфере (см. §7).

Радиус зонда сжимается к точке:

\[
r_i=R\,(0.1+0.9\,z_i^2),\qquad \mathbf x_i=\mathbf p+r_i\,\omega_i.
\]

Для почти горизонтальных направлений (\(z\) мало) радиус близок к \(0.1R\). Такие зонды ловят окклюзию от контактных поверхностей. Направления вдоль нормали (\(z\to1\)) уходят на полный \(R\). Это эвристика, а не следствие интеграла: она просто смещает веса к близким перекрытиям, где AO заметнее.

### 3.3 Тест окклюзии, range check и ограничения глубины

Зонд \(\mathbf x_i\) проецируется на экран в пиксель \(\mathbf q_i\). Пусть \(z_s(\mathbf q_i)\) — view-глубина видимой поверхности в нём, \(z(\mathbf x_i)\) — view-глубина самого зонда, \(z_p\) — view-глубина исходной точки. Зонд считается закрытым, если он оказался *позади* видимой поверхности больше чем на bias \(b\):

\[
\delta_i=z(\mathbf x_i)-z_s(\mathbf q_i)>b.
\]

Одной проверки \(\delta_i>b\) недостаточно. Глубина не хранит толщину объектов: столб на переднем плане «закрывает» зонды фона, находящиеся на уровне головы, и вокруг силуэта появляется тёмный ореол. Поэтому вклад взвешивается range check:

\[
w_i=\operatorname{smoothstep}\!\left(0,1,\ \frac{R}{\max(\lvert z_p-z_s(\mathbf q_i)\rvert,\ 10^{-4})}\right),\qquad \operatorname{smoothstep}(0,1,t)=3t^2-2t^3\ \ (t\in[0,1]).
\]

Если разность глубин не превосходит \(R\), аргумент не меньше 1 и \(w_i=1\). Дальше вклад падает по кубической кривой smoothstep от \(R/|\Delta z|\). Итоговая оценка:

\[
\mathrm{AO}=\operatorname{clamp}\!\left(1-\frac1N\sum_{i=1}^{N}[\delta_i>b]\;w_i,\ 0,\ 1\right).
\]

!!! warning "Не подтверждено"
    Название «range check» и форма \(R/|\Delta z|\) под smoothstep — устоявшаяся практика (разбор в LearnOpenGL, глава SSAO), но источник формулы в самом движке не указан. Откуда взяты константы \(0.1,\,0.9\) и \(z^2\) в радиусе, по коду тоже не установить.

Ограничения глубины как источника геометрии:

1. Ни толщины, ни обратных сторон: всё, что за первой поверхностью, считается сплошным.
2. Геометрия за краем экрана отсутствует, поэтому AO у границ кадра слабее.
3. Результат зависит от камеры: поворот меняет, какие поверхности видны.
4. Если в пикселе проекции зонда виднеется небо (`sd >= 0.999999`), зонд пропускается и вклада не даёт (`assets/engine/shaders/render/portable/ssao.frag.glsl:L44-L46`).

### 3.4 Луч отражения и линейный march

Пусть \(\mathbf d=\operatorname{normalize}(\mathbf p-\mathbf e)\) — направление от камеры \(\mathbf e\) к точке. Отражённое направление \(\mathbf r=\mathbf d-2(\mathbf d\cdot\mathbf n)\,\mathbf n\) (GLSL `reflect`). Шаг march'а в мировых единицах \(s\) (`Step`), смещение старта \(b_r\) (`Bias`):

\[
\mathbf x_k=\mathbf p+b_r\,\mathbf n+k\,s\,\mathbf r,\quad k=1,\dots,64.
\]

Попадание на шаге \(k\): \(0<\delta_k<T\), где \(\delta_k=z(\mathbf x_k)-z_s(\mathbf q_k)\), а \(T\) — `Thickness`. Допустимая «толщина» \(T\) и шаг \(s\) связаны. Вдоль луча view-глубина меняется не более чем на \(s\) за шаг, поэтому \(\delta\) растёт не быстрее \(s\) (при почти плоской поверхности). Если \(s\le T\), то при переходе от \(\delta_k\le0\) к \(\delta_{k+1}>0\) значение \(\delta_{k+1}\in(0,s]\subset(0,T)\), и пересечение не проскакивает мимо слоя. Значения по умолчанию \(s=0.15\), \(T=0.2\) этому условию удовлетворяют.

!!! info "Вывод"
    Условие \(s\le T\) — моя интерпретация выбора констант в `ssr.mat`, комментариев в коде нет. Для наклонных поверхностей глубина самой поверхности меняется между соседними пикселями, и гарантия пропадает.

Сколько пикселей занимает один шаг? Из урока C5.5 (§3.1 [экранная ошибка](../c5-virtual-geometry/screen-space-error.md)): отрезок длины \(e\) на глубине \(z\), перпендикулярный лучу, занимает \(eK/z\) пикселей, где \(K=\tfrac{H}{2}P_{11}=\tfrac{H}{2\tan(\varphi/2)}\). При \(H=1080\), \(\varphi=60^\circ\) имеем \(K\approx935\), а шаг \(s=0.15\) даёт примерно \(140/z\) пикселей:

| z, м | 2 | 5 | 20 | 50 | 140 |
|---|---|---|---|---|---|
| пикселей за шаг | 70 | 28 | 7 | 2.8 | 1 |

Шаг постоянен в *мире*, а не на экране. Вблизи он перепрыгивает десятки пикселей (тонкие детали теряются, выручает только \(T\)), вдали делает меньше пикселя и тратит выборки зря. Предельная дальность отражения \(64\cdot0.15=9.6\) единицы.

### 3.5 Confidence для SSR

\[
c=e\cdot\left(1-\frac{k}{64}\right)\cdot(1-\rho),\qquad e=\operatorname{clamp}\bigl(10\min(u,\,v,\,1-u,\,1-v),\,0,\,1\bigr).
\]

Здесь \((u,v)\) — экранные координаты точки попадания, \(k\) — номер шага, \(\rho\) — roughness пикселя. Три множителя отвечают на три вопроса:

- **\(e\)**: попадание у края экрана ненадёжно, потому что при малом повороте камеры точка исчезнет. Fade идёт по 10% ширины и высоты кадра.
- **\(1-k/64\)**: чем дальше нашли попадание, тем больше накопленная ошибка и тем вероятнее, что мы попали «не в то».
- **\(1-\rho\)**: один зеркальный луч изображает лепесток BRDF только при гладкой поверхности. У шероховатой он дал бы неправильно резкое отражение, поэтому при \(\rho\to1\) вес уходит в 0, и остаётся IBL с предфильтром.

Результат записывается предумноженным: `rgb = L(q) * c`, `a = c`.

### 3.6 Однократный диффузный отскок: формфакторы

Диффузная поверхность с альбедо \(\rho_d\) отражает \(L_o=\frac{\rho_d}{\pi}E\), где освещённость \(E(\mathbf p)=\int_{\Omega}L_i(\omega)\cos\theta_i\,d\omega\). Если свет приходит от поверхностей сцены, перейдём от телесного угла к площади: для малого участка \(dA_j\) с нормалью \(\mathbf n_j\) на расстоянии \(d\) под углом \(\theta_j\) к своей нормали

\[
d\omega=\frac{\cos\theta_j}{d^2}\,dA_j\quad\Rightarrow\quad E(\mathbf p)=\int_A L(\mathbf q)\,\frac{\cos\theta_i\cos\theta_j}{d^2}\,V(\mathbf p,\mathbf q)\,dA.
\]

Это уравнение излучательности (radiosity, формфактор из теории Коэна и Уоллеса). Дискретизируя по \(M\) выбранным пикселям, получаем

\[
E\approx\sum_{j=1}^{M}L_j\,\frac{\max(\mathbf n\cdot\omega_j,0)\;\max(\mathbf n_j\cdot(-\omega_j),0)}{d_j^2}\,\Delta A_j.
\]

SSGI движка устроен так же, с двумя упрощениями: делитель \(d^2\) заменён на \(1+d^2\) (чтобы не было сингулярности при \(d\to0\)), а площади \(\Delta A_j\) заменены одной константой `Strength/16`. Выбор пикселей — «подсолнух» Фогеля: угол \(a_i=i\psi\), радиус \(r_i=R_{px}\sqrt{(i+\tfrac12)/16}\); корень даёт равную площадь экрана на каждую выборку.

\[
w_j=\frac{\max(\mathbf n\cdot\omega_j,0)\,\max(\mathbf n_j\cdot(-\omega_j),0)}{1+d_j^2},\qquad \mathrm{rgb}=\frac{S}{16}\sum_j L_j w_j,\qquad c=\operatorname{clamp}\Bigl(\sum_j w_j,0,1\Bigr).
\]

!!! info "Вывод"
    Видимость \(V(\mathbf p,\mathbf q)\) в шейдере не проверяется: она неявно равна 1. Если между точкой и выбранным пикселем стоит стена, пиксель за ней всё равно «светит» через неё. Размер выборки задан в *пикселях* (`Radius = 48`), поэтому мировой радиус сбора растёт линейно с расстоянием: при \(K\approx935\) это около 5 см на глубине 1 м, 0.5 м на 10 м и 5 м на 100 м. Оба наблюдения следуют из кода и формулы \(\text{px}=eK/z\), на экране не проверялись.

### 3.7 Смешивание по confidence

Пусть \(S\) — освещённая сцена (включая IBL), \(\mathrm{Spec}\) и \(\mathrm{Diff}\) — отдельно записанные вклады IBL (зеркальный и диффузный), \(W=F_0A+B\) — вес split-sum (урок C3.5), \(c_r\) и \(c_g\) — confidence SSR и SSGI, \(g=w_{GI}\,c_g\) с глобальным множителем \(w_{GI}\) (`IndirectWeight`, 0.15), \(\rho_d(1-m)/\pi\) — диффузный отклик. Версия compose с окружением:

\[
C=\max\Bigl(S-\mathrm{Spec}\,c_r-\mathrm{Diff}\,g+(L_{hit}c_r)\odot W+L_{GI}\,\tfrac{\rho_d(1-m)}{\pi}\,g,\ 0\Bigr).
\]

Так как `reflection.rgb` уже умножен на \(c_r\), зеркальная часть превращается в линейную интерполяцию \(\mathrm{Spec}\to W\odot L_{hit}\) с весом \(c_r\). Диффузная часть заменяется на сбор SSGI только на долю \(g\le0.15\). Подробности и код в §5.4.

## 4. Алгоритм по шагам

```text
SSAO(pixel):                       // половинное разрешение
  d = Depth(uv); если небо: AO = 1
  p = world(uv, d); n = Normals(uv); (t, b) = базис вокруг n
  occ = 0
  для i = 0 .. N-1:                // N = clamp(Samples, 1, 32), по умолчанию 16
    z = (i+0.5)/N;  a = (i+0.5)*golden;  r = R*(0.1 + 0.9*z*z)
    x = p + r * (t*cos a*sqrt(1-z²) + b*sin a*sqrt(1-z²) + n*z)
    q = project(x); если вне экрана: continue
    zs = viewDepth(world(q, Depth(q)))
    если viewDepth(x) - zs > bias: occ += smoothstep(R / max(|viewDepth(p)-zs|, 1e-4))
  AO = clamp(1 - occ/N)

SSR(pixel):
  r = reflect(normalize(p - eye), n);  x = p + n*bias
  для k = 0 .. 63:
    x += r * step;  q = project(x); если вне экрана: break
    zs = viewDepth(world(q, Depth(q)));  delta = viewDepth(x) - zs
    если 0 < delta < thickness:
       c = edgeFade(q) * (1 - k/64) * (1 - roughness)
       return (Scene(q) * c, c)
  return (0, 0)

SSGI(pixel):
  для i = 0 .. 15: сэмпл q по спирали Фогеля радиуса R пикселей
     omega = normalize(world(q) - p);  w = max(n·omega,0) * max(n_q·(-omega),0) / (1 + d²)
     sum += Scene(q) * w;  conf += w
  return (sum * Strength/16, clamp(conf))
```

Порядок в кадре — три стадии GTAO и `ScreenSpaceShadows` до `Lighting`, затем `SSR` и `SSGI` читают результат `Lighting` (или `EnvironmentScene` в пайплайнах с IBL), `Compose` собирает сумму. Это значит, что SSR отражает только то, что уже освещено в этом кадре и не содержит прозрачных объектов (стадия `Transparent` идёт после `Compose`).

## 5. Как это сделано в IkigaiEngine

### 5.1 Окклюзия по полусфере и по горизонту

Полусферный вариант SSAO реализует §3.2–§3.3. Для каждой выборки глубина читается в центре выбранного текселя. `assets/engine/shaders/render/portable/ssao.frag.glsl:L38-L49`

```glsl
float occ=0; int count=clamp(data_UBO.Samples,1,32);
for(int i=0;i<32;++i) { if(i>=count) break;
float fi=float(i)+0.5,z=fi/float(count),a=fi*2.399963;
vec3 sampleDirection=tangent*cos(a)*sqrt(1-z*z)+b*sin(a)*sqrt(1-z*z)+n*z;
vec3 samplePos=p+sampleDirection*data_UBO.Radius*(0.1+0.9*z*z);
vec3 projected=projectWorld(samplePos); if(!inside(projected.xy)||projected.z<=0) continue;
ivec2 samplePixel=min(ivec2(projected.xy*vec2(size)),size-1);
float sd=texelFetch(Depth,samplePixel,0).r; if(sd>=0.999999) continue;
float actual=viewDepth(worldPosition((vec2(samplePixel)+0.5)/vec2(size),sd));
float delta=viewDepth(samplePos)-actual;
occ+=step(data_UBO.Bias,delta)*smoothstep(0,1,data_UBO.Radius/max(abs(viewDepth(p)-actual),1e-4));
} Color=vec4(vec3(clamp(1-occ/float(count),0,1)),1);
```

Параметры в `assets/engine/materials/render/portable/ssao.mat:L9-L11`: `Radius = 0.5`, `Bias = 0.025`, `Samples = 16`. Формулы §3.2–§3.3 совпадают с кодом буквально.

**GTAO в базовом пайплайне.** Вместо суммы проб по полусфере используем углы горизонта в сечениях, проходящих через направление взгляда. Для одного сечения измеряем видимую часть дуги между двумя препятствиями.

1. `GtaoDepth` берёт минимум глубины в блоке 2×2 и сохраняет UV исходного пикселя. Дальний образец можно восстановить именно в том месте, где была найдена ближайшая поверхность. `assets/engine/shaders/render/portable/gtaoDepth.frag.glsl:L8-L18`
2. `GtaoRaw` делает шаги в обе стороны от центра. Для смещения больше шести пикселей используется `HalfDepth`. Координата шага пропорциональна квадрату доли пройденного радиуса, поэтому около центра выборки плотнее. Копланарные точки и точки за радиусом отбрасываются. `assets/engine/shaders/render/portable/gtao.frag.glsl:L11-L38`
3. В плоскости сечения строится проекция нормали. Пусть её длина равна \(s\), угол относительно взгляда — \(\gamma\), а два горизонта — \(h_0,h_1\). Шейдер интегрирует дугу по формуле §7 и делит сумму по сечениям на сумму для открытой полусферы. Для открытого случая \(h_0=\gamma-\pi/2\), \(h_1=\gamma+\pi/2\). Подстановка даёт \(s(\cos\gamma+\gamma\sin\gamma)\), то есть вклад в `openSum`. `assets/engine/shaders/render/portable/gtao.frag.glsl:L52-L74`
4. `GtaoFilter` берёт окрестность 3×3 в половинном разрешении и восстанавливает полный размер. Вес падает при отличии глубины, а совпадение нормалей входит в восьмой степени. При отсутствии подходящих соседей возвращается единица. `assets/engine/shaders/render/portable/gtaoFilter.frag.glsl:L10-L24`

!!! info "Вывод"
    При \(\gamma=0\), \(h_0=-\pi/2\), \(h_1=\pi/2\) видимость равна 1. Если с одной стороны препятствие сдвинуло горизонт до \(h_1=0\), результат равен 0.5. При нормалях с углом 60° фильтр оставляет от веса лишь \(0.5^8=1/256\). Это помогает сохранить границу двух поверхностей.

В `Lighting` окклюзия умножает фоновый свет и вклад ambient-источников. `assets/engine/shaders/render/portable/lightingBody.glsl:L79` `assets/engine/shaders/render/portable/lightingBody.glsl:L98-L106`

### 5.2 SSR

Цикл (`assets/engine/shaders/render/portable/ssr.frag.glsl:L34-L46`):

```glsl
vec3 direction=reflect(normalize(p-engine_UBO.ViewPos),n);
vec3 ray=p+n*data_UBO.Bias;
for(int i=0;i<64;++i) {
ray+=direction*data_UBO.Step;
vec3 q=projectWorld(ray); if(!inside(q.xy)||q.z<=0) break;
float sd=texture(Depth,q.xy).r; if(sd>=0.999999) continue;
float delta=viewDepth(ray)-viewDepth(worldPosition(q.xy,sd));
if(delta>0 && delta<data_UBO.Thickness) {
float edge=clamp(min(min(q.x,q.y),min(1-q.x,1-q.y))*10,0,1);
float confidence=edge*(1-float(i)/64)*(1-texture(Roughness,UV).r);
Color=vec4(texture(Scene,q.xy).rgb*confidence,confidence); break;
}
}
```

Константы: `Step = 0.15`, `Thickness = 0.2`, `Bias = 0.03` (`assets/engine/materials/render/portable/ssr.mat:L9-L11`). Отличия от McGuire & Mara и промышленных SSR:

- **Шаг в мире, а не по пикселям.** Нет 2D DDA с перспективно-корректной интерполяцией \(1/z\) и нет гарантии «не пропустить пиксель» (§3.4).
- **Нет бинарного уточнения** после попадания; точка попадания берётся с шагом \(s\).
- **Нет иерархии (HZB).** Шейдер привязывает только `Depth`, `Normals`, `Scene`, `Roughness` (`assets/engine/shaders/render/portable/ssr.frag.glsl:L12-L15`). HZB в движке есть, но для occlusion culling GPU-сцены (`src/engine/renderModule/gameRenderer.cpp:L1112-L1122`, урок C5.3).
- **Один зеркальный луч**, без конуса и без стохастики: ширину лепестка заменяет множитель \((1-\rho)\).
- **Небо не попадание.** Пиксели с `sd >= 0.999999` пропускаются, и луч, ушедший в небо, ничего не вернёт: отражение неба заполнит IBL.
- **`Scene` — текущий кадр до TAA**, без отражений второго порядка.

### 5.3 SSGI

(`assets/engine/shaders/render/portable/ssgi.frag.glsl:L33-L44`):

```glsl
float confidence=0;
for(int i=0;i<16;++i) {
float a=float(i)*2.399963,r=sqrt((float(i)+0.5)/16.0)*data_UBO.Radius;
vec2 uv=UV+vec2(cos(a),sin(a))*r/engine_UBO.ViewportSize;
if(!inside(uv)) continue; float sd=texture(Depth,uv).r; if(sd>=0.999999) continue;
vec3 q=worldPosition(uv,sd),delta=q-p; float distance=length(delta);
if(distance<1e-4) continue;
vec3 direction=delta/distance; vec3 otherNormal=normalize(texture(Normals,uv).xyz);
float weight=max(dot(n,direction),0)*max(dot(otherNormal,-direction),0)/(1+distance*distance);
sum+=texture(Scene,uv).rgb*weight;
confidence+=weight;
} Color=vec4(sum*(data_UBO.Strength/16),clamp(confidence,0,1));
```

`Radius = 48` пикселей и `Strength = 1` (`assets/engine/materials/render/portable/ssgi.mat:L9-L10`). Обратите внимание, что азимут тут `i * psi` без смещения \(\tfrac12\), в отличие от SSAO (`fi = i + 0.5`). На качество это не влияет.

### 5.4 Compose

Базовая версия просто складывает три текстуры (`assets/engine/shaders/render/portable/compose.frag.glsl:L15`: `Scene + Reflection + Indirect`). Это работает, потому что в `migrated.json` нет IBL-вклада, который нужно вычитать. Версия с окружением (`assets_packs/environment/shaders/render/portable/environmentCompose.frag.glsl:L22-L28`):

```glsl
vec3 scene=texture(Scene,UV).rgb;vec4 reflection=texture(Reflection,UV);
vec4 indirect=texture(Indirect,UV);
float confidence=clamp(reflection.a,0,1),giWeight=clamp(data_UBO.IndirectWeight,0,1)*clamp(indirect.a,0,1);
vec4 albedo=texture(Albedo,UV);
vec3 spec=texture(Specular,UV).rgb,diff=texture(Diffuse,UV).rgb;
vec3 diffuseWeight=albedo.rgb*(1-albedo.a)/3.14159265;
Color=vec4(max(scene-spec*confidence-diff*giWeight+reflection.rgb*texture(Weight,UV).rgb+indirect.rgb*diffuseWeight*giWeight,vec3(0)),1);
```

Это формула из §3.7. Стадия `Lighting` в таком пайплайне пишет три дополнительные цели `SpecularIBL`, `DiffuseIBL`, `SpecularWeight` (`assets_packs/environment/shaders/render/portable/environmentLighting.frag.glsl:L23-L25`), и они подключены к `Compose` (`assets_packs/environment/renderPipeline/environment-ibl.json:L2236-L2250`). `IndirectWeight = 0.15` (`assets_packs/environment/materials/render/portable/environmentCompose.mat:L9`). Следствие: даже при \(c_g=1\) SSGI заменяет не более 15% диффузного IBL.

**Трассировка лучей в смеси.** В гибридных пайплайнах (`assets_packs/raytracing/renderPipeline/hybrid-reflections.json`) SSR остаётся первым уровнем: `SSRToRTContract` пересчитывает его выход в «радиацию с весом split-sum и альфой-confidence» (`assets_packs/raytracing/shaders/render/portable/rayReflectionFallback.frag.glsl:L5`: `rgb * Weight / a`). Дальше RT-шейдер решает, где вообще трассировать: условие `confidence < SsrSkipConfidence` стоит на `assets_packs/raytracing/shaders/raytracing/glossyReflectionShared.glsl:L67-L69`, а смешивание — в строках `assets_packs/raytracing/shaders/raytracing/glossyReflectionShared.glsl:L74-L78`:

```glsl
        float rayWeight=1.0-smoothstep(0.8,SsrSkipConfidence,confidence);
        fallback=mix(ibl,traceGlossy(p,n,v,rough,f0,ibl),rayWeight);
    }
    float glossyWeight=glossyTraceWeight(rough);
    vec3 reflected=mix(ibl,mix(fallback,ssr.rgb,confidence),glossyWeight);
```

Здесь `fallback` по умолчанию равен `ibl`, а `confidence` — альфа SSR. `SsrSkipConfidence = 0.9` (`assets_packs/raytracing/shaders/raytracing/glossyReflectionShared.glsl:L22`), а при шероховатости не ниже 0.8 трассировка вообще не запускается и пишется чистый IBL (`assets_packs/raytracing/shaders/raytracing/glossyReflectionShared.glsl:L64`, константа в `assets_packs/shading_shared/shaders/raytracing/glossyReflectionRoughness.glsl:L1`). Получается иерархия доверия: экран \(\to\) лучи \(\to\) IBL. Там, где SSR уверен (\(c\ge0.9\)), лучи не запускаются, там, где не уверен (\(c<0.8\)), результат берётся из лучей, между ними идёт сглаженный переход. Отдельно `rayHybridCompose` использует альфу как \(c_r\) и либо умножает `reflection.rgb` на неё (RT-режим), либо на `Weight` (экранный режим) (`assets_packs/raytracing/shaders/render/portable/rayHybridCompose.frag.glsl:L16-L30`). RT-часть подробно разобрана в уроках [rt-effects-denoise](../c4-rt-gi/rt-effects-denoise.md) и [screen-probes](../c4-rt-gi/screen-probes.md).

## 6. Стоимость

**Выборки на кадр** для Full HD. Первые две стадии GTAO, SSR и SSGI работают на сетке 960×540. Оценка по коду, без учёта кэша.

| Эффект | Чтений текстур на пиксель | Всего за кадр |
|---|---|---|
| GtaoDepth | 4 чтения глубины | 2.07 млн |
| GtaoRaw | 4 сечения × 2 стороны × 4 шага, плюс центральные глубина и нормаль | до 17.6 млн |
| GtaoFilter | 2 центральных чтения и до 9 пар AO и нормаль | до 41.5 млн |
| SSR | 1 глубина + 1 нормаль + до 64 глубин + roughness и цвет в точке попадания | до 35 млн (худший случай) |
| SSGI | 1 + 1 + 16 × (глубина, нормаль, цвет) = 50 | около 26 млн |

Для `GtaoRaw` верхняя оценка числа шагов равна \(2\cdot\mathrm{Slices}\cdot\mathrm{Steps}\). Оба параметра ограничены диапазоном 1–8, по умолчанию оба равны 4. При выходе за экран поиск по стороне прерывается. `assets/engine/materials/render/portable/gtao.mat:L8-L13` `assets/engine/shaders/render/portable/gtao.frag.glsl:L14-L20` `assets/engine/shaders/render/portable/gtao.frag.glsl:L52-L53`

**Память.** В базовом пресете `GtaoDepth`, `GtaoRaw`, `Reflection`, `Indirect` занимают по \(518\,400\cdot16\) байт, а `AO` — \(2\,073\,600\cdot16\) байт. В сумме это около 63.3 МиБ для пяти целей `RGBA_FLOAT`. `assets/engine/renderPipeline/migrated.json:L187-L236` `assets/engine/renderPipeline/migrated.json:L273-L306` `src/engine/renderModule/backends/vk/driverVk.cpp:L139`

**Измерение.** В профайлере запишите время каждой из трёх стадий GTAO, SSR и SSGI. Изменение числа шагов влияет прежде всего на `GtaoRaw`.

## 7. Альтернативы и современная практика

!!! abstract "Теория"
    - **Происхождение AO.** S. Zhukov, A. Iones, G. Kronin, «An Ambient Light Illumination Model», Rendering Techniques (EGWR) 1998; H. Landis, «Production-Ready Global Illumination», SIGGRAPH 2002 course notes (RenderMan). Определение §3.1 — оттуда.
    - **Crytek SSAO.** M. Mittring, «Finding Next Gen: CryEngine 2», SIGGRAPH 2007 (Advanced Real-Time Rendering course). Зонды в *сфере* вокруг точки без нормали; на плоскости половина зондов оказывается под поверхностью, что даёт базовый 50% серый. Нормально-ориентированная полусфера (как в движке) это убирает.
    - **Практическое пособие.** J. de Vries, *LearnOpenGL*, глава «SSAO»: полусферное ядро, поворот шумом, range check, blur.
    - **HBAO.** L. Bavoil, M. Sainz, R. Dimitrov, «Image-Space Horizon-Based Ambient Occlusion», SIGGRAPH 2008 Talks (NVIDIA). Вместо точек в объёме по нескольким азимутальным срезам ищется *угол горизонта* по карте глубины, что даёт меньше шума при том же числе чтений.
    - **GTAO.** J. Jimenez, X. Wu, A. Pesce, A. Jarabo, «Practical Real-Time Strategies for Accurate Indirect Occlusion», SIGGRAPH 2016 (Physically Based Shading course). Для среза с горизонтами \(h_1,h_2\) и проекцией нормали под углом \(\gamma\) косинус-взвешенная видимость берётся в замкнутой форме \(\hat a=\tfrac14\bigl(-\cos(2h_1-\gamma)+\cos\gamma+2h_1\sin\gamma\bigr)+\tfrac14\bigl(-\cos(2h_2-\gamma)+\cos\gamma+2h_2\sin\gamma\bigr)\); добавлены учёт толщины и дешёвое приближение многократного отражения по альбедо. Открытая реализация — Intel XeGTAO.
    - **Решётка Фибоначчи.** Á. González, «Measurement of Areas on a Sphere Using Fibonacci and Latitude–Longitude Lattices», Mathematical Geosciences, 2010: равномерные по площади точки на сфере с шагом золотого угла по азимуту.
    - **SSR.** M. McGuire, M. Mara, «Efficient GPU Screen-Space Ray Tracing», Journal of Computer Graphics Techniques 3(4), 2014: 2D DDA в экранном пространстве с перспективно-корректной интерполяцией \(1/z\), шаг ровно в один пиксель, thickness и уточнение. Иерархический вариант — Y. Uludag, «Hi-Z Screen-Space Cone-Tracing», GPU Pro 5, 2014; стохастический с denoise — T. Stachowiak, «Stochastic Screen-Space Reflections», SIGGRAPH 2015 (Advances in Real-Time Rendering).
    - **SSGI.** T. Ritschel, T. Grosch, H.-P. Seidel, «Approximating Dynamic Global Illumination in Image Space», I3D 2009 (SSDO): выборки в экранном пространстве с проверкой видимости и вторым цветным отскоком.

**Как устроен иерархический трейс (идея).** Строится пирамида глубины, в каждом тексель уровня \(m\) хранится *ближайшая* глубина области \(2^m\times2^m\) (для HZB culling это обычно max/min, в зависимости от направления глубины). Луч идёт по клеткам: если в текущей клетке уровня \(m\) глубина луча не пересекает хранимый диапазон, пересечение невозможно, и можно прыгнуть через всю клетку и подняться на уровень выше. Иначе спуститься на уровень ниже. Число итераций около \(O(\log\max(W,H))\) на пустых участках вместо \(O(\text{длина}/\text{пиксель})\) у линейного прохода. Это тот же приём, что HZB occlusion culling в уроке C5.3, только вместо ограничивающей сферы по стороне глубины идёт луч.

**Что выбирает движок и почему это нормально для обучения.** Линейный world-space march с константной толщиной и confidence-fallback — это минимальная реализация, которую можно проверить глазами и прочитать за минуту. Её слабые места (шаг, толщина, один луч) известны и закрываются как раз уровнями выше по иерархии доверия: RT-лучами и screen probes. В индустрии практика та же, что в §5.4: экранный трейс остаётся *первым* дешёвым уровнем, а ненадёжные пиксели догоняет запасной источник (Frostbite и Unreal используют SSR/screen-traces поверх probe- или RT-отражений).

## 8. Упражнения

1. **Оценка против физического AO (на бумаге).** Для конуса видимого неба с полууглом \(\alpha\) выведите \(\bar V=1-\cos\alpha\) и \(A=\sin^2\alpha\) (§3.1). Постройте таблицу для \(\alpha=30^\circ,60^\circ,90^\circ\) и найдите \(\alpha\), при котором разность \(A-\bar V\) максимальна (подсказка: приравняйте производные). Объясните, почему движку это «не мешает» на практике, и предложите, как получить \(A\) из того же ядра, не меняя число выборок (умножить на \(2z_i\), см. §3.1).
2. **Распределение ядра (эксперимент).** Во временной CPU-программе в `testModule/` (не в движке) сгенерируйте \(N=16\) направлений по формулам §3.2. Постройте гистограмму \(z\), проверьте равномерность по поясам и минимальное угловое расстояние между парами. Сравните с \(N=16\) случайными направлениями и с \(N=32\). Как зависит минимальное расстояние от \(N\)?
3. **Шаг SSR в пикселях.** Выведите \(\text{px/шаг}=sK/z\) и продолжите таблицу §3.4 для 4K (\(H=2160\)). На какой глубине шаг становится меньше пикселя? Предложите схему адаптивного шага «не меньше пикселя и не больше \(T\)» и оцените, во сколько раз она сократила бы число шагов на глубине 20 м. Постановка в духе McGuire & Mara: сколько шагов нужно DDA для луча длиной 400 пикселей?
4. **Замеры стадий.** В тестовом сценарии измените `data_UBOSteps` в копии `gtao.mat` с 2 до 4 и 8 при фиксированном `data_UBOSlices=4`. Снимите времена `GtaoDepth`, `GtaoRaw`, `GtaoFilter`. Почему число чтений фильтра не растёт при таком изменении?

## См. также

- Движок: [Освещение и тени](../../engine/rendering/lighting-shadows-post.md), [Окружение](../../engine/rendering/environment.md), [Постобработка](../../engine/rendering/post-processing.md), [GI и трассировка лучей](../../engine/rendering/gi-raytracing.md), [GI на screen probes](../../engine/rendering/gi-screen-probes-sdf.md), [Pipeline JSON](../../engine/rendering/pipeline-json.md).
- Вики: `docs/wiki/entities/deferred-lighting.md`.
- Уроки: [C3.1 PBR](pbr.md), [C3.2 Deferred](deferred.md), [C3.5 IBL и split-sum](ibl-split-sum.md), [C3.6 TAA](taa.md), [C0.2 Проекции](../c0-math/projections.md), [C4 Screen probes](../c4-rt-gi/screen-probes.md), [C4 RT-эффекты и denoise](../c4-rt-gi/rt-effects-denoise.md), [C5 HZB occlusion](../c5-virtual-geometry/hzb-occlusion.md).
