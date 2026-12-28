---
title: План доработок по аудиту движка
description: Проверка 14 замечаний и последовательность исправлений с критериями приёмки
verified_at: 400684e + рабочее дерево 2026-11-10
---

# План доработок по аудиту движка

Проверка ниже фиксирует состояние **до реализации**. Текущие изменения, выполненные проверки и оставшиеся работы описаны в [актуализированном аудите](engine-audit-2026-11-10.md). Сохранение старых статусов в таблице позволяет сопоставить исходное замечание с результатом; это не текущий список открытых дефектов.

Сначала исправить контракты фоновых задач, ошибки загрузки и публикацию ресурсов; затем оптимизировать GPU-синхронизацию и стоимость отправки команд; после этого расширять CPU-конвейер и VG. Перенос небезопасного загрузчика в отдельный пул увеличит вероятность гонок, а удаление глобальных барьеров без описания зависимостей нарушит корректность.

Основание: «Аудит IkigaiEngine», версия 2 от 10 ноября 2026, предоставленный файл `Аудит IkigaiEngine.md`. Проверены только 14 выбранных пользователем пунктов, по текущим файлам поверх HEAD `400684e`. Рабочее дерево содержит ранее сделанные изменения. Это план, а не отчёт об исправлениях: production-код не менялся; сборка движка, запуск воспроизведений сбоев и измерения производительности не выполнялись. Для кандидата nested-prefab round-trip была предпринята локальная compile-проверка: объектный файл скомпилирован, линковка временного executable не завершилась из-за отказа доступа; воспроизведение не считается выполненным.

«Подтверждено» ниже означает наличие механизма в коде. Это не утверждение, что сбой воспроизведён или измерено его влияние на время кадра. Остальные разделы исходного аудита не перепроверены.

## Проверка замечаний

