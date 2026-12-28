---
title: "C5.7 Visibility buffer"
description: "Чем visibility buffer отличается от G-buffer, как по идентификатору (draw, primitive) восстанавливаются перспективно-корректные барицентрики и UV-градиенты и сколько стоит resolve по материалам"
verified_at: c5ac025c
---

# C5.7 Visibility buffer

Урок опирается на [C5.4 Построение cluster LOD DAG](cluster-dag-build.md) (откуда берутся кластеры) и [C5.2 GPU culling и indirect draw](gpu-culling-indirect.md) (откуда берётся запись `VgDraw`). Справочное описание: [Рантайм VG](../../engine/rendering/virtual-geometry-runtime.md) (раздел 4.6) и [обзор](../../engine/rendering/virtual-geometry.md).

Предпосылки: C0.2 (проекции и clip space), C3.2 (deferred shading).

## 1. Задача

Классический deferred shading записывает в G-buffer все поверхностные свойства (нормаль, альбедо, шероховатость, скорость) **для каждого фрагмента, прошедшего тест глубины**, даже если позже его перекроет другой. В движке G-buffer — четыре цели `RGBA_FLOAT`, то есть `R32G32B32A32_SFLOAT` по 16 байт (`assets_packs/virtual_geometry/renderPipeline/vg-visibility-resident.json:L614-L620` и таблица форматов `src/engine/renderModule/backends/vk/driverVk.cpp:L133`): 64 байта на пиксель плюс 4 байта глубины. Кроме того, при микротреугольниках фрагментный шейдер запускается для 2×2 квадов (урок C5.8), и тяжёлый шейдер материала становится узким местом.

Visibility buffer решает обе проблемы разделением: при растеризации записывается **только идентификатор** видимого треугольника, а все свойства поверхности вычисляются позже, один раз на пиксель, по этому идентификатору.

В IkigaiEngine это опциональный режим (`VisibilityBuffers = true` у компонента): пара стадий `VgVisibility` (запись идентификаторов) и `VgResolve` (восстановление G-buffer).

## 2. Базовые понятия

- **Visibility buffer (V-buffer)** — текстура целых чисел, в каждом пикселе идентификатор «какой треугольник какого объекта виден». В движке `RG32_INT`: два 32-битных значения `(draw, primitive)` (`src/engine/renderModule/backends/vk/driverVk.cpp:L139`).
- **Запись отрисовки (`VgDraw`)** — `uvec4 {instance, cluster, lod, group}` на каждую команду отрисовки кластера (`assets_packs/virtual_geometry/shaders/virtualGeometry/vgClusterCullPass.glsl:L203-L215`). Индекс записи («draw») — первая половина идентификатора.
- **`gl_PrimitiveID`** — номер треугольника **в пределах команды** отрисовки (сбрасывается на каждой команде). Так как команда — один кластер до 128 треугольников, это номер треугольника внутри кластера (вторая половина идентификатора).
- **Resolve** — проход, который читает идентификатор, заново загружает три вершины треугольника, восстанавливает барицентрики и считает свойства поверхности.
- **Bin материала** — партия draw-записей с одним ассетом, слотом и материалом (`BatchKey`: `src/engine/renderModule/virtualGeometry/virtualGeometryRenderer.cpp:L782-L797`). Resolve запускается отдельно для каждого bin.
- **textureGrad** — выборка текстуры с явными градиентами UV. Нужна потому, что соседние пиксели полноэкранного прохода могут принадлежать разным треугольникам, и аппаратные производные ошибочны.

!!! abstract "Теория"
    Исходная схема: C. Burns, W. Hunt, «The Visibility Buffer: A Cache Friendly Approach to Deferred Shading», Journal of Computer Graphics Techniques 2(2), 2013. Идея оформлена как замена G-buffer на буфер идентификаторов треугольников с последующим вычислением атрибутов. Связанная работа: C. Schied, C. Dachsbacher, «Deferred Attribute Interpolation for Memory-Efficient Deferred Shading», HPG 2015 (хранят ID и интерполируют атрибуты позже; в статье выведены и аналитические производные барицентриков). В Nanite (Karis, Stubbe, Wihlidal, SIGGRAPH 2021) V-buffer — основной формат: 64 бита на пиксель, из них глубина и идентификатор кластера с индексом треугольника; материалы обрабатываются отдельно по пикселям.

