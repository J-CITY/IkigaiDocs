---
title: "C3.10 Кластерное освещение"
description: "Логарифмические слои глубины, консервативная проверка сферы и AABB, битовые маски источников и оценка стоимости для deferred и forward"
verified_at: ebeca4c9
---

# C3.10 Кластерное освещение

Понадобятся [C0.2 Проекции](../c0-math/projections.md), [C3.1 PBR](pbr.md) и [C3.2 Deferred shading](deferred.md).

## 1. Задача

В коридоре стоят 256 ламп. Камера смотрит вдоль коридора, поэтому в кадре видны почти все.
Пиксель на ближней стене получает заметный свет лишь от нескольких ламп.

В базовом шейдере пиксель перебирает все записи в `engine_Lights`.
В кластерном варианте камера делит видимый объём на ячейки, а compute-шейдер заранее записывает
для каждой ячейки маску возможных источников. Фрагмент получает индексы из этой маски.
`assets/engine/shaders/render/portable/lightingBody.glsl:L91-L97`
`assets_packs/clustered_lighting/shaders/render/cluster/build.comp.glsl:L30-L46`

!!! info "Вывод"
    Если в одной ячейке лежит тысяча видимых пикселей, проверку пересечения лампы с ячейкой
    можно выполнить один раз для всех тысячи. Затенение всё равно вычисляется в каждой точке,
    потому что у соседних пикселей разные нормали, материалы и видимость источника.

## 2. Базовые понятия

- **Тайл** — часть проекции камеры. Сетка делит диапазон NDC по каждой оси на равные интервалы.
- **Слой** — интервал положительной глубины \(d=-z_{view}\) вдоль оси взгляда.
- **Кластер** — произведение двух интервалов тайла и интервала глубины. При перспективной проекции
  это усечённая пирамида.
- **AABB** — ограничивающий параллелепипед с гранями вдоль осей пространства вида.
- **Битовая маска** — массив 32-битных слов. Бит \(i\) соответствует записи \(i\) в массиве света.

!!! abstract "Теория"
    В работе O. Olsson, M. Billeter, U. Assarsson «Clustered Deferred and Forward Shading»,
    High Performance Graphics 2012, рассматривается группировка фрагментов по положению
    и нормали. В IkigaiEngine для адресации используются положение и глубина.
    `assets_packs/clustered_lighting/shaders/render/cluster/lookup.glsl:L14-L24`

## 3. Математика

### 3.1 Сколько ячеек нужно

Пусть \(W,H\) — ширина и высота внутреннего рендера в пикселях, \(T\) — настройка размера тайла,
\(S\) — число слоёв. Чтобы покрыть края кадра, округляем число тайлов вверх.

\[
X=\lceil W/T\rceil,\qquad Y=\lceil H/T\rceil,\qquad C=XY S.
\]

При \(W=1920\), \(H=1080\), \(T=64\), \(S=24\) получаем \(X=30\), \(Y=17\), \(C=12\,240\).

Границы делят NDC равномерно. Высота каждого тайла в пикселях получается \(1080/17\approx63.53\).
Для восстановления адреса нельзя просто делить координату пикселя на 64. Например, при
нормализованной координате \(v=0.59\) индекс равен \(\lfloor 0.59\cdot17\rfloor=10\),
а \(\lfloor 0.59\cdot1080/64\rfloor=9\).
`src/engine/renderModule/renderGraph/clusteredLighting.cpp:L108-L113`
`assets_packs/clustered_lighting/shaders/render/cluster/lookup.glsl:L19-L24`

### 3.2 Почему глубина логарифмическая

У перспективной камеры ширина тайла в мире растёт пропорционально глубине.
Чтобы толщина слоя росла в той же пропорции, фиксируем отношение соседних границ \(q\).

Пусть \(n>0\) — ближняя плоскость, \(f>n\) — дальняя. Тогда \(d_0=n\), \(d_{k+1}=q\,d_k\)
и \(d_S=nq^S=f\). Отсюда

\[
q=(f/n)^{1/S},\qquad d_k=n(f/n)^{k/S}.
\]

При заданной глубине \(d\) ищем номер слоя. Делим на \(n\), берём логарифм и округляем вниз.

\[
k=\left\lfloor\frac{S\ln(d/n)}{\ln(f/n)}\right\rfloor .
\]

На дальней плоскости формула даёт \(S\), поэтому индекс ограничивают диапазоном \([0,S-1]\).
Коэффициент \(S/\ln(f/n)\) хранится в `SliceScale`.
`src/engine/renderModule/renderGraph/clusteredLighting.cpp:L124-L131`
`assets_packs/clustered_lighting/shaders/render/cluster/lookup.glsl:L17-L24`

