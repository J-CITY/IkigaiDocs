---
title: Разрушение - дескриптор, фрактура, runtime и опоры
description: DestructibleDescriptor, нарезка выпуклых тел плоскостью, DestructibleInstance (bind/snapshot/commit), DestructionRuntime, DestructionSystem и support anchors
verified_at: c5ac025c
---

# Разрушение (destruction)

## 1. Назначение и границы

`destructionModule` режет меш на твёрдые куски в рантайме и превращает каждый кусок в rigid body физического мира. Есть два режима геометрии: **Convex** (одна выпуклая оболочка, режется плоскостью) и **Concave** (замкнутая невыпуклая оболочка, раскладывается на выпуклые ячейки). Нарезка может выполняться в фоне, а применение результата - только на главном потоке в безопасной точке физического шага.

Эта страница: дескриптор и компиляция определения, выпуклая нарезка, жизненный цикл `DestructibleInstance`, бюджеты `DestructionRuntime`, `DestructionSystem`, интерполяция рендера и опоры (support anchors). Невыпуклый конвейер (cap, earcut, decomposition, CSG-вырез) вынесен в [destruction-concave](destruction-concave.md). Геометрические примитивы (cooker, hull) описаны в [collision](collision.md); мир и тела - в [physics3d](physics3d.md).

## 2. Место в архитектуре

```mermaid
flowchart TD
    JSON["Destructible JSON<br/>(DestructibleDescriptor)"] --> CD["compileDefinition"]
    CD --> DEF["DestructibleDefinition<br/>(immutable, shared)"]
    DEF --> INST["DestructibleInstance"]
    SYS["DestructionSystem<br/>(ECS, scene)"] --> RT["DestructionRuntime<br/>(budgets, jobs)"]
    SYS --> INST
    RT -->|executor| PF["prepareFracture<br/>(фоновый поток)"]
    PF --> SL["sliceMesh / sliceConcaveMesh /<br/>subtractConvexCutter"]
    INST -->|createBodies| W["PHYSICS::World"]
    W -->|impacts| SYS
```

Модуль не владеет миром: `DestructibleInstance` хранит `weak_ptr<PHYSICS::World>` (`src/engine/destructionModule/destructibleInstance.h:L55`). Фоновая работа "не владеет указателями на scene/component/world/GPU" (комментарий `src/engine/destructionModule/destructionRuntime.h:L55`), то есть задача получает только копию снимка (`FractureSnapshot`).

## 3. Основные типы

| Тип / функция | Файл:строки | Роль |
|---|---|---|
| `DestructibleDescriptor` | `src/engine/destructionModule/destructibleDefinition.h:L47-L107` | Сериализуемые настройки (serdepp) |
| `SupportAnchorDesc` | `src/engine/destructionModule/destructibleDefinition.h:L12-L45` | Описание якоря: Id, Center, HalfExtents, Orientation, Enabled |
| `DestructibleDefinition` | `src/engine/destructionModule/destructibleDefinition.h:L108-L116` | Скомпилированное иммутабельное определение (настройки, меш, геометрия корня) |
| `compileDefinition` | `src/engine/destructionModule/destructibleDefinition.cpp:L48-L86` | Валидация + `prepareGeometry` |
| `sliceMesh` | `src/engine/destructionModule/planeSlicer.cpp:L73-L190` | Нарезка выпуклого меша плоскостью |
| `FractureSnapshot`, `PreparedFracture` | `src/engine/destructionModule/fracturePreparation.h:L19-L28`, `:L46-L53` | Вход и результат фоновой подготовки |
| `prepareGeometry`, `prepareFracture` | `src/engine/destructionModule/fracturePreparation.cpp:L36-L59`, `:L60-L159` | Cooking геометрии куска / полный конвейер |
| `DestructibleInstance` | `src/engine/destructionModule/destructibleInstance.h:L31-L60` | Набор живых кусков в мире |
| `DestructiblePiece` | `src/engine/destructionModule/destructibleInstance.h:L19-L30` | id, тело, меш, масса, возраст, объём |
| `SliceRequest` | `src/engine/destructionModule/destructibleInstance.h:L10-L18` | Точка/нормаль плоскости, импульс, режим `StaticCutMode`, опциональный вырез |
| `RuntimeSettings` | `src/engine/destructionModule/destructionRuntimeSettings.h:L8-L34` | Бюджеты сцены: serdepp-дескриптор с `default_`, отдельный заголовок |
| `FractureVertex` | `src/engine/destructionModule/planeSlicer.h:L8-L16` | Собственная вершина фрактуры (позиция, UV, нормаль, касательные, кости); заменила `Vertex` рендера, чтобы модуль не зависел от `renderModule` |
| `DestructionRuntime`, `FractureJob`, `FractureBudget` | `src/engine/destructionModule/destructionRuntime.h:L56-L76`, `:L42-L54`, `:L38-L41` | Ограниченная очередь фоновых задач |
| `analyzeSupportGraph` | `src/engine/destructionModule/supportGraph.cpp:L30-L98` | Union-find по кускам и якорям |
| `overlapsSupportAnchor` | `src/engine/destructionModule/supportAnchors.cpp:L100-L112` | SAT-проверка "кусок касается якоря" |
| `DestructionSystem` | `src/engine/coreModule/ecs/systems/destructionSystem.h:L8-L15` | ECS-система: `beginFrame`, `beforePhysics`, `afterPhysics`, `present`, `radialDamage` |

