Технический аудит · ветка ecs · реализация и проверка 10 ноября 2026

# Аудит IkigaiEngine

Версия 4. К результатам v3 добавлены отдельный I/O executor для A02, транзакционная публикация и зависимости watcher для A11, opt-in CPU replay overlap для A12. Реализация следует [плану доработок](audit-remediation-plan.md). База — HEAD `400684e` с существовавшими и текущими изменениями в рабочем дереве. Коммиты не создавались. Исходный Desktop-файл версии 2 остаётся историческим источником.

Для выбранных пунктов приведены текущий контракт, проверки и остаток. Остальные замечания версии 2 сохранены и в этом проходе не переаудированы; их старые номера строк приблизительны. Наличие untracked production files требует последующего включения в версионный контроль, но это не разрешение коммитить текущие изменения.

## Статус выбранных доработок

| Пункты | Текущий результат |
| --- | --- |
| A01, A03, A04 | Подтверждённые дефекты пакетов, background task lifecycle и pool identity исправлены и проверены |
| A06 | Last-bound PSO path проверен на DX12/VK; отсутствие DX12 PipelineLibrary в исходном аудите оказалось неверным |
| A10, A14 | Циклы JSON inheritance и выбранные пробелы nested prefab composition исправлены и проверены |
| A02, A11 | Ограниченный I/O executor и транзакционная публикация расширены. Открытие файлов, бюджет finalization, GPU reload и platform-specific проверки перечислены ниже |
| A05, A07, A08, A09 | Внедрены ограниченные GPU-изменения; глобальные barriers, sampler ABI, SDK/FIF matrix и hierarchy/streaming batching остаются |
| A13 | Исправлены lifecycle/startup и idle polling; аллокации и frame-performance требуют следующего измеренного этапа |
| A12 | Opt-in пилот перекрывает подготовку истории трансформаций с replay того же кадра. Перекрытие с симуляцией следующего кадра остаётся открытым |

Выполненные native-проверки v4 перечислены ниже. Дальнейшие задачи — loader-specific preparation и бюджет finalization, explicit buffer/indirect dependencies, SDK/FIF matrix, producer prefix следующего кадра и расширение VG batching. Непроверенные backend/SDK комбинации не включены по умолчанию.

## Закрыто с прошлого аудита

Эти пункты убраны из списка проблем.

**Device-removed / TDR на DX12**DRED breadcrumbs и page fault, `GetDeviceRemovedReason`, проверка `Present`, ожидание fence с таймаутом (`deviceHealthDx12.cpp`). На VK добавлен `VK_EXT_device_fault`; таймауты всех VK-ожиданий не перепроверены.

**Копия компонента «крадёт» WeakPtr**Копия получает свою identity, ControlBlock создаётся лениво через CAS, указатели атомарные, хранилище со стабильными адресами (`weakPtr.cpp:5-30`).

Текущие статусы выбранных пунктов приведены в соответствующих разделах. Новые проверки закрывают выбранные defects ResourcePackManager, task lifecycle/pool identity, JSON inheritance и nested prefab composition. Производительность загрузки, broad GPU barriers, bindless ABI, SDK/FIF compatibility и CPU overlap не считаются автоматически закрытыми.

## Вердикт

Правки заметно продвинули рендер и надёжность: появилась диагностика GPU-сбоев, pipelined-режим, VK pipeline cache, точные image-барьеры, Tracy. Зато главный новый риск — гигиена репозитория: заметная часть нового кода и CMake-файлов не в git, и чистый клон не соберётся. Жизненный цикл tasks, resource publication и prefab composition переработаны; сервисная архитектура и CPU replay overlap остаются отдельными задачами.

### Сильные стороны

- Компилятор рендер-графа с алиасингом и async compute
- Двухфазный HZB-culling кластеров, иерархия, стриминг страниц
- DRED и device fault диагностика, таймауты fence
- Streamline: DLSS / FSR / FG, pipelined-режим на DX12
- VFS с mount, zip и SHA-256; BT с observer aborts
- Work-stealing и JobBatch без найденных дедлоков

### Слабые стороны

- Новый код и cmake-модули не в git — чистый клон не собирается
- Часть dispatch/pass dependencies всё ещё использует глобальный fallback; выбранный image-only compute путь переведён на точный барьер
- Модули — папки + glob + regex; граф include'ов циклический
- Гонка ResourcePackManager устранена. Путь и открытие файла остаются на owner, native `readAllTask` выполняет чтение в ограниченном I/O executor
- CI собирает только Windows

### Готовность к многопоточной нагрузке

Частично

Ядро пула стало лучше (work stealing, JobBatch с «help while waiting»), но `~Future` блокирует, половина систем вне scheduler'а, фоновые задачи получили наблюдаемый terminal result, а часть resource preparation и backend finalization ещё требует ограничений по бюджету.

## Заявленное и реальное

Сверка списка фич из задания с текущим состоянием.

| Заявлено | Реальность |
| --- | --- |
| Модульность «не платим за то, что не используем» | Частично Отключаются только physics2d/3d, Lua, IkigaiScript, network, editor и RT. AI, skeletal, VG, surface, particles и audio собираются всегда. Модули — не CMake targets. |
| 7 платформ | Только Windows CI собирает Windows-рендер (VK/DX12 × Debug/Release). Остальные платформы не проверяются; CMake скопирован 7 раз. |
| Собственная ECS (archetype + sparse) | Только sparse Archetype-путь по-прежнему мёртв: все компоненты регистрируются как Sparse, а дефолт ComponentManager — Archetype. |
| Многопоточка, таски, корутины | Улучшено Work stealing и JobBatch работают. Но половина ECS-систем вызывается вручную, По умолчанию replay синхронный. Opt-in пилот перекрывает подготовку истории трансформаций с replay того же кадра. Native чтение вынесено из frame pool, открытие файла и finalization ещё могут блокировать кадр. |
| Bindless | Частично на DX12 Слоты переиспользуются с generation. Основные table keys уже typed. Ограничение shader-visible sampler heap — 2048; это API ceiling, а не произвольный лимит движка. Остаток и оптимизации — A07. |
| GPU-driven / Nanite-like | Частично Добавлен проверенный opt-in flat resident batching; hierarchy/streaming сохраняют per-asset dispatch и консервативные зависимости. |
| Lumen-like GI | Прототип Лимиты не менялись: 16 карточек, 8 источников, ≤8 SDF-регионов. |
| Визуальное программирование | Отсутствует VisualCore исключён из сборки (`cmake/Scripting.cmake:65`). |
| Читы | Заглушка 20 строк. |
| SSE-математика | Частично SIMD только в `Vector4` и `Matrix4::Multiply`. |
| Профилирование | Улучшено Tracy-путь в 10 .cpp. Легаси-профайлер не тронут. |
| Frames in flight | Есть, но не по умолчанию Pipelined 1..4 кадра, на DX12 совместим с апскейлерами. Дефолт всё ещё IMMEDIATE / 1; на VK pipelined с апскейлером запрещён. |

