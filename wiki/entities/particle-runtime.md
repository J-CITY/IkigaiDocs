---
type: entity
title: Частицы VFX (Runtime<D>, ParticleRenderer)
tags: [simulation, rendering]
created: 2026-11-08
updated: 2026-12-26
sources: [raw/research/08-physics-destruction-animation-particles.md]
verified_at: ebeca4c9
---

# Частицы VFX

Подробная страница: `handbook/engine/simulation/particles.md`. Не путать с физическими частицами XPBD (`src/engine/physicsModule/particles.cpp`, `src/engine/physics2dModule/particles.cpp`).

## Факты

- `Runtime<D>` симулирует 2D и 3D на CPU. `ReadParticleDefinition` проверяет JSON, `ParticleLoader` загружает данные рендера. `src/engine/particleModule/particles.h:L166-L232`, `src/engine/resourceModule/particleDefinition.cpp:L927-L1267`, `src/engine/resourceModule/particleManager.cpp:L75-L140`.
- Шаг 1/60 с, бюджет 8 шагов. Целый избыток учитывается в `droppedSteps`, сохраняется дробный остаток. `src/engine/particleModule/particles.cpp:L365-L385`, `src/engine/particleModule/particles.h:L199-L202`.
- CPU использует хэш ключа из seed, идентификатора эмиттера, серийного номера и контекста рождения. Счётчик `serial` растёт до проверки ёмкости. `src/engine/particleModule/particles.cpp:L7-L25`, `src/engine/particleModule/particles.cpp:L391-L395`, `src/engine/particleModule/particles.cpp:L423-L424`.
- При равных временах очередь обрабатывает `Contact < Death < Root < Child`, затем сравнивает ключ и слот. События `Birth`, `Death` и `Collision` могут порождать детей. `src/engine/particleModule/particles.cpp:L680-L701`, `src/engine/particleModule/particles.cpp:L825-L930`.
- `GpuParticleSystem3DComponent` выбирает режим при создании. Несовместимое определение или ошибка подготовки шейдеров дают `GPU_PARTICLE_FALLBACK` и `Runtime<3>`. Для совместимого залпа без нужных возможностей compute выбирается вершинный шейдер. `src/engine/coreModule/ecs/components/gpuParticleSystem3DComponent.cpp:L11-L29`, `src/engine/renderModule/particles/gpuParticleBurst.cpp:L31-L77`, `src/engine/renderModule/particles/gpuParticleBurst.cpp:L113-L153`.
- `GpuParticleBurst` хранит возраст, матрицу рождения и ключ. Время жизни последнего слота определяет конец залпа без чтения буфера с GPU. `src/engine/renderModule/particles/gpuParticleBurst.cpp:L218-L249`, `assets_packs/particle_simulation/shaders/particles/ballistic.glsl:L23-L43`.
- Compute уплотняет живые экземпляры через `atomicAdd` и формирует аргументы косвенной отрисовки. Вершинный путь отсекает истёкшие экземпляры. `assets_packs/particle_simulation/shaders/particles/burst.comp.glsl:L1-L19`, `assets_packs/particle_simulation/shaders/particles/ballistic.vert.glsl:L1-L14`, `src/engine/renderModule/particles/gpuParticleBurst.cpp:L316-L325`.
- `Particles.Update` выполняется в `AfterObjectUpdate`. GPU-компоненты обновляются отдельно от пакета обычных CPU-компонентов. `src/engine/coreModule/ecs/sceneSimulationHost.cpp:L140-L141`, `src/engine/coreModule/ecs/systems/particleSimulationSystem.cpp:L231-L325`.
- `ParticleRenderer` сортирует CPU-частицы отдельно, GPU-залп — целиком по точке рождения. `src/engine/renderModule/particles/particleRenderer.cpp:L334-L374`, `src/engine/renderModule/particles/particleRenderer.cpp:L487-L515`.

## История изменений

- Добавлены аналитический GPU-залп и CPU-обработка столкновений с плоскостью или полем высот. `src/engine/particleModule/particles.cpp:L633-L671`, `src/engine/renderModule/particles/gpuParticleBurst.cpp:L31-L77`.
- `Sparks` и `GPU sparks` в `particles-demo.json` используют один файл искр и `Seed=13`. `assets/game/scenes/particles-demo.json:L132-L180`.

## Открытые вопросы

- В `drawWorld` мировые 2D-частицы без `local` лежат в плоскости XY. `src/engine/renderModule/particles/particleRenderer.cpp:L184-L211`, `src/engine/renderModule/particles/particleRenderer.cpp:L345-L350`.

Связанные: [[game-renderer]], [[ecs-world]], [[component-catalog]].
