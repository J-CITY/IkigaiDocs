---
title: "C3.1 PBR: Cook-Torrance, GGX, Smith, Schlick"
description: "От радиометрии и уравнения рендеринга до микрограневой BRDF: вывод D (GGX), G (Smith, Schlick-GGX), F (Schlick), энергосбережение, металлический workflow, layered PBR и сверка с lighting.frag.glsl"
verified_at: ebeca4c9
---

# C3.1 PBR: Cook-Torrance, GGX, Smith, Schlick

Урок открывает модуль C3 (шейдинг). Здесь выводится формула, которую `lighting.frag.glsl` вычисляет для каждого пикселя и каждого источника. Следующие уроки: [C3.2 Deferred shading и G-buffer](deferred.md) (откуда шейдер берёт нормаль, albedo и roughness) и [C3.3 Shadow mapping](shadow-mapping.md) (множитель `shadow` в конце формулы). Справочное описание шейдеров: [Освещение и тени](../../engine/rendering/lighting-shadows-post.md), материалы: [Материалы и шейдеры](../../engine/rendering/materials.md).

Предпосылки: C0.1 (скалярное и векторное произведения, нормализация), основы телесного угла.

## 1. Задача

Нужно по геометрии точки (нормаль \(\mathbf n\)), направлению на камеру \(\mathbf v\), направлению на источник \(\mathbf l\) и параметрам материала получить **яркость, с которой точка видна из камеры**. Требования к модели:

- правдоподобие для всей палитры материалов (бетон, пластик, медь, лист) при одном и том же шейдере и четырёх числах на материал (albedo, metallic, roughness, AO);
- **энергосбережение**: поверхность не отражает больше света, чем получила, иначе яркость зависит от угла и параметров непредсказуемо;
- стоимость порядка десятков ALU-операций на (пиксель, источник): в движке это тело цикла по всем источникам (`assets/engine/shaders/render/portable/lightingBody.glsl:L95-L141`).

«Физически основанный» (PBR) подход отвечает так: описать поверхность статистикой микрограней (D, G), оптикой границы раздела (F) и разделить свет на отражённый и рассеянный. Модель Phong/Blinn-Phong давала один параметр «блеск» без связи с энергией и без Френеля на скользящих углах.

## 2. Базовые понятия

| Величина | Обозначение, единицы | Смысл |
|---|---|---|
| Поток (radiant flux) | \(\Phi\), Вт | энергия в секунду |
| Сила излучения (intensity) | \(I = d\Phi/d\omega\), Вт/ср | поток точечного источника на единицу телесного угла |
| Облучённость (irradiance) | \(E = d\Phi/dA\), Вт/м² | поток, падающий на единицу площади |
| Яркость (radiance) | \(L = d^2\Phi/(d\omega\, dA\cos\theta)\), Вт/(м²·ср) | то, что измеряет пиксель камеры и что не меняется вдоль луча в вакууме |
| BRDF | \(f_r(\mathbf l,\mathbf v)\), 1/ср | отношение отражённой яркости к облучённости |

- **Телесный угол** \(\omega\) измеряется в стерадианах; полная полусфера - \(2\pi\) ср. Элемент в сферических координатах: \(d\omega = \sin\theta\,d\theta\,d\phi\).
- **\(\cos\theta\) в определении \(L\)** - проекция площади на направление луча. Он же появляется в законе Ламберта: наклонная площадка принимает меньше потока.
- **Микрограни.** Поверхность не гладкая на масштабе пикселя: она состоит из множества крошечных зеркальных граней с нормалями \(\mathbf m\). Макронормаль \(\mathbf n\) - среднее. Шероховатость задаёт разброс \(\mathbf m\) вокруг \(\mathbf n\).
- **Half vector** \(\mathbf h = \dfrac{\mathbf l + \mathbf v}{\lVert \mathbf l + \mathbf v\rVert}\): грань отправит свет из \(\mathbf l\) в \(\mathbf v\) только если её нормаль \(\mathbf m = \mathbf h\).
- **Fresnel** - доля энергии, отражённая границей раздела (а не прошедшая внутрь). Для диэлектриков (пластик, камень) прошедшая часть рассеивается и выходит как диффузный цвет; для металлов она поглощается.
- **Metallic workflow**: два числа вместо набора «diffuse color + specular color». Параметр \(m\in[0,1]\) (в данных почти всегда 0 или 1) выбирает: albedo \(c\) - это цвет диффузного отражения (диэлектрик) или цвет зеркального отражения \(F_0\) (металл).

## 3. Математика

### 3.1 BRDF и уравнение рендеринга

Определение BRDF: пусть на площадку из малого телесного угла \(d\omega_i\) вокруг \(\mathbf l\) падает яркость \(L_i\). Облучённость \(dE = L_i\,\cos\theta_i\, d\omega_i\), где \(\cos\theta_i = \mathbf n\cdot\mathbf l\). Отражённая яркость в направлении \(\mathbf v\) пропорциональна \(dE\):

