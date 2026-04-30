import { formatDateTime, formatNumber, formatPercent } from "../lib/format";
import type { DemoPayload, GraphSnapshot, ReportPayload } from "../types/api";

const CORPUS_SOURCE_LABELS: Record<string, string> = {
  local_seed: "本地 seed",
  wikipedia: "Wikipedia",
  official_page: "官方机构页",
  archive_page: "档案页",
  reference_page: "参考页",
  turing_digital_archive: "图灵数字档案",
  dbpedia: "DBpedia",
  wikidata: "Wikidata",
  unknown: "未标注来源",
};

const CORPUS_CONTENT_KIND_LABELS: Record<string, string> = {
  seed: "本地 seed 文本",
  wikipedia: "Wikipedia 摘要",
  html: "网页正文片段",
  pdf: "PDF 正文片段",
  unknown: "未标注格式",
};

const CORPUS_PROVIDER_LABELS: Record<string, string> = {
  local_seed: "本地 seed",
  wikipedia: "Wikipedia",
  official_page: "官方网页",
  archive_page: "档案网页",
  reference_page: "参考网页",
  official_pdf: "官方 PDF",
  archive_pdf: "档案 PDF",
  reference_pdf: "参考 PDF",
  unknown: "未标注 provider",
};

const CORPUS_PROFILE_LABELS: Record<string, string> = {
  standard: "标准档",
  large: "大语料档",
  seed_only: "本地 seed-only",
  unknown: "未标注",
};

const TAXONOMY_SOURCE_LABELS: Record<string, string> = {
  local_seed: "本地 seed",
  runtime_discovered: "运行时发现实体",
  wikidata: "Wikidata",
  wikipedia: "Wikipedia",
  dbpedia: "DBpedia",
  turing_digital_archive: "图灵数字档案",
};

const PIPELINE_STEPS = [
  {
    index: "01",
    title: "资料整理",
    description: "先汇总本地 seed 与远程补充资料，明确这次图谱覆盖的人物、机构、地点、文献和机器系统。",
  },
  {
    index: "02",
    title: "文本抽取",
    description: "从原始文本中识别 mentions，抽取候选实体、候选关系和对应证据片段。",
  },
  {
    index: "03",
    title: "实体链接",
    description: "把文本中的 mention 对齐到实体库，区分已确定、待复核和 NIL 的情况。",
  },
  {
    index: "04",
    title: "事实融合",
    description: "把重复或相近的事实合并，同时保留来源证据、支持次数和冲突信息。",
  },
  {
    index: "05",
    title: "派生与评估",
    description: "补全派生关系并统计覆盖率与质量指标，形成最终展示结果。",
  },
];

