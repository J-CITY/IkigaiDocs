---
title: "C6.4 Joints"
description: "Якобиан ограничения, hinge и cone-twist с разложением swing/twist, решатель шарниров движка (warm start с затуханием, угловой bias, ограничение поворота) и стоимость цикла мира с шарнирами"
verified_at: c5ac025c
---

# C6.4 Joints

В [C6.3](contact-resolution.md) тела не должны были проникать друг в друга. Шарнир — тоже ограничение, но двустороннее и привязанное к паре тел: точка одного тела должна совпадать с точкой другого, а относительное вращение ограничено. Справочные страницы: [3D физика](../../engine/simulation/physics3d.md), раздел 4.5, и [Ragdoll](../../engine/simulation/ragdoll.md) (главный потребитель шарниров).

Предпосылки: [C6.1](integrators.md), [C6.3](contact-resolution.md), C0.3 ([кватернионы](../c0-math/quaternions.md)).

## 1. Задача

Тело в 3D имеет 6 степеней свободы. Шарнир отнимает у пары часть из 6 относительных степеней: шаровой отнимает 3 (относительное положение якорей), hinge сверх этого отнимает ещё 2 из 3 угловых (оставляет вращение вокруг одной оси), cone-twist — оставляет конус качания и диапазон скручивания. Ragdoll — набор костей, соединённых такими шарнирами: без них тела разлетятся, с жёсткими шарнирами и маленьким шагом интегратор станет нестабилен.

В движке шарниры называются `RigidJoint`, их два вида — `Hinge` и `ConeTwist` (`src/engine/physicsModule/rigidJoint.h:L6-L27`). Потребитель — ragdoll: определение компилируется в `RigidJointDef` с полями `SwingLimit`, `TwistMin`, `TwistMax`, `Damping`, `CollideConnected` (`src/engine/ragdollModule/ragdollDefinition.cpp:L80-L102`).

## 2. Базовые понятия

- **Ограничение** \(C(\mathbf q) = 0\): функция обобщённых координат, которую нужно удержать нулевой. Положение якоря: \(\mathbf C = (\mathbf x_B + R_B\mathbf r_B) - (\mathbf x_A + R_A\mathbf r_A)\).
- **Скоростное ограничение** \(\dot C = J\mathbf v = 0\), где \(J = \partial C/\partial\mathbf q\) — якобиан (строка на скалярное ограничение), \(\mathbf v = (\mathbf v_A, \boldsymbol\omega_A, \mathbf v_B, \boldsymbol\omega_B)\).
- **Эффективная масса** \(K = J M^{-1}J^{\mathsf T}\). Импульс ограничения \(\lambda\) действует на тела как \(J^{\mathsf T}\lambda\).
- **Лимит** — неравенство \(C \ge 0\) или \(C \le 0\) (не равенство): действует только на границе, как контакт.
- **Swing и twist**: разложение вращения на поворот вокруг выделенной оси (twist) и поворот, отклоняющий эту ось (swing).
- **Frame**: локальная система координат шарнира в каждом из тел; ось X кадра в движке — ось hinge/twist (`src/engine/physicsModule/rigidJoint.h:L7`).
- **Baumgarte-смещение**: добавка к скоростному ограничению, возвращающая накопленную ошибку \(C\) (§3.5).
- **Warm starting**: начальная итерация с импульса прошлого шага.

## 3. Математика

### 3.1 Якобиан и импульс ограничения

Обозначим \(\mathbf v\) — вектор скоростей двух тел, \(M^{-1} = \operatorname{diag}(m_A^{-1}\mathbb 1, I_A^{-1}, m_B^{-1}\mathbb 1, I_B^{-1})\). Импульс \(\mathbf P = J^{\mathsf T}\lambda\) меняет скорость на \(\Delta\mathbf v = M^{-1}J^{\mathsf T}\lambda\). Требуем \(J(\mathbf v + \Delta\mathbf v) + \mathbf b = 0\), где \(\mathbf b\) — смещение (§3.5). Тогда