\[
f_r(\mathbf l,\mathbf v) = \frac{dL_o(\mathbf v)}{dE(\mathbf l)} = \frac{dL_o(\mathbf v)}{L_i(\mathbf l)\,(\mathbf n\cdot\mathbf l)\,d\omega_i}.
\]

Суммируя по всей верхней полусфере \(\Omega\), получаем **уравнение рендеринга** (Kajiya, 1986) без излучения поверхности:

\[
L_o(\mathbf v) = \int_{\Omega} f_r(\mathbf l,\mathbf v)\,L_i(\mathbf l)\,(\mathbf n\cdot\mathbf l)\,d\omega_i .
\]

Для **точечного или направленного источника** интеграл схлопывается в одно слагаемое: \(L_i\,d\omega_i\to E_\perp\), облучённость площадки, перпендикулярной лучу. Тогда \(L_o = f_r\,E_\perp\,\max(\mathbf n\cdot\mathbf l,0)\). Для точечного источника силы \(I\) на расстоянии \(d\): \(E_\perp = I/d^2\) (закон обратных квадратов). Именно эту форму вычисляет цикл по источникам, остальное - вопрос выбора \(f_r\).

!!! abstract "Теория"
    J. T. Kajiya, «The Rendering Equation», SIGGRAPH 1986. Радиометрическая база: M. Pharr, W. Jakob, G. Humphreys, «Physically Based Rendering: From Theory to Implementation», 4th ed., MIT Press, 2023, гл. 4 и 9; N. Hoffman, «Background: Physics and Math of Shading», SIGGRAPH 2013 course «Physically Based Shading in Theory and Practice».

### 3.2 Диффузия по Ламберту и энергосбережение

Идеально диффузная поверхность отражает одинаково во все стороны: \(f_r = \text{const}\). Альбедо \(\rho\) - доля отражённой энергии при освещении со стороны нормали. Облучённость от всей полусферы равномерной яркости \(L_i\) даёт \(\int_\Omega \cos\theta\,d\omega = \int_0^{2\pi}\!\!\int_0^{\pi/2}\cos\theta\sin\theta\,d\theta\,d\phi = \pi\). Условие «отражено ровно \(\rho\) от упавшего»: \(f_r\cdot\pi = \rho\), откуда

\[
f_{Lambert} = \frac{\rho}{\pi}.
\]

Деление на \(\pi\) - не прихоть, а нормировка: без него поверхность с \(\rho=1\) отражала бы в \(\pi\) раз больше энергии, чем получила.

Общее условие **энергосбережения** для любого \(f_r\): для любого \(\mathbf l\)

\[
\int_{\Omega} f_r(\mathbf l,\mathbf v)\,(\mathbf n\cdot\mathbf v)\,d\omega_o \le 1 .
\]

Левая часть - **направленное альбедо**. Модель, у которой оно превышает 1 для каких-то \(\mathbf l\), «светится» сама. Проверка энергосбережения («white furnace test») - стандартный тест любой BRDF: поверхность с \(F_0=1\) в окружении постоянной яркости 1 должна выглядеть яркостью не более 1.

### 3.3 Микрограневая BRDF: вывод множителя \(DGF/(4\,nl\,nv)\)

Пусть \(D(\mathbf m)\) - **распределение нормалей микрограней**: площадь микрограней с нормалью в \(d\omega_m\) на единицу макроплощади \(dA\) равна \(D(\mathbf m)\,d\omega_m\,dA\), а нормировка по проекционной площади требует \(\int_\Omega D(\mathbf m)\,(\mathbf n\cdot\mathbf m)\,d\omega_m = 1\). Пусть \(G\in[0,1]\) - доля граней, видимых одновременно из \(\mathbf l\) и \(\mathbf v\) (без самозатенения и самомаскировки). Каждая грань - зеркало с коэффициентом \(F\).

Свет приходит из \(d\omega_i\) и попадает на грани с нормалью \(\mathbf h\) из окрестности \(d\omega_h\). Падающий на них поток (площадь граней, спроецированная на направление \(\mathbf l\), равна \(D\,d\omega_h\,dA\,(\mathbf l\cdot\mathbf h)\)):

\[
d\Phi_i = L_i\,d\omega_i\,(\mathbf l\cdot\mathbf h)\,D(\mathbf h)\,d\omega_h\,dA\cdot G .
\]

Отражённый поток \(d\Phi_o = F\,d\Phi_i\) уходит в телесный угол \(d\omega_o\) вокруг \(\mathbf v\). Связь между \(d\omega_h\) и \(d\omega_o\) даёт якобиан зеркального отражения: когда нормаль грани поворачивается на угол \(\delta\), отражённый луч поворачивается на \(2\delta\), а в двух измерениях телесный угол масштабируется в \(4(\mathbf v\cdot\mathbf h)\) раз:

