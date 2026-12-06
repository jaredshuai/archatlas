/**
 * 局部状态机挂件：纯本地 React + SVG，自动布局，不引任何外部图库。
 *
 * 布局是分层排布：从初态出发按迁移关系做 BFS，层号相同的状态并排，
 * 状态之间用弧线连接，弧上写事件与守卫条件。初态画圆环，终态画双框，
 * 异常态用告警色。点击状态或连线会在下方显示人话解释与证据级别。
 *
 * 顶层总览不挂状态机：它只出现在 L1/L2 的模块视图里，不污染 L0。
 */
import { useMemo } from "react";
import type { GuideMachineState, GuideMachineTransition, GuideStateMachine } from "./guide-model";

const NODE_WIDTH = 148;
const NODE_HEIGHT = 46;
const COLUMN_GAP = 72;
const ROW_GAP = 30;
const MARGIN = 28;
/** 同列状态之间绕行的弧线外凸距离，参与 viewBox 计算。 */
const ARC_BULGE = 46;
/** 标签框相对基线的高度与下沉量，留给文字不被裁切。 */
const LABEL_ASCENT = 12;
const LABEL_DESCENT = 4;
/** viewBox 四周的呼吸留白。 */
const VIEW_PADDING = 12;

type Point = { x: number; y: number };

type ArcGeometry = {
  path: string;
  midX: number;
  midY: number;
  /** 贝塞尔曲线的起点、两个控制点与终点；凸包可安全包住弧线。 */
  points: Point[];
};

/** 估算 SVG 文本宽度：CJK/全角按 12px，其余按 7px。 */
function textWidth(text: string): number {
  let width = 0;
  for (const char of text) {
    width += /[\u2E80-\u9FFF\uF900-\uFAFF\uFF00-\uFFEF]/.test(char) ? 12 : 7;
  }
  return width;
}

type Props = {
  machine: GuideStateMachine;
  onSelect: (detail: StateMachineSelection | null) => void;
};

export type StateMachineSelection = {
  kind: "state" | "transition";
  id: string;
  label: string;
  detail: string;
  guard?: string;
  event?: string;
};

type Placed = {
  state: GuideMachineState;
  x: number;
  y: number;
};

type GeometryEdge = {
  key: string;
  transition: GuideMachineTransition;
  arc: ArcGeometry;
  label: string;
};

/**
 * 分层布局：从初态出发的 BFS 层号。没有初态时取入度为 0 的起点；
 * 整张图都是环（没有入度 0 的节点）时退化为按声明顺序挑一个根。
 * 层号相同的状态竖向排开，层与层之间横向推进；不可达或独立成环的
 * 状态在已分层列之后各占一列，保证不会全部叠在最左侧。
 */
function layout(states: GuideMachineState[], transitions: GuideMachineTransition[]): Placed[] {
  const stateIds = new Set(states.map((state) => state.id));
  const outgoing = new Map<string, GuideMachineTransition[]>();
  const indegree = new Map<string, number>(states.map((state) => [state.id, 0]));

  for (const transition of transitions) {
    if (!stateIds.has(transition.from) || !stateIds.has(transition.to)) continue;
    const list = outgoing.get(transition.from);
    if (list) list.push(transition);
    else outgoing.set(transition.from, [transition]);
    indegree.set(transition.to, (indegree.get(transition.to) ?? 0) + 1);
  }

  const depth = new Map<string, number>();
  const queue: string[] = [];
  const roots: string[] = [];
  const initial = states.find((state) => state.kind === "initial");
  if (initial) {
    roots.push(initial.id);
  } else {
    for (const state of states) {
      if ((indegree.get(state.id) ?? 0) === 0) roots.push(state.id);
    }
    // 纯环：没有天然起点时从第一个状态开始 BFS，环上的回边不会重排。
    if (roots.length === 0 && states.length > 0) roots.push(states[0].id);
  }
  for (const root of roots) {
    depth.set(root, 0);
    queue.push(root);
  }

  while (queue.length > 0) {
    const current = queue.shift();
    if (current === undefined) break;
    const level = depth.get(current) ?? 0;
    for (const transition of outgoing.get(current) ?? []) {
      // BFS 首次到达即最短层号；回边、自环与已分层节点都不再推进。
      if (depth.has(transition.to)) continue;
      depth.set(transition.to, level + 1);
      queue.push(transition.to);
    }
  }

  // 兜底：不可达节点与其它纯环各自补一列，接在已分层列之后。
  let nextFallback = (depth.size > 0 ? Math.max(...depth.values()) : -1) + 1;
  for (const state of states) {
    if (!depth.has(state.id)) {
      depth.set(state.id, nextFallback);
      nextFallback += 1;
    }
  }

  const byLevel = new Map<number, GuideMachineState[]>();
  for (const state of states) {
    const level = depth.get(state.id) ?? 0;
    const bucket = byLevel.get(level);
    if (bucket) bucket.push(state);
    else byLevel.set(level, [state]);
  }
  const levels = [...byLevel.keys()].sort((left, right) => left - right);
  const maxRows = Math.max(...levels.map((level) => byLevel.get(level)?.length ?? 0));
  const placed: Placed[] = [];
  levels.forEach((level, column) => {
    const bucket = byLevel.get(level) ?? [];
    const offset = ((maxRows - bucket.length) * (NODE_HEIGHT + ROW_GAP)) / 2;
    bucket.forEach((state, row) => {
      placed.push({
        state,
        x: MARGIN + column * (NODE_WIDTH + COLUMN_GAP),
        y: MARGIN + offset + row * (NODE_HEIGHT + ROW_GAP),
      });
    });
  });
  return placed;
}

