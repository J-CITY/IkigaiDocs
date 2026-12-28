---
title: Математическая библиотека
description: Векторы, матрицы, кватернионы, кривые и easing - раскладка в памяти, соглашения, единицы углов, проекции и подозрительные места (после отделения JSON-адаптеров и замены union-swizzle)
verified_at: c5ac025c
---

# Математическая библиотека

## 1. Назначение и границы

`mathModule` - собственная математика движка без внешней зависимости (упоминаний glm в `src` больше нет). Страница описывает типы `Vector2/3/4`, `Matrix3/4`, `Quaternion`, построение матриц вида и проекции, кривые и easing. Что **не** входит: класс `Frustum` и ограничивающие объёмы (`src/engine/renderModule/frustum.h`, см. [culling, E5.7](../rendering/culling.md) и [spatial, E3.6](spatial.md)), физические тензоры инерции (E6.1), сериализация через serdepp (E3.2).

Модуль: `src/engine/mathModule/math.h` (2938 строк), `vector2.h`, `curves.h/.cpp`, `simplexNoise.h/.cpp` (`SimplexNoise` для `Vector2f`/`Vector3f`, `src/engine/mathModule/simplexNoise.h:L1-L8`), `geometry/aabb.h` и новый `geometry/frustumPlanes.h/.cpp` (шесть плоскостей и тест сферы, общий для CPU-отсечения и выбора виртуальной геометрии). Все типы - шаблоны с псевдонимами `Vector3f`, `Matrix4f`, `QuaternionF` и т. д. (`src/engine/mathModule/math.h:L2895-L2918`), пространство имён `IKIGAI::MATH`.

!!! info "Вывод"
    В отличие от glm, здесь нет единой «политики» (один порядок хранения, один угловой формат). Часть API унаследована от учебной физики Миллингтона (`transformInverse`, `addScaledVector`, `setInertiaTensorCoeffs`), часть - от OpenGL-практики (`CreateFrustum`, `CreateView`). Поэтому раздел «единицы углов» и раздел «подозрения» ниже важнее, чем в обычной math-библиотеке.

## 2. Место в архитектуре

```mermaid
flowchart LR
    math["mathModule<br/>math.h, curves"] --> ecs["TransformComponent,<br/>ECS (E2.2)"]
    math --> render["Camera, GameRenderer,<br/>Frustum"]
    math --> phys["physicsModule /<br/>physicsCommon"]
    math --> refl["reflection.h<br/>(Vector2f metadata)"]
    ser["utilsModule/serialization<br/>jsonAdapters.h"] --> math
    ser --> json["nlohmann::json"]
```

`math.h` больше **не** включает `nlohmann/json` и `serdepp`: он тянет только `vector2.h` и стандартные заголовки (`src/engine/mathModule/math.h:L2-L11`). Адаптер `std::array<E,N>` <-> JSON-массив и serde-цепочки `Vector2/3/4`, `Matrix3/4` и `Curve` перенесены в `src/engine/utilsModule/serialization/jsonAdapters.h` (`:L14-L72`), то есть зависимость теперь направлена от слоя сериализации к математике (раньше математика зависела от сериализации). `Matrix4` по-прежнему сериализуется как `{"Data":[16 чисел]}` в порядке хранения (`src/engine/utilsModule/serialization/jsonAdapters.h:L58-L61`).

## 3. Основные типы

| Тип | Файл:строки | Роль |
|---|---|---|
| `Vector2<T>` | `src/engine/mathModule/vector2.h:L43` | 2D-вектор (`x`, `y`, алиасы `width()/heights()`); serde в `src/engine/utilsModule/serialization/jsonAdapters.h:L38-L41` |
| `Swizzle<TT,T,Idx...>` | `src/engine/mathModule/vector2.h:L18-L32` | Представление из указателей на живые скаляры; `v.xy()`, `v.rgb()` - методы, запись через `operator=` |
| `Vector3<T>` | `src/engine/mathModule/math.h:L41` | 3D-вектор: обычные поля `x,y,z`, методы `r()/g()/b()` и swizzle-методы |
| `Vector4<T>` | `src/engine/mathModule/math.h:L414` | 4D-вектор (`x,y,z,w`, методы `r()/g()/b()/a()`) |
| `Matrix3<T>` | `src/engine/mathModule/math.h:L1309` | 3x3, `std::array<T,9>` |
| `Matrix4<T>` | `src/engine/mathModule/math.h:L1709` | 4x4, `std::array<T,16>`, row-major |
| `Quaternion<T>` | `src/engine/mathModule/math.h:L2351` | `x,y,z,w`, по умолчанию (0,0,0,1) |
| `Aabb<N,Scalar>` | `src/engine/mathModule/geometry/aabb.h:L8-L30` | Ось-выровненный бокс для spatial-структур |
| `FrustumPlanes`, `SphereIntersectsFrustum` | `src/engine/mathModule/geometry/frustumPlanes.h:L7-L9`, `src/engine/mathModule/geometry/frustumPlanes.cpp:L4-L11` | Шесть плоскостей с нормалями внутрь; сфера вне, если расстояние до какой-либо плоскости не больше `-radius` |
| `InterpolationType`, `getEasing` | `src/engine/mathModule/curves.h:L43-L84`, `src/engine/mathModule/curves.cpp:L13-L55` | Таблица easing-функций |
| `Curve`, `evaluateAtTime` | `src/engine/mathModule/curves.h:L94`, `src/engine/mathModule/curves.cpp:L57-L88` | Кубическая кривая Безье x(t)->y |
| `FloatKey`, `FloatCurve` | `src/engine/mathModule/curves.h:L121-L133`, `src/engine/mathModule/curves.cpp:L90-L137` | Кусочная кривая по ключам (Step/Linear/Bezier/Easing) |

