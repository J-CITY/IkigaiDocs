---
title: ECS - World, хранилище компонентов и планировщик систем
description: Низкоуровневый ecsModule - сущности и handle, Archetype/Sparse хранилища, WeakPtr, фазы и расписание систем, проверка доступа, CommandBuffer, события и связи
verified_at: c5ac025c
---

# ECS: World, хранилище компонентов и планировщик систем

## 1. Назначение и границы

Страница описывает `src/engine/ecsModule/` - самый нижний слой ECS: `World`, идентификаторы сущностей и компонентов, хранение, итерацию, расписание систем и отложенные команды. Что **не** входит: игровая обёртка `ECS::Object`, `ComponentBase`, `ComponentCatalog` (см. [Objects и компоненты](objects-components.md)), сцены ([сцены](scenes.md)), пул задач ([задачи](tasks.md)).

!!! info "Вывод"
    С первого черновика `ecsModule` переписан: добавлены поколения (generation) сущностей и компонентов с handle-типами, эпохи доступа к хранилищу (`StorageScope`), проверка объявленного доступа систем во время выполнения, фазы вместо трёх `onUpdate/onFixedUpdate/onLateUpdate`, топологическое расписание с `runBefore/runAfter`, ресурсы систем, индексированная раскладка архетипов (`ArchetypeLayout::SharedRows`) и пакетные операции. **Но production-движок по-прежнему использует лишь часть:** все 77 вызовов `ComponentCatalog::enroll<T>` регистрируют `Sparse`, мир создаётся с `ArchetypeLayout::PerColumn`, итерация идёт через `getComponentsArray<T>()`. Архетипы и `SharedRows` задействуют демо `src/EcsDemo.h`, юнит-тесты и бенчмарки `testModule/`.

## 2. Место в архитектуре

```mermaid
flowchart TD
    core["Core<br/>coreModule/core/core.cpp"] --> world["World"]
    world --> cm["ComponentManager"]
    world --> sm["SystemManager"]
    cm --> rec["EntityRecords<br/>(страничный индекс)"]
    cm --> arch["Archetype tables<br/>mMaskToArchetype"]
    cm --> sparse["Sparse arrays<br/>mSparseArrays"]
    cm --> ev["EventManager"]
    cm --> rel["RelationManager"]
    sm --> sched["Schedule: PhaseSchedule[phase] -> Batch[]"]
    sched --> ex["SystemBatchExecutor<br/>(инъекция из Core)"]
    ex --> ts["TaskSystem::JobBatch"]
    scene["Scene::runScheduledPhase"] -->|"runPhase(phase, dt, ctx)"| sm
```

`World` владеет `SystemManager` (`unique_ptr`) и `ComponentManager` (`shared_ptr`, чтобы отложенные команды держали слабую ссылку, `src/engine/ecsModule/world.h:L31-L32`, `src/engine/ecsModule/world.cpp:L10-L13`). Главный `World` создаётся в `Core::Core` как `World(ArchetypeLayout::PerColumn, batchExecutor)` и кладётся в `ServiceManager` (`src/engine/coreModule/core/core.cpp:L359`, `:L367`). Второй `World` создаётся для кэша загрузочной сцены (`src/engine/sceneModule/sceneLoading.cpp:L394`), поэтому код не должен считать мир единственным. Исполнитель параллельных пакетов систем теперь **инъектируется**, а не берётся из `ServiceManager` внутри `ecsModule`: `ECS::makeTaskSystemBatchExecutor` (`src/engine/coreModule/ecs/systemBatchExecutor.cpp:L31-L74`).

## 3. Основные типы

