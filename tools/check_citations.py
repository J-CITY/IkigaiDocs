"""Check `path:Lx-Ly` code citations in docs/handbook and docs/wiki pages.

A citation is an inline code span `<repo path>:<lines>` (e.g. `src/x.cpp:L10-L42`).
The path is resolved from the repository root; short paths resolve by unique suffix.
Reports OUT_OF_RANGE (missing lines) and UNRESOLVED (missing / ambiguous file).

Usage: python docs/tools/check_citations.py [paths...]   (default: docs/handbook docs/wiki)
Exit code 1 on any OUT_OF_RANGE or UNRESOLVED.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SPAN = re.compile(r"`([^`\s]+?\.(?:h|hpp|cpp|mm|c|glsl|comp|frag|vert|rgen|rchit|rmiss|rahit|json|py|cmake|txt|shader|mat)):(~?L?\d[\dL,\-~ ]*)`")
TOPS = ("src", "assets", "assets_packs", "utils", "cmake", "testModule", "platform")
_INDEX: dict[str, list[Path]] | None = None


def index() -> dict[str, list[Path]]:
    global _INDEX
    if _INDEX is None:
        _INDEX = {}
        for top in TOPS:
            for f in (ROOT / top).rglob("*"):
                if f.is_file():
                    _INDEX.setdefault(f.name, []).append(f)
    return _INDEX


def resolve(path: str) -> Path | None:
    direct = ROOT / path
    if direct.is_file():
        return direct
    tail = "/" + path.lstrip("./")
    hits = [f for f in index().get(Path(path).name, []) if f.as_posix().endswith(tail)]
    return hits[0] if len(hits) == 1 else None


def lines_in(spec: str) -> list[int]:
    out: list[int] = []
    for part in spec.replace("~", "").replace("L", "").split(","):
        out += [int(b) for b in part.split("-") if b.strip()]
    return out


def main(argv: list[str]) -> int:
    targets = [ROOT / a for a in (argv or ["docs/handbook", "docs/wiki"])]
    pages = [p for t in targets for p in ([t] if t.is_file() else t.rglob("*.md"))]
    ok = bad = unresolved = 0
    for page in pages:
        for m in SPAN.finditer(page.read_text(encoding="utf-8")):
            path, spec = m[1], m[2]
            where = f"{page.relative_to(ROOT).as_posix()}: `{path}:{spec}`"
            file = resolve(path)
            if file is None:
                unresolved += 1
                print(f"UNRESOLVED {where}")
                continue
            count = sum(1 for _ in file.open(encoding="utf-8", errors="replace"))
            if any(n < 1 or n > count for n in lines_in(spec)):
                bad += 1
                print(f"OUT_OF_RANGE {where} (file has {count} lines)")
            else:
                ok += 1
    print(f"ok={ok} out_of_range={bad} unresolved={unresolved}")
    return 1 if bad or unresolved else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