| ID | Замечание | Результат проверки текущего кода |
|---|---|---|
| A01 | Гонка в ResourcePackManager | **Подтверждено в API.** Worker меняет `mLoading`, `mLoadedPacks`, `mReferences`; чтение `mLoadedPacks` происходит до mutex, запись `status` — вне mutex читателя. Активных production-регистраций/создания менеджера не найдено, поэтому частота проявления в игре не установлена. `src/engine/resourceModule/resourcePackManager.cpp:44`, `:56`, `:102`, `:120`, `:241`. |
| A02 | Async-загрузка блокирует кадр и делит пул с ECS | **Подтверждено для путей через submit.** `ResourceManager` и пак отправляют работу в основной пул, `App` ждёт весь пул через `waitSync`. Не все загрузчики устроены одинаково: часть корутин выполняет синхронное чтение порциями, model import также остаётся синхронной операцией между yield. `src/engine/resourceModule/resourceManager.h:191`, `:203`, `:355`; `src/engine/resourceModule/resourcePackManager.cpp:151`; `src/engine/coreModule/core/app.cpp:237`; `src/engine/resourceModule/fileSystem/fileSystem.cpp:410`. |
| A03 | Фоновые задачи теряются, разрушение зависает | **Подтверждён условный путь отказа.** `dispatch` не проверяет результат enqueue; `isReady` смотрит только указатель основного пула. При отклонении задачи fracture остаётся `Queued`; аналогичный риск есть у Surface. После `terminate` фонового executor нет. Здесь «разрушение» означает систему fracture, а не доказанное регулярное зависание деструктора. `src/engine/taskModule/taskSystem.cpp:37`, `:71`; `src/engine/taskModule/taskSystem.h:29`; `src/engine/taskModule/task.cpp:663`; `src/engine/coreModule/ecs/systems/destructionSystem.cpp:85`. |
| A04 | Фоновый пул ломает isPoolWorkerThread | **Частично подтверждено.** Общий boolean действительно включает фоновых workers и заставляет `parallelFor` работать inline. Но TLS-идентичность конкретного пула `gWorkerPool` уже существует. Реальный вызов `parallelFor` из fracture не найден: это ошибка выбора политики, не измеренная регрессия fracture. `src/engine/taskModule/task.cpp:138`, `:432`, `:914`; `src/engine/taskModule/taskSystem.h:109`; `src/engine/ecsModule/systemManager.cpp:27`. |
| A05 | Глобальные барьеры dispatch и проходов | **Частично исправлено.** Есть точные image-барьеры и обработка indirect; остаются VK compute→AllCommands после dispatch и AllCommands→AllCommands в fallback прохода, DX12 UAV(nullptr). Это избыточная синхронизация, но не полная сериализация любых независимых GPU-операций. `src/engine/renderModule/backends/vk/driverVk.cpp:2870`, `:2973`; `src/engine/renderModule/backends/dx12/driverDx12.cpp:1019`, `:1034`; indirect: `src/engine/renderModule/backends/vk/gpuDrivenVk.cpp:389`, `src/engine/renderModule/backends/dx12/gpuDrivenDx12.cpp:388`. |
| A06 | PSO map-поиск на draw, нет кэша DX12 | **Составной пункт частично устарел.** DX12 уже использует `ID3D12PipelineLibrary`, load/store и сохранение на диск: `src/engine/renderModule/backends/dx12/driverDx12.cpp:256`, `:288`, `:1851`, `:2045`. В DX12 `applyState` ищет PSO и повторно устанавливает его; VK graphics уже имеет early return при неизменном ключе, VK compute всё ещё делает lookup/bind. `src/engine/renderModule/backends/dx12/driverDx12.cpp:2147`; `src/engine/renderModule/backends/vk/driverVk.cpp:1616`, `:2902`. Runtime SPIRV→HLSL→DXC остаётся отдельной стоимостью создания шейдера: `src/engine/renderModule/backends/dx12/shaderDx12.cpp:310`. |
| A07 | DX12 bindless snapshots и сэмплеры | **Частично подтверждено.** Основные bindless-таблицы уже типизированы; строковые snapshot-ключи остаются в локальном read-only SSBO-пути. Обход слотов остаётся и в основном пути. На точном cache hit дескрипторы не копируются заново; утверждение «всё копируется на каждый draw» неверно. `src/engine/renderModule/backends/dx12/driverDx12.cpp:2401`, `:2414`, `:2464`, `:2512`, `:2522`. Лимит 2048 — ограничение API; проблема движка — расход sampler ranges пропорционально таблицам текстур и повторяющимся состояниям. |
| A08 | Pipelined не default; VK с upscaler/FG запрещён | **Подтверждено, но это разные задачи.** Default IMMEDIATE/1; выбор нескольких кадров включает pipelined. VK-комбинации ограничены проверками. Наличие защитного запрета само по себе не ошибка: его нельзя снимать до проверки lifetime и presentation. `src/engine/renderModule/backends/interface/driverInterface.h:79`, `:93`; `src/engine/renderModule/backends/driverFactory.cpp:264`, `:278`; `src/engine/renderModule/gameRenderer.cpp:2755`. |
| A09 | VG dispatch на каждый ассет | **Подтверждено.** Instance culling уже общий, экземпляры одного ассета группируются. Cluster selection выполняет per-asset dispatch; hierarchy-путь — несколько dispatch на ассет. `src/engine/virtualGeometryModule/runtime/virtualGeometryRenderer.cpp:816`; `src/engine/virtualGeometryModule/runtime/virtualGeometryGpuSelection.cpp:309`, `:326`, `:355`, `:368`, `:459`, `:518`. |
| A10 | Цикл в ##parent переполняет стек | **Подтверждена неограниченная рекурсия.** Нет active-path set и ограничения глубины. `GetPatches` также вызывает этот путь. Ошибки теряют контекст; `unwrap` может бросить `JsonError`, который не является `std::exception`. `src/engine/utilsModule/jsonLoader.h:20`, `:58`, `:60`, `:64`, `:79`. |
| A11 | Кэш конфигов небезопасен, reload валит процесс | **Подтверждено по веткам ошибок.** Статическая map не защищена, загрузка выполняется вне resource-cache mutex. `LoadConfig` делает ASSERT/unwrap, callback watcher не изолирует исключения. Debug останавливается на ASSERT; в Release исчезновение ASSERT не превращает ошибку в безопасный результат. `src/engine/resourceModule/resourceConfigCache.h:16`, `:30`, `:52`; `src/engine/resourceModule/resourceManager.h:132`, `:324`; `src/engine/resourceModule/fileWatcher.cpp:149`; `src/engine/utilsModule/assertion.cpp:6`. |
| A12 | Render thread без CPU-параллелизма | **Частично подтверждено.** Replay синхронный относительно producer: post и сразу get. Но frame contexts, переиспользование command buffers и отдельное ожидание GPU уже есть. Нельзя писать «никакой буферизации нет» или смешивать CPU replay overlap с GPU frames in flight. `src/engine/renderModule/rendererFrame.cpp:91`, `:104`, `:109`, `:143`, `:157`, `:207`, `:227`. |
| A13 | Накладные расходы task system | **Частично подтверждено, эффект требует измерений.** Legacy submit использует bind/packaged_task/allocations; mutex-counter, timed wait 2 ms и повторный setup основного пула остались. JobBatch и work stealing уже есть. При успешном старте число workers равно max(hardware_concurrency, 2)+2; само число ещё не доказывает вред oversubscription. `src/engine/taskModule/taskSystem.h:52`; `src/engine/taskModule/task.cpp:108`, `:451`, `:525`; `src/engine/taskModule/taskSystem.cpp:12`. |
| A14 | Неполные nested prefabs | **Подтверждено с уточнением.** Resolver поддерживает v2, но editor запрещает создание prefab из дерева с prefab refs; async scene loading предзагружает только верхние ссылки и передаёт cache-only reader для рекурсии. Есть статический кандидат дефекта save/load: вложенные IDs повторно резервируются как чужие коллизии. `src/engine/sceneModule/sceneManager.cpp:159`; `src/engine/sceneModule/sceneLoading.cpp:279`; `src/engine/sceneModule/sceneDocument.h:116`, `:622`, `:679`, `:894`. |