| Тип | Место | Роль |
|---|---|---|
| `World` | `src/engine/ecsModule/world.h:L14-L33` | Фасад: `createEntity`, `registerEntity`, `destroyEntity` (отложенный при активном буфере, `world.cpp:L35-L48`), `system<...>()` |
| `Entity`, `EntityHandle` | `src/engine/ecsModule/entityManager.h:L15-L38`, `:L40-L57` | `Entity` - `Id<Entity>` в `[1, INT_MAX]` (`:L7-L10`); `EntityHandle` = id + владелец + generation регистрации |
| `ArchetypeLayout` | `src/engine/ecsModule/entityManager.h:L13` | `PerColumn` (по умолчанию) или `SharedRows` (общий индекс строк архетипа) |
| `Signature` | `src/engine/ecsModule/signature.h:L11-L159` | Динамический битсет, ключ архетипа |
| `Component` | `src/engine/ecsModule/componentManager.h:L41-L49` | База компонента; наследует `ControlBlockHandler` |
| `ComponentHandle<T>` | `src/engine/ecsModule/componentHandle.h:L10-L30` | Handle экземпляра: владелец + тип + generation; разрешается через менеджер |
| `ComponentArray<T>` | `src/engine/ecsModule/componentArray.h:L14-L474` | Плотный массив `T` (`ChunkList`, блок 1024) + индекс сущности + generation каждой строки |
| `Archetype`, `Record` | `src/engine/ecsModule/componentManager.h:L51-L87`, `:L89-L95` | Таблица колонок для маски; запись сущности (архетип, generation, строка) |
| `ComponentManager` | `src/engine/ecsModule/componentManager.h:L97-L1417` | Хранилища, итерация, события, связи, синглтоны, handle |
| `ControlBlock`, `WeakPtr<T>` | `src/engine/ecsModule/weakPtr.h:L14-L38`, `:L93-L237` | Слабая ссылка (теперь в `ecsModule`, пространство имён `UTILS`) |
| `SystemPhase`, `System`, `SystemManager` | `src/engine/ecsModule/systemManager.h:L28-L48`, `:L54-L152`, `:L154-L251` | 18 фаз, базовая система, расписание |
| `MultiPhaseSystem`, `SystemBuilder` | `src/engine/ecsModule/systemBuilder.h:L7-L109`, `:L111-L160` | Лямбда-системы по набору компонентов |
| `Read/Write/Exclude`, `QueryReference` | `src/engine/ecsModule/access.h:L5-L41` | Декларация доступа; `Read<T>` даёт `const T&` |
| `SystemScheduleView`, `buildSystemBatches` | `src/engine/ecsModule/systemAccessConflict.h:L15-L33`, `src/engine/ecsModule/systemManager.cpp:L364-L378` | Входные данные и жадная раскладка батчей |
| `SystemAccessScope` | `src/engine/ecsModule/systemAccessScope.h:L16-L65` | Проверка доступа к компонентам и ресурсам во время выполнения |
| `CommandBuffer` | `src/engine/ecsModule/commandBuffer.h:L17-L95` | Отложенные команды, `PendingEntity`, `EntityHandle`-цели |
| `SystemBatchExecutor` | `src/engine/ecsModule/systemBatchExecutor.h:L9` | Колбэк, исполняющий пакет систем параллельно |

## 4. Потоки данных и последовательности вызовов

### 4.1 Сущность, handle и поколения

`Entity` - число. `Entity::create()` берёт значение из `IdGenerator<Entity>`, `Entity(ID)` принимает готовое и **двигает счётчик вперёд** (`observeLoaded`), чтобы новые идентификаторы не пересеклись с загруженными (`src/engine/ecsModule/entityManager.h:L22-L30`, `src/engine/utilsModule/idGenerator.h:L76-L86`). Номера по-прежнему не переиспользуются; при исчерпании диапазона `IdSequence` бросает `overflow_error` (`idGenerator.h:L62-L75`). Комментарий `idGenerator.h:L12` оставляет generation «отдельным сервисом» - им стал `EntityHandle`.

Generation выдаётся при регистрации сущности в мире: `mNextEntityGeneration` (`src/engine/ecsModule/componentManager.h:L257`, `:L1102-L1127`). `getEntityHandle` возвращает handle по `Record`, `resolveEntity` сверяет владельца и generation и возвращает `nullopt` для устаревшего (`:L1134-L1154`). Так отложенное уничтожение, поставленное в буфер, пропускается, если сущность к моменту выполнения уже умерла и номер занят другой регистрацией (`src/engine/ecsModule/world.cpp:L35-L48`).

Компоненту generation выдаёт `ComponentArray` из статической последовательности при вставке (`componentArray.h:L241-L248`); `getComponentHandle<T>` собирает handle, `resolveComponent` возвращает указатель, только если сущность и компонент живы и generation совпал (`componentManager.h:L1156-L1206`). Handle - предпочтительный способ хранить ссылку на компонент: `Object` хранит `ComponentHandle<Component>` вместо `WeakPtr` (`src/engine/coreModule/ecs/object.h:L260-L261`).

`EntityRecords` - четырёхуровневый страничный индекс записей (страница 256 записей), адреса записей стабильны; для разреженных чужих id используется компактная хэш-таблица, пока не набрана плотная серия (`componentManager.h:L103-L247`, `componentManager.cpp:L47-L74`).

