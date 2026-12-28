---
title: Скриншоты - ScreenshotService
description: Конечный автомат захвата кадра (captureModule), чтение пикселей в ScreenshotReadback на стороне рендера, источники запросов (F12, меню, CLI), пути захвата по бэкендам, композит UI и асинхронная эксклюзивная запись PNG
verified_at: c5ac025c
---

# Скриншоты - ScreenshotService

## 1. Назначение и границы

Захват кадра разделён на две части:

- `captureModule` - **чисто CPU-сервис** `CAPTURE::ScreenshotService` (синглтон): принимает запрос, хранит состояние, получает готовый `ScreenshotImage` (8-битный RGBA) и отдаёт кодирование и запись PNG фоновой задаче. Весь модуль - два файла: `src/engine/captureModule/screenshot.h` (93 строки, из них заглушки на `USE_CAPTURE=0`) и `screenshot.cpp` (213 строк); PNG кодируется `stb_image_write` (`src/engine/captureModule/screenshot.cpp:L18-L19`). Модуль **не зависит от рендера**: раньше он сам читал текстуры через `DriverInterface`.
- `renderModule/screenshotReadback.{h,cpp}` - `RENDER::ScreenshotReadback`: держит источник (текстуру сцены и необязательный UI-оверлей), в нужной точке кадра читает пиксели у драйвера, компонует UI и превращает float в `ScreenshotImage`. Экземпляр лежит в `DriverInterface` (`src/engine/renderModule/backends/interface/driverInterface.h:L359-L361`, поле `:L545`).

Модуль опционален: опция CMake `USE_CAPTURE` (ON по умолчанию, `cmake/EngineOptions.cmake:L8`). При `USE_CAPTURE=0` `cmake/EngineFeatures.cmake:L32-L34` исключает из линковки все файлы `captureModule` (то есть `screenshot.cpp`), а заголовок `screenshot.h` подставляет inline-заглушки: `request` и `pending`/`busy` возвращают `false`, `capture`/`fail`/`wait` пусты, `ScreenshotImage::fromFloats` возвращает пустой образ (`src/engine/captureModule/screenshot.h:L10-L12`, `:L19-L29`, `:L64-L91`). Места вызова (F12, меню, CLI, драйверы) компилируются без `#if`; в такой сборке F12 и меню ничего не делают, а `--screenshot` завершается ошибкой `Cannot request screenshot` (раздел 4.2).

Что не входит: запись видео, скриншоты UI без сцены, tonemapping. Production-API захвата (логирование, профилирование, скриншоты, рисование примитивов) по правилам проекта остаётся в production-коде и не относится к `testModule`.

!!! info "Вывод"
    Сервис намеренно «глупый» по части времени: он не знает, когда готов кадр. Каждый бэкенд сам спрашивает `pending()` в нужной точке кадра и вызывает `ScreenshotReadback::capture`/`captureBackbuffer`, а тот передаёт готовый образ в `ScreenshotService::capture(image)`. Состояние `PENDING` - это «заявка в очереди», а исполнитель - любой код render thread, который первым дойдёт до своей точки. Разделение даёт чистую границу: `captureModule` тестируется без GPU, а знание о форматах текстур и бэкендах остаётся в рендере.

## 2. Место в архитектуре

```mermaid
flowchart TD
    f12["F12<br/>app.cpp"] --> req["ScreenshotService::request"]
    menu["Меню Capture<br/>menuBar.cpp"] --> req
    cli["--screenshot / --screenshot-texture<br/>application.cpp"] --> req
    req --> pend["PENDING"]
    pend --> gl["OpenGL: App::postUpdate -> readback.capture(readBackbufferScreenshot)"]
    pend --> vk["Vulkan: driverVk -> readback.captureBackbuffer"]
    pend --> dx["DX12: driverDx12 -> readback.captureBackbuffer"]
    pend --> tex["gameRenderer: readback.setSource(текстура pipeline)"]
    pend --> fg["frame generation: readback.setSource(Color, UI)"]
    tex --> rb["ScreenshotReadback::capture -> readSource"]
    fg --> rb
    gl --> cap
    vk --> cap
    dx --> cap
    rb --> cap["ScreenshotService::capture(image)"]
    cap --> save["SAVING: std::async(save)"]
    save --> done["SAVED / FAILED<br/>poll: SCREENSHOT_SAVED / SCREENSHOT_ERROR"]
```

## 3. Основные типы

