---
title: "C3.9 Объёмные облака"
description: "Рассеивающая среда, ray marching с Бером-Ламбертом, плотность из Perlin-Worley и Worley FBM, профили по высоте, двухлепестковая фаза Хеньи-Гринстейна, джиттер с временным накоплением и тени облаков в IkigaiEngine"
verified_at: 1ec2e166
---

# C3.9 Объёмные облака

В [C3.8](atmosphere.md) мы запекли небо в таблицы. Облака принципиально другие: они не зависят от одного-двух углов, у них есть форма, которая меняется во времени, и они затеняют и освещают сами себя. Поэтому их рисуют ray marching'ом по объёму плотности. Справочные страницы: [Окружение](../../engine/rendering/environment.md) (раздел 4.6-4.7) и [Освещение, тени, постобработка](../../engine/rendering/lighting-shadows-post.md).

Предпосылки: C3.8 (закон Бера-Ламберта, фазовая функция HG), C3.6 ([TAA](taa.md)) (накопление истории и репроекция), C0.2 (проекции).

## 1. Задача

Облако в играх прошло путь от текстуры на плоскости неба до честного объёма. Билборд нельзя облететь, он не отбрасывает тень и не освещается под разными углами; сферический скайбокс не умеет менять погоду. Объёмное облако решает всё сразу ценой вычислений: для каждого пикселя нужно пройти луч через слой плотности, на каждом шаге оценить, сколько света дошло от солнца, и накопить цвет.

Что нужно сделать в реальном времени за малую долю миллисекундного бюджета кадра:

1. **Задать форму**: облако должно быть пушистым с чёткими краями и мелкими деталями, но хранить мы можем только маленькие 3D-текстуры.
2. **Освещать**: белое сверху, серое снизу, светлый ореол по краю в сторону солнца.
3. **Не стоить дорого**: сотни шагов на пиксель недопустимы; нужны экономия разрешения и накопление по кадрам.
4. **Затенять мир**: тень облака на земле, которая плывёт вместе с ним.

## 2. Базовые понятия

- **Рассеивающая среда (participating medium)** — область, где свет не просто летит по прямой, а поглощается и рассеивается на частицах. Описывается *плотностью* \(\rho(\mathbf x)\), коэффициентом экстинкции \(\sigma_t\) и фазовой функцией.
- **Альбедо одиночного рассеяния** \(\alpha=\sigma_s/\sigma_t\). У облаков оно близко к 1: капли воды почти не поглощают, они рассеивают. Движок принимает \(\alpha=1\) (поглощения нет).
- **Ray marching** — численное интегрирование вдоль луча шагами.
- **Шум Перлина** (градиентный) — гладкий псевдослучайный скалярный шум, «облачные» низкие частоты. **Шум Ворлея** (клеточный) — расстояние до ближайшей из случайных точек; даёт «ватные» бугры. **Perlin-Worley** — их комбинация.
- **FBM (fractional Brownian motion)** — сумма октав шума с растущей частотой и убывающей амплитудой.
- **Профиль по высоте** — множитель плотности, зависящий от нормированной высоты внутри слоя.
- **Curl-шум** — искажающая добавка к координатам, имитирует завихрения.
- **Стратифицированный джиттер** — сдвиг начала сэмплирования на случайную долю шага, разная у соседних пикселей; превращает полосатость (banding) в шум, который затем фильтруется временным накоплением.

```mermaid
flowchart LR
    N["3D-шум:<br/>shape + detail + curl"] --> D["плотность rho(p)"]
    D --> M["ray march:<br/>Beer-Lambert + свет"]
    L["marching к солнцу:<br/>tau_light"] --> M
    M --> H["history:<br/>временное накопление"]
    H --> U["апсемпл с учётом глубины<br/>и composite"]
```

## 3. Математика

### 3.1 Уравнение переноса для облака

Вдоль луча радианс \(L\) меняется за счёт потерь (экстинкция) и прихода рассеянного света:

\[
\frac{dL}{ds}=-\sigma_t\,L+\sigma_s\!\int_{S^2}p(\mu)\,L_i(\omega)\,d\omega .
\]

Интеграл справа — это *in-scattering*. Обозначим \(\ell(s)\) *источник на единицу экстинкции* (при \(\alpha=1\): \(\sigma_s=\sigma_t\), поэтому \(\ell\) равно рассеянному в сторону глаза свету). Интегральная форма с пропусканием \(T(a,b)=\exp(-\int_a^b\sigma_t)\):

\[
L=\int_0^{D}T(0,s)\,\sigma_t(s)\,\ell(s)\,ds\;+\;T(0,D)\,L_{bg},
\]

