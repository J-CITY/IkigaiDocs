---
title: Object, компоненты и ComponentCatalog
description: Игровая обёртка над ECS - Object, ComponentBase, хуки жизненного цикла, реестр ComponentCatalog, чтение и запись компонентов сцены, штатные системы и руководство по написанию компонента
verified_at: c5ac025c
---

# Object, компоненты и ComponentCatalog

## 1. Назначение и границы

Страница описывает слой `src/engine/coreModule/ecs/`, который превращает «голый» `ecsModule` (см. [ECS](ecs.md)) в игровую модель: `ECS::Object` (узел сцены), `ComponentBase` (база игровых компонентов с хуками `onAwake/onStart/...`) и `ComponentCatalog` (реестр, знающий, как создать, прочитать, записать и показать компонент). Сцены, загрузка и иерархия `Scene` - в [сценах](scenes.md); рефлексия и сериализация как инфраструктура - в отдельных страницах.

!!! info "Вывод"
    Движок имеет **два** параллельных механизма «обновить компонент»: (1) ECS-системы (`System`, обход массивов компонентов) и (2) виртуальные хуки `ComponentBase::onUpdate`, которые дёргает `Object` по `std::map` своих компонентов. Первое - «данные снаружи, логика в системе», второе - «логика внутри компонента». Оба живут одновременно, а хуки (2) сами исполняются как **системы сцены** `Scene.Object.*` (`src/engine/sceneModule/scene.cpp:L182-L187`). Главные изменения с первого черновика: JSON-формат объекта и компонентов теперь читает не `Object`, а загрузчик сцены (`sceneObjectDescriptor`) через записи каталога; `Object` хранит `ComponentHandle` вместо `WeakPtr`; набор штатных систем и их регистрация изменились.

## 2. Место в архитектуре

```mermaid
flowchart TD
    json["scene.json<br/>Components[]"] --> sod["sceneObjectDescriptor.cpp<br/>ParseSceneObject"]
    sod --> cat["ComponentCatalog<br/>(синглтон-реестр)"]
    cat -->|"Record::read -> Descriptor"| sod
    sod -->|"AddSceneComponent -> Record::apply"| obj["Object"]
    obj -->|"addComponent<T>"| cm["ComponentManager<br/>(ecsModule)"]
    obj --> mc["mComponents<br/>map&lt;type_index, ComponentHandle&gt;"]
    scene["Scene::simulateFrame"] -->|"runPhase(ObjectUpdate...)"| sys["Scene.Object.* системы"]
    sys -->|"Object::onUpdate"| obj
    cat -->|"reflection.registerType"| rm["ReflectionManager"]
    cat -->|"applyStorage(world)"| cm
    wr["WriteSceneObject"] -->|"Record::write"| cat
```

## 3. Основные типы

| Тип | Место | Роль |
|---|---|---|
| `ECS::Object` | `src/engine/coreModule/ecs/object.h:L24-L264` | `shared_ptr`-узел: имя, тег, флаги, родитель/дети, `Entity`, карта handle компонентов |
| `Object::Descriptor` | `src/engine/coreModule/ecs/object.h:L26-L33` | Только поля объекта: `Name`, `Tag`, `Id`, `ParentId`, `IsActive`, `IsVisible`. Компонентов и serde в нём **нет** |
| `SceneObjectDocument` | `src/engine/sceneModule/sceneObjectDescriptor.h:L7-L22` | serde-описание объекта в JSON: поля `Object::Descriptor` + `Components` как сырой JSON |
| `SceneObjectDescriptor`, `SceneComponentDescriptor` | `src/engine/sceneModule/sceneObjectDescriptor.h:L24-L31` | Разобранный объект: тип компонента + типизированный `Descriptor` |
| `ComponentBase` | `src/engine/coreModule/ecs/components/component.h:L26-L67` | База игровых компонентов: хуки, `getName()`, `obj`, пустой `Descriptor` |
| `GetType<T>`, `GetComponentName<T>` | `src/engine/coreModule/ecs/components/component.h:L69-L75` | Шаблонные точки специализации; по умолчанию возвращают `""` |
| `ComponentCatalog` | `src/engine/coreModule/ecs/componentCatalog.h:L35-L86` | Реестр записей `Record` с индексами по имени, `GetType`, `typeKey`, `type_index` |
| `ComponentCatalog::Record` | `src/engine/coreModule/ecs/componentCatalog.h:L40-L57` | `registerStorage`, `read`, `apply`, `write`, `create`, `remove`, `resolve`, `prepare`, `bindTimelineProperty` |
| `ComponentCatalog::enroll<T>` | `src/engine/coreModule/ecs/componentCatalog.h:L63`, `:L88-L149` | Заполняет `Record`, регистрирует тип в `ReflectionManager` |
| `System` (ECS) | `src/engine/ecsModule/systemManager.h:L54-L152` | Штатные системы наследуют его (раздел 4.5) |
| `RegisterSceneComponentReflection` | `src/engine/coreModule/ecs/componentReference.cpp:L91-L103` | Регистрирует методы компонентов по имени для вызова из данных |
| `PropertyRegistry`, `PropertyBinding` | `src/engine/coreModule/ecs/componentReference.h:L1-L54` | Привязка свойств компонентов по ссылке `{ObjectId, Component, Property}` |

