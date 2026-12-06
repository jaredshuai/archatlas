import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { OnEdgeClick, OnInitialized, OnNodeClick } from "likec4/react";
import { ReactLikeC4 } from "@generated/likec4.generated.jsx";
import guideManifest from "@generated/guide-manifest.json";
import diagramCss from "./diagram.css?inline";
import { ViewIndex } from "./ViewIndex";
import {
  applyEvidenceColors,
  clearFocus,
  diagramNodeIds,
  focusEdge,
  focusNode,
  injectDiagramCss,
  type DiagramHandle,
} from "./diagram-theme";
import {
  EVIDENCE_META,
  EVIDENCE_TONES,
  auditViewId,
  crumbsFor,
  evidenceTone,
  findDiagramNodeId,
  findManifestNodeId,
  layerLabel,
  readHash,
  resolveViewId,
  type Evidence,
  type GuideEdge,
  type GuideManifest,
  type GuideNode,
  type GuideView,
} from "./guide-model";

const manifest = guideManifest as GuideManifest;

type SelectedEdge = {
  diagramId: string;
  source: string | undefined;
  target: string | undefined;
  evidence: Evidence | undefined;
  kind: string | undefined;
};

/** 证据四层的一句话说明。术语本身是契约固定的，这里只解释它指什么。 */
const EVIDENCE_GLOSS: Record<string, string> = {
  observed: "静态代码里能核验的事实",
  declared: "模型或文档里的设计声明",
  inferred: "AI 归纳的草稿，还没经过人审",
  confirmed: "人工确认并锁死的结论",
};

/**
 * 左图右旁白的薄导览壳。状态只放在内存里，当前视图同步到 hash，双击 HTML 即可打开。
 */
