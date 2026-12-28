---
title: "C6.9 Анимационные графы"
description: "Сэмплирование клипов, смешивание поз (lerp/slerp, additive, masked), blend spaces, конечный автомат с cross-fade, sync groups и stride-based phase matching, root motion, компиляция графа и выражения-параметры"
verified_at: ebeca4c9
---

# C6.9 Анимационные графы

Предыдущий урок (C6.8) превращал одну позу в матрицы для вершинного шейдера. Здесь разберём, откуда берётся сама поза: как сэмплируется клип, как несколько клипов смешиваются в один и как автомат состояний решает, какой набор клипов играть. Справочные описания: [Скелетная анимация и скиннинг](../../engine/simulation/animation.md) и [Граф состояний анимации](../../engine/simulation/animation-graph.md).

Предпосылки: C0.3 (кватернионы и slerp), C0.4 (кривые и интерполяция), C6.8 (поза, FK).

## 1. Задача

Один клип «бег» не делает персонажа живым. Персонаж стоит, идёт, бежит, прыгает, целится, и всё это должно переходить одно в другое без рывков. Для этого нужны четыре механизма.

1. **Сэмплирование.** Клип хранит ключи в дискретные моменты. Значение в произвольный момент получается интерполяцией.
2. **Смешивание.** Скорость 1.5 м/с лежит между «идти» и «бежать». Позу получают как взвешенную смесь двух клипов.
3. **Переходы.** Смена состояния должна идти плавно (cross-fade), а условия переходов — читаться из игровых переменных.
4. **Согласованность.** Смесь двух циклов ходьбы с разным периодом рассинхронизирует шаги и даёт «скольжение ног» (footskate). Нужна общая фаза.

Загрузчик компилирует JSON в IR. Рантайм обновляет часы и выбирает переходы. При включённых
`PoseLods` и `PoseBudget` выборку позы можно пропускать, сохраняя события и кривые.
`src/engine/resourceModule/skeletonStateGraphCompiler.cpp:L86-L116`,
`src/engine/skeletalModule/stateGraphRuntime.cpp:L394-L453`.

## 2. Базовые понятия

- **Клип (Animation)** — каналы по суставам, в каждом три трека ключей (translation, rotation, scale) со временем в тиках, плюс `durationInTicks` и `ticksPerSecond` (`src/engine/skeletalModule/animation.h:L33-L38`, `:L51-L58`).
- **Pose** — результат сэмплирования: TRS на каждый сустав (`:L80-L83`).
- **Playable** — всё, что умеет отдавать позу: клип, blend space, граф, ragdoll (`src/engine/skeletalModule/iAnimationPlayable.h:L7-L13`).
- **Blend (смесь)** — покомпонентная интерполяция двух поз с весом \(t\in[0,1]\).
- **Additive** — поза-приращение, накладываемая на базовую позу (наклон корпуса, дыхание).
- **Маска костей** — набор суставов, на которые действует слой (верхняя часть тела при ходьбе).
- **Blend space** — одно- или двухмерное пространство клипов, расставленных по параметру (скорость, направление).
- **Состояние и переход** — вершина и ребро автомата; у ребра есть условие, приоритет и время смешивания.
- **Sync group и фаза** — нормированное время цикла \(\varphi\in[0,1)\), общее для клипов разной длины.
- **Root motion** — перемещение корневого сустава в клипе, которое можно передать капсуле персонажа вместо «скольжения» по земле.
- **Binding** — производная величина графа, заданная выражением от параметров (например, скорость в плоскости).

## 3. Математика

### 3.1 Сэмплирование ключей

Пусть ключи трека имеют времена \(\tau_0<\tau_1<\dots<\tau_{K-1}\), а текущее время клипа \(\tau\). Находим сегмент \(i\) с \(\tau_i\le\tau<\tau_{i+1}\) и коэффициент

\[
f = \operatorname{clamp}\!\Bigl(\frac{\tau-\tau_i}{\tau_{i+1}-\tau_i},\,0,\,1\Bigr).
\]

Для translation и scale берётся \((1-f)\,a + f\,b\). Для rotation нужна сферическая интерполяция. Выведем её: ищем \(q(f)=\alpha q_0+\beta q_1\) на дуге между единичными кватернионами с углом \(\theta\), \(\cos\theta=q_0\cdot q_1\), так, чтобы угол между \(q(f)\) и \(q_0\) был равен \(f\theta\), а угол до \(q_1\) равнялся \((1-f)\theta\). Скалярное умножение на \(q_0\) и \(q_1\) даёт систему

\[
\alpha + \beta\cos\theta = \cos f\theta,\qquad \alpha\cos\theta + \beta = \cos (1-f)\theta .
\]

Определитель равен \(\sin^2\theta\). По формуле Крамера \(\alpha\sin^2\theta=\cos f\theta-\cos\theta\cos(1-f)\theta\). Подставим \(\cos\theta=\cos f\theta\cos(1-f)\theta-\sin f\theta\sin(1-f)\theta\) и получим числитель \(\sin(1-f)\theta\,\sin\theta\). Итого