\[
d\omega_h = \frac{d\omega_o}{4\,(\mathbf v\cdot\mathbf h)} .
\]

Отражённая яркость - поток, делённый на \(d\omega_o\) и на **проекционную** макроплощадь \(dA\,(\mathbf n\cdot\mathbf v)\):

\[
dL_o = \frac{F\,L_i\,d\omega_i\,(\mathbf l\cdot\mathbf h)\,D\,G}{4\,(\mathbf v\cdot\mathbf h)\,(\mathbf n\cdot\mathbf v)} = \frac{F\,D\,G}{4\,(\mathbf n\cdot\mathbf v)}\,L_i\,d\omega_i,
\]

так как \(\mathbf l\cdot\mathbf h = \mathbf v\cdot\mathbf h\) по определению half vector. Разделив на \(L_i\,(\mathbf n\cdot\mathbf l)\,d\omega_i\) по определению из 3.1:

\[
\boxed{\,f_{spec}(\mathbf l,\mathbf v) = \frac{D(\mathbf h)\,G(\mathbf l,\mathbf v)\,F(\mathbf v\cdot\mathbf h)}{4\,(\mathbf n\cdot\mathbf l)\,(\mathbf n\cdot\mathbf v)}\,}
\]

Четвёрка в знаменателе - якобиан, а два косинуса - проекции площади для входа и выхода. Это и есть выражение в шейдере: `distribution*geometry*fresnel/max(4*nv*nl,1e-5)` (`assets/engine/shaders/render/portable/lightingBody.glsl:L131`).

!!! abstract "Теория"
    Микрограневая модель: K. Torrance, E. Sparrow, «Theory for Off-Specular Reflection From Roughened Surfaces», JOSA 57(9), 1967; R. Cook, K. Torrance, «A Reflectance Model for Computer Graphics», ACM TOG 1(1), 1982; полный вывод с якобианом - B. Walter, S. Marschner, H. Li, K. Torrance, «Microfacet Models for Refraction through Rough Surfaces», EGSR 2007.

### 3.4 Распределение нормалей D: вывод GGX (Trowbridge-Reitz)

Пусть наклоны граней \((p,q) = (-m_x/m_z,\,-m_y/m_z)\) в касательной плоскости распределены по закону, похожему на нормальный, но с тяжёлыми хвостами:

\[
P_{22}(p,q) = \frac{1}{\pi\alpha^2}\Big(1 + \frac{p^2+q^2}{\alpha^2}\Big)^{-2},
\]

где \(\alpha>0\) - параметр ширины. Переход от плотности по наклонам к плотности по нормалям: \(dp\,dq = d\omega_m/\cos^3\theta_m\), а определение \(D\) включает проекционный косинус, поэтому \(D(\mathbf m)\cos\theta_m\,d\omega_m = P_{22}\,dp\,dq\), то есть \(D = P_{22}/\cos^4\theta_m\). Здесь \(\theta_m\) - угол между \(\mathbf m\) и \(\mathbf n\), \(p^2+q^2=\tan^2\theta_m\):

\[
D(\mathbf m) = \frac{1}{\pi\alpha^2\cos^4\theta_m}\,\frac{\alpha^4}{(\alpha^2+\tan^2\theta_m)^2} = \frac{\alpha^2}{\pi\,(\alpha^2\cos^2\theta_m+\sin^2\theta_m)^2}
= \boxed{\frac{\alpha^2}{\pi\big((\mathbf n\cdot\mathbf m)^2(\alpha^2-1)+1\big)^2}}.
\]

**Проверка нормировки.** Подстановка \(u=\cos^2\theta\), \(du=-2\cos\theta\sin\theta\,d\theta\):

\[
\int_\Omega D\cos\theta\,d\omega = \alpha^2\int_0^1\frac{du}{(1+(\alpha^2-1)u)^2}
= \frac{\alpha^2}{\alpha^2-1}\Big(1-\frac1{\alpha^2}\Big) = 1 .
\]

При \(\alpha\ll\theta_m\ll1\) получаем \(D\approx\alpha^2/(\pi\,\theta_m^4)\): хвосты убывают степенным законом, а не по гауссу, у реальных поверхностей блик окружён «ореолом», и GGX это воспроизводит лучше, чем Beckmann или Phong. Параметр \(\alpha\) связан с пользовательской roughness \(r\) соглашением \(\alpha=r^2\) (Burley/Disney): так перцептивно равномерная шкала \(r\in[0,1]\) даёт близкое к линейному изменение видимой ширины блика.

!!! abstract "Теория"
    GGX введён в графику в Walter et al. (2007), см. выше; тот же закон в оптике - J. Trowbridge, K. Reitz, «Average irregularity representation of a rough surface for ray reflection», JOSA 65(5), 1975. Соглашение \(\alpha=r^2\): B. Burley, «Physically-Based Shading at Disney», SIGGRAPH 2012 course notes.

### 3.5 Маскирование-затенение G: Smith и Schlick-GGX

