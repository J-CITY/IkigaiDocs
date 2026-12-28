---
title: "C4.4 Screen-space probe GI"
description: "Как собрать диффузное глобальное освещение из разреженной сетки экранных зондов: косинусная выборка направлений, иерархическая трассировка по HZB, цепочка трассировки, интегрирование E/π и временная и пространственная фильтрация"
verified_at: ebeca4c9
---

# C4.4 Screen-space probe GI

Предыдущие уроки модуля C4 строили ускоряющие структуры и аппаратные RT-эффекты. Здесь мы разберём путь, который не требует ни одного аппаратного луча: непрерывное диффузное GI из буфера глубины, нормалей и уже освещённого кадра. Справочное описание подсистемы находится на странице [Screen probes, SDF и surface cache](../../engine/rendering/gi-screen-probes-sdf.md). Следующий урок ([C4.5](sdf-tracing.md)) добавляет к этой цепочке программный SDF-трейс.

Предпосылки: C0.2 (матрица проекции, clip space и NDC), C3.4 (SSAO, SSR и SSGI), C3.6 (TAA, jitter и motion vectors).

## 1. Задача

Диффузное непрямое освещение в точке \(\mathbf x\) с нормалью \(\mathbf n\) — это освещённость (irradiance), то есть интеграл входящего радианса по полусфере. Честный расчёт для каждого пикселя 1080p означает миллионы пучков лучей в кадр. Ключевое наблюдение: диффузная освещённость меняется по поверхности **медленно**, кроме границ геометрии. Значит, её можно считать на разреженном множестве точек (зондов), а на остальные пиксели переносить интерполяцией, которая уважает геометрию (билатерально).

Что получаем в движке: один зонд на тайл 16×16 пикселей, по 64 луча на зонд, то есть около 0,25 луча на пиксель. Такого количества лучей мало для чистого изображения, поэтому половина алгоритма — это фильтрация: накопление по времени на сетке зондов, пространственный фильтр, билатеральный апсемпл и ещё один временной фильтр в полном разрешении.

Три конфигурации одного и того же набора стадий описаны на engine-странице. **Поставляется только первая** (экран и окружение): единственный пайплайн пакета `screen_probes` — `hybrid-sp.json`, его блок `ScreenProbes` не включает ни ray query, ни DDGI, ни SDF (`assets_packs/screen_probes/renderPipeline/rendering/hybrid-sp.json:L6751-L6779`). Остальные звенья цепочки существуют как код и шейдеры, но ни одним поставляемым JSON не подключены.

## 2. Базовые понятия

- **Радианс** \(L(\mathbf x,\boldsymbol\omega)\) — энергия света вдоль луча, Вт·ср⁻¹·м⁻². Это то, что «видит» камера и что хранится в HDR-кадре.
- **Освещённость** (irradiance) \(E(\mathbf x,\mathbf n)\) — интеграл \(L_i\cos\theta\) по полусфере. Для ламбертовской поверхности с альбедо \(\rho\) отражённый радианс равен \(\rho E/\pi\).
- **Зонд (probe)** — точка на поверхности, в которой мы один раз оцениваем освещённость и потом раздаём результат соседним пикселям.
- **Атлас радианса** — текстура, в которой каждому зонду отведён квадрат \(S\times S\) ячеек, по одной на направление луча. В движке \(S=\sqrt{\text{DirectionsPerProbe}}=8\).
- **HZB (hierarchical Z buffer)** — пирамида глубины, где каждый уровень хранит экстремум глубины по блоку \(2\times2\) предыдущего. Для трассировки нужна пирамида **ближайшей** глубины (минимум в движке, так как \(0\) — near).
- **Билатеральный фильтр** — усреднение с весами, которые зависят не только от расстояния на экране, но и от «похожести» геометрии: расстояния до плоскости и угла между нормалями.
- **Репроекция и дизокклюзия** — перенос значения из прошлого кадра по вектору скорости и проверка, что в прошлом кадре в этой точке была та же поверхность.
- **Уверенность (confidence)** — число \([0,1]\) в альфа-канале: насколько можно доверять GI-значению, чтобы композиция подмешала IBL там, где оно сомнительно.

```mermaid
flowchart LR
    GB["G-buffer<br/>Depth, Normals, Velocity"] --> HZ["SPHZBInit, SPHZBBuild<br/>пирамида min-глубины"]
    HZ --> PL["SPPlace<br/>1 зонд на тайл 16x16"]
    PL --> TR["SPTrace<br/>64 луча на зонд"]
    TR --> IN["SPIntegrate<br/>среднее = E/pi"]
    IN --> PT["SPProbeTemporal<br/>история на сетке зондов"]
    PT --> SP["SPSpatial<br/>билатеральный 3x3"]
    SP --> UP["SPUpsample<br/>4 зонда, до полного разрешения"]
    UP --> GT["GITemporal<br/>полноразмерный временной шаг"]
    GT --> CP["Compose с IBL"]
```

## 3. Математика

### 3.1 Освещённость как матожидание

\[
E(\mathbf x,\mathbf n)=\int_{H^2(\mathbf n)} L_i(\mathbf x,\boldsymbol\omega)\,\cos\theta\;d\boldsymbol\omega ,
\]

