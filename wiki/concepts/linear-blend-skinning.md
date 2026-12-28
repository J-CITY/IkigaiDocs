---
type: concept
title: Linear blend skinning в IkigaiEngine
tags: [simulation, rendering, suspected-defect]
created: 2026-11-08
updated: 2026-12-26
sources: [raw/research/08-physics-destruction-animation-particles.md, raw/research/04-render-frontend-graph.md]
verified_at: ebeca4c9
---

# Linear blend skinning (LBS)

Урок курса: `handbook/course/c6-simulation/skinning.md`. Страница движка: `handbook/engine/simulation/animation.md`.

## Теория

Матрица сустава \( S_j = G_j B_j^{-1} \), глобальная \( G_j = G_{p(j)} L_j \), локальная \( L_j = TRS \); вершина \( v' = \sum_k w_k S_{j_k} v \). Dual quaternion skinning движок не использует.

## Факты (код)

- `Joint` хранит `offsetTransform` (inverse bind), `parentIndex`, `bindPose`: `src/engine/skeletalModule/skeleton.h:L9-L14`.
- `Pose` - до 128 `Keyframe` (`MAXBONES`): `src/engine/skeletalModule/animation.h:L9`, `src/engine/skeletalModule/animation.h:L40-L43`.
- Цепочка CPU: `AnimLocalTransform` (T*R*S) -> `AnimGlobalTransform` (parent * local) -> `AnimOffset` (global * inverse bind): `src/engine/skeletalModule/animationTransform.cpp:L20-L51`, `src/engine/skeletalModule/animationOffset.cpp:L9-L15`.
- Матрицы считает `GameRenderer::skinningPose` лениво на кадр, хранит `Current`/`Previous`, транспонирует в два UBO: `src/engine/renderModule/gameRenderer.cpp:L645-L681`. Больше 128 суставов - исключение (`src/engine/renderModule/gameRenderer.cpp:L650-L652`).
- `BonesUBO { int use; mat4 bones[128]; }`: `src/engine/renderModule/gameRendererInterface.h:L35-L39`.
- Импортёр сохраняет первые четыре влияния в порядке обхода костей. Порядок суставов строится обходом дерева в глубину. Канал клипа кладётся в слот по имени сустава. `src/engine/resourceModule/parser/assimpParser.cpp:L177`, `src/engine/resourceModule/parser/assimpParser.cpp:L229-L236`, `src/engine/resourceModule/parser/assimpParser.cpp:L246-L270`, `src/engine/resourceModule/parser/assimpAnimation.cpp:L33-L76`, `src/engine/resourceModule/parser/assimpAnimation.cpp:L107-L125`.
- Вершинный шейдер (общий `gbufferShared.vert.glsl`): до 4 влияний, невалидные индексы и нулевые веса пропускаются, матрица **нормируется на сумму весов**; два UBO (`Bones`, `PreviousBones`) для motion vectors: `assets/engine/shaders/render/portable/gbufferShared.vert.glsl:L14-L15`, `assets/engine/shaders/render/portable/gbufferShared.vert.glsl:L46-L58`.
- RT-путь: compute `skinVertices.comp` нормирует веса и считает нормаль через `transpose(inverse(mat3(skin)))`: `assets_packs/raytracing/shaders/raytracing/skinVertices.comp:L9-L19` (пак `raytracing`).
- Morph targets: `src/engine/renderModule/morphTarget.h:L10-L38`, привязка `src/engine/renderModule/gameRenderer.cpp:L886-L904`, шейдер `assets/engine/shaders/render/lib/morph.glsl:L1-L43`; вместимость 64 веса (`MorphWeightsGpu`, `src/engine/renderModule/gameRenderer.cpp:L324-L329`); RT с morph не поддерживается (`src/engine/renderModule/gameRayTracing.cpp:L237-L239`).

## История изменений

- Черновик 2026-11-08..10 ссылался на `production_assets/...`; такого корня больше нет, шейдеры лежат в `assets/engine/shaders/` и `assets_packs/<pack>/shaders/`.
- Шейдер `GBuffer.vert.glsl` (ненормированные веса, `MAX_BONE_INFLUENCE`) заменён общим `gbufferShared.vert.glsl` с нормировкой; прежнее различие GBuffer/RT-путей по нормировке исчезло.
- На текущем коммите импорт скелета и каналов вынесен в `assimpAnimation.cpp`. Для `IKAN` загрузчик проверяет скелет и bind-позу при декодировании. `src/engine/resourceModule/skeletonAnimationManager.cpp:L16-L39`, `src/engine/skeletalModule/animationCodec.cpp:L54-L61`, `src/engine/skeletalModule/animationCodec.cpp:L132-L151`.

## Открытые вопросы

- Подозрение (расширено): при нулевой дельте аддитивное вращение даёт pi*(1-t) вокруг X; аддитивный масштаб `base + delta*t` при дельте-отношении с нейтралью 1 (`src/engine/skeletalModule/animationBlend.cpp:L60`, `src/engine/skeletalModule/animation.cpp:L41-L43`).
- Подозрение (сохранено): аддитивное смешивание от `QuaternionF(1,0,0,0)` (`src/engine/skeletalModule/animationBlend.cpp:L59`) при конструкторе `(x,y,z,w)` (`src/engine/mathModule/math.h:L2361-L2365`).
- Подозрение (сохранено): 32-битная маска костей (`src/engine/skeletalModule/animationBlend.cpp:L155`) при лимите 128.
- Подозрение (сохранено): `if (idx >= 0)` для `uint32_t` (`src/engine/skeletalModule/animationBlend.cpp:L28`).
- Прежние замечания к старому IK сняты после перехода на `IK::solve`. Цепь строится по `parentIndex`, аргумент `acos` ограничен, порядок кватерниона XYZW. `src/engine/skeletalModule/poseIK.cpp:L21-L32`, `src/engine/skeletalModule/poseIK.cpp:L80-L97`. Отдельно остаётся вопрос точности времени при долгом проигрывании. `AnimSample::update` приводит double-время к float до `fmod` (`src/engine/skeletalModule/animationInstance.cpp:L54-L55`).

Связанные: [[animation-state-graph]], [[ragdoll]], [[math-library]].