\[
\lambda = -K^{-1}\,(J\mathbf v + \mathbf b), \qquad K = J M^{-1} J^{\mathsf T}.
\]

Эта же формула лежит в основе контакта (§3.1 урока C6.3): там строка \(J\) одна, \(K\) скаляр. Для шарнира строк несколько.

### 3.2 Точечное ограничение (ball joint)

Скорость якоря тела \(i\): \(\mathbf v_i + \boldsymbol\omega_i\times\mathbf r_i = \mathbf v_i - [\mathbf r_i]_\times\boldsymbol\omega_i\), где \([\mathbf r]_\times\) — кососимметрическая матрица: \([\mathbf r]_\times\mathbf u = \mathbf r\times\mathbf u\). Тогда \(\dot{\mathbf C} = \mathbf v_B - [\mathbf r_B]_\times\boldsymbol\omega_B - \mathbf v_A + [\mathbf r_A]_\times\boldsymbol\omega_A\), и якобиан \(3\times12\):

\[
J = \big(-\mathbb 1,\ [\mathbf r_A]_\times,\ \mathbb 1,\ -[\mathbf r_B]_\times\big).
\]

Эффективная масса \(3\times3\):

\[
K = (m_A^{-1} + m_B^{-1})\,\mathbb 1 - [\mathbf r_A]_\times I_A^{-1}[\mathbf r_A]_\times - [\mathbf r_B]_\times I_B^{-1}[\mathbf r_B]_\times .
\]

Диагональный элемент \(K_{kk} = \mathbf e_k^{\mathsf T}K\mathbf e_k\) равен \(m_A^{-1} + m_B^{-1} + (\mathbf r_A\times\mathbf e_k)\cdot I_A^{-1}(\mathbf r_A\times\mathbf e_k) + (\mathbf r_B\times\mathbf e_k)\cdot I_B^{-1}(\mathbf r_B\times\mathbf e_k)\): та же скалярная эффективная масса, что в контакте, вдоль оси \(\mathbf e_k\). Вне диагонали \(K\) связывает оси (удар вдоль \(x\) меняет скорость якоря вдоль \(y\), если плечо не коллинеарно).

!!! info "Вывод"
    Есть два способа решить три строки ограничения. **Блочный**: обратить \(K\) целиком, \(\boldsymbol\lambda = -K^{-1}(J\mathbf v + \mathbf b)\); за одну итерацию точка якоря встаёт точно (в линейном приближении). **Построчный** (Gauss-Seidel по осям): обрабатывать строки по очереди с \(K_{kk}\); сходимость зависит от недиагональных членов и растёт с числом итераций. Движок использует построчный (§5.3); 2D-ядро для revolute — блочный \(2\times2\) (`src/engine/physics2dModule/world2d.cpp:L311-L323`). Построчный дешевле на итерацию и проще, но на «растянутых» плечах требует больше итераций.

### 3.3 Угловые ограничения hinge

Шарнир hinge разрешает относительное вращение только вокруг оси \(\mathbf a_x\) кадра \(A\) (мировое направление оси X). Запретить вращение вокруг двух других осей \(\mathbf a_y, \mathbf a_z\) значит наложить \(\mathbf a_k\cdot(\boldsymbol\omega_B - \boldsymbol\omega_A) = 0\) для \(k = y, z\). Строка якобиана: \(J_k = (0,\ -\mathbf a_k^{\mathsf T},\ 0,\ +\mathbf a_k^{\mathsf T})\), а эффективная масса

\[
K_k = \mathbf a_k^{\mathsf T}\,(I_A^{-1} + I_B^{-1})\,\mathbf a_k .
\]

Для cone-twist угловые ограничения — не равенства, а лимиты (§3.4).

### 3.4 Swing/twist и лимиты

