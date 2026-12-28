---
title: Разрушение невыпуклых тел - cap, decomposition, CSG-вырез
description: Конвейер concaveDestruction - cook замкнутой оболочки, разбиение плоскостями на выпуклые ячейки, splitSurface с крышками и earcut, вычитание выпуклого резака
verified_at: c5ac025c
---

# Разрушение невыпуклых тел

## 1. Назначение и границы

Страница продолжает [destruction](destruction.md) и описывает режим `Geometry = Concave`: `src/engine/destructionModule/concaveDestruction.cpp` (1110 строк) и заголовок `concaveDestruction.h`. Здесь три операции над одной замкнутой оболочкой:

| Операция | Функция | Результат |
|---|---|---|
| Подготовка коллайдера | `cookConcaveMesh` | поверхность + набор выпуклых ячеек для compound |
| Разрез плоскостью | `sliceConcaveMesh` | один или несколько связных кусков с каждой стороны |
| Вычитание выпуклого резака | `subtractConvexCutter` | оставшиеся и вырезанные куски |

Контракты в заголовке (`src/engine/destructionModule/concaveDestruction.h:L29-L38`): cooker работает с одной замкнутой оболочкой с наружными нормалями, ячейки "разбивают объём поверхности в пределах допуска"; компоненты отрицательной стороны идут перед положительными; внутренняя полость целиком внутри тела (nested shell) не поддерживается.

!!! info "Вывод"
    Это не V-HACD/CoACD (аппроксимирующие разложения по вокселям/кривизне). Алгоритм - **точное** рекурсивное разбиение плоскостями, взятыми из самой поверхности, поэтому ячейки покрывают объём ровно (с проверкой сохранения объёма), но существование разбиения не гарантировано: для сложной формы поиск упирается в лимиты и завершается ошибкой.

## 2. Место в архитектуре

```mermaid
flowchart TD
    M["FractureMesh"] --> CS["cookSurface<br/>(cookClosedSurfaceMesh)"]
    CS --> VNI["validateNoIntersections"]
    VNI --> DEC["decompose<br/>cookCell / partitionCandidates"]
    DEC --> SM["splitMeshes"]
    SM --> SS["splitSurface"]
    SS --> CAP["capSection<br/>sectionLoops, nestLoops, earcut"]
    SM --> CM["connectedMeshes"]
    CSG["subtractConvexCutter"] --> CE["clipExterior"]
    CE --> ACF["addCutterFaces<br/>(splitSurface, bothCaps=false)"]
    ACF --> CB["conformBoundary"]
    CB --> CM
```

Вызывающий - `prepareGeometry` (cook, `src/engine/destructionModule/fracturePreparation.cpp:L36-L59`) и `prepareFracture` (slice / cutout, `:L60-L159`). Вершины нарезки - собственный тип `FractureVertex` (`src/engine/destructionModule/planeSlicer.h:L8-L16`, с `boneIds`/`boneWeights`), а не `Vertex` рендера: модуль не зависит от `renderModule`. Для невыпуклого куска результат оборачивается в `CompoundCollider3D` из выпуклых детей; масса, объём и инерция берутся с **цельной** поверхности, а не из суммы детей (`src/engine/destructionModule/fracturePreparation.cpp:L46-L48`).

## 3. Основные типы

| Тип / функция | Файл:строки | Роль |
|---|---|---|
| `ConcaveSettings` | `src/engine/destructionModule/concaveDestruction.h:L6-L12` | `slicing`, `maximumPieces`, `maximumConvexChildren`, `maximumChildTriangles` |
| `ConcaveGeometry` | `src/engine/destructionModule/concaveDestruction.h:L13-L16` | `ClosedSurfaceMesh surface` + `children` (hull-ячейки) |
| `ConcaveResult` | `src/engine/destructionModule/concaveDestruction.h:L21-L27` | `remaining`, `removed`, `positiveSide`, `error` |
| `CutPlane` | `src/engine/destructionModule/concaveDestruction.h:L17-L20` | точка + нормаль |
| `cookSurface`, `topology` | `src/engine/destructionModule/concaveDestruction.cpp:L73-L91`, `:L92-L106` | валидация меша, топология с атрибутами рендера |
| `validateNoIntersections` | `src/engine/destructionModule/concaveDestruction.cpp:L583-L603` | sweep по оси X + `illegalContacts` |
| `decompose` | `src/engine/destructionModule/concaveDestruction.cpp:L695-L763` | рекурсивное разбиение |
| `partitionCandidates` | `src/engine/destructionModule/concaveDestruction.cpp:L640-L675` | кандидаты-плоскости из самой поверхности |
| `splitSurface` | `src/engine/destructionModule/concaveDestruction.cpp:L371-L446` | разрез оболочки плоскостью + крышки |
| `sectionLoops`, `nestLoops`, `addRing`, `capSection` | `src/engine/destructionModule/concaveDestruction.cpp:L190-L233`, `:L234-L270`, `:L271-L294`, `:L295-L364` | сечение -> контуры -> крышки |
| `connectedMeshes` | `src/engine/destructionModule/concaveDestruction.cpp:L452-L506` | разбиение на связные компоненты |
| `subtractConvexCutter` | `src/engine/destructionModule/concaveDestruction.cpp:L1062-L1109` | CSG-вычитание |

