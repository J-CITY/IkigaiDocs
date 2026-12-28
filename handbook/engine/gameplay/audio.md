---
title: Аудио - AudioManagerAL на SoLoud
description: Кэш клипов, потоковое чтение, голоса и шины, пространственный звук, события, смешивание слоёв и синтез речи
verified_at: ebeca4c9
---

# Аудио на SoLoud

## 1. Назначение и границы

`AudioManagerAL` инициализирует SoLoud и управляет голосами. `Core` регистрирует также прежний класс `AudioManager` с пустыми методами. Для воспроизведения используйте `AudioManagerAL::GetInstance()`. `src/engine/audioModule/audioManager.h:L35-L82`, `src/engine/audioModule/audioManager.cpp:L13-L31`, `src/engine/coreModule/core/core.cpp:L426-L427`, `src/engine/coreModule/core/core.cpp:L496-L497`.

**Клип** содержит источник аудиоданных. **Голос** хранит состояние одного воспроизведения, включая позицию, громкость и идентификатор SoLoud. **Шина** объединяет голоса для общего управления. Событие получает собственный ID для остановки через скрипт. `src/engine/audioModule/audioSource.h:L95-L121`, `src/engine/audioModule/audioEvents.cpp:L47-L78`, `src/engine/audioModule/audioManager.cpp:L118-L150`.

## 2. Место в архитектуре

```mermaid
flowchart TD
    VFS["VFS · ClipByteSource"] --> Load["AudioSourceLoader"]
    Load --> Clip["Общий клип"]
    Clip --> AC["AudioComponent"]
    Clip --> AE["AudioEvents"]
    Blend["AudioBlendComponent"] --> AC
    Script["Lua / IkigaiScript"] --> AE
    Speech["SpeechComponent"] --> Voice["Голос"]
    AC --> Voice
    AE --> Voice
    Spatial["AudioSystem · LateUpdate"] --> Voice
    Voice --> Bus["Шина SoLoud"]
    Bus --> Master["Master"]
```

`Core` передаёт аудио доступ к VFS через функции чтения файла и диапазона. Регистрация трёх ECS-систем происходит в `registerAudioSystems`. При выгрузке сцены очищаются события. `src/engine/coreModule/core/core.cpp:L151-L170`, `src/engine/coreModule/core/core.cpp:L444`, `src/engine/coreModule/core/core.cpp:L474`, `src/engine/coreModule/ecs/systems/audioSystem.cpp:L290-L296`.

## 3. Основные типы

| Тип | Назначение |
|---|---|
| `SoundConfig` | Настройки загрузки, маршрута, пространственного звука и лимитов. `src/engine/audioModule/audioSource.h:L14-L47` |
| `SoundResource` | Клип, голос и текущая модуляция. `src/engine/audioModule/audioSource.h:L95-L121` |
| `AudioSourceLoader` | Загружает дескриптор или файл по виртуальному пути. `src/engine/resourceModule/audioSourceManager.cpp:L44-L86` |
| `AudioComponent` | Управляет голосом объекта. `src/engine/coreModule/ecs/components/audioComponent.cpp:L32-L107` |
| `AudioEvents` | Однократные звуки, речь, музыка и остановка по ID. `src/engine/audioModule/audioEvents.cpp:L61-L151` |
| `AudioBlend` | Параметры, кривые громкости и скорости слоёв. `src/engine/audioModule/audioBlend.cpp:L9-L89` |
| `SpeechClip`, `SpeechPlayer` | Синтез и выбор позы рта по времени голоса. `src/engine/audioModule/speech.cpp:L93-L169` |
| `ReverbZoneComponent` | Доля реверберации внутри зоны. `src/engine/coreModule/ecs/components/reverbZoneComponent.cpp:L10-L20` |

## 4. Потоки данных и последовательности вызовов

### 4.1 Загрузка и кэш

Путь с расширением `.sound` выбирает дескриптор. Для обычного файла загрузчик готовит `SOUND` в состоянии `STOP`. Асинхронный вариант читает конфигурацию, ждёт следующий кадр, готовит ресурс и подписывается на изменение дескриптора и аудиофайла. `src/engine/resourceModule/audioSourceManager.cpp:L11-L63`, `src/engine/resourceModule/audioSourceManager.cpp:L66-L83`.

