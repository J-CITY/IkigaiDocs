---
title: Конвейер шейдеров - GLSL, SPIR-V, кэш и кросс-компиляция
description: От .shader и #include до SPIR-V (glslang), дискового кэша, SPIRV-Reflect и бэкенд-специфичных HLSL/MSL/GLSL через SPIRV-Cross, включая патч для DX12 ray tracing и hot reload
verified_at: 3d53a5a6
---

# Конвейер шейдеров - GLSL, SPIR-V, кэш и кросс-компиляция

## 1. Назначение и границы

Страница описывает, как шейдерный исходник превращается в объект GPU: чтение `.shader`, раскрытие `#include`, подстановка констант PBR-слоёв, компиляция GLSL -> SPIR-V через glslang, дисковый кэш SPIR-V, reflection через SPIRV-Reflect, кросс-компиляция SPIR-V в GLSL/ES (OpenGL), HLSL (DirectX 12) и MSL (Metal), напрямую в Vulkan, а также патч SPIRV-Cross для ray tracing в DX12 и горячую перезагрузку. Не входят: сами шейдерные алгоритмы ([E5.x](../rendering/architecture.md)), RHI и бэкенды ([E5.2](../rendering/rhi.md)), общий механизм загрузчиков ([E4.2](resource-managers.md)).

!!! info "Вывод"
    Единый язык исходников - **Vulkan-диалект GLSL (`#version 450`)**; он всегда компилируется во время выполнения в SPIR-V, и это SPIR-V - «общий знаменатель» для всех бэкендов. Отдельного офлайн-шага компиляции шейдеров в репозитории нет (проверено: `utils/assets/` содержит только `sync_assets.py` и `content_packs.py`). Цена - старт-ап: поэтому появился дисковый кэш SPIR-V (раздел 4.4).

## 2. Место в архитектуре

```mermaid
flowchart TD
    sh[".shader JSON<br/>Paths{стадия: путь}"] --> sl["ShaderLoader::ResolveSources<br/>readShaderSource: #include, PBR define"]
    sl --> be["ShaderXxx::create (бэкенд)"]
    be --> glslang["CompileGlslToSpirv<br/>glslang + дисковый кэш"]
    glslang --> refl["GetReflection<br/>SPIRV-Reflect"]
    glslang --> vk["Vulkan: vk::ShaderModule<br/>напрямую SPIR-V"]
    glslang --> gl["OpenGL/ES/WebGL:<br/>CompilerGLSL -> glCompileShader"]
    glslang --> dx["DX12: CompilerHLSL -> DXC (vs_6_6...)"]
    glslang --> mt["Metal: CompilerMSL -> newLibraryWithSource"]
    inc["#include файлы"] -.->|"mSourceDependencies"| fw["FileWatcher: hot reload"]
```

## 3. Основные типы