## 4. Дескриптор и компиляция определения

### 4.1 Поля `DestructibleDescriptor`

Значения по умолчанию заданы дважды: в инициализаторах структуры (`src/engine/destructionModule/destructibleDefinition.h:L47-L69`) и в serdepp-атрибутах `default_` (`:L77-L97`).

| Поле JSON | По умолчанию | Смысл / проверка в `compileDefinition` |
|---|---|---|
| `Version` | `1` | 1 или 2; `Version == 1` допускает только Convex |
| `Geometry` | `Convex` | `Convex` / `Concave` |
| `Model`, `Materials`, `InteriorMaterial` | пусто | обязательны; `Materials` 1..254 штук, пустые пути запрещены |
| `Mass` | `1` | `> 0`, конечная |
| `Static` | `true` | корневое тело статическое или динамическое |
| `Friction`, `Restitution` | `.5`, `.1` | `Friction >= 0`, `Restitution` в `[0,1]` |
| `RelativeEpsilon` | `1e-6` | допуск относительно диагонали меша (слайсер требует `<= 1e-3`) |
| `MinimumVolume` | `1e-6` | минимальный объём куска и исходника |
| `InteriorUvScale` | `1` | масштаб UV на срезе |
| `MaximumTriangles` | `2048` | бюджет треугольников (слайсер допускает 4..8192) |
| `MaximumPieces` | `32` | `2..128` |
| `MaximumConvexChildren` | `32` | `1..32` (`CompoundCollider3D::MaxChildren`) |
| `MaximumDepth` | `8` | `1..16`: глубина дерева разрезов |
| `Lifetime` | `30` | секунды; `0` отключает удаление |
| `DamageThreshold` | `1` | порог накопленного урона в компоненте (`> 0`) |
| `ImpactSpeed`, `ImpactImpulse` | `5`, `10` | пороги удара для авто-разреза |
| `Support`, `SupportAnchors` | `Disabled`, `[]` | см. раздел 9 |

Проверки собраны в одно условие (`src/engine/destructionModule/destructibleDefinition.cpp:L49-L59`), общее сообщение - `"Invalid destructible descriptor: ..."`. Следом `validateSupport` (`:L10-L31`) и проверка, что каждый индекс материала меша укладывается в `Materials` (`:L66-L70`).

Пример JSON, **собранный из полей дескриптора** (в `assets/` и `assets_packs/` рабочих примеров дескриптора найдено не было, это иллюстрация формата, а не готовый ассет):

```json
{
  "Version": 2,
  "Geometry": "Convex",
  "Model": "models/crate.fbx",
  "Materials": ["materials/wood.mat"],
  "InteriorMaterial": "materials/wood_inside.mat",
  "Mass": 20,
  "Static": false,
  "ImpactSpeed": 4,
  "ImpactImpulse": 30
}
```

### 4.2 Что делает `compileDefinition`

`src/engine/destructionModule/destructibleDefinition.cpp:L48-L86`:

1. Проверяет дескриптор и опоры; собирает `SliceSettings` из `RelativeEpsilon`, `MinimumVolume`, `InteriorUvScale`, числа материалов (индекс внутреннего материала = `Materials.size()`) и `MaximumTriangles` (`:L76`).
2. Для `Concave` создаёт `ConcaveSettings { slicing, MaximumPieces, MaximumConvexChildren }` (`:L77-L79`).
3. Вызывает `prepareGeometry(mesh, slicing, concave)` (`:L80`) - выпуклый кусок центрируется по COM, невыпуклый раскладывается на ячейки.
4. Отказывает, если объём меньше `MinimumVolume` (`:L81-L83`).

