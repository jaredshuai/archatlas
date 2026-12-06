/// <reference types="vite/client" />

declare module "@generated/likec4.generated.jsx" {
  import type { ComponentType, CSSProperties } from "react";

  export type DiagramNode = { id: string; title?: string };

  export type ReactLikeC4Props = {
    viewId: string;
    injectFontCss?: boolean;
    pannable?: boolean;
    zoomable?: boolean;
    keepAspectRatio?: boolean;
    showNavigationButtons?: boolean;
    enableSearch?: boolean;
    enableDynamicViewWalkthrough?: boolean;
    colorScheme?: "light" | "dark";
    background?: "transparent" | "solid" | "dots" | "lines" | "cross";
    style?: CSSProperties;
    onNavigateTo?: (to: string) => void;
    onNodeClick?: (node: DiagramNode, event: MouseEvent) => void;
  };

  export const ReactLikeC4: ComponentType<ReactLikeC4Props>;
}

declare module "@generated/guide-manifest.json" {
  const value: import("./guide-model").GuideManifest;
  export default value;
}
