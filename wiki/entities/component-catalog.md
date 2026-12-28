---
type: entity
title: "ComponentCatalog и Object"
tags: [core, suspected-defect]
created: 2026-11-08
updated: 2026-11-24
sources: [raw/research/01-core-ecs-lifecycle.md, raw/research/02-utils-math-reflection-profiler.md]
verified_at: c5ac025c
---

# ComponentCatalog и Object

Проверено по коду на коммите c5ac025c. Подробная страница: `handbook/engine/core/objects-components.md`. Связанные: [[ecs-world]], [[archetype-vs-sparse-storage]], [[app-lifecycle]].

## Факты

- `ComponentCatalog` - синглтон (`src/engine/coreModule/ecs/componentCatalog.cpp:8-11`) со списком `Record` и индексами по имени, `GetType`, `typeKey`, `type_index`: `src/engine/coreModule/ecs/componentCatalog.h:35-86`.
- `Record`: `registerStorage`, `read`, `apply`, `write`, `create`, `remove`, `resolve`, `prepare`, `bindTimelineProperty`: `src/engine/coreModule/ecs/componentCatalog.h:40-57`. Редакторские хуки (`inspect/collectTimeline/bindTimeline`) убраны в редактор.
- `enroll<T>(storage = Sparse, lightweight = false)` заполняет `Record` и регистрирует тип в `ReflectionManager` (группа `Component`, `ClassName`, `AddComponent`, `RemoveComponent`, `Configuration`): `src/engine/coreModule/ecs/componentCatalog.h:63`, `:88-149`. Бросает `logic_error` без `GetComponentName`/`GetType` (`:96-98`) и при дублировании (`componentCatalog.cpp:13-22`).
- `typeKey = GetComponentName<T>() + "Type"`; `read` подставляет в JSON поле `Type` со строкой `GetType<T>()`, `write` пишет короткое имя: `src/engine/coreModule/ecs/componentCatalog.h:92`, `:100-117`, `src/engine/coreModule/ecs/components/ambientLight.h:18-19`, `:60-62`.
- Чтение и запись объектов сцены принадлежат загрузчику: `ReadSceneObjectDescriptor`, `ParseSceneObject`, `AddSceneComponent`, `WriteSceneObject`: `src/engine/sceneModule/sceneObjectDescriptor.cpp:55-130`; `Object::Descriptor` содержит только поля объекта: `src/engine/coreModule/ecs/object.h:26-33`.
- `findInJson` бросает при двух type-ключах и при несовпадении идентификатора: `componentCatalog.cpp:57-80`.
- Всего 77 вызовов `enroll<...>` (76 строк в `.cpp` под `src`); все Sparse (умолчание `enroll` - `Sparse`, `ComponentManager::registerComponent` - `Archetype`); `lightweight = true` у `TransformComponent`, `CameraComponent` и GUI-компонентов: `src/engine/coreModule/ecs/components/transform.cpp:574`, `src/engine/coreModule/gui/components/spriteComponent.cpp:891-900`.
- `Core` вызывает `applyStorage(*world)` до регистрации систем: `src/engine/coreModule/core/core.cpp:371`; загрузчик - для кэш-мира: `src/engine/sceneModule/sceneLoading.cpp:395`.
- `prepare` назначается при старте: `ConfigureSceneResourcePreparation` (`src/engine/coreModule/core/core.cpp:433`) -> `RegisterComponentPreparer`: `src/engine/coreModule/core/sceneResourcePreparation.cpp:166-194`, `:204-207`; загрузчик ждёт его на шаге «Loading resources»: `src/engine/sceneModule/sceneLoading.cpp:195-207`.
- `Object::addComponent<T>`: возвращает существующий; иначе под структурной резервацией строит `T(*this, args...)`, вызывает `onAwake/onEnable/onStart` (если активен и не deferred), перемещает в мир, шлёт `componentAddedEvent`, записывает `ComponentHandle`: `src/engine/coreModule/ecs/object.h:101-133`.
- `Object::removeComponent` откладывается при активном буфере; `TransformComponent` не снимается: `src/engine/coreModule/ecs/object.h:135-158`, `:191-219`.
- `ComponentBase` хуки: `src/engine/coreModule/ecs/components/component.h:35-45`.
- ECS-системы: `ScriptSystem` (0), `GuiLayoutSystem` (5, `src/engine/guiModule/guiLayoutSystem.cpp:146-154`) и новые `GuiInputSystem` (11), `GuiWidgetSystem` (12), `GuiFieldSystem` (13), `GuiAnimationSystem` (14) - все exclusive, регистрация `src/engine/coreModule/core/core.cpp:377-386`, `PropertyAnimationSystem` (15, exclusive), `InputSystem` (20), аудио-системы: `src/engine/coreModule/ecs/systems/scriptSystem.cpp:12-20`, `propertyAnimationSystem.cpp:9-17`, `inputSystem.cpp:7-15`, `audioSystem.cpp:44-144`. `LogicSystem` больше не регистрируется.
- Системы сцены (`Scene.Object.*`, Environment/Surface/Ragdoll/Character/Destruction/BehaviorTree/Physics*) регистрируются лениво из `SceneSimulation`, порядок задан `runAfter`: `src/engine/coreModule/ecs/sceneSimulationHost.cpp:113-231`, `src/engine/sceneModule/scene.cpp:177-195`; `BehaviorTree.*` только при `USE_AI`. Каждая - `SceneSystem` с `setLegacyImmediateExecution()` (`src/engine/sceneModule/scene.cpp:21-28`), для планировщика exclusive. `Physics3DSystem/Physics2DSystem` создаёт `EngineSceneSimulation`: `src/engine/coreModule/ecs/sceneSimulationHost.cpp:245-275`, `:276-292`.
- Генерация `ikigai_serde`: `utils/build/IkigaiHeaderTool.py` (tree-sitter, см. [[ikigai-header-tool]]), запуск `ikigai_add_reflection` (`cmake/Codegen.cmake:7-56`), результат `<build>/generated`; `src/engine/generated/*.generated.h` не отслеживается git.

## История изменений

С черновика (10bd289): JSON-сериализация компонентов переехала из `Object` в `sceneObjectDescriptor` (коммит «Move ECS object serialization to the scene loader»); `Object` хранит `ComponentHandle`, а не `WeakPtr`; `HoldResource`/prepare-регистрация переехали в `coreModule/core/sceneResourcePreparation.cpp`; GUI-система - в `guiModule`; статические вызовы систем из `Scene` заменены расписанием фаз с `runAfter`.

- Снято как исправленное: `Scene::lateUpdate` не вызывался из главного цикла (теперь `Scene::simulateFrame`, `src/engine/sceneModule/scene.cpp:226`); `Object::detachFromParent` (`erase(remove_if)` без второго аргумента) - теперь `std::erase_if` (`src/engine/coreModule/ecs/object.cpp:236-246`).
- Отчёт: `RegisterSceneComponentReflection` в `componentReference.cpp` - подтверждено (`:91-103`).
- Порядок хуков компонентов одного объекта по-прежнему задаётся `std::map<type_index,...>` (`src/engine/coreModule/ecs/object.h:260`).

## Подозрения и открытые вопросы

- `Object::setParentId` логирует ошибку, когда родитель найден: `src/engine/coreModule/ecs/object.cpp:401-411`.
- Зарегистрирован ли `LogicSystem` вне `src/` - не проверено (в `src/` ссылок нет).
- Гарантия линковки `.cpp` компонентов со статическим инициализатором в каждой конфигурации не проверена.