### 4.2 Archetype против Sparse

`ComponentManager` хранит оба варианта: `mMaskToArchetype` (маска -> таблица), `mDefaultArraysArchetype` (прототип колонки) и `mSparseArrays` (тип -> единственный массив), режим хранится в `mComponentStorageType` (`componentManager.h:L286-L297`). Sparse-массив теперь использует `SparseRowIndex` - двухуровневый страничный индекс `id -> строка` вместо `unordered_map` (`src/engine/ecsModule/sparseRowIndex.h:L10-L40`, включается в `registerComponent`, `componentManager.h:L721-L723`).

```cpp
// src/engine/ecsModule/componentManager.h:L701-L732 (сокращено)
	template <typename T> void registerComponent(StorageType type = StorageType::Archetype) {
		const StorageScope mutation(*this, StorageAccess::Mutation);
		ComponentType id = getComponentType<T>();
		if (const auto existing = mComponentStorageType.find(id); existing != mComponentStorageType.end()) {
			if (existing->second != type) {
				throw std::logic_error("Conflicting component storage registration");
			}
			return;
		}
		/* ... прототип массива ... */
		if (type == StorageType::Sparse) {
			prototype->mSparseRows.emplace();
		}
		auto& pools = type == StorageType::Archetype ? mDefaultArraysArchetype : mSparseArrays;
```

| Свойство | Archetype | Sparse |
|---|---|---|
| Где лежит | колонка в таблице маски сущности | один массив на тип на весь мир |
| Бит в маске | да (`addComponentToArchetypeMaskImpl`, `:L328-L334`) | нет |
| Добавление / удаление | смена маски: перенос колонок (`moveEntity`, `:L374-L403`; для `SharedRows` - `commitIndexedTransition`, кэш переходов `Archetype::mTransitions`, `:L78-L86`) | вставка в конец / swap-and-pop строки |
| Итерация `forEach` | по таблицам, чья маска содержит запрошенные типы | по массиву типа; смешанные запросы ведёт самый маленький Sparse-пул (`:L1312-L1381`) |

!!! abstract "Теория"
    Это та же развилка, что в других движках. Bevy называет её `StorageType::Table` и `StorageType::SparseSet`: таблица быстрее при обходе, sparse set дешевле при частом добавлении/удалении. Подробный разбор: Sander Mertens, «Building an ECS #2: Archetypes and Vectorization» (2020). Sparse set: P. Briggs, L. Torczon, «An efficient representation for sparse sets», ACM LOPLAS 2(1-4), 1993.

**Режим по умолчанию - всё ещё Archetype, и это ловушка.** Незарегистрированный тип при первом использовании автоматически получает Archetype (`ensureComponentRegistered`, `componentManager.h:L305-L313`). Новое: повторная `registerComponent` с **другим** режимом теперь бросает `logic_error` вместо молчаливого игнорирования (`:L706-L711`). Для `SharedRows` Archetype-компонент обязан иметь `noexcept` перемещение и деструктор (`:L713-L717`). Комментарий демо «Unregistered components default to Sparse» исправлен: демо регистрирует типы явно (`src/ecsDemo/example.cpp:L15-L19`).

!!! info "Вывод"
    Каждый из 77 вызовов `ComponentCatalog::enroll<T>` (в 76 строках `.cpp` под `src`) использует `StorageType::Sparse`: либо по умолчанию параметра `enroll` (`src/engine/coreModule/ecs/componentCatalog.h:L63`), либо явно (например `src/engine/coreModule/ecs/components/transform.cpp:L574`). Два умолчания различаются: у `ComponentCatalog::enroll` - `Sparse`, у низкоуровневого `ComponentManager::registerComponent` - `Archetype` (`src/engine/ecsModule/componentManager.h:L701`); каталог всегда передаёт режим явно. `StorageType::Archetype` в `src/` встречается только в демо `src/ecsDemo/example.cpp:L17-L18`. `Core` применяет регистрацию через `ComponentCatalog::applyStorage(*world)` (`src/engine/coreModule/core/core.cpp:L371`). В реальной сцене `mMaskToArchetype` содержит единственную пустую маску. Причины выбора в коде не записаны; правдоподобная: компоненты сцены большие, редко совпадают наборами и часто добавляются/удаляются редактором и скриптами.

### 4.3 ComponentArray, swap-and-pop и WeakPtr