\[
\operatorname{slerp}(q_0,q_1,f)=\frac{\sin((1-f)\theta)}{\sin\theta}\,q_0+\frac{\sin(f\theta)}{\sin\theta}\,q_1 .
\]

Так как \(q\) и \(-q\) задают один поворот, при \(q_0\cdot q_1<0\) один из кватернионов отрицают, иначе интерполяция пойдёт по длинной дуге. При \(\theta\to0\) формула вырождается в \(0/0\), и используют линейную смесь.

!!! abstract "Теория"
    K. Shoemake, "Animating Rotation with Quaternion Curves", SIGGRAPH 1985. Подробное сравнение lerp, nlerp и slerp: J. Blow, "Understanding Slerp, Then Not Using It", Game Developer Magazine, 2004 (nlerp почти не отличается по траектории при малых углах и дешевле).

### 3.2 Смешивание поз и аддитивное смешивание

Смесь двух поз \(P_A\), \(P_B\) с весом \(t\): для каждого сустава \(T=(1-t)T_A+tT_B\), \(R=\operatorname{slerp}(R_A,R_B,t)\), \(S=(1-t)S_A+tS_B\). Результат остаётся валидной позой, а после FK — валидной картинкой. Для такой смеси достаточно соответствия суставов двух поз.

Аддитивное смешивание добавляет к базе \(P_B\) приращение \(D\), заданное относительно опорной позы \(P_{ref}\). Нейтральные элементы: для translation это \(\mathbf 0\), для rotation это \(q_{id}=(0,0,0,1)\) в порядке \((x,y,z,w)\), для scale это \(\mathbf 1\) (при делении на опорную). Приращение строится так:

\[
\Delta T = T_D - T_{ref},\qquad \Delta R = R_{ref}^{-1} R_D,\qquad \Delta S = S_D \oslash S_{ref},
\]

где \(\oslash\) — покомпонентное деление. Применение с весом \(t\) к базе:

\[
T = T_B + t\,\Delta T,\qquad R = R_B\cdot\operatorname{slerp}(q_{id},\Delta R,t),\qquad S = S_B \odot (\Delta S)^{t}.
\]

Проверка: при \(t=0\) результат равен базе, при \(t=1\) база получает полное приращение. Любая формула, где нейтральным элементом служит не \(q_{id}\), нарушит первое условие (см. 5.3).

### 3.3 Blend space

Одномерное пространство: клипы стоят в точках \(x_0<x_1<\dots\). Для параметра \(x\) в сегменте \([x_i,x_{i+1}]\) вес \(t=(x-x_i)/(x_{i+1}-x_i)\) и поза равна смеси клипов \(i\) и \(i+1\). Двумерное пространство, организованное строками: сначала смесь внутри каждой из двух ближайших строк по оси \(X\), затем смесь двух результатов по оси \(Y\). Это билинейная интерполяция на сетке (с тем отличием, что в каждой строке своё множество узлов).

### 3.4 Фаза и синхронизация

Клип длины \(T_c\) в момент \(\tau\) имеет нормированную фазу \(\varphi=\tau/T_c \bmod 1\). Две ходьбы с \(T_1=1.0\) с и \(T_2=0.7\) с, проигранные по собственным часам, расходятся: за 3 секунды первая делает 3 шага цикла, вторая 4.3. Смесь двух несинхронных циклов даёт шаги, которые «плывут». Решение — общая фаза. Все клипы группы сэмплируются в момент \(\tau_c=\bigl((\varphi+\delta_c)\bmod 1\bigr)T_c\), где \(\delta_c\) — смещение клипа (его цикл стартует с другой ноги). Фаза растёт по часам ведущего клипа: \(\varphi\leftarrow \varphi+\dot\tau\,\Delta t/T_{clock}\), где \(\dot\tau\) — скорость воспроизведения.

### 3.5 Автоподбор смещения: циклическая корреляция

Опишем цикл ходьбы сигналом \(d(\varphi)=y_L(\varphi)-y_R(\varphi)\) — разностью высот левой и правой стопы. Знак показывает, какая стопа выше. Возьмём \(N=32\) равноотстоящих отсчётов опорного клипа \(r_i\) и подбираемого клипа \(c_i\). Если \(c\) — копия \(r\), сдвинутая на \(s_0\) отсчётов (\(c_i=r_{i-s_0}\)), то

\[
R(s)=\sum_{i=0}^{N-1} r_i\,c_{(i+s)\bmod N}=\sum_i r_i\,r_{(i+s-s_0)\bmod N},
\]

то есть автокорреляция сигнала \(r\) в лаге \(s-s_0\). Автокорреляция по неравенству Коши — Буняковского максимальна в нуле лага, значит \(s_0\) даёт максимум. У периодического сигнала возможны равные максимумы. Смещение клипа \(\delta=s_0/N\) переводит отсчёт кандидата в отсчёт опорного: \(c(\varphi+\delta)=r(\varphi)\). Разрешение определяется шагом \(1/N\): ошибка до \(1/(2N)\) периода (для цикла в 1 с — до 16 мс), потому что интерполяции между отсчётами нет.

