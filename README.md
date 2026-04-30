# Alan Turing Knowledge Graph

这是一个围绕 Alan Turing 主题构建的知识图谱项目。它把语料编译、taxonomy 构建、抽取、验证、实体链接、融合、派生、评估、导出和展示串成了一条完整的知识图谱流程。

项目目标有两条：

1. 做出一条可以解释清楚的 Turing 知识图谱主线。
2. 做出一套课程答辩可直接展示的本地 workbench 和 Neo4j 浏览路径。

默认管线是可复现的；LLM 可按需启用。不开 LLM 时，系统也会继续执行 schema 约束、taxonomy 检索、候选保留、实体链接、事实融合和评估。

## 项目现在到哪一步了

下面这组数字基于目前最新的稳定大语料输出目录 [outputs_20260430_large_current_env_v5](/home/magicpjl/alan-turing-knowledge-graph/outputs_20260430_large_current_env_v5)。

| 项目 | 当前结果 |
| --- | --- |
| 语料规模 | 542 条 `SourceDoc` |
| 语料来源 | `wikipedia 420` / `official_page 51` / `reference_page 30` / `archive_page 18` / `local_seed 23` |
| Taxonomy | 81 个节点，157 个 aliases |
| 抽取结果 | 108 条 raw facts，100 条 candidate facts |
| 链接结果 | 60 个实体，形成清晰的链接状态与证据链 |
| 融合与派生 | 69 条显式事实，22 条派生事实 |
| 双层终图 | 602 个节点，1026 条边 |
| 三元组精度 | `triple precision = 100%` |
| Mention 指标 | `precision = 57.14%`，`recall = 100%`，`F1 = 72.73%` |
| Linking 指标 | `entity_linking_topk = 100%` |
| sameAs 指标 | `precision = 60%`，`recall = 100%`，`F1 = 75%` |
| CQ 覆盖 | 派生前 `13/15`，派生后 `15/15` |

一句话总结当前状态：

- 这套系统已经能稳定产出一版“能讲、能看、能导入 Neo4j”的 Turing 图谱。
- 项目亮点是语料厚度、主线覆盖、三元组精度和展示链路。

## 每个阶段做了什么，做得怎么样

### 阶段 0：语料编译

做什么：

- 把本地 seed 文本和受控白名单远程来源编译成统一的 `SourceDoc`。
- 当前支持 `local_seed`、`wikipedia`、`official_page`、`archive_page`、`reference_page`。
- `large` 档会在同一批权威页上切更多关系密集 snippet，用来提升可抽取证据密度。

当前结果：

- 从最初的几十条文本扩到了 542 条 `SourceDoc`。
- 当前大头是 Wikipedia，同时补进了官方机构页、档案页和参考页。
- 双层终图里 542 个 `source_doc` 节点就是从这一步来的。

做得怎么样：

- 这一步已经明显从“太薄”变成“足够撑展示”。
- 现在的语料规模已经能够支撑展示、评估和 Neo4j 导出。

### 阶段 1：Taxonomy / 实体候选层

做什么：

- 建本地 seed taxonomy。
- 建 alias index 和向量索引。
- 在 `large` 档中根据远程页标题补一层 runtime discovered nodes，避免所有新实体都手写到 `data/local_seed_entities.yml`。

当前结果：

- 81 个 taxonomy 节点，157 个 aliases。
- 来源构成是 `local_seed 43` 和 `runtime_discovered 65`。

做得怎么样：

- 这一步已经比纯手工 seed 强很多，特别是大语料模式下能自动补到不少相关对象。
- 大语料模式下的 runtime discovered nodes 让实体覆盖明显更完整。

### 阶段 2：Mention 与关系抽取

做什么：

- 从 `SourceDoc` 中识别 mentions。
- 在 schema 和 taxonomy 约束下做关系抽取。
- 产出 `mentions.jsonl`、`unresolved_mentions.jsonl`、`raw_extractions.jsonl`。

当前结果：

- 识别到 1875 个 mentions。
- 产出 108 条 raw facts。

做得怎么样：

- 这一步的优点是 recall 高，能把主线关系抓出来，课程问答覆盖需要的关系基本都能进后续阶段。
- `mentions.jsonl`、`unresolved_mentions.jsonl` 和 `raw_extractions.jsonl` 让这一步的输出是可复查的。

### 阶段 3：Ontology Validation

做什么：

- 对 raw facts 做 relation range、type、schema 一致性检查。
- 过滤明显不合法或不稳的候选。

当前结果：

- 108 条 raw facts 中，100 条进入 candidate facts，8 条被拒绝。

做得怎么样：

- 这一阶段把抽取结果进一步规范到 ontology 约束内。
- 从最终 `triple precision = 100%` 来看，这一步是稳定有效的。

### 阶段 4：实体链接与集体消歧

做什么：

- 为 subject / object mention 生成候选实体。
- 做 collective linking、margin 判断和链接状态决策。
- 为每条链接结果保留候选、上下文和证据信息。

当前结果：

- 最终链接出 60 个实体。
- `entity_linking_topk = 100%`。
- 链接状态、候选和上下文都保留在输出产物中，便于展示和复核。

做得怎么样：

- 候选召回这一步做得不错，Top-K 命中率是满的。
- 实体链接结果已经形成了清晰的状态分层和证据链。

### 阶段 5：融合

做什么：

- 对链接后的事实做去重、聚合和 provenance 保留。
- 给每条最终事实保留 `support_count` 和 `source_docs`。

当前结果：

- 100 条 candidate facts 融合成 69 条显式事实。
- `conflict_groups = 0`。

