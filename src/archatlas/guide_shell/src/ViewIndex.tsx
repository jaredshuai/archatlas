import { groupViews, type GuideView } from "./guide-model";

/**
 * 视图索引：一次看全所有视图，按层分组。它是「按 M 看整张地图」的落点，
 * 替代原先塞在顶栏里的 `<select>`——十几张视图时 select 既看不到层级也看不到规模。
 */
export function ViewIndex({
  views,
  currentId,
  onOpen,
  onClose,
}: {
  views: GuideView[];
  currentId: string;
  onOpen: (id: string) => void;
  onClose: () => void;
}) {
  const groups = groupViews(views);
  return (
    <div className="view-index" role="dialog" aria-label="视图索引">
      <div className="view-index-head">
        <h2>视图索引</h2>
        <button type="button" className="pill" onClick={onClose}>
          关闭
        </button>
      </div>
      {groups.map((group) => (
        <section className="view-index-group" key={group.layer}>
          <h3>
            {group.label} · {group.views.length}
          </h3>
          {group.views.map((view) => (
            <button
              key={view.id}
              type="button"
              className="view-index-item"
              aria-current={view.id === currentId}
              onClick={() => onOpen(view.id)}
            >
              <span className="view-index-title">{view.title || view.id}</span>
              <span className="view-index-count">{view.nodeIds?.length ?? 0} 节点</span>
            </button>
          ))}
        </section>
      ))}
    </div>
  );
}