`ComponentArray<T>` хранит `ChunkList<T>` (блоки по 1024 элемента, адреса не меняются при росте, `componentArray.h:L14-L16`, `src/engine/utilsModule/chunkList.h:L7-L8`), `entityToIndexInArray` либо `SparseRowIndex`, `indexToEntity` и `mGenerations` (`componentArray.h:L468-L473`). Для Sparse и независимых колонок удаление - swap-and-pop (`eraseRow`, `:L435-L449`); колонки `SharedRows` редактируются только менеджером (`requireIndependentRows`, `:L235-L239`).

Стабильность `WeakPtr` обеспечена **обменом** блоков управления, а не копированием: при перемещении элемента `swapControlBlocks` меняет `ControlBlock` у источника и приёмника и перенацеливает `mPtr` (`src/engine/ecsModule/weakPtr.cpp:L32-L43`, вызов `relocateWeakReferences`, `componentArray.h:L378-L382`). При удалении `invalidateWeakReferences` обнуляет `mPtr` (`weakPtr.cpp:L45-L54`), и `WeakPtr::isAlive()` становится ложным, а разыменование бросает `bad_weak_ptr` (`weakPtr.h:L194-L227`). `mPtr` и счётчик атомарные, но комментарий в коде оговаривает: изменение хранилища происходит вне параллельной итерации (`weakPtr.cpp:L33`). Копирование и перемещение `ControlBlockHandler` больше не делит блок: копия получает собственную идентичность (`weakPtr.cpp:L5-L15`; комментарий `weakPtr.h:L31`).

!!! abstract "Теория"
    Это вариант «indirection handle»: ссылка проходит через дополнительный блок в куче и платит за стабильность адреса разыменованием и атомарным счётчиком. Альтернатива без кучи - индекс + generation, именно её реализует `ComponentHandle`. См. Niklas Frykholm, Bitsquid, «Managing Decoupling Part 4: The ID Lookup Table» (2011).

### 4.4 Эпохи доступа: `StorageScope`

Все публичные операции берут `StorageScope` двух видов: `Query` (несколько одновременных читателей) и `Mutation` (эксклюзив): атомарный счётчик `mStorageUsers`, `-1` означает мутацию (`componentManager.h:L258-L282`, реализация `componentManager.cpp:L519-L580`). Структурное изменение внутри запроса бросает `logic_error` («must be deferred during a query»), а во время разделяемого исполнения систем - тоже (`componentManager.cpp:L530-L541`). `beginStructuralChange()` позволяет удерживать резервацию на время цепочки lifecycle-колбэков (`componentManager.h:L667-L670`); так делают `Object::addComponent`, `removeComponentNow`, `dispose`, `Scene::insertObject` (`src/engine/coreModule/ecs/object.h:L103`, `:L201`, `src/engine/sceneModule/scene.cpp:L531`).

### 4.5 Итерация

`forEach<Cs...>(fn)` (`componentManager.h:L1249-L1394`): для каждого типа определяется режим; все Archetype-типы входят в маску, **любой** Sparse-тип теперь допустим на любой позиции. Если Sparse-типов нет - плотный обход чанками (`visitDense`, `:L531-L553`); если есть - запрос ведёт самый маленький Sparse-пул, и по цене сравниваются два плана: пройти таблицы архетипов либо идти по строкам пула с поиском записи сущности (`:L1312-L1381`). Для двух Sparse-типов - `visitSparsePair` (`:L593-L611`). Старое ограничение «Sparse на первом месте даёт пустой обход» **снято**. `Exclude<T>` не поддерживается в `forEach` (`static_assert`, `:L1252`). Порядок обхода не гарантирован (комментарий `:L1248`).

Мутация структуры внутри `forEach` запрещена и бросает исключение (см. 4.4), поэтому такие операции откладывают через `CommandBuffer`. Для одиночного Sparse-типа остаются `forEachSparse<T>` (`:L674-L689`) и `getComponentsArray<T>()` - ссылка на `ComponentArray` для range-`for` (`:L1396-L1405`, бросает, если у типа нет Sparse-пула). Именно её используют штатные системы, например `PropertyAnimationSystem` (`src/engine/coreModule/ecs/systems/propertyAnimationSystem.cpp:L19-L25`).

### 4.6 Добавление и удаление компонента