| Тип / функция | Файл:строки | Роль |
|---|---|---|
| `ScreenshotImage` | `src/engine/captureModule/screenshot.h:L15-L30` | 8-битный RGBA-буфер, `rgbaSize`, `fromFloats` |
| `ScreenshotService` | `src/engine/captureModule/screenshot.h:L34-L92` (при `USE_CAPTURE` - `:L42-L63`, заглушки - `:L64-L91`) | Синглтон, состояние `mResult`, имя текстуры, `std::future<Result>` |
| `State` | `src/engine/captureModule/screenshot.h:L36` | `IDLE`, `PENDING`, `SAVING`, `SAVED`, `FAILED` |
| `ScreenshotService::request` | `src/engine/captureModule/screenshot.cpp:L170-L184` | Постановка заявки |
| `ScreenshotService::capture` | `src/engine/captureModule/screenshot.cpp:L190-L204` | Приём готового `ScreenshotImage` и запуск записи |
| `ScreenshotService::fail` | `src/engine/captureModule/screenshot.cpp:L185-L189` | Перевод в `FAILED` |
| `ScreenshotImage::rgbaSize` | `src/engine/captureModule/screenshot.cpp:L116-L122` | Размер буфера с защитой от переполнения |
| `ScreenshotImage::fromFloats` | `src/engine/captureModule/screenshot.cpp:L124-L138` | float -> 8 бит, flipY, BGRA |
| `save`, `writeExclusive` | `src/engine/captureModule/screenshot.cpp:L43-L113` | Кодирование и эксклюзивная запись |
| `ScreenshotService::poll` | `src/engine/captureModule/screenshot.cpp:L147-L161` | Приём результата writer и вывод строк |
| `ScreenshotService::wait` | `src/engine/captureModule/screenshot.cpp:L205-L212` | Синхронное ожидание при завершении |
| `ScreenshotReadback` | `src/engine/renderModule/screenshotReadback.h:L16-L28` | Источник/оверлей и точка чтения у драйвера |
| `readSource` | `src/engine/renderModule/screenshotReadback.cpp:L11-L32` | Чтение текстуры, композит UI, конвертация |
| `ScreenshotReadback::capture`, `captureBackbuffer` | `src/engine/renderModule/screenshotReadback.cpp:L56-L86` | Выбор источника и передача образа сервису |
| `DriverGl::readBackbufferScreenshot` | `src/engine/renderModule/backends/gl/driverGl.cpp:L343-L386` | `glReadPixels` из `GL_BACK` для OpenGL |

## 4. Потоки данных и последовательности вызовов

### 4.1 Конечный автомат

```mermaid
stateDiagram-v2
    [*] --> IDLE
    IDLE --> PENDING: request() ok
    SAVED --> PENDING: request() ok
    FAILED --> PENDING: request() ok
    PENDING --> SAVING: capture(image)
    PENDING --> FAILED: fail()
    SAVING --> SAVED: writer ok (poll)
    SAVING --> FAILED: writer error (poll)
```

- `request(path, texture)`: если `busy()` (то есть `PENDING` или `SAVING`) - возвращает `false` (`src/engine/captureModule/screenshot.cpp:L166-L172`). Иначе берёт указанный путь или `automaticPath()`, требует расширение `.png`, записывает `mResult = { PENDING, absolute(path), {} }` и запоминает имя текстуры (`:L173-L179`). Любое исключение переводит в `FAILED` и возвращает `false` (`:L180-L183`). Сброса источников здесь больше нет: они живут в `ScreenshotReadback`.
- `automaticPath()`: `screenshots/screenshot_YYYYMMDD_HHMMSS_<мс>_<seq>.png` с локальным временем и статическим счётчиком `seq` (`:L28-L42`).
- `capture(image)` вызывается драйвером/`ScreenshotReadback` с **уже готовым** образом и сразу выходит, если заявка не `PENDING` (`:L190-L193`). Затем состояние `SAVING`, запись уходит в `std::async(std::launch::async, save, ...)` (`:L195-L199`). На Emscripten `save` выполняется синхронно (`:L196-L198`).
- `poll()` вызывается из `status()` и `busy()` (`:L147-L169`). Если future готов, результат записывается в `mResult`; для `SAVED` в `stdout` печатается `SCREENSHOT_SAVED <путь в UTF-8>`, для ошибки - `SCREENSHOT_ERROR <текст>` в `stderr` (`:L147-L161`).
- `fail(error)` ставит `FAILED` и сразу печатает `SCREENSHOT_ERROR` (`:L185-L189`).
- `wait()` блокируется на writer и вызывает `poll`; если заявка всё ещё `PENDING`, превращает её в `FAILED` с текстом `No frame was available for the screenshot` (`:L205-L212`).