## Готовность к продвинутым технологиям

| Технология | Оценка | Что мешает |
| --- | --- | --- |
| Virtualized geometry | Частично | Legacy selection делает dispatch по ассетам; flat resident batching проверяется отдельно. Один persistent dispatch не является обязательным критерием; часть production shaders ещё untracked. |
| Dynamic GI | Частично | SDF запекается offline на всю сцену; нет SDF на меш и clipmap; разрушаемые объекты не попадают в SDF и RT. |
| GPU-driven | Частично | Draw'ы бинятся по паре (mesh, material); нет общей таблицы материалов и mega-buffer. |
| Многопоточность | Частично | Ручные вызовы систем, блокирующий `~Future`, синхронное открытие файлов и незавершённые проверки transactional reload. |

## Проблемы по важности

P0 — корректность и блокеры, P1 — архитектура и производительность, P2 — качество, P3 — гигиена. Трудозатраты: S / M / L.

P0

### Сборка зависит от файлов, которых нет в git

новоеРепозиторийS

Не отслеживаются: \~27 VG-шейдеров (включая `vgClusterCullPass.glsl`, который подключает tracked `vgClusterCull.comp.glsl`) и `vg-visibility-resident.json`; новый код `drawable.cpp`, `frustumTransform.cpp`, `spatial/frustumVisibility.*`, `profilerModule/trace.h`, `taskModule/jobBatch.h`, `memory/frameArena.*`; cmake-модули `Tracy.cmake`, `CrashReporting.cmake`, `Materials.cmake`. Изменённый `.github/workflows/renderer-core.yml` и удалённые `docs/*.md` тоже не закоммичены. Чистый клон и CI не соберутся.

Заодно проверить: из tracked `frustum.cpp` удалён `boundingSphereInFrustumCollide` с INTERSECTION/INSIDE — убедиться, что семантика сохранена в `frustumTransform.cpp`. Проверить, нужен ли сборке untracked `lib/`.

P0

### Гонка данных в ResourcePackManager

**A01 — исправлено; headless Debug/Release проверены.**

Состояния паков, refs и registry синхронизированы. Повторные запросы разделяют попытку; зависимости проверяются на циклы. Ошибка сохраняется до rethrow, Ready публикуется после завершения ресурсов. Manifest готовится в фоне, resource callbacks выполняются владельцем scheduler. Отмена сначала завершает активные resource operations, затем откатывает ресурсы в обратном порядке.

Проверки: реальные VFS/serde/scheduler/tasks, aliases, duplicate/shared dependency, межпоточный цикл, rejection/cancel/shutdown, exception/rollback; Debug и Release, 10 повторов Release. Atlas renderer заменён test stub. Production-потребитель ResourcePackManager не найден; нельзя переносить результат API-теста на всю загрузку сцен. Legacy callbacks остаются синхронными на owner и могут превысить бюджет кадра.

Код: `resourceModule/resourcePackManager.{h,cpp}`. Локальный сценарий: `utils/tests/resource_pack`.

P0

### Async-загрузка блокирует кадр и делит пул с ECS

**A02 — частично.**

Подготовка manifest и Assimp model import переведены в отдельный background executor, который не входит во frame fence ECS. Worker владеет входными байтами и CPU-результатом; GPU finalization остаётся на owner. Generic loaders выполняются на owner: среди них есть GPU/audio операции, их нельзя целиком отправлять в worker. Deprecated future API теперь отслеживается scheduler и завершает future при отмене/выгрузке. Request epoch и VFS generation препятствуют публикации устаревшей попытки после unload/re-request.

На native-платформах `File::readAllTask` передаёт чтение в отдельный I/O executor с двумя workers и лимитом 16 принятых операций. При заполнении очереди корутина ждёт следующего кадра и повторяет admission. Задача удерживает File и mount и проверяет отмену между чтениями. Устранены гонки открытия и чтения compressed ZIP через разные handles одного mount, а также общий доступ к memory mount. Handle удерживает mount после unmount. Metal cache deleter сохраняет identity-aware invalidation; Metal на Windows не собран.

Осталось синхронное разрешение пути и открытие файла на owner, включая eager read у storage mount. Часть sidecar-файлов читается в CPU pool. Текущий системный вызов чтения завершится до обработки отмены. Для WebAssembly сохранено порционное чтение на owner с yield. Generic preparation и GPU upload пока без жёсткого бюджета. Два CPU background workers делят import, fracture и прочий фон. Повторная распаковка ZIP остаётся ограничением пропускной способности.

Проверки v3 Debug/Release охватывали delayed preparation, независимый frame fence, stale publication, owner affinity, отмену deprecated future, concurrent ZIP 8 readers × 20 iterations и retained handle после unmount. Native OpenGL Debug подтвердил реальный Assimp OBJ+MTL→GPU путь. Replacement имеет 6 индексов и live GL buffers, занятые background workers не блокируют frame fence, unload отменяет старую попытку, App teardown отменяет pending import. Лог `testModule/buildResourceAudit/opengl-lxawo81g/async-model.log`.

Для v4 прошли focused Debug/Release, 30 повторов MSVC AddressSanitizer, VG2 tests и симуляция однопоточной ветки WebAssembly. Проверены насыщение I/O-очереди, отмена, shutdown, ZIP и memory mounts. Логи `utils/tests/resource_async/{build-embedded,build-asan}/Testing/Temporary/LastTest.log`, fallback `utils/tests/resource_async/run_web_fallback.py`. Настоящий WebAssembly toolchain и browser не проверялись.

