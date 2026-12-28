---
title: "C2.5 Один шейдер — четыре API"
description: "Как один исходник GLSL проходит glslang, SPIR-V, SPIRV-Reflect и SPIRV-Cross и превращается в SPIR-V, GLSL ES, HLSL (DXC) и MSL; кэш SPIR-V по хешу содержимого, привязки и подводные камни"
verified_at: 1ec2e166
---

# C2.5 Один шейдер — четыре API

Предыдущий урок (C2.4) показал, как ресурсы попадают в шейдер. Здесь разбирается сам шейдер: как один текст на GLSL становится байткодом или исходником для четырёх API. Справочная страница: [Конвейер шейдеров](../../engine/resources/shader-pipeline.md). Пересекается с [бэкендами](../../engine/rendering/rhi.md) и [pipeline JSON](../../engine/rendering/pipeline-json.md).

Предпосылки: C2.1 (стадии конвейера), C2.4 (binding, set, register space).

## 1. Задача

Четыре бэкенда потребляют четыре формата.

| Бэкенд | Что принимает драйвер | Кто компилирует в ISA |
|---|---|---|
| Vulkan | SPIR-V (бинарный IR) | драйвер при создании pipeline |
| OpenGL / ES / WebGL | текст GLSL (версия зависит от платформы) | драйвер при `glCompileShader` |
| DirectX 12 | DXIL (бинарный IR на базе LLVM) | драйвер при создании PSO; DXIL создаёт DXC из HLSL |
| Metal | текст MSL или `.metallib` | компилятор Apple при `newLibraryWithSource` |

Если писать шейдеры вручную на каждом языке, получится \(S \times B\) файлов, где \(S\) — число шейдеров, \(B\) — число бэкендов, и все копии нужно держать согласованными. В репозитории `git ls-files` находит 236 исходников `.glsl` в `assets/` и `assets_packs/` и 179 манифестов `.shader`; четыре копии дали бы около тысячи файлов. Это и есть **задача N × M**: \(N\) исходных языков и \(M\) целей без промежуточного представления требуют \(N \cdot M\) переводчиков. С общим IR достаточно \(N + M\), как в LLVM.

Движок выбрал такой путь: единственный язык исходников — GLSL с диалектом Vulkan (`#version 450`), единственный IR — SPIR-V, а в каждый бэкенд идёт только тот перевод, который ему нужен. Цена платится во время выполнения (компиляция при старте), поэтому появился кэш SPIR-V на диске.

## 2. Базовые понятия

- **GLSL, диалект Vulkan.** `layout(set=0, binding=3)`, `layout(push_constant)`, `gl_InstanceIndex`, расширение `GL_EXT_nonuniform_qualifier`. Этот диалект не компилируется напрямую ни на desktop GL, ни на ES: он существует только как вход для glslang.
- **glslang** — эталонный фронтенд Khronos: разбирает GLSL и порождает SPIR-V.
- **SPIR-V** — бинарный SSA-IR: поток 32-битных слов, пятисловный заголовок (magic `0x07230203`, версия, генератор, bound, схема) и инструкции, у которых первое слово несёт число слов и опкод. Информация о привязках хранится **декорациями** (`DescriptorSet`, `Binding`, `Location`), а не именами.
- **SPIRV-Reflect** — небольшая библиотека, которая читает декорации и типы и отдаёт список дескрипторов, блоков и полей. На ней строятся layout (VK), root signature (DX12), привязки (Metal).
- **SPIRV-Cross** — «декомпилятор» SPIR-V в высокоуровневый текст (GLSL, ESSL, HLSL, MSL). Он не оптимизирует, а сохраняет структуру, поэтому результат читаем и отлаживаем.
- **DXC** (DirectX Shader Compiler) — компилятор HLSL в DXIL на базе LLVM. DX12 потребляет только DXIL, поэтому цепочка для него длиннее: SPIR-V → HLSL → DXIL.
- **Пространства привязок** различаются у всех API. Vulkan: `(set, binding)`. DX12: регистры по классам `b`/`t`/`u`/`s` плюс `register space`. Metal: отдельные индексы буферов, текстур и сэмплеров на стадию. GL: binding points и texture units. Переводчик обязан переставить числа, иначе C++-код, привязывающий «binding 3», попадёт не туда.
- **Combined image sampler.** В GLSL `sampler2D` — один объект. В HLSL и MSL текстура и сэмплер — два объекта; SPIRV-Cross их расщепляет.

