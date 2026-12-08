# academic-literature-retrieval

面向科研问题的**离线、可追溯**文献检索 Skill：给定研究问题和一批本地文献数据
（Crossref / Europe PMC / OpenAlex 响应、出版商 HTML、PDF、RIS、BibTeX、笔记），
输出排序后的候选文献集，每条结果都带来源文件、定位、命中词与相关度依据。

> 不联网、不编造。读不到就说读不到，检不到就返回空结果并说明原因。

## 安装

无第三方依赖，Python 3.8+ 即可：

```bash
cp -r academic-literature-retrieval ~/.dsh/skills/          # 作为 DSH Skill 安装
# 或直接运行
python3 scripts/litsearch.py --case /input/case.json --out /app/output/result.json
```

可选的 PDF 增强（任一即可）：`pip install pypdf` 或系统安装 `poppler-utils`（`pdftotext`）。
没有也能跑，内置提取器会覆盖一部分 PDF，失败会写进 `status.errors`。

## 用法

```bash
python3 scripts/litsearch.py --case /input/case.json --out /app/output/result.json
python3 scripts/selfcheck.py --result /app/output/result.json --case /input/case.json
```

| 产物 | 用途 |
|---|---|
| `result.json` | 结构化结果，字段遵循案例的 `output_contract` |
| `retrieval_log.jsonl` | 查询 / 合并 / 拒绝 / 解析失败 的逐条审计日志 |
| `report.md` | 人读摘要：排序、查询计划、缺口 |

常用参数：`--top-k`、`--min-score`、`--query`、`--input`、`--extra-json`、`--no-prf`。
详见 `SKILL.md` 第 9 节。

## 工作原理（简版）

1. 递归发现材料 → 多格式解析为统一记录（保留 `path` + `locator`）；
2. 问题 → 概念段 → 同义词/缩写/中英扩展 → 带权查询集；
3. 字段加权 BM25 召回，RRF 融合，再做一轮伪相关反馈；
4. 引用图一跳扩展（若数据带 `references` / `cited_by`）；
5. DOI / 标题去重，并用重复记录补齐字段；
6. 打分排序、分档，低于阈值的不进结果但留档；
7. 按 `output_contract` 投影写出 `result.json`。

## 目录结构

```
SKILL.md                  Skill 说明（给 Agent 的执行指南）
scripts/litsearch.py      入口
scripts/litcore.py        解析 / 索引 / 检索 / 去重 / 契约投影
scripts/selfcheck.py      结果自检
references/lexicon.json   查询扩展词典
references/case-formats.md 各格式的解析约定与边界
```

## 适用与不适用

- 适用：文献召回与筛选、相关工作检索、多来源去重、结果可追溯性审计。
- 不适用：单篇精读、全文事实核验、写作润色、引文格式排版。

## 扩展

- 领域词表：编辑 `references/lexicon.json` 的 `synonyms` / `abbreviations`；
- 新格式：在 `litcore.py` 实现 `parse_xxx_file` 并注册到 `PARSERS`；
- 外部检索工具的结果可按 `--extra-json` 合并，会被明确标注为 external，不冒充本地证据。

## 维护

- 版本：`1.2.0`
- 变更记录：`SKILL.md` 与本文件的版本号保持一致；行为变更请同时更新 `references/case-formats.md`
- 自查：每次改动后跑 `selfcheck.py`，并用 `fixtures/` 下的合成案例回归

## 许可

仅供本次赛事提交与复用。