做得怎么样：

- 融合层现在是稳定的，图里最终事实不会乱堆重复边。
- 这一步的质量是够答辩的，尤其是“点开关系能追来源”这一点已经成立。

### 阶段 6：派生事实

做什么：

- 从显式事实和 sameAs 关系中派生 `has_time`、`has_role`、`influenced_by`、`same_as` 等边。
- 让图谱能回答更多 competency questions。

当前结果：

- 新增 22 条派生事实。
- CQ 覆盖从 `13/15` 提升到 `15/15`。

做得怎么样：

- 这是目前最明确的增益阶段之一。
- `CQ004` 因为 `has_role` 从不完整变完整，`CQ013` 因为 `same_as` 从不完整变完整。

### 阶段 7：评估

做什么：

- 评估 triple precision、mention detection、entity linking、sameAs、NIL、CQ coverage 等指标。
- 产出 `evaluation.json`、`relation_coverage.json`、`report.md`。

当前结果：

- `triple precision = 100%`
- `mention F1 = 72.73%`
- `entity_linking_topk = 100%`
- `sameAs F1 = 75%`
- `CQ fully covered after derivation = 15/15`

做得怎么样：

- 从“能不能答辩”这个角度，这一步已经给出了足够完整的量化证据。
- 评估结果可以直接和展示层、报告、Cypher 导出对应起来。

### 阶段 8：导出与展示

做什么：

- 导出 `graph.cypher`、`demo_bundle.json`、`graph_snapshot.json`、`review_snapshot.json`、`frontend_config.json`。
- 支持本地 workbench 和 Neo4j 双路径展示。

当前结果：

- 双层终图统计是 `602 nodes / 1026 edges`。
- 默认主视角是 `Alan Turing`，同时保留全量证据图。
- Neo4j 可直接导入，前端也可以直接吃已有输出目录。

做得怎么样：

- 展示链路现在已经完整连通到前端和 Neo4j。
- 当前 `500+` 规模由实体层和文档证据层共同构成，既能展示主图，也能展示证据来源。
- 这套结构很适合答辩场景下讲清楚“事实从哪里来”。

## 快速运行

### 直接跑默认管线

```bash
python3 -m turing_kg.cli run --input data/source_docs.jsonl --output-dir outputs
```

### 跑大语料版本

```bash
bash scripts/run_full_stack.sh --corpus-profile large
```

### 只复用已有输出，启动前端展示

```bash
npm --prefix frontend run build
python3 -m turing_kg.cli serve-demo --output-dir outputs_20260430_large_current_env_v5 --host 127.0.0.1 --port 8080
```

### 导入 Neo4j

```bash
bash scripts/neo4j_import.sh outputs_20260430_large_current_env_v5/graph.cypher
```

默认 Neo4j 账号密码：

```text
neo4j / turing-kg-pass
```

## 重要输出文件

以 [outputs_20260430_large_current_env_v5](/home/magicpjl/alan-turing-knowledge-graph/outputs_20260430_large_current_env_v5) 为例，最重要的是：

- [source_docs.jsonl](/home/magicpjl/alan-turing-knowledge-graph/outputs_20260430_large_current_env_v5/source_docs.jsonl)
- [entities.jsonl](/home/magicpjl/alan-turing-knowledge-graph/outputs_20260430_large_current_env_v5/entities.jsonl)
- [facts.jsonl](/home/magicpjl/alan-turing-knowledge-graph/outputs_20260430_large_current_env_v5/facts.jsonl)
- [derived_facts.jsonl](/home/magicpjl/alan-turing-knowledge-graph/outputs_20260430_large_current_env_v5/derived_facts.jsonl)
- [evaluation.json](/home/magicpjl/alan-turing-knowledge-graph/outputs_20260430_large_current_env_v5/evaluation.json)
- [report.md](/home/magicpjl/alan-turing-knowledge-graph/outputs_20260430_large_current_env_v5/report.md)
- [demo_bundle.json](/home/magicpjl/alan-turing-knowledge-graph/outputs_20260430_large_current_env_v5/demo_bundle.json)
- [graph_snapshot.json](/home/magicpjl/alan-turing-knowledge-graph/outputs_20260430_large_current_env_v5/graph_snapshot.json)
- [review_snapshot.json](/home/magicpjl/alan-turing-knowledge-graph/outputs_20260430_large_current_env_v5/review_snapshot.json)
- [graph.cypher](/home/magicpjl/alan-turing-knowledge-graph/outputs_20260430_large_current_env_v5/graph.cypher)

## Stagewise 路径

如果你想按阶段调试，也可以用：

```bash
bash scripts/run_quality_gate.sh --out-dir outputs_quality_gate
```

它会按下面顺序执行：

1. `build-taxonomy`
2. `extract`
3. `validate`
4. `link`
5. `fuse`
6. `bundle`
7. guardrail checks

## 相关目录

- `turing_kg/`: 主 Python 包和整条 KG pipeline
- `configs/`: schema、taxonomy、corpus source 配置
- `data/`: seed 数据、运行时语料、缓存
- `frontend/`: React + TypeScript + Vite 本地展示前端
- `scripts/`: 一键运行、Neo4j 导入、质量守门脚本
- `visualization/neovis/`: NeoVis 展示资产和兼容路径

## 一句话结论

这个项目已经完成了从“图灵主题文本”到“可验证、可展示、可导入 Neo4j 的知识图谱”的闭环，形成了一套主线完整、展示稳定、结果可复查的 Alan Turing 知识图谱系统。
