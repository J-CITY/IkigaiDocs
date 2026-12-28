---
title: "C6.11 Детерминированные частицы"
description: "Hash-based RNG вместо последовательного PRNG, фиксированный шаг 1/60 со счётчиком потерь, порядок событий внутри шага через priority queue, burst и rate с дробным переносом, маршруты событий с лимитами, сборка billboard, сортировка по глубине и instanced-батчинг"
verified_at: ebeca4c9
---

# C6.11 Детерминированные частицы

Для повторяемого эффекта нужны одинаковые входы, шаги, режим симуляции и результаты вычислений. В этом уроке проследим, как CPU присваивает частицам ключи и как GPU восстанавливает траекторию по возрасту залпа. [Частицы (VFX)](../../engine/simulation/particles.md).

Предпосылки: C1.1 (игровой цикл и фиксированный шаг), C0.4 (кривые). Физические частицы XPBD/PBF (уроки про XPBD и PBF) — другая подсистема, у неё общее с VFX только слово «particle».

## 1. Задача

Для VFX воспроизводимость нужна по трём причинам.

1. **Тесты и отладка.** Если эффект при каждом запуске выглядит иначе, нельзя ни написать регрессионный тест, ни воспроизвести ошибку, увиденную тестировщиком.
2. **Сеть и повторы.** Для воспроизведения нужны `Seed`, последовательность `dt` и все внешние входы, включая движение эмиттера и окружение.
3. **Параллелизм.** Эффекты обновляются в разных потоках, а результат не должен зависеть от того, какой поток успел раньше.

Одновременно требуется нормальная реакция на реальность: кадры бывают долгими, лимиты бывают превышены, а частицы рождают другие частицы (искры от взрыва). Всё это должно быть ограничено сверху, иначе одна сцена способна «съесть» кадр.

## 2. Базовые понятия

- **Эмиттер** — источник частиц со своими параметрами (ёмкость, длительность, циклы, rate, bursts, модули).
- **Модуль** — элементарное преобразование частицы: `Initialize`, `Acceleration`, `Drag`, `IntegrateMotion`, `SizeOverLife` и т. д. (`src/engine/particleModule/particles.h:L27-L60`).
- **Source** — способ задать значение: константа, равномерный диапазон, кривая, диапазон кривых, параметр эффекта.
- **PRNG (pseudo-random number generator)** — детерминированный генератор. **Последовательный** PRNG хранит состояние \(s_{k+1}=F(s_k)\) и выдаёт следующее значение при каждом вызове. **Counter-based (hash-based)** PRNG не хранит состояния: значение — чистая функция ключа \(r=H(\text{key})\).
- **Фиксированный шаг** — симуляция идёт квантами \(\Delta=1/60\) с, а переменный кадровый `dt` копится в аккумуляторе.
- **Burst** — разовый выброс \(N\) частиц в заданный момент; **rate** — непрерывный поток частиц в секунду.
- **Event route** — правило «при рождении, столкновении или смерти частицы эмиттера A породить \(n\) частиц эмиттера B».
- **Billboard** — квадрат, всегда повёрнутый к камере; один квадрат на частицу.
- **Instancing** — один вызов отрисовки рисует много копий меша с потоком данных «на экземпляр».

## 3. Математика

### 3.1 Почему порядок вызовов ломает последовательный PRNG

Пусть генератор выдаёт \(u_0,u_1,u_2,\dots\), и частицы по очереди забирают значения. Частица \(i\), которой нужно \(m\) случайных чисел (скорость, цвет, размер), получит значения с номерами \(j_i,\dots,j_i+m-1\), где

\[
j_i=\sum_{k\prec i} m_k,
\]

а \(k\prec i\) — все частицы, обработанные раньше. Значит, случайные числа частицы \(i\) зависят от **числа и порядка** остальных частиц. Три типичные причины, по которым этот порядок меняется:

- в эффекте на одну частицу меньше, потому что она не влезла в ёмкость, и все последующие получили другие скорости;
- обработка эмиттеров идёт в другом порядке или в другом потоке;
- слот освободившейся частицы переиспользован, и итерация по массиву идёт иначе.

Hash-based подход убирает зависимость: значение определяется ключом частицы и модуля, а не историей. Тогда «ту же частицу» (тот же `serial` в том же эмиттере с тем же `Seed`) можно получить в любом порядке и любом потоке.