`addComponent<T>(entity, T&&)` для `Component`-наследников возвращает `WeakPtr`, для остальных - `ComponentHandle` (`componentManager.h:L773-L788`). Ядро - `addRvalueComponents`: проверка дубликатов («Sparse component is already present» - повторное добавление Sparse-компонента теперь **ошибка**, `:L882-L893`), вычисление целевого архетипа, вставка и **после** вставки событие `OnAdd` (`:L923-L932`). `removeComponents<T>` шлёт `OnRemove` **до** удаления, затем меняет маску и удаляет Sparse-данные (`:L941-L973`). `destroyEntity` обходит все Sparse-массивы, затем колонки архетипа, `RelationManager` и стирает запись (`:L1208-L1246`), поэтому цена растёт с числом зарегистрированных Sparse-типов (в движке - 77). Пакетная вставка одного значения многим сущностям: `addArchetypeComponentBatch` (`:L800-L865`, только для архетипных типов).

### 4.7 Фазы, расписание и батчи

`System` имеет метаданные планировщика: `mReads`, `mWrites`, `mPriority`, `mExclusiveBatch`, `mPreferInline`, `mValidateAccess`, а также ресурсы (`readsResource<T>`, `writesResource<T>`) и рёбра `runBefore/runAfter` (`src/engine/ecsModule/systemManager.h:L96-L131`). Фазы перечислены в `SystemPhase`: `Awake, Start, SceneStart, BeginFrame, ObjectFixedUpdate, FixedUpdate, Physics3D, Physics2D, FinishFixedUpdate, Update, BeforeObjectUpdate, ObjectUpdate, AfterObjectUpdate, Present, ObjectLateUpdate, LateUpdate, Destroy, Legacy` (`:L28-L48`). По умолчанию система участвует в `Awake/Start/FixedUpdate/Update/LateUpdate/Destroy/Legacy` (`systemManager.cpp:L43-L46`), остальные фазы включаются `setPhases`. Вызывает фазы `Scene::runScheduledPhase` (`src/engine/sceneModule/scene.cpp:L177-L195`), а не `App`.

**Построение расписания** (`SystemManager::rebuildBatches`, `systemManager.cpp:L380-L476`): строится граф предшественников из `runAfter/runBefore` (неизвестное имя - `logic_error`); для каждой фазы берутся участвующие системы, пути через системы, не участвующие в фазе, сохраняются; порядок - топологическая сортировка с приоритетной очередью по `(priority, порядок регистрации)`, цикл зависимостей - исключение (`orderSystems`, `:L313-L354`). Затем жадная раскладка (`buildSystemBatches`, `:L364-L378`): система открывает новый батч, если она `exclusive`, батч пуст, либо она конфликтует с **любым** членом **последнего** батча или зависит от него; конфликт - `systemsAccessConflict` (`:L358-L361`): система без объявленного доступа (`declaresAccess() == false`) конфликтует со всеми; иначе write/read или write/write по компонентам либо по ресурсам (`:L295-L311`).

!!! info "Вывод"
    Алгоритм по-прежнему **жадный и локальный** по доступу (сравнение только с последним батчем), но порядок теперь определяется графом зависимостей, а не одним приоритетом, и расписание хранится отдельно для каждой фазы, а не одно на все. Это ближе к Bevy schedule graph, но параллелизм всё ещё ищется только в хвосте батча. См. урок [Планирование систем](../../course/c1-architecture/system-scheduling.md).

Зависимости `MultiPhaseSystem<Cs...>` берёт из шаблонных параметров: `ReadOnly` -> `mReads`, иначе `mWrites` (`src/engine/ecsModule/systemBuilder.h:L55`). **`Read<T>` теперь проверяется компилятором:** лямбда получает `QueryReference<C>`, то есть `const T&` для `Read<T>` (`src/engine/ecsModule/access.h:L41`, `systemBuilder.h:L10-L11`). Расписание перестраивается лениво при первом `runPhase` после изменения (`systemManager.cpp:L146-L150`).

### 4.8 Выполнение фазы и CommandBuffer

```mermaid
sequenceDiagram
    participant Sc as Scene::runScheduledPhase
    participant SM as SystemManager::runPhase
    participant EX as SystemBatchExecutor
    participant J as JobBatch (TaskSystem)
    Sc->>SM: runPhase(phase, dt, ctx)
    SM->>SM: lockScheduleForChange, rebuildBatches если dirty
    loop для каждого Batch
        alt в батче одна система
            SM->>SM: runSystem(inline) со своим CommandBuffer
            SM->>SM: buffer.execute(world)
        else несколько систем
            SM->>EX: names, runJob (если !preferInline)
            EX->>J: по job на систему, wait
            SM->>SM: execute буферов по порядку батча
        end
    end
```

