---
title: Апскейлеры и frame generation
description: Контракт UpscalerInterface и FrameGenerationInterface, DLSS через Streamline/NGX, FSR через FFX API, стадии UPSCALE и FRAME_GENERATION, флаги сборки
verified_at: c5ac025c
---

# Апскейлеры и frame generation

## 1. Назначение и границы

Страница описывает временной суперсэмплинг (DLSS, FSR) и генерацию кадров: интерфейсы в `src/engine/renderModule/backends/interface/`, оркестрацию в `src/engine/renderModule/backends/frameGeneration.cpp`, интеграцию в `GameRenderer` и флаги сборки. Нативный TAA и истории - в [постобработке](lighting-shadows-post.md) и уроке [TAA](../../course/c3-shading/taa.md). Реализации для конкретных API: [Vulkan](backend-vulkan.md), [DX12](backend-dx12.md). Формат JSON-пайплайна: [pipeline-json](pipeline-json.md).

!!! info "Вывод"
    Апскейлер и frame generation - два независимых механизма с похожей схемой: интерфейс + фабрика в драйвере + явная «стадия» в JSON-пайплайне. Если SDK недоступен, поведение задаётся политикой стадии `Unsupported`: `BYPASS` (запасной проход) или `ERROR` (исключение).

## 2. Место в архитектуре

```mermaid
flowchart TD
    CFG["render.json / CLI: upscaler, frameGeneration"] --> RB["ResolveRenderBackend"]
    RB --> GR["GameRenderer::renderScene"]
    GR --> PU["prepareUpscaler -> createUpscaler"]
    GR --> PF["prepareFrameGeneration -> createFrameGeneration"]
    PU --> UI["UpscalerInterface"]
    PF --> FI["FrameGenerationInterface"]
    UI --> DL["DLSS: Streamline или NGX"]
    UI --> FS["FSR: FFX API"]
    FI --> SLF["Streamline FG"]
    FI --> FSF["FSR FG (swapchain wrapper)"]
    GR --> ST["Стадии UPSCALE / FRAME_GENERATION"]
```

## 3. Основные типы

| Тип / функция | Файл:строки | Роль |
|---|---|---|
| `UpscalerType`, `UpscalerQuality` | `src/engine/renderModule/backends/interface/upscalerInterface.h:L13-L14` | Технология и качество |
| `UpscalerSettings` | `src/engine/renderModule/backends/interface/upscalerInterface.h:L16-L28` | serdepp-дескриптор (`technology`, `quality`, `sharpness`) |
| `UpscaleFrameInputs` | `src/engine/renderModule/backends/interface/upscalerInterface.h:L37-L48` | Входы одного dispatch |
| `UpscalerInterface` | `src/engine/renderModule/backends/interface/upscalerInterface.h:L54-L62` | Контракт |
| `UpscalerHaltonJitter` | `src/engine/renderModule/backends/interface/upscalerInterface.h:L64-L70` | Jitter по последовательности Хэлтона |
| `ValidateUpscaleInputs` | `src/engine/renderModule/backends/interface/upscalerInterface.h:L71-L81` | Проверка входов |
| `FrameGenerationSettings/Status/Inputs` | `src/engine/renderModule/backends/interface/frameGenerationInterface.h:L8-L38` | Настройки, статус, входы |
| `FrameGenerationInterface` | `src/engine/renderModule/backends/interface/frameGenerationInterface.h:L42-L56` | Контракт (добавлен `waitForFrame(id)`) |
| `ValidateFrameGenerationInputs` | `src/engine/renderModule/backends/interface/frameGenerationInterface.h:L57-L72` | Проверка входов |
| `prepareFrameGeneration` / `dispatchFrameGeneration` | `src/engine/renderModule/backends/frameGeneration.cpp:L5-L54`, `:L55-L69` | Оркестрация |
| `RenderGraphPipeline::prepareUpscaler` | `src/engine/renderModule/gameRenderer.cpp:L2762-L2834` | Создание апскейлера |
| `DriverVk::createUpscaler` | `src/engine/renderModule/backends/vk/upscalerVk.cpp:L118-L133` | Фабрика (VK) |
| `DriverDx12::createUpscaler` | `src/engine/renderModule/backends/dx12/upscalerDx12.cpp:L81-L93` | Фабрика (DX12) |

## 4. UpscalerInterface

### 4.1 Контракт

Методы: `capabilities()`, `renderSize(display, quality)`, `configure(render, display, quality)`, `jitter(frame, render, display)`, `dispatch(inputs)` (`src/engine/renderModule/backends/interface/upscalerInterface.h:L54-L62`). Поток вызовов: `renderSize` отвечает SDK-размером внутреннего разрешения для выбранного качества; `configure` создаёт контекст SDK; `jitter` выдаёт субпиксельный сдвиг камеры; `dispatch` запускает апскейл.