Константы: `PI = 3.14159265359f`, `EPSILON = 10e-7` (то есть `1e-6`), `TO_RADIANS`, `TO_DEGREES` - `src/engine/mathModule/math.h:L24-L34`. Единичные векторы осей: `Vector3::Forward = (0,0,1)`, `Right = (1,0,0)`, `Up = (0,1,0)` (`src/engine/mathModule/math.h:L2922-L2924`).

!!! info "Вывод"
    Прежнее предупреждение про type punning через `union` снято: `Vector3` и `Vector4` теперь хранят обычные поля `x, y, z[, w]`, а `Swizzle` держит массив указателей на эти поля (`src/engine/mathModule/vector2.h:L18-L32`, `src/engine/mathModule/math.h:L41-L44`). Поведение не зависит от расширения компилятора; цена - swizzle стал методом (`v.xy()`), а не членом (`v.xy`), и представляет собой view, живущий не дольше вектора.

## 4. Потоки данных и последовательности вызовов

### 4.1 Раскладка `Matrix4` в памяти

`Matrix4` хранит 16 элементов в `std::array`, индекс `data[4*row + col]` (`operator()` - `src/engine/mathModule/math.h:L1887-L1893`, `Transpose` - `src/engine/mathModule/math.h:L2137-L2146`). Трансляция лежит в элементах `data[3]`, `data[7]`, `data[11]`:

```cpp
// src/engine/mathModule/math.h:L1936-L1938
	static Matrix4 Translation(const Vector3<T>& translation) {
		return Matrix4(1, 0, 0, translation.x, 0, 1, 0, translation.y, 0, 0, 1, translation.z, 0, 0, 0, 1);
	}
```

\[
M=\begin{pmatrix} m_{00}&m_{01}&m_{02}&t_x\\ m_{10}&m_{11}&m_{12}&t_y\\ m_{20}&m_{21}&m_{22}&t_z\\ 0&0&0&1\end{pmatrix},\qquad v' = M\,v,\quad v=(x,y,z,1)^T
\]

Это **соглашение «вектор-столбец»**: `Matrix4 * Vector3` трактует вектор как точку с \( w=1 \) (`src/engine/mathModule/math.h:L1806-L1812`), `transformDirection` игнорирует трансляцию (`src/engine/mathModule/math.h:L1794-L1800`). Композиция читается справа налево, как в математике:

```cpp
// src/engine/coreModule/ecs/systems/surfaceSystem.cpp:L271-L272
			const auto local
				= MATH::Matrix4f::Translation(localPosition) * rotation * MATH::Matrix4f::Scaling({ instance.Scale, instance.Scale, instance.Scale });
```

Сначала масштаб, затем поворот, затем перенос. Видеокарта же ждёт column-major, поэтому на границе CPU->GPU матрицу **транспонируют**:

- OpenGL: `glUniformMatrix4fv(..., GL_TRUE, mat4.getData())` либо ручной `Transpose` на GLES - `src/engine/renderModule/backends/gl/shaderGl.cpp:L475-L481`.
- Общий UBO кадра: `uboData.View = Transpose(viewMatrix)` - `src/engine/renderModule/gameRenderer.cpp:L639`.
- Кости скиннинга: `Transpose(pose.Current[i])` - `src/engine/renderModule/gameRenderer.cpp:L352`.
- Frustum: плоскости извлекаются из транспонированной `ViewProjection` - `src/engine/renderModule/frustum.cpp:L20-L23`.

!!! abstract "Теория"
    Row-major хранение + вектор-столбец означает, что байтовая раскладка совпадает с раскладкой **row-vector** матриц, то есть с `M^T` в column-major. Поэтому «транспонировать при загрузке» эквивалентно «не транспонировать, но читать в шейдере как `v * M`». Обзор: E. Lengyel, *Foundations of Game Engine Development, Vol. 1: Mathematics* (2016), разделы про матрицы и соглашения.