Повтор native OpenGL Debug после финальной линковки прошёл. Подтверждены отдельный I/O executor, замена загружаемой модели и отмена при teardown. Маркеры `A02_MODEL_IO_LANE_OK`, `A02_MODEL_REPLACEMENT_OK`, `A02_MODEL_TEARDOWN_OK` находятся в `utils/.pack/audit-next-native-gl-final.log` и `testModule/buildResourceAudit/opengl-p5vh999t/async-model.log`. Сбой первого запуска A11 в сводном OpenGL логе относится к отдельному fixture. Runner `utils/tests/run_a02_model_smoke.py`. Код `resourceManager.h`, `modelManager.cpp`, `fileSystem.cpp`, `taskSystem.{h,cpp}`.

P0

### Кодоген рефлексии неверно встроен в сборку

СборкаM

Платформенные CMake всё ещё используют `PRE_BUILD` (= `PRE_LINK` на Ninja/Make), Linux — `add_custom_target`, при этом список файлов собирает glob на configure. Правильно сделано только в `PhysicsReflection.cmake` и `Scripting.cmake`. CI маскирует проблему, явно запуская `IkigaiHeaderTool.py` перед сборкой.

`windows/CMakeLists.txt:254`, `mac/CMakeLists.txt:245`, `emscripten/CMakeLists.txt:188`, `IkigaiEngineAndroid.cmake:170`, `IkigaiEngineQuest.cmake:169`

P1

### Фоновые задачи теряются молча, разрушение «зависает»

**A03 — исправлены подтверждённые failure paths; Debug/Release проверены.**

`dispatch` возвращает BackgroundTicket с terminal outcome, rejection reason и exception. Accepted work получает completion ровно один раз; ticket готов только после completion и освобождения callback captures. Fracture/surface/foliage обрабатывают rejection, failure и cancellation, освобождают reservations/pending state и сохраняют прежний результат. Проверяется готовность фонового executor.

Shutdown закрывает admission, отменяет queued/deferred tasks, запрашивает cooperative stop, дожидается running tasks и join до разрушения зависимых сервисов. Callback без stop_token может задержать shutdown до собственного завершения: принудительное уничтожение выполняющегося C++ кода не обещается.

Проверки: lifecycle Debug/Release, partial thread startup failure, simulated Emscripten без pthread, MSVC ASan; surface и fracture Debug/Release. Настоящий Emscripten toolchain и GPU surface integration не проверены. Код: `taskModule/task*`, `backgroundTicket.h`, destruction/surface runtime и ECS systems.

P1

### Фоновый пул ломает isPoolWorkerThread

**A04 — исправлено и проверено.**

Используется identity конкретного pool, включая active JobBatch callback. `TaskSystem::isFrameWorkerThread()` отличает frame worker от background worker; ECS больше не принимает любой pool thread за свой. Nested frame work и exceptions проверены; parallelFor дожидается принятых chunks и передаёт исключение вызывающему.

Код: `task.cpp`, `taskSystem.{h,cpp}`, `ecsModule/systemManager.cpp`. Проверки scoped jobs: nested/saturation/dependencies/cancel/exception/reject/shutdown/affinity/lifetime/legacy.

P1

### Барьеры на dispatch и границах проходов

**A05 — частично; мигрирован ограниченный TEXTURE compute path.**

Для material compute с одним доказанным write-only image2D output используется существующий `dispatchMipCompute` для mip 0/layer 0. Eligibility определяется reflection при подготовке stage: только фиксированные bound descriptors, один output, остальные sampled/UBO, graphics queue, без clears и implicit engine overrides. На record/replay проверяются shader identity/generation. Unknown descriptors, дополнительные writes, storage buffers, indirect/program и неподдержанные capabilities сохраняют generic fallback.

VK публикует конкретный subresource, DX12 ставит resource-specific UAV barrier. Это не удаляет pass-boundary fallback. Остались generic direct/indirect barriers, VG scratch/indirect chains, page feedback/readback и RT build→build/build→trace. Их удаление требует явных зависимостей. Scope: `renderGraph/computeStage.{h,cpp}`; legacy HZB seed без extension остаётся на прежнем пути.

Native DX12/Vulkan Debug: positive seed scoped, dual-output negative generic, mip reducer scoped, три graph image barriers typed, readback 0.25/0.75, validation clean. Первый Vulkan fixture ошибочно читал неинициализированные старшие mips отрицательной текстуры; после test-only инициализации всей sampled цепочки и запуска SDK-free профиля оба backend прошли. Логи `testModule/hzbScopedSeed/{directx12,vulkan}.log`; runner `utils/tests/run_hzb_scoped_seed_smoke.ps1`. GPU-время не измерялось.

P1

### PSO lookup и существующий кэш DX12

**A06 — исходная формулировка частично устарела; last-bound fast path реализован.**

DX12 уже имел `ID3D12PipelineLibrary`, загрузку/сохранение и fallback создания PSO. Повторно внедрять library не требуется. VK graphics уже пропускал часть повторных lookup. Добавлено сравнение полного typed last-bound key для DX12 и VK compute; новое native recording, shader generation и сторонние SDK/RT операции инвалидируют состояние. Resource binding выполняется независимо от pipeline hit.

Runtime SPIRV-Cross→DXC остаётся; отдельный DXIL cache/offline cook имеет смысл после измерения shader startup. Полная стоимость формирования key не исчезла. Проверка дискового кэша и native repeated draw/dispatch отражается в журнале приёмки ниже.

Код: `driverDx12.{h,cpp}`, `driverVk.{h,cpp}` и native invalidation sites. Opt-in diagnostic: `IKIGAI_PROFILE_PIPELINE_BINDS`.

P1

### Bindless на DX12: snapshot-таблицы и лимит сэмплеров

**A07 — частично; исправлена исходная формулировка, реализовано ограниченное переиспользование.**

Основной table cache уже имел typed keys; exact hit не переписывал все descriptors. Теперь scalar read-only SSBO использует key native resource + byte size вместо временной vector/string snapshot; transitions и retention сохранены. View ranges и sampler ranges разделены по recording slot. Одинаковые упорядоченные sampler sequences разделяют range между bindings и изменениями texture view. Изменённая sequence может перезаписать только range, ещё не использованный в данном recording; reuse slot происходит после fence.

Лимит 2048 shader-visible samplers — API ceiling. Current root-table ABI требует contiguous sampler entry для каждого texture index, поэтому это sequence interning, не полная адресация texture→interned sampler ID. Thousands textures с малым набором sampler states не гарантируются произвольными таблицами. Остались O(count) scans для views/state transitions и string cache storage-image UAV, отдельный от read-only SSBO. Sole table revision не использован как shortcut: он не покрывает recreation/resize native texture/buffer.