`SOUND` загружает данные целиком через `SoLoud::Wav`. `MUSIC` и `BACKGROUND` используют поток. У двух категорий отдельные кэши слабых ссылок по 256 записей. Ключ включает поколение VFS, нормализованный путь и признак фильтра окклюзии. При заполнении удаляются истёкшие записи. Если места по-прежнему нет, ресурс всё равно получает клип. `src/engine/audioModule/audioManager.cpp:L35-L63`, `src/engine/audioModule/audioManager.cpp:L80-L115`.

### 4.2 Потоковое чтение

`OpenAudioStream` запрашивает диапазоны у VFS. Для источника без поддержки диапазонов клип удерживает все исходные байты в памяти. Декодер читает окна по 32 КиБ и поддерживает WAV, Ogg Vorbis, FLAC и MP3. Для Vorbis действует ограничение размера по `int`. `src/engine/coreModule/core/core.cpp:L151-L170`, `src/engine/audioModule/audioStream.cpp:L225-L258`, `src/engine/audioModule/audioStreamDecoder.cpp:L18-L67`, `src/engine/audioModule/audioStreamDecoder.cpp:L113-L150`.

У каждого голоса свой декодер. Первый блок из 4096 кадров готовится синхронно. Если он неполный, этого блока достаточно для повторов. Иначе выделяются ещё три блока. Общий рабочий поток пополняет очередь. В однопоточной сборке Web при пустой очереди данные готовятся в момент запроса. `src/engine/audioModule/audioStream.cpp:L15-L16`, `src/engine/audioModule/audioStream.cpp:L36-L53`, `src/engine/audioModule/audioStream.cpp:L83-L95`, `src/engine/audioModule/audioStream.cpp:L105-L174`.

При временной нехватке данных микшер заполняет остаток буфера нулями. Ошибка декодера завершает голос и отключает повтор. `src/engine/audioModule/audioStream.cpp:L59-L80`, `src/engine/audioModule/audioStream.cpp:L179-L216`.

!!! info "Вывод"
    Для стерео четыре полных блока занимают 4 × 4096 × 2 × 4 = 131 072 байта PCM на голос. В эту оценку не входят декодер, окно чтения и исходные байты.

### 4.3 Голоса и шины

`addSource` останавливает голос при `STOP`. Если голос уже существует, метод меняет состояние паузы. Для нового голоса `startVoice` выбирает `playBackground`, `play3d` или `play`, задаёт повтор, скорость и пространственные параметры перед снятием паузы. `src/engine/audioModule/audioManager.cpp:L238-L314`.

`Bus=Auto` направляет `SOUND` в SFX, остальные типы в Music. Явный маршрут можно выбрать независимо от типа загрузки. Шины создаются при первом использовании. Master меняет общую громкость. `pauseGame` воздействует на Music, SFX, Dialogue и Ambience. UI и прямой маршрут Master остаются активны. `src/engine/audioModule/audioSource.cpp:L12-L17`, `src/engine/audioModule/audioManager.cpp:L118-L174`.

### 4.4 Пространственный звук

В `LateUpdate` выбирается активный слушатель с трансформом и наибольшим C++-приоритетом. При равенстве выигрывает меньший ID. Вторая система собирает активные 3D-источники. После обеих систем `AudioSystem` обновляет позиции, скорости и эффекты, затем один раз вызывает `updateSpatialAudio`. `src/engine/coreModule/ecs/systems/audioSystem.cpp:L63-L113`, `src/engine/coreModule/ecs/systems/audioSystem.cpp:L119-L154`, `src/engine/coreModule/ecs/systems/audioSystem.cpp:L161-L238`.

Для `Occlusion=true` при доступной 3D-физике проверяются до восьми лучей за кадр по кругу. Значение перекрытия плавно приближается к 0 или 1. При полном перекрытии множитель громкости равен 0,28. Включается низкочастотный фильтр с частотой 1200 Гц. `src/engine/coreModule/ecs/systems/audioSystem.cpp:L246-L280`, `src/engine/audioModule/audioManager.cpp:L228-L236`, `src/engine/audioModule/audioSource.cpp:L30-L32`.

В зоне реверберации `Wet` уменьшается к границе на протяжении `BlendDistance`. При пересечении зон выбирается максимальный приоритет, затем максимальный локальный вклад. Эффект действует на общую шину Ambience. `src/engine/coreModule/ecs/components/reverbZoneComponent.cpp:L13-L20`, `src/engine/coreModule/ecs/systems/audioSystem.cpp:L94-L112`, `src/engine/audioModule/audioManager.cpp:L192-L207`.

