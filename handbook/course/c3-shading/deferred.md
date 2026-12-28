---
title: "C3.2 Deferred shading и G-buffer"
description: "Forward, deferred и clustered shading: модель стоимости, раскладка G-buffer движка, полоса пропускания, цикл по источникам из SSBO, прозрачность, проблема MSAA, порядок стадий migrated.json и восстановление позиции по глубине"
verified_at: ebeca4c9
---

# C3.2 Deferred shading и G-buffer

В [C3.1](pbr.md) мы вывели формулу, которая вычисляется для одной точки поверхности и одного источника. Здесь разбираем, **когда и из чего** её вычисляют. Справочные страницы: [Освещение и тени](../../engine/rendering/lighting-shadows-post.md), [Пайплайн JSON](../../engine/rendering/pipeline-json.md), [Постобработка](../../engine/rendering/post-processing.md); сущность вики `docs/wiki/entities/deferred-lighting.md`.

Предпосылки: C0.2 ([проекции и clip space](../c0-math/projections.md)), C3.1.

## 1. Задача

Освещение дорого: десятки операций на источник (C3.1, раздел 6). Если применять его при растеризации каждого объекта (forward shading), возникают две проблемы.

1. **Overdraw.** Фрагмент, который потом перекрыт другим, уже полностью осветили. Дорогая часть шейдера выполнена зря.
2. **Комбинаторика.** Шейдер объекта должен знать все источники, которые на него влияют; число вариантов шейдеров и стоимость вершины/фрагмента растут с числом источников.

Идея deferred shading (отложенного освещения): **разделить** задачу на два прохода. Проход геометрии записывает в набор текстур (G-buffer) только свойства видимой поверхности: нормаль, цвет, roughness, metallic. Проход освещения полноэкранным квадом читает G-buffer и считает свет **ровно один раз на видимый пиксель**. В движке так устроен основной путь `migrated.json`: стадия `Geometry` (`"Draw": "DEFERRED"`), затем стадия `Lighting` с одним полноэкранным шейдером (`assets/engine/renderPipeline/migrated.json:L965-L980`, `assets/engine/renderPipeline/migrated.json:L1041-L1059`).

Цена за это - память и полоса пропускания G-buffer, невозможность нативной прозрачности и затруднённый MSAA. Урок разбирает все три.

## 2. Базовые понятия

- **Forward shading.** Для каждого объекта: вершинный шейдер, растеризация, фрагментный шейдер считает материал **и** освещение, результат в цвет кадра. Прозрачность решается смешиванием в порядке «от дальних к ближним».
- **G-buffer (geometry buffer).** Набор render target'ов (MRT, multiple render targets), в которые один проход пишет данные поверхности. Вместе с буфером глубины он содержит всё, чтобы восстановить позицию и осветить пиксель.
- **Light pre-pass / deferred lighting.** Вариант: сначала пишутся только нормаль и глубина, свет накапливается в отдельный буфер, затем геометрия рисуется второй раз с материалом. Экономит ширину G-buffer ценой второго прохода геометрии.
- **Tiled и clustered shading.** Экран (tiled) или усечённая пирамида в 3D (clustered) разбивается на ячейки; для каждой ячейки строится список источников, которые в неё попадают. Пиксель перебирает только источники своей ячейки.
- **Visibility buffer.** Вместо свойств поверхности пишется идентификатор треугольника; материал вычисляется позже (в движке этот путь есть у виртуальной геометрии, см. [C5.7](../c5-virtual-geometry/visibility-buffer.md)).
- **Reconstruction.** Позиция в мире не хранится: восстанавливается из глубины и матрицы камеры (раздел 3.2). Это экономит три float'а на пиксель.
- **SSBO.** Shader storage buffer: большой буфер с произвольным размером массива. Источники лежат в нём структурами по 80 байт (`LightOGL`, `src/engine/renderModule/light.h:L22-L45`).

## 3. Математика

### 3.1 Модель стоимости

Пусть \(P\) - число пикселей кадра, \(\rho\) - средний overdraw (число фрагментов, прошедших depth-test без раннего отбрасывания, на пиксель), \(c_m\) - стоимость вычисления свойств материала, \(c_\ell\) - стоимость одного источника (порядка 60-90 операций плюс тень), \(L\) - число источников, влияющих на пиксель, \(L_{all}\) - полное число источников сцены.

