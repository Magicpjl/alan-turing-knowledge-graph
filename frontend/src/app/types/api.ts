export type CounterRow = {
  relation: string;
  count: number;
};

export type TypeCountRow = {
  type: string;
  count: number;
};

export type TaxonomySource = {
  source: string;
  count: number;
  enabled?: boolean;
  refreshed?: boolean;
  error?: string | null;
};

export type CorpusSourceCount = {
  source_type: string;
  count: number;
};

export type CorpusContentKindCount = {
  content_kind: string;
  count: number;
};

export type CorpusProviderCount = {
  provider: string;
  count: number;
};

export type CorpusSummary = {
  profile?: string;
  doc_count: number;
  source_type_counts: CorpusSourceCount[];
  content_kind_counts?: CorpusContentKindCount[];
  provider_counts?: CorpusProviderCount[];
  seed_only?: boolean;
  discovered_page_count?: number;
  skipped_page_count?: number;
  failure_count?: number;
};

export type FactQualifier = {
  name: string;
  value: string;
};

export type FactExample = {
  claim_id?: string;
  subject: string;
  relation: string;
  object: string;
  confidence: number;
  qualifiers: FactQualifier[];
  source_docs: string[];
  support_count: number;
  fact_origin: string;
  derivation_type: string;
};

export type SameAsCandidate = {
  sameas_id?: string;
  left_name: string;
  right_name: string;
  score: number;
  status: string;
  reasons: string[];
  type?: string;
};

export type NilClusterMention = {
  mention?: string;
  source_doc?: string;
  relation?: string;
  neighbor?: string;
};

export type NilCluster = {
  cluster_id: string;
  expected_type?: string;
  mention_count: number;
  source_doc_count: number;
  mentions: NilClusterMention[];
};

export type ReviewMention = {
  mention_id?: string;
  text?: string;
  source_doc?: string;
  expected_type?: string;
  detected_by?: string;
  resolution_status?: string;
  resolved_node_id?: string | null;
};

export type ReviewLinkCandidate = {
  entity_id?: string;
  canonical_name?: string;
  type?: string;
  score: number;
  matched_by: string[];
  candidate_sources: string[];
};

export type ReviewFinalLink = {
  entity_id?: string;
  canonical_name?: string;
  type?: string;
  score: number;
  matched_by: string[];
};

export type ReviewLinkSide = {
  mention?: string;
  expected_type?: string;
  link_status: string;
  confidence: number;
  reason?: string;
  nil_cluster_id?: string | null;
  final_link: ReviewFinalLink;
  top_k_candidates: ReviewLinkCandidate[];
};

export type ReviewLinkedFact = {
  fact_id?: string;
  source_doc?: string;
  relation: string;
  subject: string;
  object: string;
  subject_type?: string;
  object_type?: string;
  confidence: number;
  evidence_span?: string;
  qualifiers: FactQualifier[];
  subject_linking: ReviewLinkSide;
  object_linking: ReviewLinkSide;
  has_review: boolean;
  has_nil: boolean;
};

export type LinkStatusDistribution = {
  status_counts: Record<string, number>;
  by_type: Record<string, Record<string, number>>;
};

export type ReviewDetectorBucket = {
  detected_by: string;
  count: number;
};

export type ReviewTypeRelationBucket = {
  expected_type: string;
  relation: string;
  count: number;
};

export type GraphSnapshotNode = {
  id: string;
  name: string;
  type: string;
  node_kind?: "entity" | "source_doc";
  title?: string;
  mention_count: number;
  entity_origin: string;
  resolution_status: string;
  aliases: string[];
  source_ids: Record<string, string>;
  source_type?: string;
  provider?: string;
  content_kind?: string;
  url?: string;
  corpus_profile?: string;
};

export type GraphSnapshotEdge = {
  id: string;
  source: string;
  target: string;
  relation: string;
  edge_kind?: "fact" | "evidence";
  confidence: number;
  support_count: number;
  source_docs: string[];
  qualifiers: FactQualifier[];
  derived: boolean;
  derivation_type: string;
  fact_origin: string;
  provenance_count: number;
  evidence_preview: string;
};

export type GraphSnapshot = {
  generated_at: string;
  summary: {
    node_count: number;
    edge_count: number;
    entity_node_count: number;
    source_doc_node_count: number;
    fact_edge_count: number;
    evidence_edge_count: number;
    explicit_edge_count: number;
    derived_edge_count: number;
  };
  focus: {
    default_center_id: string;
    default_center_name: string;
    default_mode: string;
  };
  nodes: GraphSnapshotNode[];
  edges: GraphSnapshotEdge[];
  relation_counts: CounterRow[];
  type_counts: TypeCountRow[];
};

export type CoverageImprovement = {
  id: string;
  coverage_ratio_before_derivation: number;
  coverage_ratio_after_derivation: number;
  covered_after_derivation: string[];
  missing_before_derivation: string[];
};

export type RelationCoverageDetail = {
  id: string;
  coverage_ratio_before_derivation?: number;
  coverage_ratio_after_derivation?: number;
  covered_before_derivation?: string[];
  covered_after_derivation?: string[];
  missing_before_derivation?: string[];
  missing_after_derivation?: string[];
  fully_covered_before_derivation?: boolean;
  fully_covered_after_derivation?: boolean;
};

