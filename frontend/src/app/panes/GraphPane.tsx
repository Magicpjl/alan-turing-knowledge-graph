import { Graph } from "@antv/g6";
import type { EdgeData, GraphData, NodeData } from "@antv/g6";
import {
  startTransition,
  useDeferredValue,
  useEffect,
  useRef,
  useState,
} from "react";

import { cn, formatConfidence, formatNumber } from "../lib/format";
import type {
  DemoPayload,
  GraphSnapshot,
  GraphSnapshotEdge,
  GraphSnapshotNode,
  ReportPayload,
} from "../types/api";

type GraphMode = "turing_focus" | "two_hop" | "overview";
type GraphLayer = "entity" | "evidence";

type SectorMarker = {
  type: string;
  title: string;
  x: number;
  y: number;
};

type AnchorDefinition = {
  x: number;
  y: number;
  labelX?: number;
  labelY?: number;
};

type DrawBox = {
  left: number;
  top: number;
  size: number;
  centerX: number;
  centerY: number;
};

type LayoutPlan = {
  positions: Map<string, { x: number; y: number }>;
  sectorMarkers: SectorMarker[];
  representativeNodeIds: Set<string>;
  primaryNodeIds: Set<string>;
  secondaryNodeIds: Set<string>;
  drawBox: DrawBox;
};

type ProviderBand = {
  provider: string;
  title: string;
  side: "top" | "right" | "bottom" | "left";
};

const TYPE_ORDER = [
  "Person",
  "Organization",
  "Place",
  "Event",
  "Publication",
  "Concept",
  "MachineOrSystem",
  "ArchiveItem",
  "HonorOrLegacy",
];

const TYPE_LABELS: Record<string, string> = {
  Person: "人物",
  Organization: "机构",
  Place: "地点",
  Event: "事件",
  Publication: "文献",
  Concept: "概念",
  MachineOrSystem: "机器与系统",
  ArchiveItem: "档案条目",
  HonorOrLegacy: "荣誉与纪念",
};

const TYPE_ANCHORS: Record<string, AnchorDefinition> = {
  HonorOrLegacy: { x: 0.2, y: 0.14, labelX: 0.18, labelY: 0.04 },
  Person: { x: 0.5, y: 0.14, labelX: 0.5, labelY: 0.04 },
  ArchiveItem: { x: 0.17, y: 0.31, labelX: 0.11, labelY: 0.22 },
  Organization: { x: 0.81, y: 0.29, labelX: 0.89, labelY: 0.18 },
  Place: { x: 0.84, y: 0.51, labelX: 0.9, labelY: 0.41 },
  Event: { x: 0.77, y: 0.76, labelX: 0.84, labelY: 0.87 },
  Publication: { x: 0.5, y: 0.85, labelX: 0.5, labelY: 0.94 },
  Concept: { x: 0.27, y: 0.79, labelX: 0.19, labelY: 0.9 },
  MachineOrSystem: { x: 0.18, y: 0.56, labelX: 0.1, labelY: 0.46 },
};

const FALLBACK_ANCHORS: AnchorDefinition[] = [
  { x: 0.22, y: 0.18, labelX: 0.14, labelY: 0.08 },
  { x: 0.78, y: 0.2, labelX: 0.86, labelY: 0.1 },
  { x: 0.82, y: 0.8, labelX: 0.9, labelY: 0.9 },
  { x: 0.2, y: 0.82, labelX: 0.12, labelY: 0.92 },
  { x: 0.5, y: 0.1, labelX: 0.5, labelY: 0.02 },
  { x: 0.9, y: 0.5, labelX: 0.95, labelY: 0.44 },
  { x: 0.5, y: 0.9, labelX: 0.5, labelY: 0.97 },
  { x: 0.1, y: 0.5, labelX: 0.05, labelY: 0.42 },
];

const RELATION_PRIORITY: Record<string, number> = {
  worked_at: 0,
  worked_on: 1,
  developed: 2,
  educated_at: 3,
  collaborated_with: 4,
  participated_in: 5,
  authored: 6,
  influenced_by: 7,
  proposed: 8,
  influenced: 9,
  born_in: 10,
  died_in: 11,
  has_role: 12,
  has_time: 13,
  located_in: 14,
  part_of: 15,
  related_to: 16,
  same_as: 17,
  mentions: 98,
  source_of: 99,
};

const PRIMARY_RELATIONS = new Set([
  "worked_at",
  "worked_on",
  "developed",
  "educated_at",
  "collaborated_with",
  "participated_in",
  "authored",
  "influenced",
  "influenced_by",
  "proposed",
  "born_in",
  "died_in",
  "related_to",
]);

const SECONDARY_RELATIONS = new Set(["has_time", "has_role", "mentions", "source_of", "same_as"]);

const TYPE_COLOR_PALETTE = [
  { fill: "#d7e6fb", stroke: "#315f99" },
  { fill: "#dcefdc", stroke: "#3a6f4d" },
  { fill: "#f9e6cd", stroke: "#976126" },
  { fill: "#edd7d0", stroke: "#974933" },
  { fill: "#e1d9ef", stroke: "#5e4c7b" },
  { fill: "#d9ebec", stroke: "#2f6b70" },
];

const TYPE_COLORS: Record<string, { fill: string; stroke: string }> = {
  Person: { fill: "#d8e6fd", stroke: "#285b9e" },
  Organization: { fill: "#d9efdd", stroke: "#2f7649" },
  Place: { fill: "#f7ead4", stroke: "#9a6b32" },
  Event: { fill: "#f5ddd5", stroke: "#9b4f38" },
  Publication: { fill: "#e7ddf1", stroke: "#695185" },
  Concept: { fill: "#d7ecec", stroke: "#2b6f76" },
  MachineOrSystem: { fill: "#efe2c9", stroke: "#7e6130" },
  ArchiveItem: { fill: "#e0e0f5", stroke: "#555ea6" },
  HonorOrLegacy: { fill: "#f1d8df", stroke: "#9a4860" },
};

const MODE_OPTIONS: Array<{ id: GraphMode; label: string }> = [
  { id: "turing_focus", label: "图灵主线" },
  { id: "two_hop", label: "2-hop 扩展" },
  { id: "overview", label: "全图总览" },
];

const GRAPH_LAYER_OPTIONS: Array<{ id: GraphLayer; label: string }> = [
  { id: "entity", label: "实体主图" },
  { id: "evidence", label: "全量证据图" },
];

const PROVIDER_BANDS: ProviderBand[] = [
  { provider: "local_seed", title: "本地 seed", side: "top" },
  { provider: "wikipedia", title: "Wikipedia", side: "top" },
  { provider: "official_page", title: "官方网页", side: "right" },
  { provider: "official_pdf", title: "官方 PDF", side: "right" },
  { provider: "archive_page", title: "档案网页", side: "bottom" },
  { provider: "archive_pdf", title: "档案 PDF", side: "bottom" },
  { provider: "reference_page", title: "参考网页", side: "left" },
  { provider: "reference_pdf", title: "参考 PDF", side: "left" },
];

function fallbackTypeColor(type: string): { fill: string; stroke: string } {
  const hash = Array.from(type).reduce((acc, character) => acc + character.charCodeAt(0), 0);
  return TYPE_COLOR_PALETTE[hash % TYPE_COLOR_PALETTE.length];
}

function typeLabel(type: string): string {
  return TYPE_LABELS[type] || type;
}

function orderedTypeList(types: string[]): string[] {
  const unique = Array.from(new Set(types));
  const extras = unique
    .filter((type) => !TYPE_ORDER.includes(type))
    .sort((left, right) => left.localeCompare(right, "zh-Hans-CN"));
  return [...TYPE_ORDER.filter((type) => unique.includes(type)), ...extras];
}

function stableNodeSort(left: GraphSnapshotNode, right: GraphSnapshotNode): number {
  const mentionDelta = right.mention_count - left.mention_count;
  if (mentionDelta !== 0) {
    return mentionDelta;
  }
  return left.name.localeCompare(right.name, "zh-Hans-CN");
}