## 4. Потоки данных и последовательности вызовов

### 4.1 Загрузка объекта из JSON

```mermaid
sequenceDiagram
    participant SL as sceneLoading / appendDocument
    participant SO as sceneObjectDescriptor.cpp
    participant CC as ComponentCatalog
    participant S as Scene
    participant O as Object
    participant CM as ComponentManager
    SL->>SO: ReadSceneObjectDescriptor(json)
    SO->>SO: ApplyPatches, проверка фич, DeserializeJson<SceneObjectDocument>
    loop каждый элемент Components[]
        SO->>CC: findInJson - ключ "<Name>Type"
        CC-->>SO: Record
        SO->>CC: Record::read(json) -> Descriptor
    end
    SL->>S: createDeferredObject(descriptor)
    S->>O: Object(descriptor, world, deferred=true)
    SL->>SO: AddSceneComponent(object, component)
    SO->>CC: findByType(type)->apply(object, Descriptor)
    CC->>O: addComponent<T>(descriptor)
    O->>CM: addComponents<T>(entity, T&&)
```

**Чтение JSON больше не живёт в `Object`.** `ReadSceneObjectDescriptor` применяет патчи, проверяет, что сцена не требует отключённых функций (Lua, IkigaiScript, 2D/3D-физика) и десериализует `SceneObjectDocument` (`src/engine/sceneModule/sceneObjectDescriptor.cpp:L71-L97`, проверки `:L14-L36`, `:L37-L52`). `ParseSceneObject` для каждого элемента `Components` вызывает `findInJson` и `Record::read`; неизвестный компонент - исключение с подсказкой про фичи сборки (`:L55-L69`). `findInJson` перебирает ключи, ищет совпадение с `typeKey` записи, проверяет, что значение - строка, равная имени или `GetType`, два совпавших ключа - исключение (`src/engine/coreModule/ecs/componentCatalog.cpp:L57-L80`). Затем `Scene::createDeferredObject` создаёт оболочку (`src/engine/sceneModule/scene.cpp:L334-L339`), а `AddSceneComponent` вызывает `Record::apply` (`sceneObjectDescriptor.cpp:L108-L110`). Запись: `WriteSceneObject` обходит `object.getComponents()`, зовёт `Record::write` и сортирует компоненты по имени (`:L112-L130`). Загрузчик проверяет флаг `lightweight` и вызывает `Record::prepare` (`src/engine/sceneModule/sceneLoading.cpp:L149-L164`, `:L195-L207`).

### 4.2 Ключ `<Name>Type` в JSON

Запись вычисляет `typeKey = GetComponentName<T>() + "Type"` (`src/engine/coreModule/ecs/componentCatalog.h:L92`). Ключ является **полем** `Descriptor` с этим именем, в котором лежит строка из `GetType<T>()`. Для `AmbientLight` это `AmbientLightType: "class IKIGAI::ECS::AmbientLight"` (`src/engine/coreModule/ecs/components/ambientLight.h:L18-L19`, `:L60-L62`). `Record::read` дополнительно подставляет это поле перед `serde::deserialize`, а `write` записывает в него короткое имя компонента (`componentCatalog.h:L100-L117`). Тип определяется по ключу, остальные ключи объекта - поля дескриптора.

### 4.3 Добавление компонента: `Object::addComponent<T>`

```cpp
// src/engine/coreModule/ecs/object.h:L101-L114
		if (auto found = getComponent<T>(); !found) {
			auto& components = *getWorld().getComponentManager();
			const auto mutation = components.beginStructuralChange();
			auto instance = T(*this, args...);
			if (!mDeferred && getIsActive()) {
				// TODO: call systems methods
				instance.onAwake();
				instance.onEnable();
				instance.onStart();
			}
			components.addComponents<T>(getID(), std::move(instance));

			auto component = getComponent<T>();
			componentAddedEvent.run(component);
```