export type RelationCoverageMetrics = {
  question_count?: number;
  fully_covered_before_derivation?: number;
  fully_covered_after_derivation?: number;
  answerable_before_derivation?: number;
  answerable_after_derivation?: number;
  explicit_relations?: string[];
  derived_relations?: string[];
  inferred_relations?: string[];
  details?: RelationCoverageDetail[];
};

export type DemoBundle = {
  title: string;
  output_dir_label: string;
  generated_at: string;
  pipeline_summary: {
    taxonomy_nodes: number;
    taxonomy_aliases: number;
    raw_extracted_facts: number;
    candidate_facts: number;
    mentions: number;
    unresolved_mentions: number;
    linked_entities: number;
    derived_entities: number;
    fused_facts: number;
    derived_facts: number;
    sameas_candidates: number;
    sameas_auto_accept: number;
    conflict_groups: number;
    taxonomy_proposals: number;
  };
  taxonomy_sources: TaxonomySource[];
  corpus_summary: CorpusSummary;
  metrics: {
    triple_precision?: {
      status?: string;
      precision?: number;
      labeled_count?: number;
    };
    mention_detection?: {
      status?: string;
      precision?: number;
      recall?: number;
      f1?: number;
      gold_count?: number;
      predicted_count?: number;
      evaluated_docs?: string[];
    };
    entity_linking_topk?: {
      status?: string;
      topk_hit_rate?: number;
      labeled_mentions?: number;
    };
    sameas_quality?: {
      status?: string;
      precision?: number;
      recall?: number;
      f1?: number;
      predicted_auto_accept?: number;
      gold_positive?: number;
    };
    nil_linking_quality?: {
      status?: string;
      nil_precision?: number;
      nil_recall?: number;
      nil_f1?: number;
      nil_cluster_match_rate?: number;
    };
    graph_compactness?: {
      candidate_facts?: number;
      fused_facts?: number;
      dedup_ratio?: number;
    };
    information_retention?: {
      candidate_fact_count?: number;
      retained_candidate_fact_count?: number;
      retention_rate?: number;
    };
    unresolved_mentions_by_type?: {
      unresolved_mention_count?: number;
      by_type?: Record<string, number>;
    };
    link_status_distribution?: LinkStatusDistribution;
    relation_coverage?: RelationCoverageMetrics;
    kg_only_question_answering?: {
      question_count?: number;
      answerable_proxy_count?: number;
      answerable_proxy_rate?: number;
    };
  };
  relation_coverage: RelationCoverageMetrics;
  artifacts: {
    key_files: string[];
    available_files: string[];
  };
  examples: {
    facts: FactExample[];
    derived_facts: FactExample[];
    sameas_candidates: SameAsCandidate[];
    nil_clusters: NilCluster[];
    coverage_improvements: CoverageImprovement[];
    unresolved_examples: ReviewMention[];
    relation_counts: {
      explicit: CounterRow[];
      derived: CounterRow[];
    };
  };
  report_excerpt: string;
};

export type DemoPayload = {
  title: string;
  output_dir_label: string;
  demo_bundle: DemoBundle;
  corpus_summary: CorpusSummary;
  frontend_config: {
    output_dir_label: string;
    generated_at?: string;
    generated_by?: string;
    neo4j: {
      browser_url: string;
      bolt_url: string;
      user: string;
      password: string;
    };
  };
  urls: {
    neo4j_browser: string;
    neo4j_bolt: string;
  };
};

export type ReviewSnapshot = {
  generated_at: string;
  summary: {
    mention_count: number;
    unresolved_mention_count: number;
    raw_unresolved_mention_count: number;
    fact_bearing_unresolved_mention_count: number;
    heuristic_only_unresolved_mention_count: number;
    linked_fact_count: number;
    sameas_candidate_count: number;
    nil_cluster_count: number;
    nil_link_count: number;
    review_link_count: number;
  };
  problem_buckets: {
    unresolved_by_detector: ReviewDetectorBucket[];
    review_by_type_relation: ReviewTypeRelationBucket[];
    nil_by_type_relation: ReviewTypeRelationBucket[];
  };
  link_status_distribution: LinkStatusDistribution;
  sameas_candidates: SameAsCandidate[];
  nil_clusters: NilCluster[];
  unresolved_mentions: ReviewMention[];
  mentions: ReviewMention[];
  linked_facts: ReviewLinkedFact[];
};

export type PresetQuery = {
  id: string;
  label: string;
  description: string;
  query: string;
};

export type ReportPayload = {
  output_dir_label: string;
  report_excerpt: string;
  artifacts: {
    key_files: string[];
    available_files: string[];
  };
  metrics: {
    triple_precision?: DemoBundle["metrics"]["triple_precision"];
    mention_detection?: DemoBundle["metrics"]["mention_detection"];
    entity_linking_topk?: DemoBundle["metrics"]["entity_linking_topk"];
    sameas_quality?: DemoBundle["metrics"]["sameas_quality"];
    nil_linking_quality?: DemoBundle["metrics"]["nil_linking_quality"];
  };
  coverage: {
    question_count: number;
    fully_covered_before_derivation: number;
    fully_covered_after_derivation: number;
  };
  preset_queries: PresetQuery[];
  key_takeaways: string[];
};

export type WorkbenchData = {
  demo: DemoPayload;
  review: ReviewSnapshot;
  graph: GraphSnapshot;
  report: ReportPayload;
};