function nodeNameKey(value: string): string {
  return value.trim().toLowerCase();
}

function duplicateNameKeys(nodes: GraphSnapshotNode[]): Set<string> {
  const counts = new Map<string, number>();
  nodes.forEach((node) => {
    const key = nodeNameKey(node.name);
    counts.set(key, (counts.get(key) || 0) + 1);
  });
  return new Set(Array.from(counts.entries()).filter(([, count]) => count > 1).map(([key]) => key));
}

function nodeLabelText(node: GraphSnapshotNode, duplicateKeys: Set<string>): string {
  if (duplicateKeys.has(nodeNameKey(node.name))) {
    return `${node.name} · ${typeLabel(node.type)}`;
  }
  return node.name;
}

function edgeColorForRelation(relation: string, derived: boolean): string {
  if (derived) {
    return "#a24f33";
  }
  if (["born_in", "died_in", "located_in"].includes(relation)) {
    return "#32649f";
  }
  if (["worked_at", "educated_at", "part_of"].includes(relation)) {
    return "#356f49";
  }
  if (["developed", "worked_on", "authored", "proposed"].includes(relation)) {
    return "#9a6b2d";
  }
  if (["mentions", "source_of"].includes(relation)) {
    return "#2f6f76";
  }
  return "#854c5c";
}

