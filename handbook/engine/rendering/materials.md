---
title: Материалы и шейдеры (.mat, .shader, layered PBR)
description: Форматы .mat и .shader, привязка engine_* блоков по имени на каждый draw, OverrideMaterial, layered PBR, погодный отклик поверхности, instancing
verified_at: c5ac025c
---

# Материалы и шейдеры (.mat, .shader, layered PBR)

## 1. Назначение и границы

Страница описывает модель материала рендерера: два JSON-формата (`.mat` и `.shader`), правила именования uniform-ов, то, как `GameRenderer` привязывает к шейдеру движковые блоки `engine_*` **по имени на каждый draw**, как проходы (G-buffer, shadow) подменяют материал объекта через `OverrideMaterial`, и как устроен многослойный PBR. Что **не** входит: компиляция GLSL в SPIR-V и кеш шейдеров (E4.5, [шейдерный пайплайн](../resources/shader-pipeline.md)), формат JSON-пайплайна (E5.4, [pipeline-json](pipeline-json.md)), граф кадра (E5.5), культинг (E5.7, [culling](culling.md)), освещение (E5.8, [lighting-shadows-post](lighting-shadows-post.md)).

!!! info "Вывод"
    Материал в движке - это **не** граф узлов и не набор параметров с типизированным API, а JSON-словарь «имя uniform -> значение», который сопоставляется с **рефлексией шейдера** по строковому имени. Проверка совпадения имён отложена до рантайма (загрузка материала и первый draw), а не до сборки.

!!! info "Вывод"
    G-buffer шейдеры устроены как «общий исходник + варианты»: `gbufferShared.vert/frag.glsl` содержат код, а тонкие обёртки (`gbuffer.*`, `gbufferGpuMaterials.*`, `gbufferGpuGeometry.*`) определяют макросы `IKIGAI_GPU_MATERIALS` / `IKIGAI_GPU_GEOMETRY` перед `#include`. Базовый путь читает материал из `data_UBO`, GPU-вариант - из таблицы материалов (см. 6.11).

## 2. Место в архитектуре

```mermaid
flowchart LR
    mat[".mat (MaterialResource)<br/>ShaderPath, state, Uniforms, PbrLayers"] --> prep["MaterialInterface::prepareMaterial"]
    shd[".shader (ShaderResource)<br/>Paths, PbrLayerVariant"] --> loader["ShaderLoader::loadMaterialShader<br/>(+ IKIGAI_PBR_LAYER_COUNT)"]
    prep --> loader
    loader --> refl["ShaderReflection<br/>mNameToUniforms"]
    refl --> draw["GameRenderer::drawDrawable<br/>engine_* по имени"]
    stage["PipelineStage<br/>OverrideMaterial"] --> draw
    gpu["GpuScene::draws"] --> draw
```

Материал загружается через `MaterialLoader` (ресурсный слой, см. [resource-managers](../resources/resource-managers.md)); бэкенд-реализация (`MaterialGl`, `MaterialVk`, ...) наследует `MaterialInterface`. Рендерер не знает формат конкретного шейдера: он спрашивает у рефлексии, какие `engine_*` имена объявлены, и привязывает только их.

## 3. Основные типы

| Тип | Файл:строки | Роль |
|---|---|---|
| `MaterialResource` | `src/engine/renderModule/backends/interface/resourceStruct.h:L420-L482` | Десериализуемый `.mat`: состояние, `Uniforms`, `PbrLayers`, `Emissive`, `Deformation` |
| `ShaderResource` | `src/engine/renderModule/backends/interface/resourceStruct.h:L146-L154` | Десериализуемый `.shader`; поля `supportsPbrLayers`, `pbrLayerVariant`, `compiledPbrLayerCount` |
| `MaterialInterface::isEngineUniform` | `src/engine/renderModule/backends/interface/materialInterface.h:L174-L176` | Имя начинается с `engine_` или `Engine` |
| `MaterialInterface::prepareMaterial` | `src/engine/renderModule/materials/pbrMaterial.cpp:L30-L254` | Валидация, загрузка текстур, выбор варианта шейдера, генерация `pbr_*` uniform-ов |
| `PbrLayersDescriptor` / `PbrLayerDescriptor` | `src/engine/renderModule/materials/pbrMaterialDescriptor.h:L27-L106` | Типизированное описание слоёв (serdepp); рядом `PbrEmissiveDescriptor` (`:L108-L125`) |
| `PbrHeightBlendWeight` | `src/engine/renderModule/materials/pbrMaterialDescriptor.cpp:L114-L123` | CPU-зеркало шейдерной формулы height-blend |
| `ShaderLoader::loadMaterialShader` | `src/engine/resourceModule/shaderManager.cpp:L133-L155` | Один скомпилированный вариант шейдера на число слоёв |
| `GameRenderer::drawDrawable` | `src/engine/renderModule/gameRenderer.cpp:L376-L622` | Подмена материала, копирование uniform-ов, привязка `engine_*`, draw (в т.ч. indirect/GPU-material путь) |
| `GameRenderer::bindStage` | `src/engine/renderModule/gameRenderer.cpp:L3272-L3331` | Привязка ресурсов стадии (текстуры, буферы) |
| `ResolveStageBindings` | `src/engine/renderModule/gameRenderer.cpp:L2244-L2336` | Разрешение имён стадии в слоты при загрузке |
| `GpuSceneMaterials` | `src/engine/renderModule/gpuSceneMaterials.h:L6-L48` | Таблица материалов для GPU-driven draw: строки по 64 байта + bindless-текстуры |
| `SurfaceWeatherGpu` | `src/engine/environmentModule/surfaceWeather.h:L7-L12` | 4128-байтный блок погоды поверхностей |

