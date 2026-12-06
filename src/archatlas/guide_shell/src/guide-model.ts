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

export type GuideManifest = {
  schemaVersion?: string;
  generator?: string;
  evidencePolicy?: string;
  views?: GuideView[];
  nodes?: Record<string, GuideNode>;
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
