---
title: "C0.2 Проекции и clip space"
description: "Вывод перспективной и ортографической матриц, clip space и NDC, глубина [-1,1] против [0,1], Y-flip, reversed-Z и точность глубины; как IkigaiEngine приводит OpenGL-проекцию к Vulkan/DX12/Metal"
verified_at: 8759b97a
---

# C0.2 Проекции и clip space

Урок C0.1 закончился на пространстве вида: камера в начале координат, базис камеры совпадает с осями. Здесь сделаем последний шаг цепочки: от точки в пространстве вида до пикселя и значения в depth-буфере. Справочник по API - [Математическая библиотека](../../engine/foundation/math.md), разд. 4.3-4.4; детали бэкендов - [RHI](../../engine/rendering/rhi.md).

Предпосылки: C0.1 (однородные координаты, соглашение «вектор-столбец», row-major хранение).

## 1. Задача

Растеризатор GPU умеет работать только с одним фиксированным объёмом: **clip space**, где видимы точки с \( -w\le x\le w \), \( -w\le y\le w \) и \( z \) в диапазоне, заданном API. Камера же описывается человеческими параметрами: угол обзора, соотношение сторон, ближняя и дальняя плоскости. Матрица проекции переводит усечённую пирамиду (frustum) камеры в этот объём так, чтобы

1. после деления на \( w \) перспектива получилась «сама» (далёкое меньше);
2. глубина осталась монотонной, чтобы z-test работал;
3. всё это было **линейным** в однородных координатах, то есть одной матрицей 4x4, которую можно склеить с видом и моделью.

Сложность в том, что четыре API определяют clip space по-разному: OpenGL кладёт \( z_{ndc} \) в \( [-1,1] \), Vulkan, D3D12 и Metal - в \( [0,1] \); у Vulkan ось \( y \) NDC смотрит вниз, у остальных вверх; у текстур render target'ов первая строка - верхняя везде, кроме OpenGL. Движок с четырьмя бэкендами должен где-то эти различия поглотить. В IkigaiEngine это решено так: **CPU-матрицы всегда в конвенции OpenGL**, а коррекция делается в одном месте перед загрузкой в UBO и в драйверах (раздел 5).

## 2. Базовые понятия

- **Пространство вида** (view space). В движке правое, камера смотрит вдоль \( -Z \), \( +Y \) - вверх (C0.1, разд. 5; `src/engine/mathModule/math.h:L2291-L2318`). Глубина точки перед камерой: \( d = -z_v > 0 \).
- **Clip space** - однородные координаты \( (x_c, y_c, z_c, w_c) = P\,(x_v,y_v,z_v,1)^T \). Отсечение треугольников делается здесь, до деления, потому что после деления точки за камерой (\( w_c<0 \)) «перепрыгивают» вперёд.
- **NDC** (normalized device coordinates) - \( (x_c,y_c,z_c)/w_c \). Видимый объём - куб \( [-1,1]^2\times[z_{min},1] \), где \( z_{min} = -1 \) (GL) или \( 0 \) (VK/D3D/Metal).
- **Viewport transform** - фиксированная функция: \( x_{win} = x_0 + \tfrac{(x_{ndc}+1)}{2}W \), аналогично \( y \), а глубина \( z_{win} = z_{near}^{vp} + z_{ndc}'(z_{far}^{vp}-z_{near}^{vp}) \), где \( z_{ndc}' \) - NDC-глубина, приведённая к \( [0,1] \).
- **fovY** \( \varphi \) - вертикальный угол обзора; **aspect** \( a = W/H \).
- **Frustum** - усечённая пирамида, задаваемая на ближней плоскости прямоугольником \( [l,r]\times[b,t] \) и расстояниями \( n \) (near) и \( f \) (far).

```mermaid
flowchart LR
    O["object"] -->|"Model"| W["world"]
    W -->|"View<br/>CreateView"| V["view: камера в 0,<br/>смотрит в -Z"]
    V -->|"Projection<br/>CreatePerspective"| C["clip (GL): z in [-w,w]"]
    C -->|"clipCorrection<br/>(VK / DX12 / Metal)"| C2["clip: z in [0,w]"]
    C2 -->|"/ w"| N["NDC"]
    N -->|"viewport<br/>(VK: height < 0)"| P["пиксель + depth"]
```

