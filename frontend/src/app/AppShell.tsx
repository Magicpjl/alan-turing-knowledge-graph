import { lazy, Suspense, startTransition, useEffect, useState } from "react";

import { loadWorkbenchData } from "./lib/api";
import { cn, formatDateTime, formatNumber, formatPercent } from "./lib/format";
import { QualityPane } from "./panes/QualityPane";
import { ReviewPane } from "./panes/ReviewPane";
import { ScopePane } from "./panes/ScopePane";
import type { WorkbenchData } from "./types/api";

const GraphPane = lazy(async () => {
  const module = await import("./panes/GraphPane");
  return { default: module.GraphPane };
});

type StageId = "scope" | "review" | "graph" | "quality";

const STAGES: Array<{ id: StageId; index: string; label: string; hint: string; overview: string }> = [
  {
    id: "scope",
    index: "01",
    label: "语料与范围",
    hint: "资料来源、覆盖对象、输出目录",
    overview: "说明这次用了哪些资料，图谱覆盖到哪些对象，当前输出是否完整。",
  },
  {
    id: "review",
    index: "02",
    label: "抽取与链接",
    hint: "识别 mentions、生成事实、完成实体链接",
    overview: "展示文本抽取出的实体和关系，以及哪些链接已确定、哪些仍需复核。",
  },
  {
    id: "graph",
    index: "03",
    label: "图谱与证据",
    hint: "按类型查看图谱、点击节点追证据",
    overview: "把融合后的事实按实体类型稳定排布，点击节点或关系查看来源与相连关系。",
  },
  {
    id: "quality",
    index: "04",
    label: "结果与质量",
    hint: "覆盖率、精度、派生增益、最终结论",
    overview: "汇总图谱最终结果，说明能回答哪些问题，以及质量指标表现如何。",
  },
];

function stageIndex(stageId: StageId): number {
  return STAGES.findIndex((stage) => stage.id === stageId);
}

