---
title: Частицы (VFX)
description: Runtime<D> CPU-симулятор частиц, типизированная загрузка JSON-определения эффекта, фиксированный шаг 1/60, детерминированный RNG, очередь событий и ParticleRenderer
verified_at: ebeca4c9
---

# Частицы (VFX)

## 1. Назначение и границы

Система визуальных частиц загружает общее определение эффекта через `ParticleLoader`. Компоненты `ParticleSystem2DComponent` и `ParticleSystem3DComponent` используют CPU-симулятор `Runtime<D>`. Для баллистических 3D-залпов есть `GpuParticleSystem3DComponent` с вычислением частиц на GPU.

!!! warning "Не путать"
    Файлы `src/engine/physicsModule/particles.cpp` и `src/engine/physics2dModule/particles.cpp` относятся к физическим частицам (XPBD/PBF: мягкие тела и жидкости), см. [E6.1](physics3d.md) и [E6.3](physics2d.md). Здесь они не рассматриваются. Общее у них только слово «particle».

## 2. Место в архитектуре

```mermaid
flowchart LR
    json[".particle.json"] --> parse["RESOURCES::ReadParticleDefinition -> Definition"]
    parse --> asset["ParticleAsset (ParticleLoader)"]
    asset --> comp["ParticleSystem{2D,3D}Component"]
    sys["ParticleSimulationSystem"] --> comp
    comp --> rt["Runtime<D>::update(dt, worldMatrix)"]
    rt --> st["EmitterState<D> (частицы)"]
    st --> pr["ParticleRenderer::gather"]
    pr --> draw["draw: sort, batch, instanced draw"]
    asset --> gpu["GpuParticleSystem3DComponent"]
    sys --> gpu
    gpu --> burst["GpuParticleBurst: возраст и трансформ залпа"]
    burst --> compute["Compute: позиции и скорости живых частиц"]
    compute --> indirect["drawIndexedIndirect"]
    gpu -->|CPU fallback| rt
```

`Runtime` намеренно независим от ECS, VFS и GPU: `particles.h` содержит только данные определения и симулятор (`src/engine/particleModule/particles.h:L1-L235`), а разбор JSON перенесён в слой ресурсов (`ReadParticleDefinition`, `src/engine/resourceModule/particleDefinition.h:L11-L13`). Функции `PARTICLES::parse` и файла `particleJson.cpp` (567 строк) больше нет. Тик запускает не рендер-проход и не `Scene::update`, а `ParticleSimulationSystem::update`, зарегистрированная в фазе `AfterObjectUpdate` (`src/engine/coreModule/ecs/sceneSimulationHost.cpp:L140-L141`); см. 4.8.

## 3. Основные типы

| Тип | Файл:строки | Роль |
|---|---|---|
| `Definition` и `EmitterDefinition` | `src/engine/particleModule/particles.h:L116-L134` | Размерность, лимиты, параметры и эмиттеры |
| `Module`, `Source` | `src/engine/particleModule/particles.h:L13-L60` | Операции рождения и обновления, источники значений |
| `EventRoute`, `EventLimits`, `ParticleEvent` | `src/engine/particleModule/particles.h:L65-L90` | Рождение, смерть и столкновение |
| `Particle<D>`, `EmitterState<D>` | `src/engine/particleModule/particles.h:L138-L164` | Состояние частиц и счётчики |
| `Runtime<D>` | `src/engine/particleModule/particles.h:L165-L232` | Симуляция на CPU для 2D и 3D |
| `ReadParticleDefinition` | `src/engine/resourceModule/particleDefinition.cpp:L927-L1267` | Чтение и проверка JSON |
| `ParticleLoader` | `src/engine/resourceModule/particleManager.cpp:L75-L140` | Загрузка определения и ресурсов рендера |
| `ParticleSimulationSystem` | `src/engine/coreModule/ecs/systems/particleSimulationSystem.cpp:L119-L325` | Тик компонентов и подготовка окружения |
| `GpuParticleSystem3DComponent` | `src/engine/coreModule/ecs/components/gpuParticleSystem3DComponent.cpp:L11-L43` | Выбор GPU или CPU для экземпляра |
| `GpuParticleBurst` | `src/engine/renderModule/particles/gpuParticleBurst.cpp:L113-L174` | Баллистический залп |
| `ParticleRenderer` | `src/engine/renderModule/particles/particleRenderer.h:L31-L56` | Подготовка, сортировка и отрисовка |

## 4. Потоки данных и последовательности вызовов

### 4.1 Определение эффекта (JSON)