Модель Smith (1967) считает, что видимость из \(\mathbf l\) и из \(\mathbf v\) независимы:

\[
G(\mathbf l,\mathbf v) \approx G_1(\mathbf l)\,G_1(\mathbf v),\qquad G_1(\mathbf s)=\frac{1}{1+\Lambda(\mathbf s)} .
\]

Для GGX функция \(\Lambda\) имеет замкнутый вид \(\Lambda(\mathbf s) = \dfrac{-1+\sqrt{1+\alpha^2\tan^2\theta_s}}{2}\). Подставив \(\tan^2\theta=(1-c^2)/c^2\), \(c=\cos\theta_s = \mathbf n\cdot\mathbf s\), получаем **точный Smith-GGX**:

\[
G_1(c) = \frac{2c}{c+\sqrt{\alpha^2+(1-\alpha^2)c^2}} .
\]

Корень стоит дорого; Schlick предложил рациональную форму

\[
G_1^{Schlick}(c) = \frac{c}{c(1-k)+k}.
\]

**Как выбрать \(k\).** В нормальном направлении \(c=1\) обе формулы дают 1. В скользящем пределе \(c\to 0\): точная формула \(G_1\approx 2c/\alpha\), приближённая \(G_1\approx c/k\). Приравнивая наклоны, получаем

\[
k=\frac{\alpha}{2}.
\]

Для **IBL** (освещение окружением, где одна и та же формула используется для всех направлений) берётся \(\alpha=r^2\) и \(k_{IBL}=r^2/2\). Для **прямых источников** Disney замечает, что при \(r\to1\) аналитические блики получаются слишком «горячими» на скользящих углах, и предлагает перед расчётом \(G\) сдвинуть roughness: \(r' = (r+1)/2\). Тогда \(\alpha' = r'^2\), а \(k = \alpha'/2\):

\[
k_{direct} = \frac{1}{2}\Big(\frac{r+1}{2}\Big)^2 = \frac{(r+1)^2}{8}.
\]

Итог (Karis 2013): \(G = G_1^{Schlick}(\mathbf n\cdot\mathbf l)\,G_1^{Schlick}(\mathbf n\cdot\mathbf v)\) с \(k_{direct}=(r+1)^2/8\) для лампочек и \(k_{IBL}=r^2/2\) для окружения. Заметьте, что \(D\) при этом использует \(\alpha=r^2\) без сдвига: сдвиг касается только \(G\).

Некоррелированное произведение \(G_1 G_1\) завышает затенение: в реальности видимость из \(\mathbf l\) и \(\mathbf v\) положительно коррелирована (обе зависят от высоты точки на профиле). Более точная **height-correlated** форма \(G=1/(1+\Lambda_l+\Lambda_v)\) стоит почти столько же и даёт чуть более яркий и точный блик.

!!! abstract "Теория"
    B. Smith, «Geometrical shadowing of a random rough surface», IEEE Trans. Antennas Propag. 15(5), 1967; C. Schlick, «An Inexpensive BRDF Model for Physically-based Rendering», Computer Graphics Forum 13(3), Eurographics 1994; E. Heitz, «Understanding the Masking-Shadowing Function in Microfacet-Based BRDFs», JCGT 3(2), 2014 (в т. ч. height-correlated форма); B. Karis, «Real Shading in Unreal Engine 4», SIGGRAPH 2013 course notes (выбор \(k\)).

### 3.6 Френель F: Schlick и \(F_0\)

Уравнения Френеля для границы раздела с показателями преломления \(n_1,n_2\) при нормальном падении дают долю отражённой энергии

\[
F_0 = \Big(\frac{n_1-n_2}{n_1+n_2}\Big)^2 .
\]

Для воздуха-диэлектрика с \(n_2\approx1.5\): \(F_0 = (0.5/2.5)^2 = 0.04\). Отсюда универсальное «4% для всех диэлектриков». С ростом угла падения \(F\) стремится к 1 (поверхность воды на горизонте - зеркало). Schlick аппроксимировал полную формулу:

\[
F(\mathbf v\cdot\mathbf h) = F_0 + (1-F_0)\,(1-\mathbf v\cdot\mathbf h)^5 .
\]

Для металлов \(F_0\) - измеренный цветной коэффициент отражения (золото \(\approx(1.0,0.77,0.34)\), то есть **цвет блика определяется металлом**), а диффузной составляющей нет: прошедший внутрь свет поглощается. Metallic workflow сводит оба случая к интерполяции:

\[
F_0 = \operatorname{mix}(0.04,\ c,\ m),\qquad \text{diffuse color} = c\,(1-m).
\]

Аргумент Френеля - \(\mathbf v\cdot\mathbf h\), а не \(\mathbf n\cdot\mathbf v\): каждая микрогрань видит свет под своим углом.

### 3.7 Диффузия и зеркало вместе

