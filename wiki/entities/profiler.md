---
type: entity
title: Профилировщик, логгер и таймер
tags: [foundation, suspected-defect, open-question]
created: 2026-11-08
updated: 2026-11-23
sources: [raw/research/02-utils-math-reflection-profiler.md]
verified_at: 3d53a5a6
---

# Профилировщик, логгер и таймер

Проверено по коду на коммите 3d53a5a6. Подробная страница: `handbook/engine/foundation/profiling.md`.

## Факты

- CPU: `ProfilerSpy` ставит `steady_clock::now()` и зовёт `Profiler::IncreaseLevel`; деструктор - `Save`, затем `DecreaseLevel`: `src/engine/profilerModule/profilerSpy.cpp:L6-L18`.
- Один глобальный `__SAVE_MUTEX` на вход, выход и сохранение; копия имени на шпион: `src/engine/profilerModule/profiler.cpp:L120-L141`, `:L160-L177`.
- `Save` накапливает время и число вызовов по имени, добавляет `Node{name, mStart, duration, level}` в вектор потока: `src/engine/profilerModule/profiler.cpp:L120-L141`.
- История отчётов - кольцо на 256 записей: `src/engine/profilerModule/profiler.h:L34`, `src/engine/profilerModule/profiler.cpp:L55-L64`. Проценты накопительные от `mLastTime`: `:L26-L48`.
- Макрос `PROFILER_EVENT()` нигде не используется; движок встраивает `IsEnabled() ? make_unique<ProfilerSpy>(...)` (10 мест, например `src/engine/renderModule/gameRenderer.cpp:L632`).
- Окно: гистограмма кадров и flame graph (`PlotFlame` только для первого непустого потока): `src/engine/editorModule/profillerWindow.cpp:L96-L120`.
- GPU: `GpuStageProfiler` (теперь в `renderModule/diagnostics`), пара timestamp-запросов на скоуп, до 2048 пар, 512 стадий, 4096 образцов, задержка чтения 3 кадра: `src/engine/renderModule/diagnostics/gpuStageProfiler.cpp:L15-L18`, `:L147-L202`, `:L204-L257`. Две реализации: GL `glQueryCounter` (`:L27-L43`) и драйверные запросы VK/DX12 (`:L44-L56`).
- `snapshot()`: среднее по всем образцам, медиана и P95 по последним 4096: `src/engine/renderModule/diagnostics/gpuStageProfiler.cpp:L270-L293`.
- Владелец - `GameRenderer::mGpuProfiler` (`src/engine/renderModule/gameRenderer.h:L664`); включение `enableGpuProfiling` (`src/engine/renderModule/gameRenderer.cpp:L2541-L2543`); вывод в консоль `printGpuProfile` (`:L2550-L2559`); в окне редактора не показывается.
- Память: CPU-реестр теперь `MEMORY::AllocationTracker` (`src/engine/utilsModule/memory/allocationTracker.h:L37-L57`, синглтон без `delete`); `MemoryProfiler` - фасад над ним, добавляющий `GpuMemoryProfiler` и `CaptureProcessMemory` (`src/engine/profilerModule/memoryProfiler.h:L22-L66`, `src/engine/profilerModule/processMemory.cpp:L26-L88`); активны только при `IKIGAI_ENABLE_MEMORY_TRACKING` (`cmake/MemoryTracking.cmake:L3`).
- Трассировка: `src/engine/traceModule/trace.h:L3-L52` - макросы `IKIGAI_PROFILE_SCOPE/FRAME/COUNTER/ZONE_*` и `TRACE::setThreadName/isConnected` над Tracy; пустые без `IKIGAI_ENABLE_TRACY` (`cmake/Tracy.cmake:L3-L35`, Tracy v0.14.1, on-demand, localhost). Не связан с `Profiler`/`ProfilerSpy`; около 65 вызовов `IKIGAI_PROFILE_SCOPE` (например `src/engine/coreModule/core/app.cpp:L118`).
- Логгер: каналы с атомарным уровнем, `Log` печатает в деструкторе, если уровень сообщения не ниже уровня канала: `src/engine/utilsModule/log/logger.cpp:L11-L19`, `:L35-L41`. Консольный вывод только при `!NDEBUG`: `:L121-L122`.
- Таймер: `getDeltaTime = min(dt, 0.1) * scale`, фиксированный шаг 1/50: `src/engine/utilsModule/time/time.cpp:L15-L17`, `src/engine/utilsModule/time/time.h:L38-L39`.

## Подозрения

- Знак `mStart`: узел получает `mFrameStart - spy.mStart` (неположительно), окно рисует `[start, start+duration]` без компенсации: `src/engine/profilerModule/profiler.cpp:L138`, `src/engine/editorModule/profillerWindow.cpp:L21-L27`. Вложенные бары выходят за границы родителя (алгебра в handbook).
- Вызовов `Profiler::Update`/`UpdateEnd` и создания `Profiler` в `src/` и `testModule/` не найдено; тогда история пуста, а `__WORKING_THREADS_CALLS` растёт без очистки: `src/engine/profilerModule/profiler.cpp:L101-L118`.
- `~ProfilerSpy` может бросить `logic_error` из `DecreaseLevel`, если `ClearHistory` очистила уровни при живом шпионе: `src/engine/profilerModule/profiler.cpp:L88-L99`, `:L171-L177`.
- Уровень канала по умолчанию `Critic` и нигде не понижается: `src/engine/utilsModule/log/logger.h:L188`; `LOG_INFO/WARNING/ERROR` тогда подавлены (например `src/engine/coreModule/core/core.cpp:L349-L351`).

## Поправки к отчёту

- `Save` находится в `src/engine/profilerModule/profiler.cpp:L120-L141` (отчёт: ~118-140).
- Отчёт просил проверить компенсацию знака `mStart` в `src/engine/editorModule/profillerWindow.cpp:L21-L30`: компенсации нет (`src/engine/editorModule/profillerWindow.cpp:L21-L27`).
- Отчёт не знал, что GPU-профилировщик не отображается в редакторе и что `Update`/`UpdateEnd` никто не вызывает.
- Замечание отчёта о процентах верно, но это следствие накопительной модели (`__ELPASED_HISTORY` не очищается каждый кадр).
- `captureSnapshot` и `CaptureProcessMemory` возвращают данные только при `IKIGAI_ENABLE_MEMORY_TRACKING`.

## История изменений

- `GpuStageProfiler` перенесён из `profilerModule` в `renderModule/diagnostics` (коммит «Move GPU stage profiling into the renderer»); пространство имён осталось `PROFILER`. Из GPU-стадий исчезли тестовые драйверы в `testModule`.
- Реестр выделений вынесен в `utilsModule/memory/allocationTracker.*` (коммит «Move CPU allocation tracking into the memory module»); `MemoryProfiler` стал фасадом.
- Новый модуль `traceModule` (коммит «Separate tracing from the profiler module») - Tracy-зоны, не зависящие от `Profiler`.
- `Scene::findDrawables`-замер теперь в `SceneRenderData` (`src/engine/renderModule/sceneRenderData.cpp:L990`).
- Подозрения (знак `mStart`, отсутствие вызовов `Update`/`UpdateEnd`, исключение из деструктора, уровень логгера `Critic`) остаются: `profiler.cpp`, `profilerSpy.*` и `logger.*` не менялись.

## Открытые вопросы

- Реальное наблюдение flame graph на экране (подозрение о знаке не проверялось).
- Задаётся ли уровень логгера извне (окружение, Lua): не найдено.
- Связанные страницы: [[app-lifecycle]], [[allocators]], [[spatial-indexes]].
