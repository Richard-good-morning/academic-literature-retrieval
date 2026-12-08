# 合成回归基准 / Synthetic regression benchmark

> 这是一个**离线、可复现的合成基准**，用于回归测试检索流程，不是官方测试集，
> 也不代表任何平台分数。所有文献、DOI 与作者均为构造数据。

## 运行

```bash
python3 tests/run_tests.py
```

脚本在系统临时目录（当前工作目录下的 `.litsearch-test-<pid>/`）现场生成输入，
不依赖网络、不写用户目录；结束后只保留最后一次工作区，可随时删除。

## 覆盖的案例

| 案例 | 输入特征 | 断言的核心行为 |
|---|---|---|
| A | Crossref + Europe PMC + 出版商 HTML + Markdown 笔记 + 损坏 JSON | 多格式解析、重复 DOI 合并、证据路径存在、契约 100% 映射 |
| B | 空材料目录 + JSON Schema 契约 | `no_corpus`、空列表、不编造 |
| C | 中文问题 + 中文契约字段名 | 中英词典桥接、中文输出字段 |
| D | `inspect_case.py` | 运行前诊断能报告解析条数 |
| E | `year_from: 2020` 约束 | 年份过滤与筛选理由落日志 |
| F | `import_state.json` + `reference_graph.json` + `query_log.jsonl` | 增量导入统计、独立引用图、查询日志、`query_plan.iterations`、`quality_checks` |
| G | 仅损坏 JSON | `no_corpus` + `status.errors` 如实记录 |
| H | `selfcheck.py --strict` | 干净结果通过严格自检 |
| I | 被篡改的证据路径 | 严格自检拒绝不存在的 `source_file` |

## 判定与输出

- 脚本逐项打印 `FAIL:`，全部通过时输出 `all tests passed` 并返回 0；
- 每个案例都会实际调用 `litsearch.py`，并读取生成的 `result.json` 做断言；
- 案例 H/I 会调用 `selfcheck.py --strict`，验证正例与反例。

## 质量指标（本地可测）

`result.json` 的 `quality_checks` 会报告：

- `doi_coverage`：有 DOI 的记录比例；
- `metadata_completeness`：标题/作者/年份/期刊/DOI/摘要六项的完整率；
- `evidence_coverage`：结果中带证据的比例（目标 1.0）；
- `duplicate_merge_ratio`：被合并的重复记录比例；
- `constraint_compliance`：约束满足率；
- `contract_coverage`：`output_contract` 字段映射覆盖率。

Precision@k / nDCG@k 需要标注集，本基准**不伪造**这两个数。

## 扩展

在 `tests/run_tests.py` 里复制一个案例块，构造自己的输入与断言即可。
建议保持"输入 → 运行 → 读 result.json → 断言"的结构，避免依赖运行日志文本。
