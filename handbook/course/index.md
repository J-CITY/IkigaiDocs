---
title: Курс Engine Internals & Computer Graphics
description: 62 урока по архитектуре движка и компьютерной графике на примере IkigaiEngine
---

# Engine Internals & Computer Graphics Course

Курс объясняет, **почему** движок устроен так, как он устроен: от математики и игрового цикла до GPU-driven рендера,
GI и физики. Каждый урок идёт от задачи к теории и формулам, затем разбирает конкретный код IkigaiEngine со ссылками
`файл:строки`, оценивает стоимость, сравнивает с индустриальной практикой и заканчивается упражнениями.

!!! info "Как читать уроки"
    - Простой текст со ссылкой на код — **факт из исходников** на коммите из `verified_at`.
    - `Вывод` — следствие из нескольких фактов; `Теория` — общая теория со ссылкой на первоисточник;
      `Не подтверждено` — то, что не удалось проверить; `Подозрение` — наблюдение, похожее на дефект, без вердикта.
    - Цифры стоимости — оценки по коду, если рядом не указано измерение. Бенчмарков в репозитории почти нет.
    - Практическая документация по тем же подсистемам — в разделе [Engine Documentation](../engine/index.md).

## Модули

```mermaid
flowchart LR
    C0["C0 Математика"] --> C1["C1 Архитектура"]
    C0 --> C3["C3 Shading"]
    C1 --> C2["C2 GPU и API"]
    C2 --> C3
    C3 --> C4["C4 RT и GI"]
    C2 --> C5["C5 GPU-driven и VG"]
    C0 --> C6["C6 Симуляция"]
    C1 --> C6
    C1 --> C7["C7 Геймплей"]
```

### C0. Математика движка
[C0.1 Векторы и матрицы](c0-math/vectors-matrices.md) · [C0.2 Проекции и clip space](c0-math/projections.md) ·
[C0.3 Кватернионы и slerp](c0-math/quaternions.md) · [C0.4 Кривые Безье и easing](c0-math/curves.md)

### C1. Архитектура движка
[C1.1 Игровой цикл](c1-architecture/game-loop.md) · [C1.2 Хранение компонентов](c1-architecture/ecs-storage.md) ·
[C1.3 Планирование систем](c1-architecture/system-scheduling.md) · [C1.4 Work stealing](c1-architecture/work-stealing.md) ·
[C1.5 Корутины](c1-architecture/coroutines.md) · [C1.6 Рефлексия и кодогенерация](c1-architecture/reflection-codegen.md) ·
[C1.7 Аллокаторы](c1-architecture/allocators.md) · [C1.8 Управление ресурсами](c1-architecture/resource-management.md)

### C2. GPU и графические API
[C2.1 Конвейер GPU](c2-gpu/gpu-pipeline.md) · [C2.2 Кадры в полёте](c2-gpu/frames-in-flight.md) ·
[C2.3 Барьеры](c2-gpu/barriers.md) · [C2.4 Дескрипторы и bindless](c2-gpu/descriptors-bindless.md) ·
[C2.5 Один шейдер — четыре API](c2-gpu/spirv-cross-compilation.md) · [C2.6 Render graph](c2-gpu/render-graph.md)

### C3. Real-time shading
[C3.1 PBR](c3-shading/pbr.md) · [C3.2 Deferred shading](c3-shading/deferred.md) · [C3.3 Shadow mapping](c3-shading/shadow-mapping.md) ·
[C3.4 SSAO, SSR, SSGI](c3-shading/ssao-ssr-ssgi.md) · [C3.5 IBL и split-sum](c3-shading/ibl-split-sum.md) ·
[C3.6 TAA](c3-shading/taa.md) · [C3.7 HDR и пост-эффекты](c3-shading/hdr-post.md) ·
[C3.8 Атмосфера](c3-shading/atmosphere.md) · [C3.9 Объёмные облака](c3-shading/volumetric-clouds.md)

[C3.10 Кластерное освещение](c3-shading/clustered-lighting.md) · [C3.11 Автоэкспозиция и гистограмма](c3-shading/auto-exposure.md)

### C4. Ray tracing и GI
[C4.1 Acceleration structures](c4-rt-gi/acceleration-structures.md) · [C4.2 RT-эффекты и денойзинг](c4-rt-gi/rt-effects-denoise.md) ·
[C4.3 DDGI](c4-rt-gi/ddgi.md) · [C4.4 Screen-space probes](c4-rt-gi/screen-probes.md) ·
[C4.5 SDF tracing](c4-rt-gi/sdf-tracing.md) · [C4.6 Path tracing](c4-rt-gi/path-tracing.md)

### C5. GPU-driven и virtual geometry
[C5.1 Frustum culling и BVH](c5-virtual-geometry/frustum-bvh.md) · [C5.2 GPU culling и indirect draw](c5-virtual-geometry/gpu-culling-indirect.md) ·
[C5.3 HZB occlusion](c5-virtual-geometry/hzb-occlusion.md) · [C5.4 Построение cluster LOD DAG](c5-virtual-geometry/cluster-dag-build.md) ·
[C5.5 Экранная ошибка и разрез DAG](c5-virtual-geometry/screen-space-error.md) · [C5.6 Streaming](c5-virtual-geometry/streaming.md) ·
[C5.7 Visibility buffer](c5-virtual-geometry/visibility-buffer.md) · [C5.8 Программная растеризация](c5-virtual-geometry/software-raster.md)

### C6. Симуляция
[C6.1 Интеграторы](c6-simulation/integrators.md) · [C6.2 SAT и контакты](c6-simulation/sat-contacts.md) ·
[C6.3 Разрешение контактов](c6-simulation/contact-resolution.md) · [C6.4 Joints](c6-simulation/joints.md) ·
[C6.5 XPBD](c6-simulation/xpbd.md) · [C6.6 PBF-жидкость](c6-simulation/pbf-fluids.md) · [C6.7 Разрушение](c6-simulation/fracture.md) ·
[C6.8 Skinning](c6-simulation/skinning.md) · [C6.9 Анимационные графы](c6-simulation/animation-graphs.md) ·
[C6.10 IK: FABRIK](c6-simulation/ik-fabrik.md) · [C6.11 Детерминированные частицы](c6-simulation/deterministic-particles.md)

[C6.12 Motion matching](c6-simulation/motion-matching.md) · [C6.13 Подвеска, сцепление и занос](c6-simulation/vehicle.md)

### C7. Геймплейные системы
[C7.1 Behavior trees](c7-gameplay/behavior-trees.md) · [C7.2 Input action mapping](c7-gameplay/input-actions.md) ·
[C7.3 Встраивание скриптовых языков](c7-gameplay/script-embedding.md)

[C7.4 Команды редактора, история и MCP](c7-gameplay/editor-commands.md) · [C7.5 Поиск пути](c7-gameplay/navigation.md) ·
[C7.6 Кадр OpenXR](c7-gameplay/xr-frame.md)

## Упражнения и эксперименты

В [практикуме](../examples/index.md) есть демосцены, численные ориентиры и [исходники внешней игры](../examples/external-game.md).

Задания курса рассчитаны на бумагу, чтение исходников, демосцены или отдельные эксперименты в `testModule/` и не требуют правки движка. Многие
подсказывают, как проверить подозрение из урока. Все подозрения собраны в
[реестре подозрительных мест](../engine/reference/suspected-defects.md); это наблюдения при чтении кода, без тестов и вердиктов.
