---
title: "C6.3 Разрешение контактов"
description: "Импульсы в контакте, эффективная масса, упругость, конус трения Кулона, sequential impulses с накопленным зажимом (2D) против worst-first Миллингтона (3D), коррекция позиций, warm starting и стоимость"
verified_at: c5ac025c
---

# C6.3 Разрешение контактов

В [C6.2](sat-contacts.md) мы получили манифолд: нормаль, глубину и до четырёх точек. Теперь нужно изменить скорости (и положения) тел так, чтобы они не проникали друг в друга, отскакивали с заданной упругостью и скользили с трением. Справочные страницы: [3D физика](../../engine/simulation/physics3d.md) и [2D физика](../../engine/simulation/physics2d.md). Вики-концепт `millington-contact-resolver` описывает тот же резолвер кратко.

Предпосылки: [C6.1](integrators.md) (подшаги), C0.1 (векторы и матрицы), понятие тензора инерции.

## 1. Задача

Контакт — одностороннее ограничение: тела могут разлетаться, но не могут сближаться. Формально для нормальной скорости сближения \(v_n\) и нормального импульса \(j_n\) должно выполняться \(v_n' \ge 0\), \(j_n \ge 0\) и \(j_n v_n' = 0\) (импульс есть только там, где контакт «держит»). Это линейная задача дополнительности (LCP). Решить её точно (метод Лемке, блочные решатели) дорого, поэтому игровые движки решают её итеративно, жертвуя точностью ради предсказуемого времени.

В IkigaiEngine два решателя разных школ:

- 3D (`PhysicWorld`) использует резолвер из книги Миллингтона: на каждой итерации выбирается самый «тяжёлый» контакт (worst-first) и решается отдельно.
- 2D (`World2D`) использует sequential impulses Катто: проход по всем контактам, накопленный импульс зажимается в \([0, \infty)\) и в конус трения.

Сравнение этих двух подходов на одном и том же классе задач — главная педагогическая ценность урока.

## 2. Базовые понятия

- **Нормаль контакта** \(\mathbf n\) и касательные \(\mathbf t_1, \mathbf t_2\); вместе — базис контакта.
- **Относительная скорость точки контакта**: \(\mathbf v_{rel} = (\mathbf v_B + \boldsymbol\omega_B\times\mathbf r_B) - (\mathbf v_A + \boldsymbol\omega_A\times\mathbf r_A)\), где \(\mathbf r_A, \mathbf r_B\) — векторы от центров масс до точки.
- **Импульс** \(\mathbf P\): мгновенный обмен количеством движения. Меняет \(\mathbf v\) на \(m^{-1}\mathbf P\) и \(\boldsymbol\omega\) на \(I^{-1}(\mathbf r\times\mathbf P)\).
- **Эффективная масса** \(1/K\): насколько «тяжело» менять скорость точки контакта вдоль оси (учитывает массы и вращение).
- **Упругость** \(e\in[0,1]\): коэффициент восстановления Ньютона.
- **Трение Кулона**: касательный импульс ограничен \(\|\mathbf j_t\| \le \mu j_n\) (конус трения).
- **Накопленный импульс** (accumulated impulse): суммарный импульс контакта за все итерации, а не приращение итерации.
- **Warm starting**: начало итераций не с нуля, а с импульсов прошлого шага.
- **Позиционная коррекция**: отдельный механизм, возвращающий проникшие тела обратно (Baumgarte, split impulse, нелинейная проекция).

## 3. Математика

### 3.1 Нормальный импульс и эффективная масса

Приложим импульс \(\mathbf P = j\,\mathbf n\) к телу \(B\) и \(-\mathbf P\) к \(A\) в точке контакта. Скорости точек меняются на

\[
\Delta\mathbf v_B = m_B^{-1}\mathbf P + (I_B^{-1}(\mathbf r_B\times\mathbf P))\times\mathbf r_B, \quad
\Delta\mathbf v_A = -\big[m_A^{-1}\mathbf P + (I_A^{-1}(\mathbf r_A\times\mathbf P))\times\mathbf r_A\big].
\]

