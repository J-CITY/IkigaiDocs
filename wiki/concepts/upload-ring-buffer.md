---
type: concept
title: Upload ring buffer
tags: [rendering, foundation]
created: 2026-11-08
updated: 2026-11-23
sources: [raw/research/05-render-backends.md]
verified_at: 3d53a5a6
---

# Upload ring buffer

Кольцо загрузки: линейный аллокатор CPU-записываемой памяти, страницы которого возвращаются в оборот только после того, как fence GPU прошёл кадр, записавший данные. Урок: `handbook/course/c2-gpu/frames-in-flight.md`.

## Реализация в IkigaiEngine (DX12)

- `UploadRingDx12`: страницы UPLOAD по 4 МиБ, постоянный `Map`, `MaxFreePages = 8` (`src/engine/renderModule/backends/dx12/uploadRingDx12.h:L19-L36`, `src/engine/renderModule/backends/dx12/uploadRingDx12.cpp:L10-L21`).
- `allocate(size, alignment)`: bump внутри активной страницы; запрос больше 4 МиБ получает отдельную страницу (`src/engine/renderModule/backends/dx12/uploadRingDx12.cpp:L22-L47`).
- `retireFrame(fenceValue)` в `end()` (`src/engine/renderModule/backends/dx12/driverDx12.cpp:L1428`) помечает страницы fence-значением; `beginFrame(completed)` в `begin()` (`:L1405`, fence читается через `DeviceHealthDx12::completedValue`) переиспользует пройденные (`src/engine/renderModule/backends/dx12/uploadRingDx12.cpp:L49-L72`); сверхразмерные и лишние страницы освобождаются.
- `serial()` растёт на каждом `beginFrame`; `UniformBufferDx12::getGpuAddress` переаллоцирует snapshot при смене serial (`src/engine/renderModule/backends/dx12/uniformBufferDx12.cpp:L36-L47`).
- Потребители: constant buffers, вершинные, индексные и storage-загрузки (`src/engine/renderModule/backends/dx12/storageBufferDx12.cpp:L107`).
- Не используется текстурами: `TextureDx12::setData` создаёт свой UPLOAD-буфер и блокирует (`src/engine/renderModule/backends/dx12/textureDx12.cpp:L299-L326`).

## Сравнение с Vulkan

В `DriverVk` кольца нет: `vkCmdUpdateBuffer` до 64 KiB, иначе staging на вызов (`src/engine/renderModule/backends/vk/bufferUploadVk.cpp:L27-L51`); для uniform - пул snapshot-буферов, идентичные байты разделяют snapshot (`src/engine/renderModule/backends/vk/uniformBufferVk.cpp:L38-L81`).

## История изменений

- Логика кольца не менялась; сдвинулись номера строк, добавлена связь с `DeviceHealthDx12` для чтения fence.

## Открытые вопросы

- Поведение `serial()` при нескольких `beginFrame` без перезаписи данных uniform в одном кадре тестом не проверялось.

Связано: [[backend-dx12]], [[backend-vulkan]].
