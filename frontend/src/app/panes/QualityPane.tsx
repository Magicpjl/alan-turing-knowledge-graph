import { formatConfidence, formatNumber, formatPercent } from "../lib/format";
import type { DemoPayload, ReportPayload, ReviewSnapshot } from "../types/api";

export function QualityPane({
  demo,
  review,
  report,
  onReload,
}: {
  demo: DemoPayload;
  review: ReviewSnapshot;
  report: ReportPayload;
  onReload: () => void;
}) {
  const bundle = demo.demo_bundle;
  const metrics = bundle.metrics;
  const relationCoverage = bundle.relation_coverage;
  const rawUnresolvedCount = review.summary.raw_unresolved_mention_count ?? review.summary.unresolved_mention_count ?? 0;
  const factBearingUnresolvedCount =
    review.summary.fact_bearing_unresolved_mention_count ?? rawUnresolvedCount;
  const heuristicOnlyUnresolvedCount =
    review.summary.heuristic_only_unresolved_mention_count ?? Math.max(0, rawUnresolvedCount - factBearingUnresolvedCount);
  const nilLinkCount = review.summary.nil_link_count ?? review.summary.nil_cluster_count ?? 0;

  const metricRows = [
    {
      label: "三元组精度",
      value: formatPercent(report.metrics.triple_precision?.precision, 0),
      detail: `${formatNumber(report.metrics.triple_precision?.labeled_count)} 条人工标注`,
    },
    {
      label: "mention 识别 F1",
      value: formatPercent(report.metrics.mention_detection?.f1, 0),
      detail: `P ${formatPercent(report.metrics.mention_detection?.precision, 0)} / R ${formatPercent(report.metrics.mention_detection?.recall, 0)}`,
    },
    {
      label: "链接 Top-K",
      value: formatPercent(report.metrics.entity_linking_topk?.topk_hit_rate, 0),
      detail: `${formatNumber(report.metrics.entity_linking_topk?.labeled_mentions)} 条标注 mention`,
    },
    {
      label: "sameAs F1",
      value: formatPercent(report.metrics.sameas_quality?.f1, 0),
      detail: `${formatNumber(report.metrics.sameas_quality?.predicted_auto_accept)} 条自动接受`,
    },
    {
      label: "NIL F1",
      value: formatPercent(report.metrics.nil_linking_quality?.nil_f1, 0),
      detail: `${formatPercent(report.metrics.nil_linking_quality?.nil_cluster_match_rate, 0)} 分组匹配率`,
    },
    {
      label: "去重比例",
      value: formatPercent(metrics.graph_compactness?.dedup_ratio, 0),
      detail: `${formatNumber(metrics.graph_compactness?.candidate_facts)} -> ${formatNumber(metrics.graph_compactness?.fused_facts)}`,
    },
  ];

  return (
    <section className="pane-shell">
      <div className="pane-header">
        <div>
          <p className="eyebrow">结果与质量</p>
          <h3>结果与质量</h3>
          <p className="section-copy">
            汇总图谱最终结果，说明能回答哪些问题，以及质量指标表现如何。
          </p>
        </div>
        <button className="primary-button" type="button" onClick={onReload}>
          重新读取最新输出
        </button>
      </div>

      <div className="card-grid card-grid--metrics">
        <article className="section-card">
          <span className="micro-kicker">问题覆盖</span>
          <strong className="metric-value">
            {report.coverage.fully_covered_after_derivation}/{report.coverage.question_count}
          </strong>
          <p className="muted">
            派生前 {report.coverage.fully_covered_before_derivation} / 派生后 {report.coverage.fully_covered_after_derivation}
          </p>
        </article>
        <article className="section-card">
          <span className="micro-kicker">显式 / 派生</span>
          <strong className="metric-value">
            {formatNumber(bundle.pipeline_summary.fused_facts)} / {formatNumber(bundle.pipeline_summary.derived_facts)}
          </strong>
          <p className="muted">派生层主要贡献 has_role、has_time、same_as。</p>
        </article>
        <article className="section-card">
          <span className="micro-kicker">事实链未解析</span>
          <strong className="metric-value">
            {formatNumber(factBearingUnresolvedCount)}
          </strong>
          <p className="muted">
            原始未解析 {formatNumber(rawUnresolvedCount)}，其中启发式噪声 {formatNumber(heuristicOnlyUnresolvedCount)}。
          </p>
        </article>
        <article className="section-card">
          <span className="micro-kicker">待复核 / NIL</span>
          <strong className="metric-value">
            {formatNumber(review.summary.review_link_count)} / {formatNumber(nilLinkCount)}
          </strong>
          <p className="muted">
            当前 NIL cluster {formatNumber(review.summary.nil_cluster_count)} 个，把不确定链接保留下来继续复核。
          </p>
        </article>
      </div>

      <div className="content-grid content-grid--two">
        <article className="section-card">
          <div className="section-head">
            <div>
              <p className="micro-kicker">指标概览</p>
              <h4>核心指标</h4>
            </div>
          </div>
          <div className="kpi-list">
            {metricRows.map((metric) => (
              <div className="kpi-row" key={metric.label}>
                <div className="kpi-meta">
                  <strong className="kpi-label">{metric.label}</strong>
                  <small>{metric.detail}</small>
                </div>
                <div className="kpi-value">{metric.value}</div>
              </div>
            ))}
          </div>
        </article>

        <article className="section-card">
          <div className="section-head">
            <div>
              <p className="micro-kicker">派生增益</p>
              <h4>CQ 覆盖与派生提升</h4>
            </div>
          </div>

          <div className="coverage-overview">
            <div className="coverage-badge">
              <span>派生前完整覆盖</span>
              <strong>{formatPercent(report.coverage.fully_covered_before_derivation / Math.max(report.coverage.question_count || 1, 1), 0)}</strong>
            </div>
            <div className="coverage-badge">
              <span>派生后完整覆盖</span>
              <strong>{formatPercent(report.coverage.fully_covered_after_derivation / Math.max(report.coverage.question_count || 1, 1), 0)}</strong>
            </div>
          </div>

          <div className="list-stack">
            {bundle.examples.coverage_improvements.length ? (
              bundle.examples.coverage_improvements.map((item) => (
                <div className="fact-brief" key={item.id}>
                  <strong>{item.id}</strong>
                  <p>
                    派生前 {formatPercent(item.coverage_ratio_before_derivation, 0)} / 派生后{" "}
                    {formatPercent(item.coverage_ratio_after_derivation, 0)}
                  </p>
                  <small>
                    补齐了 {item.missing_before_derivation.join("、")}，现在可用 {item.covered_after_derivation.join("、")}
                  </small>
                </div>
              ))
            ) : (
              <div className="empty-slot compact">当前没有记录到 coverage uplift 样例。</div>
            )}
          </div>

          <div className="mini-panel">
            <h5>覆盖详情</h5>
            <div className="coverage-table">
              <div className="coverage-table-head">
                <span>CQ</span>
                <span>状态</span>
                <span>派生后覆盖</span>
              </div>
              {(relationCoverage.details || []).slice(0, 8).map((detail) => (
                <div className="coverage-table-row" key={detail.id}>
                  <strong>{detail.id}</strong>
                  <span>{detail.fully_covered_after_derivation ? "完整" : "部分"}</span>
                  <span>{formatPercent(detail.coverage_ratio_after_derivation, 0)}</span>
                </div>
              ))}
            </div>
          </div>
        </article>
      </div>

      <div className="content-grid content-grid--two">
        <article className="section-card">
          <div className="section-head">
            <div>
              <p className="micro-kicker">事实样例</p>
              <h4>显式事实与派生事实样例</h4>
            </div>
          </div>
          <div className="stacked-panels">
            <div className="mini-panel">
              <h5>显式事实</h5>
              {bundle.examples.facts.slice(0, 5).map((fact) => (
                <div className="fact-brief" key={fact.claim_id || `${fact.subject}-${fact.relation}-${fact.object}`}>
                  <strong>
                    {fact.subject} -[{fact.relation}]-&gt; {fact.object}
                  </strong>
                  <p>
                    置信度 {formatConfidence(fact.confidence, 3)} / 支持次数 {fact.support_count}
                  </p>
                  <small>{fact.source_docs.join("、") || "未记录来源文档"}</small>
                </div>
              ))}
            </div>
            <div className="mini-panel">
              <h5>派生事实</h5>
              {bundle.examples.derived_facts.slice(0, 5).map((fact) => (
                <div className="fact-brief" key={fact.claim_id || `${fact.subject}-${fact.relation}-${fact.object}`}>
                  <strong>
                    {fact.subject} -[{fact.relation}]-&gt; {fact.object}
                  </strong>
                  <p>
                    {fact.derivation_type || fact.fact_origin} / 置信度 {formatConfidence(fact.confidence, 3)}
                  </p>
                  <small>{fact.source_docs.join("、") || "由规则或 sameAs 物化得到"}</small>
                </div>
              ))}
            </div>
          </div>
        </article>

        <article className="section-card">
          <div className="section-head">
            <div>
              <p className="micro-kicker">结果结论</p>
              <h4>结果结论</h4>
            </div>
          </div>
          <div className="callout-stack">
            {report.key_takeaways.map((item) => (
              <p key={item}>{item}</p>
            ))}
          </div>
          <div className="mini-panel">
            <h5>预设 Neo4j 查询</h5>
            {report.preset_queries.map((query) => (
              <div className="query-card" key={query.id}>
                <strong>{query.label}</strong>
                <p>{query.description}</p>
                <pre>{query.query}</pre>
              </div>
            ))}
          </div>
        </article>
      </div>

      <div className="content-grid content-grid--wide">
        <article className="section-card">
          <div className="section-head">
            <div>
              <p className="micro-kicker">报告摘录</p>
              <h4>报告摘录</h4>
            </div>
          </div>
          <pre className="report-block">{report.report_excerpt}</pre>
        </article>
      </div>
    </section>
  );
}