Полная BRDF диэлектрика: \(f_r = f_{diff} + f_{spec}\). Свет, отражённый зеркально (доля \(F\)), нельзя рассеять второй раз, поэтому диффузный член умножают на \((1-F)\):

\[
f_r = (1-F)\,(1-m)\,\frac{c}{\pi} \;+\; \frac{D\,G\,F}{4\,(\mathbf n\cdot\mathbf l)(\mathbf n\cdot\mathbf v)} .
\]

Это грубое, но дешёвое приближение: точный закон - интеграл по всем граням и порядкам рассеяния. Его ограничения: во-первых, \(F\) берётся при угле \(\mathbf v\cdot\mathbf h\), а не как усреднённый по полусфере; во-вторых, **однократное рассеяние** микрограней теряет энергию на шероховатых металлах: свет, отражённый одной гранью в другую, в модель не возвращается. Потеря растёт с roughness и заметна на \(r\gtrsim0.5\) у металлов (темнеют края). Компенсация (Kulla-Conty) добавляет к зеркальному члену слагаемое по таблице направленного альбедо.

!!! abstract "Теория"
    Энергосбережение и multiple scattering: C. Kulla, A. Conty, «Revisiting Physically Based Shading at Imageworks», SIGGRAPH 2017 course «Physically Based Shading in Theory and Practice»; Lagarde, de Rousiers, «Moving Frostbite to Physically Based Rendering», SIGGRAPH 2014 course notes.

### 3.8 Layered PBR: смешивание слоёв по высоте

Простейшее смешивание двух материалов - линейная интерполяция по маске \(w\in[0,1]\). Результат выглядит как «плавный градиент»: песок с камнем размыт в кашу. Реальный материал смешивается иначе: песок скапливается во впадинах, камень торчит. Решение - **height blending**: сместить порог по разности высот слоёв.

Обозначения: \(w\) - исходный вес слоя (маска \(\times\) коэффициент слоя), \(h_B\) - высота базы, \(h_L\) - высота слоя, \(\kappa\) - сила влияния высоты, \(\tau\) - ширина перехода. Движок считает

\[
s = w + 4\,w\,(1-w)\,\kappa\,(h_L-h_B),\qquad
w' = \operatorname{smoothstep}\Big(\tfrac12-\tfrac\tau2,\ \tfrac12+\tfrac\tau2,\ s\Big).
\]

Почему именно так:

- **Множитель \(4w(1-w)\)** равен 0 при \(w=0\) и \(w=1\), а в середине \(w=\tfrac12\) равен 1. Он гасит смещение у краёв: там, где маска «нет слоя» (\(w=0\)), слой не должен просачиваться только потому, что он выше базы. Без этого множителя слой просачивался бы там, где маска равна нулю, как только \(\kappa\,(h_L-h_B)\) превысит нижний порог smoothstep.
- **Сдвиг порога.** При \(w=\tfrac12\) получаем \(s=\tfrac12+\kappa\,(h_L-h_B)\). Если слой выше базы, он «выигрывает» уже при \(w<\tfrac12\); если ниже - проигрывает.
- **smoothstep** с шириной \(\tau\) превращает мягкий градиент в резкую, но антиалиасную границу: чем меньше \(\tau\), тем жёстче переход.

Далее \(w'\) используется как коэффициент линейной интерполяции всех свойств слоя: \(X\leftarrow\operatorname{mix}(X,\,X_L,\,w')\) для albedo (в линейном пространстве), metallic, roughness, AO, нормали и высоты. Слои применяются последовательно, поэтому результат зависит от порядка (вложенные \(\operatorname{mix}\)).

## 4. Алгоритм по шагам

Для одного пикселя и одного источника (псевдокод, совпадающий по структуре со вложенным циклом шейдера):

```text
n   = normalize(GBuffer.normal)             // 1. данные поверхности
c   = GBuffer.albedo.rgb  (линейный)         //    c - albedo, m - metallic, r - roughness
m   = GBuffer.albedo.a;   r = GBuffer.rough.r
v   = normalize(cameraPos - P)               // 2. геометрия
l   = направление на источник; E = color * intensity * attenuation
h   = normalize(l + v)
nl,nv,nh,hv = clamp(dot(n,l)), clamp(dot(n,v)), clamp(dot(n,h)), clamp(dot(h,v))
a   = r*r                                    // 3. члены микрограневой модели
D   = a^2 / (pi * (nh^2 (a^2-1) + 1)^2)
k   = (r+1)^2 / 8                            //    прямой свет
G   = nv/(nv(1-k)+k) * nl/(nl(1-k)+k)
F0  = mix(0.04, c, m);  F = F0 + (1-F0)(1-hv)^5
spec = D*G*F / (4*nv*nl)
diff = (1-F) * c * (1-m) / pi                // 4. сборка
Lo  += (diff + spec) * nl * E * shadow
```