Forward-схема с отсечением источников по объектам:

\[
C_{fwd} \approx P\,\rho\,\big(c_m + \bar L_{obj}\,c_\ell\big).
\]

Deferred (по пикселям видимой поверхности, \(\rho_{vis}\le1\) после depth-test; в проходе геометрии освещения нет):

\[
C_{def} \approx P\,\rho\,c_m^{G} + P\,\big(c_{read} + \bar L\,c_\ell\big),
\]

где \(c_m^G\) - стоимость материала с записью в MRT, \(c_{read}\) - чтение G-buffer'а. Выигрыш deferred равен примерно \(\rho\,\bar L_{obj}\,c_\ell\) на дорогую часть; он велик при высоком overdraw и при многих источниках. Проигрыш: добавляются \(P\,(w_G + c_{read})\) байт трафика. Если в движке цикл идёт по всем \(L_{all}\) источникам без отбора, то \(\bar L = L_{all}\); clustered-схема заменяет его на среднее число источников в ячейке \(\bar L_{cell}\ll L_{all}\) ценой построения структуры.

Для \(L_{all}=1\) (одно солнце) выигрыш \(\rho\,c_\ell\) мал, а полоса G-buffer'а становится доминирующей: поэтому для сцен с одним источником forward часто быстрее.

### 3.2 Восстановление позиции по глубине

Пусть \(V\) - матрица вида, \(P\) - матрица проекции (с джиттером TAA, если он включён), \(M = P\,V\). Позиция точки \(\mathbf p\in\mathbb R^3\) связана с clip-координатами \(\mathbf c = M\,[\mathbf p;1]\). После деления на \(w_c = c_w\) получаем NDC-координаты \(\mathbf q = \mathbf c/w_c = (x_{ndc}, y_{ndc}, z_{ndc}, 1)\). Обратная задача: у нас есть \(x_{ndc}, y_{ndc}\) из положения пикселя и \(z_{ndc}\) из буфера глубины, но **нет \(w_c\)**. Умножим равенство \(\mathbf q = M[\mathbf p;1]/w_c\) на \(M^{-1}\):

\[
M^{-1}\mathbf q = \frac{1}{w_c}\begin{bmatrix}\mathbf p\\1\end{bmatrix}
\quad\Rightarrow\quad
\mathbf p = \frac{(M^{-1}\mathbf q)_{xyz}}{(M^{-1}\mathbf q)_w}.
\]

Четвёртая компонента результата как раз равна \(1/w_c\), и деление на неё (а не на известное значение) убирает неизвестный масштаб.

**Соглашения clip space** - главный источник багов:

| Соглашение | OpenGL | Vulkan, D3D12, Metal |
|---|---|---|
| Диапазон \(z_{ndc}\) | \([-1,1]\) | \([0,1]\) |
| Нужно ли переворачивать V при переходе между UV и NDC.y | нет | да (в движке - флаг `CameraParams.w`) |
| Значение глубины из текстуры \(d\) | \(z_{ndc}=2d-1\) | \(z_{ndc}=d\) |

Откуда \(d\): запись глубины \(d=\tfrac12 z_{ndc}+\tfrac12\) в GL (после viewport-преобразования с диапазоном \([0,1]\)) и \(d=z_{ndc}\) в остальных.

**Линейная глубина.** Для перспективной проекции с \(z_{ndc}\in[0,1]\), \(n\) и \(f\) - ближняя и дальняя плоскости, \(\zeta=-z_{view}>0\) - расстояние вдоль оси взгляда. Из третьей и четвёртой строк матрицы проекции: \(z_{clip}=A\,z_{view}+B\), \(w_{clip}=-z_{view}\), \(d=-A-B/z_{view}\). Условия \(d=0\) при \(\zeta=n\) и \(d=1\) при \(\zeta=f\) дают \(B=\dfrac{nf}{n-f}\), \(A=\dfrac{f}{n-f}\), откуда

\[
d(\zeta)=\frac{f\,(\zeta-n)}{(f-n)\,\zeta},\qquad
\zeta(d)=\frac{n\,f}{f-d\,(f-n)} .
\]