Native DX12 Debug при 1/2/4 slots прошёл: 18 таблиц × 128 = 2304 view writes при 256 sampler writes (две sequences), корректный red/green/linear readback; scalar SSBO сохраняет ранее записанный draw после growth. Delayed-fence regression: warm view writes 0, изменение одного slot — 1, sampler writes 0; validation clean. Логи `testModule/a07-directx12-r6jyrcxg/{tables-1,tables-2,tables-4,fence}.log`, runner `utils/tests/run_a07_bindless_smoke.py`.

Код: `driverDx12.{h,cpp}`. Проверенное переиспользование не снимает аппаратный ceiling и не закрывает весь bindless ABI.

P1

### Frames in flight: pipelined не по умолчанию

**A08 — частично; default и SDK guards сохранены.**

Исправлено переиспользование Vulkan uniform snapshots: вместо эвристики возраста в кадрах native buffer удерживается recording/submitted Frame до completion. Identical bytes могут разделять snapshot, но другой payload не перезаписывает буфер, пока его использует незавершённый кадр. Retention покрывает serial и pipelined recording, resize и shutdown.

IMMEDIATE/1 остаётся default. VK pipelined с upscaler/FG по-прежнему запрещён: completion render queue сам по себе не доказывает completion SDK/presenter. Изменение default требует всей матрицы capabilities, latency/memory и lifetime, а допуск upscaler и FG — отдельных проверок. Код: `uniformBufferVk.{h,cpp}`, `driverVk.{h,cpp}`.

Native Vulkan Debug smoke прошёл immediate/1 и pipelined/1,2,4: timeline задерживал настоящий submitted fence (`VK_NOT_READY`), проверены same/changed payload, reuse только после fence, resize/shutdown. Runner отклоняет VUID/SYNC-HAZARD. Логи: `testModule/buildUniformCompletion/runtime-cmct4zzs`; script `utils/tests/run_vk_uniform_completion_smoke.py`. SDK/upscaler/FG в этих случаях выключены.

P1

### VG: dispatch на каждый ассет

**A09 — частично; добавлен opt-in flat resident batching.**

Typed настройка `BatchedFlatSelection` выключена по умолчанию. Для ≥3 resident assets без hierarchy строится ограниченный packed cluster buffer и небольшая per-frame asset table. GPU schedule строит prefix ranges и indirect args; общий dispatch сохраняет local cluster IDs и существующие draw/resolve данные. Ожидаемые dispatch totals: 3 без HZB, 7 с HZB вместо `1+A` / `2+3A`. CPU всё ещё обновляет таблицу по ассетам; это не обещание постоянного полного времени кадра.

Hierarchy, streamed assets, неподдержанные limits и отказ подготовки используют прежний per-asset путь. Packed cluster budget — 64 MiB; новая shader ABI ограничена selection variants. Глобальные зависимости scratch/args пока сохраняются. Standalone SPIR-V validation и DXC compile прошли для изменённых/new variants.

Native DX12/Vulkan Debug SDK-free suite прошёл с exit 0, clean validation и success marker после App teardown. Пять resident assets, 19 instances, несколько materials, offscreen asset, три позы: без HZB точные CPU/reference sets 2354/2348/2348 pairs, dispatch 6→3; с HZB точные legacy GPU sets 22/17/17, dispatch 17→7, девять occluded instances и 1070–1074 occluded clusters. Duplicate/draw/occluded overflow не обнаружены в этом сценарии. Это bounded flat-path тест, не проверка всех overflow/hierarchy/streaming случаев и не замер GPU time.

Логи: `testModule/virtualGeometry/flatBatchArtifacts/{dx12,vulkan}-no-sdk.log`; runner `utils/tests/virtual_geometry_batch/run.py`. Первое завершение fixture ломал рекурсивный `serde::ostream` overload для mutable `char*` в финальном test marker; замена на `string_view` устранила test-only ошибку. Production shutdown для этого не изменялся.

Код: `virtualGeometryModule/runtime/virtualGeometryGpuSelection.*`, `virtualGeometryRenderer.*`, shader assets `vgFlat*`/`vgClusterCull*Batched*`, production asset manifest.

P1

### Половина ECS-систем вне scheduler'а

частично исправленоECSM

Сделано: `PropertyAnimationSystem` стала exclusive; ресурсы участвуют в модели конфликтов (`resourceReads`/`resourceWrites`).

Осталось: ручные вызовы переехали из `app.cpp` в `scene.cpp`, но никуда не делись — Destruction, Ragdoll, Character, Surface, Environment, BehaviorTree, SkeletalStateGraph и VariableContext по-прежнему вне SystemManager и модели доступа.

`scene.cpp:238-273,306-314`

P1

### Хранение ECS: мёртвый archetype, hash на sparse

частично исправленоECS / PerfL

Сделано: в `forEach` массивы резолвятся один раз на запрос, итерация по самому маленькому пулу, без `shared_ptr` в цикле.

Осталось: на каждый не ведущий компонент — `unordered_map` `tryGetData`; все компоненты Sparse, а дефолт ComponentManager — Archetype, то есть archetype-путь мёртв; у компонентов vtable.

`componentArray.h:231`, `componentCatalog.h:50,71`, `componentManager.h:129-130`

P1

### Физика перестраивает broadphase на каждой итерации

Физика / PerfL

`refreshBroadPhase()` вызывается в `solveRigid`, а он — на каждой joint-итерации. `queryBodies` тоже пересобирает. `TickCheckpoint` копирует весь мир каждый шаг (буфер теперь переиспользуется, но копия полная). Тела в `std::map`, `wake()` — O(J) на тело.

`physicWorld.cpp:302-312,498,589-592,646-659`, `physicWorld.h:197`

P1

### Блокирующий \~Future и ожидание без помощи

частично исправленоПараллелизмM

Сделано: исключения систем ECS собираются и пробрасываются.

Осталось: `~Future` блокирует на `get()`; `ITask::wait` и `parallelFor` ждут, не выполняя чужую работу; исключения в чанках `parallelFor` только логируются — возможен молчаливо частичный результат.

`task.h:163-166`, `taskSystem.h:~145`

P1

### Цикл в ##parent переполняет стек

**A10 — исправлено и проверено в Debug/Release.**

Общий resolver использует нормализованный VFS path, active inheritance chain и предел 64 файла. Ошибка содержит путь и цепочку; циклы, missing parent, неверные типы/JSON/patch возвращаются как JsonError. Сохраняются исходный порядок array patch и save/read round trip; глобальный visited-set не запрещает повторное использование общего родителя.

