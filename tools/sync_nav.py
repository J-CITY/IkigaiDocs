"""Regenerate docs/mkdocs.yml nav and the Entities/Concepts sections of docs/wiki/index.md.

Engine pages are grouped by docs/handbook/engine/<section>/, course pages by
docs/handbook/course/<module>/, ordered as in docs/briefs/page-paths.md. Pages in
docs/handbook/architecture/ are listed in file order. Titles come from frontmatter.

Usage: python docs/tools/sync_nav.py
"""

from __future__ import annotations

import re
from pathlib import Path

DOCS = Path(__file__).resolve().parents[1]
HANDBOOK = DOCS / "handbook"
WIKI = DOCS / "wiki"
ENGINE = {"core": "Ядро выполнения", "foundation": "Фундамент", "resources": "Ресурсы и контент", "rendering": "Рендер",
          "simulation": "Симуляция", "gameplay": "Геймплей и инструменты", "reference": "Справочник"}
COURSE = {"c0-math": "C0. Математика движка", "c1-architecture": "C1. Архитектура движка", "c2-gpu": "C2. GPU и графические API",
          "c3-shading": "C3. Real-time shading", "c4-rt-gi": "C4. Ray tracing и GI", "c5-virtual-geometry": "C5. GPU-driven и virtual geometry",
          "c6-simulation": "C6. Симуляция", "c7-gameplay": "C7. Геймплейные системы"}


def fm(path: Path) -> dict[str, str]:
    text = path.read_text(encoding="utf-8")
    if not text.startswith("---"):
        return {}
    return {m[1]: m[2].strip().strip("'\"") for m in re.finditer(r"^(\w+):\s*(.*)$", text.split("---", 2)[1], re.M)}


def title(path: Path) -> str:
    t = fm(path).get("title")
    if not t:
        h = re.search(r"^# (.+)$", path.read_text(encoding="utf-8"), re.M)
        t = h[1] if h else path.stem
    return t.replace('"', "'")


def order() -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for line in (DOCS / "briefs" / "page-paths.md").read_text(encoding="utf-8").splitlines():
        m = re.match(r"^- ([\w-]+)/: (.*)$", line)
        if m:
            out[m[1]] = [re.sub(r"\s*\(.*?\)", "", s).strip() for s in m[2].split(",")]
    return out


def group(base: str, sections: dict[str, str], ordering: dict[str, list[str]]) -> list[str]:
    lines = []
    for key, label in sections.items():
        folder = HANDBOOK / base / key
        pages = {p.stem: p for p in folder.glob("*.md")} if folder.is_dir() else {}
        ranked = [s for s in ordering.get(key, []) if s in pages] + sorted(s for s in pages if s not in ordering.get(key, []))
        if ranked:
            lines.append(f"      - {label}:")
            lines += [f'          - "{title(pages[s])}": {base}/{key}/{s}.md' for s in ranked]
    return lines


def flat(base: str, indent: str = "      ") -> list[str]:
    return [f'{indent}- "{title(p)}": {base}/{p.name}' for p in sorted((HANDBOOK / base).glob("*.md")) if p.name != "index.md"]


def main() -> None:
    ordering = order()
    nav = ["nav:", "  - Главная: index.md", "  - План: plan.md", "  - Архитектура:", *flat("architecture"),
           "  - Engine Documentation:", "      - engine/index.md", *flat("engine"), *group("engine", ENGINE, ordering),
           "  - Практикум:", "      - examples/index.md", *flat("examples"),
           "  - Курс:", "      - course/index.md", *group("course", COURSE, ordering)]
    cfg = DOCS / "mkdocs.yml"
    cfg.write_text(cfg.read_text(encoding="utf-8").split("\nnav:", 1)[0] + "\n" + "\n".join(nav) + "\n", encoding="utf-8")
    index = WIKI / "index.md"
    text = index.read_text(encoding="utf-8")
    for kind, heading in (("entities", "Entities"), ("concepts", "Concepts")):
        entries = [f"- [[{p.stem}]] — {fm(p).get('summary') or title(p)}" for p in sorted((WIKI / kind).glob("*.md"))]
        body = "\n".join(entries) or f"(populated as {kind[:-1]} pages are created)"
        text = re.sub(rf"(## {heading}\n\n)(.*?)(\n\n## |\Z)", lambda m: m[1] + body + m[3], text, flags=re.S)
    index.write_text(text, encoding="utf-8")
    print("nav and wiki index regenerated")


if __name__ == "__main__":
    main()