где \(L_{bg}\) — свет за облаком (небо или сцена). Для облака приближение однократного рассеяния даёт
\[
\ell(s)=E_\odot\,T_{light}(s)\,p(\mu)+\ell_{amb},
\]
где \(T_{light}\) — пропускание вдоль направления на солнце, \(\ell_{amb}\) — приближённая изотропная подсветка неба.

### 3.2 Дискретизация: front-to-back composition

Разобьём луч на шаги длиной \(\Delta\). Внутри шага примем \(\sigma_t=\sigma\rho_i\) и \(\ell=\ell_i\) постоянными. Прозрачность шага по Беру-Ламберту \(T_i^{step}=e^{-\sigma\rho_i\Delta}\), непрозрачность \(\alpha_i=1-T_i^{step}\). Вклад шага — точный интеграл экспоненты (см. C3.8, 3.5):

\[
\Delta L_i=T_i\,\ell_i\,\sigma\rho_i\!\int_0^{\Delta}e^{-\sigma\rho_i u}du=T_i\,\ell_i\,\big(1-e^{-\sigma\rho_i\Delta}\big)=T_i\,\alpha_i\,\ell_i,\qquad T_{i+1}=T_i\,(1-\alpha_i).
\]

Итог: \(L=\sum_iT_i\alpha_i\ell_i\), \(T_N=\prod_i(1-\alpha_i)=\exp\!\big(-\sigma\sum\rho_i\Delta\big)\). Это формулы композитинга «over» слева направо (front-to-back) — каждый шаг ведёт себя как полупрозрачный слой, но с физическим смыслом: \(\alpha_i\) растёт с толщиной шага корректно, а не линейно. Накопление можно прерывать при \(T<\epsilon\) (ранний выход): остаток почти не виден. Итоговый цвет пикселя: \(C=L+T_N\,C_{scene}\).

### 3.3 Плотность: от шума к форме

**Perlin-Worley.** Пусть \(P\in[0,1]\) — Perlin, \(W\in[0,1]\) — Worley. Комбинация `remap(P, 0, 1, W, 1)` равна линейной интерполяции от \(W\) к 1 с весом \(P\):

\[
PW=W+P\,(1-W)=1-(1-W)(1-P).
\]

Эта форма — «вероятностное ИЛИ» (screen blend): значение велико, где велик хотя бы один из шумов; Перлин даёт широкие гладкие бугры, Ворлей — их мелкую клеточную структуру.

**Worley.** Для точки \(\mathbf x\) и случайных характерных точек \(\mathbf f_j\) по решётке \(F_1(\mathbf x)=\min_j\lVert\mathbf x-\mathbf f_j\rVert\). Движок хранит \(1-F_1^2\): ближе к характерной точке значение больше (бугор), между ними провал. Проверяются 27 соседних ячеек (\(3\times3\times3\)), потому что ближайшая точка не может лежать дальше соседней ячейки.

**FBM.** \(\mathrm{fbm}(\mathbf x)=\sum_{k=0}^{K-1}a_k\,n(2^k\mathbf x)\), \(\sum a_k=1\) для Worley (веса \(0.625,\ 0.25,\ 0.125\)); для Perlin амплитуда на октаву убывает в \(g=2^{-0.85}\approx0.555\) раз.

**Покрытие.** Если значение шума \(S\) приблизительно равномерно на \([0,1]\), то доля объёма с \(S>1-c\) равна \(c\). Отсюда отображение «покрытие становится порогом»:

\[
s=\operatorname{clamp}\!\Big(\frac{S-(1-c)}{c},\,0,\,1\Big),
\]

где \(c\in[0,1]\) — `CloudCoverage`. Пороговое вычитание отсекает всё, кроме верхних \(c\) квантилей шума, а деление на \(c\) растягивает остаток обратно на \([0,1]\), чтобы плотность в ядре облака не зависела от \(c\). Равномерность — допущение: Perlin-Worley не равномерен, поэтому реальная доля объёма лишь приблизительно равна \(c\).

**Эрозия и профиль.**

\[
\rho=\max(s-e\,D,\;0)\cdot P(\eta)\cdot k,\qquad P(\eta)=\operatorname{smoothstep}(0,b,\eta)\,\big(1-\operatorname{smoothstep}(t,1,\eta)\big).
\]

Здесь \(D\) — детальный шум (взвешенная сумма трёх каналов), \(e\) — сила эрозии (по типу облаков), \(\eta\in(0,1)\) — высота внутри слоя, \(b,t\) — нижняя и верхняя границы профиля, \(k\) — `CloudDensity`. Вычитание \(eD\) вырезает из облака дыры мелким шумом: края становятся рваными, ядро остаётся. Высота вычисляется на сфере, потому что слой — оболочка планеты:

\[
\eta=\frac{\lVert\mathbf p-\mathbf C\rVert-R-h_{low}}{h_{high}-h_{low}},\qquad \mathbf C=(0,-R,0),\ R=6000 .
\]

