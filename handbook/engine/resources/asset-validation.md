---
title: Проверка ресурсов, импорт PNG и сборка поставки
description: Как найти отсутствующий файл, разобрать граф зависимостей и проверить результат Cooking
verified_at: ebeca4c9
---

# Проверка ресурсов, импорт PNG и сборка поставки

## 1. Назначение и границы

В редакторе откройте **Window → Build Manager**. В командной строке используйте `utils/assets/asset_pipeline.py`. Оба способа позволяют проверить ресурсы для конкретной платформы, подготовить текстуры и собрать поставку. Для окна нужны редактор, JSON Views и доступные ресурсы интерфейса. `src/engine/editorModule/buildManagerWindow.cpp:L3-L29`, `src/engine/editorModule/buildPipelineRunner.cpp:L33-L55`, `assets_packs/editor_ui/ui/windows/build-manager.json:L1-L6`.

## 2. Место в архитектуре

```mermaid
flowchart LR
    UI["Build Manager"] --> CLI["asset_pipeline.py"]
    CI["Терминал или CI"] --> CLI
    CLI --> Input["Проверка PNG и рецептов"]
    Input --> Graph["Граф зависимостей"]
    Graph --> Cook["Кеш текстур"]
    Cook --> Stage["Сборка и подготовка контента"]
    Stage --> Publish["Проверка и публикация"]
```

`validate` останавливается после проверки входов. `cook` добавляет конвертацию. `build` проходит весь маршрут, `run` дополнительно запускает результат. `import` обрабатывает один исходник, а `verify` проверяет уже опубликованный результат. `utils/assets/asset_pipeline.py:L148-L213`, `utils/assets/asset_delivery.py:L533-L555`.

## 3. Основные типы

| Компонент | Ответственность |
|---|---|
| `Pipeline` | Выбор цели, порядок этапов, отчёт. `utils/assets/asset_pipeline.py:L128-L145` |
| `Recipe` и `Work` | Настройки PNG, владелец, размеры и ожидаемые выходы. `utils/assets/asset_import.py:L33-L77` |
| `AssetDependencyGraph` | Прямые и обратные связи, обход и диагностика. `src/engine/resourceModule/assetDependencyGraph.cpp:L5-L87` |
| `ikigai_asset_validator` | Определяет, какие ошибки блокируют сборку. `utils/tools/assetValidator/main.cpp:L96-L126` |
| `asset_delivery.py` | Сборка, проверка файлов и публикация. `utils/assets/asset_delivery.py:L450-L545` |

## 4. Потоки данных и последовательности вызовов

### 4.1 Как появляется ошибка зависимости

Сканер выбирает паки для платформы с учётом `requires`. В карту файлов попадают выбранные ресурсы, а пути из остальных паков сохраняются отдельно. Поэтому он различает отсутствующий файл и файл, исключённый платформой. `src/engine/resourceModule/assetDependencyScanner.cpp:L47-L90`, `src/engine/resourceModule/assetDependencyScanner.cpp:L327-L385`.

Ребро идёт от потребителя к ресурсу. Например, `.mat` указывает на `.shader` через `ShaderPath`. В `Paths` перечислены исходники шейдера, а из них сканер извлекает `#include`. Обратные связи помогают выяснить, какой материал затронет изменение общего файла. `src/engine/resourceModule/assetDependencyScanner.cpp:L110-L179`, `src/engine/resourceModule/assetDependencyScanner.cpp:L214-L235`, `src/engine/resourceModule/assetDependencyGraph.cpp:L33-L48`.

Обход зависимостей хранит посещённые пути. Для обнаружения циклов нужен ещё и стек текущего обхода. Если два материала используют один шейдер, второй визит к нему допустим. Если же шейдер включает файл, который снова включает этот же шейдер, цель уже есть в активном стеке. Сканер записывает цепочку цикла. `src/engine/resourceModule/assetDependencyGraph.cpp:L9-L31`, `src/engine/resourceModule/assetDependencyGraph.cpp:L50-L87`.

### 4.2 Что блокирует сборку

