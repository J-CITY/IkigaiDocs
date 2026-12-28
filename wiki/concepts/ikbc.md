---
type: concept
title: IKBC — байткод IkigaiScript
tags: [gameplay]
created: 2026-12-26
updated: 2026-12-26
sources: []
verified_at: ebeca4c9
---

# IKBC

Связано с [[script-runtime]]. См. `handbook/engine/gameplay/scripting.md` и `handbook/course/c7-gameplay/script-embedding.md`.

## Факты

Исходник `.ik` проходит нормализацию текста и `vm.evaluate`. Бинарный `.ikbc` передаётся напрямую в `runCompiledScriptString`. Выбор зависит от расширения, поэтому ошибка чтения байткода останавливает загрузку. `src/engine/scriptModule/scriptVfsPath.h:L25-L31`, `src/engine/scriptModule/ikigaiScriptLoader.cpp:L9-L26`.

Цель `IkigaiScriptCompiler` создаётся для нативной сборки и исключена из сборки по умолчанию. Компилятор регистрирует имена нативных модулей, чтобы отличить вызов `Inputs.HasFocus()` от метода `owner.GetTransform()`. Реализация функций поступает от хоста при загрузке. `cmake/IkigaiScript.cmake:L22-L30`, `utils/tools/ikigaiScriptCompiler.cpp:L10-L37`, `3rd/IkigaiScript/SimpleScript/Library/bytecode/compiler.cpp:L627-L640`.

При сериализации блок без карты исходного кода получает **IKBC v5**. Если карта есть хотя бы у одной функции, весь блок получает **v6**. Загрузчик принимает версии 1–6, проверяет сигнатуру, размер, структуру и инструкции. `3rd/IkigaiScript/SimpleScript/Library/bytecode/serializer.cpp:L11-L38`, `3rd/IkigaiScript/SimpleScript/Library/bytecode/serializer.cpp:L425-L458`, `3rd/IkigaiScript/SimpleScript/Library/bytecode/verifier.hpp:L6-L10`.

Заголовок начинается с `IKBC`, версии и числа функций. После именованных функций записывается главный блок. При чтении проверяются дубликаты, лишние байты и корректность инструкций. `3rd/IkigaiScript/SimpleScript/Library/bytecode/serializer.cpp:L425-L458`.

У компонента имя без расширения выбирает `.ik`. Предикат использует готовый путь, а JSON-контроллер передаёт путь и содержимое в общий загрузчик. `src/engine/scriptModule/scriptVfsPath.h:L25-L31`, `src/engine/scriptModule/contextPredicate.cpp:L19-L32`, `src/engine/imguiViewsModule/scriptViewController.cpp:L241-L257`.

## Вывод

Компилятор и хост должны согласовать имена нативных модулей. Для локальной привязки `PlayerProfile` такое согласование ещё требуется. `utils/tools/ikigaiScriptCompiler.cpp:L17-L24`, `src/engine/coreModule/scripting/ikigaiScriptProfileBinder.cpp:L113-L165`.

## Проверка

Проверьте первые четыре байта выходного файла, затем загрузите его с явным расширением. При замене `.ikbc` следите за состоянием `isScriptOk()`. После ошибки VM пропускает последующие вызовы. `src/engine/coreModule/ecs/components/ikigaiScriptComponent.cpp:L125-L149`, `src/engine/scriptModule/ikigaiScriptRuntime.cpp:L206-L246`, `src/engine/scriptModule/ikigaiScriptRuntime.cpp:L278-L285`.