Реальный VFS CTest: self/multi-node cycle, aliases, 64/65 boundary, shared parent, array patch order, save/read, wrong parent type, bad path/JSON/patch. Debug 1/1 и Release 1/1. Код: `utilsModule/jsonLoader.{h,cpp}`; локальный сценарий `utils/tests/json_parent`.

В v4 повтор Debug и Release прошёл после добавления выдачи транзитивных зависимостей для A11. Resolver сообщает нормализованные пути посещённых предков, включая отсутствующий или повреждённый файл. Исходный descriptor и пути, которые не прошли нормализацию, в список не входят.

P1

### Кэш конфигов не потокобезопасен, hot reload валит процесс

**A11 — cache race и unchecked descriptor failures исправлены. Транзакционная публикация расширена.**

Кэш хранит immutable descriptor snapshots под mutex с revision/epoch/VFS generation. Invalid JSON не проходит через ASSERT/unchecked unwrap. Watch subscriptions имеют lifetime, coalescing по ресурсу и изоляцию исключений listener. Texture/model сначала готовят replacement, затем публикуют его с descriptor; GL/Metal shader компилирует candidate до замены live shader.

Shader, material и audio готовят новый ресурс до публикации. Commit проверяет закреплённое VFS generation, текущую identity ресурса в менеджере и revision дескриптора. Live state и дескриптор меняются вместе после проверок. Ошибки чтения, декодирования, компиляции или подготовки кандидата оставляют предыдущую версию. Загрузчик `##parent` возвращает нормализованные транзитивные зависимости, включая отсутствующего или повреждённого предка. При неудачном reload watcher удерживает старые и новые зависимости для повторной попытки. После успешной замены устаревшие подписки снимаются.

Проверки v3 Debug/Release охватывали malformed descriptor, устаревший reload/clear, coalescing и изоляцию listener. Resource manager suite прошёл Debug. В v4 focused Debug/Release дополнительно проверили failed preparation, stale commit после mount/unload/revision, восстановление после появления предка и реальный SoLoud. Невалидный WAV сохраняет живой clip и voice handle. При искусственной ошибке между prepare и commit voice кандидата освобождается, а исходный voice остаётся действительным. Тесты `utils/tests/resource_reload/run.cmd`, лог `utils/tests/resource_reload/last-build.log`.

Native DX12, OpenGL и Vulkan Debug smoke прошли. Ошибка компиляции shader оставила readback на 0.25, после исправления значение стало 0.50. Material с отсутствующим shader сохранил readback 0.50, валидная замена дала 0.75. Identity живых ресурсов сохранилась. Для повторного OpenGL запуска fixture перевели с explicit render graph на обычные проходы. Для повторного Vulkan запуска в изолированные assets добавили штатную `/textures/empty.png`. Сводные логи `utils/.pack/audit-next-reload-{dx,gl,vk}.log`, подробные логи `testModule/a11-{directx12,opengl}-reload/reload.log` и `testModule/a11-vulkan-reload-retry/reload.log`. Runner `utils/tests/resource_reload_native.py`.

Уже созданные независимые экземпляры ECS audio сохраняют прежний clip и transport. Streamed audio reload читает immutable VFS snapshot сжатых данных. Raw animation reload без skeleton context безопасно отклоняется. Metal и native hardware device loss не проверены. Код `resourceConfigCache.h`, `resourceManager.h`, `fileWatcher.*`, `jsonLoader.*`, resource managers и backend replacements.

P1

### CI не собирает другие платформы

частично исправленоКачествоL

Сделано: job `windows-renderer` собирает движок (Vulkan/DX12 × Debug/Release).

Осталось: Linux, macOS, Android, Quest и Emscripten в CI не собираются; платформенный CMake продублирован 7 раз.

`.github/workflows/renderer-core.yml`

P1

### Циклический граф модулей

АрхитектураM

`utilsModule/animation.h` подключает `sceneManager.h`; `jsonLoader.h` — physics2d, physics и script. `check_include_layers.py` и baseline по-прежнему игнорируются `.gitignore` и не запускаются в CI.

`animation.h:11`, `jsonLoader.h:2-7`, `.gitignore:2`

P1

### ServiceManager, синглтоны и god-объекты

АрхитектураM

`Get` = mutex + `std::map<type_index>` + `any_cast`. `Core` хранит 35 `unique_ptr`. `#if` из `App::update` переехали в `Scene`, но не исчезли (в `app.cpp` 23 `#if`).

`serviceManager.h:55-58`, `core.h`

P1

### Физика для геймплея: нет мировых запросов, CCD, heightfield

ФизикаM–L

В `PhysicWorld` только `queryBodies(Aabb)`; raycast/sweep лишь в character motor. Нет rigid CCD. Формы: Sphere, Box, Convex, Compound. Суставы только Hinge и ConeTwist, без моторов.

`physicWorld.h:131`, `collision3d.h:15`, `rigidJoint.h:6`

P2

### Assert в Release, санитайзеры, крэш-репортинг

частично исправленоКачествоM

Сделано: крэш-репортер (`utils/crashReporter`, `crashReport.cpp`).

Осталось: `CrashReporting.cmake` не в git и работает только на Windows (dbghelp); `ASSERT` вырезается при NDEBUG; нет санитайзеров, clang-tidy, `/WX`, CMakePresets и корневого CMakeLists.

`assertion.h:11-16`, `cmake/CrashReporting.cmake`

P2

### Бэкенд-специфика и строки в рендерере

РендерS–M

18 проверок backend вне `backends/` (было 24), reverse-Z нет. 22 сравнения `mName == "…"`; uniforms материалов в `std::map<std::string>`; `std::stoul(key)` в RT.

`materialDx12.h:23-27`, `gameRayTracing.cpp:444`

P2

### RT: нет compaction, всё non-opaque

РендерM

Нет ALLOW_COMPACTION; `geometry.Opaque = false`; ALL_COMMANDS-барьеры на билды; TLAS на hit group через `stoul`; вечный refit skinned BLAS и постоянный scratch не перепроверены.

`gameRayTracing.cpp:272,444`, `rayTracingVk.cpp:237-242,805`

P2

### GI жёстко ограничен

РендерL

`SurfaceCacheMaxCards = 16`, `SdfCacheMaxLights = 8`, ≤8 SDF-регионов; движущиеся регионы только жёсткие; SDF несовместим с явным графом.