export function App() {
  const views = manifest.views ?? [];
  const nodes = manifest.nodes ?? {};
  const initial = resolveViewId(views, readHash());
  const [viewId, setViewId] = useState(initial);
  const [nav, setNav] = useState<{ items: string[]; at: number }>({ items: [initial], at: 0 });
  const [mode, setMode] = useState<"human" | "audit">("human");
  const [theme, setTheme] = useState<"light" | "dark">("light");
  const [panelOpen, setPanelOpen] = useState(true);
  const [indexOpen, setIndexOpen] = useState(false);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [selectedEdge, setSelectedEdge] = useState<SelectedEdge | null>(null);
  const [handle, setHandle] = useState<DiagramHandle | null>(null);
  const [diagramName, setDiagramName] = useState("");
  const canvasRef = useRef<HTMLElement | null>(null);

  const view = useMemo(() => views.find((item) => item.id === viewId), [views, viewId]);
  const nodeIds = view?.nodeIds ?? [];
  const viewEdges = view?.edges ?? [];
  const crumbs = useMemo(() => (view ? crumbsFor(view, views) : []), [view, views]);
  const auditId = auditViewId(views);
  const systemName = useMemo(() => readSystemName(nodes) || diagramName || "导览", [nodes, diagramName]);

  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    document.title = `${systemName} · ArchAtlas`;
  }, [theme, systemName]);

  useEffect(() => {
    const onHash = () => {
      openView(resolveViewId(views, readHash()));
    };
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
    // openView 每次渲染都是新函数，这里只关心 hash 变化本身。
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    if (readHash() !== viewId) {
      window.location.hash = viewId;
    }
  }, [viewId]);

  /**
   * 切到另一张视图，并清掉上一张图上的选中项。重复点当前视图不入栈。
   */
  function openView(next: string) {
    setSelectedId(null);
    setSelectedEdge(null);
    setIndexOpen(false);
    setViewId(next);
    setNav((prev) => {
      if (prev.items[prev.at] === next) return prev;
      const items = [...prev.items.slice(0, prev.at + 1), next];
      return { items, at: items.length - 1 };
    });
  }

  /** 沿访问历史前进或后退。 */
  function step(delta: number) {
    const at = nav.at + delta;
    if (at < 0 || at >= nav.items.length) return;
    setNav({ ...nav, at });
    setViewId(nav.items[at]);
    setSelectedId(null);
    setSelectedEdge(null);
  }

  /** 把图纸样式写进 LikeC4 的 shadow root。shadow root 被重建时由 observer 补写。 */
  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const apply = () => injectDiagramCss(canvas.querySelector(".likec4-view"), diagramCss);
    apply();
    const observer = new MutationObserver(apply);
    observer.observe(canvas, { childList: true, subtree: true });
    return () => observer.disconnect();
  }, [viewId, theme, panelOpen]);

  /** 换视图后把证据级别刷到节点和边上。图的内部状态可能晚一帧才稳定，所以补一次延时重试。 */
  useEffect(() => {
    if (!handle) return;
    const run = () => applyEvidenceColors(handle, nodeIds, nodes, viewEdges);
    run();
    const timer = window.setTimeout(run, 140);
    setDiagramName(rootNodeTitle(handle));
    return () => window.clearTimeout(timer);
  }, [handle, viewId, nodeIds, nodes, viewEdges]);

  /**
   * 从旁白栏点一个节点：选中并高亮，不移动镜头。
   * `centerViewportOnNode` 会把缩放直接拉到 100%，点一次卡片就丢掉整张总图的心智地图，
   * 所以这里只高亮；需要放大时用图上双击或左下角的适应画布控件。
   */
  const selectFromPanel = useCallback(
    (manifestId: string) => {
      setSelectedEdge(null);
      setSelectedId(manifestId);
      focusNode(handle, findDiagramNodeId(diagramNodeIds(handle), manifestId));
    },
    [handle],
  );

  const hoverFromPanel = useCallback(
    (manifestId: string | null) => {
      if (!manifestId) {
        clearFocus(handle);
        return;
      }
      focusNode(handle, findDiagramNodeId(diagramNodeIds(handle), manifestId));
    },
    [handle],
  );

  const onNodeClick: OnNodeClick = (node) => {
    setSelectedEdge(null);
    setSelectedId(findManifestNodeId(nodeIds, node.id) ?? null);
    setPanelOpen(true);
    focusNode(handle, node.id);
  };

  const onEdgeClick: OnEdgeClick = (edge) => {
    const source = findManifestNodeId(nodeIds, edge.source);
    const target = findManifestNodeId(nodeIds, edge.target);
    const matched = viewEdges.find((item) => item.source === source && item.target === target);
    setSelectedId(null);
    setSelectedEdge({
      diagramId: edge.id,
      source,
      target,
      evidence: matched?.evidence,
      kind: matched?.kind,
    });
    setPanelOpen(true);
    focusEdge(handle, edge.id);
  };

  return (
    <div className="shell">
      <header className="topbar">
        <div className="topbar-left">
          <div className="brand">
            <span className="brand-mark">ArchAtlas</span>
            <span className="brand-name">{systemName}</span>
          </div>
          <nav className="crumbs" aria-label="层级路径">
            {crumbs.map((crumb, index) => (
              <span key={`${crumb.id}-${crumb.label}`}>
                {index > 0 ? <span className="crumb-sep">/</span> : null}
                {index === crumbs.length - 1 ? (
                  <span className="crumb-current">{crumb.label}</span>
                ) : (
                  <button type="button" onClick={() => openView(crumb.id)}>
                    {crumb.label}
                  </button>
                )}
              </span>
            ))}
          </nav>
          <div className="history">
            <button
              type="button"
              className="icon-button"
              onClick={() => step(-1)}
              disabled={nav.at === 0}
              aria-label="后退"
            >
              ◀
            </button>
            <button
              type="button"
              className="icon-button"
              onClick={() => step(1)}
              disabled={nav.at >= nav.items.length - 1}
              aria-label="前进"
            >
              ▶
            </button>
          </div>
        </div>
        <div className="topbar-right">
          <button
            type="button"
            className="pill"
            aria-expanded={indexOpen}
            onClick={() => setIndexOpen((open) => !open)}
          >
            视图索引
          </button>
          <div className="modes" role="group" aria-label="旁白模式">
            <button type="button" aria-pressed={mode === "human"} onClick={() => setMode("human")}>
              人话模式
            </button>
            <button type="button" aria-pressed={mode === "audit"} onClick={() => setMode("audit")}>
              工程体检
            </button>
          </div>
          <button
            type="button"
            className="pill"
            onClick={() => setTheme(theme === "light" ? "dark" : "light")}
          >
            {theme === "light" ? "深色" : "浅色"}
          </button>
          <button type="button" className="pill" onClick={() => setPanelOpen((open) => !open)}>
            {panelOpen ? "收起旁白" : "打开旁白"}
          </button>
        </div>
      </header>
      <div className="workspace">
        <main className="canvas" ref={canvasRef}>
          <ReactLikeC4
            viewId={viewId}
            injectFontCss={false}
            pannable
            zoomable
            keepAspectRatio={false}
            showNavigationButtons={false}
            nodesSelectable
            enableSearch
            enableFocusMode
            enableRelationshipDetails
            enableDynamicViewWalkthrough
            fitViewPadding={{ x: 32, y: 32 }}
            colorScheme={theme}
            background="transparent"
            style={{ width: "100%", height: "100%" }}
            onInitialized={setHandle as OnInitialized}
            onNavigateTo={(next) => {
              if (next) openView(next);
            }}
            onNodeClick={onNodeClick}
            onEdgeClick={onEdgeClick}
            onCanvasClick={() => {
              setSelectedId(null);
              setSelectedEdge(null);
              clearFocus(handle);
            }}
          />
          <div className="veil" key={viewId} />
          {indexOpen ? (
            <ViewIndex
              views={views}
              currentId={viewId}
              onOpen={openView}
              onClose={() => setIndexOpen(false)}
            />
          ) : null}
        </main>
        {panelOpen ? (
          <aside className="panel">
            {mode === "human" ? (
              <HumanPanel
                view={view}
                views={views}
                nodes={nodes}
                nodeIds={nodeIds}
                viewEdges={viewEdges}
                selectedId={selectedId}
                selectedEdge={selectedEdge}
                onSelect={selectFromPanel}
                onHover={hoverFromPanel}
                onOpen={openView}
                pendingCount={(manifest.needsConfirmation ?? []).length}
                onOpenAudit={() => {
                  if (!auditId) return;
                  setMode("audit");
                  openView(auditId);
                }}
              />
            ) : (
              <AuditPanel
                manifest={manifest}
                auditId={auditId}
                onOpen={(id) => {
                  setMode("human");
                  openView(id);
                }}
              />
            )}
          </aside>
        ) : null}
      </div>
    </div>
  );
}