Для упражнения возьмём \(n=0.1\), \(f=100\), \(S=24\). Каждые восемь слоёв расстояние
увеличивается в десять раз. При \(d=2\) получаем \(k=\lfloor8\log_{10}20\rfloor=10\).
Границы слоя — \(1.778\) и \(2.371\) единицы мира.

### 3.3 От тайла к AABB

Пусть \((u,v)\) — координаты угла тайла в NDC, \(P\) — матрица проекции, а
\((x,y,-d)\) — точка на луче в пространстве вида. При перспективной проекции \(w_{clip}=d\).
Для горизонтальной координаты имеем

\[
u=\frac{P_{00}x-P_{02}d}{d},\qquad x=d\frac{u+P_{02}}{P_{00}}.
\]

Аналогично \(y=d(v+P_{12})/P_{11}\). В GLSL обращение `projection[2].xy`
берёт первые два элемента третьего столбца. Так учитывается смещение проекции, в том числе
джиттер камеры. `assets_packs/clustered_lighting/shaders/render/cluster/build.comp.glsl:L8-L13`

Вычисляем обе границы наклона по каждой оси. Умножаем их на глубины \(d_k,d_{k+1}\)
и берём минимальные и максимальные координаты восьми углов.
Для оси Z границы равны \(-d_{k+1}\) и \(-d_k\).
Шейдер расширяет бокс на \(\max(10^{-5},10^{-5}d_{k+1})\) с каждой стороны.
`assets_packs/clustered_lighting/shaders/render/cluster/build.comp.glsl:L20-L28`

### 3.4 Проверка сферы

Пусть \(\mathbf c\) — центр лампы в пространстве вида, \(R\) — её радиус,
\(\mathbf a,\mathbf b\) — нижняя и верхняя границы AABB. Ближайшая к центру точка бокса

\[
\mathbf p=\operatorname{clamp}(\mathbf c,\mathbf a,\mathbf b).
\]

По каждой оси координату оставляем внутри интервала или заменяем ближайшим концом.
Это минимизирует квадрат расстояния по каждой оси независимо. Условие пересечения

\[
(\mathbf c-\mathbf p)\cdot(\mathbf c-\mathbf p)\le R^2.
\]

!!! info "Вывод"
    Бокс содержит весь кластер. Если сфера не пересекает бокс, она не пересекает и кластер.
    Обратное утверждение неверно. Лампа может попасть в маску из-за пустого угла AABB.
    Такой запас увеличивает стоимость затенения, но сохраняет нужные лампы на границах.

### 3.5 Индексация маски

Пусть \(L\) — число записей света. На кластер отводится \(M=\max(1,\lceil L/32\rceil)\) слов.
Индекс ячейки \((x,y,k)\) раскладывается в линейный адрес с самой быстрой осью X.

\[
o=(x+X(y+Yk))M,\qquad
j=o+\lfloor i/32\rfloor,\qquad b=i\bmod32.
\]

Здесь \(o\) — начало маски в словах, \(j\) — адрес слова лампы \(i\), \(b\) — номер её бита.
`assets_packs/clustered_lighting/shaders/render/cluster/grid.glsl:L15-L18`
`assets_packs/clustered_lighting/shaders/render/cluster/build.comp.glsl:L30-L46`

## 4. Алгоритм по шагам

```mermaid
flowchart TD
    Camera["Камера и размер рендера"] --> Params["ClusterParams"]
    Lights["engine_Lights"] --> Compute["Compute по ячейкам"]
    Params --> Compute
    Compute --> Masks["ClusterMasks"]
    Masks --> Deferred["Lighting"]
    Masks --> Transparent["Transparent"]
    GBuffer["Depth и G-buffer"] --> Deferred
    World["Позиция прозрачной поверхности"] --> Transparent
    Lights --> Deferred
    Lights --> Transparent
```

1. CPU определяет параметры сетки, число слов и лимиты dispatch.
2. Поток compute вычисляет границы своей ячейки и заполняет её маску.
3. Фрагмент находит ячейку по мировой позиции и читает слова маски.
4. Для каждого установленного бита вычисляется вклад источника.
5. Если маска недоступна, фрагмент перебирает исходный массив.

Псевдокод для одного кластера

```text
for word in 0 .. M-1:
    bits = 0
    for i in 32*word .. min(32*word+32,L)-1:
        if type unsupported: continue
        if bounded and outside(AABB, light[i]): continue
        bits |= 1 << (i % 32)
    masks[offset + word] = bits
```