### 3.2 Устройство хэша

Функция \(\operatorname{mix}\) — финализатор SplitMix64. Для 64-битного ключа \(k\):

\[
\begin{aligned}
z_0 &= k + \gamma,\qquad \gamma = \texttt{0x9e3779b97f4a7c15},\\
z_1 &= (z_0 \oplus (z_0 \gg 30))\cdot c_1,\qquad c_1=\texttt{0xbf58476d1ce4e5b9},\\
z_2 &= (z_1 \oplus (z_1 \gg 27))\cdot c_2,\qquad c_2=\texttt{0x94d049bb133111eb},\\
\operatorname{mix}(k) &= z_2 \oplus (z_2 \gg 31).
\end{aligned}
\]

Здесь \(\oplus\) — исключающее ИЛИ, \(\gg\) — логический сдвиг вправо, умножение по модулю \(2^{64}\). Каждый шаг обратим: сдвиг с XOR (`x ^ (x >> s)`) обратим, умножение на нечётную константу обратимо по модулю \(2^{64}\), а добавление \(\gamma\) — сдвиг. Следовательно, \(\operatorname{mix}\) — **биекция** на \(\{0,\dots,2^{64}-1\}\): разные ключи не дают одинаковых хэшей, а значит, разные частицы не теряются из-за коллизий на 64 битах. Лавинный эффект (изменение одного бита ключа меняет примерно половину бит результата) обеспечивают сдвиги и умножения.

Число в \([0,1)\) берётся из старших 24 бит: \(r=\lfloor\operatorname{mix}(k)/2^{40}\rfloor/2^{24}\). Выбор 24 бит не случаен. Мантисса `float` имеет 24 значащих бита (с неявной единицей), поэтому все числа \(j/2^{24}\), \(j\in[0,2^{24})\), представимы точно, а максимум \((2^{24}-1)/2^{24}<1\): число 1.0 никогда не выпадает, и деление «случайное значение умножить на размер массива» не выйдет за границу.

!!! abstract "Теория"
    Идея SplitMix: G. L. Steele Jr., D. Lea, C. H. Flood, "Fast Splittable Pseudorandom Number Generators", OOPSLA 2014. Финализатор в приведённой форме — из публичной реализации `splitmix64.c` (S. Vigna) на основе вариантов смешивания D. Stafford. Counter-based генераторы как класс: J. K. Salmon, M. A. Moraes, R. O. Dror, D. E. Shaw, "Parallel Random Numbers: As Easy as 1, 2, 3", SC 2011. Сравнение хэшей для GPU и CPU по качеству и цене: M. Jarzynski, M. Olano, "Hash Functions for GPU Rendering", Journal of Computer Graphics Techniques 9(3), 2020. Авторы показывают, что для рендеринга достаточно сравнительно дешёвых хэшей, а как PRNG удобны именно хэши ключа (счётчика).

### 3.3 Составной ключ

Ключ частицы собирается из независимых частей:

\[
k_{p}=\text{seed}\ \oplus\ H(\text{id}_e)\ \oplus\ (\text{serial}\cdot\gamma)\ \oplus\ \bigl[\operatorname{mix}(\text{lineage})\ \text{если частица дочерняя}\bigr],
\]

а значение для конкретного модуля и канала — \(r=\operatorname{mix}\bigl(k_p\oplus \text{id}_m\oplus \text{channel}\oplus c\cdot\text{indep}\bigr)\). Здесь \(H\) — FNV-1a над строкой идентификатора эмиттера, \(\text{id}_m\) — хэш идентификатора модуля, \(c\) — номер компонента. Если складывать части обычным XOR, то при малых целых частях возможны совпадения \(a\oplus b=c\oplus d\). Риск таких совпадений снижается за счёт того, что идентификаторы модулей и каналов — 64-битные FNV-хэши строк (не маленькие номера), а `serial` умножается на нечётную константу \(\gamma\), которая разбрасывает счётчик по старшим битам.

### 3.4 Аккумулятор фиксированного шага