## 3. Математика

### 3.1 От clip space к экрану

Вершина \(i\) в clip space: \(C_i = (x_i, y_i, z_i, W_i)\). Экранная позиция \(s_i = (x_i/W_i,\; y_i/W_i)\), затем отображение NDC → пиксели. Для точки \(P\) внутри треугольника в мировом пространстве \(P = \sum_i b_i P_i\), \(b_i \ge 0\), \(\sum b_i = 1\) (**барицентрики в 3D**). Преобразование в clip space линейно (однородные координаты), поэтому \(C(P) = \sum_i b_i C_i\), и \(W_P = \sum_i b_i W_i\).

### 3.2 Перспективно-корректные барицентрики

Экранная позиция точки: \(s = \dfrac{\sum_i b_i x_i}{\sum_i b_i W_i} = \dfrac{\sum_i b_i W_i\, s_i}{\sum_j b_j W_j}\). Введём

\[
\lambda_i = \frac{b_i W_i}{\sum_j b_j W_j},\qquad \sum_i \lambda_i = 1,\qquad s = \sum_i \lambda_i\, s_i .
\]

Значит, \(\lambda_i\) — **обычные барицентрики пикселя в двумерном треугольнике** \((s_0, s_1, s_2)\); их находит решение линейной системы (раздел 4). Обратный переход: \(b_i = \lambda_i K / W_i\), где \(K = \sum_j b_j W_j = W_P\); из \(\sum b_i = 1\) получается

\[
b_i = \frac{\lambda_i / W_i}{\sum_j \lambda_j / W_j},\qquad D \equiv \sum_j \frac{\lambda_j}{W_j} = \frac{1}{W_P}.
\]

Это и есть формула «\(\lambda_i/W_i\) делить на сумму». Побочный результат: \(D = 1/W_P\) — обратная величина clip-\(w\) в данной точке; для видимой точки \(D > 0\), и шейдер проверяет `denominator > 0`.

**Численный пример.** Ребро с \(W_0 = 1\) (близко) и \(W_1 = 3\) (далеко). Середина ребра на экране, \(\lambda = (\tfrac12, \tfrac12)\): \(D = \tfrac12\cdot 1 + \tfrac12\cdot\tfrac13 = \tfrac23\), \(b_0 = \tfrac12/\tfrac23 = 0.75\), \(b_1 = 0.25\). Середина на экране соответствует точке на 25% пути в 3D к дальнему концу: ближняя половина занимает больше пикселей. Проверка: \(W_P = 0.75\cdot 1 + 0.25\cdot 3 = 1.5 = 1/D\).

**Условие применимости.** Вывод требует только \(W_i \neq 0\), а не \(W_i > 0\): гомография «плоскость треугольника → экран» корректна и тогда, когда вершина за камерой. Это важно, потому что resolve работает с **исходными** вершинами, а аппаратный растеризатор до этого мог обрезать треугольник по near-плоскости.

### 3.3 Решение для \(\lambda\) через рёберные функции

Пусть \(e_1 = s_1 - s_0\), \(e_2 = s_2 - s_0\), \(o = p - s_0\), \(p\) — центр пикселя. Из \(p - s_0 = \lambda_1 e_1 + \lambda_2 e_2\), по правилу Крамера с \(\Delta = e_1 \times e_2\) (2D-векторное произведение \(a \times b = a_x b_y - a_y b_x\)):

\[
\lambda_1 = \frac{o \times e_2}{\Delta},\qquad \lambda_2 = \frac{e_1 \times o}{\Delta},\qquad \lambda_0 = 1 - \lambda_1 - \lambda_2 .
\]

Производные по пикселю линейны, потому что \(o\) линейно по \(p\): \(\partial\lambda_1/\partial x = e_{2y}/\Delta\), \(\partial\lambda_1/\partial y = -e_{2x}/\Delta\), \(\partial\lambda_2/\partial x = -e_{1y}/\Delta\), \(\partial\lambda_2/\partial y = e_{1x}/\Delta\), \(\partial\lambda_0 = -\partial\lambda_1 - \partial\lambda_2\).