Функция \(d(\zeta)\) нелинейна: для \(n=0.1\), \(f=1000\) уже на \(\zeta=10\) значение \(d=0.99\). Девяносто девять процентов диапазона уходят на первые десять метров, поэтому восстановление позиции вдали чувствительно к точности формата глубины (см. «Альтернативы»). Если вместо \(M^{-1}\) использовать \(\zeta\) и направление луча через пиксель, позиция восстанавливается как \(\mathbf p=\mathbf e+\hat{\mathbf r}\,\zeta/(\hat{\mathbf r}\cdot\mathbf f_{cam})\) (\(\mathbf e\) - позиция камеры, \(\hat{\mathbf r}\) - луч через пиксель, \(\mathbf f_{cam}\) - ось взгляда): одно скалярное произведение вместо умножения на \(4\times4\).

### 3.3 Размер G-buffer'а и полоса пропускания

Пусть \(b\) - байт на пиксель во всех целях, включая глубину. Запись G-buffer'а за кадр: \(W = P\,b\) байт; чтение его в проходе освещения - не меньше \(P\,b_{read}\). Для 1080p \(P=1920\cdot1080=2\,073\,600\), для 4K \(P=8\,294\,400\). Подставим \(b\) движка (раздел 5.1): \(b=4\cdot16+4=68\) байт.

| Разрешение | \(P\) | Запись за кадр | Запись при 60 кадрах/с |
|---|---|---|---|
| 1080p | 2.07 млн | 141 МБ | 8.5 ГБ/с |
| 4K | 8.29 млн | 564 МБ | 33.8 ГБ/с |

Для сравнения упакованная раскладка (RGBA8 albedo+metallic = 4 B, RG16F октаэдрическая нормаль = 4 B, RGBA8 roughness/AO/прочее = 4 B, скорость RG16F = 4 B, глубина 4 B) занимает \(b=20\) байт: 41 МБ на 1080p, то есть в 3.4 раза меньше.

!!! abstract "Теория"
    Октаэдрическое кодирование единичного вектора в два числа: Q. Meyer, J. Süßmuth et al., «On Floating-Point Normal Vectors», Computer Graphics Forum (EGSR) 29(4), 2010; сравнение схем: Z. H. Cigolle, S. Donow, D. Evangelakos, M. Mara, M. McGuire, Q. Meyer, «A Survey of Efficient Representations for Independent Unit Vectors», JCGT 3(2), 2014.

## 4. Алгоритм по шагам

Кадр deferred-рендерера (структура общая, названия стадий - из движка):

```text
1. Shadow passes:   для каждого теневого света render depth карты (C3.3)
2. Geometry pass:   MRT <- {velocity, normal, albedo+metallic, rough+AO+viewDepth+transmission}, depth
                    (opaque, сортировка front-to-back для раннего z-reject)
3. Screen effects:  SSAO, contact shadows (читают depth + normal)
4. Lighting pass:   полноэкранный квад
     для каждого пикселя:
        d = depth(uv);  если d == far: вывести фон; return
        p = reconstruct(uv, d);  n, albedo, metal, rough, AO = fetch(G-buffer)
        Lo = ambient * albedo * AO
        для каждого источника i:   Lo += BRDF(p, n, v, l_i) * E_i * shadow_i
5. SSR / SSGI / compose: поверх освещённой картинки
6. Forward transparent:  прозрачные объекты в тот же target (с depth test по G-buffer depth)
7. Post:  fog, TAA, motion blur, bloom, tonemap, UI
```

Псевдокод восстановления позиции (то, что делает `worldPosition`):

```text
ndc.xy = uv * 2 - 1;   если backend не GL: инвертировать V
ndc.z  = (GL) ? d * 2 - 1 : d
h      = invViewProj * (ndc.xy, ndc.z, 1)
p      = h.xyz / h.w
```

```mermaid
flowchart LR
    subgraph GP["Geometry pass (MRT + depth)"]
      Vel["Velocity<br/>RGBA32F"]
      Nrm["Normals<br/>RGBA32F"]
      Alb["Albedo.rgb + metallic<br/>RGBA32F"]
      Rgh["rough, AO, viewDepth, 1-transm.<br/>RGBA32F"]
      Dep["Depth D32F"]
    end
    Dep --> Light
    Nrm --> Light
    Alb --> Light
    Rgh --> Light
    SB["Lights SSBO<br/>80 B/light"] --> Light["Lighting<br/>fullscreen QUAD"]
    Shd["Shadow atlases"] --> Light
    Light --> Out["Lighting RGBA32F"]
    Vel --> TAA["TAA"]
```

