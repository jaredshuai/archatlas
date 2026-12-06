/**
 * 画布视觉层。LikeC4 的 `ReactLikeC4` 把图渲染在 shadow root 里，外层 CSS 进不去，
 * 所以这里做两件事：把壳的设计令牌注入 shadow root，以及按证据级别给节点和边上色。
 *
 * 上色走 `DiagramApi.updateNodeData` / `updateEdgeData` 的 `color` 字段，不改渲染器，
 * 也不用实验性的 `CustomizationProvider`。证据只决定色条和线色，底色统一成图纸白。
 */
import type { DiagramApi, OnInitialized } from "likec4/react";
import {
  EVIDENCE_META,
  evidenceTone,
  findDiagramNodeId,
  type GuideEdge,
  type GuideNode,
} from "./guide-model";

export type DiagramHandle = Parameters<OnInitialized>[0];

const STYLE_MARK = "data-archatlas-diagram";

/**
 * LikeC4 的 NodeId / EdgeId 是 branded string，图上的 id 拿到手时是普通 string。
 * 断言集中收口在这里，调用方继续传普通字符串。
 */
type NodeIdArg = Parameters<DiagramApi["highlightNode"]>[0];
type EdgeIdArg = Parameters<DiagramApi["highlightEdge"]>[0];
const asNodeId = (id: string): NodeIdArg => id as NodeIdArg;
const asEdgeId = (id: string): EdgeIdArg => id as EdgeIdArg;

/**
 * 把样式表写进 shadow root。shadow root 被重建时由调用方重新调用。
 * 已存在同标记的 `<style>` 时只替换内容，避免每次都往 shadow root 里堆节点。
 */
export function injectDiagramCss(host: Element | null, css: string): boolean {
  const root = host?.shadowRoot;
  if (!root) return false;
  let style = root.querySelector<HTMLStyleElement>(`style[${STYLE_MARK}]`);
  if (!style) {
    style = document.createElement("style");
    style.setAttribute(STYLE_MARK, "");
    root.append(style);
  }
  if (style.textContent !== css) style.textContent = css;
  return true;
}

/**
 * 按 manifest 的证据级别给当前视图的节点和边上色。
 *
 * 节点 id 在图上是稳定的 LikeC4 全限定名，可以直接匹配。边的 id 是布局生成的不透明串，
 * 只能靠 `xyflow.getEdges()` 的端点反查，所以每次换视图都要重跑一遍。
 */
export function applyEvidenceColors(
  handle: DiagramHandle | null,
  nodeIds: string[],
  nodes: Record<string, GuideNode>,
  edges: GuideEdge[],
): void {
  if (!handle) return;
  const diagramIds = handle.xyflow.getNodes().map((node) => node.id);
  for (const manifestId of nodeIds) {
    const node = nodes[manifestId];
    const diagramId = findDiagramNodeId(diagramIds, manifestId);
    if (!node || !diagramId) continue;
    handle.diagram.updateNodeData(asNodeId(diagramId), {
      color: EVIDENCE_META[evidenceTone(node.evidence)].likec4Color,
    });
  }
  const byEndpoints = new Map<string, string>();
  for (const edge of handle.xyflow.getEdges()) {
    byEndpoints.set(`${edge.source}->${edge.target}`, edge.id);
  }
  for (const edge of edges) {
    const source = findDiagramNodeId(diagramIds, edge.source);
    const target = findDiagramNodeId(diagramIds, edge.target);
    if (!source || !target) continue;
    const edgeId = byEndpoints.get(`${source}->${target}`);
    if (!edgeId) continue;
    handle.diagram.updateEdgeData(asEdgeId(edgeId), {
      color: EVIDENCE_META[evidenceTone(edge.evidence)].likec4Color,
    });
  }
}

/**
 * 面板和画布的双向联动入口。全部走 DiagramApi，不直接碰 shadow DOM。
 */
export function focusNode(handle: DiagramHandle | null, diagramId: string | undefined): void {
  if (!handle || !diagramId) return;
  handle.diagram.highlightNode(asNodeId(diagramId));
}

export function focusEdge(handle: DiagramHandle | null, edgeId: string | undefined): void {
  if (!handle || !edgeId) return;
  handle.diagram.highlightEdge(asEdgeId(edgeId));
}

export function clearFocus(handle: DiagramHandle | null): void {
  handle?.diagram.unhighlightAll();
}

/** 把图上节点的全限定名列表取出来，供 manifest id 与图 id 互相换算。 */
export function diagramNodeIds(handle: DiagramHandle | null): string[] {
  return handle ? handle.xyflow.getNodes().map((node) => node.id) : [];
}

export type { DiagramApi };
