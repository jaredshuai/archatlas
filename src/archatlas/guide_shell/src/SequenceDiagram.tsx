/**
 * 时序轴与轻量泳道：纯本地 React + SVG 渲染，不引任何外部图库。
 *
 * 布局是手算的：泳道按契约里的顺序横排，生命线竖直穿过，每一步占一行。
 * 步骤按 ``seq`` 排序，箭头从起点泳道指向终点泳道；同步调用画实线，
 * 异步、返回与事件画虚线。点击箭头会把该步交给上层，右侧旁白随之高亮。
 *
 * 宽度固定，不做自适应缩放：导览壳的画布会被 LikeC4 视图占用，
 * 时序图自己滚���，比把整张图缩到看不清更诚实。
 */
import { useMemo } from "react";
import { laneLabel, stepLaneId, type GuideFlow, type GuideFlowLane, type GuideFlowStep } from "./guide-model";

/** 泳道条的柔和配色：角色、模块、其它子系统各一族色。 */
const LANE_TONES: Record<string, string> = {
  actor: "lane-actor",
  system: "lane-system",
  module: "lane-module",
};

const LANE_ORDER = ["actor", "system", "module"];

const LANE_WIDTH = 168;
const LANE_GAP = 16;
const HEADER_HEIGHT = 64;
const ROW_HEIGHT = 56;
const ARROW_LABEL_OFFSET = 16;
/** 动作标签的折行宽度与行高：超过宽度按字符拆行，避免横向溢出或压到生命线。 */
const ACTION_LABEL_MAX_WIDTH = 150;
const ACTION_LINE_HEIGHT = 14;

/** 单个字符的估算宽度：CJK/全角按 12px，其余按 7px。 */
function charWidth(char: string): number {
  return /[\u2E80-\u9FFF\uF900-\uFAFF\uFF00-\uFFEF]/.test(char) ? 12 : 7;
}

/** 标签折行后的实际占宽：取最长一行的估算宽度。 */
function displayWidth(lines: string[]): number {
  return Math.max(...lines.map((line) => [...line].reduce((sum, char) => sum + charWidth(char), 0)));
}

/**
 * 标签中心点。默认落在箭头中点；如果中点正好压在中间某条生命线上，
 * 就挪到相邻两条生命线之间的空档，避免长标签横穿生命线。
 */
function labelCenter(
  fromX: number,
  toX: number,
  labelWidth: number,
  lifelines: number[],
  rightEdge: number,
): number {
  const mid = (fromX + toX) / 2;
  if (Math.abs(fromX - toX) < 1) {
    const rightSide = fromX + labelWidth / 2 + 12;
    if (rightSide + labelWidth / 2 <= rightEdge - 4) return rightSide;
    return fromX - labelWidth / 2 - 12;
  }
  const left = Math.min(fromX, toX);
  const right = Math.max(fromX, toX);
  const stops = [...new Set(lifelines)].sort((leftX, rightX) => leftX - rightX);
  const candidates: number[] = [];
  for (let index = 0; index + 1 < stops.length; index += 1) {
    const segmentLeft = Math.max(stops[index], left);
    const segmentRight = Math.min(stops[index + 1], right);
    if (segmentRight - segmentLeft < labelWidth) continue;
    const center = (segmentLeft + segmentRight) / 2;
    if (center - labelWidth / 2 < 4 || center + labelWidth / 2 > rightEdge - 4) continue;
    candidates.push(center);
  }
  if (candidates.length === 0) return mid;
  return candidates.reduce(
    (best, candidate) => (Math.abs(candidate - mid) < Math.abs(best - mid) ? candidate : best),
    candidates[0],
  );
}