export function ScopePane({
  demo,
  graph,
  report,
  onNext,
}: {
  demo: DemoPayload;
  graph: GraphSnapshot;
  report: ReportPayload;
  onNext: () => void;
}) {
  const corpus = demo.corpus_summary || demo.demo_bundle.corpus_summary;
  const summary = demo.demo_bundle.pipeline_summary;
  const metrics = demo.demo_bundle.metrics;
  const keyFiles = demo.demo_bundle.artifacts.key_files;
  const availableFiles = demo.demo_bundle.artifacts.available_files;
  const missingFiles = keyFiles.filter((file) => !availableFiles.includes(file));
  const contentKinds = corpus.content_kind_counts || [];
  const providers = corpus.provider_counts || [];
  const profileLabel = CORPUS_PROFILE_LABELS[corpus.profile || "unknown"] || corpus.profile || "未标注";

  return (
    <section className="pane-shell">
      <div className="pane-header">
        <div>
          <p className="eyebrow">语料与范围</p>
          <h3>语料与范围</h3>
          <p className="section-copy">
            说明这次用了哪些资料，图谱覆盖到哪些对象，当前输出是否完整。
          </p>
        </div>
        <button className="primary-button" type="button" onClick={onNext}>
          进入抽取与链接
        </button>
      </div>

      <div className="card-grid card-grid--metrics">
        <article className="section-card">
          <span className="micro-kicker">输出目录</span>
          <code className="output-dir-chip">{demo.output_dir_label}</code>
          <p className="muted">
            生成时间：{formatDateTime(demo.demo_bundle.generated_at)}
          </p>
        </article>
        <article className="section-card">
          <span className="micro-kicker">语料档位</span>
          <strong className="metric-value">{profileLabel}</strong>
          <p className="muted">
            {corpus.seed_only ? "当前处于简化模式，只展示本地 seed 语料。" : "当前输出会按档位合并本地 seed 与远程白名单语料。"}
          </p>
        </article>
        <article className="section-card">
          <span className="micro-kicker">语料文档</span>
          <strong className="metric-value">{formatNumber(corpus.doc_count)}</strong>
          <p className="muted">
            {corpus.failure_count
              ? `当前成功落地 ${formatNumber(corpus.doc_count)} 条语料，另有 ${formatNumber(corpus.failure_count)} 个远程条目未落地。`
              : corpus.seed_only
                ? "当前只用了本地 seed 文本。"
                : "当前同时包含本地 seed 与远程补充文本。"}
          </p>
        </article>
        <article className="section-card">
          <span className="micro-kicker">内容格式</span>
          <strong className="metric-value">{formatNumber(contentKinds.length)}</strong>
          <p className="muted">按 seed / Wikipedia / 网页 / PDF 统计当前正文片段来源。</p>
        </article>
        <article className="section-card">
          <span className="micro-kicker">分类体系</span>
          <strong className="metric-value">{formatNumber(summary.taxonomy_nodes)}</strong>
          <p className="muted">
            taxonomy 节点 {formatNumber(summary.taxonomy_nodes)} 个，别名 {formatNumber(summary.taxonomy_aliases)} 个。
          </p>
        </article>
        <article className="section-card">
          <span className="micro-kicker">问题覆盖</span>
          <strong className="metric-value">
            {report.coverage.fully_covered_after_derivation}/{report.coverage.question_count}
          </strong>
          <p className="muted">派生后 CQ 完整覆盖数。</p>
        </article>
        <article className="section-card">
          <span className="micro-kicker">终图节点</span>
          <strong className="metric-value">{formatNumber(graph.summary.node_count)}</strong>
          <p className="muted">
            实体 {formatNumber(graph.summary.entity_node_count)} 个，文档 {formatNumber(graph.summary.source_doc_node_count)} 个。
          </p>
        </article>
        <article className="section-card">
          <span className="micro-kicker">终图关系</span>
          <strong className="metric-value">{formatNumber(graph.summary.edge_count)}</strong>
          <p className="muted">
            事实边 {formatNumber(graph.summary.fact_edge_count)} 条，证据边 {formatNumber(graph.summary.evidence_edge_count)} 条。
          </p>
        </article>
      </div>

      <div className="content-grid content-grid--two">
        <article className="section-card">
          <div className="section-head">
            <div>
              <p className="micro-kicker">语料来源</p>
              <h4>真正参与抽取的文本</h4>
            </div>
          </div>
          <div className="artifact-meter">
            <strong>{formatNumber(corpus.doc_count)}</strong>
            <span>当前总文档数</span>
          </div>
          <div className="list-stack">
            <div className="list-row">
              <span>当前档位</span>
              <strong>{profileLabel}</strong>
            </div>
            <div className="list-row">
              <span>内容格式数</span>
              <strong>{formatNumber(contentKinds.length)}</strong>
            </div>
            <div className="list-row">
              <span>provider 数</span>
              <strong>{formatNumber(providers.length)}</strong>
            </div>
            <div className="list-row">
              <span>发现扩页数</span>
              <strong>{formatNumber(corpus.discovered_page_count)}</strong>
            </div>
            <div className="list-row">
              <span>跳过 / 失败</span>
              <strong>
                {formatNumber(corpus.skipped_page_count)} / {formatNumber(corpus.failure_count)}
              </strong>
            </div>
          </div>
          {corpus.source_type_counts.length ? (
            <div className="source-grid">
              {corpus.source_type_counts.map((source) => (
                <div className="source-card" key={source.source_type}>
                  <div className="source-card-topline">
                    <strong>{CORPUS_SOURCE_LABELS[source.source_type] || source.source_type}</strong>
                    <span className="status-dot status-dot--ok">参与抽取</span>
                  </div>
                  <p>{formatNumber(source.count)} 篇文档</p>
                  <small>来源类型：{source.source_type}</small>
                </div>
              ))}
            </div>
          ) : (
            <div className="empty-slot compact">当前输出里还没有记录到语料来源统计。</div>
          )}
          {contentKinds.length ? (
            <>
              <div className="section-head">
                <div>
                  <p className="micro-kicker">内容格式</p>
                  <h4>正文片段来自哪里</h4>
                </div>
              </div>
              <div className="source-grid">
                {contentKinds.map((row) => (
                  <div className="source-card" key={row.content_kind}>
                    <div className="source-card-topline">
                      <strong>{CORPUS_CONTENT_KIND_LABELS[row.content_kind] || row.content_kind}</strong>
                      <span className="status-dot status-dot--ok">已纳入</span>
                    </div>
                    <p>{formatNumber(row.count)} 条片段</p>
                    <small>内容格式：{row.content_kind}</small>
                  </div>
                ))}
              </div>
            </>
          ) : null}
          {providers.length ? (
            <>
              <div className="section-head">
                <div>
                  <p className="micro-kicker">Provider 分布</p>
                  <h4>各提供者贡献了多少片段</h4>
                </div>
              </div>
              <div className="source-grid">
                {providers.map((row) => (
                  <div className="source-card" key={row.provider}>
                    <div className="source-card-topline">
                      <strong>{CORPUS_PROVIDER_LABELS[row.provider] || row.provider}</strong>
                      <span className="status-dot status-dot--ok">已纳入</span>
                    </div>
                    <p>{formatNumber(row.count)} 条片段</p>
                    <small>provider：{row.provider}</small>
                  </div>
                ))}
              </div>
            </>
          ) : null}
          <p className="note-copy">
            {corpus.seed_only
              ? "当前是本地 seed-only 模式，所以语料规模会偏小，页面上的覆盖范围也会更保守。"
              : corpus.failure_count
                ? "当前页面展示的是已经成功抓取或命中缓存的结果；如果有远程条目失败，数字会低于目标档位。"
                : "当前已经合并远程补充语料，页面上能直接看到不同来源类型、内容格式和 provider 的贡献。"}
          </p>
        </article>

        <article className="section-card">
          <div className="section-head">
            <div>
              <p className="micro-kicker">实体来源</p>
              <h4>实体候选与别名来源</h4>
            </div>
          </div>
          <div className="source-grid">
            {demo.demo_bundle.taxonomy_sources.map((source) => (
              <div className="source-card" key={source.source}>
                <div className="source-card-topline">
                  <strong>{TAXONOMY_SOURCE_LABELS[source.source] || source.source}</strong>
                  <span className={source.enabled ? "status-dot status-dot--ok" : "status-dot"}>
                    {source.enabled ? "启用" : "关闭"}
                  </span>
                </div>
                <p>{formatNumber(source.count)} 个节点</p>
                <small>
                  最近刷新：{source.refreshed ? "是" : "否"} / 状态：{source.error ?? "正常"}
                </small>
              </div>
            ))}
          </div>
          <p className="note-copy">这一层负责给实体链接提供候选名称、别名和权威标识，不等于真正参与抽取的正文语料。</p>
        </article>
      </div>

      <div className="content-grid content-grid--two">
        <article className="section-card">
          <div className="section-head">
            <div>
              <p className="micro-kicker">产物状态</p>
              <h4>关键产物状态</h4>
            </div>
          </div>
          <div className="artifact-health">
            <div className="artifact-meter">
              <strong>
                {keyFiles.length - missingFiles.length}/{keyFiles.length}
              </strong>
              <span>核心文件已就绪</span>
            </div>
            <div className="artifact-list">
              {keyFiles.map((file) => (
                <div className="artifact-row" key={file}>
                  <span>{file}</span>
                  <strong className={availableFiles.includes(file) ? "artifact-ok" : "artifact-missing"}>
                    {availableFiles.includes(file) ? "已就绪" : "缺失"}
                  </strong>
                </div>
              ))}
            </div>
            {missingFiles.length ? (
              <p className="note-copy">缺失文件：{missingFiles.join("、")}</p>
            ) : (
              <p className="note-copy">关键展示文件完整，可以直接进入后续展示页面。</p>
            )}
          </div>
        </article>

        <article className="section-card">
          <div className="section-head">
            <div>
              <p className="micro-kicker">处理流程</p>
              <h4>数据进入系统后发生了什么</h4>
            </div>
          </div>
          <div className="timeline-grid">
            {PIPELINE_STEPS.map((step) => (
              <div className="timeline-card" key={step.index}>
                <span>{step.index}</span>
                <strong>{step.title}</strong>
                <p>{step.description}</p>
              </div>
            ))}
          </div>
        </article>
      </div>

      <div className="content-grid content-grid--two">
        <article className="section-card">
          <div className="section-head">
            <div>
              <p className="micro-kicker">关键数字</p>
              <h4>开场可直接说的数字摘要</h4>
            </div>
          </div>
          <div className="list-stack">
            <div className="list-row">
              <span>语料文档 / 来源类型</span>
              <strong>
                {formatNumber(corpus.doc_count)} / {formatNumber(corpus.source_type_counts.length)}
              </strong>
            </div>
            <div className="list-row">
              <span>档位 / 内容格式</span>
              <strong>
                {profileLabel} / {formatNumber(contentKinds.length)}
              </strong>
            </div>
            <div className="list-row">
              <span>分类节点 / 别名</span>
              <strong>
                {formatNumber(summary.taxonomy_nodes)} / {formatNumber(summary.taxonomy_aliases)}
              </strong>
            </div>
            <div className="list-row">
              <span>终图节点 / 关系</span>
              <strong>
                {formatNumber(graph.summary.node_count)} / {formatNumber(graph.summary.edge_count)}
              </strong>
            </div>
            <div className="list-row">
              <span>实体节点 / 文档节点</span>
              <strong>
                {formatNumber(graph.summary.entity_node_count)} / {formatNumber(graph.summary.source_doc_node_count)}
              </strong>
            </div>
            <div className="list-row">
              <span>原始抽取 -&gt; 候选事实</span>
              <strong>
                {formatNumber(summary.raw_extracted_facts)} -&gt; {formatNumber(summary.candidate_facts)}
              </strong>
            </div>
            <div className="list-row">
              <span>事实边 + 证据边</span>
              <strong>
                {formatNumber(graph.summary.fact_edge_count)} + {formatNumber(graph.summary.evidence_edge_count)}
              </strong>
            </div>
            <div className="list-row">
              <span>sameAs 自动接受</span>
              <strong>{formatNumber(summary.sameas_auto_accept)}</strong>
            </div>
            <div className="list-row">
              <span>mention 识别 F1</span>
              <strong>{formatPercent(metrics.mention_detection?.f1, 0)}</strong>
            </div>
            <div className="list-row">
              <span>仅靠图谱可回答比例</span>
              <strong>{formatPercent(metrics.kg_only_question_answering?.answerable_proxy_rate, 0)}</strong>
            </div>
          </div>
        </article>

        <article className="section-card">
          <div className="section-head">
            <div>
              <p className="micro-kicker">本阶段结论</p>
              <h4>本阶段结论</h4>
            </div>
          </div>
          <div className="callout-stack">
            <p>这一步先交代输入资料、覆盖对象和当前输出目录，明确这次图谱的边界。</p>
            <p>同时检查关键产物是否齐全，确认后面的抽取、成图和评估页面都能正常展示。</p>
            <p>最后用一条清晰的流程线说明数据进入系统后发生了什么，再进入后续结果。</p>
          </div>
        </article>
      </div>
    </section>
  );
}