!!! abstract "Теория"
    Идея выровнять циклы по контактам стоп и смешивать по общей фазе описана в работах по регистрации движений: L. Kovar, M. Gleicher, "Flexible Automatic Motion Blending with Registration Curves", Symposium on Computer Animation (SCA) 2003. Footskate и его устранение: L. Kovar, J. Schreiner, M. Gleicher, "Footskate Cleanup for Motion Capture Editing", SCA 2002. Регистрационные кривые подбирают произвольное нелинейное соответствие времён, а движок подбирает только константный сдвиг фазы.

### 3.6 Cross-fade

При переходе длительностью \(T_b\) вес нового состояния \(w(t)=\min(1,t/T_b)\), поза равна \(\operatorname{blend}(P_{old},P_{new},w)\). Закон линейный по времени, без ease-in/ease-out. Для кватернионов это означает постоянную угловую скорость смеси, но сами позы старого и нового состояний продолжают двигаться во время смешивания.

### 3.7 Root motion

Пусть корень клипа в тике \(k\) имеет translation \(\mathbf r_k\). Дельта за шаг \(\Delta\mathbf r=(\mathbf r_k-\mathbf r_{k-1})\,u\), где \(u\) — коэффициент единиц в метры. Дельту применяют к капсуле персонажа, а в самой позе корень фиксируют в стартовом положении, иначе персонаж удвоит перемещение (клип сдвигает позу, а мотор сдвигает тело).

### 3.8 Сглаживание bindings

Экспоненциальное сглаживание с постоянной \(k\) независимо от шага: \(s\leftarrow s+(x-s)(1-e^{-k\Delta t})\), где \(x\) — целевое значение. Выведем из ОДУ \(\dot s=k(x-s)\): точное решение для постоянного \(x\) на отрезке \(\Delta t\) равно \(s(\Delta t)=x+(s_0-x)e^{-k\Delta t}\). Версия с \(k\Delta t\) вместо экспоненты зависела бы от частоты кадров.

## 4. Алгоритм по шагам

```text
загрузка (один раз на ресурс):
  parse JSON -> дескрипторы; проверить скелет, выражения, клипы, переходы
  для клипов с PhaseReference: PhaseOffset = strideOffset(sig(ref), sig(clip)) + ...
  baking RootMode/RemoveYaw в ключи корня
  скомпилировать выражения в Expression, узлы в IR

update(dt, updatePose) на экземпляр:
  1  updateBindings(dt)                       // выражения + сглаживание
  2  edge = select(состояния)                 // приоритет, interrupt, AnyState
  3  если edge: enter(target, blend), сбросить consume-триггеры
  4  mTime += dt; mPlaybackTime += dt*rate
  5  если есть sync group: phase += dt*rate/duration(clock)
  6  события и кривые часового клипа
  7  при пропуске позы проверить исключения для перехода, смешивания и root motion
     pose = sampleNode(root узла состояния)
  8  слои: pose = blendMasked / blendMaskedAdditive(pose, layer, вес, маска)
  9  root motion: дельта и фиксация корня
  10 cross-fade или инерциализация, сохранить позу и очистить триггеры
```

```mermaid
flowchart TD
    p["Parameters + Bindings (выражения)"] --> sel["select: переходы по приоритету"]
    sel --> st["Состояние: Node, Clock, Rate, SyncGroup"]
    st --> n{"узел"}
    n -->|Clip| c["AnimSample.seek -> Pose"]
    n -->|Blend| b["blend(A, B, weight)"]
    n -->|Select| s["условие -> ветка"]
    n -->|Blendspace1D| bs["смесь соседних точек"]
    c --> l["слои: masked / additive"]
    b --> l
    s --> l
    bs --> l
    l --> rm["root motion extraction"]
    rm --> cf["cross-fade или инерциализация"]
    cf --> out["Поза графа"]
    out --> mod["Поиск движения, динамика и IK при наличии"]
    mod --> skin["FK и скиннинг (C6.8)"]
```

## 5. Как это сделано в IkigaiEngine

### 5.1 Клип: ключи и сэмплирование

`AnimSample::update` накапливает время (`mGlobalTime += dt * mPlaybackRate`), переводит секунды в тики и либо берёт остаток по длительности (`mLooping`), либо зажимает (`src/engine/skeletalModule/animationInstance.cpp:L42-L60`). Затем для каждого сустава берётся канал с тем же индексом и для трёх треков ищется пара ключей и считается коэффициент \(f\) (`:L81-L157`). Интерполяция: `Vector3f::Lerp` для T и S и `QuaternionF::Slerp` для R (`:L195-L205`), как в 3.1.

Поиск сегмента — линейный скан от начала трека:

`src/engine/skeletalModule/animationInstance.cpp:L207-L218`