## 4. Потоки данных и последовательности вызовов

### 4.1 Загрузка материала

```mermaid
sequenceDiagram
    participant ML as MaterialLoader
    participant PM as prepareMaterial
    participant SL as ShaderLoader
    participant R as ShaderReflection
    ML->>PM: MaterialResource
    PM->>PM: validate(PbrLayers, Emissive, Deformation)
    PM->>SL: loadMaterialShader(ShaderPath, число слоёв)
    SL-->>PM: ShaderInterface (+ рефлексия)
    PM->>R: reflected(name)? для каждого pbr_* и data_UBO*
    PM->>PM: проверка типов, бюджет сэмплеров
    PM-->>ML: PreparedMaterial{shader, uniforms}
```

Источник: `src/engine/renderModule/materials/pbrMaterial.cpp:L30-L254`. Ключевое: для **нелейерных** шейдеров функция возвращает результат сразу после загрузки текстур и подстановки `Emissive` (`:L83-L85`), то есть `Uniforms` из `.mat` копируются «как есть», а несовпадение имён обнаружится позже.

### 4.2 Один draw

```mermaid
sequenceDiagram
    participant S as renderScene
    participant D as drawDrawable
    participant R as Renderer
    S->>D: Drawable (или GpuScene::Draw)
    D->>D: выбрать material (OverrideMaterial?)
    D->>D: скопировать uniform-ы объекта в материал прохода
    D->>R: setShader, material->bind
    D->>R: setPushConstant(model)
    D->>R: setUniformBuffer("engine_UBO"...) по reflected.contains
    D->>R: draw / drawIndexedIndirect
```

Источник: `src/engine/renderModule/gameRenderer.cpp:L376-L622`.

## 5. Жизненный цикл ключевых объектов

- **Шейдерный вариант.** Ключ кеша - `путь + "@pbr-layers-" + N` (`src/engine/resourceModule/shaderManager.cpp:L135-L137`). Для шейдера с `SupportsPbrLayers` в начало каждого исходника (после `#version`) вставляется `#define IKIGAI_PBR_LAYER_COUNT N` (`src/engine/resourceModule/shaderManager.cpp:L115-L120`), так что **каждое число слоёв - отдельная компиляция**. Бинарный кеш (`UseBinary`) и `N > 3` для таких шейдеров запрещены (`src/engine/resourceModule/shaderManager.cpp:L104-L106`).
- **Pass-материал для layered поверхности.** Если проход подменяет материал, а материал объекта - layered, рендерер создаёт (один раз) вариант pass-материала с шейдером `PbrLayerVariant` и нужным числом слоёв; ключ кеша - `(указатель pass-материала, generation шейдера, число слоёв)` (`src/engine/renderModule/gameRenderer.cpp:L387-L402`).
- **Перекомпиляция.** `stage.mResolved.Generation` сравнивается с `shader->generation()` в `bindStage`; при расхождении привязки пересчитываются (`src/engine/renderModule/gameRenderer.cpp:L3276-L3281`).

## 6. Практические примеры

### 6.1 Формат `.shader`

Файл `assets/engine/shaders/render/portable/gbuffer.shader` целиком:

```json
{
  "Paths": {
    "VERTEX": "/shaders/render/portable/gbuffer.vert.glsl",
    "FRAGMENT": "/shaders/render/portable/gbuffer.frag.glsl"
  },
  "PbrLayerVariant": "/shaders/render/portable/gbufferLayered.shader"
}
```

(`assets/engine/shaders/render/portable/gbuffer.shader:L1-L7`). Layered-вариант (`assets/engine/shaders/render/portable/gbufferLayered.shader:L1-L7`) отличается фрагментным шейдером и флагом `"SupportsPbrLayers": true`. Поля `.shader` описаны в `src/engine/renderModule/backends/interface/resourceStruct.h:L246-L258` (`SupportsPbrLayers`, `PbrLayerVariant`, `BindingMode`, `VertexFetchMode`, `BindlessCapacity`, `UseBinary`, `##parent`, `Paths`).

### 6.2 Формат `.mat`

`assets/engine/materials/render/portable/gbuffer.mat:L1-L8` (начало):

```json
{
  "ShaderPath": "/shaders/render/portable/gbuffer.shader",
  "DepthTest": true,
  "DepthWriting": true,
  "BackfaceCulling": true,
  "Blendable": false,
  "GpuInstances": 1,
  "Uniforms": {
```