Шаги: (1) если компонент уже есть, он **возвращается как есть**, замены нет (`:L101`, `:L130-L132`); (2) берётся структурная резервация, компонент строится локально; (3) для активного и не отложенного объекта локальный экземпляр получает `onAwake -> onEnable -> onStart`; (4) экземпляр уходит в `ComponentManager`; (5) срабатывает `componentAddedEvent`, который `Scene::observeComponents` ретранслирует в `Scene::componentChanges` (`src/engine/sceneModule/scene.cpp:L308-L319`); на этот сигнал подписан пространственный индекс рендера (`src/engine/renderModule/sceneRenderData.cpp:L156-L174`); (6) в `mComponents[type_index]` записывается **`ComponentHandle`** (`src/engine/coreModule/ecs/object.h:L124-L127`).

!!! info "Вывод"
    Хуки `onAwake/onEnable/onStart` вызываются на **временном** объекте до вставки в массив. При перемещении `ComponentArray` обменивает блоки управления (см. [ECS, раздел 4.3](ecs.md)), поэтому `WeakPtr`, полученный в `onAwake`, останется валидным, а сырой `this`, сохранённый там же, - нет. Компоненты должны хранить слабые ссылки или повторно вычислять указатели в `onStart`/`onEnable`. Сам `Object` теперь вообще не хранит указатели: `resolveStoredComponent` каждый раз разрешает handle (`src/engine/coreModule/ecs/object.cpp:L363-L365`).

Для объектов, создаваемых загрузчиком через `Scene::createDeferredObject`, `mDeferred = true`: хуки откладываются до `activateLoaded`, который вызывает `onAwake` у всех компонентов, а для активного объекта - `onEnable` и `onStart` (`src/engine/coreModule/ecs/object.cpp:L137-L153`). Переключение `setActive` запускает `recursiveActiveUpdate` (`:L155-L160`, `:L341-L361`).

### 4.4 Удаление компонента и уничтожение объекта

`removeComponent<T>` не удаляет `TransformComponent` (`src/engine/coreModule/ecs/object.h:L137-L139`); при активном `CommandBuffer` удаление откладывается лямбдой по `ComponentHandle` (`:L140-L156`), иначе идёт в `removeComponentNow`. Порядок: структурная резервация, для активного объекта `onDisable`, затем `onDestroy`, `componentRemovedEvent`, `ComponentManager::removeComponents<T>` и стирание из `mComponents` (`:L191-L219`). Callback-и получают живой компонент, потому что удаление данных - последний шаг.

`Object::dispose` (она же из деструктора) при активном буфере откладывает `disposeImmediate` (`src/engine/coreModule/ecs/object.cpp:L63-L76`). Тот вызывает `onDisable`/`onDestroy`, `destroyedEvent`, отсоединяет детей и родителя, шлёт `componentRemovedEvent` по всем компонентам и `ComponentManager::destroyEntity` (`:L78-L119`).

### 4.5 Хуки на кадре и штатные системы

Фазы запускает `Scene` (`src/engine/sceneModule/scene.cpp:L197-L251`); сами хуки объектов - системы сцены:

| Шаг | Что вызывается | Откуда |
|---|---|---|
| fixed | фаза `ObjectFixedUpdate` -> `Object::onFixedUpdate` -> `ComponentBase::onFixedUpdate` | `scene.cpp:L203-L206`, `:L240-L242`, система `Scene.Object.FixedUpdate` `:L184` |
| fixed | фаза `FixedUpdate` (ECS-системы) | `scene.cpp:L206` |
| fixed | физика 3D/2D, `FinishFixedUpdate` | `scene.cpp:L207-L215` |
| update | фаза `Update`, затем `BeforeObjectUpdate`, `ObjectUpdate` (`Object::onUpdate`), `AfterObjectUpdate` | `scene.cpp:L220-L221`, `:L230-L238` |
| late | `Scene::lateUpdate` -> фаза `ObjectLateUpdate` (`Object::onLateUpdate`), затем `LateUpdate` | `scene.cpp:L226-L227`, `:L249-L251` |

Хуки `Object::onUpdate/onFixedUpdate/onLateUpdate` выполняются только для **активного** объекта и перебирают `std::map<std::type_index, ComponentHandle<Component>>` (`src/engine/coreModule/ecs/object.cpp:L311-L339`, `src/engine/coreModule/ecs/object.h:L260`). Порядок обхода определяется сравнением `type_index`, поэтому порядок хуков разных компонентов одного объекта **не следует** считать контрактом. Исправлено с первого черновика: `Scene::lateUpdate` теперь вызывается из `simulateFrame` (`scene.cpp:L226`), `ComponentBase::onLateUpdate` срабатывает.

**Штатные ECS-системы** регистрируются в `Core::Core` сразу после `applyStorage` (`src/engine/coreModule/core/core.cpp:L371-L386`):