Результат хранится как `shared_ptr<const DestructibleDefinition>`: один ресурс на всех экземпляров.

## 5. Выпуклая нарезка плоскостью

`sliceMesh(mesh, point, normal, settings)` (`src/engine/destructionModule/planeSlicer.cpp:L73-L190`). Любое исключение превращается в `SliceStatus::UnsupportedMesh` с текстом (`:L185-L188`).

1. **Валидация**: конечная точка и ненулевая нормаль (`:L76-L78`); бюджет треугольников (`:L79-L82`); `validateMesh` строит `ConvexPolyhedron` (вызывает [cooker](collision.md)) и проверяет лимиты `512 вершин / 64 плоскости / 256 рёбер` (`:L51-L72`, лимит в `:L68-L70`). Невыпуклый вход приводит к исключению cooker.
2. **Тривиальный отказ**: если плоскость не пересекает hull глубже `epsilon`, возвращается `NoSplit` (`:L86-L95`).
3. **Snap**: вершины, ближе `epsilon` к плоскости, проецируются на неё (`:L108-L114`), что убирает тонкие слои.
4. **Sutherland-Hodgman по плоскости** для каждого треугольника и каждой стороны (`side = -1, +1`): вершины со знаком `>= 0` сохраняются, на пересечении добавляется интерполированная вершина (UV, нормаль, касательные, `:L17-L29`), позиция снова проецируется на плоскость (`:L115-L135`). Полигон веером триангулируется (`:L132-L134`).
5. **Крышка (cap)**: уникальные точки сечения (`addSection`) сортируются по `atan2` вокруг центроида в базисе плоскости (`:L144-L149`), затем строится веер от центроида отдельно для каждой стороны с внутренним материалом и UV по базису плоскости (`:L151-L170`). Коллинеарные граничные вершины сохраняются намеренно, чтобы не было T-junction (`:L150`).
6. **Проверки результата**: бюджет (`:L171-L174`); оба куска проходят `validateMesh`; объём каждой стороны `>= minimumVolume`, иначе `TooSmall` (`:L175-L180`); **сохранение объёма с допуском 0.1%**, иначе исключение "Slice failed volume conservation" (`:L181-L183`).

Математика: сторона вершины определяется знаком расстояния до плоскости

\[ d_i = \mathbf{n}\cdot(\mathbf{p}_i-\mathbf{p}_0), \]

где \( \mathbf{n} \) - единичная нормаль плоскости, \( \mathbf{p}_0 \) - точка на ней. Для ребра \( (i,j) \) с \( d_i d_j<0 \) пересечение лежит в параметре \( t = d_i/(d_i-d_j) \) (в коде `from / (from - to)`, `:L125`), и вершина интерполируется как \( \mathbf{p}=\mathbf{p}_i + t(\mathbf{p}_j-\mathbf{p}_i) \).

!!! info "Вывод"
    Крышка строится веером от центроида и поэтому корректна только для **выпуклого** сечения. Для невыпуклых тел, где сечение может состоять из нескольких контуров с дырами, применяется другой путь ([destruction-concave](destruction-concave.md)).

### Геометрия кусочка

`centerMesh` (`src/engine/destructionModule/fracturePreparation.cpp:L20-L35`) сдвигает вершины и грани hull так, что COM становится началом координат (вычитается `hull->center`, `face.offset -= n.center`). Переносится объём и инерция, повторный cooking не нужен. `prepareGeometry` для Convex отдаёт `Shape3D::convex` (`:L36-L44`).

## 6. `DestructibleInstance`: bind, snapshot, commit

```mermaid
sequenceDiagram
    participant S as DestructionSystem
    participant I as DestructibleInstance
    participant R as DestructionRuntime
    participant J as Фоновый поток
    S->>I: bind(request)
    I-->>S: Split / NoSplit / Stale
    S->>R: admission(mesh, triangles, limits)
    S->>I: snapshot(request)
    S->>R: submit(snapshot)
    R->>J: prepareFracture(snapshot, cancelled)
    J-->>R: PreparedFracture (done=true)
    S->>R: canPublish(job)
    S->>S: upload батчей вершин (бюджет в кадр)
    S->>I: commit(prepared, request)
    I->>I: createBodies, destroyBody(source)
```

### 6.1 Жизненный цикл