### 3.4 Градиенты UV

Пусть \(q_i = 1/W_i\), \(N = \sum_i \lambda_i q_i\, uv_i\), \(D = \sum_i \lambda_i q_i\), \(uv = N/D\). Производная частного:

\[
\frac{\partial\, uv}{\partial x} = \frac{\partial_x N\, D - N\, \partial_x D}{D^2}
= \frac{\sum_i \partial_x\lambda_i\; q_i \,(uv_i - uv)}{D},
\]

потому что \(\partial_x N = \sum \partial_x\lambda_i\, q_i\, uv_i\), \(\partial_x D = \sum \partial_x \lambda_i\, q_i\), а \(N/D = uv\). Аналогично для \(y\). Для выбора уровня mip нужны именно эти два вектора: \(\text{LOD} = \log_2 \max(\lVert \partial_x (uv\cdot n_{tex})\rVert,\ \lVert \partial_y (uv\cdot n_{tex})\rVert)\), где \(n_{tex}\) — размер текстуры.

### 3.5 Модель трафика памяти

Пусть \(N_{px}\) — число пикселей, \(o\) — среднее число записей с прошедшей проверкой глубины на пиксель (overdraw), \(B_g = 64\) Б — цели G-buffer, \(B_v = 8\) Б — `RG32_INT`, \(K\) — число bin материалов. Запись:

\[
W_{G} = N_{px}\, o\, B_g,\qquad
W_{V} = N_{px}\,(o\, B_v + B_g),
\]

в V-варианте \(B_g\) записывается один раз (resolve), а чтение идентификаторов стоит \(K\, N_{px} B_v\), так как каждый bin — полноэкранный проход. V-вариант выигрывает по записи, если \(o B_g > o B_v + B_g\), то есть \(o > B_g/(B_g - B_v) = 64/56 \approx 1.14\). Учитывая чтение, \(o^* = (B_g + K B_v)/(B_g - B_v)\); при \(K = 10\): \(o^* \approx 2.6\). При 1920×1080 (\(N_{px} \approx 2.07\cdot 10^6\)): \(B_g\) на слой — 133 МБ, \(B_v\) — 16.6 МБ.

!!! info "Вывод"
    Выигрыш по трафику зависит от overdraw и числа bin материалов. Пока в движке resolve повторяет чтение идентификатора для каждого bin, при большом \(K\) выгода исчезает. Модель считает только запись/чтение целей; не включает чтение вершин в resolve и стоимость геометрического прохода. Реальные замеры в репозитории отсутствуют.

## 4. Алгоритм по шагам

```text
pass 1 (VgVisibility):                 # цель RG32_INT очищена в (-1, -1)
  для каждой команды отрисовки кластера (индекс draw):
    vertex: clip = ViewProj * World[instance(draw)] * position
    fragment: out = (draw, gl_PrimitiveID)
pass 2 (VgResolve), для каждого bin (draw ∈ [first, first+count)):
  fullscreen triangle; для каждого пикселя:
    (draw, prim) = texelFetch(ids)
    если draw вне диапазона bin или < 0 → discard
    cluster = draws[draw].cluster; idx = cluster.IndexOffset + prim*3
    для i в 0..2: загрузить вершину, clip_i = Proj*View*World*pos
    s_i = пиксельная позиция clip_i; λ из рёберных функций
    D = Σ λ_i/W_i; если D ≤ 0 → discard
    b = (λ/W) / D
    uv, нормаль (TBN), мировая позиция, скорость = Σ b_i · атрибут_i
    градиенты UV (§3.4)
    textureGrad(...) → G-buffer (4 цели)
```

```mermaid
flowchart LR
    cull["Отбор кластеров<br/>(CPU при visibility)"] --> v["VgVisibility<br/>RG32_INT + Depth"]
    v --> ids[("ids: draw, prim")]
    ids --> r0["Resolve bin 0<br/>fullscreen"]
    ids --> r1["Resolve bin 1<br/>fullscreen"]
    ids --> rN["Resolve bin K<br/>fullscreen"]
    r0 --> g["G-buffer:<br/>Velocity, Normals, Albedo, Roughness"]
    r1 --> g
    rN --> g
    g --> light["Освещение<br/>(без изменений)"]
```