| Система | Приоритет | Exclusive | Фазы | Доступ | Конструктор |
|---|---|---|---|---|---|
| `ScriptSystem` (только `USE_LUA`) | 0 | да | Awake, Start, FixedUpdate, Update, LateUpdate, Destroy | reads `ScriptComponent` | `src/engine/coreModule/ecs/systems/scriptSystem.cpp:L12-L20` |
| `GuiLayoutSystem` | 5 | да | Update | reads и writes `LayoutComponent` | `src/engine/guiModule/guiLayoutSystem.cpp:L146-L154` |
| `GuiInputSystem` | 11 | да | Update, `runAfter("GuiLayoutSystem")` | без объявленных `mReads/mWrites` | `src/engine/guiModule/guiInputSystem.cpp:L110-L116` |
| `GuiWidgetSystem` | 12 | да | Update, после `GuiInputSystem` | reads `ClipComponent`, `LayoutComponent`; writes чекбокс, слайдер, прогресс, спиннер, scroll view, `TransformComponent`, `VectorShapeComponent`, `InteractionComponent` | `src/engine/guiModule/guiWidgetSystem.cpp:L54-L67` |
| `GuiFieldSystem` | 13 | да | Update, Destroy; после `GuiInputSystem` | writes `GuiTextInputComponent`, `GuiComboBoxComponent`, `InteractionComponent`, `SdfTextComponent` | `src/engine/guiModule/guiFieldSystem.cpp:L39-L50` |
| `GuiAnimationSystem` | 14 | да | Update | reads `InteractionComponent`; writes `GuiAnimationComponent`, Transform, VectorShape, SdfText, Sprite, SpriteAnimate | `src/engine/guiModule/guiAnimationSystem.cpp:L10-L25` |
| `PropertyAnimationSystem` | 15 | **да** | Update | writes `PropertyAnimationComponent` | `src/engine/coreModule/ecs/systems/propertyAnimationSystem.cpp:L9-L17` |
| `InputSystem` | 20 | да | Update | reads `InputComponent` | `src/engine/coreModule/ecs/systems/inputSystem.cpp:L7-L15` |
| `AudioListenerGatherSystem`, `AudioSourceGatherSystem`, `AudioSystem` | `audioPriority` | gather - нет, `AudioSystem` - да | LateUpdate | компоненты + ресурсы (`ListenerFrame`, `SourceFrame`, `AudioManagerAL`), `runAfter` | `src/engine/coreModule/ecs/systems/audioSystem.cpp:L44-L52`, `:L76-L84`, `:L105-L116`, регистрация `:L138-L144` |

`LogicSystem` больше **не регистрируется**: в `src/` нет ни одной ссылки на него вне собственных файлов (`src/engine/coreModule/ecs/systems/logicSystem.cpp`). Вопрос, мёртвый ли это код или он подключается снаружи, оставлен открытым (см. правило проекта про удаление). GUI-системы живут в `guiModule` (`src/engine/guiModule/`); `core.cpp` подключает пять заголовков `gui*System.h` (`src/engine/coreModule/core/core.cpp:L46-L50`) и регистрирует их подряд (`:L379-L383`). Все GUI-системы объявлены `mExclusiveBatch = true`, поэтому параллелизма между ними нет. Все системы обходят `getComponentsArray<T>()`, а не `forEach` (например, `propertyAnimationSystem.cpp:L19-L25`).

**Системы сцены** (`SceneSimulation`) регистрируются лениво при первом запуске фазы (`Scene::runScheduledPhase`, `scene.cpp:L177-L195`): `Scene.Object.FixedUpdate/Update/LateUpdate` и всё, что добавляет `EngineSceneSimulation::registerSystems` (`src/engine/coreModule/ecs/sceneSimulationHost.cpp:L113-L231`). Все они создаются через `RegisterSceneSystem` (`src/engine/sceneModule/scene.cpp:L52-L54`) как `SceneSystem`, у которой в конструкторе вызван `setLegacyImmediateExecution()` (`src/engine/sceneModule/scene.cpp:L21-L28`, `src/engine/ecsModule/systemManager.h:L85-L87`): планировщик трактует её как exclusive (`system.mExclusiveBatch || system.mLegacyImmediateExecution`, `src/engine/ecsModule/systemManager.cpp:L405`) и запускает одну в своём батче. Единственная многосистемная пачка в штатном наборе - две аудио-gather-системы (`mPreferInline = true`, поэтому и они исполняются inline). Системы `BehaviorTree.*` регистрируются только при `USE_AI` (`:L143-L147`, `:L167-L170`); `Character.FixedUpdate` и `VariableContext.Update` без `BehaviorTree.ApplyCommands` регистрируются без предшественника (`:L148-L165`):