`runPhase` (`systemManager.cpp:L140-L292`) делает снимок расписания, помечает фазу активной (повторный вход в ту же фазу - `logic_error`, `:L105`) и для каждого батча: одна система выполняется inline; несколько - через `mBatchExecutor`, если он задан, батч не `preferInline` и текущий поток не держит структурную резервацию (`:L226-L243`); без исполнителя или при отказе - последовательно. Каждая система получает **свой** `CommandBuffer`. После батча буферы успешных систем исполняются в порядке расписания даже если соседняя система упала; ошибки сообщаются в порядке: ошибка колбэка, ошибка диспетчеризации, ошибка воспроизведения (`:L250-L286`). Исключение теперь **пробрасывается** (в первом черновике `Future` его проглатывал). Параллельный исполнитель Core описан в [задачах](tasks.md).

Командный буфер расширен: `createEntity()` возвращает `PendingEntity`, `addComponent/removeComponent` принимают `EntityHandle` или `PendingEntity`, `destroyEntity`, произвольный `addCommand`, `appendRanges` для дочерних диапазонов; устаревшие или чужие handle при воспроизведении пропускаются, исключение команды отбрасывает остальные (`src/engine/ecsModule/commandBuffer.h:L17-L65`). Буфер привязан к потоку через `ActiveCommandBufferScope` (`:L97-L126`); `activeCommandBuffer()` возвращает `nullptr` для `Detached`-задач (`:L128-L130`).

Отложенными являются операции, которые сами проверяют активный буфер:

| Операция | Что откладывается | Место |
|---|---|---|
| `World::destroyEntity` | уничтожение по `EntityHandle` | `src/engine/ecsModule/world.cpp:L35-L48` |
| `Object::removeComponent<T>` | `removeComponentNow` по `ComponentHandle` | `src/engine/coreModule/ecs/object.h:L135-L158` |
| `Object::dispose` | `disposeImmediate` | `src/engine/coreModule/ecs/object.cpp:L63-L76` |

Вне системы (активного буфера нет) те же вызовы выполняются немедленно.

**Проверка доступа.** Система в разделяемом батче (и система с `mValidateAccess`) выполняется под `SystemAccessScope` с проверкой: обращение к компоненту или ресурсу, не объявленному в `mReads/mWrites` или `readsResource/writesResource`, бросает `logic_error` («undeclared component access»), живой доступ к миру из чужого потока - тоже (`src/engine/ecsModule/componentManager.cpp:L636-L692`, включение `systemManager.cpp:L190-L203`). Неявная гарантия: система без объявлений не может оказаться в одном батче с другой.

!!! warning "Не подтверждено"
    Фазы `Awake`, `Start`, `Destroy` и `SystemManager::run*` (`runAwake`, `runStart`, `runDestroy`, `run`) вызываются только из демо и тестов; в production их не запускает ни `App`, ни `Scene` (поиск по `src/`). `Scene::go()` требует допуск фазы `SceneStart` (`src/engine/sceneModule/scene.cpp:L146-L148`), но сама `go()` в production не вызывается (см. [сцены](scenes.md)). Поэтому `ScriptSystem::onAwake/onStart/onDestroy` в production-цикле, судя по поиску, не срабатывают. Динамические вызовы поиск не покрывает.

### 4.9 События и связи

`EventManager` хранит `type_index -> shared_ptr<void>` с `Event<const E&>` на каждый тип события (`src/engine/ecsModule/events.h:L23-L68`); `OnAdd<T>` шлётся после вставки, `OnRemove<T>` - перед удалением (`componentManager.h:L642-L652`, `:L925`, `:L944`), и только если у сигнала есть слушатели; `OnSet` определён (`events.h:L18-L22`), но не отправляется. Подписчиков вне `ecsModule` в `src/` нет: `Object` использует собственные `componentAddedEvent/componentRemovedEvent`.

`RelationManager` - `unordered_map<Entity, vector<pair<ComponentType, Entity>>>` с `forEachTarget` и `getTargets` (`src/engine/ecsModule/relationManager.h:L14-L96`). Уничтожение сущности стирает исходящие связи и **линейно** обходит словарь в поисках входящих (`:L80-L96`); комментарий в коде признаёт отсутствие обратной карты. Вне демо связи не используются (`src/ecsDemo/systems.cpp:L22-L26`).

