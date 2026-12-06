/**
 * 左侧导航的「业务流转」分组。
 *
 * 它只在契约里有 ``flows`` 时出现：没有业务流转时左栏不占地方，
 * 顶层总览保持极简。点击一条流转就切到流转视图，同一份步骤数据有两种读法。
 */
import { FLOW_GROUP_LABEL, type GuideFlow } from "./guide-model";

type Props = {
  flows: GuideFlow[];
  activeId: string | null;
  onOpen: (flowId: string) => void;
};

export function FlowRail({ flows, activeId, onOpen }: Props) {
  if (flows.length === 0) return null;
  return (
    <nav className="flow-rail" aria-label="业务流转">
      <h2 className="rail-heading">{FLOW_GROUP_LABEL}</h2>
      <ul className="rail-list">
        {flows.map((flow) => (
          <li key={flow.id}>
            <button
              type="button"
              className="rail-item"
              aria-current={flow.id === activeId}
              onClick={() => onOpen(flow.id)}
            >
              <span className="rail-item-title">{flow.title || flow.id}</span>
              <span className="rail-item-count">{flow.steps?.length ?? 0} 步</span>
            </button>
          </li>
        ))}
      </ul>
    </nav>
  );
}