/**
 * 人话旁白：一句导读、密度徽章、节点职责卡片和下一步。
 */
function HumanPanel({
  view,
  views,
  nodes,
  nodeIds,
  viewEdges,
  selectedId,
  selectedEdge,
  onSelect,
  onHover,
  onOpen,
  pendingCount,
  onOpenAudit,
}: {
  view: GuideView | undefined;
  views: GuideView[];
  nodes: Record<string, GuideNode>;
  nodeIds: string[];
  viewEdges: GuideEdge[];
  selectedId: string | null;
  selectedEdge: SelectedEdge | null;
  onSelect: (id: string) => void;
  onHover: (id: string | null) => void;
  onOpen: (id: string) => void;
  pendingCount: number;
  onOpenAudit: () => void;
}) {
  if (!view) {
    return (
      <div className="panel-body">
        <h3>这张视图没有旁白</h3>
        <p className="muted">图已经按当前 viewId 打开，但 manifest 里没有同名条目。</p>
      </div>
    );
  }
  const budget = view.nodeBudget;
  const count = budget?.actualNodes ?? nodeIds.length;
  const selected = selectedId ? nodes[selectedId] : undefined;
  return (
    <>
      <header className="panel-head">
        <p className="kicker">{layerLabel(view.layer)}</p>
        <h2>{view.title || view.id}</h2>
        <p className="narration">{view.narration || "还没有一句话导读。"}</p>
        <div className="badges">
          <span className={budget?.passed === false ? "badge warn" : "badge"}>{count} 个节点</span>
          {typeof budget?.actualEdges === "number" ? (
            <span className={budget?.passed === false ? "badge warn" : "badge"}>
              {budget.actualEdges} 条边
            </span>
          ) : null}
          <EvidenceBadge evidence={view.narrationEvidence} />
          {budget?.passed === false ? <span className="badge warn">超过密度上限</span> : null}
          {pendingCount > 0 ? (
            <button type="button" className="badge warn badge-chip" onClick={onOpenAudit}>
              {pendingCount} 项待确认
            </button>
          ) : null}
        </div>
      </header>
      <div className="panel-body" onMouseLeave={() => onHover(null)}>
        {selectedEdge ? <EdgeDetail edge={selectedEdge} nodes={nodes} /> : null}
        {selected ? <NodeDetail node={selected} /> : null}

        <h3>这一屏里的节点</h3>
        {nodeIds.length === 0 ? (
          <p className="muted">
            manifest 没有给这张视图写 nodeIds，所以这里列不出卡片。点左边的图仍然可以换视图；
            要补全这一栏，需要让模型旁边带一份 guide-manifest.json。
          </p>
        ) : (
          <ul className="cards">
            {nodeIds.map((id) => {
              const node = nodes[id];
              const tone = evidenceTone(node?.evidence);
              return (
                <li key={id}>
                  <button
                    type="button"
                    className={id === selectedId ? "card selected" : "card"}
                    data-ev={tone}
                    onClick={() => onSelect(id)}
                    onMouseEnter={() => onHover(id)}
                  >
                    <span className="card-head">
                      <span className="card-title">{node?.displayName || id}</span>
                      <EvidenceBadge evidence={node?.evidence} />
                    </span>
                    <span className="card-body">{node?.responsibility || "待填写职责。"}</span>
                  </button>
                </li>
              );
            })}
          </ul>
        )}

        <h3>这一屏里的连线</h3>
        {viewEdges.length === 0 ? (
          <p className="muted">manifest 没有给这张视图写 edges。点图上的连线仍然会高亮，但读不到证据级别。</p>
        ) : (
          <ul className="cards">
            {viewEdges.map((edge) => (
              <li key={`${edge.source}->${edge.target}`}>
                <span className="card" data-ev={evidenceTone(edge.evidence)}>
                  <span className="card-head">
                    <span className="card-title">
                      {nodes[edge.source]?.displayName || edge.source} →{" "}
                      {nodes[edge.target]?.displayName || edge.target}
                    </span>
                    <EvidenceBadge evidence={edge.evidence} />
                  </span>
                  <span className="card-body">
                    {edge.kind ? `关系类型 ${edge.kind}` : "没有写关系类型。"}
                  </span>
                </span>
              </li>
            ))}
          </ul>
        )}

        <h3>下一步</h3>
        <div className="next">
          {(view.recommendedNext ?? []).length === 0 ? (
            <p className="muted">这张视图没有推荐下一步。用顶栏的「视图索引」可以看全部视图。</p>
          ) : (
            (view.recommendedNext ?? []).map((item) => {
              const target = views.find((candidate) => candidate.id === item.viewId);
              return (
                <button key={item.viewId} type="button" onClick={() => onOpen(item.viewId)}>
                  <span className="next-layer">{layerLabel(target?.layer)}</span>
                  {item.label}
                </button>
              );
            })
          )}
        </div>

        <h3>证据四层怎么读</h3>
        <ul className="legend">
          {EVIDENCE_TONES.map((tone) => (
            <li key={tone}>
              <EvidenceBadge evidence={tone} />
              <span>{EVIDENCE_GLOSS[tone]}</span>
            </li>
          ))}
        </ul>
      </div>
    </>
  );
}