Относительная ориентация кадров: \(q = \bar q_{fA}\,q_{fB}\), где \(q_{fA}, q_{fB}\) — мировые ориентации кадров шарнира. Раскладываем \(q = s\,t\), где \(t\) — вращение вокруг оси X, а \(s\) — вращение, ось которого лежит в плоскости \(YZ\). Для \(q = (x, y, z, w)\):

\[
t = \frac{(x, 0, 0, w)}{\sqrt{x^2 + w^2}}, \qquad s = q\,\bar t .
\]

Проверка: x-компонента векторной части \(s\) равна \(-w x_t + w_t x = 0\) (где \(x_t = x/\sqrt{x^2+w^2}\), \(w_t = w/\sqrt{x^2+w^2}\)) — ось \(s\) лежит в \(YZ\). Углы:

\[
\theta_{tw} = 2\operatorname{atan2}(t_x, t_w), \qquad
\theta_{sw} = 2\operatorname{atan2}\Big(\sqrt{s_y^2 + s_z^2},\ s_w\Big).
\]

Лимиты: \(\theta_{tw}\in[\theta_{min}, \theta_{max}]\) и \(\theta_{sw}\le\theta_{lim}\) (круговой конус). Ошибка лимита — «избыток»: на сколько угол вышел за границу. Для swing избыток направляется вдоль оси качания:

\[
\mathbf e = \Big(\theta_{tw} - \operatorname{clamp}(\theta_{tw}, \theta_{min}, \theta_{max}),\ \ \frac{s_y}{\sqrt{s_y^2 + s_z^2}}\,\max(0, \theta_{sw} - \theta_{lim}),\ \ \frac{s_z}{\sqrt{s_y^2 + s_z^2}}\,\max(0, \theta_{sw} - \theta_{lim})\Big).
\]

Компоненты \(\mathbf e\) — ошибки вдоль осей X, Y, Z кадра \(A\), в радианах. Сингулярность: при \(x^2 + w^2 \to 0\) (относительный поворот на 180° вокруг оси в \(YZ\)) twist не определён. Её исключает требование \(\theta_{lim} < \pi\).

!!! abstract "Теория"
    Разложение swing-twist как «проекция кватерниона на ось»: P. Dobrowolski, «Swing-twist decomposition in Clifford algebra», arXiv:1506.05481, 2015; для физики ragdoll и конусных лимитов: Erleben, K. et al., *Physics-Based Animation*, Charles River Media, 2005 (глава о шарнирах), и E. Catto, «Modeling and Solving Constraints», GDC 2009. Cone-twist как отдельный тип ограничения существует в Bullet (`btConeTwistConstraint`).

### 3.5 Baumgarte для шарниров

Для ограничения с ошибкой \(C\) на шаге \(h\) скоростное смещение \(b = \beta C/h\) требует, чтобы за шаг ошибка уменьшалась в \(1-\beta\) раз: из \(C_{n+1} \approx C_n + h\dot C\) и \(\dot C = -b\) получаем \(C_{n+1} = (1-\beta)C_n\). Недостаток тот же, что у контактов: коррекция идёт через реальную скорость и накачивает энергию. Поэтому смещение ограничивают, а основную часть позиционной ошибки убирают отдельным **позиционным** проходом, который двигает тела напрямую и не меняет скорости (нелинейная проекция, см. [C6.3](contact-resolution.md)).

Для линейного ограничения позиционная проекция одной оси: \(\Delta\mathbf x\)-импульс \(\mathbf p = \alpha\,C_k/K_{kk}\cdot\mathbf e_k\) сдвигает якорь на \(K_{kk}\cdot p = \alpha C_k\), то есть ошибка умножается на \((1-\alpha)\) за итерацию. Это объясняет выбор коэффициентов в §5.4.

### 3.6 Warm starting с затуханием