| Тип / функция | Файл:строки | Роль |
|---|---|---|
| `readShaderSource` | `src/engine/resourceModule/shaderManager.cpp:L19-L60` | Чтение файла, раскрытие `#include`, обнаружение циклов, сбор зависимостей |
| `ShaderLoader::ResolveSources` | `src/engine/resourceModule/shaderManager.cpp:L99-L125` | Заполняет `ShaderResource::sources`, внедряет `IKIGAI_PBR_LAYER_COUNT` |
| `ShaderLoader::CreateFromResource` | `src/engine/resourceModule/shaderManager.cpp:L246-L266` | Разрешает источники, вызывает `Renderer::createShader`; ошибку компиляции оборачивает в `SpirvError` с путём шейдера (розового шейдера здесь больше нет) |
| `ShaderLoader::LoadProgramResource` | `src/engine/resourceModule/shaderManager.cpp:L176-L191` | Загрузка программ (RT и compute) из `.shader` с `Shaders`/`Groups`, выбор HLSL для DX12 |
| `ShaderResource` | `src/engine/renderModule/backends/interface/resourceStruct.h:L146-L283` | Дескриптор `.shader`: `paths`, `sources`, `spirvSources`, `supportsPbrLayers`, `pbrLayerVariant`... |
| `CompileGlslToSpirv` | `src/engine/renderModule/backends/interface/shaderInterface.cpp:L543-L651` | glslang + кэш
| `TryDecodeSpirv` | `src/engine/renderModule/backends/interface/shaderInterface.cpp:L94-L109` | Распознаёт готовый SPIR-V в «исходнике» по магическому числу | |
| `SHADER_CACHE::*` | `src/engine/renderModule/backends/interface/spirvCache.h:L10-L71` | Формат файла кэша |
| `ShaderInterface::GetReflection` | `src/engine/renderModule/backends/interface/shaderInterface.cpp:L111-L424` | Reflection ресурсов через SPIRV-Reflect |
| `CompileSpirvToGlsl` / `EsCompilerGLSL` | `src/engine/renderModule/backends/interface/shaderInterface.cpp:L667-L754` | SPIR-V -> GLSL/ES с ремапом SSBO |
| `CompileSpirvToHlsl` | `src/engine/renderModule/backends/interface/shaderInterface.cpp:L653-L665` | Простая SPIR-V -> HLSL; вызовов в `src/` и `utils/` не найдено |
| `ShaderVk::create` | `src/engine/renderModule/backends/vk/shaderVk.cpp:L262-L299` | Vulkan: SPIR-V -> `ShaderModule` |
| `ShaderGl::create` | `src/engine/renderModule/backends/gl/shaderGl.cpp:L191-L380` | GL: SPIR-V -> GLSL -> компиляция драйвером |
| `ShaderDx12::create`, `CompileSpirvStageToHlsl` | `src/engine/renderModule/backends/dx12/shaderDx12.cpp:L278-L328`, `:L119-L183` | DX12: SPIR-V -> HLSL -> DXC |
| `d3dUtil::CompileShaderFromHlsl` | `src/engine/renderModule/backends/dx12/d3dUtil.cpp:L330-L378` | Вызов DXC |
| `ShaderMetal::create`, `compileStage` | `src/engine/renderModule/backends/metal/shaderMetal.mm:L131-L233`, `:L235-L391` | Metal: SPIR-V -> MSL -> `MTLLibrary` |
| `ikigai_prepare_spirv_cross` | `cmake/SpirvCross.cmake:L5-L62` | Подготовка патченого SPIRV-Cross (нужен DX12 и CLI-валидации) |
| `spirv-cross-ray-tracing.patch` | `patches/spirv-cross-ray-tracing.patch` | Расширение HLSL-бэкенда SPIRV-Cross для RT |

## 4. Потоки данных и последовательности вызовов

### 4.1 Чтение исходника и `#include`

`readShaderSource(path, stack, dependencies)` (`src/engine/resourceModule/shaderManager.cpp:L19-L60`):

1. Нормализует путь, добавляет в множество зависимостей и в стек раскрытия; повтор пути из стека -> `runtime_error("Shader include cycle: ...")`.
2. Отсутствие файла -> `"Missing shader source"`.
3. Читает файл как строку. Если первые 4 байта равны `0x07230203` (магическое число SPIR-V, little-endian), то это **готовый бинарник**; допустим только как файл верхнего уровня:

`src/engine/resourceModule/shaderManager.cpp:L37-L44`

```cpp
		if (magic == 0x07230203) {
			if (stack.size() != 1) {
				throw std::runtime_error("A shader include must contain source text: " + path);
			}
			stack.erase(path);
			return source;
		}
		static const std::regex include(R"inc(^[ \t]*#[ \t]*include[ \t]+"([^"]+)"[^\n]*)inc");
```

4. Иначе построчно (`std::getline`) ищет директиву `#include "..."` регулярным выражением; путь `include` вычисляется **относительно каталога включающего файла** (`parent_path() / match[1]`), после чего вызывается рекурсия (`:L49-L52`). Включения вида `<...>` не поддерживаются.

Результат - плоский текст без директив `#include`; комментарии и `#line` не вставляются, поэтому строки в сообщениях glslang относятся к склеенному тексту, а не к исходному файлу.

### 4.2 `ResolveSources`: внедрение констант PBR-слоёв

Для каждой стадии из `ShaderResource::getPaths()` (если исходник стадии уже не задан в `sources`) читается текст; при `supportsPbrLayers` сразу после строки `#version` вставляется определение:

`src/engine/resourceModule/shaderManager.cpp:L114-L121`

