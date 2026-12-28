---
title: "C1.8 Управление ресурсами"
description: "Слои VFS и приоритет монтирований, контент-паки, handle против shared_ptr, weak-кэш с кастомным deleter, single-flight и обнаружение циклов, асинхронная загрузка на корутинах с отменой по generation/epoch, hot reload с транзакционным commit"
verified_at: ebeca4c9
---

# C1.8 Управление ресурсами

Справочные страницы подсистемы: [Виртуальная файловая система](../../engine/resources/vfs.md) и [Менеджеры ресурсов](../../engine/resources/resource-managers.md). Здесь мы объясняем идеи, которые за ними стоят, и проверяем их на коде. Предпосылки: урок [Аллокаторы](allocators.md) (владение памятью, `shared_ptr` и deleter) и урок [Корутины](coroutines.md) (`co_await`, `NextFrame`).

## 1. Задача

**В общем виде.** Игре нужны сотни мегабайт данных (текстуры, меши, шейдеры, материалы), которые:

- лежат в разных местах (папка разработчика, упакованный архив, патч с сервера, пользовательские сохранения);
- ссылаются друг на друга (материал -> шейдер и текстуры; сцена -> модели и материалы);
- нужны на нескольких системах одновременно и должны существовать в *одном экземпляре* (одна текстура в видеопамяти, а не пять копий);
- грузятся медленно (диск, декодирование, загрузка на GPU) и поэтому не должны блокировать кадр;
- меняются во время разработки (hot reload) и во время игры (патч контента).

Из этого вырастает пять подзадач. Адресация: как по имени найти байты. Идентичность: как два запроса получают один и тот же объект. Время жизни: когда выгружать. Асинхронность: как не остановить кадр и как отменить ненужное. Изменяемость: как заменить ресурс «на лету» и не оставить систему в полусломанном состоянии.

**В IkigaiEngine** каждая подзадача решена отдельным слоем:

| Подзадача | Механизм | Код |
|---|---|---|
| Адресация | стек наложений `FileSystem` (VFS) и контент-паки | `src/engine/resourceModule/fileSystem/fileSystem.cpp`, `src/engine/resourceModule/contentPacks.cpp` |
| Идентичность | кэш `weak_ptr` по нормализованному пути, single-flight | `src/engine/resourceModule/resourceManager.h` |
| Время жизни | `shared_ptr` + deleter, стирающий запись кэша | `src/engine/resourceModule/resourceManager.h:L431-L451` |
| Асинхронность | `ResourceRequest` на корутинах, отмена по `generation`/эпохе | `src/engine/resourceModule/resourceRequest.h` |
| Изменяемость | `commitResourceReload` под `lockGeneration` | `src/engine/resourceModule/resourceManager.h:L261-L271` |

!!! abstract "Теория"
    Общая схема «реестр ресурсов, идентификатор ресурса, счётчик ссылок, синхронная и асинхронная загрузка, диспетчер пакетов» описана у Jason Gregory, *Game Engine Architecture*, 3rd ed., CRC Press 2018, глава 7 «Resources and the File System». Мы будем сверять с ней решения движка и там, где они расходятся, объяснять причину.

## 2. Базовые понятия

**Виртуальный путь** — строка вида `/shaders/x.glsl`, не зависящая от того, где лежат байты. Загрузчик знает только виртуальный путь.

**Монтирование (mount)** — источник байт (каталог, ZIP, хранилище пользователя), привязанный к *alias* — префиксу виртуального пути. **Overlay (стек наложений)** — несколько монтирований покрывают одни и те же пути; победитель определяется порядком.

**Контент-пак (content pack)** — каталог `assets_packs/<id>/` с описанием `pack.json` (`id`, `platforms`, `requires`) и обычными папками `shaders/`, `materials/`, `models/`... Имя пака не входит в виртуальный путь.

**Ресурс** — загруженный и подготовленный объект (текстура на GPU, материал). **Дескриптор** — разобранный JSON-файл (`.texture`, `.mat`), по которому ресурс создаётся.

**Handle** — маленький непрозрачный идентификатор («индекс + поколение»), который нужно *разыменовать* через менеджер. **Умный указатель (`shared_ptr`)** — владеющая ссылка с атомарным счётчиком.

**Single-flight** — конкурентные запросы одного ключа выполняют загрузку один раз и делят результат. **Generation (поколение)** — монотонный счётчик версии состояния, по которому проверяют «не устарело ли моё знание». **Epoch (эпоха запроса)** — такой же токен, но на уровне одного пути.

```mermaid
flowchart TD
    subgraph Слои
      LD["Loader (Texture/Model/Material/Shader)"] --> RM["ResourceManager<R,C><br/>кэш + single-flight + запросы"]
      RM --> CC["ResourceConfigCache<br/>дескрипторы, ревизии"]
      RM --> FS["FileSystem (VFS)<br/>стек монтирований, generation"]
      FS --> M1["assets/engine -> /"]
      FS --> M2["assets_packs/* -> /"]
      FS --> M3["assets/game -> /"]
      FS --> M4["/user, /cache (резерв)"]
      FS --> M5["ZIP релиза -> /"]
    end
    RM -. "generation" .-> FS
    FW["FileWatcher"] --> RM
```

## 3. Математика

### 3.1 Приоритет монтирований как порядок