function escapeCypherString(value: string): string {
  return value.replace(/\\/g, "\\\\").replace(/'/g, "\\'");
}

function buildNodeQuery(node: GraphSnapshotNode): string {
  if (node.node_kind === "source_doc") {
    return `MATCH (d:SourceDoc {id: '${escapeCypherString(node.id)}'})-[r]-(n) RETURN d, r, n LIMIT 40`;
  }
  return `MATCH (n:Entity {id: '${escapeCypherString(node.id)}'})-[r]-(m) RETURN n, r, m LIMIT 40`;
}

function buildEdgeQuery(edge: GraphSnapshotEdge): string {
  if (edge.edge_kind === "evidence") {
    return `MATCH (d:SourceDoc {id: '${escapeCypherString(edge.source)}'})-[r:MENTIONS]->(e:Entity {id: '${escapeCypherString(edge.target)}'}) RETURN d, r, e LIMIT 20`;
  }
  return `MATCH (s:Entity {id: '${escapeCypherString(edge.source)}'})-[r {claim_id: '${escapeCypherString(edge.id)}'}]->(o:Entity {id: '${escapeCypherString(edge.target)}'}) RETURN s, r, o LIMIT 20`;
}

function nodeMatchesQuery(node: GraphSnapshotNode, query: string): boolean {
  if (!query) {
    return true;
  }
  const haystacks = [
    node.name,
    node.title || "",
    node.type,
    node.source_type || "",
    node.provider || "",
    node.content_kind || "",
    ...node.aliases,
  ]
    .join(" ")
    .toLowerCase();
  return haystacks.includes(query);
}

function relationCountMap(graph: GraphSnapshot): Record<string, number> {
  const counts: Record<string, number> = {};
  for (const row of graph.relation_counts) {
    counts[row.relation] = row.count;
  }
  return counts;
}

function typeCountMap(graph: GraphSnapshot): Record<string, number> {
  const counts: Record<string, number> = {};
  for (const row of graph.type_counts) {
    counts[row.type] = row.count;
  }
  return counts;
}

function defaultModeFromGraph(graph: GraphSnapshot): GraphMode {
  if (graph.focus.default_mode === "turing_focus") {
    return "turing_focus";
  }
  if (graph.focus.default_mode === "two_hop") {
    return "two_hop";
  }
  return "overview";
}

function graphModeLabel(mode: GraphMode): string {
  return MODE_OPTIONS.find((option) => option.id === mode)?.label || "图谱";
}

function defaultBrowserHint(centerName: string, mode: GraphMode): string {
  if (mode === "turing_focus") {
    return `默认以 ${centerName} 为中心，只展示 1-hop 主线；点击节点或关系后，可以继续打开 Neo4j Browser 深入查看。`;
  }
  if (mode === "two_hop") {
    return `当前展示 ${centerName} 的 2-hop 扩展结构；点击节点或关系后，可以继续打开 Neo4j Browser 深入查看。`;
  }
  return "当前展示全图总览；点击节点或关系后，也可以继续打开 Neo4j Browser 深入查看。";
}

function buildAdjacency(edges: GraphSnapshotEdge[]): Map<string, Set<string>> {
  const adjacency = new Map<string, Set<string>>();
  for (const edge of edges) {
    adjacency.set(edge.source, adjacency.get(edge.source) || new Set<string>());
    adjacency.set(edge.target, adjacency.get(edge.target) || new Set<string>());
    adjacency.get(edge.source)?.add(edge.target);
    adjacency.get(edge.target)?.add(edge.source);
  }
  return adjacency;
}

function computeHopDistances(centerId: string | null, adjacency: Map<string, Set<string>>): Map<string, number> {
  const distances = new Map<string, number>();
  if (!centerId) {
    return distances;
  }
  const queue: string[] = [centerId];
  distances.set(centerId, 0);
  while (queue.length) {
    const current = queue.shift();
    if (!current) {
      continue;
    }
    const currentDistance = distances.get(current) || 0;
    const neighbors = adjacency.get(current) || new Set<string>();
    for (const neighbor of neighbors) {
      if (distances.has(neighbor)) {
        continue;
      }
      distances.set(neighbor, currentDistance + 1);
      queue.push(neighbor);
    }
  }
  return distances;
}

function buildCenterNeighborRank(
  edges: GraphSnapshotEdge[],
  centerId: string | null,
): Map<string, { priority: number; supportCount: number; relation: string }> {
  const rank = new Map<string, { priority: number; supportCount: number; relation: string }>();
  if (!centerId) {
    return rank;
  }
  for (const edge of edges) {
    if (edge.source !== centerId && edge.target !== centerId) {
      continue;
    }
    const otherId = edge.source === centerId ? edge.target : edge.source;
    const candidate = {
      priority: RELATION_PRIORITY[edge.relation] ?? 50,
      supportCount: edge.support_count,
      relation: edge.relation,
    };
    const current = rank.get(otherId);
    if (
      !current ||
      candidate.priority < current.priority ||
      (candidate.priority === current.priority && candidate.supportCount > current.supportCount)
    ) {
      rank.set(otherId, candidate);
    }
  }
  return rank;
}

function clamp(value: number, min: number, max: number): number {
  return Math.min(Math.max(value, min), max);
}

function buildDrawBox(width: number, height: number): DrawBox {
  const minDimension = Math.max(360, Math.min(width, height));
  const padding = Math.max(28, Math.min(52, minDimension * 0.07));
  const size = Math.max(320, minDimension - padding * 2);
  const left = (width - size) / 2;
  const top = (height - size) / 2;
  return {
    left,
    top,
    size,
    centerX: left + size / 2,
    centerY: top + size / 2,
  };
}

function normalizeVector(dx: number, dy: number): { x: number; y: number } {
  const magnitude = Math.hypot(dx, dy) || 1;
  return {
    x: dx / magnitude,
    y: dy / magnitude,
  };
}

function resolveTypeAnchor(type: string, typeIndex: number): AnchorDefinition {
  if (TYPE_ANCHORS[type]) {
    return TYPE_ANCHORS[type];
  }
  return FALLBACK_ANCHORS[typeIndex % FALLBACK_ANCHORS.length] || {
    x: 0.5,
    y: 0.5,
    labelX: 0.5,
    labelY: 0.1,
  };
}

function gridColumnsForCount(count: number): number {
  if (count <= 1) {
    return 1;
  }
  if (count <= 4) {
    return 2;
  }
  if (count <= 9) {
    return 3;
  }
  return 4;
}

function placeGridBucket(
  positions: Map<string, { x: number; y: number }>,
  nodes: GraphSnapshotNode[],
  anchorX: number,
  anchorY: number,
  drawBox: DrawBox,
  cellX: number,
  cellY: number,
) {
  if (!nodes.length) {
    return;
  }

  const columns = gridColumnsForCount(nodes.length);
  const rows = Math.ceil(nodes.length / columns);
  const halfWidth = ((columns - 1) * cellX) / 2;
  const halfHeight = ((rows - 1) * cellY) / 2;
  const edgePadding = Math.max(20, Math.min(34, drawBox.size * 0.05));
  const safeAnchorX = clamp(
    anchorX,
    drawBox.left + edgePadding + halfWidth,
    drawBox.left + drawBox.size - edgePadding - halfWidth,
  );
  const safeAnchorY = clamp(
    anchorY,
    drawBox.top + edgePadding + halfHeight,
    drawBox.top + drawBox.size - edgePadding - halfHeight,
  );

  nodes.forEach((node, index) => {
    const row = Math.floor(index / columns);
    const column = index % columns;
    positions.set(node.id, {
      x: safeAnchorX + (column - (columns - 1) / 2) * cellX,
      y: safeAnchorY + (row - (rows - 1) / 2) * cellY,
    });
  });
}

function isSecondaryRelation(relation: string | undefined): boolean {
  return Boolean(relation && SECONDARY_RELATIONS.has(relation));
}

function collectNodeIdsForMode(
  nodes: GraphSnapshotNode[],
  centerId: string | null,
  distances: Map<string, number>,
  mode: GraphMode,
): Set<string> {
  const ids = new Set<string>();
  if (mode === "overview") {
    nodes.forEach((node) => ids.add(node.id));
    return ids;
  }
  const maxHop = mode === "turing_focus" ? 1 : 2;
  for (const node of nodes) {
    if (node.id === centerId) {
      ids.add(node.id);
      continue;
    }
    const hop = distances.get(node.id);
    if (hop !== undefined && hop <= maxHop) {
      ids.add(node.id);
    }
  }
  return ids;
}

function ringIndexForNode(
  nodeId: string,
  centerId: string | null,
  distances: Map<string, number>,
  mode: GraphMode,
  centerNeighborRank: Map<string, { priority: number; supportCount: number; relation: string }>,
): number {
  if (centerId && nodeId === centerId) {
    return 0;
  }
  const hop = distances.get(nodeId);
  const relation = centerNeighborRank.get(nodeId)?.relation;
  const secondaryOneHop = isSecondaryRelation(relation);
  if (mode === "turing_focus") {
    return secondaryOneHop ? 2 : 1;
  }
  if (mode === "two_hop") {
    if (hop === 1) {
      return secondaryOneHop ? 2 : 1;
    }
    return 3;
  }
  if (hop === 1) {
    return secondaryOneHop ? 2 : 1;
  }
  if (hop === 2) {
    return 3;
  }
  return 4;
}

function buildSectorLayout(
  nodes: GraphSnapshotNode[],
  width: number,
  height: number,
  centerId: string | null,
  distances: Map<string, number>,
  mode: GraphMode,
  centerNeighborRank: Map<string, { priority: number; supportCount: number; relation: string }>,
): LayoutPlan {
  const positions = new Map<string, { x: number; y: number }>();
  const representativeNodeIds = new Set<string>();
  const primaryNodeIds = new Set<string>();
  const secondaryNodeIds = new Set<string>();
  const drawBox = buildDrawBox(width, height);
  const centerX = drawBox.centerX;
  const centerY = drawBox.centerY;
  const layoutScale = drawBox.size / 520;
  const levelOffsets = {
    1: 0,
    2: 58 * layoutScale,
    3: 114 * layoutScale,
    4: 152 * layoutScale,
  };
  const cellSpacing = {
    1: { x: 46 * layoutScale, y: 42 * layoutScale },
    2: { x: 38 * layoutScale, y: 36 * layoutScale },
    3: { x: 34 * layoutScale, y: 32 * layoutScale },
    4: { x: 30 * layoutScale, y: 28 * layoutScale },
  };

  if (centerId && nodes.some((node) => node.id === centerId)) {
    positions.set(centerId, { x: centerX, y: centerY });
  }

  const outerNodes = nodes.filter((node) => node.id !== centerId);
  const typeSequence = orderedTypeList(outerNodes.map((node) => node.type));
  const sectorMarkers: SectorMarker[] = [];

  typeSequence.forEach((type, index) => {
    const anchor = resolveTypeAnchor(type, index);
    const anchorX = drawBox.left + drawBox.size * anchor.x;
    const anchorY = drawBox.top + drawBox.size * anchor.y;
    const outward = normalizeVector(anchorX - centerX, anchorY - centerY);
    const nodesOfType = outerNodes.filter((node) => node.type === type).sort((left, right) => {
      const leftRank = centerNeighborRank.get(left.id);
      const rightRank = centerNeighborRank.get(right.id);
      const leftPriority = leftRank?.priority ?? 999;
      const rightPriority = rightRank?.priority ?? 999;
      if (leftPriority !== rightPriority) {
        return leftPriority - rightPriority;
      }
      const supportDelta = (rightRank?.supportCount || 0) - (leftRank?.supportCount || 0);
      if (supportDelta !== 0) {
        return supportDelta;
      }
      return stableNodeSort(left, right);
    });
    if (!nodesOfType.length) {
      return;
    }
    const typePrimaryNodes = nodesOfType.filter((node) => !isSecondaryRelation(centerNeighborRank.get(node.id)?.relation));
    const representativeLimit = (typePrimaryNodes.length ? typePrimaryNodes : nodesOfType).length > 4 ? 1 : 2;
    (typePrimaryNodes.length ? typePrimaryNodes : nodesOfType)
      .slice(0, representativeLimit)
      .forEach((node) => representativeNodeIds.add(node.id));

    sectorMarkers.push({
      type,
      title: typeLabel(type),
      x: clamp(
        drawBox.left + drawBox.size * (anchor.labelX ?? anchor.x),
        drawBox.left + 42,
        drawBox.left + drawBox.size - 42,
      ),
      y: clamp(
        drawBox.top + drawBox.size * (anchor.labelY ?? anchor.y),
        drawBox.top + 12,
        drawBox.top + drawBox.size - 30,
      ),
    });

    const ringBuckets = new Map<number, GraphSnapshotNode[]>();
    for (const node of nodesOfType) {
      const relation = centerNeighborRank.get(node.id)?.relation;
      if (isSecondaryRelation(relation)) {
        secondaryNodeIds.add(node.id);
      } else if (centerNeighborRank.has(node.id)) {
        primaryNodeIds.add(node.id);
      }
      const ring = ringIndexForNode(node.id, centerId, distances, mode, centerNeighborRank);
      ringBuckets.set(ring, [...(ringBuckets.get(ring) || []), node]);
    }

    for (const [ring, bucket] of Array.from(ringBuckets.entries()).sort((left, right) => left[0] - right[0])) {
      const offset = levelOffsets[ring as 1 | 2 | 3 | 4] || levelOffsets[4];
      const spacing = cellSpacing[ring as 1 | 2 | 3 | 4] || cellSpacing[4];
      placeGridBucket(
        positions,
        bucket,
        anchorX + outward.x * offset,
        anchorY + outward.y * offset,
        drawBox,
        spacing.x,
        spacing.y,
      );
    }
  });

  return {
    positions,
    sectorMarkers,
    representativeNodeIds,
    primaryNodeIds,
    secondaryNodeIds,
    drawBox,
  };
}

function placeNodesInRect(
  positions: Map<string, { x: number; y: number }>,
  nodes: GraphSnapshotNode[],
  rect: { left: number; top: number; width: number; height: number },
) {
  if (!nodes.length || rect.width <= 0 || rect.height <= 0) {
    return;
  }
  const columns = Math.max(1, Math.min(6, Math.ceil(Math.sqrt((nodes.length * rect.width) / Math.max(rect.height, 1)))));
  const rows = Math.max(1, Math.ceil(nodes.length / columns));
  const paddingX = Math.max(10, Math.min(18, rect.width * 0.08));
  const paddingY = Math.max(10, Math.min(18, rect.height * 0.12));
  const cellWidth = columns > 1 ? (rect.width - paddingX * 2) / Math.max(columns - 1, 1) : 0;
  const cellHeight = rows > 1 ? (rect.height - paddingY * 2) / Math.max(rows - 1, 1) : 0;
  nodes.forEach((node, index) => {
    const row = Math.floor(index / columns);
    const column = index % columns;
    positions.set(node.id, {
      x: columns === 1 ? rect.left + rect.width / 2 : rect.left + paddingX + column * cellWidth,
      y: rows === 1 ? rect.top + rect.height / 2 : rect.top + paddingY + row * cellHeight,
    });
  });
}

function providerLabel(provider: string): string {
  return (
    {
      local_seed: "本地 seed",
      wikipedia: "Wikipedia",
      official_page: "官方网页",
      official_pdf: "官方 PDF",
      archive_page: "档案网页",
      archive_pdf: "档案 PDF",
      reference_page: "参考网页",
      reference_pdf: "参考 PDF",
    }[provider] || provider
  );
}

function buildEvidenceLayout(
  nodes: GraphSnapshotNode[],
  edges: GraphSnapshotEdge[],
  width: number,
  height: number,
  centerId: string | null,
): LayoutPlan {
  const entityNodes = nodes.filter((node) => node.node_kind !== "source_doc");
  const sourceDocNodes = nodes.filter((node) => node.node_kind === "source_doc");
  const factEdges = edges.filter((edge) => edge.edge_kind !== "evidence");
  const positions = new Map<string, { x: number; y: number }>();
  const representativeNodeIds = new Set<string>();
  const primaryNodeIds = new Set<string>();
  const secondaryNodeIds = new Set<string>();
  const drawBox = buildDrawBox(width, height);
  const innerSize = drawBox.size * 0.58;
  const innerLeft = drawBox.centerX - innerSize / 2;
  const innerTop = drawBox.centerY - innerSize / 2;
  const adjacency = buildAdjacency(factEdges);
  const distances = computeHopDistances(centerId, adjacency);
  const centerNeighborRank = buildCenterNeighborRank(factEdges, centerId);
  const innerLayout = buildSectorLayout(entityNodes, innerSize, innerSize, centerId, distances, "overview", centerNeighborRank);
  innerLayout.positions.forEach((position, id) => {
    positions.set(id, {
      x: innerLeft + (position.x - innerLayout.drawBox.left),
      y: innerTop + (position.y - innerLayout.drawBox.top),
    });
  });
  innerLayout.representativeNodeIds.forEach((id) => representativeNodeIds.add(id));
  innerLayout.primaryNodeIds.forEach((id) => primaryNodeIds.add(id));
  innerLayout.secondaryNodeIds.forEach((id) => secondaryNodeIds.add(id));

  const sectorMarkers: SectorMarker[] = innerLayout.sectorMarkers.map((marker) => ({
    ...marker,
    x: innerLeft + (marker.x - innerLayout.drawBox.left),
    y: innerTop + (marker.y - innerLayout.drawBox.top),
  }));

  const bandRectsBySide = {
    top: { left: drawBox.left + 10, top: drawBox.top + 8, width: drawBox.size - 20, height: Math.max(72, innerTop - drawBox.top - 14) },
    right: {
      left: innerLeft + innerSize + 16,
      top: innerTop + 8,
      width: Math.max(72, drawBox.left + drawBox.size - (innerLeft + innerSize) - 24),
      height: innerSize - 16,
    },
    bottom: {
      left: drawBox.left + 10,
      top: innerTop + innerSize + 16,
      width: drawBox.size - 20,
      height: Math.max(72, drawBox.top + drawBox.size - (innerTop + innerSize) - 24),
    },
    left: { left: drawBox.left + 8, top: innerTop + 8, width: Math.max(72, innerLeft - drawBox.left - 24), height: innerSize - 16 },
  };

  const nodesByProvider = new Map<string, GraphSnapshotNode[]>();
  sourceDocNodes.forEach((node) => {
    const provider = node.provider || "unknown";
    nodesByProvider.set(provider, [...(nodesByProvider.get(provider) || []), node]);
  });

  (["top", "right", "bottom", "left"] as const).forEach((side) => {
    const bands = PROVIDER_BANDS.filter((band) => band.side === side && (nodesByProvider.get(band.provider) || []).length);
    if (!bands.length) {
      return;
    }
    const bandRect = bandRectsBySide[side];
    const horizontal = side === "top" || side === "bottom";
    const slotSize = horizontal ? bandRect.width / bands.length : bandRect.height / bands.length;
    bands.forEach((band, index) => {
      const rect = horizontal
        ? {
            left: bandRect.left + index * slotSize,
            top: bandRect.top,
            width: slotSize,
            height: bandRect.height,
          }
        : {
            left: bandRect.left,
            top: bandRect.top + index * slotSize,
            width: bandRect.width,
            height: slotSize,
          };
      const bucket = (nodesByProvider.get(band.provider) || []).slice().sort(stableNodeSort);
      bucket.forEach((node) => secondaryNodeIds.add(node.id));
      bucket.slice(0, 1).forEach((node) => representativeNodeIds.add(node.id));
      placeNodesInRect(positions, bucket, rect);
      sectorMarkers.push({
        type: `provider:${band.provider}`,
        title: providerLabel(band.provider),
        x: horizontal ? rect.left + rect.width / 2 : rect.left + rect.width / 2,
        y: horizontal ? rect.top + 10 : rect.top + 12,
      });
    });
  });

  return {
    positions,
    sectorMarkers,
    representativeNodeIds,
    primaryNodeIds,
    secondaryNodeIds,
    drawBox,
  };
}

export function GraphPane({
  graph,
  demo,
  report,
  onNext,
}: {
  graph: GraphSnapshot;
  demo: DemoPayload;
  report: ReportPayload;
  onNext: () => void;
}) {
  const shellRef = useRef<HTMLDivElement | null>(null);
  const hostRef = useRef<HTMLDivElement | null>(null);
  const graphRef = useRef<Graph | null>(null);
  const [graphSize, setGraphSize] = useState({ width: 980, height: 620 });
  const [graphLayer, setGraphLayer] = useState<GraphLayer>("entity");
  const [graphMode, setGraphMode] = useState<GraphMode>(defaultModeFromGraph(graph));
  const [edgeMode, setEdgeMode] = useState<"all" | "explicit" | "derived">("all");
  const [search, setSearch] = useState("");
  const [selectedTypes, setSelectedTypes] = useState<string[]>([]);
  const [selectedRelations, setSelectedRelations] = useState<string[]>([]);
  const [selectedNodeId, setSelectedNodeId] = useState<string | null>(null);
  const [selectedEdgeId, setSelectedEdgeId] = useState<string | null>(null);
  const [browserHint, setBrowserHint] = useState("");
  const deferredSearch = useDeferredValue(search.trim().toLowerCase());
  const entityNodes = graph.nodes.filter((node) => node.node_kind !== "source_doc");
  const factEdges = graph.edges.filter((edge) => edge.edge_kind !== "evidence");
  const defaultFocusNodeId = graph.focus.default_center_id || entityNodes[0]?.id || graph.nodes[0]?.id || null;
  const defaultFocusNodeName =
    entityNodes.find((node) => node.id === defaultFocusNodeId)?.name ||
    graph.focus.default_center_name ||
    entityNodes[0]?.name ||
    graph.nodes[0]?.name ||
    "Alan Turing";
  const typeSequence = orderedTypeList(graph.type_counts.map((row) => row.type));

  useEffect(() => {
    setGraphLayer("entity");
    setGraphMode(defaultModeFromGraph(graph));
    setSelectedTypes(graph.type_counts.map((row) => row.type));
    setSelectedRelations(graph.relation_counts.map((row) => row.relation));
    setSelectedNodeId(defaultFocusNodeId);
    setSelectedEdgeId(null);
    setSearch("");
    setEdgeMode("all");
  }, [defaultFocusNodeId, graph.generated_at, graph.relation_counts, graph.type_counts]);

  useEffect(() => {
    if (graphLayer === "evidence") {
      setBrowserHint("当前展示全量证据图：中心区域是实体层，外围带状区是来源文档层；点击节点或关系后，可以继续打开 Neo4j Browser 深入查看。");
      return;
    }
    setBrowserHint(defaultBrowserHint(defaultFocusNodeName, graphMode));
  }, [defaultFocusNodeName, graphLayer, graphMode]);

  useEffect(() => {
    const shell = shellRef.current;
    if (!shell) {
      return;
    }
    const resolveStableHeight = (width: number) => {
      if (width < 720) {
        return 480;
      }
      if (width < 960) {
        return 540;
      }
      return 620;
    };
    const updateSize = () => {
      const rect = shell.getBoundingClientRect();
      const nextWidth = Math.max(320, Math.round(rect.width));
      if (nextWidth > 0) {
        const nextHeight = resolveStableHeight(nextWidth);
        setGraphSize((current) => {
          if (current.width === nextWidth && current.height === nextHeight) {
            return current;
          }
          return {
            width: nextWidth,
            height: nextHeight,
          };
        });
      }
    };
    updateSize();
    const observer = new ResizeObserver(updateSize);
    observer.observe(shell);
    return () => observer.disconnect();
  }, []);

  useEffect(() => {
    const host = hostRef.current;
    if (!host || graphRef.current) {
      return;
    }
    const instance = new Graph({
      container: host,
      width: graphSize.width,
      height: graphSize.height,
      autoResize: false,
      background: "transparent",
      animation: false,
      behaviors: [{ type: "drag-canvas" }, { type: "zoom-canvas" }],
      node: {
        type: "circle",
      },
      edge: {
        type: "line",
      },
    });

    instance.on("node:click", (event: any) => {
      const id = String(event.item?.id || event.target?.id || "");
      if (!id) {
        return;
      }
      setSelectedNodeId(id);
      setSelectedEdgeId(null);
    });

    instance.on("edge:click", (event: any) => {
      const id = String(event.item?.id || event.target?.id || "");
      if (!id) {
        return;
      }
      setSelectedEdgeId(id);
    });

    instance.on("canvas:click", () => {
      setSelectedEdgeId(null);
      setSelectedNodeId(defaultFocusNodeId);
    });

    graphRef.current = instance;
    return () => {
      instance.destroy();
      graphRef.current = null;
    };
  }, [defaultFocusNodeId, graphSize.height, graphSize.width]);

  const nodeById = new Map(graph.nodes.map((node) => [node.id, node]));
  const viewNodes = graphLayer === "evidence" ? graph.nodes : entityNodes;
  const viewEdges = graphLayer === "evidence" ? graph.edges : factEdges;
  const relationCounts = viewEdges.reduce<Record<string, number>>((acc, edge) => {
    acc[edge.relation] = (acc[edge.relation] || 0) + 1;
    return acc;
  }, {});
  const typeCounts = typeCountMap(graph);
  const selectedTypeSet = new Set(selectedTypes);
  const selectedRelationSet = new Set(selectedRelations);
  const matchingNodeIds = new Set(
    viewNodes.filter((node) => nodeMatchesQuery(node, deferredSearch)).map((node) => node.id),
  );

  const allAdjacency = buildAdjacency(factEdges);
  const allDistances = computeHopDistances(defaultFocusNodeId, allAdjacency);
  const centerNeighborRank = buildCenterNeighborRank(factEdges, defaultFocusNodeId);
  const modeNodeIds =
    graphLayer === "evidence"
      ? new Set(viewNodes.map((node) => node.id))
      : collectNodeIdsForMode(entityNodes, defaultFocusNodeId, allDistances, graphMode);
  const layoutNodes = viewNodes.filter((node) => modeNodeIds.has(node.id));
  const duplicateNames = duplicateNameKeys(viewNodes);

  const baseEdges = viewEdges.filter((edge) => {
    if (edgeMode === "explicit" && edge.derived) {
      return false;
    }
    if (edgeMode === "derived" && (!edge.derived || edge.edge_kind === "evidence")) {
      return false;
    }
    if (!selectedRelationSet.has(edge.relation)) {
      return false;
    }
    const sourceNode = nodeById.get(edge.source);
    const targetNode = nodeById.get(edge.target);
    if (!sourceNode || !targetNode) {
      return false;
    }
    const sourceVisible = sourceNode.node_kind === "source_doc" || selectedTypeSet.has(sourceNode.type);
    const targetVisible = targetNode.node_kind === "source_doc" || selectedTypeSet.has(targetNode.type);
    if (!sourceVisible || !targetVisible) {
      return false;
    }
    return true;
  });

  const modeEdges = baseEdges.filter((edge) => modeNodeIds.has(edge.source) && modeNodeIds.has(edge.target));
  const layoutPlan =
    graphLayer === "evidence"
      ? buildEvidenceLayout(layoutNodes, modeEdges, graphSize.width, graphSize.height, defaultFocusNodeId)
      : buildSectorLayout(
          layoutNodes,
          graphSize.width,
          graphSize.height,
          defaultFocusNodeId,
          allDistances,
          graphMode,
          centerNeighborRank,
        );
  const searchExpandedNodeIds = new Set<string>();
  if (deferredSearch) {
    modeEdges.forEach((edge) => {
      if (matchingNodeIds.has(edge.source) || matchingNodeIds.has(edge.target)) {
        searchExpandedNodeIds.add(edge.source);
        searchExpandedNodeIds.add(edge.target);
      }
    });
    matchingNodeIds.forEach((nodeId) => {
      if (modeNodeIds.has(nodeId)) {
        searchExpandedNodeIds.add(nodeId);
      }
    });
  }

  const visibleNodes = layoutNodes.filter((node) => {
    if (node.node_kind !== "source_doc" && !selectedTypeSet.has(node.type)) {
      return false;
    }
    if (!deferredSearch) {
      return true;
    }
    return searchExpandedNodeIds.has(node.id);
  });

  const visibleNodeIdSet = new Set(visibleNodes.map((node) => node.id));
  const filteredEdges = modeEdges.filter(
    (edge) => visibleNodeIdSet.has(edge.source) && visibleNodeIdSet.has(edge.target),
  );

  const visibleNodeIdsWithEdges = new Set<string>();
  filteredEdges.forEach((edge) => {
    visibleNodeIdsWithEdges.add(edge.source);
    visibleNodeIdsWithEdges.add(edge.target);
  });

  const filteredNodes = visibleNodes.filter((node) => {
    if (node.id === defaultFocusNodeId) {
      return true;
    }
    if (deferredSearch && searchExpandedNodeIds.has(node.id)) {
      return true;
    }
    return visibleNodeIdsWithEdges.has(node.id);
  });

  useEffect(() => {
    if (selectedEdgeId && !filteredEdges.some((edge) => edge.id === selectedEdgeId)) {
      setSelectedEdgeId(null);
    }
  }, [filteredEdges, selectedEdgeId]);

  const filteredNodeIdSet = new Set(filteredNodes.map((node) => node.id));
  const fallbackVisibleNodeId = filteredNodeIdSet.has(defaultFocusNodeId || "")
    ? defaultFocusNodeId
    : filteredNodes[0]?.id || null;
  const activeNodeId =
    selectedEdgeId && filteredEdges.some((edge) => edge.id === selectedEdgeId)
      ? null
      : filteredNodeIdSet.has(selectedNodeId || "")
        ? selectedNodeId
        : fallbackVisibleNodeId;
  const selectedNode = filteredNodes.find((node) => node.id === activeNodeId) || null;
  const selectedEdge = filteredEdges.find((edge) => edge.id === selectedEdgeId) || null;

  const connectedEdgeIds = new Set<string>();
  const connectedNodeIds = new Set<string>();

  if (selectedNode) {
    connectedNodeIds.add(selectedNode.id);
    filteredEdges.forEach((edge) => {
      if (edge.source === selectedNode.id || edge.target === selectedNode.id) {
        connectedEdgeIds.add(edge.id);
        connectedNodeIds.add(edge.source);
        connectedNodeIds.add(edge.target);
      }
    });
  }

  if (selectedEdge) {
    connectedEdgeIds.add(selectedEdge.id);
    connectedNodeIds.add(selectedEdge.source);
    connectedNodeIds.add(selectedEdge.target);
  }

  const labelNodeIds = new Set<string>();
  if (graphMode === "turing_focus") {
    if (defaultFocusNodeId) {
      labelNodeIds.add(defaultFocusNodeId);
    }
    layoutPlan.representativeNodeIds.forEach((id) => {
      if (filteredNodeIdSet.has(id)) {
        labelNodeIds.add(id);
      }
    });
  } else {
    layoutPlan.representativeNodeIds.forEach((id) => {
      if (filteredNodeIdSet.has(id)) {
        labelNodeIds.add(id);
      }
    });
  }
  filteredNodes.forEach((node) => {
    if (deferredSearch && matchingNodeIds.has(node.id)) {
      labelNodeIds.add(node.id);
    }
  });
  if (selectedNode) {
    labelNodeIds.add(selectedNode.id);
  }
  if (selectedEdge) {
    labelNodeIds.add(selectedEdge.source);
    labelNodeIds.add(selectedEdge.target);
  }

  const graphData: GraphData = {
    nodes: filteredNodes.map((node) => {
      const isSourceDocNode = node.node_kind === "source_doc";
      const color = isSourceDocNode
        ? fallbackTypeColor(node.provider || node.source_type || "SourceDoc")
        : TYPE_COLORS[node.type] || fallbackTypeColor(node.type);
      const position = layoutPlan.positions.get(node.id) || {
        x: layoutPlan.drawBox.centerX,
        y: layoutPlan.drawBox.centerY,
      };
      const isSelectedNode = selectedNode?.id === node.id;
      const isCenterNode = node.id === defaultFocusNodeId;
      const isFocusedNode = connectedNodeIds.has(node.id);
      const isSearchHit = Boolean(deferredSearch) && matchingNodeIds.has(node.id);
      const isSecondaryNode = isSourceDocNode || layoutPlan.secondaryNodeIds.has(node.id);
      const shouldShowLabel = labelNodeIds.has(node.id);
      const nodeSize = isCenterNode
        ? 28 + Math.min(10, Math.log2(node.mention_count + 1) * 3.8)
        : isSourceDocNode
          ? 7 + Math.min(6, Math.log2(node.mention_count + 1.5) * 1.8)
        : isSecondaryNode
          ? 9 + Math.min(7, Math.log2(node.mention_count + 1) * 2.4)
          : 16 + Math.min(12, Math.log2(node.mention_count + 1) * 4.4);
      const opacity = selectedNode || selectedEdge
        ? isFocusedNode || isSearchHit
          ? 0.98
          : graphLayer === "entity" && graphMode === "turing_focus"
            ? isSecondaryNode
              ? 0.14
              : 0.24
            : 0.58
        : isSecondaryNode
          ? 0.54
          : 0.94;

      return {
        id: node.id,
        data: {
          type: node.type,
          nodeKind: node.node_kind || "entity",
        },
        style: {
          x: position.x,
          y: position.y,
          size: nodeSize,
          fill: color.fill,
          stroke: color.stroke,
          lineWidth: isSelectedNode ? 3.4 : isCenterNode ? 3 : isSearchHit ? 2.5 : isSecondaryNode ? 1.3 : 1.8,
          opacity,
          labelText: shouldShowLabel ? (isSourceDocNode ? node.title || node.name : nodeLabelText(node, duplicateNames)) : "",
          labelPlacement: "bottom",
          labelFill: "#173142",
          labelFontFamily: "IBM Plex Sans, PingFang SC, Microsoft YaHei, sans-serif",
          labelFontWeight: isSelectedNode || isCenterNode ? 700 : 650,
          labelFontSize: isCenterNode ? 13 : isSourceDocNode ? 9.5 : isSecondaryNode ? 10.5 : 11.5,
          labelOffsetY: 7,
          labelMaxWidth: isSourceDocNode ? 126 : 144,
          labelWordWrap: true,
          labelBackground: true,
          labelBackgroundFill: "rgba(255, 248, 236, 0.88)",
          labelBackgroundStroke: "rgba(34, 67, 89, 0.15)",
          labelBackgroundLineWidth: 0.8,
          labelBackgroundRadius: 8,
          labelPadding: [4, 6],
          halo: true,
          haloStroke: isCenterNode
            ? "rgba(40, 91, 158, 0.24)"
            : isSelectedNode
              ? "rgba(162, 79, 51, 0.24)"
              : "rgba(255,255,255,0.38)",
          haloLineWidth: isCenterNode ? 16 : isSelectedNode ? 14 : 7,
          shadowColor: isSelectedNode || isCenterNode ? "rgba(40, 91, 158, 0.18)" : "transparent",
          shadowBlur: isSelectedNode || isCenterNode ? 14 : 0,
          cursor: "pointer",
          zIndex: isSelectedNode ? 4 : isCenterNode ? 3 : isSearchHit ? 2 : 1,
        },
      } satisfies NodeData;
    }),
    edges: filteredEdges.map((edge) => {
      const isSelectedEdge = selectedEdge?.id === edge.id;
      const isFocusedEdge = connectedEdgeIds.has(edge.id);
      const isCenterEdge = edge.source === defaultFocusNodeId || edge.target === defaultFocusNodeId;
      const isEvidenceEdge = edge.edge_kind === "evidence" || ["mentions", "source_of"].includes(edge.relation);
      const isSecondaryLayerEdge = isSecondaryRelation(edge.relation);
      const secondaryNoise = graphLayer === "entity" && graphMode === "turing_focus" && (!isCenterEdge || isSecondaryLayerEdge);
      const opacity = selectedNode || selectedEdge
        ? isFocusedEdge
          ? edge.derived
            ? 0.92
            : 0.84
          : graphLayer === "entity" && graphMode === "turing_focus"
            ? 0.1
            : secondaryNoise
              ? 0.18
              : 0.28
        : secondaryNoise
          ? 0.18
          : edge.derived
            ? 0.76
            : isCenterEdge
              ? 0.84
              : 0.48;
      const renderedOpacity = isEvidenceEdge && !isFocusedEdge ? Math.min(opacity, 0.36) : opacity;

      return {
        id: edge.id,
        source: edge.source,
        target: edge.target,
        data: {
          relation: edge.relation,
          edgeKind: edge.edge_kind || "fact",
        },
        style: {
          stroke: isEvidenceEdge ? "#6a7d87" : edgeColorForRelation(edge.relation, edge.derived),
          lineWidth: isSelectedEdge ? 3.8 : isFocusedEdge ? 3 : isEvidenceEdge ? 1.15 : secondaryNoise ? 1.05 : edge.derived ? 2.2 : 1.9,
          opacity: renderedOpacity,
          lineDash: edge.derived ? [6, 4] : isEvidenceEdge ? [3, 4] : undefined,
          endArrow: true,
          labelText: "",
          cursor: "pointer",
          zIndex: isSelectedEdge ? 4 : isFocusedEdge ? 3 : isCenterEdge ? 2 : 1,
        },
      } satisfies EdgeData;
    }),
  };

  useEffect(() => {
    const instance = graphRef.current;
    if (!instance) {
      return;
    }
    instance.resize(graphSize.width, graphSize.height);
    instance.setData(graphData);
    void instance.render();
  }, [graphData, graphSize.height, graphSize.width]);

  const connectedEdges = selectedNode
    ? filteredEdges.filter((edge) => edge.source === selectedNode.id || edge.target === selectedNode.id)
    : [];
  const visibleTypeCounts = filteredNodes.reduce<Record<string, number>>((acc, node) => {
    acc[node.type] = (acc[node.type] || 0) + 1;
    if (node.node_kind === "source_doc" && node.provider) {
      acc[`provider:${node.provider}`] = (acc[`provider:${node.provider}`] || 0) + 1;
    }
    return acc;
  }, {});

  function toggleType(type: string) {
    startTransition(() => {
      setSelectedTypes((current) =>
        current.includes(type) ? current.filter((item) => item !== type) : [...current, type],
      );
    });
  }

  function toggleRelation(relation: string) {
    startTransition(() => {
      setSelectedRelations((current) =>
        current.includes(relation)
          ? current.filter((item) => item !== relation)
          : [...current, relation],
      );
    });
  }

  function resetFilters() {
    setSearch("");
    setGraphLayer("entity");
    setGraphMode(defaultModeFromGraph(graph));
    setEdgeMode("all");
    setSelectedTypes(graph.type_counts.map((row) => row.type));
    setSelectedRelations(graph.relation_counts.map((row) => row.relation));
    setSelectedEdgeId(null);
    setSelectedNodeId(defaultFocusNodeId);
  }

  async function openNeo4j(query: string) {
    let copied = false;
    if (navigator.clipboard?.writeText) {
      try {
        await navigator.clipboard.writeText(query);
        copied = true;
      } catch {
        copied = false;
      }
    }
    window.open(demo.urls.neo4j_browser, "_blank", "noopener,noreferrer");
    setBrowserHint(
      copied
        ? "Cypher 查询已复制，并尝试打开 Neo4j Browser。"
        : "已尝试打开 Neo4j Browser；如果查询没有复制成功，可以直接手动复制下方语句。",
    );
  }

  return (
    <section className="pane-shell">
      <div className="pane-header">
        <div>
          <p className="eyebrow">图谱概览</p>
          <h3>图谱与证据</h3>
          <p className="section-copy">
            把融合后的事实按实体类型稳定排布，点击节点或关系查看来源与相连关系。
          </p>
        </div>
        <button className="primary-button" type="button" onClick={onNext}>
          进入结果与质量
        </button>
      </div>

      <div className="section-card graph-control-card">
        <div className="section-head">
          <div>
            <p className="micro-kicker">显示范围</p>
            <h4>当前图谱</h4>
          </div>
          <button className="ghost-button" type="button" onClick={resetFilters}>
            重置过滤
          </button>
        </div>

        <div className="graph-controls">
          <div className="graph-filter-group">
            <div className="graph-filter-label">图层切换</div>
            <div className="segment-control" role="tablist" aria-label="图谱图层切换">
              {GRAPH_LAYER_OPTIONS.map((layer) => (
                <button
                  key={layer.id}
                  className={cn("segment-button", graphLayer === layer.id && "is-active")}
                  type="button"
                  onClick={() => setGraphLayer(layer.id)}
                >
                  {layer.label}
                </button>
              ))}
            </div>
          </div>

          {graphLayer === "entity" ? (
            <div className="graph-filter-group">
              <div className="graph-filter-label">视图模式</div>
              <div className="segment-control" role="tablist" aria-label="图谱展示模式">
                {MODE_OPTIONS.map((mode) => (
                  <button
                    key={mode.id}
                    className={cn("segment-button", graphMode === mode.id && "is-active")}
                    type="button"
                    onClick={() => setGraphMode(mode.id)}
                  >
                    {mode.label}
                  </button>
                ))}
              </div>
            </div>
          ) : (
            <div className="segment-control" role="tablist" aria-label="图谱展示模式">
              <button className="segment-button is-active" type="button">
                全量证据图
              </button>
            </div>
          )}

          <div className="graph-filter-row">
            <label className="search-box">
              <span>节点搜索</span>
              <input
                className="search-input"
                type="search"
                placeholder="按名称、类型或别名缩小范围"
                value={search}
                onChange={(event) => setSearch(event.currentTarget.value)}
              />
            </label>

            <div className="segment-control" role="tablist" aria-label="显式与派生事实切换">
              {[
                { id: "all", label: "全部" },
                { id: "explicit", label: "仅显式" },
                { id: "derived", label: "仅派生" },
              ].map((mode) => (
                <button
                  key={mode.id}
                  className={cn("segment-button", edgeMode === mode.id && "is-active")}
                  type="button"
                  onClick={() => setEdgeMode(mode.id as "all" | "explicit" | "derived")}
                >
                  {mode.label}
                </button>
              ))}
            </div>
          </div>

          <div className="graph-filter-group">
            <div className="graph-filter-label">节点类型</div>
            <div className="chip-row">
              {typeSequence
                .filter((type) => typeCounts[type])
                .map((type) => (
                  <button
                    key={type}
                    className={cn("filter-chip", selectedTypes.includes(type) && "is-active")}
                    type="button"
                    onClick={() => toggleType(type)}
                  >
                    {typeLabel(type)} <span>{formatNumber(typeCounts[type])}</span>
                  </button>
                ))}
            </div>
          </div>

          <div className="graph-filter-group">
            <div className="graph-filter-label">关系类型</div>
            <div className="chip-row">
              {Object.entries(relationCounts)
                .sort((left, right) => left[0].localeCompare(right[0], "zh-Hans-CN"))
                .map(([relation, count]) => (
                <button
                  key={relation}
                  className={cn("filter-chip", selectedRelations.includes(relation) && "is-active")}
                  type="button"
                  onClick={() => toggleRelation(relation)}
                >
                  {relation} <span>{formatNumber(count)}</span>
                </button>
              ))}
            </div>
          </div>
        </div>
      </div>

      <div className="graph-layout">
        <article className="section-card graph-canvas-card">
          <div className="section-head">
            <div>
              <p className="micro-kicker">图谱概览</p>
              <h4>{graphLayer === "entity" ? "图灵中心图" : "全量证据图"}</h4>
            </div>
          </div>

          <div className="graph-summary-strip">
            <div className="graph-summary-card">
              <span>中心节点</span>
              <strong>{defaultFocusNodeName}</strong>
            </div>
            <div className="graph-summary-card">
              <span>{graphLayer === "entity" ? "当前模式" : "当前图层"}</span>
              <strong>{graphLayer === "entity" ? graphModeLabel(graphMode) : "全量证据图"}</strong>
            </div>
            <div className="graph-summary-card">
              <span>当前可见节点 / 关系</span>
              <strong>
                {formatNumber(filteredNodes.length)} / {formatNumber(filteredEdges.length)}
              </strong>
            </div>
            <div className="graph-summary-card">
              <span>终图总节点 / 总边</span>
              <strong>
                {formatNumber(graph.summary.node_count)} / {formatNumber(graph.summary.edge_count)}
              </strong>
            </div>
          </div>

          <div className="graph-legend">
            <span className="legend-item">
              <i className="legend-swatch legend-swatch--explicit" />
              显式事实
            </span>
            <span className="legend-item">
              <i className="legend-swatch legend-swatch--derived" />
              派生事实
            </span>
            <span className="legend-item">
              <i className="legend-swatch legend-swatch--explicit" />
              灰色虚线表示来源文档到实体的证据边
            </span>
            <span className="legend-item">{browserHint}</span>
          </div>

          <div ref={shellRef} className="graph-canvas-shell">
            <div className="graph-group-overlay" aria-hidden="true">
              {layoutPlan.sectorMarkers.map((marker) => (
                <div
                  key={marker.type}
                  className={cn("graph-group-label", !visibleTypeCounts[marker.type] && "is-dimmed")}
                  style={{
                    left: `${marker.x}px`,
                    top: `${marker.y}px`,
                  }}
                >
                  {marker.title}
                </div>
              ))}
            </div>
            <div ref={hostRef} className="graph-canvas" aria-label="Alan Turing 知识图谱中心图" />
          </div>

          {!filteredNodes.length ? (
            <div className="empty-slot">
              当前过滤条件下没有可展示的节点。可以先恢复模式、类型或关系筛选。
            </div>
          ) : null}
        </article>

        <aside className="section-card graph-detail-panel">
          <div className="section-head">
            <div>
              <p className="micro-kicker">节点 / 关系详情</p>
              <h4>节点 / 关系详情</h4>
            </div>
          </div>

          {selectedEdge ? (
            <div className="detail-section">
              <div className="detail-topline">
                <strong>
                  {nodeById.get(selectedEdge.source)?.name || selectedEdge.source} -[{selectedEdge.relation}]-&gt;{" "}
                  {nodeById.get(selectedEdge.target)?.name || selectedEdge.target}
                </strong>
                <span
                  className={`status-tag ${
                    selectedEdge.edge_kind === "evidence"
                      ? "status-tag--linked"
                      : selectedEdge.derived
                        ? "status-tag--derived"
                        : "status-tag--linked"
                  }`}
                >
                  {selectedEdge.edge_kind === "evidence" ? "证据" : selectedEdge.derived ? "派生" : "显式"}
                </span>
              </div>

              <div className="detail-grid">
                <div className="detail-row">
                  <span className="detail-label">关系</span>
                  <div className="detail-value">
                    <strong>{selectedEdge.relation}</strong>
                  </div>
                </div>
                <div className="detail-row">
                  <span className="detail-label">置信度</span>
                  <div className="detail-value">
                    <strong>{formatConfidence(selectedEdge.confidence, 3)}</strong>
                  </div>
                </div>
                <div className="detail-row">
                  <span className="detail-label">支持次数</span>
                  <div className="detail-value">
                    <strong>{formatNumber(selectedEdge.support_count)}</strong>
                  </div>
                </div>
                <div className="detail-row">
                  <span className="detail-label">来源文档</span>
                  <div className="detail-value">
                    {selectedEdge.source_docs.length ? (
                      <div className="detail-chip-row">
                        {selectedEdge.source_docs.map((sourceDoc) => (
                          <span className="chip chip--soft" key={sourceDoc}>
                            {sourceDoc}
                          </span>
                        ))}
                      </div>
                    ) : (
                      <span className="detail-placeholder">未记录来源文档</span>
                    )}
                  </div>
                </div>
                <div className="detail-row">
                  <span className="detail-label">派生方式</span>
                  <div className="detail-value">
                    <strong>
                      {selectedEdge.edge_kind === "evidence"
                        ? "source_doc -> entity mentions"
                        : selectedEdge.derivation_type || selectedEdge.fact_origin || "-"}
                    </strong>
                  </div>
                </div>
              </div>

              {selectedEdge.evidence_preview ? (
                <div className="mini-panel">
                  <h5>证据摘录</h5>
                  <p className="evidence-copy">{selectedEdge.evidence_preview}</p>
                </div>
              ) : null}

              {selectedEdge.qualifiers.length ? (
                <div className="mini-panel">
                  <h5>限定信息</h5>
                  <div className="detail-chip-row">
                    {selectedEdge.qualifiers.map((qualifier) => (
                      <span className="chip chip--soft" key={`${qualifier.name}-${qualifier.value}`}>
                        {qualifier.name}: {qualifier.value}
                      </span>
                    ))}
                  </div>
                </div>
              ) : null}

              <div className="query-card">
                <strong>在 Neo4j Browser 打开这条关系</strong>
                <p>按钮会先尝试复制查询，再打开 Browser。</p>
                <pre>{buildEdgeQuery(selectedEdge)}</pre>
                <div className="query-actions">
                  <button className="ghost-button" type="button" onClick={() => openNeo4j(buildEdgeQuery(selectedEdge))}>
                    打开 Neo4j Browser
                  </button>
                </div>
              </div>
            </div>
          ) : null}

          {selectedNode ? (
            <div className="detail-section">
              <div className="detail-topline">
                <strong>{selectedNode.name}</strong>
                <span className="status-tag status-tag--linked">
                  {selectedNode.node_kind === "source_doc" ? "来源文档" : typeLabel(selectedNode.type)}
                </span>
              </div>

              <div className="detail-grid">
                <div className="detail-row">
                  <span className="detail-label">{selectedNode.node_kind === "source_doc" ? "文档 ID" : "实体 ID"}</span>
                  <div className="detail-value">
                    <code className="detail-code-block">{selectedNode.id}</code>
                  </div>
                </div>
                <div className="detail-row">
                  <span className="detail-label">{selectedNode.node_kind === "source_doc" ? "关联 mentions" : "提及次数"}</span>
                  <div className="detail-value">
                    <strong>{formatNumber(selectedNode.mention_count)}</strong>
                  </div>
                </div>
                <div className="detail-row">
                  <span className="detail-label">{selectedNode.node_kind === "source_doc" ? "来源类型" : "来源 / 状态"}</span>
                  <div className="detail-value">
                    <strong>
                      {selectedNode.node_kind === "source_doc"
                        ? `${selectedNode.source_type || "-"} / ${selectedNode.provider || "-"} / ${selectedNode.content_kind || "-"}`
                        : `${selectedNode.entity_origin} / ${selectedNode.resolution_status}`}
                    </strong>
                  </div>
                </div>
                {selectedNode.node_kind === "source_doc" ? (
                  <div className="detail-row">
                    <span className="detail-label">语料档位</span>
                    <div className="detail-value">
                      <strong>{selectedNode.corpus_profile || "-"}</strong>
                    </div>
                  </div>
                ) : (
                  <div className="detail-row">
                    <span className="detail-label">别名</span>
                    <div className="detail-value">
                      {selectedNode.aliases.length ? (
                        <div className="detail-chip-row">
                          {selectedNode.aliases.map((alias) => (
                            <span className="chip chip--soft" key={alias}>
                              {alias}
                            </span>
                          ))}
                        </div>
                      ) : (
                        <span className="detail-placeholder">没有记录别名</span>
                      )}
                    </div>
                  </div>
                )}
              </div>

              {selectedNode.node_kind === "source_doc" && selectedNode.url ? (
                <div className="mini-panel">
                  <h5>文档标题与链接</h5>
                  <div className="source-id-stack">
                    <div className="source-id-card">
                      <strong>标题</strong>
                      <span>{selectedNode.title || selectedNode.name}</span>
                    </div>
                    <div className="source-id-card">
                      <strong>URL</strong>
                      <span>{selectedNode.url}</span>
                    </div>
                  </div>
                </div>
              ) : null}

              {selectedNode.node_kind !== "source_doc" && Object.keys(selectedNode.source_ids).length ? (
                <div className="mini-panel">
                  <h5>来源标识</h5>
                  <div className="source-id-stack">
                    {Object.entries(selectedNode.source_ids).map(([source, id]) => (
                      <div className="source-id-card" key={source}>
                        <strong>{source}</strong>
                        <span>{id}</span>
                      </div>
                    ))}
                  </div>
                </div>
              ) : null}

              <div className="mini-panel">
                <h5>相连关系</h5>
                {connectedEdges.length ? (
                  <div className="list-stack compact-list">
                    {connectedEdges.slice(0, 8).map((edge) => {
                      const otherId = edge.source === selectedNode.id ? edge.target : edge.source;
                      const otherNode = nodeById.get(otherId);
                      return (
                        <button
                          key={edge.id}
                          className="graph-inline-button"
                          type="button"
                          onClick={() => {
                            setSelectedEdgeId(edge.id);
                          }}
                        >
                          <span>{edge.relation}</span>
                          <strong>{otherNode?.name || otherId}</strong>
                        </button>
                      );
                    })}
                  </div>
                ) : (
                  <div className="empty-slot compact">这个节点在当前过滤条件下没有可见邻接关系。</div>
                )}
              </div>

              <div className="query-card">
                <strong>在 Neo4j Browser 打开该节点</strong>
                <p>如果 Neo4j 没有启动，也不会影响当前图谱页面的查看。</p>
                <pre>{buildNodeQuery(selectedNode)}</pre>
                <div className="query-actions">
                  <button className="ghost-button" type="button" onClick={() => openNeo4j(buildNodeQuery(selectedNode))}>
                    打开 Neo4j Browser
                  </button>
                </div>
              </div>
            </div>
          ) : (
            <div className="empty-slot compact">点击图中的节点或关系后，这里会显示来源证据与相连结构。</div>
          )}

          <div className="mini-panel">
            <h5>预设查询入口</h5>
            {report.preset_queries.slice(0, 3).map((query) => (
              <button
                key={query.id}
                className="graph-inline-button graph-inline-button--query"
                type="button"
                onClick={() => openNeo4j(query.query)}
              >
                <span>{query.label}</span>
                <strong>{query.description}</strong>
              </button>
            ))}
          </div>
        </aside>
      </div>
    </section>
  );
}