```mermaid
flowchart TD
    src[".glsl + #include"] --> exp["readShaderSource: раскрытие include"]
    exp --> key["ключ кэша: SHA-256 содержимого"]
    key -->|hit| spv["SPIR-V (слова)"]
    key -->|miss| gl["glslang: parse, link, GlslangToSpv"]
    gl --> spv
    gl -.->|запись| cache[("cache/spirv/*.bin")]
    spv --> refl["SPIRV-Reflect: uniforms, bindings"]
    spv --> vk["Vulkan: vk::ShaderModule"]
    spv --> cg["CompilerGLSL: GLSL 450 / 410 / ES 300-320"]
    spv --> ch["CompilerHLSL (SM 60 / 66) -> DXC -> DXIL"]
    spv --> cm["CompilerMSL 2.4 -> newLibraryWithSource"]
    refl --> vk
    refl --> ch
    refl --> cm
```

## 3. Математика

### 3.1 Ключ кэша как инъективное кодирование

Кэш хранит SPIR-V по ключу \(k = H(\text{tag} \,\Vert\, \text{stage} \,\Vert\, \text{target} \,\Vert\, \ell_c \,\Vert\, c \,\Vert\, \ell_s \,\Vert\, s \,\Vert\, \ell_p \,\Vert\, p)\), где \(H\) — SHA-256, \(c\) — версия glslang, \(s\) — раскрытый исходник, \(p\) — preamble, а \(\ell_x\) — длина соответствующей строки. Префиксы длины нужны, чтобы кодирование было **инъективным**: без них пара \(("ab", "c")\) и пара \(("a", "bc")\) давали бы одну строку и одинаковый ключ. С префиксом разбор однозначен: читаем число до двоеточия, затем ровно столько символов. Значит, разным кортежам соответствуют разные входы хеша, и коллизии возможны только внутри самого \(H\).

Вероятность коллизии для \(n\) записей оценивается по парадоксу дней рождения:

\[
p \approx \frac{n^2}{2^{257}}.
\]

Для \(n = 10^4\) получаем \(p \approx 10^8 / 2^{257} \approx 4\cdot 10^{-70}\): практически нуль. На практике важнее другое: ключ зависит от **содержимого**, а не от пути и mtime, поэтому ни время файла, ни порядок сборки не ломают кэш.

### 3.2 Что именно ускоряет кэш

Пусть для одного шейдера \(t_{inc}\) — раскрытие include, \(t_g\) — glslang, \(t_r\) — чтение и проверка кэша, \(t_x\) — всё остальное: reflection, SPIRV-Cross, DXC или драйвер. Тогда

\[
T_{cold} = t_{inc} + t_g + t_x,\qquad T_{warm} = t_{inc} + t_r + t_x.
\]

Доля, которую занимает glslang, \(f = t_g / T_{cold}\), а \(\rho = t_r / t_g\). Тогда

\[
\frac{T_{warm}}{T_{cold}} = 1 - f\,(1-\rho).
\]

При \(\rho \to 0\) выигрыш ограничен величиной \(1 - f\): закон Амдала. Кэш движка **не** хранит HLSL, DXIL или MSL, а только SPIR-V, поэтому \(t_{inc}\) и \(t_x\) платятся при каждом запуске. Какова доля \(f\) на реальной нагрузке, в репозитории не измерено.

!!! warning "Не подтверждено"
    Доли \(t_g\), \(t_x\) для DX12 (SPIRV-Cross плюс DXC плюс создание PSO) не измерялись. Для DX12 разумно ожидать, что \(t_x\) велик: DXC — это полноценный LLVM-компилятор, а кэш SPIR-V его не обходит. Это гипотеза, подтверждения нет.

### 3.3 Структура SPIR-V и валидация длины