| Фаза | Системы (в порядке `runAfter`) |
|---|---|
| `BeginFrame` | `Destruction.BeginFrame` (`:L187-L189`) |
| `BeforeObjectUpdate` | `Surface.BeginFrame` -> `Environment.Update` -> `Ragdoll.Update` -> `Character.Update` -> `Scene.WaitForFrameHook` (`:L120-L135`) |
| `AfterObjectUpdate` | `Particles.Update` (`:L137-L139`) |
| `FinishFixedUpdate` | `BehaviorTree.ApplyCommands` -> `Character.FixedUpdate` -> `VariableContext.Update` -> `BehaviorTree.Update` -> `SkeletalStateGraph.Update` -> `Ragdoll.AfterAnimation` -> `Scene.AfterAnimationHook` (`:L141-L186`; `BehaviorTree.*` - только при `USE_AI`) |
| `Physics3D` | `Destruction.BeforePhysics` -> `Ragdoll.BeforePhysics` -> `Physics3D.Step` -> `Ragdoll.AfterPhysics` -> `Destruction.AfterPhysics` (`:L187-L215`) |
| `Physics2D` | `Physics2D.Step` (`:L220-L224`) |
| `Present` | `Destruction.Present` (`:L216-L218`) |
| `SceneStart` | `Environment.Start` (`:L226-L230`) |

`Physics3DSystem`/`Physics2DSystem` - наследники `System`, но **не** регистрируются в `SystemManager` как отдельные системы: их создаёт `EngineSceneSimulation` лениво, а шаг вызывает системная лямбда `Physics3D.Step` с `CommandBuffer` фазы (`:L195-L204`, `:L245-L275`, `:L276-L292`).

!!! info "Вывод"
    Ручной «топологический порядок» из статических вызовов в `Scene` заменён **декларативным графом** `runAfter` внутри каждой фазы: тот же порядок «after producers, before consumers», но проверяемый планировщиком (цикл зависимостей - исключение, `src/engine/ecsModule/systemManager.cpp:L343-L351`) и вынесенный из `sceneModule` в `coreModule/ecs/sceneSimulationHost.cpp` через интерфейс `SceneSimulation` (`src/engine/sceneModule/sceneSimulation.h:L42-L65`).

### 4.6 `ComponentCatalog::enroll<T>`: что записывается

```cpp
// src/engine/coreModule/ecs/componentCatalog.h:L88-L99
template <class T> bool ComponentCatalog::enroll(StorageType storage, bool lightweight) {
	Record record;
	record.name = GetComponentName<T>();
	record.typeName = GetType<T>();
	// Serialized discriminator key. Keep stable across C++ type renames.
	record.typeKey = record.name + "Type";
	record.type = typeid(T);
	record.storage = storage;
	record.lightweight = lightweight;
	if (record.name.empty() || record.typeName.empty()) {
		throw std::logic_error("Component registration requires GetComponentName and GetType");
	}
	record.registerStorage = [storage](World& world) { world.getComponentManager()->template registerComponent<T>(storage); };
```

| Поле `Record` | Что делает | Где |
|---|---|---|
| `registerStorage` | `registerComponent<T>(storage)` в мире; вызывается из `applyStorage` | `componentCatalog.h:L99`, `src/engine/coreModule/ecs/componentCatalog.cpp:L43-L47` |
| `read` | JSON -> `T::Descriptor` (serdepp); для `SurfaceComponent`, `FoliageComponent`, `ChunkModelRenderer`, `VirtualMeshRenderer` - через `DATA::readDescriptor` | `componentCatalog.h:L100-L111` |
| `apply` | `addComponent<T>(descriptor)` на объекте | `componentCatalog.h:L112` |
| `write` | `getDescriptor()` -> JSON с ключом типа | `componentCatalog.h:L113-L117` |
| `create` / `remove` | `addComponent<T>()` / `removeComponent<T>()` без параметров | `componentCatalog.h:L118-L119` |
| `resolve` | `getComponent<T>()` как `WeakPtr<ComponentBase>` | `componentCatalog.h:L120-L123` |
| `prepare` | асинхронная корутина предзагрузки ресурсов; задаётся позже через `setPrepare` | `componentCatalog.cpp:L49-L55` |
| `bindTimelineProperty` | привязка свойства компонента к анимации таймлайна | `componentCatalog.h:L143-L146` |