Три обязательных корня — `/scenes/scene.json`, `/Configs/render.json` и `/Configs/input.input`. Ошибки в их транзитивных зависимостях блокируют сборку. Для остальных файлов ошибки графа обычно получают уровень `warning`. `--strict` повышает их до `error`, сохраняя исключения для дублей. `utils/assets/asset_pipeline.py:L21-L23`, `utils/assets/asset_pipeline.py:L106-L125`, `utils/tools/assetValidator/main.cpp:L104-L123`.

| Код | Что проверить |
|---|---|
| `asset.entry.missing` | Сам корень отсутствует. Проверьте состав базовых ресурсов. |
| `asset.dependency.missing` | Поле `path` указывает на потребителя, `message` содержит отсутствующий путь. Проверьте написание и установку архива. |
| `asset.dependency.excluded` | Проверьте `platforms` владельца файла и `requires` потребителя. Например, файл из `virtual_geometry` доступен в Windows, но этот пак не входит в обычный набор Web. |
| `asset.dependency.cycle` | Проследите цепочку в `message` до повторного входа в активный узел. |
| `asset.dependency.invalid` | Проверьте JSON, наследование и тип поля, которое читает сканер. |
| `asset.dependency.duplicate` | Уберите пересечение путей. Разрешены штатное переопределение `/Configs/input.input` из `assets/game` и дубли `/README.md`. |

Коды и правила. `utils/tools/assetValidator/main.cpp:L15-L34`, `utils/tools/assetValidator/main.cpp:L104-L123`, `src/engine/resourceModule/assetDependencyScanner.cpp:L349-L378`, `src/engine/resourceModule/assetDependencyGraph.cpp:L40-L48`, `assets_packs/virtual_geometry/pack.json:L1-L11`.

## 5. Жизненный цикл ключевых объектов

`import` создаёт рядом с PNG рецепт `.png.import.json`, дескриптор `.texture` и файлы `.mipN.rgba8`. При повторном импорте скрипт сравнивает существующие выходы с хэшами из `published`. Чужой или изменённый файл вызывает `asset.import.output_conflict`. `utils/assets/asset_import.py:L105-L142`, `utils/assets/asset_import.py:L226-L235`, `utils/assets/asset_import.py:L461-L507`.

`cook` использует сохранённые рецепты и пишет только в кеш сборки. Ключ включает исходник, настройки, владельца, хэш кукера и версии библиотек. Даже при совпадении ключа скрипт сверяет выходы с манифестом. `utils/assets/asset_import.py:L352-L397`, `utils/assets/asset_import.py:L510-L524`.

Перед Cooking сканер учитывает ожидаемые выходы как вершины графа. Это позволяет материалу ссылаться на будущую `.texture`. При подготовке поставки скрипт сверяет реальные файлы, убирает рецепты из копии и сохраняет исходные PNG для прямых ссылок. `utils/assets/asset_pipeline.py:L175-L181`, `src/engine/resourceModule/assetDependencyScanner.cpp:L381-L385`, `utils/assets/asset_delivery.py:L95-L143`.

## 6. Практические примеры

### Проверить один PNG и весь проект

Запускайте команды из корня проекта. Для Windows используйте `run.cmd`, для Linux и macOS — `sh ./run.sh`. Общая проверка требует CMake и компилятора C++20 для отдельного валидатора. `utils/assets/asset_pipeline.py:L87-L103`, `utils/tools/assetValidator/CMakeLists.txt:L1-L12`.

```powershell
.\run.cmd --content utils/assets/asset_pipeline.py validate --platform windows --source /textures/Debug/Editor/image-white.png --json
.\run.cmd --content utils/assets/asset_pipeline.py validate --platform web --config Release --backends opengl --strict --json
```

Для первого вызова на чистом дереве ожидаются `success: true` и `issues: []`. Замените имя на `missing.png`, чтобы получить `asset.import.missing`. При `--source` проверяются выбранный PNG и его выходы. Второй вызов запускает анализ графа проекта. `utils/assets/asset_import.py:L161-L190`, `utils/assets/asset_pipeline.py:L171-L186`.

### Посчитать размеры mip-уровней

Запустите пример из корня проекта в Python-окружении с Pillow. Он создаёт отдельное временное дерево и удаляет его при выходе.

