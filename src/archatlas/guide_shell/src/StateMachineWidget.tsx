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

/**
 * 分层布局：从初态出发的 BFS 层号。没有初态时按声明顺序当第一层。
 * 层号相同的状态竖向排开，层与层之间横向推进。
 */
function layout(states: GuideMachineState[], transitions: GuideMachineTransition[]): Placed[] {
  const ids = states.map((state) => state.id);
  const initial = states.find((state) => state.kind === "initial");
  const depth = new Map<string, number>();
  const queue: string[] = [];
  if (initial) {
    depth.set(initial.id, 0);
    queue.push(initial.id);
  }
  for (const id of ids) {
    if (!depth.has(id)) depth.set(id, 0);
  }
  while (queue.length > 0) {
    const current = queue.shift();
    if (current === undefined) break;
    const level = depth.get(current) ?? 0;
    for (const transition of transitions) {
      if (transition.from !== current) continue;
      const next = depth.get(transition.to);
      // 只在没有更深路径时推进；回边不参与分层，避免环把层号推成无穷。
      if (next === undefined || next < level + 1) {
        if (next === undefined) {
          depth.set(transition.to, level + 1);
          queue.push(transition.to);
        }
      }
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
function arcPath(
  from: Placed,
  to: Placed,
): { path: string; midX: number; midY: number } {
  const startX = from.x + NODE_WIDTH / 2;
  const startY = from.y + NODE_HEIGHT / 2;
  const endX = to.x + NODE_WIDTH / 2;
  const endY = to.y + NODE_HEIGHT / 2;
  if (Math.abs(from.x - to.x) < 1) {
    // 同一层内或自环：从右侧绕出去再回来。
    const bulge = 46;
    const path = `M ${startX + NODE_WIDTH / 2} ${startY} C ${startX + NODE_WIDTH / 2 + bulge} ${
      startY - bulge
    }, ${startX + NODE_WIDTH / 2 + bulge} ${endY - bulge}, ${endX + NODE_WIDTH / 2} ${endY}`;
    return { path, midX: startX + NODE_WIDTH / 2 + bulge * 0.75, midY: (startY + endY) / 2 };
  }
  const forward = to.x > from.x;
  const offset = forward ? NODE_WIDTH / 2 + 10 : -(NODE_WIDTH / 2 + 10);
  const path = `M ${startX + offset} ${startY} C ${startX + offset * 2.2} ${startY}, ${
    endX - offset * 2.2
  } ${endY}, ${endX - offset} ${endY}`;
  return { path, midX: (startX + endX) / 2 + offset * 0.7, midY: (startY + endY) / 2 - 8 };
}

export function StateMachineWidget({ machine, onSelect }: Props) {
  const states = machine.states ?? [];
  const transitions = machine.transitions ?? [];
  const placed = useMemo(() => layout(states, transitions), [states, transitions]);
  const byId = useMemo(() => new Map(placed.map((item) => [item.state.id, item])), [placed]);

  if (states.length === 0) {
    return <p className="muted">这张状态机还没有状态。</p>;
  }

  const columns = placed.reduce((max, item) => Math.max(max, item.x), 0) + NODE_WIDTH + MARGIN;
  const rows = placed.reduce((max, item) => Math.max(max, item.y), 0) + NODE_HEIGHT + MARGIN;

  return (
    <div className="sm-wrap">
      <svg
        className="sm-svg"
        viewBox={`0 0 ${columns} ${rows}`}
        width={columns}
        height={rows}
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

        {transitions.map((transition) => {
          const from = byId.get(transition.from);
          const to = byId.get(transition.to);
          if (!from || !to) return null;
          const arc = arcPath(from, to);
          const key = `${transition.from}->${transition.to}`;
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
                {transition.event}
                {transition.guard ? ` [${transition.guard}]` : ""}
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
