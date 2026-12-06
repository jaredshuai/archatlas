import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { OnEdgeClick, OnInitialized, OnNodeClick } from "likec4/react";
import { ReactLikeC4 } from "@generated/likec4.generated.jsx";
import guideManifest from "@generated/guide-manifest.json";
import diagramCss from "./diagram.css?inline";
import { FlowRail } from "./FlowRail";
import { SequenceDiagram } from "./SequenceDiagram";
import { StateMachineWidget, type StateMachineSelection } from "./StateMachineWidget";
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
  matchLabel,
  matchTone,
  readHash,
  resolveViewId,
  stateMachinesForView,
  type Evidence,
  type GuideEdge,
  type GuideFlow,
  type GuideFlowStep,
  type GuideManifest,
  type GuideNode,
  type GuideStateMachine,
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
 * 业务流转的双态读法：同一份步骤数据，要么走拓扑步进，要么走时序泳道。
 * 两个读法共用步骤序号，所以切换时读到的还是同一步。
 */
type FlowMode = "topology" | "sequence";

/**
 * 左图右旁白的薄导览壳。状态只放在内存里，当前视图同步到 hash，双击 HTML 即可打开。
 */
export function App() {
  const views = manifest.views ?? [];
  const nodes = manifest.nodes ?? {};
  const flows = manifest.flows ?? [];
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
  // 程序自己写入 hash 时记下目标视图：随后触发的 hashchange 不该被当成一次外部导航。
  const selfHashRef = useRef<string | null>(null);

  // 业务流转状态：当前读哪条流转、用哪种读法、走到第几步。
  const [flowId, setFlowId] = useState<string | null>(null);
  const [flowMode, setFlowMode] = useState<FlowMode>("topology");
  const [flowStep, setFlowStep] = useState<number | null>(null);
  const [machineSelection, setMachineSelection] = useState<StateMachineSelection | null>(null);
  const [panelTab, setPanelTab] = useState<"guide" | "machine">("guide");

  const view = useMemo(() => views.find((item) => item.id === viewId), [views, viewId]);
  const nodeIds = view?.nodeIds ?? [];
  const viewEdges = view?.edges ?? [];
  const crumbs = useMemo(() => (view ? crumbsFor(view, views) : []), [view, views]);
  const auditId = auditViewId(views);
  const systemName = useMemo(() => readSystemName(nodes) || diagramName || "导览", [nodes, diagramName]);

  const activeFlow = useMemo(
    () => flows.find((flow) => flow.id === flowId) ?? null,
    [flows, flowId],
  );
  const activeSteps = useMemo(
    () => [...(activeFlow?.steps ?? [])].sort((left, right) => left.seq - right.seq),
    [activeFlow],
  );
  const activeStep = useMemo(
    () => activeSteps.find((step) => step.seq === flowStep) ?? null,
    [activeSteps, flowStep],
  );
  const mountedMachines = useMemo(
    () => stateMachinesForView(manifest, viewId, view?.layer),
    [manifest, viewId, view?.layer],
  );

  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    document.title = `${systemName} · ArchAtlas`;
  }, [theme, systemName]);

  useEffect(() => {
    const onHash = () => {
      const resolved = resolveViewId(views, readHash());
      const self = selfHashRef.current === resolved;
      selfHashRef.current = null;
      // 只有外部 hash 变化才算一次导航；我们自己同步的 hash 继续留在流转读法里。
      openView(resolved, { keepFlow: self });
    };
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
    // openView 每次渲染都是新函数，这里只关心 hash 变化本身。
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    if (readHash() !== viewId) {
      selfHashRef.current = viewId;
      window.location.hash = viewId;
    }
  }, [viewId]);

  /**
   * 切到另一张视图，并清掉上一张图上的选中项。重复点当前视图不入栈。
   *
   * 普通导航会退出业务流转读法；只有 ``openFlow`` 自己切到关联视图时保留它。
   */
  function openView(next: string, options: { keepFlow?: boolean } = {}) {
    setSelectedId(null);
    setSelectedEdge(null);
    setIndexOpen(false);
    setMachineSelection(null);
    setPanelTab("guide");
    if (!options.keepFlow) {
      setFlowId(null);
      setFlowStep(null);
    }
    setViewId(next);
    setNav((prev) => {
      if (prev.items[prev.at] === next) return prev;
      const items = [...prev.items.slice(0, prev.at + 1), next];
      return { items, at: items.length - 1 };
    });
  }

  /**
   * 打开一条业务流转。拓扑步进读法需要一张可用的拓扑视图：
   * 作者写了 ``viewId`` 就用它，没写就退回当前视图。
   */
  function openFlow(nextFlowId: string) {
    const flow = flows.find((item) => item.id === nextFlowId);
    if (!flow) return;
    setFlowId(nextFlowId);
    setFlowMode("topology");
    setFlowStep(flow.steps?.[0]?.seq ?? null);
    setSelectedId(null);
    setSelectedEdge(null);
    if (flow.viewId && views.some((item) => item.id === flow.viewId)) {
      openView(flow.viewId, { keepFlow: true });
    }
  }

  /** 退出流转读法，回到普通视图。 */
  function closeFlow() {
    setFlowId(null);
    setFlowStep(null);
    setMachineSelection(null);
  }

  /**
   * 流转步进：上一步 / 下一步。两个读法共用同一个步骤序号，
   * 所以切读法时读到的还是同一步。
   */
  function stepFlow(delta: number) {
    if (activeSteps.length === 0) return;
    const current = activeSteps.findIndex((step) => step.seq === flowStep);
    const next = current < 0 ? (delta > 0 ? 0 : activeSteps.length - 1) : current + delta;
    if (next < 0 || next >= activeSteps.length) return;
    setFlowStep(activeSteps[next].seq);
  }

  /**
   * 方向键在流转读法里走步骤。焦点在输入框里时不抢按键。
   */
  useEffect(() => {
    if (!activeFlow) return;
    const onKey = (event: KeyboardEvent) => {
      const target = event.target as HTMLElement | null;
      if (target && ["INPUT", "TEXTAREA", "SELECT"].includes(target.tagName)) return;
      if (event.key === "ArrowRight") {
        event.preventDefault();
        stepFlow(1);
      } else if (event.key === "ArrowLeft") {
        event.preventDefault();
        stepFlow(-1);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [activeFlow, activeSteps, flowStep]);

  /** 沿访问历史前进或后退。 */
  function step(delta: number) {
    const at = nav.at + delta;
    if (at < 0 || at >= nav.items.length) return;
    setNav({ ...nav, at });
    setViewId(nav.items[at]);
    setSelectedId(null);
    setSelectedEdge(null);
    setFlowId(null);
    setFlowStep(null);
    setMachineSelection(null);
    setPanelTab("guide");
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
          {activeFlow ? (
            <div className="modes" role="group" aria-label="业务流转读法">
              <button
                type="button"
                aria-pressed={flowMode === "topology"}
                onClick={() => setFlowMode("topology")}
              >
                拓扑步进
              </button>
              <button
                type="button"
                aria-pressed={flowMode === "sequence"}
                onClick={() => setFlowMode("sequence")}
              >
                时序泳道
              </button>
            </div>
          ) : null}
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
        <FlowRail flows={flows} activeId={flowId} onOpen={openFlow} />
        <main className="canvas" ref={canvasRef}>
          {activeFlow && flowMode === "sequence" ? (
            <SequenceDiagram
              flow={activeFlow}
              activeSeq={flowStep}
              onSelect={(seq) => setFlowStep(seq)}
            />
          ) : (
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
          )}
          {activeFlow && flowMode === "topology" ? (
            <FlowStepStrip
              flow={activeFlow}
              steps={activeSteps}
              activeStep={activeStep}
              onSelect={setFlowStep}
              onPrev={() => stepFlow(-1)}
              onNext={() => stepFlow(1)}
              onClose={closeFlow}
            />
          ) : null}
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
              <>
                {!activeFlow && mountedMachines.length > 0 ? (
                  <PanelTabs
                    tab={panelTab}
                    machineCount={mountedMachines.length}
                    onChange={setPanelTab}
                  />
                ) : null}
                {activeFlow ? (
                  <FlowPanel
                    flow={activeFlow}
                    steps={activeSteps}
                    activeSeq={flowStep}
                    onSelect={setFlowStep}
                    onPrev={() => stepFlow(-1)}
                    onNext={() => stepFlow(1)}
                    onClose={closeFlow}
                  />
                ) : panelTab === "machine" && mountedMachines.length > 0 ? (
                  <MachinePanel
                    machines={mountedMachines}
                    selection={machineSelection}
                    onSelect={setMachineSelection}
                  />
                ) : (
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
                )}
              </>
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

/** 步骤种类的中文短标签。 */
function flowStepKindLabel(kind: string | undefined): string {
  switch (kind) {
    case "sync":
      return "同步调用";
    case "async":
      return "异步消息";
    case "return":
      return "返回";
    case "event":
      return "事件";
    default:
      return "";
  }
}

/** 防漂移结论徽章：只说「代码实证 / 概念流转 / 模型脱节」，不把机器词直接丢给读者。 */
function MatchBadge({ match }: { match: string | undefined }) {
  return (
    <span className="ev" data-ev={matchTone(match)}>
      <i className="ev-glyph" aria-hidden="true">
        ⇄
      </i>
      {matchLabel(match)}
    </span>
  );
}

/** 旁白栏顶部的清晰 Tab 切换：导读与实体状态机。 */
function PanelTabs({
  tab,
  machineCount,
  onChange,
}: {
  tab: "guide" | "machine";
  machineCount: number;
  onChange: (tab: "guide" | "machine") => void;
}) {
  return (
    <div className="panel-tabs" role="tablist" aria-label="旁白内容">
      <button
        type="button"
        role="tab"
        aria-selected={tab === "guide"}
        onClick={() => onChange("guide")}
      >
        视角说明
      </button>
      <button
        type="button"
        role="tab"
        aria-selected={tab === "machine"}
        onClick={() => onChange("machine")}
      >
        实体状态机 · {machineCount}
      </button>
    </div>
  );
}

/**
 * 拓扑步进读法下的底部步骤条：当前步的文字说明、起止与人话证据标签，
 * 加上上一步 / 下一步和可点的步骤号。键盘左右键由 App 统一监听。
 */
function FlowStepStrip({
  flow,
  steps,
  activeStep,
  onSelect,
  onPrev,
  onNext,
  onClose,
}: {
  flow: GuideFlow;
  steps: GuideFlowStep[];
  activeStep: GuideFlowStep | null;
  onSelect: (seq: number) => void;
  onPrev: () => void;
  onNext: () => void;
  onClose: () => void;
}) {
  const index = activeStep ? steps.findIndex((step) => step.seq === activeStep.seq) : -1;
  const kind = flowStepKindLabel(activeStep?.kind);
  return (
    <section className="flow-strip" aria-label={`${flow.title ?? flow.id} 步骤`}>
      <div className="flow-strip-main">
        <div className="flow-strip-copy">
          <p className="kicker">
            业务流转 · 第 {activeStep?.seq ?? "?"} / {steps.length} 步{kind ? ` · ${kind}` : ""}
          </p>
          <p className="flow-strip-action">{activeStep?.action ?? "这条流转没有步骤。"}</p>
          {activeStep ? (
            <p className="flow-strip-route">
              <span>{activeStep.fromLabel || activeStep.from}</span>
              <span className="crumb-sep">→</span>
              <span>{activeStep.toLabel || activeStep.to}</span>
              <MatchBadge match={activeStep.observedMatch} />
            </p>
          ) : null}
        </div>
        <div className="flow-strip-nav">
          <button type="button" className="icon-button" onClick={onPrev} disabled={index <= 0} aria-label="上一步">
            ◀
          </button>
          <button
            type="button"
            className="icon-button"
            onClick={onNext}
            disabled={index < 0 || index >= steps.length - 1}
            aria-label="下一步"
          >
            ▶
          </button>
          <button type="button" className="pill" onClick={onClose}>
            退出流转
          </button>
        </div>
      </div>
      <ol className="flow-strip-steps">
        {steps.map((step) => (
          <li key={step.seq}>
            <button
              type="button"
              className={step.seq === activeStep?.seq ? "flow-chip active" : "flow-chip"}
              aria-current={step.seq === activeStep?.seq}
              title={step.action}
              onClick={() => onSelect(step.seq)}
            >
              {step.seq}
            </button>
          </li>
        ))}
      </ol>
    </section>
  );
}

/**
 * 右侧流转分步旁白：与「时序泳道」读法共用同一份步骤数据。
 * 当前步的起止、动词、说明和人话证据标签同步高亮，上下步可点。
 */
function FlowPanel({
  flow,
  steps,
  activeSeq,
  onSelect,
  onPrev,
  onNext,
  onClose,
}: {
  flow: GuideFlow;
  steps: GuideFlowStep[];
  activeSeq: number | null;
  onSelect: (seq: number) => void;
  onPrev: () => void;
  onNext: () => void;
  onClose: () => void;
}) {
  const index = steps.findIndex((step) => step.seq === activeSeq);
  const active = index >= 0 ? steps[index] : steps[0];
  return (
    <>
      <header className="panel-head">
        <p className="kicker">业务流转</p>
        <h2>{flow.title || flow.id}</h2>
        <p className="narration">{flow.summary || "这条流转还没有写摘要。"}</p>
        <div className="badges">
          <span className="badge">{steps.length} 步</span>
          <EvidenceBadge evidence={flow.evidence} />
          <button type="button" className="badge badge-chip" onClick={onClose}>
            退出流转
          </button>
        </div>
      </header>
      <div className="panel-body">
        <div className="flow-nav">
          <button type="button" className="pill" onClick={onPrev} disabled={index <= 0}>
            上一步
          </button>
          <span className="flow-nav-count">
            {index >= 0 ? index + 1 : 1} / {steps.length}
          </span>
          <button
            type="button"
            className="pill"
            onClick={onNext}
            disabled={index < 0 || index >= steps.length - 1}
          >
            下一步
          </button>
        </div>

        {active ? (
          <article className="flow-step-detail">
            <p className="kicker">
              第 {active.seq} 步
              {flowStepKindLabel(active.kind) ? ` · ${flowStepKindLabel(active.kind)}` : ""}
            </p>
            <h3>{active.action}</h3>
            <p className="flow-step-route">
              <span>{active.fromLabel || active.from}</span>
              <span className="crumb-sep">→</span>
              <span>{active.toLabel || active.to}</span>
            </p>
            {active.note ? <p className="narration">{active.note}</p> : null}
            <div className="detail-foot">
              <MatchBadge match={active.observedMatch} />
            </div>
          </article>
        ) : (
          <p className="muted">这条流转没有步骤。</p>
        )}

        <h3>完整步骤</h3>
        <ol className="flow-steps">
          {steps.map((step) => (
            <li key={step.seq}>
              <button
                type="button"
                className={step.seq === active?.seq ? "flow-step active" : "flow-step"}
                aria-current={step.seq === active?.seq}
                data-ev={matchTone(step.observedMatch)}
                onClick={() => onSelect(step.seq)}
              >
                <span className="flow-step-num">{step.seq}</span>
                <span className="flow-step-text">{step.action}</span>
                <span className="flow-step-match">{matchLabel(step.observedMatch)}</span>
              </button>
            </li>
          ))}
        </ol>
      </div>
    </>
  );
}

/**
 * 实体状态机旁白：模块下钻时把挂在该视图上的状态机画出来，
 * 点状态或迁移箭头在下方看人话解释与守卫条件。
 */
function MachinePanel({
  machines,
  selection,
  onSelect,
}: {
  machines: GuideStateMachine[];
  selection: StateMachineSelection | null;
  onSelect: (detail: StateMachineSelection | null) => void;
}) {
  return (
    <>
      <header className="panel-head">
        <p className="kicker">实体状态机</p>
        <h2>{machines.length === 1 ? machines[0].title || "模块内的状态迁移" : "模块内的状态迁移"}</h2>
        <p className="narration">状态与迁移来自契约；证据级别由作者标注，AI 归纳保持 inferred。</p>
      </header>
      <div className="panel-body">
        {machines.map((machine) => (
          <section key={machine.id} className="machine-card">
            <div className="machine-head">
              <h3>{machine.title || machine.id}</h3>
              <EvidenceBadge evidence={machine.evidence} />
            </div>
            <p className="muted">{machine.summary || machine.entity || "没有写摘要。"}</p>
            <StateMachineWidget machine={machine} onSelect={onSelect} />
          </section>
        ))}
        {selection ? (
          <article className="detail">
            <h4>
              {selection.kind === "state" ? "状态" : "迁移"}：{selection.label}
            </h4>
            <p>{selection.detail || "没有写说明。"}</p>
            {selection.guard ? <p className="muted">守卫：{selection.guard}</p> : null}
          </article>
        ) : (
          <p className="muted">点状态节点或迁移箭头，查看人话解释。</p>
        )}
      </div>
    </>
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
