import { useEffect, useMemo, useState } from "react";
import { ReactLikeC4 } from "@generated/likec4.generated.jsx";
import guideManifest from "@generated/guide-manifest.json";
import {
  auditViewId,
  crumbsFor,
  defaultViewId,
  evidenceLabel,
  findManifestNodeId,
  layerLabel,
  readHash,
  type GuideManifest,
  type GuideNode,
  type GuideView,
} from "./guide-model";

const manifest = guideManifest as GuideManifest;

/**
 * 左图右旁白的薄导览壳。状态只放在内存里，当前视图同步到 hash，双击 HTML 即可打开。
 */
export function App() {
  const views = manifest.views ?? [];
  const nodes = manifest.nodes ?? {};
  const initial = readHash() || defaultViewId(views);
  const [viewId, setViewId] = useState(initial);
  const [mode, setMode] = useState<"human" | "audit">("human");
  const [theme, setTheme] = useState<"light" | "dark">("light");
  const [panelOpen, setPanelOpen] = useState(true);
  const [selectedId, setSelectedId] = useState<string | null>(null);

  const view = useMemo(() => views.find((item) => item.id === viewId), [views, viewId]);
  const systemName = useMemo(() => readSystemName(nodes), [nodes]);
  const crumbs = useMemo(() => (view ? crumbsFor(view, views) : []), [view, views]);
  const nodeIds = view?.nodeIds ?? [];
  const auditId = auditViewId(views);

  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    document.title = systemName ? `${systemName} · ArchAtlas` : "ArchAtlas 导览";
  }, [theme, systemName]);

  useEffect(() => {
    const onHash = () => {
      const next = readHash();
      if (next) setViewId(next);
    };
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, []);

  useEffect(() => {
    if (readHash() !== viewId) {
      window.location.hash = viewId;
    }
  }, [viewId]);

  /**
   * 切到另一张视图，并清掉上一张图上的选中节点。
   */
  function openView(next: string) {
    setSelectedId(null);
    setViewId(next);
  }

  return (
    <div className="shell">
      <header className="topbar">
        <div className="brand">
          <span className="brand-mark">ArchAtlas</span>
          <strong>{systemName || "导览"}</strong>
        </div>
        <nav className="crumbs" aria-label="层级">
          {crumbs.map((crumb, index) => (
            <span key={`${crumb.id}-${crumb.label}`}>
              {index > 0 ? <span className="crumb-sep">/</span> : null}
              {index === crumbs.length - 1 ? (
                <span>{crumb.label}</span>
              ) : (
                <button type="button" onClick={() => openView(crumb.id)}>
                  {crumb.label}
                </button>
              )}
            </span>
          ))}
        </nav>
        <label className="switcher">
          <span className="sr">视图</span>
          <select value={viewId} onChange={(event) => openView(event.target.value)}>
            {views.map((item) => (
              <option key={item.id} value={item.id}>
                {layerLabel(item.layer)} · {item.title || item.id}
              </option>
            ))}
          </select>
        </label>
        <div className="modes" role="group" aria-label="旁白模式">
          <button type="button" aria-pressed={mode === "human"} onClick={() => setMode("human")}>
            人话模式
          </button>
          <button type="button" aria-pressed={mode === "audit"} onClick={() => setMode("audit")}>
            工程体检模式
          </button>
        </div>
        <button
          type="button"
          className="ghost"
          onClick={() => setTheme(theme === "light" ? "dark" : "light")}
        >
          {theme === "light" ? "深色" : "浅色"}
        </button>
        <button type="button" className="ghost" onClick={() => setPanelOpen((open) => !open)}>
          {panelOpen ? "收起旁白" : "打开旁白"}
        </button>
      </header>
      <div className="workspace">
        <main className="canvas">
          <ReactLikeC4
            viewId={viewId}
            injectFontCss={false}
            pannable
            zoomable
            keepAspectRatio={false}
            showNavigationButtons
            enableSearch={false}
            enableDynamicViewWalkthrough
            colorScheme={theme}
            background="dots"
            style={{ width: "100%", height: "100%" }}
            onNavigateTo={(next) => {
              if (next) openView(next);
            }}
            onNodeClick={(node) => {
              const matched = findManifestNodeId(nodeIds, node.id);
              setSelectedId(matched ?? node.id);
              setPanelOpen(true);
            }}
          />
        </main>
        {panelOpen ? (
          <aside className="panel">
            {mode === "human" ? (
              <HumanPanel
                view={view}
                nodes={nodes}
                nodeIds={nodeIds}
                selectedId={selectedId}
                onSelect={setSelectedId}
                onOpen={openView}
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
  nodes,
  nodeIds,
  selectedId,
  onSelect,
  onOpen,
}: {
  view: GuideView | undefined;
  nodes: Record<string, GuideNode>;
  nodeIds: string[];
  selectedId: string | null;
  onSelect: (id: string) => void;
  onOpen: (id: string) => void;
}) {
  if (!view) {
    return (
      <section>
        <h2>这张视图没有旁白</h2>
        <p>图已经按当前 viewId 打开。manifest 里没有同名条目。</p>
      </section>
    );
  }
  const budget = view.nodeBudget;
  const count = budget?.actualNodes ?? nodeIds.length;
  const selected = selectedId ? nodes[selectedId] : undefined;
  return (
    <section>
      <p className="kicker">{layerLabel(view.layer)}</p>
      <h2>{view.title || view.id}</h2>
      <p className="narration">{view.narration || "还没有一句话导读。"}</p>
      <div className="badges">
        <span className={budget?.passed === false ? "badge warn" : "badge"}>{count} 个节点</span>
        {typeof budget?.actualEdges === "number" ? (
          <span className="badge">{budget.actualEdges} 条边</span>
        ) : null}
        <span className={`badge evidence-${view.narrationEvidence || "inferred"}`}>
          {evidenceLabel(view.narrationEvidence)}
        </span>
        {budget?.passed === false ? <span className="badge warn">超过密度上限</span> : null}
      </div>
      {selected ? (
        <article className="detail">
          <h3>{selected.displayName || selected.id}</h3>
          <p>{selected.responsibility || "没有职责句子。"}</p>
          <span className={`badge evidence-${selected.evidence || "inferred"}`}>
            {evidenceLabel(selected.evidence)}
          </span>
          {selected.sourcePaths?.length ? (
            <p className="paths">{selected.sourcePaths.length} 个源码路径</p>
          ) : null}
        </article>
      ) : null}
      <h3>这一屏里的节点</h3>
      {nodeIds.length === 0 ? <p className="muted">没有 nodeIds。点左边的图仍然可以换视图。</p> : null}
      <ul className="cards">
        {nodeIds.map((id) => {
          const node = nodes[id];
          return (
            <li key={id}>
              <button
                type="button"
                className={id === selectedId ? "card selected" : "card"}
                onClick={() => onSelect(id)}
              >
                <span className="card-title">{node?.displayName || id}</span>
                <span className="card-body">{node?.responsibility || "待填写职责。"}</span>
                <span className={`badge evidence-${node?.evidence || "inferred"}`}>
                  {evidenceLabel(node?.evidence)}
                </span>
              </button>
            </li>
          );
        })}
      </ul>
      <h3>下一步</h3>
      <div className="next">
        {(view.recommendedNext ?? []).map((item) => (
          <button key={item.viewId} type="button" onClick={() => onOpen(item.viewId)}>
            {item.label}
          </button>
        ))}
      </div>
    </section>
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
    <section>
      <p className="kicker">工程体检</p>
      <h2>循环、高扇入和漂移</h2>
      <p className="narration">这些数字来自 guide-manifest 的 diagnostics，不往总图上加边。</p>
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
    </section>
  );
}

/**
 * 一个漂移计数。
 */
function Meter({ label, value }: { label: string; value: number }) {
  return (
    <div className={value > 0 ? "meter hot" : "meter"}>
      <span>{label}</span>
      <strong>{value}</strong>
    </div>
  );
}

/**
 * 诊断清单。没有条目时写一句空状态。
 */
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
          {item.evidence ? (
            <span className={`badge evidence-${item.evidence}`}>{evidenceLabel(item.evidence)}</span>
          ) : null}
        </li>
      ))}
    </ul>
  );
}

/**
 * 应用容器的显示名。manifest 用 ``app:`` 前缀标它。
 */
function readSystemName(nodes: Record<string, GuideNode>): string {
  const app = Object.values(nodes).find((node) => node.id.startsWith("app:"));
  return app?.displayName || "";
}