```cpp
			if (resource.supportsPbrLayers) {
				const auto version = source.find("#version");
				const auto end = source.find('\n', version);
				if (version == std::string::npos || end == std::string::npos) {
					throw std::invalid_argument("Missing GLSL version in " + path);
				}
				source.insert(end + 1, "#define IKIGAI_PBR_LAYER_COUNT " + std::to_string(resource.compiledPbrLayerCount) + "\n");
			}
```

Ограничения: слоёв не более трёх, `useBinary` несовместим со слоями (`:L104-L106`). Функция возвращает множество всех путей (сам `.shader`, пути стадий и все включённые файлы) - это `mSourceDependencies`, используемый hot reload (4.8). Вариант под `N` слоёв загружается через `ShaderLoader::loadMaterialShader(path, N)` с ключом кэша `path@pbr-layers-N` (`:L133-L155`): один `.shader` порождает до четырёх скомпилированных вариантов (0..3).

!!! info "Вывод"
    Подстановка выполняется на уровне **текста исходника**, а не через `defines` в `CompileGlslToSpirv`: все найденные вызовы `CompileGlslToSpirv` передают пустой список `defines` (`src/engine/renderModule/backends/vk/shaderVk.cpp:L274`, `src/engine/renderModule/backends/gl/shaderGl.cpp:L203`, `src/engine/renderModule/backends/dx12/shaderDx12.cpp:L286`; `src/engine/renderModule/backends/metal/shaderMetal.mm:L184` передаёт `{}`), так что параметр preamble по факту не используется. Преимущество: вариант попадает в текст, а значит и в ключ дискового кэша.

### 4.3 glslang: `CompileGlslToSpirv`

`CompileGlslToSpirv(stage, code, defines)` (`src/engine/renderModule/backends/interface/shaderInterface.cpp:L543-L651`):

- Таблица стадий: VERTEX, FRAGMENT, GEOMETRY, TESS_CONTROL, TESS_EVALUATION, COMPUTE, RAYGEN, MISS, CLOSEST_HIT, ANY_HIT, INTERSECTION, CALLABLE (`:L545-L551`).
- Целевой SPIR-V: **1.5 для OpenGL, 1.6 для остальных** (`:L582`). Комментарий объясняет: SPIRV-Cross из поставки выдаёт демот SPIR-V 1.6 только для Vulkan GLSL, а `discard` в 1.5 превращается в `OpKill`, переносимый на desktop GL/GLES (`:L623-L625`).
- Сообщения компилятора: `EShMsgSpvRules | EShMsgVulkanRules | EShMsgEnhanced` (`:L627`); таблица лимитов `DefaultTBuiltInResource` (`:L426-L541`), версия по умолчанию 100 (`:L629`).
- Процесс glslang инициализируется один раз как статический объект и не финализируется после каждой стадии (комментарий `:L606-L607`: иначе таблицы встроенных символов перестраивались бы при каждом запуске).
- macOS: перед компиляцией в тексте `Light lights[]` и `LightOGL lights[]` заменяются на `[64]`, а `engine_Lights.lights.length()` на `64` (`:L555-L575`) - обход требования MoltenVK `spvBufferSizeConstants`.

### 4.4 Дисковый кэш SPIR-V

`src/engine/renderModule/backends/interface/shaderInterface.cpp:L582-L595`

```cpp
	const auto target = DriverInterface::settings.backend == RenderSettings::Backend::OPENGL ? glslang::EShTargetSpv_1_5 : glslang::EShTargetSpv_1_6;
	std::filesystem::path cachePath;
#if defined(__ANDROID__) || defined(__EMSCRIPTEN__)
	if (!IKIGAI::Config::STORAGE_ROOT.empty())
#endif
	{
		const auto root = IKIGAI::Config::STORAGE_ROOT.empty()
			? IKIGAI::RESOURCES::STORAGE::AppDataPath(IKIGAI::Config::ORGANIZATION, IKIGAI::Config::APPLICATION)
			: std::filesystem::u8path(IKIGAI::Config::STORAGE_ROOT);
		const auto version = glslang::GetVersion();
		const auto compiler = std::to_string(version.major) + "." + std::to_string(version.minor) + "." + std::to_string(version.patch);
		const auto key = IKIGAI::RENDER::SHADER_CACHE::Key(compiler, static_cast<uint32_t>(stage), static_cast<uint32_t>(target), *source, preamble);
		cachePath = root / "cache" / "spirv" / (key + ".bin");
		auto cached = IKIGAI::RENDER::SHADER_CACHE::Read(cachePath);
```

