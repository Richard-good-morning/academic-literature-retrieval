# 最小调用示例 / Minimal demo case

> **这是合成示例，不是任何官方测试案例，也不是预生成的正式答案。**
> 所有标题、作者、DOI 均为构造的 `10.9999/...` 演示数据。

本目录给出一组最小输入，用来演示接口、输出形态和来源定位方式。

## 运行

在 Skill 根目录执行：

```bash
python3 scripts/litsearch.py \
    --case examples/demo_case/case.json \
    --out /tmp/demo-out/result.json

python3 scripts/selfcheck.py \
    --result /tmp/demo-out/result.json \
    --case examples/demo_case/case.json --strict
```

一次运行会在 `/tmp/demo-out/` 写出：

- `result.json`：按 `case.json` 的 `output_contract` 投影后的结构化结果；
- `retrieval_log.jsonl`：每条查询、合并、筛除与解析失败的审计日志；
- `report.md`：人读摘要（排序、查询轮次、质量检查、缺口）。

## 示意输出（节选，仅示例）

```json
{
  "case_id": "demo-001",
  "candidates": [
    {
      "rank": 1,
      "title": "Message passing graph neural networks for molecular property prediction",
      "year": "2021",
      "doi": "10.9999/demo.001",
      "relevance": "high",
      "score": 0.9329,
      "evidence": {
        "source_file": "materials/crossref.json",
        "locator": "/message/items/0",
        "kind": "json",
        "quote": "Message passing graph neural networks learn molecular representations directly ..."
      }
    }
  ],
  "status": "ok",
  "quality_checks": {"passed": true}
}
```

实际运行时 `score`、`quote` 与排序可能随查询规划略有变化；`source_file` 在 Windows
下显示为反斜杠路径，在 Linux/Harbor 容器内为 `/` 分隔。

## 这组示例覆盖了什么

| 能力 | 在示例中的体现 |
|---|---|
| 多格式解析 | `materials/crossref.json`（Crossref 风格） |
| 查询规划 | 研究问题 → 概念段 → 同义词/缩写扩展（见 `query_plan.iterations`） |
| 引用图 | 记录内 `reference` DOI 触发一跳扩展 |
| 小语料召回保护 | 唯一记录 3 篇 ≤ `max(12, top_k)`，全部保留并按相对分排序 |
| 可追溯 | 每条结果带 `source_file` + JSON Pointer `locator` + 原文 `quote` |
| 质量检查 | `quality_checks` 给出 DOI 覆盖、元数据完整率、证据覆盖率等 |