/** 把长动作标签拆成多行，优先在空格处断行，中文按字符折行。 */
function wrapActionLabel(label: string): string[] {
  const lines: string[] = [];
  let current = "";
  let width = 0;
  for (const char of label) {
    const next = charWidth(char);
    if (width + next > ACTION_LABEL_MAX_WIDTH && current.length > 0) {
      const breakAt = current.lastIndexOf(" ");
      const insideWord = /[A-Za-z0-9_]/.test(char);
      if (insideWord && breakAt > 0) {
        lines.push(current.slice(0, breakAt).trimEnd());
        current = current.slice(breakAt + 1);
        width = [...current].reduce((sum, item) => sum + charWidth(item), 0);
      } else {
        lines.push(current);
        current = "";
        width = 0;
      }
    }
    current += char;
    width += next;
  }
  if (current.length > 0) lines.push(current);
  return lines.length > 0 ? lines : [label];
}

type Props = {
  flow: GuideFlow;
  activeSeq: number | null;
  onSelect: (seq: number) => void;
};

/**
 * 泳道列表。作者写了 ``lanes`` 就用作者的；没写就按步骤端点现推，
 * 保证图上至少有一条线可看。
 */
function resolveLanes(flow: GuideFlow): GuideFlowLane[] {
  const declared = flow.lanes ?? [];
  if (declared.length > 0) return declared;
  const seen = new Map<string, GuideFlowLane>();
  for (const step of flow.steps ?? []) {
    for (const endpoint of [step.from, step.to]) {
      if (seen.has(endpoint)) continue;
      seen.set(endpoint, { id: endpoint, label: endpoint, kind: "module" });
    }
  }
  return [...seen.values()];
}

/** 泳道在图上的横向位置。 */
function lanePositions(lanes: GuideFlowLane[]): Map<string, number> {
  const positions = new Map<string, number>();
  lanes.forEach((lane, index) => {
    positions.set(lane.id, LANE_GAP + index * (LANE_WIDTH + LANE_GAP) + LANE_WIDTH / 2);
  });
  return positions;
}