## 3. Математика

### 3.1 Перспектива: x и y

Точка \( (x_v,y_v,z_v) \) проецируется на ближнюю плоскость \( z=-n \) лучом из начала координат. По подобию треугольников

\[
x_p = \frac{n\,x_v}{-z_v},\qquad y_p = \frac{n\,y_v}{-z_v}.
\]

Отрезок \( [l,r] \) ближней плоскости должен перейти в \( [-1,1] \) линейно: \( x_{ndc} = \frac{2x_p}{r-l} - \frac{r+l}{r-l} \). Подставляем \( x_p \) и выбираем \( w_c = -z_v \), чтобы деление на \( w \) сделало перспективу за нас:

\[
x_{ndc} = \frac{1}{-z_v}\left(\frac{2n}{r-l}x_v + \frac{r+l}{r-l}z_v\right)
\;\Rightarrow\;
x_c = \frac{2n}{r-l}x_v + \frac{r+l}{r-l}z_v,\quad w_c=-z_v .
\]

Аналогично \( y_c = \frac{2n}{t-b}y_v + \frac{t+b}{t-b}z_v \). Значит строка 3 матрицы - \( (0,0,-1,0) \), а члены \( \frac{r+l}{r-l} \), \( \frac{t+b}{t-b} \) стоят в **столбце z**, а не в столбце переноса: несимметричный frustum - это сдвиг, пропорциональный глубине.

### 3.2 Перспектива: глубина

\( z_c \) не может зависеть от \( x_v,y_v \) (плоскость \( z=\text{const} \) должна остаться плоскостью), поэтому \( z_c = A z_v + B \), и

\[
z_{ndc} = \frac{A z_v + B}{-z_v}.
\]

**Диапазон OpenGL \( [-1,1] \).** Условия \( z_v=-n\mapsto-1 \) и \( z_v=-f\mapsto 1 \) дают систему \( -An+B=-n \), \( -Af+B=f \). Вычитая, \( -A(f-n) = f+n \):

\[
A_{GL} = -\frac{f+n}{f-n},\qquad B_{GL} = -n + A n = -\frac{2fn}{f-n}.
\]

**Диапазон \( [0,1] \)** (Vulkan, D3D, Metal). Условия \( -An+B=0 \), \( -Af+B=f \):

\[
A_{01} = -\frac{f}{f-n},\qquad B_{01} = -\frac{fn}{f-n}.
\]

Итог для GL (функция `glFrustum`):

\[
P_{GL}=\begin{pmatrix}\frac{2n}{r-l}&0&\frac{r+l}{r-l}&0\\0&\frac{2n}{t-b}&\frac{t+b}{t-b}&0\\0&0&-\frac{f+n}{f-n}&-\frac{2fn}{f-n}\\0&0&-1&0\end{pmatrix}.
\]

Удобно записать глубину через \( d=-z_v>0 \). Для \( [0,1] \):

\[
z_{01}(d) = \frac{f\,(d-n)}{(f-n)\,d},\qquad z_{01}(n)=0,\; z_{01}(f)=1 .
\]

Это гипербола по \( d \): \( z_{01} \) линейна по \( 1/d \). Обращение (линеаризация глубины): \( d = \dfrac{fn}{f - z_{01}(f-n)} \).

### 3.3 Из GL в [0,1] одной матрицей