/** 弧线的控制点。水平错开让回边和并行边分得开。 */
function arcPath(from: Placed, to: Placed): ArcGeometry {
  const startX = from.x + NODE_WIDTH / 2;
  const startY = from.y + NODE_HEIGHT / 2;
  const endX = to.x + NODE_WIDTH / 2;
  const endY = to.y + NODE_HEIGHT / 2;
  if (Math.abs(from.x - to.x) < 1) {
    // 同一层内或自环：从右侧绕出去再回来。
    const edgeX = startX + NODE_WIDTH / 2;
    const bulgeX = edgeX + ARC_BULGE;
    const path = `M ${edgeX} ${startY} C ${bulgeX} ${startY - ARC_BULGE}, ${bulgeX} ${
      endY - ARC_BULGE
    }, ${edgeX} ${endY}`;
    return {
      path,
      midX: edgeX + ARC_BULGE * 0.75,
      midY: (startY + endY) / 2,
      points: [
        { x: edgeX, y: startY },
        { x: bulgeX, y: startY - ARC_BULGE },
        { x: bulgeX, y: endY - ARC_BULGE },
        { x: edgeX, y: endY },
      ],
    };
  }
  const forward = to.x > from.x;
  const offset = forward ? NODE_WIDTH / 2 + 10 : -(NODE_WIDTH / 2 + 10);
  const path = `M ${startX + offset} ${startY} C ${startX + offset * 2.2} ${startY}, ${
    endX - offset * 2.2
  } ${endY}, ${endX - offset} ${endY}`;
  return {
    path,
    midX: (startX + endX) / 2 + offset * 0.7,
    midY: (startY + endY) / 2 - 8,
    points: [
      { x: startX + offset, y: startY },
      { x: startX + offset * 2.2, y: startY },
      { x: endX - offset * 2.2, y: endY },
      { x: endX - offset, y: endY },
    ],
  };
}

