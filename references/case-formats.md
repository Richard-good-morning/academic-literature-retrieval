# 输入格式与解析约定 / Case formats

`litsearch.py` 递归扫描材料目录，按扩展名选择解析器。所有解析器都返回统一的记录结构，
因此下游（BM25、去重、排序、证据）不关心来源格式。

## 1. JSON / JSONL（Crossref、Europe PMC、OpenAlex、自定义）

- **识别**：对象同时具备"标题"和"任一标识/书目字段"（`title|display_name|ArticleTitle`
  与 `DOI|doi|pmid|id|author|authors|issued|year|pubYear|publication_year`）即视为一条记录。
- **Crossref**：`message.items[]`，标题是数组，作者是 `{given, family}`，年份在
  `issued.date-parts`，期刊在 `container-title[]`，摘要含 JATS 标签（会被剥离）。
- **Europe PMC**：`resultList.result[]`，字段为 `title / authorString / pubYear /
  journalTitle / doi / abstractText / pmid`。
- **OpenAlex**：`display_name / publication_year / doi / authorships[] /
  primary_location / abstract_inverted_index`（倒排摘要会被重建成正文）。
- **定位**：`source.locator` 是该记录在 JSON 中的 JSON Pointer（如 `/message/items/2`），
  可直接按指针回到原文复核。
- 嵌套结构（外层包装、`data.items`、`response.docs` 等）通过递归下钻兼容；深度上限 12。
- 无法解析的 JSON 文件不会被跳过静默处理，而是记入 `status.errors`。

## 2. XML（JATS / Crossref XML / PubMed）

- 识别 `article`、`journal_article`、`record`、`result`、`entry` 元素；
- 取 `article-title`、`journal-title`、`surname`、`year`、`abstract`、
  `article-id[@pub-id-type='doi']`；
- 命名空间通过 local-name 比较，不要求固定前缀；
- 定位为元素标签名。

## 3. HTML（出版商页面 / 落地页）

- 读 `citation_title`、`citation_author`（可多条）、`citation_publication_date`、
  `citation_journal_title`、`citation_doi`、`citation_abstract`、`dc.*`、`og:*`；
- 没有 `citation_title` 时回退 `<title>`；
- 定位为 `meta tags`。**只取元数据，不抓正文**（离线场景下正文往往不在 HTML 里）。

## 4. PDF

按优先级尝试：`pypdf` → `PyPDF2` → `pdfminer.high_level` → `pdftotext` 可执行文件 →
内置轻量提取（inflate FlateDecode 流 + 解析 `Tj` / `TJ` 文本操作符）。

- 标题取前 12 行中长度合适、不以 abstract/keywords/doi/http 开头的首行；
- 年份、DOI 用正则在前 3000 字符内提取；
- 正文截取前 20,000 字符进摘要字段用于检索；
- 无文本层（扫描件）→ 该文件记入 `status.errors`，理由写明 OCR 需求，**不猜测内容**。

## 5. RIS / BibTeX / CSV

- RIS：`TY/TI/T1/AU/A1/PY/Y1/JO/JF/T2/DO/AB/N2/KW/UR`，`ER` 结束一条；
- BibTeX：支持嵌套花括号的字段值，取 `title/author/year/journal/booktitle/doi/abstract/keywords`；
- 作者按 `and` / `;` 拆分，`Family, Given` 形式保留。
- CSV/TSV：把列名映射到 `title / authors|author / year|date / journal|venue|source /
  doi / abstract|summary / keywords|subject`，中文列名（题名、作者、年份、期刊、
  摘要、关键词）同样识别；每条记录定位为 `row N`。

## 6. Markdown / 纯文本（笔记、阅读清单）

- 若文件以 `---` 包裹的 YAML 头开始，读 `title/authors/year/journal/venue/doi/keywords`；
- 否则标题取第一个 `# 标题`，再退化为文件名；
- 正文全文进摘要字段（上限 30,000 字符）；
- 这类记录若没有 DOI/期刊/年份，会被标为 `record_type=note` 并降权 20%，
  避免工作笔记压过正式文献。

## 7. 已知边界

| 边界 | 影响 | 处置 |
|---|---|---|
| 加密 / 损坏的 PDF | 无文本 | 记入 errors |
| 扫描版 PDF（图片） | 无文本 | 记入 errors，提示需 OCR |
| JSON 中标题为空的条目 | 无法识别为记录 | 跳过并计数 |
| 超大文件（>25 MB） | 跳过 | 不进入扫描列表 |
| 同名 DOI 不同题名 | 视为同一条合并 | 冲突写入 `dedupe.clusters` |
| 无 DOI 的记录 | 只能标题去重 | `coverage.gaps` 明示 |

## 8. 新增格式

在 `litcore.py` 中实现 `parse_xxx_file(path, rel) -> list[record]`，注册到 `PARSERS`
即可；记录必须带 `title`，并尽量填 `authors/year/venue/doi/abstract/keywords`，
`source` 至少含 `path` 与 `locator`。`_make_id` 与 `_quality` 会自动补齐 id 与元数据完整度。