где \(H^2(\mathbf n)\) — полусфера вокруг нормали, \(\theta\) — угол между \(\boldsymbol\omega\) и \(\mathbf n\), \(d\boldsymbol\omega\) — элемент телесного угла. Метод Монте-Карло оценивает интеграл как \(\frac1N\sum f(\boldsymbol\omega_i)/p(\boldsymbol\omega_i)\), где \(p\) — плотность, по которой выбраны направления. Выберем \(p(\boldsymbol\omega)=\cos\theta/\pi\) (нормировка: \(\int\cos\theta\,d\boldsymbol\omega=\pi\)). Тогда

\[
\hat E=\frac1N\sum_{i=1}^{N}\frac{L_i\cos\theta_i}{\cos\theta_i/\pi}=\frac{\pi}{N}\sum_{i=1}^N L_i
\quad\Longrightarrow\quad
\frac{\hat E}{\pi}=\frac1N\sum_{i=1}^N L_i .
\]

Косинус и \(\pi\) сокращаются: **освещённость, делённая на \(\pi\), есть просто среднее радианса по косинусно-взвешенным направлениям**. Именно это число хранит `SPIntegrate` и именно его ожидает «контракт Indirect» в композиции: домножение на альбедо даёт отражённый радианс.

### 3.2 Косинусная выборка: диск Ширли–Чиу и подъём Малли

Нужно получить направления с плотностью \(\cos\theta/\pi\) из равномерных чисел квадрата. Метод Малли: выбрать точку равномерно в единичном диске (плотность по площади \(1/\pi\)) и поднять её на полусферу, \(z=\sqrt{1-x^2-y^2}\). Плотность по телесному углу выводится из проекции: элемент площади диска связан с телесным углом как \(dA=\cos\theta\,d\boldsymbol\omega\) (проекция поверхности полусферы на плоскость диска). Поэтому

\[
p(\boldsymbol\omega)=p_A\,\frac{dA}{d\boldsymbol\omega}=\frac1\pi\cos\theta .
\]

Остаётся отобразить квадрат \([-1,1]^2\) в диск **с сохранением площади** — тогда равномерная выборка квадрата даёт равномерную выборку диска, а равновеликие страты квадрата дают страты равного веса. Отображение Ширли–Чиу для \(|a|>|b|\) (первый октант сектора):

\[
r=a,\qquad \varphi=\frac{\pi}{4}\,\frac ba,\qquad (x,y)=r(\cos\varphi,\sin\varphi),
\]

для \(|a|\le|b|\) роли \(a,b\) меняются, а \(\varphi=\frac\pi2-\frac\pi4\frac ab\). Проверка сохранения площади: якобиан \(\partial(r,\varphi)/\partial(a,b)\) даёт \(dA_{disk}=r\,dr\,d\varphi=a\cdot da\cdot\frac{\pi}{4}\frac{db}{a}=\frac\pi4\,da\,db\) — константа, причём площадь квадрата 4, а диска \(\pi\), что и даёт \(\pi/4\).

!!! abstract "Теория"
    Shirley, Chiu, *A Low Distortion Map Between Disk and Square*, Journal of Graphics Tools 2(3), 1997 (концентрическое отображение). Косинусная выборка и метод Малли, а также стратифицированная (jittered) выборка разобраны в Pharr, Jakob, Humphreys, *Physically Based Rendering: From Theory to Implementation*, 4th ed., 2023 (главы о Монте-Карло интегрировании и о выборке).

### 3.3 Стратификация

Квадрат делится на \(S\times S\) ячеек, и в каждой берётся одна точка со случайным смещением (jitter). Для гладкого подынтегрального выражения стратифицированная оценка имеет дисперсию, убывающую быстрее, чем у независимой выборки (\(O(N^{-2})\) против \(O(N^{-1})\) для гладкой функции двух переменных), а для функций со скачками (границы теней) — порядка \(O(N^{-3/2})\). Так как отображение сохраняет площадь, страты на диске и в полусфере тоже равновесны: каждая ячейка вносит \(1/N\) от полной вероятности. Поэтому в интеграле можно просто **усреднить ячейки без весов**.

### 3.4 Что ищет луч в экранном пространстве

Луч \(\mathbf P(\tau)=\mathbf O+\tau\mathbf D\) переводится в экран: две точки \(\mathbf s_0\), \(\mathbf s_1\) (пиксели \(x,y\) и хранимая глубина \(z\)). Прямая в мире в экране тоже прямая, а величина \(1/z_{view}\) линейна по экранным координатам вдоль луча. Вывод: пусть \(x_{view}=x_0+\tau x_d\), \(z_{view}=z_0+\tau z_d\). Исключая \(\tau\), \(x_{view}=c+k z_{view}\) при постоянных \(c=x_0-z_0x_d/z_d\), \(k=x_d/z_d\). Тогда

\[
x_{ndc}=P_{11}\frac{x_{view}}{-z_{view}}=P_{11}\,(c\,u-k),\qquad u=\frac1{-z_{view}},
\]

то есть \(u\) — аффинная функция \(x_{ndc}\) (аналогично по \(y\)), а хранимая глубина \(z_{ndc}\) аффинна по \(u\). Следовательно, **глубина вдоль экранной проекции луча интерполируется линейно**, и можно маршировать по \(\mathbf s(t)=\mathbf s_0+t\,\Delta\mathbf s\), \(t\in[0,1]\), с шагом в пиксель, не считая обратных проекций.