Числовые защиты в реализации: деления на \(4\,nv\,nl\) и на знаменатели \(G_1\) ограничиваются снизу (иначе \(\mathbf n\cdot\mathbf v\to0\) даёт бесконечность), roughness зажимается в \([0.04,1]\) (при \(\alpha\to0\) \(D\) превращается в дельта-функцию).

```mermaid
flowchart LR
    GB["G-buffer:<br/>n, c, m, r"] --> V["v, l, h<br/>nl, nv, nh, hv"]
    V --> D["D: GGX, alpha = r^2"]
    V --> G["G: Smith, Schlick-GGX<br/>k = (r+1)^2 / 8"]
    GB --> F0["F0 = mix(0.04, c, m)"]
    F0 --> F["F: Schlick(hv)"]
    V --> F
    D --> S["spec = D G F / (4 nl nv)"]
    G --> S
    F --> S
    F --> Df["diff = (1-F)(1-m) c / pi"]
    S --> Sum["(diff + spec) * nl * E * shadow"]
    Df --> Sum
```

## 5. Как это сделано в IkigaiEngine

### 5.1 Формулы в шейдере

Ядро - восемь строк внутри цикла по источникам: `assets/engine/shaders/render/portable/lightingBody.glsl:L124-L131`:

```glsl
vec3 h=normalize(l+v),f0=mix(vec3(0.04),a.rgb,a.a);
float nl=max(dot(n,l),0),nv=max(dot(n,v),0),nh=max(dot(n,h),0),hv=max(dot(h,v),0);
float alpha=rough*rough,alpha2=alpha*alpha,denom=nh*nh*(alpha2-1)+1;
float distribution=alpha2/max(3.14159265*denom*denom,1e-5);
float k=(rough+1)*(rough+1)/8;
float geometry=(nv/max(nv*(1-k)+k,1e-5))*(nl/max(nl*(1-k)+k,1e-5));
vec3 fresnel=f0+(1-f0)*pow(1-hv,5);
vec3 spec=distribution*geometry*fresnel/max(4*nv*nl,1e-5);
```

Сравнение с выводом: `alpha2` в коде - это \(\alpha^2=r^4\), `denom` - скобка \((\mathbf n\cdot\mathbf h)^2(\alpha^2-1)+1\); `k` - \(k_{direct}\); `geometry` - некоррелированное \(G_1 G_1\); `fresnel` - Schlick с \(F_0\) по metallic workflow. Итоговое слагаемое источника - `assets/engine/shaders/render/portable/lightingBody.glsl:L140`:

```glsl
result+=(((1-fresnel)*a.rgb*(1-a.a)/3.14159265+spec)*nl+transmitted)*environmentSurfaceLight(p,light.type,i,light.color*light.intensity)*attenuation*shadow;
```

Для точечных, направленных источников и прожекторов вклад равен \(\big[(1-F)(1-m)c/\pi+f_{spec}\big](n\cdot l)E\,\mathrm{att}\,S\). У тонких листьев добавляется просвет. Пусть \(b=\max(-n\cdot l,0)\), \(s=\max(-v\cdot l,0)^2\). Тогда `transmitted` равен \(c(1-m)T[0.45b(1-s)+b(2-b)s]/\pi\). `assets/engine/shaders/render/portable/lightingBody.glsl:L124-L140` `assets/engine/shaders/render/lib/thinSurface.glsl:L3-L10`

### 5.2 Откуда параметры

Для базового G-buffer `pbrLinearAlbedo` переводит цвет карты в линейное пространство степенью 2.2 и затем умножает на линейный коэффициент материала. Альфа умножается без декодирования. Значения roughness ограничиваются диапазоном 0.04–1. `assets/engine/shaders/render/lib/pbrAlbedo.glsl:L4-L11` `assets/engine/shaders/render/portable/gbufferShared.frag.glsl:L32-L42` `assets/engine/shaders/render/portable/gbufferShared.frag.glsl:L59-L60`

При попадании луча `surface.rchit` использует ту же функцию для albedo. Для вторичного попадания roughness и metallic читаются из скалярных параметров в таблице треугольников. `rtDirectBrdf` вычисляет GGX с тем же `rough^4` и `k=(rough+1)^2/8`. `assets_packs/raytracing/shaders/raytracing/surface.rchit:L23-L26` `assets_packs/shading_shared/shaders/raytracing/rtLighting.glsl:L45-L60`

!!! info "Вывод"
    Единицы света в движке - собственные: \(E_\perp = \text{color}\cdot\text{intensity}\cdot\text{att}\) трактуется как облучённость площадки, перпендикулярной лучу. Поэтому при \(\text{intensity}=1\) белая диффузная поверхность даёт \(L=\rho/\pi\cdot\cos\theta\approx0.32\cos\theta\): значения \(\sim\pi\) для солнца - нормальная практика, а не ошибка. Откалиброванных фотометрических единиц (люкс, кандела) в шейдере нет.

### 5.3 Layered PBR

