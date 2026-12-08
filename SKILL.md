---
name: academic-literature-retrieval
description: Source-bound academic literature retrieval for research questions. Use when a task asks to find, screen, rank, deduplicate or audit literature (找文献 / 文献检索 / 相关工作 / 综述检索), especially when the case ships local Crossref, Europe PMC, publisher HTML or PDF material instead of live database access. Produces a ranked candidate set where every entry carries its file, locator and matched terms, plus an honest account of what could not be read or covered.
---

# 学术文献检索 / Academic Literature Retrieval

给定一个科研问题，从**案例自带的本地语料**（Crossref / Europe PMC / OpenAlex 响应、
出版商 HTML、PDF、RIS/BibTeX、CSV 文献表、笔记）中检索、扩展、融合、去重并排序文献，
为每条结果保留**可复核的来源定位**，并如实报告空结果、缺字段、冲突与覆盖缺口。

核心原则：**不联网、不编造、不补答案。** 结果里出现的每一篇文献都必须能在本地文件中
找到对应的记录与定位；读不到的文件进入 `status.errors`，不会变成"看起来存在"的论文。

---

## 0. 执行契约 / How to execute (read this first)

被要求做文献检索时，按下面顺序执行，**不要先手写答案再找依据**：

1. 看输入：`/input/case.json`（问题、材料、约束、`output_contract`）、`/input/task.md`；
2. 跑一次 `litsearch.py`（命令见第 2 节），它会把检索结果写到 `/app/output/result.json`；
3. 读回 `result.json`，确认 `status.state` 与 `results` 自洽、契约字段齐全；
4. 跑 `selfcheck.py`，通过后在最终回复里给出结果摘要 + 来源 + 缺口；
5. 若 `status.state` 为 `no_corpus` / `no_relevant_result` / `weak_match`，按第 7、13 节
   处理（换 `--query` 重跑、或如实报告空结果），**不要凭空补文献**。

给出结论时引用 `results[].evidence.source_file`，让评审可以按文件回查。

---

## 1. 何时使用 / When to use

触发场景（任一命中即可）：

- 任务要求"检索 / 找到 / 筛选 / 排序相关文献"，或要求给出候选文献集、相关工作、综述材料；
- 输入是 `case.json` + `task.md` + 一批本地文献数据（Crossref/EuropePMC JSON、XML、HTML、PDF、RIS、BibTeX、笔记）；
- 需要说明"哪些文献被检索到、为什么相关、哪些没覆盖到"；
- 需要把多来源结果去重、合并、排序，并保留证据链。

不适用：单篇论文精读、全文方法复现、写作润色、参考文献格式排版。本 Skill 只做
**检索层**（召回 → 筛选 → 排序 → 记录），不替用户下科学结论。

---

## 2. 快速开始 / Quick start

先把 Skill 目录记成变量（安装位置以平台为准，常见为 `/skills/weekly-skill`）：

```bash
SKILL_DIR="/skills/weekly-skill"     # 换成实际安装目录；在本仓库里就是本 SKILL.md 所在目录
```

```bash
# 标准入口（案例运行时）
python3 "$SKILL_DIR/scripts/litsearch.py" --case /input/case.json --out /app/output/result.json

# Windows / 无 python3 别名时
python "$SKILL_DIR/scripts/litsearch.py" --case /input/case.json --out /app/output/result.json

# 先看清案例给了什么（问题、材料路径、解析条数）——结果为空时尤其有用
python3 "$SKILL_DIR/scripts/inspect_case.py" --case /input/case.json

# 自查（建议每次运行后都做）
python3 "$SKILL_DIR/scripts/selfcheck.py" --result /app/output/result.json --case /input/case.json
```

脚本内部用 `__file__` 定位 `references/`，因此在任何工作目录下执行都不会找不到词典。

一次运行产出三个文件（写到 `--out` 所在目录）：

| 文件 | 内容 |
|---|---|
| `result.json` | 结构化结果。若 `case.json` 声明了 `output_contract`，字段名按该契约投影 |
| `retrieval_log.jsonl` | 审计日志：每条查询、每个去重合并、每个被筛掉的记录、每个读不了的文件 |
| `report.md` | 人读版摘要：排序结果、查询计划、缺口与不确定性 |

