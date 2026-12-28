---
type: concept
title: Потоковое декодирование аудио
tags: [gameplay]
created: 2026-12-26
updated: 2026-12-26
sources: []
verified_at: ebeca4c9
---

# Потоковое декодирование аудио

Связано с [[audio-manager]]. См. `handbook/engine/gameplay/audio.md`.

## Факты

- `SOUND` использует `SoLoud::Wav`. `MUSIC` и `BACKGROUND` открывают поток. При отсутствии произвольного доступа исходные байты удерживаются в памяти. `src/engine/audioModule/audioManager.cpp:L41-L63`, `src/engine/coreModule/core/core.cpp:L151-L170`, `src/engine/audioModule/audioStream.cpp:L247-L258`.
- `StreamClip` открывает декодер для чтения параметров, каждый голос получает отдельный декодер. `src/engine/audioModule/audioStream.cpp:L225-L242`.
- `DecoderFile` читает окна по 32 КиБ. Поддерживаются WAV, Ogg Vorbis, FLAC и MP3. `src/engine/audioModule/audioStreamDecoder.cpp:L18-L67`, `src/engine/audioModule/audioStreamDecoder.cpp:L113-L165`.
- `StreamQueue` синхронно готовит первый блок. При длине менее 4096 кадров он обслуживает все повторы. Иначе очередь содержит четыре блока. Производитель публикует готовый блок через `release`, потребитель читает счётчик через `acquire`. `src/engine/audioModule/audioStream.cpp:L15-L16`, `src/engine/audioModule/audioStream.cpp:L36-L53`, `src/engine/audioModule/audioStream.cpp:L59-L95`.
- На однопоточном Web потребитель сам вызывает `produce`. В остальных сборках данные готовит общий рабочий поток. При задержке ввода голос выдаёт тишину до поступления данных. При ошибке декодирования повтор отключается. `src/engine/audioModule/audioStream.cpp:L83-L95`, `src/engine/audioModule/audioStream.cpp:L105-L174`, `src/engine/audioModule/audioStream.cpp:L179-L216`.

## Вывод

Четыре блока стерео с 32-битными отсчётами занимают 128 КиБ на голос. При 48 кГц это около 341 мс звука. Размер очереди ограничивает объём готового PCM. При отсутствии диапазонного чтения в памяти дополнительно остаётся исходный файл.
