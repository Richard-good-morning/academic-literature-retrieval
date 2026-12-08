#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""inspect_case.py -- show what the retriever sees before it searches.

    python3 scripts/inspect_case.py --case /input/case.json

Prints: the parsed research question, declared output_contract fields, material
roots that exist, files found by type, how many bibliographic records were
parsed, and (optionally) the first titles. Useful when a run returns nothing and
you need to know whether the problem is the question, the paths or the files.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import litcore as lc  # noqa: E402
import litsearch as ls  # noqa: E402


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--case", default="/input/case.json")
    ap.add_argument("--titles", type=int, default=10)
    args = ap.parse_args(argv)

    case_path = Path(args.case)
    case, err = ls.load_case(case_path)
    task_md = ""
    tm = case_path.parent / "task.md"
    if tm.is_file():
        task_md = tm.read_text(encoding="utf-8", errors="replace")
    question, qsrc = ls.pick_question(case, task_md)
    fields, _ = lc.extract_contract(case)
    roots = ls.pick_roots(case, case_path, [])
    records, scan = lc.build_corpus(roots)

    print("case file      :", case_path, "(error: %s)" % err if err else "")
    print("case_id        :", case.get("case_id") or case.get("id") or "<none>")
    print("question       :", (question[:300] + "...") if len(question) > 300 else question)
    print("question source:", qsrc or "<not found>")
    print("contract fields:", fields or "<none declared>")
    print("case keys      :", sorted(case.keys()))
    print("material roots :")
    for r in roots:
        print(f"  - {r}  exists={Path(r).exists()}")
    print("files scanned  :", len(scan["scanned"]))
    by_suffix = {}
    for f in scan["scanned"]:
        by_suffix[Path(f).suffix.lower()] = by_suffix.get(Path(f).suffix.lower(), 0) + 1
    print("by suffix      :", by_suffix)
    print("records parsed :", len(records))
    if scan["unreadable"]:
        print("unreadable     :")
        for u in scan["unreadable"]:
            print(f"  - {u['path']}: {u['reason']}")
    if scan["unsupported"]:
        print("unsupported    :", len(scan["unsupported"]), "binary asset(s) skipped")
    print("first titles   :")
    for r in records[:args.titles]:
        print(f"  - {r['title'][:90]}  [{r['year'] or 'n.d.'}] doi={r['doi'] or '-'}")
    if not records:
        print("  <none: check that the material paths above exist and are readable>")
    return 0


if __name__ == "__main__":
    sys.exit(main())
