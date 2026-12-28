# Re-verification brief (documentation agents)

The IkigaiEngine handbook (`docs/handbook/`, MkDocs) and its fact base (`docs/wiki/`) were drafted
on 2026-11-08..10 against commits 10bd289..400684e. Since then ~112 commits moved and rewrote large
parts of the engine (new modules: reflectionModule, ragdollModule, traceModule, guiModule,
imguiViewsModule; resources now only in `assets/` and `assets_packs/<pack>/` — `production_assets/`,
`material_assets/`, `render_assets/`, `script_assets/` no longer exist; top-level CMakeLists.txt +
CMakePresets.json). Your job: bring your assigned pages back in line with the CURRENT tree.

## Hard rules
1. NEVER modify engine code, assets, CMake, or any file outside your assigned pages. No builds.
2. Do not touch `docs/mkdocs.yml`, `docs/wiki/index.md`, `docs/wiki/log.md`, `docs/handbook/plan.md`,
   or `docs/handbook/architecture/*` (the user's own audit pages live there).
3. At the start, run `git rev-parse --short HEAD` from the IkigaiEngine root. For each page you finish,
   set `verified_at:` to that engine commit hash and delete the `citations: needs-reverify` frontmatter line.
4. Code is the source of truth. For EVERY claim and citation on the page: open the current file, confirm
   the statement still holds, and fix path and line range. Cite as `` `src/full/path.cpp:L10-L42` `` from
   repo root (never short names). Assets: `assets/engine/...` or `assets_packs/<pack>/...`.
5. Where the design changed, rewrite the affected sections (do not just patch numbers). Remove claims
   that are no longer true; add new important facts the change introduced (new types, moved
   responsibilities). Keep the page template sections and the Russian language.
6. Re-check every `!!! bug "Подозрение"` block: if the code was fixed, delete the block and mention the
   fix in one line under "Ограничения"; if still present, keep it with updated citations.
7. Admonitions: `!!! info "Вывод"`, `!!! abstract "Теория"`, `!!! warning "Не подтверждено"`,
   `!!! bug "Подозрение"`. Never invent functionality.
8. Use the Write/Edit tools (heredocs are unreliable). Run
   `python docs/tools/check_citations.py <your files>` before finishing; result must be 0/0.

## Also update the matching wiki pages
For each handbook page, update the wiki entity/concept pages listed in your assignment the same way
(facts with path:lines, `## Поправки` section may be replaced by `## История изменений` noting what
changed since the draft, `verified_at:` = HEAD, remove `citations:` line).

## Final reply (≤ 25 lines)
Pages updated; per page one line "what changed in the engine"; suspicions removed as fixed / kept /
new; check_citations result; anything left unverified.
