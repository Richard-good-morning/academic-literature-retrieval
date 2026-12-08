# 方法说明 / Methods

版本 `1.2.2`。本文记录检索流程、排序公式、去重与异常策略，以及刻意不做的部分，
便于评审复核和他人复用。

## 1. 范围与原则

本 Skill 只做**检索层**：把案例自带的本地文献材料解析成统一记录，围绕研究问题召回、
去重、排序并保留证据链。不做单篇精读、全文事实核验、写作润色。

三条硬约束：

1. **不联网**：只读案例目录内的文件；不声称任何在线数据库的覆盖。
2. **不编造**：每条结果必须能指回真实文件的 `path + locator`；读不到就写进
   `status.errors` 与 `coverage.gaps`。
3. **不看答案**：`gold` / `reference_set` / `labels` / `whiteboard` 等字段显式忽略
   （`litcore.IGNORED_CASE_KEYS`），检索过程盲于标准答案。

## 2. 流程

```
case.json + task.md
      │
      ├─ 读问题、关键词、约束、output_contract
      ├─ 发现材料根目录（materials/data/files/corpus…）
      ├─ 识别工作流文件（import_state / reference_graph / query_log）
      ▼
多格式解析（JSON/JSONL/XML/HTML/PDF/RIS/BibTeX/CSV/Markdown）
      │  每条记录保留 source.path + source.locator + quality
      ▼
字段加权 BM25 倒排索引
      ▼
查询规划 → 多查询 RRF 融合 → 伪相关反馈（PRF）
      ▼
引文图扩展（记录内 DOI 边 + 独立引用图，二跳衰减）
      ▼
概念覆盖率 + 短语邻近加权
      ▼
DOI/标题去重（并用重复记录补元数据）
      ▼
约束过滤 → 小语料召回保护 → 分档 → 契约投影
      ▼
result.json + retrieval_log.jsonl + report.md
```

## 3. 解析

| 格式 | 主要来源 | 备注 |
|---|---|---|
| JSON / JSONL | Crossref、Europe PMC、OpenAlex、导入状态、引用图、查询日志 | 递归找"像记录"的 dict（有标题且有 ID 或书目字段） |
| XML | JATS、Crossref | 标题、作者、年份、期刊、DOI、摘要、参考文献 |
| HTML | 出版商页面 | 优先 `citation_*` meta 标签 |
| PDF | 论文 PDF | 优先 pypdf/PyPDF2/pdfminer/pdftotext，缺失时内置轻量提取 |
| RIS / BibTeX | 文献管理器导出 | 逐条记录 |
| CSV / TSV | 文献表 | 列名别名匹配 |
| Markdown / 文本 | 阅读清单、笔记 | 识别标题/作者/年份/DOI 行 |

统一记录字段：`title, authors, year, venue, doi, pmid, abstract, keywords, url,
type, references, cited_by, source, quality, id`。

解析后会做一次归一化（`litcore.normalize_record`）：DOI 去 resolver 前缀/尾标点/小写，
PMID 只留数字，年份规范为 4 位，作者与关键词去重，标题空白归一。

## 4. 查询规划

`litcore.plan_queries` 生成带权重、带来源的查询集：

1. `q0`：完整研究问题（去停用词）；
2. 概念段：按标点与 `compared with / versus / and what / such as / based on` 等切分，
   剥离 wh-词与残句，要求 2–12 个实词，按词集去重并合并被包含的短片段；
3. 词表扩展：`references/lexicon.json` 的同义词、缩写、中英对照；
4. 案例给定查询/关键词：权重 1.0，来源 `case_query`；
5. 查询日志文件：权重 0.8，来源 `case_query_log`；
6. 伪相关反馈：取首轮最强查询的 top-3 标题高频判别词，权重 0.5。

输出 `query_plan.iterations` 按 `query_intake → question_and_concepts →
lexicon_expansion → pseudo_relevance_feedback` 记录每轮查询、新增词与命中数。

## 5. 打分

字段权重：标题 3.0、关键词 2.0、摘要 1.0、期刊 0.8、全文 0.6、作者 0.4；
BM25 参数 `k1=1.4, b=0.75`。

