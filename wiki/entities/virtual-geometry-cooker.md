---
type: entity
title: Cooker виртуальной геометрии (.vmesh)
tags: [rendering, experimental]
created: 2026-11-08
updated: 2026-11-23
sources: [raw/research/06-virtual-geometry.md]
verified_at: c5ac025c
lines_synced_from: c5ac025c
---

# Cooker виртуальной геометрии

Офлайн-сборка `.vmesh` из обычной модели. Подробная страница: `handbook/engine/rendering/virtual-geometry-cook-format.md`. Формат: [[vmesh-format]]. Теория разреза: [[screen-space-error-lod-cut]].

## Факты

- Размещение: куккер - библиотека `ikigai_vmesh_cooker` в `src/tools/vmeshCooker/` (приватная зависимость от `meshoptimizer`, публичная от `ikigai_vmesh_format`): `cmake/VMeshCooker.cmake:L1-L30`. Каталог `src/engine/virtualGeometryModule/cook/` пуст. Адаптер `ImportedModel` и CLI переехали в `resourceModule`: `src/engine/resourceModule/tools/vmeshCookModel.cpp:L60-L193`; в манифест модуля они попадают, только если есть цель `ikigai_vmesh_cooker`: `cmake/modules/resourceModule.cmake:L79-L84`.
- CLI `--cook-vmesh`, `--cook-output`, `--cook-settings` существует только при `IKIGAI_VG_COOKER`: `src/engine/coreModule/core/application.cpp:L39-L43`; кук выполняется до создания `App`: `src/engine/coreModule/core/application.cpp:L121-L125`.
- Определение и линковка включаются опцией `IKIGAI_ENABLE_VG_COOKER` (по умолчанию `ON`, только Windows-сборка): `cmake/windows/CMakeLists.txt:L67-L70`, `cmake/windows/CMakeLists.txt:L247-L250`. Файл `vmeshCooker.cpp` больше не содержит собственной `#if`-обёртки.
- `RunVMeshCookCommand`: импорт через Assimp с отпечатками зависимостей, `CookImportedModel`, запись v2, перечитывание с валидацией, лог, `VMESH_COOK_OK`: `src/engine/resourceModule/tools/vmeshCookModel.cpp:L114-L193`. Путь модели ищется также в корнях контент-паков: `src/engine/resourceModule/tools/vmeshCookModel.cpp:L92-L112`.
- Ключ кука строит `MakeVMeshCookKey` в куккере (хэш SourceHash, `CookToolRevision=1`, версии формата, `MESHOPTIMIZER_VERSION`, версия Assimp, флаги импорта, SettingsHash): `src/tools/vmeshCooker/vmeshCooker.cpp:L19-L24`; вызов - `src/engine/resourceModule/tools/vmeshCookModel.cpp:L157-L158`.
- `Cooker::run`: `prepare`, по материалам `buildMaterial`, `finalizeHeader`, `ValidateVMesh`; один поток: `src/tools/vmeshCooker/vmeshCooker.cpp:L103-L114`.
- Склейка по ключу (позиция, октаэдральная нормаль, UV, только знак битангента); вес атрибутов применяется предварительным масштабированием (`normal*NormalWeight`, `uv*UvWeight`), а массив весов `meshopt` целиком `1.0`: `src/tools/vmeshCooker/vmeshCooker.cpp:L172-L248`, `src/tools/vmeshCooker/vmeshCooker.cpp:L588`.
- Замки: общие позиции между слотами материалов, швы атрибутов (`Protect`), вершины-защемления и рёбра с более чем двумя треугольниками: `src/tools/vmeshCooker/vmeshCooker.cpp:L250-L390`.
- Кластеризация `meshopt_buildMeshletsFlex` (до 128 вершин/треугольников, `ClusterSplitFactor 2.0`), `meshopt_optimizeMeshletLevel`: `src/tools/vmeshCooker/vmeshCooker.cpp:L416-L441`; группировка `meshopt_partitionClusters`, `GroupSize 8`: `src/tools/vmeshCooker/vmeshCooker.cpp:L526-L556`.
- Упрощение группы с замком границ, опции `Sparse|ErrorAbsolute|ErrorClamped|Permissive`, откат на `meshopt_simplifySloppy` (ошибка умножается на `SloppyErrorFactor`): `src/tools/vmeshCooker/vmeshCooker.cpp:L560-L630`.
- Защита топологии (`CheckTopology` L121, `RemoveFinPairs` L43): 3 шага цели по 6 раундов блокировок: `src/tools/vmeshCooker/vmeshCooker.cpp:L635-L691`, `src/tools/vmeshCooker/vmeshCookTopology.cpp:L43-L195`.
- Застрявшая группа переносится уровнем выше до `MaxStuckDeferrals = 2`, затем становится корнями, вершины замораживаются: `src/tools/vmeshCooker/vmeshCooker.cpp:L731-L758`, `src/tools/vmeshCooker/vmeshCooker.cpp:L37`.
- Ошибка группы `max(childError, simplifyError)`, сфера группы `MergeSpheres` с `nextafter`: `src/tools/vmeshCooker/vmeshCooker.cpp:L509-L522`, `src/tools/vmeshCooker/vmeshCooker.cpp:L759-L773`.
- Fallback-меш - разрез DAG, порог ищется бинарным поиском (минимум `max(2% , 64)` треугольников на слот): `src/tools/vmeshCooker/vmeshCooker.cpp:L786-L838`.
- Настройки и значения по умолчанию: `src/tools/vmeshCooker/vmeshCookSettings.h:L13-L69`; проверка диапазонов: `src/tools/vmeshCooker/vmeshCookSettings.cpp:L21-L41`.
- Нет METIS, нет сжатия, нет инкрементального кука.