只依赖 Python 标准库。PDF 优先用 `pypdf` / `PyPDF2` / `pdfminer` / `pdftotext`，
都没有时退化到内置的轻量 PDF 文本提取（可能只覆盖部分 PDF，这种情况会在
`status.errors` 里写明）。

---

## 3. 处理流程 / Pipeline

1. **读案例**：解析 `case.json`，取研究问题（`research_question` / `question` / `query` /
   `topic` / 嵌套 `input.question`，逐级回退到 `task.md` 标题），取案例自带的关键词与
   材料目录（`materials` / `data` / `files` / `corpus` …）。
2. **发现与解析**：递归扫描材料目录，按扩展名解析 JSON / JSONL / XML(JATS, Crossref) /
   HTML(meta 标签) / PDF / RIS / BibTeX / CSV(文献表) / Markdown。每条记录归一化为
   标题、作者、年份、期刊、DOI、PMID、摘要、关键词，并保留 `source.path` +
   `source.locator`（JSON Pointer、行号或 meta 位置）。
3. **查询规划**：整句 → 去停用词；按标点/连词切出概念段；用 `references/lexicon.json`
   做同义词、缩写、中英互译扩展；每个查询带权重与生成理由。
4. **召回与融合**：字段加权 BM25（标题×3、关键词×2、摘要×1、期刊×0.8、作者×0.4），
   每个查询内部排序后用 RRF 融合；再做一轮伪相关反馈（PRF）：取首轮高分文献标题中的
   高频判别词补充查询。两轮结果合并，因此"多轮查询规划"在证据里可查。
5. **引用图扩展**：若记录带 `reference` / `references` / `cited_by`，对高分文献做一跳
   引文邻近加权（被高度相关文献引用/引用的文献更可能属于同一研究脉络），边记录在
   `citation_graph`。
6. **去重与元数据修补**：DOI 归一化优先，其次标题归一化（difflib 相似度 ≥0.93，
   或 ≥0.85 且同年）。合并时用重复记录的字段补齐缺失的 DOI/作者/年份/期刊，
   合并原因与来源写进 `dedupe.clusters`。
7. **筛选与排序**：综合分 = 0.55×RRF 归一 + 0.45×BM25 归一；无 DOI/期刊/年份的
   工作笔记降权并标记 `record_type=note`；案例声明的约束（年份窗口、文献类型、
   必含/排除词、top-k）在排序后套用，被约束挡掉的记录连同理由写进
   `coverage.screened_out`；分数曲线出现明显断崖时在断崖处截断，不把弱相关结果
   硬凑满 k 条；低于 `--min-score`（默认 0.18）的不进结果，同样留档。

### 3.1 组织方工作流文件 / Organizer workflow files

`case.json` 同目录若附带工作流文件，会被单独识别，**不会当成文献**：

- `import_state*.json`：汇总 imported / skipped / failed / pending；skipped 不算"缺失"，
  failed 写进 `coverage.gaps`，同时保留逐条 `id + status`；
- `reference_graph*.json`：独立引用图（边列表、links 或邻接表），按 DOI 建边并做二跳衰减 0.5，
  记录进 `citation_graph`；
- `query_log*` / `search_log*`：作为 `source=case_query_log` 的高权重查询进入检索，
  并出现在 `query_plan.iterations` 的第一轮。

### 3.2 小语料召回保护 / Small-corpus recall guard

当去重后的唯一记录数 ≤ `max(12, top_k)`（固定案例通常只有 9 篇）时，不再套用
`--min-score` 或分数断崖截断：所有与问题有词面重叠的记录都保留并排序，相关度按相对
top 分分档（≥0.65×top 为 high），并把该策略写进 `coverage.recall_guard`。
零重叠记录仍会被筛掉，不会把完全无关的文献塞进结果。

---

## 4. 输入 / Inputs

```
/input/
├── case.json          # 必需（缺失时用 --query 手动指定问题）
├── task.md            # 可选，问题回退来源
└── materials/...       # 文献数据，路径以 case.json 声明为准，未声明则扫 /input 全目录
```

