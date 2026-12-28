# Wiki Log

Append-only chronological record of operations on the wiki. Each entry begins with `## [YYYY-MM-DD] <op> | <description>` so it's parseable with `grep "^## \[" log.md | tail -N`.

Operations:
- `ingest` — a source was processed into the wiki.
- `query` — a question was answered against the wiki (typically only logged when the answer was filed back as synthesis).
- `lint` — a health check was run.
- `schema` — the schema was modified.
- `shard` — an index was sharded.

---

- 2026-11-08 | init | Project wiki bootstrapped for IkigaiEngine handbook; schema customized (entity=subsystem, concept=algorithm).
- 2026-11-08 | raw | Added 9 research reports raw/research/01..09 (Explore/Sonnet survey at 10bd289); not yet ingested.
- 2026-11-08 | create | entities/app-lifecycle (pilot E2.1, verified at 10bd289); concepts/screen-space-error-lod-cut (pilot C5.5).
- 2026-11-08 | create | wave 1: entities ecs-world, component-catalog, scene-manager, coroutine-scheduler, task-system, input-actions, reflection-manager, ikigai-header-tool, variable-context, virtual-file-system, resource-manager, content-service, shader-pipeline; concepts archetype-vs-sparse-storage, access-based-system-batching, json-patch-inheritance.
- 2026-11-10 | create | waves 2-3: rendering (architecture, rhi, 4 backends, pipeline-json, render-graph, materials, culling, lighting/post, environment, gi, virtual geometry x4, upscaling, vector/gui), simulation, gameplay, getting-started, reference; ~40 wiki pages.
- 2026-11-10 | drift | Engine changed (07bda8a..400684e + uncommitted). Snapshot ref refs/docs/handbook-2026-11-10 = 6cd9763. All pages flagged citations: needs-reverify; candidates in raw/briefs/citation-review.tsv.
- 2026-11-24 | complete | All E0-E8 engine pages reverified against c5ac025c (+ per-page stamps); 55 course lessons (C0-C7) written; findings from lessons folded back; wikilinks repaired; suspected-defects register regenerated (105).
- 2026-12-26 | sync | `ebeca4c9`, подмодуль `ddbcd42` и локальные изменения. Обновлены справочник, архитектурная карта, навигация, упражнения и примеры. Сверены пути запуска приложения и внешней игры, замена решателя IK, роль интерполяции в 2D и 3D, TAA и виньетка. У частично обновлённых страниц сохранена исходная ревизия полной проверки.
- 2026-12-26 | course | Новые уроки C3.10–11, C6.12–13 и C7.4–6. Дополнены уроки по графике, физике, анимации, ресурсам, поведению, скриптам и вводу. Всего 62 урока.
- 2026-12-26 | wiki | Новые материалы о GameModule, импорте и валидации, карте тайлов, MCP, OpenXR, тактильной обратной связи, кластерном свете, автоэкспозиции, выборе позы, контакте колеса, A*, IKBC и потоковом аудио. [Практикум](../handbook/examples/index.md) связывает их с файлами сцен и примером C++.
