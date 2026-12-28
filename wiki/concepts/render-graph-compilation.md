---
type: concept
title: Компиляция render graph (версии, рёбра, барьеры, aliasing)
tags: [rendering]
created: 2026-11-08
updated: 2026-11-24
sources: [raw/research/04-render-frontend-graph.md]
verified_at: c5ac025c
---

# Компиляция render graph

Подробно: `handbook/engine/rendering/render-graph.md`. Урок курса: `handbook/course/c2-gpu/render-graph.md`. Связано: [[game-renderer]], [[render-command-buffer]].

## Факты

- Два режима: legacy (`Graph.Enabled=false`) - цепочка «SideEffect + After предыдущей», без ресурсов; explicit - ресурсы и доступы из JSON: `src/engine/renderModule/renderGraph/pipelineGraphAdapter.cpp:L183-L198`, `:L200-L450`.
- Explicit только на Vulkan/DX12; стадии без `Once`, `UpdateInterval==1`, без `Bypass`, `Unsupported!="BYPASS"`, не `CloudShadowMap`: `src/engine/renderModule/renderGraph/pipelineGraphAdapter.cpp:L200-L203`, `:L264-L273`.
- **Production-пайплайны explicit-режим не включают**: ни в одном из 25 pipeline JSON с `Stages` (`assets/engine/renderPipeline`, `assets_packs/*/renderPipeline`) нет ключа `Graph`; тестовых pipeline с `Graph` (`testModule/rc*`) в дереве тоже нет. Работает только legacy-ветка.
- `GRAPH::Compile`: `src/engine/renderModule/renderGraph/renderGraphCompiler.cpp:L36-L274`.
- Версии: запись создаёт `Version >= 1`; версия 0 - только импорт; read+write одного ресурса в проходе - только in-place: `src/engine/renderModule/renderGraph/renderGraphCompiler.cpp:L49-L86`, `:L26-L29`.
- Рёбра: RAW и WAR/WAW между версиями (одна аллокация на все версии): `src/engine/renderModule/renderGraph/renderGraphCompiler.cpp:L103-L123`.
- Сортировка: Kahn с min-heap по `PassId` = лексикографически наименьший топологический порядок (не «ближайший к авторскому»), цикл -> исключение: `src/engine/renderModule/renderGraph/renderGraphCompiler.cpp:L129-L154`.
- Отсечение: корни - `SideEffect` и последний писатель экспорта; `Culled` рантаймом не читается (подозрение сохранено): `src/engine/renderModule/renderGraph/renderGraphCompiler.cpp:L156-L178`.
- Барьеры теперь структурные: `Barrier{Resource, Uav, Before{Pass,Mode}, After}`; для storage-буферов компилятор ведёт писателя и читателей (WAR на уровне буфера): `src/engine/renderModule/renderGraph/renderGraphCompiler.h:L39-L49`, `src/engine/renderModule/renderGraph/renderGraphCompiler.cpp:L171-L211`.
- Адаптер `resolveGraphBarriers` превращает барьеры в `GraphImageBarrier`/`GraphBufferBarrier` (точные) либо в консервативный `renderGraphBarrier`; точные только при единственном читателе: `src/engine/renderModule/renderGraph/pipelineGraphAdapter.cpp:L452-L514`, `src/engine/renderModule/backends/interface/graphImageBarrier.h:L5-L31`.
- Async compute: проход переносится на compute-очередь, если следующий не зависит от него (ребро или общий ресурс); `WaitForCompute` на первом зависимом: `src/engine/renderModule/renderGraph/renderGraphCompiler.cpp:L213-L238`.
- Transient: только GRAPHICS-очередь, запись `ATTACHMENT_WRITE`, чтение `SAMPLED`/`ATTACHMENT_READ`, первое использование - запись с очисткой: `src/engine/renderModule/renderGraph/renderGraphCompiler.cpp:L239-L272`.
- Aliasing: группы по `(width, height, pixelType)`, жадно по `First`: `src/engine/renderModule/gameRenderer.cpp:L2844-L2891`; нативная аллокация у Vulkan (`src/engine/renderModule/backends/vk/textureVk.cpp:L83-L105`) и DX12 (`src/engine/renderModule/backends/dx12/textureDx12.cpp:L285-L297`).
- Цикл исполнения: join compute -> активация aliased целей -> барьеры (общий, буферные, образные) -> `runComputeStage`/`runStage`: `src/engine/renderModule/gameRenderer.cpp:L1481-L1527`.
- Vulkan: запасной глобальный `eAllCommands` барьер плюс точные `ImageMemoryBarrier2`/`BufferMemoryBarrier2`; DX12 - UAV-барьер при `uav`, переходы состояний образов/буферов: `src/engine/renderModule/backends/vk/driverVk.cpp:L3104-L3145`, `src/engine/renderModule/backends/dx12/driverDx12.cpp:L1134-L1156`.

## История изменений

- Номера строк `gameRenderer.cpp` сдвинуты на +1 (коммит `8759b97a`). `ShaderInterface::GetReflection` объединяет uniform'ы стадий только по имени, без сверки binding/set/типа (`src/engine/renderModule/backends/interface/shaderInterface.cpp:L142-L145`).
- Удалено: «барьер = только `uav` драйверу» - драйвер получает пары состояний; «`production_assets` без `Graph`» - теперь `assets/` и `assets_packs/`; тестовые `rc4..rc8` в дереве отсутствуют.
- Базовые реализации хуков барьеров по-прежнему бросают `logic_error`: `src/engine/renderModule/backends/interface/driverInterface.cpp:L215-L233`.

## Открытые вопросы

- Подозрение (сохранено): рантайм не читает `Plan::Culled`; ресурсы отсечённых стадий создаются в любом случае.
- Покрытие explicit-режима тестами не проверялось.