- `initialize(world, position, rotation, maximumBodies)` (`src/engine/destructionModule/destructibleInstance.cpp:L113-L163`): создаёт корневой кусок. Поза тела - `position + rotation * geometry.center` (`:L142`); тип - Static/Dynamic по `Static`. Для Concave в тело передаётся инерция на единицу массы (`:L147-L150`). Для Anchored корень сразу проверяется на опору (`:L153-L158`).
- `clear()` увеличивает `mRevision` и уничтожает тела (`:L103-L112`).
- `advance(dt)` (`:L467-L481`) стареет куски; кусок, у которого `lifetimeLimited` и `age >= Lifetime`, удаляется из мира, затем он стирается из списка.
- ID куска - глобальный атомарный счётчик, чтобы "ушедший хэндл не совпал с новым корнем" (`:L11-L15`).

### 6.2 `bind`

`bind(request)` (`:L164-L231`) разрешает запрос в конкретный кусок и переводит точку и нормаль в локальное пространство тела:

- Если `request.piece` задан - берётся этот кусок (`:L185-L188`), иначе `Stale`, когда куска нет (`:L216`). Проверка пересечения плоскостью для заданного id **не выполняется**.
- Если не задан - перебор живых кусков: плоскость должна разделять вершины куска (`low < 0 < high`, `:L207-L209`), побеждает ближайший к точке по `convexSegmentSeparation` (`:L195-L213`), при равенстве - меньший id.
- `NoSplit`, если подходящего куска нет; `UnsupportedMesh` для нефинитных данных, невалидного `cutout` или неизвестного режима (`:L169-L177`).

### 6.3 `snapshot` и `commit`

`snapshot` копирует меш куска, настройки слайсера, точку, нормаль, concave-настройки, выем и **номер ревизии** (`:L232-L238`) - всё, что нужно для работы без обращения к миру. Метод `slice` - синхронный вариант: `bind` + `prepareFracture(snapshot)` + `commit` (`:L239-L246`).

`commit(prepared, request, prepareRender, maximumBodies)` (`:L247-L392`):