## 4. Cook и декомпозиция

### 4.1 Подготовка и проверка

`cookConcaveMesh` (`src/engine/destructionModule/concaveDestruction.cpp:L1012-L1028`):

1. `validateSettings` (`:L63-L72`): `relativeEpsilon` в `(0, 1e-3]`, `maximumTriangles` 4..8192, `maximumPieces` 2..128, `maximumConvexChildren` 1..128.
2. `epsilon = meshTolerance(mesh, relativeEpsilon)` - допуск от диагонали габарита, не меньше `1e-7`.
3. `cookSurface` (`:L73-L91`): бюджет `треугольников <= maximumTriangles`, `вершин <= 16384` (иначе `length_error`), по одному материалу на треугольник, конечные нескиненные вершины; затем `cookClosedSurfaceMesh` ([collision](collision.md), раздел 6.1).
4. `validateNoIntersections` (`:L1019-L1022`): рёбра и вершины не должны касаться или пересекать чужие треугольники. Треугольники сортируются по `minimum.x`, пары перебираются, пока перекрываются интервалы по X, AABB-фильтр по Y и Z (`:L583-L603`); сама проверка `illegalContacts` (`:L550-L582`) проецирует на доминирующую ось нормали и ищет вершину в треугольнике или собственное пересечение рёбер.
5. `workRemaining = maximumConvexChildren * 8` (`:L1023`) - общий бюджет шагов `decompose`.

### 4.2 `decompose`

`src/engine/destructionModule/concaveDestruction.cpp:L695-L763`. Рекурсия над замкнутой поверхностью:

1. Бюджеты: если `children.size() >= maximumConvexChildren` или `workRemaining == 0` - `length_error` (`:L698-L700`).
2. **Попытка одной ячейкой**: `cookCell` (`:L676-L694`) строит `buildConvexPolyhedron` по поверхности и проверяет лимиты 512/64/256. Если поверхность выпукла - ячейка принимается, при этом считается агрегатный бюджет треугольников (`4 * maximumTriangles` либо `maximumChildTriangles`, `:L703-L710`).
3. Если cooker бросил `invalid_argument` (поверхность невыпукла, `:L711-L714`) - ищется разделяющая плоскость.
4. **Кандидаты** (`partitionCandidates`, `:L640-L675`): плоскость каждого треугольника поверхности. Отбрасываются плоскости, не разделяющие вершины (нужны вершины по обе стороны глубже `4*epsilon`, `:L663-L665`) и дубликаты (почти параллельные, `dot > 1-1e-6`, и совпадающие в пределах `epsilon`, `:L666-L669`). Сортировка по **балансу** \( \min(-d_{\min},\, d_{\max}) \) по убыванию (`:L670`, `:L673`), где \( d_{\min}, d_{\max} \) - минимальное и максимальное знаковое расстояние вершин до плоскости.
5. **Перебор не более 16 кандидатов** (`:L717-L718`). Для каждого: `splitMeshes` на две стороны; пустая сторона - пропуск; перерасход scratch-бюджета (`> 4*maximumTriangles`, `:L736-L738`) - `length_error`. Затем каждая компонента проходит `cookSurface`, проверку минимального объёма и рекурсивный `decompose`; сумма объёмов детей сверяется с объёмом родителя (`validateVolume`, `:L748-L752`).
6. Любая `invalid_argument`/`InsufficientVolume` внутри попытки откатывает `children` и счётчик треугольников и переходит к следующему кандидату (`:L754-L760`). Если кандидаты кончились - `"No supported convex partition was found within the candidate limit"` (`:L762`).