`ParticleLoader::createResource` читает файл через VFS и вызывает `ReadParticleDefinition`. Асинхронный путь использует `readAllTask`, затем ждёт текстуру или атлас, материал и при необходимости меш. При отсутствии изображения используется белая текстура. `src/engine/resourceModule/particleManager.cpp:L75-L140`.

Чтение типизированное: на каждый объект есть serdepp-дескриптор (`EffectDescriptor`, `EmitterDescriptor`, `TimingDescriptor`, `BurstDescriptor`, `SourceDescriptor`, `RendererDescriptor`, `EventDescriptor` и др., `src/engine/resourceModule/particleDefinition.cpp:L90-L318`) с обёрткой поля `ParticleField`: обязательное поле, значение по умолчанию, проверка «число» и «конечное число», путь поля в сообщении (`:L42-L88`). Строгость сохранена: любое неизвестное поле - ошибка вида `<путь>: unknown field` (проверка `fields`, `:L24-L40`), отсутствующее обязательное - `required field missing` (`:L18-L23`). Сложные части (кривые, источники, модули, граф маршрутов) по-прежнему проверяются вручную по дескрипторам (`:L651-L923`).

Верхний уровень задаёт `Version` (1), `Dimension` (`2D` или `3D`), `EventLimits`, `Parameters` и `Emitters`. Допускаются 1–128 эмиттеров с общей ёмкостью до 1 000 000. `Timing` задаёт время и циклы, `Emission` — поток или залпы. Массивы `Spawn` и `Update` содержат до 64 модулей каждый. Для 3D доступны `billboard3D` и `mesh3D` в мировом пространстве. `src/engine/resourceModule/particleDefinition.cpp:L927-L993`, `src/engine/resourceModule/particleDefinition.cpp:L1007-L1074`, `src/engine/resourceModule/particleDefinition.cpp:L1129-L1165`.

Источник значения (`Source`, `src/engine/particleModule/particles.h:L16-L26`): `Mode` = `constant` / `uniform` (`Min`, `Max`) / `curve` / `curveRange` / `parameter`; `Domain` = `particleNormalizedAge` / `particleAge` / `emitterNormalizedAge` / `emitterAge`; `RandomChannels` = `linked`/`independent` разделяет случайное число по каналам (`src/engine/resourceModule/particleDefinition.cpp:L703-L781`). Кривые - `Keys` (1..4096) с `Interpolation` = `step` / `linear` / `bezier` / `easing` (последнему нужен индекс `Easing`; опционально `OutControl`/`InControl`) (`:L651-L702`); у нормированных доменов ключи обязаны лежать в [0,1] (`:L767-L779`). Схема файла лежит рядом с ассетами: `assets/engine/particles/particle.schema.json`.

Фрагмент реального эффекта (`assets/engine/particles/fountain3d.particle.json:L1-L18`):

```json
{
  "Version": 1,
  "Dimension": "3D",
  "Emitters": [
    {
      "Id": "fountain",
      "SimulationSpace": "world",
      "Capacity": 256,
      "Timing": { "Duration": 2, "Loops": 0 },
      "Emission": { "Rate": { "Mode": "constant", "Value": 100 } }
    }
  ]
}
```

Среди примеров есть восемь эффектов в `assets/engine/particles/` (`firework2d`, `fountain3d`, `fragmentBurst3d`, `path2d`, `shards3d`, `smoke2d`, `snow2d`, `sparks3d`); `assets/engine` пакуется для всех платформ. Фрагмент выше записан в одну строку на объект, в файле поля разбиты по строкам.

### 4.2 Фиксированный шаг и счётчик потерь

`Runtime::update(dt, transform, environment)` проверяет конечность и знак времени, очищает события предыдущего вызова и пропускает `Paused` и `Complete`. При первом вызове выполняется `step(0)`. Если задан прогрев, симуляция начинается с отрицательного времени и проходит нужное число шагов до старта. `src/engine/particleModule/particles.cpp:L324-L364`.

Период `Step` равен 1/60 с. При превышении бюджета восьми шагов целый избыток учитывается в `droppedSteps`, дробный остаток сохраняется. Перемещение эмиттера делится между шагами кадра. `src/engine/particleModule/particles.cpp:L365-L385`, `src/engine/particleModule/particles.h:L199-L202`.

### 4.3 Детерминированный RNG

Отдельных объектов-генераторов нет: случайное число - чистая функция ключа.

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