## 5. Как это сделано в IkigaiEngine

### 5.1 Запуск

Подключите пак `clustered_lighting` и передайте в командную строку движка

```text
--pipeline /renderPipeline/clustered.json
```

Пак объявлен для Windows, Linux, macOS и iOS. Пресет наследует `migrated.json` и добавляет
блок `ClusteredLighting` с `Enabled=true`, `TileSize=64`, `DepthSlices=24`, `MaxMaskMiB=16`.
`assets_packs/clustered_lighting/pack.json:L1-L5`
`assets_packs/clustered_lighting/renderPipeline/clustered.json:L1-L15`
`src/engine/coreModule/core/application.cpp:L25-L32`

В журнале ищите `CLUSTERED_LIGHTING GPU tile=64 slices=24 stages=2`.
При создании проверяются compute, storage buffers, наличие шейдера и подходящих стадий.
Вариант с `LightPasses` исключается. Настройки допустимы в пределах 8–512 пикселей,
1–128 слоёв и 1–64 МиБ. `src/engine/renderModule/renderGraph/clusteredLighting.cpp:L50-L98`

### 5.2 Построение и чтение

Перед стадиями графа `GameRenderer` передаёт актуальные матрицы, размер рендера,
число записей и параметры камеры. В профайлере этот участок называется `ClusteredLighting`.
`src/engine/renderModule/gameRenderer.cpp:L1057-L1067`
`src/engine/renderModule/gameRenderer.cpp:L1330-L1334`

Сетка запускается группами 4×4×4. Для размера 30×17×24 нужно 8×5×6 групп.
Лишние потоки завершаются на проверке координат. За каждое слово отвечает ровно один поток,
поэтому запись обходится без атомарных операций.
`assets_packs/clustered_lighting/shaders/render/cluster/build.comp.glsl:L1-L6`
`assets_packs/clustered_lighting/shaders/render/cluster/build.comp.glsl:L15-L18`
`assets_packs/clustered_lighting/shaders/render/cluster/build.comp.glsl:L30-L46`

В `boundedLight` проверяются типы point, spot и rectangle с положительным конечным радиусом.
Directional и ambient попадают во все маски. Проверка конуса прожектора остаётся в освещении.
`assets_packs/clustered_lighting/shaders/render/cluster/grid.glsl:L11-L13`
`assets/engine/shaders/render/portable/lightingBody.glsl:L98-L123`

У непрозрачного пикселя позиция восстанавливается из глубины. У прозрачного берётся `World`.
Поэтому стекло перед стеной может использовать другой слой, хотя занимает те же пиксели.
`assets/engine/shaders/render/portable/lightingBody.glsl:L76-L97`
`assets/engine/shaders/render/portable/forwardTransparentBody.glsl:L70-L87`

### 5.3 Пример с двумя лампами

Пусть в массиве 256 записей, а ячейка \((15,8,10)\) пересекается только с лампами 3 и 34.
Её начало равно \((15+30(8+17\cdot10))\cdot8=42\,840\) слов.
Лампа 3 даёт бит 3 в первом слове, лампа 34 — бит 2 во втором.
Остальные шесть слов нулевые.

`assets_packs/clustered_lighting/shaders/render/cluster/lookup.glsl:L32-L38`

```glsl
    while (cursor.bits == 0u) {
        if (cursor.word >= uint(engine_ClusterParams.Grid.w)) return -1;
        cursor.bits = engine_ClusterMasks.words[cursor.offset + cursor.word++];
    }
    int index = int(cursor.word - 1u) * 32 + findLSB(cursor.bits);
    cursor.bits &= cursor.bits - 1u;
    return index;
```

`findLSB` возвращает позицию младшего установленного бита. Вычитание единицы меняет этот бит
на ноль и ставит единицы правее него. Операция AND сохраняет старшие биты и очищает младший.
После первого чтения `cursor.word=1`, поэтому для индекса требуется вычесть единицу.

Проверить пример можно в Python 3 без запуска движка.

```python
words = [0] * 8
for i in (3, 34):
    words[i // 32] |= 1 << (i % 32)
indices = []
for word, bits in enumerate(words):
    while bits:
        bit = (bits & -bits).bit_length() - 1
        indices.append(32 * word + bit)
        bits &= bits - 1
print(words, indices)
```

Ожидаемый вывод

```text
[8, 4, 0, 0, 0, 0, 0, 0] [3, 34]
```

### 5.4 Граница радиуса и запасной путь

