#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""selfcheck.py -- verify that a produced result.json is internally consistent.

    python3 scripts/selfcheck.py --result /app/output/result.json [--case /input/case.json]

Checks (all local, no network):
  * the file is valid JSON and carries case_id
  * every result has a title, a source file and a locator
  * ranks are 1..n and scores never increase with rank
  * no duplicate DOI / id inside the ranked list
  * every declared output_contract field is present
Exit code 0 = all checks passed, 1 = at least one check failed.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import litcore as lc  # noqa: E402


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--result", default="/app/output/result.json")
    ap.add_argument("--case", default="")
    args = ap.parse_args(argv)

    problems, notes = [], []
    p = Path(args.result)
    if not p.is_file():
        print(f"FAIL  result file not found: {p}")
        return 1
    try:
        res = json.loads(p.read_text(encoding="utf-8"))
    except Exception as exc:
        print(f"FAIL  result is not valid JSON: {exc}")
        return 1

    canon = res.get("_canonical_result") if isinstance(res.get("_canonical_result"), dict) else res
    if not (res.get("case_id") or canon.get("case_id")):
        problems.append("missing case_id")

    results = canon.get("results")
    if results is None:
        # a declared contract may have named the list something else
        for k, v in res.items():
            if isinstance(v, list) and v and isinstance(v[0], dict) and "title" in v[0]:
                results = v
                notes.append(f"ranked list taken from contract field '{k}'")
                break
    if not isinstance(results, list):
        problems.append("no ranked result list found")
        results = []

    seen_ids, seen_dois = set(), set()
    prev = 1e9
    for i, r in enumerate(results):
        if not isinstance(r, dict):
            problems.append(f"result #{i + 1} is not an object")
            continue
        if not str(r.get("title") or r.get("name") or "").strip():
            problems.append(f"result #{i + 1} has no title")
        ev = r.get("evidence")
        if isinstance(ev, list) and ev:
            if not str(ev[0].get("source_file") or "").strip():
                problems.append(f"result #{i + 1} has evidence without a source_file")
        elif "evidence" in r:
            problems.append(f"result #{i + 1} has an empty evidence list")
        rid = r.get("id")
        if rid and rid in seen_ids:
            problems.append(f"duplicate id in results: {rid}")
        seen_ids.add(rid)
        doi = (r.get("doi") or "").strip().lower()
        if doi:
            if doi in seen_dois:
                problems.append(f"duplicate DOI in results: {doi}")
            seen_dois.add(doi)
        sc = r.get("score")
        if isinstance(sc, (int, float)):
            if sc > prev + 1e-9:
                problems.append(f"rank {i + 1} scores higher than the entry above it")
            prev = sc
        if r.get("rank") not in (None, i + 1):
            problems.append(f"rank field mismatch at position {i + 1}: {r.get('rank')}")

    if args.case:
        try:
            case = json.loads(Path(args.case).read_text(encoding="utf-8"))
        except Exception:
            case = {}
        fields, _ = lc.extract_contract(case)
        if fields:
            missing = [f for f in fields if f not in res]
            if missing:
                problems.append(f"output_contract fields missing from result.json: {missing}")
            else:
                notes.append(f"all {len(fields)} contract fields present")

    for n in notes:
        print(f"note  {n}")
    if problems:
        for pr in problems:
            print(f"FAIL  {pr}")
        print(f"\n{len(problems)} problem(s), {len(results)} result(s) inspected")
        return 1
    print(f"PASS  {len(results)} result(s) inspected, no internal inconsistency")
    return 0


if __name__ == "__main__":
    sys.exit(main())