Каждая инструкция начинается со слова \(w = (n \ll 16) \,|\, \text{opcode}\), где \(n\) — число слов инструкции вместе с этим. Поэтому одна инструкция не длиннее \(2^{16}-1 = 65535\) слов, а обход потока — линейный проход: \(\text{offset} \mathrel{+}= n\), пока \(n > 0\) и \(n \le \text{остаток}\). Именно такой обход делает `GetReflection` до передачи данных в SPIRV-Reflect (§5.4). Файл кэша: заголовок 72 байта (8 байт магии с нулём и 64 hex-символа SHA-256 тела) и \(4N\) байт слов, поэтому условие целостности \((\text{size} - 72) \bmod 4 = 0\), а лимит 16 MiB даёт не более \((16\cdot 2^{20} - 72)/4 \approx 4.2\cdot 10^6\) слов.

### 3.4 Когда SSBO можно превратить в UBO

На macOS через OpenGL (версия 4.1) и в WebGL2 (ES 3.00) нет SSBO. Движок превращает SSBO в UBO std140 и подменяет неограниченный массив массивом из \(L = 64\) элементов. Условие применимости: размер блока не больше минимально гарантированного `MAX_UNIFORM_BLOCK_SIZE`, то есть 16384 байта в GL 3.1 и ES 3.0. В std140 шаг массива структур равен размеру структуры, округлённому вверх до 16 байт:

\[
64 \cdot 16\left\lceil \frac{S}{16}\right\rceil \le 16384 \;\Longleftrightarrow\; S \le 256\ \text{байт}.
\]

Структура `Light` в `lighting.frag.glsl` содержит 20 четырёхбайтных полей, то есть 80 байт (`assets/engine/shaders/render/lib/rasterLights.glsl:L5-L8`), и \(64 \cdot 80 = 5120 \le 16384\): запас больше трёх раз. Для структуры в 300 байт перенос на ES 3.00 был бы невозможен.

## 4. Алгоритм по шагам

```text
createShader(resource):                       // ShaderLoader::CreateFromResource
  sources[stage] = expandIncludes(path)        // стек путей, цикл -> исключение
  if resource.supportsPbrLayers:
      insert "#define IKIGAI_PBR_LAYER_COUNT N" after "#version"
  for stage in sources:
      words = cacheLookup(H(tag, stage, target, compilerVersion, text, preamble))
      if miss:
          words = glslang(text, stage, target = GL ? SPIR-V 1.5 : 1.6)
          cacheWrite(words)                     // tmp-файл, rename, ошибка записи игнорируется
      reflect(words)                            // uniforms, bindings, local_size
  backend-specific:
    VK  : vk::ShaderModule(words); layouts from reflection
    GL  : CompilerGLSL(words, es, version, flatten); glCompileShader; fix UBO bindings
    DX12: CompilerHLSL(words, SM, bindings, spaces); fix SV_Position; DXC -> DXIL;
          rootSignature(reflection)
    MTL : CompilerMSL(words, 2.4, bindings, argument buffers); newLibraryWithSource
```

Ключевое: **reflection всегда берётся из SPIR-V, общего для всех бэкендов**, а не из результата SPIRV-Cross. Так C++-код видит один набор uniform-ов независимо от платформы.

## 5. Как это сделано в IkigaiEngine

### 5.1 Исходник и include

Цепочка начинается в `ShaderLoader::CreateFromResource` (`src/engine/resourceModule/shaderManager.cpp:L246-L266`). Директива `#include "..."` раскрывается самим движком, а не glslang. Хвост рекурсии (`src/engine/resourceModule/shaderManager.cpp:L44-L57`):

```cpp
	static const std::regex include(R"inc(^[ \t]*#[ \t]*include[ \t]+"([^"]+)"[^\n]*)inc");
	std::string result, line;
	std::istringstream stream(source);
	while (std::getline(stream, line)) {
		std::smatch match;
		if (std::regex_match(line, match, include)) {
			const auto child = (std::filesystem::path(path).parent_path() / match[1].str()).lexically_normal().generic_string();
			result += readShaderSource(child, stack, dependencies);
		}
```

