# Alan Turing KG 答辩展示页

这个目录现在承载的是“答辩仪表盘 + 图谱浏览器”单页前端，而不是单纯的 Neovis 测试页。

页面会读取挂载到 `/data/` 下的：

- `demo_bundle.json`
- `frontend_config.json`

推荐直接运行：

```bash
bash scripts/run_full_stack.sh
```

如果依赖已经在虚拟环境里，脚本会直接复用；离线环境可以用 `INSTALL_DEPS=0` 跳过依赖安装。

更完整的启动说明见：

- `README.md`
- `docs/neo4j_visualization.md`
