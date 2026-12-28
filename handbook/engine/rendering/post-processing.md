---
title: Постобработка (bloom, tonemap, TAA, FXAA, DoF, motion blur, fog)
description: Цепочка постэффектов портативного набора, TAA с Halton-джиттером и историей, HDR-тональная компрессия ACES, необязательные эффекты и их порядок
verified_at: c5ac025c
---

# Постобработка (bloom, tonemap, TAA, FXAA, DoF, motion blur, fog)

## 1. Назначение и границы

Страница продолжает [освещение и тени](lighting-shadows-post.md): от HDR-картинки после `Compose`/`Transparent` до `Present`. Разбираются TAA (джиттер, история, отсечение), bloom, тональная компрессия, FXAA и «необязательные» эффекты (DoF, motion blur, fog, виньетка, зерно и др.). Апскейлеры и frame generation - в E5.12 ([upscaling-framegen](upscaling-framegen.md)); теория HDR и TAA - в уроках курса.

!!! info "Вывод"
    Цепочка собрана из **независимых полноэкранных проходов**, каждый читает одну-две текстуры и пишет в свою цель. «Необязательные» эффекты не удаляются из пайплайна, а выключаются флагом `Enabled: false` и заменяются алиасом текстуры (`Bypass`): выход выключенной стадии просто *становится* её входом.

## 2. Место в архитектуре

```mermaid
flowchart LR
    T["Transparent<br/>(Composed)"] --> V["volumetricLight*"] --> GR["godRays*"] --> DOF["depthOfField*"] --> FOG["fog*"]
    FOG --> TAA["TAA (History)"]
    TAA --> SD["SaveDepth"] --> MB["MotionBlur (Motion)"]
    MB --> BR["BloomExtract (0.5x)"] --> BH["BloomHorizontal"] --> BV["BloomVertical"]
    MB --> TM["Tonemap (Display)"]
    BV --> TM
    TM --> LDR["chromaticAbberation*, colorGrading*, vignette*,<br/>sharpen*, filmGrain*, dilation*, pixelize*,<br/>posterize*, outline*"] --> FX["fxaa*"] --> P["Present"] --> G["GUI"]
```

`*` - стадия с `"Enabled": false` в `assets/engine/renderPipeline/migrated.json`. Включённые по умолчанию: `TAA`, `SaveDepth`, `MotionBlur`, `BloomExtract/Horizontal/Vertical`, `Tonemap`, `Present`, `GUI`. Положение стадий в файле: `volumetricLight` `:L1036`, `godRays` `:L1055`, `depthOfField` `:L1071`, `fog` `:L1087`, `TAA` `:L1103`, `SaveDepth` `:L1121`, `MotionBlur` `:L1132`, `BloomExtract` `:L1147`, `Tonemap` `:L1188`, `fxaa` `:L1339`, `Present` `:L1354`.

!!! info "Вывод"
    Тональная компрессия стоит **после** TAA, motion blur и bloom, то есть эти эффекты работают в линейном HDR. Эффекты после `Tonemap` (grading, vignette, grain и др.) работают уже в display-referred диапазоне `[0,1]`.

## 3. Основные типы

| Тип / файл | Путь:строки | Роль |
|---|---|---|
| `taa.frag.glsl` | `assets/engine/shaders/render/portable/taa.frag.glsl:L1-L2`, `assets/engine/shaders/render/lib/taa.glsl:L53-L200` | Реконструкция и накопление |
| джиттер (Halton / апскейлер) | `src/engine/renderModule/gameRenderer.cpp:L1045-L1063` | Субпиксельный сдвиг проекции |
| `FrameState` | `src/engine/renderModule/gameRenderer.cpp:L1086-L1087` | Флаг валидной истории и дельта джиттера |
| `HistoryReason`, `HistoryEffect` | `src/engine/renderModule/historyValidity.h:L11-L35` | Таблица причин и потребителей истории |
| `bright.frag.glsl`, `blur.frag.glsl` | `assets/engine/shaders/render/portable/bright.frag.glsl:L14`, `assets/engine/shaders/render/portable/blur.frag.glsl:L15-L17` | Bloom |
| `tonemap.frag.glsl` | `assets/engine/shaders/render/portable/tonemap.frag.glsl:L16-L17` | Экспозиция, ACES, gamma |
| `fxaa.frag.glsl` | `assets_packs/post/shaders/render/portable/fxaa.frag.glsl:L14-L21` | Упрощённый FXAA |
| `depthOfField`, `motionBlur`, `fog` | `assets_packs/post/shaders/render/portable/{depthOfField,fog}.frag.glsl`, `assets/engine/shaders/render/portable/motionBlur.frag.glsl` | Эффекты линзы и среды |

