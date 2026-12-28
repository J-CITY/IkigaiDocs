---
title: Virtual geometry - стриминг страниц
description: Источник страниц и запросы чтения, конечный автомат резидентности, снимки разреза и аренда страниц, пул слотов GPU, политика уточнения и огрубления, обратная связь GPU, бюджеты и несовместимости
verified_at: c5ac025c
lines_synced_from: c5ac025c
---

# Virtual geometry - стриминг страниц

## 1. Назначение и границы

Стриминг позволяет держать на GPU не весь меш, а только корневые страницы (самая грубая геометрия) и те страницы, которые нужны для текущего разреза. Включается на уровне компонента (`StreamPages = true`, файл `.vmesh` v2). Формат страниц и таблица переходов описаны в [куке и формате](virtual-geometry-cook-format.md), общий путь выбора - в [обзоре](virtual-geometry.md).

Главная особенность: стриминг - **отдельный CPU-путь**. Для стримингового ассета нет кластерных буферов GPU (`hasClusterBuffers()` ложно), поэтому GPU-отбор к нему не применяется, а в кадре с хотя бы одним стриминговым экземпляром выбор переводится на CPU целиком (`src/engine/renderModule/virtualGeometry/virtualGeometryRenderer.cpp:L597-L630`). Рисуется он обычным G-buffer-проходом, с одной командой `drawIndexedIndirect` на пару «страница-слот-материал» (`BatchKey::Page`: `src/engine/renderModule/virtualGeometry/virtualGeometryRenderer.h:L287-L295`, отрисовка: `src/engine/renderModule/virtualGeometry/virtualGeometryRenderer.cpp:L1237-L1248`).

!!! info "Вывод"
    «Стриминг» здесь означает: данные грубого уровня лежат на GPU всегда, подгрузка более тонких уровней идёт по запросу и без блокировок. Это не виртуальная память с тайлами: слоты пула - фиксированные пары буферов вершин и индексов (раздел 4.4).

## 2. Место в архитектуре

```mermaid
flowchart TD
    asset["VirtualMeshAsset (streamsPages)"] --> src["VirtualMeshPageSource<br/>метаданные + RangeFile"]
    sel["select() — выбор разреза<br/>(CPU, по экземпляру и виду)"] --> res["VirtualGeometryResidency<br/>автомат страниц, снимки разреза"]
    res -->|ticket| req["VirtualMeshPageRequests<br/>2 рабочих потока"]
    req --> src
    req -->|VMeshPageData| ready["mReady (очередь загрузок)"]
    ready --> pool["VirtualMeshGpuPagePool<br/>64 слота"]
    pool -->|lease| cut["VirtualGeometryStreamCut"]
    fb["VirtualGeometryPageFeedback<br/>(GPU, опц.)"] -.->|приоритеты| sel
    cut --> draw["Батчи по страницам → drawIndexedIndirect"]
```

Владелец - `VirtualGeometryStreaming` (`src/engine/renderModule/virtualGeometry/virtualGeometryStreaming.h:L57-L92`), создаётся лениво при первом стриминговом экземпляре; при ошибке инициализации печатается `VG_STREAM_INIT_FAILED`, экземпляры уходят на fallback (`src/engine/renderModule/virtualGeometry/virtualGeometryRenderer.cpp:L608-L627`). Всё работает на потоке-владельце рендера; рабочие потоки только читают неизменяемые источники (`src/engine/renderModule/virtualGeometry/virtualMeshPageRequests.h:L51-L52`).

## 3. Основные типы

