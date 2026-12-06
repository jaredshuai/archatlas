/** guide-manifest.json 里薄壳实际读取的字段。缺字段时按空集合处理。 */

export type Evidence = "observed" | "declared" | "inferred" | "confirmed" | string;

export type GuideEdge = {
  source: string;
  target: string;
  kind?: string;
  evidence?: Evidence;
};

export type GuideView = {
  id: string;
  title?: string;
  layer?: string;
  narration?: string;
  narrationEvidence?: Evidence;
  nodeIds?: string[];
  edges?: GuideEdge[];
  nodeBudget?: {
    passed?: boolean;
    actualNodes?: number;
    maxNodes?: number | null;
    actualEdges?: number;
    maxEdges?: number | null;
    violations?: string[];
    omitted?: string[];
  };
  recommendedNext?: Array<{ viewId: string; label: string }>;
};

export type GuideNode = {
  id: string;
  displayName?: string;
  layer?: string;
  responsibility?: string;
  evidence?: Evidence;
  sourceEvidence?: Evidence;
  sourcePaths?: string[];
};

/** 业务流转的泳道：角色、业务子系统或模块。 */
export type GuideFlowLane = {
  id: string;
  label?: string;
  kind?: "actor" | "system" | "module";
  members?: string[];
};

/** 业务流转的一个步骤。端点是模型元素全限定名，或某条泳道的 id。 */
export type GuideFlowStep = {
  seq: number;
  from: string;
  to: string;
  action: string;
  note?: string;
  laneFrom?: string;
  laneTo?: string;
  kind?: "sync" | "async" | "return" | "event";
  /** 代码实证核对结论：matched / conceptual_only / missing_in_model。 */
  observedMatch?: string;
  /** 写回时补上的人话标签与 manifest 节点 id。 */
  fromLabel?: string;
  toLabel?: string;
  fromNodeId?: string;
  toNodeId?: string;
};

/** 一条业务流转。 */
export type GuideFlow = {
  id: string;
  title?: string;
  summary?: string;
  evidence?: Evidence;
  viewId?: string;
  lanes?: GuideFlowLane[];
  steps?: GuideFlowStep[];
};

/** 状态机里的一个状态。 */
export type GuideMachineState = {
  id: string;
  label?: string;
  kind?: "initial" | "normal" | "terminal" | "error";
  note?: string;
};

/** 状态之间的一次迁移。 */
export type GuideMachineTransition = {
  from: string;
  to: string;
  event: string;
  guard?: string;
  note?: string;
};

/** 挂在某个模块下的局部状态机。 */
export type GuideStateMachine = {
  id: string;
  title?: string;
  entity?: string;
  summary?: string;
  evidence?: Evidence;
  moduleId?: string;
  viewId?: string;
  states?: GuideMachineState[];
  transitions?: GuideMachineTransition[];
  /** 写回时补上的挂载位置：manifest 节点 id 与视图 id。 */
  mountNodeIds?: string[];
  mountViewIds?: string[];
};

/** 行为视图的核对结论。 */
export type GuideBehaviorReport = {
  findings?: Array<{
    kind?: string;
    message?: string;
    hard?: boolean;
    flowId?: string;
    stepSeq?: number;
    stateMachineId?: string;
  }>;
  hardFindings?: number;
  observedMatch?: Array<{ flowId?: string; stepSeq?: number; match?: string }>;
};

export type GuideManifest = {
  schemaVersion?: string;
  generator?: string;
  evidencePolicy?: string;
  views?: GuideView[];
  nodes?: Record<string, GuideNode>;
  flows?: GuideFlow[];
  stateMachines?: GuideStateMachine[];
  behavior?: GuideBehaviorReport;
  diagnostics?: {
    cycles?: Array<{ id?: string; members?: string[]; evidence?: Evidence }>;
    reverseEdges?: Array<{ source?: string; target?: string; evidence?: Evidence }>;
    godModules?: Array<{ id?: string; inDegree?: number; threshold?: number; evidence?: Evidence }>;
    drift?: { undeclared?: number; missing?: number; forbidden?: number };
  };
  needsConfirmation?: string[];
};

export type Crumb = { id: string; label: string };

/**
 * 证据四层。`term` 是契约里的固定术语，界面上不改写；`glyph` 让证据不只靠颜色区分；
 * `likec4Color` 是画布上借用的 LikeC4 调色板名，用来给节点和边上色。
 */
export const EVIDENCE_TONES = ["observed", "declared", "inferred", "confirmed"] as const;
export type EvidenceTone = (typeof EVIDENCE_TONES)[number] | "unknown";

/** LikeC4 1.61.1 内置调色板名，用来把证据层映射到画布颜色。 */
export type Likec4Color = "blue" | "indigo" | "amber" | "green" | "gray";