## 4. Потоки данных и последовательности вызовов

```mermaid
sequenceDiagram
    participant R as renderScene
    participant J as Jitter
    participant G as Geometry
    participant T as TAA
    participant H as History (ping-pong)
    R->>J: Halton(2,3) от (frame % phases) + 1
    J->>R: projection = jitter * projection
    R->>G: velocity = uv - prevUV - jitterDelta
    G->>T: Velocity, Depth
    T->>H: читает HistoryPrevious, пишет History
    T-->>R: Display через SaveDepth -> MotionBlur -> Bloom -> Tonemap
```

Если активен апскейлер (`upscaleEnabled`), стадии с именами `TAA` и `fxaa` пропускаются и для них выполняется `Bypass` (`src/engine/renderModule/gameRenderer.cpp:L1394-L1411`), а джиттер запрашивается у апскейлера `mUpscaler->jitter(...)` (`src/engine/renderModule/gameRenderer.cpp:L1049-L1054`); что именно он возвращает, зависит от бэкенда (5.1). Если стадия отключена и `Bypass` пуст, цель просто очищается (`src/engine/renderModule/gameRenderer.cpp:L1405-L1416`). Для отключённой стадии `LIGHT_ACCUMULATION` вместо этого выполняются её `InitStages` (`src/engine/renderModule/gameRenderer.cpp:L1398-L1404`).

## 5. Жизненный цикл ключевых объектов

### 5.1 Джиттер и вектор скорости

При внешнем апскейлере последовательность джиттера определяет его реализация.

- **FSR**: последовательность выдаёт сам SDK. Движок спрашивает число фаз (`FFX_API_QUERY_DESC_TYPE_UPSCALE_GETJITTERPHASECOUNT`) и смещение `frame % phases` (`src/engine/renderModule/backends/fsrUpscalerCommon.h:L99-L116`).
- **DLSS**: SDK джиттер не поставляет, движок использует **свой** Halton(2,3) `UpscalerHaltonJitter` (`src/engine/renderModule/backends/interface/upscalerInterface.h:L64-L71`) с числом фаз \( \max(8,\ \lceil 8\,r^2\rceil) \), где \( r \) - отношение ширины дисплея к ширине рендера: для NGX - `src/engine/renderModule/backends/dlssUpscalerCommon.h:L111-L114`, для Streamline - `src/engine/renderModule/backends/streamlineRuntime.cpp:L300-L302` (там фаз `max(8, 8*d.x*d.y/(r.x*r.y))`, по площади).
При включённых `TemporalJitter` и стадии `TAA` без внешнего апскейлера движок берёт \(N=\max(8,\lceil 8r^2\rceil)\) фаз Холтона, где \(r=W_{display}/W_{render}\). При 1920 пикселях на выходе и 1280 на входе \(N=18\). При равных размерах \(N=8\). Для внешнего апскейлера вызывается его `jitter` (`src/engine/renderModule/gameRenderer.cpp:L1045-L1063`).

```cpp
		const float ratio = float(displaySize.x) / renderSize.x;
		mJitter = UpscalerHaltonJitter(mFrameCount, std::max(8u, static_cast<unsigned>(std::ceil(8 * ratio * ratio))));
		auto jitter = MATH::Matrix4f::Identity;
		jitter(0, 3) = mJitter.x * 2 / renderSize.x;
		jitter(1, 3) = (DriverInterface::settings.backend == RenderSettings::Backend::OPENGL ? 2.f : -2.f) * mJitter.y / renderSize.y;
		projection = jitter * projection;
```

