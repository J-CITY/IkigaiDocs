---
title: "C3.5 IBL и split-sum"
description: "Как освещение от всего окружения свернуть в три предрасчитанные текстуры: вывод split-sum Кариса, importance sampling GGX с Хаммерсли, выбор mip по PDF, косинусная свёртка для диффузного света и политика перепекания в IkigaiEngine"
verified_at: 1ec2e166
---

# C3.5 IBL и split-sum

Урок C3.1 дал нам микрофасетную BRDF, урок C3.4 — экранные эффекты, которые достраивают локальное освещение. Здесь разберём способ получить *глобальный* свет от неба и окружения за три чтения текстур на пиксель. Справочное описание модуля лежит на странице [Окружение](../../engine/rendering/environment.md) (раздел 4.8 «IBL: стадии запекания»); потребитель на стороне освещения описан в [Освещение и тени](../../engine/rendering/lighting-shadows-post.md).

Предпосылки: C3.1 (BRDF Cook-Torrance, GGX, Smith, Fresnel-Schlick), основы Монте-Карло интегрирования.

## 1. Задача

Свет от окружения (небо, облака, дальняя геометрия) приходит со всех направлений. Для каждого пикселя нужен интеграл по полусфере:

\[
L_o(\mathbf v)=\int_{\Omega^+}f_r(\mathbf l,\mathbf v)\,L_i(\mathbf l)\,(\mathbf n\cdot\mathbf l)\,d\mathbf l .
\]

Считать его честно (сотни выборок \(L_i\) на пиксель) в реальном времени нельзя. Image-based lighting (IBL) переносит почти всю работу в предрасчёт, а на кадре оставляет константное число чтений текстур. Движок делает ровно это (`assets_packs/environment/shaders/render/portable/environmentLighting.frag.glsl:L84-L90`): диффузный свет из `Irradiance`, зеркальный из `Prefilter` и `BrdfLut`.

Что получается на выходе: три предрасчитанные текстуры, два «осевых» параметра BRDF, и **допущение**, на котором всё держится. Допущение (split-sum) мы выведем в §3.3 и честно оценим, где оно ломается.

```mermaid
flowchart LR
    SKY["Environment<br/>куб 256, 9 mip<br/>(небо/HDR)"] --> IRR["Irradiance<br/>куб 32, E/π"]
    SKY --> PRE["Prefilter<br/>куб 128, 8 mip<br/>(roughness = m/7)"]
    BRDF["BrdfLut 256x256<br/>(A, B)"] --> RT["runtime:<br/>ibl()"]
    IRR --> RT
    PRE --> RT
    RT --> OUT["diffuse, specular,<br/>weight = F0·A + B"]
```

## 2. Базовые понятия

- **Radiance \(L\)** — энергия вдоль луча; **irradiance \(E(\mathbf n)=\int L\cos\theta\,d\omega\)** — энергия, пришедшая на единицу площади с нормалью \(\mathbf n\).
- **Cube map** — шесть квадратных граней, адресуемых направлением; **mip-цепочка** кубов хранит всё более «размытые» версии.
- **Solid angle (телесный угол)** тексела куба грани \(w\times w\) в среднем \(\Omega_p=4\pi/(6w^2)\) — сфера делится на \(6w^2\) текселей.
- **Importance sampling** — выбор направлений с плотностью, похожей на подынтегральную функцию, чтобы уменьшить дисперсию.
- **Hammersley set** — детерминированный набор точек \((i/N,\ \Phi_2(i))\), где \(\Phi_2\) — radical inverse по основанию 2 (двоичное отражение битов). Низкая дискрепанси: точки заполняют квадрат ровнее случайных.
- **Roughness \(\rho\)** — перцептивная шероховатость, \(\alpha=\rho^2\) — параметр распределения GGX.
- **Допущение \(\mathbf n=\mathbf v=\mathbf r\)**: при свёртке предполагают, что смотрим вдоль нормали и отражённого луча. Тогда префильтр зависит только от направления отражения и roughness.

## 3. Математика

### 3.1 Разделение диффузной и зеркальной частей

BRDF складывается из \(f_r=f_d+f_s\). Для Ламберта \(f_d=\rho_d/\pi\) (\(\rho_d\) — альбедо), и диффузный интеграл превращается в

\[
L_d(\mathbf n)=\frac{\rho_d}{\pi}\,E(\mathbf n),\qquad E(\mathbf n)=\int_{\Omega^+}L_i(\mathbf l)\,(\mathbf n\cdot\mathbf l)\,d\mathbf l,
\]