Накопленный импульс шарнира \(\Lambda\) с прошлого подшага применяется заранее. Идеальный warm start использует \(\Lambda\) целиком (если геометрия не изменилась). В играх перед применением его домножают на \(\gamma < 1\), чтобы ошибка линеаризации и смена шага не вносили энергию. Если шаг изменился (\(\rho = h/h_{prev}\) вне \([\tfrac12, 2]\)) или контакт «телепортирован», импульс обнуляют. Накопление идёт так: \(\Lambda_{k} = \gamma\rho\Lambda_{k-1} + \sum\Delta\lambda_i\), то есть новый накопленный равен реально применённому, и разность между итерациями не дрейфует.

## 4. Алгоритм по шагам

```text
для каждого подшага h:
    integrate всех тел (C6.1)
    если шарниров нет:  solveRigid(h)                                 // контакты один раз
    иначе:
        для каждого шарнира: warmStart(joint, h)                      // Λ *= 0.75·ρ; применить
        repeat max(velocityIterations, positionIterations):           // 12 по умолчанию
            для каждого шарнира:
                если i < velocityIterations: solveJointVelocity(h)    // 3 линейные + 3 угловые строки
                если i < positionIterations: solveJointPosition()     // позиции напрямую
            solveRigid(h, jointIteration = true)                      // контакты заново, 1 импульс по скорости, 1 по позиции
    stepParticles(h)
```

```mermaid
flowchart TD
    A["substep h"] --> B["integrate"]
    B --> C{"есть joints?"}
    C -- нет --> D["solveRigid(h)"]
    C -- да --> E["warmStartJoint для всех"]
    E --> F{"iteration < max(V, P)"}
    F -- да --> G["solveJointVelocity<br/>(линейные оси, угловые оси)"]
    G --> H["solveJointPosition<br/>(0.7 / 0.5, clamp 0.1)"]
    H --> I["solveRigid(h, true)<br/>broadphase + narrowphase + 1/1 resolver"]
    I --> F
    F -- нет --> J["stepParticles, mTime += h"]
    D --> J
```

## 5. Как это сделано в IkigaiEngine

### 5.1 Определение и валидация

Шарнир описан `RigidJointDef`: два тела, якоря и кадры (кватернионы), вид, лимиты и демпфирование. Значения по умолчанию: `kind = ConeTwist`, `swingLimit = 0.7854` (45°), `twistMin/Max = ∓0.7854`, `damping = 0.05`, `collideConnected = false` (`src/engine/physicsModule/rigidJoint.h:L8-L22`). `validate` отвергает совпадающие или нулевые тела, неединичные кадры (допуск 0.001), `swingLimit >= PI`, `twistMin > twistMax`, `damping` вне \([0,1]\) (`src/engine/physicsModule/rigidJoint.cpp:L13-L20`). `createJoint` требует существующие тела и хотя бы одно динамическое, добавляет исключение коллизий пары при `collideConnected = false` и будит тела (`src/engine/physicsModule/physicWorld.cpp:L319-L335`). В `solveRigid` пара с исключением пропускается (`:L509`).

Состояние шарнира в мире: `RigidJoint` добавляет `anchorImpulse` (накопленный линейный импульс) и `previousStep` (`src/engine/physicsModule/rigidJoint.h:L23-L27`).

### 5.2 Угловая ошибка

`jointAngularError` реализует §3.4: относительный кватернион приводится к полусфере \(w \ge 0\), twist берётся как проекция на ось X с защитой от нуля, swing вычисляется как \(q\bar t\):

```cpp
// src/engine/physicsModule/rigidJoint.cpp:L23-L36
	auto relative = Q::Normalize(Q::Conjugate(a.getOrientation() * joint.frameA) * (b.getOrientation() * joint.frameB));
	if (relative.w < 0) {
		relative = relative * -1.f;
	}
	const float twistNorm = std::hypot(relative.x, relative.w);
	const Q twist = twistNorm > 1e-7f ? Q { relative.x / twistNorm, 0, 0, relative.w / twistNorm } : Q {};
	const auto swing = Q::Normalize(relative * Q::Conjugate(twist));
	const float angle = std::remainder(2 * std::atan2(twist.x, twist.w), 2 * MATH::PI);
	const float swingSin = std::hypot(swing.y, swing.z);
	const float swingAngle = 2 * std::atan2(swingSin, std::max(0.f, swing.w));
	const float limit = joint.kind == RigidJointKind::Hinge ? 0 : joint.swingLimit;
	const float excess = std::max(0.f, swingAngle - limit);
	return { angle - std::clamp(angle, joint.twistMin, joint.twistMax), swingSin > 1e-7f ? swing.y * excess / swingSin : 0,
		swingSin > 1e-7f ? swing.z * excess / swingSin : 0 };
```