Вектор скорости G-buffer вычисляется как `gl_FragCoord.xy/ViewportSize - previousUV - FrameState.zw` (`assets/engine/shaders/render/portable/gbufferShared.frag.glsl:L63-L65`). Вычитание `FrameState.zw = (jitter - previousJitter)/renderSize` (`src/engine/renderModule/gameRenderer.cpp:L1086-L1087`) делает скорость неподвижной камеры нулевой, несмотря на разный джиттер соседних кадров.

### 5.2 TAA

1. `Current` восстанавливается на выходной сетке по окну 3×3. Цвет переводится в YCoCg. Скорость берётся с ближайшей поверхности (`assets/engine/shaders/render/lib/taa.glsl:L53-L99`).
2. При валидной истории проверяются координаты прошлого цвета и глубины. Глубина учитывает разницу джиттеров, цвет уже находится на стабильной сетке (`assets/engine/shaders/render/lib/taa.glsl:L108-L139`).
3. История ограничивается минимумом, максимумом и разбросом значений в окрестности. Вес зависит от скорости и контраста (`assets/engine/shaders/render/lib/taa.glsl:L141-L200`).

В `assets/engine/materials/render/portable/taa.mat:L8-L14` заданы базовый вес 0.85, порог 0.005 и нулевые `Stability` и `Coverage`. Раздельная запись `History` и `DepthHistory` видна в `assets/engine/renderPipeline/migrated.json:L1193-L1220`. Вариант погоды (`assets_packs/weather/shaders/weather/taa.frag.glsl:L1-L3`) подключает отдельный `environmentTaa.glsl`. Пошаговый расчёт есть в [C3.6](../../course/c3-shading/taa.md).

**Сброс истории.** При смене камеры, смене режима относительных координат или расхождении матриц без джиттера больше 2 по одному из элементов движок сигнализирует `CameraCut`. Флаг валидности `Presentation` управляет `FrameState.x` (`src/engine/renderModule/gameRenderer.cpp:L1027-L1043`, `src/engine/renderModule/gameRenderer.cpp:L1068-L1087`, `src/engine/renderModule/historyValidity.h:L11-L29`).

### 5.3 Bloom