```
rrf  = Σ_q weight_q / (60 + rank_q)
base = 0.55 * rrf / max(rrf) + 0.45 * best_bm25 / max(best_bm25)
```

修正项：

- 工作笔记（无 DOI/PMID/期刊）标记 `record_type=note`，`base *= 0.8`；
- 引文图：若强匹配记录（`base ≥ 0.4`）引用/被引某记录，
  `score_j = max(score_j, 0.6 * score_i + 0.08)`；独立引用图同样处理，第二跳乘 0.5；
- 概念覆盖率：问题实词集合被记录标题/关键词/摘要覆盖的比例 `cov`；
- 短语邻近：标题中出现的查询相邻二元组比例 `ph`。

```
final = min(1.0, 0.90 * base + 0.10 * cov + 0.05 * ph)
```

相关度分档：常规 `high ≥ 0.62`、`medium ≥ 0.35`；小语料召回保护时按相对 top 分
`high ≥ 0.65×top`、`medium ≥ 0.35×top`。

## 6. 去重

1. DOI 完全相同 → 合并；
2. 标题归一化（去非字母数字、小写）后 `difflib` 相似度 ≥ 0.93 → 合并；
3. ≥ 0.85 且同年 → 合并。

合并时保留高分记录，并用重复记录补齐缺失的 DOI/PMID/年份/期刊/作者/摘要/URL/关键词；
合并原因与双方来源写入 `dedupe.clusters`，每条结果的 `evidence` 同时保留被合并来源。

## 7. 小语料召回保护

当去重后唯一记录数 ≤ `max(12, top_k)`（固定案例通常 9 篇）时：

- 不再按 `--min-score` 或分数断崖截断；
- 所有与问题有词面重叠的记录都保留并排序，按相对 top 分分档；
- 零重叠记录仍会筛掉，理由写入 `coverage.screened_out`；
- 策略写入 `coverage.recall_guard` 与 `quality_checks.recall_guard_applied`。

这样优先保证关键文献覆盖率（Recall），同时用分档表达相关程度差异。

## 8. 组织方工作流文件

| 文件 | 处理 |
|---|---|
| `import_state*.json` | 汇总 imported/skipped/failed/pending；skipped 不算缺失，failed 进 `coverage.gaps`，保留 id+status |
| `reference_graph*.json` | 支持边列表、links、邻接表；按 DOI 建边，二跳衰减 |
| `query_log*` / `search_log*` | 查询进入检索，出现在第一轮 iterations |

这些文件不被当成文献记录。

## 9. 输出契约

`output_contract` 支持字段列表、JSON Schema、纯数组三种写法；字段名按语义别名映射
（如 `candidates → results`、`query_plan → query_plan`、`provenance → evidence`、
`run_state → status.state`）。无法映射的字段填
`{"status": "unavailable", "reason": ...}`，并在 `_contract_coverage.unmapped` 中列出。
`query_plan` 现在是包含 `iterations` 与 `expanded_queries` 的对象；若案例只要查询列表，
用 `queries` / `search_steps` 字段。

## 10. 刻意不做的部分

- **不报 Precision@k / nDCG@k**：没有标注集时这两个数只能编，`metrics.note` 已说明；
- **不做联网补全**：评测环境无外网，声称在线覆盖会引入不可复核内容；
- **不用两段式 Agent 语义筛选**：实验版本要求 Agent 额外写 `review.json`，在固定案例上
  稳定性更差（平台实测低于单段版本），因此保留确定性单段流程；
- **不读 gold/reference_set**：避免把评测答案混入检索。

## 11. 限制

- 相关性来自词面重叠与概念扩展，不是人工判定；
- PDF 扫描件无文本层时只能报告不可读；
- 跨语言仅靠词表桥接，不足时提示用 `--query` 传入英译重跑；
- 覆盖范围严格限于案例提供的文件。

## 12. 复现

```bash
python3 scripts/litsearch.py --case /input/case.json --out /app/output/result.json
python3 scripts/selfcheck.py --result /app/output/result.json --case /input/case.json --strict
python3 tests/run_tests.py
```

`examples/demo_case/` 是最小调用示例；`benchmark/README.md` 说明合成回归基准覆盖的案例。
