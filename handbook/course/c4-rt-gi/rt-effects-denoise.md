---
title: "C4.2 RT-эффекты и денойзинг"
description: "Мягкие тени дисковой выборкой, RTAO по косинусной полусфере, глоссические отражения с importance sampling GGX и выводом веса оценщика, SSR-confidence, directional surface cache и пространственно-временной фильтр шума"
verified_at: ebeca4c9
---

# C4.2 RT-эффекты и денойзинг

В C4.1 мы получили структуры, по которым можно пускать лучи. Здесь используем их: четыре RT-эффекта движка (тени, AO, отражения, диффузный GI) и фильтр, без которого результат 4 лучей на пиксель непригоден. Справочник: [GI и ray tracing](../../engine/rendering/gi-raytracing.md), раздел 5.

Предпосылки: C4.1 (ray query и RT pipeline), C3.1 (PBR, GGX), C3.4 (SSR и confidence), C3.6 (TAA и джиттер), C0.2 (проекции).

## 1. Задача

Каждый эффект сводится к интегралу, а интеграл оценивается методом Монте-Карло. Бюджет движка скромный: во всех поставляемых пресетах `Samples = 4` (push-константа, §5.1). При четырёх выборках результат состоит из нескольких дискретных значений, и без фильтра картинка выглядит как цифровой шум. Задача урока: (1) написать корректные (несмещённые там, где это возможно) оценщики, (2) понять, какой шум остаётся, и (3) убрать его, не размыв границы и не оставив «хвостов» за движущимися объектами.

## 2. Базовые понятия

- **Оценщик Монте-Карло.** Случайная величина, математическое ожидание которой равно интегралу. **Несмещённый** (unbiased), если матожидание точное; **смещённый** (biased) — если нет, но обычно с меньшей дисперсией.
- **Importance sampling.** Направления выбираются с плотностью \(p(\omega)\), похожей на подынтегральную функцию, а вклад делится на \(p\).
- **Шум = дисперсия.** Среднее \(N\) независимых выборок имеет дисперсию \(\sigma^2/N\); чтобы вдвое уменьшить стандартное отклонение, нужно вчетверо больше лучей.
- **Edge-stopping функция.** Вес, который гасит смешивание пикселей с разными глубиной, нормалью или яркостью. Фильтр с такими весами называется joint bilateral.
- **Репроекция.** Для пикселя находим, где та же точка мира была в прошлом кадре, и берём там накопленный результат.
- **Disocclusion** — пиксель, который в прошлом кадре был закрыт; истории у него нет.
- **История и её длина.** Накопленный результат плюс счётчик, сколько кадров в него вошло.
- **Ghosting** — шлейф за движущимся объектом из-за использования чужой истории.
- **Clamp истории.** Ограничение прошлого значения диапазоном текущей окрестности, чтобы отсечь устаревшее освещение.

## 3. Математика

### 3.1 Дисперсия бинарного эффекта

Для видимости \(V\in\{0,1\}\) со средним \(p\) и \(N\) выборок оценка \(\hat p=\frac1N\sum V_i\) имеет \(\mathrm{Var}[\hat p]=p(1-p)/N\). Максимум при \(p=0.5\): \(\sigma=\sqrt{0.25/4}=0.25\) при \(N=4\). Сама оценка принимает только значения \(\{0,\tfrac14,\tfrac12,\tfrac34,1\}\), то есть 5 уровней серого на пиксель; это и есть «зерно» тени и AO до фильтра.

### 3.2 Мягкая тень: диск вокруг направления на свет

Идеальная точечная лампа даёт резкую тень. Реальный источник имеет угловой размер, и доля видимого диска источника из точки \(\mathbf p\) равна \(S(\mathbf p)=\frac{1}{\Omega}\int_{\Omega}V(\mathbf p,\omega)\,d\omega\). Оценка: выбрать \(N\) направлений равномерно в диске и усреднить видимость.

Направление \(\mathbf l\) на центр источника, ортонормированная пара \(\mathbf t,\mathbf b\perp\mathbf l\), радиус диска (в единицах тангенса угла) \(s\). Берём \(r=\sqrt{\xi_1}\), \(\phi=2\pi\xi_2\):

\[
\mathbf l'=\mathrm{normalize}\bigl(\mathbf l+s\,r\,(\mathbf t\cos\phi+\mathbf b\sin\phi)\bigr).
\]

Корень нужен потому, что площадь кольца растёт как \(r\,dr\): при \(r=\xi_1\) точки скопились бы у центра, а при \(r=\sqrt{\xi_1}\) плотность по площади диска равномерна. Для малых \(s\) телесный угол элемента диска отличается от его площади на множитель \((1+\rho^2)^{-3/2}\) (\(\rho\le s\)), при \(s=0.02\) это \(\approx 0.9994\), поэтому равномерность по диску равна равномерности по телесному углу.

