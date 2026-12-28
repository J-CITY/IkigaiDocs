"""Collect every `!!! bug` admonition in docs/handbook/engine into reference/suspected-defects.md.

Usage: python docs/tools/collect_suspicions.py   (edit source pages, not the generated file)
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

DOCS = Path(__file__).resolve().parents[1]
ENGINE = DOCS / "handbook" / "engine"
OUT = ENGINE / "reference" / "suspected-defects.md"
SECTIONS = ["core", "foundation", "resources", "rendering", "simulation", "gameplay", "reference"]
BLOCK = re.compile(r'^!!! bug(?: "([^"]*)")?\s*\n((?:(?:    .*)?\n)+)', re.M)


def title(page: Path) -> str:
    m = re.search(r"^title:\s*(.+)$", page.read_text(encoding="utf-8"), re.M)
    return m[1].strip() if m else page.stem


def main() -> None:
    head = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=DOCS.parent, capture_output=True, text=True).stdout.strip()
    body: list[str] = []
    total = 0
    for section in SECTIONS:
        entries = []
        for page in sorted((ENGINE / section).glob("*.md")):
            if page == OUT:
                continue
            for m in BLOCK.finditer(page.read_text(encoding="utf-8")):
                text = " ".join(line.strip() for line in m[2].splitlines() if line.strip())
                text = re.sub(r"\]\((?!\.\./|https?:)([^)]+\.md[^)]*)\)", rf"](../{section}/\1)", text)
                label = m[1] if m[1] and m[1] != "Подозрение" else ""
                entries.append(f"- **[{title(page)}](../{section}/{page.name})**{' — ' + label if label else ''}: {text}")
        if entries:
            body += [f"## {section}", "", *entries, ""]
            total += len(entries)
    OUT.write_text("\n".join([
        "---", "title: Реестр подозрительных мест",
        "description: Автоматически собранные наблюдения «Подозрение» со всех страниц Engine Documentation",
        f"verified_at: {head}", "---", "", "# Реестр подозрительных мест", "",
        '!!! warning "Это не подтверждённые баги"',
        "    Каждый пункт — наблюдение при чтении кода, без теста и без вердикта. Перед исправлением воспроизведите его.",
        "    Файл генерируется `python docs/tools/collect_suspicions.py`; правьте исходные страницы.", "",
        f"Всего наблюдений: **{total}**.", "", *body]), encoding="utf-8")
    print(f"{total} suspicions -> {OUT.relative_to(DOCS.parent)}")


if __name__ == "__main__":
    main()