Зачем так, а не через `glslang::TShader::Includer`: ключ кэша должен зависеть от **итогового** текста, а набор путей нужен hot reload как список файлов-зависимостей (`mSourceDependencies`, `src/engine/resourceModule/shaderManager.cpp:L127-L131`). Раскрыв include до компиляции, движок получает оба результата бесплатно. Платой становятся строки ошибок glslang: они относятся к склеенному тексту, потому что директивы `#line` не вставляются (`src/engine/resourceModule/shaderManager.cpp:L47-L57`). Попутно текст может быть готовым SPIR-V: магическое число `0x07230203` распознаётся и такой файл допустим только на верхнем уровне (`:L37-L43`).

Варианты шейдера делаются **текстовой подстановкой**: для слоёв PBR сразу после строки `#version` вставляется `#define IKIGAI_PBR_LAYER_COUNT N` (`src/engine/resourceModule/shaderManager.cpp:L114-L121`), а параметр `defines` в `CompileGlslToSpirv` в Vulkan-бэкенде пуст (`src/engine/renderModule/backends/vk/shaderVk.cpp:L276`). Следствие: вариант автоматически попадает в хеш.

### 5.2 glslang и целевая версия SPIR-V

`CompileGlslToSpirv` (`src/engine/renderModule/backends/interface/shaderInterface.cpp:L548-L658`) выбирает целевую версию по бэкенду:

`src/engine/renderModule/backends/interface/shaderInterface.cpp:L589`
```cpp
	const auto target = DriverInterface::settings.backend == RenderSettings::Backend::OPENGL ? glslang::EShTargetSpv_1_5 : glslang::EShTargetSpv_1_6;
```

Комментарий объясняет причину (`:L630-L631`): SPIRV-Cross из поставки выдаёт `OpDemoteToHelperInvocation` только для Vulkan GLSL, а `discard` в SPIR-V 1.5 превращается в `OpKill`, который переносится на desktop GL и GLES. То есть **цель SPIR-V зависит от того, что умеет последующий кросс-компилятор**, а не только от возможностей GPU. Процесс glslang инициализируется один раз (`:L613-L624`), иначе таблицы встроенных символов пересоздавались бы на каждую стадию; сообщения компилятора включают `EShMsgVulkanRules` (`:L634`).

На macOS перед компиляцией выполняется текстовая замена `Light lights[]` на `Light lights[64]` и `engine_Lights.lights.length()` на `64` (`:L560-L582`): иначе MoltenVK (Vulkan поверх Metal) требует служебный буфер `spvBufferSizeConstants`, который не записывается при push-дескрипторах (комментарий `src/engine/renderModule/backends/vk/shaderVk.cpp:L127-L129`). Это пример «утечки» платформы в общий текст шейдера.

### 5.3 Кэш SPIR-V

Ключ строится так (`src/engine/renderModule/backends/interface/spirvCache.h:L14-L21`):

```cpp
inline std::string Key(std::string_view compiler, uint32_t stage, uint32_t target, std::string_view source, std::string_view preamble) {
	std::string input = "ikigai-spirv-v1:" + std::to_string(stage) + ":" + std::to_string(target);
	for (const auto part : {compiler, source, preamble}) {
		input += ':' + std::to_string(part.size()) + ':';
		input.append(part);
	}
	return Hash(input);
}
```

Это ровно кодирование из §3.1: тег версии формата `ikigai-spirv-v1`, стадия и цель как числа (стадии — битовые флаги: `VERTEX = 1`, `FRAGMENT = 2`, `COMPUTE = 32`, `src/engine/renderModule/backends/interface/reflectionStructs.h:L11-L21`; цель `EShTargetSpv_1_6` равна `(1<<16)|(6<<8) = 67072`), затем три поля с префиксом длины. Файл лежит в `<корень хранилища>/cache/spirv/<ключ>.bin` (`src/engine/renderModule/backends/interface/shaderInterface.cpp:L590-L612`). `Read` проверяет размер, магию `IKSPV01`, первое слово и SHA-256 тела и **удаляет** повреждённый файл, а `Write` пишет во временный файл и делает `rename`, так что читатели видят только целые файлы; ошибка записи кэша не влияет на компиляцию (`src/engine/renderModule/backends/interface/spirvCache.h:L26-L70`). Версия компилятора входит в ключ (`:L598-L600` в `shaderInterface.cpp`), версия SPIRV-Cross — нет, потому что кэшируется результат **до** кросс-компиляции.