Пусть \(\Delta=1/60\) с, \(a\) — аккумулятор, \(\delta\) — реальный `dt` кадра. Тогда \(T=a+\delta\), число шагов \(n=\lfloor T/\Delta\rfloor\), остаток \(a'=T-n\Delta\). Если соблюдать этот закон без ограничений, то после любой последовательности кадров с суммарным временем \(\Sigma\) выполнено ровно \(\lfloor\Sigma/\Delta\rfloor\) шагов: число шагов зависит от суммы, а не от разбиения на кадры. Следовательно, при неподвижном эмиттере результат симуляции не зависит от частоты кадров.

Это нужно ограничить, иначе возможна «спираль смерти»: если один шаг стоит дольше \(\Delta\) реального времени, накопленная задолженность растёт быстрее, чем её гасят. Бюджет \(n_{max}=8\) шагов на кадр означает: при \(T>n_{max}\Delta\) лишнее время \(T-n_{max}\Delta\) отбрасывается целыми шагами:

\[
\text{dropped}\mathrel{+}=\Bigl\lfloor\frac{T-n_{max}\Delta}{\Delta}\Bigr\rfloor,\qquad a'=n_{max}\Delta+\bigl((T-n_{max}\Delta)\bmod\Delta\bigr)\ \text{перед циклом}.
\]

Дробная часть остаётся в аккумуляторе, чтобы не накапливалась ошибка фазы. При кадре дольше \(8/60\approx133\) мс эффект замедляется, а счётчик потерь это показывает.

!!! abstract "Теория"
    G. Fiedler, "Fix Your Timestep!", Gaffer On Games, 2004: аккумулятор, фиксированный шаг и ограничение числа шагов на кадр как защита от spiral of death.

### 3.5 Rate с дробным переносом

Пусть за шаг должно родиться \(r\Delta\) частиц, где \(r\) — число частиц в секунду. Если родить \(\lfloor r\Delta\rfloor\), то при \(r=30\) частиц/с и \(\Delta=1/60\) получится \(\lfloor 0.5\rfloor=0\), и эмиттер не родит ничего никогда. Решение — перенос остатка. Пусть \(f_n\in[0,1)\) — накопленная дробная часть перед шагом \(n\), \(A_n=r\Delta\) — ожидаемое число за шаг. Тогда

\[
B_n=\lfloor f_n+A_n\rfloor,\qquad f_{n+1}=f_n+A_n-B_n .
\]

Суммируя по шагам, получаем \(\sum_{n<N}B_n=\lfloor f_0+\sum A_n\rfloor\) (остатки сокращаются): суммарное число рождений отличается от интеграла потока меньше чем на 1. Внутри шага \(k\)-е рождение происходит там, где накопленное число достигает целого: \(f+r(t-a)=k+1\), то есть

\[
t_k=a+\frac{k+1-f}{r},\qquad k=0,\dots,B-1 ,
\]

где \(a\) — начало интервала. Для rate, зависящего от времени, значение берётся в середине интервала (правило средней точки), поэтому поток интегрируется со вторым порядком по размеру шага.

Для burst с интервалом \(\tau\) и началом \(t_b\) в цикле эмиттера момент \(k\)-го выброса равен \(t_b+k\tau\). Чтобы не перебирать \(k\) с нуля на каждом шаге, берут первый индекс, попадающий в интервал \((a,b]\): \(k_0=\lceil (a-\text{start}-t_b)/\tau\rceil\).

### 3.6 Порядок событий внутри шага

Внутри шага \(\Delta=16.7\) мс происходят рождения (burst, rate) и смерти. Частица, рождённая на 3 мс с жизнью 5 мс, умирает на 8 мс, и её смерть может породить детей, у которых своя смерть на 10 мс. Хронологию нельзя получить сортировкой заранее: события возникают во время обработки. Нужна очередь с приоритетом: берём событие с минимальным временем, обрабатываем, добавляем порождённые. Стоимость \(O(E\log E)\) при \(E\) событиях за шаг.

Одинаковые времена нужно упорядочить явно. Куча не стабильна, и порядок равных элементов зависит от порядка вставки, а значит, от порядка обхода эмиттеров. Поэтому компаратор строит полный порядок по четвёрке \((\text{offset},\text{kind},\text{key},\text{slot})\): все ключи — свойства самих событий, а не истории вставки.

## 4. Алгоритм по шагам

```text
update(dt, transform):
  если dt не конечен или < 0: исключение; очистить список событий
  если Paused/Complete: выход
  скорость эмиттера = смещение начала координат / dt
  если первый вызов: step(0)                      // burst в нулевой момент
  T = аккумулятор + dt
  если T > 8*Δ: dropped += floor((T - 8Δ)/Δ); T = 8Δ + fmod(T - 8Δ, Δ)
  пока T >= Δ и шагов < 8: step(Δ); T -= Δ

step(dt):
  pending = priority_queue по (offset, kind: Contact < Death < Root < Child, key, slot)
  для каждой живой частицы: если смерть укладывается в шаг: push(Death)
  для каждого эмиттера: roots = ручные + bursts + rate(с переносом дроби); push первого Root
  пока pending не пуст:
    w = pop
    Death: дообновить частицу до момента смерти; dispatch(Death); освободить слот
    Root/Child: spawn (ключ = seed^id^serial*γ^lineage); dispatch(Birth); push смерть
  обновить оставшихся живых до конца шага; удалить умерших; определить Complete
```

```mermaid
flowchart TD
    dt["кадровый dt (переменный)"] --> acc["аккумулятор: до 8 шагов по 1/60"]
    acc --> step["step(1/60)"]
    step --> q{{"priority queue: offset, Death<Root<Child, key, slot"}}
    q -->|Root| sp["spawn: key = seed^emitter^serial*gamma"]
    q -->|Death| dth["update до t_death, слот в freeSlots"]
    q -->|Child| sp
    sp --> ev["dispatch(Birth) -> маршруты событий"]
    dth --> ev2["dispatch(Death) -> маршруты событий"]
    ev --> q
    ev2 --> q
    step --> rend["ParticleRenderer: gather -> sort -> batch -> instanced draw"]
```

## 5. Как это сделано в IkigaiEngine

### 5.1 Хэш и ключ

Генератор — не объект, а две функции:

`src/engine/particleModule/particles.cpp:L16-L25`

```cpp
	uint64_t mixedKey(uint64_t key) {
		key += 0x9e3779b97f4a7c15ull;
		key = (key ^ (key >> 30)) * 0xbf58476d1ce4e5b9ull;
		key = (key ^ (key >> 27)) * 0x94d049bb133111ebull;
		return key ^ (key >> 31);
	}
}
float random01(uint64_t key) {
	return float(mixedKey(key) >> 40) * (1.f / 16777216.f);
}
```

Идентификаторы эмиттера и модуля хэшируются через FNV-1a. Для каналов используются хэши имён полей, например `Lifetime` и `Color`. `src/engine/particleModule/particles.cpp:L7-L14`, `src/engine/resourceModule/particleDefinition.cpp:L789-L792`, `src/engine/resourceModule/particleDefinition.cpp:L916-L922`.

Ключ частицы собирается при рождении:

`src/engine/particleModule/particles.cpp:L424`

```cpp
	p.randomKey = mSeed ^ hash(e.id) ^ (serial * 0x9e3779b97f4a7c15ull) ^ (context ? mixedKey(lineage) : 0);
```

Для значения источника используется `random01(key ^ s.channel ^ (s.independent ? uint64_t(c + 1) * 0xd1b54a32d192ed03ull : 0))`, где `key = p.randomKey ^ module.id`, так что режимы `linked` (одно число на все компоненты) и `independent` (по числу на канал) различаются только множителем (`src/engine/particleModule/particles.cpp:L310`). Для `Uniform` значение равно `min + (max - min) * r`, для `curveRange` — смесь двух кривых по тому же `r` (`:L311-L321`).

Важная деталь, делающая идентичность частицы стабильной: счётчик `serial` увеличивается **до** проверки ёмкости (`src/engine/particleModule/particles.cpp:L391-L395`), а отброшенные рождения тоже прибавляют к `serial` (`:L758-L759`, `:L897-L898`). При одинаковом потоке попыток рождения переполнение ёмкости не сдвигает ключи следующих частиц. Если пропущенная частица должна была вызвать дочерний эффект, поток событий изменится.

!!! info "Вывод"
    Именно сочетание «ключ = чистая функция идентичности» и «идентичность не зависит от судьбы соседей» даёт то, чего не даёт последовательный PRNG (3.1). Платой становится стоимость: каждый вызов `random01` — это три умножения и три сдвига вместо одного обновления состояния, а `sample` вызывается на каждый канал каждого источника каждого модуля каждой частицы на каждом шаге.

Проверка есть в тестах: `checkSeededMotion3D` создаёт два `Runtime` с одним `Seed`, проверяет совпадение позиций и скоростей, совпадение после `restart` и отличие скоростей при другом `Seed` (`testModule/unit/particle/main.cpp:L102-L141`).

### 5.2 Фиксированный шаг и счётчик потерь

Код `update` ограничивает накопленное время. При первом вызове выполняется нулевой шаг, а при заданном прогреве симуляция заранее проходит нужное число шагов. `src/engine/particleModule/particles.cpp:L347-L364`.

`src/engine/particleModule/particles.cpp:L365-L379`

```cpp
	const double budget = 8 * Step;
	const double total = mAccumulator + dt;
	if (total > budget) {
		mDroppedSteps += uint64_t(std::floor((total - budget) / Step));
	}
	// Drop only whole steps and keep the same clock for particles and emission.
	mAccumulator = total > budget ? budget + std::fmod(total - budget, Step) : total;
	const int count = std::min(8, int((mAccumulator + 1e-10) / Step));
	mStepTravel = count > 0 ? (origin - mStepOrigin) / float(count) : MATH::Vector3f {};
	int steps = 0;
	while (mAccumulator + 1e-10 >= Step && steps < 8) {
		step(float(Step), SIZE_MAX, 0, environment);
		mStepOrigin += mStepTravel;
		mAccumulator -= Step;
		++steps;

```

Шаг `Step = 1.0 / 60.0`. Допуск `1e-10` компенсирует ошибки округления. `droppedSteps()` возвращает число пропущенных целых шагов. `src/engine/particleModule/particles.h:L199-L202`.

Скорость эмиттера вычисляется по перемещению за вызов `update`. Для эмиссии по расстоянию перемещение делится между шагами. Если входные матрицы меняются между кадрами, результат зависит от того, когда поступили новые значения. `src/engine/particleModule/particles.cpp:L332-L346`, `src/engine/particleModule/particles.cpp:L372-L385`.

`Particles.Update` получает кадровый `dt` в фазе `AfterObjectUpdate`. У приложения есть отдельный фиксированный шаг симуляции. `src/engine/coreModule/ecs/sceneSimulationHost.cpp:L140-L141`, `src/engine/coreModule/core/app.cpp:L297-L319`.

### 5.3 Очередь событий шага

`Work` хранит смещение внутри шага, вид события, эмиттер, слот, ключ, контекст и нормаль. При равных временах приоритет задаёт порядок `Contact < Death < Root < Child`. `src/engine/particleModule/particles.cpp:L680-L701`.

У столкнувшейся частицы сначала обрабатывается контакт. Смерть освобождает слот перед рождением в тот же момент. Для рождения берётся свободный слот или расширяется массив. `src/engine/particleModule/particles.cpp:L710-L723`, `src/engine/particleModule/particles.cpp:L910-L947`.

`src/engine/particleModule/particles.cpp:L808-L814`

```cpp
					const double amount = (b - a) * rate, previous = state.fraction;
					const auto births = uint32_t(std::floor(previous + amount + 1e-9));
					state.fraction = previous + amount - births;
					for (uint32_t k = 0; k < births; ++k) {
						const double time = a + (k + 1 - previous) / rate;
						add(time, time - start, 1);
					}

```

При непрерывной эмиссии `fraction` переносит остаток между шагами. Время рождения вычисляется по формуле из 3.5. На эмиттер за шаг допускается до 65536 корневых рождений. `src/engine/particleModule/particles.cpp:L753-L759`, `src/engine/particleModule/particles.cpp:L806-L821`.

### 5.4 Маршруты событий и лимиты

`dispatch` записывает снимки рождения, смерти и столкновения. Вероятность маршрута зависит от ключа частицы, идентификатора маршрута и хэша типа события. `src/engine/particleModule/particles.cpp:L825-L885`.

По умолчанию лимиты составляют 4096 событий, 16384 дочерних частиц и глубину 8. Дети получают смещение родителя и ключ `key ^ ((n + 1) * γ)`. Пропуски дочерних рождений отражаются в статистике и `serial`. `src/engine/particleModule/particles.h:L75-L90`, `src/engine/particleModule/particles.cpp:L886-L907`.

### 5.5 Параллельное обновление

`ParticleSimulationSystem::update` обновляет GPU-компоненты отдельно. Для обычных компонентов порядок задают индекс объекта и тип. При наличии минимум 8 активных симуляций и 1024 живых частиц система может распределить целые экземпляры по задачам. `src/engine/coreModule/ecs/systems/particleSimulationSystem.cpp:L41-L47`, `src/engine/coreModule/ecs/systems/particleSimulationSystem.cpp:L231-L325`.

### 5.6 Сборка billboard

`ParticleRenderer::gather` строит `Instance` на CPU-частицу. В режиме `Velocity` ось `up` направлена по проекции скорости на плоскость камеры. Затем базис поворачивается в своей плоскости на угол частицы \(\alpha\). `src/engine/renderModule/particles/particleRenderer.h:L65-L70`, `src/engine/renderModule/particles/particleRenderer.cpp:L184-L215`.

\[
\mathbf r'=\mathbf r\cos\alpha+\mathbf u\sin\alpha,\qquad \mathbf u'=\mathbf u\cos\alpha-\mathbf r\sin\alpha
\]

Размеры масштабируют повёрнутый базис. `src/engine/renderModule/particles/particleRenderer.cpp:L212-L233`.

Развёртку квадрата делает вершинный шейдер из четырёх углов `Corner`:

`assets/engine/shaders/render/portable/particles.vert.glsl:L13-L18`

```glsl
void main() {
    UV=Region.xy+Corner*Region.zw;
    Tint=VertexColor;
    WorldPosition=Origin+Right*(Corner.x-Pivot.x)+Up*(Corner.y-Pivot.y);
    gl_Position=engine_Particles.Projection*vec4(WorldPosition,1);
}
```

Точка квадрата — \(\mathbf o+(c_x-p_x)\mathbf r'+(c_y-p_y)\mathbf u'\), где \(\mathbf p\) — pivot. Мировая позиция вычисляется на GPU, CPU передаёт только 7 векторов на частицу.

При `sortByDepth` глубина равна минус \(z\) в видовом пространстве. `src/engine/renderModule/particles/particleRenderer.cpp:L270-L273`.

### 5.7 Сортировка и батчинг

`draw` сортирует элементы и объединяет подряд идущие в батчи:

`src/engine/renderModule/particles/particleRenderer.cpp:L487-L495`

```cpp
	std::stable_sort(items.begin(), items.end(), [](const auto& a, const auto& b) {
		if (a.layer != b.layer) {
			return a.layer < b.layer;
		}
		if (a.order != b.order) {
			return a.order < b.order;
		}
		return a.depth > b.depth;
	});
```

Ключ сортировки — `(layer, order, depth)` с убывающей глубиной. `stable_sort` сохраняет порядок равных элементов. Соседние CPU-частицы объединяются при совпадении текстуры, материала, смешивания, теста глубины, меша, искажения и мягкости. GPU-залп занимает одну позицию в списке. `src/engine/renderModule/particles/particleRenderer.cpp:L351-L364`, `src/engine/renderModule/particles/particleRenderer.cpp:L487-L515`.

Зачем сортировка. Для обычного альфа-блендинга результат зависит от порядка слоёв. Пусть цвета слоёв \(C_A,C_B\) и фон \(C_0\), коэффициенты непрозрачности \(\alpha_A,\alpha_B\). Оператор «over» даёт: порядок \(A\) над \(B\):

\[
C_{AB}=\alpha_AC_A+(1-\alpha_A)\alpha_BC_B+(1-\alpha_A)(1-\alpha_B)C_0,
\]

порядок \(B\) над \(A\): \(C_{BA}=\alpha_BC_B+(1-\alpha_B)\alpha_AC_A+(1-\alpha_A)(1-\alpha_B)C_0\). Разность коэффициентов:

\[
C_{AB}-C_{BA}=\alpha_A\alpha_B\,(C_A-C_B).
\]

Она нулевая, только если один слой прозрачный или цвета совпадают, значит, порядок важен. Для `Additive` (\(C=\alpha_sC_s+C_d\)) операция коммутативна, и сортировка не нужна; движок сортирует все режимы одним ключом.

!!! abstract "Теория"
    Оператор «over» и premultiplied alpha: T. Porter, T. Duff, "Compositing Digital Images", SIGGRAPH 1984. Сортировка частиц по глубине и её пределы (пересекающиеся частицы дают неверный порядок) — один из мотивов order-independent transparency: M. McGuire, L. Bavoil, "Weighted Blended Order-Independent Transparency", Journal of Computer Graphics Techniques 2(2), 2013. Оригинальное описание частичных систем: W. T. Reeves, "Particle Systems: A Technique for Modeling a Class of Fuzzy Objects", ACM Transactions on Graphics 2(2), 1983.

### 5.8 Баллистический залп на GPU

При постоянном ускорении \(a\) и шаге \(h=1/60\) сначала обновляется скорость \(v_k=v_{k-1}+ah\), затем положение \(x_k=x_{k-1}+v_kh\). Суммируем скорости от первого до \(n\)-го шага.

\[
x_n=x_0+nv_0h+ah^2\frac{n(n+1)}2
=x_0+v_0t+\frac{a}{2}t(t+h),\qquad t=nh.
\]

Здесь \(x_0,v_0\) — положение и скорость при рождении. Слагаемое \(a t h/2\) сохраняет порядок полунеявного Эйлера. Для искр с ускорением по Y −9,81 м/с² через 30 шагов вклад ускорения равен −1,267125 м. `src/engine/particleModule/particles.cpp:L549-L576`, `assets_packs/particle_simulation/shaders/particles/ballistic.glsl:L36-L42`, `assets/engine/particles/sparks3d.particle.json:L64-L81`.

GPU использует ключ залпа и номер слота. Для \(N\) частиц слот \(i\) получает долю \((i+u_i)/N\) при \(0\le u_i<1\). Доли упорядочены, поэтому CPU может вычислить срок жизни последнего слота и узнать момент окончания без чтения GPU-буфера. `src/engine/renderModule/particles/gpuParticleBurst.cpp:L13-L24`, `src/engine/renderModule/particles/gpuParticleBurst.cpp:L230-L247`, `assets_packs/particle_simulation/shaders/particles/ballistic.glsl:L23-L29`.

Compute записывает живые частицы в плотный массив. `atomicAdd` даёт уникальный индекс, но порядок записи зависит от исполнения потоков. Случайные значения уже определены по номеру слота. При отсутствии необходимых возможностей драйвера вершинный шейдер вычисляет траекторию при отрисовке. Для несовместимого эффекта компонент создаёт CPU-симулятор. `assets_packs/particle_simulation/shaders/particles/burst.comp.glsl:L13-L19`, `assets_packs/particle_simulation/shaders/particles/ballistic.vert.glsl:L1-L14`, `src/engine/renderModule/particles/gpuParticleBurst.cpp:L113-L153`, `src/engine/coreModule/ecs/components/gpuParticleSystem3DComponent.cpp:L11-L23`.

## 6. Стоимость

Для \(L\) живых частиц, \(M\) модулей и \(E\) событий один CPU-шаг требует порядка \(O(LM+E\log E)\) при фиксированной стоимости модуля. Поиск по кривым и запросы поля высот добавляют работу. На кадр приходится до восьми обычных шагов, отдельно возможен прогрев. `src/engine/particleModule/particles.cpp:L347-L380`, `src/engine/particleModule/particles.cpp:L535-L576`, `src/engine/particleModule/particles.cpp:L680-L723`.

CPU сортирует \(n\) элементов за \(O(n\log n)\). Для каждого батча создаётся меш и загружается поток экземпляров. У GPU-залпа один элемент сортировки. Для \(N\) исходных искр compute запускает \(\lceil N/64\rceil\) групп и выделяет \(32N\) байт под позиции и скорости. Вершинный путь обрабатывает весь исходный залп. `src/engine/renderModule/particles/particleRenderer.cpp:L487-L538`, `src/engine/renderModule/particles/gpuParticleBurst.cpp:L270-L286`, `src/engine/renderModule/particles/gpuParticleBurst.cpp:L316-L325`, `assets_packs/particle_simulation/shaders/particles/ballistic.glsl:L1-L4`.

## 7. Альтернативы и современная практика

!!! abstract "Теория"
    - **GPU-симуляция.** Частицы в compute-шейдере, рождение и смерть через атомарные счётчики и списки слотов; рендер через indirect draw без возврата данных на CPU. Миллионы частиц, но порядок рождений и событий «хронологически» недетерминирован без дополнительных усилий. Подход Niagara (Unreal Engine) и VFX Graph (Unity) использует GPU-эмиттеры и CPU-эмиттеры в зависимости от нужд эффекта.
    - **Counter-based PRNG на GPU.** Philox и Threefry (Salmon et al., SC 2011) и компактные целочисленные хэши (Jarzynski, Olano, JCGT 2020) используют ровно тот же принцип «значение = функция ключа», обеспечивая воспроизводимость в параллельном коде. PCG (M. E. O'Neill, "PCG: A Family of Simple Fast Space-Efficient Statistically Good Algorithms for Random Number Generation", 2014) — быстрый последовательный генератор, удобный, когда порядок использования фиксирован.
    - **Детерминизм в сетевых играх.** Для lockstep нужен ещё и детерминизм арифметики (одинаковые результаты с плавающей точкой на разных платформах), чего движок не обещает: детерминизм здесь — свойство при одинаковых `Seed`, последовательности `dt` и бинарных результатах `float`.
    - **Сортировка и прозрачность.** Для частиц, пересекающихся в пространстве, сортировка по центру неточна. Альтернативы: weighted blended OIT (McGuire, Bavoil 2013), depth peeling, а также аддитивный режим, где порядок не нужен.
    - **Батчинг.** Атлас текстур и один материал на эффект уменьшают число батчей; GPU-driven рендер (indirect draw) убирает CPU-создание мешей.

Выбор зависит от доступных модулей. Для цепочки событий или столкновений нужен CPU. Для одиночного баллистического залпа с постоянным ускорением подходит GPU. `src/engine/renderModule/particles/gpuParticleBurst.cpp:L31-L77`.

## 8. Упражнения

1. **Зависимость от порядка.** Пусть три частицы берут по 2 числа из последовательного генератора. Третья частица не помещается в ёмкость в одном запуске и помещается в другом. Выпишите, какие номера \(u_j\) получает четвёртая частица в обоих случаях. Затем покажите, что в hash-based схеме её значения совпадают, и объясните роль инкремента `serial` до проверки ёмкости (`src/engine/particleModule/particles.cpp:L391-L395`).
2. **Дробный перенос.** При \(r=40\) частиц/с и \(\Delta=1/60\) выпишите последовательность \(B_n\) и \(f_n\) для первых 6 шагов при \(f_0=0\). Найдите времена \(t_k\) рождений внутри каждого шага и проверьте, что сумма \(B_n\) равна \(\lfloor 6\cdot 40/60\rfloor\).
3. **Бюджет шагов.** Кадр длится 250 мс, аккумулятор пуст. Сколько шагов выполнится, чему станет `droppedSteps()` и чему равен остаток аккумулятора? Каков эффект при повторе таких кадров?
4. **Эксперимент в `testModule/`.** Расширьте идею теста `checkSeededMotion3D` во временной программе (не для коммита): прогоните два `Runtime<3>` с одним `Seed`, один шагом `update(1/60)` 60 раз, другой — кадрами по 1/30, 1/20 и 1/15 с (суммарно 1 секунда), с `emit` до начала. Сравните позиции частиц. Затем добавьте движение трансформации между кадрами и проверьте, остаётся ли равенство (ожидается, что нет; почему, объясните по 5.2).

**Проверка на демосцене.** В `particles-demo.json` у `Sparks` и `GPU sparks` одинаковые `Seed=13` и определение эффекта. Для залпа в 128 частиц вычислите число групп и размер буфера. Ответ — 2 группы и 4096 байт. Сравните период в 2 секунды с максимальной жизнью 1,2 с. Между залпами ожидается минимум 0,8 с без искр. `assets/game/scenes/particles-demo.json:L132-L180`, `assets/engine/particles/sparks3d.particle.json:L8-L35`.

## См. также

- Страницы движка: [Частицы (VFX)](../../engine/simulation/particles.md), [Жизненный цикл приложения](../../engine/core/app-lifecycle.md), [Профилирование](../../engine/foundation/profiling.md).
- Уроки: [Интеграторы](integrators.md), [Кривые и интерполяция](../c0-math/curves.md), [Игровой цикл и фиксированный шаг](../c1-architecture/game-loop.md), [Скелетная анимация и skinning](skinning.md).
