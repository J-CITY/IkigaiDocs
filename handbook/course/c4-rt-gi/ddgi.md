---
title: "C4.3 DDGI"
description: "Dynamic Diffuse Global Illumination: облако зондов с октаэдрическими картами освещённости и моментов расстояния, сфера Фибоначчи, гистерезис, видимость по неравенству Чебышёва, трилинейная выборка и прокручиваемая сетка с бюджетом лучей"
verified_at: ebeca4c9
---

# C4.3 DDGI

C4.2 считал GI отдельно для каждого пикселя: 4 луча на пиксель и фильтр. DDGI делает обратное: освещённость считается в немногих **точках пространства** (зондах), а пиксель только читает её интерполяцией. Лучей на кадр становится несколько тысяч независимо от разрешения. Справочник: [GI и ray tracing](../../engine/rendering/gi-raytracing.md), раздел 6, и вики-страница `docs/wiki/concepts/ddgi.md`.

Предпосылки: C4.1 (RT pipeline), C4.2 (оценщик \(E/\pi\), косинусная выборка), C0.1 (векторы).

## 1. Задача

Хотим непрямой диффузный свет, который реагирует на движущиеся объекты и лампы, не требует запекания и не зависит от экрана (в screen-space методах свет за кадром теряется). Требования: (1) малая и постоянная цена на кадр, (2) устойчивость во времени без мерцания, (3) отсутствие утечек света сквозь стены. Решение Majercik и др.: сетка зондов; в каждом зонде две маленькие текстуры (освещённость по направлению и статистика расстояния до ближайшей геометрии), которые обновляются рэйтрейсингом и усредняются во времени; шейдер при затенении берёт 8 соседних зондов и взвешивает их с учётом видимости.

## 2. Базовые понятия

- **Зонд (probe)** — точка в сетке, в которой хранится облучённость как функция нормали \(E(\mathbf n)/\pi\).
- **Атлас** — одна текстура, где каждому зонду отведён квадратный тайл. Тайл \(10\times10\): внутри \(8\times8\) полезных текселей и рамка в 1 текселя.
- **Октаэдрическая карта** — отображение единичной сферы на квадрат (§3.3): направление кодируется двумя числами \([0,1]^2\).
- **Рамка (border)** — дублирование соседних по сфере текселей за край тайла, чтобы билинейная фильтрация на границе брала правильные данные, а не соседний зонд атласа.
- **Моменты расстояния** — среднее расстояние \(\mu\) до геометрии по направлению и среднее квадрата \(m_2\); из них получается дисперсия \(\sigma^2=m_2-\mu^2\).
- **Гистерезис \(h\)** — вес старого значения при экспоненциальном накоплении.
- **Нормальное смещение** — сдвиг точки затенения вдоль нормали перед выборкой, чтобы она не оказалась «внутри» стены относительно зонда.
- **Прокручиваемая сетка** — сетка следует за камерой целыми ячейками; ячейки, вышедшие из объёма, заменяются новыми на другом конце.

```mermaid
flowchart LR
    SCENE["TLAS + @Triangles"] --> TR["DDGIProbeTrace (RT pipeline)<br/>64 луча x 75 зондов"]
    PREV["атласы прошлого кадра"] --> TR
    TR --> RAD["RayRadiance / RayDirectionDistance"]
    RAD --> UP["DDGIProbeUpdate (compute)<br/>интеграция в октаэдры"]
    PREV --> UP
    UP --> ATL["DDGIIrradiance 50x150<br/>DDGIDistance 50x150"]
    ATL --> SM["DDGISample (QUAD)<br/>8 зондов, Чебышёв"]
    ATL -. "история, обмен ролями" .-> PREV
    SM --> GI["RTGIFilteredFBO -> Compose"]
```

## 3. Математика

### 3.1 Что хранит зонд

Освещённость в точке с нормалью \(\mathbf n\): \(E(\mathbf n)=\int_{\Omega^+(\mathbf n)}L(\omega)\,(\mathbf n\cdot\omega)\,d\omega\). Зонд хранит \(E/\pi\), потому что диффузное отражение \(L_o=\frac{\rho}{\pi}E=\rho\,(E/\pi)\), и умножение на альбедо остаётся единственной операцией при затенении.

Лучи из зонда равномерно покрывают **сферу**: \(p(\omega)=\frac1{4\pi}\). Оценка по \(N\) лучам с радиансами \(L_i\) и направлениями \(\mathbf d_i\):