Проекция изменения относительной скорости на нормаль:

\[
\Delta v_n = j\,K_n, \qquad
K_n = m_A^{-1} + m_B^{-1} + (\mathbf r_A\times\mathbf n)\cdot I_A^{-1}(\mathbf r_A\times\mathbf n) + (\mathbf r_B\times\mathbf n)\cdot I_B^{-1}(\mathbf r_B\times\mathbf n).
\]

Здесь использована тождественная запись \(\mathbf n\cdot((I^{-1}(\mathbf r\times\mathbf n))\times\mathbf r) = (\mathbf r\times\mathbf n)\cdot I^{-1}(\mathbf r\times\mathbf n)\) (циклическая перестановка смешанного произведения). \(K_n\) — скалярная «обратная масса контакта», а импульс, меняющий нормальную скорость на \(\Delta v\), равен \(j = \Delta v/K_n\). Для 2D с \(I^{-1}\) скаляром формула та же с \((\mathbf r\times\mathbf n)\) как скаляром (в движке `effectiveMass`: `src/engine/physics2dModule/world2d.cpp:L46-L49`).

### 3.2 Упругость

Закон Ньютона: нормальная скорость после удара \(v_n' = -e\,v_n\) (для сближения \(v_n < 0\) при нормали \(A\to B\)). Подставив \(v_n' = v_n + jK_n\), получаем

\[
j = -\frac{(1 + e)\,v_n}{K_n}.
\]

Если \(e = 0\), импульс просто гасит нормальную скорость (\(j = -v_n/K_n\)). При \(e > 0\) на медленных контактах возникает проблема: гравитация на каждом подшаге прибавляет \(g h\) к скорости, и тело, лежащее на плоскости, получает \(v_n = -gh\) и отскакивает на \(e\,g h\) каждый подшаг. Поэтому нужны две защиты: порог (отскок выключен при малой скорости сближения) и учёт скорости, набранной за счёт ускорения в этом подшаге (§5.3).

### 3.3 Конус трения

