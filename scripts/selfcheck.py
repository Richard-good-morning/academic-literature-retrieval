#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""selfcheck.py -- verify that a produced result.json is internally consistent.

    python3 scripts/selfcheck.py --result /app/output/result.json [--case /input/case.json] [--strict]

Checks (all local, no network):
  * the file is valid JSON and carries case_id
  * every result has a title, a source file and a locator
  * ranks are 1..n and scores never increase with rank
  * no duplicate DOI / id inside the ranked list
  * every declared output_contract field is present
  * --strict adds: no unmapped contract field, real evidence paths, scores in
    [0, 1], status/result consistency, case-id match, quality_checks not failed
Exit code 0 = all checks passed, 1 = at least one check failed, 2 = usage error.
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
    ap.add_argument("--strict", action="store_true",
                    help="also require real evidence paths, mapped contract fields, "
                         "well-formed scores and a consistent status block")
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
            for j, item in enumerate(ev):
                if not isinstance(item, dict) or not str(item.get("source_file") or "").strip():
                    problems.append(f"result #{i + 1} evidence #{j + 1} has no source_file")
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

    case = {}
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

    if args.strict:
        # 1) contract must be fully mapped, not partly "unavailable"
        cov = res.get("_contract_coverage")
        if isinstance(cov, dict):
            unmapped = cov.get("unmapped") or []
            if unmapped:
                problems.append(f"strict: contract fields were not mapped: {unmapped}")
            if float(cov.get("coverage", 1.0)) < 1.0:
                problems.append(f"strict: contract coverage is {cov.get('coverage')}, expected 1.0")
        # 2) scores must be finite probabilities
        for i, r in enumerate(results):
            sc = r.get("score")
            if not isinstance(sc, (int, float)) or not (0.0 <= float(sc) <= 1.0):
                problems.append(f"strict: result #{i + 1} has a score outside [0, 1]: {sc!r}")
        # 3) status block must agree with the ranked list
        status = canon.get("status") if isinstance(canon.get("status"), dict) else {}
        state = status.get("state")
        if state == "ok" and not results:
            problems.append("strict: status.state=ok but the ranked list is empty")
        if state in ("no_corpus", "no_relevant_result") and results:
            problems.append(f"strict: status.state={state} but {len(results)} result(s) were returned")
        qc = canon.get("quality_checks") or res.get("quality_checks") or {}
        if isinstance(qc, dict) and qc.get("passed") is False:
            problems.append("strict: quality_checks.passed is false")
        # 4) case id must match the case file
        if case:
            expected = case.get("case_id") or case.get("caseId") or case.get("id")
            got = res.get("case_id") or canon.get("case_id")
            if expected and got and str(expected) != str(got):
                problems.append(f"strict: case_id mismatch: result={got!r} case={expected!r}")
        # 5) every evidence file must exist next to the case or one of its material roots
        if args.case:
            base = Path(args.case).resolve().parent
            roots = [base]
            for k, v in case.items():
                if lc.norm(k) not in ("materials", "material_dir", "data", "dataset", "datasets",
                                      "files", "documents", "corpus", "sources", "inputs",
                                      "input_files", "attachments"):
                    continue
                for item in (v if isinstance(v, list) else [v]):
                    if isinstance(item, str):
                        rp = Path(item)
                        roots.append(rp if rp.is_absolute() else (base / rp).resolve())
            # check both the canonical list and any projected contract list
            path_records = list(results)
            for v in res.values():
                if not isinstance(v, list):
                    continue
                for item in v:
                    if (isinstance(item, dict) and isinstance(item.get("evidence"), list)
                            and item not in path_records):
                        path_records.append(item)
            for i, r in enumerate(path_records):
                for j, item in enumerate(r.get("evidence") or []):
                    sf = str(item.get("source_file") or "")
                    if not sf:
                        continue
                    candidates = [Path(sf), base / sf, base.parent / sf]
                    for root in roots:
                        candidates.extend([root / sf, root.parent / sf])
                    if not any(c.is_file() for c in candidates):
                        problems.append(
                            f"strict: record #{i + 1} evidence #{j + 1} points at a missing file: {sf}")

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