### 4.2 Умножение матриц и SIMD

`Matrix4::Multiply(left, right)` (`src/engine/mathModule/math.h:L2033-L2097`) считает \( C = A B \), где строка результата - линейная комбинация строк `B`:

\[
C_{i,\cdot}=\sum_{k=0}^{3} A_{ik}\,B_{k,\cdot}
\]

SSE-ветка загружает четыре строки `B` (`_mm_loadu_ps`), а для каждой строки `A` раздаёт скаляры `_mm_set1_ps` и накапливает четыре `mul`+`add`:

```cpp
// src/engine/mathModule/math.h:L2046-L2055
			for (int i = 0; i < 4; ++i) {
				__m128 a0 = _mm_set1_ps(A[i * 4 + 0]);
				__m128 a1 = _mm_set1_ps(A[i * 4 + 1]);
				__m128 a2 = _mm_set1_ps(A[i * 4 + 2]);
				__m128 a3 = _mm_set1_ps(A[i * 4 + 3]);

				__m128 r = _mm_add_ps(_mm_mul_ps(a0, b0), _mm_add_ps(_mm_mul_ps(a1, b1), _mm_add_ps(_mm_mul_ps(a2, b2), _mm_mul_ps(a3, b3))));
				_mm_storeu_ps(C + i * 4, r);
			}
```

NEON-ветка (`vdupq_n_f32`, `vmulq_f32`, `vaddq_f32`) зеркальна (`src/engine/mathModule/math.h:L2056-L2077`). Выбор ветки - по макросам `IKIGAI_USE_SSE` / `IKIGAI_USE_NEON` (`src/engine/mathModule/math.h:L13-L19`), и только для `T = float` (`if constexpr`, `:L2034`); для `double` и `int` работает развёрнутый скалярный вариант (`:L2079-L2097`).

!!! info "Вывод"
    Выигрыш SIMD здесь скромный: 4 broadcast + 16 умножений-накоплений на матрицу. Для батчей (скиннинг сотен костей) важнее выравнивание и загрузка `_mm_loadu_ps` без `alignas(16)` - данные `std::array<float,16>` не гарантированно выровнены на 16, поэтому используются unaligned-load.

### 4.3 Путь матрицы вида и проекции до GPU

```mermaid
sequenceDiagram
    autonumber
    participant C as Camera::calculateViewMatrix
    participant M as Matrix4::CreateView / CreatePerspective
    participant G as GameRenderer
    participant D as Driver (VK/DX12/Metal)
    C->>M: eye, eye+forward, up
    M-->>C: View (row-major, OpenGL-style)
    G->>G: uboData.View = Transpose(View)
    G->>G: projection = Camera::getProjectionMatrix
    G->>G: clipCorrection * projection (не GL)
    G->>D: UBO кадра
```

Реальные места: `src/engine/renderModule/camera.cpp:L142-L150` (вид), `src/engine/renderModule/camera.cpp:L121-L131` (проекция), `src/engine/renderModule/gameRenderer.cpp:L639-L648` (транспонирование и коррекция клип-пространства).

### 4.4 Матрицы проекции и конвенции клип-пространства

`CreatePerspective(fov, aspect, near, far)` принимает **вертикальный** угол обзора в **градусах** и строит несимметричный frustum через `CreateFrustum` (`src/engine/mathModule/math.h:L2217-L2223`):

\[
h = n\tan\frac{\varphi}{2},\qquad w = h\cdot a,\qquad (l,r,b,t)=(-w,w,-h,h)
\]

где \( \varphi \) - fov, \( a \) - aspect, \( n,f \) - ближняя и дальняя плоскости. `CreateFrustum` (`src/engine/mathModule/math.h:L2321-L2339`) записывает:

\[
P=\begin{pmatrix}\frac{2n}{r-l}&0&\frac{r+l}{r-l}&0\\0&\frac{2n}{t-b}&\frac{t+b}{t-b}&0\\0&0&-\frac{f+n}{f-n}&-\frac{2fn}{f-n}\\0&0&-1&0\end{pmatrix}
\]

Это стандартная матрица `glFrustum`: правосторонняя система, камера смотрит вдоль \( -Z \), NDC \( z\in[-1,1] \). Ортографические варианты (`src/engine/mathModule/math.h:L2225-L2256`) устроены так же: `ortho(2,2) = -2/(f-n)`, `ortho(2,3) = -(f+n)/(f-n)`. Вариант `CreateOrthographic(size, aspect, n, f)` симметричен: `top = size`, `right = size*aspect`.