Иерархический шаг. На уровне \(\ell\) ячейка пирамиды имеет сторону \(2^\ell\) пикселей и хранит \(z_{min}\) — глубину ближайшей поверхности под этой ячейкой. Если и вход \(z_{in}\), и выход \(z_{out}\) отрезка внутри ячейки **ближе** \(z_{min}\), луч не может столкнуться с поверхностью внутри, и его можно сразу переместить на границу ячейки и повысить уровень. Иначе уровень понижается. Условие попадания проверяется только на уровне 0, где \(z_{min}\) — точная глубина пикселя. Число шагов становится логарифмическим по длине луча в пустых областях.

Толщина. Буфер глубины — это поле высот: за первой поверхностью ничего не известно. Чтобы луч не «нырял» за любой объект, принимается попадание, только если луч оказался не глубже поверхности более чем на \(\text{Thickness}\) по линейной глубине: \(\operatorname{lin}(z_{ray})-\operatorname{lin}(z_{surf})\le\text{Thickness}\). Это эвристика, а не геометрическая истина: тонкий предмет большой глубины ошибочно «пропускает» лучи, а толстый — ошибочно перехватывает.

!!! abstract "Теория"
    Uludag, *Hi-Z Screen-Space Cone-Tracing*, GPU Pro 5, 2014; Stachowiak, Uludag, *Stochastic Screen-Space Reflections*, SIGGRAPH 2015, Advances in Real-Time Rendering (иерархическая трассировка по глубине и эвристика толщины).

### 3.5 Временное накопление: альфа = 1/длина

Пусть \(h_n\) — накопленное значение после \(n\) кадров, \(x_n\) — новая оценка. Среднее арифметическое пересчитывается онлайн:

\[
h_n=h_{n-1}+\frac{x_n-h_{n-1}}{n}=\operatorname{mix}\!\left(h_{n-1},x_n,\tfrac1n\right).
\]

Значит, **blend с \(\alpha=1/\text{length}\) — точное среднее, пока длина растёт**. Когда длина упирается в потолок \(L\) (`MaxHistory`), \(\alpha=1/L\) становится постоянной и фильтр превращается в экспоненциальное скользящее среднее: \(h_n=(1-\alpha)h_{n-1}+\alpha x_n\). Для независимых отсчётов с дисперсией \(\sigma^2\) дисперсия результата

\[
\operatorname{Var}[h]=\alpha^2\sigma^2\sum_{k\ge0}(1-\alpha)^{2k}=\frac{\alpha^2\sigma^2}{1-(1-\alpha)^2}=\frac{\alpha}{2-\alpha}\,\sigma^2 .
\]

Эффективное число независимых отсчётов \(N_{eff}=\sigma^2/\operatorname{Var}[h]=(2-\alpha)/\alpha=2L-1\). Для \(L=8\) (потолок на уровне зондов) \(N_{eff}=15\), для \(L=32\) (полное разрешение) \(N_{eff}=63\).

Дисперсию яркости движок ведёт инкрементально, без разности больших \(E[x^2]-E[x]^2\) в fp16:

\[
v_n=(1-\alpha)\bigl(v_{n-1}+\alpha\,\delta^2\bigr),\qquad \delta=x_n-\mu_{n-1}.
\]

Anti-lag: быстрое среднее (окно \(F\) кадров, \(\alpha_f=1/F\)) имеет стандартное отклонение \(\sigma_f=\sqrt{v\,\alpha_f/(2-\alpha_f)}\) — это та же формула для EMA. Если \(|\bar y_{fast}-\bar y_{hist}|>k\sigma_f\), освещение изменилось, а не просто сработал шум, и длина истории сбрасывается до \(F\).

!!! abstract "Теория"
    Schied et al., *Spatiotemporal Variance-Guided Filtering*, HPG 2017 (порядок «время, затем пространство», дисперсия как мера доверия); Salvi, *An Excursion in Temporal Supersampling*, GDC 2016 (зажим истории в окно по среднему и дисперсии, variance clipping); Finch, *Incremental calculation of weighted mean and variance*, University of Cambridge, 2009 (инкрементальная формула дисперсии).

## 4. Алгоритм по шагам

1. **HZB.** Нулевой уровень — копия глубины, остальные — минимум по блоку. Это пирамида *ближайшей* глубины, в отличие от HZB для отсечения, где хранится самая дальняя.
2. **Размещение.** Для тайла пробуются кандидаты; зонд — это пиксель с валидной (не небо) глубиной.
3. **Направления.** Для ячейки \((i,j)\) атласа: точка квадрата \(\mathbf u=(\,(i,j)+\mathbf j)/S\), где \(\mathbf j\) — джиттер, локальное направление по Ширли–Чиу + Малли, поворот на угол кадра и зонда, перевод в мировой базис нормали.
4. **Цепочка трассировки** для каждого луча по порядку: экранный трейс по HZB; при промахе SDF (если сконфигурирован); окружение. Ray query и DDGI вставляются отдельной стадией (в поставке отсутствуют).
5. **Интегрирование.** Среднее \(S^2\) значений ячеек зонда = \(\hat E/\pi\); среднее уверенностей = уверенность зонда.
6. **Временная репроекция зондов** с отбраковкой по поверхности, зажимом по соседям, \(\alpha=1/L\).
7. **Пространственный билатеральный фильтр** по зондам.
8. **Апсемпл** до полного разрешения по 4 ближайшим зондам.
9. **Полноразмерный временной фильтр** (GIDenoise) с теми же принципами.
10. **Композиция** с IBL по уверенности.

