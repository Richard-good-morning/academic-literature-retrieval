# Changelog

本文件记录 Skill 的行为变更。版本号与 `SKILL.md`、`scripts/litcore.py` 的 `VERSION` 保持一致。

## 1.2.2 — 2026-12-08

工程化与文档版本，不改变排序结果。

- 新增 `LICENSE.md`（MIT）；
- `selfcheck.py` 新增 `--strict`：契约未映射字段、`[0,1]` 外分数、状态与结果不一致、
  `case_id` 不匹配、证据文件不存在、`quality_checks.passed=false` 都会失败；
- 证据校验覆盖契约投影后的列表，不只校验 canonical 结果；
- 回归测试扩展到 9 组（新增：损坏语料、严格自检正例、严格自检反例）；
- 新增 `docs/methods.md`（方法、公式、限制与刻意不做的部分）；
- 新增 `examples/demo_case/`（最小输入与标注为示例的输出）；
- 新增 `benchmark/README.md`（合成回归基准说明）；
- README 增加快速开始、输出字段、评测记录与许可证说明。

## 1.2.1 — 2026-12-08

检索质量与可复核性改进。

- 查询规划清洗：剥离 wh-词/残句，按 `compared with`、`versus`、`and what` 等切分，
  2–12 个实词、按词集去重；案例查询权重提升到 1.0；
- 小语料召回保护：唯一记录 ≤ `max(12, top_k)` 时全部保留并按相对 top 分分档；
- 识别组织方工作流文件：`import_state`（skipped 不算缺失、failed 进 gaps）、
  `reference_graph`（独立引用图，二跳衰减）、`query_log`；
- 输出新增 `query_plan.iterations`、`workflow`、`quality_checks`、
  `metrics.runtime_s / queries_executed / files_scanned`；
- 排序新增概念覆盖率（0.10）与标题短语邻近加分（0.05）；
- 每条结果的 `evidence` 覆盖主记录与被合并重复来源，顶层 `evidence` 逐条展开；
- 元数据归一化：DOI、PMID、年份、作者、关键词、标题。

## 1.2.0 — 2026-12-07

平台评测版本（Harbor 最佳 73.67 / 100，纯内容分）。

- 排除 `task.md`，避免指令文件被当成文献；
- `output_contract` 支持深层嵌套查找（字段列表 / JSON Schema / 中文字段名）；
- 新增 CSV/TSV 文献表解析；
- 分数断崖自适应截断、`year_to` 约束修正；
- 多格式解析、字段加权 BM25、RRF、PRF、引文图一跳、DOI/标题去重。

## 1.3.0 — 实验分支，未作为当前版本

- 候选召回 + Agent 语义筛选两段式（要求额外生成 `review.json`）；
- 平台实测稳定性低于单段流程，已回退，仅保留在 `work/legacy/` 中作参考。