`validateVolume` (`:L614-L619`): допуск \( \max(5\cdot10^{-5}V,\; 4\varepsilon\,\ell^2) \), где \( V \) - ожидаемый объём, \( \varepsilon \) - допуск вершин, \( \ell=\sqrt[3]{V} \) - характерная длина.

!!! abstract "Теория"
    Выпуклая декомпозиция (convex decomposition) нужна, потому что SAT/clipping работают только с выпуклыми телами, см. [collision](collision.md). Классический точный подход - разбиение по плоскостям граней (BSP-подобное, Thibault, Naylor, "Set Operations on Polyhedra Using Binary Space Partitioning Trees", SIGGRAPH 1987); приближённые методы - V-HACD (Mamou, Ghorbel, "A simple and efficient approach for 3D mesh approximate convex decomposition", ICIP 2009) и CoACD (Wei et al., SIGGRAPH 2022).

## 5. Разрез замкнутой оболочки: `splitSurface`

`src/engine/destructionModule/concaveDestruction.cpp:L371-L446`.

1. **Классификация вершин**: расстояние `distance(plane, p)` считается в `double`; вершины, ближе `epsilon`, **проецируются** на плоскость и считаются нулевыми, остальные запоминают знак (`:L372-L388`). Если нет вершин по обе стороны - `split = false` (`:L389-L391`).
2. **Клиппинг треугольников** для каждой стороны: полигон из вершин со знаком (с учётом стороны) `>= 0` плюс точки пересечения рёбер; точка пересечения кешируется в карте `intersections` по отсортированной паре вершин (`:L393-L407`, `:L420-L434`). Общие вершины для соседних треугольников гарантируют отсутствие T-junction и закрытость шва.
3. **Копланарные треугольники** (все вершины на плоскости): отправляются только на ту сторону, куда смотрит их нормаль (`:L413-L419`).
4. Веер из полигона превращается в треугольники через `appendTriangle` (`:L435-L438`) с проверкой вырожденности и бюджета (`:L129-L138`).
5. Крышки: `capSection` для каждой стороны (`:L441-L444`); при `bothCaps = false` строится только крышка стороны 0 (используется резаком).

### 5.1 Контуры сечения

`sectionLoops` (`:L190-L233`): среди рёбер экстерьера выбираются **открытые** (использованные один раз, `count != 2`, `:L195-L198`). Каждое такое ребро обязано лежать в плоскости (допуск `2*epsilon`), иначе "branched or nonplanar boundary" (`:L199-L202`). Рёбра цепочкой связываются через `next[to] = from` (противоположная ориентация, нужная крышке, `:L204-L206`), и обходом получаются замкнутые контуры в координатах \( (u, v) \) плоскости (`:L208-L225`). Знаковая площадь:

\[ A = \sum_{i}\mathrm{orient}(P_0, P_i, P_{i+1}) \]

(в коде накопление без деления на 2; `:L225-L227`). Контур с `|A| <= epsilon^2` или менее трёх точек - ошибка (`:L228-L230`).

### 5.2 Вложенность и дыры

`nestLoops` (`:L234-L270`):

1. Каждая пара контуров (и контур с самим собой) проверяется на **касание и пересечение**: собственное пересечение, касание вершиной ребра - "Cut section loops cross or touch" (`:L235-L255`).
2. Глубина вложенности: контур вложен в другой, если у кандидата большая абсолютная площадь и первая точка внутри (**even-odd** / ray casting, `insideLoop` `:L179-L189`); родителем выбирается минимальный по площади из охватывающих (`:L256-L265`).
3. Согласованность: знак площади должен совпадать с чётностью глубины (внешний контур положителен, дыра отрицательна), иначе "winding disagrees with loop containment" (`:L266-L268`).

Чётная глубина - внешний контур, нечётная - дыра.

### 5.3 Триангуляция крышки earcut

`capSection` (`:L295-L364`):