/** 选中节点的详情：职责句子、证据级别和源码路径数量。 */
function NodeDetail({ node }: { node: GuideNode }) {
  return (
    <article className="detail">
      <h4>{node.displayName || node.id}</h4>
      <p>{node.responsibility || "没有职责句子。"}</p>
      <div className="detail-foot">
        <EvidenceBadge evidence={node.evidence} />
        {node.sourceEvidence ? <EvidenceBadge evidence={node.sourceEvidence} /> : null}
        {node.sourcePaths?.length ? <p className="paths">{node.sourcePaths.length} 个源码路径</p> : null}
      </div>
    </article>
  );
}

/** 选中连线的详情。它是 US-3「点一条连接看依据」的落点。 */
function EdgeDetail({ edge, nodes }: { edge: SelectedEdge; nodes: Record<string, GuideNode> }) {
  const source = edge.source ? nodes[edge.source]?.displayName || edge.source : "未知起点";
  const target = edge.target ? nodes[edge.target]?.displayName || edge.target : "未知终点";
  return (
    <article className="detail">
      <h4>
        {source} → {target}
      </h4>
      <p>{edge.kind ? `关系类型 ${edge.kind}` : "manifest 没有给这条边写 kind。"}</p>
      <div className="detail-foot">
        <EvidenceBadge evidence={edge.evidence} />
      </div>
    </article>
  );
}