Пусть монтирования занумерованы в порядке добавления \(i = 1, \dots, M\); у монтирования \(i\) alias имеет длину \(\ell_i\) символов. Для пути \(p\) определим множество кандидатов \(C(p) = \{\, i : \text{alias}_i \text{ содержит } p \,\}\), где «содержит» — это `alias == "/"`, либо `p == alias`, либо `p` начинается с `alias + "/"`. Введём порядок

\[
i \succ j \iff \ell_i > \ell_j \ \ \lor\ \ (\ell_i = \ell_j \ \land\ i > j).
\]

То есть побеждает *более специфичный* alias, а при равной специфичности — *более новое* монтирование. Покажем, что код реализует именно его. Сначала список строится обходом с конца: порядок по убыванию \(i\). Затем `std::stable_sort` по убыванию \(\ell\). Устойчивая сортировка сохраняет взаимный порядок равных элементов, а равные по \(\ell\) уже стоят по убыванию \(i\). Следовательно, результат — убывание по паре \((\ell, i)\) в лексикографическом порядке, то есть \(\succ\).

Разрешение пути \(\mathrm{resolve}(p)\) берёт первый элемент в \(\succ\)-порядке, имеющий запись для \(p\), с тремя исключениями (tombstone, «файл закрывает поддерево», резерв), которые разобраны в разделе 5.

Для набора по умолчанию все loose-монтирования имеют alias `/` (\(\ell = 1\)), поэтому порядок определяется только индексом \(i\): `assets/game` (смонтирован последним) \(\succ\) паки в обратном алфавитном порядке \(\succ\) `assets/engine`.

### 3.2 Валидность запроса и отсутствие ABA

Пусть \(g(t)\) — значение счётчика поколений VFS в момент \(t\); он увеличивается на 1 при каждом `mount`/`unmount` и никогда не уменьшается. Пусть \(\mathrm{inv}_e\) — флаг инвалидации эпохи \(e\) пути. Запрос, начатый в момент \(t_0\), считается валидным в момент \(t\), если

\[
\mathrm{valid}(t) \;=\; \big(g(t) = g(t_0)\big)\ \wedge\ \neg\,\mathrm{inv}_e.
\]

Так как \(g\) строго монотонен, равенство \(g(t) = g(t_0)\) *доказывает*, что на отрезке \([t_0, t]\) набор монтирований не менялся (при условии, что 64-битный счётчик не переполнится). Это принципиальное отличие от сравнения «значение совпало» без счётчика: если бы мы сравнивали, скажем, адрес монтирования, то после «размонтировали старое, смонтировали новое по тому же адресу» проверка бы ошибочно прошла. Счётчик убирает ABA-проблему (A -> B -> A выглядит как «ничего не менялось»). Тот же приём — номер попытки `attempt` для записи `inFlight` (раздел 5.3).

### 3.3 Цикл зависимостей

Зависимости ресурсов образуют ориентированный граф \(G = (V, E)\): ребро \(u \to v\), если создание \(u\) требует \(v\). Загрузка — это обход в глубину. Цикл существует тогда и только тогда, когда при обходе встречается ребро в вершину, лежащую *на текущем пути рекурсии* (back edge). Поэтому достаточно хранить множество вершин «в процессе создания» и проверять принадлежность: \(O(1)\) на ребро и \(O(h)\) памяти для глубины \(h\). Именно так устроен `creating` (раздел 5.3).

### 3.4 Выигрыш single-flight

Пусть \(N\) потребителей одновременно запрашивают один ключ, загрузка занимает время \(T\) и \(S\) байт. Без дедупликации: \(N\) загрузок, \(N T\) суммарной работы, \(N S\) памяти, \(N-1\) копий лишние. С single-flight: одна загрузка, работа \(T\), память \(S\), а ожидающие получают результат не позже \(T\) после начала. Для \(N = 5\) материалов, использующих одну текстуру, это пятикратная экономия, причём главная ценность — *идентичность* (одна `TextureInterface` на всех), а не только время.

## 4. Алгоритм по шагам

**Запрос ресурса (асинхронный путь).**