Псевдокод экранного шага (для одного луча):

```text
t = 1.5 * texelStep; level = 0
repeat MaxSteps times:
    if t >= tMax: return MISS
    cell = floor(s(t).xy / 2^level);  tExit = min(пересечение границы ячейки, tMax)
    closest = HZB[level][cell]
    if max(z(t), z(tExit)) < closest:      # весь отрезок перед поверхностями
        t = tExit + eps; level = min(level+1, maxLevel); continue
    if level > 0:
        if dz > 0 and z(t) < closest: t = max(t, t(z = closest))
        level -= 1; continue
    # level 0: точная глубина пикселя
    if lin(z_ray) - lin(closest) <= Thickness and поверхность лицевая и не плоскость зонда: return HIT
    t = tExit + eps
```

## 5. Как это сделано в IkigaiEngine

### 5.1 Размещение зондов

Один зонд на тайл `TileSize`² (16 по умолчанию). Для тайла пробуются четыре хэшированных кандидата со сдвигом последовательности R2 по номеру кадра (или фиксированным 0,5 при `StablePlacement`), затем грубый скан с шагом `tile/4`. В `ProbeInfo` пишется смещение внутри тайла и флаг валидности (`assets_packs/screen_probes/shaders/indirectLighting/screenProbes/spPlace.comp.glsl:L22-L39`).

!!! info "Вывод"
    Выбирается **первый** кандидат с глубиной меньше `SP_SKY_DEPTH`, а не лучший по какому-либо критерию (`assets_packs/screen_probes/shaders/indirectLighting/screenProbes/spPlace.comp.glsl:L24-L30`). У Lumen, по описанию в докладах, есть адаптивное размещение дополнительных зондов у разрывов геометрии; в движке его нет: тайл с силуэтом получает один зонд, который может оказаться на любой из двух поверхностей, а билатеральные веса потом отбрасывают его для пикселей другой поверхности. Это объясняет возможные «утечки» и потери уверенности на границах.

Размеры текстур зондов выводятся из размера рендера целочисленным усечением: `static_cast<int>(base * Scale)` (`src/engine/renderModule/gameRenderer.cpp:L3747-L3752`) и масштабом \(1/\text{TileSize}\) для текстур зондов и \(S/\text{TileSize}\) для атласа (`src/engine/renderModule/renderGraph/screenProbeStage.cpp:L595-L596`).

!!! info "Вывод"
    При высоте 1080 получается \(\lfloor 1080/16\rfloor=67\) строк зондов (67,5 усекается), и нижние 8 строк пикселей не имеют своего тайла: билатеральный апсемпл берёт для них ближайшие зонды с перенормировкой весов, потому что зонд вне сетки получает вес 0 (`assets_packs/screen_probes/shaders/indirectLighting/screenProbes/spUpsample.comp.glsl:L13-L16`). Это следствие арифметики, а не проверенное наблюдение: на экране эффект не смотрели.

### 5.2 Направления

```glsl
// assets_packs/screen_probes/shaders/indirectLighting/screenProbes/screenProbeMath.glsl:L83-L95
    if(a.x!=0.0||a.y!=0.0) {
        float r,phi;
        if(abs(a.x)>abs(a.y)) {
            r=a.x;
            phi=0.78539816*(a.y/a.x);
        }
        else {
            r=a.y;
            phi=1.57079633-0.78539816*(a.x/a.y);
        }
        d=r*vec2(cos(phi),sin(phi));
    }
    return vec3(d,sqrt(max(0.0,1.0-dot(d,d))));
```

Это дословно формулы из 3.2. Квадрат делится на \(S\times S\) ячеек, к каждой добавляется джиттер: сумма по модулю 1 значения R2-последовательности от номера кадра и хэша зонда (поэтому он различен у соседних зондов и меняется от кадра к кадру); направление поворачивается на угол, декоррелированный по зонду и кадру, и переводится в мировой базис безветвевым ортобазисом Даффа и др. (`assets_packs/screen_probes/shaders/indirectLighting/screenProbes/screenProbeMath.glsl:L97-L119`). Все трассирующие стадии вызывают одну и ту же `spProbeDirection`, поэтому ray query и SDF-варианты, если они подключены, видят те же направления.

Зачем поворот и джиттер по кадрам: за \(L\) кадров зонд видит \(64L\) *разных* направлений, а не одни и те же 64. Это превращает временное накопление в продолжение квадратурной сетки, а не просто в сглаживание.

!!! abstract "Теория"
    Duff, Burgess, Christensen, Hery, Kensler, Liani, Villemin, *Building an Orthonormal Basis, Revisited*, JCGT 6(1), 2017. R2 — низкодискрепансная последовательность на основе пластикового числа (Roberts, 2018, блог «The Unreasonable Effectiveness of Quasirandom Sequences»; не рецензируемый источник).