Это финализатор SplitMix64; берутся старшие 24 бита (`>> 40`), делится на \( 2^{24} \), результат лежит в \( [0, 1) \). Ключ частицы: `seed ^ hash(emitterId) ^ serial * 0x9e37... ^ (родитель ? mixedKey(lineage) : 0)` (`:L424`). `hash` - FNV-1a 64 бита (`:L7-L14`). Значение для источника: `random01(key ^ channel ^ (independent ? (c+1)*const : 0))` (`:L310`), где `key = p.randomKey ^ module.id`.

При одинаковых входах выборка конкретного ключа сохраняется независимо от порядка обработки. Для воспроизведения всего эффекта нужны также одинаковые трансформации, окружение и шаги. `src/engine/particleModule/particles.cpp:L324-L385`.

!!! abstract "Теория"
    SplitMix64: Guy L. Steele Jr., Doug Lea, Christine H. Flood, "Fast Splittable Pseudorandom Number Generators", OOPSLA 2014; хэш-подход «counter-based RNG» - Salmon et al., "Parallel Random Numbers: As Easy as 1, 2, 3", SC 2011.

### 4.4 Порядок событий внутри шага

`Runtime::step` строит очередь `Work`. Сначала выбирается меньший `offset`. При совпадении времени порядок `Contact < Death < Root < Child`, затем `key` и `slot`. Смерть освобождает слот до нового рождения. `src/engine/particleModule/particles.cpp:L680-L723`, `src/engine/particleModule/particles.cpp:L910-L947`.

Для корневых рождений действует предел 65536 за шаг на эмиттер. Непрерывная эмиссия переносит дробный остаток в `fraction`. Счётчик `serial` увеличивается перед проверкой ёмкости, в том числе при отклонённом рождении. `src/engine/particleModule/particles.cpp:L391-L395`, `src/engine/particleModule/particles.cpp:L753-L759`, `src/engine/particleModule/particles.cpp:L806-L821`.

### 4.5 Маршруты событий

`dispatch` сохраняет снимки `Birth`, `Death` и `Collision`. Для столкновения сохраняется нормаль, возможен отпечаток на поверхности. Вероятность маршрута определяется хэшем ключа частицы, идентификатора маршрута и типа события. `src/engine/particleModule/particles.cpp:L825-L885`.

По умолчанию действуют лимиты 4096 событий, 16384 дочерних частиц и глубина 8. Дочерние рождения получают тот же `offset` и контекст с параметрами наследования. При превышении лимита дочерних рождений счётчик `serial` продвигается на число пропусков. `src/engine/particleModule/particles.h:L65-L90`, `src/engine/particleModule/particles.cpp:L886-L907`.

### 4.6 Update-модули

При `Acceleration` перед `IntegrateMotion` скорость меняется первой, затем положение обновляется этой скоростью. Это полунеявный метод Эйлера. `IntegrateMotion` также учитывает дополнительные силы. `src/engine/particleModule/particles.cpp:L544-L576`.

`AngularVelocity3D` использует градусы в секунду. Коэффициент \(\pi/360\) переводит угол в радианы и делит его пополам для кватерниона. Кинематический режим вычисляет скорость по смещению. `src/engine/particleModule/particles.cpp:L600-L609`, `src/engine/particleModule/particles.cpp:L627-L632`.

При включённых столкновениях CPU проверяет плоскость или поле высот. Для поля высот система выбирает верхнюю доступную поверхность под точкой. При входящей скорости возможны отскок и завершение жизни. `src/engine/particleModule/particles.cpp:L633-L671`, `src/engine/coreModule/ecs/systems/particleSimulationSystem.cpp:L146-L191`.

### 4.7 ParticleRenderer

`gather` строит `Instance` на каждую CPU-частицу. Для 3D направление задаёт камера, ось Y или проекция скорости. Затем базис поворачивается на угол частицы и масштабируется. `src/engine/renderModule/particles/particleRenderer.h:L65-L70`, `src/engine/renderModule/particles/particleRenderer.cpp:L154-L230`.

`draw` сортирует по слою, порядку и убыванию глубины. Соседние экземпляры объединяются при совпадении текстуры, материала, смешивания, теста глубины, меша, искажения и мягкости. Для каждого батча создаётся меш с потоком экземпляров. `src/engine/renderModule/particles/particleRenderer.cpp:L487-L538`, `src/engine/renderModule/particles/particleRenderer.cpp:L558-L579`.

Для GPU-залпа в список добавляется один элемент с глубиной точки рождения. При CPU-режиме того же компонента вызывается обычный `gather<3>`. `src/engine/renderModule/particles/particleRenderer.cpp:L334-L374`.