Для point и spot CPU ищет радиус по порогу яркости \(1/255\) с шагом 1.
При интенсивности 1 и затухании \(1/d^2\) значение при \(d=15\) равно \(1/225\),
при \(d=16\) — \(1/256\). Радиус равен 16.
`src/engine/renderModule/light.cpp:L75-L112`

В кластерном варианте на последних 10% радиуса вклад умножается на
\(1-\operatorname{smoothstep}(0.9R,R,d)\). При \(d=15.2\) вес равен 0.5.
У прямоугольника собственный путь с ограничением дальности.
`assets/engine/shaders/render/portable/lightingBody.glsl:L109-L123`
`assets/engine/shaders/render/lib/rectLight.glsl:L59-L77`

Если превышен бюджет или лимит dispatch, `Grid.w=0` вызывает полный перебор.
У корректного перспективного вида `Grid.z` остаётся положительным, и затухание сохраняется.
Для ортографического вида `Grid.z` тоже равен нулю, поэтому используется исходная формула.
`src/engine/renderModule/renderGraph/clusteredLighting.cpp:L110-L131`
`assets_packs/clustered_lighting/shaders/render/cluster/lookup.glsl:L14-L30`

## 6. Стоимость

Память масок равна \(4CM\) байт. При 12 240 ячейках и 256 записях это
\(4\cdot12\,240\cdot8=391\,680\) байт, около 383 КиБ.

Построение проверяет \(CL=3\,133\,440\) пар «ячейка — источник». При 1080p полный проход
по 256 лампам даёт \(2\,073\,600\cdot256=530\,841\,600\) итераций на непрозрачном кадре.
Если в среднем в ячейке 8 ламп, их обход требует около 16.6 млн итераций плюс чтение слов маски.
Это оценка числа операций. Стоимость вычисления BRDF, чтения памяти и проверки сферы различается.

!!! info "Вывод"
    При одной лампе каждая ячейка всё равно занимает одно слово.
    Если все лампы перекрывают весь вид, число вычислений BRDF почти не меняется,
    а построение и чтение масок добавляют работу. Поэтому полезно измерять сумму времени
    `ClusteredLighting`, `Lighting` и `Transparent`.

## 7. Альтернативы и современная практика

!!! abstract "Теория"
    Tiled shading группирует пиксели по двум экранным координатам. При большой разнице глубин
    в одном тайле список ламп разрастается. Третий индекс помогает разделить такие поверхности.
    См. O. Olsson, U. Assarsson «Tiled Shading», Journal of Graphics, GPU, and Game Tools, 2011,
    и O. Olsson, M. Billeter, U. Assarsson «Clustered Deferred and Forward Shading», HPG 2012.

Уплотнённый список индексов экономит память при редком заполнении. Маска имеет предсказуемый размер,
сохраняет исходный порядок и позволяет найти следующую лампу одной битовой операцией.
При 256 источниках маска занимает 32 байта. Столько же занимают восемь 32-битных индексов
без учёта адреса и длины списка.

## 8. Упражнения

1. **Граница слова.** Добавьте к примеру индексы 0, 31, 32 и 255. Проверьте порядок обхода.
   Почему слово для индекса 255 занимает последнее место?
2. **Бюджет.** Для 3840×2160, \(T=16\), \(S=24\), \(L=256\) вычислите размер масок.
   При бюджете 16 МиБ ожидается полный перебор. Какой бюджет в целых МиБ достаточен?
3. **Проверка изображения.** В локальном сценарии `testModule/` сравните три кадра с одинаковым
   светом и выключенным `TemporalJitter`. A — базовый пресет. B — кластерный с бюджетом 1 МиБ
   и тайлом 16. C — тот же тайл с бюджетом 16 МиБ. Для 1080p и 256 записей в B ожидается
   сообщение `CLUSTERED_LIGHTING_FALLBACK mask or dispatch budget`. Сравнивайте линейный HDR
   до tonemap. Различие A и B показывает эффект ограничения дальности. В B и C должны совпадать
   вклады ламп с учётом погрешности вычислений.
4. **Цена отбора.** При фиксированном числе ламп сравните равномерное размещение и плотную группу.
   Запишите время построения масок и обоих потребителей. Объясните, почему число проверок при
   построении совпадает, а число вычислений BRDF может различаться.

## См. также

- [Освещение и тени](../../engine/rendering/lighting-shadows-post.md)
- [C3.2 Deferred shading](deferred.md), [C3.3 Shadow mapping](shadow-mapping.md)
- Wiki `docs/wiki/concepts/clustered-lighting.md`