### 4.5 События и скрипты

`Audio.Play` создаёт одноразовый голос, `Audio.PlayAt` задаёт координаты. При привязке к объекту позиция читается через слабую ссылку и handle трансформа. Исчезновение объекта прекращает событие. `Audio.Music(path, seconds)` плавно вводит новый трек и гасит предыдущий. `src/engine/coreModule/scripting/audioBindings.cpp:L18-L50`, `src/engine/audioModule/audioEvents.cpp:L61-L78`, `src/engine/audioModule/audioEvents.cpp:L88-L118`, `src/engine/audioModule/audioEvents.cpp:L132-L150`.

| Действие | Lua | IkigaiScript |
|---|---|---|
| Следовать за объектом | `Audio.PlayAttached(self.owner, path)` | `owner.PlayAttached(path)` |
| Установить параметр слоя | `Audio.SetParameter(self.owner, "RPM", 2300)` | `owner.SetAudioParameter("RPM", 2300.0)` |
| Озвучить реплику с мимикой | `Audio.SpeakOn(self.owner, text)` | `owner.Speak(text)` |
| Остановить реплику | `Audio.StopSpeech(self.owner)` | `owner.StopSpeech()` |

В обоих языках доступны `Audio.Speak(text)`, `Audio.Stop(id)`, `Audio.SetBusVolume`, `Audio.MuteBus` и `Audio.PauseGame`. `src/engine/coreModule/scripting/luaGlobalsBinder.cpp:L99-L111`, `src/engine/coreModule/scripting/ikigaiScriptBinder.cpp:L141-L145`, `src/engine/coreModule/scripting/ikigaiScriptBinder.cpp:L304-L317`.

### 4.6 Смешивание слоёв

Пустой `Source` выбирает сам объект. Именованный слой ищет уникального непосредственного потомка с `AudioComponent`. При загрузке проверяются имена, порядок ключей и положительные значения Pitch. `src/engine/coreModule/ecs/components/audioBlendComponent.cpp:L16-L38`, `src/engine/audioModule/audioBlend.cpp:L9-L37`.

При ненулевом `SmoothingSeconds` параметр приближается к цели экспоненциально. Между ключами действует линейная интерполяция, за границами берётся крайнее значение. Кривые одной цели перемножаются. Gain масштабирует громкость, Pitch задаёт относительную скорость. `src/engine/audioModule/audioBlend.cpp:L47-L89`, `src/engine/audioModule/audioManager.cpp:L217-L226`.

### 4.7 Речь

`SpeechClip` преобразует русские буквы в приближённые фонемы Klatt и строит временную шкалу поз рта по элементам синтезатора. `SpeechPlayer` воспроизводит речь на Dialogue и выбирает позу по позиции голоса. Переход ограничен половиной длительности текущего элемента. `src/engine/audioModule/speech.cpp:L13-L50`, `src/engine/audioModule/speech.cpp:L93-L117`, `src/engine/audioModule/speech.cpp:L127-L169`.

`SpeechComponent` при наличии `FacialAnimationComponent` переопределяет веса доступных морфов `Jaw open` и `Lip round`. При остановке переопределения снимаются. Для запуска при старте задайте `Text` и `AutoPlay=true`. `src/engine/coreModule/ecs/components/speechComponent.h:L8-L24`, `src/engine/coreModule/ecs/components/speechComponent.cpp:L18-L68`.

## 5. Жизненный цикл

- `AudioComponent` получает общий клип и создаёт свой голос. После старта воспроизведение зависит от состояния и активности. Отключение ставит голос на паузу, уничтожение останавливает его. `src/engine/coreModule/ecs/components/audioComponent.cpp:L32-L107`.
- При перезагрузке ресурса менеджер готовит замену, затем загрузчик подтверждает обмен. Компонент замечает новый клип в `onUpdate` и сохраняет состояние воспроизведения. `src/engine/resourceModule/audioSourceManager.cpp:L123-L151`, `src/engine/audioModule/audioManager.cpp:L322-L359`, `src/engine/coreModule/ecs/components/audioComponent.cpp:L81-L100`.
- Временный голос уничтожается вместе с событием. Деструктор ресурса останавливает оставшийся голос. `src/engine/audioModule/audioEvents.cpp:L119-L150`, `src/engine/audioModule/audioSource.cpp:L48-L52`.

## 6. Практические примеры

### 6.1 Двигатель автомобиля