Редакторские хуки (`inspect`, `collectTimeline`, `bindTimeline`) из `Record` **убраны**: инспекция компонентов принадлежит редактору (коммит «Own component inspection and timeline hooks in the editor»). Кроме `Record`, `enroll` регистрирует тип в `UTILS::ReflectionManager`: группа `"Component"`, статическое поле `ClassName`, статические методы `AddComponent`/`RemoveComponent` и метод `Configuration` (`componentCatalog.h:L125-L142`). Индексы поиска: по имени, по `GetType`, по `typeKey` и по `std::type_index` (`:L81-L85`); `add` бросает `logic_error` при дублировании (`componentCatalog.cpp:L13-L22`). Остальные операции - `createOnObject`, `removeFromObject` (по `type_index`) и `resolveOnObject` (`:L92-L114`).

`prepare` настраивается один раз при старте: `ConfigureSceneResourcePreparation` (вызывается из `Core::Core`, `src/engine/coreModule/core/core.cpp:L433`) регистрирует подготовители для частиц, моделей, материалов, спрайтов, скелетов, аудио, SDF-текста и физических компонентов (`src/engine/coreModule/core/sceneResourcePreparation.cpp:L166-L194`, `:L204-L207`). `HoldResource` тоже переехал туда (`:L35-L47`).

## 5. Жизненный цикл ключевых объектов

- **Запись `Record`**: создаётся статическим инициализатором `.cpp` компонента (до `main`), живёт в синглтоне `ComponentCatalog::instance()` до конца процесса. Порядок записей между единицами трансляции не определён стандартом, но от него зависит только порядок `applyStorage`.
- **Компонент**: `T(*this, args...)` -> (опционально) `onAwake/onEnable/onStart` -> перемещение в `ComponentArray` -> `onDisable/onDestroy` перед удалением. Деструктор `ComponentBase` вызывает `onDisable()` и `onDestroy()` (`src/engine/coreModule/ecs/components/component.cpp:L10-L13`), но внутри деструктора базового класса виртуальные вызовы разрешаются в пустые версии `ComponentBase`, поэтому переопределения срабатывают через `Object`, а не при разрушении временных копий.
- **Object**: `Scene` создаёт его с `createEntity()` (`src/engine/sceneModule/scene.cpp:L296-L298`), конструктор сразу добавляет `TransformComponent` (`src/engine/coreModule/ecs/object.cpp:L30-L37`); уничтожение - `dispose()`.

## 6. Практические примеры

### 6.1 Как написать новый компонент

За образец взят `AmbientLight` - небольшой компонент без внешних ресурсов (`src/engine/coreModule/ecs/components/ambientLight.h`, `ambientLight.cpp`). Шаги:

**1. Дескриптор с описанием полей.** `IKI_CLASS`/`IKI_PROPERTY` - маркеры для внешнего генератора, сами макросы пустые (`src/engine/reflectionModule/reflection_macros.h:L12-L15`).

```cpp
// src/engine/coreModule/ecs/components/ambientLight.h:L11-L26
IKI_CLASS(Groups = [Component])
class AmbientLight : public LightComponent {
	IKI_GENERATED_BODY(AmbientLight)
public:
	IKI_CLASS(Name = AmbientLight::Descriptor)
	struct Descriptor : public ComponentBase::Descriptor {
		IKI_GENERATED_BODY(AmbientLight::Descriptor)
		IKI_PROPERTY(SEREALIZE(name = "AmbientLightType"))
		std::string Type;
		IKI_PROPERTY(SEREALIZE(name = "Color", default = MATH::Vector3f(1.0f, 1.0f, 1.0f)))
		MATH::Vector3f Color;
		IKI_PROPERTY(SEREALIZE(name = "Size", default = MATH::Vector3f(1.0f, 1.0f, 1.0f)))
		MATH::Vector3f Size;
		IKI_PROPERTY(SEREALIZE(name = "Intensity"))
		float Intensity = 0.0f;
	};
```

`IKI_GENERATED_BODY` раскрывается в `friend` для `ReflectionReg` и статический `serde`, пересылающий вызов в `ikigai_serde` (`reflection_macros.h:L17-L21`). Саму `ikigai_serde` пишет не человек: `utils/build/IkigaiHeaderTool.py` (маскирует макросы и разбирает заголовок через tree-sitter, см. [рефлексию](../foundation/reflection.md)) находит `IKI_PROPERTY(SEREALIZE(...))` и создаёт `generated/<файл>.generated.h` (для AmbientLight - `ambientLight.generated.h`, не отслеживается в git). Запуск - `ikigai_add_reflection` в CMake (`cmake/Codegen.cmake:L7-L56`), результат кладётся в `<build>/generated`. Ключ поля `Type` (`"AmbientLightType"`) и есть `typeKey` из раздела 4.2. Файл подключается в конце заголовка (`ambientLight.h:L69`). Для регистрации рефлексии при старте движок вызывает `UTILS::RegisterGeneratedReflection()` (`src/engine/coreModule/core/core.cpp:L132`).