export const EVIDENCE_META: Record<EvidenceTone, { term: string; glyph: string; likec4Color: Likec4Color }> =
  {
    observed: { term: "observed", glyph: "●", likec4Color: "blue" },
    declared: { term: "declared", glyph: "◆", likec4Color: "indigo" },
    inferred: { term: "inferred", glyph: "◌", likec4Color: "amber" },
    confirmed: { term: "confirmed", glyph: "✓", likec4Color: "green" },
    unknown: { term: "unknown", glyph: "?", likec4Color: "gray" },
  };

/**
 * 把 manifest 里的证据字符串收敛到四层之一。认不出来的值按 unknown 处理，
 * 不猜成 inferred，避免把没见过的级别伪装成 AI 推断。
 */
export function evidenceTone(evidence: Evidence | undefined): EvidenceTone {
  return EVIDENCE_TONES.find((tone) => tone === evidence) ?? "unknown";
}

/** 视图分组顺序。分组只影响导航顺序，不代表固定的缩放层级。 */
export const LAYER_ORDER = ["overview", "module", "subpackage", "story", "audit"] as const;

/**
 * 空 hash 时进入总览。有 index 用 index，否则用 overview，再否则用第一张视图。
 */
export function defaultViewId(views: GuideView[]): string {
  const index = views.find((view) => view.id === "index");
  if (index) return index.id;
  const overview = views.find((view) => view.layer === "overview" || view.id === "overview");
  if (overview) return overview.id;
  return views[0]?.id ?? "index";
}

/**
 * 读 location.hash。``#/overview`` 和 ``#overview`` 都接受，空 hash 返回空字符串。
 * 坏的百分号编码会让 ``decodeURIComponent`` 抛 ``URIError``，这里吞掉并当作没有 hash。
 */