Для Hinge предел качания равен нулю: любое отклонение оси — ошибка (`:L33`). Компоненты ошибки отсчитываются в кадре \(A\) (комментарий `src/engine/physicsModule/rigidJoint.h:L28`).

### 5.3 Скоростное решение

`solveJointVelocity` (`src/engine/physicsModule/rigidJointSolver.cpp:L58-L95`) состоит из двух блоков.

**Линейные строки.** Три мировые оси по очереди: скалярная эффективная масса (`effectiveMass`, `:L36-L38`, совпадает с диагональю \(K\) из §3.2), импульс гасит относительную скорость якоря без смещения:

```cpp
// src/engine/physicsModule/rigidJointSolver.cpp:L64-L72
		const float mass = effectiveMass(a, b, ra, rb, axis);
		if (mass <= 1e-9f) {
			continue;
		}
		const auto relative = b.getVelocity() + b.getRotation().cross(rb) - a.getVelocity() - a.getRotation().cross(ra);
		const V value = axis * (relative.dot(axis) / mass);
		joint.anchorImpulse += value;
		impulse(a, value, ra, false);
		impulse(b, -value, rb, false);
```

Построчный Gauss-Seidel по осям \(x, y, z\); блок \(3\times3\) не обращается. Накопленный импульс складывается в `anchorImpulse` без зажима: двусторонняя связь зажима не требует.

**Угловые строки.** Для каждой оси кадра \(A\) считается `mass = a·(I_A^{-1} + I_B^{-1})a` и относительная угловая скорость вдоль оси. Если ось «заперта» (hinge для \(Y, Z\); либо `twistMin == twistMax` для X) или предел нарушен и скорость его углубляет (`error * relative > 0`), гасится вся относительная скорость, иначе только доля `damping`. К этому добавляется смещение \(\operatorname{clamp}(0.1\,e/h, -2, 2)\):

```cpp
// src/engine/physicsModule/rigidJointSolver.cpp:L85-L93
			const bool locked = (index > 0 && joint.kind == RigidJointKind::Hinge) || (index == 0 && joint.twistMin == joint.twistMax);
			float correction = relative * joint.damping;
			if (locked || error[index] * relative > 0) {
				correction = relative;
			}
			// Bias is bounded independently of the timestep to avoid explosive recovery.
			correction += std::clamp(.1f * error[index] / dt, -2.f, 2.f);
			angularImpulse(a, axis * (correction / mass), false);
			angularImpulse(b, axis * (-correction / mass), false);
```

Это Baumgarte из §3.5 с \(\beta = 0.1\) и потолком 2 рад/с: потолок 2 рад/с достигается при \(0.1e/h = 2\), то есть \(e = 20h = 0.2\) рад при \(h = 10\) мс. Знак проверяется так: после импульса относительная скорость становится \(\text{relative} - \text{correction}\), то есть \(-\text{bias}\), ошибка уменьшается. Лимит не односторонний по накопленному импульсу (как контакт), а переключается проверкой знака скорости и ошибки: нет накопленного зажима, и импульс «раз применённый» не отзывается.

### 5.4 Позиционное решение и ограничение поворота

`solveJointPosition` (`src/engine/physicsModule/rigidJointSolver.cpp:L96-L124`) двигает тела напрямую. Линейная ошибка по каждой оси: импульс `clamp(0.7 * error, -0.1, 0.1) / mass`, то есть ошибка умножается на \(1-0.7 = 0.3\) за итерацию, но за итерацию исправляется не более 0.1 м; угловая: `clamp(0.5 * error, -0.1, 0.1)` рад. Поворот тел при позиционном проходе ограничен:

```cpp
// src/engine/physicsModule/rigidJointSolver.cpp:L12-L20
	void turn(RigidBody& body, V delta) {
		const float angle = delta.magnitude();
		if (angle > 1e-8f) {
			const float limited = std::min(angle, .2f);
			const auto axis = delta * (1.f / angle);
			const float sine = std::sin(limited * .5f);
			body.setOrientation(Q::Normalize(Q { axis.x * sine, axis.y * sine, axis.z * sine, std::cos(limited * .5f) } * body.getOrientation()));
		}
	}
```

Это точный поворот на малый угол (кватернион из \(\sin\) и \(\cos\)), а не первый порядок \(q + \tfrac12 h\hat\omega q\) из [C6.1](integrators.md): ошибки \(\theta^3/12\) здесь нет, но поворот не больше 0.2 рад за вызов. Для контактов используется другой путь с первым порядком (`src/engine/physicsModule/contacts.cpp:L419-L422`).

### 5.5 Warm start и цикл мира

```cpp
// src/engine/physicsModule/rigidJointSolver.cpp:L50-L57
void warmStartJoint(RigidJoint& joint, RigidBody& a, RigidBody& b, float dt) {
	// A changed timestep or teleport must never replay a stale large impulse.
	const float ratio = joint.previousStep > 0 ? dt / joint.previousStep : 0;
	joint.anchorImpulse *= ratio >= .5f && ratio <= 2 ? .75f * ratio : 0;
	joint.previousStep = dt;
	impulse(a, joint.anchorImpulse, a.getDirectionInWorldSpace(joint.anchorA), false);
	impulse(b, -joint.anchorImpulse, b.getDirectionInWorldSpace(joint.anchorB), false);
}
```

При постоянном шаге \(\rho = 1\) и импульс масштабируется на \(0.75\). Первый вызов (`previousStep = 0`) обнуляет импульс. Накопление в `anchorImpulse` (прибавка в `solveJointVelocity`) даёт \(\Lambda_k = 0.75\Lambda_{k-1} + \sum\Delta\lambda\), как в §3.6. Warm start у шарниров есть, у контактов нет: контакты пересобираются каждый подшаг без идентификаторов (см. [C6.2](sat-contacts.md)). Угловые строки в `anchorImpulse` не копятся, поэтому warm start относится только к линейной части.

Цикл мира: `advance` для мира с шарнирами (`src/engine/physicsModule/physicWorld.cpp:L641-L660`) — это блок \(\{\text{joint-velocity}, \text{joint-position}, \text{solveRigid}(h,\text{true})\}\) на каждой из `max(velocityIterations, positionIterations)` итераций. Внутри `solveRigid` с `jointIteration = true` резолвер получает `setIterations(1, 1)` (`:L555`): за итерацию применяется один контактный импульс по скорости и один по проникновению, но контакты строятся заново после только что сдвинутых позиций.

!!! info "Вывод"
    Контакты и шарниры разрешаются совместно по схеме «все ограничения на каждой итерации» (Gauss-Seidel по смешанному набору), и это правильная идея: информация от контакта доходит до шарнира за одну итерацию. Цена: полный broadphase и narrowphase 12 раз за подшаг (§6), и резолвер Миллингтона на каждой итерации видит новый список контактов: накопленные нормальные импульсы между итерациями не сохраняются.

!!! info "Вывод"
    Warm start есть только у линейных строк якоря: угловые строки и лимиты накопленного импульса не хранят (`anchorImpulse` — единственное сохраняемое поле, `src/engine/physicsModule/rigidJoint.h:L25`). Лимиты поэтому каждый подшаг «открываются» заново и срабатывают только через проверку знака скорости и ошибки.

### 5.6 2D: шарниры для сравнения