`case.json` 常见字段（都做了容错，缺哪个都不影响运行）：

| 字段 | 作用 |
|---|---|
| `case_id` / `id` | 结果标识，写进 `result.json` |
| `research_question` / `question` / `query` / `topic` | 研究问题 |
| `keywords` / `search_terms` / `queries` / `terms` | 案例给定检索词，作为高权重查询 |
| `materials` / `data` / `files` / `corpus` / `documents` | 材料目录或文件 |
| `constraints` / `filters` / `scope` | 输入约束：`year_from` / `year_to`（或 `"2018-2024"`、`">=2019"`）、`types`、`must_include`、`exclude`、`top_k`；无法无歧义解析的约束会被忽略并记录 |
| `output_contract` / `output_schema` / `required_fields` | 输出字段契约（见第 6 节） |

**完整性红线**：`gold` / `reference_set` / `labels` / `answer` / `whiteboard` 一类字段被
显式忽略（`litcore.IGNORED_CASE_KEYS`），检索过程不看标准答案。

支持的文件格式与解析规则见 `references/case-formats.md`。

---

## 5. 输出 / Outputs

`result.json` 顶层（未声明契约时的完整形态）：

```jsonc
{
  "skill":   {"name": "academic-literature-retrieval", "version": "1.2.2"},
  "case_id": "…",
  "query":   {"original": "…", "source": "case.json:research_question",
              "expanded_queries": [{"id": "q0", "text": "…", "weight": 1.0,
                                    "rationale": "…", "source": "case_input"}]},
  "results": [{
    "rank": 1, "id": "doi:10.…", "title": "…", "authors": ["…"],
    "authors_short": "…", "year": "2021", "venue": "…", "doi": "…", "pmid": "…",
    "record_type": "article",              // article | preprint | note
    "relevance": "high",                    // high | medium | low
    "score": 0.87,
    "score_parts": {"fused_rrf": 0.9, "best_bm25": 0.82},
    "matched_by": {"query_id": "q1", "query": "…", "terms": ["…"], "matched_in": "title/keywords"},
    "why_relevant": "…",
    "evidence": [{"source_file": "materials/crossref.json", "locator": "/message/items/0",
                  "kind": "json", "quote": "…"}],
    "metadata_status": {"missing": [], "completeness": 1.0},
    "duplicates_merged": ["doi:…"]
  }],
  "queries":   [...],                        // 查询计划 + 每个查询的命中数
  "evidence":  [...],                        // 结果 → 来源的一对一索引
  "dedupe":    {"raw_records": 9, "unique_records": 8, "merged": 1, "clusters": [...]},
  "citation_graph": {"edges_used": 2, "edges": [...]},
  "constraints": {"applied": [{"year_from": 2018}], "ignored": [], "top_k": 20},
  "coverage":  {"roots": [...], "files_scanned": 7, "records_by_kind": {"json": 8},
                "missing_metadata": {"doi": 2}, "gaps": [...], "screened_out": [...]},
  "metrics":   {"returned": 8, "high_relevance": 5, "mean_score": 0.61},
  "status":    {"state": "ok",               // ok | no_corpus | no_relevant_result
                "completed": [...], "not_completed": [...], "errors": [...]},
  "uncertainty": ["…"],
  "limitations": ["…"]
}
```

- `query_plan.iterations`：按 `query_intake → question_and_concepts → lexicon_expansion →
  pseudo_relevance_feedback` 记录每轮查询、新增词与命中数，便于复核"多轮检索"；
- `workflow`：实际读取到的 import_state / reference_graph / query_log 文件与计数；
- `quality_checks`：DOI 覆盖率、元数据完整率、证据覆盖率、去重率、约束满足率；
- `metrics.runtime_s` / `queries_executed` / `files_scanned`：可复核的效率记录；
- 每条结果的 `evidence` 包含主记录与被合并重复记录的全部来源，顶层 `evidence` 逐条展开。

- `state=ok`：有结果。`no_corpus`：语料为空（不编造，直接空结果）。
  `no_relevant_result`：有语料但没有记录过相关度下限（同样空结果 + 原因）。
