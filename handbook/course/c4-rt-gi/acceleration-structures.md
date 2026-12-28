---
title: "C4.1 Acceleration structures и трассировка лучей"
description: "BVH и SAH, BLAS/TLAS, refit против rebuild, ray query и ray-tracing pipeline с shader binding table, вывод Möller-Trumbore, выгрузка сцены и скиннинг RT-геометрии в Vulkan KHR и DX12 DXR"
verified_at: ebeca4c9
---

# C4.1 Acceleration structures и трассировка лучей

Этот урок открывает модуль C4. Дальше по модулю лучи используются для теней, AO, отражений и GI (C4.2, C4.3). Здесь разберём то, без чего ни один луч не стартует: структуру данных, которая отвечает на вопрос «какой треугольник луч встретит первым», и слой движка, который эту структуру строит и обновляет каждый кадр. Справочные описания лежат на страницах [GI и ray tracing](../../engine/rendering/gi-raytracing.md), [Vulkan](../../engine/rendering/backend-vulkan.md) и [DX12](../../engine/rendering/backend-dx12.md).

Предпосылки: C0.1 (векторы и матрицы 3x4), C2.1 (конвейер GPU), C2.3 (барьеры), C2.4 (дескрипторы).

## 1. Задача

Растеризация идёт от примитивов к пикселям: для каждого треугольника ищем покрытые пиксели. Трассировка идёт наоборот: для каждого луча нужен ближайший треугольник. Без индекса это перебор всех треугольников.

Оценим порядок. Эффект с 4 лучами на пиксель при \(1920\times1080=2\,073\,600\) пикселей даёт \(8\,294\,400\) лучей. Для сцены в \(10^6\) треугольников наивный перебор требует около \(8\cdot10^{12}\) тестов «луч-треугольник» на **один** эффект и один кадр. Видеокарта выполняет порядка \(10^9\)-\(10^{10}\) таких тестов в секунду (оценка порядка величины, не замер), так что перебор не годится ни при какой оптимизации. Нужна иерархия, которая отбрасывает целые группы треугольников одним тестом, то есть логарифмический поиск вместо линейного.

В IkigaiEngine аппаратная трассировка обслуживает четыре потребителя, и все они читают **один** набор структур:

- тени и AO через `rayQueryEXT` в compute-шейдере (`visibility.comp`, C4.2);
- отражения и GI-лучи через RT pipeline с raygen/closest-hit/miss (`hybrid.rgen`, C4.2);
- DDGI-зонды через тот же pipeline (`ddgi.rgen`, C4.3);
- ray query внутри цепочки screen probes (`SPRayQueryTrace`, C4.4, в поставляемом пайплайне не включён).

Задача слоя `gameRayTracing`: каждый кадр превратить видимую геометрию сцены в TLAS, дать шейдерам таблицу треугольников (нормали, UV, материал в точке попадания) и сообщить конвейеру истории, что изменилось.

## 2. Базовые понятия

- **Ограничивающий параллелепипед (AABB)** — три интервала \([\min_k,\max_k]\), \(k\in\{x,y,z\}\). Пересечение луча с ним дёшево (§3.1).
- **BVH (bounding volume hierarchy)** — дерево, где лист хранит несколько треугольников, а внутренний узел хранит AABB, охватывающий потомков. Это **разбиение объектов**: каждый треугольник живёт ровно в одном листе, а боксы соседей могут перекрываться. Альтернативы (k-d дерево, регулярная сетка) делят **пространство**, и треугольник может попасть в несколько ячеек.
- **BLAS (bottom-level acceleration structure)** — BVH над геометрией одного меша в его локальных координатах. Содержит треугольники (или AABB для процедурной геометрии).
- **TLAS (top-level acceleration structure)** — BVH над *экземплярами* BLAS. Экземпляр = ссылка на BLAS + аффинная матрица 3x4 + служебные поля. Один BLAS можно разместить тысячу раз с разными матрицами, не копируя вершины.
- **Поля экземпляра**: `instanceCustomIndex` (24 бита, виден шейдеру как `gl_InstanceCustomIndexEXT`), `mask` (8 бит, луч с маской 255 видит всё), смещение в таблице hit-групп (24 бита), флаги (например, отключение отсечения обратных граней).
- **Build, update (refit), rebuild.** *Build* строит дерево с нуля. *Update* сохраняет топологию дерева и пересчитывает только боксы снизу вверх. *Rebuild* — это новый build. Update на порядок дешевле, но качество дерева деградирует (§3.5).
- **Геометрия `opaque`.** Если флаг стоит, попадание принимается без вызова any-hit. Если нет, для каждого кандидата вызывается any-hit шейдер или (в ray query) цикл подтверждения. Так делается alpha test.
- **Ray query** (inline ray tracing) — луч запускается из любого шейдера (у нас compute) объектами `rayQueryEXT` (Vulkan) или `RayQuery` (DXR 1.1). Обход ведёт сам шейдер: он вызывает `Proceed`, читает кандидата и решает, подтверждать ли его.
- **RT pipeline** — отдельная стадия с набором шейдеров: raygen (генерирует лучи), closest-hit, any-hit, intersection (процедурная геометрия), miss, callable. Какой шейдер запустится для попадания, определяет **shader binding table (SBT)**.

Сравнение: ray query запускается из compute или fragment шейдера, не требует SBT и рекурсии (цикл пишется вручную), флаг движка `RayQuery`, используется для теней и AO (`visibility.comp`). RT pipeline запускается `vkCmdTraceRaysKHR` / `DispatchRays`, хит-шейдеры выбирает SBT, `traceRayEXT` из hit-шейдеров рекурсивен до лимита устройства, флаг `Pipeline`, используется для отражений, GI и DDGI (`hybrid.rgen`, `ddgi.rgen`).

Флаги возможностей лежат в `RayTracingCapabilities` (`src/engine/renderModule/backends/interface/rayTracingInterface.h:L20-L27`): отдельно `AccelerationStructure`, `RayQuery`, `Pipeline`. Поэтому движок умеет работать на устройстве, где есть AS и ray query, но нет pipeline (так сделан Metal, §5.9).

## 3. Математика

### 3.1 Луч и AABB: slab-тест

Луч \(\mathbf r(t)=\mathbf o+t\,\mathbf d\), \(t\in[t_{min},t_{max}]\). Плоскости slab по оси \(k\) пересекаются при \(t^{(k)}_{1,2}=(\min_k\text{ или }\max_k-o_k)/d_k\). Луч внутри бокса, когда он внутри всех трёх slab, поэтому