Дальше в `Uniforms` идут `data_UBOu_Albedo` (vec4 как `{X,Y,Z,W}`), `data_UBOu_TextureTiling`, `data_UBOu_Metallic`, `data_UBOu_Roughness`, `data_UBOu_EnableNormalMapping`. Допустимые значения `Uniforms` - `float`, `int`, `bool`, строка (путь к текстуре), `Vector2/3/4f`, `Matrix3/4f` (`src/engine/renderModule/backends/interface/resourceStruct.h:L439-L441`); векторы пишутся как объекты с полями `X/Y/Z/W`. Значения по умолчанию остальных полей: `BackfaceCulling = true`, `DepthTest = true`, `DepthWriting = true`, `GpuInstances = 1`, `IsDeferred = false`, `DepthFunc = LESS` (`src/engine/renderModule/backends/interface/resourceStruct.h:L443-L463`).

Материалы полноэкранных проходов имеют те же поля: `assets/engine/materials/render/portable/ssao.mat` выставляет `DepthTest/DepthWriting = false` и `Uniforms` `data_UBORadius`, `data_UBOBias`, `data_UBOSamples`.

### 6.3 Именование: `data_UBO<Member>`

В GLSL параметры материала лежат в UBO с **instance-name** `data_UBO`:

```glsl
layout(std140,set=0,binding=4) uniform Parameters {
vec4 u_Albedo; vec2 u_TextureTiling; vec2 u_TextureOffset;
float u_Metallic; float u_Roughness; bool u_EnableNormalMapping;
} data_UBO;
```

(`assets/engine/shaders/render/portable/gbufferShared.frag.glsl:L20-L23`). Рефлексия даёт uniform с `mName = "data_UBO"` и членами `u_Albedo`, ...; ключ в `.mat` строится как `uniform.mName + member.mName` = `data_UBOu_Albedo` (`src/engine/renderModule/materials/pbrMaterial.cpp:L20-L25`, `src/engine/renderModule/gameRenderer.cpp:L426-L427`). Сэмплеры (`u_AlbedoMap`) не имеют блока и называются по голому имени.

!!! warning "Не подтверждено"
    Как именно бэкенды упаковывают значения `Uniforms` в std140-буфер (порядок, паддинг, поведение при отсутствии члена) не прослежено: код `MaterialGl/MaterialVk::bind` не читался. Для layered-шейдеров этот риск закрыт явной проверкой типов (`src/engine/renderModule/materials/pbrMaterial.cpp:L86-L155`), для обычных - нет.

### 6.4 Engine-блоки, привязываемые по имени

Движковые ресурсы **не** приходят из `.mat`. После `setShader` `drawDrawable` смотрит в `reflected = material->getShader()->getReflection().mNameToUniforms` и привязывает только объявленные в шейдере блоки (`src/engine/renderModule/gameRenderer.cpp:L514-L596`):

| Имя в шейдере | Что привязывается | Строки |
|---|---|---|
| `engine_UBO` | камера: `View`, `Projection`, `ViewPos`, `Time`, `ViewportSize`, `FrameCount` | `src/engine/renderModule/gameRenderer.cpp:L544-L546` |
| `engine_Frame` | `InvViewProjection`, `PreviousViewProjection`, `PreviousModel`, `CameraParams`, `FrameState`; обновляется **на каждый draw** (меняется `PreviousModel`); буфер `mDrawFrameUbo` переиспользуется, а не создаётся заново | `src/engine/renderModule/gameRenderer.cpp:L575-L587` |
| `engine_Bones`, `engine_PreviousBones` | пул скелета (до 128 костей) или пустая поза | `src/engine/renderModule/gameRenderer.cpp:L547-L552` |
| `engine_MorphWeights`, `engine_MorphDeltas` | веса morph target и SSBO дельт | `src/engine/renderModule/gameRenderer.cpp:L553-L571` |
| `engine_Lights` | SSBO источников света | `src/engine/renderModule/gameRenderer.cpp:L572-L574` |
| `engine_ShadowData`, `engine_ShadowPass`, `engine_PointShadowPass` | матрицы теней и параметры текущего прохода | `src/engine/renderModule/gameRenderer.cpp:L588-L596` |
| `engine_Surface` | деформация/мех/погода | `src/engine/renderModule/gameRenderer.cpp:L528-L533` |
| `engine_InstanceTransforms`, `engine_InstanceMeta` | инстансинг | `src/engine/renderModule/gameRenderer.cpp:L534-L543` |
| `engine_Environment`, `engine_SurfaceWeather`, `engine_Cloud*`, `engine_Atmosphere*` | окружение (через `GameRenderer::bindEnvironment`, вызывается из `drawDrawable` и `bindStage`) | `src/engine/renderModule/environmentRenderer.cpp:L150-L172` |

Полноэкранные стадии получают тот же набор через `bindStage` (`engine_RayFrame`, `engine_UBO`, `engine_Frame`, `engine_ShadowData`, `engine_CurrentShadow` - `src/engine/renderModule/gameRenderer.cpp:L3320-L3330`).