- `metrics` 不报 Precision@k / nDCG@k：没有标注集时这两个数只能编，所以只报可本地测量的量。

---

## 6. 输出契约 / output_contract

平台会在 `result.json` 里核对案例原始 `output_contract` 的字段。脚本自动兼容三种写法：

```jsonc
"output_contract": {"fields": ["case_id", "candidates", "status"]}          // 字段名列表
"output_contract": {"properties": {"case_id": {}, "ranked_papers": {}}}    // JSON Schema
"output_contract": ["case_id", "evidence"]                                  // 纯数组
```

字段名按语义别名映射（`candidates|papers|documents → results`、
`query_plan|search_steps → queries`、`provenance|sources → evidence`、
`run_state → status.state` 等，见 `litcore._ALIASES`）。契约字段全部出现在结果顶层，
映射详情写在 `_contract_coverage`；确实无法映射的字段填
`{"status": "unavailable", "reason": "…"}` 而不是编一个值。

---

## 7. 异常处理 / Failure handling

| 情况 | 行为 |
|---|---|
| `case.json` 缺失或损坏 | 继续运行（可用 `--query` 指定问题），问题写进 `status.not_completed` |
| 材料目录为空 / 全部读不了 | `state=no_corpus`，`results=[]`，`gaps` 列出原因，不补造文献 |
| 单个文件损坏 / 编码异常 | 记入 `status.errors` 与 `retrieval_log.jsonl`，其余文件照常解析 |
| PDF 无文本层（扫描件） | 标记 `no extractable text (scanned PDF? OCR needed)`，不猜内容 |
| 元数据缺失（无 DOI/年份/期刊） | 照常参与排序，`metadata_status.missing` 明示；缺 DOI 时去重退化为标题匹配并在 `gaps` 说明 |
| 同 DOI 但题名/年份冲突 | 保留高分记录，冲突写入 `dedupe.clusters[].reason`，另一条作为 `duplicates_merged` |
| 结果为空 | 返回空数组 + 明确原因（"不padding"），这是合法交付 |
| 权限不足 / 路径不存在 | `roots` 中不存在的路径记入 `errors`，不中断 |
| 超时 / 预算紧张 | 先跑 `--top-k 10 --no-prf` 拿最小可用结果，再按需补跑 |

**禁止**：为了让结果"看起来完整"而补写文献、补 DOI、补年份；把示例输出当正式结果。

---

## 8. 自查 / Verify

```bash
python3 "$SKILL_DIR/scripts/selfcheck.py" --result /app/output/result.json \
    --case /input/case.json --strict
```

检查项：JSON 合法、有 `case_id`、每条结果有标题与 `evidence.source_file`、
rank 连续、分数单调不增、结果内无重复 DOI/id、契约字段齐全。退出码 0 = 通过。

加 `--strict` 后额外要求：契约字段全部映射（不能是 `unavailable`）、分数在 `[0,1]`、
`status.state` 与结果数自洽、`case_id` 与案例一致、每个证据文件在案例目录或材料根下
真实存在、`quality_checks.passed` 不为 false。发布或提交前建议始终用 `--strict`。

人工复核建议（30 秒）：

1. `results[].evidence[].source_file` 是否真实存在于输入目录；
2. `coverage.gaps` 是否把该说的缺口都说清楚了；
3. `status.state` 与 `results` 长度是否自洽（空结果必须有原因）。

---

## 9. 参数 / Options

| 参数 | 默认 | 说明 |
|---|---|---|
| `--case` | `/input/case.json` | 案例文件 |
| `--input` | 空 | 额外材料根目录，可重复 |
| `--out` | `/app/output/result.json` | 结果路径（给目录则写 `<dir>/result.json`） |
| `--top-k` | 20 | 最多返回条数 |
| `--min-score` | 0.18 | 相关度下限 |
| `--query` | 空 | 覆盖案例问题 |
| `--extra-json` | 空 | 合并外部候选（见下） |
| `--no-prf` | 关 | 关闭伪相关反馈，用于对照实验 |