**Ширина полутени.** Если непрозрачный край находится на расстоянии \(\Delta\) от получателя, то конус с полууглом \(s\) на этом расстоянии имеет радиус \(s\Delta\). Край проходит весь конус, когда точка смещается на \(2s\Delta\), поэтому ширина полутени \(w=2s\Delta\). При \(s=0.02\) и \(\Delta=1\) м имеем \(w=4\) см.

### 3.3 AO: косинусная полусфера

Ambient occlusion на расстоянии \(r_{ao}\): \(A(\mathbf p)=\frac1\pi\int_{\Omega^+}V_{r_{ao}}(\mathbf p,\omega)\cos\theta\,d\omega\). Если выбирать направления с плотностью \(p(\omega)=\cos\theta/\pi\), оценщик \(\frac1N\sum V_i\cos\theta_i/p(\omega_i)\cdot\frac1\pi=\frac1N\sum V_i\): косинус и \(\pi\) сокращаются, остаётся доля неокклюдированных лучей.

**Метод Малли.** Равномерная точка диска \((x,y)=(r\cos\phi,r\sin\phi)\), \(r=\sqrt{\xi_1}\), поднимается на полусферу: \(z=\sqrt{1-r^2}\). Проверим плотность. Плотность по площади диска \(1/\pi\). Элемент площади \(dA=r\,dr\,d\phi\); на сфере \(r=\sin\theta\), \(dr=\cos\theta\,d\theta\), поэтому \(dA=\sin\theta\cos\theta\,d\theta\,d\phi=\cos\theta\,d\omega\). Следовательно, \(p(\omega)=\frac1\pi\cdot\frac{dA}{d\omega}=\frac{\cos\theta}{\pi}\). Ровно это делает `cosineDirection`.

### 3.4 Диффузный GI одним отскоком

Освещённость \(E(\mathbf n)=\int L_i\cos\theta\,d\omega\), диффузное отражение \(L_o=\frac{\rho}{\pi}E\). При косинусной выборке \(\frac1N\sum L_i\cos\theta_i/(\cos\theta_i/\pi)=\frac\pi N\sum L_i\), то есть \(E/\pi=\frac1N\sum L_i\). Движок хранит именно среднее \(E/\pi\), а умножение на альбедо делает композиция.

### 3.5 Глоссические отражения: GGX и вес оценщика

Отражённая яркость в направлении \(\mathbf v\):

\[
L_o(\mathbf v)=\int_{\Omega^+}L_i(\mathbf l)\,f_r(\mathbf v,\mathbf l)\,(\mathbf n\cdot\mathbf l)\,d\mathbf l,\qquad
f_r=\frac{D(\mathbf h)\,F\,G}{4\,(\mathbf n\cdot\mathbf l)(\mathbf n\cdot\mathbf v)},\quad \mathbf h=\frac{\mathbf v+\mathbf l}{\lVert\mathbf v+\mathbf l\rVert}.
\]

Здесь \(D\) — распределение нормалей микрограней, \(F\) — Френель, \(G\) — маскирование-затенение. Выбираем не \(\mathbf l\), а полувектор \(\mathbf h\) с плотностью \(p_h(\mathbf h)=D(\mathbf h)(\mathbf n\cdot\mathbf h)\) (она нормирована на 1 по определению \(D\)). Направление света получается зеркальным отражением: \(\mathbf l=2(\mathbf v\cdot\mathbf h)\mathbf h-\mathbf v\). Переход от \(d\mathbf h\) к \(d\mathbf l\) даёт якобиан \(d\mathbf l=4(\mathbf v\cdot\mathbf h)\,d\mathbf h\), значит

\[
p_l(\mathbf l)=\frac{D(\mathbf h)(\mathbf n\cdot\mathbf h)}{4(\mathbf v\cdot\mathbf h)}.
\]

**Вес одной выборки** равен подынтегральной функции, делённой на плотность:

\[
w=\frac{L_i\,f_r\,(\mathbf n\cdot\mathbf l)}{p_l}
=L_i\cdot\frac{D F G}{4(\mathbf n\cdot\mathbf l)(\mathbf n\cdot\mathbf v)}\cdot(\mathbf n\cdot\mathbf l)\cdot\frac{4(\mathbf v\cdot\mathbf h)}{D(\mathbf n\cdot\mathbf h)}
=L_i\,\frac{F\,G\,(\mathbf v\cdot\mathbf h)}{(\mathbf n\cdot\mathbf v)(\mathbf n\cdot\mathbf h)}.
\]

