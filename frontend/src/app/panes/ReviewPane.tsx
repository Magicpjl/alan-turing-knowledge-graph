import { formatConfidence, formatList, formatNumber, formatPercent } from "../lib/format";
import type { DemoPayload, ReviewLinkedFact, ReviewSnapshot } from "../types/api";

function statusLabel(status: string): string {
  if (status === "linked") {
    return "已链接";
  }
  if (status === "review") {
    return "待复核";
  }
  if (status === "nil") {
    return "NIL";
  }
  return status || "未知";
}

function renderLinkSummary(fact: ReviewLinkedFact, side: "subject_linking" | "object_linking") {
  const link = fact[side];
  return (
    <div className="mini-card">
      <div className="mini-card-topline">
        <strong>{link.mention || "未记录 mention"}</strong>
        <span className={`status-tag status-tag--${link.link_status}`}>{statusLabel(link.link_status)}</span>
      </div>
      <p>
        目标类型：{link.expected_type || "-"} / 置信度：{formatConfidence(link.confidence, 3)}
      </p>
      <small>{link.reason || "无附加说明"}</small>
      {link.final_link.canonical_name ? (
        <div className="candidate-line">
          <span>最终链接</span>
          <strong>{link.final_link.canonical_name}</strong>
        </div>
      ) : null}
      {link.nil_cluster_id ? <div className="candidate-line"><span>NIL 分组</span><strong>{link.nil_cluster_id}</strong></div> : null}
      {link.top_k_candidates.length ? (
        <div className="candidate-stack">
          {link.top_k_candidates.slice(0, 3).map((candidate) => (
            <div className="candidate-row" key={`${candidate.entity_id}-${candidate.score}`}>
              <strong>{candidate.canonical_name || candidate.entity_id || "候选实体"}</strong>
              <span>{formatConfidence(candidate.score, 3)}</span>
              <small>{formatList(candidate.matched_by, 3)}</small>
            </div>
          ))}
        </div>
      ) : null}
    </div>
  );
}