1. `BloomExtract` (`bright.mat`, `Threshold = 1.0`, половинное разрешение): \( c' = c\,\max(l - T, 0)/l \), где \( l = \max(c_r, c_g, c_b) \) (`assets/engine/shaders/render/portable/bright.frag.glsl:L14`).
2. `BloomHorizontal` и `BloomVertical` (один и тот же `blur.mat`, направление задаётся `data_UBODirection`): 5-тапный гауссов фильтр на билинейных смещениях:

```glsl
vec3 c=texture(Scene,UV).rgb*0.227027;
c+=(texture(Scene,UV+stepUV*1.384615).rgb+texture(Scene,UV-stepUV*1.384615).rgb)*0.316216;
c+=(texture(Scene,UV+stepUV*3.230769).rgb+texture(Scene,UV-stepUV*3.230769).rgb)*0.070270; Color=vec4(c,1);
```

(`assets/engine/shaders/render/portable/blur.frag.glsl:L15-L17`). Смещения \( 1.3846,\ 3.2308 \) и веса \( 0.3162,\ 0.0703 \) получены слиянием соседних тапов 9-точечного гаусса так, чтобы использовать линейную интерполяцию текстурного блока. Один горизонтальный и один вертикальный проход при `Scale = 0.5`: `Bright`, `BloomX`, `Bloom` в `assets/engine/renderPipeline/migrated.json:L343`, `assets/engine/renderPipeline/migrated.json:L359`, `assets/engine/renderPipeline/migrated.json:L375`.

Источник входа bloom - `Motion` (выход `MotionBlur`), а не `History` (`assets/engine/renderPipeline/migrated.json:L1147-L1187`).

### 5.4 Tonemap

```glsl
void main() { vec3 c=(texture(Scene,UV).rgb+texture(Bloom,UV).rgb*data_UBO.BloomStrength)*data_UBO.Exposure;
c=clamp((c*(2.51*c+0.03))/(c*(2.43*c+0.59)+0.14),0,1); Color=vec4(pow(c,vec3(1/max(data_UBO.Gamma,0.01))),1); }
```

(`assets/engine/shaders/render/portable/tonemap.frag.glsl:L16-L17`). Математика:

\[ c_{hdr} = (S + k\,B)\,E,\qquad c_{ldr} = \operatorname{clamp}\!\left(\frac{c_{hdr}(2.51\,c_{hdr}+0.03)}{c_{hdr}(2.43\,c_{hdr}+0.59)+0.14},\,0,\,1\right)^{1/\gamma} \]

где \( S \) - сцена, \( B \) - bloom, \( k \) - `BloomStrength` (по умолчанию `0.08`), \( E \) - `Exposure` (`1.0`), \( \gamma \) - `Gamma` (`2.2`). Кривая - аппроксимация ACES Нарковича (K. Narkowicz, «ACES Filmic Tone Mapping Curve», 2016, блог). Автоэкспозиции нет: экспозиция - константа материала. Выход пишется в `Display`, и гамма применяется вручную в шейдере (согласовано с ручным `pow(.,2.2)` в G-buffer).

!!! abstract "Теория"
    Линейное освещение + тональная кривая + гамма: см. урок [c3-shading/hdr-post](../../course/c3-shading/hdr-post.md).

### 5.5 FXAA

Упрощённая версия: яркость соседей, диапазон контраста; если `range < max(0.0312, 0.125*m)` - пиксель не меняется; иначе направление перпендикулярно градиенту и усреднение двух выборок `±dir*0.5` (`assets_packs/post/shaders/render/portable/fxaa.frag.glsl:L14-L21`). Полного поиска границ FXAA нет. В `migrated.json` стадия выключена (`assets/engine/renderPipeline/migrated.json:L1339`); при апскейлере принудительно пропускается.

### 5.6 DoF, motion blur, fog

- **DoF** (`assets_packs/post/shaders/render/portable/depthOfField.frag.glsl:L29-L37`): круг нерезкости \( \text{coc} = \operatorname{clamp}(|z - z_f| / \Delta_f, 0, 1) \) по линейной view-глубине (для неба - `CameraParams.y`, т. е. far), 12 выборок по золотой спирали в радиусе `Radius*coc` пикселей. Умолчания: `FocusDistance = 7`, `FocusRange = 4`, `Radius = 5`.
- **Motion blur** (`assets/engine/shaders/render/portable/motionBlur.frag.glsl:L29-L33`): 12 выборок по `Velocity * Strength` в диапазоне `[-0.5, +0.5]` вокруг пикселя, среднее по попавшим на экран (`Strength = 0.5`). Скорость берётся без отдельной нормализации по времени кадра.
- **Fog** (`assets_packs/post/shaders/render/portable/fog.frag.glsl:L29-L32`): \( a = 1 - e^{-\rho \max(d - d_0, 0)} \), `mix(scene, FogColor, a)`; \( d \) - расстояние от камеры (для неба - far). `FogColor = (0.25, 0.3, 0.35)`, `Density = 0.01`, `Start = 10`.

### 5.7 Прочие эффекты

В `assets_packs/post/shaders/render/portable/` есть `chromaticAbberation`, `colorGrading`, `filmGrain`, `vignette`, `posterize`, `pixelize`, `sharpen`, `dilation`, `outline`. Часть параметров зашита в шейдер: `sharpen` - `amount = 0.3` (`assets_packs/post/shaders/render/portable/sharpen.frag.glsl:L10`), `filmGrain` - `amount = 0.1` (`assets_packs/post/shaders/render/portable/filmGrain.frag.glsl:L24`), `posterize` - `levels = 6.0` (`assets_packs/post/shaders/render/portable/posterize.frag.glsl:L11`). `colorGrading` - матрица каналов `ChannelR/G/B` с клэмпом сверху (`assets_packs/post/shaders/render/portable/colorGrading.frag.glsl:L14-L19`); `outline` - Собель-подобный контур по глубине и нормалям (`assets_packs/post/shaders/render/portable/outline.frag.glsl:L17-L21`).

Виньетка использует `Intensity`, `Radius`, `Softness`, `Roundness` и цвет. Вызов `applyVignette` в `main` есть, альфа сохраняется (`assets_packs/post/shaders/render/portable/vignette.frag.glsl:L4-L20`).

!!! warning "Не подтверждено"
    `pixelize` и `posterize` читают `positionTexture` (`assets_packs/post/shaders/render/portable/posterize.frag.glsl:L16`), и в просмотренных стадиях `migrated.json` текстуры с таким именем не найдено; что подставляется вместо неё, не прослежено (оба эффекта по умолчанию выключены).

В `post-volumes.json` работают `ExposureMeter`, `ExposureHistogram` и `AutoExposure`. `Tonemap` читает `ExposureHistory` (`assets_packs/post/renderPipeline/post-volumes.json:L128-L182`). См. [разбор гистограммы и адаптации](../../course/c3-shading/auto-exposure.md).

## 6. Практические примеры

Включить эффект - значит снять `"Enabled": false` в стадии JSON и убедиться, что стоящая за ней цепочка `Bypass` сохраняет связность. Структура выключенной стадии (из `assets/engine/renderPipeline/migrated.json:L1087-L1101`):

```json
{
  "Name": "fog",
  "Draw": "QUAD",
  "Material": "/materials/render/portable/fog.mat",
  "FrameBuffer": "Optional_fog",
  "Uniforms": { "Scene": "Optional_depthOfField", "Depth": "Depth" },
  "Enabled": false,
  "Bypass": { "Optional_fog": "Optional_depthOfField" }
}
```

Следующая стадия (`TAA`) читает `Current: "Optional_fog"` - и независимо от того, включён `fog` или нет, получает корректный вход: при `Enabled = false` рендерер выполняет `mTextures.at("Optional_fog") = mTextures.at("Optional_depthOfField")` (`src/engine/renderModule/gameRenderer.cpp:L1017-L1019`).

Параметры эффекта меняются в `.mat` (например, `tonemap.mat`: `data_UBOBloomStrength`, `data_UBOExposure`, `data_UBOGamma`) или через переопределение `Uniforms` в стадии, как это сделано для направления блюра: `"data_UBODirection": {"X": 1.0, "Y": 0.0}` (`assets/engine/renderPipeline/migrated.json:L1160-L1171`).

## 7. Конфигурация

| Параметр | Где | Умолчание |
|---|---|---|
| `TemporalJitter` | пайплайн | `true` (`assets/engine/renderPipeline/migrated.json:L3`) |
| `HistoryWeight` / `DepthThreshold` | `taa.mat` | `0.85` / `0.005` (верхний предел веса зашит: `0.95`) |
| `Threshold` | `bright.mat` | `1.0` |
| `BloomStrength` / `Exposure` / `Gamma` | `tonemap.mat` | `0.08` / `1.0` / `2.2` |
| `Strength` | `motionBlur.mat` | `0.5` |
| `FocusDistance` / `FocusRange` / `Radius` | `depthOfField.mat` | `7` / `4` / `5` |
| `Enabled`, `Bypass` | стадия | см. п. 6 |

## 8. Ограничения и типичные ошибки

- **Переименование стадий** `TAA`/`fxaa` ломает логику джиттера и пропуска при апскейлере (`src/engine/renderModule/gameRenderer.cpp:L699-L700`, `src/engine/renderModule/gameRenderer.cpp:L1009`).
- Наличие настроек объёма само по себе не включает адаптацию. В графе нужны стадии измерения и материал, который прочитает их результат (`src/engine/renderModule/renderGraph/postProcessBindings.cpp:L7-L16`).
- **Порядок эффектов** фиксирован JSON-списком; `SaveDepth` должен стоять после `TAA`, иначе `PreviousDepth` отстанет.
- **Bloom** берёт вход после motion blur, а не до TAA: при выключенном motion blur это `History` через `Bypass { "Motion": "History" }` (`assets/engine/renderPipeline/migrated.json:L1132-L1146`).
- **FXAA и TAA** одновременно не используются: FXAA - выключен, TAA - включён по умолчанию.
- **HDR TAA** без тональной предкомпрессии (см. п. 5.2).

## 9. Связанные уроки курса

- [c3-shading/taa](../../course/c3-shading/taa.md) - TAA, джиттер, отсечение истории
- [c3-shading/hdr-post](../../course/c3-shading/hdr-post.md) - HDR, bloom, тональная компрессия
- [c3-shading/deferred](../../course/c3-shading/deferred.md) - откуда берутся Velocity/Depth
- Страница-партнёр: [lighting-shadows-post](lighting-shadows-post.md); вики: deferred-lighting (`wiki/entities/deferred-lighting.md`)