## 5. Жизненный цикл ключевых объектов

- **Entity**: `createEntity` -> регистрация с пустым архетипом и новым generation -> компоненты -> `destroyEntity` стирает запись, строки в Sparse-массивах и колонках, связи; номер не возвращается, `EntityHandle` на неё устаревает.
- **Компонент**: `insert`/`append` (новая generation, `WeakPtr` привязан) -> перемещения (swap-and-pop соседа, смена архетипа; блоки управления обмениваются) -> удаление (`mPtr = nullptr`, handle устаревает).
- **Система**: регистрация (`mIsDirty`) -> расписание фазы при первом `runPhase` -> колбэки фазы каждый кадр; `mIsAwake/mIsStarted` ставятся только в фазах `Awake/Start` (`systemManager.cpp:L164-L189`).
- **Singleton**: `addSingletonComponent<T>` создаёт `unique_ptr<T>` (`componentManager.h:L761-L767`); используется только демо (`src/ecsDemo/example.cpp:L22`).

## 6. Практические примеры

Целиком пример - `src/EcsDemo.h` (класс `Example::EcsDemo`, `:L16-L19`) с реализацией в `src/ecsDemo/example.cpp`, компонентами `src/ecsDemo/components.h` и системами `src/ecsDemo/systems.cpp`. Минимальный сценарий:

```cpp
// src/ecsDemo/example.cpp:L11-L19
	IKIGAI::ECS::World world;
	auto compMgr = world.getComponentManager();
	auto sysMgr = world.getSystemManager();

	// B. Register Components
	// Position and Velocity share archetype columns. Health uses a sparse pool.
	compMgr->registerComponent<Position>(IKIGAI::ECS::StorageType::Archetype);
	compMgr->registerComponent<Velocity>(IKIGAI::ECS::StorageType::Archetype);
	compMgr->registerComponent<Health>(IKIGAI::ECS::StorageType::Sparse);
```

Класс-система из демо (теперь с объявлением доступа через `Write/Read`):

```cpp
// src/ecsDemo/systems.cpp:L5-L18
MovementSystem::MovementSystem() {
	mName = "MovementSystem";
}

void MovementSystem::onUpdate(IKIGAI::ECS::World& world, IKIGAI::ECS::CommandBuffer&, std::chrono::duration<double> dt) {
	// Iterate over all entities with Position and Velocity
	world.getComponentManager()->forEach<IKIGAI::ECS::Write<Position>, IKIGAI::ECS::Read<Velocity>>(
		[&](IKIGAI::ECS::Entity e, Position& pos, const Velocity& vel) {
			pos.x += vel.dx * static_cast<float>(dt.count());
			pos.y += vel.dy * static_cast<float>(dt.count());
		});
}
```

Что стоит увидеть в демо как студенту:

1. `MovementSystem` не заполняет `mReads/mWrites`, поэтому она (как любая система без объявленного доступа) получит **отдельный** батч (`declaresAccess() == false`, `src/engine/ecsModule/systemAccessConflict.h:L25-L27`).
2. `FollowerSystem`, созданная `world.system<Read<Position>, Write<Velocity>>("FollowerSystem")` (`src/ecsDemo/systems.cpp:L26-L28`), объявляет доступ типами, и компилятор запрещает ей писать `Position`.
3. Результат читается через `ComponentHandle`: `compMgr->resolveComponent(position)` (`src/ecsDemo/example.cpp:L85`), а не через сырую ссылку.
4. Шаг интегрирования демо - `1.0 / 60.0` секунды (`:L78`); в первом черновике здесь стояло 16 секунд, это исправлено.

Как добавить свою систему на Sparse-компоненте (по образцу `PropertyAnimationSystem`): задать `mName`, `setPhases`, `mPriority`, заполнить `mReads/mWrites` (или `mExclusiveBatch`), обойти `getComponentsArray<T>()` (`src/engine/coreModule/ecs/systems/propertyAnimationSystem.cpp:L9-L25`), добавить `registerSystem<T>()` рядом с остальными (`src/engine/coreModule/core/core.cpp:L377-L386`). Список штатных систем - в [Objects и компоненты](objects-components.md), раздел 4.5.

## 7. Конфигурация

JSON-ключей, CLI-флагов и CMake-опций у `ecsModule` нет: приоритеты, эксклюзивность, хранилище и раскладка задаются в коде. От окружения зависит `__EMSCRIPTEN__` (пустой `SystemBatchExecutor`, батчи идут последовательно, `src/engine/coreModule/ecs/systemBatchExecutor.cpp:L32-L35`) и готовность `TaskSystem` (`:L40-L43`).