### 5.3 Экранная трассировка

Начало луча смещено вдоль нормали на `max(0.002, 0.001 * viewDepth)` (`assets_packs/screen_probes/shaders/indirectLighting/screenProbes/spTraceShared.glsl:L120`). Длина луча ограничена дальней плоскостью, а при движении к камере — ближней, чтобы не пересечь её (`assets_packs/screen_probes/shaders/indirectLighting/screenProbes/spTraceShared.glsl:L33-L40`). Отрезок клиппируется по вьюпорту, а если его длина меньше пикселя (луч почти вдоль взгляда), он не трассируется (`assets_packs/screen_probes/shaders/indirectLighting/screenProbes/spTraceShared.glsl:L41-L53`). Ядро иерархического шага:

```glsl
// assets_packs/screen_probes/shaders/indirectLighting/screenProbes/spTraceShared.glsl:L72-L82
        if(max(zEntry,zExit)<closest) {
            // The whole segment inside this cell is in front of every surface below it.
            t=tExit+0.05*texelStep;
            level=min(level+1,maxLevel);
            continue;
        }
        if(level>0) {
            if(delta.z>0.0&&zEntry<closest)t=max(t,(closest-s0.z)/delta.z);
            --level;
            continue;
        }
```

Пирамида строится минимумом (`assets_packs/screen_probes/shaders/indirectLighting/screenProbes/spHzbClosest.comp.glsl:L16-L21`); её нулевой уровень — точная копия глубины (`assets_packs/gpu_cull/shaders/gpuDriven/hzb/hzbInit.comp.glsl:L2-L12`). Максимальный уровень задаёт `HzbMaxLevel` (6, то есть ячейки до 64 пикселей), число итераций — `MaxSteps` (64 в `hybrid-sp`, 48 по умолчанию).

На нулевом уровне попадание принимается при трёх условиях: толщина (\(\le\)`Thickness`), поверхность лежит в положительном полупространстве зонда (`dot(normal, surface-origin) > planeBias` — отсекает собственную плоскость при скользящих лучах), и поверхность обращена к лучу (`dot(surfaceNormal, dir) < 0` — отсекает заднюю сторону) (`assets_packs/screen_probes/shaders/indirectLighting/screenProbes/spTraceShared.glsl:L83-L97`).

### 5.4 Цепочка трассировки и «вид» выборки

Попадание читает **освещённый** кадр (`Scene`), то есть прямой свет, эмиссию и тени уже в нём. При валидной истории (`FrameState.x`) в точке репроекции подмешивается прошлый финальный HDR с весом `PreviousSceneWeight`: дешёвый многократный отскок, ведь прошлый кадр уже содержит прошлый GI (`assets_packs/screen_probes/shaders/indirectLighting/screenProbes/spTraceShared.glsl:L122-L135`). В `hybrid-sp` этот вес не задан и равен 0.

Звенья цепочки по порядку:

| Звено | Бит `ChainMask` | В `hybrid-sp` | Где |
|---|---|---|---|
| Экран (HZB) | 1 | да | `assets_packs/screen_probes/shaders/indirectLighting/screenProbes/spTraceShared.glsl:L30-L101` |
| Ray query (TLAS) | 2 | нет стадии | `assets_packs/screen_probes/shaders/indirectLighting/screenProbes/spRayQueryShared.glsl:L72-L117` |
| DDGI на конце луча | 4 | нет | `assets_packs/screen_probes/shaders/indirectLighting/screenProbes/spRayQueryShared.glsl:L142-L157` |
| Окружение | 8 | да | `assets_packs/screen_probes/shaders/indirectLighting/screenProbes/spTraceShared.glsl:L152-L155` |
| SDF (`SdfActive`) | 16 | нет (нет `SdfAtlas`) | `assets_packs/screen_probes/shaders/indirectLighting/screenProbes/spTraceShared.glsl:L136-L151` |

Порядок «дёшево и точно, потом дорого и грубо» стандартен для гибридных трассировщиков. Каждой выборке присваивается вид (`SP_KIND_*`) в альфа-канале; из него выводятся источник и уверенность: экранное попадание 1, попадание ray query или SDF `RayQueryConfidence` (0,9), остальное — `MissConfidence` (0,5) (`assets_packs/screen_probes/shaders/indirectLighting/screenProbes/screenProbeMath.glsl:L22-L62`). Точные значения видов подобраны так, чтобы быть точно представимыми в fp16 и сравниваться порогами (см. `spSampleSource`).

В `hybrid-sp` стадия `Compose` читает `SPIndirect` через `rayHybridCompose.mat` с `IndirectIsRT=1`. Пусть \(c\) — альфа зонда, \(w\) — `IndirectWeight`, \(g=\operatorname{clamp}(c,0,1)\operatorname{clamp}(w,0,1)\). По умолчанию \(w=1\). `assets_packs/screen_probes/renderPipeline/rendering/hybrid-sp.json:L4076-L4093` `assets_packs/raytracing/materials/render/portable/rayHybridCompose.mat:L6-L10`