Член \(D\) сократился, косинус \(\mathbf n\cdot\mathbf l\) тоже. Это и есть формула из `weightReflectionRadiance`. Для \(G\) движок берёт произведение Smith-Schlick \(G=G_1(\mathbf n\cdot\mathbf v)\,G_1(\mathbf n\cdot\mathbf l)\), \(G_1(x)=\frac{x}{x(1-k)+k}\), \(k=\frac{(r+1)^2}{8}\) (Karis 2013, вариант для прямого освещения), а \(F=F_0+(1-F_0)(1-\mathbf v\cdot\mathbf h)^5\).

**Вывод выборки угла.** Пусть \(D(\theta)=\frac{\alpha^2}{\pi((\alpha^2-1)\cos^2\theta+1)^2}\), \(\alpha=r^2\). Азимут равномерен. Маргинальная функция распределения по \(\theta\), с заменой \(c=\cos^2\theta\), \(dc=-2\cos\theta\sin\theta\,d\theta\):

\[
F(\theta)=\int_0^\theta 2\pi D\cos\theta'\sin\theta'\,d\theta'=\int_{c}^{1}\frac{\alpha^2\,dc'}{(1+(\alpha^2-1)c')^2}=\frac{1-c}{1+(\alpha^2-1)c}.
\]

Приравняем \(F=\xi\) и решим относительно \(c\): \(c=\cos^2\theta=\dfrac{1-\xi}{1+(\alpha^2-1)\xi}\). Это в точности формула `cosTheta=sqrt((1-u)/(1+(alpha*alpha-1)*u))`.

### 3.6 Fallback по уверенности SSR

Пусть \(c\in[0,1]\) — уверенность SSR, \(w_g\) — вес «глоссиности» по roughness, \(\text{ibl}\) — предынтегрированное окружение. Цепочка смешиваний движка:

\[
\text{fallback}=\mathrm{mix}\bigl(\text{ibl},\,R_{rt},\,1-\mathrm{smoothstep}(0.8,\,0.9,\,c)\bigr),\qquad
\text{out}=\mathrm{mix}\bigl(\text{ibl},\ \mathrm{mix}(\text{fallback},\text{ssr},c),\ w_g\bigr),
\]

где \(R_{rt}\) — результат RT-трассировки. При \(c\ge0.9\) лучи не пускаются вообще, при \(c<0.8\) вклад лучей полный.

**Смещение заполнения.** Лучи без попадания заменяются значением \(\text{ibl}\): \(\frac{1}{S}\bigl(\sum_{hit}w_i+(S-n_{hit})\,\text{ibl}\bigr)\). Это несмещённо лишь если окружение, выбранное данным BRDF, примерно константа по направлениям. Иначе возникает смещение; оно сознательно принято ради отсутствия чёрных дыр там, где луч улетел в небо.

### 3.7 Накопление во времени

**Репроекция.** Пусть \(\mathbf m\) — движение точки в UV между кадрами (без джиттера), а текстель текущего кадра видит сцену в точке, смещённой джиттером \(\boldsymbol\xi_t\) относительно центра текселя. Тогда центр текселя прошлого кадра, видевшего ту же точку: \(\mathrm{uv}_{prev}=\mathrm{uv}-\mathbf m+(\boldsymbol\xi_t-\boldsymbol\xi_{t-1})\). Если не добавить разность джиттеров, то на неподвижной камере история будет браться со сдвигом на долю пикселя.

**Накопление.** Среднее с весом \(\alpha\): \(y_t=(1-\alpha)\,y_{t-1}+\alpha\,x_t\). При \(\alpha=1/n\) (n — длина истории) это точное среднее \(n\) выборок, дисперсия \(\sigma^2/n\). Если длину ограничить \(n_{max}\), то \(\alpha=1/n_{max}\) постоянен, фильтр становится экспоненциальным со стационарной дисперсией

\[
\mathrm{Var}[y]=\sigma^2\,\frac{\alpha}{2-\alpha},\qquad N_{eff}=\frac{2-\alpha}{\alpha}.
\]

Вывод: \(\mathrm{Var}[y]=(1-\alpha)^2\mathrm{Var}[y]+\alpha^2\sigma^2\Rightarrow \mathrm{Var}[y]=\alpha^2\sigma^2/(1-(1-\alpha)^2)=\alpha\sigma^2/(2-\alpha)\). Для \(\alpha=0.15\) (вес истории \(0.85\)) получаем \(N_{eff}\approx12.3\) кадров.

**Лаг и clamp.** Чем длиннее история, тем меньше шум и тем дольше «догоняется» смена освещения: после скачка доля старого значения \((1-\alpha)^k\), то есть до остатка 5% нужно \(k=\ln0.05/\ln(1-\alpha)\) кадров (для \(\alpha=0.15\) около 18). Clamp истории в окрестность текущего кадра (min/max 3x3 или \(\mu\pm\gamma\sigma\)) сокращает лаг и ghosting ценой смещения.

### 3.8 Пространственный joint bilateral фильтр

\[
\hat x(\mathbf p)=\frac{\sum_{\mathbf q\in K}w(\mathbf p,\mathbf q)\,x(\mathbf q)}{\sum_{\mathbf q\in K}w(\mathbf p,\mathbf q)},\quad
w=\underbrace{e^{-\lVert\mathbf p-\mathbf q\rVert^2/2\sigma_s^2}}_{\text{гаусс}}\cdot\underbrace{e^{-\lvert z_p-z_q\rvert/\sigma_z}}_{\text{глубина}}\cdot\underbrace{\max(0,\mathbf n_p\!\cdot\!\mathbf n_q)^{k}}_{\text{нормаль}}.
\]

Ядро \(K\) размера \((2R+1)^2\). Если веса постоянны, это обычное усреднение: для AO из §3.1 при \(R=1\) оно даёт до 9 пикселей по 4 луча, то есть \(N=36\) и \(\sigma\approx0.083\) вместо 0.25 (оценка в предположении независимости соседей, на деле они коррелируют).

## 4. Алгоритм по шагам

```text
для каждого RT-эффекта, каждый кадр:
  1. trace:   raw[p] = (1/N) sum_i estimator(p, xi_i)         // RT-стадия, N = Samples
  2. spatial: s[p]   = bilateral(raw, depth, normal)           // 3x3 .. 7x7
  3. temporal (если включён и история валидна):
       uv_prev = uv - velocity - jitter_delta
       отбросить, если глубина/нормаль прошлого кадра не совпали
       h = bilinear(history, uv_prev) с отбраковкой каждого тапа
       h = clamp(h, min3x3(s), max3x3(s))
       out = mix(s, h, w_hist)
  4. history := out;  compose использует out
```

SVGF устроен иначе: сначала время, потом пространство (так фильтр можно вести по дисперсии, накопленной во времени): \(\text{accum}\to\)оценка дисперсии\(\to\)5 итераций à-trous с шагом \(2^i\). Радиус по формуле \(2\sum_{i=0}^{4}2^i=62\) пикселя, то есть окно \(125\times125\) за \(5\cdot25=125\) выборок на пиксель.

## 5. Как это сделано в IkigaiEngine

### 5.1 Цепочка и параметры стадий

Пресеты лежат в `assets_packs/raytracing/renderPipeline/hybrid-*.json`. Push-константа — байты структуры `Options {uint Mode; uint Samples; float Radius; float Bias}` (`assets_packs/raytracing/shaders/raytracing/hybrid.rgen:L20`). Расшифровка байтов:

| Стадия | Mode | Samples | Radius | Bias | Шейдер |
|---|---|---|---|---|---|
| `RTShadowRawTrace` (`assets_packs/raytracing/renderPipeline/hybrid-shadows.json:L6220-L6275`) | 0 | 4 | 0.02 | 0.005 | `visibility.comp` (ray query) |
| `RTAORawTrace` (`assets_packs/raytracing/renderPipeline/hybrid-ao.json:L3292-L3347`) | 1 | 4 | 2.0 | 0.005 | `visibility.comp` |
| `RTReflectionRawTrace` (`assets_packs/raytracing/renderPipeline/hybrid-reflections.json:L3532-L3588`) | 2 | 4 | не используется | 0.005 | `glossyReflection.rgen` |
| `RTGIRawTrace` (`assets_packs/raytracing/renderPipeline/hybrid-gi.json:L3514-L3569`) | 3 | 4 | не используется | 0.005 | `hybrid.rgen` |

(например, байты `10,215,163,60` — это float `0x3CA3D70A = 0.02`, а `0,0,0,64` — `0x40000000 = 2.0`). За каждой RT-стадией идёт полноэкранный (QUAD) проход `*FilteredDenoise` с материалом `rayDenoise.mat` либо `glossyReflectionDenoise.mat` (последний лежит в пакете `screen_probes`). Параметры фильтра: `Radius 1`, `DepthSigma 0.002`, `HistoryWeight 0.85`, `UseTemporal` задаётся в стадии (`assets_packs/raytracing/materials/render/portable/rayDenoise.mat:L6-L11`). В `hybrid-shadows` `UseTemporal = 0` (`assets_packs/raytracing/renderPipeline/hybrid-shadows.json:L6288`), в остальных 1.

### 5.2 Тени и AO через ray query

Шейдер `visibility.comp` использует группы 8×8 и `rayQueryEXT` с `TerminateOnFirstHit`. Для прозрачного покрытия проверяется произведение альфы текстуры и материала с порогом экземпляра. При нулевом пороге текстура не читается. В режиме AO используется `cosineDirection(n)`, в режиме теней прямоугольник выбирает случайную точку, а остальные типы используют диск вокруг направления к лампе. `assets_packs/raytracing/shaders/raytracing/visibility.comp:L21-L39` `assets_packs/raytracing/shaders/raytracing/visibility.comp:L45-L64`

```glsl
// assets_packs/raytracing/shaders/raytracing/visibility.comp:L60-L64
            vec3 delta=light.pos-p;float distance=length(delta);vec3 l=light.type==1?normalize(-light.forward):delta/max(distance,.001);
            vec3 t=normalize(cross(abs(l.y)<.99?vec3(0,1,0):vec3(1,0,0),l));
            float r=sqrt(randomFloat()),a=6.2831853*randomFloat();float spread=light.type==1?settings.Radius:settings.Radius/max(distance,.001);
            l=normalize(l+spread*r*(t*cos(a)+cross(l,t)*sin(a)));
            sum+=visible(p,n,l,light.type==1?10000:distance-.002);
```

Это формула из §3.2 один к одному. Для направленного света `Radius` — тангенс половины угла: 0.02 соответствует углу около 1.15°, а у Солнца полуугол около 0.0047 рад, то есть тень примерно в 4 раза мягче физической (оценка по известному угловому диаметру Солнца, не из кода). Для точечных ламп и прожекторов `spread = Radius/distance` — радиус лампы в метрах. Генератор случайных чисел — PCG-вариант, засеянный `pixel + кадр * 9781` (`assets_packs/shading_shared/shaders/raytracing/frame.glsl:L15-L16`, `assets_packs/raytracing/shaders/raytracing/visibility.comp:L45-L46`); `cosineDirection` — метод Малли из §3.3 (`assets_packs/shading_shared/shaders/raytracing/frame.glsl:L17-L21`). Сэмпл без `nl > 0` проверки: луч в сторону от лампы под поверхностью упрётся в собственную поверхность и даст тень, что корректно.

### 5.3 Отражения: GGX и вес

```glsl
// assets_packs/shading_shared/shaders/raytracing/reflectionGgx.glsl:L11-L19
vec3 weightReflectionRadiance(vec3 radiance,vec3 n,vec3 v,vec3 direction,float nl,float rough,vec3 f0) {
    // BRDF / GGX-direction PDF, including the receiver's Fresnel and geometry terms.
    vec3 h=normalize(v+direction);
    float nv=max(dot(n,v),.0001),nh=max(dot(n,h),.0001),vh=max(dot(v,h),0);
    float k=(rough+1)*(rough+1)/8;
    float g=nv/(nv*(1-k)+k)*nl/(nl*(1-k)+k);
    vec3 fresnel=f0+(1-f0)*pow(1-vh,5);
    return radiance*fresnel*g*vh/max(nv*nh,.0001);
}
```

Строка `return` совпадает с \(w\) из §3.5; выборка полувектора (`assets_packs/shading_shared/shaders/raytracing/reflectionGgx.glsl:L1-L9`) совпадает с выводом угла. Вариант без видимых нормалей (VNDF) не используется (§7).

`traceGlossy` (`assets_packs/raytracing/shaders/raytracing/glossyReflectionShared.glsl:L31-L53`) пускает `Samples` лучей и **вставляет `ibl` вместо промахов**: `(reflected + (samples - hitCount) * ibl) / samples`. Лучи с `nl <= 0` тоже считаются промахами и заполняются IBL. Это смещение из §3.6. `main` (`assets_packs/raytracing/shaders/raytracing/glossyReflectionShared.glsl:L55-L80`) пропускает RT для `roughness >= 0.8` (`GlossyMaxTracedRoughness`) и для пикселей с `confidence >= 0.9` (`SsrSkipConfidence`); вес глоссиности \(w_g=1-\mathrm{smoothstep}(0.65,0.8,r)\) (`assets_packs/shading_shared/shaders/raytracing/glossyReflectionRoughness.glsl:L1-L6`).

**Две поверхности.** В `traceGlossy` отражённый луч попадает в другую поверхность. Её материал определяет радианс через `rtAccumulateDirectLight`. Затем `weightReflectionRadiance` взвешивает его с параметрами исходного пикселя. Если вращать камеру, оба направления меняются, но roughness каждой поверхности остаётся своей. `assets_packs/raytracing/shaders/raytracing/glossyReflectionShared.glsl:L31-L48` `assets_packs/shading_shared/shaders/raytracing/rtLighting.glsl:L44-L63`

!!! bug "Подозрение"
    `G` в отражениях использует \(k=(r+1)^2/8\) (форма для прямого освещения), а LUT предынтегрированного IBL строится с \(k=r^2/2\) (`assets_packs/environment/shaders/render/portable/environmentBrdf.frag.glsl:L24`). Когда трассированная и IBL-доли смешиваются (`ibl` подставляется за промахи), в сумме смешаны два разных приближения `G`. Наблюдение по коду, без замера отличия.

### 5.4 Directional surface cache

Для шероховатых диэлектриков движок умеет не пускать вторичный луч к лампам, а читать заранее освещённую «карточку». Для каждой карточки хранится 8 азимутов по 4 косинуса угла обзора (минимум 0.25), каждая ячейка — тайл 8x8 текселей (`assets_packs/shading_shared/shaders/raytracing/glossySurfaceDirections.glsl:L1-L13`). Compute `glossySurfaceRelight.comp` один раз на текстель проверяет видимость каждой лампы одним ray query и накапливает `rtDirectBrdf` для всех 32 направлений (`assets_packs/raytracing/shaders/raytracing/glossySurfaceRelight.comp:L13-L63`). Чтение билинейно по азимуту и косинусу и применимо при `Metallic <= 0.01`, `Roughness >= 0.7`, совпадении albedo (допуск 0.003), emissive (0.01) и roughness (0.01) (`assets_packs/shading_shared/shaders/raytracing/glossySurfaceSample.glsl:L11-L48`).

Память: тайл \(8\times8\) текселей \(\times\) \(8\cdot4=32\) направлений \(=2048\) текселей на карточку; в формате RGBA16F (8 байт) это 16 КиБ, для 16 карточек 256 КиБ. Смысл кэша в том, что дорогой теневой луч выполняется один раз на текстель карточки, а не на каждый луч отражения каждого пикселя.

При заданном `ReflectionSurfaceCache` код заменяет программу `RTReflectionRawTrace` на `glossyCachedReflection.shader` и добавляет проход relight. Требуется линейный аппаратный пайплайн с обычной стадией отражений. `src/engine/renderModule/renderGraph/screenProbeStage.cpp:L431-L457`

### 5.5 Фильтр `rayDenoise`

Один шейдер с вариантами `GLOSSY_REFLECTION_DENOISE` и `RAY_DENOISE_MOTION` (`assets_packs/raytracing/shaders/render/portable/rayDenoiseShared.glsl:L1-L95`):

1. **Пространственный** (`:L34-L46`): ядро \((2R+1)^2\), \(R\le3\); вес \(e^{-(x^2+y^2)/2}\,e^{-\Delta z/\sigma_z}\,\max(0,\mathbf n\cdot\mathbf n')^{32}\) (\(\Delta z\) — разность **нелинейной** глубины из текстуры).
2. **Ворота** (`:L47-L53`): без `UseTemporal` или при `FrameState.x < .5` фильтр заканчивается. История лежит на джиттерной сетке, поэтому \(\mathrm{uv}_{prev}=\mathrm{UV}-\text{Velocity}-\text{FrameState.zw}\) (`:L50`); разность джиттеров заполняется в `gameRenderer.cpp` (`src/engine/renderModule/gameRenderer.cpp:L1084-L1090`). Прошлая глубина должна отличаться меньше чем на \(2\sigma_z\), а косинус нормалей быть не меньше 0.9.
3. **Clamp** (`:L54-L61`): `low`/`high` — покомпонентные min/max исходного `Input` в 3x3 и текущего отфильтрованного цвета.
4. **История** (`:L65-L88`): билинейная выборка 4 текселей вручную (сэмплеры RT-целей часто `nearest`), каждый тап отбраковывается по глубине, нормали и (для отражений) roughness.
5. **Смешивание** (`:L89-L94`): `Color = mix(Color, history, w)`, \(w\le0.95\); `RAY_DENOISE_MOTION` умножает \(w\) на геометрическую уверенность тапов, если сцена двигалась (`engine_RayFrame.Motion.x`).

Что это значит для качества. Вес истории постоянен (0.85 по материалу), поэтому \(N_{eff}\approx12\) (§3.7), длины истории нет, а оценки дисперсии нет вовсе. На дисперсию могла бы опереться яркостная edge-stopping функция (как в SVGF), но здесь вместо неё работает clamp.


!!! bug "Подозрение"
    (1) Веса глубины считаются по нелинейной глубине с постоянным \(\sigma_z=0.002\): один метр вблизи и вдали занимает разный диапазон значений буфера, поэтому порог одинаково «строг» не во всём диапазоне. (2) Историей служит **уже размытый** выход (`RTAOFilteredPrevious`), поэтому ядро применяется к собственному результату рекурсивно, и эффективный радиус размытия со временем растёт. SVGF специально возвращает во времени результат только первой итерации à-trous. Вердикта нет: нужен сравнительный тест на статичной сцене.

### 5.6 Полноразмерный GI-фильтр с длиной истории

В цепочке screen probes (C4.4) стоят два других фильтра с тем, чего нет у `rayDenoise`: длиной истории и дисперсией. `giTemporal.comp.glsl` берёт \(\alpha=1/\text{length}\), длина растёт до `MaxHistory`, clamp идёт по \(\mu\pm\gamma\sigma\) в 3x3, а доверие равно `validity * min(1, length/ConfidenceHistory)` (`assets_packs/screen_probes/shaders/indirectLighting/denoise/giTemporal.comp.glsl:L37-L114`). `spProbeTemporal.comp.glsl` дополнительно ведёт оценку дисперсии (`tdVarianceUpdate`) и сбрасывает длину при расхождении «быстрого» и «медленного» средних (`tdAntiLag`) (`assets_packs/screen_probes/shaders/indirectLighting/denoise/temporalCommon.glsl:L57-L75`, `assets_packs/screen_probes/shaders/indirectLighting/screenProbes/spProbeTemporal.comp.glsl:L100-L153`). Порог anti-lag выводится так же, как мы выводили дисперсию EMA в §3.7: для быстрого окна \(\alpha_f\) стандартное отклонение равно \(\sigma\sqrt{\alpha_f/(2-\alpha_f)}\) (комментарий в `assets_packs/screen_probes/shaders/indirectLighting/denoise/temporalCommon.glsl:L72`).

### 5.7 Инвалидация истории

Если лампы, топология или материалы сцены изменились, история RT-эффектов должна обнулиться. `HistoryValidity` отображает причину на маску потребителей: `LightChange`, `SceneTopology`, `ProgressiveMotion` сбрасывают все RT-эффекты, `SceneMaterial` — GI и отражения (маска истории для этой причины не включает тени), `SceneDynamicPose` не сбрасывает ничего и только поднимает `sceneMoved` (`src/engine/renderModule/historyValidity.cpp:L78-L102`, `src/engine/renderModule/historyValidity.cpp:L123-L126`). Смена набора ламп обнаруживается побайтовым сравнением списка (`src/engine/renderModule/gameRenderer.cpp:L1252-L1257`). Шейдеры получают флаги через `engine_RayFrame` (`src/engine/renderModule/gameRenderer.cpp:L3886-L3895`).

## 6. Стоимость

**Лучи.** Эффект с \(S=4\) и полным разрешением 1080p: \(2\,073\,600\cdot4\approx8.3\) млн лучей на эффект в кадре, а для теней умножается ещё на число ламп (в `visibility.comp` выбирается одна лампа по `CurrentShadow.LightInfo.x`). Размер запуска берётся из `LaunchTexture`, то есть цели `RTShadowRaw` и т. п.; если цель меньше экрана, лучей меньше. Размеры целей в этом разборе не сверялись.

**Фильтр `rayDenoise`.** Пространственное ядро \(R=1\): 9 тапов по 3 чтения (цвет, глубина, нормаль) = 27; clamp: 9; история: 4 тапа по 3 чтения = 12; ворота и центр: 3. Итого порядка 50 чтений на пиксель (оценка по коду). ALU у фильтра мало, он ограничен текстурным трактом.

**Память.** История — по одной полной цели (RGBA32F) на эффект: на 1080p \(2\,073\,600\cdot16\approx32\) МиБ на эффект (формат `RGBA_FLOAT` в JSON; для AO хватило бы одного канала).

**Что измеряет движок.** Маркеры `RAY_TRACING_GPU` печатают GPU-время каждой RT-стадии в Vulkan (`src/engine/renderModule/backends/vk/rayTracingVk.cpp:L221-L227`), `HistoryCounters` считают сбросы по причинам (`src/engine/renderModule/gameRenderer.cpp:L3905-L3924`). Сохранённых результатов нет, поэтому числа выше — оценки.

## 7. Альтернативы и современная практика

!!! abstract "Теория"
    - **SVGF.** C. Schied и др., «Spatiotemporal Variance-Guided Filtering: Real-Time Reconstruction for Path-Traced Global Illumination», HPG 2017. Накопление с длиной истории, оценка дисперсии (по времени, при короткой истории по пространству 7x7), затем 5 итераций à-trous с весами по глубине (по градиенту), нормали и яркости, нормированной на \(\sqrt{\mathrm{Var}}\).
    - **À-trous.** H. Dammertz и др., «Edge-Avoiding À-Trous Wavelet Transform for Fast Global Illumination Filtering», HPG 2010.
    - **A-SVGF.** C. Schied, C. Peters, C. Dachsbacher, «Gradient Estimation for Real-Time Adaptive Temporal Filtering», HPG 2018 (Proc. ACM CGIT): оценка временного градиента освещения подстраивает длину истории.
    - **NRD: ReBLUR и ReLAX.** NVIDIA Real-Time Denoisers (библиотека RayTracingDenoiser). Описание ReBLUR: D. Zhdan, «ReBLUR: A Hierarchical Recurrent Denoiser», *Ray Tracing Gems II*, 2021. ReLAX построен на идеях SVGF для выходов ReSTIR (по описанию библиотеки).
    - **Clamp истории.** M. Salvi, «An Excursion in Temporal Supersampling», GDC 2016; B. Karis, «High Quality Temporal Supersampling», SIGGRAPH 2014 (Advances in Real-Time Rendering).
    - **GGX и выборка.** B. Walter и др., «Microfacet Models for Refraction through Rough Surfaces», EGSR 2007; B. Karis, «Real Shading in Unreal Engine 4», SIGGRAPH 2013 (\(k=(r+1)^2/8\)); E. Heitz, «Sampling the GGX Distribution of Visible Normals», JCGT 7(4), 2018.
    - **Гибридный рендер.** T. Stachowiak, «Stochastic all the things: Raytracing in hybrid real-time rendering», Digital Dragons 2018; J. Deligiannis, J. Schmid, «It Just Works: Ray-Traced Reflections in Battlefield V», GDC 2019.
    - **Много ламп.** B. Bitterli и др., «Spatiotemporal Reservoir Resampling for Real-Time Ray Tracing with Dynamic Direct Lighting», SIGGRAPH 2020 (ReSTIR).
    - **Нейросетевые денойзеры.** NVIDIA DLSS Ray Reconstruction (2023) заменяет ручной денойзер и апскейлер одной сетью; для офлайна используется Intel Open Image Denoise.

Чем практика отличается от движка. (1) Денойзеры производственного уровня работают **по эффектам раздельно** (диффузный и зеркальный сигналы, тени с отдельной обработкой расстояния до заслонителя); в движке один фильтр с изменением числа параметров. (2) Широкое окно получают дешёвыми итерациями à-trous, а не плотным ядром 7x7. (3) Тени от одной лампы фильтруют, зная расстояние до заслонителя (радиус размытия пропорционален ему, ср. \(w=2s\Delta\)); движок такого не использует. (4) Отражения без VNDF тратят часть лучей на микрограни, которые не видны под данным углом; VNDF уменьшает дисперсию при больших roughness. Выбор движка согласован с его целью: 4 луча, один проход, читаемый код.

## 8. Упражнения

1. **Дисперсия AO (на бумаге).** Для истинного AO \(p=0.8\) вычислите \(\sigma\) при \(N=4\), после 3x3 фильтра (\(N=36\)) и после накопления с \(\alpha=0.15\) (\(N_{eff}\approx12\) кадров), считая выборки независимыми. Какое \(N\) нужно, чтобы \(\sigma\) стало меньше \(0.01\)? Сравните со стоимостью в лучах.
2. **Вес GGX численно (эксперимент в `testModule/`, временно).** Реализуйте на CPU `reflectedDirection` и `weightReflectionRadiance` из `reflectionGgx.glsl` для окружения \(L_i\equiv1\). Проверьте, что при \(F=1\), \(G=1\) оценка стремится к 1 для любого \(r\) (нормировка \(\int D\cos\theta_h\,d\omega_h=1\)), и найдите, как отклонение зависит от \(r\) при реальном \(G\).
3. **Ширина полутени.** Для \(s=0.02\) и \(s=0.0047\) посчитайте \(w=2s\Delta\) при \(\Delta=0.1,1,10\) м. При каком \(\Delta\) полутень шире пикселя на расстоянии 5 м (\(K\approx935\), см. C5.5)? Оцените, сколько лучей нужно, чтобы полутень не ступенила: уровней серого в \(S\) выборках \(S+1\).
4. **Лаг фильтра.** Для веса истории \(0.85\) и \(0.95\) найдите число кадров, за которое остаток старого значения станет меньше 5% (см. §3.7). Предложите критерий сброса истории по яркости (ср. `tdAntiLag`) и оцените по формуле \(\sigma\sqrt{\alpha/(2-\alpha)}\), при каком отклонении яркостей от среднего стоит сбрасывать.

## См. также

- Движок: [GI и ray tracing](../../engine/rendering/gi-raytracing.md), [GI на screen probes](../../engine/rendering/gi-screen-probes-sdf.md), [Освещение и тени](../../engine/rendering/lighting-shadows-post.md), [Pipeline JSON](../../engine/rendering/pipeline-json.md), [Upscaling и frame generation](../../engine/rendering/upscaling-framegen.md).
- Вики: `docs/wiki/entities/screen-probe-gi.md`, `docs/wiki/concepts/ddgi.md`.
- Уроки: [C4.1 Acceleration structures](acceleration-structures.md), [C4.3 DDGI](ddgi.md), [C4.4 Screen probes](screen-probes.md), [C3.4 SSAO, SSR, SSGI](../c3-shading/ssao-ssr-ssgi.md), [C3.5 IBL и split-sum](../c3-shading/ibl-split-sum.md), [C3.6 TAA](../c3-shading/taa.md), [C3.1 PBR](../c3-shading/pbr.md).