### 6.5 Привязка ресурсов стадии: `bindStage` и `ResolveStageBindings`

Ресурсы, которые JSON-стадия называет по имени (`"Uniforms": {"Depth": "Depth", ...}`), разрешаются **один раз** после загрузки/перекомпиляции шейдера: имя -> `uniform.mBind`, имя текстуры -> **указатель на слот** `pipeline.mTextures` (`src/engine/renderModule/gameRenderer.cpp:L2244-L2336`). Поэтому ping-pong `History`/`HistoryPrevious` меняет содержимое слота, а не перерезолвливает привязки. Неизвестное имя - `std::invalid_argument("... unknown shader binding ...")` (`src/engine/renderModule/gameRenderer.cpp:L2254-L2260`); текстура на не-сэмплере - ошибка (`src/engine/renderModule/gameRenderer.cpp:L2274-L2276`). Скалярные константы кладутся в `Constants` и пишутся в материал стадии перед draw (`src/engine/renderModule/gameRenderer.cpp:L2284-L2293`, `src/engine/renderModule/gameRenderer.cpp:L3286-L3288`). Помимо `Uniforms`, разрешаются `BufferLinks` (uniform/storage-буферы; имя `Lights` - особый случай) и `BufferOverrides` (`src/engine/renderModule/gameRenderer.cpp:L2296-L2336`).

### 6.6 OverrideMaterial: копирование uniform-ов объекта в материал прохода

Стадия с `"OverrideMaterial": true` (G-buffer, shadow) рисует **все** объекты одним материалом прохода; чтобы не потерять данные поверхности, `drawDrawable` копирует совпадающие по имени uniform-ы:

```cpp
const auto copyUniform = [&](const std::string& target, const std::string& source) {
	const auto* value = drawable.material->findUniform(source);
	if (!value || !material->findUniform(target)) {
		return false;
	}
	material->set(target, *value);
	return true;
};
```

(`src/engine/renderModule/gameRenderer.cpp:L407-L414`). Перед копированием в pass-материал записываются `mOverrideDefaults` - значения по умолчанию стадии (`src/engine/renderModule/gameRenderer.cpp:L404-L406`). Правила (`src/engine/renderModule/gameRenderer.cpp:L415-L438`): `engine_*` пропускаются; для членов блока пробуется полный ключ `data_UBOu_X`, затем голое `u_X`; `u_AlbedoMap` при отсутствии берётся из `u_DiffuseMap`, `u_Albedo` - из `data_UBOu_Diffuse`; `u_EmissiveColor` без источника **обнуляется** (иначе pass-материал, общий для всех объектов, унаследовал бы эмиссию предыдущего). Состояние culling берётся у материала объекта (`surface->isBackfaceCulling()`, `src/engine/renderModule/gameRenderer.cpp:L467-L468`), глубина и blending - у pass-материала. Копирование выполняется только для не-GPU-material draw (`!gpuMaterialDraw`): в GPU-пути материал читается из таблицы (6.11).

!!! bug "Подозрение"
    Pass-материал один на проход, а `material->set(...)` изменяет его между draw-ами. Корректность держится на том, что uniform-ы выставляются непосредственно перед `material->bind(...)` (`src/engine/renderModule/gameRenderer.cpp:L478`) и что Vulkan снимает снимок значений. Для `u_EmissiveColor` это учтено явно (комментарий `src/engine/renderModule/gameRenderer.cpp:L432`), для остальных членов блока при отсутствии источника сохраняется значение предыдущего объекта. Поведение не проверялось запуском.

### 6.7 Model matrix через push constant

Матрица модели не лежит в UBO: она передаётся push constant-ом в стадию `VERTEX`, транспонированная для всех бэкендов кроме OpenGL:

```cpp
// TODO: use render for it
const auto model
	= DriverInterface::settings.backend == RenderSettings::Backend::OPENGL ? drawable.world : MATH::Matrix4f::Transpose(drawable.world);
render->setPushConstant(IKIGAI::RENDER::ShaderType::VERTEX, 0, sizeof(MATH::Matrix4f), &model);
```

(`src/engine/renderModule/gameRenderer.cpp:L503-L506`). В вершинном шейдере это `layout(push_constant) uniform Model { mat4 model; } engine_Model;` (`assets/engine/shaders/render/portable/gbufferShared.vert.glsl:L16`).

### 6.8 Instancing