## 5. Как это сделано в IkigaiEngine

### 5.1 Раскладка G-buffer

Стадия `Geometry` пишет в фреймбуфер `Geometry` с текстурами `Velocity, Normals, Albedo, Roughness` и глубиной `Depth` (`assets/engine/renderPipeline/migrated.json:L666-L673`); все четыре цветовые цели имеют `PixelType: RGBA_FLOAT` в разрешении кадра (`assets/engine/renderPipeline/migrated.json:L6-L73`), глубина - `DEPTH32_FLOAT` (`assets/engine/renderPipeline/migrated.json:L74-L90`). `RGBA_FLOAT` на Vulkan - `eR32G32B32A32Sfloat` (`src/engine/renderModule/backends/vk/textureVk.cpp:L27`), на DX12 - `DXGI_FORMAT_R32G32B32A32_FLOAT` (`src/engine/renderModule/backends/dx12/textureDx12.cpp:L66`), на Metal - `MTLPixelFormatRGBA32Float` (`src/engine/renderModule/backends/metal/textureMetal.mm:L22`). То есть **каждая** цель - 16 байт на пиксель, \(b=68\) байт.

| Цель (location) | Что пишется | Источник |
|---|---|---|
| `Velocity` (0) | `xy` = `uv - previousUV - jitterDelta` (0 при невалидной истории); `z=0`, `w=1` | `assets/engine/shaders/render/portable/gbufferShared.frag.glsl:L63-L68` |
| `Normals` (1) | `xyz` - мировая нормаль (TBN при normal mapping), перевёрнутая у обратной грани; `w=1` | `assets/engine/shaders/render/portable/gbufferShared.frag.glsl:L43-L62` |
| `Albedo` (2) | `rgb` — линейный цвет карты, умноженный на коэффициент материала, `a` — metallic | `assets/engine/shaders/render/portable/gbufferShared.frag.glsl:L32-L41` `assets/engine/shaders/render/lib/pbrAlbedo.glsl:L4-L11` `assets/engine/shaders/render/portable/gbufferShared.frag.glsl:L59` |
| `Roughness` (3) | `r` - roughness (клэмп 0.04..1), `g` - AO, `b` - линейная view-глубина, `a` - `1 - transmission` | `assets/engine/shaders/render/portable/gbufferShared.frag.glsl:L60`, layered: `assets/engine/shaders/render/portable/gbufferLayeredBody.glsl:L57` |

Базовый вариант записывает параметры поверхности так. `assets/engine/shaders/render/portable/gbufferShared.frag.glsl:L60`

```glsl
RoughOut=vec4(clamp(GBUFFER_ROUGHNESS,0.04,1),1,-(engine_UBO.View*vec4(World,1)).z,1);
```

Базовый вариант пишет `AO=1` и `a=1`; настоящие AO и `1-transmission` пишет только layered-вариант. Отбрасывание по альфе: `if(albedo.a<0.5) discard` (`assets/engine/shaders/render/portable/gbufferShared.frag.glsl:L42`), то есть **в G-buffer попадает только непрозрачное** (порог 0.5, альфа-смешивания нет).

!!! info "Вывод"
    Из 17 float'ов на пиксель (4 цели по 4 канала + глубина) три - константы (`Velocity.zw` и `Normals.w`), а в базовом варианте константами ещё и `Roughness.g`, `Roughness.a`. Нормаль в 3 float'ах - 12 байт против 4 байт октаэдрической упаковки (раздел 3.3). Выбор «всё в RGBA32F» упрощает пайплайн (один формат на все цели, нет упаковки/распаковки, нет ограничений точности для скорости и HDR-albedo), но платит 3.4-кратной полосой пропускания против плотной раскладки. Для обучения это разумный компромисс; для мобильных GPU и Quest (tile-based) - заметная проблема.

В `Roughness.b` лежит линейная глубина. Например, `contactVisibility` читает её напрямую, а в паке `material_optics` она нужна для расчёта радиуса размытия и веса соседей. Удаление канала потребовало бы изменить эти потребители. `assets/engine/shaders/render/lib/contactVisibility.glsl:L24-L34` `assets_packs/material_optics/shaders/render/optics/diffusion.glsl:L23-L45`

### 5.2 Восстановление позиции и соглашения clip space