### 4.2 Источники запросов

1. **F12.** В `App::runMainLoop` каждый кадр вызывается `ScreenshotService::Get().status()` (это же и `poll`), затем при `USE_SDL || OCULUS` проверяется нажатие `KEY_F12` и вызывается `request()` без аргументов (`src/engine/coreModule/core/app.cpp:L132-L138`).
2. **Меню.** Пункт `Capture -> Save screenshot` с подсказкой F12, неактивный при `busy()`; под ним строки статуса «Waiting for frame...», «Saving PNG...», «Saved: путь», «Screenshot failed: ...» (`src/engine/editorModule/menuBar.cpp:L14-L30`). Модуль редактора компилируется только при `USE_EDITOR`.
3. **CLI.** Опции `--screenshot` и `--screenshot-texture` (`src/engine/coreModule/core/application.cpp:L37-L38`). После запуска асинхронной загрузки сцены `RunApplication` вызывает `request(path, texture)` и при отказе бросает `Cannot request screenshot` (`:L146-L149`).
4. Завершение: `Core::~Core` сначала сбрасывает источники `driver->screenshotReadback().reset()`, затем зовёт `ScreenshotService::Get().wait()` до остановки рендера (`src/engine/coreModule/core/core.cpp:L520-L523`), чтобы не потерять файл при закрытии сразу после запроса и не держать GPU-текстуры дольше драйвера.

### 4.3 Пути захвата по бэкендам

Все пути выполняются на render thread (контракт зафиксирован комментарием `src/engine/captureModule/screenshot.h:L32-L33`).

| Путь | Где | Что делает |
|---|---|---|
| OpenGL, окно | `src/engine/coreModule/core/app.cpp:L333-L344`, `src/engine/renderModule/backends/gl/driverGl.cpp:L343-L386` | В лямбде `window->draw` из `App::postUpdate`, после отрисовки ImGui и если окно не свёрнуто (`SDL_WINDOW_MINIMIZED`), вызывается `readback.capture(driver, readBackbufferScreenshot)`; та читает `GL_BACK` через `glReadPixels`, сохраняет/восстанавливает pixel-pack состояние, переворачивает строки по Y, альфу ставит 255. Раньше это жило в `window.cpp` |
| OpenGL ES | `src/engine/coreModule/core/app.cpp:L345-L348` | `readback.fail("Window screenshots require desktop OpenGL")` |
| Vulkan | `src/engine/renderModule/backends/vk/driverVk.cpp:L3165-L3173` | После `end()` и отрисовки ImGui: если `pending()` и (имя текстуры пусто или есть источник) - `readback.captureBackbuffer` для первой текстуры framebuffer текущего кадра; `bgra` определяется форматом поверхности `B8G8R8A8` |
| DX12 | `src/engine/renderModule/backends/dx12/driverDx12.cpp:L1275-L1282` | То же условие; сначала `waitForPresentedFrame()` (диагностическое чтение идёт по отдельной очереди), затем `captureBackbuffer` |
| Текстура pipeline | `src/engine/renderModule/gameRenderer.cpp:L1533-L1551` | Если `pending()` и задано имя: ищет в `mRenderPipeline->mTextures`; неизвестное имя -> `readback.fail("Unknown screenshot texture: ...")`; при включённом render graph текстура должна быть в `Graph.Exports` или иметь `History`, иначе `fail("... is not exported by the render graph")`; иначе `readback.setSource(texture)` |
| Frame generation | `src/engine/renderModule/gameRenderer.cpp:L1280-L1284` | Если имя не задано, frame generation активна и сама компонует UI (`composesUI()`): `readback.setSource(f.Color, f.UI)` |
| Нет отрисованной сцены | `src/engine/renderModule/gameRenderer.cpp:L281-L284` | Если сцену рисовать нечем, а запрошена именованная текстура - `fail("Screenshot pipeline texture was not produced: ...")` |
| Смена сцены | `src/engine/renderModule/gameRenderer.cpp:L302` | `readback.reset()` - сброс источников |

`ScreenshotReadback::capture` не делает ничего, пока имя текстуры задано, а источник ещё не пришёл (именованная текстура приходит с первого кадра сцены после загрузочных кадров), иначе берёт источник или вызывает `readBackbuffer`, сбрасывает источники и передаёт образ сервису; любое исключение даёт `fail` (`src/engine/renderModule/screenshotReadback.cpp:L56-L79`).