`lib/instances.glsl` объявляет SSBO `engine_InstanceTransforms` (`binding=36`) и UBO `engine_InstanceMeta` (`binding=37`); `instanceModel()` возвращает `engine_Model.model`, если `Parameters.x < 0.5` (инстансов нет), иначе `Transforms[instanceTransformIndex()].Current`, где индекс - `gl_InstanceIndex / max(shells,1)` либо, в варианте `IKIGAI_GPU_GEOMETRY`, вершинный атрибут `InstancePoolIndex` (`assets/engine/shaders/render/lib/instances.glsl:L3-L33`). Это тот же путь, который использует [GpuScene](culling.md): индекс инстанса приходит из компактированного компьют-проходом буфера. Если у шейдера нет `engine_InstanceTransforms`, а у drawable есть пакет инстансов, рендерер **разворачивает** их на CPU в отдельные draw-ы (`src/engine/renderModule/gameRenderer.cpp:L440-L451`). Число экземпляров draw = `instances * shellCount` (`src/engine/renderModule/gameRenderer.cpp:L615-L616`); `shellCount > 1` только для меха (`src/engine/renderModule/gameRenderer.cpp:L516-L527`). Для indirect-draw (`GpuSceneDraw`) вместо этого вызывается `drawIndexedIndirect` (`src/engine/renderModule/gameRenderer.cpp:L608-L613`), а `instanceSource = 1` сообщает шейдеру, что трансформы лежат в SSBO (`src/engine/renderModule/gameRenderer.cpp:L535`).

### 6.9 Layered PBR

**Формат.** В `.mat` блок `PbrLayers` добавляется к обычным `Uniforms`:

```json
  "PbrLayers": {
    "Version": 1,
    "AlphaMode": "Masked",
    "AlphaCutoff": 0.4,
    "Layers": [
      {
        "Color": { "X": 1, "Y": 1, "Z": 1, "W": 1 },
        "Roughness": 0.86,
        "Weight": 1.0,
        "AlbedoMap": "/textures/surface/garden/leaf.png",
        "NormalMap": "/textures/surface/garden/leaf-normal.png"
      }
    ]
  }
```

(`assets_packs/surface/materials/surface/garden/leaves.mat:L5-L23`). Поля слоя и их умолчания: `Enabled = true`, `Color`, `Metallic = 0`, `Roughness = 0.5`, `AmbientOcclusion = 1`, `NormalStrength = 1`, `Tiling/Offset`, пять карт (`AlbedoMap`, `NormalMap`, `OrmMap`, `HeightMap`, `MaskMap`), `MaskTiling/MaskOffset`, `MaskChannel`, `InvertMask`, `Weight = 1`, `BlendMode` (`Linear | Height`), `NormalMode` (`Replace | Detail`), `HeightScale/Bias/Influence`, `TransitionWidth = 0.2` (`src/engine/renderModule/materials/pbrMaterialDescriptor.h:L27-L81`). Верхний уровень: `Version = 1`, `AlphaMode` (`Opaque | Masked | Blend`), `AlphaCutoff = 0.5`, `BaseHeightScale/Bias` (`src/engine/renderModule/materials/pbrMaterialDescriptor.h:L84-L106`).

**Жёсткие ограничения** (`src/engine/renderModule/materials/pbrMaterialDescriptor.cpp:L61-L91`): `Version == 1`; **не более 3 дополнительных слоёв**; диапазоны `Color/Metallic/Roughness/AO/Weight in [0,1]`, `NormalStrength` и `HeightInfluence in [0,16]`, `TransitionWidth in [0.0001, 1]`. Шейдер без `SupportsPbrLayers` при материале, которому нужен layered-контракт (`requiresLayeredShader()`: непустые слои, `AlphaMode != Opaque`, нестандартные `AlphaCutoff`/`BaseHeightScale/Bias`, `src/engine/renderModule/materials/pbrMaterialDescriptor.cpp:L110-L112`), - ошибка загрузки (`src/engine/renderModule/materials/pbrMaterial.cpp:L47-L50`). Все карты слоёв должны существовать (`src/engine/renderModule/materials/pbrMaterial.cpp:L37-L44`) и быть `TEXTURE_2D` (`src/engine/renderModule/materials/pbrMaterial.cpp:L51-L60`). Зарезервированные имена `pbr_*` в `Uniforms` запрещены (`src/engine/renderModule/materials/pbrMaterial.cpp:L61-L64`).

**Слои как данные поверхности.** Слой - не отдельный draw и не отдельный материал (комментарий `src/engine/renderModule/materials/pbrMaterialDescriptor.h:L26`): все слои вычисляются в одном фрагментном шейдере и смешиваются в структуру `PbrSurface` (`assets/engine/shaders/render/lib/pbrLayers.glsl:L7-L15`).

**Упаковка ORM.** Слой читает карту `OrmMap` как `R = AO, G = roughness, B = metallic`:

```glsl
    surface.metallic = mix(surface.metallic, orm.b * factors.x, weight);
    surface.roughness = mix(surface.roughness, orm.g * factors.y, weight);
    surface.ao = mix(surface.ao, orm.r * factors.z, weight);
```

(`assets/engine/shaders/render/lib/pbrLayers.glsl:L79-L81`). База читает **отдельные** карты `u_MetallicMap`, `u_RoughnessMap`, `u_AmbientOcclusionMap` (`assets/engine/shaders/render/lib/pbrLayers.glsl:L104-L106`); ветка «упакованная ORM базы» (`pbr_Layers.Base.y > 0.5`) в шейдере есть, но C++ всегда кладёт `Base.y = 0` (`src/engine/renderModule/materials/pbrMaterial.cpp:L219`: `{ есть_u_HeightMap, 0, 1, 1 }`; ветки базы - `assets/engine/shaders/render/lib/pbrLayers.glsl:L104-L105`).

