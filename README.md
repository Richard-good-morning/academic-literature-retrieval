# academic-literature-retrieval

面向科研问题的**离线、可追溯**文献检索 Skill：给定研究问题和一批本地文献数据
（Crossref / Europe PMC / OpenAlex 响应、出版商 HTML、PDF、RIS、BibTeX、CSV、笔记），
输出排序后的候选文献集，每条结果都带来源文件、定位、命中词与相关度依据。

> 不联网、不编造。读不到就说读不到，检不到就返回空结果并说明原因。

- 纯 Python 3.8+ 标准库，无第三方运行时依赖；
- 每条结果可回查到 `source_file + locator + quote`；
- 支持 `output_contract`（字段列表 / JSON Schema / 中文键名）自动投影；
- 自带严格自检、9 组合成回归、最小示例与合成基准。

## 安装

```bash
cp -r academic-literature-retrieval ~/.dsh/skills/          # 作为 DSH Skill 安装
# 或直接运行
python3 scripts/litsearch.py --case /input/case.json --out /app/output/result.json
```

可选的 PDF 增强（任一即可）：`pip install pypdf` 或系统安装 `poppler-utils`（`pdftotext`）。
没有也能跑，内置提取器会覆盖一部分 PDF，失败会写进 `status.errors`。

## 快速开始

```bash
# 1) 检索
python3 scripts/litsearch.py \
    --case /input/case.json \
    --out /app/output/result.json

# 2) 严格自检（发布/提交前建议始终使用）
python3 scripts/selfcheck.py \
    --result /app/output/result.json \
    --case /input/case.json --strict

# 3) 最小示例与回归
python3 scripts/litsearch.py --case examples/demo_case/case.json --out /tmp/demo-out/result.json
python3 tests/run_tests.py
```

## 产物

| 产物 | 用途 |
|---|---|
| `result.json` | 结构化结果，字段遵循案例的 `output_contract` |
| `retrieval_log.jsonl` | 查询 / 合并 / 筛除 / 解析失败的逐条审计日志 |
| `report.md` | 人读摘要：排序、查询轮次、质量检查、缺口 |

`result.json` 的关键字段：

| 字段 | 内容 |
|---|---|
| `results` / 契约别名 | 排序后的候选，含标题、作者、年份、期刊、DOI、相关度分档、`score_parts` |
| `query_plan.iterations` | 每轮查询、新增词与命中数 |
| `evidence` | 结果 → 来源文件/定位/原文引文，逐条展开 |
| `workflow` | 读取到的 `import_state` / `reference_graph` / `query_log` 与计数 |
| `quality_checks` | DOI 覆盖、元数据完整率、证据覆盖率、去重率、约束满足率 |
| `coverage` | 扫描文件、材料根、缺失元数据、召回保护、缺口 |
| `status` | `ok` / `no_corpus` / `no_relevant_result` / `weak_match`，含错误与未完成项 |
| `uncertainty` / `limitations` | 方法边界与不确定性 |

常用参数：`--top-k`、`--min-score`、`--query`、`--input`、`--extra-json`、`--no-prf`。
详见 [`SKILL.md`](SKILL.md) 第 9 节。

## 方法（简版）

1. 递归发现材料 → 多格式解析为统一记录（保留 `path` + `locator`）；
2. 问题 → 概念段（清洗残句）→ 同义词/缩写/中英扩展 → 带权查询集；
3. 字段加权 BM25 召回，RRF 融合，再做一轮伪相关反馈；
4. 引文图扩展（记录内 DOI 边 + 独立引用图，二跳衰减）；
5. DOI / 标题去重，并用重复记录补齐字段；
6. 概念覆盖率 + 短语邻近加权，约束过滤与分档；
7. 小语料召回保护，按 `output_contract` 投影写出 `result.json`。

公式、去重阈值、失败策略与**刻意不做的部分**见 [`docs/methods.md`](docs/methods.md)。

## 示例与基准

- [`examples/demo_case/`](examples/demo_case/)：最小输入与标注为示例的输出；
- [`benchmark/README.md`](benchmark/README.md)：9 组合成回归案例的覆盖矩阵与判定方式；
- `tests/run_tests.py`：现场生成输入、端到端断言，不依赖网络。

## 适用与不适用

- 适用：文献召回与筛选、相关工作检索、多来源去重、结果可追溯性审计。
- 不适用：单篇精读、全文事实核验、写作润色、引文格式排版。

## 评测记录

- 平台 Harbor 公开评测：**78.33 / 100**（attempt `150328`，1.2.0 内容 + GitHub 链接附加分）；
- 1.2.1 / 1.2.2 为本地改进（查询清洗、召回保护、工作流文件、严格自检与文档），
  尚未提交平台评测；
- 仓库不宣称任何未实际发生的评测结果；本地回归见 `tests/run_tests.py`。

## 目录结构

```
SKILL.md                     Skill 说明（给 Agent 的执行指南）
README.md                    本文件
CHANGELOG.md                 版本变更
LICENSE.md                   MIT
scripts/litsearch.py         入口
scripts/litcore.py           解析 / 索引 / 检索 / 去重 / 契约投影
scripts/selfcheck.py         结果自检（支持 --strict）
scripts/inspect_case.py      运行前诊断
references/lexicon.json      查询扩展词典
references/case-formats.md   各格式解析约定与边界
docs/methods.md              方法、公式、限制
examples/demo_case/          最小调用示例（合成数据）
benchmark/README.md          合成回归基准说明
tests/run_tests.py           9 组回归测试
```

## 扩展

- 领域词表：编辑 `references/lexicon.json` 的 `synonyms` / `abbreviations`；
- 新格式：在 `litcore.py` 实现 `parse_xxx_file` 并注册到 `PARSERS`；
- 外部检索工具的结果可按 `--extra-json` 合并，会被明确标注为 external，不冒充本地证据；
- 新增回归：复制 `tests/run_tests.py` 中的案例块，保持"输入 → 运行 → 断言"结构。

## 维护

- 版本：`1.2.2`
- 变更记录见 [`CHANGELOG.md`](CHANGELOG.md)；`SKILL.md`、`README.md` 与本文件版本号保持一致
- 每次改动后运行：`python3 tests/run_tests.py` + `selfcheck.py --strict`

## 许可

[MIT](LICENSE.md)。