**外部候选合并（可选，默认关闭）**：如果运行环境另外提供了检索工具（例如平台 CLI 的
论文检索），可把它们的结果导出为 `[{title, authors, year, venue, doi, abstract, url,
source_name}]`，用 `--extra-json` 合并。这些记录的 `source.kind=extra`，
证据里会标成 agent 提供、未在本地语料复核——**不会**伪装成本地证据。

---

## 10. 限制 / Limits

- 只检索**随案例提供的本地语料**，不声称覆盖任何在线数据库的最新或全量收录；
- 相关度分档来自词面重叠（BM25 + 概念扩展），不是人工判定，`uncertainty` 里已声明；
- 不生成全文引用、不做事实核验、不评价论文质量；
- PDF 文本提取是尽力而为，失败会显式标记，不猜测内容。

---

## 11. 最小调用示例 / Minimal example

> 以下为**示例**，用来说明接口，不是任何正式案例的结果。

输入（`/input/case.json`）：

```json
{
  "case_id": "demo-001",
  "research_question": "How do graph neural networks improve molecular property prediction?",
  "materials": ["materials"],
  "output_contract": {"fields": ["case_id", "candidates", "status"]}
}
```

调用：

```bash
python3 "$SKILL_DIR/scripts/litsearch.py" --case /input/case.json --out /app/output/result.json
```

输出（节选，`result.json`）：

```json
{
  "case_id": "demo-001",
  "candidates": [
    {
      "rank": 1,
      "title": "Message passing graph neural networks for molecular property prediction",
      "year": "2021",
      "doi": "10.xxxx/demo",
      "relevance": "high",
      "why_relevant": "matches query 'graph neural network molecular property prediction'; shared terms: graph, neural, molecular, prediction",
      "evidence": [{"source_file": "materials/crossref.json",
                    "locator": "/message/items/0", "kind": "json", "quote": "…"}]
    }
  ],
  "status": {"state": "ok", "completed": ["indexed 4 records", "returned 1 ranked result"]},
  "_contract_coverage": {"declared_fields": ["case_id", "candidates", "status"],
                         "coverage": 1.0}
}
```

终端同时打印一行摘要：

```json
{"ok": true, "state": "ok", "case_id": "demo-001", "records": 4, "results": 1}
```

---

## 12. 资源清单 / Files

| 路径 | 说明 |
|---|---|
| `SKILL.md` | 本文件：用途、流程、接口、异常、自查 |
| `scripts/litsearch.py` | 入口：读案例 → 建索引 → 检索融合 → 去重排序 → 写结果 |
| `scripts/litcore.py` | 核心库：解析器、BM25、查询规划、去重、契约投影 |
| `scripts/selfcheck.py` | 结果自检 |
| `scripts/inspect_case.py` | 运行前诊断：看到问题、材料路径、解析条数与失败文件 |
| `references/lexicon.json` | 查询扩展词典（同义词 / 缩写 / 中英对照），可自行增补 |
| `references/case-formats.md` | 各文件格式的解析约定与已知边界 |
| `tests/run_tests.py` | 自带合成案例的回归测试（9 组，含空语料/损坏文件/严格自检正反例） |
| `examples/demo_case/` | 最小调用示例（合成数据，标注为示例） |
| `benchmark/README.md` | 合成回归基准说明与覆盖矩阵 |
| `docs/methods.md` | 方法、公式、限制与刻意不做的部分 |
| `CHANGELOG.md` | 版本变更记录 |
| `LICENSE.md` | MIT |
| `README.md` | 安装、运行、扩展与维护说明 |

版本 `1.2.2`；仅依赖 Python 3.8+ 标准库。

## 13. 语言与重跑 / Language bridge

中文问题 + 英文语料时，词面无法直接匹配。脚本会先用词典里的中英对照做概念桥接
（如"图神经网络"→"graph neural network"）；若 `status.not_completed` 里出现
`rerun with --query "<English translation ...>"`，说明桥接词不够，此时**由 Agent 把
研究问题翻成英文再跑一次**：

```bash
python3 "$SKILL_DIR/scripts/litsearch.py" --case /input/case.json --out /app/output/result.json \
    --query "English translation of the research question"
```

两次运行都以本地文件为唯一证据来源，第二次覆盖第一次的结果；在最终答复里注明做过翻译
重跑即可，不需要隐藏。