`UpscaleFrameInputs` содержит текстуры `Color`, `Depth`, `MotionVectors`, `Output` (обязательные), `Exposure`, `Reactive`, `Transparency` (опциональные), размеры `RenderSize`/`DisplaySize`, `Jitter`, `Near/Far/VerticalFov`, `DeltaMilliseconds`, `PreExposure`, `Sharpness`, `Reset`. Комментарий в заголовке фиксирует конвенцию векторов движения: текстура хранит **разность UV текущего и предыдущего кадра без jitter, Y вниз**; провайдер сам преобразует в «предыдущий минус текущий» в пикселях рендера (`:L41-L43`).

```cpp
// src/engine/renderModule/backends/interface/upscalerInterface.h:L64-L70
inline MATH::Vector2f UpscalerHaltonJitter(uint64_t frame, unsigned phases) {
    auto halton=[](unsigned index,unsigned base) {
        float f=1,r=0; while(index) { f/=base;r+=f*(index%base);index/=base; } return r;
    };
    auto index=static_cast<unsigned>(frame%std::max(1u,phases))+1;
    return {halton(index,2)-0.5f,halton(index,3)-0.5f};
}
```

!!! abstract "Теория"
    Последовательность Хэлтона по основаниям 2 и 3 равномерно покрывает единичный квадрат; radical inverse \( \Phi_b(i)=\sum_k d_k b^{-k-1} \), где \( d_k \) - цифры индекса \( i \) в системе счисления \( b \). Источник: J. H. Halton, «On the efficiency of certain quasi-random sequences of points in evaluating multi-dimensional integrals», Numerische Mathematik, 1960. Подробности временного накопления: урок [TAA](../../course/c3-shading/taa.md).

`ValidateUpscaleInputs` отвергает: совпадение `Color` и `Output`, отсутствие текстур, `DisplaySize < RenderSize`, неконечные/неположительные `Near/Far/VerticalFov/PreExposure`, `Sharpness` вне [0,1] (`:L71-L81`).

### 4.2 Реализации

| Технология | Путь | Условие сборки |
|---|---|---|
| DLSS через Streamline | `CreateStreamlineUpscaler` в `createUpscaler` | `IKIGAI_USE_STREAMLINE` (`src/engine/renderModule/backends/vk/upscalerVk.cpp:L119-L120`; DX12: `src/engine/renderModule/backends/dx12/upscalerDx12.cpp:L82-L83`) |
| DLSS через NGX (без Streamline) | `DlssUpscaler`, общая часть `dlssUpscalerCommon.h` | `IKIGAI_USE_DLSS` и не `IKIGAI_USE_STREAMLINE` |
| FSR через FFX API | `FsrUpscaler`, общая часть `fsrUpscalerCommon.h` | `IKIGAI_USE_FSR`; Vulkan: `_WIN32` |

FSR загружает функции `ffxCreateContext`, `ffxQuery`, `ffxDispatch` из динамической библиотеки (`src/engine/renderModule/backends/fsrUpscalerCommon.h:L8-L10`), размер рендера получает запросом `ffxQueryDescUpscaleGetRenderResolutionFromQualityMode` (`:L60`), фазы jitter - запросом `GetJitterPhaseCount`, смещение - `GetJitterOffset` (`:L99-L119`). В Vulkan дескриптор бэкенда FFX - `ffxCreateBackendVKDesc` (`src/engine/renderModule/backends/vk/upscalerVk.cpp:L59`). **Jitter: SDK выдаёт его только для FSR.** Для DLSS (и NGX, и Streamline) SDK смещение не предоставляет: движок сам строит последовательность Хэлтона через `UpscalerHaltonJitter` с числом фаз `max(8, ceil(8 * ratio^2))` для NGX, где `ratio` - отношение ширин display и render (`src/engine/renderModule/backends/dlssUpscalerCommon.h:L111-L114`), и `max(8, floor(8 * площадь_display / площадь_render))` для Streamline (`src/engine/renderModule/backends/streamlineRuntime.cpp:L300-L302`). FSR запрашивает число фаз и смещение у FFX API (`src/engine/renderModule/backends/fsrUpscalerCommon.h:L99-L119`).