!!! warning "Не подтверждено"
    Для Metal и для варианта OpenGL ES/WebGL захват отдельно не прослежен. Видно только, что для ES выставляется ошибка (`app.cpp:L345-L348`), а вызовы `captureBackbuffer` найдены только в Vulkan и DX12 (поиск по `screenshotReadback` в `src/`).

### 4.4 `readSource`: композит UI и конвертация

`readSource` (`src/engine/renderModule/screenshotReadback.cpp:L11-L32`) читает float-пиксели `driver.readTexture(source, 0, 0)`. Если задан оверлей, проверяет совпадение размеров и для каждого пикселя считает

\[
\mathbf{c}_{out} = \mathbf{c}_{ui} + \mathbf{c}_{scene}\,(1 - \alpha_{ui})
\]

где \(\mathbf{c}_{ui}\) - RGB оверлея (уже умноженный на альфу), \(\alpha_{ui}\) - его альфа, \(\mathbf{c}_{scene}\) - RGB сцены. Это композит **premultiplied alpha** (`:L24-L28`). Альфа выходного кадра не вычисляется.

!!! abstract "Теория"
    Оператор «over» для premultiplied alpha: \(C_o = C_a + C_b(1-\alpha_a)\), Porter T., Duff T., «Compositing Digital Images», SIGGRAPH 1984. Здесь UI - верхний слой \(a\), сцена - нижний \(b\).

`fromFloats` (`src/engine/captureModule/screenshot.cpp:L124-L138`) для каждого пикселя: берёт строку из буфера (с `flipY` читает снизу), при `bgra` меняет каналы R и B местами, переводит float в байт, **принудительно** выставляет альфу 255 (комментарий: скриншоты окна непрозрачны). `byte()` проверяет конечность значения (иначе бросает исключение `Non-finite screenshot pixels`) и зажимает в `[0, 1]` перед умножением на 255 с округлением (`:L23-L27`).

В `readSource` параметр `flipY` равен `backend == OPENGL`, а `bgra` - формат текстуры `BGRA_INT` (`src/engine/renderModule/screenshotReadback.cpp:L30-L31`). В `captureBackbuffer` `flipY = false`, `bgra` задаёт драйвер (`:L81-L86`).

!!! info "Вывод"
    HDR-значения > 1 просто обрезаются, tonemapping в сервисе нет. Скриншот текстуры линейного HDR-буфера через `--screenshot-texture` будет ярче/контрастнее, чем итоговое изображение на экране. Проблему экспозиции и тонмаппинга разбирает урок [HDR и постобработка](../../course/c3-shading/hdr-post.md).

### 4.5 Запись: `save` и `writeExclusive`

`save(image, path)` (`src/engine/captureModule/screenshot.cpp:L84-L113`) выполняется в фоновом потоке и работает только с CPU-данными:

1. Проверка размера буфера (`ScreenshotImage::rgbaSize` защищена от переполнения, `:L86-L88`, `:L116-L122`).
2. Кодирование `stbi_write_png_to_func` в `std::vector<uint8_t>` через callback.
3. `create_directories(parent)`.
4. `writeExclusive` (`:L43-L83`): Windows - `CreateFileW(..., CREATE_NEW, ...)`; POSIX - `open(O_WRONLY | O_CREAT | O_EXCL)`. Запись блоками по 1 МиБ; при ошибке записи или закрытия частичный файл удаляется.
5. Результат `SAVED` или `FAILED` с текстом ошибки возвращается через `std::future`.

**Никогда не перезаписывает существующий файл**: повторный запрос с тем же `--screenshot out.png` завершится `FAILED` с сообщением `Cannot create PNG (existing file or unavailable path)`.

### 4.6 Последовательность для F12

```mermaid
sequenceDiagram
    participant A as App::runMainLoop
    participant S as ScreenshotService
    participant D as Driver (VK/DX12)
    participant R as ScreenshotReadback
    participant W as writer thread
    A->>S: status() -> poll()
    A->>S: request() (F12)
    S-->>S: PENDING
    A->>D: render frame, end()
    D->>S: pending()?
    D->>R: captureBackbuffer(backbuffer)
    R->>R: readTexture, fromFloats
    R->>S: capture(image) -> SAVING
    S->>W: std::async(save)
    W-->>S: SAVED (future ready)
    A->>S: status() -> poll() prints SCREENSHOT_SAVED
```

## 5. Жизненный цикл ключевых объектов