**Вес слоя и height blend.** `weight = clamp(mask * Weight, 0, 1)`, маска берётся из канала `MaskChannel` карты `MaskMap` (или 1), опционально инвертируется (`assets/engine/shaders/render/lib/pbrLayers.glsl:L32-L40`). Для `BlendMode = Height` вес сдвигается высотой:

```glsl
float pbrHeightWeight(float weight, float baseHeight, float layerHeight, float influence, float width) {
    if (weight <= 0.0 || weight >= 1.0 || influence == 0.0) return weight;
    float shifted = weight + 4.0 * weight * (1.0 - weight) * influence * (layerHeight - baseHeight);
    float safeWidth = max(width, 0.0001);
    return smoothstep(0.5 - safeWidth * 0.5, 0.5 + safeWidth * 0.5, shifted);
}
```

(`assets/engine/shaders/render/lib/pbrLayers.glsl:L20-L25`). В математике: \( w' = \operatorname{smoothstep}\big(\tfrac12-\tfrac{\tau}{2},\ \tfrac12+\tfrac{\tau}{2},\ w + 4w(1-w)\,\kappa\,(h_L - h_B)\big) \), где \( w \) - исходный вес слоя, \( \kappa \) - `HeightInfluence`, \( h_L, h_B \) - высоты слоя и базы, \( \tau \) - `TransitionWidth`. Множитель \( 4w(1-w) \) обнуляет сдвиг на концах \( w\in\{0,1\} \) (поэтому при \( w=0 \) и \( w=1 \) результат не меняется: «endpoint-preserving»). Формула эвристическая; ссылки на публикацию в коде нет. Ту же формулу воспроизводит CPU-функция `PbrHeightBlendWeight` (`pbrMaterialDescriptor.cpp:L114-L123`).

**Нормали.** `NormalMode = Replace` - линейное смешивание нормалей; `Detail` (флаг `64`) - **RNM** (reorient normal mapping): `normalize(base * dot(base, detail) - detail * base.z)` с `base = n + (0,0,1)`, `detail = n_l * (-1,-1,1)` (`assets/engine/shaders/render/lib/pbrLayers.glsl:L70-L75`). Источник метода: Barré-Brisebois, Hill, «Blending in Detail», 2012 (блог); в коде ссылки нет - это вывод по виду формулы.

**Варианты по числу слоёв и бюджет сэмплеров.** Число слоёв \( N \in \{0..3\} \) подставляется как `IKIGAI_PBR_LAYER_COUNT`; блок `PbrLayerParameters` (`binding=6`) и сэмплеры слоёв (`binding=16..30`, по 5 на слой: Albedo, Normal, Orm, Height, Mask) объявляются под `#if IKIGAI_PBR_LAYER_COUNT > k` (`assets/engine/shaders/render/lib/pbrLayerBindings.glsl:L1-L49`), а вызовы `pbrApplySurface` развёрнуты в `assets/engine/shaders/render/lib/pbrLayerEvaluate.glsl:L1-L21`. Нулевой вариант не объявляет лишних сэмплеров и не делает лишних выборок (комментарий `assets/engine/shaders/render/lib/pbrLayers.glsl:L113-L114`). Проверка бюджета: сумма `mDescriptorCount` всех фрагментных сэмплеров шейдера не должна превышать `DriverInterface::Get()->maxFragmentSampledTextures()` (`pbrMaterial.cpp:L159-L170`). Из объявлений следует (вывод): база - 6 сэмплеров (`u_AlbedoMap`, `u_NormalMap`, `u_MetallicMap`, `u_RoughnessMap`, `u_AmbientOcclusionMap`, `u_HeightMap`), каждый слой добавляет 5, максимум 21 до учёта сэмплеров самого прохода.

**Дефолты.** Для пропущенных базовых карт подставляется белая текстура `/__pbr_neutral_white__`, для нормали - плоская `(128,128,255)` (`pbrMaterial.cpp:L172-L197`); для слоя без карты - белая (`src/engine/renderModule/materials/pbrMaterial.cpp:L230`, `white`). Эмиссия: типизированный блок `Emissive` превращается в `data_UBOu_EmissiveColor` (xyz - радианс, w - интенсивность), если шейдер его объявляет (`:L77-L82`).

**Лейерный путь исключён из GPU-driven.** `IsOrdinaryGpuMesh` (теперь в `src/engine/renderModule/sceneRenderData.cpp:L420-L425`) требует `material.pbrLayers().Layers.empty()`, `!shader->supportsPbrLayers()`, `!material.isBlendable()` и `deformation().Mode == None`, поэтому layered-материалы всегда идут по CPU-пути. Дополнительно `GpuSceneMaterials::update` пропускает материалы с `AlphaMode != Opaque` и слоями (`src/engine/renderModule/gpuSceneMaterials.cpp:L100-L102`).

### 6.10 Отклик поверхности на погоду

Снимать с поверхности «намокание» и «снег» умеет общий кусок `lib/surfaceWeather.glsl`, вызываемый из G-buffer шейдеров (`assets/engine/shaders/render/portable/gbufferShared.frag.glsl:L56`, `assets/engine/shaders/render/portable/gbufferLayeredBody.glsl:L53`):

```glsl
float response=engine_Surface.Shape.w;
vec2 amount=surfaceWeatherAmount(world);
float wet=amount.x*response;
float snow=amount.y*response*smoothstep(.25,.85,normal.y);
color=mix(color,color*.65,wet);
roughness=mix(roughness,max(.06,roughness*.3),wet);
```

(`assets/engine/shaders/render/lib/surfaceWeather.glsl:L58-L63`). Далее снег: цвет `(0.82, 0.88, 0.95)`, roughness `0.85` (`assets/engine/shaders/render/lib/surfaceWeather.glsl:L64-L65`). `Shape.w` - это `DeformationDescriptor::WeatherResponse in [0,1]` (`src/engine/renderModule/materials/deformationDescriptor.cpp:L34`, `src/engine/renderModule/materials/deformationDescriptor.cpp:L41`). Количество осадков на точке берётся из сетки 16x16 первых попаданий (`SurfaceWeatherGridSize = 16`, `src/engine/environmentModule/surfaceWeather.h:L5`): `surfaceWeatherAmount` проецирует мировую точку вдоль наклона осадков, билинейно смешивает 4 ячейки, а `exposure = min(...)` по четырём ячейкам консервативно закрывает «навес» (`assets/engine/shaders/render/lib/surfaceWeather.glsl:L38-L54`). Без включённого окружения (`environmentEnabled()`) функция только применяет `InstanceVariation.rgb` и выходит (`assets/engine/shaders/render/lib/surfaceWeather.glsl:L55-L57`).

Тот же файл содержит `surfaceCoverage(uv)`: дизеринговый LOD-fade по `InstanceVariation.w`, маски лезвий/лепестков травы и шелл-дискард меха (`assets/engine/shaders/render/lib/surfaceWeather.glsl:L16-L30`).

### 6.11 GPU material table и GPU geometry pool

Для обычных (non-layered, opaque) мешей `GpuScene` рисует indirect-ом, а на DX12 при включённой опции материалы читаются **не из `data_UBO`**, а из общей таблицы. `GpuSceneMaterials` держит два pass-материала, клонированных от G-buffer: `#gpu-material-table` (шейдер `gbufferGpuMaterials.shader`) и `#gpu-geometry-pool` (`gbufferGpuGeometry.shader`: тот же фрагментный шейдер, вершинный читает `InstancePoolIndex`); оба в режиме `"BindingMode": "Bindless"` (`src/engine/renderModule/gpuSceneMaterials.cpp:L28-L58`, `assets/engine/shaders/render/portable/gbufferGpuMaterials.shader:L1-L7`, `assets/engine/shaders/render/portable/gbufferGpuGeometry.shader:L1-L7`).

`update` обходит инстансы снапшота и для каждого подходящего материала собирает 64-байтную строку `Row { Albedo, UvTransform, Surface(metallic, roughness), Textures(albedoIdx, normalIdx, useNormal) }` (`src/engine/renderModule/gpuSceneMaterials.h:L21-L27`, `src/engine/renderModule/gpuSceneMaterials.cpp:L85-L127`). Берутся только opaque-материалы без слоёв, blending и деформации; материал с иным представлением uniform-а (`bad_variant_access`) и не-2D текстурой остаётся на обычном draw (`src/engine/renderModule/gpuSceneMaterials.cpp:L100-L126`). Текстуры регистрируются как bindless-слоты, слот 0 - fallback-текстура (`src/engine/renderModule/gpuSceneMaterials.cpp:L150-L156`); при переполнении таблицы материал тоже остаётся на обычном draw (`src/engine/renderModule/gpuSceneMaterials.cpp:L162-L176`). Результат - карта «материал -> индекс строки», строки лежат в `engine_GpuMaterials` (`binding=61`), текстуры - в `engine_GpuMaterialTextures[128]` (`binding=62`) (`assets/engine/shaders/render/portable/gbufferShared.frag.glsl:L12-L24`). Compute-проход культинга (вариант `MaterialCull`/`GeometryCull`) пишет компактированные индексы строк в SSBO `engine_GpuMaterialIds` (`binding=60`) по одному на видимый инстанс (`src/engine/renderModule/gpuScene.cpp:L375-L395`), вершинный шейдер передаёт индекс во фрагментный как `flat uint GpuMaterialId` (`assets/engine/shaders/render/portable/gbufferShared.vert.glsl:L26-L29`), а выборка текстуры идёт через `nonuniformEXT` (`assets/engine/shaders/render/portable/gbufferShared.frag.glsl:L30-L45`).

В `drawDrawable` признак `gpuMaterialDraw = indirect && indirect->MaterialIds` подменяет pass-материал на `mGpuSceneMaterials->pass(PooledGeometry)`, пропускает копирование uniform-ов и привязывает SSBO через `GpuSceneMaterials::bind` (`src/engine/renderModule/gameRenderer.cpp:L378-L383`, `src/engine/renderModule/gameRenderer.cpp:L480-L483`, `src/engine/renderModule/gpuSceneMaterials.cpp:L213-L216`). Привязки проверяются рефлексией (`resolveBindings`, `loadGeometryPass`): несовместимый номер/тип биндинга или ёмкость bindless-таблицы - исключение при загрузке (`src/engine/renderModule/gpuSceneMaterials.cpp:L42-L83`). Таблица создаётся только на DirectX 12, при `Execution.GpuMaterialTable = true` и bindless-возможностях драйвера (sampled textures, storage buffers, non-uniform indexing, `maxSampledTextures >= 128`); пул геометрии добавляется при `Execution.GpuGeometryPool` (`src/engine/renderModule/gameRenderer.cpp:L1808-L1827`). Ни один пайплайн в `assets/` и `assets_packs/` эти флаги сейчас не включает. Использование таблицы в кадре возможно, только когда у стадии нет собственных `Uniforms` и её шейдер - `OrdinaryGeometryShader`; при исключении в `update` рендерер печатает `GPU_SCENE_MATERIAL_FALLBACK` и навсегда отключает таблицу (`src/engine/renderModule/gameRenderer.cpp:L784-L801`).

!!! info "Вывод"
    GPU material table - это урезанный материал: альбедо, нормаль, metallic/roughness и UV-трансформ. Всё, что не помещается в `Row` (эмиссия, layered, деформации, blendable), обязано оставаться на CPU-пути - именно это и проверяют `IsOrdinaryGpuMesh` и фильтр в `update`.

## 7. Конфигурация

| Ключ / опция | Где | Эффект |
|---|---|---|
| `ShaderPath`, `IsDeferred`, `GpuInstances`, `Blendable`, `DepthFunc`, ... | `.mat` | `src/engine/renderModule/backends/interface/resourceStruct.h:L444-L463` |
| `##parent` | `.mat`, `.shader` | наследование JSON (см. json-patch-inheritance (`wiki/concepts/json-patch-inheritance.md`)) |
| `PbrLayers`, `Emissive`, `Deformation` | `.mat` | типизированные блоки, валидируются при загрузке |
| `SupportsPbrLayers`, `PbrLayerVariant` | `.shader` | включает вставку `IKIGAI_PBR_LAYER_COUNT`; вариант для pass-материалов |
| `OverrideMaterial`, `Uniforms`, `BufferLinks`, `BufferOverrides` | стадия пайплайна | см. [pipeline-json](pipeline-json.md) |
| `BindingMode: Bindless`, `BindlessCapacity` (по умолчанию 64) | `.shader` | bindless-таблица текстур (используется GPU material table) |
| `USE_GPU_DRIVEN` (CMake, ON) | `cmake/windows/CMakeLists.txt:L16` | определяет `IKIGAI_USE_GPU_DRIVEN` (`cmake/windows/CMakeLists.txt:L223-L224`) и компилирует GPU-путь инстансинга и таблицы материалов (при Vulkan/DX12) |

## 8. Ограничения и типичные ошибки

- **Опечатка в имени uniform-а в `.mat`** для нелейерного шейдера не ловится валидатором: значение просто не будет найдено рефлексией (вывод из раннего возврата `pbrMaterial.cpp:L83-L85`).
- **Больше 3 слоёв** - исключение при загрузке (`src/engine/renderModule/materials/pbrMaterialDescriptor.cpp:L66-L68`). Слои нельзя «наращивать» динамически: число слоёв - часть компиляции шейдера.
- **Превышен бюджет сэмплеров** - `Layered PBR exceeds fragment texture budget` (`src/engine/renderModule/materials/pbrMaterial.cpp:L168-L170`).
- **Свой `pbr_*` ключ** в `Uniforms` layered-материала запрещён (`src/engine/renderModule/materials/pbrMaterial.cpp:L61-L64`).
- **Pass-материал без `PbrLayerVariant`** при layered-объекте - `runtime_error` в первом же кадре (`src/engine/renderModule/gameRenderer.cpp:L390-L392`).
- **Пользовательский шейдер без `engine_InstanceTransforms`** будет рисоваться CPU-развёрткой инстансов, а не GPU-пакетом (`src/engine/renderModule/gameRenderer.cpp:L440-L451`).
- **Per-draw UBO.** `engine_Frame` перезаписывается на каждый draw (`src/engine/renderModule/gameRenderer.cpp:L575-L587`), поэтому CPU-стоимость растёт с числом draw-ов.

## 9. Связанные уроки курса

- PBR и BRDF: [c3-shading/pbr](../../course/c3-shading/pbr.md)
- Deferred и G-buffer: [c3-shading/deferred](../../course/c3-shading/deferred.md)
- Descriptors / bindless: [c2-gpu/descriptors-bindless](../../course/c2-gpu/descriptors-bindless.md)
- Компиляция шейдеров: [c2-gpu/spirv-cross-compilation](../../course/c2-gpu/spirv-cross-compilation.md)
