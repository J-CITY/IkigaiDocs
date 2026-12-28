---
type: entity
title: AudioManagerAL (SoLoud)
tags: [gameplay]
created: 2026-11-08
updated: 2026-12-26
sources: [raw/research/09-ai-audio-network-editor-ui.md]
verified_at: ebeca4c9
---

# AudioManagerAL

Справочник `handbook/engine/gameplay/audio.md`. Связано с [[script-runtime]], [[component-catalog]] и [[audio-streaming]].

## Факты

- `AudioManagerAL` владеет SoLoud и кэшами слабых ссылок. Ключ клипа включает поколение VFS, путь и наличие фильтра окклюзии. Лимит 256 записей на категорию. `src/engine/audioModule/audioManager.h:L70-L82`, `src/engine/audioModule/audioManager.cpp:L35-L63`, `src/engine/audioModule/audioManager.cpp:L80-L115`.
- `SoundConfig` задаёт тип клипа, маршрут, затухание и ограничения событий. `SoundResource` хранит голос и разделяемый клип. `src/engine/audioModule/audioSource.h:L14-L47`, `src/engine/audioModule/audioSource.h:L70-L121`.
- `AudioComponent` готовит собственный голос из общего ресурса. `STOP` прекращает воспроизведение, отключение компонента приостанавливает активный голос. `src/engine/coreModule/ecs/components/audioComponent.cpp:L32-L80`.
- `AudioSourceLoader` готовит замену при изменении ресурса. При подтверждении транзакции подменяются данные, клип и голос. `src/engine/resourceModule/audioSourceManager.cpp:L123-L151`, `src/engine/audioModule/audioManager.cpp:L322-L359`, `src/engine/audioModule/audioSource.cpp:L58-L65`.
- `AudioEvents` ограничивает эффекты по числу экземпляров и времени между запусками. При 64 эффектах возможна замена голосом с более высоким приоритетом. Музыка использует отдельный режим смены трека. `src/engine/audioModule/audioEvents.cpp:L13-L59`, `src/engine/audioModule/audioEvents.cpp:L88-L118`.
- `AudioSystem` выбирает активного слушателя по приоритету и ID, обновляет позиции и за один кадр проверяет до восьми лучей окклюзии. `src/engine/coreModule/ecs/systems/audioSystem.cpp:L78-L113`, `src/engine/coreModule/ecs/systems/audioSystem.cpp:L179-L238`, `src/engine/coreModule/ecs/systems/audioSystem.cpp:L246-L280`.
- `AudioBlend` сглаживает параметры и перемножает кривые Gain и Pitch. `SpeechPlayer` выбирает позу рта по позиции голоса. `src/engine/audioModule/audioBlend.cpp:L47-L89`, `src/engine/audioModule/speech.cpp:L150-L169`.
- Шины Music, SFX, Dialogue и Ambience реагируют на игровую паузу. Окно Audio mixer показывает счётчики и воспроизводит превью через скриптовый API. `src/engine/audioModule/audioManager.cpp:L138-L174`, `src/engine/editorModule/audioMixerWindow.cpp:L12-L69`.

## История изменений

После c5ac025c введены потоковые клипы, события, шины, синтез речи и модуляция. Исправлены прежние замечания по инверсии X слушателя, пустым голосам, панораме и геттерам пустого компонента. `src/engine/audioModule/audioManager.cpp:L373-L386`, `src/engine/audioModule/audioManager.cpp:L399-L420`, `src/engine/audioModule/audioManager.cpp:L450-L517`, `src/engine/coreModule/ecs/components/audioComponent.cpp:L108-L165`, `src/engine/coreModule/ecs/components/audioComponent.h:L76-L77`.

## Проверка

У автомобиля в `vehicle-proving-ground.json` два слоя. Сравните изменение их громкости с оборотами и нагрузкой. `assets_packs/vehicle/scenes/vehicle-proving-ground.json:L45-L65`, `src/engine/coreModule/ecs/components/vehicleComponent.cpp:L311-L319`.