Для диффузного вклада шейдер вычитает \(gD_{IBL}\) из сцены и добавляет \(g\,L_{probe}\,a(1-m)(1-F)\). Здесь \(D_{IBL}\) — диффузная часть окружения, \(L_{probe}\) — оценка \(E/\pi\), \(a\) — линейное albedo, \(m\) — metallic, \(F\) — приближение Френеля с учётом roughness. `assets_packs/raytracing/shaders/render/portable/rayHybridCompose.frag.glsl:L16-L29`

!!! info "Вывод"
    При \(c=0.25\) и \(w=1\) остаётся 75% исходного диффузного IBL, а расчёт по зонду получает вес 25%. При \(c=0\) сохраняется весь диффузный IBL.

### 5.5 Интегрирование

`SPIntegrate` суммирует \(S^2\) ячеек и делит на их число, умножая на `Intensity`; уверенность — среднее уверенностей выборок. Если хотя бы одна выборка невалидна, зонд обнуляется целиком (`assets_packs/screen_probes/shaders/indirectLighting/screenProbes/spIntegrate.comp.glsl:L22-L35`). Результат — \(\hat E/\pi\) из 3.1, без явных косинуса и плотности.

### 5.6 Временная репроекция зондов

Сетка зондов хранит три текстуры: усреднённое значение, метаданные (длина истории, дисперсия яркости, быстрая яркость) и геометрию (мировая позиция зонда и флаг наличия истории) (`assets_packs/screen_probes/shaders/indirectLighting/screenProbes/spProbeTemporal.comp.glsl:L2-L12`). Этапы:

1. Пиксель зонда переносится в прошлый кадр по `Velocity` и дельте джиттера камеры (`assets_packs/screen_probes/shaders/indirectLighting/screenProbes/spProbeTemporal.comp.glsl:L100-L101`).
2. **Дизокклюзия**: линейная глубина прошлого кадра в этой точке сравнивается с ожидаемой (проекция позиции матрицей прошлого кадра), нормали — по порогу косинуса (`tdSameSurface`) (`assets_packs/screen_probes/shaders/indirectLighting/denoise/temporalCommon.glsl:L44-L50`, `assets_packs/screen_probes/shaders/indirectLighting/screenProbes/spProbeTemporal.comp.glsl:L102-L109`).
3. Билинейно берутся четыре прошлых зонда, но каждый обязан лежать в плоскости текущего (по хранимой мировой позиции) и иметь близкую нормаль; веса билинейные плюс \(10^{-3}\) (`assets_packs/screen_probes/shaders/indirectLighting/screenProbes/spProbeTemporal.comp.glsl:L117-L131`). Хранение мировой позиции зонда, по-видимому, нужно потому, что при `StablePlacement = false` положение зонда в тайле меняется каждый кадр, и «тот же» зонд прошлого кадра не совпадает с текущим по пикселю.
4. История зажимается в \(\mu\pm\gamma\sigma\) по зондам 3×3, лежащим на той же поверхности (`assets_packs/screen_probes/shaders/indirectLighting/screenProbes/spProbeTemporal.comp.glsl:L50-L74`, `assets_packs/screen_probes/shaders/indirectLighting/denoise/temporalCommon.glsl:L52-L56`).
5. Длина и блендинг:

```glsl
// assets_packs/screen_probes/shaders/indirectLighting/screenProbes/spProbeTemporal.comp.glsl:L140-L147
                    float historyLuma=tdLuminance(history.rgb);
                    historyLength=min(meta.x+1.0,tdMaxHistory());
                    float fastAlpha=max(tdHistoryAlpha(historyLength),1.0/max(Denoise.Clamp.z,1.0));
                    fastLuma=mix(meta.z,currentLuma,fastAlpha);
                    historyLength=tdAntiLag(historyLength,meta.y,historyLuma,fastLuma);
                    float alpha=tdHistoryAlpha(historyLength);
                    variance=tdVarianceUpdate(meta.y,historyLuma,currentLuma,alpha);
                    result=mix(history,current,alpha);
```

Формулы совпадают с 3.5: `tdHistoryAlpha` возвращает \(1/\max(L,1)\), `tdVarianceUpdate` — инкрементальную дисперсию, `tdAntiLag` — сброс до `FastHistory` при выходе быстрого среднего из полосы \(k\sigma_f\) с 2% относительным полом (`assets_packs/screen_probes/shaders/indirectLighting/denoise/temporalCommon.glsl:L57-L75`). Параметры зондового фильтра в `hybrid-sp`: `MaxHistory` 8, `ClampSigma` 2, `AntiLagSigma` 2, `FastHistory` 4 (`assets_packs/screen_probes/renderPipeline/rendering/hybrid-sp.json:L6780-L6793`). Если дизокклюзия сработала, длина равна 1, и \(\alpha=1\): берётся только текущая оценка.

### 5.7 Пространственный фильтр, апсемпл и полноразмерный денойз

**`SPSpatial`**: окно \((2r+1)^2\) зондов, \(r\le3\) (в `hybrid-sp` \(r=1\) по умолчанию). Вес — произведение трёх множителей:

\[
w=\exp\!\Bigl(-\tfrac12\tfrac{dx^2+dy^2}{\max(r^2,1)}\Bigr)\;\exp\!\Bigl(-\tfrac{|\mathbf n\cdot(\mathbf p'-\mathbf p)|}{\sigma_d\,z}\Bigr)\;\bigl(\mathbf n\cdot\mathbf n'\bigr)_+^{k},
\]

где \(dx,dy\) — смещение в зондах, \(\mathbf p,\mathbf p'\) — мировые позиции центрального и соседнего зондов, \(z\) — линейная глубина, \(\sigma_d\) — `DepthSigma` (0,05), \(k\) — `NormalPower` (8). Второй множитель — расстояние **до плоскости** центрального зонда, а не разность глубин: он корректно работает на наклонных поверхностях (`assets_packs/screen_probes/shaders/indirectLighting/screenProbes/spSpatial.comp.glsl:L32-L48`). Уверенность фильтруется теми же весами, потому что хранится в альфе.

**`SPUpsample`**: для каждого пикселя полного разрешения берутся четыре ближайших зонда с билинейными весами \(\times\) вес плоскости \(\times\) вес нормали; если все четыре отвергнуты, берётся кольцо 3×3 тайлов. Итоговая уверенность умножается на \(\operatorname{clamp}(4\sum w,0,1)\) (`assets_packs/screen_probes/shaders/indirectLighting/screenProbes/spUpsample.comp.glsl:L38-L67`). Нормаль зонда не равна нормали пикселя: при \(k=8\) соседи с углом 20° получают вес \(\cos^8 20^\circ\approx0{,}61\), а зонд за углом — практически ноль. Освещённость зависит от нормали, поэтому это приближение, и оно тем хуже, чем более криволинейна поверхность внутри тайла.

**`GITemporal`** (`GIDenoise`): тот же приём в полном разрешении: билинейные 2×2 тапа с отбраковкой по поверхности, зажим истории по окну 3×3 с шагом `ClampStride` (16 пикселей, то есть соседние зонды), \(\alpha=1/L\) с \(L\le32\), уверенность \(=\text{validity}\cdot\min(1,L/\text{ConfidenceHistory})\) и защита от NaN/Inf (`assets_packs/screen_probes/shaders/indirectLighting/denoise/giTemporal.comp.glsl:L50-L113`). В `hybrid-sp` для `GIDenoise` `AntiLagSigma` равен 0, то есть anti-lag на полном разрешении **выключен** (`assets_packs/screen_probes/renderPipeline/rendering/hybrid-sp.json:L6794-L6806`); он включён только на уровне зондов. Параметры различаются потому, что у зондов сигнал шумный и анти-лаг нужен, а полное разрешение работает на уже сглаженном сигнале.

### 5.8 Чем это отличается от учебника

- **Радианс из экрана, а не из мира.** Зонды живут только в видимой части сцены; то, чего нет в экране, приходит из окружения, SDF или RT. Lumen добавляет радиационный кэш в мировом пространстве для дальнего поля; здесь его замещают окружение (и DDGI, если подключён).
- **Одно число вместо SH.** Зонд хранит один RGB (\(E/\pi\)), а не сферические гармоники или октаэдральную карту: специфическая нормаль пикселя восстанавливается только билатеральным весом.
- **Полусфера, а не сфера.** Направления распределены косинусно вокруг нормали зонда; обратная полусфера не трассируется. Это экономит половину лучей, но делает зонд пригодным только для нормали, которой он размещён.

!!! abstract "Теория"
    Wright (Epic Games) и соавторы, *Radiance Caching for Real-Time Global Illumination*, SIGGRAPH 2021, Advances in Real-Time Rendering in Games course; Wright и соавторы, *Lumen: Real-time Global Illumination in Unreal Engine 5*, SIGGRAPH 2022, тот же курс. Источники описывают screen-space probe gather с последующим переходом к трассировке по SDF и радиационному кэшу. Точные детали Lumen (адаптивное размещение, формат атласа) в этом уроке даны по общему пересказу и не сверялись с исходным кодом Epic.

## 6. Стоимость

Арифметика для рендера 1920×1080 при `TileSize` 16 и 64 направлениях (расчёт по формулам из кода, не измерения):

| Величина | Значение |
|---|---|
| Зондов (усечение, см. 5.1) | \(120\times67=8040\) |
| Лучей в кадр | \(8040\cdot64=514\,560\) (0,25 на пиксель) |
| Атлас радианса (\(960\times540\), rgba16f) | около 4,0 МиБ |
| Текстура одного кадра \(1920\times1080\) rgba16f | около 15,8 МиБ |
| Верхняя граница выборок HZB | \(514\,560\cdot64\approx3{,}3\cdot10^7\) texelFetch |

Для 4K (\(3840\times2160\)) получается \(240\times135=32\,400\) зондов и \(2{,}07\cdot10^6\) лучей, то есть те же 0,25 на пиксель: стоимость трассировки растёт линейно с площадью экрана и не зависит от сложности сцены.

- **Асимптотика.** Трассировка \(O(\#\text{зондов}\cdot D\cdot\text{MaxSteps})\) с логарифмической длиной шага в пустых областях. Фильтры: \(O(\#\text{зондов}\cdot(2r+1)^2)\) для пространственного и \(O(\#\text{пикселей}\cdot4)\) для апсемпла и временного фильтра.
- **Пропускная способность.** Лучи когерентны внутри зонда (одинаковое начало), но разные направления быстро расходятся; HZB-выборки из маленьких уровней хорошо кэшируются, нулевой уровень — хуже.
- **Что измеряет движок.** При создании буфера в консоль печатается строка `SCREEN_PROBES` с параметрами (плитка, число направлений, шаги, история, маска цепочки) (`src/engine/renderModule/renderGraph/screenProbeStage.cpp:L663-L667`). Каких-либо замеров времени GPU на цепочку в репозитории (тесты, бенчмарки, документация) не найдено.
- **Эффективное число лучей.** Для зонда с \(L_p\le 8\) \(N_{eff}=2L_p-1=15\), то есть порядка \(15\cdot64\approx960\) эффективных лучей; последующий фильтр на полном разрешении (\(N_{eff}=63\)) умножает это число лишь частично, потому что соседние пиксели делят один зонд, а зажим истории уменьшает выигрыш. Цифра 960 — верхняя оценка для неподвижной сцены.

## 7. Альтернативы и современная практика

| Подход | Идея | Компромисс |
|---|---|---|
| SSGI | Лучи из каждого пикселя только по экрану | Дёшево, но нет вклада невидимой геометрии и сцены за краем экрана |
| Screen probes (Lumen) | Как здесь, плюс адаптивное размещение и октаэдральная карта на зонд | Выше качество на краях; сложнее код и память |
| DDGI | Сетка зондов в мире, а не на экране | Не зависит от камеры, работает вне экрана; нужны RT или SDF-трассировка и обработка утечек света (см. [C4.3](ddgi.md)) |
| Radiance cache в мире (Lumen) | Кэш радианса на мировых зондах для дальнего поля | Устойчив, но требует инфраструктуры обновления |
| ReSTIR GI | Повторное использование путей (resampling) в пространстве и времени | Высокое качество при малом числе лучей, но тяжёлый и стохастический |
| Radiance Cascades | Каскады зондов с разным угловым и пространственным разрешением | Элегантная теория, активное исследование |

!!! abstract "Теория"
    Majercik et al., *Dynamic Diffuse Global Illumination with Ray-Traced Irradiance Fields*, JCGT 8(2), 2019. Ouyang, Liu, Kettunen, Pharr, Pantaleoni, *ReSTIR GI: Path Resampling for Real-Time Path Tracing*, HPG 2021. Sannikov, *Radiance Cascades*, 2023 (технический отчёт автора и материалы сообщества, не рецензируемая публикация).

!!! info "Вывод"
    Учебный смысл выбора «одна полусфера, один RGB, без SH»: минимальная реализация, в которой видны все ключевые идеи (разрежение, косинусная выборка, трассировка по уровням, временная и пространственная фильтрация) без нагромождения. Цена — неспособность дать направленные эффекты (глоссиные отражения, нормальные карты на непрямом свете) и артефакты на силуэтах.

## 8. Упражнения

1. **На бумаге.** Выведите плотность \(p(\boldsymbol\omega)\) подъёма Малли через якобиан перехода от \((r,\varphi)\) к \((\theta,\phi)\), где \(r=\sin\theta\). Убедитесь, что получается \(\cos\theta/\pi\). Затем посчитайте число зондов, лучей и размер атласа при плитке 8 и 16, 16 и 64 направлениях для 1080p и 4K.
2. **Эксперимент (отдельная программа в `testModule/`, без правки движка).** Перепишите `spCosineHemisphere` на C++ и оцените \(E/\pi\) для поля \(L(\theta)=1+\cos^2\theta\). Аналитически \(E/\pi=1+\frac{1}{\pi}2\pi\int_0^{\pi/2}\cos^3\theta\sin\theta\,d\theta=1{,}5\). Сравните ошибку стратифицированной выборки 8×8 с независимой на 64 точках при тысяче запусков.
3. **Временное накопление.** Смоделируйте EMA с \(\alpha=1/L\) на белом шуме и проверьте формулы \(\alpha/(2-\alpha)\) и \(N_{eff}=2L-1\). Подберите \(k\) в anti-lag так, чтобы ложное срабатывание на шуме было реже 1 раза на 1000 кадров для \(F=4\).
4. **Чтение кода.** Найдите по шейдеру, что произойдёт с тайлом, на котором все четыре кандидата попали на небо, а центр — на объект; чем отличается результат для `StablePlacement`.

## См. также

- Engine: [Screen probes, SDF и surface cache](../../engine/rendering/gi-screen-probes-sdf.md), [Аппаратный RT и DDGI](../../engine/rendering/gi-raytracing.md), [Render graph](../../engine/rendering/render-graph.md), [Pipeline JSON](../../engine/rendering/pipeline-json.md).
- Уроки: [C4.5 SDF tracing и surface cache](sdf-tracing.md), [C4.3 DDGI](ddgi.md), [C4.2 RT-эффекты и шумоподавление](rt-effects-denoise.md), [C4.6 Path tracing](path-tracing.md), [C3.4 SSAO, SSR, SSGI](../c3-shading/ssao-ssr-ssgi.md), [C3.6 TAA](../c3-shading/taa.md), [C0.2 Проекции](../c0-math/projections.md), [C5.3 HZB-occlusion](../c5-virtual-geometry/hzb-occlusion.md).