2D-ядро реализует два шарнира, `Distance` и `Revolute`, с тем же приёмом (скоростное решение со смещением \(0.1/h\) и позиционный проход), но Revolute решает блок \(2\times2\) (`src/engine/physics2dModule/world2d.cpp:L288-L335`); warm starting для шарниров там нет (импульс не хранится). Подробнее: [2D физика](../../engine/simulation/physics2d.md), раздел 4.3.

### 5.7 Тест

Единственный автотест шарнира в `testModule/`: маятник на hinge с якорем, смещённым на 0.3 м от нужной точки, `damping = 0`, начальная угловая скорость и боковая гравитация. Через 45 тиков проверяется, что якоря совпали (допуск 0.02 м), ось не ушла и вращение вокруг оси осталось (`testModule/unit/physics/main.cpp:L94-L136`).

## 6. Стоимость

- **Строки на шарнир.** За итерацию: 3 линейные скоростные + 3 угловые скоростные + 3 линейные позиционные + 3 угловые позиционные = 12 строк, каждая со скалярной эффективной массой (несколько матрично-векторных умножений на тензор инерции \(3\times3\)). Плюс `jointAngularError` дважды за итерацию (кватернионные операции, `atan2`, `hypot`).
- **Итераций.** 12 за подшаг, 24 за тик при настройках по умолчанию, то есть \(24\cdot 12 = 288\) строк на шарнир в тик. Для ragdoll из 15 шарниров это порядка 4300 строк (оценка по коду, не замер).
- **Мировой цикл доминирует.** `solveRigid` внутри joint-итерации выполняет `refreshBroadPhase` (сброс и вставка AABB всех тел), `pairs`, фильтры, narrowphase всех пар и `calculateDerivedData` всех тел (`src/engine/physicsModule/physicWorld.cpp:L497-L580`). Мир без шарниров делает это 2 раза за тик, с шарнирами 24: рост в 12 раз. Даже для сцены с одним ragdoll на 16 тел это \(24\times\) (построение сетки + пары + SAT для каждой пары, у которой пересекаются AABB).
- **Асимптотика** \(O(S\cdot I\cdot(J + P_{narrow}))\): \(S\) подшагов, \(I = \max(V,P)\) итераций, \(J\) шарниров, \(P_{narrow}\) — стоимость сбора контактов. Резолвер контактов внутри итерации стоит \(O(N)\) (одна пара «выбрать и применить»), а не \(O(IN)\).
- **Память:** шарниры лежат в `std::map<Id, RigidJoint>` (итерация по дереву), контакты в одном векторе `mContacts`.
- **Что движок измеряет:** профилирующих счётчиков в решателе шарниров нет; корректность покрыта тестом из §5.7.

## 7. Альтернативы и современная практика

!!! abstract "Теория"
    - **Sequential impulses с накопленным зажимом и блочным решением.** Box2D решает точечное ограничение revolute блоком \(2\times2\), а лимиты — как односторонние ограничения с зажимом накопленного импульса; E. Catto, «Modeling and Solving Constraints», GDC 2009 и «Understanding Constraints», GDC 2014.
    - **Reduced coordinates (Featherstone).** R. Featherstone, *Rigid Body Dynamics Algorithms*, Springer, 2008: для ragdoll и роботов хранятся только степени свободы шарниров (обобщённые координаты), поэтому разрыва шарнира быть не может, а сложность линейна по числу тел (ABA, \(O(n)\)). Применён в PhysX (articulations) и MuJoCo.
    - **XPBD-шарниры.** M. Müller et al., «Detailed Rigid Body Simulation with Extended Position Based Dynamics», SCA 2020: шарниры как позиционные ограничения с податливостью; хорошо сочетаются с подшагами «Small Steps» (Macklin et al., SCA 2019), см. [XPBD](xpbd.md).
    - **Лимиты и драйверы.** Cone-twist и swing-twist лимиты: Bullet (`btConeTwistConstraint`), PhysX (`PxD6Joint`, `PxSphericalJoint`); активные моторы и пружины лимитов вместо жёстких.
    - **Книги.** K. Erleben, *Stable, Robust, and Versatile Multibody Dynamics Animation*, PhD thesis, Univ. of Copenhagen, 2004.