Перед и после dispatch Vulkan-провайдер вставляет полный барьер `ALL_COMMANDS` (`upscaleBarrier`, `src/engine/renderModule/backends/vk/upscalerVk.cpp:L31-L37`), деактивирует dynamic rendering (`beginUpscaler`, `:L38-L42`) и переводит текстуры в `eGeneral` для записи или `eShaderReadOnlyOptimal` для чтения (`upscaleTexture`, `:L52-L57`). После правок Vulkan-пути добавлено `pinUpscalerContext`: контекст SDK кладётся в `mRayTracingFrameResources`, то есть живёт, пока кадр не завершится на GPU (`:L48-L50`). Это нужно для pipelined-режима, где GPU исполняет кадр после возврата `submitAsync`.

!!! warning "Не подтверждено"
    Точные версии SDK и требования к GPU для DLSS/FSR в этом разборе не сверялись; они определяются сторонними библиотеками.

## 5. Стадия UPSCALE в GameRenderer

1. `prepareUpscaler` вызывается каждый кадр до `resize`: проверяет `Sharpness` в [0,1], требует **не более одной** включённой стадии `UPSCALE`; при смене технологии или качества сбрасывает апскейлер и историю (`src/engine/renderModule/gameRenderer.cpp:L2762-L2793`).
2. Для `AUTO` сначала создаётся DLSS, при `UnsupportedUpscaler` - FSR (`:L2802-L2812`). Размер рендера берётся из `renderSize(display, quality)` и проверяется на диапазон (`:L2814-L2819`). Исключение `UnsupportedUpscaler` переводит в состояние «сбой» (`mUpscalerFailed`), логирует `UPSCALER_FALLBACK` и, если у стадии `Unsupported == "ERROR"`, пробрасывается (`:L2822-L2831`).
3. Jitter: если апскейлер активен, `mJitter = mUpscaler->jitter(...)` (источник зависит от технологии, см. раздел 4.2: SDK у FSR, собственный Хэлтон у DLSS), jitter сразу вносится в матрицу проекции (знак Y зависит от OpenGL); без апскейлера при включённой стадии `TAA` используется собственная 8-фазная последовательность Хэлтона (`src/engine/renderModule/gameRenderer.cpp:L701-L729`). В pipelined-режиме `setTemporalCamera` драйверу записывается лямбдой в поток команд, чтобы SDK видел камеру кадра в порядке воспроизведения (`:L951-L956`).
4. При исполнении стадии формируется `UpscaleFrameInputs` по именам `Bindings` (`Color`, `Depth`, `MotionVectors`, `Output`; необязательные `Exposure`, `Reactive`, `Transparency`); `Reset = temporalCamera.Reset` (`src/engine/renderModule/gameRenderer.cpp:L1291-L1321`). Сам `dispatch` апскейлера не вызывается напрямую: он записывается лямбдой `execute(...)`, затем `render->flush()` воспроизводит его сразу, а исключение SDK переносится обратно и пробрасывается (`:L1323-L1338`) - так нативные команды SDK идут после графа производителей входов. После успешного `dispatch` история помечается валидной; при `UnsupportedUpscaler` и политике `BYPASS` стадия рисует запасной материал (`:L1341-L1361`).

Валидация JSON на загрузке: `UPSCALE` должна выполняться раз в кадр, иметь `Material` и `FrameBuffer` для запасного пути, выход - `DISPLAY` storage-текстура полного размера дисплея (`:L3141-L3168`). Пример стадии в `assets_packs/presentation/renderPipeline/migrated-upscale.json:L1305-L1328`:

```json
{
  "Name": "Upscale",
  "Draw": "UPSCALE",
  "Material": "/materials/render/portable/copy.mat",
  "FrameBuffer": "Upscaled",
  "Unsupported": "BYPASS",
  "Bindings": {
    "Color": "History",
    "Depth": "Depth",
    "MotionVectors": "UpscaleVelocity",
    "Reactive": "UpscaleReactive"
  }
}
```

(Фрагмент сокращён: пропущены `Uniforms`, `ClearColor`, `Reads`, `Writes`; полный блок по указанному пути.)

## 6. FrameGenerationInterface и оркестрация

### 6.1 Контракт и входы

Методы: `configure(settings, render, display)`, `prepare(inputs)`, `suspend()`, `waitForPresents()`, `afterPresent()`, `status()`, `composesUI()` (`src/engine/renderModule/backends/interface/frameGenerationInterface.h:L42-L56`; `waitForFrame(id)` по умолчанию вызывает `waitForPresents()`, DX12 использует его для ожидания generated frame слота). `FrameGenerationInputs` содержит `Color`, `Depth`, `MotionVectors`, `UI`, размеры, `Jitter` и `PreviousJitter`, матрицы `View/Projection/PreviousViewProjection`, вектора камеры, `Near/Far/VerticalFov`, `DeltaMilliseconds`, `RealFrameId`, `Reset` (`:L28-L38`).