\[
E(\mathbf n)\approx\frac{1}{N}\sum_i\frac{L_i\max(0,\mathbf n\cdot\mathbf d_i)}{1/(4\pi)}\quad\Rightarrow\quad
\frac{E(\mathbf n)}{\pi}\approx\frac{4}{N}\sum_{i=1}^{N}L_i\max(0,\mathbf n\cdot\mathbf d_i).
\]

Множитель \(4/N\) — это \(4\pi/N\) делённое на \(\pi\). Один и тот же набор лучей обслуживает все \(8\times8\) направлений \(\mathbf n\) тайла: каждый луч вносит вклад в текселя с \(\mathbf n\cdot\mathbf d_i>0\).

### 3.2 Сфера Фибоначчи со случайным поворотом

Нужны \(N\) направлений, равномерно покрывающих сферу, без решётки, которая даёт полосы. Архимед: площадь пояса на сфере между высотами \(z_1\) и \(z_2\) равна \(2\pi(z_2-z_1)\) — пропорциональна высоте, а не углу. Значит, равномерность по площади достигается, когда \(z\) равномерна по \([-1,1]\), а азимут независим:

\[
z_i=1-\frac{2(i+\tfrac12)}{N},\qquad \varphi_i=i\,\varphi_g+\rho,\qquad \varphi_g=\pi(3-\sqrt5)\approx2.39996,
\]
\[
\mathbf d_i=\bigl(\sqrt{1-z_i^2}\cos\varphi_i,\ z_i,\ \sqrt{1-z_i^2}\sin\varphi_i\bigr).
\]

Золотой угол \(\varphi_g=2\pi(1-1/\phi)\) иррационально относится к полному обороту, поэтому соседние по \(z\) точки не выстраиваются в радиальные лучи (Vogel 1979). \(\rho\in[0,2\pi)\) — случайный поворот, разный на каждом кадре (но общий для всех лучей зонда в этот кадр): так зонд видит каждый кадр новые направления, и накопление по времени сходится к интегралу вместо повторения одного и того же набора.

### 3.3 Октаэдрическое отображение и рамка

Поверхность октаэдра \(\lvert x\rvert+\lvert y\rvert+\lvert z\rvert=1\). Направление \(\mathbf n\) проецируется на него делением на \(\ell_1\)-норму: \(\mathbf p=\mathbf n/(\lvert n_x\rvert+\lvert n_y\rvert+\lvert n_z\rvert)\). Верхняя половина (\(z\ge0\)) проецируется по \((p_x,p_y)\) в ромб \(\lvert p_x\rvert+\lvert p_y\rvert\le1\). Нижняя половина разворачивается («выворачивается») в четыре угловых треугольника квадрата \([-1,1]^2\):

\[
(u,v)=\begin{cases}(p_x,p_y),& p_z\ge0,\\ \bigl((1-\lvert p_y\rvert)\,\mathrm{sgn}\,p_x,\ (1-\lvert p_x\rvert)\,\mathrm{sgn}\,p_y\bigr),& p_z<0,\end{cases}\qquad \mathrm{uv}=\tfrac12(u,v)+\tfrac12 .
\]

Обратное отображение: \(z=1-\lvert u\rvert-\lvert v\rvert\); если \(z<0\), применить ту же формулу «выворота»; нормализовать. Достоинство: одна текстура, без разрывов внутри квадрата, кроме границы, где сфера «разрезана».

**Рамка.** На разрезе соседние по сфере направления оказываются на *противоположных* концах края тайла. Края симметричны относительно середины: текстель вне квадрата слева (\(x=0\)) должен содержать то, что лежит у левого края внутри, но зеркально по вертикали, то есть \((1,\,9-y)\) в координатах тайла \(0..9\). В углах правило применяется дважды: \((0,0)\to(1,9)\to(8,8)\). Движок не копирует рамку после интеграции, а вычисляет значение для рамки по тому же внутреннему направлению (§5.3).

### 3.4 Гистерезис

Для текселя: \(y_k=h\,y_{k-1}+(1-h)\,x_k\), где \(x_k\) — оценка нового кадра. Это экспоненциальное сглаживание с \(\alpha=1-h\). При белом шуме выборок с дисперсией \(\sigma^2\) стационарная дисперсия \(\sigma_y^2=\sigma^2\frac{1-h}{1+h}\) (вывод в C4.2, §3.7). Время «забывания» старого значения до остатка 5%: \(k=\ln0.05/\ln h\).

| \(h\) | \(\sigma_y/\sigma\) | кадров до остатка 5% |
|---|---|---|
| 0.90 (значение в материале движка) | 0.23 | 28 |
| 0.97 | 0.12 | 98 |
| 0.98 (потолок в шейдере) | 0.10 | 148 |