Формат (`src/engine/renderModule/backends/interface/spirvCache.h:L10-L71`):

| Элемент | Значение | Строки |
|---|---|---|
| Ключ | SHA-256 от строки `ikigai-spirv-v1:<stage>:<target>` + для `compiler`, `source`, `preamble`: `:<длина>:<текст>` | `:L14-L21` |
| Имя файла | `<storageRoot>/cache/spirv/<ключ>.bin` | `src/engine/renderModule/backends/interface/shaderInterface.cpp:L594` |
| Заголовок | `Magic = "IKSPV01"` (8 байт с NUL) + 64 hex-символа SHA-256 полезной нагрузки; `HeaderSize = 72` | `:L25-L26` |
| Тело | слова SPIR-V (`uint32_t`), первое слово обязано быть `0x07230203` | `:L26-L45` |
| Лимит | 16 MiB | `:L27` |

`Read` отвергает (и **удаляет**) файл, если он короче минимума, длиннее лимита, не кратен 4, с неверной магией, неверным первым словом или несовпадающим хэшем тела (`:L26-L45`). `Write` создаёт каталог, пишет в `<файл>.tmp-<время>-<счётчик>`, переименовывает в итоговый и в любом случае удаляет временный; ошибка записи кэша никогда не мешает компиляции (комментарий `:L51-L53`, код `:L54-L64`).

Следствия:

- Ключ содержит **уже раскрытый** исходник, поэтому изменение в любом `#include` или в `compiledPbrLayerCount` автоматически даёт новый ключ - явной инвалидации не нужно. Устаревшие `.bin` не удаляются (сборки мусора нет).
- На Android и Emscripten кэш включается только при заданном `STORAGE_ROOT` (`:L584-L586`); на остальных платформах корень по умолчанию - каталог данных приложения. Он совпадает с каталогом, монтируемым как `/cache` ([E4.1](vfs.md)).
- При `--profile-loading` печатаются строки `LOAD_SHADER_CACHE hit=0|1 key=...` (`:L597-L604`).

Есть и **второй, устаревший механизм**: при `UseBinary=true` OpenGL- и Vulkan-бэкенды читают `<путь шейдера>.spirv.json` - JSON со словарём `стадия -> hex-строка SPIR-V` (`src/engine/renderModule/backends/gl/shaderGl.cpp:L91-L136`, `src/engine/renderModule/backends/vk/shaderVk.cpp:L187-L221`). OpenGL при отсутствии файла **сам создаёт** его через VFS (`getFile(..., WRITE)`). В репозитории ни один `.shader` в `assets/` и `assets_packs/` не включает `UseBinary`.

### 4.5 Reflection (SPIRV-Reflect)

`ShaderInterface::GetReflection` (`src/engine/renderModule/backends/interface/shaderInterface.cpp:L111-L424`) создаёт `SpvReflectShaderModule` из слов SPIR-V и переносит в `ShaderReflection`: для compute - `local_size` (`:L132`), для каждого дескриптора - set, binding, имя, число элементов (`count == 0` -> runtime array), тип (UBO, SSBO, combined image sampler 2D/Cube/3D/2D-array, storage image) и маску стадий. Для блоков перечисляются поля с `offset/size/array` и типом. Один и тот же ресурс из разных стадий склеивается по имени (`mShaderMask |= type`, `:L143`, `:L151`). Неподдерживаемый тип дескриптора -> исключение. Хак по имени: поле `int` с суффиксом `Bool` трактуется как `bool` (SPIR-V хранит bool в UBO как int; `:L204-L206`).

Вывод reflection - основа автоматической раскладки uniform-ов материала: движок не требует C++-структур, совпадающих со структурами GLSL; материал заполняет блок по именам (`data_UBOu_Diffuse` и подобным) ([E5.6](../rendering/materials.md)).

### 4.6 Бэкенды