- Для каждого внешнего контура собираются кольца: он сам и его прямые дети-дыры (`:L306-L317`), вызывается `mapbox::earcut<unsigned>(rings)` (`:L320`; заголовок `<mapbox/earcut.hpp>`, `:L6`; раньше путь вёл в `3rd/assimp/contrib`, теперь это собственная интерфейсная цель `ikigai_earcut` над `3rd/earcut-hpp/include`, приватно линкуемая к `ikigai_physics3d`: `cmake/Physics3D.cmake:L16-L17`, `:L36`).
- `addRing` (`:L271-L294`) предварительно удаляет вершины, лежащие почти на отрезке между соседями (допуск `0.1*epsilon`), оставляя минимум три; индексы earcut переотображаются на исходные (`earcutRemap`).
- Треугольник с отрицательной ориентацией разворачивается (`:L328-L331`).
- **Вставка потерянных коллинеарных вершин**: earcut мог выбросить вершины, лежащие на ребре, а соседний экстерьер их использует. Для каждого ребра треугольника ищутся неиспользованные точки на нём, сортируются по расстоянию и вставляются в границу (`:L331-L349`). Если после вставки граница больше треугольника, добавляется центр веером (`:L350-L360`). Так крышка совпадает с экстерьером до вершины.
- UV крышки считаются проекцией позиции на касательный базис плоскости с `interiorUvScale` (`capVertex`, `:L120-L128`), материал - внутренний (`:L105`).

### 5.4 Компоненты

`connectedMeshes` (`:L452-L506`) делит набор треугольников на связные компоненты по общим рёбрам; открытое ребро - ошибка "Cut output is open" (`:L454-L457`). Лимит кусков: `maximumPieces`, иначе `length_error` (`:L469-L470`). Две компоненты, делящие вершину, - "Cut components touch at a vertex" (`:L480-L482`). Рендер-вершины объединяются, если совпадают все атрибуты (`sameAttributes`, `:L447-L451`), иначе остаются раздельными (шов UV / нормалей сохраняется).

`splitMeshes` (`:L620-L639`) соединяет экстерьер и крышку каждой стороны, проверяет `validateNoIntersections` с допуском `epsilon/4`, затем `connectedMeshes`.

### 5.5 Публичный `sliceConcaveMesh`

`src/engine/destructionModule/concaveDestruction.cpp:L1030-L1060`: cook, проверка пересечений, `splitMeshes`; если одна из сторон пуста - пустой результат (`NoSplit`, `:L1039-L1041`). Иначе все компоненты (сначала отрицательная сторона, потом положительная, `positiveSide` заполняется параллельно) проверяются на минимальный объём, суммарный объём - `validateVolume`. Исключения отображаются: `length_error` -> `BudgetExceeded`, `InsufficientVolume` -> `TooSmall`, `invalid_argument` -> `UnsupportedMesh` (`:L1053-L1059`).

## 6. CSG-вырез выпуклым резаком

`subtractConvexCutter(mesh, cutter, settings)` (`src/engine/destructionModule/concaveDestruction.cpp:L1062-L1109`) вычитает выпуклое тело из невыпуклой оболочки. В `prepareFracture` резак строится из бокса: шесть плоскостей по осям `orientation * e_axis` на расстоянии `halfExtents[axis]` от точки (`src/engine/destructionModule/fracturePreparation.cpp:L75-L84`), параметры валидирует `validBoxCutout` (`:L8-L19`: единичный кватернион, полуразмеры в `[1e-5, 1e4]`).

1. `validateCutter` (`:L764-L822`): 4..12 плоскостей; дубликаты запрещены; **ограниченность** - если по направлению пересечения двух плоскостей нет плоскости с `dot(n, d) > 1e-6`, резак уходит в бесконечность (`:L785-L791`); углы - решение троек плоскостей; нужно не менее 4 вершин; центр обязан быть строго внутри всех плоскостей (`:L809-L820`).
2. `clipExterior` (`:L909-L939`): каждый треугольник оболочки последовательно клиппируется плоскостями резака (`splitPolygon`, `:L829-L863`); часть, оказавшаяся внутри всех плоскостей, идёт в `removed`, внешние остатки - в `remaining`. Копланарное наложение граней резака и источника - ошибка (`:L929-L931`). Возвращает, пересёкся ли резак с оболочкой.
3. Если пересечения нет, проверяется, не лежит ли резак целиком внутри (тогда `removed` непуст): это **замкнутая полость**, для неё нужна поддержка вложенных оболочек, которой нет - `invalid_argument` (`:L1072-L1079`). Резак целиком снаружи даёт пустой результат.
4. `addCutterFaces` (`:L940-L962`): для каждой плоскости резака через `splitSurface(..., bothCaps=false)` получается крышка сечения оболочки; она обрезается остальными плоскостями резака, затем добавляется в `removed` и в зеркальном виде (развёрнутый порядок, инвертированные нормаль и `bitangent`, отражённая `v`-координата) в `remaining` (`:L945-L959`). Это стенки выреза.
5. `conformBoundary` (`:L963-L1009`): независимо клиппированные грани могут оставить вершину на ребре соседа. Для каждого ребра ищутся вершины в пределах `epsilon`, ребро делится по ним, полученное кольцо триангулируется веером от центра (`:L996-L1007`).
6. Финал: пустой `removed` -> `InsufficientVolume`; общий бюджет треугольников; `connectedMeshes` для `remaining` и `removed` (общий лимит кусков), `pieceVolume` и сверка объёма (`:L1084-L1100`).

