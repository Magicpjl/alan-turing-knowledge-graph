# Alan Turing KG 系统模块说明与理论映射

## 1. 系统定位

这个仓库不是单个抽取脚本，而是一条完整的 Alan Turing 主题知识图谱构建链路：从知识表示和分类体系出发，经过约束抽取、实体链接、知识融合、派生补全、质量评测，最终落到 Neo4j 与答辩展示页。它的目标不是“把三元组跑出来”，而是做一个**可复现、可解释、可验收**的课程原型。

典型运行方式：

```bash
python3 -m turing_kg.cli run --input data/source_docs.jsonl --output-dir outputs
bash scripts/run_full_stack.sh
```

核心输出：

- `mentions.jsonl` / `unresolved_mentions.jsonl`
- `candidate_facts.jsonl` / `linked_facts.jsonl` / `facts.jsonl`
- `derived_facts.jsonl` / `derived_entities.jsonl`
- `sameas_candidates.jsonl` / `conflicts.jsonl`
- `evaluation.json` / `relation_coverage.json`
- `demo_bundle.json` / `frontend_config.json`
- `report.md` / `graph.cypher`

## 2. 端到端链路

```text
source_docs.jsonl
  -> schema / constraints / competency questions
  -> taxonomy build / alias index / vector index
  -> constrained extraction / mention detection
  -> ontology validation / grounding
  -> candidate generation / rerank / collective linking / NIL clustering
  -> sameAs matching / corroboration / conflict resolution
  -> derived fact materialization
  -> evaluation / demo bundle / report / cypher export
  -> Neo4j Browser / defense dashboard
```

这条链路对应课程第 2-5 章主线：

- 第 2 章：知识表示
- 第 3 章：知识体系构建与知识融合
- 第 4 章：实体识别与扩展
- 第 5 章：实体消歧

## 3. 模块分层

### 3.1 知识表示与配置层

**代码位置**：`configs/*`、`turing_kg/config.py`、`turing_kg/models.py`、`turing_kg/io_utils.py`

- 负责定义实体类型、关系、qualifier、single-value 约束，以及文档、mention、fact、taxonomy node 的统一数据结构。
- 对应 PPT 第 2 章里的 RDF/RDFS/OWL 风格表示与约束思想。
- 当前实现是 YAML schema + JSONL facts + Cypher export；还不是完整 RDF/OWL 推理系统。

### 3.2 本体引导层

**代码位置**：`turing_kg/ontology/bootstrap.py`

- 根据 competency questions 和 seed topics，辅助检查 schema 是否覆盖课程要求的问题空间。
- 对应 PPT 第 3 章“知识体系构建”中的手工构建 + 自动引导。
- 当前更像 bootstrap / 校验工具，不是在线推理器。

### 3.3 分类体系与候选空间层

**代码位置**：`turing_kg/taxonomy/*`

- 用本地 seed 和可选远程源构建 Turing 领域 taxonomy，提供 alias lookup、轻量向量检索和 authority score。
- 输出 `taxonomy_nodes.jsonl`、`taxonomy_alias_index.json`、`taxonomy_vectors.jsonl`、`taxonomy_report.json`。
- 对应 PPT 第 3 章 taxonomy / ontology 区分，以及第 2 章“数值化表示”的工程落地。

### 3.4 实体识别与约束抽取层

**代码位置**：`turing_kg/extraction/constrained_extractor.py`

- 在 schema 和 taxonomy 约束下做 mention 检测、关系抽取和 evidence 保留。
- 输出 `raw_extractions.jsonl`、`mentions.jsonl`、`unresolved_mentions.jsonl`、`prerag_context.jsonl`。
- 对应 PPT 第 4 章 NER、关系抽取、开放域识别。
- 当前以规则、别名、启发式约束抽取为主，不是监督式 NER 模型。

### 3.5 本体校验与轻量 grounding 层

**代码位置**：`turing_kg/validation/ontology_validator.py`

- 检查 relation 是否存在、domain/range 是否匹配、qualifier 是否合法，并做轻量 evidence grounding。
- 输出 `candidate_facts.jsonl` 和 `rejected_facts.jsonl`。
- 对应 PPT 第 2 章“语义约束”和第 3 章“规范化描述”。

### 3.6 实体链接与消歧层

**代码位置**：`turing_kg/entity_linking/*`

- 负责候选发现、局部重排、文档一致性、`linked/review/nil` 状态决策、NIL 聚类和远程 taxonomy proposal。
- 输出 `linked_facts.jsonl`、`entity_linking.jsonl`、`entities.jsonl`、`taxonomy_proposals.jsonl`。
- 对应 PPT 第 5 章候选实体发现、局部链接、协同链接、NIL。
- 当前实现已经具备可答辩的 EDL 雏形，但还不是端到端神经 EDL。

### 3.7 知识融合层

**代码位置**：`turing_kg/fusion/sameas_matcher.py`、`corroborator.py`、`conflict_resolver.py`

- 负责 sameAs 候选、证据聚合、claim 级合并、single-value 冲突保留。
- 输出 `sameas_candidates.jsonl`、`fusion_claim_groups.jsonl`、`conflicts.jsonl`、最终 `facts.jsonl`。
- 对应 PPT 第 3 章知识融合、实例对齐、冲突解决。
- 当前 sameAs 已利用 alias、authority id、local neighborhood 三类信号。

