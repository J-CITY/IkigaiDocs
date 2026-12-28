---
type: entity
title: Конвейер шейдеров (GLSL -> SPIR-V -> бэкенд)
tags: [resources, rendering, suspected-defect]
created: 2026-11-08
updated: 2026-11-23
sources: [raw/research/03-resources-assets-scripting-build.md, raw/research/05-render-backends.md]
verified_at: 3d53a5a6
---

# Конвейер шейдеров

Перепроверено по коду на коммите 3d53a5a6. Подробная страница: `handbook/engine/resources/shader-pipeline.md`.

## Факты

- `readShaderSource`: регулярное выражение `#include "..."` по строкам, путь относительно каталога включающего файла (в паках используются пути вида `../lib/x.glsl`), цикл -> `"Shader include cycle"`, сбор зависимостей; файл с магией SPIR-V `0x07230203` допустим только на верхнем уровне: `src/engine/resourceModule/shaderManager.cpp:L19-L60`.
- `ResolveSources` вставляет `#define IKIGAI_PBR_LAYER_COUNT N` после `#version`; максимум 3 слоя, несовместимо с `useBinary`: `src/engine/resourceModule/shaderManager.cpp:L99-L125`. Вариант N - `loadMaterialShader`, ключ `path@pbr-layers-N`: `:L133-L155`. Базовый `.shader` указывает слоистый через `PbrLayerVariant`, выбирает рендерер: `src/engine/renderModule/gameRenderer.cpp:L389-L396`.
- Все вызовы `CompileGlslToSpirv` передают пустой `defines`: `src/engine/renderModule/backends/vk/shaderVk.cpp:L274`, `src/engine/renderModule/backends/gl/shaderGl.cpp:L203`, `src/engine/renderModule/backends/dx12/shaderDx12.cpp:L286`, `src/engine/renderModule/backends/metal/shaderMetal.mm:L184`.
- `CompileGlslToSpirv` (glslang): 12 стадий; цель SPIR-V 1.5 для OpenGL, 1.6 иначе; `EShMsgSpvRules | EShMsgVulkanRules | EShMsgEnhanced`: `src/engine/renderModule/backends/interface/shaderInterface.cpp:L543-L651`, цель `:L582`.
- macOS: `lights[]` -> `lights[64]`, `.length()` -> `64`: `src/engine/renderModule/backends/interface/shaderInterface.cpp:L555-L575`.
- Дисковый кэш `<storageRoot>/cache/spirv/<sha256>.bin`; ключ - SHA-256 от `ikigai-spirv-v1:<stage>:<target>` + версия glslang + раскрытый исходник + preamble; заголовок `IKSPV01\0` + 64 hex SHA-256 тела; лимит 16 MiB; битые файлы удаляются; запись tmp+rename: `src/engine/renderModule/backends/interface/spirvCache.h:L10-L71`, `src/engine/renderModule/backends/interface/shaderInterface.cpp:L582-L604`. На Android/Emscripten - только при заданном `STORAGE_ROOT`.
- `TryDecodeSpirv` распознаёт готовый SPIR-V в «исходнике»: `src/engine/renderModule/backends/interface/shaderInterface.cpp:L94-L109`; Vulkan/DX12 используют его вместо проверки магии на месте.
- `UseBinary`: `<путь шейдера>.spirv.json`; OpenGL создаёт файл сам: `src/engine/renderModule/backends/gl/shaderGl.cpp:L91-L136`, `src/engine/renderModule/backends/vk/shaderVk.cpp:L187-L221`; ни один `.shader` из `assets/` и `assets_packs/` его не включает.
- Reflection: SPIRV-Reflect, `local_size`, склейка по имени между стадиями: `src/engine/renderModule/backends/interface/shaderInterface.cpp:L111-L424`.
- Vulkan - SPIR-V напрямую: `src/engine/renderModule/backends/vk/shaderVk.cpp:L262-L299`.
- OpenGL/ES: `CompileSpirvToGlsl` с параметрами по платформе (Win 450, macOS 410, Linux 450, iOS/Web ES 300, Android ES 320/310/300), `varying_N`, `RemapStorageBuffersForEs300`: `src/engine/renderModule/backends/gl/shaderGl.cpp:L249-L302`, `src/engine/renderModule/backends/interface/shaderInterface.cpp:L664-L754`.
- DX12: `CompilerHLSL` с `shader_model = bindless ? 66 : 60`, `register_space = 100 + binding`, перестановка `SV_Position`, DXC `*_6_6`, `-HV 2021`, warnings as errors: `src/engine/renderModule/backends/dx12/shaderDx12.cpp:L26-L35`, `:L119-L183`, `:L318-L325`, `src/engine/renderModule/backends/dx12/d3dUtil.cpp:L330-L378`.
- Metal: `CompilerMSL` 2.4, argument buffers при bindless, `newLibraryWithSource`: `src/engine/renderModule/backends/metal/shaderMetal.mm:L131-L391`.
- Патч SPIRV-Cross `patches/spirv-cross-ray-tracing.patch` применяется в `build/_deps` только при `USE_DX12`: `cmake/SpirvCross.cmake:L5-L62`, `cmake/windows/CMakeLists.txt:L43-L48`.
- DX12 RT: GLSL -> SPIR-V -> `CompilerHLSL` (SM 66, push CBV `space30`) либо HLSL из `BackendPaths["DIRECTX12"]`: `src/engine/renderModule/backends/dx12/rayTracingDx12.cpp:L150-L177`, `src/engine/resourceModule/shaderManager.cpp:L176-L191`. `LoadProgramResource` вызывают RT-код (`src/engine/renderModule/gameRayTracing.cpp:L87`) и compute-программы (`src/engine/renderModule/renderGraph/computeStage.cpp:L588`).
- Hot reload: `.shader`, исходники стадий и все `#include` (`mSourceDependencies`); `reloadResource` готовит замену и подменяет под `commitResourceReload`, ошибка оставляет старый шейдер: `src/engine/resourceModule/shaderManager.cpp:L127-L131`, `:L215-L239`.

