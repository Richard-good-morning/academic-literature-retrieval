#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""run_tests.py -- self-contained regression tests for the retrieval skill.

    python3 tests/run_tests.py

Builds throw-away synthetic cases in a temp directory (Crossref-shaped JSON,
Europe PMC-shaped JSON, HTML metadata, a Markdown note, a broken JSON, a
duplicate DOI across two sources) and checks the pipeline end to end.
No network, no external fixtures, no writes outside the temp directory.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"

CROSSREF = {
    "message": {"items": [
        {"DOI": "10.5555/t.001", "type": "journal-article",
         "title": ["Graph neural networks for molecular property prediction"],
         "author": [{"given": "A", "family": "Alpha"}], "issued": {"date-parts": [[2021]]},
         "container-title": ["J. Test Chem."],
         "abstract": "Message passing networks beat descriptor baselines on large molecular datasets.",
         "subject": ["graph neural network"]},
        {"DOI": "10.5555/t.002", "type": "journal-article",
         "title": ["Descriptor baselines for QSAR remain competitive"],
         "author": [{"given": "B", "family": "Beta"}], "issued": {"date-parts": [[2019]]},
         "container-title": ["QSAR Lett."],
         "abstract": "Fingerprint models match graph convolutions below five hundred molecules."},
    ]}
}

EUROPEPMC = {"resultList": {"result": [
    {"id": "X1", "pmid": "1001",
     "title": "Graph neural networks for molecular property prediction",  # duplicate DOI below
     "authorString": "Alpha, A.", "pubYear": "2021", "journalTitle": "J. Test Chem.",
     "doi": "10.5555/t.001", "abstractText": "Duplicate record of the same paper."},
    {"id": "X2", "title": "Uncertainty quantification in molecular property models",
     "authorString": "Gamma, C.; Delta, D.", "pubYear": "2020", "journalTitle": "ChemML",
     "abstractText": "Calibrated uncertainty matters more than mean accuracy for synthesis decisions."},
]}}

HTML = """<html><head>
<meta name="citation_title" content="Over-smoothing in deep message passing networks">
<meta name="citation_author" content="Epsilon, E.">
<meta name="citation_publication_date" content="2022/03/01">
<meta name="citation_journal_title" content="Graph Learning">
<meta name="citation_doi" content="10.5555/t.003">
<meta name="description" content="Deep message passing erases local chemistry; residual connections mitigate it.">
</head></html>"""

NOTE = """---
title: Working note on graph representations
authors: curation group
year: 2024
---
Which results survive scaffold splits? Tracks the disagreement about graph models.
"""


def write(p: Path, text: str):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")


