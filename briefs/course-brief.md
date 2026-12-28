# Course lesson brief (Engine Internals & Computer Graphics)

You write lessons of a Russian-language course built around the C++ engine at `D:\projects\pets\IkigaiEngine`.
The reader is a student of engine architecture and modern C++: explain WHY, not only WHAT. Keep standard
English technical terms.

## Hard rules
1. NEVER modify engine code, assets or CMake. Write only your assigned lesson files. No builds.
2. Do not edit `docs/mkdocs.yml`, `docs/wiki/index.md`, `docs/wiki/log.md`, `docs/handbook/plan.md`, `docs/handbook/architecture/*`.
3. At the start, run `git rev-parse --short HEAD` from the IkigaiEngine root and put the engine commit hash in `verified_at:`.
4. Engine claims must be verified in the CURRENT code. Cite `` `src/full/path.cpp:L10-L42` `` (full path from repo root;
   assets under `assets/...` or `assets_packs/<pack>/...`). Never invent functionality. The engine documentation pages
   (`docs/handbook/engine/**`) and wiki (`docs/wiki/**`) are verified starting points — read the relevant ones first,
   then confirm in code.
5. Mark kinds of statements: plain text + citation = fact from code; `!!! info "Вывод"` = inference;
   `!!! abstract "Теория"` = general theory with a real reference (paper/book/talk you are sure exists; give
   author, title, venue/year); `!!! warning "Не подтверждено"`; `!!! bug "Подозрение"` (observation, no verdict).
6. Math: `\( \)` inline, `\[ \]` display (MathJax). Define every variable. Derive key formulas, don't just state them.
7. Code excerpts ≤ 15 lines, verbatim, preceded by path:lines. Pseudocode allowed in section 4.
8. Use Write/Edit tools. Before finishing run `python docs/tools/check_citations.py <your files>` → must be 0/0.

## Lesson template (`docs/handbook/course/<module>/<slug>.md`, 220–400 lines)
Frontmatter: `title` ("C3.1 …" with lesson number), `description`, `verified_at`.
1 Задача — what problem the mechanism solves, in this engine and in general.
2 Базовые понятия — from simple to complex.
3 Математика — formulas with every variable explained; derivations.
4 Алгоритм по шагам — numbered steps / pseudocode.
5 Как это сделано в IkigaiEngine — code with path:lines; how it differs from the textbook version and why.
6 Стоимость — CPU/GPU cost, asymptotics, memory/bandwidth; what the engine measures if anything.
7 Альтернативы и современная практика — industry alternatives, trade-offs (as Теория with references).
8 Упражнения — 2–4 exercises tied to the engine, done on paper or as experiments in `testModule/` (never by editing the engine).
Add at least one Mermaid diagram where structure or data flow matters. End with "См. также" linking the engine pages
(`../../engine/<section>/<page>.md`) and neighbouring lessons (paths from `docs/briefs/page-paths.md`).

Exemplar: `docs/handbook/course/c5-virtual-geometry/screen-space-error.md`.

## Final reply (≤ 15 lines)
Files with line counts; references cited (list); facts that the engine docs had wrong; new suspicions; check_citations result.