Для материалов со слоями используется вариант `gbufferLayered`, где поверхность собирает `EvaluatePbrSurface` (`assets/engine/shaders/render/portable/gbufferLayeredBody.glsl:L36-L57`). Формула height-blend в `pbrHeightWeight` (`assets/engine/shaders/render/lib/pbrLayers.glsl:L24-L29`):

```glsl
float pbrHeightWeight(float weight, float baseHeight, float layerHeight, float influence, float width) {
    if (weight <= 0.0 || weight >= 1.0 || influence == 0.0) return weight;
    float shifted = weight + 4.0 * weight * (1.0 - weight) * influence * (layerHeight - baseHeight);
    float safeWidth = max(width, 0.0001);
    return smoothstep(0.5 - safeWidth * 0.5, 0.5 + safeWidth * 0.5, shifted);
}
```

Обычный слой смешивает линейные цвета и параметры ORM. Каналы R, G, B отвечают за AO, roughness, metallic. При флаге 128 покрытие меняет оттенок и шероховатость. При флаге 256 деталь меняет нормаль и шероховатость. Для маскированного атласа с предумноженной альфой RGB восстанавливается перед декодированием. `assets/engine/shaders/render/lib/pbrLayers.glsl:L91-L99` `assets/engine/shaders/render/lib/pbrLayers.glsl:L112-L149`

### 5.4 Чем отличается от учебника

- **Roughness в \(D\) и в \(G\) по-разному.** \(D\) использует \(\alpha=r^2\), а \(G\) - сдвинутый \(k=(r+1)^2/8\). Это именно рецепт Karis/Disney для лампочек, не ошибка. Но если захочется добавить area lights или перейти на height-correlated \(G\), придётся вернуться к единому соглашению.
- **Нет энергосохранения для шероховатых металлов** (3.7): компенсации multiple scattering нет; BRDF-LUT для IBL (`assets_packs/environment/shaders/render/portable/environmentBrdf.frag.glsl:L22-L36`) интегрирует тот же однократный микрограневый член, а читается в `ibl()` как \(F_0 A + B\) (`assets_packs/environment/shaders/render/portable/environmentLighting.frag.glsl:L85-L91`).
- **IBL использует \(k=r^2/2\)**, а прямые источники - \((r+1)^2/8\): в генераторе LUT стоит `float k=rough*rough*.5` (`assets_packs/environment/shaders/render/portable/environmentBrdf.frag.glsl:L24`). Это подтверждает разделение из 3.5 именно в таком виде.
- **Ambient не зависит от metallic.** `result=a.rgb*data_UBO.Ambient*(AO...)` (`assets/engine/shaders/render/portable/lightingBody.glsl:L79`) подкрашивает металл рассеянным ambient'ом, хотя у металла диффузного члена нет. Масштаб ambient мал (`0.03` в `lighting.mat`), поэтому эффект слабый.

!!! bug "Подозрение"
    Защита `max(3.14159265*denom*denom, 1e-5)` в `distribution` (`assets/engine/shaders/render/portable/lightingBody.glsl:L127`) срабатывает не только в вырожденных случаях. В пике блика \(\mathbf n\cdot\mathbf h=1\) имеем \(\text{denom}=\alpha^2=r^4\), поэтому защита активна, когда \(\pi r^8<10^{-5}\), то есть при \(r\lesssim0.2\), и в конусе около 2.4° вокруг пика. Там \(D\) заменяется плато высотой \(\alpha^2/10^{-5}\). Расчёт вне движка (численное интегрирование по полусфере с защитой и без неё): \(\int D\cos\theta_h\,d\omega_h\) вместо 1 равен примерно 0.99 при \(r=0.2\), 0.11 при \(r=0.1\) и 0.007 при \(r=0.05\); пиковое значение при \(r=0.1\) - 10 вместо 3183. Вывод о влиянии на картинку (тусклые блики прожекторов и солнца на гладких материалах) не проверялся на сцене. Тот же код продублирован в `assets/engine/shaders/render/portable/forwardTransparentBody.glsl:L111`. Вердикта нет: нужен эксперимент (упражнение 1).

## 6. Стоимость

- **Арифметика на пару (пиксель, источник):** три скалярных произведения для \(\mathbf h\), один `normalize` для \(\mathbf h\), один `pow(·,5)` (в компиляторе это `exp2(5 log2 x)`, то есть SFU-операция), три-четыре деления. Порядок: 60-90 ALU-операций на источник, плюс тень (9 выборок для spot, до 24 на каскад для PCSS, см. [C3.3](shadow-mapping.md)). Для 100 источников на 1080p это \(2\cdot10^6\cdot100\cdot75\approx1.6\cdot10^{10}\) операций за кадр на одном проходе; для сокращения числа итераций можно включить [кластерный отбор](clustered-lighting.md) (см. [C3.2](deferred.md)).
- **Память:** BRDF не читает текстур; параметры берутся из G-buffer (ценой полосы, см. C3.2).
- **Layered:** при простой UV-проекции слой может добавить до 5 выборок (albedo, normal, ORM, mask, height) на пиксель в проходе геометрии и один `smoothstep`; при трипланарной проекции число выборок растёт.
- **Измерения:** в документации движка отдельного замера стоимости `Lighting` или BRDF нет; предлагается эксперимент в упражнении 3.