| Тип | Файл:строки | Роль |
|---|---|---|
| `VirtualMeshPageSource` | `src/engine/virtualGeometryModule/runtime/virtualMeshPageSource.cpp:L33-L64` | Открытие `.vmesh` v2, метаданные, `readPage`, `readResident` |
| `VirtualMeshPageRequests` | `src/engine/renderModule/virtualGeometry/virtualMeshPageRequests.h:L53-L83` | Ограниченный пул чтения |
| `VirtualGeometryResidency` | `src/engine/virtualGeometryModule/runtime/virtualGeometryResidency.h:L26-L108` | Автомат страниц, снимки разреза |
| `VirtualMeshGpuPagePool` | `src/engine/renderModule/virtualGeometry/virtualMeshGpuPagePool.h:L39-L105` | Слоты GPU, загрузка, аренда |
| `VirtualGeometryPageFeedback` | `src/engine/renderModule/virtualGeometry/virtualGeometryPageFeedback.h:L24-L90` | Оценка приоритетов уточнения на GPU |
| `VirtualGeometryStreaming` | `src/engine/renderModule/virtualGeometry/virtualGeometryStreaming.cpp:L58-L598` | Связывает всё: `beginFrame`, `select` |
| `Context` | `src/engine/renderModule/virtualGeometry/virtualGeometryStreaming.cpp:L14-L56` | Состояние ассета: резидентность, страницы, снимки по видам |
| `VirtualGeometryStreamingSettings` | `src/engine/renderModule/virtualGeometry/virtualGeometryStreaming.h:L32-L51` | Бюджеты и параметры |

## 4. Потоки данных и последовательности вызовов

### 4.1 Источник страниц и запросы

`VirtualMeshPageSource::Open` читает заголовок, затем весь префикс метаданных (до 256 МиБ), проверяет контрольную сумму и все таблицы, а страницы больше `VMeshMaxPageBytes` отвергает (`src/engine/virtualGeometryModule/runtime/virtualMeshPageSource.cpp:L33-L50`). `readPage` читает диапазон байт через `RangeFile` и проверяет размер и контрольную сумму страницы (`src/engine/virtualGeometryModule/runtime/virtualMeshPageSource.cpp:L54-L60`, `src/engine/virtualGeometryModule/format/vmeshIO.cpp:L537-L555`).

`VirtualMeshPageRequests` - ограниченная очередь заданий в `ThreadPoolExecutor`. По умолчанию 2 рабочих потока, максимум 64 запроса, 16 МиБ резервирования буферов (`src/engine/renderModule/virtualGeometry/virtualMeshPageRequests.h:L22-L38`); допускается до 8 потоков и 4096 запросов (`src/engine/renderModule/virtualGeometry/virtualMeshPageRequests.cpp:L14-L15`). Допуск запроса `trySubmit` (`:L64-L105`): дубликат тикета отвергается; при переполнении `MaxRequests` - `RequestLimit`; под страницу резервируется **вдвое больше** её размера (закодированный диапазон и декодированные массивы живут одновременно), и запрос отвергается, если размер страницы больше половины свободного бюджета (`:L77-L83`). Отмена - через `std::stop_source` для тикета или целого поколения ассета (`:L107-L120`). Результаты забираются без ожидания `tryTake` (`:L122-L134`).

Тикет - тройка `(AssetGeneration, Attempt, Page)`; он однозначно привязывает результат к конкретной попытке чтения страницы и конкретному поколению ассета (`virtualGeometryResidency.h:L35-L40`).

### 4.2 Автомат резидентности

```mermaid
stateDiagram-v2
    [*] --> Missing
    Missing --> Request: queue (есть слот запросов и бюджет байт)
    Request --> Reading: takeRequests
    Reading --> Upload: finishRead(Ready)
    Reading --> Missing: finishRead(Cancelled)
    Reading --> Error: finishRead(Failed)
    Upload --> Resident: collect, загрузка завершена на GPU
    Upload --> Missing: cancelUpload (до отправки)
    Upload --> Error: collect, загрузка не удалась
    Resident --> Retire: retire (нет читателей, не корень)
    Retire --> Missing: collect, последний читатель завершён
    Error --> Request: повторный запрос
```

Реализация: `src/engine/virtualGeometryModule/runtime/virtualGeometryResidency.cpp:L70-L183`. Ключевые правила:

- **Корни закреплены** (`Pinned`) и резервируются заранее: если суммарный размер корневых страниц превышает `PageBytes` бюджета, `rootFits = false` и ассет не стримится (`:L38-L58`). Корни получают первые слоты запросов (`takeRequests`, `:L95-L108`). Необязательные страницы допускаются, только когда запрошены все корневые (`request`: `page.Pinned || mNextRoot == mRootPages.size()`, `:L70-L73`).
- **Бюджет**: запрос оплачивается размером страницы (корни - 0, они уже зарезервированы) и ограничен числом одновременных запросов (`queue`, `:L75-L93`).
- **Токены завершения GPU**: `finishUpload` фиксирует номер отправки, а `collect(completedSubmission)` переводит страницу в `Resident` только когда GPU завершил эту отправку (`:L143-L171`). Освобождение (`Retire → Missing`) ждёт `LastReader <= completed`, то есть пока не закончил работу последний кадр, читавший страницу.
- **Аренда страницы**: резидентная страница владеет `PageLease`; `retire` разрешён только когда счётчик владельцев равен 1, то есть ни один снимок разреза эту страницу не держит (`:L283-L290`).

### 4.3 Снимки разреза и переходы

Разрез (`Cut`) - неизменяемый отсортированный список кластеров плюс список страниц и аренды этих страниц (`virtualGeometryResidency.h:L42-L55`). `makeCut` возвращает пусто, если какая-либо страница не `Resident` (`virtualGeometryResidency.cpp:L194-L216`). Начальный разрез - корни: `rootCut()` (`:L185-L192`).

`changeCut(source, transitions, Refine|Coarsen)` атомарно заменяет грубую сторону перехода на тонкую (или обратно): строит множества «удаляемых» и «добавляемых» кластеров, проверяет, что внутренние рёбра единственны (каждый кластер удаляется/добавляется не более раза, удаляемое действительно в разрезе, добавляемое - нет), и создаёт новый снимок (`:L218-L270`). При любом нарушении возвращается исходный снимок. Так разрез остаётся допустимым (нет дыр и перекрытий).

Снимки хранятся в `Context::ViewCuts` по паре `(instanceId, viewId)`; снимок живёт 2 кадра без обращения (`virtualGeometryStreaming.cpp:L152-L155`). Снимки, записанные в кадр, хранятся в `ReadingCuts` до тех пор, пока GPU не завершит соответствующую отправку: это не даёт вытеснить страницы, пока они читаются (`:L110-L121`, `:L593`).

### 4.4 Пул страниц GPU

Пул - `SlotCount` слотов (по умолчанию 64), каждый - отдельная пара `VertexBuffer` + `IndexBuffer` ёмкостью `MaxPageBytes` (64 КиБ): вершин `MaxPageBytes / 28`, индексов `MaxPageBytes / 4` (`src/engine/renderModule/virtualGeometry/virtualMeshGpuPagePool.h:L21-L25`, `src/engine/renderModule/virtualGeometry/virtualMeshGpuPagePool.cpp:L95-L108`). Состояния слота: `Free, Uploading, Ready, Failed, Retiring`. Загрузка `recordUpload` выбирает первый свободный слот и записывает в очередь рендера команду `vertices->setData(...)`, `indices->setData(...)` (`:L112-L157`) - это обычное обновление буфера на потоке рендера, а не отдельная очередь копирования. Читатель получает `Lease` (`acquire`, `:L190-L194`), перед записью отрисовки вызывает `markRead`, привязывающий слот к квитанции отправки, чтобы слот не использовался повторно, пока GPU его читает (`:L196-L215`).

!!! info "Вывод"
    Пул - **аллокатор слотов с токенами завершения**, а не виртуальная память: страница любого размера занимает слот целиком (ёмкость слота по умолчанию 64 КиБ), а страница размером больше слота вообще не может быть загружена (`fitsPage`, `virtualGeometryStreaming.cpp:L288-L291`).