export function StateMachineWidget({ machine, onSelect }: Props) {
  const states = machine.states ?? [];
  const transitions = machine.transitions ?? [];
  const placed = useMemo(() => layout(states, transitions), [states, transitions]);
  const byId = useMemo(() => new Map(placed.map((item) => [item.state.id, item])), [placed]);
  const geometry = useMemo(() => {
    if (placed.length === 0) {
      return { minX: 0, minY: 0, width: 0, height: 0, edges: [] as GeometryEdge[] };
    }
    let minX = Number.POSITIVE_INFINITY;
    let minY = Number.POSITIVE_INFINITY;
    let maxX = Number.NEGATIVE_INFINITY;
    let maxY = Number.NEGATIVE_INFINITY;
    const include = (x: number, y: number) => {
      minX = Math.min(minX, x);
      minY = Math.min(minY, y);
      maxX = Math.max(maxX, x);
      maxY = Math.max(maxY, y);
    };

    for (const item of placed) {
      include(item.x, item.y);
      include(item.x + NODE_WIDTH, item.y + NODE_HEIGHT);
    }

    const edges: GeometryEdge[] = [];
    for (const transition of transitions) {
      const from = byId.get(transition.from);
      const to = byId.get(transition.to);
      if (!from || !to) continue;
      const arc = arcPath(from, to);
      const label = `${transition.event}${transition.guard ? ` [${transition.guard}]` : ""}`;
      for (const point of arc.points) include(point.x, point.y);
      const halfLabel = textWidth(label) / 2;
      include(arc.midX - halfLabel, arc.midY - LABEL_ASCENT);
      include(arc.midX + halfLabel, arc.midY + LABEL_DESCENT);
      edges.push({ key: `${transition.from}->${transition.to}`, transition, arc, label });
    }

    return {
      minX: Math.floor(minX - VIEW_PADDING),
      minY: Math.floor(minY - VIEW_PADDING),
      width: Math.ceil(maxX - minX + VIEW_PADDING * 2),
      height: Math.ceil(maxY - minY + VIEW_PADDING * 2),
      edges,
    };
  }, [placed, byId, transitions]);

  if (states.length === 0) {
    return <p className="muted">这张状态机还没有状态。</p>;
  }

  return (
    <div className="sm-wrap">
      <svg
        className="sm-svg"
        viewBox={`${geometry.minX} ${geometry.minY} ${geometry.width} ${geometry.height}`}
        width={geometry.width}
        height={geometry.height}
        role="img"
        aria-label={`${machine.title ?? machine.id} 状态机`}
      >
        <defs>
          <marker
            id="sm-arrow"
            viewBox="0 0 10 10"
            refX="9"
            refY="5"
            markerWidth="6"
            markerHeight="6"
            orient="auto-start-reverse"
          >
            <path d="M 0 0 L 10 5 L 0 10 z" className="sm-arrow-head" />
          </marker>
        </defs>

        {geometry.edges.map(({ key, transition, arc, label }) => {
          return (
            <g
              key={key}
              className="sm-edge"
              onClick={() =>
                onSelect({
                  kind: "transition",
                  id: key,
                  label: `${transition.event}`,
                  detail: transition.note ?? "",
                  event: transition.event,
                  guard: transition.guard,
                })
              }
              role="button"
              tabIndex={0}
              onKeyDown={(event) => {
                if (event.key === "Enter" || event.key === " ") {
                  event.preventDefault();
                  onSelect({
                    kind: "transition",
                    id: key,
                    label: `${transition.event}`,
                    detail: transition.note ?? "",
                    event: transition.event,
                    guard: transition.guard,
                  });
                }
              }}
            >
              <path className="sm-edge-line" d={arc.path} markerEnd="url(#sm-arrow)" />
              <text className="sm-edge-label" x={arc.midX} y={arc.midY} textAnchor="middle">
                {label}
              </text>
            </g>
          );
        })}

        {placed.map((item) => {
          const state = item.state;
          const kind = state.kind ?? "normal";
          const cx = item.x + NODE_WIDTH / 2;
          const cy = item.y + NODE_HEIGHT / 2;
          return (
            <g
              key={state.id}
              className={`sm-node sm-${kind}`}
              onClick={() =>
                onSelect({
                  kind: "state",
                  id: state.id,
                  label: state.label ?? state.id,
                  detail: state.note ?? "",
                })
              }
              role="button"
              tabIndex={0}
              onKeyDown={(event) => {
                if (event.key === "Enter" || event.key === " ") {
                  event.preventDefault();
                  onSelect({
                    kind: "state",
                    id: state.id,
                    label: state.label ?? state.id,
                    detail: state.note ?? "",
                  });
                }
              }}
            >
              {kind === "initial" ? (
                <>
                  <circle className="sm-initial-outer" cx={cx} cy={cy} r={17} />
                  <circle className="sm-initial-inner" cx={cx} cy={cy} r={10} />
                </>
              ) : (
                <>
                  <rect
                    className="sm-box"
                    x={item.x}
                    y={item.y}
                    width={NODE_WIDTH}
                    height={NODE_HEIGHT}
                    rx={8}
                  />
                  {kind === "terminal" ? (
                    <rect
                      className="sm-box-inner"
                      x={item.x + 5}
                      y={item.y + 5}
                      width={NODE_WIDTH - 10}
                      height={NODE_HEIGHT - 10}
                      rx={5}
                    />
                  ) : null}
                </>
              )}
              <text className="sm-label" x={cx} y={cy + 5} textAnchor="middle">
                {state.label ?? state.id}
              </text>
            </g>
          );
        })}
      </svg>
    </div>
  );
}