## 7. Альтернативы и современная практика

- **Другие \(D\):** Beckmann (гауссов, короткие хвосты), GTR/Berry с параметром хвоста (Disney, clearcoat), анизотропный GGX (Burley 2012; Heitz 2014 для видимых нормалей).
- **Другая диффузия:** Disney diffuse с ретро-отражением на скользящих углах (Burley 2012), Oren-Nayar, диффузия Frostbite - дороже, дают более тёмные центры на шероховатых поверхностях.
- **Multiple scattering** (Kulla-Conty 2017) - добавка к зеркальному члену по таблице направленного альбедо; почти обязательна в современных движках.
- **Многослойные материалы:** clearcoat, sheen, subsurface, iridescence (Disney BRDF, glTF-расширения `KHR_materials_*`, OpenPBR). Данный движок реализует слои как *смесь поверхностей* (layered height-blend), а не как *оптические слои* друг над другом.
- **Линейные трансформированные косинусы (LTC)** для площадных источников: E. Heitz, J. Dupuy, S. Hill, D. Neubelt, «Real-Time Polygonal-Light Shading with Linearly Transformed Cosines», SIGGRAPH 2016.
- **Фотометрические единицы:** Lagarde, de Rousiers (2014) предлагают задавать источники в люменах/люксах и камеру через EV100; для учебного движка это следующий шаг после понимания радиометрии.

!!! abstract "Теория"
    B. Burley, «Physically-Based Shading at Disney», SIGGRAPH 2012 (см. выше) - диффузия, анизотропия, \(\alpha=r^2\); Heitz et al., «LTC», SIGGRAPH 2016; Pharr, Jakob, Humphreys, «PBRT», 4th ed., 2023, гл. 9 (микрограневая теория, многослойные материалы).

## 8. Упражнения

1. **Защита \(D\) (расчёт и эксперимент).** Для \(r\in\{0.05, 0.1, 0.2, 0.3\}\) на бумаге найдите значение \(\mathbf n\cdot\mathbf h\), при котором защита `1e-5` перестаёт срабатывать, и пиковое значение \(D\) с защитой и без. Затем в локальном скрипте или тесте под `testModule/` (не коммитьте) перенесите функцию `distribution` на CPU, численно проинтегрируйте \(\int D\cos\theta_h\,d\omega_h\) и сравните с таблицей из «Подозрения». Что изменится, если заменить защиту на `max(denom*denom, 1e-12)`? Не правьте шейдер движка.
2. **Вывод \(k\).** Постройте график (скрипт, не в движке) точного Smith-GGX \(G_1\) и приближения Schlick с \(k=\alpha/2\), \(k=(r+1)^2/8\), \(k=r^2/2\) для \(r\in\{0.2,0.5,1\}\) как функции \(c=\mathbf n\cdot\mathbf s\). При каком \(r\) и \(c\) ошибка наибольшая? Согласуется ли с утверждением, что \((r+1)^2/8\) «уменьшает hotness»?
3. **Height blend на бумаге.** Для \(\kappa=1\), \(\tau=0.1\), \(h_L-h_B=0.2\) вычислите \(w'\) при \(w\in\{0.2,0.4,0.5,0.6\}\). При каком \(w\) слой «побеждает» (\(w'=0.5\))? Сравните с `PbrHeightBlendWeight` из `src/engine/renderModule/materials/pbrMaterialDescriptor.cpp:L148-L157` (формула та же, что в шейдере).
4. **White furnace.** Монте-Карло на CPU: оцените направленное альбедо \(\int f_r(\mathbf l,\mathbf v)(\mathbf n\cdot\mathbf l)\,d\omega_l\) для \(F_0=1\), \(m=1\) (идеальный металл, без диффузии) при \(r\in\{0.2,0.5,1\}\), \(\mathbf n\cdot\mathbf v=0.7\). Ожидание: значения меньше 1 и падающие с ростом \(r\). Сколько энергии теряется, и как это связано с Kulla-Conty?

## См. также

- Engine: [Освещение и тени](../../engine/rendering/lighting-shadows-post.md), [Материалы и шейдеры](../../engine/rendering/materials.md), [Постобработка](../../engine/rendering/post-processing.md), [Окружение и IBL](../../engine/rendering/environment.md)
- Вики: `docs/wiki/entities/deferred-lighting.md`
- Уроки: [C3.2 Deferred shading и G-buffer](deferred.md), [C3.3 Shadow mapping](shadow-mapping.md), [C3.5 IBL и split-sum](ibl-split-sum.md), [C0.1 Векторы и матрицы](../c0-math/vectors-matrices.md)