Шейдер освещения восстанавливает позицию так (`assets/engine/shaders/render/portable/lightingBody.glsl:L28-L32`):

```glsl
vec3 worldPosition(vec2 uv,float depth) {
uv.y=mix(uv.y,1-uv.y,engine_Frame.CameraParams.w);
vec4 h=engine_Frame.InvViewProjection*vec4(uv*2.0-1.0,mix(depth*2.0-1.0,depth,engine_Frame.CameraParams.z),1);
return h.xyz/max(abs(h.w),1e-6)*sign(h.w);
}
```

Это формула 3.2, а соглашения из таблицы переключаются **данными, а не `#ifdef`**: `CameraParams = (near, far, zeroToOne, zeroToOne)`, где `zeroToOne = 0` для OpenGL и `1` для остальных (`src/engine/renderModule/gameRenderer.cpp:L1081-L1082`). Компонента `.z` выбирает диапазон глубины (`mix(depth*2-1, depth, z)`), компонента `.w` - переворот V (`mix(uv.y, 1-uv.y, w)`). Один шейдер обслуживает все бэкенды; цена - две лишних `mix` на каждое восстановление. Деление на `h.w` защищено: `max(abs(h.w),1e-6)*sign(h.w)` - не даёт нуля, но сохраняет знак.

`InvViewProjection` строится из матрицы **с джиттером** (`projection = jitter * projection` перед `viewProjection`, `src/engine/renderModule/gameRenderer.cpp:L1057-L1067`), поэтому восстановленная позиция согласована с джиттерированной глубиной текущего кадра. Это важно: восстановление по несмещённой матрице давало бы позицию, сдвинутую на субпиксель, и ломало бы SSAO/SSR.

Небо определяется порогом глубины: `if(d>=0.999999) { Color=vec4(data_UBO.Background,1); return; }` (`assets/engine/shaders/render/portable/lightingBody.glsl:L76`). Значение `0.999999`, а не `1`, защищает от потери точности при сравнении float'ов.

!!! info "Вывод"
    Эффекты с одинаковой реконструкцией позиции имеют отдельные реализации функций. При изменении соглашений о глубине следует проверить каждый путь, включая GTAO. `assets/engine/shaders/render/portable/lightingBody.glsl:L28-L38` `assets/engine/shaders/render/portable/sss.frag.glsl:L25-L36` `assets/engine/shaders/render/portable/gtaoCommon.glsl:L14-L20`

### 5.3 Цикл по источникам

В базовом пресете массив источников лежит в `engine_Lights`. В шейдере `lightingBody.glsl` общий блок выбирает способ обхода при компиляции. `assets/engine/shaders/render/lib/rasterLights.glsl:L5-L8` `assets/engine/shaders/render/portable/lightingBody.glsl:L91-L98`

```glsl
#ifdef IKIGAI_CLUSTERED_LIGHTING
LightCursor cursor = clusterLights(p);
for (int i = nextLight(cursor); i >= 0; i = nextLight(cursor)) {
#else
for(int i=0;i<engine_Lights.lights.length();++i) {
#endif
Light light=engine_Lights.lights[i];
if(light.type==3 || light.type==4) {
```

Типы источников — 0 point, 1 directional, 2 spot, 3–4 ambient box/sphere и 6 rectangle. При включённом отсечении по фрустуму камера использует `updateLightsInFrustum`. Пустой массив получает запись `Inactive`. При профиле GL без SSBO применяется предел 64, с исключением для Metal. `src/engine/renderModule/light.h:L38-L48` `src/engine/renderModule/light.cpp:L45-L69` `src/engine/renderModule/gameRenderer.cpp:L992-L997` `src/engine/renderModule/gameRenderer.cpp:L2335-L2373`

Для полного обхода стоимость составляет \(O(P\cdot L_{visible})\). Для 100 видимых источников при 1080p это около \(2\cdot10^8\) итераций. В базовом варианте у point и spot нет отсечения по радиусу. Для прямоугольного света работает отдельная функция LTC с ограничением дальности. `assets/engine/shaders/render/portable/lightingBody.glsl:L109-L123` `assets/engine/shaders/render/lib/rectLight.glsl:L59-L77`

