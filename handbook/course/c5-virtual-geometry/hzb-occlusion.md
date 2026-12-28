---
title: "C5.3 HZB и двухфазный occlusion culling"
description: "Пирамида глубины (HZB) с MAX-редукцией для NPOT-текстур, проекция сферы в экранный прямоугольник, выбор mip, консервативное сравнение и двухфазная схема с историей предыдущего кадра"
verified_at: c5ac025c
---

# C5.3 HZB и двухфазный occlusion culling

Два прошлых урока отсекали объекты по пирамиде видимости ([C5.1](frustum-bvh.md)) и переносили это на GPU ([C5.2](gpu-culling-indirect.md)). Пирамида видимости не знает, что одна стена закрывает целый город. Этот урок добавляет отсечение **закрытых** объектов по буферу глубины. Справочные страницы: [Культинг и GpuScene](../../engine/rendering/culling.md) (раздел про `hzbSphereOccluded` и фазы) и [Virtual geometry: GPU-отбор](../../engine/rendering/virtual-geometry-runtime.md).

Предпосылки: C0.2 ([проекции](../c0-math/projections.md)), C3.6 ([jitter в TAA](../c3-shading/taa.md)), уроки C5.1 и C5.2.

## 1. Задача

Объект внутри пирамиды видимости может оказаться полностью за другим объектом. Растеризатор его выкинет по z-тесту, но только после того, как вершинный шейдер отработает и треугольники пройдут сборку. Для миллионов кластеров это значимая цена. Хочется узнать «объект закрыт» **до** отрисовки.

Знание о закрывающей геометрии даёт буфер глубины. Две трудности.

1. Один объект покрывает на экране много пикселей, сравнивать его глубину с каждым пикселем дорого. Нужна иерархия: пирамида глубины (HZB, Hierarchical Z-buffer), где один тексель верхнего уровня заменяет блок пикселей.
2. Чтобы узнать глубину закрывающих объектов, их надо сначала нарисовать, а нарисовать их можно, только когда решено, что рисовать. Выход: взять глубину **прошлого кадра** и исправить ошибки второй фазой в этом же кадре.

В движке оба приёма сделаны для двух потребителей: `GpuScene` (обычные меши, фазы `PreviousHzb` и `CurrentHzb`) и виртуальная геометрия (экземпляры и кластеры). Общий тест лежит в `assets_packs/gpu_cull/shaders/gpuDriven/hzb/hzbOcclusion.glsl` и подключается из обоих (`assets_packs/gpu_cull/shaders/render/ordinary/cullShared.glsl:L69`, `assets_packs/virtual_geometry/shaders/virtualGeometry/vgCullCommon.glsl:L152-L158`).

## 2. Базовые понятия

- **Буфер глубины.** Для каждого пикселя хранит глубину ближайшей отрисованной поверхности. Диапазон NDC-глубины \([0,1]\) в Vulkan/DX12/Metal; «стандартная» глубина: 0 у ближней плоскости, 1 у дальней.
- **Occluder и occludee.** Закрывающий и закрываемый объект. Occluder-ами служат все пиксели G-buffer, occludee-ами — объекты, чью видимость проверяем.
- **HZB.** Mip-цепочка текстуры глубины: уровень 0 — копия глубины, каждый следующий хранит в тексель агрегат блока предыдущего.
- **Консервативность.** Ответ «закрыт» допустим, только когда объект закрыт **точно**. Любое сомнение даёт «виден». Ошибка «закрыт» при видимом объекте — дыра в кадре.
- **Фаза 1 и фаза 2.** Фаза 1 тестирует по HZB прошлого кадра и рисует прошедших. Затем HZB перестраивается по глубине, уже содержащей фазу 1, и фаза 2 перепроверяет **отвергнутых** фазой 1.

## 3. Математика

### 3.1 Нелинейность глубины и выбор MAX