Для Vulkan, Metal и DX12 эту матрицу доводят в рендерере. Проекция умножается слева на `clipCorrection`, которая переводит \( z' = 0.5\,z + 0.5\,w \), то есть диапазон \( [-w,w]\to[0,w] \):

```cpp
// src/engine/renderModule/gameRenderer.cpp:L645-L648
		MATH::Matrix4f clipCorrection = MATH::Matrix4f::Identity;
		clipCorrection(2, 2) = 0.5f;
		clipCorrection(2, 3) = 0.5f;
		projection = clipCorrection * projection;
```

Переворот по Y делается не матрицей, а отрицательной высотой viewport в Vulkan (комментарий `src/engine/renderModule/gameRenderer.cpp:L643-L644`, `src/engine/renderModule/backends/vk/driverVk.cpp:L1497`) и сменой начала viewport в Metal. Подробности - в [rhi, E5.2](../rendering/rhi.md) и [projections](../../course/c0-math/projections.md).

!!! abstract "Теория"
    Вывод матрицы перспективы и разница диапазонов глубины OpenGL \([-1,1]\) и Vulkan/D3D \([0,1]\): Song Ho Ahn, «OpenGL Projection Matrix» (songho.ca) и спецификация Vulkan, раздел Coordinate Transformations (clip volume). Усовершенствование точности (reversed-Z) в движке на уровне `CreatePerspective` не применяется - не найдено.

### 4.5 Матрица вида

`CreateView(eye, look, up)` строит базис камеры: `forward = eye - look` (то есть **вектор назад**), `right = cross(up, forward)`, `v = cross(forward, right)`; строки матрицы - `right`, `v`, `forward`, трансляция - `-dot(eye, axis)` (`src/engine/mathModule/math.h:L2292-L2319`). Камера смотрит в \( -Z \) пространства вида, как в OpenGL, при этом объектная `Vector3::Forward` равна \( +Z \): `Camera::calculateViewMatrix` берёт `forward = rotation * Vector3f::Forward` и передаёт `look = position + forward` (`src/engine/renderModule/camera.cpp:L142-L150`).

### 4.6 Таблица единиц углов

Единицы углов в API **не единообразны**. Таблица - по коду, а не по именам.

| Функция / поле | Файл:строки | Единица | Примечание |
|---|---|---|---|
| `TO_RADIANS(x)`, `TO_DEGREES(x)` | `src/engine/mathModule/math.h:L28-L34` | преобразование | Шаблон, возвращает `auto` |
| `Matrix4::CreatePerspective(fov, ...)` | `src/engine/mathModule/math.h:L2217-L2223` | **градусы** | Вертикальный fov |
| `Camera::fov`, `CameraComponent::Fov` | `src/engine/renderModule/camera.cpp:L130`, `src/engine/coreModule/ecs/components/cameraComponent.h:L28-L29` | градусы | Передаётся в `CreatePerspective` без преобразования |
| `Matrix4::Rotation(angle, axis)` | `src/engine/mathModule/math.h:L1940-L1973` | **радианы** | Сырые `cos`/`sin` |
| `Quaternion(const Vector3& euler)` | `src/engine/mathModule/math.h:L2475-L2493` | **градусы** | x = roll, y = pitch, z = yaw |
| `Quaternion::ToEulerAngles(q)` | `src/engine/mathModule/math.h:L2834-L2852` | **радианы** | x = roll, y = pitch, z = yaw |
| `Quaternion::ToQuaternion(Vector3)` | `src/engine/mathModule/math.h:L2855-L2875` | **радианы** | x = **yaw**, y = pitch, z = **roll** |
| `TransformComponent::getLocalRotationDeg` | `src/engine/coreModule/ecs/components/transform.cpp:L494-L509` | градусы | Обёртка над `ToEulerAngles` + `TO_DEGREES` |
| `AnimLookAtIK`, ограничение угла | `src/engine/skeletalModule/animationLookatIK.cpp:L18-L23`, `src/engine/skeletalModule/poseIK.cpp:L21-L31` | градусы | `arc` ограничивает угол диапазоном 0…180 и переводит в радианы |

Итого: евклидов вход конструктора кватерниона - градусы, выход `ToEulerAngles` - радианы, и обратная функция `ToQuaternion` использует другое назначение осей (x = yaw), чем `ToEulerAngles` (x = roll).

!!! bug "Подозрение"
    `Quaternion::ToQuaternion(ToEulerAngles(q))` по коду не возвращает `q`: `ToEulerAngles` кладёт roll в `x`, а `ToQuaternion` читает `x` как yaw (`src/engine/mathModule/math.h:L2834-L2837`, `src/engine/mathModule/math.h:L2855-L2860`). В `src/` вызовов `ToQuaternion` не найдено (поиск по `ToQuaternion(`), поэтому на практике эффект не проявляется. Тестом не проверялось.

### 4.7 Кватернионы: API

- Конструкторы: из `Matrix3` (`src/engine/mathModule/math.h:L2377`), из `Matrix4` (`:L2412`), из Эйлера в градусах (`:L2475`); `Quaternion(float in)` задаёт только `w` и **неявный** (`src/engine/mathModule/math.h:L2359-L2360`).
- `Normalize` возвращает копию без изменений, если длина < 0.0001 (`src/engine/mathModule/math.h:L2519-L2524`); `IsNormalized` допускает отклонение длины 1e-4 (`:L2590-L2592`).
- `ToMatrix3` / `ToMatrix4` **бросают** `std::logic_error`, если кватернион не нормирован (`src/engine/mathModule/math.h:L2526-L2588`); `ToMatrix4` перед исключением ещё и печатает `printf` (`:L2556`).
- `operator*(Vector3)` вращает вектор без построения матрицы (`src/engine/mathModule/math.h:L2685-L2703`); `RotatePoint` - формула \( v' = v + 2w(q_v\times v) + q_v\times(2\,q_v\times v) \) (`src/engine/mathModule/math.h:L2594-L2599`).
- `Slerp(x, y, a)`: при \( \cos\theta<0 \) отрицает `y` (кратчайший путь), при \( \cos\theta > 1-\varepsilon \) делает lerp без нормализации, иначе \( \frac{\sin((1-a)\theta)\,x+\sin(a\theta)\,z}{\sin\theta} \) (`src/engine/mathModule/math.h:L2799-L2832`). Внутри ветки остались неиспользуемые переменные `xsin1`, `zsin2`, `res`, `res2`, и итог пересчитывается ещё раз.
- `LookAt(forward, up)` - ветвистое преобразование матрицы в кватернион по следу и наибольшей диагонали, форма близка к `LookRotation` из Unity (`src/engine/mathModule/math.h:L2730-L2784`). Численно в рамках страницы не проверялось.
- `addScaledVector(v, scale)` - интегрирование ориентации по Миллингтону: \( q \mathrel{+}= \tfrac12\,(v\,\Delta t, 0)\,q \) (`src/engine/mathModule/math.h:L2786-L2793`); вызывается из физики твёрдых тел (`src/engine/physicsModule/body.cpp:L92`, `src/engine/physicsModule/contacts.cpp:L421`).

!!! abstract "Теория"
    Slerp и сравнение с nlerp: K. Shoemake, «Animating rotation with quaternion curves», SIGGRAPH 1985. Интегрирование угловой скорости в кватернион: I. Millington, *Game Physics Engine Development*, 2nd ed., Morgan Kaufmann (2010), глава «Rotation in 3D». См. также [quaternions](../../course/c0-math/quaternions.md).

### 4.8 `Inverse`

`Matrix4::Inverse` считает обратную через миноры 3x3 (`src/engine/mathModule/math.h:L2148-L2215`): сначала `Determinant(matrix)`; если он **точно** равен нулю, бросает `std::logic_error("Division by 0")`; далее пересчитывает определитель по кофакторам, и если \( |\det|\le \) `EPSILON` (1e-6), **молча возвращает единичную матрицу**:

```cpp
// src/engine/mathModule/math.h:L2163-L2165
		const float det = matrix.getData()[0] * cof0 - matrix.getData()[4] * cof1 + matrix.getData()[8] * cof2 - matrix.getData()[12] * cof3;
		if (fabs(det) <= EPSILON)
			return Identity;
```

Порог `EPSILON` **абсолютный**, а не относительный: он не зависит от масштаба матрицы. У матрицы масштаба \( s \) по трём осям (и \( w=1 \)) определитель равен \( s^3 \), поэтому при \( s\le 0.01 \) (\( s^3\le 10^{-6} \)) `Inverse` вернёт `Identity` для вполне обратимой матрицы. Результат не зависит от `T`: определитель и `detInv` объявлены как `float` (`src/engine/mathModule/math.h:L2149`, `:L2163`, `:L2194`), поэтому `Matrix4d` теряет точность. Поведение для сингулярных матриц непоследовательно (исключение при `det == 0`, `Identity` при \( |\det| \le 10^{-6} \)); код-вызыватель, получивший `Identity`, не отличит это от настоящей единичной матрицы. `Divide(Matrix, Matrix)` реализован как `left * Inverse(right)` (`src/engine/mathModule/math.h:L2107-L2110`).

Отдельно есть «быстрые» обратные для жёстких преобразований: `transformInverse` и `transformInverseDirection` используют транспонированную 3x3 (`src/engine/mathModule/math.h:L1766-L1792`) и **неверны при масштабе** (допускают только поворот + перенос).

### 4.9 Кривые и easing

`InterpolationType` перечисляет 34 easing-варианта плюс `CUSTOM` (`src/engine/mathModule/curves.h:L43-L84`). Значения `QUADRIC_*` - историческое написание, они ссылаются на **quartic** (степень 4), а не на quadratic: см. комментарий в `src/engine/mathModule/curves.h:L51` и повторение указателей в таблице `src/engine/mathModule/curves.cpp:L22-L27`. `getEasing` индексирует статическую таблицу по значению enum, для `CUSTOM` и выхода за границу возвращает `nullptr` (`src/engine/mathModule/curves.cpp:L13-L55`); `getEasingOrLinear` подставляет линейную (`src/engine/mathModule/curves.h:L86-L91`).

Кубическая кривая Безье `Curve{Left, Right, LeftTangent, RightTangent}` вычисляется как

\[
B(u)=(1-u)^3P_0+3u(1-u)^2P_1+3u^2(1-u)P_2+u^3P_3
\]

с контрольными точками \( P_0=\) `mLeft`, \( P_1=\) `mLeftTangent`, \( P_2=\) `mRightTangent`, \( P_3=\) `mRight` (`src/engine/mathModule/curves.cpp:L8-L11`). Для easing по времени нужно решить \( B_x(u)=t \): `evaluateAtTime` после проверки монотонности X-координат контрольных точек выполняет **28 шагов бисекции** по \( u\in[0,1] \) и возвращает \( B_y \) в середине (`src/engine/mathModule/curves.cpp:L57-L88`). Монотонность гарантирует единственность корня: если \( x_0\le x_1\le x_2\le x_3 \), то \( B_x \) неубывает.

`FloatCurve` хранит строго возрастающие ключи и вычисляет значение так: `upper_bound` по времени (O(log n)), локальный параметр \( p=(t-t_a)/(t_b-t_a) \), затем в зависимости от типа сегмента `Step` / `Linear` / `Bezier` (через `evaluateAtTime` на единичном квадрате) / `Easing` (`src/engine/mathModule/curves.cpp:L112-L137`). Валидация ключей выбрасывает `std::invalid_argument` (`src/engine/mathModule/curves.cpp:L90-L110`); `evaluate` вне диапазона ключей возвращает значение ближайшего ключа (clamp).

!!! bug "Подозрение"
    **`bounceEaseInOut`: первая половина считается не по формуле `bounceEaseIn`.** Для \( a<0.5 \) код возвращает \( 0.5\,(1-\mathrm{bounceOut}(2a)) \) (`src/engine/mathModule/curves.cpp:L358-L361`), тогда как `bounceEaseIn(x)` равна \( 1-\mathrm{bounceOut}(1-x) \) (`:L354-L356`). Подстановка: при \( a=0 \) получается \( 0.5\,(1-0)=0.5 \), а не 0; при \( a	o 0.5^- \) - \( 0.5\,(1-1)=0 \), тогда как вторая половина начинается с \( 0.5 \) (`:L362-L364`). Кривая стартует с 0.5, идёт вниз к 0 и затем скачком возвращается к 0.5. Ожидаемая форма первой половины: \( 0.5\,\mathrm{bounceIn}(2a) \). В `testModule/unit/math/curves.cpp` проверяется только `BOUNCE_OUT` (`:L39`). Тестом не проверялось.

!!! abstract "Теория"
    Семейства easing (quad/cubic/elastic/back/bounce) восходят к Роберту Пеннеру: R. Penner, *Programming Macromedia Flash MX* (2002), глава 7. Кривая Безье и алгоритм де Кастельжо: G. Farin, *Curves and Surfaces for CAGD*, 5th ed. Подробнее - [curves](../../course/c0-math/curves.md).

## 5. Жизненный цикл ключевых объектов

Математические типы - значения без владения: нет аллокаций (`std::array`), нет деструкторов с эффектами. Исключения:

- `Matrix4::Identity` и `Zero` - статические `const` члены шаблона, определены в заголовке (`src/engine/mathModule/math.h:L2932-L2935`). Порядок статической инициализации относительно других единиц трансляции в рамках страницы не проверялся.
- Конструктор по умолчанию `Matrix4()` копирует `Identity.data` (`src/engine/mathModule/math.h:L1714-L1716`), поэтому каждая локальная переменная `Matrix4 m;` - единичная, а не нулевая. `Matrix4(T val)` заполняет **только диагональ** (включая `w`) (`:L1717-L1719`), тогда как `Matrix3(T val)` заполняет все 9 элементов (`src/engine/mathModule/math.h:L1321-L1325`).
- `operator==` у `Matrix4` не `const` и сравнивает массивы точно (`src/engine/mathModule/math.h:L1822-L1824`).

## 6. Практические примеры

Типичная сборка мировой матрицы (TRS, вектор-столбец):

```cpp
// src/engine/coreModule/ecs/systems/surfaceSystem.cpp:L264-L270
			auto rotation = MATH::Matrix4f::Rotation(yaw, { 0, 1, 0 });
			if (species.AlignToNormal && !billboard) {
				const auto axis = MATH::Vector3f::Cross({ 0, 1, 0 }, instance.Normal);
				if (axis.dot(axis) > .000001f) {
					rotation = MATH::Matrix4f::Rotation(std::acos(std::clamp(instance.Normal.y, -1.0f, 1.0f)), axis) * rotation;
				}
			}
```

Этот фрагмент показывает единицы: `Matrix4::Rotation` принимает радианы, а `yaw` для billboard получен как `atan2(dx, dz)` (`src/engine/coreModule/ecs/systems/surfaceSystem.cpp:L263`).

Построение вида из кватерниона камеры - `Camera::calculateViewMatrix`:

```cpp
// src/engine/renderModule/camera.cpp:L142-L150
IKIGAI::MATH::Matrix4f Camera::calculateViewMatrix(const MATH::Vector3f& p_position, const MATH::QuaternionF& p_rotation) const {
	const auto up = p_rotation * MATH::Vector3f::Up;
	const auto forward = p_rotation * MATH::Vector3f::Forward;

	return MATH::Matrix4f::CreateView(p_position.x, p_position.y, p_position.z, // Position
		p_position.x + forward.x, p_position.y + forward.y, p_position.z + forward.z, // LookAt (Position + Forward)
		up.x, up.y, up.z // Up Vector
	);
}
```

Расчёт значения кривой анимации (псевдокод по API): `FloatCurve c; c.keys = {{0,0}, {1,1, SegmentInterpolation::Easing, ..., InterpolationType::CUBIC_IN_OUT}}; c.validate(); float v = c.evaluate(0.5f);` - сигнатуры `src/engine/mathModule/curves.h:L121-L133`.

## 7. Конфигурация

Параметров конфигурации нет: JSON-представление - только serde-адаптеры. `Matrix4` сериализуется как `{"Data":[...16 чисел...]}` (`src/engine/utilsModule/serialization/jsonAdapters.h:L58-L61`), `Vector3` - `{"X","Y","Z"}` (`src/engine/utilsModule/serialization/jsonAdapters.h:L43-L46`). Макросы сборки: `IKIGAI_USE_SSE` / `IKIGAI_USE_NEON` выбираются автоматически (`src/engine/mathModule/math.h:L13-L19`); принудительного отключения SIMD-пути переключателем CMake не найдено.

## 8. Ограничения и типичные ошибки

Ниже - наблюдения по коду; каждое помечено как подозрение и **не** подтверждено тестом. Алгебра выполнена вручную.

!!! info "Вывод"
    **Исправлено с момента черновика:** `Matrix4::Rotation` теперь строит стандартную правую активную матрицу поворота для вектора-столбца (комментарий в коде: «Right-handed active rotation of column vectors; storage is row-major»): `r01 = temp.x*axis.y - s*axis.z`, `r10 = temp.y*axis.x + s*axis.z` (`src/engine/mathModule/math.h:L1940-L1973`). Знак теперь совпадает с `Quaternion::ToMatrix4`, где `data[1] = 2xy - 2wz` (`src/engine/mathModule/math.h:L2572`). Прежнее подозрение «противоположный знак» снято. Единицы остаются радианами.

!!! bug "Подозрение"
    **`Quaternion(const Matrix4&)` возвращает сопряжённый кватернион относительно `ToMatrix4`.** В ветке `trace > 0` код берёт `x = (data[6] - data[9]) * k` (`src/engine/mathModule/math.h:L2419-L2425`), где `data[6]=R12`, `data[9]=R21`. Для матрицы от `ToMatrix4` \( R_{12}-R_{21}=-4wx \), а \( k=\frac{1}{4w} \) (так как \( \mathrm{tr}+1=4w^2 \)), значит \( x_{\text{code}}=-x \); аналогично для `y`, `z`. Версия для `Matrix3` использует \( R_{21}-R_{12} \) и возвращает \( +x \) (`src/engine/mathModule/math.h:L2377-L2385`). В ветке `trace <= 0` вычисленная `halfSquare` сразу перезаписывается, а `InvSquare` снова берётся из `trace+1` (`:L2443-L2450`): для поворота на 180 градусов \( \mathrm{tr}+1=0 \) и `1/sqrt(0)` бесконечно. Прежняя реализация `Matrix4::Rotation` с обратным знаком маскировала это расхождение; после её исправления пара `Rotation` + `Quaternion(Matrix4)` согласована уже не взаимно. В актуальном FABRIK этот пример больше не воспроизводится. Обёртка передаёт цель в `IK::solve`, а `arc` строит кватернион по оси и половинному углу (`src/engine/skeletalModule/animFabrikIK.cpp:L9-L25`, `src/engine/skeletalModule/poseIK.cpp:L21-L31`).

    **Выбор опорной компоненты при `trace <= 0` использует `||` вместо `&&`.** Ветка выбирает индекс `i` наибольшей диагонали: `i = 1`, если `m11 > m00`, и затем `i = 2`, если `m22 > m00 || m22 > m11` (`src/engine/mathModule/math.h:L2431-L2437`). Для выбора максимума нужно `&&`. Пример: диагональ \( (m_{00}, m_{11}, m_{22}) = (-0.2,\,-0.9,\,-0.8) \): наибольшая - `m00`, но \( m_{22}>m_{11} \) истинно, и выбирается `i = 2`. Стандартный алгоритм выбирает ветку с наибольшей диагональю, чтобы делить на наибольший знаменатель; здесь это не гарантировано. Это вторая независимая ошибка в той же ветке, дополнительно к `trace + 1` вместо `halfSquare` (`:L2443-L2447`). Не проверялось запуском: в `testModule/unit/math/quaternion.cpp` конструктор из `Matrix4` не тестируется.

!!! bug "Подозрение"
    **`Quaternion::operator-` (опечатка в `y`).** `Quaternion(x - o.x, y - o.x, z - o.z, w - o.w)` вместо `y - o.y` (`src/engine/mathModule/math.h:L2638-L2640`); так же в `operator-=` (`:L2644`) и в скалярном произведении `operator|` (`:L2651`, слагаемое `y * o.x`). Алгебра: \( (0,1,0,0)-(0,1,0,0) \) должно давать нулевой кватернион, код даст \( y=1-0=1 \). Реальных вызовов этих операторов в `src/` не искали; `Slerp` использует `Quaternion::Dot` (корректный, `:L2795-L2797`), а не `operator|`.

!!! info "Вывод"
    **Исправлено с момента черновика:** `Quaternion::operator*=` теперь делегирует `operator*` (`*this = *this * otherQuat`, `src/engine/mathModule/math.h:L2680-L2683`), поэтому `addScaledVector` (`src/engine/mathModule/math.h:L2786-L2793`) и интегратор ориентации тел (`src/engine/physicsModule/body.cpp:L92`) используют корректное произведение Гамильтона (`src/engine/mathModule/math.h:L2673-L2678`). Подозрение снято.

!!! bug "Подозрение"
    **`CreateView`: результат `Normalize` отброшен.** `Vector3<T>::Normalize` статический и возвращает копию (`src/engine/mathModule/math.h:L300-L309`). В перегрузке на `float` вызовы `Vector3<T>::Normalize(forward);` и `Normalize(upXForward);` ничего не меняют (`src/engine/mathModule/math.h:L2265`, `:L2268`), то есть базис не нормируется; в перегрузке на векторы нормирование происходит в конструкторе объекта, а повторные вызовы лишние (`:L2293-L2297`). Практический эффект для камеры мал: `Camera::calculateViewMatrix` подаёт `look = eye + forward` с единичным `forward` и `up` из поворота (`src/engine/renderModule/camera.cpp:L142-L150`), так что `eye - look` единичный и ортогональный `up`. Для произвольных аргументов (например, ветка с `tvecs` в `src/engine/coreModule/ecs/components/cameraComponent.cpp:L287`) строки матрицы не будут единичной длины. Дополнительно, если `up` почти параллелен `forward`, `Cross` даёт нулевой вектор и `Normalize` вернёт нулевой вектор - матрица вырождается без диагностики.

!!! bug "Подозрение"
    **`Matrix4::MakeBiasMatrix` использует другое расположение трансляции.** В остальном трансляция лежит в `data[3,7,11]`, а здесь значения 0.5 стоят в `data[12,13,14]` (`src/engine/mathModule/math.h:L1753-L1756`) - раскладка column-major. Вызовов `MakeBiasMatrix` в `src/engine` не нашлось (поиск по имени), метод также не `static`, поэтому вероятнее всего это неиспользуемый остаток.

Прочие замечания:

- `Matrix4::operator()` возвращает `float&` независимо от `T`, есть только неконстантная версия (`src/engine/mathModule/math.h:L1887-L1893`).
- `Quaternion::Normalize` не нормирует вырожденные кватернионы (длина < 1e-4), `ToMatrix4` выбросит исключение при длине вне `1 ± 1e-4`: после длительной интеграции без периодической нормировки это означает падение, а не деградацию.
- `Vector3::Normalize` возвращает нулевой вектор для нулевого входа (`src/engine/mathModule/math.h:L300-L309`) - безопасно, но скрывает ошибку.

## 9. Связанные уроки курса

- [Векторы и матрицы](../../course/c0-math/vectors-matrices.md) - row-major против column-major, порядок композиции.
- [Проекции](../../course/c0-math/projections.md) - вывод `CreateFrustum`, диапазон глубины \([0,1]\) против \([-1,1]\).
- [Кватернионы](../../course/c0-math/quaternions.md) - Slerp, интегрирование, соответствие матрице.
- [Кривые и easing](../../course/c0-math/curves.md) - Безье, бисекция по x(t), семейство Пеннера.
- Смежные страницы: [spatial и BVH](spatial.md), [контейнеры и память](containers-memory.md).