`surfaceCache.h:8`, `screenProbeStage.cpp:24,289,675`

P2

### Render thread без параллелизма CPU

**A12 — частично. Реализован opt-in пилот CPU overlap в пределах кадра.**

Пилот `--render-cpu-overlap` доступен для pipelined DX12/Vulkan с выключенными upscaler и frame generation. После seal буфер команд отделяется от producer executor и передаётся replay-потоку вместе с dispatch. Основной поток параллельно готовит историю трансформаций в переиспользуемом staging-буфере. История применяется после успешного present на основном потоке. В пилоте допускается один незавершённый replay. `getDriver` и `flush` дожидаются его перед доступом к backend. Запись, отмена, повторный submit и shutdown из callback подготовки отклоняются.

В штатных replay callbacks захватываются backend handles, записанные значения и retained jobs. Они не захватывают `Scene` или `Transform`. `Transform::getWorldMatrix()` возвращает готовую матрицу без обновления кэша. Симуляция и frame tasks заканчиваются до начала подготовки истории. Пользовательский `Renderer::execute` обязан соблюдать тот же контракт и не обращаться к ECS или UI основного потока. Тип callback не проверяет это ограничение.

Детерминированный fake-driver smoke на свежих DX12 и Vulkan production objects подтвердил одновременное выполнение подготовки и replay, отсутствие self-join на worker, границу прямого доступа, порядок ошибок и удержание буфера до GPU completion. Native DX12 и Vulkan Debug smoke прошли с 1, 2 и 4 кадрами в полёте. Успешный кадр обновил историю трансформаций, resize изменил размер view, искусственное исключение replay дошло до producer и сохранило предыдущую историю. Сводные логи `utils/.pack/audit-next-native-{dx,vk}.log`, native логи `testModule/buildRenderOverlap/runtime-Dx-iuogd_zp` и `testModule/buildRenderOverlap/runtime-Vk-qon4xd_n`.

Обычный replay по-прежнему синхронный относительно producer. Пилот не перекрывает replay с симуляцией следующего кадра, добавляет один проход копирования матриц и не меняет GPU FIF. Tracy-зоны `Replay Sealed Render Frame` и `Prepare Frame CPU State` записывают ID кадра. Выигрыш времени кадра не измерялся. Код `rendererFrame.cpp`, `renderExecutor.*`, `renderCommandBuffer.*`, `app.cpp`, `application.cpp`.

P2

### Накладные расходы task system

**A13 — lifecycle часть исправлена; оптимизация требует измерений.**

Устранён двойной startup пула; setup проверяет результат, status атомарный и принадлежит экземпляру, shutdown/restart сериализованы. Неработающий `submitInNewThread` сохранён с явной диагностикой unsupported вместо обращения к null. Frame и background membership различаются.

Периодический 2 ms wait заменён ожиданием с predicate и уведомлениями; все публикации/stop синхронизируют notify с mutex ожидания. Остались стоимость packaged_task/future/shared ownership, allocation ScopedJob и mutex counters. Блокирующий Future не удалён: borrowed stack captures требуют structured lifetime. Замеры Release, три A/B пары на одном Windows host: 4 idle workers — 255–257 timeout/s, 32 — 2053–2066; без timed wait — 0. В producer для 256 задач legacy submit даёт 4 allocations/job, scoped — 1. Busy throughput/tail latency смешанные; frame p95/p99 и энергопотребление не измерены. Actual changed source: 11/11 scoped+lifecycle tests Debug и Release. Pool/arena ещё не внедрены.

Код: `taskModule/task*`, локальные тесты/benchmarks `testModule/scopedJobs`.

P2

### Легаси-профайлер

частично исправленоPerfS

Сделано: Tracy-путь, `IKIGAI_PROFILE_SCOPE` в 10 .cpp.

Осталось: в старом профайлере зарезервированные идентификаторы `__ENABLED`, инвертированный знак старта, `make_unique` и `std::string` на зону, 0 использований `PROFILER_EVENT`. Либо починить, либо (с вашего выбора) убрать в пользу Tracy.

`profiler.h:44`, `profiler.cpp:139`, `profilerSpy.h:9,16`

P2

### Transform: жадный пересчёт

PerfM

Пересчёт eager, уведомления детей через `std::function`, Transform в куче через `shared_ptr`. `ServiceManager::Get<Window>` теперь только для корня, но на каждый пересчёт.

`transform.cpp:228`, `transform.h:21,212`

P2

### Мелкий UB

частично исправленоC++S

Сделано: `std::erase_if` вместо `erase(remove_if)`; `getData` через `.at()`.

Осталось: статический ID в `getComponentTypeImpl` общий для всех менеджеров; `Entity()` по умолчанию расходует глобальный ID; union type-punning в math.

`componentManager.h:300-302`, `idGenerator.h:87-88`, `math.h:70,416`

P2

### Serdepp применяется непоследовательно

АрхитектураM

Сцены, профиль игрока и манифесты работают с сырым JSON, `schemaVersion: 1` без миграций — нарушение AGENTS.md.

`sceneDocument.h`, `playerProfile.cpp:17,102,148`, `contentService.cpp:15`

P2

### Кодоген на регулярках, типы сцен привязаны к namespace

РефлексияM

`IkigaiHeaderTool.py` разбирает C++ регулярками; регистрация через статические инициализаторы; сцены хранят полные C++-имена типов.

`IkigaiHeaderTool.py`

P2

### Флаги отключения выключают не всё

МодульностьM

Смешение `#ifdef` и `#if` для одних флагов, нет `-Wundef`; `planeSlicer.h` подключает `renderModule/vertex.h`; `jsonLoader.h` знает про script и physics.

`destructionEditor.cpp:2`, `planeSlicer.h:3`

P2

### Вложенные префабы: поддержка неполная

**A14 — выбранные gaps исправлены; standalone и интеграционный smoke прошли.**

Общий resolver расширяет вложенные экземпляры с per-level ID mapping и стабильными OwnedIds. Export сохраняет nested links и overrides, undo восстанавливает metadata. Async preload обходит транзитивные зависимости через VFS/scheduler с отменой; sync/async insertion используют одинаковый resolver. Форматы v1/v2 сохранены, циклы/коллизии/missing assets отклоняются.