## 5. Как это сделано в IkigaiEngine

### 5.1 Что должно выполняться для режима

Пара стадий `VgVisibility`+`VgResolve` идёт сразу после `Geometry`; текстура `VgVisibilityIds` имеет формат `RG32_INT` (`assets_packs/virtual_geometry/renderPipeline/vg-visibility-resident.json:L614-L620`, стадии `:L940-L956`). Перед проходом цель очищается целым значением `-1` (`src/engine/renderModule/gameRenderer.cpp:L1065`), поэтому «нет геометрии» — `draw < 0`. Необходим `FragmentPrimitiveId` (на Vulkan — возможность `geometryShader`: `src/engine/renderModule/backends/vk/gpuDrivenVk.cpp:L82`). Совместимость: нет стриминга, `FreezeLod`, отладки; выбор кластеров уходит на CPU, а GPU-отбор и HZB не работают (`virtualGeometryRenderer.cpp:L634-L639`, см. матрицу в [обзоре](../../engine/rendering/virtual-geometry.md)).

!!! bug "Подозрение"
    Допуск материала в visibility (`SupportsVisibilityMaterial`, `src/engine/renderModule/virtualGeometry/virtualGeometryRenderer.cpp:L39-L63`) **отвергает** материал, у которого `u_AlbedoMap` или `u_DiffuseMap` задан непустой текстурой (`if (!texture || *texture) return false`: `:L46-L52`), и материал с альфой альбедо меньше 0.5. То есть режим принимает только материалы без текстуры альбедо. Resolve-шейдер содержит `textureGrad` и аналитические градиенты (`assets_packs/virtual_geometry/shaders/virtualGeometry/vgResolve.frag.glsl:L113-L128`), но при таком допуске они выполняются с пустой текстурой (`mResolveMaterial->bind(bindings.EmptyTexture, true)`: `virtualGeometryRenderer.cpp:L1143`). Вывод по коду: градиенты UV в текущей конфигурации реальным текстурам не служат; нужен тест, подтверждающий, что ограничение намеренное, а не недоработка.

### 5.2 Проход идентификаторов

Вершинный шейдер читает только позицию и индекс записи (`vgVisibility.vert.glsl:L13-L20`); индекс приходит как атрибут уровня экземпляра (instance-rate), а не `gl_DrawID`, потому что на DX12 `SV_InstanceID` не учитывает `StartInstanceLocation` (`assets_packs/virtual_geometry/shaders/virtualGeometry/vgGBuffer.vert.glsl:L2-L5`). Позиция и произведение матриц помечены `precise` (`vgVisibility.vert.glsl:L16-L18`); вероятно, чтобы результат не зависел от переупорядочивания операций компилятором, как в шейдере классификации software raster (C5.8). Для `vgGBuffer.vert.glsl` модификатора `precise` нет, так что побитовое равенство глубины с G-buffer-путём не обосновано кодом. Фрагментный шейдер записывает идентификатор (`vgVisibility.frag.glsl:L1-L7`):

```glsl
layout(location=0) flat in int VisibilityDraw;
layout(location=0) out ivec2 VisibilityId;

void main() {
    VisibilityId = ivec2(VisibilityDraw, gl_PrimitiveID);
}
```

Шейдер материала не участвует вообще: каждый фрагмент стоит одну запись 8 байт.

### 5.3 Resolve: барицентрики и градиенты

Resolve — полноэкранный треугольник на каждый bin (`virtualGeometryRenderer.cpp:L1128-L1160`); диапазон draw-записей bin задаётся `uvec4 {FirstDraw, DrawCount}` (`:L1146`), и тест сводится к двум сравнениям (`vgResolve.frag.glsl:L80-L84`). Реализация §3.3 (`vgResolve.frag.glsl:L100-L111`):