Для проекции из `CreateFrustum` и коррекции Vulkan/DX12 \(c_z'=\tfrac12c_z+\tfrac12c_w\) выразим NDC-глубину через положительное расстояние вдоль взгляда \(z=-z_v\). В GL-форме \(c_z=\frac{f+n}{f-n}z-\frac{2fn}{f-n}\), \(c_w=z\). Тогда

\[
c_z'=\tfrac12\frac{2f\,z}{f-n}-\tfrac12\frac{2fn}{f-n}=\frac{f\,(z-n)}{f-n},\qquad
d=\frac{c_z'}{c_w}=\frac{f\,(z-n)}{z\,(f-n)} .
\]

Проверка: \(d(n)=0\), \(d(f)=1\). Производная \(\dfrac{dd}{dz}=\dfrac{f\,n}{z^2(f-n)}>0\): \(d\) **монотонно растёт** с расстоянием, но очень неравномерно (почти вся шкала уходит в ближний диапазон). Монотонность важна: сравнивать глубины \(d\) можно так же, как расстояния.

Объект закрыт, если для **каждого** пикселя его экранного образа ближайшая поверхность объекта дальше, чем уже нарисованная. Пусть \(R\) — множество пикселей, куда может попасть объект, \(d_o\) — глубина ближайшей точки объекта. Закрыт, если \(d_o>d_p\) для всех \(p\in R\), то есть

\[
d_o>\max_{p\in R}d_p .
\]

Поэтому каждый тексель HZB должен хранить **максимум** глубины блока (самую дальнюю поверхность). Тексель с минимумом дал бы ответ «закрыт» по самому ближнему пикселю блока и отсекал бы видимые объекты. Для reversed-Z (1 у ближней плоскости) неравенства и редукция меняются на противоположные: MIN. В движке это не поддержано: шейдер рассчитан на стандартную глубину (`assets_packs/gpu_cull/shaders/gpuDriven/hzb/hzbOcclusion.glsl:L1-L4`, `:L69`).

Если среди пикселей блока есть незакрытый небом (глубина 1.0), максимум равен 1 и тест обязан ответить «виден». Движок требует `farthest < 1.0`.

### 3.2 Пирамида для текстуры произвольного размера

Размер mip \(k\) по каждой оси \(w_k=\max(1,\lfloor W/2^k\rfloor)\), число уровней \(\lfloor\log_2\max(W,H)\rfloor+1\) (`src/engine/renderModule/gameRenderer.cpp:L2917-L2921`). Для 1920×1080:

| mip | 0 | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 | 9 | 10 |
|---|---|---|---|---|---|---|---|---|---|---|---|
| ширина | 1920 | 960 | 480 | 240 | 120 | 60 | 30 | 15 | 7 | 3 | 1 |
| высота | 1080 | 540 | 270 | 135 | 67 | 33 | 16 | 8 | 4 | 2 | 1 |

Если исходный размер нечётный (15 → 7, 135 → 67), деление пополам невозможно. Поэтому тексель \(j\) уровня размера \(s_{k}\) из исходного уровня размера \(s_{k-1}\) агрегирует диапазон

\[
\Big[\Big\lfloor\tfrac{j\,s_{k-1}}{s_k}\Big\rfloor,\;\min\Big(\Big\lceil\tfrac{(j+1)\,s_{k-1}}{s_k}\Big\rceil,\,s_{k-1}\Big)\Big)
\]

(это ровно цикл `first`/`last` в `assets_packs/gpu_cull/shaders/gpuDriven/hzb/hzbReduce.comp.glsl:L15-L22`). При чётном размере диапазон содержит 2 источника, при нечётном последний тексель получает 3.

**Лемма (покрытие).** Тексель \(j\) уровня \(k\) покрывает в mip 0 как минимум «номинальный» отрезок \(\big[\tfrac{jW}{w_k},\tfrac{(j+1)W}{w_k}\big)\).

*Доказательство индукцией по \(k\).* Для \(k=0\) тексель покрывает ровно свой пиксель, а номинальный отрезок \([j,j+1)\) совпадает. Пусть утверждение верно для \(k-1\). Тексель \(j\) уровня \(k\) объединяет тексели \(i\in[\lfloor j s_{k-1}/s_k\rfloor,\lceil (j+1)s_{k-1}/s_k\rceil)\) уровня \(k-1\), каждый из которых покрывает \(\supseteq[iW/s_{k-1},(i+1)W/s_{k-1})\). Объединение этих отрезков есть \(\big[\lfloor\cdot\rfloor\tfrac{W}{s_{k-1}},\lceil\cdot\rceil\tfrac{W}{s_{k-1}}\big)\), а \(\lfloor x\rfloor\le x\le\lceil y\rceil\), поэтому оно содержит \(\big[\tfrac{jW}{s_k},\tfrac{(j+1)W}{s_k}\big)\). ∎

Следствие: если читать тексель по номинальной сетке (индекс \(\lfloor x\,w_k/W\rfloor\)), то максимум по прочитанным текселям не меньше максимума глубины в исходном прямоугольнике пикселей. Это и есть условие консервативности. Классический приём округлить размер до степени двойки теряет это свойство при округлении вниз (края экрана «не попадают» ни в один тексель) и тратит память при округлении вверх.

### 3.3 Проекция сферы в экранный прямоугольник

Сфера \((\mathbf c,r)\). Её мировой AABB — восемь точек \(\mathbf c+r(\pm1,\pm1,\pm1)\). Если у всех восьми точек \(w>0\), проекция (деление на \(w\)) выпуклого множества есть выпуклая оболочка проекций вершин, потому что перспективное отображение переводит отрезки в отрезки при \(w>0\). Значит, образ сферы лежит в оболочке, а оболочка — в прямоугольнике \([x_{\min},x_{\max}]\times[y_{\min},y_{\max}]\) по NDC-координатам вершин. Если хотя бы у одной вершины \(w\le0\) (или близко к нулю), нарушена выпуклость: ответ «виден».

Глубина. \(d\) монотонна по \(z\), а \(z\) линейна по ящику, поэтому ближайшая точка ящика — одна из вершин, и \(d_o=\min_i d_i\). Это **нижняя** оценка настоящей ближайшей точки сферы: вдоль единичного вектора взгляда \(\mathbf v\) ближайшая вершина ящика лежит на \(\mathbf v\cdot\mathbf c-r(|v_x|+|v_y|+|v_z|)\), то есть ближе сферы на величину до \((\sqrt3-1)\,r\). Мы занижаем \(d_o\), поэтому ошибка консервативна: теряем эффективность, но не корректность.

!!! abstract "Теория"
    Точная проекция сферы с отсечением ближней плоскостью (прямоугольник, ближе к настоящему эллипсу): M. Mara, M. McGuire, «2D Polyhedral Bounds of a Clipped, Perspective-Projected 3D Sphere», Journal of Computer Graphics Techniques 2(2), 2013. Она даёт меньший прямоугольник, чем AABB, за счёт нескольких дополнительных вычислений.

Перевод в пиксели. Для стандартного Vulkan/DX12/Metal: \(u=\tfrac12x_{ndc}+\tfrac12\), \(v=\tfrac12-\tfrac12y_{ndc}\) (строка 0 сверху), поэтому

\[
x_0=W\,u_{\min}-1,\; x_1=W\,u_{\max}+1,\quad
y_0=H\!\left(\tfrac12-\tfrac12y_{\max}\right)-1,\; y_1=H\!\left(\tfrac12-\tfrac12y_{\min}\right)+1,
\]

с обрезкой по \([0,W]\times[0,H]\). Поле «\(\mp1\)» — запас в один пиксель на правила растеризации и округление.

### 3.4 Выбор mip: вывод

Пусть прямоугольник имеет размеры \(\Delta_x,\Delta_y\) пикселей и \(E=\max(\Delta_x,\Delta_y)\). Нам нужен уровень, на котором прямоугольник задевает **не более двух** текселей по оси (всего не более 4 выборок). У уровня \(k\) номинальная ширина текселя \(W/w_k\ge2^k\), потому что \(w_k\le W/2^k\). Отрезок длины \(E\) задевает не более двух текселей одинаковой ширины \(\ge E\): чтобы задеть три, он должен был бы целиком содержать средний, то есть иметь длину больше его ширины. Достаточно условия \(2^k\ge E\). Минимальный такой уровень:

\[
k^*=\Big\lceil\log_2E\Big\rceil .
\]

Более грубые уровни тоже годятся, но теряют точность (больше блок усредняется по максимуму). На практике из-за округлений индексов цикл добавляет защиту: если на выбранном уровне получилось больше двух текселей, уровень повышается (до 16 попыток).

Пример. Сфера с экранным прямоугольником 100×60 пикселей на 1920×1080: с запасом \(E=102\), \(k^*=\lceil\log_2102\rceil=7\). Уровень 7 имеет 15 текселей по ширине, номинальная ширина \(1920/15=128\ge102\) пикселей. Читается не более 2×1 или 2×2 текселей.

### 3.5 Консервативное сравнение и запас по глубине

Тест: окклюдирован, если \(d_o>d_{\max}+\varepsilon\) и \(d_{\max}<1\), \(\varepsilon=10^{-6}\). Запас нужен потому, что значения глубины в буфере и значение, посчитанное из матрицы в шейдере, получены разными путями и отличаются на несколько ulp. В области, близкой к 1, шаг float равен \(2^{-24}\approx6\cdot10^{-8}\), то есть \(\varepsilon\approx17\) ulp.

В метрах запас растёт квадратично с расстоянием. Из \(\dfrac{dd}{dz}\) получаем \(\Delta z\approx\varepsilon\,z^2\,\dfrac{f-n}{f\,n}\). Для \(n=0.1\), \(f=100\) (значения камеры по умолчанию, `src/engine/renderModule/camera.cpp:L8-L11`): при \(z=10\) \(\Delta z\approx1\) мм, при \(z=50\) около 2.5 см, при \(z=100\) около 10 см. Вдали тест чуть менее агрессивен: это безопасная сторона.

### 3.6 Корректность двухфазной схемы

Обозначим \(O\) множество кандидатов (объекты, прошедшие тест пирамиды). Фаза 1 разбивает \(O=S\sqcup R\): \(S\) прошли тест по старому HZB и рисуются, \(R\) отвергнуты как «закрытые». Из глубины, содержащей \(S\), строится HZB\(_1\). Фаза 2 проверяет только \(R\) против HZB\(_1\) (с текущей камерой), и \(R'\subseteq R\), не признанные закрытыми, дорисовываются. Итог — \(S\cup R'\).

**Утверждение.** Если тест фазы 2 консервативен, то ни один видимый объект не потерян, как бы ни была устарела история фазы 1.

*Доказательство.* Потерянные объекты — \(R\setminus R'\). Каждый из них признан закрытым против HZB\(_1\), то есть для каждого его пикселя уже нарисованная в \(S\) глубина ближе. Эта глубина входит в финальный буфер, значит объект и в итоговом кадре закрыт (в смысле z-теста). Объекты из \(S\) и \(R'\) нарисованы. ∎

Что не нужно. Корректность не требует, чтобы история была верной: плохая история делает \(S\) больше (лишняя отрисовка) или \(R\) больше (больше работы в фазе 2), но не создаёт дыр. Требуется ровно одно: тест фазы 2 использует **ту же** матрицу вид-проекция, которой построен HZB\(_1\), и тест консервативен. Для фазы 1 неверная матрица допустима, потому что ошибка поправится фазой 2.

## 4. Алгоритм по шагам

```text
кадр t:
  prepare / phase 1 (до отрисовки):
    для каждого кандидата o, прошедшего frustum:
      если история валидна и occluded(o, HZB[t-1], VP[t-1]): отметить Rejected[o], не рисовать
      иначе: нарисовать
  draw G-buffer фазы 1 (глубина содержит S)
  build HZB[t]:  mip0 = depth;  mip k = max по блоку mip k-1
  phase 2 (post):
    для каждого o из Rejected:
      если !occluded(o, HZB[t], VP[t]): нарисовать дополнительно
  draw G-buffer фазы 2 в тот же буфер
  rebuild HZB (из финальной глубины) -> история для кадра t+1

occluded(sphere, HZB, VP):
  8 вершин AABB -> clip -> если w<=eps: false
  rect (NDC -> пиксели, ±1 px), nearest = min d
  если nearest < 0: false
  k = ceil(log2 max(dx,dy)); повышать k, пока тексели > 2 по оси
  farthest = max texelFetch(HZB, k) по <=2x2 текселям
  return farthest < 1 && nearest > farthest + 1e-6
```

```mermaid
sequenceDiagram
    participant C as Compute: фаза 1
    participant G as Geometry (G-buffer)
    participant H as HZBInit/Build
    participant P as Compute: фаза 2
    participant F as HZBFinal
    Note over C: HZB, VP прошлого кадра
    C->>G: Visible + Rejected
    G->>H: глубина (множество S)
    H->>P: HZB текущего кадра, VP текущего
    P->>G: дорисовать R' в тот же G-buffer
    G->>F: финальная глубина
    Note over F: это HZB истории для следующего кадра
```

## 5. Как это сделано в IkigaiEngine

### 5.1 Построение HZB

Текстура описана в пайплайне: `R_FLOAT`, размер рендера, `Storage`, `NEAREST`, `FullMipChain` (`assets_packs/virtual_geometry/renderPipeline/rendering/vg-occlusion.json:L17494-L17510`). Уровень 0 — точная копия глубины (`assets_packs/gpu_cull/shaders/gpuDriven/hzb/hzbInit.comp.glsl:L1-L12`), уровни 1 и дальше строит MAX-редукция (`assets_packs/gpu_cull/shaders/gpuDriven/hzb/hzbReduce.comp.glsl:L10-L24`):

```glsl
void main() {
    ivec2 pixel=ivec2(gl_GlobalInvocationID.xy);
    ivec2 dstSize=ivec2(MipInfo.Info.yz);
    if(any(greaterThanEqual(pixel,dstSize)))return;
    ivec2 srcSize=imageSize(Input);
    ivec2 first=(pixel*srcSize)/dstSize;
    ivec2 last=min(((pixel+1)*srcSize+dstSize-1)/dstSize,srcSize);
    float farthest=0.0;
    for(int y=first.y;y<last.y;++y) {
        for(int x=first.x;x<last.x;++x) {
            farthest=max(farthest,imageLoad(Input,ivec2(x,y)).r);
```

Целочисленные выражения \(\lfloor ps/d\rfloor\) и \(\lceil (p+1)s/d\rceil=\lfloor((p+1)s+d-1)/d\rfloor\) — это формула из §3.2, лемма о покрытии выполнена. Число уровней задаёт `floor(log2(max(width, height))) + 1` (`src/engine/renderModule/gameRenderer.cpp:L2917-L2921`). Цепочку строит стадия `COMPUTE` с `MipChain`, по dispatch на каждый уровень, начиная с первого (`assets_packs/virtual_geometry/renderPipeline/rendering/vg-occlusion.json:L18783-L18803`).

Порядок стадий в кадре (`assets_packs/virtual_geometry/renderPipeline/rendering/vg-occlusion.json:L18737-L18866`): `Geometry` → `HZBInit` → `HZBBuild` → `VgOcclusionPost` → `OrdinaryOcclusionPost` → `HZBFinalInit` → `HZBFinalBuild`. HZB строится **дважды** за кадр в одну и ту же текстуру: между фазами (из глубины фазы 1, нужен фазе 2) и в конце (из полной глубины, станет историей следующего кадра). Это значит, что фаза 1 следующего кадра видит глубину **всех** объектов предыдущего кадра, включая дорисованные фазой 2.

### 5.2 Тест `hzbSphereOccluded`

Шапка файла фиксирует контракт: стандартная глубина, MAX-редукция, любое сомнение даёт «виден» (`assets_packs/gpu_cull/shaders/gpuDriven/hzb/hzbOcclusion.glsl:L1-L4`). Проекция восьми вершин (`assets_packs/gpu_cull/shaders/gpuDriven/hzb/hzbOcclusion.glsl:L9-L28`):

```glsl
	vec2 low = vec2(3.0e38);
	vec2 high = vec2(-3.0e38);
	float nearest = 3.0e38;
	for (int i = 0; i < 8; ++i) {
		vec4 corner = vec4(center + vec3((i & 1) != 0 ? radius : -radius, (i & 2) != 0 ? radius : -radius, (i & 4) != 0 ? radius : -radius), 1.0);
		vec4 clip = vec4(dot(viewProjection[0], corner), dot(viewProjection[1], corner),
			dot(viewProjection[2], corner), dot(viewProjection[3], corner));
		if (!(clip.w > 1.0e-5)) {
			return false;
		}
		vec3 ndc = clip.xyz / clip.w;
		low = min(low, ndc.xy);
		high = max(high, ndc.xy);
		nearest = min(nearest, ndc.z);
	}
```

Все условия §3.3 здесь: `w <= 1e-5` — «виден»; `!(...)` ловит и NaN; строки матрицы приходят из CPU как есть (`SetCullProjection` копирует `getData() + 4*row`, `src/engine/renderModule/gpuScene.cpp:L83-L87`), и `dot(row_i, corner)` — это \(c_i=\mathbf m_i\cdot\mathbf x\) из урока C5.1. Дальше проверка ближней плоскости `nearest >= 0.0` (`:L26-L28`), прямоугольник с запасом 1 пиксель (`:L31-L36`), уровень и поправка (`assets_packs/gpu_cull/shaders/gpuDriven/hzb/hzbOcclusion.glsl:L37-L55`):

```glsl
	int levels = textureQueryLevels(hzb);
	vec2 extent = last - first;
	// Mip-k texels are at least 2^k pixels wide, so at this level the rect spans at most two texels per axis.
	int level = clamp(int(ceil(log2(max(max(extent.x, extent.y), 1.0)))), 0, levels - 1);
	if (unsafe) {
		level = max(level - 1, 0);
	}
	ivec2 texelFirst = ivec2(0);
	ivec2 texelLast = ivec2(0);
	for (int attempt = 0; attempt < 16; ++attempt) {
		ivec2 mipSize = textureSize(hzb, level);
		vec2 scale = vec2(mipSize) / size;
		texelFirst = min(ivec2(floor(first * scale)), mipSize - 1);
		texelLast = min(ivec2(floor(last * scale)), mipSize - 1);
```

Вычисление `scale = mipSize / size` и `floor(x * scale)` — это номинальная сетка из леммы §3.2. Финал (`:L62-L69`): максимум по не более чем 2×2 текселям `texelFetch` (без фильтрации, текстура `NEAREST`) и `return farthest < 1.0 && nearest > farthest + 1.0e-6;`. Если после цикла текселей всё ещё больше двух — «виден».

**Параметр `unsafe`.** Он опускает уровень на 1 и читает единственный тексель (`texelLast = texelFirst`, `:L41-L43`, `:L56-L58`). Прямоугольник шире тексела, поэтому часть его не проверяется, и тест перестаёт быть консервативным. Это сознательный «негативный контроль»: тест может доказать, что его собственный детектор дыр работает. В `GpuScene` параметр всегда `false` (`assets_packs/gpu_cull/shaders/render/ordinary/cullShared.glsl:L97-L100`), в виртуальной геометрии включается отладочным режимом `UNSAFE_MIP` (`assets_packs/virtual_geometry/shaders/virtualGeometry/vgCullCommon.glsl:L58-L60`, `:L155-L158`). Парный режим `PHASE1_ONLY` отключает фазу 2 (`src/engine/renderModule/virtualGeometry/virtualGeometryGpuSelection.cpp:L635-L639`).

!!! info "Вывод"
    Запасы в тесте имеют разную природу. Один пиксель в прямоугольнике поглощает правила растеризации и смещение джиттера TAA (сдвиг не более 0.5 пикселя, `src/engine/renderModule/gameRenderer.cpp:L701-L722`). Это согласуется с тем, что HZB строится из глубины, нарисованной с **джиттерной** проекцией, и для проекции вершин тоже берётся джиттерная матрица (комментарий к `OcclusionViewProjection`, `assets_packs/virtual_geometry/shaders/virtualGeometry/vgCullCommon.glsl:L56`; значение берётся из `viewProjection` с джиттером, `src/engine/renderModule/gameRenderer.cpp:L727`). Запас \(10^{-6}\) по глубине — про округление (§3.5). Использовать матрицу без джиттера для фазы 2 было бы ошибкой: прямоугольник и HZB оказались бы в слегка разных системах.

### 5.3 Фазы в GpuScene

Перечисление фаз: `Frustum, PreviousHzb, CurrentHzb, Shadow, Recover` (`src/engine/renderModule/gpuScene.cpp:L40`). Ядро (`assets_packs/gpu_cull/shaders/render/ordinary/cullShared.glsl:L117-L135`):

```glsl
    } else if (phase == 2u || phase == 4u) {
        if (Occlusion.Rejected[index] == 0u || (phase == 2u && occluded(instance))) {
            return;
        }
    } else {
        if (phase == 1u) {
            Occlusion.Rejected[index] = 0u;
        }
        if (instance.ModelBounds.w < -1.0 || !visible(instance.ModelBounds) || !visible(instance.MeshBounds)) {
            return;
        }
        if (instance.Lod.x != 0xffffffffu && LodSelection.Selected[instance.Lod.x].y != instance.Lod.y) {
            return;
        }
        if (phase == 1u && occluded(instance)) {
            Occlusion.Rejected[index] = 1u;
            return;
        }
    }
```

Фаза 1 (номер 1) тестирует по HZB прошлого кадра с **прошлой** матрицей (`SetCullProjection(view, occlusion.PreviousViewProjection)` при `TestHistory`, `src/engine/renderModule/gpuScene.cpp:L537-L539`) и пишет `Rejected = 1`. Фаза 2 (номер 2, `CurrentHzb`) берёт только строки с `Rejected != 0` и повторяет тест по HZB и матрице текущего кадра (`src/engine/renderModule/gpuScene.cpp:L605-L623`). Фаза `Recover` (4) срабатывает, если в пост-стадию пришла не та текстура, что ожидалась: тогда все отвергнутые принимаются без теста. Это страховка по §3.6: «если не можешь перепроверить, не теряй».

История валидна, если `HistoryValid && ExpectedHzb == PreviousHzb`, причём `PreviousHzb` ставит `recordOcclusionPost` прошлого кадра (`src/engine/renderModule/gpuScene.cpp:L534-L535`, `:L610-L611`). Без истории работает фаза 0 (`Frustum`), вторая фаза не нужна (`recordOcclusionPost` возвращает `false`, `:L612-L614`).

!!! info "Вывод"
    Проверяется **текущая** мировая сфера (`worldBounds` берёт `Transform.Current`, `assets_packs/gpu_cull/shaders/render/ordinary/cullShared.glsl:L97-L100`), но с матрицей **прошлого** кадра. Виртуальная геометрия делает иначе: сферу в **прошлой позе** против прошлого HZB (`assets_packs/virtual_geometry/shaders/virtualGeometry/vgInstanceCull.comp.glsl:L53-L55`, `assets_packs/virtual_geometry/shaders/virtualGeometry/vgClusterCullPass.glsl:L159-L162`). Смысловое различие: «закрыт ли объект там, где он стоит сейчас, с точки зрения вчерашней камеры» против «был ли он закрыт вчера там, где стоял вчера». По §3.6 оба варианта безопасны, различается только доля отвергнутых и ложно принятых в фазе 1. Статистика в движке (`VG_STAT_*_REVIVED`) позволила бы это измерить, но замеров в репозитории нет.

### 5.4 Фазы в виртуальной геометрии

В виртуальной геометрии две фазы разбиты на проходы.

- Фаза 1: `vgInstanceCull` отвергает экземпляр целиком (запись в список окклюдированных, `assets_packs/virtual_geometry/shaders/virtualGeometry/vgInstanceCull.comp.glsl:L53-L64`). `vgClusterCull` отвергает кластеры в списке пар `(экземпляр, кластер)` (`assets_packs/virtual_geometry/shaders/virtualGeometry/vgClusterCullPass.glsl:L159-L177`). Если список заполнен, кластер **рисуется сейчас** (консервативно), и растёт `VG_STAT_OCCLUDED_LIST_OVERFLOW`.
- Фаза 2: `vgInstanceCullPost` перепроверяет экземпляры по текущей позе и HZB (`assets_packs/virtual_geometry/shaders/virtualGeometry/vgInstanceCullPost.comp.glsl:L29-L44`); выжившие проходят полный кластерный тест (режим `VG_PASS_POST_INSTANCES`, `assets_packs/virtual_geometry/shaders/virtualGeometry/vgClusterCullPass.glsl:L178-L181`); `vgClusterCullPost` повторяет только тест окклюзии для кластеров из списка (`assets_packs/virtual_geometry/shaders/virtualGeometry/vgClusterCullPostPass.glsl:L59-L72`). Общий порядок вызовов: `src/engine/renderModule/virtualGeometry/virtualGeometryGpuSelection.cpp:L631-L689`.
- Один кластер рисуется ровно одной фазой: команды фазы 2 идут в «пост-сегменты» с диапазоном `FirstDraw + DrawCapacity` и той же ёмкостью (`src/engine/renderModule/virtualGeometry/virtualGeometryGpuSelection.cpp:L567-L575`).

### 5.5 Временная инвалидация

История фазы 1 нужна только для эффективности, но матрица и HZB должны соответствовать друг другу. Условия (`src/engine/renderModule/virtualGeometry/virtualGeometryRenderer.cpp:L330-L333`): окклюзия активна, предыдущий кадр дошёл до фазы 2 и сохранил HZB (`mHistoryHzbValid`), `mHistoryFrame + 1 == input.Frame` (кадры идут подряд), `input.HistoryValid` (общая история презентации) и размер HZB совпал. Общая история сбрасывается разрезом камеры: в `GameRenderer` разрез объявляется при смене камеры или когда любой элемент матрицы вид-проекция изменился больше чем на 2.0 (`src/engine/renderModule/gameRenderer.cpp:L683-L695`; `HistoryReason::CameraCut`, также ресайз, перезагрузка конвейера и другие причины из `src/engine/renderModule/historyValidity.h:L9-L21`). Без истории фаза 1 тестирует только пирамиду и конус, и фаза 2 пуста.

Страховка от пропущенной фазы 2: если в кадре фаза 1 могла отвергнуть объекты, а `recordOcclusionPost` не вызвали, окклюзия отключается **насовсем** (`mOcclusionBroken`, `src/engine/renderModule/virtualGeometry/virtualGeometryRenderer.cpp:L374-L379`), с сообщением `VG_OCCLUSION_POST_MISSED`. Фаза 1 разрешена лишь пока выполнено `OcclusionPostStageActive` (`src/engine/renderModule/gameRenderer.cpp:L835-L836`). У `GpuScene` такой защёлки нет, но второй проход выключается при `AsyncCompute` (`src/engine/renderModule/gameRenderer.cpp:L771`), и тогда `ExpectedHzb` пуст: история не используется.

!!! warning "Не подтверждено"
    Автоматических тестов ни `hzbSphereOccluded`, ни `hzbReduce`, ни «отсутствия ложных дыр» в текущем дереве нет (поиск по `hzb`/`HZB` в `testModule/` и `utils/tests/` пуст; режимы `PHASE1_ONLY` и `UNSAFE_MIP` задуманы как негативные контроли, но тест, который ими пользуется, не найден). Корректность подтверждена чтением кода и выводами §3.2 и §3.6. Порядок записи аргументов indirect draw между фазами в `GpuScene` зависит от бэкенда и тоже не проверялся.

!!! bug "Подозрение"
    Одна и та же текстура `HZB` служит и «текущим» HZB между фазами, и историей. Фаза 1 следующего кадра читает её, а `HZBInit` следующего кадра перезаписывает после `Geometry`. Порядок команд это гарантирует только если барьеры на текстуре расставлены правильно (сам рендер-граф: [C2.6](../c2-gpu/render-graph.md)). Конфликта не наблюдалось, но явного теста нет, вердикта нет.

## 6. Стоимость

- **Построение HZB.** Чтений около \(WH(1+\tfrac14+\tfrac1{16}+\dots)\approx\tfrac43WH\) текселей; для 1920×1080 порядка 2.8 млн чтений \(\approx\) 11 МБ на сборку, дважды за кадр, плюс 11 dispatch с барьерами между уровнями. Стоимость не зависит от числа объектов.
- **Один тест.** 8 вершин × 4 `dot4` (≈ 128 умножений-сложений), 8 делений на \(w\), `log2`, не более 4 `texelFetch` на заранее выбранном mip. Это на порядок дороже теста сферы по 6 плоскостям (урок C5.1), поэтому окклюзия идёт после дешёвых тестов (пирамида, LOD).
- **Эффективность.** Определяется точностью границ: AABB вместо эллипса и ближайшая вершина ящика (§3.3) дают недоотсечение; запасы §5.2 дают ещё немного. Доля отвергнутых и «оживших» объектов считается в `VG_STAT_INSTANCES_OCCLUDED_MAIN`, `..._REVIVED`, `VG_STAT_CLUSTERS_OCCLUDED_MAIN`, `..._REVIVED` (`assets_packs/virtual_geometry/shaders/virtualGeometry/vgCullCommon.glsl:L73-L81`), а `OcclusionPostMilliseconds` показывает CPU-время записи фазы 2 (`src/engine/renderModule/virtualGeometry/virtualGeometryRenderer.cpp:L370`). Числовых результатов в репозитории не приводится.
- **Память.** HZB — одна `R_FLOAT` текстура с полной цепочкой, \(\tfrac43\) размера глубины; буферы окклюдированных списков: 8 байт на пару, ёмкость равна доказанной границе разреза (урок C5.2).
- **Цена двух фаз.** Глубина фазы 1 и пост-проход добавляют вторую запись в G-buffer и один dispatch на фазу. Окупается только если фаза 1 отвергает заметную долю.

## 7. Альтернативы и современная практика

!!! abstract "Теория"
    - **Исходная идея.** N. Greene, M. Kass, G. Miller, «Hierarchical Z-Buffer Visibility», SIGGRAPH 1993: пирамида глубины плюс октодерево сцены; проверка узла по ближайшему к камере углу и z-пирамиде.
    - **Иерархические карты окклюзии.** H. Zhang, D. Manocha, T. Hudson, K. Hoff, «Visibility Culling Using Hierarchical Occlusion Maps», SIGGRAPH 1997: пирамида по прозрачности (покрытию), а не по глубине, плюс отдельный тест глубины.
    - **GPU-driven двухфазная схема.** U. Haar, S. Aaltonen, «GPU-Driven Rendering Pipelines», SIGGRAPH 2015 (курс «Advances in Real-Time Rendering in Games»): в одном из вариантов фазу 1 составляют объекты, видимые в прошлом кадре, глубина строится по ним, затем тестируются остальные. Вариант с общим тестом по HZB прошлого кадра и перепроверкой отвергнутых описан в докладе по Nanite: B. Karis, R. Stubbe, G. Wihlidal, «A Deep Dive into Nanite Virtualized Geometry», SIGGRAPH 2021. Реализация движка ближе ко второму.
    - **Программная растеризация окклюдеров.** J. Hasselgren, M. Andersson, T. Akenine-Möller, «Masked Software Occlusion Culling», High Performance Graphics 2016: CPU растеризует упрощённые окклюдеры в маскированный буфер глубины и тестирует по нему; не зависит от задержки GPU.
    - **Аппаратные occlusion queries** и **предрасчитанная видимость** (PVS, порталы): S. Teller, C. Séquin, «Visibility Preprocessing for Interactive Walkthroughs», SIGGRAPH 1991. Запросы дают результат с задержкой в кадры и не ложатся на сотни тысяч объектов; PVS хороша для статичных закрытых интерьеров.
    - **Reversed-Z.** Использует MIN-редукцию и обратное сравнение, даёт лучшую точность float-глубины; HZB движка рассчитан на стандартную глубину, переход потребовал бы обновить `hzbReduce`, `hzbOcclusion` и инициализацию очистки.

**Как выбирать.** HZB по прошлому кадру выгоден, когда камера и объекты движутся плавно, а закрывающие и закрываемые объекты различаются по глубине заметно (город, интерьер). При резких разрезах камеры, быстром движении или большом числе «пролетающих» объектов фаза 2 дорисовывает много, выигрыш мал. Для обучения ценна именно структура: корректность гарантируется фазой 2, а не качеством истории.

## 8. Упражнения

1. **Mip и текселы (на бумаге).** Для разрешения 1280×720 выпишите размеры всех mip и найдите уровни, где при источнике нечётного размера последний тексель агрегирует 3 источника. Для сферы, чей прямоугольник с запасом занимает 37×20 пикселей, найдите \(k^*\), номинальную ширину текселя и убедитесь, что в худшем случае читается не более \(2\times2\) текселей.
2. **Доказательство леммы §3.2 на примере.** Для цепочки \(135\to67\) вычислите по формуле \(\lfloor ps/d\rfloor\), \(\lceil(p+1)s/d\rceil\) диапазоны текселей \(p=0,33,66\). Проверьте, что объединение диапазонов покрывает \([0,135)\), а для \(p=66\) источников 3. Затем покажите, что округление размеров вниз до \(2^k\) (например 64 вместо 67) при чтении по номинальной сетке даёт ложное отсечение у края.
3. **Эксперимент без правки движка (в `testModule/`).** Перенесите `hzbSphereOccluded` в CPU-копию (в тестовом файле), постройте синтетическую глубину и HZB по алгоритму `hzbReduce`, сравните ответ теста с полным перебором пикселей прямоугольника по случайным сферам. Ожидаемый результат для `unsafe = false`: ноль ложных «закрыт». Затем включите `unsafe = true` и посчитайте ложные «закрыт». Это воспроизводит смысл негативного контроля.
4. **Запас по глубине.** Для \(n=0.1\), \(f=1000\) вычислите \(\Delta z\) при \(\varepsilon=10^{-6}\) на расстояниях 10, 100, 500 м. Предложите, как выбирать \(\varepsilon\) в метрах, и объясните, почему такой запас в 24-битной фиксированной глубине вёл бы себя иначе, чем во float.

## См. также

- [Культинг и GpuScene (E5.7)](../../engine/rendering/culling.md) и [Virtual geometry: GPU-отбор](../../engine/rendering/virtual-geometry-runtime.md): справочное описание фаз, условий активности и статистики.
- Предыдущие уроки: [C5.1 Frustum culling и BVH](frustum-bvh.md), [C5.2 GPU culling и indirect draw](gpu-culling-indirect.md). Формула LOD-разреза: [C5.5 Экранная ошибка](screen-space-error.md).
- C0.2 [Проекции и clip space](../c0-math/projections.md), C2.3 [Барьеры](../c2-gpu/barriers.md), C2.6 [Render graph](../c2-gpu/render-graph.md), C3.6 [TAA, jitter и motion vectors](../c3-shading/taa.md).