Standalone C++ тест O0/debug и O2/NDEBUG: глубина 3, repeated assets, nested-only IDs, внешние ссылки, override baselines, cycle/collision/missing/v1. Интеграционный OpenGL Debug smoke на production objects с выключенным test module: sync/async parity, cancellation, insert, export/reopen; `NESTED_PREFAB_SMOKE_OK`. Экспорт ссылки из prefab наружу отклоняется явно; scene→nested links поддерживаются.

Повтор OpenGL Debug smoke на финальных production objects v4 прошёл после изменения I/O executor. Открытие, отмена, вставка, экспорт и повторная загрузка прошли через реальный VFS и scheduler. Сводка `utils/.pack/audit-next-prefab-gl.log`, подробный лог `testModule/buildPrefabAudit/opengl-4a2fpeuf/nested-prefabs.log`.

Код: `sceneDocument.{h,cpp}`, `sceneLoading.cpp`, `sceneManager.cpp`, `scene.cpp`, `prefabEditor.h`. Локальный runner: `utils/tests/run_nested_prefab_smoke.py opengl`.

P3

### Выход из Lua в Debug — подтвердить фикс

частично исправленоСкриптингS

`destroyLuaContext` теперь снимает watch, делает unregister и обнуляет shared bindings до `luaState.reset()`. Похоже на целевой фикс, но без прогона Debug-выхода подтвердить нельзя.

`scriptInterpreter.cpp:91-105`

P3

### Состояния по subresource — проверить полноту

частично исправленоРендерS

Трекинг по mip/layer появился на DX12 и VK. Остался общий `mUniformState` и места, ожидающие единое состояние; полноту не проверяли.

`textureDx12.h:42,66`, `textureVk.h:52,68`

P3

### gameRenderer.cpp растёт

РендерM

3578 строк (было \~3449). Разделить на feature-рендереры с собственными graph-проходами.

P3

### Прозрачные: нет OIT, тяжёлый Drawable

частично исправленоРендерS

Сделано: `drawable.cpp` и путь `GpuSceneDraw`.

Осталось: Drawable держит `shared_ptr` на mesh/material/skeleton/instances и матрицы; OIT нет; порядок двух multimap не перепроверен.

`drawable.h:35-44`

P3

### Заголовки, мелочи в утилитах

C++M

`math.h` (2907 строк) тянет nlohmann и serdepp, PCH нет. `LockFreeQueue` без деструктора. `CommandBuffer`: mutex и `std::function` на команду. Сравнения компонентов по `getName()`.

`math.h:17-19`, `commandBuffer.h:53,83,91`, `scene.cpp:728,765`

P3

### Вендорный код и пустые модули

РепозиторийS

`imguiHelper` и `tinyspline` в `utilsModule` вместо `3rd/`; `cheatModule` — 20 строк; мёртвый код после `#ifndef USE_FILE_WATCHER`; `NormalizePath` знает про `assets/engine` и `assets/game`.

`fileWatcher.cpp:10`, `resourceManager.h:53-58`

## Фичи на уровне MVP: чего не хватает

| Фича | Статус | Чего не хватает |
| --- | --- | --- |
| Разрушаемость: выпуклые | Solid MVP | Пул обломков, LOD и слияние дальних кусков, сохранение и сеть. |
| Разрушаемость: невыпуклые | MVP | Код теперь в git. Только замкнутые оболочки без полостей, ≤32 кусков и детей, cutter только выпуклый. Нет V-HACD/CoACD и Voronoi pre-fracture. |
| Разрушаемость: опоры и обрушение | MVP | `analyzeSupportGraph` по-прежнему вызывается с пустыми bonds (`destructibleInstance.cpp:46`). Нет связей между кусками, stress, прогрессивного обрушения. Обломки не попадают в SDF и RT. |
| Физика 3D | MVP+ | CCD, капсула как rigid-форма, heightfield и trimesh, суставы Fixed / Slider / Distance, моторы, мировые запросы. |
| Ragdoll | Solid MVP | Без моторов суставов активный ragdoll невозможен. |
| Скелетная анимация | Solid MVP | Two-bone и foot IK, retargeting, сжатие клипов, curve events. |
| Лицевая анимация | MVP | Visemes, lip-sync, FACS. |
| Частицы | Solid MVP (CPU) | GPU-симуляция, коллизии, сортировка, ribbons, soft particles. |
| AI / навигация | BT solid / nav MVP | Только сетка, navmesh нет. |
| Ландшафт, трава, листва | MVP | Деревья и шерсть как системы не найдены; физики ландшафта нет. |
| GUI | MVP | Виджеты, layout'ы, фокус для геймпада. |
| Input | Solid MVP | Hot-plug и rumble геймпада. |
| Профиль игрока | MVP | Версия схемы — только константа 1, миграций нет. |
| Визуальное программирование | Missing | Исключено из сборки. |
| Читы | Stub | Консоль, реестр команд. |

## Топ-7 улучшений в порядке выполнения

Обновлено с учётом сделанного.

1. ### Закоммитить всё, от чего зависит сборка

   VG-шейдеры, новые .cpp/.h, `Tracy.cmake`, `CrashReporting.cmake`, `Materials.cmake`, workflow и удаление docs — тематическими коммитами. Затем проверить сборку из чистого клона.

   Диагностика GPU уже сделана; теперь главный риск стабильности — потерять или не воспроизвести рабочее состояние.
2. ### Ресурсы: гонка паков, отдельный I/O-пул, ##parent, кэш конфигов

   Lifecycle, пакеты и JSON inheritance исправлены и проверены. В v4 добавлены ограниченная очередь чтения, подписки на предков и проверки при публикации кандидата. Остались loader-specific CPU preparation, бюджет finalization и проверка GPU reload. Исходная оценка «четыре S» занижала объём ownership/cancellation контрактов.

   Загрузка и hot reload — это то, чем вы пользуетесь каждый день; падения здесь стоят больше всего времени.
3. ### CI для остальных платформ + единый engine-CMake + кодоген через add_custom_command

   Хотя бы Linux и Emscripten build, `check_include_layers.py` в git и в CI.

   Непроверяемая платформа мертва. Сейчас CI ещё и маскирует проблему кодогена ручным запуском генератора.
4. ### Модули как CMake targets

   `add_library(ikigai_<m>)` на каждый модуль с PUBLIC/PRIVATE зависимостями.

   В UE это .Build.cs, в O3DE — Gems: `USE_X=OFF` значит «target не существует». Только так принцип «не платим за то, что не используем» станет правдой.
