/** guide-manifest.json 里薄壳实际读取的字段。缺字段时按空集合处理。 */

export type Evidence = "observed" | "inferred" | "confirmed" | string;

export type GuideView = {
  id: string;
  title?: string;
  layer?: string;
  narration?: string;
  narrationEvidence?: Evidence;
  nodeIds?: string[];
  nodeBudget?: {
    passed?: boolean;
    actualNodes?: number;
    maxNodes?: number | null;
    actualEdges?: number;
  };
  recommendedNext?: Array<{ viewId: string; label: string }>;
};

export type GuideNode = {
  id: string;
  displayName?: string;
  responsibility?: string;
  evidence?: Evidence;
  sourcePaths?: string[];
};

export type GuideManifest = {
  schemaVersion?: string;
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
 */
export function readHash(): string {
  const raw = window.location.hash.replace(/^#/, "").replace(/^\//, "");
  const id = decodeURIComponent(raw.split(/[?#]/)[0] ?? "").trim();
  return id;
}

/**
 * 层级中文名，用在面包屑和徽章上。
 */
export function layerLabel(layer: string | undefined): string {
  switch (layer) {
    case "overview":
      return "L0 总览";
    case "module":
      return "L1 模块";
    case "subpackage":
      return "L2 子包";
    case "story":
      return "场景故事";
    case "audit":
      return "工程体检";
    default:
      return "视图";
  }
}

/**
 * 从总览走到当前视图的面包屑。当前项放在最后。
 */
export function crumbsFor(view: GuideView, views: GuideView[]): Crumb[] {
  const overview = views.find(
    (item) => item.layer === "overview" || item.id === "index" || item.id === "overview",
  );
  if (!overview || view.id === overview.id) {
    return [{ id: view.id, label: layerLabel(view.layer ?? "overview") }];
  }
  const crumbs: Crumb[] = [{ id: overview.id, label: "L0 总览" }];
  if (view.layer === "subpackage") {
    const moduleId = view.id.replace(/^subpackage_/, "module_");
    const moduleView = views.find((item) => item.id === moduleId);
    crumbs.push({ id: moduleView?.id ?? view.id, label: "L1 模块" });
    crumbs.push({ id: view.id, label: "L2 子包" });
    return crumbs;
  }
  crumbs.push({ id: view.id, label: layerLabel(view.layer) });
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
    .map((id) => ({ id, body: id.includes(":") ? id.slice(id.indexOf(":") + 1) : id }))
    .filter((item) => diagramId === item.body || diagramId.endsWith(`.${item.body}`))
    .sort((left, right) => right.body.length - left.body.length);
  return ranked[0]?.id;
}

/**
 * 证据级别的短标签。未知级别原样显示。
 */
export function evidenceLabel(evidence: Evidence | undefined): string {
  if (evidence === "observed") return "observed";
  if (evidence === "inferred") return "inferred";
  if (evidence === "confirmed") return "confirmed";
  return evidence || "unknown";
}

/**
 * 工程体检视图：先找 layer=audit，再找 id 以 audit 或 eng_ 开头的视图。
 */
export function auditViewId(views: GuideView[]): string | undefined {
  const tagged = views.find((view) => view.layer === "audit");
  if (tagged) return tagged.id;
  return views.find((view) => view.id.startsWith("audit") || view.id.startsWith("eng_"))?.id;
}