!!! info "Вывод"
    Пресет `clustered.json` включает GPU-маски для непрозрачных и прозрачных поверхностей. Для каждой ячейки заранее проверяются все источники, а при затенении перебираются только установленные биты. Подробный расчёт есть в [C3.10](clustered-lighting.md). `assets_packs/clustered_lighting/renderPipeline/clustered.json:L1-L15` `assets_packs/clustered_lighting/shaders/render/cluster/build.comp.glsl:L28-L46` `assets_packs/clustered_lighting/shaders/render/cluster/lookup.glsl:L26-L39`

### 5.4 Порядок стадий (`migrated.json`)

В `migrated.json` 36 стадий; для кадра с освещением существенны (`assets/engine/renderPipeline/migrated.json:L910-L1460`):

```mermaid
flowchart LR
    SH["DirectionalShadow<br/>SpotShadow<br/>PointShadow"] --> G["Geometry<br/>(G-buffer)"]
    G --> AO["GtaoDepth → GtaoRaw → GtaoFilter"]
    AO --> SSS["ScreenSpaceShadows 0.5x"]
    SSS --> L["Lighting"]
    L --> SSR["SSR 0.5x"]
    SSR --> SSGI["SSGI 0.5x"]
    SSGI --> C["Compose"]
    C --> T["Transparent<br/>(forward, в Composed)"]
    T --> E["volumetricLight, godRays,<br/>DoF, fog (выкл.)"]
    E --> TAA["TAA, SaveDepth"]
    TAA --> TM["MotionBlur, Bloom, Tonemap"]
    TM --> P["Present, GUI"]
```

Сначала отрисовываются тени, затем геометрия. Промежуточные цели `GtaoDepth` и `GtaoRaw` имеют масштаб 0.5. Фильтр пишет `AO` в полном разрешении. `ScreenShadow`, `Reflection` и `Indirect` остаются половинными. `assets/engine/renderPipeline/migrated.json:L187-L306` `assets/engine/renderPipeline/migrated.json:L910-L1112`

Выход `Lighting` и `Composed` - тоже `RGBA_FLOAT`, то есть цепочка HDR-целей кадра остаётся 32-битной (`assets/engine/renderPipeline/migrated.json:L255-L271` `assets/engine/renderPipeline/migrated.json:L305-L321`).

### 5.5 Прозрачность и MSAA

**Прозрачность.** G-buffer не умеет смешивание: одна запись на пиксель. В движке материал с `Blendable: true` попадает в очередь прозрачных (`src/engine/renderModule/sceneRenderData.cpp:L811-L814`). Очереди - `std::multimap` с ключом «расстояние до объекта»: непрозрачные сортируются `std::less` (front-to-back, ранний z-reject), прозрачные - `std::greater` (back-to-front) (`src/engine/renderModule/drawable.h:L49-L51`). Стадия `Transparent` (`"Draw": "TRANSPARENT_GEOMETRY"`) рисует их **после** `Compose` прямо в цель `Composed` с общим буфером глубины, материал `forwardTransparent.mat`: `DepthTest: true`, `DepthWriting: false`, `Blendable: true`. Фрагментный шейдер считает освещение **заново** в forward-стиле: тот же цикл и та же BRDF, но без SSAO и контактных теней (`assets/engine/shaders/render/portable/forwardTransparentBody.glsl:L74-L120`). Ограничения:

- сортировка по объекту, а не по треугольнику: пересекающиеся прозрачные меши и один меш, обращённый к себе (стекло с внутренними гранями), дают артефакты;
- прозрачность не получает SSR/SSGI/volumetric-вклад, так как они уже скомпонованы в `Composed`;
- штатные варианты lighting и transparent используют общие исходники для полного и кластерного обхода. Отдельные шейдеры для cube и окружения требуют собственной проверки при правке BRDF. `assets_packs/clustered_lighting/shaders/render/cluster/lighting.frag.glsl:L1-L3` `assets_packs/clustered_lighting/shaders/render/cluster/transparent.frag.glsl:L1-L3`

Альтернативные пути (depth peeling `streamedPeel*`, `streamedTransparentCompose2/4`) принадлежат «streamed» семейству пайплайнов и здесь не разбираются.

