#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""litcore -- offline, source-bound academic literature retrieval core.

Design goals
------------
1. Never invent a paper. Every record comes from a file that was actually read,
   and keeps the file path plus a locator so a reviewer can re-open it.
2. Work with whatever the case ships: Crossref / Europe PMC / OpenAlex JSON,
   JATS or Crossref XML, publisher HTML, PDF, RIS, BibTeX, Markdown/plain text.
3. Be honest about what could not be read: unparsable files, missing metadata,
   conflicting duplicates and an empty corpus are reported, not patched over.

Only the Python standard library is required. Optional third-party PDF readers
(pypdf / PyPDF2 / pdfminer) or a `pdftotext` binary are used when present.
"""

from __future__ import annotations

import difflib
import hashlib
import html as _html
import json
import math
import os
import re
import shutil
import subprocess
import sys
import unicodedata
from datetime import datetime, timezone
from pathlib import Path

VERSION = "1.2.2"

# --------------------------------------------------------------------------
# text normalisation and tokenisation
# --------------------------------------------------------------------------

_CJK = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]+")
_LATIN = re.compile(r"[a-z0-9][a-z0-9\+\-#_\.]*[a-z0-9]|[a-z0-9]")
_DASH = re.compile(r"[\u2010-\u2015\u2212]")
_WS = re.compile(r"\s+")


def norm(s) -> str:
    """Unicode-normalise, unify dashes/quotes, lowercase, collapse whitespace."""
    if s is None:
        return ""
    s = _html.unescape(str(s))
    s = unicodedata.normalize("NFKC", s)
    s = _DASH.sub("-", s)
    s = s.replace("\u2018", "'").replace("\u2019", "'")
    s = s.replace("\u201c", '"').replace("\u201d", '"')
    s = s.replace("\u00a0", " ")
    return _WS.sub(" ", s).strip().lower()


def strip_tags(s) -> str:
    """Remove HTML/XML/JATS tags and collapse whitespace."""
    if s is None:
        return ""
    s = re.sub(r"<[^>]+>", " ", str(s))
    return _WS.sub(" ", _html.unescape(s)).strip()


_STOP = set("""
a an the and or but if then than that this these those of in on at to for from by with without into over under
as is are was were be been being it its their his her our your we they he she them us i you not no nor do does did
can could should would may might must will shall have has had also such more most other others between within
using used use based via towards toward across among during after before about around both each few many some
study studies paper papers article articles result results method methods show shows shown found find
""".split())

_ZH_STOP = set("的 了 和 与 及 或 在 对 中 上 下 为 是 有 被 把 从 到 等 这 那 其 之 以 于 而 也 都 就 我 们 研究 论文 文献".split())


def tokens(text) -> list:
    """Latin words (>=2 chars, digits kept) plus CJK unigrams and bigrams."""
    s = norm(text)
    out = []
    for run in _CJK.findall(s):
        if len(run) == 1:
            out.append(run)
        else:
            out.extend(run[i:i + 2] for i in range(len(run) - 1))
            if len(run) <= 4:
                out.append(run)
    for w in _LATIN.findall(s):
        if len(w) >= 2 or w.isdigit():
            out.append(w)
    return out


def content_tokens(text) -> list:
    return [t for t in tokens(text) if t not in _STOP and t not in _ZH_STOP]


# --------------------------------------------------------------------------
# lexicon (query expansion). Loaded from references/lexicon.json when present.
# --------------------------------------------------------------------------

_FALLBACK_SYNONYMS = {
    "machine learning": ["ml", "statistical learning", "机器学习"],
    "deep learning": ["neural network", "神经网络", "深度学习"],
    "large language model": ["llm", "large language models", "大语言模型"],
    "single cell rna sequencing": ["scrna-seq", "single-cell transcriptomics", "单细胞转录组"],
    "density functional theory": ["dft", "第一性原理", "first principles"],
    "mass spectrometry": ["ms", "质谱"],
    "nuclear magnetic resonance": ["nmr", "核磁共振"],
    "x-ray diffraction": ["xrd", "x射线衍射"],
    "cryo electron microscopy": ["cryo-em", "冷冻电镜"],
    "graph neural network": ["gnn", "图神经网络"],
    "reinforcement learning": ["rl", "强化学习"],
    "natural language processing": ["nlp", "自然语言处理"],
    "computer vision": ["cv", "计算机视觉"],
}

_FALLBACK_ABBREV = {
    "ml": "machine learning", "dl": "deep learning", "llm": "large language model",
    "nlp": "natural language processing", "cv": "computer vision",
    "gnn": "graph neural network", "rl": "reinforcement learning",
    "dft": "density functional theory", "nmr": "nuclear magnetic resonance",
    "xrd": "x-ray diffraction", "ms": "mass spectrometry",
    "scrna-seq": "single cell rna sequencing", "cryo-em": "cryo electron microscopy",
}


class Lexicon:
    def __init__(self, synonyms=None, abbrev=None):
        self.syn = {}
        for k, vs in (synonyms or _FALLBACK_SYNONYMS).items():
            key = norm(k)
            self.syn.setdefault(key, [])
            for v in vs:
                v = norm(v)
                if v and v != key and v not in self.syn[key]:
                    self.syn[key].append(v)
        self.abbrev = {norm(k): norm(v) for k, v in (abbrev or _FALLBACK_ABBREV).items()}
        # reverse index: variant -> canonical, so expansions work from any surface form
        self.alias = {}
        for k, vs in self.syn.items():
            self.alias.setdefault(k, k)
            for v in vs:
                self.alias.setdefault(v, k)

    @classmethod
    def load(cls, path):
        if path and Path(path).is_file():
            try:
                data = json.loads(Path(path).read_text(encoding="utf-8"))
                return cls(data.get("synonyms"), data.get("abbreviations"))
            except Exception:
                pass
        return cls()

    def expand(self, concept: str) -> list:
        c = norm(concept)
        canon = self.alias.get(c, c)
        out = []
        for v in [canon] + self.syn.get(canon, []):
            if v not in out:
                out.append(v)
        # abbreviation -> long form
        if c in self.abbrev:
            long = self.abbrev[c]
            if long not in out:
                out.append(long)
                out.extend(self.syn.get(long, []))
        return out


# --------------------------------------------------------------------------
# records
# --------------------------------------------------------------------------

IGNORED_CASE_KEYS = {
    # never read gold labels / whiteboards / answers: retrieval must be blind
    "gold", "gold_set", "goldset", "answer", "answers", "reference_answer",
    "reference_set", "refset", "relevant_docs", "relevance", "relevance_labels",
    "labels", "whiteboard", "ground_truth", "expected_result", "expected_results",
    "solution", "solutions", "rubric", "hidden_tests", "test_cases",
}


def _first(v):
    if isinstance(v, (list, tuple)):
        return v[0] if v else ""
    return v


def _as_list(v):
    if v is None:
        return []
    if isinstance(v, str):
        return [v]
    if isinstance(v, (list, tuple)):
        return [x for x in v if isinstance(x, (str, int, float))]
    return []


def _year_of(v) -> str:
    if v is None:
        return ""
    if isinstance(v, (int, float)):
        s = str(int(v))
        return s if 1500 <= int(v) <= 2200 else ""
    if isinstance(v, dict):  # crossref issued / published-print
        parts = v.get("date-parts") or v.get("date_parts")
        if parts and isinstance(parts, list) and isinstance(parts[0], list) and parts[0]:
            return _year_of(parts[0][0])
        for k in ("year", "value"):
            if k in v:
                return _year_of(v[k])
        return ""
    m = re.search(r"(1[5-9]\d\d|20\d\d|21\d\d)", str(v))
    return m.group(1) if m else ""


def _authors_of(v) -> list:
    out = []
    if isinstance(v, str):
        s = v.strip()
        if not s:
            return out
        if ";" in s:
            parts = s.split(";")
        elif " and " in s.lower():
            parts = re.split(r"\s+and\s+", s, flags=re.I)
        elif "," in s:
            parts = [p for p in s.split(",")]
            # "Ferreira, A., Zhang, W." -> re-join family/initials pairs
            joined, k = [], 0
            while k < len(parts):
                cur = parts[k].strip()
                nxt = parts[k + 1].strip() if k + 1 < len(parts) else ""
                if nxt and re.fullmatch(r"(?:[A-Z]\.?\s*){1,4}", nxt) and len(nxt) <= 8:
                    joined.append(f"{cur}, {nxt}")
                    k += 2
                else:
                    joined.append(cur)
                    k += 1
            parts = joined
        else:
            parts = [s]
        for part in parts:
            part = part.strip()
            if part and not re.fullmatch(r"\d+", part):
                out.append(part)
        return out
    if isinstance(v, dict):
        v = [v]
    if isinstance(v, list):
        for a in v:
            if isinstance(a, str):
                if a.strip():
                    out.append(a.strip())
            elif isinstance(a, dict):
                name = a.get("name") or a.get("display_name") or a.get("literal")
                if not name:
                    fam = a.get("family") or a.get("surname") or a.get("last") or ""
                    giv = a.get("given") or a.get("first") or a.get("initials") or ""
                    name = (f"{fam}, {giv}" if fam and giv else (fam or giv)).strip(", ")
                if not name and isinstance(a.get("author"), dict):
                    name = a["author"].get("display_name") or ""
                if name:
                    out.append(str(name).strip())
    return out


def _reconstruct_inverted(inv) -> str:
    """OpenAlex abstract_inverted_index -> plain text."""
    if not isinstance(inv, dict) or not inv:
        return ""
    pos = {}
    for word, idxs in inv.items():
        for i in idxs or []:
            pos[int(i)] = word
    return " ".join(pos[i] for i in sorted(pos))


def _clean_doi(doi) -> str:
    """Normalise a DOI: drop resolver prefixes, trailing punctuation, case."""
    if not doi:
        return ""
    s = str(doi).strip()
    s = re.sub(r"^(https?://(dx\.)?doi\.org/|doi:\s*)", "", s, flags=re.I)
    s = s.strip().strip(".,;:)]}\"'").strip()
    s = s.lower()
    m = re.match(r"(10\.\d{4,9}/\S+)", s)
    if not m:
        return ""
    # trailing prose after a DOI (e.g. "10.1/x (2021)") must not enter the id
    return re.split(r"\s", m.group(1))[0].rstrip(".,;:)]}\"'")


def _doi_list(v) -> list:
    """Extract DOIs from a Crossref/OpenAlex style reference or citation list."""
    out = []
    if v is None:
        return out
    if isinstance(v, dict):
        v = [v]
    if isinstance(v, str):
        d = _clean_doi(v)
        return [d] if d else []
    if isinstance(v, list):
        for item in v[:200]:
            if isinstance(item, str):
                d = _clean_doi(item)
            elif isinstance(item, dict):
                d = _clean_doi(item.get("DOI") or item.get("doi") or item.get("id"))
            else:
                d = ""
            if d and d not in out:
                out.append(d)
    return out


def _looks_like_record(d: dict) -> bool:
    if not isinstance(d, dict):
        return False
    has_title = any(k in d for k in ("title", "display_name", "ArticleTitle", "article-title"))
    has_id = any(k in d for k in ("DOI", "doi", "pmid", "PMID", "id", "pubmed_id"))
    has_bib = any(k in d for k in ("author", "authors", "issued", "year", "pubYear", "publication_year"))
    return bool(has_title and (has_id or has_bib))


def record_from_dict(d: dict, source: dict, idx: int) -> dict:
    """Map a heterogeneous metadata dict onto the canonical record shape."""
    title = _first(d.get("title") or d.get("display_name") or d.get("ArticleTitle")
                   or d.get("article-title") or d.get("name") or "")
    abstract = (d.get("abstract") or d.get("abstractText") or d.get("summary")
                or d.get("description") or "")
    if isinstance(abstract, dict):
        abstract = _reconstruct_inverted(abstract)
    abstract = strip_tags(abstract)
    doi = _clean_doi(d.get("DOI") or d.get("doi") or d.get("DOIUrl") or d.get("doi_url"))
    pmid = str(d.get("pmid") or d.get("PMID") or d.get("pubmed_id") or "").strip()
    venue = _first(d.get("container-title") or d.get("journalTitle") or d.get("journal")
                   or d.get("venue") or d.get("publication") or d.get("source_title") or "")
    if isinstance(venue, dict):
        venue = venue.get("display_name") or venue.get("title") or ""
    year = _year_of(d.get("issued") or d.get("published") or d.get("pubYear")
                    or d.get("publication_year") or d.get("year") or d.get("date"))
    authors = _authors_of(d.get("author") or d.get("authors") or d.get("authorString")
                          or d.get("author_list"))
    kws = d.get("keywords") or d.get("keyword") or d.get("subject") or d.get("concepts") or []
    if isinstance(kws, list):
        kws = [k.get("display_name") or k.get("name") if isinstance(k, dict) else str(k) for k in kws]
    else:
        kws = [str(kws)]
    url = d.get("URL") or d.get("url") or d.get("link") or ""
    if isinstance(url, list):
        url = _first(url)
    if isinstance(url, dict):
        url = url.get("URL") or url.get("url") or ""
    rec = {
        "title": strip_tags(_first(title)),
        "authors": authors,
        "year": year,
        "venue": strip_tags(str(_first(venue))),
        "doi": doi,
        "pmid": pmid,
        "abstract": abstract,
        "keywords": [strip_tags(str(k)) for k in kws if str(k).strip()][:40],
        "url": str(url),
        "type": str(d.get("type") or d.get("pubType") or "journal-article"),
        "source": source,
        "raw_keys": sorted(list(d.keys()))[:40],
        "references": _doi_list(d.get("reference") or d.get("references") or d.get("reference_list")),
        "cited_by": _doi_list(d.get("cited_by") or d.get("citations") or d.get("is-referenced-by")),
    }
    rec["id"] = _make_id(rec)
    rec["quality"] = _quality(rec)
    rec["_idx"] = idx
    return rec


def record_from_text(title, text, source, idx, authors=None, year="", venue="", doi="", keywords=None):
    rec = {
        "title": strip_tags(title or ""),
        "authors": authors or [],
        "year": _year_of(year),
        "venue": strip_tags(venue or ""),
        "doi": _clean_doi(doi),
        "pmid": "",
        "abstract": strip_tags(text or ""),
        "keywords": keywords or [],
        "url": "",
        "type": "document",
        "source": source,
        "raw_keys": [],
        "references": [],
        "cited_by": [],
        "id": "",
        "quality": {},
        "_idx": idx,
    }
    rec["id"] = _make_id(rec)
    rec["quality"] = _quality(rec)
    return rec


def _make_id(rec) -> str:
    if rec.get("doi"):
        return "doi:" + rec["doi"].lower()
    if rec.get("pmid"):
        return "pmid:" + str(rec["pmid"])
    h = hashlib.sha1((norm(rec.get("title", "")) + "|" + str(rec.get("year", ""))).encode("utf-8")).hexdigest()[:12]
    return "rec:" + h


def _quality(rec) -> dict:
    q = {
        "has_title": bool(rec.get("title")),
        "has_authors": bool(rec.get("authors")),
        "has_year": bool(rec.get("year")),
        "has_venue": bool(rec.get("venue")),
        "has_doi": bool(rec.get("doi")),
        "has_abstract": bool(rec.get("abstract")),
    }
    q["missing"] = [k[4:] for k, v in q.items() if not v]
    q["completeness"] = round(sum(1 for k, v in q.items() if k != "missing" and v) / 6.0, 3)
    return q


# --------------------------------------------------------------------------
# parsers
# --------------------------------------------------------------------------

def _walk_records(node, source, out, depth=0, ptr=""):
    if depth > 12:
        return
    if isinstance(node, dict):
        if _looks_like_record(node):
            src = dict(source)
            src["locator"] = ptr or source.get("locator", "")
            out.append(record_from_dict(node, src, len(out)))
            return
        for k, v in node.items():
            if norm(k) in IGNORED_CASE_KEYS:
                continue
            _walk_records(v, source, out, depth + 1, f"{ptr}/{k}")
    elif isinstance(node, list):
        for i, v in enumerate(node):
            _walk_records(v, source, out, depth + 1, f"{ptr}/{i}")


def parse_json_file(path: Path, rel: str):
    raw = path.read_text(encoding="utf-8-sig", errors="replace")
    data = json.loads(raw)
    out = []
    _walk_records(data, {"path": rel, "kind": "json", "locator": "$"}, out)
    return out


def parse_jsonl_file(path: Path, rel: str):
    out = []
    with path.open("r", encoding="utf-8-sig", errors="replace") as fh:
        for ln, line in enumerate(fh, 1):
            line = line.strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
            except Exception:
                continue
            before = len(out)
            _walk_records(obj, {"path": rel, "kind": "jsonl", "locator": f"line {ln}"}, out)
            for r in out[before:]:
                r["source"]["locator"] = f"line {ln}"
    return out


_LOCAL = re.compile(r"\{[^}]*\}")


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1].lower()


def parse_xml_file(path: Path, rel: str):
    import xml.etree.ElementTree as ET
    try:
        tree = ET.parse(str(path))
    except Exception:
        return []
    root = tree.getroot()
    recs = []
    candidates = [e for e in root.iter() if _local(e.tag) in
                  ("article", "journal_article", "record", "result", "entry", "crossref")]
    if not candidates:
        candidates = [root]
    for elem in candidates:
        fields = {}
        for child in elem.iter():
            name = _local(child.tag)
            txt = (child.text or "").strip()
            if not txt:
                continue
            if name in ("article-title", "title", "articletitle") and "title" not in fields:
                fields["title"] = txt
            elif name in ("journal-title", "journaltitle") and "venue" not in fields:
                fields["venue"] = txt
            elif name == "surname" and "author" not in fields:
                fields["author"] = txt
            elif name in ("year", "pub-year") and "year" not in fields:
                fields["year"] = txt
            elif name in ("abstract", "abstracttext") and "abstract" not in fields:
                fields["abstract"] = "".join(child.itertext())
            elif name in ("article-id", "doi") and "doi" not in fields:
                if name == "doi" or child.attrib.get("pub-id-type") == "doi":
                    fields["doi"] = txt
            elif name in ("article-id",) and child.attrib.get("pub-id-type") in ("pmid", "pmcid"):
                fields["pmid"] = txt
        if not fields.get("title"):
            continue
        rec = record_from_text(fields.get("title"), fields.get("abstract", ""),
                               {"path": rel, "kind": "xml", "locator": elem.tag},
                               len(recs), authors=[fields["author"]] if fields.get("author") else [],
                               year=fields.get("year", ""), venue=fields.get("venue", ""),
                               doi=fields.get("doi", ""))
        rec["pmid"] = fields.get("pmid", "")
        recs.append(rec)
    return recs


_META = re.compile(r"<meta\s+[^>]*?(?:name|property)\s*=\s*[\"']([^\"']+)[\"'][^>]*?content\s*=\s*[\"']([^\"']*)[\"']", re.I | re.S)
_META_R = re.compile(r"<meta\s+[^>]*?content\s*=\s*[\"']([^\"']*)[\"'][^>]*?(?:name|property)\s*=\s*[\"']([^\"']+)[\"']", re.I | re.S)


def parse_html_file(path: Path, rel: str):
    raw = path.read_text(encoding="utf-8", errors="replace")
    meta = {}
    for m in _META.finditer(raw):
        meta.setdefault(m.group(1).strip().lower(), _html.unescape(m.group(2)).strip())
    for m in _META_R.finditer(raw):
        meta.setdefault(m.group(2).strip().lower(), _html.unescape(m.group(1)).strip())

    def g(*keys):
        for k in keys:
            if meta.get(k):
                return meta[k]
        return ""

    title = g("citation_title", "dc.title", "og:title", "twitter:title")
    if not title:
        m = re.search(r"<title[^>]*>(.*?)</title>", raw, re.I | re.S)
        title = strip_tags(m.group(1)) if m else ""
    authors = [v for k, v in meta.items() if k in ("citation_author", "dc.creator") and v]
    rec = record_from_text(
        title,
        g("citation_abstract", "dc.description", "description", "og:description"),
        {"path": rel, "kind": "html", "locator": "meta tags"},
        0,
        authors=authors,
        year=g("citation_publication_date", "citation_date", "dc.date", "article:published_time"),
        venue=g("citation_journal_title", "dc.source", "og:site_name"),
        doi=g("citation_doi", "dc.identifier"),
        keywords=[v for k, v in meta.items() if k in ("citation_keywords", "keywords")],
    )
    return [rec] if rec["title"] else []


def _pdf_stream_text(raw: bytes) -> str:
    """Very small content-stream text extractor (Tj / TJ / Td / T*)."""
    try:
        s = raw.decode("latin-1")
    except Exception:
        return ""
    pieces, buf = [], []
    token = re.compile(r"\((?:\\.|[^\\()])*\)|<[0-9A-Fa-f\s]+>|T[djJ*]|'|\"|ET")
    for m in token.finditer(s):
        t = m.group(0)
        if t.startswith("("):
            body = t[1:-1]
            body = re.sub(r"\\([nrtbf()\\])", lambda x: {"n": "\n", "r": "\n", "t": "\t",
                                                         "b": "", "f": ""}.get(x.group(1), x.group(1)), body)
            body = re.sub(r"\\([0-7]{1,3})", lambda x: chr(int(x.group(1), 8)), body)
            buf.append(body)
        elif t.startswith("<") and not t.startswith("<!"):
            hexs = re.sub(r"\s+", "", t[1:-1])
            try:
                b = bytes.fromhex(hexs if len(hexs) % 2 == 0 else hexs + "0")
                txt = b.decode("utf-16-be", "ignore") if b[:2] == b"\xfe\xff" else b.decode("latin-1", "ignore")
                buf.append(txt)
            except Exception:
                pass
        elif t in ("Td", "TD", "T*", "ET", "'", '"'):
            if buf:
                pieces.append("".join(buf))
                buf = []
    if buf:
        pieces.append("".join(buf))
    return " ".join(p for p in pieces if p.strip())


def _pdf_simple_text(path: Path) -> str:
    """Fallback extractor: inflate FlateDecode streams and read text operators."""
    import zlib
    try:
        data = path.read_bytes()
    except Exception:
        return ""
    chunks = []
    for m in re.finditer(rb"stream\r?\n(.*?)\r?\nendstream", data, re.S):
        raw = m.group(1)
        for candidate in (raw, raw.rstrip(b"\r\n")):
            try:
                inflated = zlib.decompress(candidate)
            except Exception:
                continue
            if b"BT" in inflated or b"Tj" in inflated or b"TJ" in inflated:
                txt = _pdf_stream_text(inflated)
                if txt.strip():
                    chunks.append(txt)
                break
    return "\n".join(chunks)


def _pdf_text_via_python(path: Path) -> str:
    try:
        import pypdf  # type: ignore
        r = pypdf.PdfReader(str(path))
        return "\n".join((p.extract_text() or "") for p in r.pages[:20])
    except Exception:
        pass
    try:
        import PyPDF2  # type: ignore
        r = PyPDF2.PdfReader(str(path))
        return "\n".join((p.extract_text() or "") for p in r.pages[:20])
    except Exception:
        pass
    try:
        from pdfminer.high_level import extract_text  # type: ignore
        return extract_text(str(path), maxpages=20) or ""
    except Exception:
        pass
    exe = shutil.which("pdftotext")
    if exe:
        try:
            out = subprocess.run([exe, "-l", "20", str(path), "-"], capture_output=True,
                                 timeout=60)
            if out.returncode == 0:
                return out.stdout.decode("utf-8", "replace")
        except Exception:
            pass
    return _pdf_simple_text(path)


def parse_pdf_file(path: Path, rel: str):
    text = _pdf_text_via_python(path)
    if not text.strip():
        return []  # caller records the unreadable file honestly
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    title = ""
    for ln in lines[:12]:
        if 20 <= len(ln) <= 300 and not re.search(r"^(abstract|keywords|doi|http)", ln, re.I):
            title = ln
            break
    if not title:
        title = path.stem
    year = ""
    m = re.search(r"(19|20)\d\d", text[:3000])
    if m:
        year = m.group(0)
    doi = ""
    m = re.search(r"10\.\d{4,9}/[^\s\"<>]+", text)
    if m:
        doi = m.group(0).rstrip(".,;)")
    return [record_from_text(title, text[:20000], {"path": rel, "kind": "pdf", "locator": "extracted text"},
                             0, year=year, doi=doi)]


def parse_ris_file(path: Path, rel: str):
    recs, cur = [], {}
    tagmap = {"TI": "title", "T1": "title", "AU": "authors", "A1": "authors", "PY": "year",
              "Y1": "year", "JO": "venue", "JF": "venue", "T2": "venue", "DO": "doi",
              "AB": "abstract", "N2": "abstract", "KW": "keywords", "UR": "url"}
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        m = re.match(r"^([A-Z][A-Z0-9])\s{1,2}-?\s?(.*)$", line)
        if not m:
            continue
        tag, val = m.group(1), m.group(2).strip()
        if tag == "ER":
            if cur.get("title"):
                recs.append(cur)
            cur = {}
        elif tag in tagmap:
            key = tagmap[tag]
            if key in ("authors", "keywords"):
                cur.setdefault(key, []).append(val)
            else:
                cur.setdefault(key, val)
    if cur.get("title"):
        recs.append(cur)
    return [record_from_text(r.get("title"), r.get("abstract", ""),
                             {"path": rel, "kind": "ris", "locator": "RIS record"}, i,
                             authors=r.get("authors"), year=r.get("year", ""),
                             venue=r.get("venue", ""), doi=r.get("doi", ""),
                             keywords=r.get("keywords"))
            for i, r in enumerate(recs)]


def parse_bib_file(path: Path, rel: str):
    raw = path.read_text(encoding="utf-8", errors="replace")
    recs = []
    for m in re.finditer(r"@(\w+)\s*\{([^,]*),(.*?)\n\}", raw, re.S):
        body = m.group(3)
        f = dict((k.lower(), v.strip().strip("{}").strip())
                 for k, v in re.findall(r"(\w+)\s*=\s*\{([^{}]*(?:\{[^{}]*\}[^{}]*)*)\}", body))
        recs.append(record_from_text(f.get("title", ""), f.get("abstract", ""),
                                     {"path": rel, "kind": "bibtex", "locator": m.group(2)}, len(recs),
                                     authors=[a.strip() for a in f.get("author", "").split(" and ") if a.strip()],
                                     year=f.get("year", ""), venue=f.get("journal") or f.get("booktitle", ""),
                                     doi=f.get("doi", ""), keywords=[f["keywords"]] if f.get("keywords") else None))
    return [r for r in recs if r["title"]]


def parse_text_file(path: Path, rel: str):
    raw = path.read_text(encoding="utf-8", errors="replace")
    meta = {}
    m = re.match(r"^---\s*\n(.*?)\n---\s*\n", raw, re.S)
    if m:
        for line in m.group(1).splitlines():
            if ":" in line:
                k, v = line.split(":", 1)
                meta[k.strip().lower()] = v.strip().strip('"\'')
        raw = raw[m.end():]
    title = meta.get("title", "")
    if not title:
        h = re.search(r"^#\s+(.+)$", raw, re.M)
        title = h.group(1).strip() if h else path.stem
    authors = [a.strip() for a in meta.get("authors", "").split(",") if a.strip()]
    return [record_from_text(title, raw[:30000], {"path": rel, "kind": "text", "locator": "whole file"},
                             0, authors=authors, year=meta.get("year", ""),
                             venue=meta.get("journal") or meta.get("venue", ""),
                             doi=meta.get("doi", ""),
                             keywords=[k.strip() for k in meta.get("keywords", "").split(",") if k.strip()])]


def parse_csv_file(path: Path, rel: str):
    """Library exports / catalogues: title, authors, year, venue, doi, abstract, keywords."""
    import csv
    delim = "\t" if path.suffix.lower() == ".tsv" else ","
    try:
        with path.open("r", encoding="utf-8-sig", errors="replace", newline="") as fh:
            rows = list(csv.DictReader(fh, delimiter=delim))
    except Exception:
        return []
    if not rows:
        return []
    cols = {norm(k): k for k in rows[0].keys() if k}

    def col(*names):
        for n in names:
            if n in cols:
                return cols[n]
        for k in cols:
            if any(n in k for n in names):
                return cols[k]
        return None

    c_title = col("title", "题名", "篇名", "name")
    if not c_title:
        return []
    c_auth = col("author", "作者", "creator")
    c_year = col("year", "年份", "date", "年")
    c_venue = col("journal", "venue", "source", "期刊", "来源")
    c_doi = col("doi")
    c_abs = col("abstract", "摘要", "summary")
    c_kw = col("keyword", "关键词", "subject")
    recs = []
    for i, row in enumerate(rows):
        def g(c):
            return (row.get(c) or "").strip() if c else ""
        rec = record_from_text(g(c_title), g(c_abs),
                               {"path": rel, "kind": "csv", "locator": f"row {i + 2}"}, i,
                               authors=_authors_of(g(c_auth)), year=g(c_year),
                               venue=g(c_venue), doi=g(c_doi),
                               keywords=[k.strip() for k in g(c_kw).replace(";", ",").split(",") if k.strip()])
        if rec["title"]:
            recs.append(rec)
    return recs


PARSERS = {
    ".json": parse_json_file, ".jsonl": parse_jsonl_file, ".ndjson": parse_jsonl_file,
    ".xml": parse_xml_file, ".jats": parse_xml_file, ".nxml": parse_xml_file,
    ".html": parse_html_file, ".htm": parse_html_file,
    ".pdf": parse_pdf_file, ".ris": parse_ris_file, ".bib": parse_bib_file,
    ".csv": parse_csv_file, ".tsv": parse_csv_file,
    ".txt": parse_text_file, ".md": parse_text_file, ".markdown": parse_text_file,
}

_SKIP_DIRS = {".git", "node_modules", "__pycache__", ".venv", "venv", ".mypy_cache", ".pytest_cache"}
# the task statement is an instruction, not a document to retrieve
_SKIP_FILES = {"task.md"}
_MAX_BYTES = 25 * 1024 * 1024


def iter_files(root: Path):
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d.lower() not in _SKIP_DIRS]
        for fn in filenames:
            if fn.lower() in _SKIP_FILES:
                continue
            p = Path(dirpath) / fn
            try:
                if p.stat().st_size > _MAX_BYTES:
                    continue
            except OSError:
                continue
            yield p


def normalize_record(rec):
    """Final pass over a record: normalise DOI/PMID/year/authors, refresh id+quality."""
    if not isinstance(rec, dict):
        return rec
    rec["doi"] = _clean_doi(rec.get("doi"))
    if not rec["doi"]:
        m = re.search(r"10\.\d{4,9}/[^\s\"'<>]+", str(rec.get("url", "")))
        if m:
            rec["doi"] = _clean_doi(m.group(0))
    pmid = str(rec.get("pmid") or "").strip()
    rec["pmid"] = re.sub(r"\D", "", pmid) if pmid else ""
    rec["year"] = _year_of(rec.get("year"))
    rec["title"] = re.sub(r"\s+", " ", strip_tags(rec.get("title", ""))).strip(" .")
    authors, seen = [], set()
    for a in rec.get("authors") or []:
        s = strip_tags(str(a)).strip(" ,;")
        if s and s.lower() not in seen:
            seen.add(s.lower())
            authors.append(s)
    rec["authors"] = authors[:100]
    rec["venue"] = strip_tags(rec.get("venue", ""))
    kws, seen_kw = [], set()
    for k in rec.get("keywords") or []:
        s = strip_tags(str(k)).strip()
        if s and s.lower() not in seen_kw:
            seen_kw.add(s.lower())
            kws.append(s)
    rec["keywords"] = kws[:40]
    rec["id"] = _make_id(rec)
    rec["quality"] = _quality(rec)
    return rec


def build_corpus(roots, extra_records=None, log=None):
    """Read every supported file under *roots*. Returns (records, scan_report)."""
    records, scan = [], {"scanned": [], "parsed": {}, "unreadable": [], "unsupported": []}
    seen_paths = set()
    idx = 0
    for root in roots:
        root = Path(root)
        if not root.exists():
            scan["unreadable"].append({"path": str(root), "reason": "root does not exist"})
            continue
        files = [root] if root.is_file() else sorted(iter_files(root))
        for p in files:
            rel = str(p.relative_to(root)) if root.is_dir() else p.name
            key = str(p.resolve()).lower()
            if key in seen_paths:
                continue
            seen_paths.add(key)
            scan["scanned"].append(str(p))
            parser = PARSERS.get(p.suffix.lower())
            if parser is None:
                if p.suffix.lower() in (".png", ".jpg", ".jpeg", ".gif", ".zip", ".gz", ".zst"):
                    scan["unsupported"].append({"path": str(p), "reason": f"binary asset ({p.suffix})"})
                continue
            try:
                recs = parser(p, rel)
            except Exception as exc:  # corrupt file: report, never guess
                scan["unreadable"].append({"path": str(p), "reason": f"{type(exc).__name__}: {exc}"})
                continue
            if not recs and p.suffix.lower() == ".pdf":
                scan["unreadable"].append({"path": str(p), "reason": "no extractable text (scanned PDF? OCR needed)"})
                continue
            for r in recs:
                r = normalize_record(r)
                r["_idx"] = idx
                idx += 1
                records.append(r)
            if recs:
                scan["parsed"][str(p)] = len(recs)
    if extra_records:
        for r in extra_records:
            r = normalize_record(r)
            r.setdefault("source", {"path": "<agent-supplied>", "kind": "extra", "locator": "extra-json"})
            r["_idx"] = idx
            idx += 1
            records.append(r)
    return records, scan


# --------------------------------------------------------------------------
# index + BM25
# --------------------------------------------------------------------------

FIELD_WEIGHTS = {"title": 3.0, "keywords": 2.0, "abstract": 1.0, "venue": 0.8,
                 "authors": 0.4, "fulltext": 0.6}


class Index:
    def __init__(self, records):
        self.records = records
        self.fields = []           # per doc: dict field -> token list
        self.df = {}
        self.N = len(records)
        self.doclen = []
        for r in records:
            f = {
                "title": tokens(r.get("title", "")),
                "keywords": tokens(" ".join(r.get("keywords") or [])),
                "abstract": tokens(r.get("abstract", "")),
                "venue": tokens(r.get("venue", "")),
                "authors": tokens(" ".join(r.get("authors") or [])),
                "fulltext": [],
            }
            self.fields.append(f)
            dl = sum(FIELD_WEIGHTS[k] * len(v) for k, v in f.items())
            self.doclen.append(max(dl, 1.0))
            for term in set(t for v in f.values() for t in v):
                self.df[term] = self.df.get(term, 0) + 1
        self.avgdl = (sum(self.doclen) / self.N) if self.N else 1.0

    def idf(self, term):
        n = self.df.get(term, 0)
        return math.log(1 + (self.N - n + 0.5) / (n + 0.5))

    def score(self, q_terms, k1=1.4, b=0.75):
        scores = [0.0] * self.N
        if not self.N or not q_terms:
            return scores
        for i, f in enumerate(self.fields):
            dl = self.doclen[i]
            s = 0.0
            for term in q_terms:
                tf = sum(FIELD_WEIGHTS[k] * f[k].count(term) for k in FIELD_WEIGHTS)
                if tf <= 0:
                    continue
                s += self.idf(term) * (tf * (k1 + 1)) / (
                    tf + k1 * (1 - b + b * dl / self.avgdl))
            scores[i] = s
        return scores


# --------------------------------------------------------------------------
# query planning
# --------------------------------------------------------------------------

_CONCEPT_SPLIT = re.compile(
    r"[,;:\(\)\[\]\u3001\u3002\uff0c\uff1b\uff1a\uff08\uff09]"
    r"|(?:\bcompared\s+(?:with|to)\b|\bversus\b|\bvs\.?\b|\band\s+what\b"
    r"|\bwhat\s+limits\b|\bin\s+contrast\s+(?:to|with)\b|\bas\s+well\s+as\b"
    r"|\bsuch\s+as\b|\bbased\s+on\b|\bwith\s+respect\s+to\b"
    r"|\band\b|\bwith\b|\bfor\b|\busing\b|\bfrom\b|\binto\b)", re.I)

_LEAD_FILLER = re.compile(
    r"^(?:how|what|why|which|when|where|who|whom|whose|do|does|did|is|are|was|were|"
    r"can|could|should|would|will|shall|may|might|the|a|an|their|its|our|this|these|"
    r"those|there|here)\b[\s,:\-]*", re.I)
_TRAIL_FILLER = re.compile(r"[\s,:\-]+(?:and|or|with|for|to|of|in|on|the|a|an)$", re.I)


def clean_segment(seg):
    """Strip question fillers from a concept segment and reject non-concepts."""
    s = norm(seg)
    guard = 0
    while guard < 4:
        nxt = _LEAD_FILLER.sub("", s).strip()
        if nxt == s:
            break
        s = nxt
        guard += 1
    s = _TRAIL_FILLER.sub("", s).strip(" ,;:-")
    toks = content_tokens(s)
    if not (2 <= len(toks) <= 12):
        return ""
    if all(t.isdigit() for t in toks):
        return ""
    if re.search(r"[\u3400-\u4dbf\u4e00-\u9fff]", s):
        return s
    return " ".join(toks)


def plan_queries(question, lexicon: Lexicon, case_terms=None):
    """Turn a research question into a small, weighted, auditable query set."""
    question = norm(question)
    queries = []

    def add(text, weight, rationale, source="auto"):
        text = norm(text)
        if not text or len(content_tokens(text)) == 0:
            return
        for q in queries:
            if q["text"] == text:
                q["weight"] = max(q["weight"], weight)
                return
        queries.append({"id": f"q{len(queries)}", "text": text, "weight": round(weight, 2),
                        "rationale": rationale, "source": source})

    # q0: the whole question, stopwords removed (keeps precision on the exact ask)
    add(question, 1.0, "full research question, stopwords dropped", "case_input")

    # canonical concepts first (English, abbreviation or Chinese surface forms)
    concepts = []
    qn = " " + question + " "
    for variant, canon in sorted(lexicon.alias.items(), key=lambda kv: -len(kv[0])):
        if variant and (variant in question or f" {variant} " in qn) and canon not in concepts:
            concepts.append(canon)

    # sentence fragments -> clean concept segments
    segments = [s for s in _CONCEPT_SPLIT.split(question) if s and len(s.strip()) > 2]
    seg_concepts = []
    for seg in segments:
        s = clean_segment(seg)
        if not s:
            continue
        key = frozenset(content_tokens(s))
        if any(key <= frozenset(content_tokens(c)) for c in concepts + seg_concepts):
            continue
        superseded = False
        for i, old in enumerate(seg_concepts):
            old_key = frozenset(content_tokens(old))
            if old_key < key:
                seg_concepts[i] = s
                superseded = True
                break
        if not superseded:
            seg_concepts.append(s)
    for c in seg_concepts:
        if len(concepts) >= 8:
            break
        if c not in concepts:
            concepts.append(c)
    concepts = concepts[:8]

    for c in concepts:
        add(c, 0.85, "concept segment isolated from the question", "concept")
    for c in concepts:
        variants = [v for v in lexicon.expand(c) if norm(v) != norm(c)]
        if variants:
            add(" ".join(variants), 0.6, f"synonym/abbreviation expansion of '{c}'", "expansion")

    if case_terms:
        for t in case_terms:
            add(str(t), 1.0, "query/term supplied by the case input", "case_query")

    # abbreviations inside the question -> long form query
    for tok in content_tokens(question):
        if tok in lexicon.abbrev:
            add(lexicon.abbrev[tok], 0.65, f"abbreviation '{tok}' expanded", "expansion")

    return queries[:16]


def prf_expand(index, scores, queries, top_n=3, n_terms=6):
    """Pseudo-relevance feedback: pull distinctive title terms from the top hits."""
    order = sorted(range(len(scores)), key=lambda i: -scores[i])[:top_n]
    if not order or scores[order[0]] <= 0:
        return []
    seen = set(t for q in queries for t in content_tokens(q["text"]))
    freq = {}
    for i in order:
        for t in set(content_tokens(index.records[i].get("title", ""))):
            if t in seen or t in _STOP:
                continue
            freq[t] = freq.get(t, 0) + 1
    terms = [t for t, c in sorted(freq.items(), key=lambda kv: (-kv[1], kv[0])) if c >= 2][:n_terms]
    return [" ".join(terms)] if len(terms) >= 2 else []


# --------------------------------------------------------------------------
# dedupe
# --------------------------------------------------------------------------

def _title_key(t):
    return re.sub(r"[^a-z0-9\u4e00-\u9fff]+", "", norm(t))


def dedupe(records, scores):
    """Merge duplicates by DOI, then by near-identical title. Returns (kept, clusters)."""
    order = sorted(range(len(records)), key=lambda i: -scores[i])
    kept, clusters, assigned = [], [], {}
    for i in order:
        r = records[i]
        tkey = _title_key(r.get("title", ""))
        match = None
        for j in kept:
            o = records[j]
            if r.get("doi") and o.get("doi") and r["doi"].lower() == o["doi"].lower():
                match = (j, "same DOI")
                break
            okey = _title_key(o.get("title", ""))
            if tkey and okey:
                ratio = difflib.SequenceMatcher(None, tkey, okey).ratio()
                if ratio >= 0.93:
                    match = (j, f"title similarity {ratio:.3f}")
                    break
                if ratio >= 0.85 and r.get("year") and r.get("year") == o.get("year"):
                    match = (j, f"title similarity {ratio:.3f} + same year")
                    break
        if match:
            j, why = match
            filled = []
            for f in ("doi", "pmid", "year", "venue", "authors", "abstract", "url", "keywords"):
                if not records[j].get(f) and r.get(f):
                    records[j][f] = r[f]
                    filled.append(f)
            if filled:
                records[j]["quality"] = _quality(records[j])
            clusters.append({"kept": records[j]["id"], "merged": r["id"],
                             "reason": why,
                             "kept_source": records[j]["source"],
                             "merged_source": r["source"],
                             "metadata_filled_from_duplicate": filled})
            records[j].setdefault("_merged", []).append({"id": r["id"], "source": r["source"],
                                                         "reason": why})
            assigned[i] = j
        else:
            kept.append(i)
    return kept, clusters


# --------------------------------------------------------------------------
# snippets / evidence
# --------------------------------------------------------------------------

def snippet(text, terms, width=220):
    text = _WS.sub(" ", strip_tags(text))
    if not text:
        return ""
    low = text.lower()
    for t in terms:
        if len(t) < 3:
            continue
        pos = low.find(t.lower())
        if pos >= 0:
            start = max(0, pos - width // 3)
            return ("..." if start else "") + text[start:start + width].strip() + \
                   ("..." if start + width < len(text) else "")
    return text[:width] + ("..." if len(text) > width else "")


# --------------------------------------------------------------------------
# output contract handling
# --------------------------------------------------------------------------

CONTRACT_KEYS = ("output_contract", "outputcontract", "contract", "output_schema",
                 "required_fields", "output_fields", "result_contract", "expected_output")

_ALIASES = {
    "case_id": ["case_id", "caseid", "id", "input_id", "案例编号", "案例id", "输入标识"],
    "query": ["query", "question", "research_question", "topic", "task", "request",
              "研究问题", "问题", "检索问题", "主题"],
    "results": ["results", "candidates", "papers", "documents", "records", "ranked_results",
                "retrieved", "items", "hits", "literature", "top_k", "retrieval_results",
                "检索结果", "候选文献", "候选集", "文献列表", "结果集"],
    "query_plan": ["query_plan", "queryplan", "search_plan", "iteration_log", "iteration_plan",
                   "iterations", "workflow_plan", "查询规划", "迭代计划", "迭代记录"],
    "quality_checks": ["quality_checks", "quality_check", "quality_audit", "quality",
                       "质量检查", "质量核对"],
    "workflow": ["workflow", "workflow_files", "import_state", "incremental_import",
                 "工作流", "增量导入"],
    "queries": ["queries", "search_log", "query_log", "search_steps", "trace_queries",
                "查询计划", "检索步骤", "查询记录"],
    "evidence": ["evidence", "evidence_log", "sources", "provenance", "citations", "references",
                 "source_trace", "justification", "证据", "证据记录", "来源", "溯源"],
    "status": ["status", "run_status", "state", "execution_status", "状态", "状态说明", "运行状态"],
    "uncertainty": ["uncertainty", "uncertainties", "limitations", "caveats", "risks",
                    "不确定性", "局限", "风险"],
    "coverage": ["coverage", "gaps", "missing", "omissions", "omitted", "completeness",
                 "覆盖", "覆盖度", "遗漏", "缺口"],
    "dedupe": ["dedupe", "deduplication", "duplicates", "clusters", "去重", "重复"],
    "metrics": ["metrics", "scores", "statistics", "stats", "summary_metrics", "指标", "统计"],
    "notes": ["notes", "comments", "remarks", "explanation", "method_notes", "说明", "备注", "方法"],
}


def extract_contract(case: dict):
    """Return (field_names, raw_spec) from whatever the case calls its output contract."""
    if not isinstance(case, dict):
        return [], None
    spec = None
    for k, v in case.items():
        if norm(k) in CONTRACT_KEYS:
            spec = v
            break
    if spec is None:
        return [], None
    names = []
    if isinstance(spec, dict):
        if isinstance(spec.get("properties"), dict):
            names = list(spec["properties"].keys())
        elif isinstance(spec.get("fields"), (list, dict)):
            f = spec["fields"]
            names = list(f.keys()) if isinstance(f, dict) else [
                (x.get("name") or x.get("field") or x.get("key") if isinstance(x, dict) else str(x)) for x in f]
        elif isinstance(spec.get("required"), list):
            names = [str(x) for x in spec["required"]]
        else:
            names = [k for k in spec.keys() if not k.startswith("$")]
    elif isinstance(spec, list):
        names = [(x.get("name") or x.get("field") or x.get("key") if isinstance(x, dict) else str(x))
                 for x in spec]
    return [n for n in names if n], spec


_KEYWORD_HINTS = [
    (("dedup", "duplicate", "cluster", "去重"), "dedupe"),
    (("uncertain", "limitation", "caveat", "risk", "不确定"), "uncertainty"),
    (("coverage", "gap", "omission", "missing", "complete", "覆盖", "遗漏"), "coverage"),
    (("metric", "score", "statistic", "指标"), "metrics"),
    (("evidenc", "source", "provenance", "citation", "reference", "trace", "justif", "证据", "来源"), "evidence"),
    (("step", "plan", "quer", "search", "retriev", "查询"), "queries"),
    (("state", "status", "状态"), "status"),
    (("note", "comment", "remark", "explain", "method", "说明", "备注"), "notes"),
    (("paper", "document", "candidate", "literature", "result", "retriev", "hit", "文献", "结果"), "results"),
    (("case", "案例"), "case_id"),
]


def _alias_for(field, canonical):
    f = norm(field).replace(" ", "_").replace("-", "_")
    for canon, aliases in _ALIASES.items():
        if f == canon:
            return canon
        if f in aliases:
            return canon
    for canon, aliases in _ALIASES.items():
        for a in aliases:
            if a in f or f in a:
                return canon
    for keys, canon in _KEYWORD_HINTS:
        if any(k in f for k in keys):
            return canon
    return None


def apply_contract(canonical: dict, fields, spec):
    """Project the canonical result onto the case's declared output fields."""
    if not fields:
        return canonical, {}
    out = {}
    mapping, missing = {}, []
    for f in fields:
        canon = _alias_for(f, canonical)
        if canon and canon in canonical:
            val = canonical[canon]
            if canon == "status" and isinstance(val, dict) and "state" in norm(f):
                val = val.get("state")
            out[f] = val
            mapping[f] = canon
        else:
            out[f] = {"status": "unavailable",
                      "reason": "the case's output contract names a field the pipeline does not "
                                "produce; see the canonical fields in this file"}
            missing.append(f)
    # keep the canonical payload available and explicit
    out.setdefault("case_id", canonical.get("case_id", ""))
    out["_canonical_result"] = canonical
    out["_contract_coverage"] = {"declared_fields": fields, "mapped": mapping,
                                 "unmapped": missing,
                                 "coverage": round(len(mapping) / max(1, len(fields)), 3)}
    return out, mapping
