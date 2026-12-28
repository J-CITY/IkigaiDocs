---
type: entity
title: Математическая библиотека (mathModule)
tags: [foundation, suspected-defect, open-question]
created: 2026-11-08
updated: 2026-11-24
sources: [raw/research/02-utils-math-reflection-profiler.md]
verified_at: c5ac025c
---

# Математическая библиотека

Проверено по коду на коммите c5ac025c. Подробная страница: `handbook/engine/foundation/math.md`.

## Факты

- Модуль: `src/engine/mathModule/math.h` (2938 строк), `vector2.h`, `curves.h/.cpp`, `simplexNoise.h/.cpp`, `geometry/aabb.h`, `geometry/frustumPlanes.h/.cpp`. Пространство имён `IKIGAI::MATH`; псевдонимы `Vector3f`, `Matrix4f`, `QuaternionF` и др.: `src/engine/mathModule/math.h:L2895-L2918`.
- Константы: `PI`, `EPSILON = 10e-7` (= 1e-6), `SLEEP_EPS`, `TO_RADIANS`, `TO_DEGREES`: `src/engine/mathModule/math.h:L24-L34`.
- `math.h` больше не зависит от `nlohmann::json` и serdepp: включает только `vector2.h` и стандартные заголовки (`src/engine/mathModule/math.h:L2-L11`). Serde-цепочки векторов, матриц, `Curve` и адаптер `std::array<E,N>` лежат в `src/engine/utilsModule/serialization/jsonAdapters.h:L13-L71`.
- `Vector3/Vector4` хранят обычные поля, а не union; swizzle - методы, возвращающие `Swizzle` из указателей на поля (`src/engine/mathModule/vector2.h:L18-L32`, `src/engine/mathModule/math.h:L41-L44`).
- `Matrix4` - `std::array<T,16>`, row-major, `data[4*row+col]`; перенос в `data[3,7,11]`; вектор-столбец (`M*v`): `src/engine/mathModule/math.h:L1709-L1712`, `:L1936-L1938`, `:L1806-L1812`.
- На границе GPU матрицы транспонируются: `GL_TRUE` в `src/engine/renderModule/backends/gl/shaderGl.cpp:L475-L481`; `uboData.View = Transpose(...)` в `src/engine/renderModule/gameRenderer.cpp:L639`; кости: `:L352`.
- `Matrix4::Multiply` имеет ветки SSE и NEON только для `float`, скалярный вариант для остальных типов: `src/engine/mathModule/math.h:L2033-L2098`.
- Проекции в стиле OpenGL (правая система, NDC z в [-1,1]): `CreateFrustum` `src/engine/mathModule/math.h:L2321-L2339`, `CreatePerspective` (fov в градусах, вертикальный) `:L2217-L2223`. Для VK/Metal/DX12 в рендерере умножают на `clipCorrection` (z' = 0.5z + 0.5w): `src/engine/renderModule/gameRenderer.cpp:L641-L648`.
- `CreateView(eye, look, up)`: `forward = eye - look`, строки right/up/forward, перенос `-dot(eye, axis)`: `src/engine/mathModule/math.h:L2259-L2319`.
- Единицы углов: `Matrix4::Rotation` - радианы (`:L1939`); `Quaternion(Vector3)` - градусы, x=roll, y=pitch, z=yaw (`:L2474`); `ToEulerAngles` - радианы (`:L2833`); `ToQuaternion` - радианы, x=yaw, z=roll (`:L2854`).
- `Quaternion::ToMatrix3/ToMatrix4` бросают `logic_error` для ненормированного кватерниона: `src/engine/mathModule/math.h:L2526-L2588`.
- `Matrix4::Inverse`: точный ноль определителя - исключение, `|det| <= EPSILON` - тихо `Identity`; вычисления в `float` независимо от `T`: `src/engine/mathModule/math.h:L2148-L2215`.
- Кривые: 34 easing-значения + `CUSTOM`, `QUADRIC_*` = quartic: `src/engine/mathModule/curves.h:L43-L84`, `src/engine/mathModule/curves.cpp:L13-L55`. `evaluateAtTime` - 28 шагов бисекции по x(u): `src/engine/mathModule/curves.cpp:L57-L88`. `FloatCurve::evaluate` - `upper_bound`, O(log n): `:L112-L137`.
- `FrustumPlanes` (6 плоскостей) и `SphereIntersectsFrustum` вынесены в math: `src/engine/mathModule/geometry/frustumPlanes.h:L7-L9`, `src/engine/mathModule/geometry/frustumPlanes.cpp:L4-L11`; `RENDER::Frustum` хранит их (`src/engine/renderModule/frustum.h:L41`).

## Подозрения (не подтверждены тестом)

- `Quaternion(const Matrix4&)` на выходе сопряжён относительно `ToMatrix4` (ветка trace > 0), в ветке trace <= 0 используется `trace + 1`: `src/engine/mathModule/math.h:L2412-L2471`. Раньше расхождение маскировал обратный знак `Matrix4::Rotation`. В актуальном FABRIK этот пример больше не воспроизводится. Обёртка передаёт цель в `IK::solve`, а `arc` строит кватернион по оси и половинному углу (`src/engine/skeletalModule/animFabrikIK.cpp:L9-L25`, `src/engine/skeletalModule/poseIK.cpp:L21-L31`).
- Там же выбор опорной диагонали при trace <= 0: `if (m22 > m00 || m22 > m11) i = 2` вместо `&&` (`src/engine/mathModule/math.h:L2431-L2437`): при диагонали (-0.2, -0.9, -0.8) выбирается `i = 2`, хотя наибольшая `m00`.
- `Matrix4::Inverse`: порог `|det| <= EPSILON` абсолютный (`:L2164`), у матрицы равномерного масштаба `s` определитель `s^3`, поэтому при `s <= 0.01` возвращается `Identity` для обратимой матрицы.
- `bounceEaseInOut`: первая половина `0.5*(1 - bounceOut(2a))` вместо `0.5*bounceIn(2a)`; при `a = 0` значение 0.5, на `a -> 0.5` - 0, затем скачок к 0.5 (`src/engine/mathModule/curves.cpp:L358-L364`). Тесты (`testModule/unit/math/curves.cpp:L39`) проверяют только `BOUNCE_OUT`.
- `Quaternion::operator-`, `-=`, `operator|`: `y` берётся из `other.x`: `src/engine/mathModule/math.h:L2638-L2640`, `:L2644`, `:L2651`.
- `CreateView` (float-перегрузка): результаты `Normalize` отброшены: `src/engine/mathModule/math.h:L2265`, `:L2268`. Vector-перегрузка нормирует в конструкторе (`:L2293-L2297`), повторы избыточны.
- `MakeBiasMatrix` кладёт перенос в `data[12..14]`: `src/engine/mathModule/math.h:L1753-L1756`; вызовов нет.
- `ToQuaternion(ToEulerAngles(q))` меняет roll и yaw местами; вызовов `ToQuaternion` в `src/` нет.

## История изменений

- Исправлено: `Matrix4::Rotation` теперь стандартная правая матрица для вектора-столбца (`src/engine/mathModule/math.h:L1940-L1973`), согласована с `ToMatrix4`; прежнее подозрение снято.
- Исправлено: `Quaternion::operator*=` делегирует `operator*` (`src/engine/mathModule/math.h:L2680-L2683`); подозрение снято, `addScaledVector` (`:L2786-L2793`) корректен.
- Union в `Vector3/Vector4` убран (type punning больше нет); JSON-адаптеры вынесены из `math.h`; упоминаний glm в `src` нет.
- Новое: `simplexNoise.h`, `geometry/frustumPlanes.*`.
- С `3d53a5a6` в `math.h` добавлен `#include <cstdint>` (L5), поэтому все номера строк ниже L5 сдвинулись на +1; индексы `std::uint8_t` у `Matrix4::operator()/setRow/...` без смены поведения. Появились модульные тесты `testModule/unit/math/` (vector2/3/4, matrix3/4, quaternion, aabb, curves; `testModule/CMakeLists.txt:L22-L29`) - перечисленные подозрения они не покрывают.

## Открытые вопросы

- `AnimLookAtIK` передаёт предел в `IK::solve`. Ограничение в градусах и переход к радианам находятся в `arc` (`src/engine/skeletalModule/animationLookatIK.cpp:L18-L23`, `src/engine/skeletalModule/poseIK.cpp:L21-L31`, `src/engine/skeletalModule/poseIK.cpp:L176`).
- Влияние конструктора `Quaternion(Matrix4)` на текущие игровые сцены не установлено.
- Порядок статической инициализации `Matrix4::Identity` относительно других единиц трансляции.
- Связанные страницы: [[spatial-indexes]], [[allocators]], [[profiler]].