`ValidateFrameGenerationInputs` требует: все четыре текстуры; `Color` и `UI` размером с дисплей, `Depth` и `MotionVectors` размером рендера; форматы `RGBA_INT` (SDR RGBA8) для сцены и UI, `DEPTH32_FLOAT`, `RG_FLOAT`; конечные положительные параметры камеры. Нарушение - `UnsupportedFrameGeneration` (`:L57-L72`).

### 6.2 Оркестрация `prepareFrameGeneration`

```mermaid
sequenceDiagram
    autonumber
    participant GR as GameRenderer
    participant D as DriverInterface
    participant F as FrameGenerationInterface
    GR->>D: prepareFrameGeneration(fgStageEnabled, render, display)
    D->>D: проверка multiplier in [2,6]
    alt технология AUTO
        D->>F: createFrameGeneration(DLSS) + configure
        D-->>D: UnsupportedFrameGeneration
        D->>F: createFrameGeneration(FSR)
    end
    D->>F: configure(...)
    D-->>GR: mFrameGenerationStatus
    GR->>D: dispatchFrameGeneration(inputs)
    D->>F: prepare(inputs)
```

Логика (`src/engine/renderModule/backends/frameGeneration.cpp:L5-L54`): множитель вне [2,6] - исключение; если в пайплайне нет включённой стадии `FRAME_GENERATION`, технология принудительно `OFF` и в статус пишется причина «Pipeline has no enabled FRAME_GENERATION stage»; смена настроек сбрасывает объект и флаг сбоя; для `AUTO` порядок - DLSS, затем FSR; `UnsupportedFrameGeneration` ставит `mFrameGenerationFailed`, пишет причину в статус и в `std::cerr` строку `FRAMEGEN_FALLBACK`. `dispatchFrameGeneration` валидирует входы и вызывает `prepare(stageFrameGenerationInputs(inputs))` (виртуальный хук драйвера для подготовки входов под SDK); при ошибке вызывает `suspend()` и тоже логирует `FRAMEGEN_FALLBACK` (`:L55-L69`).

`FSR FG` на DX12 поддерживает только множитель 2: `configure` бросает `UnsupportedFrameGeneration("FSR FG supports x2 in this SDK")` (`src/engine/renderModule/backends/dx12/frameGenerationDx12.cpp:L134`).

### 6.3 Стадия FRAME_GENERATION

Создаётся один раз и **только в основном покадровом списке** стадий; не пишет в framebuffer и не имеет материала (`src/engine/renderModule/gameRenderer.cpp:L2114-L2179`, `:L3119-L3129`). `GameRenderer` считает активные стадии и бросает ошибку при более чем одной (`:L671-L678`). Исполнение собирает `FrameGenerationInputs` из `Bindings` (`Color`, `UI`, `Depth`, `MotionVectors`), камеры и `temporalCamera`, сначала делает `render->flush()` (команды SDK должны идти после производителей графа) и вызывает `dispatchFrameGeneration` (`:L1250-L1286`). При `Unsupported == "ERROR"` и непустой причине бросается `UnsupportedFrameGeneration` (`:L1285-L1287`). Пример: `assets_packs/presentation/renderPipeline/migrated-frame-generation.json:L1681-L1690` (`PresentationSink: true`, `Unsupported: BYPASS`, привязки `PresentScene`, `Depth`, `FrameGenMotion`, `UiOverlay`).

После FG-презентации драйвер ждёт `waitForPresents()` и вызывает `afterPresent()` (Vulkan: `src/engine/renderModule/backends/vk/driverVk.cpp:L3246-L3250` в `finishPresent`; DX12: `afterPresent` в `presentFrame`, `src/engine/renderModule/backends/dx12/driverDx12.cpp:L1315-L1319`, и `waitForPresents` в `finishPresent`, `:L1347-L1352`). В pipelined-режиме Vulkan при активной frame generation ждёт последний токен перед следующей записью (`src/engine/renderModule/backends/vk/driverVk.cpp:L3231-L3238`), а DX12 ждёт generated frame слота (`src/engine/renderModule/backends/dx12/driverDx12.cpp:L1334-L1338`)..

## 7. Конфигурация и сборка

### 7.1 Флаги сборки

Флаги определены в `utils/environment/render_sdk_options.py` и подключаются в `run_vs.py` (корень репозитория, `add_render_sdk_arguments` на `L502`; `cmake_flags` объявлен в `utils/environment/render_sdk_options.py:L51-L58`):