Как выбирать. Для ragdoll из 10-20 костей пары «ограничения максимальных координат + Gauss-Seidel» достаточно, при условии подшагов и ограничения скорости; для роботов и длинных цепей (30+ звеньев, высокая жёсткость) лучше редуцированные координаты. Разумные улучшения текущей схемы без смены архитектуры: (1) строить контакты один раз на подшаг и итерировать только по шарнирам и найденным контактам; (2) сохранять накопленные импульсы шарнира по осям и зажимать лимиты накопленным импульсом; (3) добавить блочное \(3\times3\) решение якоря. Это предложения для обсуждения, а не дефект: решение в движке рабочее и покрыто тестом.

## 8. Упражнения

1. **Позиционная коррекция (на бумаге).** В тесте §5.7 якорь смещён на 0.3 м. Для одной оси последовательность ошибок при `positionIterations = 12`: на каждой итерации \(e\leftarrow e - \operatorname{clamp}(0.7e, \pm0.1)\). Выпишите первые 6 значений (0.3, 0.2, 0.1, 0.03, 0.009, ...) и найдите, с какой итерации включается геометрическая сходимость \(\times0.3\), и за сколько итераций ошибка падает ниже 1 мм (подсказка: за 7-8, то есть в пределах одного подшага). Почему тогда тест допускает расхождение 0.02 м через 45 тиков? (Подумайте о гравитации, угловой скорости и совместной работе строк.)
2. **Swing/twist вручную.** Положите \(s\) = поворот на 60° вокруг Y, \(t\) = поворот на 30° вокруг X, \(q = s\,t\). Найдите \(\theta_{sw}\), \(\theta_{tw}\) и вектор ошибки \(\mathbf e\) для cone-twist с лимитами по умолчанию (\(\theta_{lim} = 45°\), twist \(\pm45°\)). Подсчитайте, будет ли угловой bias \(0.1e/h\) на оси Y клампиться потолком 2 рад/с при \(h = 10\) мс, и сколько позиционных итераций потребуется, чтобы убрать 0.26 рад избытка при потолке 0.1 рад за итерацию.
3. **Стоимость цикла.** Для ragdoll из 16 тел и 15 шарниров при настройках по умолчанию (`substeps = 2`, `velocityIterations = positionIterations = 12`) посчитайте: число вызовов `solveRigid` и `refreshBroadPhase` за тик (24), число строк шарниров за тик (4320), число пар AABB-кандидатов в худшем случае (\(16\cdot 15/2 = 120\)). Оцените, как изменится стоимость при замене на «контакты один раз на подшаг, затем 12 итераций только по шарнирам».
4. **Эксперимент.** На основе `testModule/unit/physics/main.cpp:L94-L136` в локальном драйвере (не коммитить, движок не править) измерьте остаточное расхождение якорей через 45 тиков при `velocityIterations = positionIterations` из \(\{1, 2, 4, 12\}\) и при `substeps` из \(\{1, 2, 4\}\). Постройте таблицу и сопоставьте с теорией из упражнения 1 и с замечанием Macklin et al. о подшагах (C6.1, §3.7).

## См. также

- [3D физика (PhysicWorld)](../../engine/simulation/physics3d.md), раздел 4.5; [Ragdoll](../../engine/simulation/ragdoll.md); [2D физика](../../engine/simulation/physics2d.md), раздел 4.3
- Соседние уроки: [Интеграторы (C6.1)](integrators.md), [SAT и контакты (C6.2)](sat-contacts.md), [Разрешение контактов (C6.3)](contact-resolution.md), [XPBD](xpbd.md)
- [Кватернионы (C0.3)](../c0-math/quaternions.md)