```cpp
uint32_t AnimSample::findTranslationKey(const std::vector<TranslationKey>& translations, double ticks) {
	uint32_t idx = translations.size() > 1 ? static_cast<uint32_t>(translations.size() - 2) : 0;

	for (uint32_t i = 0; i < (translations.size() - 1); i++) {
		if (ticks < translations[i + 1].time) {
			idx = i;
			break;
		}
	}

	return idx;
}
```

`importAssimpAnimation` создаёт `channels` по числу суставов и кладёт канал по найденному индексу. Граф сверяет непустые имена каналов с именами суставов. Для `.ikanim` декодер дополнительно проверяет структуру скелета. `src/engine/resourceModule/parser/assimpAnimation.cpp:L107-L125`, `src/engine/resourceModule/skeletonStateGraphCompiler.cpp:L211-L215`, `src/engine/skeletalModule/animationCodec.cpp:L132-L151`.

Для аддитивных клипов `makeAdditive` заменяет ключи приращениями относительно первого ключа опорного трека или самого клипа. Трансляция вычитается, поворот равен \(R_{ref}^{-1}R\), масштаб делится. `src/engine/skeletalModule/animation.cpp:L4-L47`.

### 5.2 Смешивание и blend spaces

`AnimBlend::blend` реализует 3.2 буквально:

`src/engine/skeletalModule/animationBlend.cpp:L9-L19`

```cpp
Pose* AnimBlend::blend(Pose* base, Pose* secondary, float t) {
	mPose.numKeyframes = base->numKeyframes;

	for (uint32_t i = 0; i < base->numKeyframes; i++) {
		mPose.keyframes[i].translation = MATH::Vector3f::Lerp(base->keyframes[i].translation, secondary->keyframes[i].translation, t);
		mPose.keyframes[i].rotation = MATH::QuaternionF::Slerp(base->keyframes[i].rotation, secondary->keyframes[i].rotation, t);
		mPose.keyframes[i].scale = MATH::Vector3f::Lerp(base->keyframes[i].scale, secondary->keyframes[i].scale, t);
	}

	return &mPose;
}
```

`Slerp` отрицает второй кватернион при отрицательном скалярном произведении и использует линейную смесь, когда \(\cos\theta\) близок к 1 (`src/engine/mathModule/math.h:L2799-L2832`). Выходная поза — поле `AnimBlend`, поэтому один экземпляр нельзя использовать для двух одновременных результатов; blend space 2D держит три экземпляра (`src/engine/skeletalModule/blendspace.cpp:L106-L111`).

Граф использует `blend` для узлов и переходов, а `blendMasked` и `blendMaskedAdditive` для слоёв. `src/engine/skeletalModule/stateGraphRuntime.cpp:L185-L214`, `src/engine/skeletalModule/stateGraphRuntime.cpp:L325-L341`, `src/engine/skeletalModule/stateGraphRuntime.cpp:L486-L513`.

Одномерный blend space как ресурс держит общую фазу `mPhase`, нормированную длительностью **первого** узла, и перед смешиванием делает `seek(phase * duration)` каждому сэмплеру (`src/engine/skeletalModule/blendspace.cpp:L71-L75`). Затем выбирается пара соседних узлов и считается \(t\) из 3.3 (`:L76-L92`). Внутри графа аналог — узел `Blendspace1D` с клэмпом по краям (`src/engine/skeletalModule/stateGraphRuntime.cpp:L202-L214`).

!!! info "Вывод"
    В ресурсе blend space темп цикла задаёт первый узел, а не смесь. При смешивании «идти» (длинный цикл) и «бежать» (короткий) цикл остаётся на темпе «идти». Правильнее было бы использовать интерполированную длительность \(T=(1-t)T_A+tT_B\); как сказывается разница на реальных ассетах, не проверялось.

### 5.3 Аддитивные слои и маски

Слои применяются после основного узла: для каждого слоя сэмплируется его узел, считается вес (выражение или константа), слои с весом \(\le0\) пропускаются, далее `blendMasked` (Override) или `blendMaskedAdditive` (Additive) с битовой маской (`src/engine/skeletalModule/stateGraphRuntime.cpp:L325-L341`).

`src/engine/skeletalModule/animationBlend.cpp:L167-L181`

```cpp
Pose* AnimBlend::blendMaskedAdditive(Pose* base, Pose* secondary, float t, uint32_t boneMask) {
	mPose.numKeyframes = base->numKeyframes;
	for (uint32_t i = 0; i < base->numKeyframes; ++i) {
		if (boneMask & (1u << i)) {
			mPose.keyframes[i].translation = base->keyframes[i].translation + secondary->keyframes[i].translation * t;
			mPose.keyframes[i].rotation = base->keyframes[i].rotation
				* MATH::QuaternionF::Slerp(MATH::QuaternionF(1.0f, 0.0f, 0.0f, 0.0f), secondary->keyframes[i].rotation, t);
			mPose.keyframes[i].scale = base->keyframes[i].scale + secondary->keyframes[i].scale * t;
		}
		else {
			mPose.keyframes[i] = base->keyframes[i];
		}
	}
	return &mPose;
}
```