### 3.4 Освещение: свет к солнцу и фаза

Пропускание к солнцу оценивается несколькими выборками плотности в направлении \(\mathbf l\) с шагом \(\Delta_l\): \(\tau_{light}=\sum_{j=0}^{J-1}\rho(\mathbf p+\mathbf l(j+\tfrac12)\Delta_l)\,\Delta_l\), \(T_{light}=e^{-\tau_{light}}\). Это тот же закон Бера-Ламберта, только вложенный.

**Двухлепестковая HG-фаза.** Одна HG плохо описывает облако: капли рассеивают сильно вперёд (ореол вокруг солнца) и слабо назад. Смесь двух нормированных функций тоже нормирована:

\[
p(\mu)=(1-b)\,p_{HG}(\mu,g_1)+b\,p_{HG}(\mu,g_2),\qquad \int_{4\pi}p\,d\omega=(1-b)+b=1 .
\]

Для \(g_1=-0.15,\ g_2=0.5,\ b=0.8\) значения: \(p(\mu{=}1)\approx0.39\), \(p(0)\approx0.049\), \(p(-1)\approx0.040\); изотропное значение \(1/4\pi\approx0.080\). Свет вперёд сильнее изотропного в 5 раз, назад вдвое слабее.

!!! abstract "Теория"
    Горизонтальная форма облачной фазы как смеси двух HG: A. Schneider, N. Vos, «The Real-time Volumetric Cloudscapes of Horizon: Zero Dawn», SIGGRAPH 2015 (Advances in Real-Time Rendering). Многократное рассеяние как сумма «октав» с убывающей экстинкцией, анизотропией и вкладом: S. Hillaire, «Physically Based Sky, Atmosphere and Cloud Rendering in Frostbite», SIGGRAPH 2016 (Physically Based Shading in Theory and Practice); M. Wrenninge et al., «Art-Directable Multiple Volumetric Scattering», SIGGRAPH 2013 Talks. «Powder»-член \(1-e^{-2\tau}\), темнящий края облака, описан у Schneider и Vos.

### 3.5 Шум сэмплирования и временное накопление

Если все пиксели берут отсчёты в одних и тех же точках, на облаке видны полосы. Сдвигаем начало луча на случайную долю шага \(\xi_{pix}\in[0,1)\): \(t_i=t_0+(i+\xi)\Delta\). Ошибка стратифицированного (jittered) сэмплирования для гладкой функции убывает быстрее, чем у чисто случайного, а главное — полосатость превращается в мелкозернистый шум без структуры.

!!! abstract "Теория"
    D. Mitchell, «Consequences of Stratified Sampling in Graphics», SIGGRAPH 1996. Низкодисперсионная последовательность на золотом сечении: M. Roberts, «The Unreasonable Effectiveness of Quasirandom Sequences», блог, 2018.

Шум убирает временное накопление — экспоненциальное скользящее среднее (EMA): \(H_t=(1-w)\,C_t+w\,H_{t-1}\). Если \(C_t\) независимы с дисперсией \(\sigma^2\), стационарная дисперсия

\[
\operatorname{Var}H=\frac{(1-w)^2}{1-w^2}\sigma^2=\frac{1-w}{1+w}\,\sigma^2 .
\]

Для \(w=0.8\): \(\operatorname{Var}H=\sigma^2/9\), то есть стандартное отклонение падает втрое; постоянная времени \(1/(1-w)=5\) кадров. Для верхнего предела \(w=0.9\): дисперсия в 19 раз меньше, отклонение в 4.4 раза, постоянная времени 10 кадров. Цена — запаздывание при движении (ghosting), которое сдерживается репроекцией и отбраковкой.