/** 箭头是实线还是虚线。返回、异步与事件都不是同步返回。 */
const DASHED_KINDS: Record<string, true> = {
  async: true,
  return: true,
  event: true,
};
export function SequenceDiagram({ flow, activeSeq, onSelect }: Props) {
  const lanes = useMemo(() => resolveLanes(flow), [flow]);
  const positions = useMemo(() => lanePositions(lanes), [lanes]);
  const steps = useMemo(
    () => [...(flow.steps ?? [])].sort((left, right) => left.seq - right.seq),
    [flow.steps],
  );
  const actionLines = useMemo(() => {
    const lines = new Map<number, string[]>();
    for (const step of steps) {
      lines.set(step.seq, wrapActionLabel(step.action || `${step.seq}`));
    }
    return lines;
  }, [steps]);
  const maxActionLines = Math.max(1, ...[...actionLines.values()].map((lines) => lines.length));
  const headerHeight = HEADER_HEIGHT + (maxActionLines - 1) * ACTION_LINE_HEIGHT;

  if (lanes.length === 0 || steps.length === 0) {
    return (
      <div className="seq-empty">
        <p className="muted">这条流转没有可画的步骤。</p>
      </div>
    );
  }

  const width = LANE_GAP * 2 + lanes.length * (LANE_WIDTH + LANE_GAP) - LANE_GAP;
  const height = headerHeight + steps.length * ROW_HEIGHT + 32;

  return (
    <div className="seq-wrap">
      <svg
        className="seq-svg"
        viewBox={`0 0 ${width} ${height}`}
        width={width}
        height={height}
        role="img"
        aria-label={`${flow.title ?? flow.id} 的时序图`}
      >
        <defs>
          <marker
            id="seq-arrow"
            viewBox="0 0 10 10"
            refX="9"
            refY="5"
            markerWidth="7"
            markerHeight="7"
            orient="auto-start-reverse"
          >
            <path d="M 0 0 L 10 5 L 0 10 z" className="seq-arrow-head" />
          </marker>
        </defs>

        {/* 顶部泳道色带：柔和分组，一眼分清角色、子系统与模块 */}
        {lanes.map((lane) => {
          const index = lanes.indexOf(lane);
          const x = LANE_GAP + index * (LANE_WIDTH + LANE_GAP);
          return (
            <g key={lane.id}>
              <rect
                className={`seq-band ${LANE_TONES[lane.kind ?? "module"] ?? LANE_TONES.module}`}
                x={x}
                y={0}
                width={LANE_WIDTH}
                height={HEADER_HEIGHT - 12}
                rx={8}
              />
              <text className="seq-lane-label" x={x + LANE_WIDTH / 2} y={28} textAnchor="middle">
                {laneLabel(lane, lane.id)}
              </text>
              <text className="seq-lane-kind" x={x + LANE_WIDTH / 2} y={44} textAnchor="middle">
                {lane.kind === "actor" ? "角色" : lane.kind === "system" ? "子系统" : "模块"}
              </text>
            </g>
          );
        })}

        {/* 生命线 */}
        {lanes.map((lane) => {
          const x = positions.get(lane.id) ?? 0;
          return (
            <line
              key={lane.id}
              className="seq-lifeline"
              x1={x}
              y1={headerHeight - 8}
              x2={x}
              y2={height - 24}
            />
          );
        })}

        {/* 步骤箭头 */}
        {steps.map((step, index) => {
          const y = headerHeight + index * ROW_HEIGHT + ROW_HEIGHT / 2;
          const fromLane = stepLaneId(flow, step, "from");
          const toLane = stepLaneId(flow, step, "to");
          const fromX = fromLane ? positions.get(fromLane) : undefined;
          const toX = toLane ? positions.get(toLane) : undefined;
          if (fromX === undefined || toX === undefined) return null;
          const active = activeSeq === step.seq;
          const label = step.action || `${step.seq}`;
          const labelLines = actionLines.get(step.seq) ?? [label];
          const labelX = labelCenter(fromX, toX, displayWidth(labelLines), [...positions.values()], width);
          return (
            <g
              key={step.seq}
              className={`seq-step${active ? " active" : ""}`}
              onClick={() => onSelect(step.seq)}
              role="button"
              tabIndex={0}
              onKeyDown={(event) => {
                if (event.key === "Enter" || event.key === " ") {
                  event.preventDefault();
                  onSelect(step.seq);
                }
              }}
            >
              <line
                className="seq-arrow"
                x1={fromX}
                y1={y}
                x2={toX}
                y2={y}
                markerEnd="url(#seq-arrow)"
                strokeDasharray={step.kind && DASHED_KINDS[step.kind] ? "6 4" : undefined}
              />
              <circle className="seq-seq-dot" cx={fromX} cy={y} r={9} />
              <text className="seq-seq-num" x={fromX} y={y + 4} textAnchor="middle">
                {step.seq}
              </text>
              {labelLines.map((line, lineIndex) => (
                <text
                  key={lineIndex}
                  className="seq-action"
                  x={labelX}
                  y={y - ARROW_LABEL_OFFSET - (labelLines.length - 1 - lineIndex) * ACTION_LINE_HEIGHT}
                  textAnchor="middle"
                >
                  {line}
                </text>
              ))}
              {step.kind === "return" ? (
                <text className="seq-kind" x={labelX} y={y + 18} textAnchor="middle">
                  返回
                </text>
              ) : step.kind === "async" ? (
                <text className="seq-kind" x={labelX} y={y + 18} textAnchor="middle">
                  异步
                </text>
              ) : step.kind === "event" ? (
                <text className="seq-kind" x={labelX} y={y + 18} textAnchor="middle">
                  事件
                </text>
              ) : null}
            </g>
          );
        })}
      </svg>
    </div>
  );
}

/** 泳道顺序里的种类，供旁白栏说明分组用。 */
export const LANE_KIND_ORDER = LANE_ORDER;