**MSAA.** Аппаратный MSAA в deferred требует хранить \(S\) субсэмплов для каждой цели G-buffer'а (\(S\) = 4 умножает \(b\) на 4) и шейдинга по субсэмплам на рёбрах. В движке драйверный флаг есть - `DriverInterface::setMSAA` (`src/engine/renderModule/backends/interface/driverInterface.h:L523`) - но в Vulkan-драйвере он только записывается в поле `mMSAA` (`src/engine/renderModule/backends/vk/driverVk.cpp:L2903-L2905`), а при создании pipeline число сэмплов жёстко `e1` (`src/engine/renderModule/backends/vk/driverVk.cpp:L1412`).

!!! info "Вывод"
    Движок отказался от MSAA в пользу пост-сглаживания: временного (TAA, `taa.frag.glsl`, джиттер Halton(2,3) с числом фаз `max(8, ceil(8*ratio²))`: `src/engine/renderModule/gameRenderer.cpp:L1057-L1063`) и FXAA. Это стандартный выбор для deferred: TAA сглаживает и геометрические рёбра, и шейдинг, и работает на одном сэмпле на пиксель. Цена - размытие и призрачность на движении (см. [C3.6 TAA](taa.md)) и мерцание тонких структур.

## 6. Стоимость

- **Проход геометрии:** запись 68 байт на пиксель (141 МБ на 1080p, 564 МБ на 4K) плюс чтение текстур материала. Overdraw здесь стоит только запись MRT, а не освещение.
- **Проход освещения:** на пиксель читаются глубина (4 Б), нормаль, albedo и roughness (по 16 Б), полноразмерное AO и ScreenShadow половинного разрешения (по 16 Б на тексель) - порядка 84 байт/пиксель до учёта кэша, плюс карты теней. ALU: \(L_{visible}\) итераций по 60-90 операций плюс выборки теней. Для spot и point в атласе требуется по девять сравнений, для каскадного PCSS — до 24 на каскад.
- **Эффекты на G-buffer.** GTAO по умолчанию делает до 32 шагов на пиксель половинного разрешения и фильтрует результат в полном размере. SSR — до 64 шагов, SSGI — 16 выборок, contact shadows — 24 шага. `assets/engine/materials/render/portable/gtao.mat:L8-L13` `assets/engine/shaders/render/portable/gtao.frag.glsl:L52-L68` `assets/engine/shaders/render/portable/ssr.frag.glsl:L31-L47` `assets/engine/shaders/render/portable/ssgi.frag.glsl:L30-L45` `assets/engine/shaders/render/portable/sss.frag.glsl:L44-L50`
- **Память целей:** G-buffer + `Lighting` + `Composed` + TAA-история в RGBA32F: на 1080p каждая цель 33 МБ, то есть только цели кадра занимают сотни мегабайт.
- **Что движок измеряет:** каждая стадия оборачивается в GPU-таймер с именем стадии (`mGpuProfiler.measure(stage->mName)`, `src/engine/renderModule/gameRenderer.cpp:L1444`), включение и снимок - `enableGpuProfiling`, `gpuProfile` (`src/engine/renderModule/gameRenderer.cpp:L3364-L3372`). Готовых цифр по `Geometry` и `Lighting` в документации нет; их получает упражнение 3.

## 7. Альтернативы и современная практика