### 4.5 Покадровый цикл `beginFrame` и `select`

```mermaid
sequenceDiagram
    autonumber
    participant R as VirtualGeometryRenderer
    participant S as VirtualGeometryStreaming
    participant Q as PageRequests
    participant P as GpuPagePool
    participant E as Residency
    R->>S: beginFrame(frame)
    S->>S: опрос обратной связи (если GpuFeedback)
    S->>P: collect; завершить загрузки, retire устаревших
    S->>E: collect(mCompleted); вытеснение: LastUsed+2 < frame
    S->>Q: tryTake готовых; mReady
    S->>P: recordUpload (по бюджету MaxUploadBytesPerFrame)
    R->>S: select(asset, transform, view, threshold)
    S->>E: request корней; снимок корневого/текущего разреза
    S->>S: coarsen? refine по приоритету
    S->>E: takeRequests
    S->>Q: trySubmit (MaxReadBytesPerFrame, staging)
    S-->>R: StreamCut (разрез + аренды страниц)
```

`beginFrame` (`virtualGeometryStreaming.cpp:L82-L280`): сбрасывает покадровые счётчики; опрашивает обратную связь; собирает завершённые загрузки; для каждого ассета отправляет `finishUpload`, вызывает `collect`, помечает неудавшиеся корни (`failRoots` отменяет запросы поколения и освобождает страницы), **удаляет устаревшие снимки** (не виденные более 2 кадров) и **вытесняет страницы**: страница возвращается в пул, если `LastUsed + 2 < frame` и `Residency.retire` успешен (`:L146-L164`); забирает завершённые чтения; перекладывает в пул готовые полезные нагрузки, пока не исчерпан `MaxUploadBytesPerFrame`; при «давлении корней» (`mRootPressure`, идёт установка корневого разреза) необязательные готовые данные отбрасываются, чтобы не отнимать staging у корней (`:L233-L276`).

!!! info "Вывод"
    Политика вытеснения - **возраст кадра, а не LRU**: страница уходит, когда ни один снимок разреза её не держит и она не использовалась 3 кадра. Из-за этого страницы, нужные «на секунду отвернувшейся» камере, могут быть выброшены и подгружены снова; приоритетов вытеснения или учёта стоимости перезагрузки в коде нет.

`select` (`:L282-L598`) делает следующее:

1. Первый вызов для ассета создаёт `Context`: проверяется, что каждая корневая страница помещается в слот и в бюджеты (`fitsPage`), а число корневых слотов не превышает свободные слоты пула (`mSettings.Pool.SlotCount - mRootSlots`); иначе ассет получает fallback (`:L292-L325`). Бюджет резидентности вычисляется как `SlotCount * MaxPageBytes` (по умолчанию 4 МиБ) и `Requests.MaxRequests` одновременных запросов (`:L322-L323`).
2. Запрашиваются все корневые страницы (`:L335-L343`).
3. **Огрубление:** для каждого перехода, у которого вся грубая сторона имеет `proj(Error) <= threshold`, а вся тонкая сторона уже в текущем разрезе, снимок вида **сбрасывается целиком** до корневого разреза (`:L346-L367`). Это не инкрементальное огрубление, а сброс; следующий проход `visitFrontier` перестроит разрез из резидентных страниц, поскольку обход идёт в порядке убывания id переходов и один кадр может провести цепочку уточнений (`:L479-L515`).
4. **Уточнение:** для переходов, у которых грубая сторона в разрезе, CPU считает приоритет - максимальное превышение `proj(Error) - threshold` по кластерам грубой стороны (`priority`, `:L420-L430`). Если тонкая сторона целиком резидентна, `changeCut(..., Refine)` применяется сразу (`:L500-L502`); если страниц нет, переход попадает в `cpuScores` и затем запрашивается в порядке убывания приоритета (`:L554-L559`); проверка допустимости `fineState` требует, чтобы текущие и новые страницы уместились в свободные слоты (`:L455-L478`).
5. Запросы чтения отдаются очереди: `trySubmit` вызывается, если не превышены `MaxRequests` очереди, staging и `MaxReadBytesPerFrame`; иначе тикет отменяется и страница снова становится `Missing` (`:L564-L579`).
6. Возвращается `VirtualGeometryStreamCut` - снимок плюс аренды страниц; для каждой страницы вызывается `markRead` (`:L583-L597`). Пустой результат означает fallback для экземпляра.