```glsl
vec2 edge1 = pixel[1] - pixel[0];
vec2 edge2 = pixel[2] - pixel[0];
vec2 offset = gl_FragCoord.xy - pixel[0];
float determinant = cross2(edge1, edge2);
if (abs(determinant) < 1e-8) discard;
float lambda1 = cross2(offset, edge2) / determinant;
float lambda2 = cross2(edge1, offset) / determinant;
vec3 lambda = vec3(1.0 - lambda1 - lambda2, lambda1, lambda2);
vec3 reciprocalW = 1.0 / vec3(clip[0].w, clip[1].w, clip[2].w);
float denominator = dot(lambda, reciprocalW);
if (!(denominator > 0.0)) discard;
vec3 weights = lambda * reciprocalW / denominator;
```

Совпадение с выводом: `denominator` равен \(D = 1/W_P\), `weights` — \(b_i\). Градиенты (§3.4, `:L116-L123`):

```glsl
vec3 dx = vec3(edge1.y - edge2.y, edge2.y, -edge1.y) / determinant;
vec3 dy = vec3(edge2.x - edge1.x, -edge2.x, edge1.x) / determinant;
vec2 gradientX = vec2(0.0), gradientY = vec2(0.0);
for (uint i = 0; i < 3u; ++i) {
    vec2 term = reciprocalW[i] * (vertices[i].UV - uv) / denominator;
    gradientX += dx[i] * term;
    gradientY += dy[i] * term;
}
```

`dx` и `dy` — векторы \((\partial_x\lambda_0, \partial_x\lambda_1, \partial_x\lambda_2)\) из §3.3, а `term` — множитель \(q_i(uv_i - uv)/D\) из §3.4. Результат умножается на `u_TextureTiling` (`:L124-L125`) и идёт в `textureGrad` (`:L128`). Выходы пишутся в тот же формат G-buffer, что и `vgGBuffer.frag`: `Velocity`, `Normals`, `Albedo`, `Roughness` (`:L138-L141`), скорость вычисляется интерполяцией предыдущих clip-координат (`:L132-L136`).

!!! info "Вывод"
    В отличие от учебной реализации, где аппаратные производные берутся из квада, здесь градиенты считаются аналитически, поскольку resolve — полноэкранный проход, а соседние пиксели могут принадлежать разным треугольникам и разным bin. Это единственный честный способ получить корректный mip при visibility-подходе без аппаратных производных на примитив.

### 5.4 Что не так, как в книге

| Что | Учебная схема | IkigaiEngine |
|---|---|---|
| Идентификатор | один 32-битный `draw+triangle` | два `int32`, 8 байт |
| Материалы | bindless/ветвление по ID материала | отдельный полноэкранный проход на bin |
| Копия вершин | читается тот же буфер геометрии | отдельные `ResolveVertices/ResolveIndices` с флагом `VisibilityBuffers` |
| Выбор кластеров | на GPU | на CPU (visibility отключает GPU-отбор) |
| Текстуры | произвольные | только без текстуры альбедо (§5.1) |
| Глубина | из V-прохода | resolve глубину не пишет (`resetDepth`: `virtualGeometryRenderer.cpp:L1133`) |

## 6. Стоимость

**Трафик (оценка по §3.5).** 1920×1080: запись V-прохода \(o\cdot 16.6\) МБ вместо \(o\cdot 133\) МБ; resolve один раз пишет 133 МБ и читает 16.6 МБ на bin. Счётчик `ResolveBins` доступен в статистике (`virtualGeometryRenderer.h`, поле `ResolveBins`), значений нет.

**ALU resolve.** На пиксель: три вершины по 7 слов, три произведения матриц `Projection*View*World` и `PreviousViewProjection*PreviousWorld` в цикле, `textureGrad`. Выражения `engine_UBO.Projection * engine_UBO.View * world[i]` и `PreviousViewProjection * PreviousWorld * local` левоассоциативны: произведение двух матриц считается первым и (кроме случая, когда компилятор вынесет uniform-часть) повторяется на каждом пикселе. Это порядка сотни умножений-сложений на вершину.

!!! warning "Не подтверждено"
    Вынесет ли драйвер `Projection*View` из пиксельного цикла, не проверено, и измерений resolve нет; в `testModule/` нет тестов VG. Оценка порядка сотен FMA на пиксель — арифметика по тексту шейдера, а не замер.

**Память.** Копии вершин и индексов для resolve (`uint32[7*N]` и `uint32[]`) создаются при `VisibilityBuffers` (`src/engine/renderModule/virtualGeometry/virtualMeshAsset.cpp:L216-L224`), то есть геометрия хранится дважды (плюс CPU-копия).