!!! bug "Подозрение"
    Конструктор `Quaternion` принимает `(x, y, z, w)` (`src/engine/mathModule/math.h:L2361-L2365`), поэтому `QuaternionF(1.0f, 0.0f, 0.0f, 0.0f)` — это поворот на 180 градусов вокруг оси X, а не единичный кватернион \((0,0,0,1)\), который используется в остальном коде (`src/engine/skeletalModule/animation.h:L14`). Та же константа стоит в пяти местах (`src/engine/skeletalModule/animationBlend.cpp:L59`, `:L84`, `:L108`, `:L138`, `:L173`). Последствия считаются. Нулевое приращение \(\Delta R=(0,0,0,1)\) ортогонально \((1,0,0,0)\), угол между ними \(\theta=\pi/2\), поэтому \(\operatorname{slerp}=(\cos\frac{\pi t}{2},0,0,\sin\frac{\pi t}{2})\) в порядке \((x,y,z,w)\). Это поворот вокруг X на угол \(2\arccos(\sin\frac{\pi t}{2})=\pi(1-t)\). При \(t=1\) ответ верный, при \(t=0.5\) нулевое приращение даёт поворот на 90 градусов, а \(t=0\) слои пропускают. Проверка на ассете требует отдельного эксперимента.

!!! bug "Подозрение"
    Для масштаба нейтральным считается 0: `base.scale + secondary.scale * t`. Но загрузчик строит приращение масштаба делением, где нейтральный элемент равен 1 (`src/engine/skeletalModule/animation.cpp:L41-L43`). Для не изменившегося масштаба \(S_D\oslash S_{ref}=1\), и аддитивный слой с весом \(t\) даст масштаб \(S_B+t\), то есть \(1+t\) вместо 1. Формулы аддитивных методов с опорной позой (`blendAdditiveWithReference`) повторяют ту же схему «сложение с делителем» (`src/engine/skeletalModule/animationBlend.cpp:L106-L109`).

!!! bug "Подозрение"
    Маска костей имеет тип `uint32_t`, выбор бита `1u << i` (`src/engine/skeletalModule/animationBlend.cpp:L155`, `:L170`), а поза допускает до 128 суставов. Цикл идёт по всем `numKeyframes`, и для `i >= 32` сдвиг 32-битного значения на 32 бита и больше — неопределённое поведение. `compileBoneMask` отвергает именованные суставы с индексом \(\ge 32\) (`src/engine/skeletalModule/stateGraphIr.cpp:L51-L64`), но маска по умолчанию `~0u` (`src/engine/skeletalModule/stateGraphDescriptor.h:L86`) проходит весь цикл. На x86 такой сдвиг обычно использует младшие 5 бит счётчика, и сустав \(i\) читает бит \(i \bmod 32\); но это поведение компилятора, а не гарантия.

### 5.4 Компиляция графа: проверки на этапе загрузки

Весь документ читается в типизированный `StateGraphDescriptor`, а затем `CompileDefinition` выполняет проверки (`src/engine/resourceModule/skeletonStateGraphCompiler.cpp:L86-L450`):

- скелет: не больше `MAXBONES` суставов и порядок «родитель раньше ребёнка» (`:L94-L101`);
- выражения: массив `[оператор, аргументы...]`, допустимые операторы с арностью (`:L26-L29`), глубина не более 64, циклы между bindings запрещены, неизвестный параметр — ошибка (`:L145-L181`);
- клипы: длительность больше нуля, число каналов не больше числа суставов, хотя бы один анимированный канал, совпадение имён каналов и суставов (`:L201-L217`);
- узлы: глубина не более 32, значения `Blendspace1D` строго возрастают, неизвестный клип — ошибка (`:L340-L378`); результат выражения веса должен быть `Float` или `Int`, условие — `Bool` (`:L331-L339`);
- переходы: цель должна существовать, `BlendTime >= 0`, `Consume` допускает только объявленные триггеры (`:L426-L447`).

Строки `RootMode`, `RootMotion` и `Mode` разрешаются в enum при загрузке. Имена параметров и кривых сопоставляются слотам. Выражения компилируются в `DATA::Expression`. `src/engine/skeletalModule/stateGraphIr.cpp:L7-L49`, `src/engine/resourceModule/skeletonStateGraphCompiler.cpp:L118-L144`, `src/engine/resourceModule/skeletonStateGraphCompiler.cpp:L301-L339`.

**Выражения как параметры.** Параметры (`float`, `int`, `bool`, `trigger`) и bindings образуют граф выражений. Вес `Blend`, параметр `Blendspace1D`, `Rate`, `EntryTime`, условия переходов и вес слоя — всё это выражения над символами. `updateBindings` вычисляет их по порядку и применяет сглаживание 3.8 (`src/engine/skeletalModule/stateGraphRuntime.cpp:L524-L537`), первое значение берётся без сглаживания.

### 5.5 Конечный автомат и cross-fade