Устаревшие записи не удаляются: сборки мусора нет. Диагностика: флаг `--profile-loading` печатает `LOAD_SHADER_CACHE hit=0|1 key=...` (`:L604-L611`).

### 5.4 Reflection

`ShaderInterface::GetReflection` (`src/engine/renderModule/backends/interface/shaderInterface.cpp:L111-L215`) сначала проверяет заголовок и обходит инструкции (формула §3.3, `:L113-L122`), затем вызывает `spvReflectCreateShaderModule` и для каждого дескриптора переносит set, binding, имя, число элементов (`count == 0` означает runtime-массив), тип и флаги `NON_WRITABLE` / `NON_READABLE`. Один и тот же ресурс из разных стадий склеивается **по имени**, и маска стадий накапливается (`:L142-L145`).

!!! bug "Подозрение"
    Склейка по имени означает, что два разных ресурса с одним именем в разных стадиях (например, `data` в вершинном и во фрагментном шейдере с разными binding) будут объединены в один `Uniform` с первой привязкой. Идентификатор «имя» удобен для материалов (см. [материалы](../../engine/rendering/materials.md)), но не является ключом SPIR-V. Проверок на конфликт `(set, binding)` в этом месте нет; воспроизведения нет.

Reflection потребляют все бэкенды: VK создаёт `VkDescriptorSetLayout` (`src/engine/renderModule/backends/vk/shaderVk.cpp:L60-L132`), DX12 строит root signature (`src/engine/renderModule/backends/dx12/shaderDx12.cpp:L330-L534`), Metal задаёт `MSLResourceBinding` (`src/engine/renderModule/backends/metal/shaderMetal.mm:L302-L355`). У OpenGL reflection нужен для исправления привязок после линковки: если версия GLSL не поддерживает `layout(binding=)` (ES 300, desktop ниже 4.20 без `420pack`), движок находит блок по имени и вызывает `glUniformBlockBinding` (`src/engine/renderModule/backends/gl/shaderGl.cpp:L342-L377`).

### 5.5 Что делает каждый бэкенд с SPIR-V

**Vulkan.** Никакого SPIRV-Cross: слова идут прямо в `vk::ShaderModule` (`src/engine/renderModule/backends/vk/shaderVk.cpp:L262-L305`).

**OpenGL.** `CompileSpirvToGlsl` создаёт `EsCompilerGLSL`, задаёт версию и набор флагов по платформе: Windows 450, macOS 410 без `420pack`, Android 310/320 (по `IKIGAI_GLES_VERSION`) или 300, Emscripten и iOS ES 300 (`src/engine/renderModule/backends/gl/shaderGl.cpp:L249-L295`). При `ES <= 300` или `force_flattened_io_blocks` интерфейсные переменные переименовываются в `varying_<location>` (обход SPIRV-Cross issue 1104) (`src/engine/renderModule/backends/interface/shaderInterface.cpp:L735-L753`), а при версии ниже 4.30 (desktop) или 3.10 (ES) вызывается `RemapStorageBuffersForEs300`: SSBO становится UBO, безразмерный массив получает размер 64 (`:L681-L720`, `:L755-L758`). Именно это условие обосновано в §3.4. Комментарий в `light.h` требует держать `MAX_LIGHTS` равным `kEsSsboRuntimeArraySize` (`src/engine/renderModule/light.h:L17-L20`): два числа в двух файлах связаны только комментарием.

**DirectX 12.** `CompileSpirvStageToHlsl` настраивает `CompilerHLSL`: модель 60 или 66 (в bindless-режиме), `force_storage_buffer_as_uav` вне bindless, для bindless-таблиц `register_space = 100 + binding`, для push constants отдельные CBV-регистры, которые не должны пересечься с UBO (`src/engine/renderModule/backends/dx12/shaderDx12.cpp:L97-L162`). После `compile()` текст правится: `SV_Position` переносится в начало структур ввода-вывода, потому что DXC упаковывает сигнатуры в порядке объявления, а SPIRV-Cross кладёт встроенные переменные последними (`:L164-L185`). Затем DXC с профилем `vs_6_6`, `ps_6_6`, `cs_6_6` и ключами `-HV 2021`, `PACK_MATRIX_ROW_MAJOR`, `WARNINGS_ARE_ERRORS`, `ALL_RESOURCES_BOUND` (`src/engine/renderModule/backends/dx12/d3dUtil.cpp:L337-L352`, `src/engine/renderModule/backends/dx12/shaderDx12.cpp:L26-L33`). Root signature строится **отдельно**, из reflection (`:L330-L534`).