### 4.8 Тик сцены

`Particles.Update` получает кадровый `dt` в фазе `AfterObjectUpdate`. Система сначала обновляет `GpuParticleSystem3DComponent`, включая его CPU-режим. Затем собирает обычные компоненты и сортирует их по индексу объекта и типу. `src/engine/coreModule/ecs/sceneSimulationHost.cpp:L140-L141`, `src/engine/coreModule/ecs/systems/particleSimulationSystem.cpp:L232-L257`.

Для обычных экземпляров параллельный путь требует минимум 8 активных симуляций, 1024 живые частицы и готовый `TaskSystem`. На Web и при наличии `SpriteParticleComponent` используется последовательный обход. `src/engine/coreModule/ecs/systems/particleSimulationSystem.cpp:L41-L47`, `src/engine/coreModule/ecs/systems/particleSimulationSystem.cpp:L259-L325`.

У `ParticleSystem3DComponent` можно связать эффект с проигрывателем через `TimelinePlayerId` и `StartFrame`. При перемотке назад симулятор перезапускается с исходным seed. Длинный переход разбивается на порции по семь шагов для сохранения времени. `src/engine/coreModule/ecs/components/particleSystemComponent.h:L36-L55`, `src/engine/coreModule/ecs/systems/particleSimulationSystem.cpp:L193-L230`.

### 4.9 Выбор GPU и переходы

`GpuParticleSystem3DComponent` проверяет эффект при создании. Один мировой эмиттер, одиночный залп в начале цикла, сфера, постоянное ускорение и аддитивный billboard допускают GPU. Время цикла должно быть кратно шагу, а жизнь частиц укладываться в цикл. События, столкновения, параметры и расширенные эффекты вызывают переход на `Runtime<3>` с записью `GPU_PARTICLE_FALLBACK`. `src/engine/renderModule/particles/gpuParticleBurst.cpp:L31-L77`, `src/engine/coreModule/ecs/components/gpuParticleSystem3DComponent.cpp:L11-L29`.

Для совместимого эффекта выбор зависит от устройства. Compute требует косвенной отрисовки, операций с буферами, vertex pulling и достаточного числа групп. При недостатке возможностей используется вершинная симуляция. Ошибка загрузки выбранного шейдера возвращает управление CPU. `src/engine/renderModule/particles/gpuParticleBurst.cpp:L113-L153`.

## 5. Жизненный цикл ключевых объектов

Обычный компонент создаёт `Runtime<D>` из общего определения. При `ShapeOverrides` он копирует определение и сохраняет общие ресурсы рендера. `src/engine/coreModule/ecs/components/particleSystemComponent.cpp:L67-L109`.

У GPU-залпа `restart` обнуляет часы и номер цикла. `pause` запоминает состояние, `resume` возвращает его. `stop(false)` оставляет живые частицы до истечения срока. `stop(true)` завершает эффект сразу. `play` из `Complete` или `Draining` перезапускает его. `src/engine/renderModule/particles/gpuParticleBurst.cpp:L175-L217`.

CPU хранит возраст, ключ и матрицу рождения залпа. При изменении возраста `prepare` обновляет данные. Пока эффект на паузе, уже подготовленный снимок можно рисовать повторно. `src/engine/renderModule/particles/gpuParticleBurst.cpp:L218-L287`.

## 6. Практические примеры

### Два экземпляра искр

Подключите подмодуль паков через `.\run.cmd utils/assets/sync_packs.py init`. Если сцена есть в локальном `assets/game`, запустите движок с `--scene=scenes/particles-demo.json` и нажмите F5. `assets/game/scenes/particles-demo.json:L132-L180`, `assets_packs/particle_simulation/pack.json:L1-L5`.

У `Sparks` позиция по X равна −1, у `GPU sparks` — −3. Оба используют `Seed=13` и `/particles/sparks3d.particle.json`. За цикл в 2 секунды рождаются 128 искр с временем жизни 0,4–1,2 с. При непрерывном воспроизведении ожидается пауза между залпами. Порядок и траектории отдельных искр могут отличаться из-за разных ключей. `assets/engine/particles/sparks3d.particle.json:L1-L35`, `assets/engine/particles/sparks3d.particle.json:L54-L87`, `src/engine/particleModule/particles.cpp:L423-L424`, `src/engine/renderModule/particles/gpuParticleBurst.cpp:L234-L243`.