Выбор перехода не зависит от скелетов и ECS:

`src/engine/utilsModule/expressions/stateMachine.h:L26-L39`

```cpp
	const StateTransition* select(const StateMachineDefinition& definition, bool locked, const std::function<Value(size_t)>& read) const {
		const StateTransition* selected = nullptr;
		int priority = std::numeric_limits<int>::min();
		auto consider = [&](const StateTransition& edge, bool any) {
			if (any && locked && !edge.force) {
				return;
			}
			if (mBlendTime < mBlendDuration && !edge.interrupt) {
				return;
			}
			if (!any && edge.target == mState) {
				return;
			}
			if (edge.priority > priority && boolean(edge.condition.evaluate(read))) {
```

Правила: во время активного cross-fade допустимы только переходы с `Interrupt`; `AnyState` блокируется флагом `lockTransitions`, если нет `Force`; побеждает **строго больший** приоритет, при равенстве первый по порядку (`:L44-L53`).

`enter` запоминает времена уходящего состояния, решает, нужен ли snapshot позы (`blendWeight() < 1` или есть смещение позы), сбрасывает часы и восстанавливает либо `EntryTime`, либо сохранённое время при `PreserveTime` (`src/engine/skeletalModule/stateGraphRuntime.cpp:L141-L171`). Вес cross-fade — `min(1, mBlendTime / mBlendDuration)` (`src/engine/skeletalModule/stateGraphRuntime.h:L67-L69`), то есть 3.6. Если snapshot не нужен, предыдущее состояние **пересэмплируется вживую**: индекс и времена подменяются, часы старого состояния и фаза его sync group продвигаются, и позы смешиваются (`src/engine/skeletalModule/stateGraphRuntime.cpp:L486-L513`).

!!! info "Вывод"
    Живое пересэмплирование уходящего состояния даёт естественное движение при переходе (бег продолжается, пока включается остановка), но стоит дороже snapshot: за время cross-fade считаются два дерева узлов. Предыдущая поза при этом получена без слоёв, смещения позы и root-motion фиксации (`sampleNode` вызывается только для узла состояния, `:L507`), в то время как новая поза проходит и их. Значит, во время cross-fade смешиваются позы с разной обработкой.

Для состояния с `Inertialize = true` движок может плавно свести разность поз и скоростей к нулю.
Пусть \(u=t/T_b\), где \(t\) — время после перехода, \(T_b\) — длительность смешивания.
К новой позиции добавляется остаток

\[
r(t)=\Delta p(1+2u)(1-u)^2+\Delta v\,t(1-u)^2.
\]

Здесь \(\Delta p\) — разность поз при входе, \(\Delta v\) — разность скоростей. При \(t=0\)
остаток равен \(\Delta p\), его производная равна \(\Delta v\). В точке \(t=T_b\) оба
обращаются в ноль. Для поворота применяется аналогичная поправка в виде вектора вращения.
`src/engine/skeletalModule/stateGraphRuntime.cpp:L354-L392`,
`src/engine/skeletalModule/stateGraphRuntime.cpp:L394-L406`,
`src/engine/skeletalModule/stateGraphRuntime.cpp:L482-L486`.

### 5.6 Sync groups и stride-based phase matching

Для зацикленного клипа в состоянии с `SyncGroup` без внешних часов время сэмплирования равно \(\operatorname{frac}(\varphi+\delta_c)\,T_c\) (`src/engine/skeletalModule/stateGraphRuntime.cpp:L172-L184`), а фаза растёт по часам активного состояния (`:L425-L438`), как в 3.4. Если у клипа задан `PhaseReference`, при компиляции строится сигнатура из 32 отсчётов \(d_i=y_L-y_R\) по положениям стоп, найденным FK без матриц скиннинга:

`src/engine/skeletalModule/characterAnimation.h:L21-L35`

```cpp
inline float strideOffset(const std::array<float, 32>& reference, const std::array<float, 32>& candidate) {
	float best = -1e20f;
	int offset = 0;
	for (int shift = 0; shift < 32; ++shift) {
		float score = 0;
		for (int i = 0; i < 32; ++i) {
			score += reference[i] * candidate[(i + shift) % 32];
		}
		if (score > best) {
			best = score;
			offset = shift;
		}
	}
	return float(offset) / 32;
}
```

Это ровно формула 3.5. Сигнатура берётся из `CHARACTER::positions` (`src/engine/skeletalModule/characterAnimation.h:L37-L48`), сэмплы идут с шагом \(T/32\) (`src/engine/resourceModule/skeletonStateGraphCompiler.cpp:L281-L289`). Итоговый `PhaseOffset` равен найденному сдвигу плюс смещение опорного клипа плюс собственное (`:L291-L292`), с обнаружением циклов ссылок (`:L265-L298`).

Корреляция вычисляется без вычитания среднего. Для любого циклического сдвига сумма каждого сигнала одинакова, поэтому вычитание постоянных средних одинаково изменит все оценки. При равных максимумах остаётся первый сдвиг. `src/engine/skeletalModule/characterAnimation.h:L21-L35`.