export function AppShell() {
  const [data, setData] = useState<WorkbenchData | null>(null);
  const [activeStage, setActiveStage] = useState<StageId>("scope");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [reloadSeed, setReloadSeed] = useState(0);

  useEffect(() => {
    let cancelled = false;

    async function load() {
      setLoading(true);
      setError(null);
      try {
        const next = await loadWorkbenchData();
        if (cancelled) {
          return;
        }
        startTransition(() => {
          setData(next);
        });
      } catch (caughtError) {
        if (!cancelled) {
          setError(caughtError instanceof Error ? caughtError.message : "加载展示数据失败。");
        }
      } finally {
        if (!cancelled) {
          setLoading(false);
        }
      }
    }

    void load();
    return () => {
      cancelled = true;
    };
  }, [reloadSeed]);

  if (loading) {
    return (
      <div className="state-shell">
        <div className="state-card">
          <p className="eyebrow">Alan Turing</p>
          <h1>正在加载展示数据</h1>
          <p>页面正在读取图谱结果与评估结果。</p>
        </div>
      </div>
    );
  }

  if (error || !data) {
    return (
      <div className="state-shell">
        <div className="state-card state-card--error">
          <p className="eyebrow">加载失败</p>
          <h1>页面没有拿到展示数据</h1>
          <p>{error || "未知错误。"}</p>
          <button className="primary-button" type="button" onClick={() => setReloadSeed((value) => value + 1)}>
            重新加载
          </button>
        </div>
      </div>
    );
  }

  const summary = data.demo.demo_bundle.pipeline_summary;
  const coverage = data.report.coverage;
  const corpus = data.demo.corpus_summary || data.demo.demo_bundle.corpus_summary;
  const activeIndex = stageIndex(activeStage);
  const activeMeta = STAGES[activeIndex] || STAGES[0];
  const keyFiles = data.demo.demo_bundle.artifacts.key_files;
  const availableFiles = data.demo.demo_bundle.artifacts.available_files;
  const artifactReadyCount = keyFiles.filter((file) => availableFiles.includes(file)).length;

  function goToStage(stageId: StageId) {
    startTransition(() => {
      setActiveStage(stageId);
    });
  }

  function nextStage() {
    const next = STAGES[activeIndex + 1];
    if (next) {
      goToStage(next.id);
    }
  }

  function previousStage() {
    const previous = STAGES[activeIndex - 1];
    if (previous) {
      goToStage(previous.id);
    }
  }

  return (
    <div className="app-shell">
      <div className="page-aura page-aura--one" />
      <div className="page-aura page-aura--two" />

      <aside className="shell-rail">
        <div className="brand-block">
          <p className="eyebrow">Alan Turing</p>
          <h1>Alan Turing 知识图谱展示</h1>
          <p className="support-copy">
            围绕 Alan Turing 的人物、机构、地点、文献与机器系统，展示图谱构建过程与最终结果。
          </p>
        </div>

        <div className="rail-panel">
          <span className="micro-kicker">当前输出目录</span>
          <strong>{data.demo.output_dir_label}</strong>
          <span className="muted">{formatDateTime(data.demo.demo_bundle.generated_at)}</span>
        </div>

        <nav className="stage-nav" aria-label="工作台阶段">
          {STAGES.map((stage) => (
            <button
              key={stage.id}
              className={cn("stage-pill", activeStage === stage.id && "is-active")}
              type="button"
              onClick={() => goToStage(stage.id)}
            >
              <span>{stage.index}</span>
              <strong>{stage.label}</strong>
              <small>{stage.hint}</small>
            </button>
          ))}
        </nav>

        <div className="rail-panel">
          <span className="micro-kicker">深入查看</span>
          <a className="inline-link" href={data.demo.urls.neo4j_browser} rel="noreferrer" target="_blank">
            打开 Neo4j Browser
          </a>
          <code>{data.demo.urls.neo4j_bolt}</code>
          <span className="muted">需要继续查看节点与关系细节时，可以从这里进入 Neo4j。</span>
        </div>

        <div className="rail-metric-grid">
          <div className="rail-metric">
            <span>语料文档</span>
            <strong>{formatNumber(corpus.doc_count)}</strong>
          </div>
          <div className="rail-metric">
            <span>产物健康</span>
            <strong>
              {artifactReadyCount}/{keyFiles.length}
            </strong>
          </div>
          <div className="rail-metric">
            <span>CQ 覆盖</span>
            <strong>
              {coverage.fully_covered_after_derivation}/{coverage.question_count}
            </strong>
          </div>
          <div className="rail-metric">
            <span>显式 / 派生</span>
            <strong>
              {formatNumber(summary.fused_facts)} / {formatNumber(summary.derived_facts)}
            </strong>
          </div>
        </div>
      </aside>

      <main className="shell-main">
        <header className="hero-card">
          <div className="hero-copy">
            <p className="eyebrow">阶段 {activeMeta.index}</p>
            <h2>{activeMeta.label}</h2>
            <p>{activeMeta.overview}</p>
          </div>

          <div className="hero-stats">
            <div className="stat-card">
              <span>分类体系</span>
              <strong>{formatNumber(summary.taxonomy_nodes)}</strong>
              <small>{formatNumber(summary.taxonomy_aliases)} 个别名</small>
            </div>
            <div className="stat-card">
              <span>识别 mentions</span>
              <strong>{formatNumber(summary.mentions)}</strong>
              <small>{formatNumber(summary.unresolved_mentions)} 个未解析</small>
            </div>
            <div className="stat-card">
              <span>链接质量</span>
              <strong>{formatPercent(data.report.metrics.entity_linking_topk?.topk_hit_rate, 0)}</strong>
              <small>Top-K 命中率</small>
            </div>
            <div className="stat-card">
              <span>三元组精度</span>
              <strong>{formatPercent(data.report.metrics.triple_precision?.precision, 0)}</strong>
              <small>{formatNumber(data.report.metrics.triple_precision?.labeled_count)} 条标注</small>
            </div>
          </div>
        </header>

        <div className="toolbar-row">
          <div className="toolbar-chip-group" aria-label="阶段导航快捷操作">
            {activeIndex > 0 ? (
              <button className="ghost-button" type="button" onClick={previousStage}>
                上一步
              </button>
            ) : null}
            {activeIndex < STAGES.length - 1 ? (
              <button className="primary-button" type="button" onClick={nextStage}>
                下一步
              </button>
            ) : (
              <button className="primary-button" type="button" onClick={() => setReloadSeed((value) => value + 1)}>
                刷新数据
              </button>
            )}
          </div>
          <div className="toolbar-meta">
            <span>当前图谱规模：{formatNumber(data.graph.summary.node_count)} 个节点 / {formatNumber(data.graph.summary.edge_count)} 条关系</span>
            <span>派生事实新增覆盖：{coverage.fully_covered_after_derivation - coverage.fully_covered_before_derivation} 个问题</span>
          </div>
        </div>

        <section className="stage-viewport">
          {activeStage === "scope" ? (
            <ScopePane demo={data.demo} graph={data.graph} report={data.report} onNext={nextStage} />
          ) : null}
          {activeStage === "review" ? (
            <ReviewPane review={data.review} demo={data.demo} onNext={nextStage} />
          ) : null}
          {activeStage === "graph" ? (
            <Suspense fallback={<div className="empty-slot">正在加载图谱视图…</div>}>
              <GraphPane graph={data.graph} demo={data.demo} report={data.report} onNext={nextStage} />
            </Suspense>
          ) : null}
          {activeStage === "quality" ? (
            <QualityPane demo={data.demo} review={data.review} report={data.report} onReload={() => setReloadSeed((value) => value + 1)} />
          ) : null}
        </section>
      </main>
    </div>
  );
}
