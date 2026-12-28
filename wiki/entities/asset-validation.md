---
type: entity
title: Проверка ресурсов и сборка поставки
summary: Граф зависимостей, рецепты PNG и проверка опубликованных файлов
tags: [resources, foundation]
created: 2026-12-26
updated: 2026-12-26
sources: [utils/assets/asset_pipeline.py, src/engine/resourceModule/assetDependencyScanner.cpp, utils/tools/assetValidator/main.cpp]
verified_at: ebeca4c9
---

# Проверка ресурсов и сборка поставки

## Факты

- `BuildManagerWindow` использует `BuildPipelineRunner`, который ищет корень проекта по `utils/assets/asset_pipeline.py` и `CMakePresets.json`. `src/engine/editorModule/buildManagerWindow.cpp:L144-L149`, `src/engine/editorModule/buildPipelineRunner.cpp:L33-L55`.
- `AssetDependencyGraph::scanProjectWithOutputs` строит индекс выбранных файлов, сохраняет исключённые пути и добавляет ожидаемые выходы кукера. `src/engine/resourceModule/assetDependencyScanner.cpp:L327-L385`.
- `validate` строит обратные связи, отмечает `Missing` и `Excluded`, ищет циклы итеративным DFS. Для цикла нужна ссылка на активную вершину. `src/engine/resourceModule/assetDependencyGraph.cpp:L40-L87`.
- Обязательные корни — `/scenes/scene.json`, `/Configs/render.json`, `/Configs/input.input`. Ошибки достижимых ресурсов блокируют сборку. Дубли проверяются отдельно, `--strict` повышает прочие предупреждения графа до ошибок. `utils/assets/asset_pipeline.py:L21-L23`, `utils/assets/asset_pipeline.py:L106-L125`, `utils/tools/assetValidator/main.cpp:L104-L123`.
- `import_png` публикует рецепт и результаты рядом с PNG. `cook_all` пишет в кеш сборки. Ключ учитывает содержимое, настройки, владельца, версию кеша, кукер и библиотеки. `utils/assets/asset_import.py:L352-L372`, `utils/assets/asset_import.py:L494-L524`.
- Поставка проверяется до замены прежней. `verify` повторно проверяет перечень, размеры и SHA-256 файлов по `build-report.json`. `utils/assets/asset_delivery.py:L204-L223`, `utils/assets/asset_delivery.py:L516-L535`, `utils/assets/asset_delivery.py:L548-L555`.

## Границы

- `--source` ограничивает `validate` и `cook` одним PNG, пропуская граф проекта. `utils/assets/asset_pipeline.py:L171-L195`.
- `scanLive` для наблюдения файлов использует доступные нативные пути из VFS. `scanProjectWithOutputs` работает с корнями проекта и выбором платформы. `src/engine/resourceModule/assetDependencyScanner.cpp:L292-L335`.
- Сканер распознаёт известные поля и расширения. Динамически вычисляемые пути требуют проверки в работе игры. `src/engine/resourceModule/assetDependencyScanner.cpp:L98-L145`, `src/engine/resourceModule/assetDependencyScanner.cpp:L214-L235`.

Связанные страницы — [[resource-manager]], [[virtual-file-system]], [[content-service]]. Примеры в `handbook/engine/resources/asset-validation.md`.