!!! note "Заметка"
    Для небольшого компонента можно обойтись без генератора и написать `serde` вручную, как у `SceneObjectDocument` (`src/engine/sceneModule/sceneObjectDescriptor.h:L10-L21`, `serde::serde_struct(...).field(...)`). Генератор нужен ради единообразия и автоматической регистрации свойств.

**2. Конструкторы.** Нужны три: по умолчанию (для `create`), по `Descriptor` и по `ComponentBase::Descriptor`, который приводит тип через `static_cast` (`src/engine/coreModule/ecs/components/ambientLight.h:L28-L34`). Третий нужен потому, что `Record::apply` передаёт в `addComponent` именно `const ComponentBase::Descriptor&` (`componentCatalog.h:L112`). Метод `getDescriptor()` обязан вернуть дескриптор **с заполненным** `Type`:

```cpp
// src/engine/coreModule/ecs/components/ambientLight.cpp:L38-L45
AmbientLight::Descriptor AmbientLight::getDescriptor() const {
	Descriptor descriptor;
	descriptor.Type = GetType<AmbientLight>();
	descriptor.Color = getColor();
	descriptor.Intensity = getIntensity();
	descriptor.Size = getSize();
	return descriptor;
}
```

В конструкторе задайте `__NAME__ = "AmbientLight"` (`ambientLight.cpp:L5-L7`): `getName()` возвращает именно `__NAME__` (`src/engine/coreModule/ecs/components/component.cpp:L15-L17`). Сохранение сцены теперь ищет запись **по `type_index`**, а не по имени (`sceneObjectDescriptor.cpp:L112-L130`), так что несовпадение `__NAME__` больше не теряет компонент при записи, но имя по-прежнему используется в редакторе и скриптах.

**3. Специализации `GetType` и `GetComponentName`** в конце заголовка (`ambientLight.h:L60-L66`):

```cpp
// src/engine/coreModule/ecs/components/ambientLight.h:L60-L66
template <> inline std::string IKIGAI::ECS::GetType<AmbientLight>() {
	return "class IKIGAI::ECS::AmbientLight";
}

template <> inline std::string IKIGAI::ECS::GetComponentName<AmbientLight>() {
	return "AmbientLight";
}
```

Без них `enroll` бросит `logic_error` (пустые значения по умолчанию, `src/engine/coreModule/ecs/components/component.h:L69-L75`, проверка `componentCatalog.h:L96-L98`).

**4. Самозапись через `enroll`** в анонимном пространстве имён `.cpp`:

```cpp
// src/engine/coreModule/ecs/components/ambientLight.cpp:L70-L76
#include "coreModule/ecs/componentCatalog.h"
namespace {
[[maybe_unused]] const bool kRegisterComponents = [] {
	IKIGAI::ECS::ComponentCatalog::enroll<IKIGAI::ECS::AmbientLight>();
	return true;
}();
}
```

Параметры `enroll(storage, lightweight)`: хранилище по умолчанию `Sparse` (`src/engine/coreModule/ecs/componentCatalog.h:L63`); во всём `src/` 77 вызовов `enroll<` в 76 строках, и ни один не просит `Archetype`. Не путайте с низкоуровневым `ComponentManager::registerComponent`, у которого умолчание, наоборот, `Archetype` (`src/engine/ecsModule/componentManager.h:L701`); каталог всегда передаёт режим явно через `Record::registerStorage` (`src/engine/coreModule/ecs/componentCatalog.h:L99`), `lightweight = true` разрешает компонент в загрузочной сцене - так отмечены `TransformComponent`, `CameraComponent` и GUI-компоненты (`src/engine/coreModule/ecs/components/transform.cpp:L574`, `src/engine/coreModule/gui/components/spriteComponent.cpp:L891-L900`).

**5. Подключение к сборке.** Сборка собирает `.cpp` модуля; отдельная регистрация в списке типов не нужна: `componentTypes.h` - только зонтичный include (`src/engine/coreModule/ecs/componentTypes.h:L3-L25`). Если у компонента есть системная логика, добавьте `ECS::System` и строку `registerSystem<...>()` в `core.cpp` (`:L377-L386`) либо системную лямбду в `EngineSceneSimulation::registerSystems` (`src/engine/coreModule/ecs/sceneSimulationHost.cpp:L113-L231`).

!!! warning "Не подтверждено"
    Не проверялось, что единица трансляции со статическим инициализатором всегда попадает в итоговый бинарник во всех конфигурациях. Для статических библиотек линковщик может отбросить `.o` без внешних ссылок; на практике проблема не наблюдалась, но гарантий в коде нет.