Для касательной составляющей контакт может удерживать тела от скольжения, пока \(\|\mathbf j_t\| \le \mu j_n\). Это круговой конус в 3D, а в 2D, где касательная одномерна, — отрезок \([-\mu j_n, \mu j_n]\). Идеальный (static) режим: касательный импульс гасит всю тангенциальную скорость контакта (\(\mathbf v_t' = 0\)), если для этого хватает конуса. Иначе (dynamic): импульс лежит на границе конуса, направленный против скольжения.

Комбинированные коэффициенты пары тел принято брать как \(\mu = \sqrt{\mu_A\mu_B}\) и \(e = \max(e_A, e_B)\). Это соглашение; физического закона за ним нет.

### 3.4 LCP и projected Gauss-Seidel: зачем зажимать накопленный импульс

Для всех нормальных контактов вместе ограничения образуют LCP: найти \(\boldsymbol\lambda\ge 0\), такие что \(\mathbf w = A\boldsymbol\lambda + \mathbf b \ge 0\) и \(\boldsymbol\lambda^{\mathsf T}\mathbf w = 0\). Здесь \(\lambda_i\) — нормальный импульс контакта \(i\); \(A = J M^{-1}J^{\mathsf T}\) — матрица эффективных масс (диагональ \(A_{ii} = K_i\)), \(J\) — якобиан контактов; \(\mathbf b\) — скорости сближения до решения. Метод **projected Gauss-Seidel** (PGS) обходит контакты по очереди и для каждого делает

\[
\lambda_i \leftarrow \max\Big(0,\ \lambda_i - \frac{(A\boldsymbol\lambda + \mathbf b)_i}{A_{ii}}\Big).
\]

Это ровно «sequential impulses» (Катто): тело получает приращение \(\Delta\lambda_i = \lambda_i^{new} - \lambda_i^{old}\), а зажим \(\max(0,\cdot)\) применяется к **накопленному** \(\lambda_i\), не к приращению. Почему именно так? Допустим, итерация 1 дала контакту \(\lambda = 5\), а затем соседний контакт сдвинул тела так, что нужный импульс стал 3. Зажим приращения \(\Delta\lambda \ge 0\) не позволил бы вернуть лишние 2: контакт продолжал бы отталкивать сильнее нужного и накачивал энергию. Зажим накопленного даёт \(\Delta\lambda = -2\) (разрешено, потому что \(\lambda\) остаётся \(\ge 0\)), и контакт не может «притягивать» (\(\lambda < 0\)), но может ослабнуть. Тот же приём применяется к трению: \(j_t\) зажимается в \([-\mu j_n, \mu j_n]\) по накопленному \(j_n\).

!!! abstract "Теория"
    PGS как решатель LCP для контактов: R. Cottle, J.-S. Pang, R. Stone, *The Linear Complementarity Problem*, SIAM, 2009 (переиздание 1992); применение в играх: E. Catto, «Iterative Dynamics with Temporal Coherence», GDC 2005; его же «Fast and Simple Physics using Sequential Impulses», GDC 2006. Обзор методов для компьютерной графики: J. Bender, K. Erleben, J. Trinkle, «Interactive Simulation of Rigid Body Dynamics in Computer Graphics», Computer Graphics Forum 33(1), 2014.

### 3.5 Резолвер Миллингтона: worst-first и желаемое изменение скорости

Миллингтон не решает LCP, а на каждой итерации выбирает контакт с наибольшим «желаемым изменением скорости» \(\Delta v^*\) и решает его целиком. Для нормальной составляющей

\[
\Delta v^* = -v_n - e\,(v_n - v_{acc}), \qquad v_{acc} = \text{нормальная составляющая скорости, набранной от ускорений за подшаг},
\]

где \(v_n\) — скорость сближения вдоль нормали. В коде \(v_{acc}\) собирается как \((\mathbf a_0 - \mathbf a_1)\cdot\mathbf n\,h\) по бодрствующим телам, \(\mathbf a\) — ускорение тела за подшаг (гравитация и внешние силы), \(h\) — длина подшага. Член \(v_{acc}\) вычитается из скорости перед умножением на \(e\): отскок считается только от скорости, не вызванной ускорением в этом же подшаге, поэтому покоящееся тело не «подпрыгивает» из-за гравитации. Затем \(j = \Delta v^*/K_n\) (без трения, как в §3.1).

Если выбирать контакт с максимальным остатком и после каждого приложения пересчитывать остатки соседей, получится метод **Гаусса-Саутвелла** (Southwell relaxation, 1940): вместо круговой очереди Гаусса-Зейделя выбирается компонента с наибольшей невязкой. Невязкой здесь является \(\Delta v^*\), а «обновлением» — приложение импульса.

Ключевое отличие от PGS: Миллингтон применяет только **положительные** приращения (\(\Delta v^* > \varepsilon\)). Накопленный импульс не может уменьшиться, перезапас отталкивания не возвращается. Взамен «worst-first» гарантирует, что самый нарушенный контакт не ждёт своей очереди.

### 3.6 Позиционная коррекция

Контакт возникает после того, как тела уже проникли друг в друга на \(d\) (глубина из манифолда). Как вернуть?

**Baumgarte.** Для ограничения \(C(\mathbf x) = 0\) (здесь \(C = -d\)) добавим в скоростное ограничение смещение \(b = \tfrac{\beta}{h}C\): требуем \(\dot C = -\tfrac{\beta}{h}C\). За шаг ошибка умножается на \(1-\beta\) (из \(C_{n+1}\approx C_n + h\dot C\)), \(\beta\in(0,1]\), обычно 0.1-0.2. Недостаток: коррекция идёт через **скорость**, и тело приобретает реальную кинетическую энергию (пружинит). Метод предложен в J. Baumgarte, «Stabilization of constraints and integrals of motion in dynamical systems», Computer Methods in Applied Mechanics and Engineering 1, 1972.

**Split impulse / псевдоскорость.** Возвращающий импульс применяется к отдельной «псевдоскорости», которая двигает позиции, но не попадает в реальную скорость (энергия не накачивается).

**Нелинейная проекция.** Позиции сдвигаются напрямую вдоль нормали пропорционально обратным инерциям, скорости не трогаются. Это то, что делает Миллингтон («non-linear projection») и позиционный проход Box2D (Catto называет его nonlinear Gauss-Seidel, NGS). Распределение сдвига между линейной и угловой частями пропорционально «инерциям» \(m^{-1}\) и \((\mathbf r\times\mathbf n)\cdot I^{-1}(\mathbf r\times\mathbf n)\); угловая часть ограничивается, чтобы не раскручивать тела при большой массе и малой инерции.

### 3.7 Warm starting и стоимость

Из кадра в кадр набор контактов меняется мало, а накопленные импульсы почти такие же. Если начать итерации с \(\lambda^{(0)} = \lambda^{prev}\) (применив их к скоростям заранее), PGS стартует рядом с решением, и 4-8 итераций дают результат, для которого без warm starting нужны десятки. Условие: нужно **сопоставить** контакты между шагами — по feature id (Box2D) или по близости точек (Bullet).

Стоимость: у PGS каждая итерация проходит все \(N\) контактов, итого \(O(IN)\) решений контакта (по \(\sim 100\) FLOP). У резолвера Миллингтона каждая итерация решает **один** контакт, но делает \(O(N)\) операций на поиск максимума и обновление соседей, итого \(O(IN)\) простых сравнений и всего \(I\) решений контакта.

## 4. Алгоритм по шагам

```text
Sequential impulses (2D), на каждый подшаг:
  integrate(h)
  contacts = findContacts()                       // для каждой точки: j_n = j_t = 0, bounce
  repeat velocityIterations:
      для каждого контакта, для каждой точки:
          K = effectiveMass(n);   Δ = (bounce - v_rel·n)/K
          j_n_new = max(0, j_n + Δ);  apply(j_n_new - j_n);  j_n = j_n_new
          K_t = effectiveMass(t); Δ_t = -v_rel·t/K_t
          j_t_new = clamp(j_t + Δ_t, -μ j_n, μ j_n);  apply(j_t_new - j_t)
  repeat positionIterations: сдвинуть позиции на 0.5·max(0, d - slop)/(m_A^-1 + m_B^-1)

Worst-first (3D), на каждый подшаг:
  integrate(h);  contacts = solveRigid()           // пересоздаются с нуля
  prepare:    для каждого: базис, v_rel, Δv*
  repeat positionIterations:  выбрать max penetration > 0.01; сдвинуть; обновить соседей
  repeat velocityIterations:  выбрать max Δv* > 0.01;  приложить импульс;  обновить соседей
```

```mermaid
flowchart LR
    subgraph SI["2D: sequential impulses"]
      A1["итерация i"] --> A2["контакт 1: Δj, зажим"]
      A2 --> A3["контакт 2: Δj, зажим"]
      A3 --> A4["... все N"]
      A4 --> A1
    end
    subgraph WF["3D: worst-first"]
      B1["итерация i"] --> B2["скан N: max Δv*"]
      B2 --> B3["один импульс"]
      B3 --> B4["обновить контакты с общим телом"]
      B4 --> B1
    end
```

## 5. Как это сделано в IkigaiEngine

### 5.1 3D: сборка контактов

`solveRigid` превращает манифолды в `Contact` для каждой пары листьев, соединяя тела и материал:

```cpp
// src/engine/physicsModule/physicWorld.cpp:L543-L551
auto& c = mContacts[mContactCount++];
c.contactPoint = manifold.points[i].position;
c.penetration = manifold.points[i].penetration;
c.contactNormal = -manifold.normal; // Legacy solver uses B-to-A.
c.setBodyData(&a, &b, std::sqrt(a.friction * b.friction), std::max(a.restitution, b.restitution));
const auto relative = a.getVelocity() + a.getRotation().cross(c.contactPoint - a.getPosition()) - b.getVelocity()
	- b.getRotation().cross(c.contactPoint - b.getPosition());
c.closingSpeed = std::max(0.f, -relative.dot(c.contactNormal));
}
```

Нормаль инвертируется: манифолд даёт \(A\to B\), а резолвер Миллингтона ждёт нормаль, направленную к первому телу (в `calculateContactBasis` она становится осью \(x\) базиса, `src/engine/physicsModule/contacts.cpp:L52-L87`). Трение и упругость комбинируются так, как в §3.3: \(\sqrt{\mu_A\mu_B}\) и \(\max(e_A,e_B)\). Потом `mResolver.setIterations(...)` и `resolveContacts` (`src/engine/physicsModule/physicWorld.cpp:L555-L556`). Контакты пересобираются с нуля на каждый подшаг (и на каждую joint-итерацию), персистентности нет.

### 5.2 Три фазы и что означает «итерация»

```cpp
// src/engine/physicsModule/contacts.cpp:L472-L478
prepareContacts(contacts, numContacts, duration);

// Resolve the interpenetration problems with the contacts.
adjustPositions(contacts, numContacts, duration);

// Resolve the velocity problems with the contacts.
adjustVelocities(contacts, numContacts, duration);
```

Позиции решаются **до** скоростей. `adjustVelocities` (`src/engine/physicsModule/contacts.cpp:L490-L540`) на каждой итерации находит контакт с максимальным `desiredDeltaVelocity > velocityEpsilon` (по умолчанию 0.01 м/с), применяет импульс и пересчитывает скорости у контактов, делящих с ним тело (`:L519-L537`). Если подходящих нет, цикл выходит досрочно (`:L506-L508`).

!!! info "Вывод"
    **Итерация здесь — это один импульс, а не проход по всем контактам.** `velocityIterationsUsed` растёт на 1 после одного `applyVelocityChange` (`src/engine/physicsModule/contacts.cpp:L538`). При `velocityIterations = 12` за подшаг получают импульс не более 12 контактов, даже если их 1024. Стопка из 5 коробок с 4 точками на пару (20 контактов) не может быть обработана за одну фазу целиком. Резолвер полагается на то, что пересборка контактов каждый подшаг и накопление скоростей в телах компенсируют недобор. Сравните: у SI 8 итераций означают \(8N\) решений. Оценка по коду, на сценариях не измерялась (упражнение 3).

Внутри joint-итераций мир ставит `setIterations(1, 1)` (`src/engine/physicsModule/physicWorld.cpp:L555`), то есть каждый вызов `solveRigid` обрабатывает один «худший» контакт по скорости и один по проникновению, зато вызывается до 12 раз за подшаг (см. [C6.4](joints.md)).

### 5.3 Скорость сближения и упругость

`calculateDesiredDeltaVelocity` реализует формулу §3.5:

```cpp
// src/engine/physicsModule/contacts.cpp:L132-L140
	// If the velocity is very slow, limit the restitution
	float thisRestitution = restitution;
	if (abs(contactVelocity.x) < velocityLimit) {
		thisRestitution = (float)0.0f;
	}

	// Combine the bounce velocity with the removed
	// acceleration velocity.
	desiredDeltaVelocity = -contactVelocity.x - thisRestitution * (contactVelocity.x - velocityFromAcc);
```

Порог отскока `velocityLimit = 0.25` м/с (`src/engine/physicsModule/contacts.cpp:L119`). Скорость от ускорения `velocityFromAcc` собирается только для бодрствующих тел (`:L122-L130`), а плоская часть этой скорости прибавляется к контактной скорости, чтобы трение гасило её (`:L99-L112`). Значит, для покоящегося тела \(v_n = v_{acc}\), и отскока нет ни при каком \(e\): член \((v_n - v_{acc}) = 0\).

### 5.4 Импульс: без трения и с трением

Без трения (`friction == 0`) импульс скалярный, \(j = \Delta v^*/K_n\) (`src/engine/physicsModule/contacts.cpp:L220-L252`). С трением строится матрица \(3\times3\) \(K = R^{\mathsf T}\,K_{lin}\,R\) в базисе контакта (\(K_{lin}\) собирается через кососимметрическую матрицу \([\mathbf r]_\times\), плюс \(m^{-1}\mathbb 1\)), затем решается \(\mathbf p = K^{-1}(\Delta v^*, -v_{t_1}, -v_{t_2})\) (`:L254-L306`). Проверка конуса:

```cpp
// src/engine/physicsModule/contacts.cpp:L309-L320
	float planarImpulse = sqrt(impulseContact.y * impulseContact.y + impulseContact.z * impulseContact.z);
	if (planarImpulse > impulseContact.x * friction) {
		// We need to use dynamic friction
		impulseContact.y /= planarImpulse;
		impulseContact.z /= planarImpulse;

		impulseContact.x = deltaVelocity.getData()[0] + deltaVelocity.getData()[1] * friction * impulseContact.y
			+ deltaVelocity.getData()[2] * friction * impulseContact.z;
		impulseContact.x = desiredDeltaVelocity / impulseContact.x;
		impulseContact.y *= friction * impulseContact.x;
		impulseContact.z *= friction * impulseContact.x;
	}
```

Если касательный импульс вне круглого конуса, он нормируется на границу: \(\mathbf p = p_n(1, \mu\mathbf d)\), где \(\mathbf d\) — единичное направление скольжения. Нормальный импульс пересчитывается из условия, что нормальная скорость меняется ровно на \(\Delta v^*\): \(K_{00}p_n + \mu p_n(K_{01}d_1 + K_{02}d_2) = \Delta v^*\), откуда \(p_n = \Delta v^*/(K_{00} + \mu K_{01}d_1 + \mu K_{02}d_2)\) — это строки 315-317. Статического и динамического коэффициентов нет: один \(\mu\) для обоих режимов. В конус попадает круговой, а не пирамидальный вариант.

`normalImpulse` контакта накапливается в `applyVelocityChange` как `max(0, impulseContact.x)` (`:L195`) и нужен только для `ImpactEvent` (`src/engine/physicsModule/physicWorld.cpp:L557-L576`), а не как накопленный зажим SI: решение не использует эту величину для зажима.

### 5.5 Позиции

`applyPositionChange` распределяет глубину по телам пропорционально \(m^{-1}\) и угловой инерции вдоль нормали и ограничивает угловую часть величиной `0.2 * |r_perp|` (`src/engine/physicsModule/contacts.cpp:L324-L387`), потом сдвигает позицию и поворачивает кватернион первым порядком (`:L409-L422`). `adjustPositions` выбирает контакт с наибольшим проникновением больше `positionEpsilon = 0.01` и после сдвига обновляет проникновения соседей (`:L542-L594`). Скоростей этот проход не касается, то есть это нелинейная проекция из §3.6, без Baumgarte и без псевдоскорости.

!!! info "Вывод"
    Порог \(\varepsilon_{pos} = 0.01\) м одновременно служит и «допустимым проникновением» (slop): тела могут залегать друг в друга на 1 см без коррекции. В 2D аналогичный `contactSlop = 0.003` (`src/engine/physics2dModule/physics2d.h:L116`). Для мелких объектов (шарик радиусом 5 см) 1 см — это 20 % радиуса.

### 5.6 2D: sequential impulses

`solveContacts` (`src/engine/physics2dModule/world2d.cpp:L247-L287`) реализует цикл из §4, включая накопленный зажим:

```cpp
// src/engine/physics2dModule/world2d.cpp:L269-L273
float old = p.normalImpulse;
p.normalImpulse = std::max(0.0f, old + (p.bounce - dot(relative, c.normal)) / k);
Vec2 push = c.normal * (p.normalImpulse - old);
impulse(a, -push, ra);
impulse(b, push, rb);
```

Конус в 2D — отрезок: `p.tangentImpulse = clamp(old - dot(relative, tangent)/k, -limit, limit)` с `limit = friction * p.normalImpulse` (`:L278-L281`). Упругость вводится смещением `bounce`, вычисленным один раз при построении контакта: `bounce = -e * speed`, только если скорость сближения быстрее 1 м/с (`src/engine/physics2dModule/world2d.cpp:L237-L243`). Накопленные импульсы живут на время подшага: `mContacts.clear()` и новые контакты на каждом подшаге (`:L219`), поэтому накопление работает между скоростными итерациями (по умолчанию 8), но не между подшагами и тиками. Позиционный проход повторно вызывает `detect` и сдвигает позиции на \(\tfrac12\max(0, d - s)/(m_A^{-1} + m_B^{-1})\) (`:L428-L443`).

Сравнение двух решателей:

| Свойство | 3D (Миллингтон) | 2D (SI) |
|---|---|---|
| Порядок обхода | наибольшая невязка | порядок контактов |
| Что такое итерация | 1 импульс | проход по всем точкам |
| Зажим | только положительные приращения | накопленный \(j_n \ge 0\), \(j_t\) в конусе |
| Конус трения | круговой, нормировка | отрезок |
| Позиции | нелинейная проекция, до скоростей | \(0.5\cdot\)(d - slop), после скоростей |
| Warm starting | нет | нет |
| Упругость | порог 0.25 м/с, вычитание \(v_{acc}\) | смещение при \(|v| > 1\) м/с |
| Итерации по умолчанию | 12 / 12 | 8 / 4 |

## 6. Стоимость

- **Резолвер Миллингтона.** На каждую итерацию: скан \(N\) контактов (одно сравнение) и обновление: двойной цикл по телам контакта, \(4N\) сравнений указателей (`src/engine/physicsModule/contacts.cpp:L519-L537`). Итого \(\approx 5NI\) простых операций плюс \(I\) решений контакта; для \(N = 1024\), \(I = 12\) порядка 60 тыс. операций на фазу и подшаг, плюс одна фаза позиций.
- **Контакт** хранит указатели на тела, матрицу \(3\times3\) базиса, два вектора плеча и скорость, то есть около 200 байт (оценка по `src/engine/physicsModule/contacts.h:L10-L63`). Буфер `mContacts` растёт удвоением до `maximumContacts` (`src/engine/physicsModule/physicWorld.cpp:L539-L541`).
- **SI 2D.** \(8N_p\) решений точек на подшаг (\(N_p\) — число точек), каждое около 60-100 FLOP; позиционный проход добавляет \(4N\) вызовов `detect` (`src/engine/physics2dModule/world2d.cpp:L429-L436`), что дороже самих скоростных итераций для сложных полигонов.
- **Контакты пересобираются** каждый подшаг (3D: и каждую joint-итерацию), так что доминирует не решатель, а narrowphase: см. [C6.2](sat-contacts.md).
- Измерений решателя в движке нет; в `testModule/` нет бенчмарков контактов (поиск `ContactResolver` вне `src/engine` не даёт сценариев, кроме косвенных через `PhysicWorld`).

## 7. Альтернативы и современная практика

!!! abstract "Теория"
    - **Sequential impulses с warm starting.** E. Catto, GDC 2005 и 2006; реализация Box2D и Box2D-Lite. Контакты хранят накопленные импульсы между кадрами по feature id.
    - **Soft step.** E. Catto, «Solver2D» (блог Box2D, 2024) и Box2D v3: подшаги с одной итерацией, мягкие ограничения, релаксация. Идея близка к «Small Steps in Physics Simulation» (Macklin и др., SCA 2019).
    - **Блочные и прямые решатели.** D. Baraff, «Fast contact force computation for nonpenetrating rigid bodies», SIGGRAPH 1994 (прямое решение LCP); D. Stewart, J. Trinkle, «An implicit time-stepping scheme for rigid body dynamics with inelastic collisions and Coulomb friction», Int. J. Numer. Methods Eng. 39, 1996 (LCP на шаг).
    - **Параллелизм.** R. Tonge et al., «Mass splitting for jitter-free parallel rigid body simulation», SIGGRAPH 2012: разбиение массы тела по раскраске графа контактов.
    - **Книга.** I. Millington, *Game Physics Engine Development*, 2nd ed., Morgan Kaufmann, 2010: части о collision resolution и contact resolution process; в книге резолвер упомянут как учебный.
    - **Литература по ограничениям.** K. Erleben, *Stable, Robust, and Versatile Multibody Dynamics Animation*, PhD thesis, University of Copenhagen, 2004; E. Catto, «Modeling and Solving Constraints», GDC 2009.

Как выбирать. Если нужен предсказуемый и легко масштабируемый по контактам решатель, стандарт — SI с warm starting и накопленным зажимом: его проще распараллелить и доказуемо сходится монотонно для ряда задач (PGS). Worst-first хорош для обучения и для малых сцен, потому что наглядно показывает идею «чинить самое плохое». Платой станет отсутствие накопленного зажима и итерации, не растущие с числом контактов. Для движка с `maximumContacts = 1024` разумное направление — SI с feature id в манифолде (сейчас идентификаторов нет, см. [C6.2](sat-contacts.md)).

## 8. Упражнения

1. **Эффективная масса и импульс (на бумаге).** Тело массой 1 кг, \(I = 0.1\) кг·м², падает на статический пол со скоростью 5 м/с. Сначала плечо контакта параллельно нормали (центральный удар): найдите \(K_n\), \(j\) для \(e = 0.1\) (значение по умолчанию, `src/engine/physicsModule/physicWorld.h:L31`) и скорость после удара. Затем контакт происходит углом с плечом \(\mathbf r_\perp = 0.2\) м: \(K_n = 1 + 0.2^2/0.1 = 1.4\). Как изменятся \(j\), скорость центра масс и угловая скорость? Почему у гладкой сферы нормальный контакт не раскручивает тело, а у коробки раскручивает?
2. **Бюджет итераций.** Для пирамиды из 4 коробок на статическом полу посчитайте число контактов в двух представлениях: Box (1 точка на пару) и Convex (до 4 точек). Сколько контактов получат хотя бы один импульс за фазу скоростей при `velocityIterations = 12`? При каком \(N\) резолвер Миллингтона перестаёт «видеть» все контакты за один подшаг? Сравните с 2D при `velocityIterations = 8` (каждый проход трогает все точки).
3. **Эксперимент с резолвером напрямую.** В локальном драйвере в `testModule/` (не коммитить, движок не править) создайте массив из 20 `Contact` на цепочке тел с общими телами и вызовите `ContactResolver::resolveContacts` с `setIterations(12)`; после вызова прочитайте публичные `velocityIterationsUsed` и `positionIterationsUsed` (`src/engine/physicsModule/contacts.h:L76-L78`). Подтвердите, что использовано не более 12 итераций и что невязка остаётся ненулевой у части контактов. Повторите с `setIterations(40)`.
4. **Отскок и порог.** Шар падает с высоты 2 м; скорость удара \(\sqrt{2gH}\approx 6.26\) м/с. Найдите высоту первого отскока при \(e = 0.1\) в 3D (\(e\) действует, так как \(|v|>0.25\)) и в 2D (\(|v| > 1\), `bounce = -e\,\text{speed}`). Затем ответьте: при какой скорости удара шар в 3D перестанет отскакивать совсем и почему порог в 2D (1 м/с) выбран выше, чем в 3D (0.25 м/с)? (Подсказка: в 2D нет члена \(v_{acc}\), см. комментарий `src/engine/physics2dModule/world2d.cpp:L240-L242`.)

## См. также

- [3D физика (PhysicWorld)](../../engine/simulation/physics3d.md), раздел 4.4; [2D физика (World2D)](../../engine/simulation/physics2d.md), раздел 4.2
- [Коллизии](../../engine/simulation/collision.md): откуда берётся манифолд
- Соседние уроки: [Интеграторы (C6.1)](integrators.md), [SAT и контакты (C6.2)](sat-contacts.md), [Joints (C6.4)](joints.md), [XPBD](xpbd.md)