export function readHash(): string {
  const raw = window.location.hash.replace(/^#/, "").replace(/^\//, "");
  const piece = raw.split(/[?#]/)[0] ?? "";
  try {
    return decodeURIComponent(piece).trim();
  } catch {
    return "";
  }
}

/**
 * hash 里的视图 id 必须出现在清单中。空 hash、坏 hash 和未知 id 都回到默认总览。
 */
export function resolveViewId(views: GuideView[], requested: string): string {
  if (requested && views.some((view) => view.id === requested)) return requested;
  return defaultViewId(views);
}

/**
 * 层级中文名。刻意不写 L0/L1/L2：包含树的深度随观察范围变化，不该在界面上暗示固定层级。
 */
export function layerLabel(layer: string | undefined): string {
  switch (layer) {
    case "overview":
      return "总览";
    case "module":
      return "模块";
    case "subpackage":
      return "子包";
    case "story":
      return "场景";
    case "audit":
      return "工程体检";
    default:
      return "视图";
  }
}

/** 按分组顺序排好视图，供视图索引使用。同一组内保持 manifest 原顺序。 */
export function groupViews(views: GuideView[]): Array<{ layer: string; label: string; views: GuideView[] }> {
  const buckets = new Map<string, GuideView[]>();
  for (const view of views) {
    const layer = view.layer ?? "module";
    const bucket = buckets.get(layer);
    if (bucket) bucket.push(view);
    else buckets.set(layer, [view]);
  }
  const ordered = LAYER_ORDER.filter((layer) => buckets.has(layer));
  const rest = [...buckets.keys()].filter(
    (layer) => !LAYER_ORDER.includes(layer as (typeof LAYER_ORDER)[number]),
  );
  return [...ordered, ...rest].map((layer) => ({
    layer,
    label: layerLabel(layer),
    views: buckets.get(layer) ?? [],
  }));
}

/**
 * 从总览走到当前视图的面包屑。当前项放在最后。
 */
export function crumbsFor(view: GuideView, views: GuideView[]): Crumb[] {
  const overview = views.find(
    (item) => item.layer === "overview" || item.id === "index" || item.id === "overview",
  );
  if (!overview || view.id === overview.id) {
    return [{ id: view.id, label: view.title || layerLabel(view.layer ?? "overview") }];
  }
  const crumbs: Crumb[] = [{ id: overview.id, label: "总览" }];
  if (view.layer === "subpackage") {
    const moduleId = view.id.replace(/^subpackage_/, "module_");
    const moduleView = views.find((item) => item.id === moduleId);
    if (moduleView) crumbs.push({ id: moduleView.id, label: moduleView.title || "模块" });
    crumbs.push({ id: view.id, label: view.title || "子包" });
    return crumbs;
  }
  crumbs.push({ id: view.id, label: view.title || layerLabel(view.layer) });
  return crumbs;
}

/**
 * 把图上的元素 id 对上 manifest 的 nodeIds。
 * ``application.orders`` 可以落到 ``module:orders``，取最长的一段，避免误配父节点。
 */
export function findManifestNodeId(nodeIds: string[], diagramId: string): string | undefined {
  const exact = nodeIds.find((id) => id === diagramId);
  if (exact) return exact;
  const ranked = nodeIds
    .map((id) => ({ id, body: manifestBody(id) }))
    .filter((item) => diagramId === item.body || diagramId.endsWith(`.${item.body}`))
    .sort((left, right) => right.body.length - left.body.length);
  return ranked[0]?.id;
}

/**
 * 反向匹配：把 ``module:orders`` 对上图上的 ``minishop.orders``。
 * 取最长后缀，避免 ``app:minishop`` 抢走 ``module:minishop.orders`` 的匹配。
 */
export function findDiagramNodeId(diagramIds: string[], manifestId: string): string | undefined {
  const body = manifestBody(manifestId);
  const ranked = diagramIds
    .filter((id) => id === body || id.endsWith(`.${body}`))
    .sort((left, right) => right.length - left.length);
  return ranked[0];
}

/** ``module:orders`` 的 ``orders``。没有前缀时原样返回。 */
export function manifestBody(manifestId: string): string {
  return manifestId.includes(":") ? manifestId.slice(manifestId.indexOf(":") + 1) : manifestId;
}

/**
 * 证据级别的短标签。未知级别原样显示。
 */
export function evidenceLabel(evidence: Evidence | undefined): string {
  return EVIDENCE_META[evidenceTone(evidence)].term;
}

/**
 * 工程体检视图：先找 layer=audit，再找 id 以 audit 或 eng_ 开头的视图。
 */
export function auditViewId(views: GuideView[]): string | undefined {
  const tagged = views.find((view) => view.layer === "audit");
  if (tagged) return tagged.id;
  return views.find((view) => view.id.startsWith("audit") || view.id.startsWith("eng_"))?.id;
}

/* ---------------- 业务流转与状态机 ---------------- */

/** 端点与代码事实的核对结论。 */
export const MATCH_MATCHED = "matched";
export const MATCH_CONCEPTUAL = "conceptual_only";
export const MATCH_MISSING = "missing_in_model";

/**
 * 核对结论的短标签。界面不直接显示 ``matched`` 这种机器词，
 * 只说「代码实证」还是「概念流转」——读者关心的是这条边有没有代码依据。
 */
export function matchLabel(match: string | undefined): string {
  switch (match) {
    case MATCH_MATCHED:
      return "代码实证";
    case MATCH_MISSING:
      return "模型脱节";
    case MATCH_CONCEPTUAL:
      return "概念流转";
    default:
      return "未核对";
  }
}

/** 核对结论对应的证据色调。概念流转用 inferred 的琥珀色，模型脱节用告警色。 */
export function matchTone(match: string | undefined): EvidenceTone {
  if (match === MATCH_MATCHED) return "observed";
  if (match === MATCH_MISSING) return "unknown";
  return "inferred";
}

/** 业务流转的分组顺序：它不是层级视图，只是另一种读法。 */
export const FLOW_GROUP_LABEL = "业务流转";

/**
 * 契约里有没有业务流转。没有这一段时，左侧导航不该出现空分组。
 */
export function hasFlows(manifest: GuideManifest): boolean {
  return (manifest.flows ?? []).length > 0;
}

/**
 * 某张视图上挂了哪些状态机。
 *
 * 挂载点有两条：``viewId`` 直接点名视图，或者 ``moduleId`` 指的模块出现在这张视图里。
 * 顶层总览不挂状态机：L0 保持极简，状态机只出现在 L1/L2 的模块视图上。
 */
export function stateMachinesForView(
  manifest: GuideManifest,
  viewId: string,
  viewLayer?: string,
): GuideStateMachine[] {
  const machines = manifest.stateMachines ?? [];
  if (viewLayer === "overview") return [];
  return machines.filter((machine) => {
    if (machine.viewId === viewId) return true;
    const mounted = machine.mountViewIds ?? [];
    if (mounted.includes(viewId)) return true;
    const nodes = machine.mountNodeIds ?? [];
    const view = (manifest.views ?? []).find((item) => item.id === viewId);
    const viewNodes = view?.nodeIds ?? [];
    return nodes.some((nodeId) => viewNodes.includes(nodeId));
  });
}

/**
 * 端点在泳道里的归属：一个端点要么直接点名泳道，要么是某条泳道的成员。
 */
export function laneOfEndpoint(flow: GuideFlow, endpoint: string): GuideFlowLane | undefined {
  const lanes = flow.lanes ?? [];
  const direct = lanes.find((lane) => lane.id === endpoint);
  if (direct) return direct;
  return lanes.find((lane) => (lane.members ?? []).includes(endpoint));
}

/**
 * 泳道的显示名。端点是模型元素时退回到元素本身，不编造名字。
 */
export function laneLabel(lane: GuideFlowLane | undefined, fallback: string): string {
  return lane?.label || lane?.id || fallback;
}

/**
 * 步骤的泳道 id。优先用作者写明的 ``laneFrom`` / ``laneTo``，
 * 没有就按端点落在哪条泳道推断。
 */
export function stepLaneId(
  flow: GuideFlow,
  step: GuideFlowStep,
  role: "from" | "to",
): string | undefined {
  const explicit = role === "from" ? step.laneFrom : step.laneTo;
  if (explicit) return explicit;
  const endpoint = role === "from" ? step.from : step.to;
  return laneOfEndpoint(flow, endpoint)?.id;
}