### 3.8 派生补全层

**代码位置**：`turing_kg/fusion/derivation.py`

- 把融合后的 claim 进一步物化为“答辩可解释”的派生边：
  - qualifier -> `has_time`
  - qualifier -> `has_role`
  - `influenced` -> `influenced_by`
  - `accepted_auto` sameAs -> `same_as`
- 同时生成 `derived_entities.jsonl` 和 `derived_facts.jsonl`。
- 这层是本次“增厚”的关键，因为它直接补齐了 CQ004、CQ013 这类课程验收很容易追问的空洞。

### 3.9 低置信样本审阅层

**代码位置**：`turing_kg/agents/*`

- 对低置信 fact、review link、sameAs review 候选做可选的人机协同审阅。
- 输出 `agentic_reviews.jsonl`。
- 不是课程某一章的核心算法，但在工程验收里很有价值，因为它强化了“可解释复核”。

### 3.10 评测层

**代码位置**：`turing_kg/evaluate.py`、`data/gold/*`

- 负责事实质量、mention detection、entity linking、sameAs、NIL、graph compactness、information retention、CQ coverage 的统一评估。
- 默认自动发现 `data/gold/*.jsonl`，优先给出实数指标；缺失 gold 时再回退到 proxy metric。
- 输出 `evaluation.json` 和 `relation_coverage.json`。
- 对应 PPT 第 4 章和第 5 章里的抽取 / 消歧评测思想。

### 3.11 编排与导出层

**代码位置**：`turing_kg/pipeline.py`、`turing_kg/cli.py`、`turing_kg/exporter.py`

- 把建模、抽取、链接、融合、派生、评测串成一条可复现实验流水线。
- 输出报告、Cypher、JSONL 全量中间件，并负责把 demo 所需的结构化产物写齐。
- 这是“能跑”和“能验收”之间的桥。

### 3.12 答辩展示前端层

**代码位置**：`visualization/neovis/index.html`、`docs/neo4j_visualization.md`、`scripts/run_full_stack.sh`

- 页面不是只给图，而是把**指标卡、CQ 覆盖、sameAs/NIL、显式事实、派生事实、图谱浏览**放在同一页。
- 它消费：
  - `demo_bundle.json`
  - `frontend_config.json`
- 当 Neo4j 可用时展示动态图；当 Neo4j 暂时不可用时，静态答辩内容仍然完整可看。
- 这一层对应课程项目展示阶段，把“工程结果”转成“老师能一眼看懂的证据链”。

## 4. 与课程 PPT 的对应关系

| PPT 章节 | 理论重点 | 仓库对应模块 | 当前工程形态 |
| --- | --- | --- | --- |
| 第 2 章：知识表示 | 三元组、RDF/RDFS/OWL、约束、数值化表示 | `config.py`、`models.py`、`exporter.py`、taxonomy index | YAML schema + JSONL facts + Cypher + 轻量向量检索 |
| 第 3 章：知识体系构建与知识融合 | taxonomy / ontology、自动构建、实体对齐、冲突解决 | `ontology/*`、`taxonomy/*`、`fusion/*` | seed taxonomy + sameAs + corroboration + conflict handling |
| 第 4 章：实体识别和扩展 | NER、信息抽取、实体扩展 | `extraction/*`、部分 `entity_linking/*` | 规则约束抽取 + unresolved mention 保留 + taxonomy proposals |
| 第 5 章：实体消歧 | 候选生成、局部链接、协同链接、NIL | `entity_linking/*`、`evaluate.py` | candidate generation + rerank + collective linking + NIL clustering |

## 5. 当前版本最值得强调的“增厚点”

答辩时建议优先强调下面 5 点：

1. **不是单点抽取，而是完整闭环**
   从 schema 到展示页全链路可跑，模块边界明确。

2. **引入了派生补全，不是只堆节点数量**
   `has_time`、`has_role`、`influenced_by`、`same_as` 明确提升了 CQ 覆盖。

3. **评测不再只有 proxy**
   默认 gold 已经接入，`triple_precision`、`mention_detection`、`entity_linking_topk`、`sameAs`、`NIL` 都能给实数。

4. **sameAs 和 NIL 都能演示**
   不只是“链接成功”，还能解释“为什么自动融合”“为什么保留 NIL cluster”。

5. **展示层专门为课程验收设计**
   老师可以在一个页面里同时看到：指标、事实、错误面、CQ 覆盖和图谱浏览。

## 6. 如果老师追问还能怎么做前沿化

可以从下面几条回答：

1. 符号约束 + 神经表示联合建模，把当前轻量向量检索升级成 KG embedding / GNN。
2. 抽取和链接从串行流水线升级成联合 EDL，减少误差传播。
3. sameAs 和 conflict resolution 上进一步做概率真值发现和时间一致性推断。
4. 把 NIL cluster 回填 taxonomy，形成“发现新实体 -> 增量建库”的闭环。
5. 在展示层增加交互式错误切片、人工审核台和更多答辩预设查询。
