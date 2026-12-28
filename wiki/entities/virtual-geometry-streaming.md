---
type: entity
title: Стриминг виртуальной геометрии
tags: [rendering, experimental]
created: 2026-11-08
updated: 2026-11-23
sources: [raw/research/06-virtual-geometry.md]
verified_at: c5ac025c
lines_synced_from: c5ac025c
---

# Стриминг виртуальной геометрии

Подробная страница: `handbook/engine/rendering/virtual-geometry-streaming.md`. Связано: [[vmesh-format]], [[virtual-geometry-runtime]], [[screen-space-error-lod-cut]].

## Факты

- Размещение: автомат страниц и источник страниц - `src/engine/virtualGeometryModule/runtime/` (`virtualGeometryResidency.*`, `virtualMeshPageSource.*`); владелец `VirtualGeometryStreaming`, пул слотов GPU, пул чтения и обратная связь - `src/engine/renderModule/virtualGeometry/`.
- Стриминг - отдельный CPU-путь: у стримингового ассета нет кластерных буферов, кадр с таким экземпляром выбирается на CPU: `src/engine/renderModule/virtualGeometry/virtualGeometryRenderer.cpp:L597-L630`; рисуется `drawIndexedIndirect` на батч «ассет-слот-материал-страница»: `src/engine/renderModule/virtualGeometry/virtualGeometryRenderer.h:L287-L295`, `src/engine/renderModule/virtualGeometry/virtualGeometryRenderer.cpp:L1237-L1248`. Пакетный плоский отбор стриминговые ассеты тоже отвергает: `src/engine/renderModule/virtualGeometry/virtualGeometryGpuSelection.cpp:L190`.
- Включение: `StreamPages=true` и файл v2; v1 откатывается на резидентную загрузку (`VG_STREAM_RESIDENT_COMPAT`): `src/engine/resourceModule/virtualMeshLoader.cpp:L43-L73`.
- Источник страниц читает префикс метаданных (лимит 256 МиБ), затем страницы по диапазонам с проверкой размера и FNV-1a: `src/engine/virtualGeometryModule/runtime/virtualMeshPageSource.cpp:L33-L60`.
- Запросы: 2 потока, 64 запроса, 16 МиБ резервирования (по 2x размера страницы): `src/engine/renderModule/virtualGeometry/virtualMeshPageRequests.h:L22-L26`, `src/engine/renderModule/virtualGeometry/virtualMeshPageRequests.cpp:L64-L105`.
- Автомат страницы `Missing, Request, Reading, Upload, Resident, Retire, Error`; переход в `Resident` только после завершения загрузки на GPU: `src/engine/virtualGeometryModule/runtime/virtualGeometryResidency.h:L31`, `src/engine/virtualGeometryModule/runtime/virtualGeometryResidency.cpp:L143-L171`.
- Корни закреплены, резервируются заранее и получают первые слоты запросов: `src/engine/virtualGeometryModule/runtime/virtualGeometryResidency.cpp:L38-L58`, `src/engine/virtualGeometryModule/runtime/virtualGeometryResidency.cpp:L95-L108`.
- Разрез - неизменяемый снимок с арендой страниц; `changeCut` атомарно меняет грубую сторону перехода на тонкую и обратно: `src/engine/virtualGeometryModule/runtime/virtualGeometryResidency.cpp:L194-L270`.
- Пул GPU: 64 слота, в каждом пара VB/IB на 64 КиБ; загрузка `setData` на потоке рендера: `src/engine/renderModule/virtualGeometry/virtualMeshGpuPagePool.h:L21-L25`, `src/engine/renderModule/virtualGeometry/virtualMeshGpuPagePool.cpp:L112-L157`.
- Вытеснение по возрасту кадра, не LRU: `LastUsed + 2 < frame` и успешный `retire` (нет снимков-держателей): `src/engine/renderModule/virtualGeometry/virtualGeometryStreaming.cpp:L156-L164`; снимки вида истекают через 2 кадра: `src/engine/renderModule/virtualGeometry/virtualGeometryStreaming.cpp:L152-L155`.
- Огрубление: если для какого-либо перехода вся грубая сторона укладывается в порог и вся тонкая сторона в разрезе, снимок вида сбрасывается до корневого: `src/engine/renderModule/virtualGeometry/virtualGeometryStreaming.cpp:L346-L367`.
- Уточнение: приоритет = превышение `proj(Error) - threshold`; резидентные переходы применяются сразу, отсутствующие запрашиваются по убыванию приоритета: `src/engine/renderModule/virtualGeometry/virtualGeometryStreaming.cpp:L420-L559`.
- GPU-обратная связь (`GpuFeedback=false` по умолчанию) оценивает приоритеты кандидатов, GPU не обходит стриминговую геометрию; шейдер использует `atomicMax(floatBitsToUint)`: `assets_packs/virtual_geometry/shaders/virtualGeometry/vgPageFeedback.comp.glsl:L25-L49`; лимиты 4096 кандидатов, 16384 грубых кластеров, кольцо 4: `src/engine/renderModule/virtualGeometry/virtualGeometryPageFeedback.h:L26-L28`.
- Физический размер пула GPU - 2 буфера на слот (`MaxPageBytes / sizeof(VMeshVertex)` вершин и `MaxPageBytes / 4` индексов): 2 * 64 * 64 КиБ = 8 МиБ, тогда как бюджет резидентности автомата - 4 МиБ (`SlotCount * MaxPageBytes`): `src/engine/renderModule/virtualGeometry/virtualMeshGpuPagePool.cpp:L100-L102`, `src/engine/renderModule/virtualGeometry/virtualGeometryStreaming.cpp:L322-L323`.
- Бюджеты: чтение и загрузка по 4 МиБ за кадр: `src/engine/renderModule/virtualGeometry/virtualGeometryStreaming.h:L33-L38`; бюджет резидентности = `SlotCount * MaxPageBytes` и `Requests.MaxRequests`: `src/engine/renderModule/virtualGeometry/virtualGeometryStreaming.cpp:L322-L323`.
- Несовместимость: visibility buffer, software raster, VG-тени, `FreezeLod`: `src/engine/renderModule/virtualGeometry/virtualGeometryRenderer.cpp:L593`, `src/engine/renderModule/virtualGeometry/virtualGeometryRenderer.cpp:L1082-L1087`, `src/engine/renderModule/virtualGeometry/virtualGeometryShadows.cpp:L64`, `src/engine/renderModule/virtualGeometry/virtualGeometryRenderer.cpp:L598-L603`.