5. ### Довести барьеры, PSO и FIF

   Переводить описанные GPU зависимости на точные барьеры с fallback. Существующую DX12 PipelineLibrary сохранить; last-bound PSO path проверить native smoke. Default FIF и совместимость VK с SDK менять только после проверки completion и lifetime, отдельно для upscaler и FG.

   Основа уже написана; осталось убрать неявные глобальные барьеры, которые сводят на нет и граф, и async compute.
6. ### Все системы в scheduler'е + честная ECS + неблокирующий Future

   Перенести ручные вызовы из `scene.cpp` в SystemManager с фазами; выбрать одну модель хранения (sparse set без hash, как в EnTT); «help while waiting» в `wait`/`parallelFor`.

   Модель доступа к ресурсам уже есть — теперь её нужно распространить на все системы, иначе автоматический параллелизм небезопасен.
7. ### Bindless + буфер сцены и материалов → persistent cull → SDF на меш

   Технологическая ветка GPU-driven / Nanite / Lumen.

   Начинать после п. 5: без точных барьеров и настоящего bindless она упрётся в CPU и барьеры.

**Общая учебная мысль**

Правило «resolve at load, ID at runtime» из AGENTS.md соблюдается в конфигах и теперь в PSO на VK, но всё ещё нарушается в именах стадий, материалах, bindless-snapshot'ах, RT hit groups и формате сцен. Этот принцип уменьшает runtime lookup и позволяет валидировать данные до исполнения; конкретный выигрыш требует измерений.

## Методика исходного аудита версии 2

- **Первый проход (8 ноября):** 4 агента — архитектура, рендер, C++ / параллелизм / производительность (Opus), фичи и качество (Sonnet).
- **Повторная проверка (10 ноября):** 3 агента сверили каждый пункт с HEAD 400684e и рабочим деревом: рендер (Sonnet), C++ / параллелизм / ресурсы (Opus — нужно было оценить корректность исправлений гонок), архитектура, сборка и фичи (Sonnet).
- Статус «закрыто» ставился, только если устранена первопричина, а не добавлен флаг.
- Только чтение. Без сборки и без GPU-прогонов.

## Проверки реализации версии 3

Production Debug builds прошли для всех трёх локальных backend configurations с `IKIGAI_BUILD_TEST_MODULE=OFF`:

| Backend | Build directory | Локальный лог |
| --- | --- | --- |
| OpenGL | `windows/build` | `utils/.pack/audit-implementation-opengl-final.log` |
| DX12 | `windows/buildDx` | `utils/.pack/audit-implementation-directx12-a07.log` |
| Vulkan | `windows/buildVk` | `utils/.pack/audit-implementation-vulkan-final.log` |

Standalone GPU fixtures перелинковываются с production objects и отдельным test entrypoint. Они не подключают test module к production target. Regression tests и runners остаются в ignored `testModule/` и `utils/tests/`. Production logging/profiling APIs сохранены. `git diff --check` для затронутых модулей проходит. Полные Release renderer builds и платформы вне Windows здесь не проверены; Debug/Release указаны отдельно у focused CPU suites.

DX12 A06: first 15 draws / 10 binds / 2 creations; resize 15 / 10 / 0; rejected reload 6 / 4 / 0; accepted layout/code reload каждый 9 / 6 / 2. RGB readbacks проверены. HZB cold/warm/corrupt: пять dispatch → два PSO binds за измеренный кадр, корректный readback, clean validation. Warm library hits graphics+compute, повреждённый blob даёт корректный fallback. Это счётчики работы, не измеренный выигрыш frame time.

Vulkan A06: native HZB cold/warm/corrupt также прошёл readback и validation; пять dispatch → два PSO binds/frame. Существующий graphics fast path Vulkan этим изменением не перерабатывался.

Финальные native результаты: A05 DX12/Vulkan, A07 DX12 1/2/4 slots, A08 Vulkan immediate/1 и pipelined/1,2,4, A09 DX12/Vulkan, A02 реальный Assimp→OpenGL и A14 nested prefab VFS/scheduler — PASS. Подробные условия и ограничения приведены у каждого пункта. Aggregate logs: `utils/.pack/audit-native-followup.log` (A05/A02), `audit-native-final.log` (A07 и первые диагностики A05/A09), `audit-vg-final.log` (финальный A09). Старые failed attempts не удалены; они не подменяют результаты повторов исправленных fixtures.

Полный race-sanitizer прогон не выполнялся; MSVC ASan применялся к task lifecycle. Производительность всего кадра и GPU-время не измерялись. Открытые остатки A02/A05/A07/A08/A09/A11/A12/A13 не закрываются одним успешным build/smoke.

## Проверки реализации версии 4

Production Debug builds прошли с `IKIGAI_BUILD_TEST_MODULE=OFF` на всех трёх backend configurations.

| Backend | Build directory | Локальный лог |
| --- | --- | --- |
| DX12 | `windows/buildDx` | `utils/.pack/audit-next-dx.log` |
| OpenGL | `windows/build` | `utils/.pack/audit-next-gl-clean-pdb.log` |
| Vulkan | `windows/buildVk` | `utils/.pack/audit-next-vk.log` |

Incremental PDB OpenGL достиг лимита около 8 GB. Линковка с новым PDB и `/p:LinkIncremental=false` прошла, итоговый PDB занял около 0.89 GB. Для повторной линковки изменили параметры сборки без правки production-кода.

| Пункт | Подтверждено |
| --- | --- |
| A02 | Focused Debug/Release, MSVC ASan 30 повторов, VG2 tests, симуляция однопоточной ветки WebAssembly. Финальный OpenGL Debug Assimp smoke |
| A10 | Повтор Debug/Release после добавления списка зависимостей |
| A11 | Focused Debug/Release, реальный SoLoud, восстановление зависимости. DX12/OpenGL/Vulkan Debug shader/material reload с проверкой readback и identity |
| A12 | Детерминированный fake-driver smoke и native Debug smoke для FIF 1, 2 и 4 на DX12 и Vulkan |
| A14 | Standalone C++ в v3. Native OpenGL Debug smoke повторно прошёл на финальных production objects v4 |

Локальные runners `utils/tests/run_a02_model_smoke.py`, `utils/tests/resource_reload/run.cmd` и `utils/tests/run_render_overlap_smoke.py`. Результаты v3 выше относятся к предыдущей итерации. Замеры общей производительности кадра и native race-sanitizer для v4 не проводились.

IkigaiEngine · аудит и проверка реализации · версия 4, 10 ноября 2026