!!! info "Вывод"
    Здесь два независимых описания одного интерфейса: HLSL с регистрами (из SPIRV-Cross) и root signature (из reflection). Их согласованность держится на общем соглашении `(binding, set) -> (register, space)`: например, `InitAsConstantBufferView(bind, set, ...)` (`src/engine/renderModule/backends/dx12/shaderDx12.cpp:L385-L389`) должно совпасть с тем, что SPIRV-Cross написал в `register(bN, spaceM)`. При расхождении ошибка проявится не при компиляции DXC, а при создании PSO. Альтернатива — вшить сигнатуру в HLSL атрибутом `[RootSignature]`, но тогда её нужно было бы генерировать текстом.

**Metal.** `CompilerMSL` с `set_msl_version(2, 4)`; каждому ресурсу назначается `MSLResourceBinding` с индексами `msl_buffer`, `msl_texture`, `msl_sampler`; для bindless включаются argument buffers Tier 2 (`src/engine/renderModule/backends/metal/shaderMetal.mm:L256-L263`, `:L302-L361`). Результат компилируется `newLibraryWithSource` с языковой версией 2.4 (`:L372-L376`). Из библиотеки выбирается функция, чьё имя содержит `main` (`:L383-L397`).

!!! warning "Не подтверждено"
    Номер модели SPIRV-Cross для bindless-шейдеров DX12 поднимается с 60 до 66 (`src/engine/renderModule/backends/dx12/shaderDx12.cpp:L122`), но какие именно конструкции HLSL от этого меняются, в коде движка не видно. Профиль DXC всегда 6_6 независимо от режима, а проверки `D3D12_FEATURE_SHADER_MODEL` при инициализации в `src/engine/renderModule/backends/dx12` не найдено. На устройстве без SM 6.6 компиляция DXC пройдёт, а отказ последует при создании PSO.

### 5.6 DXR и патч SPIRV-Cross

SPIRV-Cross из поставки не умеет HLSL для лучевых стадий. Движок хранит `patches/spirv-cross-ray-tracing.patch` (458 строк), а CMake (`ikigai_prepare_spirv_cross`, `cmake/SpirvCross.cmake:L5-L62`) выгружает ревизию подмодуля через `git archive` в каталог сборки, проверяет `git apply --check` и применяет патч: подмодуль остаётся нетронутым, пересборка срабатывает по смене ревизии или хеша патча. Для DXR-шейдера возможны два пути: GLSL через ту же цепочку (SM 66, push constants в `space30`) или готовый HLSL, выбираемый `BackendPaths["DIRECTX12"]` (`src/engine/renderModule/backends/dx12/rayTracingDx12.cpp:L150-L177`, `src/engine/resourceModule/shaderManager.cpp:L176-L191`). Второй вариант — маленькая бреша в схеме «один исходник»: для DX12 разрешён отдельный HLSL.

### 5.7 Когда «один шейдер» перестаёт быть одним

Состояние сэмплера не входит в SPIR-V: в Vulkan его задаёт объект сэмплера у каждой текстуры, а DX12-бэкенд для небайндлесс-шейдеров создаёт **статические сэмплеры** в root signature и подбирает режим адресации по **имени uniform-а**: `Equirectangular` — повтор по U, шумы — повтор по всем осям, всё, что не начинается с `u_`, — clamp (`src/engine/renderModule/backends/dx12/shaderDx12.cpp:L445-L480`). Это поведение зависит от имени переменной и поэтому не переносится «бесплатно» между API. Два режима привязки bindless/не-bindless создают разные пути: в bindless-режиме статических сэмплеров нет, а sampler-таблица пишется из состояния самой текстуры (`:L445`, `src/engine/renderModule/backends/dx12/driverDx12.cpp:L2626-L2674`).

### 5.8 Отличия от учебной схемы