**Репроекция с поправкой на ветер.** Точка облака в пикселе — это \(\mathbf x=\mathbf o+\mathbf v\,d\), где \(d\) — «репрезентативная» глубина (раздел 5). Облако само дрейфует: плотность в кадре \(t\) берётся из шума в точке \(\mathbf p-\mathbf a_t\), где \(\mathbf a_t\) — накопленный сдвиг (адвекция). Та же особенность облака в прошлом кадре была в точке \(\mathbf p'\), для которой \(\mathbf p'-\mathbf a_{t-1}=\mathbf p-\mathbf a_t\), то есть \(\mathbf p'=\mathbf p-(\mathbf a_t-\mathbf a_{t-1})\). Дальше эта точка проецируется прошлой матрицей \(VP_{t-1}\).

### 3.6 Тень облака на земле

Тень в точке \(\mathbf w\) — пропускание вдоль направления на солнце: \(T=\exp(-\int\rho\,ds)\) по отрезку внутри слоя. Рендерить для каждого пикселя дорого, поэтому тень считают в 2D-карте над плоскостью \(y=0\) и читают билинейно. Проекция точки \(\mathbf p\) на плоскость вдоль солнца \(\hat{\mathbf s}\): \(\mathbf p-t\hat{\mathbf s}\) при условии \(p_y-t\,\hat s_y=0\), откуда \(t=p_y/\hat s_y\) и

\[
\mathbf p'_{xz}=\mathbf p_{xz}-\hat{\mathbf s}_{xz}\,\frac{p_y}{\hat s_y}.
\]

## 4. Алгоритм по шагам

```text
для каждого пикселя половинного разрешения:
  ray    = направление из камеры
  limit  = расстояние до геометрии (или предел слоя)
  [start, finish] = ray ∩ (внешняя сфера) \ (внутренняя) \ (планета)
  step   = (finish - start) / N
  jitter = frac(noise(pixel, frame) + (frame mod 8) * 0.618034)
  T = 1; L = 0
  for i in 0 .. N-1:
    p   = origin + ray * (start + (i + jitter) * step)
    rho = density(p)
    if rho < eps: continue
    tau_l = sum_{j<J} density(p + sun * (j + 0.5) * dl) * dl
    a     = 1 - exp(-rho * step * k_ext)
    ell   = (ambient + E_sun * exp(-tau_l) * phase) * darken
    L += T * a * ell;  T *= 1 - a
    if T < 0.01: break
  history = reproject_and_clamp(L, T)           // temporal
  full    = bilateral_upsample(history, depth)  // 2x2, вес по глубине
  color   = full.rgb + full.a * scene
```

## 5. Как это сделано в IkigaiEngine

### 5.1 Цепочка стадий

```mermaid
flowchart LR
    CL["Compose"] --> CD["CloudDepth<br/>копия глубины"] --> CR["CloudRaymarch<br/>0.5x, MRT: цвет + расстояние"]
    CR --> CH["CloudHistory<br/>репроекция + клэмп"] --> CC["CloudComposite<br/>билатеральный апсемпл"] --> TR["Transparent"]
    SM["CloudShadowMap<br/>256x256, каждые 2 кадра"] -.-> LI["Lighting: тень облаков"]
```

Порядок стадий в пайплайне: `CloudShadowMap`, `Lighting`, `EnvironmentSky`, `SSR`, `SSGI`, `Compose`, `CloudDepth`, `CloudRaymarch`, `CloudHistory`, `CloudComposite`, `Transparent` (`assets_packs/weather/renderPipeline/weather.json:L18705`, `:L18808`, `:L18825`, `:L18838`, `:L18864`, `:L18883`, `:L18899`). Цели `Clouds`, `CloudDistance`, `CloudHistory`, `CloudDepth` имеют `Scale: 0.5` и формат `RGBA_FLOAT` (`assets_packs/weather/renderPipeline/weather.json:L17427-L17510`).

### 5.2 Шум: что генерируется и что используется

3D-шум формы и деталей генерируется один раз compute-стадиями `ShapeNoiseInit` и `DetailNoiseInit`. Формат — `RGBA_FLOAT` 3D с `REPEAT` (`assets_packs/weather/renderPipeline/weather.json:L936-L976`), размеры в разных пайплайнах разные: `ShapeNoise` 64³ и `DetailNoise` 32³ в `environment-clouds.json`, но 32³ и 16³ в `weather.json`, `environment-clouds-lite.json` и `environment-clouds-dynamic.json` (проверено разбором JSON). Поэтому цифры «64³/32³» из справочной страницы верны только для одного из пайплайнов.

Канал R шума формы — Perlin-Worley (`assets_packs/environment/shaders/render/portable/environmentShapeNoise.comp.glsl:L117-L128`):

```glsl
float perlin = mix(1.0f, perlin_fbm(tex_coord, 4.0f, 7), 0.5f);
perlin = abs(perlin * 2. - 1.);
float freq = 4.0f;
float worley0 = worley_fbm(tex_coord, freq);
float worley1 = worley_fbm(tex_coord, freq * 2.0f);
float worley2 = worley_fbm(tex_coord, freq * 4.0f);
float perlin_worley = remap(perlin, 0.0f, 1.0f, worley0, 1.0f);
vec4 cloud = vec4(perlin_worley, worley0, worley1, worley2);
```

Это ровно формула \(PW=W+P(1-W)\) из 3.3. Шум тайлится: решётка градиентов и ячейки Worley берутся по модулю `freq` (`environmentShapeNoise.comp.glsl:L34-L41`, `:L75`), поэтому текстура с `REPEAT` бесшовна. Деталь — тот же Worley FBM на частотах 8, 16, 32 (`assets_packs/environment/shaders/render/portable/environmentDetailNoise.comp.glsl:L117-L126`). Кривой шум `CurlNoise` — не генерируется, а загружается из файла (`Path` в пайплайне).

!!! warning "Не подтверждено"
    Размеры из JSON и содержимое шейдера подтверждены, но как эти параметры влияют на вид (какой пайплайн реально используется на какой платформе и качестве), не прослеживалось.

**`JitterNoise`.** Это не генерируется шейдером: текстура 64×64 `RGBA_INT` с данными прямо в JSON (`ColorData`, `assets_packs/weather/renderPipeline/weather.json:L978-L995`). Вопрос «откуда она» из справочной страницы закрывается так: данные встроены в пайплайн. Я проверил статистику ячеек в красном канале: все 256 значений встречаются поровну (гистограмма плоская), каналы R, G, B совпадают, корреляция соседей по строке около +0.02. Для blue noise соседние значения должны быть заметно *анти*коррелированы, поэтому текстура ближе к равномерному белому шуму со сглаженной гистограммой, чем к blue noise (эксперимент автора урока, не часть движка).

!!! info "Вывод"
    Для временного накопления нужен шум, у которого спектр сосредоточен на высоких частотах, тогда пятнистость легко фильтруется. Белый шум требует больше кадров накопления для того же эффекта. Проверка визуально: при `HistoryWeight` порядка 0.8 мерцание на краях облаков должно быть заметнее, чем при blue noise. Это гипотеза, на экране не сверялось.

### 5.3 Плотность

Функция `environmentDensity` (`assets/engine/shaders/render/lib/environmentCloudDensity.glsl:L4-L21`):

```glsl
float height=(length(p-vec3(0,-radius,0))-radius-engine_Environment.CloudLayer.x)
    /max(engine_Environment.CloudLayer.y-engine_Environment.CloudLayer.x,.001);
float coverage=engine_Environment.CloudLayer.z;
if(height<=0 || height>=1 || coverage<=0) return 0;
vec3 q=p-vec3(engine_Environment.CloudOffset.x,0,engine_Environment.CloudOffset.y);
q.xz+=(textureLod(curlNoise,q.xz*.005,0).rg*2-1)*12;
vec4 shape=textureLod(shapeNoise,q*.003,0);
float base=clamp((shape.r-(1-coverage))/max(coverage,.001),0,1);
float detail=dot(textureLod(detailNoise,q*.007,0).rgb,vec3(.625,.25,.125));
```

Ниже по файлу профиль и эрозия по типу облаков: `Cumulus` \(b=0.18,\ t=0.55,\ e=0.18\), `Stratus` \(0.06,\ 0.85,\ 0.08\), `Storm` \(0.12,\ 0.8,\ 0.09\); итог умножается на `CloudLayer.w` (`CloudDensity`) (`assets/engine/shaders/render/lib/environmentCloudDensity.glsl:L15-L20`). Масштабы: форма тайлится каждые \(1/0.003\approx333\) единицы, детали каждые \(1/0.007\approx143\); искажение curl до \(\pm12\) единиц, curl тайлится каждые 200. Слой по умолчанию — от 80 до 160 единиц над сферой радиуса 6000 (`src/engine/environmentModule/environment.h:L26-L29`), то есть толщина 80 единиц (на горизонте луч проходит в слое 412 единиц, из зенита 80).

Отличия от доклада Horizon Zero Dawn:

- **Покрытие — скаляр**, а не 2D-карта погоды; пространственная вариация только из шума.
- **Используется только канал R формы.** Каналы G, B, A (Worley FBM) пишутся, но во всех найденных читателях `environmentDensity` и дублирующих функций (`environmentClouds.frag.glsl`, `environmentCloudCapture.frag.glsl`, `environmentCloudTransparent*.frag.glsl`, `streamedCloudSurface.frag.glsl`) берётся только `shape.r` (проверено поиском `shape` по шейдерам). У Schneider эти каналы формируют низкочастотный FBM, вычитаемый из Perlin-Worley и дающий более «пухлую» форму.
- **Три типа облаков** выбираются дискретным `CloudShape.x` и константами в шейдере, а не картой типов.

Плотность до 0.025 на единицу длины при толщине 80 даёт максимальную оптическую глубину по вертикали порядка \(0.025\cdot80\cdot\overline P\approx1\)-2 (\(\overline P\) — среднее значение профиля): облака оптически тонкие. Реальные кучевые имеют \(\tau\) в десятки; для однократной модели это смягчает отсутствие многократного рассеяния (вывод, не измерялось).

### 5.4 Ray marching

`marchClouds` (`assets_packs/environment/shaders/render/portable/environmentClouds.frag.glsl:L61-L97`) пересекает луч с внешней сферой радиуса \(R+h_{high}\) и вычитает внутреннюю и планету (`sphereInterval`, `:L41-L45`). Число шагов — `environmentCloudViewSteps(Lighting.w)`, то есть \(\min(\text{автор},\text{качество})\) в \([8,96]\) (`assets/engine/shaders/render/lib/environment.glsl:L22-L26`); длина шага \(\Delta=(\text{finish}-\text{start})/N\) *адаптивна к длине пути*, а не фиксирована. Рабочий цикл:

```glsl
float opacity=1-exp(-density*stepLength*max(data_UBO.Lighting.y,0));
float dark=environmentEnabled()?engine_Environment.CloudShape.y:0;
vec3 light=(ambient*data_UBO.Lighting.x+environmentCloudSun(p,radiance)*exp(-lightDepth)*phase)*mix(1,.3,dark);
float distanceWeight=T*opacity;
weightedDistance+=(start+(float(i)+jitter)*stepLength)*distanceWeight;opacitySum+=distanceWeight;
L+=distanceWeight*light;T*=1-opacity;
```

(`assets_packs/environment/shaders/render/portable/environmentClouds.frag.glsl:L88-L93`). Это формулы 3.2 слово в слово: `opacity` — \(\alpha_i\), `distanceWeight` — \(T_i\alpha_i\), `L += T alpha ell`, `T *= 1 - alpha`. Выход при \(T<0.01\) и пропуск пустых шагов (`density <= .00001 → continue`) экономят свет-марш (`:L83-L85`).

**Фаза.** `mix(hg(cosine,-.15), hg(cosine,g), .8)` где \(g=\) `SunColor.w`, у материала \(0.5\) (`assets_packs/environment/shaders/render/portable/environmentClouds.frag.glsl:L75`, `assets_packs/environment/materials/render/portable/environmentClouds.mat:L33-L38`): формула 3.4 с \(g_1=-0.15,\ g_2=0.5,\ b=0.8\). `hg` нормирована с множителем \(1/4\pi\) (`12.5663706`, `:L60`).

**Свет.** Светлый марш — до 6 выборок \(\rho\) вперёд к солнцу с шагом \(\Delta_l=16\cdot6/J\) (\(J\) — число выборок по качеству), поэтому суммарная длина пути \(\approx96\) единиц не зависит от \(J\) (`environmentClouds.frag.glsl:L80-L87`, `assets_packs/weather/renderPipeline/weather.json:L18848-L18853`). Ambient — зенитный цвет sky-view \(\times0.4\) с нижней границей (`assets/engine/shaders/render/lib/environmentCloudLighting.glsl:L4-L8`), весовой множитель `Lighting.x=0.25`. Прямой свет солнца ослабляется пропусканием атмосферы в точке (`environmentCloudSun`, `:L9-L11`), поэтому закатное облако краснеет. Сам цвет облака — «дальше» атмосферы: ослабление и подсветка воздухом применяются только к доле, закрытой облаком, `L*A.T + A.L*(1-T)` (`:L12-L18`).

**Шаги по умолчанию.** Автор шагов в стадии `CloudRaymarch` задан как 24 (`Lighting.w`, `assets_packs/weather/renderPipeline/weather.json:L18848-L18853`), у материала по умолчанию 48 (`assets_packs/environment/materials/render/portable/environmentClouds.mat:L39-L44`), ограничение качества: Low 24, Medium 48, High 96 (`src/engine/environmentModule/environmentQuality.cpp:L41-L74`). Реальное число шагов в `weather.json` — 24 при любом уровне качества; значение 96 в справочной странице — верхнее ограничение, а не рабочее значение. Длина шага при 24 шагах: 3.3 единицы из зенита и около 17 единиц на горизонте (подсчёт по геометрии слоя, 3.3).

!!! bug "Подозрение"
    Видимая непрозрачность шага умножается на `Lighting.y` (`environmentClouds.frag.glsl:L88`), а оптическая глубина к солнцу `lightDepth` — нет (`:L87`). При `Lighting.y = 1` (значение во всех просмотренных пайплайнах) разницы нет; при другом значении тени внутри облака окажутся несогласованны с его непрозрачностью. Функционально не проверялось.

**Репрезентативное расстояние.** Для репроекции нужна одна глубина на пиксель, но луч проходит сквозь полупрозрачный слой. Шейдер считает среднее по шагам, взвешенное на \(T\alpha\): \(\bar d=\sum d_iT_i\alpha_i/\sum T_i\alpha_i\), и пишет его во второй выход `CloudDistance` (`environmentClouds.frag.glsl:L91-L94`, `:L103`). Это глубина «центра массы» непрозрачности; она корректна для плотной сердцевины и размыта на краях.

### 5.5 Временное накопление и апсемпл

`CloudHistory` (`assets_packs/environment/shaders/render/portable/environmentCloudHistory.frag.glsl:L32-L45`) делает по порядку: (1) точка \(\mathbf o+\mathbf v\bar d\), сдвинутая на разность адвекций (3.5); (2) проекция прошлым \(VP\); (3) отбраковка, если прошлое расстояние отличается больше чем на \(\max(4,\ 0.15\bar d)\); (4) AABB-клэмп истории по 3×3 текущим соседям (в том числе по компоненте \(T\)); (5) \(\operatorname{mix}(\text{cur},\text{hist},w)\) с \(w=\min(\text{HistoryWeight},0.9)\), по умолчанию 0.8 (`assets_packs/environment/materials/render/portable/environmentCloudHistory.mat:L15`). Значения \(w=0.8\) и \(0.9\) дают снижение стандартного отклонения шума в 3 и 4.4 раза (3.5).

Джиттер (`environmentClouds.frag.glsl:L77-L78`): `fract(noise(gl_FragCoord + FrameCount*(7,13)) + (FrameCount%8)*0.618034)`. Сдвиг по пикселю — из текстуры шума, по времени — дробная часть \(k\cdot\varphi^{-1}\) (\(\varphi^{-1}=0.618034\)) с периодом 8: последовательность \(0,\ .618,\ .236,\ .854,\ .472,\ .090,\ .708,\ .326\) равномерно заполняет \([0,1)\) уже за 8 членов (теорема трёх расстояний).

`CloudComposite` (`assets_packs/environment/shaders/render/portable/environmentCloudCompose.frag.glsl:L17-L26`): для каждого полноразмерного пикселя читает 2×2 ближайших текселя истории с билинейными весами, умноженными на \(\exp(-4096\,|z_{full}-z_{low}|)\), нормирует и пишет `cloud.rgb + cloud.a * scene.rgb`. Глубина берётся из нелинейного \(z\)-буфера \([0,1]\), поэтому большой коэффициент 4096 отсекает соседа с заметно другой глубиной и не даёт «облачному ореолу» заползать на передний план.

### 5.6 Тень облаков

`CloudShadowMap` — `R_FLOAT` 256×256, стадия обновляется каждые 2 кадра (`assets_packs/weather/renderPipeline/weather.json:L18705-L18709`); каждый тексель вызывает `environmentCloudShadowDirect` для мировой точки на плоскости \(y=0\) (`assets_packs/environment/shaders/render/portable/environmentCloudShadowMap.frag.glsl:L5-L10`), которая пересекает слой вдоль солнца, берёт до 8 равномерных выборок плотности и возвращает `mix(1, exp(-depth), CloudShape.z)` (`assets/engine/shaders/render/lib/cloudShadowDirect.glsl:L17-L39`). Потребитель проецирует точку вдоль солнца на плоскость по формуле 3.6 и мягко гасит тень у края карты (`assets/engine/shaders/render/lib/cloudShadow.glsl:L4-L16`); карта не используется, если солнце низко, камера выше нижней границы облаков или карта выключена, тогда считается прямой интеграл.

### 5.7 Что отличает от учебного варианта

| Элемент | Horizon / Frostbite | IkigaiEngine |
|---|---|---|
| Покрытие и тип | 2D weather map | скаляр на сцену + дискретный тип |
| Шум формы | Perlin-Worley + Worley FBM (низкочастотный) | только Perlin-Worley (R) |
| Свет-марш | 6 выборок в конусе + длинная выборка (по докладу) | 2-6 выборок по прямой |
| Powder-эффект | есть | нет |
| Многократное рассеяние | аппроксимация (октавы) | нет, ambient из неба |
| Шаг | фиксирован + адаптация по расстоянию | \(\Delta=\)длина пути/N |
| Джиттер | blue noise | белый (см. выше) |
| Разрешение | 1/4 (Horizon) | 1/2 |
| Тень | карта + «тень от облаков на мир» | карта 256² + прямой расчёт |

## 6. Стоимость

**Марширование** — основная статья. Половинное разрешение 1080p: \(960\times540=518\,400\) пикселей. Худший случай на пиксель: \(N\) шагов \(\times\) (1 плотность на шаге + \(J\) плотностей на световом марше) \(\times\) 3 текстурные выборки (шум формы 3D, шум деталей 3D, curl 2D). При \(N=24\), \(J=6\): \(24\cdot7\cdot3=504\) выборки на пиксель, около \(2.6\cdot10^8\) выборок на кадр. Это верхняя оценка: пустые шаги не запускают световой марш, а непрозрачность \(T<0.01\) обрывает цикл. Три выборки на плотность делают её основной единицей стоимости; при \(J=2\) (Low) световой марш в 3 раза дешевле.

Половинное разрешение даёт выигрыш в 4 раза против полного, по цене размытия на границах (билатеральный апсемпл). Временное накопление добавляет 9 выборок истории (3×3) и одну репроекцию на пиксель и убирает потребность в большем \(N\).

**Память.** Цели облаков: \(960\cdot540\cdot16\ \text{Б}\approx7.9\) МиБ каждая (`Clouds`, `CloudDistance`, `CloudHistory`, `CloudDepth`; плюс история для `CloudDistance` и `CloudHistory` по `History: true`). 3D-шум: \(64^3\cdot16=4\) МиБ и \(32^3\cdot16=0.5\) МиБ для `environment-clouds.json`, \(0.5\) МиБ и 64 КиБ для `weather.json`. Карта теней: \(256^2\cdot4=256\) КиБ.

**Карта теней**: \(256^2=65\,536\) текселей \(\times8\) выборок \(\times3\) выборки текстур \(\approx1.6\cdot10^6\) за обновление, раз в 2 кадра; на порядок меньше основного марша.

Движок не публикует покадровых цифр для облаков; приведены оценки по числу выборок, а не замеры GPU.

## 7. Альтернативы и современная практика

!!! abstract "Теория"
    **Horizon: Zero Dawn.** A. Schneider, N. Vos, SIGGRAPH 2015 (Advances in Real-Time Rendering): weather map (покрытие, осадки, тип), Perlin-Worley и Worley FBM, профили по типу, конусный световой марш, «powder» и \(1/4\)-разрешение с временной реконструкцией; бюджет около 2 мс. Продолжение: A. Schneider, «Nubis: Authoring Real-Time Volumetric Cloudscapes with the Decima Engine», SIGGRAPH 2017 (Advances in Real-Time Rendering); более поздние версии Nubis переходят на воксельные карты плотности вместо 3D-шумов.

    **Frostbite.** S. Hillaire, SIGGRAPH 2016 (см. 3.4): многократное рассеяние как сумма октав, физически осмысленные единицы, облака и атмосфера в одной системе; объёмные облака, накапливаемые в froxel-сетке с общим освещением.

    **Blue noise для временного сэмплирования.** E. Heitz et al., «A Low-Discrepancy Sampler that Distributes Monte Carlo Errors as a Blue Noise in Screen Space», SIGGRAPH 2019 (Talks). Создание blue noise: R. Ulichney, «The void-and-cluster method for dither array generation», SPIE 1993.

    **Оптимизации света.** Ограничение дальнего марша по расстоянию (LOD по расстоянию), 3D-кэш света в ячейках слоя (радиально-угловая сетка), раздельное разрешение для света и цвета.

Трейд-офф движка: простая пайплайновая реализация «ray march → history → upsample» с одной картой теней, которую можно прочитать за вечер, ценой отсутствия многократного рассеяния, пространственных карт погоды и качественного шума для сэмплирования. Это обоснованный выбор для учебного движка, где облака — один из многих эффектов.

## 8. Упражнения

1. **Бумага.** Для луча под возвышением \(5^\circ\) найдите длину пути через слой 80-160 над сферой радиуса 6000 (формула пересечения луча со сферой из C3.8, 3.6) и длину шага при \(N=24\). Сравните с таблицей из раздела 5.4 (около 377 единиц и 15.7 на шаг). Оцените оптическую глубину вдоль луча при постоянной плотности 0.02 и непрозрачность одного шага.
2. **Бумага.** Выведите дисперсию EMA (3.5) для \(w=0.85\) и найдите, при каком \(w\) стандартное отклонение шума падает в 5 раз. Какую задержку реакции (постоянную времени) это даёт?
3. **Эксперимент (в `testModule/`, без правки движка).** Напишите временный скрипт: сгенерируйте на CPU Worley FBM 32³ по коду `environmentShapeNoise.comp.glsl`, постройте гистограмму канала R после `remap` и проверьте допущение «доля значений выше \(1-c\) равна \(c\)» для \(c=0.6\). Насколько фактическое покрытие отличается от \(c\)?
4. **Бумага.** Предложите, как добавить «powder»-множитель \(1-e^{-2\tau_{light}}\) и многократное рассеяние в стиле Hillaire (\(N=3\) октавы с \(a=b=c=0.5\)) в строку `light=` из 5.4. Какие переменные нужно пересчитать внутри цикла по октавам и как изменится число выборок плотности?

## См. также

- Справка по движку: [Окружение](../../engine/rendering/environment.md), [Поверхность окружения](../../engine/rendering/environment-surface.md), [Освещение, тени, постобработка](../../engine/rendering/lighting-shadows-post.md), [Постобработка](../../engine/rendering/post-processing.md).
- Соседние уроки: [C3.8 Атмосферное рассеяние](atmosphere.md), [C3.7 HDR и пост-эффекты](hdr-post.md), [C3.6 TAA](taa.md), [C3.3 Shadow mapping](shadow-mapping.md), [C3.5 IBL и split-sum](ibl-split-sum.md).