### 6.2 Создание объекта и компонента из кода

Типовой вызов из сцены: `scene.createObject(name, tag)` создаёт `Entity` и `Object` (`src/engine/sceneModule/scene.cpp:L296-L298`), затем `object->addComponent<AmbientLight>()` либо универсальный путь через каталог:

```cpp
// src/engine/coreModule/ecs/componentCatalog.cpp:L92-L100
void ComponentCatalog::createOnObject(Object& object, std::string_view typeName) const {
	const auto* record = find(mByTypeName, typeName);
	if (!record) {
		record = find(mByName, typeName);
	}
	if (record) {
		record->create(object);
	}
}
```

Так редактор добавляет компонент по строке из списка `typeNames()` (`:L82-L90`).

## 7. Конфигурация

**JSON-формат объекта** (`SceneObjectDocument`, `src/engine/sceneModule/sceneObjectDescriptor.h:L10-L21`):

| Ключ | Тип | По умолчанию | Назначение |
|---|---|---|---|
| `Name` | string | обязателен | Имя объекта |
| `Tag` | string | `""` | Тег |
| `Id` | int | обязателен | Идентификатор сущности (> 0 и уникален, `src/engine/sceneModule/sceneLoading.cpp:L150-L152`) |
| `ParentId` | int | `-1` | Родитель |
| `IsActive`, `IsVisible` | bool | `true` | Флаги |
| `Components` | array | обязателен | Объекты с ключом `<Name>Type` и полями дескриптора |

Сцена обязана содержать `TransformComponent` у каждого объекта (`sceneLoading.cpp:L153-L163`). Другие ключи зависят от дескриптора конкретного компонента. CMake-опции влияют на состав компонентов и допустимость сцен (`USE_PHYSICS_3D`, `USE_PHYSICS_2D`, `USE_LUA`, `USE_IKIGAI_SCRIPT`, `USE_EDITOR`; проверка при чтении сцены `sceneObjectDescriptor.cpp:L14-L52`, `:L77-L96`).

## 8. Ограничения и типичные ошибки

- **Компонент в `Object` перемещается при вставке**, а не конструируется на месте. Не храните сырые указатели на себя в конструкторе и `onAwake` (раздел 4.3).
- **Повторный `addComponent<T>` не заменяет компонент**, а возвращает старый; чтобы поменять, сначала `removeComponent<T>`. Сам менеджер для Sparse-типов при повторном добавлении бросает исключение (`src/engine/ecsModule/componentManager.h:L890-L892`), `Object` проверяет заранее.
- **`removeComponent` внутри системы - отложенный**: в момент вызова компонент ещё жив, `getComponent` вернёт его до выполнения буфера.
- **Два ключа `*Type` в одном JSON-объекте компонента** вызывают исключение (`src/engine/coreModule/ecs/componentCatalog.cpp:L73-L75`); неизвестный компонент - тоже исключение (`sceneObjectDescriptor.cpp:L58-L63`), а не пропуск.
- **`TransformComponent` нельзя снять** (`src/engine/coreModule/ecs/object.h:L137-L139`).
- **Порядок хуков разных компонентов одного объекта не определён** (раздел 4.5).
- **Фазы `Awake/Start/Destroy` ECS-систем в production не запускаются** (см. [ECS, раздел 4.8](ecs.md)), хотя `ScriptSystem` переопределяет `onAwake/onStart`.
- **`Object::detachFromParent`** исправлен: вместо `erase(remove_if)` с одним аргументом теперь `std::erase_if` (`src/engine/coreModule/ecs/object.cpp:L236-L246`); прежнее подозрение снято.

!!! bug "Подозрение"
    `Object::setParentId` логирует ошибку, когда родитель **найден**, и всё равно передаёт его (возможно нулевой) в `setParent` (`src/engine/coreModule/ecs/object.cpp:L401-L411`: `if (_p) { LOG_ERROR << ... }`, затем `setParent(_p)`). Условие выглядит инвертированным, а при ненайденном родителе `setParent` разыменует нулевой `shared_ptr` (`:L212-L219`). Подозрение сохраняется. Загрузчик сцены этот метод не использует (родители назначаются через `setParent`, `src/engine/sceneModule/scene.cpp:L429-L433`); других вызовов не прослеживал.

## 9. Связанные уроки курса

- C1.2 «Хранилище ECS» - [почему движок использует Sparse для всех компонентов](../../course/c1-architecture/ecs-storage.md).
- C1.3 «Планирование систем» - [exclusive-системы, граф runAfter и DAG](../../course/c1-architecture/system-scheduling.md).
- Нижележащий слой: [ECS](ecs.md). Цикл кадра: [app-lifecycle.md](app-lifecycle.md).