В `prepareFracture` для выреза `positiveSide` не используется, куски `remaining` считаются Split-результатом, а removed-часть отбрасывается (`src/engine/destructionModule/fracturePreparation.cpp:L91`, `:L131`).

!!! warning "Не подтверждено"
    Куда попадает геометрия `ConcaveResult::removed` после выреза на стороне компонента/рендера: в `prepareFracture` она не упоминается (используется только `cut.remaining`). Возможно, удаляется намеренно (материал вырезан) - но подтверждения нет.

## 7. Практика и бюджеты

Концептуально бюджеты вложены:

| Бюджет | Значение | Где |
|---|---|---|
| Треугольников исходной оболочки | `<= maximumTriangles` (по умолчанию 2048, `<= 8192`) | `cookSurface` `:L74-L76` |
| Работа `decompose` | `maximumConvexChildren * 8` шагов | `:L1023` |
| Кандидатов плоскостей на узел | 16 | `:L717` |
| Scratch-треугольников | `4 * maximumTriangles` | `:L736-L738` |
| Суммарно у ячеек | `4 * maximumTriangles` или `maximumChildTriangles` | `:L704-L707` |
| Ячеек (детей compound) | `maximumConvexChildren` (<= 32) | `:L698` |
| Кусков за разрез | `maximumPieces` | `:L470` |
| Агрегат по всем кускам разреза | остаток `maximumTriangles * 4`, уменьшается на треугольники созданных ячеек | `src/engine/destructionModule/fracturePreparation.cpp:L122`, `:L133-L141` |

Последняя строка таблицы - переменная `remainingChildTriangles` в `prepareFracture`.

## 8. Ограничения и типичные ошибки

- **Только одна оболочка**: отдельные или вложенные оболочки отклоняются ещё в cooker (`"separate or nested shells are unsupported"`).
- **Нет самопересечений и касаний**: `illegalContacts` запрещает даже касание рёбер; модели с зазорами нулевой ширины не пройдут.
- **Разбиение может не найтись**: только плоскости граней, не более 16 на уровень; сложная форма (например, спираль) завершится `UnsupportedMesh` с текстом об отсутствии разбиения.
- **Крышка требует планарной границы**: ветвящееся или неплоское сечение (например, касание плоскостью) - ошибка.
- **Полость внутри тела** (резак строго внутри) не поддерживается.
- **Стоимость**: сортировка по X и попарные проверки - \( O(T\log T + P) \) по числу пар с перекрытием; `BooleanBoundary::weld` и `conformBoundary` - линейный поиск по вершинам (\( O(V^2) \)); `partitionCandidates` - \( O(T\cdot V) \) на узел. На бюджете 2048 треугольников это допустимо, поэтому работа вынесена в фоновый job ([destruction](destruction.md), раздел 7).

!!! bug "Подозрение"
    `src/engine/destructionModule/concaveDestruction.cpp:L1087-L1089`: проверка бюджета `remaining + removed > maximumTriangles` складывает обе части вырезанной оболочки, хотя `removed` отбрасывается (см. выше). Меш-источник в пределах `maximumTriangles`, а добавленные грани резака могут вывести сумму за бюджет раньше, чем это оправдано геометрией. Наблюдение по коду.

## 9. Связанные уроки курса

- [Фрактура](../../course/c6-simulation/fracture.md)
- [SAT и контакты](../../course/c6-simulation/sat-contacts.md)
- [Разрешение контактов](../../course/c6-simulation/contact-resolution.md)