def run(script, *args):
    cmd = [sys.executable, str(SCRIPTS / script), *map(str, args)]
    r = subprocess.run(cmd, capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    return r.returncode, r.stdout + r.stderr


def main():
    failures = []
    tmp = Path.cwd() / f".litsearch-test-{os.getpid()}"
    tmp.mkdir(parents=True, exist_ok=True)
    print(f"workspace: {tmp}")

    # ---------- case A: rich contract ----------
    case_a = tmp / "a"
    write(case_a / "case.json", json.dumps({
        "case_id": "test-a",
        "research_question": "Do graph neural networks beat descriptor models for molecular property prediction?",
        "materials": ["materials"],
        "output_contract": {"fields": ["case_id", "candidates", "mining_steps", "evidence", "status"]},
    }))
    write(case_a / "materials/crossref.json", json.dumps(CROSSREF))
    write(case_a / "materials/epmc.json", json.dumps(EUROPEPMC))
    write(case_a / "materials/page.html", HTML)
    write(case_a / "materials/note.md", NOTE)
    write(case_a / "materials/broken.json", "{ not json")

    code, out = run("litsearch.py", "--case", case_a / "case.json", "--out", case_a / "out")
    res = json.loads((case_a / "out" / "result.json").read_text(encoding="utf-8"))
    if code != 0:
        failures.append(f"case A exited {code}: {out[-400:]}")
    if res.get("case_id") != "test-a":
        failures.append("case A lost case_id")
    cands = res.get("candidates") or []
    if len(cands) < 3:
        failures.append(f"case A returned only {len(cands)} candidates")
    if not cands or "graph neural network" not in cands[0]["title"].lower():
        failures.append("case A top result is not the graph-network paper")
    dois = [c.get("doi", "").lower() for c in cands if c.get("doi")]
    if len(dois) != len(set(dois)):
        failures.append("case A kept a duplicate DOI")
    if any("10.5555/t.001" == d for d in dois) is False:
        failures.append("case A lost the duplicated paper entirely")
    for c in cands:
        sf = c["evidence"][0]["source_file"]
        if not (case_a / "materials" / Path(sf).name).exists():
            failures.append(f"case A evidence points at a missing file: {sf}")
    if not (case_a / "out" / "retrieval_log.jsonl").is_file():
        failures.append("case A did not write retrieval_log.jsonl")
    code, out = run("selfcheck.py", "--result", case_a / "out" / "result.json", "--case", case_a / "case.json")
    if code != 0:
        failures.append(f"case A selfcheck failed: {out[-400:]}")
    if res.get("_contract_coverage", {}).get("coverage", 0) < 1.0:
        failures.append("case A contract coverage below 100%")

    # ---------- case B: json-schema contract + no materials ----------
    case_b = tmp / "b"
    write(case_b / "case.json", json.dumps({
        "case_id": "test-b",
        "input": {"question": "anything at all"},
        "materials": ["empty"],
        "output_contract": {"properties": {"case_id": {}, "ranked_papers": {}, "run_state": {}}},
    }))
    (case_b / "empty").mkdir(parents=True)
    code, out = run("litsearch.py", "--case", case_b / "case.json", "--out", case_b / "out")
    res = json.loads((case_b / "out" / "result.json").read_text(encoding="utf-8"))
    if res.get("run_state") != "no_corpus":
        failures.append(f"case B run_state should be no_corpus, got {res.get('run_state')!r}")
    if res.get("ranked_papers") != []:
        failures.append("case B should return an empty ranked list")
    code, out = run("selfcheck.py", "--result", case_b / "out" / "result.json", "--case", case_b / "case.json")
    if code != 0:
        failures.append(f"case B selfcheck failed: {out[-300:]}")

    # ---------- case C: Chinese contract field names ----------
    case_c = tmp / "c"
    write(case_c / "case.json", json.dumps({
        "case_id": "test-c",
        "research_question": "图神经网络如何用于分子性质预测？",
        "materials": ["../a/materials"],
        "output_contract": {"fields": ["案例编号", "检索结果", "证据记录", "状态说明"]},
    }, ensure_ascii=False))
    code, out = run("litsearch.py", "--case", case_c / "case.json", "--out", case_c / "out")
    res = json.loads((case_c / "out" / "result.json").read_text(encoding="utf-8"))
    for f in ("案例编号", "检索结果", "证据记录", "状态说明"):
        if f not in res:
            failures.append(f"case C missing contract field {f}")
    if not res.get("检索结果"):
        failures.append("case C Chinese question failed to retrieve via the lexicon bridge")

    # ---------- case D: inspect script runs ----------
    code, out = run("inspect_case.py", "--case", case_a / "case.json")
    if code != 0 or "records parsed" not in out:
        failures.append(f"inspect_case failed: {out[-300:]}")

    # ---------- case E: explicit year constraint ----------
    case_e = tmp / "e"
    write(case_e / "case.json", json.dumps({
        "case_id": "test-e",
        "research_question": "graph neural networks molecular property prediction descriptor baselines",
        "materials": ["../a/materials"],
        "constraints": {"year_from": 2020},
        "output_contract": {"fields": ["case_id", "candidates", "status"]},
    }))
    code, out = run("litsearch.py", "--case", case_e / "case.json", "--out", case_e / "out")
    res = json.loads((case_e / "out" / "result.json").read_text(encoding="utf-8"))
    years = [int(c["year"]) for c in res["candidates"] if str(c.get("year", "")).isdigit()]
    if any(y < 2020 for y in years):
        failures.append(f"case E kept a pre-2020 record although the year constraint was set: {years}")
    log = (case_e / "out" / "retrieval_log.jsonl").read_text(encoding="utf-8")
    if "year constraint" not in log:
        failures.append("case E did not record why the pre-2020 record was filtered")

    # ---------- case F: organizer workflow files + new audit fields ----------
    case_f = tmp / "f"
    write(case_f / "case.json", json.dumps({
        "case_id": "test-f",
        "research_question": "Do graph neural networks beat descriptor models for molecular property prediction?",
        "materials": ["../a/materials"],
        "output_contract": {"fields": ["case_id", "candidates", "query_plan",
                                       "workflow", "quality_checks", "evidence", "status"]},
    }))
    write(case_f / "import_state.json", json.dumps({
        "imported": 3, "skipped": 1, "failed": 1,
        "items": [{"id": "10.5555/t.001", "status": "imported"},
                  {"id": "10.5555/t.009", "status": "failed"}],
    }))
    write(case_f / "reference_graph.json", json.dumps({
        "edges": [{"source": "10.5555/t.001", "target": "10.5555/t.003"}]
    }))
    write(case_f / "query_log.jsonl",
          '{"query": "message passing molecular property", "round": 1}\n'
          '{"query": "descriptor baselines", "round": 2}\n')
    code, out = run("litsearch.py", "--case", case_f / "case.json", "--out", case_f / "out")
    res = json.loads((case_f / "out" / "result.json").read_text(encoding="utf-8"))
    if code != 0:
        failures.append(f"case F exited {code}: {out[-400:]}")
    if res.get("_contract_coverage", {}).get("coverage", 0) < 1.0:
        failures.append("case F contract coverage below 100%")
    wf = res.get("workflow") or {}
    if wf.get("reference_graph_edges") != 1:
        failures.append(f"case F did not read the reference graph: {wf!r}")
    counts = (wf.get("import_state") or {}).get("counts") or {}
    if counts.get("failed") != 1 or counts.get("skipped") != 1:
        failures.append(f"case F import state counts wrong: {counts!r}")
    qp = res.get("query_plan") or {}
    if not isinstance(qp, dict) or not qp.get("iterations"):
        failures.append("case F query_plan went missing its iterations")
    qc = res.get("quality_checks") or {}
    if not qc.get("passed"):
        failures.append(f"case F quality checks did not pass: {qc!r}")
    if not all(c.get("evidence") for c in res.get("candidates") or []):
        failures.append("case F left a candidate without evidence")
    if len(res.get("evidence") or []) < len(res.get("candidates") or []):
        failures.append("case F evidence index is shorter than the candidate list")

    # ---------- case G: corrupt corpus only ----------
    case_g = tmp / "g"
    write(case_g / "case.json", json.dumps({
        "case_id": "test-g",
        "research_question": "graph neural networks molecular property",
        "materials": ["materials"],
    }))
    write(case_g / "materials/broken.json", "{ this is not json")
    write(case_g / "materials/also_broken.json", "[1, 2,")
    code, out = run("litsearch.py", "--case", case_g / "case.json", "--out", case_g / "out")
    res = json.loads((case_g / "out" / "result.json").read_text(encoding="utf-8"))
    if code != 0:
        failures.append(f"case G exited {code}: {out[-300:]}")
    if res.get("status", {}).get("state") != "no_corpus":
        failures.append(f"case G should be no_corpus, got {res.get('status')!r}")
    if not res.get("status", {}).get("errors"):
        failures.append("case G did not report the unreadable files")
    if res.get("results"):
        failures.append("case G invented results from a corrupt corpus")

    # ---------- case H: strict selfcheck accepts a clean result ----------
    case_f_missing = not (case_f / "out" / "result.json").is_file()
    if case_f_missing:
        failures.append("case F result missing before strict selfcheck")
    else:
        code, out = run("selfcheck.py", "--result", case_f / "out" / "result.json",
                        "--case", case_f / "case.json", "--strict")
        if code != 0:
            failures.append(f"strict selfcheck rejected a clean result: {out[-400:]}")

        # ---------- case I: strict selfcheck rejects a broken evidence path ----------
        tampered = json.loads((case_f / "out" / "result.json").read_text(encoding="utf-8"))
        tampered["candidates"][0]["evidence"][0]["source_file"] = "materials/does-not-exist.json"
        write(case_f / "out" / "tampered.json", json.dumps(tampered, ensure_ascii=False))
        code, out = run("selfcheck.py", "--result", case_f / "out" / "tampered.json",
                        "--case", case_f / "case.json", "--strict")
        if code == 0:
            failures.append("strict selfcheck accepted an evidence path that does not exist")
        elif "missing file" not in out:
            failures.append(f"strict selfcheck failed for the wrong reason: {out[-300:]}")

    print()
    if failures:
        for f in failures:
            print("FAIL:", f)
        print(f"\n{len(failures)} failure(s)")
        return 1
    print("all tests passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