```mermaid
sequenceDiagram
    participant L as ShaderLoader
    participant B as ShaderXxx::create
    participant G as glslang (+кэш)
    participant R as SPIRV-Reflect
    participant X as SPIRV-Cross
    participant D as Драйвер/DXC/Metal
    L->>L: ResolveSources (источники + зависимости)
    L->>B: Renderer::createShader(resource)
    B->>G: CompileGlslToSpirv(stage, source)
    G-->>B: vector&lt;uint32_t&gt;
    B->>R: GetReflection
    alt Vulkan
        B->>D: createShaderModule(SPIR-V)
    else OpenGL
        B->>X: CompilerGLSL (es, version, flatten IO)
        X-->>B: GLSL
        B->>D: glCompileShader
    else DX12
        B->>X: CompilerHLSL (sm 60 или 66)
        X-->>B: HLSL
        B->>D: DXC (vs_6_6 / ps_6_6 ...)
    else Metal
        B->>X: CompilerMSL (2.4)
        X-->>B: MSL
        B->>D: newLibraryWithSource
    end
```

**Vulkan** (`src/engine/renderModule/backends/vk/shaderVk.cpp:L262-L299`): если уже есть `spirvSources` - использует их; иначе для каждого `sources[stage]` пробует `TryDecodeSpirv` (готовый бинарник; байты не кратные четырём - `SpirvError`) либо вызывает `CompileGlslToSpirv`. Затем reflection, `createPipelineLayout()` по reflection и `vk::ShaderModule` на каждую стадию. SPIRV-Cross не участвует.

**OpenGL / ES / WebGL** (`src/engine/renderModule/backends/gl/shaderGl.cpp:L191-L380`): после SPIR-V вызывается `CompileSpirvToGlsl(source, es, version, enable_420pack, flatten_io)` (`:L299-L302`) с набором параметров по платформе (`:L249-L295`):

| Платформа | `es` | `version` | `420pack` | flatten IO blocks |
|---|---|---|---|---|
| iOS | да | 300 | нет | нет |
| Windows | нет | 450 | да | да |
| macOS | нет | 410 | нет | да |
| Emscripten | да | 300 | нет | нет |
| Android | да | 320/310/300 (по `IKIGAI_GLES_VERSION`) | нет | да |
| прочие (Linux) | нет | 450 | да | да |