/**
 * 工程体检：环、反向边、高扇入和漂移计数，并可以跳到体检视图。
 */
function AuditPanel({
  manifest,
  auditId,
  onOpen,
}: {
  manifest: GuideManifest;
  auditId: string | undefined;
  onOpen: (id: string) => void;
}) {
  const diagnostics = manifest.diagnostics ?? {};
  const drift = diagnostics.drift ?? {};
  return (
    <>
      <header className="panel-head">
        <p className="kicker">工程体检</p>
        <h2>循环、高扇入和漂移</h2>
        <p className="narration">这些数字来自 guide-manifest 的 diagnostics，不往总图上加边。</p>
      </header>
      <div className="panel-body">
        <div className="meters">
          <Meter label="undeclared" value={drift.undeclared ?? 0} />
          <Meter label="missing" value={drift.missing ?? 0} />
          <Meter label="forbidden" value={drift.forbidden ?? 0} />
        </div>
        {auditId ? (
          <button type="button" className="jump" onClick={() => onOpen(auditId)}>
            打开工程体检视图
          </button>
        ) : null}
        <h3>循环依赖</h3>
        <PlainList
          empty="没有强连通环。"
          items={(diagnostics.cycles ?? []).map((cycle) => ({
            key: cycle.id || (cycle.members ?? []).join("-"),
            text: (cycle.members ?? []).join(" → ") || cycle.id || "环",
            evidence: cycle.evidence,
          }))}
        />
        <h3>反向边</h3>
        <PlainList
          empty="没有反向边。"
          items={(diagnostics.reverseEdges ?? []).map((edge) => ({
            key: `${edge.source}->${edge.target}`,
            text: `${edge.source} → ${edge.target}`,
            evidence: edge.evidence,
          }))}
        />
        <h3>高扇入</h3>
        <PlainList
          empty="没有超过阈值的模块。"
          items={(diagnostics.godModules ?? []).map((item) => ({
            key: item.id || "god",
            text: `${item.id} 入度 ${item.inDegree ?? "?"}（阈值 ${item.threshold ?? "?"}）`,
            evidence: item.evidence,
          }))}
        />
        {(manifest.needsConfirmation ?? []).length > 0 ? (
          <>
            <h3>待确认</h3>
            <ul className="notes">
              {manifest.needsConfirmation?.map((note) => (
                <li key={note}>{note}</li>
              ))}
            </ul>
          </>
        ) : null}
      </div>
    </>
  );
}

/** 一个漂移计数。 */
function Meter({ label, value }: { label: string; value: number }) {
  return (
    <div className={value > 0 ? "meter hot" : "meter"}>
      <span>{label}</span>
      <strong>{value}</strong>
    </div>
  );
}

/** 诊断清单。没有条目时写一句空状态。 */
function PlainList({
  items,
  empty,
}: {
  items: Array<{ key: string; text: string; evidence?: string }>;
  empty: string;
}) {
  if (items.length === 0) return <p className="muted">{empty}</p>;
  return (
    <ul className="diag">
      {items.map((item) => (
        <li key={item.key}>
          <span>{item.text}</span>
          {item.evidence ? <EvidenceBadge evidence={item.evidence} /> : null}
        </li>
      ))}
    </ul>
  );
}

/** 证据徽章：固定术语 + 字形，颜色只是辅助。 */
function EvidenceBadge({ evidence }: { evidence: Evidence | undefined }) {
  const tone = evidenceTone(evidence);
  const meta = EVIDENCE_META[tone];
  return (
    <span className="ev" data-ev={tone}>
      <i className="ev-glyph" aria-hidden="true">
        {meta.glyph}
      </i>
      {meta.term}
    </span>
  );
}

/**
 * 应用容器的显示名。manifest 用 ``app:`` 前缀标它。
 */
function readSystemName(nodes: Record<string, GuideNode>): string {
  const app = Object.values(nodes).find((node) => node.id.startsWith("app:"));
  return app?.displayName || "";
}

/**
 * manifest 没写应用容器时，从图上最外层容器节点取标题。
 * 没有 guide-manifest.json 的模型也能拿到系统名。
 */
function rootNodeTitle(handle: DiagramHandle): string {
  const root = handle.xyflow.getNodes().find((node) => node.type === "compound-element");
  const data = root?.data as { title?: string } | undefined;
  return data?.title ?? "";
}