```python
from pathlib import Path
from tempfile import TemporaryDirectory
from PIL import Image
from utils.assets.asset_import import import_png, cook_all

with TemporaryDirectory(dir=Path.cwd()) as tmp:
    root = Path(tmp)
    data = root / "assets/game/textures"
    data.mkdir(parents=True)
    Image.new("RGBA", (256, 128), "green").save(data / "leaf.png")
    src = "/textures/leaf.png"
    result = import_png(root, "windows", src, root / "cache", floor=64)
    print([p.stat().st_size for p in sorted(data.glob("*.rgba8"))])
    print(cook_all(root, "windows", root / "cache", src)[0]["cached"])
```

Ожидаемый вывод — `[131072, 32768, 8192]` и `True`. Первый уровень занимает \(256 \cdot 128 \cdot 4\) байт. Каждый шаг вдвое уменьшает обе стороны. При `floor=64` последняя картинка имеет размер 64 × 32. Второй вызов находит результат в кеше. `utils/assets/asset_import.py:L69-L77`, `utils/assets/asset_import.py:L363-L372`, `utils/assets/cook_texture.py:L32-L45`.

`StreamMips` хранит пути от большого уровня к малому. Загрузчик сначала читает последний файл, проверяет размер и создаёт текстуру. Дальше `TextureStreaming` учитывает размер на экране и бюджет, а перед заменой проверяет ревизию объекта и поколение VFS. `src/engine/resourceModule/textureManager.cpp:L228-L260`, `src/engine/resourceModule/textureStreaming.cpp:L39-L73`, `src/engine/resourceModule/textureStreaming.cpp:L129-L183`, `src/engine/resourceModule/textureStreaming.cpp:L186-L220`.

## 7. Конфигурация

`--platform` обязателен. По умолчанию используются `Debug` и `opengl`. Для `import` задайте `--source`, при необходимости `--floor` и `--repeat`. `--json` выводит отчёт в stdout, прогресс идёт в stderr. Код выхода 0 означает успех, 1 — ошибки этапа. `utils/assets/asset_pipeline.py:L26-L46`, `utils/assets/asset_pipeline.py:L239-L249`.

```powershell
.\run.cmd --content utils/assets/asset_pipeline.py cook --platform windows --config Release --backends opengl
.\run.cmd --content utils/assets/asset_pipeline.py build --platform windows --config Release --backends opengl
.\run.cmd --content utils/assets/asset_pipeline.py verify --platform windows --config Release --backends opengl
```

Заранее подготовьте SDK и зависимости для `build`. Команда использует `run_vs.py --skip-setup` с выключенными редактором, наблюдением файлов и тестовым модулем. Отчёты этапов лежат в `build/asset-pipeline/reports/`, манифест текстур — в `build/asset-pipeline/manifests/windows/Release/opengl/textures.json`. Поставка появляется в `out/deliveries/windows/Release/opengl/`. `utils/assets/asset_delivery.py:L321-L330`, `utils/assets/asset_pipeline.py:L128-L137`, `utils/assets/asset_pipeline.py:L188-L197`, `utils/assets/asset_pipeline.py:L215-L236`.

## 8. Ограничения и типичные ошибки

- Сканер знает конкретные поля и расширения. Путь, составленный в скрипте во время выполнения, может отсутствовать в графе. `src/engine/resourceModule/assetDependencyScanner.cpp:L98-L145`, `src/engine/resourceModule/assetDependencyScanner.cpp:L214-L235`.
- `cook --source` требует сохранённого рецепта. Для первого импорта используйте `import`. `utils/assets/asset_import.py:L494-L519`.
- `verify` сверяет перечень, размеры и SHA-256 по `build-report.json`. Если изменить исходник после сборки, проверка старой поставки всё ещё может пройти. Для проверки новых данных повторите сборку. `utils/assets/asset_delivery.py:L204-L223`, `utils/assets/asset_delivery.py:L548-L555`.
- `run` доступна для текущей настольной платформы и Web. Проверку поведения на устройстве проводите отдельно. `utils/assets/asset_delivery.py:L450-L462`.

## 9. Связанные уроки курса

[Управление ресурсами](../../course/c1-architecture/resource-management.md) · [Паки и staging](asset-pipeline.md) · [Менеджеры ресурсов](resource-managers.md) · [Доставка контента](content-delivery.md)