\[
t_{in}=\max\bigl(t_{min},\max_k \min(t_1^{(k)},t_2^{(k)})\bigr),\quad
t_{out}=\min\bigl(t_{max},\min_k \max(t_1^{(k)},t_2^{(k)})\bigr),
\]

и пересечение есть при \(t_{in}\le t_{out}\). Деление заменяют умножением на заранее посчитанный \(1/d_k\). Случай \(0\cdot\infty=\text{NaN}\) (луч лежит в плоскости slab) требует аккуратных сравнений (Williams и др., §7).

### 3.2 Луч и треугольник: вывод Möller-Trumbore

Треугольник с вершинами \(V_0,V_1,V_2\). Любая точка внутри задаётся барицентрическими координатами:

\[
\mathbf p(u,v)=(1-u-v)V_0+u\,V_1+v\,V_2=V_0+u\,\mathbf e_1+v\,\mathbf e_2,\quad \mathbf e_1=V_1-V_0,\ \mathbf e_2=V_2-V_0.
\]

Точка внутри при \(u\ge0,\ v\ge0,\ u+v\le1\). Приравняем её точке луча \(\mathbf o+t\mathbf d\) и перенесём всё в одну сторону. Обозначим \(\mathbf T=\mathbf o-V_0\):

\[
-t\,\mathbf d+u\,\mathbf e_1+v\,\mathbf e_2=\mathbf T
\quad\Longleftrightarrow\quad
\underbrace{\begin{pmatrix}-\mathbf d&\mathbf e_1&\mathbf e_2\end{pmatrix}}_{M}
\begin{pmatrix}t\\u\\v\end{pmatrix}=\mathbf T .
\]

Это линейная система 3x3. По правилу Крамера каждое неизвестное равно отношению определителей, а определитель из трёх столбцов — смешанное произведение \([\mathbf a,\mathbf b,\mathbf c]=\mathbf a\cdot(\mathbf b\times\mathbf c)\). Знаменатель:

\[
\det M=[-\mathbf d,\mathbf e_1,\mathbf e_2]=-\mathbf d\cdot(\mathbf e_1\times\mathbf e_2)=\mathbf e_1\cdot(\mathbf d\times\mathbf e_2).
\]

Последнее равенство — циклическая перестановка и смена знака: \(-\mathbf d\cdot(\mathbf e_1\times\mathbf e_2)=\mathbf d\cdot(\mathbf e_2\times\mathbf e_1)=\mathbf e_1\cdot(\mathbf d\times\mathbf e_2)\). Введём \(\mathbf P=\mathbf d\times\mathbf e_2\), \(\mathbf Q=\mathbf T\times\mathbf e_1\), тогда \(\det M=\mathbf P\cdot\mathbf e_1\). Числители:

\[
u=\frac{[-\mathbf d,\mathbf T,\mathbf e_2]}{\det M}=\frac{\mathbf T\cdot(\mathbf d\times\mathbf e_2)}{\det M}=\frac{\mathbf P\cdot\mathbf T}{\mathbf P\cdot\mathbf e_1},\qquad
v=\frac{[-\mathbf d,\mathbf e_1,\mathbf T]}{\det M}=\frac{\mathbf d\cdot(\mathbf T\times\mathbf e_1)}{\det M}=\frac{\mathbf Q\cdot\mathbf d}{\mathbf P\cdot\mathbf e_1},
\]
\[
t=\frac{[\mathbf T,\mathbf e_1,\mathbf e_2]}{\det M}=\frac{\mathbf T\cdot(\mathbf e_1\times\mathbf e_2)}{\det M}=\frac{\mathbf Q\cdot\mathbf e_2}{\mathbf P\cdot\mathbf e_1}.
\]

Условия попадания: \(|\det M|>\varepsilon\) (иначе луч параллелен плоскости), \(u\ge0\), \(v\ge0\), \(u+v\le1\), \(t\in[t_{min},t_{max}]\). Для двустороннего треугольника знак \(\det M\) не проверяется, для одностороннего (cull) проверяется. Всего два векторных произведения и четыре скалярных, дополнительной памяти кроме вершин не нужно (отсюда «minimum storage» в названии статьи).

Проверим на числах. \(V_0=(0,0,0)\), \(V_1=(1,0,0)\), \(V_2=(0,1,0)\), луч \(\mathbf o=(0.25,0.25,1)\), \(\mathbf d=(0,0,-1)\). Тогда \(\mathbf e_1=(1,0,0)\), \(\mathbf e_2=(0,1,0)\), \(\mathbf P=\mathbf d\times\mathbf e_2=(1,0,0)\), \(\det M=1\), \(\mathbf T=(0.25,0.25,1)\), \(\mathbf Q=\mathbf T\times\mathbf e_1=(0,1,-0.25)\). Получаем \(u=0.25\), \(v=\mathbf d\cdot\mathbf Q=0.25\), \(t=\mathbf Q\cdot\mathbf e_2=1\). Точка \(\mathbf o+1\cdot\mathbf d=(0.25,0.25,0)\) совпадает с \((1-u-v)V_0+uV_1+vV_2\). 

Пара \((u,v)\) — ровно то, что аппаратура отдаёт шейдеру как `hitAttributeEXT vec2 bary`, а шейдер собирает три весовых коэффициента как `vec3(1-bary.x-bary.y, bary)` (`assets_packs/raytracing/shaders/raytracing/surface.rchit:L18`). Вес \(u\) относится к второй вершине, \(v\) к третьей, а \(1-u-v\) к первой.

!!! abstract "Теория"
    Алгоритм: T. Möller, B. Trumbore, «Fast, Minimum Storage Ray/Triangle Intersection», Journal of Graphics Tools 2(1), 1997. Недостаток: на общем ребре двух треугольников из-за округления луч может «просочиться» между ними. Водонепроницаемая версия: S. Woop, C. Benthin, I. Wald, «Watertight Ray/Triangle Intersection», JCGT 2(1), 2013. Какой именно алгоритм зашит в железо, спецификации не фиксируют; они лишь описывают требования к поведению на общих рёбрах.

### 3.3 Два уровня: луч в пространстве экземпляра

Экземпляр с матрицей \(M\) (аффинной, 3x4) переводит объектные точки в мировые: \(\mathbf x_w=M\mathbf x_o\). BLAS хранит объектные координаты, поэтому мировой луч нужно перевести в пространство экземпляра. Пусть \(\mathbf o'=M^{-1}\mathbf o\) и \(\mathbf d'=M^{-1}_{3\times3}\mathbf d\) (направление без сдвига). Точка луча:

\[
M^{-1}(\mathbf o+t\mathbf d)=M^{-1}\mathbf o+t\,M^{-1}_{3\times3}\mathbf d=\mathbf o'+t\,\mathbf d'.
\]

Параметр \(t\) **тот же самый**, если не нормализовать \(\mathbf d'\). Благодаря этому расстояние попадания сразу сравнимо между экземплярами и с \(t_{max}\) исходного луча, и не нужно пересчитывать. Аппаратура делает этот шаг сама, а шейдеру доступны `gl_WorldRayOriginEXT` и `gl_ObjectRayOriginEXT`.

Нормали при этом преобразуются матрицей \((M^{-1}_{3\times3})^{T}\), потому что нужно сохранить ортогональность касательной плоскости: если \(\mathbf n\cdot\mathbf t=0\), то \((N\mathbf n)\cdot(M\mathbf t)=0\) при \(N=(M_{3\times3}^{-1})^T\). Движок делает ровно это при построении таблицы треугольников (`assets_packs/raytracing/shaders/raytracing/buildTriangles.comp:L18`).

### 3.4 SAH: сколько стоит дерево

Цель построения — минимизировать *ожидаемое* время обхода. Пусть луч попал в родительский бокс \(P\) (выпуклый). Для лучей, равномерно распределённых по направлениям и положениям (геометрическая вероятность по Кроуфтону-Коши), вероятность, что он попадёт и во вложенный выпуклый бокс \(C\), равна отношению площадей поверхностей:

\[
\Pr(\text{hit }C\mid\text{hit }P)=\frac{A(C)}{A(P)}.
\]

Обозначим \(C_t\) цену посещения внутреннего узла, \(C_i\) цену теста с одним треугольником, \(N_l\) число треугольников в листе. Ожидаемая цена поддерева с корнем \(P\) и потомками \(L,R\) (если узел внутренний) удовлетворяет рекурсии

\[
\mathbb E[C(P)]=C_t+\frac{A(L)}{A(P)}\,\mathbb E[C(L)]+\frac{A(R)}{A(P)}\,\mathbb E[C(R)],\qquad \mathbb E[C(\text{лист})]=N_l\,C_i .
\]

Раскрыв рекурсию, получим цену всего дерева, нормированную на корень:

\[
C_{tree}=\frac{1}{A(\text{root})}\Bigl(C_t\sum_{n\in\text{inner}}A(n)+C_i\sum_{l\in\text{leaves}}A(l)\,N_l\Bigr).
\]

**Жадное разбиение.** В узле с \(N\) примитивами выбираем плоскость, которая минимизирует \(C_t+\frac{A_L}{A_P}N_L C_i+\frac{A_R}{A_P}N_R C_i\), и сравниваем с ценой «не делить» \(N\,C_i\). Если деление не окупается, получаем лист. Медианное разбиение (поровну по числу примитивов) эту цену не использует.

*Пример на одномерной «сцене».* Для наглядности заменим площадь на длину отрезка. Примитивы: \([0,1],[1,2],[2,3]\) и далёкий \([100,101]\). Корень \([0,101]\), длина 101. Положим \(C_t\) и \(C_i\) неважными и сравним только вклад листьев (по \(C_i\)).

- Медиана (2+2): левый \([0,2]\), длина 2; правый \([2,101]\), длина 99. Вклад \(\frac{2\cdot2+99\cdot2}{101}C_i=2\,C_i\): правый бокс почти равен корню, поэтому луч в нём бывает почти всегда, и он тестирует два примитива.
- SAH (3+1): левый \([0,3]\), длина 3; правый \([100,101]\), длина 1. Вклад \(\frac{3\cdot3+1\cdot1}{101}C_i\approx0.1\,C_i\).

Разница в 20 раз получается потому, что SAH отделяет одинокий примитив и не создаёт огромный бокс из пустоты. Это та же причина, по которой BVH плохо себя ведёт на сцене «чайник в стадионе».

### 3.5 Refit и деградация качества

Refit (update) проходит по дереву снизу вверх: боксы листьев пересчитываются по новым вершинам, бокс узла равен объединению боксов потомков. Топология не меняется. Стоимость линейна по числу узлов и ограничена памятью: \(O(N)\) без сортировок и без поиска разбиений.

Цена: дерево строилось под *исходную* позу. Если треугольники разъехались, боксы соседних листьев начинают перекрываться и растут, а \(C_{tree}\) увеличивается. Введём коэффициент качества \(\rho=C_{tree}^{refit}/C_{tree}^{rebuild}\). Пока \(\rho\) близок к 1, refit выгоден, а когда \(\rho\) вырастает (например, персонаж из T-позы ушёл в далёкую анимацию), нужен rebuild. Драйвер \(\rho\) не показывает, поэтому приложение выбирает политику само.

### 3.6 Индексация SBT

Hit-группа для попадания выбирается по формулам спецификаций. Vulkan (VK_KHR_ray_tracing_pipeline):

\[
\text{addr}_{hit}=\text{hitBase}+\text{hitStride}\cdot\bigl(\text{instanceOffset}+\text{geometryIndex}\cdot\text{sbtRecordStride}+\text{sbtRecordOffset}\bigr),
\]

DXR:

\[
\text{addr}_{hit}=\text{HitGroupStart}+\text{Stride}\cdot\bigl(\text{RayContribution}+\text{Multiplier}\cdot\text{geometryIndex}+\text{InstanceContribution}\bigr).
\]

Здесь `instanceOffset` / `InstanceContribution` задаётся в TLAS (поле экземпляра), `geometryIndex` — номер геометрии внутри BLAS, остальное передаётся аргументами `traceRayEXT` / `TraceRay`. Miss-шейдер выбирается индексом: `missBase + missStride * missIndex`.

## 4. Алгоритм по шагам

**Построение BVH сверху вниз с binned SAH** (схема из литературы, не код драйвера): в узле разложить центроиды по \(K\) корзинам вдоль каждой оси, двумя проходами (слева направо и справа налево) получить \((N_L,A_L)\) и \((N_R,A_R)\) для каждой из \(K-1\) плоскостей, выбрать минимум \(C_t+(A_LN_L+A_RN_R)C_i/A_P\) и сравнить с ценой листа \(N\,C_i\); затем рекурсия по двум частям.

**Обход** (одна нить на луч): стек узлов; для узла slab-тест с текущим `best`; лист проверяется Möller-Trumbore, внутренний узел кладёт в стек дальнего потомка, затем ближнего, чтобы найденное попадание сокращало `best` для остальных.

**Кадр RT-слоя IkigaiEngine** (по `prepareRayTracingScene`):

1. Собрать непрозрачные drawable, развернуть инстансированные меши в отдельные записи, отсортировать для стабильного порядка.
2. Для каждого drawable найти или создать запись меша: вершины, индексы, при наличии позы — деформированный буфер.
3. Для скиннинга запустить compute `skinVertices`, затем *refit* BLAS. Для нового меша создать BLAS.
4. Добавить `RayTracingInstance`: BLAS, мировая матрица, `CustomIndex` равный номеру записи.
5. Посчитать три хэша: топология, материал, динамика.
6. Если что-то изменилось: пересоздать таблицу треугольников (`buildTriangles` на каждый батч) и таблицу смещений; TLAS либо сбросить (топология), либо refit (только движение).
7. Сообщить `HistoryValidity` причину инвалидации.
8. При первом обращении стадии к `@Scene` лениво построить TLAS под нужное `HitGroupOffset`.

```mermaid
flowchart LR
    CH["opaque drawables<br/>(fallback-меши)"] --> SRC["GeometrySource"]
    SRC -->|"есть поза"| SK["skinVertices"] --> DEF["DeformedBuffer"]
    SRC -->|"без позы"| RIG["RigidVertices"]
    DEF --> BL["BLAS: build 1 раз,<br/>refit при смене позы"]
    RIG --> BL
    BL --> TL["TLAS по HitGroupOffset"]
    DEF --> BT["buildTriangles"]
    RIG --> BT
    BT --> TRI["@Triangles 160 B"]
    TL --> SH["SceneAS, RTGeometry, RTInstances"]
    TRI --> SH
```

## 5. Как это сделано в IkigaiEngine

### 5.1 Абстракция драйвера

Все типы лежат в `src/engine/renderModule/backends/interface/rayTracingInterface.h`. Геометрия BLAS: `RayTracingGeometry` с вершинным и индексным буферами, смещениями, шагом и флагом `Opaque`, либо с массивом AABB для процедурной геометрии (`:L91-L98`). Экземпляр: `BottomLevel`, `Transform`, `CustomIndex`, `HitGroupOffset`, `Mask`, `DoubleSided` (`:L99-L106`). Программа описывается списком шейдеров и групп с `RecordData` — байтами, которые попадут в SBT рядом с идентификатором группы (`:L36-L47`). Драйвер реализует шесть функций: `createBottomLevelAS`, `createTopLevelAS`, `refitBottomLevelAS`, `refitTopLevelAS`, `traceRays` / `dispatchRayQueries` (`src/engine/renderModule/backends/interface/driverInterface.h:L484-L501`).

### 5.2 Выгрузка сцены

Входом служат `shadowChunks`: RT-слой работает со стабильными cooked fallback-мешами, а не с виртуальной геометрией и не с растровыми отсечениями (`src/engine/renderModule/gameRenderer.cpp:L1229-L1240`). Комментарий в коде говорит, что растровые каскады могут пропускать отдельные draw, но не меняют вход RT-слоя и идентичность мешей. Вывод: так BLAS не перестраивается при каждом изменении видимости.

`prepareRayTracingScene` ограничивает сцену 4096 экземплярами и 64 текстурами albedo. Пропущенные записи учитываются в `RAY_TRACING_BUDGET`. Морфы вызывают `UnsupportedRayTracing`. Для PBR поддерживается основа или полный линейный слой без маски, с обычными UV и без параллакса. `src/engine/renderModule/gameRayTracing.cpp:L20-L42` `src/engine/renderModule/gameRayTracing.cpp:L203-L205` `src/engine/renderModule/gameRayTracing.cpp:L229-L239` `src/engine/renderModule/gameRayTracing.cpp:L421-L422`

Инстансированные меши разворачиваются в одиночные drawable, после чего список сортируется по `(меш, материал, смещение анимации, матрица)`, чтобы порядок экземпляров не зависел от случайного порядка очереди отрисовки (`src/engine/renderModule/gameRayTracing.cpp:L390-L421`).

Сортировка нужна, потому что `CustomIndex` экземпляра равен его номеру в списке; при нестабильном порядке хэши (§5.5) менялись бы без причины (вывод).

### 5.3 Источники геометрии и скиннинг

Для каждого меша движок создаёт `GeometrySource` один раз (`src/engine/renderModule/gameRayTracing.cpp:L254-L294`): `StorageBuffer` вершин `SkinVertex` (80 байт: позиция, нормаль, UV, 4 индекса костей, 4 веса), `RigidVertices` типа `DeformedVertex` (48 байт: позиция, нормаль, UV, все `vec4`) и буфер индексов-треугольников. Индексы хранятся строками `uvec4` (16 байт на треугольник вместо 12; причина в коде не указана, вероятно выравнивание `std430`).

Если у drawable есть скелетная поза, создаётся отдельный `DeformedBuffer`. Compute-шейдер `skinVertices.comp` усредняет матрицы костей по весам и нормирует на сумму весов, а нормаль преобразует матрицей \((M^{-1})^T\) (`assets_packs/raytracing/shaders/raytracing/skinVertices.comp:L9-L19`). Ключ записи `(меш, AnimOffset)`: два персонажа с одним смещением анимации делят деформированный буфер и BLAS (`src/engine/renderModule/gameRayTracing.cpp:L240-L248`). При смене хэша позы (FNV-1a по байтам матриц костей) выполняется skin-dispatch и, если BLAS уже есть, `refitBottomLevelAS` (`src/engine/renderModule/gameRayTracing.cpp:L301-L309`).

Фрагмент создания BLAS. `src/engine/renderModule/gameRayTracing.cpp:L311-L321`
```cpp
			if (!entry.AS) {
				RayTracingGeometry geometry;
				geometry.Vertices = pose ? entry.DeformedBuffer : entry.Source->RigidVertices;
				geometry.Indices = mesh->rayTracingIndexBuffer();
				geometry.VertexCount = entry.Source->VertexCount;
				geometry.VertexStride = sizeof(DeformedVertex);
				geometry.IndexCount = static_cast<uint32_t>(mesh->getIndexCount());
				geometry.Opaque = false;
				entry.AS = renderer.getDriver()->createBottomLevelAS({ geometry }, pose != nullptr);
				++builds;
			}
```

Первый выбор — `allowUpdate = (pose != nullptr)`. Жёсткие меши двигаются матрицей экземпляра, а у скинированных меняются вершины и BLAS допускает refit. Второй выбор — `Opaque = false`. Для материалов с порогом покрытия `alpha.rahit` проверяет альфу карты и материала. При нулевом пороге он сразу возвращается. `src/engine/renderModule/gameRayTracing.cpp:L301-L319` `assets_packs/raytracing/shaders/raytracing/alpha.rahit:L11-L20`

### 5.4 Таблица треугольников и таблица экземпляров

Hit-шейдер получает от аппаратуры только `gl_InstanceCustomIndexEXT`, `gl_PrimitiveID` и барицентрики. Всё остальное (нормаль, UV, материал) ему нужно вытащить самому. Для этого движок строит две таблицы:

- **`@Triangles`**: массив `TriangleData` по 160 байт (`P0..P2`, `N0..N2`, `Albedo`, `Properties`, `UV01`, `UV2`) в мировых координатах (`src/engine/renderModule/gameRayTracing.cpp:L88-L93`). Заполняет compute `buildTriangles` (по потоку на треугольник), применяя мировую матрицу экземпляра и UV-тайлинг (`assets_packs/raytracing/shaders/raytracing/buildTriangles.comp:L14-L28`). Эмиссия упакована в неиспользуемые lane, чтобы шаг 160 байт не менялся.
- **`@Instances`** содержит `uvec4` на экземпляр. Компоненты `x`, `y`, `z` задают смещение первого треугольника, номер albedo-слота плюс 1 и код порога покрытия. `src/engine/renderModule/gameRayTracing.cpp:L44-L52` `src/engine/renderModule/gameRayTracing.cpp:L372`

Строка таблицы для попадания: `triangles[offsets[CustomIndex].x + PrimitiveID]`. Это требует, чтобы порядок примитивов в BLAS совпадал с порядком треугольников в буфере индексов. Движок создаёт BLAS именно по тому же индексному буферу (`rayTracingIndexBuffer`), поэтому `PrimitiveID` равен номеру тройки индексов.

```glsl
// assets_packs/raytracing/shaders/raytracing/surface.rchit:L13-L22
void main() {
    uvec4 instanceData=RTInstances.offsets[gl_InstanceCustomIndexEXT];
    // Zero keeps instance-indexed textures for legacy scene providers.
    uint albedoSlot=instanceData.y==0u?uint(gl_InstanceCustomIndexEXT):instanceData.y-1u;
    Triangle t=RTGeometry.triangles[instanceData.x+gl_PrimitiveID];
    vec3 b=vec3(1-bary.x-bary.y,bary);
    vec3 n=t.N0.xyz*b.x+t.N1.xyz*b.y+t.N2.xyz*b.z;
    if(dot(n,n)<1e-10)n=cross(t.P1.xyz-t.P0.xyz,t.P2.xyz-t.P0.xyz);
    hit.N=normalize(n);if(dot(hit.N,gl_WorldRayDirectionEXT)>0)hit.N=-hit.N;
    hit.P=gl_WorldRayOriginEXT+gl_HitTEXT*gl_WorldRayDirectionEXT;hit.T=gl_HitTEXT;
```

Нормаль переворачивается к лучу (`dot(N, rayDir) > 0`): все поверхности считаются двусторонними, что согласуется с `DoubleSided = true` в экземплярах и с флагом отключения отсечения (`src/engine/renderModule/backends/vk/rayTracingVk.cpp:L508`). Далее шейдер интерполирует UV, декодирует albedo, читает скалярные roughness и metallic. `assets_packs/raytracing/shaders/raytracing/surface.rchit:L23-L26`

### 5.5 Три класса изменений

В `prepareRayTracingScene` считаются три хэша FNV-1a, и от них зависит, какие объекты пересоздаются (`src/engine/renderModule/gameRayTracing.cpp:L179-L184`, `src/engine/renderModule/gameRayTracing.cpp:L445-L447`):

- `topologyHash` (идентичность меша и ключа анимации): сбросить все TLAS (`mRayTopLevels.clear()`), причина `SceneTopology`.
- `materialHash` (albedo, emissive, roughness, metallic, ревизия текстуры, тайлинг): причина `SceneMaterial`.
- `dynamicHash` (хэш позы и мировая матрица): `refitTopLevelAS` для каждого TLAS и причина `SceneDynamicPose`; история не сбрасывается, поднимается только флаг `sceneMoved`.

Ветка `if (topologyChanged || materialChanged || dynamicChanged)` (`src/engine/renderModule/gameRayTracing.cpp:L465-L519`) делает следующее: создаёт новый буфер `mRayTriangles`, запускает `buildTriangles` на каждый батч, создаёт новый `@Instances`, обновляет TLAS и пишет маркер `RAY_TRACING_SCENE` со счётчиками (`blas_builds`, `blas_refits`, `tlas_refits`, `table_cpu_ms`).

!!! bug "Подозрение"
    Таблица треугольников пересоздаётся **целиком** при любом из трёх изменений, в том числе когда движется один экземпляр из тысячи (`src/engine/renderModule/gameRayTracing.cpp:L469-L477`). Буфер создаётся заново, и `buildTriangles` пересчитывает все треугольники, хотя изменилась бы только одна строка диапазона. На статичной сцене это ничего не стоит, а на динамичной затраты растут линейно с размером сцены. Замеров в репозитории нет (см. §6).

### 5.6 Vulkan: KHR

`buildAS` (`src/engine/renderModule/backends/vk/rayTracingVk.cpp:L255-L340`) один и тот же для BLAS, TLAS, build и update. Флаги: всегда `PREFER_FAST_TRACE`, плюс `ALLOW_UPDATE`, если AS создан с `allowUpdate` (`:L262-L265`). Update разрешён только при неизменном `primitiveCounts` и типе (`:L266-L269`). Размеры берутся из `vkGetAccelerationStructureBuildSizesKHR`, затем создаются буфер хранения и scratch-буфер с запасом на выравнивание `minAccelerationStructureScratchOffsetAlignment` (`:L273-L291`).

Синхронизация. TLAS читает BLAS, а in-place update перезаписывает AS, который могли читать лучи предыдущих dispatch, поэтому перед сборкой ставится барьер по `ACCELERATION_STRUCTURE_BUILD` (`:L307-L310`). Входные буферы (вершины, индексы) получают барьеры с широким набором исходных стадий, потому что они только что могли быть записаны compute-скиннингом (`:L311-L329`):

```cpp
// src/engine/renderModule/backends/vk/rayTracingVk.cpp:L325-L332
	const auto inputStages
		= VK_PIPELINE_STAGE_2_ALL_GRAPHICS_BIT | VK_PIPELINE_STAGE_2_COMPUTE_SHADER_BIT | VK_PIPELINE_STAGE_2_ALL_TRANSFER_BIT | traceStages;
	inputs.emit(cmd, inputStages, buildStage, false);
	vkCmdBuildAccelerationStructuresKHR(cmd, 1, &build, &rangePtr);
	inputs.emit(cmd, inputStages, buildStage, true);
	if (traceStages) {
		dependency(cmd, buildStage, asWrite, traceStages, asRead);
	}
```

Последний барьер связывает запись AS с чтением в `COMPUTE_SHADER` (ray query) и `RAY_TRACING_SHADER` (pipeline), смотря какие возможности есть у устройства (`:L300-L306`).

`packInstances` заполняет `VkAccelerationStructureInstanceKHR` из матрицы (строки 0-2, четыре столбца, проверка конечности), `instanceCustomIndex`, `mask`, `instanceShaderBindingTableRecordOffset` и `accelerationStructureReference` (адрес BLAS) (`:L488-L514`). `DoubleSided` превращается в флаг `TRIANGLE_FACING_CULL_DISABLE` (`:L508`). Поля `CustomIndex` и `HitGroupOffset` проверяются на 24 бита (`:L495-L496`).

`refitTopLevelAS` не обновляет буфер экземпляров на месте: создаётся **новый** буфер экземпляров, старый уходит в `destroyDeferred`, чтобы уже записанные команды дочитали его (`:L543-L557`). Это безопасно, но означает аллокацию на каждый refit.

**SBT.** После создания pipeline движок запрашивает `shaderGroupHandleSize` байт на группу через `vkGetRayTracingShaderGroupHandlesKHR` и раскладывает группы по четырём областям: raygen, miss, hit, callable (`:L798-L838`). Расчёт шага и смещений:

```cpp
// src/engine/renderModule/backends/vk/rayTracingVk.cpp:L806-L815
	for (size_t s = 0; s < 4; ++s) {
		uint64_t recordSize = handleSize;
		for (auto i : sections[s])
			recordSize = std::max<uint64_t>(recordSize, handleSize + resource.Groups[i].RecordData.size());
		strides[s] = alignTo(recordSize, s == 0 ? baseAlign : handleAlign);
		if (strides[s] > mRTProperties.maxShaderGroupStride)
			throw std::runtime_error("RT SBT record exceeds maxShaderGroupStride");
		offsets[s] = alignTo(bytes, baseAlign);
		bytes = offsets[s] + sections[s].size() * strides[s];
	}
```

Правила выравнивания, которые здесь воплощены (спецификация Vulkan): адрес каждой области кратен `shaderGroupBaseAlignment`; шаг миss/hit/callable кратен `shaderGroupHandleAlignment` и не больше `maxShaderGroupStride`; область raygen содержит ровно одну запись, поэтому её размер равен шагу. Шаг raygen выровнен по `baseAlign`, потому что `RaygenRecord` выбирает запись сдвигом `адрес + номер * шаг`, и итоговый адрес обязан остаться кратным `baseAlign` (`:L1146-L1150`). Буфер SBT создаётся с запасом `+ baseAlign`, чтобы выровнять начало по абсолютному адресу (`:L816-L820`), а данные записываются через host-visible память (`UtilityVk::MemoryUsage::Staging`).

### 5.7 DX12: DXR

Сборка в `build` (`src/engine/renderModule/backends/dx12/rayTracingDx12.cpp:L240-L278`) повторяет Vulkan по смыслу: те же `PREFER_FAST_TRACE` и `ALLOW_UPDATE`, размеры через `GetRaytracingAccelerationStructurePrebuildInfo`, update через `PERFORM_UPDATE` с `Source = Dest` (`:L247-L272`). Барьеры проще и грубее: глобальный `UAV(nullptr)` до и после сборки (`:L274-L276`), а входные вершинные и индексные буферы переводятся в `NON_PIXEL_SHADER_RESOURCE` (`:L364`, `:L372`).

SBT в DXR жёстче по структуре. Размер идентификатора фиксирован (32 байта), запись выровнена по 32, начало таблицы по 64, шаг не больше 4096. Движок берёт один общий шаг для всех областей:

```cpp
// src/engine/renderModule/backends/dx12/rayTracingDx12.cpp:L654-L662
	const UINT stride = UINT(aligned(32 + data.RecordSize, 64));
	if (stride > 4096)
		throw std::runtime_error("DXR shader record exceeds limit");
	std::array<uint64_t, 4> offsets { };
	uint64_t bytes = 0;
	for (size_t s = 0; s < 4; ++s) {
		offsets[s] = bytes;
		bytes += sections[s].size() * stride;
	}
```

Шаг кратен 64, следовательно кратны 64 и все `offsets[s]`, и нужное выравнивание таблиц получается само, если буфер выровнен (committed resource выравнен намного сильнее). `RecordData` передаётся шейдеру через **local root signature**: параметр 32-битных констант в `space31`, размер которого берётся как максимум `RecordData` по всем группам (`:L581-L592`). Hit-группа в DXR — отдельный подобъект состояния, поэтому имя идентификатора составляется как `__hit_` плюс имя группы (`:L620-L626`).

`DispatchRays` получает таблицу, в которой `RayGenerationShaderRecord.StartAddress` сдвинут на `RaygenRecord * RaygenStride` (`:L1079-L1086`).

Шейдеры пишутся на GLSL один раз и для DXR проходят путь SPIR-V, SPIRV-Cross, HLSL, DXC с профилем `lib_6_6` (для compute `cs_6_6`) и флагом `-Od` (`:L175-L185`).

!!! warning "Не подтверждено"
    Флаг `-Od` отключает оптимизации DXC. Влияние на скорость RT-шейдеров не измерялось, и сравнения с Vulkan на одной сцене в репозитории нет.

### 5.8 Как шейдеры пользуются структурами

Тени и AO делаются ray query в `visibility.comp`: `rayQueryInitializeEXT` с флагом `gl_RayFlagsTerminateOnFirstHitEXT`, затем цикл `rayQueryProceedEXT`, в котором кандидат читает альбедо-альфу из `RTAlbedoMaps[slot]` и подтверждает пересечение только при `alpha >= 0.5` (`assets_packs/raytracing/shaders/raytracing/visibility.comp:L21-L39`). Отражения и GI используют RT pipeline: `hybrid.rgen` вызывает `traceRayEXT` с `SceneAS`; теневые лучи внутри raygen используют флаги `TerminateOnFirstHit | SkipClosestHit` и второй miss-индекс (`assets_packs/raytracing/shaders/raytracing/hybrid.rgen:L21-L25`). Группы программы `hybrid.shader`: raygen `primary`, две miss-группы (`miss`, `shadowMiss`) и одна hit-группа `surface` (closest-hit плюс any-hit `alpha`); `MaxRecursionDepth = 1`, то есть `traceRayEXT` вызывается только из raygen.

Поскольку все hit-группы одной программы тут одинаковы, `HitGroupOffset` в основной стадии равен 0. Тем не менее ключ TLAS в `GameRenderer` — именно `HitGroupOffset` стадии (`src/engine/renderModule/gameRayTracing.cpp:L576-L592`): экземпляры TLAS хранят смещение SBT, поэтому TLAS для программы с другой раскладкой групп должен быть отдельным.

Учебные программы SBT (`record.shader`, `callable.shader`, `procedural.shader` в `assets_packs/raytracing/shaders/raytracing/`) потребителей в `src/`, `testModule/` и `utils/tests/` по имени не имеют.

### 5.9 Сравнение бэкендов и Metal

Различия по существу: Vulkan ставит точечные барьеры по буферам и стадиям, DXR глобальный UAV-барьер; в Vulkan шаг SBT отдельный на область (по handle и base alignment), в DXR единый, кратный 64 и не больше 4096; `RecordData` в Vulkan лежит байтами за идентификатором, в DXR идёт local root constants (`space31`); лимит рекурсии в Vulkan берётся у устройства, в DXR это `MAX_DECLARABLE_TRACE_RECURSION_DEPTH`.

Переключатели: `IKIGAI_DISABLE_RT` и `IKIGAI_DISABLE_RAY_QUERY` работают в обоих драйверах (`src/engine/renderModule/backends/vk/rayTracingVk.cpp:L348`, `:L379`; `src/engine/renderModule/backends/dx12/rayTracingDx12.cpp:L311`, `:L314`).

!!! warning "Не подтверждено"
    Страницы документации движка пишут, что RT-драйвер есть только у Vulkan и DX12. В текущем коде появился и Metal: `DriverMetal::rayTracingCapabilities` включает `AccelerationStructure` и `RayQuery` при `supportsRaytracing` (`src/engine/renderModule/backends/metal/driverMetal.mm:L1459-L1471`), а `rayAsMetal.mm` реализует BLAS/TLAS и refit (`src/engine/renderModule/backends/metal/rayAsMetal.mm:L176-L284`). Флага `Pipeline` у Metal нет, то есть доступны только ray query, а `traceRays` в Metal не переопределён: базовый `DriverInterface::traceRays` бросает исключение (`src/engine/renderModule/backends/interface/driverInterface.h:L498-L500`), и RT-стадии со `Unsupported: BYPASS` получат обход. На устройстве с Metal я это не запускал.

## 6. Стоимость

**Асимптотика.** Построение BVH с binned SAH — \(O(N\log N)\); refit — \(O(N)\); обход одного луча в хорошем дереве — \(O(\log N)\) в среднем. В движке TLAS содержит не более 4096 экземпляров (лимит `RayInstanceCapacity`), каждый экземпляр — 64 байта в буфере (структура экземпляра и в Vulkan, и в DXR занимает 64 байта), то есть до 256 КиБ.

**Что стоит кадр.** Если ничего не менялось, ветка пересоздания не выполняется (`src/engine/renderModule/gameRayTracing.cpp:L465`) и остаются только лучи. Если хэш динамики изменился: новый буфер `@Triangles` и `buildTriangles` на каждый батч, \(O(T)\) записей по 160 байт; `refitTopLevelAS` на каждый ключ `HitGroupOffset`; refit BLAS скинированных мешей. Для \(T=10^6\) это около 153 МиБ записи за кадр (оценка по формуле, не замер).

**Память.** Для каждой AS в обоих драйверах хранится собственный scratch-буфер на всё время жизни AS (`ASData::Scratch` в `src/engine/renderModule/backends/vk/rayTracingVk.cpp:L131` и `src/engine/renderModule/backends/dx12/rayTracingDx12.cpp:L58`). Размер scratch сопоставим с размером построения, поэтому суммарная память заметно больше самих AS. Compaction (`ALLOW_COMPACTION`) движок не использует: слово `compact` в файлах драйверов и в `gameRayTracing.cpp` не найдено.

**Что измеряет движок.** Консольные маркеры: `RAY_TRACING_SCENE` (счётчики сборок и refit, `table_cpu_ms`, `tlas_refit_cpu_ms`), `RAY_TRACING_TLAS` (CPU-время первой сборки TLAS) и `RAY_TRACING_GPU` (GPU-время одного dispatch, по timestamp в Vulkan) (`src/engine/renderModule/gameRayTracing.cpp:L514-L517`, `src/engine/renderModule/gameRayTracing.cpp:L589`; `src/engine/renderModule/backends/vk/rayTracingVk.cpp:L224-L225`). Сохранённых результатов этих замеров в репозитории нет, так что любые числа времени в этом уроке остаются вопросом к вашему упражнению 3.

## 7. Альтернативы и современная практика

!!! abstract "Теория"
    - **Slab-тест и ранняя трассировка.** T. Kay, J. Kajiya, «Ray Tracing Complex Scenes», SIGGRAPH 1986. Устойчивый к NaN вариант: A. Williams, S. Barrus, R. K. Morley, P. Shirley, «An Efficient and Robust Ray-Box Intersection Algorithm», Journal of Graphics Tools 10(1), 2005.
    - **SAH.** J. Goldsmith, J. Salmon, «Automatic Creation of Object Hierarchies for Ray Tracing», IEEE CG&A 1987; I. Wald, «On Fast Construction of SAH-based Bounding Volume Hierarchies», IEEE/EG Symposium on Interactive Ray Tracing 2007 (binning).
    - **Улучшение дерева.** A. Kensler, «Tree Rotations for Improving Bounding Volume Hierarchies», IEEE/EG Symposium on Interactive Ray Tracing 2008. Параллельное построение: T. Karras, «Maximizing Parallelism in the Construction of BVHs, Octrees, and k-d Trees», HPG 2012 (LBVH).
    - **Деформируемые сцены.** I. Wald, S. Boulos, P. Shirley, «Ray Tracing Deformable Scenes Using Dynamic Bounding Volume Hierarchies», ACM TOG 26(1), 2007 (refit и критерий перестройки). D. Kopta и др., «Fast, Effective BVH Updates for Animated Scenes», I3D 2012.
    - **GPU-обход.** T. Aila, S. Laine, «Understanding the Efficiency of Ray Traversal on GPUs», HPG 2009 (persistent threads, расхождение в warp). Широкие BVH: Y. Ylitie, T. Karras, S. Laine, «Efficient Incoherent Ray Traversal on GPUs Through Compressed Wide BVHs», HPG 2017.
    - **Общий обзор.** M. Pharr, W. Jakob, G. Humphreys, *Physically Based Rendering: From Theory to Implementation*, 4th ed., 2023, глава «Primitives and Intersection Acceleration». Практика RT на GPU: E. Haines, T. Akenine-Möller (ред.), *Ray Tracing Gems*, Apress 2019, и *Ray Tracing Gems II*, 2021.
    - **Спецификации.** Khronos, Vulkan Specification: `VK_KHR_acceleration_structure`, `VK_KHR_ray_tracing_pipeline`, `VK_KHR_ray_query`; Microsoft, *DirectX Raytracing (DXR) Functional Specification*.

1. **Батчинг сборок.** Vulkan принимает массив `VkAccelerationStructureBuildGeometryInfoKHR` в одном вызове, и драйвер может перекрывать сборки. Движок вызывает сборку по одной AS за раз с барьерами между ними. Для десятков мешей разница мала, для сотен скинированных BLAS в кадре она растёт.
2. **Пул scratch-памяти.** Общий scratch на кадр вместо персонального на каждую AS заметно экономит память. Цена: сборки, делящие scratch, нужно сериализовать барьерами, а в движке сейчас у каждой AS свой scratch и серализации нет.
3. **Политика skinned BLAS.** Типичная практика: `PREFER_FAST_BUILD` + `ALLOW_UPDATE`, refit каждый кадр и периодический rebuild по счётчику кадров или по метрике деградации. В движке флаг всегда `PREFER_FAST_TRACE`, rebuild после создания не выполняется никогда: запись удаляется только когда меш выпал из `active`.
4. **Compaction.** Двухпроходная сборка: сначала построить, запросить сжатый размер, скопировать в плотный буфер. Для статики экономит память на заметную долю (величина зависит от драйвера и геометрии, мы её не измеряли).
5. **Opacity micromaps и alpha.** Any-hit для альфа-теста дорог, потому что прерывает аппаратный обход шейдером. Расширение `VK_EXT_opacity_micromap` (и аналог в DXR) переносит прозрачность в структуру данных. Движок использует any-hit и `Opaque = false` для всех мешей.
6. **Таблица геометрии.** Вместо глобального буфера треугольников в мировом пространстве часть движков читает вершины и индексы bindless-массивом по `gl_InstanceCustomIndexEXT` и `gl_PrimitiveID` и применяет матрицу экземпляра в шейдере: нет дублирования и пересчёта при движении. Программную альтернативу самому RT, SDF-трейс, разбирает C4.5.

Когда ray query, а когда pipeline? Ray query проще и удобнее для коротких «да/нет» лучей (тени, AO) внутри существующего compute-прохода. Pipeline нужен там, где результат попадания требует исполнять разный код по материалам и геометриям и где сортировка и перепланирование шейдеров дают выигрыш на когерентности, например в отражениях и path tracing. Выбор движка согласуется с этим: ray query для теней и AO, pipeline для отражений, GI, DDGI.

## 8. Упражнения

1. **SAH против медианы (на бумаге).** Для примитивов \([0,1],[1,2],[2,3],[100,101]\) из §3.4 повторите расчёт с \(C_t=2,\ C_i=1\) и добавьте вариант «не делить» (лист на 4 примитива). Затем замените длину на площадь поверхности: возьмите те же центры в плоскости, высота каждого равна 1, и найдите, при каком \(C_t/C_i\) решение «не делить» становится лучшим. Объясните, почему при большом \(C_t\) деревья получаются мельче по глубине.
2. **Möller-Trumbore и барицентрики движка.** Для треугольника и луча из §3.2 вычислите \((u,v,t)\) для луча \(\mathbf o=(0.5,0.5,1)\), \(\mathbf d=(0,0,-1)\) (на ребре \(u+v=1\)) и для \(\mathbf o=(0.6,0.6,1)\). Сопоставьте результат с формулой `vec3(1-bary.x-bary.y, bary)` из `surface.rchit` (`assets_packs/raytracing/shaders/raytracing/surface.rchit:L18`): какие вершины получают веса и какая из N0, N1, N2 доминирует при \(u=0.9\)?
3. **Цена движения (эксперимент в `testModule/`).** Во временном приложении в `testModule/` (не в движке и не в коммит) загрузите сцену с RT-пайплайном `hybrid-ao` и двигайте один экземпляр. По маркеру `RAY_TRACING_SCENE` постройте график `table_cpu_ms` и `tlas_refit_cpu_ms` от числа треугольников сцены (подберите 3-4 сцены). Проверьте гипотезу из §5.5: время растёт линейно с общим числом треугольников, а не с размером движущегося объекта. Если гипотеза подтверждается, набросайте на бумаге схему инкрементального обновления (какую информацию нужно хранить, чтобы пересчитывать только строки изменившегося батча).
4. **Выравнивание SBT (на бумаге).** Пусть `shaderGroupHandleSize = 32`, `shaderGroupHandleAlignment = 32`, `shaderGroupBaseAlignment = 64`. Программа `record.shader` имеет два raygen (по 16 байт `RecordData`), без других групп. Вычислите по формулам из §5.6 шаг области raygen в Vulkan и шаг в DXR (§5.7). Что изменится, если `RecordData` будет 40 байт в группе hit? Какое смещение нужно передать в `RaygenRecord`, чтобы запустить второй raygen, и почему шаг raygen выровнен по `baseAlign`, а не по `handleAlign`? Значения 32/32/64 приведены как типичные для примера и могут отличаться на вашем устройстве.

## См. также

- Движок: [GI и ray tracing](../../engine/rendering/gi-raytracing.md), [Vulkan](../../engine/rendering/backend-vulkan.md), [DX12](../../engine/rendering/backend-dx12.md), [Metal](../../engine/rendering/backend-metal.md), [RHI](../../engine/rendering/rhi.md), [Render graph](../../engine/rendering/render-graph.md), [Pipeline JSON](../../engine/rendering/pipeline-json.md), [Скиннинг и анимация](../../engine/simulation/animation.md).
- Вики: `docs/wiki/concepts/ddgi.md`, `docs/wiki/entities/screen-probe-gi.md`.
- Уроки: [C4.2 RT-эффекты и денойзинг](rt-effects-denoise.md), [C4.3 DDGI](ddgi.md), [C4.4 Screen probes](screen-probes.md), [C4.5 SDF-трассировка](sdf-tracing.md), [C2.3 Барьеры](../c2-gpu/barriers.md), [C2.4 Дескрипторы и bindless](../c2-gpu/descriptors-bindless.md), [C5.1 Frustum и BVH](../c5-virtual-geometry/frustum-bvh.md), [C6.8 Скиннинг](../c6-simulation/skinning.md).