- **Сервис** - function-local static (`Get`, `src/engine/captureModule/screenshot.cpp:L139-L142`). Деструктор дожидается writer (`:L143-L146`).
- **Заявка**: одна на экземпляр; новая принимается только в `IDLE`, `SAVED`, `FAILED`.
- **Источники** (`mSource`, `mOverlay`) держит `ScreenshotReadback` внутри драйвера: `shared_ptr` на GPU-текстуры живут только между `setSource` и `capture`/`fail`/`reset` (`src/engine/renderModule/screenshotReadback.cpp:L39-L54`); `setSource` принимает их только при `pending()`. Принудительный `reset()` - при смене сцены и в деструкторе `Core`.
- **Writer** владеет копией пикселей и путём, но не GPU-объектами.

## 6. Практические примеры

Запуск из командной строки с захватом текстуры pipeline (имя текстуры - пример, берётся из `render pipeline` JSON; конкретные имена см. [pipeline-json](../rendering/pipeline-json.md)):

```text
ikigai --scene scenes/scene.json --screenshot out/frame.png --screenshot-texture <имя-текстуры>
```

Ожидаемый вывод при успехе: строка `SCREENSHOT_SAVED <абсолютный путь>` в `stdout`; при ошибке - `SCREENSHOT_ERROR <причина>` в `stderr`. Эти строки предназначены для скриптов-обёрток. `src/engine/captureModule/screenshot.cpp:L154-L159`:

```cpp
if (mResult.state == State::SAVED) {
	const auto utf8 = mResult.path.u8string();
	std::cout << "SCREENSHOT_SAVED " << std::string(utf8.begin(), utf8.end()) << std::endl;
}
else
	std::cerr << "SCREENSHOT_ERROR " << mResult.error << std::endl;
```

## 7. Конфигурация

| Параметр | Значение |
|---|---|
| `--screenshot <path>` | Выходной путь; обязан оканчиваться на `.png`; существующий файл не перезаписывается |
| `--screenshot-texture <name>` | Имя текстуры render pipeline вместо backbuffer |
| F12 | Запрос с автоматическим именем в `screenshots/` относительно рабочей директории |
| Меню `Capture` | То же, что F12 (только `USE_EDITOR`) |
| `USE_CAPTURE` (CMake) | ON; при OFF сервис - заглушка, захват не работает (`cmake/EngineOptions.cmake:L8`, `cmake/EngineFeatures.cmake:L32-L34`, определение `USE_CAPTURE=0/1` - `:L56`) |

Других JSON-ключей у сервиса нет.

## 8. Ограничения и типичные ошибки

- При `USE_CAPTURE=0` любой запрос отклоняется (`request` возвращает `false`), CLI `--screenshot` бросает `Cannot request screenshot`.
- Одновременно в работе только одна заявка; второй `request` во время `PENDING`/`SAVING` молча возвращает `false` (F12 при этом ничего не печатает).
- **Свёрнутое окно** (OpenGL): захват пропускается, заявка остаётся `PENDING` (`src/engine/coreModule/core/app.cpp:L342`, условие `!SDL_WINDOW_MINIMIZED`); при завершении `wait()` превращает её в `FAILED`.
- **Расширение**: только `.png`; регистр имеет значение (`output.extension() != ".png"`, `src/engine/captureModule/screenshot.cpp:L175`).
- **HDR** обрезается без tonemapping, альфа всегда 255 (раздел 4.4).
- **Потоки**: `request`, `capture`, `status`, `wait` - только с главного потока/render thread. Состояние `mResult` никак не синхронизировано (нет атомиков/мьютексов); безопасно лишь потому, что писатель возвращает значение через `std::future`.
- OpenGL ES: окно не снимается вообще; нужно использовать путь через текстуру, если он доступен для данного бэкенда.
- Для текстуры pipeline при включённом render graph требуется экспорт текстуры, иначе `fail`.

!!! bug "Подозрение"
    На Emscripten `save` выполняется синхронно и результат записывается прямо в `mResult` (`src/engine/captureModule/screenshot.cpp:L196-L198`), а строка `SCREENSHOT_SAVED` печатается только в `poll()` при валидном `mWriter` (`:L148`). Следовательно, на Web строка в консоль не попадёт; меню и `status()` при этом покажут `SAVED`. Фактически не запускалось.

## 9. Связанные уроки курса

- [HDR и постобработка](../../course/c3-shading/hdr-post.md) - почему clamp без tonemapping даёт «другой» кадр.
- [Behavior trees](../../course/c7-gameplay/behavior-trees.md) - сквозные примеры gameplay-страниц курса.
- Смежные страницы: [app-lifecycle](../core/app-lifecycle.md), [upscaling-framegen](../rendering/upscaling-framegen.md), [ai](ai.md), [audio](audio.md).