1. Нормализовать путь (срезать `assets/engine/`, `assets/game/`, `assets_packs/<id>/`, `packs/<id>/`, привести `\` к `/`).
2. Прочитать `generation` VFS и взять (или создать) *эпоху* пути.
3. Составить ключ `generation:epoch:type:path`. Если по ключу уже есть живое состояние — вернуть новую подписку на него (single-flight, уровень запросов).
4. Иначе создать состояние и запустить корутину-производитель `Produce`.
5. Производитель вызывает `createResourceTask` загрузчика: проверить отмену, прочитать дескриптор и байты (`readAllTask`), дождаться зависимостей, создать GPU-ресурс, опубликовать дескриптор, положить ресурс в кэш, подписать на изменения файлов.
6. После каждого ожидания вызывать `control->check()`: если запрос отменён или поколение/эпоха устарели — бросить `ResourceLoadCancelled`.
7. Потребитель в `wait()` каждый кадр читает статус, пока не получит `Ready`.

**Синхронная загрузка (`loadResourceChecked`).** найти в кэше; иначе проверить цикл по `creating`; иначе проверить `inFlight` и ждать создателя; иначе стать создателем с новым номером `attempt`; создать; опубликовать только если запись `inFlight` ещё принадлежит этой попытке.

**Hot reload.**

1. `FileWatcher` обнаружил изменение mtime/size, главный поток вызвал слушателя.
2. Менеджер читает новый дескриптор (*кандидата*) и готовит замену вне блокировок (создаёт новую текстуру/материал).
3. Транзакция: взять `lockGeneration(candidate.generation)`, затем мьютекс кэша; проверить, что ресурс в кэше всё тот же; выполнить `noexcept`-обмен состояния; опубликовать дескриптор.
4. Пересобрать набор наблюдаемых файлов (в любом исходе).

## 5. Как это сделано в IkigaiEngine

### 5.1 Слои VFS и приоритет

`Core` создаёт `FileSystem` и кладёт его в `ServiceManager` (`src/engine/coreModule/core/core.cpp:L150-L151`). Порядок монтирования по умолчанию: `/cache`, `/user` (через `PlayerProfileService`, `src/engine/coreModule/core/core.cpp:L204-L210`), затем либо ZIP-релиз на `/`, либо loose-активы. Выбор — `--content-release`/`restore()` против `mountLooseAssets` (`src/engine/coreModule/core/core.cpp:L226-L232`). Loose-активы монтируются так:

`src/engine/resourceModule/contentPacks.cpp:L79-L84`

```cpp
#else
	for (const auto& pack : ContentPackRoots(root)) {
		files.addNativeFileSystem(pack.generic_string(), "/");
	}
	files.addNativeFileSystem(root + "assets/game/", "/");
#endif
```

`ContentPackRoots` собирает каталоги `assets_packs/*`, у которых есть файл `pack.json`, и сортирует их по пути (`src/engine/resourceModule/contentPackRoots.cpp:L5-L23`). Дальше работает порядок \(\succ\) из раздела 3.1:

`src/engine/resourceModule/fileSystem/fileSystem.cpp:L341-L349`

```cpp
	std::vector<std::shared_ptr<Mount>> ordered(const std::string& path) const {
		std::lock_guard lock(mutex);
		std::vector<std::shared_ptr<Mount>> result;
		for (auto it = mounts.rbegin(); it != mounts.rend(); ++it)
			if (Contains((*it)->info.alias, path))
				result.push_back(*it);
		std::stable_sort(result.begin(), result.end(), [](const auto& a, const auto& b) { return a->info.alias.size() > b->info.alias.size(); });
		return result;
	}
```

Это буквально реализация доказательства из 3.1: обход с конца и `stable_sort` по длине alias. Для пути `/shaders/a.glsl` и монтирований `engine, post, virtual_geometry, game` (все на `/`) порядок опроса: `game`, `virtual_geometry`, `post`, `engine`. Для пути `/user/x` первым идёт монтирование с alias `/user` (длина 5 > 1).

Три правила остановки в `resolve` (`src/engine/resourceModule/fileSystem/fileSystem.cpp:L350-L377`):

- **Tombstone**: если путь попадает в `deletedPaths` монтирования, поиск прекращается и нижние слои не просматриваются (так патч «удаляет» файл);
- **файл закрывает поддерево**: если родитель пути в этом монтировании — файл, а не каталог, возвращается «не найдено»;
- **резерв**: корневое монтирование `/` никогда не обслуживает `/user` и `/cache` (`src/engine/resourceModule/fileSystem/fileSystem.cpp:L233-L238`), поэтому файловый слой контента на `/` не перекрывает данные игрока.

Виртуальный путь нормализуется на входе: `:` и `..` бросают исключение, поэтому выйти из виртуального дерева невозможно (`src/engine/resourceModule/fileSystem/virtualPath.cpp:L7-L25`).

!!! abstract "Теория"
    Идея «набор источников + порядок поиска» — это *search path*. Самые известные примеры: `.pak`-файлы Quake (поздние архивы перекрывают ранние), библиотека PhysFS (`PHYSFS_mount` с флагом `appendToPath`), патч-паки Unreal Engine (в обычной практике — файл с суффиксом `_P`, который монтируется с бóльшим приоритетом). Различие с Unix: в Unix точка монтирования *заменяет* поддерево, в overlay-подходе слои *накладываются*, и каждый путь разрешается независимо. Движок сочетает оба понятия: длина alias даёт Unix-подобную специфичность, а порядок — overlay.

### 5.2 Контент-паки

Правила проекта (`AGENTS.md`, раздел «Resources»): корни ресурсов — только `assets/` и `assets_packs/`; `assets/` упаковывается для каждой платформы; фича-пак лежит в `assets_packs/<pack>/` с `pack.json` (`id`, `platforms`, `requires`); имя пака не входит в виртуальный путь и не должно появляться в строках C++; один относительный путь живёт в одном месте.

Примеры: `post` с `"platforms": ["*"]` (все платформы), `virtual_geometry` — только `windows`, `linux`, `macos` и `"requires": ["gpu_cull"]` (`assets_packs/post/pack.json:L1-L7`, `assets_packs/virtual_geometry/pack.json:L1-L11`).

!!! info "Вывод"
    Рантайм движка **не читает** поля `platforms` и `requires`: C++ лишь проверяет, что `pack.json` существует (`src/engine/resourceModule/contentPackRoots.cpp:L5-L23`), и монтирует каталог. Платформенная выборка и граф зависимостей реализованы *на этапе сборки* в `utils/assets/content_packs.py`: `read_packs` валидирует поля, `select_packs` берёт паки платформы и рекурсивно подтягивает `requires` с обнаружением циклов (`utils/assets/content_packs.py:L49-L72`, `:L75-L104`), `stage` копирует выбранное в целевое дерево, а для APK пишет список `content_packs.json` (`utils/assets/content_packs.py:L115-L157`). Тогда рантайм Android/Quest читает этот список и монтирует `engine`, `packs/<id>` и `game` (`src/engine/resourceModule/contentPacks.cpp:L17-L34`, `:L64-L72`). Это разделение «планирует сборка, монтирует рантайм» объясняет правило «включаемый файл должен лежать на каждой платформе, где лежит включающий»: граф `requires` определяет состав поставки. Отдельный сканер проверяет ссылки между файлами, включая `#include`. `src/engine/resourceModule/assetDependencyScanner.cpp:L214-L230`, `src/engine/resourceModule/assetDependencyScanner.cpp:L327-L385`.

Ещё одно следствие: при совпадении относительного пути в двух паках побеждает алфавитно более поздний (`src/engine/resourceModule/contentPackRoots.cpp:L15-L22`), а `assets/game` всегда побеждает паки. Поэтому правило «один путь — одно место» — это не стиль, а способ избежать зависимости результата от алфавита.

### 5.3 Handle или `shared_ptr`: двойная модель

Ресурсы в движке — это `shared_ptr`: `template <typename T> using ResourcePtr = std::shared_ptr<T>;` (`src/engine/resourceModule/resourceManager.h:L24`). Сцена удерживает ресурсы списком `std::vector<std::shared_ptr<void>>` — «стёртые по типу» владельцы, которые кладутся после `co_await request.wait()` (`src/engine/coreModule/core/sceneResourcePreparation.cpp:L44-L55`).

Но *handle*-модель в движке тоже есть, и важно понимать, где и почему:

| Что | Тип | Как проверяется |
|---|---|---|
| Сущность ECS | `EntityHandle{id, owner, generation}` | `src/engine/ecsModule/entityManager.h:L41-L57` |
| Экземпляр компонента | `ComponentHandle<T>{owner, type, generation}`, «непустой handle всё равно может быть устаревшим» | `src/engine/ecsModule/componentHandle.h:L10-L30` |
| Слот в bindless-таблице GPU | `BindlessResourceHandle{binding, index, generation}` | `src/engine/renderModule/backends/interface/driverInterface.cpp:L65-L128` |
| Текстура, материал, шейдер | `shared_ptr` | `src/engine/resourceModule/resourceManager.h:L24` |

`BindlessResourceTable::release` увеличивает `generation` слота и сбрасывает ссылки на ресурс; устаревший handle отвергается с `invalid_argument("Stale bindless resource handle")` (`src/engine/renderModule/backends/interface/driverInterface.cpp:L113-L128`). Комментарий над таблицей честно признаёт предел: поколения проверяют handle на CPU, но не защищают голые индексы в GPU-данных (`src/engine/renderModule/backends/interface/bindlessInterface.h:L31-L33`).

!!! info "Вывод"
    Выбор диктуется тем, *кто разыменовывает*. Индекс в массиве используется шейдером на GPU, указатель туда передать нельзя, поэтому нужен handle-индекс; поколение даёт CPU-проверку. Компоненты ECS перемещаются между архетипами, поэтому адрес нельзя запоминать, нужен handle. А ресурс (текстура) создаётся редко, читается всеми, и её время жизни определяется «пока кто-то использует» — для этого естественен счётчик ссылок. Расплата за `shared_ptr`: каждое копирование — атомарная операция; ресурс не может быть перемещён в памяти; «владеющий цикл» (A держит B, B держит A) никогда не освободится.

!!! abstract "Теория"
    Аргументы за handle подробно изложены у Niklas Gray (Bitsquid), «Managing Decoupling Part 4: The ID Lookup Table», blog, 2011, и у Andre Weissflog, «Handles are the better pointers», blog floooh.github.io, 2018: handle в 4–8 байт, проверка поколением, центральная таблица, возможность уплотнять данные и безопасно выгружать. Платой становится необходимость явного разыменования через менеджер и отсутствие автоматического управления временем жизни: кто-то обязан вызвать `release`.

### 5.4 Weak-кэш и кастомный deleter

Кэш — `unordered_map<string, weak_ptr<R>>` (`src/engine/resourceModule/resourceManager.h:L640-L649`): он *не владеет* ресурсом. Но тогда запись в карте надо убрать, когда умрёт последний владелец. Для этого загрузчик передаёт `shared_ptr` кастомный deleter (`createCacheDeleter`), который стирает запись. Ключевая часть:

`src/engine/resourceModule/resourceManager.h:L440-L451`

```cpp
				std::lock_guard<std::recursive_mutex> lock(state->mutex);
				const auto it = state->resources.find(key);
				if (it == state->resources.end()) {
					return;
				}
				const auto live = it->second.lock();
				if (live && live.get() != ptr) {
					return;
				}
				state->resources.erase(it);
			};
		}
```

Три защиты в одном замыкании. (1) В начале (`:L435-L439`) удерживаются токены жизни менеджера и кэша: менеджер мог умереть раньше ресурса. (2) Запись стирается, только если она не указывает на *другой живой* объект: `live && live.get() != ptr` означает, что под тем же ключом уже лежит новая версия (например, после перезагрузки), и стирать её нельзя. (3) Адреса не страшны: deleter вызывается *до* освобождения памяти старого объекта, поэтому новый объект не может занять тот же адрес, пока идёт сравнение.

`recursive_mutex` нужен потому, что последний владелец может умереть на любом потоке и в любом месте, в том числе внутри кода, уже держащего мьютекс кэша.

Побочный урок: «загрузил и выбросил указатель» = «загрузил зря». Если новая сцена запрашивает ресурсы *после* того, как старая освободила свои, общие текстуры будут выгружены и загружены заново. Поэтому порядок «сначала получить новое, потом отпустить старое» важен. Этот вывод следует из модели владения, но в коде сцены специально не проверялся.

!!! abstract "Теория"
    Weak-кэш — известный приём (в Java — `WeakHashMap`/`SoftReference`, в .NET — `WeakReference`). Альтернатива — *tracing GC*: именно так устроено управление `UObject` в Unreal Engine (см. раздел 7). Мы получаем детерминированное освобождение (память отдаётся в момент последней ссылки, что важно для VRAM) ценой циклов и атомарных счётчиков.

### 5.5 Single-flight и циклы

Синхронный вход `loadResourceChecked` решает две задачи одной структурой. Контракт описан комментарием (`src/engine/resourceModule/resourceManager.h:L118-L120`): у нормализованного пути один создатель, остальные потоки ждут его попытку без удержания мьютекса, повторный вход того же потока определяется по множеству `creating`.

`src/engine/resourceModule/resourceManager.h:L132-L141`

```cpp
				const auto self = std::this_thread::get_id();
				if (creating.contains(creationKey)) {
					throw std::runtime_error("Resource dependency cycle: " + _path);
				}
				if (const auto inFlight = mCache->inFlight.find(_path); inFlight != mCache->inFlight.end()) {
					if (inFlight->second.creator == self) {
						throw std::runtime_error("Resource dependency cycle: " + _path);
					}
					pending = inFlight->second.future;
				}
```

- **Тот же поток** запрашивает путь, который сам создаёт: `creating.contains(...)` или `inFlight->second.creator == self` -> `runtime_error("Resource dependency cycle: ...")`. Ждать собственный `promise` значило бы взаимную блокировку. Это ровно проверка «ребро в вершину на текущем пути» из 3.3.
- **Другой поток**: берёт `shared_future` создателя и ждёт его без мьютекса (`pending.get()`, `:L150-L152`).
- Исключение создателя пробрасывается всем ожидающим (`promise.set_exception`, `:L176-L181`).
- `creating` — `static thread_local` внутри члена шаблона (`:L106`): множество своё у каждой инстанциации менеджера и у каждого потока.

!!! abstract "Теория"
    Single-flight известен по Go: пакет `golang.org/x/sync/singleflight` (`Group.Do(key, fn)`). Он схлопывает конкурентные вызовы с одним ключом. Отличие здесь — добавлена детекция реентерабельного вызова на том же потоке (в Go такой вызов зависнет).

!!! bug "Подозрение"
    Проверка циклов реализована в синхронном пути. В асинхронном (`ResourceRequests`) повторный запрос того же ключа возвращает *то же* состояние (`src/engine/resourceModule/resourceRequest.h:L98-L100`), а корутина `A`, ожидающая `B`, которая ожидает `A`, будет вечно опрашивать статус с `NextFrame()` (`:L56-L70`). В коде загрузчиков зависимости идут по слоям типов (материал -> шейдер и текстуры), так что цикл между менеджерами маловероятен, но защиты от него на этом пути не прослежено. Не воспроизводилось.

Кроме того, `inFlight` индексируется только путём (`:L136`), а ключ `creating` включает тип загрузки (`:L105`); ключ запроса — `generation:epoch:type:path` (`:L79`). Кэш ресурсов — только по пути, поэтому `FILE` и `RESOURCE` для одного пути делят слот. Это наблюдение, без вывода.

Защита от ABA для `inFlight` — номер `attempt`. Публикация результата происходит только если запись всё ещё принадлежит этой попытке:

`src/engine/resourceModule/resourceManager.h:L164-L172` — под мьютексом после `syncGeneration()` создатель проверяет `active->second.attempt == attempt`; `InFlightGuard` в деструкторе снимает запись тем же условием (`:L558-L563`). Если за время создания сменилось поколение VFS, запись очищена, и «старый» ресурс не попадёт в новый кэш.

### 5.6 Асинхронная загрузка: корутины, generation и epoch

`requestResource` берёт `Scheduler` и `FileSystem`, читает поколение и эпоху пути, строит ключ `generation:epoch:type:path` и привязывает предикат валидности (`src/engine/resourceModule/resourceManager.h:L73-L84`).

Предикат собран в `requestValidity` — это формула из 3.2:

`src/engine/resourceModule/resourceManager.h:L478-L480`

```cpp
		static auto requestValidity(FileSystem& files, uint64_t generation, std::shared_ptr<RequestEpoch> epoch) {
			return [&files, generation, epoch = std::move(epoch)] { return !epoch->invalidated.load() && files.generation() == generation; };
		}
```

`RequestEpoch` — общий объект с атомарным флагом `invalidated` (`src/engine/resourceModule/resourceManager.h:L460-L476`); `unloadResource` помечает эпоху пути невалидной, стирает ресурс, `inFlight`, наблюдения и дескриптор (`:L196-L211`). Любая выданная до этого подписка при следующем `control->check()` получит `ResourceLoadCancelled`.

Теперь жизненный цикл запроса. Подписка (`ResourceRequest`) считает потребителей; когда отменяется *последний* до `Ready`, выставляется `cancelled` (`src/engine/resourceModule/resourceRequest.h:L34-L51`). Производитель поймает это в ближайшем `check()`:

`src/engine/resourceModule/resourceRequest.h:L127-L136`

```cpp
	static COROUTINE::Task<> Produce(std::shared_ptr<State> state, Factory factory) {
		try {
			state->control->check();
			state->status = ResourceLoadStatus::Loading;
			auto value = co_await factory(state->control);
			state->control->check();
			if (!value)
				throw std::runtime_error("Resource loader returned an empty resource");
			state->value = std::move(value);
			state->status = ResourceLoadStatus::Ready;
```

Завершается он тремя исходами: `Ready`, `Failed` (с сохранённым `exception_ptr`), `Cancelled` (`:L137-L142`). Неудавшийся запрос *повторяется* при следующем обращении: `request()` возвращает существующее состояние только если оно не `Failed` и не `Cancelled` (`:L98-L100`).

Чтение файла — отдельная корутина `readFileTask`. На нативных платформах блоки по 64 KiB читает пул ввода-вывода (`dispatchIo`), корутина лишь опрашивает билет, и **отмена кооперативна на двух уровнях**: `check()` в корутине и `std::stop_token` в рабочем потоке (`src/engine/resourceModule/fileSystem/fileSystem.cpp:L569-L615`). Размер блока — константа `64 * 1024` (`src/engine/resourceModule/fileSystem/fileSystem.cpp:L560`). Деструктор `CancelOnExit` просит остановку, когда корутину уничтожают (`:L590-L595`).

Асинхронная загрузка материала показывает «зависимости как co_await»: шейдер, затем текстуры каждого слоя, затем `createMaterial`; локальный вектор `dependencies` держит их живыми до `co_return` (`src/engine/resourceModule/materialManager.cpp:L121-L142`, `:L146`).

!!! abstract "Теория"
    Кооперативная отмена — стандартная модель: `CancellationToken` в .NET, `context.Context` в Go, `std::stop_token` в C++20 (P0660, N. Josuttis, J. Wakely и др., принят в C++20). Принцип один: отмена — просьба, исполнитель сам проверяет флаг в безопасных точках. Принцип структурной конкурентности (Е. Ниблер, «Structured Concurrency», blog, 2020): время жизни задачи не должно превышать время жизни её владельца. Здесь его обеспечивают подписки и `shutdown()`, отменяющий все запросы при разрушении менеджера (`src/engine/resourceModule/resourceRequest.h:L113-L124`).

### 5.7 Hot reload: подготовка вне блокировок, фиксация транзакцией

Цикл кадра опрашивает `FileWatcher` раз в `DELAY_UPDATE` (5000 мс) и применяет события на главном потоке (`src/engine/coreModule/core/app.cpp:L282-L292`, `src/engine/resourceModule/fileWatcher.h:L26`). Дальше менеджер читает новый дескриптор и **готовит замену до всякой блокировки**; для текстуры:

`src/engine/resourceModule/textureManager.cpp:L554-L568`

```cpp
		auto replacement = ServiceManager::Get<RENDER::Renderer>().createTexture(config, data);
		if (!replacement) {
			return false;
		}
		const auto swap = [&]() noexcept { return res->adoptReloadedTexture(*replacement); };
		if (!(candidate.descriptor ? CommitReload(path, candidate, swap) : swap())) {
			return false;
		}
		std::unordered_set<std::string> paths { path };
		paths.insert(config.pathTexture.begin(), config.pathTexture.end());
		if (candidate.descriptor) {
			paths.insert(candidate.descriptor->streamMips.begin(), candidate.descriptor->streamMips.end());
			mStreaming.track(res, *candidate.descriptor, candidate.generation);
		}
		addFileWatchSubscribe(path, paths, res);
```

Здесь важны три вещи. (1) `createTexture` (`src/engine/resourceModule/textureManager.cpp:L554`) создаёт *новый* GPU-объект рядом со старым: если что-то пошло не так, исходный ресурс остался нетронутым. (2) Фиксация — `CommitReload(path, candidate, swap)` или прямой `swap`, где `swap` — `noexcept`-лямбда: `res->adoptReloadedTexture(*replacement)` обменивает внутренности существующего объекта (идентичность `shared_ptr` не меняется, поэтому у всех держателей текстура «обновилась сама»; в Vulkan-варианте это `swap` образа, view и sampler, `src/engine/renderModule/backends/vk/textureVk.cpp:L394-L406`). (3) После успеха подписки на файлы пересобираются.

Сам commit — транзакция с проверками:

`src/engine/resourceModule/resourceManager.h:L263-L271`

```cpp
		bool commitResourceReload(const std::string& resourceKey, const ResourcePtr<ResourceT>& resource, const std::string& configKey,
			const Candidate& candidate, Swap swapPreparedState) {
			const auto mount = ServiceManager::Get<FileSystem>().lockGeneration(candidate.generation);
			if (!mount.owns_lock()) {
				return false;
			}
			std::lock_guard lock(mCache->mutex);
			return matchesTrackedResource(resourceKey, resource, candidate.generation) && this->CommitReload(configKey, candidate, swapPreparedState);
		}
```

`lockGeneration(expected)` возвращает пустой `unique_lock`, если поколение уже сменилось, и держит `recursive_mutex` монтирований, если совпадает (`src/engine/resourceModule/fileSystem/fileSystem.cpp:L732-L738`). Значит, между проверкой и обменом никто не смонтирует и не размонтирует слой. Затем под мьютексом кэша `matchesTrackedResource` проверяет, что в кэше по этому ключу всё ещё *тот же* объект (сравнение через `owner_before`, `src/engine/resourceModule/resourceManager.h:L454-L458`). Публикация дескриптора (`CommitReload`) требует `std::is_nothrow_invocable` у обмена (`src/engine/resourceModule/resourceConfigCache.h:L121-L147`) — на уровне типов обмен не может бросить. Итог: либо ресурс и дескриптор обновлены вместе, либо не изменено ничего.

После колбэка набор наблюдаемых файлов пересобирается «в любом исходе»; при неудаче сохраняются и прежние зависимости, и «попытавшиеся» родители, чтобы следующая правка исправленного файла не потерялась (`src/engine/resourceModule/resourceManager.h:L363-L384`).

!!! abstract "Теория"
    Это идиома *copy-and-swap* и сильная гарантия исключений: подготовить новое состояние в стороне, зафиксировать обменом, который не бросает (H. Sutter, *Exceptional C++*, Addison-Wesley 2000, задачи по безопасности исключений; D. Abrahams, «Exception-Safety in Generic Components», 2000). Тот же шаблон «писатель готовит версию, читатели видят атомарную подмену» лежит в основе RCU в ядре Linux (P. McKenney, *Is Parallel Programming Hard, And, If So, What Can You Do About It?*, свободная книга).

Заметим и границы механизма. `FileWatcher` только опрашивает нативные файлы, упакованные в ZIP ресурсы считаются неизменяемыми (`src/engine/resourceModule/fileWatcher.cpp:L319-L323`), а при `USE_FILE_WATCHER` выключенном все методы — пустые заглушки (`src/engine/resourceModule/fileWatcher.cpp:L11-L48`).

Если одновременно изменились шейдер и материал, который его использует, `applyUpdate` строит порядок вызовов по подпискам. При успешной перезагрузке шейдера его потребитель получит обновлённые данные. При цикле оставшиеся группы всё равно получают попытку перезагрузки. `src/engine/resourceModule/fileWatcher.cpp:L198-L275`.

### 5.8 Generation как общий приём

Один и тот же приём — «запомнить поколение, сравнить позже» — встречается в движке многократно: `ResourceManager::syncGeneration`, `ResourceConfigCache`, `ResourceResolver` (карта `/resource-map.json` перечитывается, когда `mGeneration != mFiles.generation()`, `src/engine/resourceModule/resourceResolver.cpp:L3-L15`), `BindlessResourceHandle`, `ComponentHandle`.

`ResourceManager::syncGeneration` (`src/engine/resourceModule/resourceManager.h:L537-L545`) при расхождении очищает `resources`, `inFlight` и `watches`. Здесь выбрана стратегия «ленивая инвалидация»: при смене монтирований ничего не обходится, а следующий поиск замечает расхождение и очищает кэш целиком. Уже выданные `shared_ptr` остаются валидными; теряется только возможность найти их по пути.

## 6. Стоимость

**Разрешение пути.** Каждое `ordered()` берёт `mutex`, копирует `shared_ptr` на подходящие монтирования (атомарные инкременты) и сортирует: \(O(M \log M)\) на запрос при \(M\) монтированиях, плюс выделение вектора (`src/engine/resourceModule/fileSystem/fileSystem.cpp:L341-L349`). Поиск также проверяет компоненты пути на диске. Конкретная задержка зависит от файловой системы и её кэша. `src/engine/resourceModule/fileSystem/fileSystem.cpp:L264-L293`.

**Кэш.** `findNormalized` берёт `recursive_mutex` кэша, вызывает `syncGeneration` (чтение атомарного счётчика) и делает поиск по хэшу строки: \(O(|path|)\). `NormalizePath` создаёт несколько временных строк и `std::filesystem::path` (`src/engine/resourceModule/resourceManager.h:L55-L72`), так что вызывать его на каждый кадр для каждого объекта не стоит. Движок этого и не делает: запросы идут при подготовке сцены.

**Загрузка.** Доминирует чтение и декодирование (диск, PNG/Assimp), затем создание GPU-ресурса. Чтение вынесено в пул ввода-вывода, CPU-разбор Assimp — в `TaskSystem`, GPU-создание остаётся на потоке корутин; `YieldIfBudgetExceeded` передаёт управление, если кадр исчерпал бюджет.

**Что измеряет движок.** Профилирование загрузки включается флагом `--profile-loading` (`LoadTimer`, `src/engine/coreModule/core/application.cpp:L54`), память — через `AllocationTracker` по категориям `Texture/Mesh/Model/Shader/Material` (урок [Аллокаторы](allocators.md)). Бенчмарков «сколько стоит `ordered()`» или single-flight в `testModule/` не найдено (поиск по имени).

## 7. Альтернативы и современная практика

!!! abstract "Теория"
    - **Unreal Engine.** Ресурсы — `UObject`, их время жизни ведёт *tracing garbage collector*: объект жив, пока достижим из корней, а не по счётчику. Ссылки бывают жёсткие (загружают актив вместе с владельцем) и *мягкие* — `TSoftObjectPtr`/`FSoftObjectPath`, то есть путь, который загружают явно. Каталог метаданных — *Asset Registry* (`IAssetRegistry`): индекс всех активов (класс, теги, зависимости) без их загрузки. Асинхронную загрузку выполняет `FStreamableManager::RequestAsyncLoad`, возвращающий `FStreamableHandle`: пока handle жив, активы удерживаются. Данные лежат в `.pak`/IoStore с порядком монтирования и патчами. Документация: Unreal Engine Documentation, разделы «Asset Registry», «Asynchronous Asset Loading».
    - **Unity Addressables.** Ресурс идентифицируется *адресом* (ключом), каталог (*catalog*) сопоставляет ключ с расположением и набором `AssetBundle`-групп; загрузка — `Addressables.LoadAssetAsync<T>()` возвращает `AsyncOperationHandle<T>`; ресурсы подсчитываются по ссылкам, их нужно явно освободить (`Addressables.Release`); зависимости-бандлы подгружаются автоматически, а удалённый каталог позволяет обновлять контент без пересборки игры. Документация: Unity Manual и пакет *Addressables*.
    - **Gregory.** *Game Engine Architecture*, 3rd ed., гл. 7: реестр ресурсов по GUID, счётчик ссылок, разделение синхронной и асинхронной загрузки.

Параллели с движком, которые полезно запомнить:

| Unreal / Unity | IkigaiEngine | Различие |
|---|---|---|
| `FStreamableHandle` / `AsyncOperationHandle` | `ResourceRequest<T>` | подписка, `status/cancel/wait`; без явного `Release` — владение у `shared_ptr` |
| Asset Registry / Addressables catalog | `/resource-map.json`, манифест `ContentService` | движок не индексирует весь каталог заранее |
| Группы / бандлы | контент-паки `assets_packs/` | граф `requires` проверяется на сборке |
| patch pak / удалённый каталог | ZIP-релиз и tombstones в `deletedPaths` | порядок монтирования даёт приоритет |
| tracing GC / ручной `Release` | `weak_ptr` + `shared_ptr` + deleter | циклы владения не собираются |

Как выбирать. Weak-кэш с `shared_ptr` прост и детерминирован, и для движка масштаба «десятки тысяч ресурсов» его достаточно. Когда ресурсов миллионы, нужна нагрузка по метаданным без загрузки (Asset Registry), приоритеты и стриминг по бюджету памяти, а не по счётчику ссылок. Для обучения важно увидеть, что у любого решения те же пять подзадач из раздела 1 — различается лишь способ их решить.

## 8. Упражнения

1. **Приоритет на бумаге.** Дан порядок монтирования: `/cache` (native), `/user` (storage), `engine`, `post`, `virtual_geometry`, `game` (все четыре на `/`), затем ZIP-патч на `/` с `deletedPaths = ["/shaders/old"]`. Для путей `/user/save.json`, `/shaders/old/a.glsl`, `/shaders/a.glsl` (есть в `engine` и `post`) определите победителя по \(\succ\) и правилам остановки. Какое значение `generation` будет после этого набора монтирований, если стартовое равно 0 и каждое `mount` увеличивает его на 1?
2. **Single-flight (эксперимент в `testModule/`, без правки движка).** Напишите производный от `ResourceManager<R, void>` тестовый менеджер, чей `createResource` считает вызовы и спит 50 мс. Запустите 8 потоков с `loadResource` одного пути: ожидайте один вызов и 8 одинаковых `shared_ptr`. Затем сделайте менеджер, чей `createResource("a")` вызывает `loadResource("b")`, а тот — `loadResource("a")`: ожидайте `runtime_error` с «dependency cycle». Что произойдёт, если `loadResource("b")` вызвать из *другого* потока? Объясните различие через `creating` и `inFlight`.
3. **Эпохи и отмена.** Выпишите по коду `requestResource` ключ запроса для пути `/textures/a.png`, `generation = 7`, эпохи 3, типа `FILE`. Затем разберите последовательность: запрос стартовал; вызван `unloadResource("/textures/a.png")`; затем запрос повторён. Сколько эпох и состояний будет создано, какой статус получит первая подписка и почему вторая не получит её состояние? Подтвердите разбором `ResourceRequests::request`.
4. **Откат hot reload.** В `reloadResource` текстуры `createTexture` вернул `nullptr`. Опишите по коду, что останется в кэше, в наблюдаемых файлах и у держателей `shared_ptr`. Затем спроектируйте (на бумаге) то же с *нейтральным* `swap`, который может бросить, и покажите, какое нарушение гарантий оно допускает. Свяжите с `requires std::is_nothrow_invocable` у `CommitReload`.

**Проверка решения задания 1.** `/user/save.json` ищется в хранилище профиля. Патч скрывает `/shaders/old/a.glsl`, а `/shaders/a.glsl` берётся из `post`, если в более поздних слоях его нет. Семь монтирований дают поколение 7.

## См. также

- Справочник: [VFS](../../engine/resources/vfs.md), [Менеджеры ресурсов](../../engine/resources/resource-managers.md), [Доставка контента](../../engine/resources/content-delivery.md), [Проверка зависимостей](../../engine/resources/asset-validation.md), [Пайплайн ассетов](../../engine/resources/asset-pipeline.md), [Корутины](../../engine/core/coroutines.md), [Задачи](../../engine/core/tasks.md).
- Соседние уроки: [Аллокаторы](allocators.md), [Корутины](coroutines.md), [Хранилище ECS](ecs-storage.md) (`ComponentHandle`), [Игровой цикл](game-loop.md), [Виртуальная геометрия: streaming](../c5-virtual-geometry/streaming.md) (`RangeFile`, STORED-записи ZIP).
- Wiki: `wiki/entities/resource-manager.md`, `wiki/entities/virtual-file-system.md`.
