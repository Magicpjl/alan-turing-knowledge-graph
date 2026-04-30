# Workbench 与 Neo4j 可视化

当前默认展示路径已经从单独的 `visualization/neovis/` 切到本地 workbench：

- `frontend/`
  React + TypeScript + Vite 前端，负责四阶段答辩界面
- `python3 -m turing_kg.cli serve-demo`
  Python 只读服务，托管 `frontend/dist` 与 `/api/*`
- `graph_snapshot.json`
  主图谱视图的数据来源，不依赖 Neo4j 才能渲染
- `review_snapshot.json`
  抽取、链接、sameAs、NIL、unresolved 的聚合视图

Neo4j 现在是附加浏览能力，而不是页面能否打开的必要条件。

## 1. 展示层读什么

默认 workbench 主要消费以下输出文件：

- `demo_bundle.json`
  答辩概览、样例事实、CQ coverage、关键指标
- `graph_snapshot.json`
  图谱 pane 的节点/边快照
- `review_snapshot.json`
  mention / linking / sameAs / NIL 的 review 数据
- `frontend_config.json`
  Neo4j Browser/Bolt 地址、默认账号、输出目录标签

这些文件都位于 `OUT_DIR/` 下。`python3 -m turing_kg.cli run` 或 `bundle` 会生成默认版本，`bash scripts/run_full_stack.sh` 会进一步把实际端口写进 `frontend_config.json`。

## 2. 推荐启动方式

```bash
bash scripts/run_full_stack.sh
```

脚本会自动完成：

1. 运行 KG pipeline
2. 生成 `evaluation.json`、`relation_coverage.json`
3. 写出 `demo_bundle.json`、`graph_snapshot.json`、`review_snapshot.json`
4. 构建 `frontend/`
5. 启动 `serve-demo` 到 `http://localhost:8080`
6. 如果 Docker 可用，再导入 `graph.cypher` 并打印 Neo4j 地址

如果 Docker 不可用，脚本仍然会把 workbench 起起来，只是 Neo4j Browser 入口不可用。

如果默认端口 `8080`、`7474`、`7687` 被占用，脚本会自动改用空闲端口，并把实际端口打印出来。

如果要先做一次更厚的图灵语料构建，再在那份固定输出上持续改前端，推荐这样用：

```bash
bash scripts/run_full_stack.sh --corpus-profile large
```

然后后续复用已有输出：

```bash
bash scripts/run_full_stack.sh --reuse-output outputs_20260427_local_refresh --skip-tests --skip-neo4j
```

`--reuse-output` 会直接复用现有 `OUT_DIR/`，跳过远程语料刷新和 KG pipeline，只更新 demo 产物、重建前端并启动 workbench。

## 3. 手工启动

先生成输出：

```bash
python3 -m turing_kg.cli run --input data/source_docs.jsonl --output-dir outputs
python3 -m turing_kg.cli evaluate --output-dir outputs
```

构建前端并启动本地服务：

```bash
npm --prefix frontend install
npm --prefix frontend run build
python3 -m turing_kg.cli serve-demo --output-dir outputs --host 127.0.0.1 --port 8080
```

可选地，再把图导入 Neo4j：

```bash
bash scripts/neo4j_import.sh outputs/graph.cypher
```

打开：

```text
Workbench:     http://localhost:8080
Neo4j Browser: http://localhost:7474
```

## 4. API 约定

`serve-demo` 暴露以下只读端点：

- `GET /health`
- `GET /api/demo`
  返回 `demo_bundle.json`、`frontend_config.json`、输出目录标签和 Neo4j URL
- `GET /api/review`
  返回 review snapshot：link status、sameAs、NIL、unresolved、代表性 linked facts
- `GET /api/graph-snapshot`
  返回图谱 pane 需要的节点/边 JSON
- `GET /api/report`
  返回 report excerpt、关键指标、预设答辩查询和结论摘要

v1 没有任何 `POST` 写接口。展示层只消费现有输出，不会在页面里重新跑 pipeline。

## 5. 页面里有什么

workbench 分成四个阶段：

1. `语料与范围`
   输出目录、taxonomy/source 概况、artifact 健康状态、主链路说明
2. `抽取与链接`
   mentions、unresolved、linked/review/nil 分布、sameAs 与 top-k candidate
3. `图谱与证据`
   `@antv/g6` 渲染的 JSON graph snapshot，支持类型/关系/显式-派生过滤与 Neo4j Browser 跳转
4. `结果与质量`
   CQ coverage、precision/F1、显式/派生事实样例、report excerpt、答辩用结论

## 6. Neo4j 不可用时会怎样

页面不会白屏。

- 前 3 个非 Neo4j 区域仍然完整可看
- 图谱 pane 继续使用 `graph_snapshot.json` 正常渲染
- “打开 Neo4j Browser” 只是额外入口；没起 Neo4j 时不影响本地 workbench

## 7. Legacy Neovis

旧的 `visualization/neovis/` 与 `docker-compose.neo4j.yml` 里的 `neovis` 服务仍然保留，便于对比或回退：

```bash
docker compose -f docker-compose.neo4j.yml --profile visualization up -d neovis
```

但它已经不是默认展示路径。默认路径是 `serve-demo` 提供的本地 workbench。