**Кэш.** Идентификаторы читаются `texelFetch` по тем же координатам в каждом bin, что хорошо для кэша, но сам полноэкранный проход имеет фиксированную цену по числу пикселей, даже если у bin всего несколько пикселей на экране.

## 7. Альтернативы и современная практика

!!! abstract "Теория"
    - **Классический V-buffer** (Burns, Hunt 2013): один идентификатор на пиксель и единый «подвижный» шейдер материала либо загрузка параметров по материалу. Достоинство — устойчивость к микротреугольникам и малый трафик.
    - **Deferred Attribute Interpolation** (Schied, Dachsbacher 2015): тоже хранит идентификатор, интерполяцию делает в шейдере освещения.
    - **Nanite.** V-buffer 64 бита (глубина и идентификатор кластера/треугольника), материал пикселя определяется отдельно и обрабатывается группами; такой подход избегает полноэкранного прохода на каждый материал за счёт классификации тайлов и теста глубины (Karis et al. 2021).
    - **Mesh shaders + V-buffer.** Мелкие кластеры идут напрямую в растеризатор без индексных буферов; идентификатор остаётся тем же.
    - **MSAA.** Требует идентификатор на сэмпл и усреднения; движок не использует MSAA в этом режиме.
    - **Классический G-buffer.** Остаётся оправданным при большом числе материалов и малой геометрической сложности: нет трафика на идентификаторы и перечитывания вершин.

Практический вывод для движка: visibility-подход окупается, когда фрагментный шейдер материала дорог, а геометрия мелкая. В текущей реализации основное ограничение — число bin (полноэкранный проход на каждый) и отсутствие текстур.

## 8. Упражнения

1. **Барицентрики на бумаге.** Треугольник с \(W = (1, 2, 4)\), экранными вершинами \((0,0)\), \((8,0)\), \((0,8)\). Для пикселя \((2, 2)\) найдите \(\lambda\), \(D\), \(b\), \(W_P\). Сравните \(b\) с «аффинными» барицентриками \(\lambda\). Проверьте, что \(W_P = \sum b_i W_i = 1/D\).
2. **Градиенты численно.** Во временном тесте в `testModule/` реализуйте на CPU формулы §3.3–§3.4 и сравните аналитические градиенты UV с центральными разностями \((uv(x+\varepsilon,y) - uv(x-\varepsilon,y))/(2\varepsilon)\) на случайных треугольниках с разными \(W\). Определите, при каких \(W\) относительная ошибка растёт.
3. **Точка безубыточности.** Выведите \(o^*\) из §3.5 для 4K и \(K = 4, 16, 40\). Какой параметр сильнее влияет на \(o^*\)? Обсудите, почему \(B_g = 64\) Б (формат `RGBA_FLOAT`), и как изменится \(o^*\) при \(B_g = 16\) Б.
4. **Текстуры в visibility.** Предложите, не меняя движок, как расширить допуск материала так, чтобы resolve работал с текстурой альбедо: что потребуется (массив текстур, индекс в draw-записи, bindless), и к каким изменениям `SupportsVisibilityMaterial` и bin-схемы это приведёт.
5. *(Дополнительно)* Покажите, что \(D = 1/W_P\) остаётся верно для вершины за камерой (\(W_i < 0\)), и что при \(W_i = 0\) формулы вырождаются. Определите, чем должен закончиться resolve в этом случае (подсказка: условия `abs(determinant) < 1e-8` и `denominator > 0`).

## См. также

- Engine: [Рантайм VG](../../engine/rendering/virtual-geometry-runtime.md), [Virtual geometry](../../engine/rendering/virtual-geometry.md), [Стриминг](../../engine/rendering/virtual-geometry-streaming.md).
- Уроки: [C5.2 GPU culling и indirect draw](gpu-culling-indirect.md), [C5.6 Streaming страниц](streaming.md), [C5.8 Программная растеризация](software-raster.md), [C3.2 Deferred shading](../c3-shading/deferred.md), [C0.2 Проекции](../c0-math/projections.md).
- Вики: [[virtual-geometry-runtime]].