### 5.7 Root motion

Режим корня клипа применяется при компиляции к ключам translation корня: `InPlace` обнуляет \(X\) и \(Z\), `Stairs` вычитает линейный подъём по \(Y\), `Flat` фиксирует высоту. `RemoveYaw` поворачивает ключи вращения корня на \(-\operatorname{atan2}(f_x,f_z)\) (`src/engine/resourceModule/skeletonStateGraphCompiler.cpp:L219-L243`). При политике `extract` рантайм берёт дельту корня в метрах, считает приращение поворота и фиксирует корень в позе первого кадра (формула 3.7, `src/engine/skeletalModule/stateGraphRuntime.cpp:L298-L324`). Первый кадр после входа в состояние даёт `valid = false` (`:L310-L315`). Для прямого зацикленного часового клипа учитывается пройденное число циклов. Компонент передаёт дельту трансляции в очередь `queueRootMotion`, чтобы мотор применил её на следующем тике. `src/engine/skeletalModule/stateGraphRuntime.cpp:L455-L482`, `src/engine/coreModule/ecs/components/skeletalStateGraphComponent.cpp:L312-L327`, `src/engine/coreModule/ecs/systems/characterSystem.cpp:L262-L268`.

### 5.8 Где граф стоит в кадре

Граф обновляется в `FinishFixedUpdate` после переменных и, при `USE_AI`, дерева поведения.
При `USE_PHYSICS_3D` за графом следует `Ragdoll.AfterAnimation`. При паузе или неизменном
`context->tick()` компонент пропускает обновление.
`src/engine/coreModule/ecs/sceneSimulationHost.cpp:L170-L193`,
`src/engine/sceneModule/scene.cpp:L293-L296`,
`src/engine/coreModule/ecs/components/skeletalStateGraphComponent.cpp:L195-L202`.

### 5.9 События, кривые и частота позы

События берутся из `Clock`. Интервал с `EndTime` создаёт `Begin` и `End`. При выходе из
состояния незавершённые интервалы получают `Cancel`. Система отправляет события в ECS и
включённые скриптовые системы после обхода всех графов.
`src/engine/resourceModule/skeletonStateGraphCompiler.cpp:L58-L69`,
`src/engine/skeletalModule/stateGraphRuntime.cpp:L141-L163`,
`src/engine/skeletalModule/stateGraphRuntime.cpp:L250-L296`,
`src/engine/coreModule/ecs/systems/skeletalStateGraphSystem.cpp:L15-L46`,
`src/engine/coreModule/ecs/systems/skeletalStateGraphSystem.cpp:L113-L123`.

При ограничении бюджета поз часы, события и кривые продолжают обновляться. Переход,
смешивание и извлечение root motion требуют полной выборки. При `SharePoses` кэш на четыре
записи повторно использует исходную выборку клипа для совпадающих скелета, клипа и времени.
`src/engine/skeletalModule/stateGraphRuntime.cpp:L446-L454`,
`src/engine/coreModule/ecs/systems/skeletalStateGraphSystem.cpp:L77-L112`,
`src/engine/skeletalModule/animationInstance.cpp:L10-L30`,
`src/engine/skeletalModule/animationInstance.cpp:L72-L80`.

Если корневой `Node` содержит `MotionMatching`, компилятор создаёт индекс фильтра и дерево
`Fallback`. В случае успешного поиска компонент подменяет итоговую позу графа. Разбор
алгоритма и численный пример находятся в [C6.12](motion-matching.md).
`src/engine/resourceModule/skeletonStateGraphCompiler.cpp:L379-L396`,
`src/engine/coreModule/ecs/components/skeletalStateGraphComponent.cpp:L220-L274`.

## 6. Стоимость

**Сэмплирование клипа.** Для сустава с \(K\) ключами в каждом из трёх треков скан стоит \(O(K)\), на скелет из \(J\) суставов \(O(3JK)\). Для \(J=60\) и \(K=100\) это до 18 тыс. сравнений на клип и кадр. Бинарный поиск дал бы \(O(3J\log K)\) (около 1.3 тыс.), а кэш последнего индекса (время движется вперёд) даёт \(O(J)\) амортизированно.

**Смешивание.** На одну смесь приходится по \(J\) интерполяций трансляции, масштаба и вращения. Размер `Pose` составляет около 5 КБ при 128 ключах. Возврат по значению допускает оптимизацию копирования компилятором. `src/engine/skeletalModule/animation.h:L40-L43`, `src/engine/skeletalModule/stateGraphRuntime.cpp:L185-L214`.

**Cross-fade в живом режиме** требует выборки дерева уходящего состояния. Стоимость зависит от числа узлов, посещённых в обоих деревьях.

**Phase matching** считается один раз при загрузке: 32 сэмпла на клип с FK по скелету плюс \(32^2=1024\) умножений на пару клипов. Рантайм-стоимость нулевая: сдвиг хранится как число.

