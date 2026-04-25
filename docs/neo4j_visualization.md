# Neo4j 与答辩展示页

当前展示层不再只是一个裸 Neovis 查询页，而是一个“答辩仪表盘 + 图谱浏览器”单页前端。

## 1. 页面读什么

展示页默认从当前输出目录读取两份文件：

- `demo_bundle.json`
  结构化汇总指标、CQ 覆盖、样例事实、sameAs、NIL 和未解析 mention。
- `frontend_config.json`
  Neo4j Browser URL、Bolt URL、默认用户名/密码，以及当前输出目录标签。

这两份文件都放在 `OUT_DIR/` 下。`python3 -m turing_kg.cli run` 会生成默认版本，`bash scripts/run_full_stack.sh` 会进一步把实际端口写进 `frontend_config.json`。

## 2. 推荐启动方式

```bash
bash scripts/run_full_stack.sh
```

脚本会自动完成：

1. 运行 KG pipeline
2. 生成 `evaluation.json`、`relation_coverage.json`、`demo_bundle.json`
3. 导入 `graph.cypher` 到 Neo4j
4. 启动展示页容器
5. 打印 Neo4j Browser、Bolt、展示页的实际地址

脚本默认会复用 `.venv-turing-kg` 里的现成依赖。只有缺少 `PyYAML`、`requests` 时才会尝试安装 `requirements.txt`。如果你已经准备好虚拟环境，或者当前机器不能联网，可以加：

```bash
INSTALL_DEPS=0 VENV_DIR=.venv-turing-kg bash scripts/run_full_stack.sh
```

如果默认端口 `7474`、`7687`、`8080` 被占用，脚本会自动选空闲端口，并把它们写入 `frontend_config.json`。

## 3. 手工启动

先生成输出：

```bash
python3 -m turing_kg.cli run --input data/source_docs.jsonl --output-dir outputs
python3 -m turing_kg.cli evaluate --output-dir outputs
```

再起 Neo4j 和展示页：

```bash
bash scripts/neo4j_import.sh outputs/graph.cypher
docker compose -f docker-compose.neo4j.yml --profile visualization up -d neovis
```

打开：

```text
Neo4j Browser: http://localhost:7474
Dashboard:     http://localhost:8080
```

## 4. 页面里有什么

- 顶部概览：输出目录、关键指标、链路摘要
- 系统主链路：表示、分类体系、抽取、链接、融合、派生、评测、展示
- 质量与覆盖：CQ 补全前后对比、gold 指标、sameAs / NIL / unresolved 分析
- 事实样例：显式事实与派生事实分开展示
- 图谱浏览：预设 Cypher 查询 + 自定义查询输入框

## 5. Neo4j 不可用时会怎样

页面不会白屏。

- 静态内容仍然可看：指标卡、CQ 覆盖、样例事实、误差分析都来自 `demo_bundle.json`
- 图谱区会显示连接失败信息
- 你可以在页面里手工修改 Bolt URL、用户名、密码后重新渲染

## 6. 常用答辩查询

页面内置以下预设查询：

- 核心人物与生平
- 战争与机器系统
- 融合与 sameAs
- 派生事实
- 来源证据

如果要手工查全图：

```cypher
MATCH p=(s:Entity)-[r]->(o:Entity)
WHERE NOT type(r) IN ['FACT_SUBJECT', 'FACT_OBJECT', 'SUPPORTED_BY']
RETURN p
LIMIT 80;
```