## 8. Ограничения и типичные ошибки

- **Регистрация хранилища должна совпасть.** Повторная регистрация с другим режимом - `logic_error`; регистрация после первого использования невозможна (тип уже получил Archetype).
- **Структурные изменения внутри запроса или системы запрещены** и бросают исключение; используйте `CommandBuffer`, `World::destroyEntity`, `Object::removeComponent`.
- **Ссылка/указатель на компонент не живёт дольше следующей мутации** хранилища; храните `ComponentHandle` и вызывайте `resolveComponent`, либо `WeakPtr` + `isAlive()`.
- **Системы без `mReads/mWrites` выполняются в одиночку**, как и системы с `mExclusiveBatch`; недекларированный доступ в разделяемом батче - исключение.
- **Только владеющий поток** (`mOwnerThread`) может обращаться к живому миру вне системы (`componentManager.cpp:L643-L645`).

!!! info "Вывод"
    Штатный набор регистрируется в `src/engine/coreModule/core/core.cpp:L377-L386`: `ScriptSystem` (приоритет 0, exclusive, при `USE_LUA`), `GuiLayoutSystem` (5), `GuiInputSystem` (11), `GuiWidgetSystem` (12), `GuiFieldSystem` (13), `GuiAnimationSystem` (14) - все пять из `guiModule` и все exclusive (`src/engine/guiModule/guiInputSystem.cpp:L110-L116`, `guiWidgetSystem.cpp:L54-L67`, `guiFieldSystem.cpp:L39-L50`, `guiAnimationSystem.cpp:L10-L25`), `PropertyAnimationSystem` (15, **exclusive**), `InputSystem` (20, exclusive) и три аудио-системы (`registerAudioSystems`). Также регистрируются системы сцены `Scene.Object.*` и `Environment/Surface/Ragdoll/Character/Destruction/Physics*` (`src/engine/coreModule/ecs/sceneSimulationHost.cpp:L113-L231`); все они - `SceneSystem` с `setLegacyImmediateExecution()` (`src/engine/sceneModule/scene.cpp:L21-L28`), то есть планировщик считает их exclusive (`src/engine/ecsModule/systemManager.cpp:L405`). `LogicSystem` в производственном коде **больше не регистрируется** (в `src/` нет ни одной ссылки, кроме его собственных файлов). Единственный реальный многосистемный батч - две аудио-gather-системы `AudioListenerGatherSystem` и `AudioSourceGatherSystem` (не exclusive, одинаковый приоритет, но `mPreferInline = true`, поэтому и они исполняются inline, `src/engine/coreModule/ecs/systems/audioSystem.cpp:L44-L48`, `:L76-L80`); пул потоков для систем реально использовался бы, только когда в одном батче окажутся несколько систем без `mPreferInline`, а в штатном наборе такого батча нет: все остальные системы exclusive или legacy.

- **Исправлено с первого черновика (подозрения сняты):** (1) расхождение момента исполнения буфера между режимом с пулом и без - теперь буфер каждой системы исполняется после её батча в обоих режимах (`src/engine/ecsModule/systemManager.cpp:L206-L286`); (2) общий для миров id типа при счётчике менеджера - id выдаётся из `IdGenerator<ComponentManager>` одинаково для всех миров, а `getArchetype` создаёт колонки по `mDefaultArraysArchetype` (`src/engine/ecsModule/componentManager.h:L691-L699`, `:L1082-L1090`).

!!! bug "Подозрение"
    `mSignatures` нигде не заполняется: поле читается только в `getSignature` (`src/engine/ecsModule/componentManager.h:L254`, `:L1407-L1416`), то есть метод всегда возвращает пустую сигнатуру. Наблюдение по поиску, вердикта нет.

## 9. Связанные уроки курса

- C1.2 «Хранилище ECS: archetype, sparse set, swap-and-pop» - [теория и сравнение](../../course/c1-architecture/ecs-storage.md).
- C1.3 «Планирование систем: конфликты доступа и батчи» - [жадная раскладка и DAG](../../course/c1-architecture/system-scheduling.md).
- Вышележащий слой (`Object`, `ComponentBase`, `ComponentCatalog`): [objects-components.md](objects-components.md).
- Как кадр вызывает фазы: [app-lifecycle.md](app-lifecycle.md), [сцены](scenes.md).
