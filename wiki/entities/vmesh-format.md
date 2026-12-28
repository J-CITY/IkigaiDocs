---
type: entity
title: Формат .vmesh (v1 и v2)
tags: [rendering, resources]
created: 2026-11-08
updated: 2026-11-23
sources: [raw/research/06-virtual-geometry.md]
verified_at: 3d53a5a6
lines_synced_from: 3d53a5a6
---

# Формат .vmesh

Контракт между [[virtual-geometry-cooker]] и рантаймом ([[virtual-geometry-runtime]], [[virtual-geometry-streaming]]). Подробная страница: `handbook/engine/rendering/virtual-geometry-cook-format.md`.

## Факты

- Код формата: `src/engine/virtualGeometryModule/vmeshFormat.h` и `format/` (`vmeshIO`, `vmeshEncoding`), статическая библиотека `ikigai_vmesh_format` без зависимости от meshoptimizer: `cmake/VMeshFormat.cmake:L1-L18`.
- Magic `VMSH` (`0x48534D56`), версии 1 (плоский) и 2 (страничный), версия вершинного макета 1: `src/engine/virtualGeometryModule/vmeshFormat.h:L30-L33`.
- Размеры: `VMeshSphere` 16 (`src/engine/virtualGeometryModule/vmeshFormat.h:L51`), `VMeshVertex` 28 (`:L65`), `VMeshCluster` 96 (`:L82`), `VMeshFallbackRange` 16 (`:L90`), `VMeshSection` 24 (`:L98`), `VMeshHeader` 208 (`:L118`), `VMeshPageEntry` 32 (`:L129`), `VMeshTransition` 16 (`:L137`), `VMeshPagedHeader` 368 (`:L153`).
- Вершина: позиция `float3`, нормаль - октаэдр 2xsnorm16 (масштаб 32767), касательная - октаэдр 2x15 бит (масштаб 16383), бит 31 - знак битангента, бит 30 - резерв (0), UV `float2`: `src/engine/virtualGeometryModule/vmeshFormat.h:L53-L65`, `src/engine/virtualGeometryModule/format/vmeshEncoding.h:L20-L24`.
- Кластер: `Error`, `ParentError` (корень = `FLT_MAX`), три сферы (`Bounds`, `LodBounds`, `ParentLodBounds`), конус (ось, cutoff); у уровня 0 `GroupId = 0xFFFFFFFF`: `src/engine/virtualGeometryModule/vmeshFormat.h:L67-L82`, `src/engine/virtualGeometryModule/format/vmeshIO.h:L16`.
- v1: заголовок и секции `Vertices`, `Indices`, `Clusters`, `FallbackRanges`, выравнивание 16: `src/engine/virtualGeometryModule/format/vmeshIO.cpp:L276-L282`.
- v2: префикс (заголовок 368, fallback-вершины и индексы, кластеры, диапазоны fallback, `ClusterPages`, `Transitions`, `TransitionClusters`, `Roots`, каталог страниц) с контрольной суммой, затем страницы (вершины + локальные индексы): `src/engine/virtualGeometryModule/format/vmeshIO.cpp:L687-L754`.
- Упаковка страниц: два прохода (корни, остальные), цель `PageBytes` (64 КиБ по умолчанию), вершины дедуплицируются внутри страницы: `src/engine/virtualGeometryModule/format/vmeshIO.cpp:L624-L651`.
- Переход = группа: «грубая сторона» (кластеры, созданные группой) и «тонкая сторона» (потребляемые кластеры): `src/engine/virtualGeometryModule/format/vmeshIO.cpp:L581-L622`.
- Контрольные суммы - FNV-1a 64 бит (не криптографическая): `src/engine/virtualGeometryModule/format/vmeshIO.cpp:L817-L825`; страница - вершины, затем индексы: `src/engine/virtualGeometryModule/format/vmeshIO.cpp:L720-L721`.
- Валидация: `ValidateVMesh` (`src/engine/virtualGeometryModule/format/vmeshIO.cpp:L264-L274`), `ValidateClusters` (`:L120-L194`), `ValidateTransitions` (`:L391-L450`), каталог страниц (`:L353-L382`); лимит префикса 512 МиБ (`:L503`), рантайм-лимит 256 МиБ: `src/engine/virtualGeometryModule/runtime/virtualMeshPageSource.cpp:L5`, `:L39-L41`.
- `ReadVMesh` читает и v2, материализуя все страницы: `src/engine/virtualGeometryModule/format/vmeshIO.cpp:L760-L767`.
- Сжатия вершин и индексов нет.

## История изменений

- Сам формат (структуры, размеры, `vmeshIO.cpp`, `vmeshEncoding.cpp`) с черновика не менялся: все прежние номера строк подтверждены. Изменилась только окружающая структура: куккер переехал в `src/tools/vmeshCooker/`, загрузчик `VirtualMeshLoader` - в `src/engine/resourceModule/virtualMeshLoader.cpp`, рантайм-GPU код - в `src/engine/renderModule/virtualGeometry/`.
- Контрольная сумма страницы считается последовательно по вершинам, затем по индексам: `src/engine/virtualGeometryModule/format/vmeshIO.cpp:L720-L721`.
- Корневые страницы не содержат необязательных кластеров: `src/engine/virtualGeometryModule/format/vmeshIO.cpp:L629-L634`.
- Подозрение (остаётся): шапка `src/engine/virtualGeometryModule/vmeshFormat.h:L6` называет формат «версией 1», хотя определены v1 и v2; комментарий `:L8-L9` называет несуществующий каталог `virtualGeometryModule/cook`.

## Открытые вопросы

- Формулы кодирования ссылаются на `docs/rendering/m2-virtual-geometry-spec.md`, которого нет в рабочем дереве (`src/engine/virtualGeometryModule/vmeshFormat.h:L58`): сверка со спецификацией невозможна.