Для A07: [Microsoft Hardware Tiers](https://learn.microsoft.com/en-us/windows/win32/direct3d12/hardware-support) устанавливает максимум 2048 сэмплеров в shader-visible heap. Direct indexing не отменяет этот предел.

## Порядок реализации

Размеры ниже означают относительную сложность, а не обещание сроков: S — локальная правка; M — несколько компонентов и контрактов; L — изменение модели владения или GPU-пути. Каждый этап завершается отдельной проверкой; оптимизации не объединяются с исправлениями корректности в один большой diff.

### Этап 0 — исходные измерения и воспроизводимость

**Объём S–M.** Зафиксировать состояние рабочего дерева и конфигурации сборок без автоматического коммита чужих изменений. Снять исходные traces: время main/ECS/replay/GPU, ожидания, очереди, allocations/job, PSO lookup/bind/cache hit, descriptor copies, barriers/dispatch. Для загрузки и reload измерять также latency публикации и p95/p99 кадра.

Подготовить локальные сценарии: длительная загрузка при ECS-нагрузке; отказ фонового enqueue; невалидный reload; repeated draw одного PSO; много разных VG-ассетов при постоянном общем числе кластеров; nested prefab depth 2–3. Сравнивать одинаковые сцены, настройки, сборку, GPU и прогрев, отдельно cold/warm cache. На этом этапе не требовать ускорения.

### Этап 1 — надёжный контракт задач

**A03, A04, основа A13. Приоритет P0/P1, объём M.**

1. Разделить создание executor и запуск; проверять результат запуска каждого пула. Убрать повторный запуск основного пула. Readiness должна означать «принимает задачи и способен их выполнить», отдельно для каждого executor.
2. Сделать отправку фоновой задачи наблюдаемой: accepted/rejected и причина; принятая задача всегда получает один terminal outcome — succeeded, failed либо cancelled. Исключения возвращать потребителю, а не только логировать.
3. Fracture и Surface должны обрабатывать отказ enqueue сразу. Не оставлять `Queued`/неготовый результат навсегда; не подменять отказ неограниченным вычислением на главном потоке.
4. Определить shutdown: закрыть admission, отменить ещё не запущенные задания с завершением tickets/counters, запросить cooperative cancellation выполняющихся, дождаться их до разрушения VFS и resource managers. Произвольный C++ callback нельзя безопасно принудительно остановить; длительные операции обязаны иметь точки отмены либо явный drain-контракт.
5. Проверять принадлежность **целевому** пулу через существующий `gWorkerPool`. Для same-pool вложенного ожидания использовать безопасный inline/helping путь; для background→frame разрешать выбранную политику, исключив встречные блокирующие зависимости.
6. Зафиксировать thread-affinity lifecycle/status или синхронизировать доступ. Не считать глобальный неатомарный `ObjectStatus` доказанной гонкой без конкурентного потребителя, но убрать неоднозначность владения.

**Приёмка:** zero workers, частичный отказ старта, submit до setup/после stop, stop с queued/running работой, callback exception, nested same-pool и cross-pool. Каждый accepted handle завершается ровно один раз; fracture/surface не застревают. Emscripten без потоков получает определённый отказ или явно предусмотренный fallback. Shutdown не обращается к уничтоженным сервисам.

### Этап 2 — безопасное чтение конфигов и reload

**A10, A11. Приоритет P0/P1, объём M. Зависит от этапа 1 только при переносе reload на workers.**

1. Ввести контекст разрешения `##parent`: нормализованные VFS-пути, стек активных предков, предел глубины. Для общей базы нескольких веток использовать cache, не путать повторное использование с циклом. Единый resolver применять в чтении и сохранении патчей.
2. Возвращать типизированную ошибку с путём, цепочкой наследования и причиной. Убрать ASSERT/unchecked unwrap для ошибок пользовательского файла; одинаковая семантика Debug и Release. Нет необходимости менять весь `Result` движка ради этой задачи.
3. Защитить config cache; не держать mutex во время I/O, serde или callback. Публиковать неизменяемый descriptor с revision/generation. Проверять generation при завершении загрузки, чтобы старый результат не перезаписал более новый reload/clear. Single-flight для одинакового ключа вводить там, где нужны дедупликация и единый результат.
4. Сделать reload транзакцией: прочитать → разрешить наследование → serde/валидация → подготовить replacement → опубликовать у владельца. При ошибке сохранить прежний рабочий ресурс. GPU-объекты заменять на render owner boundary, старые освобождать после GPU completion.
5. Watcher callbacks передают события владельцу; подписки имеют явный lifetime. Дедуплицировать повторные события, не накапливать подписки при каждой перезагрузке; ошибки одного listener не обрывают обработку остальных.
6. Сохранить текущую семантику JSON Patch для массивов. Индексный patch не гарантирует сохранение намерения после перестановки родительского массива; диагностировать конфликт/изменение базы. Переход к stable-ID overrides — отдельная миграция, не скрытая часть исправления рекурсии.

**Приёмка:** A→A, A→B→A, путь-алиас, длинная ациклическая цепочка, общий предок, неверный тип parent, отсутствующий файл, битый patch; параллельные get/load/clear/reload; старая загрузка завершается после новой. Невалидный reload не завершает процесс и не меняет текущий ресурс; следующий валидный reload работает. Проверить Debug/Release и количество watcher-подписок.

### Этап 3 — ResourcePackManager и настоящая фоновая загрузка

**A01, A02. Приоритет P0, объём M–L. После этапов 1–2.**

1. Единая запись пака по нормализованному пути: state, references, completion, приобретённые ресурсы. Операции регистрации и состояния должны иметь согласованную синхронизацию/owner-affinity; блокировка не охватывает I/O, загрузчики, callbacks и ожидание зависимостей.
2. Разделить обнаружение цикла зависимостей и присоединение к уже выполняющейся загрузке. Два потребителя одного пака не являются циклом. Определить unload during pending, отмену одного потребителя и rollback частично приобретённых ссылок.
3. `Ready` означает готовность требуемых ресурсов и зависимостей, а не окончание перечисления. Исправить передачу исходного exception: сейчас он перемещается в state до последующей проверки. Sync и async должны возвращать согласованные ошибки; ошибка вложенного пака не может превращаться в успех в Release.
4. На границе serde разрешать loader/type/method в типизированные значения; сохранить реестр расширений и заранее определить момент его заморозки либо синхронизацию.
5. Разделить загрузчик на I/O+CPU preparation и owner-thread finalization. Не переносить GPU/audio операции и mutable resource caches целиком в background. При blocking I/O обеспечить отдельную очередь/ограничение конкурентности, чтобы оно не заняло все workers CPU-фона.
6. Перевести пути `ResourceManager::submit` и pack на надёжный background API. Отдельно исправить синхронный model import и coroutine chunk-read, где они нарушают бюджет кадра: `co_await NextFrame` сам по себе не делает I/O асинхронным.
7. После инвентаризации frame-owned tasks заменить глобальное ожидание на scoped completion кадра. Нельзя просто удалить `App::waitSync`: текущие потребители могут рассчитывать на завершение работы до смены кадра.

**Приёмка:** одинаковый пак из нескольких потоков, общий подпак, настоящий цикл, missing child, отказ submit, unload/reload/stop во время загрузки; исходная ошибка сохранена, нет отрицательных references, двойного release и утечек. Искусственно задержанная фоновая загрузка не задерживает frame fence и независимый ECS-батч. Upload/finalization укладываются в установленный бюджет, при этом измеряется contention CPU и диска.

Production-вызов ResourcePackManager не найден. Это основание отдельно оценить приоритет его интеграции, но не удалять реализацию: пользователь не выбирал её удаление.

### Этап 4 — полная согласованность nested prefabs

**A14. Приоритет P1, объём M. После безопасного resolver; может идти независимо от GPU-этапов.**

1. Зафиксировать контракт v2: local IDs внутри asset, runtime IDs экземпляра, maps между уровнями, адресация overrides и component references. Числовой ID допустим как устойчивый локальный идентификатор; ошибка возникает при смешении пространств ID, а не из-за самого числа.
2. Сначала добавить минимальный round-trip сценарий parent P с child C, выполнить expand→compact→expand. Проверить подозрение на повторное резервирование вложенных ID; отличать допустимый alias одного объекта от коллизии двух разных экземпляров.
3. Async-загрузчик заранее обходит транзитивные зависимости prefab с отменой/бюджетом и нормализацией путей; resolver затем получает полностью подготовленные данные. Использовать одинаковую семантику sync scene, async scene и instantiate, без скрытого blocking read в async-пути.
4. После исправления round-trip поддержать создание prefab из дерева с вложенными refs в editor. Сохранить ссылки, overrides, transforms и внешние component references; не заменять вложенность автоматическим unpack.
5. Типизированные serdepp-дескрипторы — на границе нового/изменённого формата; сложную реализацию выносить из header. Сохранить чтение старых версий и явно мигрировать формат, если контракт меняется.

**Приёмка:** глубина 2–3, несколько экземпляров одного asset, циклы/missing child, перестановка объектов, nested override после изменения родителя, внешняя ссылка на nested child, сохранение и повторная загрузка. Результаты sync/async совпадают. Независимые экземпляры не получают общие runtime IDs.

### Этап 5 — зависимости GPU вместо неявных барьеров

**A05. Приоритет P1, объём L. Основа GPU-оптимизаций.**

1. Инвентаризировать все explicit и не-графовые compute/indirect/RT пути: VG, HZB, mip chains, skinning, post-processing. Для каждой операции указать resource, range/subresource, read/write, stage и queue.
2. Компилятор графа строит RAW/WAR/WAW зависимости и передачу между очередями. Довести описание buffers и external resources; обычный read-after-read не требует барьера.
3. В RHI добавить точные buffer/image/indirect/UAV зависимости. Для VK выбирать stages/access/layout и ownership по потребителю; для DX12 — transitions и resource-specific UAV там, где это корректно. Размер гранулярности DX12 UAV не обещать точнее возможностей API.
4. Переводить отдельные пути на explicit barriers последовательно. До полного покрытия оставить консервативный fallback для неописанных ресурсов. Убирать автоматический глобальный dispatch-barrier только после миграции всех его потребителей, включая indirect аргументы и scratch hierarchy VG.
5. Проверить RT build→read и build→build отдельно; не расширять задачу до полной переработки RT.

**Приёмка:** VK synchronization validation и DX12 debug layer/GPU validation; compute→compute, compute→drawIndirect, storage→sampled, mip/layer, aliasing, async queues, RT scratch reuse. Нет новых validation errors или расхождений результата. Счётчики показывают устранение лишних глобальных барьеров; GPU-время сравнивается с исходным замером, ускорение заранее не обещается.

### Этап 6 — PSO и DX12 bindless

**A06, A07. Приоритет P1, объём M для PSO и M–L для bindless. Частично независимо от этапа 5.**

1. Сохранить существующую DX12 PipelineLibrary. Проверить cold/warm startup, повреждённый blob, отсутствие поддержки library, смену драйвера/шейдера/root signature. Cache miss обязан корректно создавать PSO.
2. Ввести dirty/version и последний связанный pipeline на уровне command list и bind point. Для неизменного состояния DX12 и VK compute пропускать lookup/bind; сбрасывать кэш при reset list, смене root signature, hot reload, retirement и native SDK/RT операциях, меняющих состояние. VK graphics уже имеет часть этого пути.
3. Если измерения покажут заметную стоимость создания шейдера, добавить отдельный DXIL cache или offline cook с ключом исходника, defines, stage/profile, binding layout и версии компилятора. PSO library не заменяет этот слой. Это подпункт с собственным бюджетом, не повод повторно делать PipelineLibrary.
4. В локальном SSBO-пути заменить runtime string key snapshot на resolved layout/table ID с generation; типизированные ключи основного пути сохранить. Dirty ranges и revision позволяют не сканировать всю таблицу ради каждого draw; retained resource references должны жить до completion.
5. Интернировать sampler states отдельно от texture slots; хранить sampler ID, а не выделять независимый sampler для каждой текстуры. Сначала общие sampler tables и повторное использование, затем — direct indexing только при доказанной выгоде и поддержке capability.
6. Descriptor heaps/ranges не изменяются, пока их читает GPU. Сохранить per-frame ownership и deferred reuse. При исчерпании heap — диагностируемый отказ/поддержанный fallback, без перезаписи in-flight дескрипторов.

**Приёмка:** repeated draw/dispatch одного состояния не делает лишний PSO lookup/bind; различия blend/depth/layout/root signature не дают ложный hit. Stable bindless table не копируется и не пересобирается целиком каждый draw. Тысячи textures с небольшим набором sampler states не расходуют sampler slots пропорционально textures. Exhaustion, slot generation, reload и frames-in-flight 1–4 проверяются отдельно.

### Этап 7 — frames in flight и CPU render overlap

**A08, A12. Приоритет P1/P2, объём L. Это две независимые оси параллелизма.**

1. Сначала проверить существующий DX12/VK pipelined без upscaler: все frame-owned descriptors, uploads, queries, temporary buffers, histories и deferred resources привязаны к completion token.
2. Для VK включать совместимость ступенчато: конкретный upscaler без FG, затем отдельный FG backend. Проверить history lifetime, external command recording, SDK completion, proxy swapchain, acquire/present semaphores и resize. Обычный render fence не считать автоматически завершением работы SDK. Отдельный запрет VK DLSS FG не снимать как часть общего pipelined-флага.
3. Default менять только для проверенного профиля backend/capabilities. Кандидат — два кадра, с явным override IMMEDIATE/1. Сравнить throughput, input latency и память; для unsupported режима оставить понятную диагностику.
4. Для CPU overlap передавать render thread запечатанный immutable пакет кадра и отдельный executor/command buffer, а producer пишет следующий пакет. Имеющиеся FrameContext и пул command buffers использовать как основу, не создавать вторую параллельную систему lifetime.
5. Убрать немедленный `get` из штатного replay после переноса mutable backend state во владение render thread. Direct backend access, uploads и readbacks должны иметь явные границы синхронизации; completion/errors возвращаются ticket-ами. Очередь ограничена, backpressure действует при отсутствии свободного frame slot, а не после каждого post.

**Приёмка:** trace показывает пересечение main N+1 и replay N; GPU FIF проверяется отдельно. Матрица DX12/VK × 1/2/3/4 frames × поддержанный upscaler/FG: resize, minimize, reload, scene switch, failure, shutdown. Нет reuse до completion; latency и память не выходят за выбранный бюджет. Непроверенные SDK-комбинации остаются запрещены.

### Этап 8 — batching VG и оптимизация task system по данным

**A09, остаток A13. Приоритет P2, объём L и M соответственно.**

Для VG сначала сравнить стоимость при увеличении числа уникальных ассетов с неизменным числом instances/clusters. После этапов 5–6 подготовить общие таблицы assets/clusters/hierarchy и offsets, затем общую очередь работ для cluster selection. Flat и hierarchical пути, overflow fallback, HZB main/post, visibility resolve и streaming должны сохранять результаты. Начать с resident path, затем подключать streaming. Один persistent dispatch — возможная реализация, а не критерий качества; несколько больших фаз могут быть проще и быстрее.

**Приёмка VG:** число CPU dispatch не растёт линейно с assets для переведённого пути; корректны разные meshes/materials, queue overflow, streamed pages и post-occlusion. Сравнивать выбранные кластеры/видимость с CPU/reference, а GPU time — с baseline; не требовать побитового совпадения атомарных порядков.

Для task system отдельно измерить legacy submit и JobBatch: submissions/s, allocations/job, queue latency, idle wakeups, frame p95/p99. Общий CPU budget учитывать вместе с main/replay, I/O и CPU-фоном. Сначала исправить двойной setup и lifecycle из этапа 1; затем переносить только горячие frame batches на JobBatch с сохранением exceptions и порядка ECS command buffers. Pool/arena для ScopedJob, более дешёвые имена и сигнализация без 2 ms polling — кандидаты только после профиля.

`Future` сейчас блокирует в деструкторе. Нельзя просто удалить ожидание, пока задачи держат ссылки на стек. Сначала structured lifetime/scoped batches для заимствующих задач; detached/background задачи должны владеть данными, а необработанные ошибки иметь наблюдаемый канал.

Неработающий `submitInNewThread` и неинициализированный `mNewThreadExecutor` исправить или явно пометить неподдержанными с диагностикой. Удаление требует отдельного выбора пользователя; не включать его в автоматическую чистку. Приёмка — compile coverage API и runtime-проверка выбранного контракта.

## Проверки и ограничения проекта

- Новые scenario drivers и test-only реализации — только в необязательном `testModule/`, scripts — в `utils/tests/`, без добавления в version control. Производственная сборка не требует этих каталогов и не линкует test module.
- Production APIs логирования, профилирования, screenshots и primitive drawing остаются production APIs. Существующие `src/EcsDemo.h` и `src/ReflectionDemo.h` сохранить.
- После каждого этапа запускать затронутые проверки и соответствующую сборку. Для новых сценариев отказа ресурсов/tasks нужны Debug и Release. Для гонок — детерминированные stress tests плюс sanitizer в поддержанной конфигурации; отсутствие падения в обычном smoke не доказывает отсутствие гонки.
- GPU-изменения проверять на DX12 и VK с доступным оборудованием. Unsupported SDK/платформы помечать «не проверено», а не «исправлено». Проверять production configuration без test directories.
- Менять C++ по правилам проекта: один field на декларацию, явная инициализация, нетривиальная реализация вне headers, serdepp для конфигов; форматировать только изменённые файлы через `clang-format --style=file`.

## Обновление аудита после реализации

Для каждого A01–A14 записывать: исходную формулировку, текущий статус, изменение контракта, файлы/ревизию, выполненные тесты и конфигурации, результаты измерений, оставшиеся ограничения. Статусы: «устарел по текущему коду», «исправлен и проверен», «частично», «требует измерений», «не проверен на данной конфигурации».

Уже сейчас будущая редакция должна убрать «нет ID3D12PipelineLibrary», ограничить PSO lookup утверждение конкретными путями, заменить «нет буферизации» на «replay блокирует producer», а 2048 samplers описать как API ceiling. Подозрение на nested-prefab round-trip сначала воспроизвести. Корректность фоновых задач не закрывать одним наличием отдельного пула; производительность — одним удалённым mutex или барьером.

Обновлять также сводки и таблицы аудита, если они повторяют изменённые пункты. Остальные замечания исходного документа сохранять. До реализации ни один подтверждённый дефект этим планом не закрывается.
