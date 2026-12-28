---
type: entity
title: Ragdoll (RagdollDefinition, RagdollInstance, RagdollSystem)
tags: [simulation]
created: 2026-11-08
updated: 2026-12-26
sources: [raw/research/08-physics-destruction-animation-particles.md]
verified_at: ebeca4c9
---

# Ragdoll

Подробная страница в `handbook/engine/simulation/ragdoll.md`. Модуль зависит от `USE_PHYSICS_3D`. `src/engine/ragdollModule/ragdollInstance.h:L1-L5`, `cmake/modules/ragdollModule.cmake:L2-L8`, `cmake/Physics3D.cmake:L83-L97`.

## Факты

- `RagdollDefinition::compile`: `Version == 1`, скелет 1..128 суставов, parent-before-child, единичные bind-масштабы, сегменты `Box`/`Sphere`, один сегмент на кость, суставы `Hinge`/`ConeTwist`, родитель сегмента - скелетный предок ребёнка, граф - дерево с корнем в `Pelvis`: `src/engine/ragdollModule/ragdollDefinition.cpp:L19-L126`.
- Тела: `restitution = 0`, `allowSleep = false`: `src/engine/ragdollModule/ragdollDefinition.cpp:L67-L72`.
- `RagdollInstance::activate`: FK в метрах (`modelFrames`, `src/engine/ragdollModule/ragdollInstance.cpp:L33-L52`), тела из позы, начальная линейная скорость `(x - x_prev)/dt`, угловая из дельты кватерниона, откат при исключении: `src/engine/ragdollModule/ragdollInstance.cpp:L53-L116`.
- `capture` считывает кадры тел. `interpolate(alpha)` ограничивает коэффициент, смешивает кадры и восстанавливает локальные трансформации. `src/engine/ragdollModule/ragdollInstance.cpp:L172-L191`, `src/engine/ragdollModule/ragdollInstance.cpp:L412-L465`.
- Кости без сегмента используют опорную позу. `drive` обновляет её по целевой анимации. Для сегментов `DriveWeight` влияет на момент, `PhysicsWeight` — на видимую смесь. `src/engine/ragdollModule/ragdollInstance.cpp:L250-L253`, `src/engine/ragdollModule/ragdollInstance.cpp:L268-L286`, `src/engine/ragdollModule/ragdollInstance.cpp:L430-L462`.
- Загрузчик ресурса: `RagdollLoader::compileFile` (типизированный `RagdollDescriptor` -> скелет -> `compile`): `src/engine/resourceModule/ragdollManager.cpp:L8-L23`.
- `Ragdoll.BeforePhysics` и `Ragdoll.AfterPhysics` окружают `Physics3D.Step`. `Ragdoll.AfterAnimation` выполняется после графа. `Ragdoll.Update` находится в `BeforeObjectUpdate`. `src/engine/coreModule/ecs/sceneSimulationHost.cpp:L127-L133`, `src/engine/coreModule/ecs/sceneSimulationHost.cpp:L182-L193`, `src/engine/coreModule/ecs/sceneSimulationHost.cpp:L208-L222`.
- Масштаб визуального объекта равен `UnitsToMeters`, предков — единице. `Physics3DComponent` на этом объекте запрещён. Для отдельного мотора проверяется его `Visual`. `src/engine/coreModule/ecs/systems/ragdollSystem.cpp:L206-L230`.
- `Animated` не имеет симуляции. В `Active` мотор сохраняет управление, в `Simulated` управление переходит к ragdoll. `src/engine/coreModule/ecs/components/ragdollComponent.cpp:L211-L216`, `src/engine/coreModule/ecs/systems/ragdollSystem.cpp:L56-L83`.
- `Active.FrequencyHz` включает слежение при готовом моторе и накопленной позе. `ActiveSecondsAfterImpulse` задаёт окно реакции. `follow` прикладывает к телам силы и выравнивает таз. `src/engine/coreModule/ecs/systems/ragdollSystem.cpp:L172-L205`, `src/engine/ragdollModule/ragdollInstance.cpp:L298-L371`.
- `RagdollBalance` прогнозирует положение центра масс, проверяет опору и препятствия, корректирует положение стоп через IK. `src/engine/ragdollModule/ragdollBalance.cpp:L139-L174`, `src/engine/ragdollModule/ragdollBalance.cpp:L182-L207`, `src/engine/ragdollModule/ragdollBalance.cpp:L334-L340`.
- При превышении `FallDistance` в течение `FallDelay` система запрашивает падение. Ошибка — длина разности центров масс фактической и целевой поз. Переход сохраняет текущие тела. `src/engine/ragdollModule/ragdollInstance.cpp:L382-L393`, `src/engine/coreModule/ecs/systems/ragdollSystem.cpp:L338-L349`, `src/engine/coreModule/ecs/systems/ragdollSystem.cpp:L163-L171`.
- `tryGetUp` проверяет опору, свободное пространство и выбирает подходящую позу вставания по сегментам и ориентации таза. `RecoveryBlend` задаёт переход к клипу и возврат в анимацию. `src/engine/coreModule/ecs/components/ragdollComponent.cpp:L90-L150`, `src/engine/coreModule/ecs/systems/ragdollSystem.cpp:L303-L325`.
- `FreezeOnRest` позволяет освободить тела пассивной симуляции при устойчивой опоре и низкой скорости. Импульс возобновляет симуляцию. `src/engine/ragdollModule/ragdollInstance.cpp:L189-L234`, `src/engine/ragdollModule/ragdollInstance.cpp:L483-L493`.

## История изменений

- В ранней версии описывалась только пассивная симуляция. Текущий компонент поддерживает активное слежение, баланс и вставание.
- Пример `active-ragdoll.json` использует четыре клипа вставания, `Active.FrequencyHz = 4.2`, порог 0,32 м и задержку 0,06 с. Определение содержит физические сегменты и суставы. `assets_packs/demo_third_person/third-person/game-animation-sample/mannequin/active-ragdoll.json:L400-L433`, `assets_packs/demo_third_person/third-person/game-animation-sample/mannequin/mannequin.ragdoll.json:L1-L22`.

## Открытые вопросы

- Как часто срабатывает восстановительный шаг при разных значениях `StepThreshold` и `MaxStep`? Для замера доступны `Steps` и `Blocked` в отладочной панели. `src/engine/editorModule/physicsDebugWindow.cpp:L311-L322`.

Связанные: [[linear-blend-skinning]], [[animation-state-graph]], [[motion-matching]].