### 4.6 Обратная связь GPU (опционально)

Включается `GpuFeedback`, по умолчанию `false` (`src/engine/renderModule/virtualGeometry/virtualGeometryStreaming.h:L35`). Идея: CPU перечисляет «границу» (кандидатов-переходов, у которых грубая сторона в разрезе и тонкая сторона отсутствует), GPU считает для каждого кандидата превышение ошибки и возвращает приоритеты, а CPU по-прежнему проверяет допустимость и сам управляет вводом-выводом. GPU **не обходит** стриминговую геометрию.

- Шейдер `assets_packs/virtual_geometry/shaders/virtualGeometry/vgPageFeedback.comp.glsl:L25-L49`: для каждой записи (`Bounds`, `Error`, номер кандидата) считает `projected = Error * scale * projection.x` (перспектива: делит на `max(distance, zNear)`), вычитает порог и пишет `atomicMax(floatBitsToUint(projected))` в слот кандидата - неотрицательные float сортируются как их битовые представления, поэтому максимум по битам даёт максимум по значению.
- Ограничения: до 4096 кандидатов и 16384 «грубых» кластеров (`src/engine/renderModule/virtualGeometry/virtualGeometryPageFeedback.h:L26-L28`); 4 слота кольца (`RingSize`, `:L26`); результат считывается неблокирующе и принимается, пока он не старше `MaxFeedbackAgeFrames` (4 по умолчанию) (`virtualGeometryStreaming.cpp:L380-L405`).
- Откат на CPU-приоритет при устаревании, потере (`Dropped`), занятости колец (`Busy`), переполнении или неподдерживаемом GPU (`:L516-L553`, `src/engine/renderModule/virtualGeometry/virtualGeometryPageFeedback.cpp:L87-L178`); счётчик `CpuFeedbackFallbacks`. Пока пакет ожидается, необязательные промахи по страницам не запрашиваются (`waitingForFeedback`, `:L407`, `:L491-L495`).

## 5. Жизненный цикл ключевых объектов

- **Поколение ассета.** Каждый `Context` получает уникальное `Generation`; результаты чтения с чужим поколением отбрасываются (`virtualGeometryStreaming.cpp:L203-L218`, `:L319-L323`). Контекст уничтожается, если ассет истёк или не виден более 2 кадров (`:L168-L183`).
- **Страница.** `Missing → … → Resident → Retire → Missing` (раздел 4.2). Повторные ошибки не накапливаются: `Error` допускает новый запрос (`queue` принимает `Missing` и `Error`, `virtualGeometryResidency.cpp:L77`).
- **Корень не вытесняется.** `retire` отвергает закреплённые страницы (`:L285`); ошибка чтения корня переводит весь ассет в `Failed` (`virtualGeometryStreaming.cpp:L92-L107`, `:L141-L145`, `:L222-L224`).

## 6. Практические примеры

Компонент со стримингом:

```json
{
  "VirtualMeshRendererType": "class IKIGAI::ECS::VirtualMeshRenderer",
  "Path": "meshes/dragon.vmesh",
  "StreamPages": true,
  "Materials": ["materials/stone.mat"]
}
```

Структура настроек стриминга (в `VirtualGeometrySettings::Streaming`), сериализуемая serdepp:

```cpp
// src/engine/renderModule/virtualGeometry/virtualGeometryStreaming.h:32-40
struct VirtualGeometryStreamingSettings {
	static constexpr uint64_t DefaultFrameBytes = 4u * 1024u * 1024u;
	static constexpr uint32_t DefaultFeedbackAge = 4;
	bool GpuFeedback = false;
	uint32_t MaxFeedbackAgeFrames = DefaultFeedbackAge;
	uint64_t MaxReadBytesPerFrame = DefaultFrameBytes;
	uint64_t MaxUploadBytesPerFrame = DefaultFrameBytes;
	VirtualMeshGpuPagePoolSettings Pool {};
	VirtualMeshPageRequestSettings Requests {};
```

## 7. Конфигурация

| Параметр | По умолчанию | Ограничения | Источник |
|---|---|---|---|
| `GpuFeedback` | `false` | - | `src/engine/renderModule/virtualGeometry/virtualGeometryStreaming.h:L35` |
| `MaxFeedbackAgeFrames` | 4 | 1..64 | `:L36`, `src/engine/renderModule/virtualGeometry/virtualGeometryRenderer.cpp:L193-L194` |
| `MaxReadBytesPerFrame` | 4 МиБ | > 0 | `src/engine/renderModule/virtualGeometry/virtualGeometryStreaming.h:L33`, `:L37` |
| `MaxUploadBytesPerFrame` | 4 МиБ | > 0 | `:L38` |
| `Pool.SlotCount` | 64 | 1..4096; `2 * SlotCount * MaxPageBytes <= 512 МиБ` | `src/engine/renderModule/virtualGeometry/virtualMeshGpuPagePool.h:L22`, `src/engine/renderModule/virtualGeometry/virtualGeometryRenderer.cpp:L188-L196` |
| `Pool.MaxPageBytes` | 64 КиБ | от `sizeof(VMeshVertex)` до 16 МиБ | `src/engine/renderModule/virtualGeometry/virtualMeshGpuPagePool.h:L23` |
| `Requests.WorkerCount` | 2 | 1..8 | `src/engine/renderModule/virtualGeometry/virtualMeshPageRequests.h:L23`, `.cpp:L14` |
| `Requests.MaxRequests` | 64 | 1..4096 | `:L24`, `.cpp:L15` |
| `Requests.MaxStagingBytes` | 16 МиБ | > 0 | `:L25` |
| Бюджет резидентности (`PageBytes`, `Requests`) | вычисляется: `SlotCount * MaxPageBytes` и `Requests.MaxRequests` | - | `virtualGeometryStreaming.cpp:L322-L323` |

Бюджеты фиксируются на время жизни `VirtualGeometryStreaming`: попытка изменить их после создания бросает `VG streaming budgets are fixed for this renderer lifetime` (`src/engine/renderModule/virtualGeometry/virtualGeometryRenderer.cpp:L234-L245`).

!!! info "Вывод"
    **Физический размер пула не равен бюджету резидентности.** Бюджет `PageBytes` для автомата - `SlotCount * MaxPageBytes` = 64 * 64 КиБ = **4 МиБ** (учитывается размер *страницы*), а выделенная память GPU больше: каждый слот владеет двумя буферами ёмкостью `MaxPageBytes` (вершины `MaxPageBytes / sizeof(VMeshVertex)` и индексы `MaxPageBytes / 4`, `src/engine/renderModule/virtualGeometry/virtualMeshGpuPagePool.cpp:L100-L102`), то есть 2 * 64 * 64 КиБ = **8 МиБ**, независимо от того, насколько страницы заполнены. Ограничение конфигурации `2 * SlotCount * MaxPageBytes <= 512 МиБ` (таблица выше) считает именно физический размер.

!!! info "Вывод"
    Структура `VirtualGeometryResidencyBudget` имеет собственные значения по умолчанию 64 МиБ и 16 запросов (`src/engine/virtualGeometryModule/runtime/virtualGeometryResidency.h:L13-L15`), но `Context` их не использует: он передаёт `SlotCount * MaxPageBytes` и `Requests.MaxRequests` (`virtualGeometryStreaming.cpp:L322-L323`). Эффективный бюджет по умолчанию - 4 МиБ и 64 запроса.