(цифры: \(\sqrt{0.1/1.9}\), \(\sqrt{0.03/1.97}\), \(\sqrt{0.02/1.98}\); \(\ln0.05=-2.996\), \(\ln0.9=-0.1054\), \(\ln0.97=-0.0305\), \(\ln0.98=-0.0202\).) Компромисс: стабильность против реакции на смену освещения.

### 3.5 Видимость: неравенство Чебышёва (Cantelli)

Зонд в соседней комнате не должен освещать точку, которую он «не видит». Для этого зонд хранит по направлению \(\mu=\mathbb E[t]\) и \(m_2=\mathbb E[t^2]\), где \(t\) — расстояние до первого попадания луча. Расстояние от точки до зонда \(d\). Мы хотим оценить вероятность \(P(t\ge d)\), то есть что на пути от зонда до точки ничего нет. Односторонний вариант неравенства Чебышёва (Cantelli): для \(a>0\) и любого \(\lambda\ge0\)

\[
P(t-\mu\ge a)\le\frac{\mathbb E[(t-\mu+\lambda)^2]}{(a+\lambda)^2}=\frac{\sigma^2+\lambda^2}{(a+\lambda)^2}.
\]

Правая часть минимальна при \(\lambda=\sigma^2/a\) (производная по \(\lambda\) обращается в нуль), и тогда

\[
P(t\ge d)\le\frac{\sigma^2}{\sigma^2+(d-\mu)^2},\qquad d>\mu.
\]

Это верхняя граница вероятности «видимости» (как в variance shadow maps). При \(d\le\mu\) вес принимается за 1. Движок возводит граничное значение в куб, чтобы сильнее подавлять сомнительные зонды.

**Моменты.** Чтобы статистика учитывала направление, лучи вносят в текстель с нормалью \(\mathbf n\) вклад с весом \(w_i=\max(0,\mathbf n\cdot\mathbf d_i)^{16}\): \(\mu=\sum w_it_i/\sum w_i\), \(m_2=\sum w_it_i^2/\sum w_i\). Степень 16 делает окно уже, чем у косинуса (направление «острее»). Моменты линейны, поэтому смешивание с историей (\(\mathrm{mix}\) по \(h\)) корректно: смешиваются средние, а не дисперсии.

### 3.6 Трилинейный вес зондов

Точка \(\mathbf p\) имеет в сетке координату \(\mathbf g=(\mathbf p-\mathbf o)/s\) (\(\mathbf o\) — начало, \(s\) — шаг), базовую ячейку \(\mathbf b=\lfloor\mathbf g\rfloor\) и долю \(\mathbf f=\mathbf g-\mathbf b\). Вес вершины куба \((x,y,z)\in\{0,1\}^3\): \(w_{xyz}=\prod_k\bigl((1-f_k)\text{ если вершина равна }0\text{, иначе }f_k\bigr)\). Сумма весов равна 1. Затем вес умножается на геометрические множители: \(\max(0.05,\mathbf n\cdot\mathbf u)\), где \(\mathbf u\) — единичный вектор от точки к зонду (не использовать зонд, лежащий за поверхностью), и на видимость \(v\) из §3.5. Итог нормируется делением на сумму.