| Учебная схема | IkigaiEngine |
|---|---|
| Офлайн-компиляция в `.spv`/DXIL/`.metallib` при сборке | Компиляция во время выполнения; офлайн-шага нет (проверено: `utils/assets/` содержит только `sync_assets.py` и `content_packs.py`); устаревший `.spirv.json` при `UseBinary` ни разу не включён в `assets/` и `assets_packs/` |
| `spirv-opt` и `spirv-val` в цепочке | В `src/` нет вызовов SPIRV-Tools; `SPIRV-Tools-shared` только копируется рядом с exe (`cmake/windows/CMakeLists.txt:L328`) |
| Кэш итоговых бинарников | Кэшируется только SPIR-V; HLSL/DXIL/MSL строятся каждый запуск |
| Специализация через `specialization constants` | Специализация текстовой подстановкой `#define` до хеширования |

## 6. Стоимость

- **Старт.** Все шейдеры, которые нужны сцене, проходят цепочку при загрузке: \(T_{cold}\) на первом запуске и \(T_{warm}\) на следующих (§3.2). Раскрытие include делает `std::regex_match` на каждую строку каждого файла при каждом запуске, даже при попадании в кэш (`src/engine/resourceModule/shaderManager.cpp:L47-L52`); для 236 файлов это измеримая, но не замеренная доля старта.
- **Память.** Для каждого шейдера в `ShaderResource` одновременно живут текст и SPIR-V каждой стадии; файлы кэша ограничены 16 MiB.
- **Диск.** `cache/spirv/<sha256>.bin`; каталог можно удалять целиком: он пересоздаётся.
- **GPU.** Цепочка не влияет на производительность выполнения, но влияет на качество кода: SPIRV-Cross переписывает структуры в HLSL/MSL, дальше работает оптимизатор DXC или Metal. В Debug DXC вызывается с `SKIP_OPTIMIZATIONS` (`src/engine/renderModule/backends/dx12/d3dUtil.cpp:L349-L352`).
- **Что измеряет движок.** Только попадания кэша (`LOAD_SHADER_CACHE`) и `LoadTimer` на стадии `glsl` и `shader` (`src/engine/renderModule/backends/interface/shaderInterface.cpp:L558`, `src/engine/renderModule/backends/vk/shaderVk.cpp:L263`).

## 7. Альтернативы и современная практика

!!! abstract "Теория"
    **HLSL-first.** Автор пишет HLSL, а DXC умеет генерировать SPIR-V ключом `-spirv` (вклад Google в DXC); затем SPIRV-Cross переводит SPIR-V в MSL и GLSL. Так устроены многие кроссплатформенные движки: Unreal Engine ориентируется на HLSL как язык материалов. Преимущество — один язык, на котором работают инструменты (PIX, RenderDoc), и основная платформа (DX12/консоли) получает DXIL без промежуточных переводов. Источник: документация DXC, раздел SPIR-V CodeGen (репозиторий microsoft/DirectXShaderCompiler).

!!! abstract "Теория"
    **Slang.** Язык и компилятор с модулями, дженериками и автодифференцированием, генерирующий HLSL, GLSL, SPIR-V, MSL, WGSL и CUDA. Yong He, Kayvon Fatahalian, Tim Foley, «Slang: language mechanisms for extensible real-time shading systems», ACM TOG 37(4), SIGGRAPH 2018. По публичному анонсу Khronos, проект развивается в Khronos Group с 2024 года.

!!! abstract "Теория"
    **WGSL и Naga/Tint.** WebGPU Shading Language — исходный язык WebGPU (спецификация W3C). Naga (проект wgpu) и Tint (Dawn) переводят WGSL в SPIR-V, MSL, HLSL: тот же принцип «своё IR + бэкенды», но с языком, у которого нет неопределённого поведения, как требует веб.

!!! abstract "Теория"
    **Metal Shader Converter** (Apple, 2023) превращает DXIL в Metal library и годится для переноса HLSL-проектов на Metal; цепочка DXIL → Metal заменяет SPIRV-Cross в HLSL-first конвейерах.

Сводка:

| Подход | Достоинства | Недостатки | Для IkigaiEngine |
|---|---|---|---|
| GLSL → SPIR-V → SPIRV-Cross (текущий) | один исходник, reflection из SPIR-V | на DX12 три перевода и два описания интерфейса; платформенные хаки (§5.2, §5.5) | реализовано |
| HLSL-first + DXC | родной путь для DX12, лучше инструменты | Vulkan и Metal через SPIR-V и SPIRV-Cross | потребует переписать 236 файлов |
| Slang | модули и генерики, один фронтенд для всех | новая зависимость, свой reflection | перспективный кандидат |
| Офлайн + бинарные пакеты | нет компиляции при старте, проверка на CI | сборка на каждую платформу, хранение | дополняет кэш |

Вывод для курса: кэширование — вторично, а **выбор исходного языка и точки, где ломается переносимость** — основное решение. Движок платит этой точке три рода цены: платформенные заплатки в тексте (§5.2), разбор строк после SPIRV-Cross (SV_Position) и два источника правды об интерфейсе на DX12.

## 8. Упражнения

**Упражнение 1 (воспроизведение ключа).** Запустите любое приложение движка с флагом `--profile-loading` и найдите в выводе строку `LOAD_SHADER_CACHE hit=0 key=...`. Напишите в `utils/tests/` (локально, не коммитя) короткий Python-скрипт: прочитайте тот же `.glsl`, раскройте `#include` по правилам §5.1, подставьте `IKIGAI_PBR_LAYER_COUNT`, если нужно, и вычислите SHA-256 по формуле из §5.3. Версию glslang возьмите из `glslang::GetVersion()` или из его `CHANGES.md`. Ключ должен совпасть с напечатанным; если не совпал, найдите, чего не хватает (preamble, нормализация путей, перевод строк).

**Упражнение 2 (бумага). Лимиты UBO.** Для структуры `LightOGL` (`src/engine/renderModule/light.h:L22-L36`) и для `Light` из `lighting.frag.glsl` посчитайте шаг массива в std140 и максимальное число элементов при лимите 16384. Какое значение `kEsSsboRuntimeArraySize` перестанет работать, если добавить четыре `vec4` в `Light`?

??? note "Ответ"
    Обе структуры занимают 80 байт, шаг 80, максимум \(\lfloor 16384/80 \rfloor = 204\) элемента. После добавления четырёх `vec4` размер 144 байта, \(\lfloor 16384/144 \rfloor = 113\): 64 по-прежнему помещается, но предел около 113 источников.

**Упражнение 3 (эксперимент вне движка).** С Vulkan SDK (или собранным `SPIRV_CROSS_CLI`, опция в `cmake/windows/CMakeLists.txt:L51`) прогоните `lighting.frag.glsl` после ручного раскрытия include через `glslangValidator -V`, затем `spirv-cross --hlsl --shader-model 60` и `spirv-cross --msl --msl-version 20400`. Сравните: как расщепились `sampler2D`, куда попал `SV_Position`, как выглядит блок `engine_Lights` в HLSL и в MSL. Скрипты и результаты не добавляйте в репозиторий.

**Упражнение 4 (проектирование на бумаге). Номера строк.** Предложите схему, при которой ошибки glslang указывают на исходные файлы, а не на склеенный текст. Укажите, где нужно вставлять `#line N "file"`, как это изменит ключ кэша (весь кэш однократно инвалидируется), и почему файл с `#line` всё ещё допустим как вход SPIRV-Cross (директивы исчезают на этапе SPIR-V). Какая часть кода затрагивается (`readShaderSource`) и какие тесты вы бы добавили в `testModule/` (в движке тестов цепочки шейдеров сейчас нет: поиск `spirv` и `SHADER_CACHE` по `testModule/` пуст).

## См. также

- Движок: [Конвейер шейдеров](../../engine/resources/shader-pipeline.md), [RHI](../../engine/rendering/rhi.md), [DX12](../../engine/rendering/backend-dx12.md), [Vulkan](../../engine/rendering/backend-vulkan.md), [Metal](../../engine/rendering/backend-metal.md), [OpenGL](../../engine/rendering/backend-opengl.md), [pipeline JSON](../../engine/rendering/pipeline-json.md).
- Уроки: [Дескрипторы и bindless](descriptors-bindless.md), [Render graph](render-graph.md), [GPU-конвейер](gpu-pipeline.md), [Управление ресурсами](../c1-architecture/resource-management.md).
