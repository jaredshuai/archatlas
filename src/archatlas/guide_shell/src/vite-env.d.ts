/// <reference types="vite/client" />

// 生成的组件直接从 `likec4/react` 取真实 props，避免在这里手抄一份 prop 清单而漏掉新加的开关。
declare module "@generated/likec4.generated.jsx" {
  import type { ComponentType } from "react";
  import type { OnNavigateTo, ReactLikeC4Props } from "likec4/react";

  export const ReactLikeC4: ComponentType<ReactLikeC4Props>;
  export const LikeC4View: ComponentType<ReactLikeC4Props>;
  export const onNavigateTo: typeof OnNavigateTo;
}

declare module "@generated/guide-manifest.json" {
  const value: import("./guide-model").GuideManifest;
  export default value;
}