**Нормальное смещение.** Точка затенения \(\mathbf p'=\mathbf p+0.03\,\mathbf n\) — для расстояния и направления на зонд. Без смещения точка на стене лежала бы ровно на поверхности, где \(t\approx d\), и видимость мерцала бы.

### 3.7 Бесконечные отскоки через историю

При затенении попадания луча к прямому свету добавляется освещённость, прочитанная из атласа **прошлого** кадра: \(L_{hit}=L_{direct}+\beta\,c\,\rho\,E_{prev}/\pi\) (\(\beta\) — вес, \(c\in[0,1]\) — доверие). Тогда стационарное решение \(L_k=L_{direct}+\beta\rho L_{k-1}\) даёт ряд \(L_\infty=L_{direct}/(1-\beta\rho)\). При \(\beta=0.7\) и \(\rho=0.5\) множитель 1.54, при \(\rho=0.8\) 2.27; физический ряд без потерь \(1/(1-\rho)\) даёт 2 и 5. Ряд сходится при \(\beta\rho<1\) и за один кадр добавляет один «отскок», поэтому свет в комнате нарастает за время порядка нескольких кадров.

### 3.8 Положение сетки, сдвиг и бюджет

Сетка из \(n_k\) зондов по оси \(k\), якорь \(a_k\), шаг \(s\). Ячейка центра: \(c_k=\mathrm{round}\bigl((x^{cam}_k-a_k)/s\bigr)-\lfloor(n_k-1)/2\rfloor\), начало сетки \(o_k=a_k+c_k\,s\). Если ячейка изменилась на \(\Delta_k=c_k-c_k^{prev}\), зонд с индексом \(i\) в новой сетке совпадает с зондом \(i+\Delta_k\) в прежней. История переиспользуется для тех \(i\), у которых \(0\le i+\Delta_k<n_k\) по всем осям, и только если \(\lvert\Delta_k\rvert<n_k\). Остальные зонды новые и недействительные. При бюджете \(B\) лучевых строк на кадр сначала трассируются недействительные зонды, затем остаток отдаётся действительным по кругу.

## 4. Алгоритм по шагам

```text
каждый кадр:
  [CPU]  1. (прокрутка) plan = PlanDdgiScroll(camera, budget): origin, Delta, Rows[probe]->row
  [GPU]  2. trace:  для (ray i, probe p):
              dir = fibonacci(i, N, rotation(p, frame))
              hit = traceRay(origin(p), dir, tMax)
              L   = hit ? emissive + direct(hit, shadow rays) + beta*conf*albedo*E_prev(hit) : env(dir)
              store(RayRadiance[i,row], L); store(RayDirDist[i,row], dir, t)
         3. update: для каждого текселя атласа (включая рамку):
              n = octDecode(внутреннее направление текселя)
              E = 4/N * sum L_i*max(0, n.d_i);  (mu, m2) = взвешенные cos^16
              если история есть: E = mix(E, E_prev, h); (mu,m2) = mix(..., h)
         4. sample: для каждого пикселя G-buffer:
              8 зондов, вес = trilinear * max(.05, n.u) * chebyshev(d, mu, m2), нормировать
         5. поменять роли current/previous атласов
```

## 5. Как это сделано в IkigaiEngine

### 5.1 Конфигурация в pipeline JSON

Поставляемые пресеты `hybrid-ddgi.json` и `hybrid-ddgi-all.json` пакета `raytracing` (только настольные платформы). Стадии: `DDGIProbeTrace` (RAY_TRACE), `DDGIProbeUpdate` (COMPUTE), `DDGISample` (QUAD в `RTGIFilteredFBO`) (`assets_packs/raytracing/renderPipeline/hybrid-ddgi.json:L3599-L3686`, `assets_packs/raytracing/renderPipeline/hybrid-ddgi.json:L3687-L3704`, `assets_packs/raytracing/renderPipeline/hybrid-ddgi.json:L3705-L3726`). Параметры сетки — байты push-констант трассировки (структура `Grid {OriginSpacing; CountsRays; Options}` из `ddgiTrace.glsl`):

| Поле | Значение | Откуда |
|---|---|---|
| origin | (-6, -1, -6) | `assets_packs/raytracing/renderPipeline/hybrid-ddgi.json:L3635-L3686` (float `0xC0C00000` и др.) |
| spacing | 3.0 | там же |
| counts | 5 x 3 x 5 = 75 зондов | там же |
| rays | 64 | там же |
| `Options.x` (вес отскока \(\beta\)) | 0.7 | там же |
| `Options.y` (макс. дальность) | 100 | там же |
| `Options.z` (смещение теневых лучей) | 0.005 | там же |
| hysteresis | 0.9 | `assets_packs/raytracing/materials/render/portable/ddgiUpdate.mat:L3-L11` |

Сетка покрывает \(12\times6\times12\) м (4, 2 и 4 шага). Тот же набор чисел дублируется ещё в двух местах: `Counts` и `Hysteresis` в `ddgiUpdate.mat` и `OriginSpacing`/`Counts` в `ddgiSample.mat` (`assets_packs/raytracing/materials/render/portable/ddgiSample.mat:L6-L18`). Размеры атласов тоже зашиты в JSON: тайл 10 текселей на зонд, \(50\times(10\cdot15)=50\times150\) (`assets_packs/raytracing/renderPipeline/hybrid-ddgi.json:L1991-L2024`), текстуры лучей \(64\times75\) (`assets_packs/raytracing/renderPipeline/hybrid-ddgi.json:L1957-L1990`).

!!! bug "Подозрение"
    Трёх копий параметров сетки (push-константы трассировки, материал обновления, материал выборки) ничто не связывает в непрокручиваемом режиме. Если изменить только одну, зонды будут считаться в одной геометрии, а читаться в другой, без ошибки при загрузке. Для режима прокрутки `ConfigureScrollingDdgi` сверяет `LaunchX`, `LaunchY` и размеры атласов с сеткой (`src/engine/renderModule/renderGraph/screenProbeStage.cpp:L460-L503`). Для статичного режима проверок я не нашёл.

### 5.2 Трассировка: `ddgiTrace.glsl`

Один запуск `LaunchX = rays`, `LaunchY = probes` (в прокрутке `LaunchY` равен бюджету). Генератор случайных чисел засеивается **зондом и кадром**, поэтому первый `randomFloat()` одинаков у всех лучей зонда и задаёт общий поворот \(\rho\) (§3.2). Фрагмент (`assets_packs/raytracing/shaders/raytracing/ddgiTrace.glsl:L36-L41`; строки приведены по файлу `ddgiTrace.glsl`, который включается в `ddgi.rgen`):

```glsl
    ivec3 index=ivec3(probe%counts.x,(probe/counts.x)%counts.y,probe/(counts.x*counts.y));
    vec3 origin=originSpacing.xyz+vec3(index)*originSpacing.w;
    rngState=uint(probe)*9161u+uint(engine_RayFrame.State.z)*7919u+17u;
    float rotation=randomFloat()*6.2831853,z=1-2*(float(coord.x)+.5)/float(counts.w);
    float angle=float(coord.x)*2.39996323+rotation;vec3 direction=vec3(sqrt(1-z*z)*cos(angle),z,sqrt(1-z*z)*sin(angle));
    hit.T=-1;traceRayEXT(SceneAS,gl_RayFlagsNoneEXT,255,0,0,0,origin,.001,direction,grid.Options.y,0);
```

При промахе берётся окружение, расстояние равно `Options.y`. При попадании учитываются эмиссия, прямой диффузный свет и тени. Для прямоугольного источника выбирается случайная точка на площади. Диффузный множитель равен \(\rho(1-m)/\pi\), где \(m\) — metallic. При валидной истории и положительном `Options.x` добавляется \(\beta\,c\,\rho(1-m)\,(E_{prev}/\pi)\). Результаты записываются в две цели. `assets_packs/raytracing/shaders/raytracing/ddgiTrace.glsl:L42-L58` `assets_packs/raytracing/shaders/raytracing/ddgiTrace.glsl:L60-L71`

Признак `reuseHistory` в непрокручиваемом режиме — `engine_RayFrame.State.w > .5`, а `w = 0`, когда `mRaySceneChanged` (топология, материалы **или смена набора ламп**) (`assets_packs/raytracing/shaders/raytracing/ddgiTrace.glsl:L34-L35`, `src/engine/renderModule/gameRenderer.cpp:L3886-L3895`, `src/engine/renderModule/gameRenderer.cpp:L1252-L1257`, `src/engine/renderModule/gameRayTracing.cpp:L466`). То есть при таких событиях отскок из истории на один кадр отключается. Движение объектов `mRaySceneChanged` не поднимает: поправка идёт только через гистерезис.

### 5.3 Обновление: `ddgiUpdate.glsl`

Compute \(8\times8\) потоков, один поток на текстель атласа, включая рамку. Рамка вычисляется не копированием, а подстановкой зеркальной внутренней координаты (§3.3):

```glsl
// assets_packs/raytracing/shaders/render/portable/ddgiUpdate.glsl:L52-L56
    // Copy the mirrored octahedral edge by evaluating its matching interior
    // direction directly; no cross-workgroup border-read dependency is needed.
    if(local.x==0){local.x=1;local.y=9-local.y;}else if(local.x==9){local.x=8;local.y=9-local.y;}
    if(local.y==0){local.y=1;local.x=9-local.x;}else if(local.y==9){local.y=8;local.x=9-local.x;}
    vec3 normal=octDecode((vec2(local)-.5)/8);
```

Преимущество: нет зависимости между рабочими группами (рамку читать пришлось бы после записи соседней группы). Затем цикл по лучам (`:L58-L62`): \(\hat E\) с весом \(\cos\), моменты с весом \(\cos^{16}\), накопление валидности; \(\hat E=4\,\Sigma/N\) (`:L63`). Если нет ни одного вклада в моменты (`distanceWeight < 1e-7`), записывается \((100,10^4)\), то есть «геометрии нет в радиусе 100» (`:L64`). Гистерезис `h = clamp(Hysteresis, 0, 0.98)` смешивает и освещённость, и моменты (`:L65-L71`). Форматы: освещённость `rgba32f`, расстояния `rg32f` (`:L6-L7`), то есть 16 и 8 байт на текстель.

### 5.4 Выборка: `ddgiSample.glsl`

`probeIrradiance` реализует §3.6 в 28 строках (`assets_packs/shading_shared/shaders/raytracing/ddgiSample.glsl:L2-L29`). Читать стоит три места. Координата атласа для нормали: `(tile + 1 + octEncode(n)*8)/atlasSize` (`:L11-L13`), то есть смещение на рамку и масштаб \(8\) внутренних текселей. Нормальное смещение 0.03 жёстко задано константой (`:L10`). Видимость:

```glsl
// assets_packs/shading_shared/shaders/raytracing/ddgiSample.glsl:L22-L25
        vec2 moments=textureLod(distanceAtlas,directionUV,0).rg;
        float variance=max(moments.y-moments.x*moments.x,.0001);
        float visibility=d<=moments.x+.05?1:pow(variance/(variance+pow(d-moments.x,2)),3);
        weight*=max(.05,dot(n,-direction))*max(.001,visibility);
```

Совпадает с \(v\) из §3.5 (допуск 0.05 вместо строгого \(d\le\mu\)), кубом и полом 0.001. Нижняя граница дисперсии \(10^{-4}\) защищает от деления на нуль, когда все лучи вернули одно расстояние. Уверенность результата — взвешенная сумма альф (то есть доля «валидных» лучей), либо покрытие в режиме прокрутки (`:L16-L21`, `:L28`).

### 5.5 Прокрутка и бюджет: `PlanDdgiScroll`

Алгоритм §3.8 в `src/engine/renderModule/indirectLighting/ddgiScroll.cpp:L20-L74` (нумерация по файлу `.cpp`). Включается ненулевым `DdgiProbeBudget` в блоке `ScreenProbes`. GPU-блок `DdgiScrollGpu` (4144 байта: начало и шаг, `Delta`, `Counts`, `Rows[256]`) описан в `src/engine/renderModule/indirectLighting/ddgiScroll.h:L13-L22`: `Rows[p].x` — строка трассировки зонда \(p\) или \(-1\), `Rows[r].y` — зонд строки \(r\), `Rows[p].z` — запрет повторного использования (зонд «грязный»), `Delta.w` — режим (-1 не трассировать, 0 сброс, 1 переиспользование).

Порядок выбора зондов: два прохода по кругу от курсора `NextProbe`: сначала недействительные (`valid == false`), затем действительные; выбранный зонд получает следующую строку и становится действительным (`src/engine/renderModule/indirectLighting/ddgiScroll.cpp:L57-L71`). Грязными помечаются зонды, чьё положение попадает в ограничивающие объёмы движущихся мешей, расширенные на шаг сетки (`:L8-L17`, `:L49-L55`); объёмы строятся при подготовке RT-сцены из ограничивающих сфер и мировых матриц (`src/engine/renderModule/gameRayTracing.cpp:L60-L79`, `src/engine/renderModule/gameRayTracing.cpp:L448-L462`). Сброс всей сетки происходит при изменении счётчика сброса GI по причинам `PipelineReload`, `SceneLoading`, `SceneTopology`, `SceneMaterial`, `LightChange`, `EnvironmentChange`, `ResourceUpdate`, `UserReset` (`src/engine/renderModule/renderGraph/screenProbeStage.cpp:L713-L745`).

Обновление атласа в прокрутке записывает **все** тайлы: каждый кадр два атласа меняются ролями, и тайл, для которого строка не назначена, копируется из прошлого положения (`previousIndex = index + Delta`) или обнуляется (`assets_packs/raytracing/shaders/render/portable/ddgiUpdate.glsl:L22-L45`). Значит, бюджет ограничивает только лучи, а не работу фазы обновления. Выборка в прокрутке пропускает зонды с нулевой альфой, а их вес уходит вызывающему коду как fallback (`assets_packs/shading_shared/shaders/raytracing/ddgiSample.glsl:L16-L21`).

Проверка числа зондов есть: `ConfigureScrollingDdgi` требует `count <= MaxScrollingDdgiProbes` (256) и `budget <= count` (`src/engine/renderModule/renderGraph/screenProbeStage.cpp:L462-L465`), а размеры сетки при разборе ограничены \([2,64]\) на ось (`src/engine/renderModule/renderGraph/screenProbeSettings.cpp:L68-L69`).

!!! warning "Не подтверждено"
    Страница `gi-raytracing.md` и вики-страница о DDGI говорят, что проверка `count <= 256` в `PlanDdgiScroll` не найдена. Она находится не там, а при загрузке pipeline, в `ConfigureScrollingDdgi`; подозрение из тех страниц можно считать снятым. Там же сказано, что ни один поставляемый pipeline не задаёт `DdgiProbeBudget` (я перепроверил поиском по `assets/` и `assets_packs/`: так и есть), поэтому прокручиваемый режим в поставке не используется, а `hybrid-ddgi` работает со статичной сеткой.

### 5.6 Чего нет

В коде нет классификации зондов (отключение зондов внутри геометрии) и релокации (сдвиг зонда из стены). Поиск `relocat`, `classif`, `inactive` по `assets_packs/raytracing`, `assets_packs/shading_shared` и `src/engine/renderModule/indirectLighting` ничего не находит. Зонд, оказавшийся внутри стены, видит только обратные стороны полигонов, его моменты расстояния почти нулевые, и на него действует только весовая защита §3.5. Ещё одно отличие от литературы: обе карты имеют разрешение \(8\times8\) и один формат float32, нет упаковки в R10G10B10A2 или RG16F.

## 6. Стоимость

**Лучи.** \(64\times75=4800\) лучей зонда на кадр плюс теневые лучи на попадание (по лампе). Для сравнения, полноразмерный RT GI из C4.2 при 1080p и 4 лучах — 8.3 млн лучей. DDGI на три порядка дешевле по лучам и **не зависит от разрешения**; цена сдвигается на выборку (8 зондов \(\times\) 2 текстуры на пиксель).

**Обновление.** Атлас \(50\times150=7500\) текселей, на каждый цикл по \(N=64\) лучам с двумя `texelFetch`: \(7500\cdot64\cdot2=960\,000\) чтений за кадр. Это константа, не зависящая от сцены. Оптимизация возможна: обновление текселя читает все лучи своего зонда, тогда как реально нужны только лучи с \(\mathbf n\cdot\mathbf d>0\).

**Память.** Атласы с историей: \(7500\cdot(16+8)\cdot2=360\) КБ (освещённость и расстояние, два экземпляра), лучи \(64\cdot75\cdot16\cdot2\approx154\) КБ. Меньше мегабайта на сцену \(12\times6\times12\) м.

**Бюджет масштабирования.** Лучей на зонд \(N\) и число зондов \(P\) дают \(NP\) лучей. Дисперсия оценки \(E/\pi\) падает как \(1/N\) на кадр, а гистерезис добавляет \(\frac{1+h}{1-h}\) кадров: при \(h=0.9\) эффективное число лучей на texel \(N\cdot N_{eff}\approx64\cdot19=1216\) (с \(N_{eff}=(1+h)/(1-h)=19\) для стационарного фильтра). Прокрутка снижает цену ещё: при \(B\) строк на кадр на лучи уходит \(B\cdot N\), а остальные \(P-B\) зондов только копируются.

**Что измеряет движок.** Консольный маркер `RAY_TRACING_GPU` для каждого dispatch (Vulkan) и `RAY_TRACING_SCENE` для таблиц; отдельных счётчиков DDGI нет. Результатов замеров в репозитории не найдено.

## 7. Альтернативы и современная практика

!!! abstract "Теория"
    - **Исходная работа.** Z. Majercik, J.-P. Guertin, D. Nowrouzezahrai, M. McGuire, «Dynamic Diffuse Global Illumination with Ray-Traced Irradiance Fields», JCGT 8(2), 2019: октаэдрические карты освещённости и расстояния, гистерезис, видимость по Чебышёву, бесконечные отскоки через историю.
    - **Предшественник.** M. McGuire, M. Mara, D. Nowrouzezahrai, D. Luebke, «Real-Time Global Illumination Using Precomputed Light Field Probes», I3D 2017: зонды с октаэдрическими картами радианса и расстояния, видимость по моментам.
    - **Промышленная версия.** Z. Majercik, T. Müller, A. Keller, D. Evans, M. McGuire, «Scaling Probe-Based Real-Time Dynamic Global Illumination for Production», JCGT 10(2), 2021: развитие DDGI для больших сцен (релокация и классификация зондов, управление числом лучей, расширения хранения). Реализация: NVIDIA RTXGI SDK; возможность прокручиваемых объёмов в SDK описана в его документации (мной не проверялась).
    - **Видимость.** W. Donnelly, A. Lauritzen, «Variance Shadow Maps», I3D 2006 (неравенство Чебышёва для карты глубины).
    - **Октаэдрическое кодирование.** Q. Cigolle и др., «A Survey of Efficient Representations for Independent Unit Vectors», JCGT 3(2), 2014.
    - **Объёмы освещённости.** G. Greger, P. Shirley, P. Hubbard, D. Greenberg, «The Irradiance Volume», IEEE CG&A 18(2), 1998; сферические гармоники: R. Ramamoorthi, P. Hanrahan, «An Efficient Representation for Irradiance Environment Maps», SIGGRAPH 2001.
    - **Другие динамические GI.** A. Kaplanyan, C. Dachsbacher, «Cascaded Light Propagation Volumes for Real-Time Indirect Illumination», I3D 2010; C. Crassin и др., «Interactive Indirect Illumination Using Voxel Cone Tracing», Pacific Graphics 2011; D. Wright, K. Narkowicz, P. Kelly, «Lumen: Real-time Global Illumination in Unreal Engine 5», SIGGRAPH 2022 (Advances in Real-Time Rendering) — радиансные зонды в экранном пространстве и мировой радиансный кэш, как в screen probes движка (урок C4.4).
    - **Сфера Фибоначчи.** H. Vogel, «A Better Way to Construct the Sunflower Head», Mathematical Biosciences 44, 1979; Á. González, «Measurement of Areas on a Sphere Using Fibonacci and Latitude-Longitude Lattices», Mathematical Geosciences 42, 2010.

Сравнение подходов. DDGI отличается от screen probes (C4.4) тем, что зонды живут в **мировом** пространстве и их результат не теряется при повороте камеры; цена — необходимость RT-железа и низкое пространственное разрешение (зонд через 3 м не видит контактных теней). Поэтому в промышленных конвейерах DDGI обычно дополняется экранным AO или контактным GI. Против утечек света работают видимость по Чебышёву, нормальное смещение и (в 2021) релокация зондов; последних двух в движке нет, и это основная цена простоты.

## 8. Упражнения

1. **Рамка (на бумаге).** Для тайла \(10\times10\) и правил §5.3 составьте таблицу соответствия для всех 36 текселей рамки (углы и четыре стороны по 8). Проверьте, что отображение инволюция (применение дважды возвращает внутренний текстель), и найдите, какие внутренние текселы дублируются дважды (подсказка: угловые).
2. **Чебышёв (числа).** Пусть \(\mu=3\), \(m_2=9.5\) (\(\sigma^2=0.5\)). Вычислите \(v\) для \(d=3.0\), \(3.2\), \(4\), \(5\) по формуле движка, включая допуск 0.05, куб и пол 0.001. Затем возьмите зонд в соседней комнате со стеной: что произойдёт с \(\mu\), \(\sigma^2\) и \(v\), если стена тонкая (лучи отчасти проходят в щель)? Предложите, какая из величин создаёт утечку.
3. **Гистерезис (эксперимент в `testModule/`, временно).** Смоделируйте на CPU один зонд с константным входом, затем скачком \(x\) от 1 до 2. Для \(h=0.9\) и \(h=0.97\) постройте \(y_k\), измерьте число кадров до 95% скачка и сравните с таблицей §3.4. Добавьте шум \(\sigma\) во входе и проверьте \(\sigma_y/\sigma\).
4. **Прокрутка (на бумаге).** Сетка 5x3x5 (75 зондов), шаг 3 м, камера сдвинулась на +3 м по \(x\) (то есть \(\Delta=(1,0,0)\)). Сколько зондов переиспользуют историю по §3.8 и сколько недействительны? При бюджете \(B=16\) расположите порядок назначения строк по коду `PlanDdgiScroll`. Сколько кадров пройдёт, пока вся сетка снова станет действительной при \(B=10\)? Проверьте, учтён ли предыдущий `NextProbe`.

## См. также

- Движок: [GI и ray tracing](../../engine/rendering/gi-raytracing.md), [GI на screen probes и SDF](../../engine/rendering/gi-screen-probes-sdf.md), [Pipeline JSON](../../engine/rendering/pipeline-json.md), [Render graph](../../engine/rendering/render-graph.md), [Vulkan](../../engine/rendering/backend-vulkan.md), [DX12](../../engine/rendering/backend-dx12.md).
- Вики: `docs/wiki/concepts/ddgi.md`, `docs/wiki/entities/screen-probe-gi.md`.
- Уроки: [C4.1 Acceleration structures](acceleration-structures.md), [C4.2 RT-эффекты и денойзинг](rt-effects-denoise.md), [C4.4 Screen probes](screen-probes.md), [C4.5 SDF-трассировка](sdf-tracing.md), [C4.6 Path tracing](path-tracing.md), [C3.5 IBL и split-sum](../c3-shading/ibl-split-sum.md).