1. **Stale**: возвращается, если исходный кусок исчез, тела нет, `prepared.revision != mRevision`, id не совпал или запрос не локальный (`:L254-L258`). Ревизия растёт при `clear`, успешном `commit` (`:L390`) и смене якоря (`:L457`).
2. Если подготовка не дала `Split`, возвращается её статус (`:L259-L261`).
3. **Бюджеты**: `count < 2` (кроме выреза), глубина `>= MaximumDepth`, число кусков `> MaximumPieces`, тел в мире `> maximumBodies` -> `BudgetExceeded` (`:L262-L266`).
4. **Зависимости тела**: кусок с joint, particle-attachment или целевым force field не нарезается, `UnsupportedMesh` (`:L75-L92`, `:L267-L272`).
5. **Для каждого нового куска** (`:L285-L319`):
    - масса делится по объёму: `mass = parentMass * volume / parentVolume` (`:L299`);
    - поза дочернего тела строится от родителя и COM-смещения (`:L304-L306`), скорость наследуется с учётом вращения родителя: \( \mathbf{v}'=\mathbf{v}+\boldsymbol\omega\times(\mathbf{x}'-\mathbf{x}) \) (`:L307`), где \( \mathbf{x},\mathbf{x}' \) - позиции родителя и куска;
    - накопленные сила и момент делятся по доле массы `weight = mass/parentMass`; момент корректируется на плечо смещения (`:L313-L315`);
    - статичность по `StaticCutMode`: `KeepNegativeStatic` / `KeepPositiveStatic` оставляют статичной выбранную сторону, вырез сохраняет статичность (`:L308-L312`); для Anchored тип решает проверка опор (`:L320-L333`).
6. `prepareRender` (загрузка в рендер) вызывается до изменения мира; для Anchored после неё проверяется, что источник не изменился, иначе `Stale` (`:L334-L351`).
7. **Атомарное создание**: `world->createBodies(definitions)` (`:L352`); при исключении все созданные тела уничтожаются (`:L367-L373`). Импульс запроса делится по массе и применяется к динамическим телам через обратную инерцию (`:L360-L365`).
8. Исходное тело уничтожается, первый кусок занимает его место в `mPieces`, остальные добавляются (`:L374-L389`). Спящий источник без импульса оставляет детей спящими (`:L375-L380`).

## 7. `DestructionRuntime`: бюджеты и асинхронные задачи

`RuntimeSettings` (`src/engine/destructionModule/destructionRuntimeSettings.h:L8-L34`, вынесена из `destructionRuntime.h`) читается из верхнеуровневого ключа `Destruction` документа сцены (serdepp, ключи как имена полей, типизированный `default_`) в `SceneManager::makeSimulation` и проверяется `validate` (`src/engine/destructionModule/destructionRuntime.cpp:L15-L24`, `src/engine/sceneModule/sceneManager.cpp:L36-L45`, `src/engine/coreModule/ecs/sceneSimulationHost.cpp:L89-L92`):

| Ключ | По умолчанию | Диапазон |
|---|---|---|
| `MaximumPendingPerObject` | 32 | 1..1024 |
| `MaximumResults` | 64 | 1..4096 |
| `MaximumJobs` | 2 | 1..16 |
| `MaximumOperationsPerFrame` | 4 | 1..1024 |
| `MaximumBodies` | 2048 | 2..1048576 |
| `MaximumWorkingBytes` | 64 MiB | 64 KiB..1 GiB |
| `MaximumGpuBytes` | 64 MiB | 64 KiB..1 GiB |
| `MaximumUploadBytesPerFrame` | 1 MiB | 64 KiB..`MaximumGpuBytes` |
| `MaximumMainThreadMilliseconds` | 2 | (0..100] |
| `ImpactCooldown` | 0.2 | `>= 0` |

- **Резервирование памяти**: `reservationBytes = meshBytes + maxTriangles*3*(sizeof(FractureVertex)+64)*scale`, где `scale = 16` для Convex и `48` для Concave (`src/engine/destructionModule/destructionRuntime.cpp:L8-L13`). Это оценка, а не измерение. Для `FractureVertex` 88 байт (`src/engine/destructionModule/planeSlicer.h:L8-L16`) и умолчания `MaximumTriangles = 2048` (`src/engine/destructionModule/destructibleDefinition.h:L60`) вогнутый разрез резервирует \( 2048\cdot3\cdot(88+64)\cdot48 pprox 42{,}75 \) МиБ плюс `meshBytes`, выпуклый - около 14,25 МиБ. При `MaximumWorkingBytes = 64 MiB` два вогнутых job-а одновременно не помещаются (второй получит `Wait`, пока первый не завершится), хотя `MaximumJobs = 2`; фактический параллелизм вогнутых разрезов по умолчанию равен 1.
- **`admission`** (`:L85-L95`): `ExceedsBudget` - резерв сам по себе не помещается (с учётом `topologyBytes` живых кусков); `Wait` - уже `MaximumJobs` или не хватает свободных байт; иначе `Ready`.
- **`submit`** (`:L96-L143`): при `Ready` создаёт `FractureJob`; RAII-конструктор увеличивает атомарные счётчики байт и задач, деструктор уменьшает (`:L42-L51`). Исполнитель теперь двухпараметрический: `Executor = function<void(work(stop_token), complete(BackgroundResult))>` (`src/engine/destructionModule/destructionRuntime.h:L59`) и по контракту завершает отклонённую работу синхронно, принятую - ровно один раз. Рабочая функция подписывается на `stop_token` (взводит `cancelled`), выставляет `stage = Slicing`, вызывает `prepareFracture` с флагом отмены и колбэком перехода в `Cooking`. Колбэк завершения сохраняет `BackgroundResult` в job и отображает исход: `Rejected` -> `SliceStatus::Busy`, `Failed` -> `UnsupportedMesh`, `Cancelled` -> `Cancelled`; при неуспехе список кусков очищается, стадия `Completed`, затем снимок обнуляется и `done` взводится с `memory_order_release`. `statistics.submitted` растёт, кроме мгновенно отклонённых.
- **`FractureJob::errorMessage`** (`:L52-L71`): текст ошибки из исхода (причина отказа исполнителя, пойманное исключение, `"Fracture preparation cancelled"` или `result.error`); `DestructionSystem` использует его вместо прямого `prepared.error`.
- **`canPublish`** (`:L144-L160`): job должен быть `done`; завершения не-`Succeeded` (отказ диспетчера, сбой, отмена) публикуются сразу, не мутируя сцену, а успешные - строго в порядке очереди: готов ли именно **головной** неотменённый, незавершённый job. Медленная голова задерживает публикацию остальных.
- **`canFitGpuBytes`** (`:L162-L165`): учёт уже загруженных и зарезервированных байтов.
- Executor, который подставляет система: если `TaskSystem` не зарегистрирован, работа отклоняется с `BackgroundRejection::Unavailable`; иначе `tasks.dispatch("Destruction::Prepare", work, complete)`, а неприйнятый тикет завершается его результатом (`src/engine/coreModule/ecs/systems/destructionSystem.cpp:L95-L106`). Прежнее исключение про неинициализированный executor убрано.

`prepareFracture` (`src/engine/destructionModule/fracturePreparation.cpp:L60-L159`) проверяет флаг отмены после нарезки и перед каждым куском (`:L109-L114`, `:L124-L129`), `length_error` отображает в `BudgetExceeded`, прочие исключения - в `UnsupportedMesh` (`:L149-L157`). Для каждого куска дополнительно готовятся батчи для загрузки (`prepareUploads`, `:L179-L206`): треугольники группируются по материалу и режутся на пачки по `65536 / (3 * (FractureUploadVertexBytes + sizeof(unsigned)))` треугольников (`FractureUploadVertexBytes = 88`, `src/engine/destructionModule/fracturePreparation.h:L12`; соответствие размеру рендерной `Vertex` проверяет `static_assert` в `src/engine/coreModule/ecs/systems/destructionSystem.cpp:L26`, а `upload` конвертирует `FractureVertex` в `Vertex` в `:L50-L58`).

## 8. `DestructionSystem`

### 8.1 `beforePhysics`

`src/engine/coreModule/ecs/systems/destructionSystem.cpp:L78-L507`. Runtime и настройки теперь принадлежат сцене: `SceneDestructionRuntime(scene)` / `SceneDestructionSettings(scene)` (`src/engine/coreModule/ecs/sceneSimulationHost.h:L13-L14`, `src/engine/coreModule/ecs/sceneSimulationHost.cpp:L274-L281`) вместо прежних полей `scene.destructionRuntime`/`scene.destructionSettings`. Runtime создаётся лениво при первом `DestructibleMeshComponent` после `limits.validate()` (`:L86-L108`). Далее обход объектов начиная с `runtime.cursor` (round-robin, `:L115-L117`, продвижение курсора - `:L168-L178`); `available()` ограничивает число операций за кадр и время главного потока (`:L111-L114`). Для компонента: инициализация экземпляра, `bind` запроса из очереди (`:L288`), `admission` и `submit` (`:L307-L335`; мгновенно отклонённый job завершает запрос с `errorMessage()`), ожидание `canPublish` (`:L339`), загрузка батчей по кускам в рамках `MaximumUploadBytesPerFrame` (`:L392-L420`), затем `commit` (`:L426`). Исключение переводит активный запрос в `UnsupportedMesh` и отменяет job (`:L474-L503`).

### 8.2 `afterPhysics`: удар

`src/engine/coreModule/ecs/systems/destructionSystem.cpp:L508-L566`. Для каждого компонента: `advance(dt)`, пересчёт `topologyBytes`, уменьшение кулдауна (`:L528`), синхронизация текущих поз render-кусков (`:L517-L545`). Затем, если у компонента включён `ImpactDamage` (по умолчанию `false`, `src/engine/coreModule/ecs/components/destructibleMeshComponent.h:L26`) и кулдаун истёк, перебираются `world->impacts()`:

```cpp
		for (const auto& impact : world->impacts()) {
			if (impact.closingSpeed < settings.ImpactSpeed || impact.normalImpulse < settings.ImpactImpulse) {
				continue;
			}
```

(`:L551-L553`). Для найденного куска запрашивается разрез плоскостью с нормалью удара через **среднюю точку между точкой удара и COM тела** (`:L559-L561`). Комментарий в коде: плоскость, касательная в точке удара, чаще всего даёт `NoSplit`. После запроса выставляется `ImpactCooldown` сцены (`SceneDestructionSettings(scene).ImpactCooldown`) и обработка прерывается (`:L562-L563`).

### 8.3 `radialDamage`

`radialDamage(scene, center, radius, damage, normal)` (`:L593-L636`): запрашивает тела в AABB шара, для каждого destructible-компонента находит ближайший кусок и его ближайший лист по `convexSegmentSeparation` (`:L615-L630`), затем вызывает `applyDamagePiece(piece, damage * (1 - nearest/radius), cutPoint, normal)` (`:L632`). Точка разреза - середина между центром листа и ближайшей точкой на поверхности (`:L622-L630`). Урон накапливается в компоненте: при `mDamage >= DamageThreshold` ставится запрос разреза, и `DamageThreshold` вычитается (`src/engine/coreModule/ecs/components/destructibleMeshComponent.cpp:L186-L209`). Взрыв ниже порога лишь копит урон.

### 8.4 Интерполяция рендера

Физика работает с фиксированным шагом, рендер с произвольным кадром: `App` передаёт `alpha = accumulator/fixedDt` в `presentDestructibles(alpha)` (см. [app-lifecycle](../core/app-lifecycle.md)). `present` (`src/engine/coreModule/ecs/systems/destructionSystem.cpp:L567-L592`) ограничивает alpha в `[0,1]`, интерполирует позицию линейно, ориентацию `Slerp(previous, current, alpha)` (`:L579`) и сообщает сцене об обновлении рендерера через `scene.notifyComponentChange(ComponentChange::Updated, ...)` (`:L585`; раньше - прямой `updateInBVH`; при удалении - `ComponentChange::Removed`, `:L68`). Предыдущая мировая матрица сохраняется для motion vectors (`:L587`). Узлы `Destruction.BeginFrame`, `BeforePhysics`, `AfterPhysics`, `Present` зарегистрированы в стадиях ECS (`src/engine/coreModule/ecs/sceneSimulationHost.cpp:L163-L194`); `Present` берёт `alpha = 1`, если 3D физика на паузе.

## 9. Опоры (support anchors)

Режим `Support = Anchored` позволяет статичному телу рассыпаться, когда пропала опора. Правила (`src/engine/destructionModule/destructibleDefinition.cpp:L10-L31`): нужны `Version == 2`, `Static == true` и 1..64 якоря с ненулевыми уникальными Id; без `Anchored` непустой `SupportAnchors` - ошибка. Якорь - ориентированный бокс (`SupportAnchorDesc`), координаты заданы в системе модели до центровки по COM; в мир он переводится при `initialize` (`src/engine/destructionModule/supportAnchors.cpp:L86-L98`).

### 9.1 SAT-проверка касания

`overlapsSupportAnchor` (`src/engine/destructionModule/supportAnchors.cpp:L100-L112`) возвращает `true`, если **любой лист** compound-куска перекрывает якорь. `overlapsLeaf` (`:L32-L83`) - SAT в `double` между hull и боксом: оси бокса, нормали граней hull, произведения \( e\times a_k \) рёбер hull на оси бокса (`:L63-L81`). Координаты предварительно сдвигаются относительно позиции листа, чтобы удалённое начало мира не портило арифметику (`:L37`). Пересечение должно превышать `MinimumOverlap = 1e-6` на **каждой** оси (`:L13`, `:L61`):

\[ \min(h_{\max},\, c+r) - \max(h_{\min},\, c-r) > 10^{-6}, \]

где \( [h_{\min},h_{\max}] \) - проекция hull на ось, \( c \) - проекция центра бокса, \( r \) - его проекционный радиус.

### 9.2 Union-find по кускам и якорям

`analyzeSupportGraph` (`src/engine/destructionModule/supportGraph.cpp:L30-L98`) - чистая функция: проверяет лимиты (`MaximumPieces = 4096`, `MaximumBonds = 16384`, `MaximumAnchors = 4096`, `MaximumAttachments = 16384`, `src/engine/destructionModule/supportGraph.h:L38-L43`), уникальность ненулевых Id, дубликаты рёбер; `bonds` объединяются в островки через union-find с **path halving** (`parent[node] = parent[parent[node]]`, а не полное сжатие путей; `src/engine/destructionModule/supportGraph.cpp:L66-L70`), объединение - по меньшему корню (`:L76`); островок поддержан, если к нему прикреплён хотя бы один включённый якорь (`:L87-L96`). Порядок результата стабилен.

!!! warning "Не подтверждено"
    Для чего в продукте предназначен `SupportBond` (связи неразрушенных кусков) - из кода видно только, что единственный вызывающий передаёт пустой список.

!!! info "Вывод"
    В `supportedPieces` вызов выглядит так: `analyzeSupportGraph({ pieces, {}, anchors, attachments })` (`src/engine/destructionModule/destructibleInstance.cpp:L46`) - **список связей всегда пуст**. Комментарий рядом: фрактура выдаёт один связный твёрдый кусок, а разделённые твёрдые тела не имеют целых связей, "даже когда новые грани касаются" (`:L44-L45`). Следствие: каждый кусок - отдельный островок, а "поддержан" означает "кусок напрямую касается включённого якоря". Это не граф связей и не модель напряжений: цепочка кусков, лежащих друг на друге и опирающихся на якорь только через соседа, **не** считается поддержанной. `supportedPieces` возвращает для каждого поддержанного островка `island.pieces.front()` (`src/engine/destructionModule/destructibleInstance.cpp:L24-L50`): раз список связей пуст, островок всегда из одного куска, и `front()` безвредно совпадает с этим куском. Код union-find при этом полностью рабочий и покрыт лимитами, но фактически вырожден до проверки касания.

### 9.3 Поведение при разрезе и переключении якоря

- **Инициализация**: Anchored-корень статичен, если касается якоря, иначе Dynamic с ограниченным временем жизни (`src/engine/destructionModule/destructibleInstance.cpp:L153-L158`).
- **Разрез статичного источника**: каждый фрагмент проверяется заново; опёртые остаются Static, остальные - Dynamic с `lifetimeLimited` и нулевым возрастом (`:L320-L333`).
- **`setSupportAnchorEnabled(anchor, enabled)`** (`:L393-L463`), вызывать нужно в безопасной точке физики (комментарий `destructibleInstance.h:L44`): отклоняет вызов без живого Anchored экземпляра или с неизвестным Id (`Rejected`), без изменения - `Unchanged` (`:L395-L407`). Иначе копия набора якорей проверяется на **статичных** кусках (`:L411-L419`); неопёртые заменяются новыми динамическими телами с копией `BodyDef`, силы и момента (`:L426-L455`). Сначала создаётся и валидируется весь пакет (`createBodies`), и только потом уничтожаются оригиналы (`:L444-L455`); зависимость тела (joint, attachment, force field) отклоняет всю операцию (`:L432-L435`). Идентификаторы кусков сохраняются, меняются хэндлы тел. Затем `mSupportAnchors` заменяется, ревизия растёт (`:L456-L458`).

!!! info "Вывод"
    Повторное включение якоря не "приваривает" упавшие куски обратно: проверяются только статичные тела (`:L415`), а динамические остаются динамическими.

## 10. Конфигурация

- Дескриптор: JSON-ключи таблицы 4.1; `Version`/`Geometry`/`Support` - enum-значения serdepp. Ключи `SupportAnchors[].Id/Center/HalfExtents/Orientation/Enabled` (`src/engine/destructionModule/destructibleDefinition.h:L24-L29`); `Orientation` - массив `[x,y,z,w]` (`:L34-L42`); `Id` обязан быть целым без знака (`src/engine/destructionModule/destructibleDefinition.cpp:L34-L39`).
- Сцена: `RuntimeSettings` (таблица в разделе 7) - ключ `Destruction` документа сцены; хранится в `EngineSceneSimulation::destructionSettings` (`src/engine/coreModule/ecs/sceneSimulationHost.cpp:L53`), доступ - `SceneDestructionSettings(scene)`; интерфейс `SceneSimulation::setDestructionSettings/getDestructionSettings` (`src/engine/sceneModule/sceneSimulation.h:L49-L50`).
- Компонент: `ImpactDamage`, путь `Definition` (`src/engine/coreModule/ecs/components/destructibleMeshComponent.h:L26`, `src/engine/coreModule/ecs/systems/destructionSystem.cpp:L133-L139`).
- Сборка: система целиком под `#if USE_PHYSICS_3D` (`src/engine/coreModule/ecs/systems/destructionSystem.h:L2`).

## 11. Ограничения и типичные ошибки

- Куски с joint, particle attachment или целевым force field **не режутся** (UnsupportedMesh); это явный отказ, а не молчаливая потеря связей.
- `bind` с заданным `piece` не проверяет, пересекает ли плоскость кусок; несрабатывание проявится как `NoSplit` из слайсера.
- Удар режет через середину между точкой удара и COM; при ударе в точку около COM плоскость может быть почти нулевой длины, это даёт `NoSplit`/`TooSmall` (вывод, не измерение).
- Порядок публикации фиксирован очередью: один тяжёлый разрез задерживает остальные кадры.
- Лимиты: `MaximumPieces 2..128`, `MaximumDepth 1..16`, фрактурные hull `512/64/256`.
- `Concave` требует `Version == 2` (`src/engine/destructionModule/destructibleDefinition.cpp:L49-L50`).
- Support-коллапс - только прямое касание якоря (раздел 9.2).

!!! bug "Подозрение"
    `src/engine/destructionModule/destructibleInstance.cpp:L381-L383`: ветка `candidates.empty()` стирает исходный кусок без замены. Достижима только если `count == 0`, а проверка `count < 2` пропускается лишь для выреза (`:L263`); при вырезе, полностью съедающем кусок, ветка корректна, в остальных случаях недостижима. Наблюдение по коду, не тест.

## 12. Связанные уроки курса

- [Фрактура](../../course/c6-simulation/fracture.md)
- [SAT и контакты](../../course/c6-simulation/sat-contacts.md)
- [Разрешение контактов](../../course/c6-simulation/contact-resolution.md)