export function ReviewPane({
  review,
  demo,
  onNext,
}: {
  review: ReviewSnapshot;
  demo: DemoPayload;
  onNext: () => void;
}) {
  const summary = review.summary;
  const statusCounts = review.link_status_distribution.status_counts;
  const rawUnresolvedCount = summary.raw_unresolved_mention_count ?? summary.unresolved_mention_count ?? 0;
  const factBearingUnresolvedCount = summary.fact_bearing_unresolved_mention_count ?? rawUnresolvedCount;
  const heuristicOnlyUnresolvedCount =
    summary.heuristic_only_unresolved_mention_count ?? Math.max(0, rawUnresolvedCount - factBearingUnresolvedCount);
  const nilLinkCount = summary.nil_link_count ?? summary.nil_cluster_count ?? 0;
  const problemBuckets = review.problem_buckets || {
    unresolved_by_detector: [],
    review_by_type_relation: [],
    nil_by_type_relation: [],
  };
  const topDetectorBucket = problemBuckets.unresolved_by_detector[0];
  const topReviewBucket = problemBuckets.review_by_type_relation[0];
  const topNilBucket = problemBuckets.nil_by_type_relation[0];

  return (
    <section className="pane-shell">
      <div className="pane-header">
        <div>
          <p className="eyebrow">抽取与链接</p>
          <h3>抽取与链接</h3>
          <p className="section-copy">
            展示文本抽取出的实体和关系，以及哪些链接已确定、哪些仍需复核。
          </p>
        </div>
        <button className="primary-button" type="button" onClick={onNext}>
          进入图谱与证据
        </button>
      </div>

      <div className="card-grid card-grid--metrics">
        <article className="section-card">
          <span className="micro-kicker">事实链未解析</span>
          <strong className="metric-value">{formatNumber(factBearingUnresolvedCount)}</strong>
          <p className="muted">
            原始未解析 {formatNumber(rawUnresolvedCount)}，其中启发式噪声 {formatNumber(heuristicOnlyUnresolvedCount)}。
          </p>
        </article>
        <article className="section-card">
          <span className="micro-kicker">已链接事实</span>
          <strong className="metric-value">{formatNumber(summary.linked_fact_count)}</strong>
          <p className="muted">进入 fusion 前的链接结果总量。</p>
        </article>
        <article className="section-card">
          <span className="micro-kicker">待复核链接</span>
          <strong className="metric-value">{formatNumber(summary.review_link_count)}</strong>
          <p className="muted">需要人工解释的边主要集中在这里。</p>
        </article>
        <article className="section-card">
          <span className="micro-kicker">sameAs / NIL</span>
          <strong className="metric-value">
            {formatNumber(summary.sameas_candidate_count)} / {formatNumber(nilLinkCount)}
          </strong>
          <p className="muted">sameAs 候选数 / NIL 链接数，当前 NIL cluster {formatNumber(summary.nil_cluster_count)} 个。</p>
        </article>
      </div>

      <div className="content-grid content-grid--two">
        <article className="section-card">
          <div className="section-head">
            <div>
              <p className="micro-kicker">链接分布</p>
              <h4>链接状态分布</h4>
            </div>
          </div>
          <div className="status-summary">
            {Object.entries(statusCounts).map(([status, count]) => (
              <div className="status-summary-row" key={status}>
                <div className="status-summary-label">
                  <span className={`status-tag status-tag--${status}`}>{statusLabel(status)}</span>
                  <small>{status}</small>
                </div>
                <strong>{formatNumber(count)}</strong>
                <div className="bar-track">
                  <div
                    className={`bar-fill bar-fill--${status}`}
                    style={{ width: `${Math.max(8, (count / Math.max(summary.linked_fact_count * 2, 1)) * 100)}%` }}
                  />
                </div>
              </div>
            ))}
          </div>
          <div className="mini-panel">
            <h5>当前最需要处理的问题</h5>
            <div className="list-stack compact-list">
              <div className="list-row">
                <span>未解析主桶</span>
                <strong>
                  {topDetectorBucket
                    ? `${topDetectorBucket.detected_by} / ${formatNumber(topDetectorBucket.count)}`
                    : "-"}
                </strong>
              </div>
              <div className="list-row">
                <span>review 主桶</span>
                <strong>
                  {topReviewBucket
                    ? `${topReviewBucket.expected_type} + ${topReviewBucket.relation} / ${formatNumber(topReviewBucket.count)}`
                    : "-"}
                </strong>
              </div>
              <div className="list-row">
                <span>NIL 主桶</span>
                <strong>
                  {topNilBucket
                    ? `${topNilBucket.expected_type} + ${topNilBucket.relation} / ${formatNumber(topNilBucket.count)}`
                    : "-"}
                </strong>
              </div>
            </div>
          </div>
          <div className="mini-table">
            <div className="mini-table-head">
              <span>实体类型</span>
              <span>链接分布</span>
            </div>
            {Object.entries(review.link_status_distribution.by_type).map(([type, distribution]) => (
              <div className="mini-table-row" key={type}>
                <strong>{type}</strong>
                <span>
                  已链接 {formatNumber(distribution.linked || 0)} / 待复核 {formatNumber(distribution.review || 0)} / NIL{" "}
                  {formatNumber(distribution.nil || 0)}
                </span>
              </div>
            ))}
          </div>
        </article>

        <article className="section-card">
          <div className="section-head">
            <div>
              <p className="micro-kicker">sameAs 与 NIL</p>
              <h4>重点候选与异常情况</h4>
            </div>
          </div>
          <div className="stacked-panels">
            <div className="mini-panel">
              <h5>sameAs 候选</h5>
              {review.sameas_candidates.length ? (
                review.sameas_candidates.map((candidate) => (
                  <div className="fact-brief" key={candidate.sameas_id || `${candidate.left_name}-${candidate.right_name}`}>
                    <strong>
                      {candidate.left_name} ≈ {candidate.right_name}
                    </strong>
                    <p>
                      {candidate.type || "实体"} / 分数 {formatConfidence(candidate.score, 3)} / {candidate.status}
                    </p>
                    <small>{formatList(candidate.reasons, 5)}</small>
                  </div>
                ))
              ) : (
                <div className="empty-slot compact">这次输出没有 sameAs 候选。</div>
              )}
            </div>
            <div className="mini-panel">
              <h5>NIL 分组</h5>
              {review.nil_clusters.length ? (
                review.nil_clusters.slice(0, 4).map((cluster) => (
                  <div className="fact-brief" key={cluster.cluster_id}>
                    <strong>{cluster.cluster_id}</strong>
                    <p>
                      {cluster.expected_type || "实体"} / {formatNumber(cluster.mention_count)} 个 mentions /{" "}
                      {formatNumber(cluster.source_doc_count)} 个来源文档
                    </p>
                    <small>
                      {cluster.mentions
                        .map((mention) => `${mention.mention || "未知 mention"} <- ${mention.relation || "related_to"}`)
                        .join(" | ")}
                    </small>
                  </div>
                ))
              ) : (
                <div className="empty-slot compact">这次输出没有 NIL cluster。</div>
              )}
            </div>
          </div>
        </article>
      </div>

      <div className="content-grid content-grid--wide">
        <article className="section-card">
          <div className="section-head">
            <div>
              <p className="micro-kicker">代表性结果</p>
              <h4>代表性已链接事实与 top-k 候选</h4>
            </div>
            <span className="section-note">
              链接 top-k 命中率：{formatPercent(demo.demo_bundle.metrics.entity_linking_topk?.topk_hit_rate, 0)}
            </span>
          </div>
          <div className="review-fact-grid">
            {review.linked_facts.slice(0, 6).map((fact) => (
              <article className="fact-review-card" key={fact.fact_id || `${fact.subject}-${fact.relation}-${fact.object}`}>
                <div className="fact-review-header">
                  <div>
                    <strong>
                      {fact.subject} -[{fact.relation}]-&gt; {fact.object}
                    </strong>
                    <p>
                      {fact.source_doc || "未知文档"} / 置信度 {formatConfidence(fact.confidence, 3)}
                    </p>
                  </div>
                  <div className="status-chip-row">
                    {fact.has_review ? <span className="status-tag status-tag--review">待复核</span> : null}
                    {fact.has_nil ? <span className="status-tag status-tag--nil">含 NIL</span> : null}
                  </div>
                </div>
                {fact.evidence_span ? <p className="evidence-copy">{fact.evidence_span}</p> : null}
                {fact.qualifiers.length ? (
                  <div className="tag-row">
                    {fact.qualifiers.map((qualifier) => (
                      <span className="chip chip--soft" key={`${qualifier.name}-${qualifier.value}`}>
                        {qualifier.name}: {qualifier.value}
                      </span>
                    ))}
                  </div>
                ) : null}
                <div className="review-link-grid">
                  {renderLinkSummary(fact, "subject_linking")}
                  {renderLinkSummary(fact, "object_linking")}
                </div>
              </article>
            ))}
          </div>
        </article>
      </div>

      <div className="content-grid content-grid--two">
        <article className="section-card">
          <div className="section-head">
            <div>
              <p className="micro-kicker">未解析 mention</p>
              <h4>原始未解析样例</h4>
            </div>
          </div>
          <div className="list-stack compact-list">
            {review.unresolved_mentions.slice(0, 8).map((mention) => (
              <div className="list-row" key={mention.mention_id || `${mention.source_doc}-${mention.text}`}>
                <span>
                  {mention.text || "未知 mention"} / {mention.expected_type || "实体"}
                </span>
                <strong>{mention.source_doc || "-"}</strong>
              </div>
            ))}
          </div>
        </article>

        <article className="section-card">
          <div className="section-head">
            <div>
              <p className="micro-kicker">链接结论</p>
              <h4>链接结论</h4>
            </div>
          </div>
          <div className="callout-stack">
            <p>这一段展示文本里识别出的 mentions，以及它们最后是怎样落到实体上的。</p>
            <p>已链接、待复核和 NIL 会分开呈现，方便区分确定结果和仍需解释的问题点。</p>
            <p>top-k 候选会一起保留，能够直接说明当前链接为什么会落到这个实体上。</p>
          </div>
        </article>
      </div>
    </section>
  );
}