## История изменений

- `CreateFromResource` больше не возвращает розовый шейдер: при ошибке бросает исключение с путём (`src/engine/resourceModule/shaderManager.cpp:L246-L266`); розовый остался только в `CreateFromSource` (`:L295-L298`).
- Reload шейдера переписан на атомарную подмену (`commitResourceReload`) и кандидатов дескриптора.
- Ассеты шейдеров переехали в `assets/engine/shaders` и `assets_packs/<id>/shaders`; оверлей `production_assets` удалён.
- Закрыто: схема `.shader` - `Paths{"VERTEX":...}` (пример `assets/engine/shaders/render/portable/gbuffer.shader`); прежний `empty.shader` с ключами `Vertex/Fragment` в дереве отсутствует.

## Подозрения и открытые вопросы

- OpenGL при ошибке компиляции одной стадии пишет лог и продолжает (`src/engine/renderModule/backends/gl/shaderGl.cpp:L226-L231`) - возможна программа без стадии.
- `std::regex_match` на каждую строку каждого шейдера (`src/engine/resourceModule/shaderManager.cpp:L44-L52`) - влияние на старт не измерялось.
- `d3dUtil::CompileShaderFromHlsl` печатает ошибки DXC в `std::wcout` через `LPCSTR` (`src/engine/renderModule/backends/dx12/d3dUtil.cpp:L369-L373`).
- `CompileSpirvToHlsl` без вызовов (`src/engine/renderModule/backends/interface/shaderInterface.cpp:L653-L665`).
- Старые `.bin` в кэше не удаляются.

Связанные: [[resource-manager]], [[virtual-file-system]], [[driver-interface]], spirv-cross-compilation.