`CompileSpirvToGlsl` (`src/engine/renderModule/backends/interface/shaderInterface.cpp:L716-L754`) при `ES<=300` или `flatten` переименовывает интерфейсные переменные в `varying_<location>` (обход проблемы SPIRV-Cross #1104, комментарий в коде `:L731`), а при версии ниже 4.30 (desktop) или ниже 3.10 (ES) вызывает `RemapStorageBuffersForEs300`: SSBO превращаются в UBO std140, а безразмерные массивы получают размер 64 (`kEsSsboRuntimeArraySize`, `:L664-L714`). Для режима bindless на GLES/WebGL/macOS бросается исключение (`src/engine/renderModule/backends/gl/shaderGl.cpp:L318-L320`); на desktop OpenGL bindless реализован через расширения `GL_ARB_bindless_texture`/`GL_NV_gpu_shader5` и только для ограниченных массивов сэмплеров (`:L321-L330`).

**DirectX 12** (`src/engine/renderModule/backends/dx12/shaderDx12.cpp:L278-L328`): для каждой стадии `CompileSpirvStageToHlsl` строит `spirv_cross::CompilerHLSL` с `shader_model = bindless ? 66 : kHlslShaderModel (60)`, `flatten_matrix_vertex_input_semantics`, `force_storage_buffer_as_uav = !bindless` (`:L35`, `:L119-L125`); в bindless-режиме каждой глобальной таблице дескрипторов назначается своё `register_space = 100 + binding` (`:L130-L134`); push-константы получают CBV-регистры, подобранные так, чтобы не пересекаться с UBO (`AssignPushConstantRegisters`, `:L97-L117`). Дальше выполняется перестановка `SV_Position` в начало входных/выходных структур, потому что DXC упаковывает сигнатуры в порядке объявления (`:L165-L183`).

`src/engine/renderModule/backends/dx12/shaderDx12.cpp:L318-L325`

```cpp
	for (const auto& stage : kStages) {
		const auto spirv = local.spirvSources.find(stage.type);
		if (spirv == local.spirvSources.end() || spirv->second.empty()) {
			continue;
		}
		const auto hlsl = CompileSpirvStageToHlsl(stage.type, stage.model, spirv->second, mReflection, bindingMode()==ShaderBindingMode::Bindless);
		mBlobs[stage.type] = d3dUtil::CompileShaderFromHlsl(hlsl, L"main", stage.profile);
	}
```

DXC вызывается из `d3dUtil::CompileShaderFromHlsl` (`src/engine/renderModule/backends/dx12/d3dUtil.cpp:L330-L378`) с аргументами `-HV 2021`, `-E main`, `-T <профиль>`, `PACK_MATRIX_ROW_MAJOR`, `WARNINGS_ARE_ERRORS`, `ALL_RESOURCES_BOUND`; в Debug добавляются `DEBUG` и `SKIP_OPTIMIZATIONS`. Профили - `vs_6_6`, `ps_6_6`, `gs_6_6`, `hs_6_6`, `ds_6_6`, `cs_6_6` (`src/engine/renderModule/backends/dx12/shaderDx12.cpp:L26-L33`). Обратите внимание: модель, которую знает **SPIRV-Cross** (60), и профиль, который просит **DXC** (6_6), - разные числа.

**Metal** (`src/engine/renderModule/backends/metal/shaderMetal.mm:L131-L391`): `CompilerMSL`, `set_msl_version(2, 4)` (`:L249`), для bindless включены argument buffers (`:L250-L260`), платформа iOS/macOS по `TARGET_OS_IPHONE`, индексы служебных буферов (swizzle, buffer size, tessellation) заданы константами; ресурсы привязываются через `add_msl_resource_binding`. Для тесселяции вершинная стадия компилируется дважды (линейный и индексированный варианты, `:L200-L201`). Сформированный MSL собирается `[device newLibraryWithSource:options:error:]` (`:L365`).

### 4.7 Патченый SPIRV-Cross для DX12 ray tracing

Базовый SPIRV-Cross не умеет эмитировать HLSL для стадий `SPV_KHR_ray_tracing`. Движок хранит патч `patches/spirv-cross-ray-tracing.patch` (458 строк), который:

- добавляет новый файл `spirv_hlsl_raytracing.cpp` (`is_ray_tracing_shader`, ресурсы, атрибуты точек входа `[shader("raygeneration")]` и т.п.) и подключает его в `CMakeLists.txt` SPIRV-Cross;
- переписывает `builtin_to_glsl` HLSL-бэкенда для RT-встроенных переменных (`DispatchRaysIndex()`, `WorldRayOrigin()`, `RayTCurrent()` ...);
- вводит `shader_record_register/space` (по умолчанию 0/31) для shader records и виртуальный `emit_ray_tracing_terminator` в GLSL-бэкенде (для `ignoreIntersectionEXT`/`terminateRayEXT`);
- добавляет в CLI `main.cpp` опцию `--hlsl-push-constant-binding`.

Подключение: в `cmake/windows/CMakeLists.txt:L43-L48` при `USE_DX12` вызывается `ikigai_prepare_spirv_cross(...)`, которая берёт ревизию подмодуля `3rd/SPIRV-Cross`, **выгружает её через `git archive`** в `build/_deps/ikigai-spirv-cross-<sha256(ревизия:хэш патча)>`, проверяет `git apply --check` и применяет патч (`cmake/SpirvCross.cmake:L5-L62`). Подмодуль остаётся нетронутым; пересборка происходит при смене ревизии или патча. Без `USE_DX12` используется чистый SPIRV-Cross.

В рантайме RT-шейдер DX12 может идти двумя путями (`src/engine/renderModule/backends/dx12/rayTracingDx12.cpp:L150-L177`): если язык `GLSL` - `CompileGlslToSpirv` -> `CompilerHLSL` (SM 66, push-константы в CBV `space30`, `register 0`); иначе исходник уже HLSL. Для второго пути `ShaderLoader::LoadProgramResource` подменяет путь на `BackendPaths["DIRECTX12"]` и ставит `Language = "HLSL"` (`src/engine/resourceModule/shaderManager.cpp:L176-L191`), то есть для DX12 можно держать вручную написанный HLSL рядом с GLSL-версией.

### 4.8 Hot reload и `#include`

```mermaid
sequenceDiagram
    participant E as Редактор файла (.glsl)
    participant W as FileWatcher (worker)
    participant A as App::update (main)
    participant S as ShaderLoader
    participant B as ShaderXxx::recompile
    E->>W: изменён include-файл (mtime/size)
    W->>A: событие MODIFIED (applyUpdate)
    A->>S: reloadResource(weak, path)
    S->>S: ReadConfigCandidate(sourcePath, reload), сохранить compiledPbrLayerCount
    S->>S: CreateFromResource(config): ResolveSources + шейдер-замена
    S->>B: prepareReloadedShader / adoptReloadedShader (в commitResourceReload)
    alt успех
        S->>S: swap mSourceDependencies, вернуть true -> переподписка на новый набор зависимостей
    else исключение / устарел кандидат
        S->>S: false или исключение -> старый шейдер остаётся, наблюдение сохраняется
    end
```

`ShaderLoader::addFileWatchSubscribe` переопределён: он берёт набор путей из `current->mSourceDependencies` актуального шейдера (`src/engine/resourceModule/shaderManager.cpp:L127-L131`), то есть подписывается на `.shader`, все исходники стадий и все `#include`, причём после каждой успешной перезагрузки набор пересчитывается (в зависимости может появиться новый include). `reloadResource` (`:L215-L239`) готовит замену вне блокировок (`CreateFromResource`), запрещает «снять» контракт слоёв (`supportsPbrLayers` true -> false, `:L221-L223`) и подменяет состояние шейдера атомарно под `commitResourceReload` (`:L226-L234`); ошибка компиляции оставляет старый шейдер в работе, а набор наблюдения обновляется с учётом неудачной попытки. Условия работы - как у любого hot reload ([E4.2](resource-managers.md)): `USE_FILE_WATCHER`, опрос раз в 5 с, только native-файлы.

## 5. Жизненный цикл ключевых объектов

- **Исходник стадии**: файл -> `sources[stage]` (`mutable`, внутри `ShaderResource`) -> SPIR-V в `spirvSources[stage]` -> объект бэкенда; тексты и SPIR-V хранятся в дескрипторе на время создания.
- **Запись кэша**: создаётся при первой компиляции комбинации `(glslang, стадия, цель, исходник, preamble)`; читается при каждом следующем запуске; не очищается.
- **Шейдер**: создаётся `createShader`, кэшируется в `ShaderLoader` под путём (или `path@pbr-layers-N`), держит `mSourceDependencies` для hot reload.
- **Розовый шейдер**: `GetDefaultPinkShader()` (статический шейдер с пурпурным выводом `vec4(1,0,1,1)`; `src/engine/resourceModule/shaderManager.cpp:L62-L95`) теперь используется только в `CreateFromSource` при провале компиляции из памяти (`:L295-L298`). `CreateFromResource` при ошибке бросает исключение с путём шейдера (`:L246-L266`): асинхронная загрузка получает статус `Failed`, а не «розовый» объект.

## 6. Практические примеры

### Слоистый PBR: include и константа

`assets/engine/shaders/render/portable/gbufferLayeredBody.glsl:L31` подключает `#include "../lib/pbrLayers.glsl"`, а тот - `pbrLayerBindings.glsl` (`assets/engine/shaders/render/lib/pbrLayers.glsl:L18`); последний использует `#if IKIGAI_PBR_LAYER_COUNT > 0 / > 1 / > 2` (`assets/engine/shaders/render/lib/pbrLayerBindings.glsl:L4`, `:L12`, `:L20`) для объявления текстурных слотов слоёв. Путь в `#include` разрешается от каталога **включающего файла**: `shaders/render/portable/` + `../lib/pbrLayers.glsl`. Определение `IKIGAI_PBR_LAYER_COUNT` вставляется после `#version` в `ResolveSources` - после того как `readShaderSource` склеил тексты (шаг 4.2 выполняется на всём склеенном тексте); `pbrLayers.glsl` добавляет запасное `#define ... 0` под `#ifndef` (`:L3-L4`).

Базовый `.shader` ссылается на слоистый вариант через `PbrLayerVariant`; выбор варианта для материала с `PbrLayers` делает рендерер (`src/engine/renderModule/gameRenderer.cpp:L389-L396`), а слоистый `.shader` помечен `SupportsPbrLayers`:

`assets/engine/shaders/render/portable/gbufferLayered.shader`

```json
{
  "Paths": {
    "VERTEX": "/shaders/render/portable/gbuffer.vert.glsl",
    "FRAGMENT": "/shaders/render/portable/gbufferLayered.frag.glsl"
  },
  "SupportsPbrLayers": true
}
```

### Как узнать, попал ли шейдер в кэш

Запустить с `--profile-loading`: в консоли появятся `LOAD_SHADER_CACHE hit=1 key=<sha256>`; файл с таким именем лежит в `<storageRoot>/cache/spirv/`. Удаление каталога безопасно (кэш пересоздастся).

## 7. Конфигурация

| Параметр | Где | Эффект |
|---|---|---|
| `Paths`, `SupportsPbrLayers`, `BindingMode`, `VertexFetchMode`, `BindlessCapacity`, `UseBinary`, `Shaders`, `Groups` | `src/engine/renderModule/backends/interface/resourceStruct.h:L250-L264` | Ключи `.shader` |
| `--render-backend opengl/vulkan/directx12/metal` | `src/engine/coreModule/core/application.cpp:L29` | Выбирает бэкенд и цель SPIR-V (1.5 для OpenGL) |
| `--storage-root`, `--profile-loading` | `src/engine/coreModule/core/application.cpp:L34`, `:L51` | Расположение кэша, диагностика попаданий |
| `USE_DX12` | `cmake/windows/CMakeLists.txt:L45-L48` | Патченый SPIRV-Cross, DXC |
| `IKIGAI_GLES_VERSION` | `src/engine/renderModule/backends/gl/shaderGl.cpp:L284-L290` | Версия GLSL ES на Android |

## 8. Ограничения и типичные ошибки

- **`#include` - только `"..."`, только в начале строки**, без `#pragma once`; повторное включение одного файла в *другой ветви* допустимо (стек очищается при выходе, `:L58`), но дважды в одном дереве вложений - дубли определений.
- Ошибки glslang указывают на строки **склеенного** текста.
- Для OpenGL ошибка компиляции одной стадии логируется и стадия **пропускается** (`catch ... continue`, `src/engine/renderModule/backends/gl/shaderGl.cpp:L226-L231`), а Vulkan/DX12 пробрасывают исключение. Итоговый программный объект OpenGL может оказаться без стадии.
- Разные цели SPIR-V (1.5 vs 1.6) делают кэш несовместимым между бэкендами - ключ это учитывает.
- Слоистый PBR: максимум три дополнительных слоя; больше - исключение.
- Для DX12 `WARNINGS_ARE_ERRORS`: предупреждения DXC по HLSL от SPIRV-Cross (сгенерированного) прерывают создание шейдера.

!!! bug "Подозрение"
    `d3dUtil::CompileShaderFromHlsl` печатает сообщения DXC в `std::wcout` через `LPCSTR` (`src/engine/renderModule/backends/dx12/d3dUtil.cpp:L369-L373`): узкая строка передаётся в широкий поток. Для не-ASCII текста вывод может быть некорректным. Не воспроизводилось.

!!! bug "Подозрение"
    `readShaderSource` применяет `std::regex_match` к **каждой** строке каждого файла (`src/engine/resourceModule/shaderManager.cpp:L44-L52`). Для набора из ~236 `.glsl` в `assets/` и `assets_packs/` (`git ls-files`) это заметная доля старта до попадания в кэш SPIR-V (кэш хранится после раскрытия, т.е. раскрытие выполняется при каждом запуске). Не замерялось.

## 9. Связанные уроки курса

- [Кросс-компиляция SPIR-V](../../course/c2-gpu/spirv-cross-compilation.md) - SPIR-V как IR, роль SPIRV-Cross, различия HLSL/MSL/GLSL.
- [Управление ресурсами](../../course/c1-architecture/resource-management.md) - кэши, зависимости, hot reload.

Литература: Khronos, «SPIR-V Specification» и репозиторий SPIRV-Cross (документация по бэкендам GLSL/HLSL/MSL).

Wiki: `wiki/entities/shader-pipeline.md`.