## История изменений

- Логика стриминга (`virtualGeometryStreaming.cpp`, residency) с черновика не менялась: все прежние строки подтверждены. Изменились пути: стриминг, пул страниц, запросы и обратная связь теперь в `src/engine/renderModule/virtualGeometry/`, загрузчик - в `resourceModule`; номера строк в рендерере, пуле (`recordUpload` L112-L157, `markRead` L196-L215), запросах и источнике страниц обновлены.
- `vgPageFeedback.comp.glsl` теперь закоммичен (`assets_packs/virtual_geometry/shaders/virtualGeometry/`), пометка «untracked» снята.
- Поправка черновика сохраняется: бюджет по умолчанию в `VirtualGeometryResidencyBudget` (64 МиБ, 16 запросов: `src/engine/virtualGeometryModule/runtime/virtualGeometryResidency.h:L13-L15`) не используется; `Context` передаёт `SlotCount * MaxPageBytes` (4 МиБ) и `Requests.MaxRequests` (64): `src/engine/renderModule/virtualGeometry/virtualGeometryStreaming.cpp:L322-L323`.
- Подозрение (остаётся): сброс снимка вида целиком при огрублении любого перехода: `src/engine/renderModule/virtualGeometry/virtualGeometryStreaming.cpp:L352-L363`.

## Открытые вопросы

- Поведение под нагрузкой (миссы страниц, цена сброса разреза) не измерялось.
- Тестов стриминга в `testModule/` в текущем дереве нет.