- **Tiled deferred.** Экран делится на плитки (например, \(16\times16\)); compute-шейдер строит для каждой плитки список источников по min/max глубине плитки; пиксель перебирает список плитки. Ранний пример - J. Andersson, «Parallel Graphics in Frostbite - Current & Future», SIGGRAPH 2009 course «Beyond Programmable Shading».
- **Forward+.** Та же плитка, но шейдинг в forward-проходе, что снимает проблемы G-buffer'а и прозрачности: T. Harada, J. McKee, J. Yang, «Forward+: Bringing Deferred Lighting to the Next Level», Eurographics 2012 (short papers).
- **Clustered shading.** Добавляет к плитке деление по глубине на логарифмические срезы (3D-ячейки), так что ячейка не собирает источники из всего диапазона глубин плитки: O. Olsson, M. Billeter, U. Assarsson, «Clustered Deferred and Forward Shading», High Performance Graphics 2012.
- **Visibility buffer.** Пишется только ID треугольника и барицентры, материал вычисляется в экранном проходе; резко снижает полосу пропускания и overdraw материала: C. Burns, W. Hunt, «The Visibility Buffer: A Cache-Friendly Approach to Deferred Shading», JCGT 2(2), 2013. Виртуальная геометрия движка идёт этим путём ([C5.7](../c5-virtual-geometry/visibility-buffer.md)).
- **Light pre-pass.** W. Engel, «Designing a Renderer for Multiple Lights: The Light Pre-Pass Renderer», ShaderX7, 2009: тоньше G-buffer, но два прохода геометрии.
- **MSAA в deferred.** Хранение субсэмплов и пиксельная/сэмпловая маска шейдинга: N. Thibieroz, «Deferred Shading with Multisampling Anti-Aliasing in DirectX 10», ShaderX7, 2009. Практика после 2014 - TAA: B. Karis, «High Quality Temporal Supersampling», SIGGRAPH 2014 course «Advances in Real-Time Rendering».
- **Прозрачность.** Взвешенный OIT: M. McGuire, L. Bavoil, «Weighted Blended Order-Independent Transparency», JCGT, 2013; per-pixel linked lists и depth peeling - точнее, но дороже.
- **Мобильные GPU.** Tile-based deferred rendering хранит G-buffer в быстрой tile memory (Vulkan subpasses, pixel local storage), поэтому полоса не так критична; но RGBA32F x4 не помещается в tile memory - потребуется компактная упаковка.
- **Точность глубины.** Reversed-Z с float-буфером выравнивает распределение точности по диапазону: стандарт для современных движков (см. также обсуждение в [C0.2](../c0-math/projections.md)). Судя по проверке неба `d>=0.999999`, в движке используется стандартный (не reversed) Z, где \(d\) растёт к far.

## 8. Упражнения

1. **Бюджет полосы.** Для 1440p при 60 FPS посчитайте на бумаге запись G-buffer'а движка (68 Б/пиксель) и упакованной раскладки (20 Б/пиксель). Какая доля пропускной способности GPU (возьмите 500 ГБ/с) уходит только на запись? Добавьте чтение в проходе освещения (84 Б/пиксель) и 3 дополнительных чтения эффектов.
2. **Восстановление позиции.** Возьмите \(n=0.1\), \(f=500\), \(\varphi=60^\circ\). Для пикселя в углу экрана 16:9 с \(d=0.998\) найдите \(\zeta\) по формуле 3.2 и сравните с шаговой точностью float32 вблизи \(d=0.998\) (шаг около \(6\cdot10^{-8}\)): какая ошибка по \(\zeta\) получится? Затем повторите для reversed-Z, где \(d'=1-d\).
3. **Стоимость цикла по источникам (эксперимент).** Через локальный скрипт или сцену в `testModule/` (без правок движка) создайте сцену с 1, 8, 32, 128 точечными источниками с большим радиусом и снимите время стадии `Lighting` через `enableGpuProfiling(true)` и `gpuProfile()`. Подтвердите линейность \(O(P\cdot L)\). В базовом пресете уменьшите радиусы так, чтобы источник перекрывал малую часть экрана, и проверьте, что время почти не упало (у point нет отбора по радиусу). Повторите опыт с кластерным пресетом и включите в сумму время `ClusteredLighting`.
4. **Дизайн.** Предложите минимальное изменение раскладки G-buffer'а, которое освобождает четыре float'а (подсказка: `Velocity.zw`, `Normals.w`, `Roughness.b`). Учтите каналы декалей, lightmap и линейную глубину. Что именно придётся изменить в шейдерах `gbuffer*`, `ssr`, `ssao`, `taa`, и какие файлы в `assets_packs/` читают те же цели? Не вносите изменения - составьте список зависимостей.

## См. также

- Engine: [Освещение и тени](../../engine/rendering/lighting-shadows-post.md), [Пайплайн JSON](../../engine/rendering/pipeline-json.md), [Render graph](../../engine/rendering/render-graph.md), [Постобработка](../../engine/rendering/post-processing.md), [Culling](../../engine/rendering/culling.md), [Материалы](../../engine/rendering/materials.md)
- Вики: `docs/wiki/entities/deferred-lighting.md`
- Уроки: [C3.1 PBR](pbr.md), [C3.3 Shadow mapping](shadow-mapping.md), [C3.4 SSAO, SSR, SSGI](ssao-ssr-ssgi.md), [C3.6 TAA](taa.md), [C0.2 Проекции](../c0-math/projections.md), [C5.7 Visibility buffer](../c5-virtual-geometry/visibility-buffer.md) · [C3.10 Кластерное освещение](clustered-lighting.md)