Можно не строить вторую матрицу, а домножить GL-матрицу слева на \( C \), где \( z' = \tfrac12 z_c + \tfrac12 w_c \), то есть \( C = I \) с \( C_{22}=C_{23}=\tfrac12 \). Проверим: третья строка \( CP_{GL} \) равна \( \tfrac12(\text{строка 2}) + \tfrac12(\text{строка 3}) \):

\[
A' = \tfrac12\Big(-\tfrac{f+n}{f-n}\Big) + \tfrac12(-1) = -\frac{f}{f-n} = A_{01},\qquad
B' = \tfrac12\Big(-\tfrac{2fn}{f-n}\Big) + \tfrac12\cdot 0 = -\frac{fn}{f-n} = B_{01}.
\]

Совпадение точное, и оно не зависит от того, перспектива это или ортография: \( z_{ndc}' = \tfrac12 z_{ndc} + \tfrac12 \) - аффинная замена NDC-диапазона.

### 3.4 Симметричная перспектива и \( P_{11} = \cot(\varphi/2) \)

Для симметричного frustum \( t=-b = n\tan\frac{\varphi}{2} \), \( r=-l = a\,t \). Тогда

\[
P_{11} = \frac{2n}{t-b} = \frac{2n}{2n\tan(\varphi/2)} = \cot\frac{\varphi}{2},\qquad P_{00} = \frac{\cot(\varphi/2)}{a}.
\]

\( n \) сокращается: масштаб изображения зависит только от угла обзора. Отсюда полезный пересчёт «мировой размер → пиксели»: отрезок длины \( e \) на глубине \( d \) занимает \( e\,P_{11}H/(2d) \) пикселей (\( H \) - высота viewport). Этим пользуется выбор LOD в [C5.5](../c5-virtual-geometry/screen-space-error.md).

### 3.5 Ортография

Нужна аффинная замена \( [l,r]\to[-1,1] \), \( [b,t]\to[-1,1] \), \( z_v\in[-n,-f]\to[-1,1] \), с \( w_c=1 \):

\[
x_{ndc} = \frac{2x_v}{r-l} - \frac{r+l}{r-l},\qquad
z_{ndc} = -\frac{2}{f-n}z_v - \frac{f+n}{f-n}.
\]

Проверка: при \( z_v=-n \) получаем \( \frac{2n-(f+n)}{f-n} = -1 \), при \( z_v=-f \) - \( +1 \). Глубина линейна по \( d \), поэтому ортография не страдает от гиперболического распределения точности (3.7). \( P_{11} = 2/(t-b) \).

### 3.6 Ось Y

| API | \( y_{ndc}=+1 \) это | Начало окна / render target |
|---|---|---|
| OpenGL | верх | нижний левый угол |
| D3D12 | верх | верхний левый |
| Metal | верх | верхний левый |
| Vulkan | **низ** | верхний левый |

Различия две: направление \( y \) в NDC (только Vulkan) и где лежит строка 0 текстуры (все, кроме GL). Способы поглотить первое: (а) отрицательная высота viewport (Vulkan 1.1 / `VK_KHR_maintenance1`), (б) \( P_{11}\to-P_{11} \) в проекции, (в) `gl_Position.y = -gl_Position.y` в шейдере. Все три меняют видимый **порядок обхода** (winding) треугольников, поэтому вместе с ними переключают front face. Второе различие касается не проекции, а адресации: экранный \( uv \), посчитанный из NDC как \( 0.5\,xy_{ndc}+0.5 \), на не-GL API нужно читать как \( (u, 1-v) \).

### 3.7 Точность глубины и reversed-Z

Производная \( z_{01}(d) \) из 3.2:

\[
\frac{dz_{01}}{dd} = \frac{fn}{(f-n)\,d^2}\approx\frac{n}{d^2}\quad (f\gg n).
\]

Если хранимое значение квантовано с шагом \( \varepsilon(z) \), то разрешение по расстоянию

\[
\Delta d \approx \varepsilon(z)\,\frac{(f-n)\,d^2}{fn}.
\]

Пример: \( n=0.1 \) м, \( f=1000 \) м, \( d=100 \) м. Тогда \( z_{01}\approx 0.9991 \) и \( dz/dd\approx 10^{-5} \) м\(^{-1}\).

- **24-bit UNORM**: \( \varepsilon = 2^{-24}\approx 6\cdot10^{-8} \) равномерно, \( \Delta d\approx 6 \) мм.
- **32-bit float, обычная глубина**: около 1 шаг float - \( 2^{-24} \) (мантисса 23 бита в \( [0.5,1) \)), то есть **тот же** \( \Delta d\approx 6 \) мм. Плотность float у нуля пропадает зря: там лежит только узкий слой у near-плоскости.
- **32-bit float, reversed-Z** (near \( \mapsto 1 \), far \( \mapsto 0 \)): \( z_{rev}(d) = 1 - z_{01}(d) = \dfrac{n\,(f-d)}{(f-n)\,d} \approx 9\cdot10^{-4} \). Шаг float там \( 2^{-11}\cdot2^{-23} = 2^{-34}\approx 6\cdot10^{-11} \), и \( \Delta d \approx 6 \) мкм - в ~1000 раз лучше.

Почему это работает: гипербола \( 1/d \) сжимает дальние расстояния к одному концу диапазона, а float сгущён у нуля. Reversed-Z ставит оба эффекта навстречу друг другу, и относительная точность по \( d \) становится почти постоянной. Предел \( f\to\infty \) даёт \( z_{rev} = n/d \) и строку глубины \( (0,0,0,n) \): дальняя плоскость пропадает вовсе.

В конвенции OpenGL \( [-1,1] \) трюк не работает: после деления \( z_{ndc} \) переводится в окно как \( 0.5z+0.5 \) с фиксированной точностью, и сгущение float у нуля NDC теряется на этом сложении. Нужен `glClipControl(..., GL_ZERO_TO_ONE)` (OpenGL 4.5).

## 4. Алгоритм по шагам

Каждый кадр, для основной камеры (псевдокод по `GameRenderer::renderScene`):

```text
V  = CreateView(eye, eye + q*Forward, q*Up)                 # GL-вид, -Z вперёд
P  = CreatePerspective(fovDeg, W/H, n, f)                  # GL-проекция, z in [-1,1]
frustum = planes(P * V)                                    # culling в GL-конвенции
if backend in {Vulkan, Metal, DX12}:
    P = C_half * P                                         # z' = 0.5 z + 0.5 w  -> [0,1]
if upscaler or TAA:
    J = I; J[0][3] = 2*jx/Wr; J[1][3] = (GL ? +2 : -2)*jy/Hr
    P = J * P                                              # субпиксельный сдвиг в NDC
UBO.View = transpose(V); UBO.Projection = transpose(P)     # row-major -> GLSL
Frame.InvViewProjection = transpose(inverse(P * V))
Frame.CameraParams = (n, f, depthIs01, flipTextureY)
driver: Vulkan viewport height < 0; front face swapped on VK / DX12 / Metal
```

Почему джиттер - тоже умножение слева: \( J \) прибавляет к \( x_c \) величину \( j\,w_c \), после деления это постоянный сдвиг \( j \) в NDC, одинаковый на всех глубинах. Это и есть «сдвиг на долю пикселя».

## 5. Как это сделано в IkigaiEngine

### 5.1 Построение проекции

`CreatePerspective` принимает **вертикальный** fov в **градусах** и делегирует `CreateFrustum` с симметричным прямоугольником (3.4):

`src/engine/mathModule/math.h:L2216-L2222`
```cpp
	static Matrix4 CreatePerspective(float fov, float aspectRatio, float zNear, float zFar) {
		const float tangent = tanf(fov / 2.0f * PI / 180.0f);
		const float height = zNear * tangent;
		const float width = height * aspectRatio;

		return CreateFrustum(-width, width, -height, height, zNear, zFar);
	}
```

`CreateFrustum` записывает ровно \( P_{GL} \) из 3.2 в row-major индексы (`data[2]` - элемент \( (0,2) \), `data[14]` - \( (3,2) \)):

`src/engine/mathModule/math.h:L2326-L2337`
```cpp
		Matrix4 Frustum;

		Frustum.data[0] = maxView / width;
		Frustum.data[5] = maxView / height;
		Frustum.data[2] = (right + left) / width;
		Frustum.data[6] = (top + bottom) / height;
		Frustum.data[10] = (-zFar - zNear) / zRange;
		Frustum.data[14] = -1.0f;
		Frustum.data[11] = (-maxView * zFar) / zRange;
		Frustum.data[15] = 0.0f;

		return Frustum;
	}
```

`maxView = 2n`, поэтому `data[11]` \( = -2fn/(f-n) \). Обратите внимание: `Frustum` начинается как единичная матрица (конструктор по умолчанию, C0.1 разд. 5.1), и неиспользованные элементы равны нулю, кроме `data[15]`, который явно обнулён. Ортография (`src/engine/mathModule/math.h:L2224-L2256`) совпадает с 3.5; перегрузка `CreateOrthographic(size, aspect, n, f)` трактует `size` как **половину** высоты (`top = size`). Юнит-тест проверяет ортографию: \( z=-1\mapsto-1 \), \( z=-3\mapsto 1 \) (`testModule/unit/math/matrix4.cpp:L62-L66`); теста на перспективу нет.

Камера выбирает между ними по `projectionMode`, aspect берёт из размера окна (`src/engine/renderModule/camera.cpp:L121-L135`). Сравнение с учебником: обычно fov задают в радианах (glm `perspective`), здесь - в градусах, и `CameraComponent::Fov` хранится в градусах (`src/engine/coreModule/ecs/components/cameraComponent.h:L28-L29`).

### 5.2 Коррекция clip space для Vulkan, DX12 и Metal

`src/engine/renderModule/gameRenderer.cpp:L639-L649`
```cpp
	uboData.View = MATH::Matrix4f::Transpose(cameraComponent.getCamera().getViewMatrix());
	auto projection = cameraComponent.getCamera().getProjectionMatrix();
	if (DriverInterface::settings.backend == RenderSettings::Backend::VULKAN || DriverInterface::settings.backend == RenderSettings::Backend::METAL
		|| DriverInterface::settings.backend == RenderSettings::Backend::DIRECTX12) {
		// OpenGL-style projection (NDC z in [-1, 1]); Vulkan/Metal clip space uses z in [0, 1].
		// Y flip: DriverVk negative viewport height; DriverMetal flips viewport origin in applyFixedState.
		MATH::Matrix4f clipCorrection = MATH::Matrix4f::Identity;
		clipCorrection(2, 2) = 0.5f;
		clipCorrection(2, 3) = 0.5f;
		projection = clipCorrection * projection;
	}
```

Это матрица \( C \) из 3.3, и вывод там показывает, что результат совпадает с «родной» \( [0,1] \)-матрицей до последнего бита формулы (с точностью до округления float). Тени делают то же самое для всех не-GL бэкендов (бэкендов ровно четыре, `src/engine/renderModule/backends/interface/driverInterface.h:L72`), плюс отдельный Y-flip для граней кубической карты:

`src/engine/renderModule/gameRenderer.cpp:L1656-L1668`
```cpp
			if (DriverInterface::settings.backend != RenderSettings::Backend::OPENGL) {
				auto correction = MATH::Matrix4f::Identity;
				correction(2, 2) = .5f;
				correction(2, 3) = .5f;
				proj = correction * proj;
			}
			// Cube addressing has the same -Y face rule on all APIs. Explicit APIs
			// reverse the viewport Y convention; compensate only capture projection.
			if (cube && DriverInterface::settings.backend != RenderSettings::Backend::OPENGL) {
				auto flip = MATH::Matrix4f::Identity;
				flip(1, 1) = -1;
				proj = flip * proj;
			}
```

!!! info "Вывод"
    Главное архитектурное решение - **коррекция применяется только к копии, уходящей на GPU**. Frustum для culling строится из нескорректированной GL-матрицы (`src/engine/renderModule/camera.cpp:L37-L39`, для теней `src/engine/renderModule/gameRenderer.cpp:L1647`), и его ближняя плоскость - это «строка 3 + строка 2», то есть \( z_c\ge -w_c \), условие GL (`src/engine/renderModule/frustum.cpp:L60-L63`). Редактор строит луч из курсора через обратную GL-проекцию с \( z_{ndc}=-1 \) у near (`src/engine/editorModule/guizmoWindow.cpp:L167-L177`). Все CPU-потребители видят одну конвенцию, а различия API живут в двух местах рендерера и в драйверах. Цена - каждый новый путь отправки матрицы на GPU обязан не забыть коррекцию; тени показывают, что код для этого дублируется, а не выносится в функцию.

`ProjectionScale` для LOD virtual geometry берётся как `renderSize.y * P(1,1) * 0.5` из нескорректированной по джиттеру проекции (`src/engine/renderModule/gameRenderer.cpp:L823`); \( C \) строку 1 не трогает, так что это ровно \( H\cot(\varphi/2)/2 \) из 3.4.

### 5.3 Ось Y в драйверах

Vulkan переворачивает \( y \) отрицательной высотой viewport и сдвигом начала на высоту:

`src/engine/renderModule/backends/vk/driverVk.cpp:L1429-L1437`
```cpp
	auto viewport = vk::Viewport()
						.setX(value.mPosition.x)
						.setY(value.mPosition.y + value.mSize.y)
						.setWidth(value.mSize.x)
						.setHeight(-value.mSize.y)
						.setMinDepth(value.mMinDepth)
						.setMaxDepth(value.mMaxDepth);

	cmdlist.setViewport(0, { viewport });
```

Поэтому в проекции Vulkan нет \( -P_{11} \), и матрица одинакова для VK, DX12 и Metal. Порядок обхода переключается в каждом драйвере: Vulkan меняет `CW`/`CCW` местами (`src/engine/renderModule/backends/vk/driverVk.cpp:L1497-L1503`), D3D12 ставит `FrontCounterClockwise` для движкового `CW` (`src/engine/renderModule/backends/dx12/driverDx12.cpp:L2057-L2058`), Metal делает то же (`src/engine/renderModule/backends/metal/driverMetal.mm:L700-L701`). Metal ещё переводит прямоугольник viewport из GL-соглашения «начало снизу» в своё «начало сверху»: `originY = passHeight - y - height` (`src/engine/renderModule/backends/metal/driverMetal.mm:L677-L678`).

Второе различие из 3.6 - адресация текстур - решается в шейдерах флагом `CameraParams.w`. Рендерер заполняет `CameraParams`:

`src/engine/renderModule/gameRenderer.cpp:L732-L733`
```cpp
	const float zeroToOne = DriverInterface::settings.backend == RenderSettings::Backend::OPENGL ? 0.0f : 1.0f;
	mFrameData.CameraParams = { cameraComponent.getNear(), cameraComponent.getFar(), zeroToOne, zeroToOne };
```

Смысл компонент задокументирован в структуре: near, far, «глубина в \( [0,1] \)», «направление Y текстуры» (`src/engine/renderModule/gameRenderer.h:L636`). Обе последние компоненты получают одно значение: случайно, но на четырёх существующих бэкендах «z в [0,1]» и «строка 0 сверху» совпадают. Шейдер восстанавливает мировую позицию из depth-буфера, учитывая оба флага:

`assets/engine/shaders/render/portable/lightingBody.glsl:L29-L30`
```glsl
uv.y=mix(uv.y,1-uv.y,engine_Frame.CameraParams.w);
vec4 h=engine_Frame.InvViewProjection*vec4(uv*2.0-1.0,mix(depth*2.0-1.0,depth,engine_Frame.CameraParams.z),1);
```

Для GL сохранённая глубина - это \( 0.5z_{ndc}+0.5 \), поэтому её возвращают в NDC как `depth*2-1`; для остальных глубина уже равна \( z_{ndc} \). Полноэкранный вершинный шейдер переворачивает \( uv \) тем же флагом (`assets/engine/shaders/render/portable/fullscreen.vert.glsl:L10`), а джиттер по \( y \) берёт знак \( -2 \) для не-GL (`src/engine/renderModule/gameRenderer.cpp:L1051-L1054`, `src/engine/renderModule/gameRenderer.cpp:L1061`), потому что джиттер задан в пикселях текстуры, а их \( y \) растёт вниз.

!!! info "Вывод"
    Два независимых факта API (диапазон глубины и ориентация строк текстуры) закодированы двумя полями, но вычисляются одним булевым `zeroToOne`. Если когда-нибудь появится бэкенд с \( [0,1] \)-глубиной и GL-подобной адресацией (или OpenGL с `GL_ZERO_TO_ONE`), поля придётся развести.

### 5.4 Reversed-Z в движке

В активном коде reversed-Z нет: depth-буферы чистятся значением 1.0 (`src/engine/renderModule/backends/vk/driverVk.h:L572`, `src/engine/renderModule/backends/dx12/driverDx12.h:L318`), проекция стандартная. Форматы `DEPTH32_FLOAT` и `D24S8` поддержаны обоими явными бэкендами (`src/engine/renderModule/backends/vk/driverVk.cpp:L143-L144`, `src/engine/renderModule/backends/dx12/driverDx12.cpp:L1955-L1956`), а `GREATER`/`GREATER_EQUAL` есть в таблице функций сравнения (`src/engine/renderModule/backends/vk/driverVk.cpp:L1579-L1582`), то есть аппаратная база для reversed-Z на месте.

!!! info "Вывод"
    Следы прежней попытки есть: `BaseRender::useReversedDepth` чистит глубину нулём, включает `glClipControl(GL_LOWER_LEFT, GL_ZERO_TO_ONE)` и `GREATER_EQUAL` (`src/engine/renderModule/render.cpp:L414-L425`), но весь этот фрагмент лежит внутри закомментированного блока `/* ... */` (`src/engine/renderModule/render.cpp:L303-L659`), а объявление в `driverGl.h` тоже закомментировано (`src/engine/renderModule/backends/gl/driverGl.h:L181`). Решать, удалять ли этот остаток, - выбор пользователя (правило проекта про legacy-код).

## 6. Стоимость

- **CPU.** Проекция строится раз на камеру/кадр: несколько десятков FLOP, `tanf`. Коррекция и джиттер - два умножения 4x4 (~60 SIMD-инструкций, C0.1 разд. 6). Самое дорогое на кадр - общий `Inverse(viewProjection)` для `InvViewProjection` (`src/engine/renderModule/gameRenderer.cpp:L728`), около 200 умножений: несущественно.
- **GPU.** Вершинный шейдер делает `P * V * M * v`; при раздельных uniform это три умножения mat4×vec4 (48 FMA) на вершину. Склеивание \( PV \) на CPU экономит 16 FMA на вершину, а склеивание \( PVM \) на объект - ещё 16, ценой хранения отдельной \( M \) для освещения. Деление на \( w \), отсечение и viewport transform - фиксированная функция, бесплатная для шейдера.
- **Точность (а не скорость)** - главный «расход» в этой теме. Отношение \( f/n \) определяет \( \Delta d \) по 3.7: уменьшение \( n \) с 0.1 до 0.01 м ухудшает разрешение в 10 раз на всех дистанциях. Глубина в float32 занимает 4 байта на пиксель, как и D24S8; формат D32S8 - 8 байт (обычно с padding) и удваивает полосу depth-теста.
- **Измерения.** Движок не измеряет z-fighting или точность глубины; отдельных тестов на `CreatePerspective` и коррекцию clip space нет.

## 7. Альтернативы и современная практика

!!! abstract "Теория"
    - **Вывод матриц.** Song Ho Ahn, «OpenGL Projection Matrix», songho.ca (онлайн-статья); E. Lengyel, *Foundations of Game Engine Development, Vol. 2: Rendering*, Terathon Software, 2019, гл. 6 (projections, включая infinite и reversed варианты).
    - **Определения clip space.** The Khronos Group, *Vulkan Specification*, раздел «Fixed-Function Vertex Post-Processing / Coordinate Transformations»; Microsoft, *Direct3D 11.3 Functional Specification*, раздел о viewport и rasterization rules (D3D12 наследует те же правила).
    - **Reversed-Z.** N. Reed, «Depth Precision Visualized», NVIDIA Developer Blog, 2015 - графики \( \Delta d \) для UNORM/float, обычной и обратной глубины, и объяснение, почему в GL-диапазоне нужен `glClipControl`. Строгий анализ: P. Upchurch, M. Desbrun, «Tightening the Precision of Perspective Rendering», *Journal of Graphics Tools* 16(1), 2012.
    - **Logarithmic depth.** Глубина пишется из фрагментного шейдера как \( \log(d) \): огромный диапазон (космические сцены), но отключает early-z. T. Kemen, «Logarithmic Depth Buffer», Outerra blog, 2009.
    - **Infinite far plane** с reversed-Z - сегодня стандарт в больших движках (Unreal использует reversed-Z с бесконечной дальней плоскостью): дальняя плоскость больше не ограничивает сцену, а точность почти постоянна по относительной ошибке.

Как обычно поступают в многобэкендовых движках: (1) хранить проекцию в **\( [0,1] \)-конвенции** и включать `glClipControl` на GL 4.5+ (минус: GLES и WebGL его не имеют); (2) как здесь - хранить GL-конвенцию и корректировать на GPU-границе (плюс: работает на GLES/WebGL); (3) делать коррекцию в шейдере через макрос кросс-компилятора (SPIRV-Cross умеет «fixup clip space»). Для учебного движка вариант (2) прозрачен и проверяем, но рекомендуется собрать коррекцию в **одну** функцию `toApiClip(P)`, чтобы основная камера и тени не дублировали код, и уже потом пробовать reversed-Z: тогда менять придётся одно место плюс clear-значения и функции сравнения.

## 8. Упражнения

1. **Вывод на бумаге.** Повторите 3.2 для reversed-Z в \( [0,1] \): найдите \( A, B \) из условий \( z_v=-n\mapsto 1 \), \( z_v=-f\mapsto 0 \), затем возьмите предел \( f\to\infty \). Запишите матрицу \( C_{rev} \), которая, подобно `clipCorrection`, переводит GL-матрицу движка в reversed-Z (подсказка: \( z' = -\tfrac12 z_c + \tfrac12 w_c \)).
2. **Точность глубины (на бумаге).** Для \( n\in\{0.01, 0.1, 1\} \) м, \( f=2000 \) м посчитайте \( \Delta d \) на \( d = 10, 100, 1000 \) м для D24, float32 и float32 reversed-Z. Какой параметр важнее для z-fighting на горизонте - \( f \) или \( n \)?
3. **Проверка коррекции (эксперимент в `testModule/unit/math/`).** Во временном тесте постройте `CreatePerspective(60, 16/9, 0.1, 100)`, умножьте слева на матрицу как в `gameRenderer.cpp`, и проверьте, что точки \( (0,0,-0.1,1) \) и \( (0,0,-100,1) \) дают \( z/w = 0 \) и \( 1 \), а `getData()[5]` равно \( \cot 30^\circ \). Движок не правьте.
4. **Y-flip без отрицательного viewport (рассуждение).** Допустим, в Vulkan-драйвере убрали отрицательную высоту viewport. Какие три места придётся изменить (проекция, front face, флаг `CameraParams.w`)? Почему джиттер по \( y \) при этом сменит знак, а `InvViewProjection` - нет?

## См. также

- [Математическая библиотека](../../engine/foundation/math.md) - API `CreatePerspective`, `CreateFrustum`, `CreateView`.
- [RHI](../../engine/rendering/rhi.md), [Vulkan](../../engine/rendering/backend-vulkan.md), [DX12](../../engine/rendering/backend-dx12.md), [Metal](../../engine/rendering/backend-metal.md) - viewport и winding в драйверах.
- [Culling](../../engine/rendering/culling.md) - извлечение плоскостей из \( PV \).
- [Апскейлинг и frame generation](../../engine/rendering/upscaling-framegen.md) - откуда берётся джиттер.
- [C0.1 Векторы, матрицы и конвенции хранения](vectors-matrices.md) - row-major хранение и транспонирование на границе GPU.
- [C3.6 TAA](../c3-shading/taa.md) - субпиксельный джиттер в проекции.
- [C3.3 Shadow mapping](../c3-shading/shadow-mapping.md) - проекции источников света.
- [C5.5 Экранная ошибка](../c5-virtual-geometry/screen-space-error.md) - использование \( P_{11} \) для LOD.