## 8. Ограничения и типичные ошибки

- **Несовместимости** (обзор, раздел 7): visibility buffer (`!asset->streamsPages()`: `src/engine/renderModule/virtualGeometry/virtualGeometryRenderer.cpp:L593`; конфликт настроек компонента: `src/engine/coreModule/ecs/components/virtualMeshRenderer.cpp:L28-L30`), software raster (`src/engine/renderModule/virtualGeometry/virtualGeometryRenderer.cpp:L1082-L1087`), VG-тени (`src/engine/renderModule/virtualGeometry/virtualGeometryShadows.cpp:L64`), `FreezeLod` (`src/engine/renderModule/virtualGeometry/virtualGeometryRenderer.cpp:L598-L603`), GPU-отбор (`src/engine/renderModule/virtualGeometry/virtualGeometryRenderer.cpp:L628-L629`) и пакетный плоский отбор (`src/engine/renderModule/virtualGeometry/virtualGeometryGpuSelection.cpp:L190`). Также `Metal`/`OpenGL`: кластерного пути нет, и все экземпляры рисуются fallback-мешем.
- **Страница обязана помещаться в слот.** `MaxPageBytes` пула должен быть не меньше `PageBytes` кука; иначе ассет откатывается на fallback (`fitsPage`).
- **Корни глобально ограничены слотами.** Сумма корневых слотов всех ассетов не должна превышать `SlotCount` (`virtualGeometryStreaming.cpp:L308`). Большое число различных стриминговых ассетов в кадре не загрузится.
- **Огрубление - сброс разреза.** Каждый сброс заставляет перестраивать разрез из резидентных страниц; если какие-то страницы уже вытеснены, они снова будут запрошены. Дополнительно проверка огрубления перебирает **все** переходы на каждый экземпляр и кадр (`:L352-L360`).
- **Данные не сжаты**, а приоритетов между ассетами при чтении нет: очередь заданий обслуживается в порядке подачи (`takeRequests` каждого контекста по очереди).
- **Совместимость v1**: стриминговая загрузка v1 откатывается на резидентную (`VG_STREAM_RESIDENT_COMPAT`, `src/engine/resourceModule/virtualMeshLoader.cpp:L56-L59`); то же при `UnsupportedBacking` у `RangeFile` (сжатые архивы, платформенные монтирования: `:L64-L68`).

!!! bug "Подозрение"
    `src/engine/renderModule/virtualGeometry/virtualGeometryStreaming.cpp:L352-L363`: условие огрубления выполняется для любого перехода, у которого `proj(Error) <= threshold` по всей грубой стороне и вся тонкая сторона уже в разрезе, и тогда сбрасывается снимок вида целиком (`activeView->Cut.reset()`), а не только этот переход. Если один переход «огрубился», перестраиваются и все остальные уточнения вида из резидентных страниц. Наблюдение по коду без измерений; вердикта нет.

!!! warning "Не подтверждено"
    Поведение под нагрузкой (миссы страниц, дёрганье при сбросе разреза, влияние лимита 4 МиБ на кадр) в этом обзоре не измерялось. Тесты стриминга лежат в `testModule/` и не проверялись.

## 9. Связанные уроки курса

- [Стриминг геометрии](../../course/c5-virtual-geometry/streaming.md) - автомат страницы, неизменяемые разрезы, аренда по токенам завершения.
- [Построение кластерного DAG](../../course/c5-virtual-geometry/cluster-dag-build.md) - откуда берутся переходы (группа → грубая/тонкая стороны).
- [Экранная ошибка и разрез](../../course/c5-virtual-geometry/screen-space-error.md) - приоритет уточнения как превышение ошибки.
- [GPU culling и indirect draw](../../course/c5-virtual-geometry/gpu-culling-indirect.md) - сравнение: резидентный путь против стримингового.
- Wiki: [[virtual-geometry-streaming]], [[vmesh-format]].