## История изменений

- Черновик (400684e) цитировал куккер как `src/engine/virtualGeometryModule/cook/*`; теперь он в `src/tools/vmeshCooker/`, номера строк `vmeshCooker.cpp` сдвинулись на +5, логика не менялась (проверены все шаги).
- Новое: `MakeVMeshCookKey` вынесен из `vmeshCookModel` в сам куккер; CLI ищет модель и в корнях контент-паков; кук в сборке управляется опцией CMake.
- Прежняя поправка о весах 0.5/0.25 остаётся верной: веса применены к атрибутам заранее, в `meshopt_simplifyWithAttributes` передаются единицы: `src/tools/vmeshCooker/vmeshCooker.cpp:L588`.
- Исправлена атрибуция: комментарий называет автора `clusterlod.h` Arseny Kapoulkine (в черновике было «Капустин»): `src/tools/vmeshCooker/vmeshCooker.cpp:L700-L702`.
- Добавлено: 3 шага цели от `SimplifyRatio` к `SimplifyStuckThreshold`, 6 раундов блокировок, `MaxStuckDeferrals`, перенос застрявших групп; при `BuildLodHierarchy=false` все кластеры корни: `src/tools/vmeshCooker/vmeshCooker.cpp:L490-L498`.

## Открытые вопросы

- Влияние `MaxStuckDeferrals` и корней вокруг тонких деталей на качество не измерено.
- `clusterlod.h` закоммичен в репозитории как `3rd/meshoptimizer/clusterlod.h` (meshoptimizer v1.3, `3rd/meshoptimizer/VERSION.txt`, без локальных правок), но кук его не включает: `grep clusterlod` по `src/` даёт только комментарий `src/tools/vmeshCooker/vmeshCooker.cpp:L700-L702`; DAG кука написан по образцу, а не подключён.
- `Error` кластера = стоимость коллапса `meshopt` (позиционная квадрика плюс атрибутные члены нормали/UV, `3rd/meshoptimizer/src/simplifier.cpp:L1427-L1433`); `groupError = max(child, simplify)` даёт монотонность вверх по DAG, но не границу геометрического отклонения.