то есть зависит только от нормали: это функция на сфере, одна двумерная текстура-куб. Зеркальная часть \(f_s=\dfrac{D\,G\,F}{4(\mathbf n\cdot\mathbf l)(\mathbf n\cdot\mathbf v)}\) зависит от \(\mathbf v\), \(\mathbf n\), roughness и \(F_0\), то есть от пяти переменных. Сводить её в одну таблицу нельзя, поэтому и нужна аппроксимация.

### 3.2 Оценка Монте-Карло с importance sampling

Выберем направления \(\mathbf l_k\) с плотностью \(p(\mathbf l)\):

\[
\int f_s\,L_i\cos\theta\,d\mathbf l\ \approx\ \frac1N\sum_{k=1}^{N}\frac{f_s(\mathbf l_k,\mathbf v)\,L_i(\mathbf l_k)\,\cos\theta_k}{p(\mathbf l_k)} .
\]

### 3.3 Split-sum (Karis 2013)

Разложим сумму в произведение двух сумм:

\[
\frac1N\sum_{k}\frac{f_s L_i\cos\theta_k}{p}\ \approx\ \underbrace{\frac{\sum_k L_i(\mathbf l_k)\cos\theta_k}{\sum_k\cos\theta_k}}_{\text{prefiltered environment}}\ \cdot\ \underbrace{\frac1N\sum_k\frac{f_s(\mathbf l_k,\mathbf v)\cos\theta_k}{p(\mathbf l_k)}}_{\int f_s\cos\theta\,d\mathbf l\ \text{(BRDF-интеграл)}} .
\]

Первый множитель — средняя яркость окружения в лепестке BRDF и зависит только от направления и roughness. Второй — «белая печь»: отклик BRDF на единичное освещение, и он зависит только от \(\mathbf n\cdot\mathbf v\), roughness и \(F_0\).

**Когда равенство точное.** Если \(L_i\equiv\text{const}\), первый множитель равен \(L_i\), а второй равен \(\int f_s\cos\theta\,d\mathbf l\), и произведение совпадает с интегралом. Поэтому ошибка пропорциональна тому, насколько \(L_i\) меняется внутри лепестка. Для гладкого неба она мала, для HDR-карты с яркими лампами и острыми гранями заметна. Это не точный вывод, а *осознанное* приближение: оно избавляет нас от зависимости зеркального интеграла от самого окружения.

### 3.4 GGX и выборка половинного вектора

Нормальное распределение GGX с \(\alpha=\rho^2\):

\[
D(\mathbf h)=\frac{\alpha^2}{\pi\,\bigl((\mathbf n\cdot\mathbf h)^2(\alpha^2-1)+1\bigr)^2},\qquad \int_{\Omega^+}D(\mathbf h)\,(\mathbf n\cdot\mathbf h)\,d\mathbf h=1 .
\]

Условие нормировки означает, что \(p_h(\mathbf h)=D(\mathbf h)(\mathbf n\cdot\mathbf h)\) — валидная плотность по телесному углу вектора \(\mathbf h\). Нам нужна плотность по направлению света \(\mathbf l\), отражённому от \(\mathbf h\): \(d\mathbf l=4(\mathbf v\cdot\mathbf h)\,d\mathbf h\), поэтому

\[
p_l(\mathbf l)=\frac{D(\mathbf h)\,(\mathbf n\cdot\mathbf h)}{4\,(\mathbf v\cdot\mathbf h)} .
\]

**Обращение CDF.** Подставим \(t=\cos^2\theta_h\), \(a=\alpha^2-1\). Азимут равномерен, поэтому достаточно полярной части:

\[
F(\theta_h)=\int_0^{\theta_h}2\pi\,D\cos\theta'\sin\theta'\,d\theta'=\alpha^2\int_{t}^{1}\frac{dt'}{(a t'+1)^2}=\frac{1-t}{1+a\,t}.
\]

Приравняем \(F=\xi_2\) и решим относительно \(t\):

\[
\cos\theta_h=\sqrt{\frac{1-\xi_2}{1+(\alpha^2-1)\,\xi_2}},\qquad \varphi_h=2\pi\,\xi_1 .
\]

Пара \((\xi_1,\xi_2)\) — точка Хаммерсли \((i/N,\ \Phi_2(i))\). Затем \(\mathbf l=2(\mathbf v\cdot\mathbf h)\mathbf h-\mathbf v\).

### 3.5 BRDF LUT: вывод \(F_0A+B\)

Подставим \(p_l\) в подынтегральное выражение второго множителя:

\[
\frac{f_s\cos\theta}{p_l}=\frac{D\,G\,F}{4(\mathbf n\cdot\mathbf l)(\mathbf n\cdot\mathbf v)}\,(\mathbf n\cdot\mathbf l)\cdot\frac{4(\mathbf v\cdot\mathbf h)}{D\,(\mathbf n\cdot\mathbf h)}=F\cdot\underbrace{\frac{G\,(\mathbf v\cdot\mathbf h)}{(\mathbf n\cdot\mathbf v)(\mathbf n\cdot\mathbf h)}}_{g}.
\]

\(D\) и \(\cos\theta\) сократились. Разложим Fresnel по Шлику: \(F=F_0+(1-F_0)f_c=F_0(1-f_c)+f_c\), где \(f_c=(1-\mathbf v\cdot\mathbf h)^5\). Тогда

\[
\int f_s\cos\theta\,d\mathbf l\ \approx\ F_0\underbrace{\frac1N\sum_k g_k\,(1-f_{c,k})}_{A}\ +\ \underbrace{\frac1N\sum_k g_k\,f_{c,k}}_{B}.
\]

Величины \(A\) и \(B\) не зависят от \(F_0\): только от \(\mathbf n\cdot\mathbf v\) и roughness. Их можно сложить в таблицу 2D — **BRDF LUT**. Весь зеркальный отклик на кадре: \(F_0A+B\).

**Проверка предела.** При \(\rho\to0\) половинный вектор \(\mathbf h\to\mathbf n\), \(\mathbf v\cdot\mathbf h=\mathbf n\cdot\mathbf v\), \(G\to1\), поэтому \(g=1\), \(A=1-(1-\mathbf n\cdot\mathbf v)^5\), \(B=(1-\mathbf n\cdot\mathbf v)^5\), и \(F_0A+B\) превращается в обычный Fresnel-Schlick при нормали и лучах зеркала. Это упражнение 1.

Функция \(G\) здесь — Smith-Schlick с \(k=\alpha/2=\rho^2/2\) (так предлагает Karis для IBL; для точечных источников он же брал \(k=(\rho+1)^2/8\), как в `lighting.frag.glsl`).

### 3.6 Prefiltered environment и допущение N=V=R

Для префильтра полагаем \(\mathbf n=\mathbf v=\mathbf r\) и получаем таблицу по двум аргументам, направлению \(\mathbf r\) и roughness:

\[
\mathrm{Prefilter}(\mathbf r,\rho)=\frac{\sum_k L_i(\mathbf l_k)\,(\mathbf r\cdot\mathbf l_k)}{\sum_k(\mathbf r\cdot\mathbf l_k)},\qquad \mathbf l_k=2(\mathbf r\cdot\mathbf h_k)\mathbf h_k-\mathbf r .
\]

Цена допущения: у реального лепестка при скользящем взгляде есть смещение пика и вытянутость (эффект *off-specular*), а здесь он симметричен вокруг \(\mathbf r\). Ошибка растёт к краям силуэта.

### 3.7 Выбор mip по PDF (filtered importance sampling)

\(N\) выборок на пиксель — мало, чтобы покрыть широкий лепесток. Решение: читать не mip 0, а более размытый уровень, соответствующий площади, которую «представляет» одна выборка. Телесный угол одной выборки — \(\Omega_s=\dfrac{1}{N\,p_l(\mathbf l)}\), телесный угол тексела нулевого mip — \(\Omega_p=\dfrac{4\pi}{6w^2}\). Каждый следующий mip вчетверо больше по площади тексела, то есть на один уровень приходится множитель 4 по телесному углу:

\[
\mathrm{lod}=\frac12\log_2\frac{\Omega_s}{\Omega_p}.
\]

Числа для куба \(w=256\) и \(N=128\) в центре лепестка (\(\mathbf h=\mathbf n\), \(D=1/(\pi\alpha^2)\), \(p_l=D/4\)): \(\Omega_p=3.2\cdot10^{-5}\) ср, а

| mip префильтра | 1 | 2 | 3 | 4 | 5 | 6 | 7 |
|---|---|---|---|---|---|---|---|
| roughness \(m/7\) | 0.14 | 0.29 | 0.43 | 0.57 | 0.71 | 0.86 | 1.0 |
| lod чтения среды | 0.18 | 2.18 | 3.35 | 4.18 | 4.82 | 5.35 | 5.79 |

Для краёв лепестка плотность ниже, поэтому lod выше. Максимум ограничен числом уровней среды (8). Расчёт: roughness \(3/7\): \(\alpha^2=0.0337\), \(D=9.44\), \(p_l=2.36\), \(\Omega_s=0.0033\) ср, отношение \(103.6\), lod \(=3.35\).

### 3.8 Irradiance как косинусная свёртка

Для диффузной части нужна \(E(\mathbf n)\). Возьмём косинус-взвешенную плотность по полусфере вокруг \(\mathbf n\): \(p(\mathbf l)=\cos\theta/\pi\). Её дают координаты \(r=\sqrt{\xi_1}\), \(\varphi=2\pi\xi_2\) на единичном диске и подъём на полусферу \(z=\sqrt{1-\xi_1}\) (проекция Мальли). Тогда

\[
E(\mathbf n)\approx\frac1N\sum_k\frac{L_i(\mathbf l_k)\cos\theta_k}{\cos\theta_k/\pi}=\frac{\pi}{N}\sum_kL_i(\mathbf l_k)\quad\Rightarrow\quad \frac{E(\mathbf n)}{\pi}\approx\frac1N\sum_kL_i(\mathbf l_k).
\]

Движок хранит именно \(E/\pi\) (среднее \(L\)), потому что тогда диффузное освещение — просто `Irradiance(n) * albedo`: множитель \(1/\pi\) ламбертовской BRDF уже учтён. Это же комментарий в шейдере (`assets_packs/environment/shaders/render/portable/environmentIrradiance.frag.glsl:L43`).

## 4. Алгоритм по шагам

```text
Запекание (при старте и при перепекании по триггерам §5.3):
  A. BRDF LUT (один раз): для каждого пикселя (nv = u, rough = v):
       v = (sqrt(1-nv²), 0, nv);  A = B = 0
       для i = 0 .. N-1:
         h = importanceGGX(hammersley(i, N), n=(0,0,1), rough);  l = reflect-around-h(v)
         если l.z > 0: g = G(nv, l.z)*vh/(nh*nv);  f = (1 - vh)^5;  A += (1-f)*g;  B += f*g
       lut(u, v) = (A, B) / N
  B. Environment: для mip = 0..8, face = 0..5 захватить небо в направлениях тексела
  C. Irradiance: для face = 0..5 (куб 32): среднее Environment(lod 0) по косинусным направлениям
  D. Prefilter: для mip = 0..7 (roughness = mip/7), face = 0..5 (куб 128):
       если roughness < 0.001: копия Environment(lod 0)
       иначе: sum += Environment(l, lod по PDF) * (n·l);  weights += n·l;  результат sum/weights

Кадр (на пиксель):
  v = normalize(eye - p);  nv = clamp(n·v)
  weight   = F0 * LUT(nv, rough).x + LUT(nv, rough).y
  specular = Prefilter(reflect(-v, n), mip = rough * (levels-1)) * weight * ao
  diffuse  = Irradiance(n) * albedo * (1 - F) * (1 - metallic) * ao
```

## 5. Как это сделано в IkigaiEngine

### 5.1 Ресурсы и стадии запекания

Текстуры объявлены в `assets_packs/environment/renderPipeline/environment-clouds.json` (все `RGBA_FLOAT`, `Persistent`): `Environment` куб 256 с 9 mip (`:L739-L758`), `Irradiance` куб 32 (`:L759-L778`), `Prefilter` куб 128 с 8 mip (`:L779-L798`), `Brdf` 256×256 (`:L799-L818`). Каждый mip и грань — отдельный фреймбуфер (`"Mip"`, `"Layer"`), а запекание — это 108 квад-стадий в `StartStages` (54 на среду, 6 на irradiance, 48 на prefilter) плюс `BrdfBake`:

| Стадия | Шейдер | Выборки | Где |
|---|---|---|---|
| `BrdfBake` | `environmentBrdf.frag.glsl` | 256 | `assets_packs/environment/renderPipeline/environment-clouds.json:L19267-L19276`, `assets_packs/environment/materials/render/portable/environmentBrdf.mat:L9` |
| `EnvironmentMip{0..8}Face{0..5}` | `environmentCapture.frag.glsl` | нет | `assets_packs/environment/renderPipeline/environment-clouds.json:L19278-L19290` |
| `IrradianceMip0Face{0..5}` | `environmentIrradiance.frag.glsl` | 128 | `assets_packs/environment/renderPipeline/environment-clouds.json:L20034-L20045` |
| `PrefilterMip{0..7}Face{0..5}` | `environmentPrefilter.frag.glsl` | 128 | `assets_packs/environment/renderPipeline/environment-clouds.json:L20124-L20136` |

Roughness для mip \(m\) в JSON равна \(m/7\) (`"data_UBORoughness": 0.14285714285714285` для mip 1, `assets_packs/environment/renderPipeline/environment-clouds.json:L20228`; для mip 7 — `1.0`, `:L20804`). Во время кадра зеркальная часть читает mip как `rough * (levels - 1)` (`assets_packs/environment/shaders/render/portable/environmentLighting.frag.glsl:L89`), поэтому соответствие линейное и согласовано с запеканием: \(\rho\cdot7\to m\).

### 5.2 Шейдеры

Выборка GGX (`assets_packs/environment/shaders/render/portable/environmentBrdf.frag.glsl:L17-L21`):

```glsl
vec3 importanceGGX(vec2 xi,vec3 n,float rough) {
float alpha=max(rough*rough,.0001),a2=alpha*alpha;
float phi=2*PI*xi.x,c=sqrt((1-xi.y)/max(1+(a2-1)*xi.y,1e-6));
return normalize(tangentBasis(n)*vec3(cos(phi)*sqrt(max(1-c*c,0)),sin(phi)*sqrt(max(1-c*c,0)),c));
}
```

Строка `c=sqrt((1-xi.y)/(1+(a2-1)*xi.y))` — это \(\cos\theta_h\) из §3.4. Сам интеграл LUT (`assets_packs/environment/shaders/render/portable/environmentBrdf.frag.glsl:L27-L35`):

```glsl
void main() {
float nv=clamp(UV.x,.0001,.9999),rough=clamp(UV.y,.001,1);
vec3 n=vec3(0,0,1),v=vec3(sqrt(max(1-nv*nv,0)),0,nv);vec2 result=vec2(0);
uint count=uint(clamp(data_UBO.Samples,32,1024));
for(uint i=0;i<count;++i) {
vec3 h=importanceGGX(hammersley(i,count),n,rough),l=normalize(2*dot(v,h)*h-v);
float nl=max(l.z,0),nh=max(h.z,1e-5),vh=max(dot(v,h),0);
if(nl>0) {float g=visibility(nv,nl,rough)*vh/max(nh*nv,1e-6),f=pow(1-vh,5);result+=vec2((1-f)*g,f*g);}
} Color=vec4(result/float(count),0,1);
```

`g` здесь ровно \(g=G\,(\mathbf v\cdot\mathbf h)/((\mathbf n\cdot\mathbf v)(\mathbf n\cdot\mathbf h))\) из §3.5, `result` накапливает \((A,B)\). `visibility` использует \(k=\rho^2/2\) (`assets_packs/environment/shaders/render/portable/environmentBrdf.frag.glsl:L23-L26`).

Префильтр (`assets_packs/environment/shaders/render/portable/environmentPrefilter.frag.glsl:L43-L51`):

```glsl
for(uint i=0;i<count;++i) {
vec3 h=importanceGGX(hammersley(i,count),n,rough),l=normalize(2*dot(v,h)*h-v);
float nl=max(dot(n,l),0);if(nl<=0) continue;
float nh=max(dot(n,h),0),vh=max(dot(v,h),1e-5),a2=pow(rough,4),denom=nh*nh*(a2-1)+1;
float distribution=a2/max(PI*denom*denom,1e-8),pdf=max(distribution*nh/(4*vh),1e-6);
float sampleSolidAngle=1/(float(count)*pdf);
float lod=clamp(.5*log2(sampleSolidAngle/texelSolidAngle),0,float(textureQueryLevels(Environment)-1));
sum+=textureLod(Environment,l,lod).rgb*nl;weights+=nl;
} Color=vec4(sum/max(weights,1e-6),1);
```

Здесь `v=n` (допущение N=V=R, `:L38`), `pdf` совпадает с \(p_l\), а `texelSolidAngle = 4π/(6·res²)` задан строкой выше (`:L42`). Ранний выход при \(\rho<0.001\) — копия mip 0 среды (`:L40`).

Свёртка irradiance (`assets_packs/environment/shaders/render/portable/environmentIrradiance.frag.glsl:L40-L44`):

```glsl
for(uint i=0;i<count;++i) {vec2 xi=hammersley(i,count);float r=sqrt(xi.x),a=2*PI*xi.y;
vec3 direction=basis*vec3(r*cos(a),r*sin(a),sqrt(max(1-xi.x,0)));
sum+=textureLod(Environment,direction,0).rgb;}
// Store irradiance/pi: cosine-weighted mean, multiplied by albedo in lighting.
Color=vec4(sum/float(count),1);
```

Использование на кадре (`assets_packs/environment/shaders/render/portable/environmentLighting.frag.glsl:L84-L90`):

```glsl
void ibl(vec3 n,vec3 v,vec4 albedo,float rough,float ao,out vec3 diffuse,out vec3 specular,out vec3 weight) {
float nv=clamp(dot(n,v),.0001,1.0);vec3 f0=mix(vec3(.04),albedo.rgb,albedo.a);
vec3 f=f0+(max(vec3(1-rough),f0)-f0)*pow(1-nv,5);
vec2 brdf=texture(BrdfLut,vec2(nv,rough)).rg;weight=f0*brdf.x+brdf.y;
diffuse=texture(Irradiance,n).rgb*albedo.rgb*(1-f)*(1-albedo.a)*ao;
specular=textureLod(Prefilter,reflect(-v,n),rough*float(textureQueryLevels(Prefilter)-1)).rgb*weight*ao;
}
```

`weight` отдельно выводится в цель `SpecularWeight` (`assets_packs/environment/shaders/render/portable/environmentLighting.frag.glsl:L22-L24`): он нужен `Compose`, чтобы заменять IBL-вклад на экранные отражения (урок C3.4, §3.7).

### 5.3 Политика перепекания

Среда зависит от солнца, облаков и атмосферы, поэтому её приходится обновлять. `AtmosphereCache::update` возвращает флаг `Environment`, когда истёк таймер `IblUpdateSeconds` (по умолчанию 2 с) *и* изменилось одно из: газовые параметры, направление солнца сильнее порога `IblSunThreshold = 0.025`, радиус солнца, облака, туман, `AerialPerspective` или высота камеры. Разрыв времени и принудительные причины обходят таймер (`src/engine/environmentModule/atmosphereCache.cpp:L40-L45`). Порог — это квадрат длины разности векторов направления (`:L14-L17`), то есть угол около 0.025 рад (1.4 градуса); интервал и порог — поля `Settings` (`src/engine/environmentModule/environment.h:L51-L52`).

Рендерер реагирует так (`src/engine/renderModule/environmentRenderer.cpp:L98-L102`): `invalidateResources({"Environment", "SkyEnvironment"}, ...)`. Это не вызов запекания напрямую, а пометка: функция помечает `mExecuted = false` у стадий, которые *пишут* в грязные ресурсы или *читают* их, и распространяет грязное состояние дальше (`src/engine/renderModule/gameRenderer.cpp:L2728-L2736`). `Irradiance` и `Prefilter` читают `Environment` (поле `Uniforms`), поэтому перепекаются вслед за ним. `BrdfBake` ни от чего не зависит и остаётся запечённым. Комментарий на `src/engine/renderModule/environmentRenderer.cpp:L84-L85` фиксирует, что все шесть граней и свёртки исполняются вместе до потребителей кадра.

!!! info "Вывод"
    Пример: при `DayDuration = 1200` с (`src/engine/environmentModule/environment.h:L17`) солнце смещается на \(360^\circ/1200=0.3^\circ\) в секунду. Порог \(1.4^\circ\) достигается примерно за 4.8 с, больше таймера 2 с, поэтому в такой сцене перепекание идёт примерно раз в 5 с, около 250 раз за игровые сутки, по 108 квад-проходов каждый. Оценка по формулам; без учёта других триггеров (облака, туман).

### 5.4 Отличия от учебной версии

1. **Mip среды не получаются даункейлом.** Каждый mip `Environment` — отдельный захват неба в направлениях текселя (`assets_packs/environment/shaders/render/portable/environmentCapture.frag.glsl:L44-L49`, фреймбуфер `Mip`/`Layer`), а не усреднение четырёх текселей верхнего уровня. Для гладкого неба разница мала. Для яркого малого диска солнца она существенна (см. «Подозрение» ниже).
2. **Irradiance читает только mip 0** со 128 выборками. В учебниках это тоже частая схема для куба \(32^2\). Но она не использует filtered importance sampling, как префильтр.
3. **Hammersley детерминирован** и одинаков для всех пикселей: шум не нужен, потому что результат пишется в текстуру и фильтруется билинейно; структурные ошибки возможны, как и в SSAO (урок C3.4, §5.1).
4. **Нет компенсации многократного рассеяния.** `weight = F0*A + B` теряет энергию на шероховатых металлах: однократная BRDF не возвращает отражённый в микрорельефе свет.
5. **Локальное окружение.** В базовом `lightingBody.glsl` источники типов 3 и 4 ограничивают ambient-вклад коробкой или сферой. Добавка зависит от альбедо, интенсивности и окклюзии (`assets/engine/shaders/render/portable/lightingBody.glsl:L97-L105`). Эта ветка не выбирает направление выборки из кубической карты и не даёт параллакса отражения.
6. **LUT хранится в `RGBA_FLOAT`** (16 байт на тексель, `src/engine/renderModule/backends/vk/driverVk.cpp:L133`), хотя используются два канала.
7. **Энергосбережение приблизительное.** Диффузная часть умножается на \((1-F)\), где \(F\) — Шлик с учётом roughness (`ibl()`, строка `vec3 f=...`), а зеркальная — на \(F_0A+B\). Это две разные оценки «доли отражения», в сумме они не гарантируют \(\le1\) (вывод).

!!! bug "Подозрение"
    Диск солнца радиуса 0.00465 рад (`src/engine/environmentModule/environment.h:L21`) занимает \(\Omega_{sun}=\pi r^2\approx6.8\cdot10^{-5}\) ср, то есть около двух текселей mip 0 (\(\Omega_p\approx3.2\cdot10^{-5}\) ср в среднем). При чтении `Irradiance` с 128 косинусными выборками вероятность хотя бы одного попадания в диск на тексель около \(128\cos\theta_s\,\Omega_{sun}/\pi\approx0.3\%\cdot\cos\theta_s\), а попавшая выборка вносит \(L_{sun}/128\), то есть примерно в 360 раз больше среднего вклада диска. Диск в нижних mip (`Environment` mip \(\ge1\)) захватывается точечно и может пропасть. Следствия по формулам: вклад солнца в irradiance и в префильтр шероховатых лепестков нестабилен при смещении солнца. Солнце при этом освещается отдельно аналитическим направленным источником (`lighting.frag.glsl`), так что часть этого эффекта может быть задумана. Экранной проверки не было; упражнение 3 предлагает проверить на CPU.

## 6. Стоимость

**Запекание (за одно перепекание, по коду):**

| Этап | Пикселей | Выборок/пиксель | Чтений куба |
|---|---|---|---|
| Environment, 9 mip × 6 граней | \(6\sum_{m=0}^{8}(256/2^m)^2\approx524\,000\) | вычисление неба (LUT) | — |
| Irradiance, куб 32 | \(6\cdot32^2=6\,144\) | 128 | \(\approx0.79\) млн |
| Prefilter mip 1..7 | \(6\cdot5461\approx32\,800\) | 128 | \(\approx4.2\) млн |
| Prefilter mip 0 (копия) | \(98\,304\) | 1 | 0.1 млн |
| BRDF LUT (один раз) | \(256^2=65\,536\) | 256 | — (\(\approx16.8\) млн вычислений GGX) |

Стоимость перепекания \(O(F\cdot P\cdot N)\) для граней \(F=6\), пикселей \(P\) и выборок \(N\): доминирует `Prefilter` по чтениям куба и `Environment` по вычислению неба. Поэтому разработчики и вынесли перепекание на медленный таймер (§5.3).

**Память** (все `RGBA_FLOAT`, 16 байт на тексель): `Environment` \(524\,286\) текселей \(\approx8.4\) МБ (с mip), `Prefilter` \(131\,070\approx2.1\) МБ, `Irradiance` \(6\,144\approx0.1\) МБ, `Brdf` \(65\,536\approx1.05\) МБ. Итого около 11.7 МБ на всё IBL. Сравните с одним `RGBA_FLOAT` буфером кадра 1080p: \(\approx33\) МБ.

**Кадр:** на пиксель 2 чтения куба (irradiance и prefilter с трилинейной фильтрацией mip, фактически 2 mip по 4 текселя), 1 чтение LUT, плюс дополнительное чтение `Irradiance(-n)` для просвета тонких поверхностей (`assets_packs/environment/shaders/render/portable/environmentLighting.frag.glsl:L99`). Стоимость не зависит от числа источников света, в отличие от цикла прямого света.

## 7. Альтернативы и современная практика

!!! abstract "Теория"
    - **Split-sum.** B. Karis, «Real Shading in Unreal Engine 4», SIGGRAPH 2013 (Physically Based Shading course notes). Это источник §3.3–§3.7: разделение суммы, LUT \((A,B)\), приём \(\mathbf n=\mathbf v=\mathbf r\), выбор \(k=\alpha/2\) для IBL.
    - **Filtered importance sampling.** J. Křivánek, M. Colbert, «Real-time Shading with Filtered Importance Sampling», Computer Graphics Forum (EGSR) 27(4), 2008; M. Colbert, J. Křivánek, «GPU-Based Importance Sampling», GPU Gems 3, глава 20, 2007. Выбор mip по отношению телесных углов — отсюда.
    - **Диффузная часть через SH.** R. Ramamoorthi, P. Hanrahan, «An Efficient Representation for Irradiance Environment Maps», SIGGRAPH 2001: девять коэффициентов сферических гармоник (SH L2) передают irradiance с ошибкой порядка процента для гладких сред. Альтернатива кубу 32: 27 float и никаких текстур, годится для probe-сеток.
    - **Roughness-Fresnel.** S. Lagarde, «Adopting a physically based shading model», 2011 (блог): множитель \(\max(1-\rho,F_0)\) вместо 1 в Шлике для диффузного \(1-F\).
    - **Frostbite.** S. Lagarde, C. de Rousiers, «Moving Frostbite to Physically Based Rendering», SIGGRAPH 2014 (course notes): та же схема «prefiltered + DFG LUT», поправка доминирующего направления для лепестка, сравнение с эталоном.
    - **Многократное рассеяние.** C. Fdez-Agüera, «A Multiple-Scattering Microfacet Model for Real-Time Image-based Lighting», Journal of Computer Graphics Techniques 8(1), 2019: коррекция \(F_0A+B\), возвращающая потерянную энергию на шероховатых металлах.
    - **Локальные зонды.** S. Lagarde, A. Zanuttini, «Local Image-based Lighting With Parallax-corrected Cubemap», SIGGRAPH 2012 (Talks): конечные коробки/сферы вокруг зонда и пересчёт направления.
    - **Filament.** Документ «Physically Based Rendering in Filament» (Google, Romain Guy, Mathias Agopian): рабочий конспект «SH для диффузного + prefiltered + DFG LUT + энергокоррекция».

Как выбирать. Для проекта, где освещение определяется одним динамическим небом (как здесь), одна глобальная среда с перепеканием по таймеру разумна: стоимость контролируется и не зависит от размера сцены. Для статических интерьеров индустрия кладёт сетки зондов (запекание офлайн) и поверх них screen-space/RT-уточнение, как в уроках C3.4 и C4.

## 8. Упражнения

1. **Предел гладкой поверхности (на бумаге).** Покажите, что при \(\rho\to0\) \(A=1-(1-\mathbf n\cdot\mathbf v)^5\), \(B=(1-\mathbf n\cdot\mathbf v)^5\) и \(F_0A+B=F_0+(1-F_0)(1-\mathbf n\cdot\mathbf v)^5\). Затем найдите предел при \(\mathbf n\cdot\mathbf v\to0\) для \(\rho=1\) и объясните, почему \(A\to0\), а \(B\) не обязан стремиться к 1 (подсказка: \(G\to0\) на скольжении).
2. **Таблица lod.** Для \(w=256\), \(N=128\) воспроизведите таблицу §3.7. Затем посчитайте lod на краю лепестка, при \(\theta_h=2\alpha\) (\(\mathbf n\cdot\mathbf h=\cos 2\alpha\)), для \(\rho=3/7\). Какой уровень берётся и хватает ли 9 mip для \(\rho=1\)?
3. **Диск солнца (эксперимент).** Во временной CPU-программе в `testModule/` (не в движке) сгенерируйте синтетическое небо «равномерный фон + диск радиуса 0.00465 рад», свёртку `Irradiance` для нормали вверх по формулам §3.8 с \(N=128\) и точками Хаммерсли, при \(N=128\), 1024 и 16384. Сравните с аналитическим \(E/\pi=\bar L_{bg}+L_{sun}\,\Omega_{sun}\cos\theta_s/\pi\). Двигайте солнце на 0.1° шагами и постройте график `Irradiance` по положению. Подтверждается ли «подозрение» §5.4?
4. **Частота перепекания.** Из `IblUpdateSeconds`, `IblSunThreshold` и `DayDuration` (`src/engine/environmentModule/environment.h:L17`, `:L51-L52`) выведите формулу интервала между перепеканиями как \(\max(T_{IBL},\ \theta_{thr}/\omega_{sun})\). Для каких значений `DayDuration` он определяется таймером, а для каких порогом? Сколько квад-проходов в секунду это даёт на самой быстрой смене дня?

## См. также

- Движок: [Окружение](../../engine/rendering/environment.md), [Освещение и тени](../../engine/rendering/lighting-shadows-post.md), [Pipeline JSON](../../engine/rendering/pipeline-json.md), [Render graph](../../engine/rendering/render-graph.md).
- Вики: `docs/wiki/entities/environment-runtime.md`, `docs/wiki/entities/deferred-lighting.md`.
- Уроки: [C3.1 PBR](pbr.md), [C3.2 Deferred](deferred.md), [C3.4 SSAO, SSR, SSGI](ssao-ssr-ssgi.md), [C3.6 TAA](taa.md), [Атмосфера](atmosphere.md), [Объёмные облака](volumetric-clouds.md), [C0.1 Векторы и матрицы](../c0-math/vectors-matrices.md).