**Память.** Определение графа разделяется между экземплярами. Каждый экземпляр хранит сэмплеры клипов, фазы, три буфера позы и, при необходимости, историю инерциализации. `src/engine/skeletalModule/stateGraphRuntime.h:L17-L33`, `src/engine/skeletalModule/stateGraphRuntime.h:L103-L139`, `src/engine/skeletalModule/stateGraphRuntime.cpp:L40-L49`.

Числа выше — оценки по структуре кода.

## 7. Альтернативы и современная практика

!!! abstract "Теория"
    - **Анимационные деревья и state machines.** J. Gregory, "Game Engine Architecture", 3rd ed., 2018, глава 12 (Animation Systems): blend trees, additive blending, маски, state machines, root motion, IK. Движок реализует тот же набор в виде data-driven графа.
    - **Unreal Engine: Animation Blueprint и AnimGraph.** Граф узлов (state machine, blend nodes, Layered Blend per Bone, Apply Additive, Blend Space, Sync Groups) с событийным графом отдельно. Документация Epic Games, раздел Animation Blueprints. В сравнении движок проще: фиксированный набор узлов `Clip`, `Blend`, `Select`, `Blendspace1D`, а выражения заменяют визуальный граф параметров.
    - **Blend spaces.** C. Rose, M. Cohen, B. Bodenheimer, "Verbs and Adverbs: Multidimensional Motion Interpolation", IEEE Computer Graphics and Applications 18(5), 1998: интерполяция в пространстве параметров с радиальными базисными функциями. Двумерные blend spaces игровых движков используют триангуляцию Делоне или сетки; здесь используется сетка со строками.
    - **Motion graphs.** L. Kovar, M. Gleicher, F. Pighin, "Motion Graphs", SIGGRAPH 2002: переходы автоматически строятся между похожими кадрами базы движений.
    - **Motion matching.** S. Clavet, "Motion Matching and The Road to Next-Gen Animation", GDC 2016. Поиск выбирает точку входа в клип по признакам позы и будущего движения. В IkigaiEngine граф задаёт фильтр допустимых движений.
    - **Phase-functioned нейросети.** D. Holden, T. Komura, J. Saito, "Phase-Functioned Neural Networks for Character Control", SIGGRAPH 2017: фаза цикла как явный вход сети, прямая параллель общей фазе sync group.
    - **Footskate и IK стоп.** Если циклы синхронизированы, но шаг не совпадает со скоростью корпуса, ступни скользят. Устраняют подстройкой темпа воспроизведения под скорость или IK по контактам (см. C6.10).

Как выбирать. Для небольшого числа архетипов персонажей data-driven граф с blend spaces и sync groups даёт предсказуемый результат и контроль дизайнера. Для очень богатых наборов движений (спорт, открытый мир) переходят к motion matching, ценой памяти и сложности отладки.

## 8. Упражнения

1. **Нулевое приращение.** Используя вывод из 5.3, найдите вес \(t\), при котором аддитивный слой с нулевым приращением поворачивает сустав на 45 градусов. Выразите ошибку в сантиметрах для кисти, удалённой от плеча на 0.6 м (хорда \(2r\sin(\varphi/2)\)).
2. **Корреляция на бумаге.** Возьмите \(N=8\), \(r=(0,1,2,1,0,-1,-2,-1)\) и \(c\), сдвинутый на 3 отсчёта. Посчитайте \(R(s)\) для всех \(s\) и убедитесь, что максимум достигается при \(s=3\). Как изменится \(R(s)\), если к \(c\) добавить константу \(+1\)? Сделайте вывод о роли среднего значения сигнала и о том, почему движок может не вычитать его для симметричного \(d\).
3. **Темп blend space.** Клипы ходьбы \(T_A=1.0\) с и бега \(T_B=0.7\) с, вес бега \(t=0.5\). Сравните число шагов в минуту при темпе первого узла (5.2) и при интерполированной длительности. На сколько процентов отличаются?
4. **Эксперимент в `testModule/`.** Соберите временную программу (не коммитьте), которая строит `StateGraphDefinition` из `player.stategraph` (пак `demo_third_person`), пошагово вызывает `update(1/50)` при смене параметра скорости и логирует `blendWeight()` и `syncPhases()`. Постройте график фазы. Убедитесь, что при переходе между состояниями с общей группой фаза непрерывна.

## См. также

- Страницы движка: [Скелетная анимация и скиннинг](../../engine/simulation/animation.md), [Граф состояний анимации](../../engine/simulation/animation-graph.md), [Выражения и переменные](../../engine/foundation/expressions-variables.md), [Ragdoll](../../engine/simulation/ragdoll.md).
- Уроки: [Кватернионы и slerp](../c0-math/quaternions.md), [Кривые и интерполяция](../c0-math/curves.md), [Скелетная анимация и skinning](skinning.md), [IK: FABRIK и look-at](ik-fabrik.md), [Motion matching](motion-matching.md), [Игровой цикл](../c1-architecture/game-loop.md).