| Флаг CLI | CMake | Назначение |
|---|---|---|
| `--dlss-sr` | `USE_DLSS` | DLSS Super Resolution |
| `--fsr-sr` | `USE_FSR` | FSR Super Resolution |
| `--dlss-fg` | `USE_DLSS_FRAME_GENERATION`, `USE_STREAMLINE` | DLSS FG/MFG (включает Streamline) |
| `--fsr-fg` | `USE_FSR_FRAME_GENERATION` | FSR FG |

Ограничения валидатора: только `-p win`, архитектура `x64`, включён Vulkan и/или DX12 (`utils/environment/render_sdk_options.py:L28-L36`). Streamline включается ровно когда `dlss_fg`, если не задано явно (`:L24-L26`). SDK для установки выбираются `sdk_names` (`:L38-L49`). В коде бэкендов флаги видны как макросы `IKIGAI_USE_DLSS`, `IKIGAI_USE_FSR`, `IKIGAI_USE_STREAMLINE`, `IKIGAI_USE_FSR_FRAME_GENERATION`, `IKIGAI_USE_DLSS_FRAME_GENERATION`.

### 7.2 Рантайм-настройки

JSON-ключи `UpscalerSettings`: `technology` (`OFF/FSR/DLSS/AUTO`), `quality` (`QUALITY/BALANCED/PERFORMANCE`), `sharpness` (`src/engine/renderModule/backends/interface/upscalerInterface.h:L16-L28`). Для frame generation: `technology`, `multiplier` (по умолчанию 2), `vsync` (`src/engine/renderModule/backends/interface/frameGenerationInterface.h:L9-L19`). CLI-переопределения применяются в `ResolveRenderBackend` в порядке `execution, presentMode, frameGeneration, multiplier, upscaler, quality, pipeline, backend` (`src/engine/renderModule/backends/driverFactory.cpp:L215-L290`).

## 8. Ограничения и типичные ошибки

- **Запрет апскейлера и frame generation в pipelined-режиме снят.** `ResolveRenderBackend` больше не бросает `Pipelined rendering requires frame generation and upscaling disabled`; последним удалены проверки `Pipelined frame generation/upscaling requires DirectX 12` (коммит `Fix render barriers and dlss on vk`). Комбинация `PIPELINED` + DLSS/FSR работает и на Vulkan: SDK-вызовы идут через поток команд (`src/engine/renderModule/gameRenderer.cpp:L951-L956`, `:L1323-L1338`), Streamline сверяет `RealFrameId` и в pipelined-режиме на обеих API (`src/engine/renderModule/backends/streamlineRuntime.cpp:L157`), Vulkan при завершении ждёт токен (`src/engine/renderModule/backends/vk/streamlineVk.cpp`), а контекст апскейлера закрепляется до завершения кадра (`pinUpscalerContext`). Что остаётся ограничением: `THREADED/PIPELINED` только Windows (`src/engine/renderModule/backends/driverFactory.cpp:L282-L286`).
- При активном апскейлере стадии с именами `TAA` и `fxaa` пропускаются (`src/engine/renderModule/gameRenderer.cpp:L1009`): апскейлер заменяет собственный TAA. Environment-пайплайны используют не обычный `taa`, а материал `environmentTaa.mat` с шейдером `environmentTaa.glsl`: он не накапливает историю на пикселях неба (`depth >= 0.999999`), отбрасывает историю при расхождении глубины и ослабляет её по маске `Reactive` (погода) (`assets/engine/shaders/render/lib/environmentTaa.glsl:L23-L42`; материал `assets_packs/environment/materials/render/portable/environmentTaa.mat`).
- Только Windows, Vulkan и DX12; для OpenGL базовая реализация бросает `UnsupportedUpscaler` (`src/engine/renderModule/backends/interface/driverInterface.h:L336-L338`).
- Стадия должна присутствовать в пайплайне, иначе технология молча (с логом `UPSCALER_FALLBACK`) выключается (`src/engine/renderModule/gameRenderer.cpp:L2789-L2797`).
- Размеры текстур FG строго проверяются, иначе откат с `FRAMEGEN_FALLBACK`.
- После `mUpscalerFailed` повторная попытка создаётся только при смене настроек (`:L2783-L2791`).

!!! info "Вывод"
    Политика отката «логируй и продолжай» прячет проблемы SDK от пользователя: убедитесь по строкам `UPSCALER_FALLBACK` и `FRAMEGEN_FALLBACK`, что выбранная технология реально активна.

## 9. Связанные уроки курса

- [TAA](../../course/c3-shading/taa.md)
- [Кадры в полёте](../../course/c2-gpu/frames-in-flight.md)