Для проверки перехода в копии эффекта замените `Blend` с `additive` на `alpha` и укажите копию в `GPU sparks`. После повторной загрузки ожидается сообщение `GPU_PARTICLE_FALLBACK` с причиной `requires a standard additive world billboard`. `src/engine/renderModule/particles/gpuParticleBurst.cpp:L48-L51`, `src/engine/coreModule/ecs/components/gpuParticleSystem3DComponent.cpp:L18-L23`.

## 7. Конфигурация

В `scenes/particles-demo.json` объекты `Sparks` и `GPU sparks` используют один и тот же эффект. Для GPU-экземпляра достаточно такого компонента в массиве `Components`.

```json
{
  "GpuParticleSystem3DComponentType": "GpuParticleSystem3DComponent",
  "EffectPath": "/particles/sparks3d.particle.json",
  "Seed": 13,
  "AutoPlay": true
}
```

Compute запускает по 64 потока в группе. Для 128 искр нужны две группы. Живые экземпляры записываются через `atomicAdd`, а счётчик становится числом экземпляров косвенного вызова. Вершинный путь вычисляет те же траектории для всех исходных экземпляров и выводит истёкшие за объём отсечения. `src/engine/renderModule/particles/gpuParticleBurst.cpp:L254-L287`, `src/engine/renderModule/particles/gpuParticleBurst.cpp:L316-L325`, `assets_packs/particle_simulation/shaders/particles/burst.comp.glsl:L1-L19`, `assets_packs/particle_simulation/shaders/particles/ballistic.vert.glsl:L1-L14`.

- Обычные компоненты задают `EffectPath`, `AutoPlay`, `Seed`, `Parameters` и `ShapeOverrides`. `src/engine/coreModule/ecs/components/particleSystemComponent.h:L36-L55`.
- Лимиты событий: `EventLimits` (4096 / 16384 / 8) переопределяются в JSON (`src/engine/particleModule/particles.h:L75-L77`).
- Шаг 1/60 с и бюджет восьми шагов заданы в коде. `src/engine/particleModule/particles.h:L202`, `src/engine/particleModule/particles.cpp:L365-L380`.

## 8. Ограничения и типичные ошибки

- GPU-режим ограничен аналитическим движением. Для столкновений и маршрутов событий выбирается CPU. `src/engine/renderModule/particles/gpuParticleBurst.cpp:L31-L46`.
- Юнит-тесты `Runtime<D>` находятся в `testModule/unit/particle/main.cpp`. В опциональном Windows-рендер-тестере сценарий `IkigaiRenderSmoke particle-burst <backend>` проверяет загрузку сцены, видимые пиксели, паузу, перезапуск и остановку. Для проверки compute можно передать `opengl`, `directx12` или `vulkan`. Вариант `opengl-vertex` позволяет проверить вершинную симуляцию на том же компьютере. `testModule/smoke/render/particleBurst.cpp:L19-L52`, `testModule/smoke/render/main.cpp:L147`.
- `reloadResource` у `ParticleLoader` всегда возвращает `false`: горячей перезагрузки определения частиц нет (`src/engine/resourceModule/particleManager.h:L33-L35`).
- В CPU-режиме превышение `Capacity` увеличивает счётчик `dropped`. GPU ограничивает число экземпляров минимумом из ёмкости и размера залпа. `src/engine/particleModule/particles.cpp:L391-L395`, `src/engine/renderModule/particles/gpuParticleBurst.cpp:L126-L130`.
- При лаге выше ~133 мс эффект замедляется (`droppedSteps`), состояние не «перематывается».
- При рождении на CPU проверяется положительное конечное значение `Lifetime`. `src/engine/particleModule/particles.cpp:L441-L445`.
- В 2D рендерер начинает с нулевой скорости по Z и берёт высоту из `planeZ`. `src/engine/renderModule/particles/particleRenderer.cpp:L167-L172`.
- Для `Premultiplied` ожидается, что материал не умножает цвет на альфу повторно; проверка не делается.

!!! bug "Подозрение"
    В `drawWorld` для мировых 2D-частиц без `local` базис остаётся в плоскости XY. При наклонённой камере такой эффект может быть виден под углом. `src/engine/renderModule/particles/particleRenderer.cpp:L184-L211`, `src/engine/renderModule/particles/particleRenderer.cpp:L345-L350`.

## 9. Связанные уроки курса

- [Детерминированные частицы](../../course/c6-simulation/deterministic-particles.md)
- [Интеграторы](../../course/c6-simulation/integrators.md)
- [Кривые](../../course/c0-math/curves.md)
- [Игровой цикл и фиксированный шаг](../../course/c1-architecture/game-loop.md)