Подключите пак `vehicle`, откройте `--scene=scenes/vehicle-proving-ground.json` и запустите симуляцию. Компонент автомобиля передаёт обороты и модуль газа. Две петли используют разные кривые. `src/engine/coreModule/ecs/components/vehicleComponent.cpp:L310-L319`, `assets_packs/vehicle/scenes/vehicle-proving-ground.json:L45-L65`.

!!! info "Вывод"
    При 2300 об/мин обе кривые RPM для Gain дают 0,5. При половине газа кривая Load даёт 0,355. Без пространственных эффектов и изменения шин итоговая громкость холостого хода равна 0,42 × 0,5 = 0,21. Для слоя нагрузки получается 1 × 0,5 × 0,355 = 0,1775. `assets_packs/vehicle/sounds/vehicle/engine-idle.sound:L1-L9`, `assets_packs/vehicle/sounds/vehicle/engine-load.sound:L1-L10`.

### 6.2 Микшер и речь

В окне **Audio mixer** введите `/sounds/vehicle/engine-idle.sound` и нажмите **Preview**. Ожидается однократное воспроизведение даже для зацикленного дескриптора. Проверьте **Mute** на SFX и счётчик событий. `src/engine/editorModule/audioMixerWindow.cpp:L12-L69`, `src/engine/audioModule/audioEvents.cpp:L61-L78`.

С паком `demo_playgrounds` откройте `--scene=scenes/facial-expressions.json`. В панели **Speech synthesis** задайте фразу и нажмите **Speak**. Проверьте мимику и действие **Mute** на Dialogue. `assets_packs/demo_playgrounds/scenes/facial-expressions.json:L173-L174`, `src/engine/editorModule/facialSpeech.cpp:L6`, `src/engine/editorModule/editorRender.cpp:L779`.

## 7. Конфигурация

В массиве `Components` укажите `{"AudioComponentType":"AudioComponent","AudioPath":"/sounds/vehicle/engine-idle.sound"}`. Для автозапуска у дескриптора должен быть `State=PLAY`. `src/engine/coreModule/ecs/components/audioComponent.h:L19-L25`, `src/engine/coreModule/ecs/components/audioComponent.cpp:L49-L80`.

| Поля `.sound` | Значения |
|---|---|
| `Type`, `PathSoundSource` | `SOUND`, `MUSIC` или `BACKGROUND` и виртуальный путь |
| `Volume`, `State`, `Pan`, `Is3D`, `IsLooped` | Базовая громкость, состояние, панорама от −1 до 1, пространственный режим, повтор |
| `Bus`, `InitialGain` | По умолчанию Auto и 1 |
| `Attenuation`, `MinDistance`, `MaxDistance`, `Rolloff`, `Doppler` | По умолчанию Default, 1, 100, 1, 0 |
| `Occlusion`, `MaxInstances`, `Cooldown`, `Priority` | По умолчанию false, 8, 0 секунд, 0 |

Схема и ограничения приведены в `src/engine/audioModule/audioSource.h:L70-L92`, `src/engine/audioModule/audioSource.cpp:L19-L28`.

## 8. Ограничения и типичные ошибки

- Для одноразовых событий действуют `MaxInstances` на путь и `Cooldown`. При 64 эффектах новый голос вытесняет старейший из наименее приоритетных только при строго большем приоритете. Отказ возвращает 0. Музыка исключена из этого лимита. `src/engine/audioModule/audioEvents.cpp:L13-L59`.
- `seekSound` допускает только активный `SOUND`. Для 3D-музыки с `Default` применяется линейное затухание с минимумом 0. `src/engine/audioModule/audioManager.cpp:L276-L297`, `src/engine/audioModule/audioManager.cpp:L525-L534`.
- Ранее описанные проблемы с пустым голосом и панорамой устранены. Сеттеры проверяют состояние, геттеры обрабатывают пустой ресурс, панорама ограничена диапазоном от −1 до 1. `src/engine/audioModule/audioManager.cpp:L399-L420`, `src/engine/audioModule/audioManager.cpp:L450-L517`, `src/engine/coreModule/ecs/components/audioComponent.cpp:L108-L165`, `src/engine/coreModule/ecs/components/audioComponent.h:L76-L77`.

## 9. Связанные уроки курса

- [Встраивание скриптов](../../course/c7-gameplay/script-embedding.md)
- [Скриптинг](scripting.md) · [ECS](../core/ecs.md) · [Менеджеры ресурсов](../resources/resource-managers.md)
