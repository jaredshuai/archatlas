/* ArchAtlas 2D 活地图 · 纯原生 JS，无外部依赖。 */
(function () {
  "use strict";
  const DATA = JSON.parse(document.getElementById("map-data").textContent);
  const SVG_NS = "http://www.w3.org/2000/svg";
  const svg = document.getElementById("map");
  const viewport = svg.querySelector(".viewport");
  const edgesG = document.getElementById("edges");
  const nodesG = document.getElementById("nodes");
  const panelHead = document.getElementById("panel-head");
  const panelBody = document.getElementById("panel-body");
  const crumbs = document.getElementById("crumbs");
  const empty = document.getElementById("empty");

  const CARD_W = 176, CARD_H = 60, COL_GAP = 110, ROW_GAP = 44;
  const state = { view: "overview", module: null, filter: "all", selected: null, needsFit: true, tx: 0, ty: 0, k: 1 };
  const KIND_LABEL = { domain: "domain", entrypoint: "entrypoint", service: "service", repository: "repository", gateway: "gateway", channel: "channel", library: "library", application: "app", customer: "actor" };
  const ARROW_BY_STATUS = { matched: "ok", undeclared_dependency: "bad", missing_in_code: "warn", intra: "intra" };

  // ---------- 筛选与可见性 ----------

  function visibleEdges() {
    const hideShared = state.filter === "hide-shared";
    return DATA.edges.filter((edge) => {
      if (hideShared && (edge.source === "shared" || edge.target === "shared")) return false;
      if (state.filter === "drift" && edge.status === "matched") return false;
      return true;
    });
  }
  function visibleModules() {
    const edges = visibleEdges();
    const names = new Set(edges.flatMap((edge) => [edge.source, edge.target]));
    if (state.filter !== "drift") DATA.modules.forEach((module) => names.add(module.name));
    if (state.filter === "hide-shared") names.delete("shared");
    return DATA.modules.filter((module) => names.has(module.name));
  }

  // ---------- 布局 ----------

  /* 总图：分层有向布局。列 = 最长路径层级；同一列内按出度排序。
     为了避免跨列长边穿过中间卡片，每条边的出口/入口 y 不固定在中点，
     而是按「目标相对来源的行偏移」在卡片高度内分散，并让弧线绕过中间列。 */
  function layoutOverview(nodes, edges) {
    const byName = Object.fromEntries(nodes.map((node) => [node.name, node]));
    const inDeg = {}, outDeg = {};
    nodes.forEach((node) => { inDeg[node.name] = 0; outDeg[node.name] = 0; });
    edges.forEach((edge) => { if (byName[edge.source] && byName[edge.target]) { outDeg[edge.source]++; inDeg[edge.target]++; } });
    const level = {}, visiting = new Set();
    function computeLevel(name) {
      if (level[name] != null) return level[name];
      if (visiting.has(name)) return 0;
      visiting.add(name);
      let depth = 0;
      edges.forEach((edge) => { if (edge.target === name && byName[edge.source]) depth = Math.max(depth, computeLevel(edge.source) + 1); });
      visiting.delete(name);
      level[name] = depth;
      return depth;
    }
    nodes.forEach((node) => computeLevel(node.name));
    const columns = {};
    nodes.forEach((node) => { (columns[level[node.name]] ||= []).push(node); });
    Object.values(columns).forEach((column) => column.sort((a, b) => (outDeg[b.name] - outDeg[a.name]) || (inDeg[b.name] - inDeg[a.name]) || a.name.localeCompare(b.name)));
    const position = {};
    const maxRows = Math.max(...Object.values(columns).map((column) => column.length));
    const height = maxRows * (CARD_H + ROW_GAP);
    Object.entries(columns).forEach(([colIndex, column]) => {
      const colHeight = column.length * (CARD_H + ROW_GAP);
      const offset = (height - colHeight) / 2;
      column.forEach((node, rowIndex) => { position[node.name] = { x: colIndex * (CARD_W + COL_GAP), y: offset + rowIndex * (CARD_H + ROW_GAP), col: Number(colIndex) }; });
    });
    return { position, width: (Math.max(...Object.keys(columns).map(Number)) + 1) * (CARD_W + COL_GAP), height };
  }

  /* 下钻：两列结构。左列 = 当前模块（顶部）+ 内部子元素（其下）；
     右列 = 直接相连的外部模块，均匀分布以保留上下文。
     边统一从左流向右，避免长边绕行穿过卡片。 */
  function layoutDrill(nodes, edges, moduleName) {
    const children = nodes.filter((node) => node.sub);
    const externals = nodes.filter((node) => node.external);
    const position = {};
    const colX = { left: 0, right: CARD_W + COL_GAP * 1.4 };
    const leftCount = 1 + children.length;
    const rows = Math.max(leftCount, externals.length, 1);
    const height = rows * (CARD_H + ROW_GAP);
    position[moduleName] = { x: colX.left, y: (height - leftCount * (CARD_H + ROW_GAP)) / 2 };
    children.forEach((node, index) => { position[node.name] = { x: colX.left, y: position[moduleName].y + (index + 1) * (CARD_H + ROW_GAP) }; });
    const rightBlock = externals.length * (CARD_H + ROW_GAP);
    const rightTop = (height - rightBlock) / 2;
    externals.forEach((node, index) => { position[node.name] = { x: colX.right, y: rightTop + index * (CARD_H + ROW_GAP) }; });
    return { position, width: (CARD_W + COL_GAP * 1.4) + CARD_W, height };
  }

  function cssEscape(value) { return (window.CSS && CSS.escape) ? CSS.escape(value) : String(value).replace(/[^a-zA-Z0-9_-]/g, "\\$&"); }

  /* 边的端口：按目标相对来源的纵向偏移决定出口位置，让多条边在卡片边缘分散而不是全部重叠在中点。
     总图与下钻都是左→右流向：从来源右边缘出、目标左边缘入。 */
  function ports(source, target, index, total) {
    const spread = total > 1 ? (index - (total - 1) / 2) * Math.min(16, 36 / total) : 0;
    return {
      sx: source.x + CARD_W,
      sy: source.y + CARD_H / 2 + spread,
      tx: target.x,
      ty: target.y + CARD_H / 2 + spread,
    };
  }

  function edgePath(source, target, index, total, span) {
    const p = ports(source, target, index, total);
    const dx = Math.max(48, Math.abs(p.tx - p.sx) * (span > 1 ? 0.62 : 0.5));
    // 跨越多列的边抬高弧度，从中间卡片的上方或下方绕过，而不是水平穿过
    const lift = span > 1 ? (index % 2 === 0 ? -1 : 1) * (18 + 10 * index) : 0;
    return `M${p.sx},${p.sy} C${p.sx + dx},${p.sy + lift} ${p.tx - dx},${p.ty + lift} ${p.tx},${p.ty}`;
  }

  /* 显示宽度：中文等全角字符按 2 计。 */
  function displayWidth(text) { let width = 0; for (const character of text) width += character.charCodeAt(0) > 0xff ? 2 : 1; return width; }
  function truncateWidth(text, maxWidth) {
    let width = 0, result = "";
    for (const character of text) { width += character.charCodeAt(0) > 0xff ? 2 : 1; if (width > maxWidth) return result + "…"; result += character; }
    return result;
  }

  // ---------- 渲染 ----------

  function el(tag, attrs, text) {
    const node = document.createElementNS(SVG_NS, tag);
    Object.entries(attrs || {}).forEach(([key, value]) => node.setAttribute(key, value));
    if (text != null) node.textContent = text;
    return node;
  }

  function displayName(node) {
    if (node.sub) return node.name.split(".").pop(); // 子元素只显示短名，FQN 放 kind 行与面板
    return node.name;
  }

  function render() {
    edgesG.textContent = ""; nodesG.textContent = "";
    const isOverview = state.view === "overview";
    const edges = isOverview ? visibleEdges() : drilldownEdges(state.module);
    const nodes = isOverview
      ? visibleModules().map((module) => ({ name: module.name, kind: "domain", description: module.description, elementCount: module.elementCount, external: false, drift: edges.some((edge) => edge.status !== "matched" && (edge.source === module.name || edge.target === module.name)) }))
      : drilldownNodes(state.module, edges);
    empty.style.display = nodes.length ? "none" : "flex";
    if (!nodes.length) { renderCrumbs(); return; }
    const internalEdges = edges.filter((edge) => nodes.some((node) => node.name === edge.source) && nodes.some((node) => node.name === edge.target));
    const layout = isOverview ? layoutOverview(nodes, internalEdges) : layoutDrill(nodes, internalEdges, state.module);
    const { position } = layout;
    nodes.forEach((node) => { node.pos = position[node.name]; });

    // 同一来源的多条边按目标列排序后依次分配端口与弧度
    const grouped = {};
    internalEdges.forEach((edge) => { (grouped[edge.source] ||= []).push(edge); });
    Object.values(grouped).forEach((list) => list.sort((a, b) => (position[a.target].col ?? 0) - (position[b.target].col ?? 0) || a.target.localeCompare(b.target)));

    internalEdges.forEach((edge) => {
      const source = position[edge.source], target = position[edge.target];
      const siblings = grouped[edge.source];
      const index = siblings.indexOf(edge);
      const span = isOverview ? Math.abs((target.col ?? 0) - (source.col ?? 0)) : 1;
      const g = el("g", { class: `edge ${edge.status}` + (state.selected && state.selected.type === "edge" && state.selected.key === edgeKey(edge) ? " selected" : ""), "data-key": edgeKey(edge) });
      const d = edgePath(source, target, index, siblings.length, span);
      g.appendChild(el("path", { class: "hit", d }));
      g.appendChild(el("path", { class: "line", d, "marker-end": `url(#arrow-${ARROW_BY_STATUS[edge.status] || "ok"})` }));
      const evidenceCount = edge.declared.length + edge.observed.length;
      const midX = (source.x + CARD_W + target.x) / 2, midY = (ports(source, target, index, siblings.length).sy + ports(source, target, index, siblings.length).ty) / 2;
      const badge = el("g", { class: "badge" });
      badge.appendChild(el("rect", { class: "badge-bg", x: midX - 13, y: midY - 9, width: 26, height: 18, rx: 9 }));
      badge.appendChild(el("text", { class: "count", x: midX, y: midY + 3.5, "text-anchor": "middle" }, String(evidenceCount)));
      g.appendChild(badge);
      if (edge.status === "undeclared_dependency") g.appendChild(el("text", { class: "alert", x: midX, y: midY - 14, "text-anchor": "middle" }, "⚠ 违规"));
      g.addEventListener("click", (event) => { event.stopPropagation(); select({ type: "edge", key: edgeKey(edge) }); });
      edgesG.appendChild(g);
    });

    nodes.forEach((node) => {
      const g = el("g", { class: `node${node.external ? " external" : ""}${node.name === "shared" ? " is-shared" : ""}${node.drift ? " has-drift" : ""}${state.selected && state.selected.type === "node" && state.selected.key === node.name ? " selected" : ""}`, "data-name": node.name, transform: `translate(${node.pos.x},${node.pos.y})` });
      g.appendChild(el("rect", { class: "card", width: CARD_W, height: CARD_H, rx: 8 }));
      g.appendChild(el("text", { class: "kind", x: 12, y: 16 }, (KIND_LABEL[node.kind] || node.kind) + (node.elementCount ? ` · ${node.elementCount} 元素` : "") + (node.external ? " · 外部" : "")));
      g.appendChild(el("text", { class: "name", x: 12, y: 34 }, truncateWidth(displayName(node), CARD_W - 24)));
      if (node.description) g.appendChild(el("text", { class: "desc", x: 12, y: 49 }, truncateWidth(node.description, CARD_W - 24)));
      if (node.drift) g.appendChild(el("text", { class: "drift-flag", x: CARD_W - 12, y: 20, "text-anchor": "end", fill: "var(--bad)" }, "⚠"));
      g.addEventListener("click", (event) => { event.stopPropagation(); if (!node.external && !node.sub) openModule(node.name); else if (node.sub) select({ type: "sub", key: node.name }); else select({ type: "module", key: node.name }); });
      nodesG.appendChild(g);
    });

    if (!isOverview) {
      nodesG.querySelectorAll(".node").forEach((g) => { if (g.dataset.name !== state.module) g.classList.add("dim"); });
      const current = nodesG.querySelector(`.node[data-name="${cssEscape(state.module)}"]`); if (current) current.classList.remove("dim");
    }
    if (state.needsFit) {
      fitToContent(layout.width, layout.height, true);
      state.needsFit = false;
    }
    renderCrumbs();
  }

  function drilldownNodes(moduleName, edges) {
    const moduleElement = findModuleElement(moduleName);
    const children = moduleElement ? (moduleElement.children || []) : [];
    const nodes = [];
    const externals = new Set();
    edges.forEach((edge) => { if (edge.source === moduleName) externals.add(edge.target); if (edge.target === moduleName) externals.add(edge.source); });
    externals.forEach((name) => nodes.push({ name, kind: "domain", external: true, description: (DATA.modules.find((module) => module.name === name) || {}).description }));
    nodes.push({ name: moduleName, kind: "domain", description: (DATA.modules.find((module) => module.name === moduleName) || {}).description, external: false, drift: false });
    children.forEach((child) => nodes.push({ name: child.fqn, kind: child.kind, description: child.description, external: false, sub: true }));
    return nodes;
  }
  function findModuleElement(moduleName) {
    let found = null;
    (function walk(nodes) { nodes.forEach((node) => { if (node.module === moduleName && node.kind === "domain" && !found) found = node; walk(node.children || []); }); })(DATA.tree);
    return found;
  }
  function drilldownEdges(moduleName) {
    const cross = visibleEdges().filter((edge) => edge.source === moduleName || edge.target === moduleName);
    const moduleElement = findModuleElement(moduleName);
    const children = moduleElement ? (moduleElement.children || []) : [];
    const childNames = new Set(children.map((child) => child.fqn));
    const intra = DATA.intraRelations.filter((relation) => childNames.has(relation.source) || childNames.has(relation.target));
    const edges = cross.map((edge) => ({ ...edge }));
    intra.forEach((relation) => {
      const source = childNames.has(relation.source) ? relation.source : moduleName;
      const target = childNames.has(relation.target) ? relation.target : moduleName;
      if (source === target) return;
      edges.push({ source, target, status: "intra", declared: [{ source: relation.source, target: relation.target, title: relation.title, line: relation.line }], observed: [], intra: true });
    });
    return edges;
  }

  function edgeKey(edge) { return `${edge.source}→${edge.target}`; }
  function truncate(text, max) { return text.length > max ? text.slice(0, max - 1) + "…" : text; }

  // ---------- 视图切换 ----------

  function resetPanel() {
    panelHead.innerHTML = "";
    panelBody.innerHTML = `<div class="placeholder">点击一条连线查看 Declared / Observed 证据；点击模块卡片进入下钻视图。</div>`;
  }
  function openModule(name) {
    state.view = "module"; state.module = name; state.selected = null; state.filter = "all"; state.needsFit = true;
    syncFilterButtons(); render(); select({ type: "module", key: name });
  }
  function openOverview() { state.view = "overview"; state.module = null; state.selected = null; state.needsFit = true; render(); resetPanel(); }
  function renderCrumbs() {
    crumbs.textContent = "";
    const root = document.createElement("button"); root.textContent = "总图"; root.addEventListener("click", openOverview);
    crumbs.appendChild(root);
    if (state.view === "module") {
      const sep = document.createElement("span"); sep.className = "sep"; sep.textContent = "/";
      const current = document.createElement("span"); current.className = "current"; current.textContent = state.module;
      crumbs.append(sep, current);
    }
  }

  // ---------- 证据面板 ----------

  function select(target) {
    state.selected = target; render();
    if (target.type === "edge") {
      const edges = state.view === "overview" ? visibleEdges() : drilldownEdges(state.module);
      const edge = edges.find((item) => edgeKey(item) === target.key);
      if (edge) renderEdgePanel(edge);
    } else if (target.type === "module" || target.type === "sub" || target.type === "external") {
      renderNodePanel(target.key, target.type);
    }
  }

  function esc(text) { return String(text).replace(/[&<>"]/g, (character) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[character])); }
  const STATUS_LABEL = { matched: "matched · 已核验一致", undeclared_dependency: "undeclared_dependency · 代码有、图没有", missing_in_code: "missing_in_code · 图有、代码没有", intra: "not_reconciled · 模块内关系（未参与对账）" };

  function renderEdgePanel(edge) {
    panelHead.innerHTML = `<h2>${esc(short(edge.source))} → ${esc(short(edge.target))}</h2><span class="status ${edge.status}">${STATUS_LABEL[edge.status] || esc(edge.status)}</span>`;
    const declaredHtml = edge.declared.length
      ? edge.declared.map((ref) => `<div class="evidence"><div class="title">${ref.title ? esc(ref.title) : "（无标题）"}</div><div class="where">${esc(ref.source)} → ${esc(ref.target)}</div><div class="where">${esc(DATA.model)}:${ref.line}</div></div>`).join("")
      : `<div class="none">模型中没有这条关系的声明。</div>`;
    const observedHtml = edge.observed.length
      ? edge.observed.map((item) => `<div class="evidence"><div class="where">${esc(item.file)}:${item.line}</div><pre>${esc(item.statement)}</pre></div>`).join("")
      : `<div class="none">源码中没有观测到对应的 import。</div>`;
    let diag;
    if (edge.intra) diag = `<div class="diag info">模块内关系（仅 declared）：只用于视图展示，不参与跨模块对账，也不代表已核验（见 Not Reconciled 面板的 intra-module 条目）。</div>`;
    else if (edge.status === "undeclared_dependency") diag = `<div class="diag">架构漂移：代码中存在这条依赖，但模型未声明。按 GLOSSARY 红线，两层互不改写——由人决定是修改代码、还是在模型中补声明。</div>`;
    else if (edge.status === "missing_in_code") diag = `<div class="diag warn">图纸过时：模型声明了这条依赖，但源码中没有观测到。可能是代码已删除该依赖而模型未更新，也可能是依赖通过回调 / 动态导入等本对账器观测不到的方式实现。</div>`;
    else diag = `<div class="diag ok">一致：模型声明与代码观测吻合，共 ${edge.declared.length} 条声明、${edge.observed.length} 条代码证据。</div>`;
    panelBody.innerHTML = `
      <div class="section declared"><h3>Declared · 设计声明 <span class="tag">${edge.declared.length}</span></h3>${declaredHtml}</div>
      <div class="section observed"><h3>Observed · 代码事实 <span class="tag">${edge.observed.length}</span></h3>${observedHtml}</div>
      <div class="section"><h3>诊断</h3>${diag}</div>`;
  }
  function short(fqn) {
    const owner = DATA.modules.find((module) => module.fqn && fqn.startsWith(`${module.fqn}.`));
    return owner ? fqn.slice(owner.fqn.length + 1) : fqn;
  }

  function renderNodePanel(name, type) {
    const module = DATA.modules.find((item) => item.name === name);
    if (type === "sub") {
      const element = findElement(name);
      panelHead.innerHTML = `<h2>${esc(element ? element.name : name)}</h2><span class="status matched">${esc(element ? element.kind : "element")}</span>`;
      const links = element && element.links ? element.links : [];
      const intra = DATA.intraRelations.filter((relation) => relation.source === name || relation.target === name);
      panelBody.innerHTML = `
        <div class="module-meta">${element && element.description ? esc(element.description) : "（无描述）"}<br>全限定名 <span class="v">${esc(name)}</span><br>模型位置 ${esc(DATA.model)}:${element ? element.line : "?"}</div>
        <div class="section"><h3>源码链接</h3>${links.length ? links.map((link) => `<div class="evidence"><div class="where">${esc(link)}</div></div>`).join("") : `<div class="none">模型未提供 link。</div>`}</div>
        <div class="section"><h3>模块内关系 <span class="tag">${intra.length}</span></h3>${intra.length ? intra.map((relation) => `<div class="evidence"><div class="where">${esc(short(relation.source))} → ${esc(short(relation.target))}</div><div class="title">${relation.title ? esc(relation.title) : ""} · model:${relation.line}</div></div>`).join("") : `<div class="none">无。</div>`}</div>`;
      return;
    }
    if (!module) { panelBody.innerHTML = `<div class="placeholder">该外部模块的详情请在总图中点击查看。</div>`; return; }
    const outgoing = DATA.edges.filter((edge) => edge.source === name), incoming = DATA.edges.filter((edge) => edge.target === name);
    const drift = [...outgoing, ...incoming].filter((edge) => edge.status !== "matched");
    panelHead.innerHTML = `<h2>${esc(name)}</h2><span class="status ${drift.length ? "undeclared_dependency" : "matched"}">${drift.length ? `漂移 ${drift.length}` : "零漂移"}</span>`;
    const list = (edges) => edges.length
      ? edges.map((edge) => `<div class="evidence"><div class="where">${esc(edge.source)} → ${esc(edge.target)}</div><div class="title">${STATUS_LABEL[edge.status]}${edge.observed.length ? ` · 代码证据 ${edge.observed.length}` : ""}${edge.declared.length ? ` · 声明 ${edge.declared.length}` : ""}</div></div>`).join("")
      : `<div class="none">无。</div>`;
    panelBody.innerHTML = `
      <div class="module-meta">${module.description ? esc(module.description) : ""}<br>模型元素 ${module.elementCount} 个</div>
      <div class="section"><h3>出边 · 它依赖谁 <span class="tag">${outgoing.length}</span></h3>${list(outgoing)}</div>
      <div class="section"><h3>入边 · 谁依赖它 <span class="tag">${incoming.length}</span></h3>${list(incoming)}</div>
      ${state.view === "module" ? `<div class="placeholder">画布已切换到该模块的下钻视图：左列为当前模块与内部子组件，右列为直接相连的外部模块（虚线标记）。点击面包屑「总图」返回。</div>` : ""}`;
  }
  function findElement(fqn) {
    let found = null;
    (function walk(nodes) { nodes.forEach((node) => { if (node.fqn === fqn) found = node; walk(node.children || []); }); })(DATA.tree);
    return found;
  }

  // ---------- 摘要条 ----------

  function renderSummary() {
    const summary = DATA.summary;
    document.getElementById("summary").innerHTML = [
      pill("declared", "declared", summary.declared, ""),
      pill("observed", "observed", summary.observed, ""),
      pill("matched", "matched", summary.matched, "matched"),
      pill("undeclared_dependency", "undeclared_dependency", summary.undeclared_dependency, "undeclared_dependency"),
      pill("missing_in_code", "missing_in_code", summary.missing_in_code, "missing_in_code"),
      pill("not_reconciled", "not_reconciled", summary.not_reconciled, "not_reconciled"),
      `<div class="legend"><span><i class="sw"></i>matched 实线</span><span><i class="sw undeclared_dependency"></i>undeclared 红实线</span><span><i class="sw missing_in_code"></i>missing 虚线</span></div>`,
    ].join("");
    document.getElementById("repo-path").textContent = `${DATA.repo} · ${DATA.model}`;
    document.getElementById("nr-count").textContent = String(DATA.notReconciled.length);
    document.getElementById("nr-list").innerHTML = DATA.notReconciled.length
      ? DATA.notReconciled.map((item) => `<div>${esc(item.source)} → ${esc(item.target)} <span class="reason">${esc(item.reason)}</span> (model:${item.line})</div>`).join("")
      : `<div>（空）</div>`;
  }
  function pill(key, label, value, className) { return `<span class="pill ${className}">${label} <b>${value}</b></span>`; }

  // ---------- 缩放 / 平移 ----------

  function applyTransform(animate) {
    viewport.setAttribute("transform", `translate(${state.tx},${state.ty}) scale(${state.k})`);
    if (!animate) { svg.classList.add("no-anim"); requestAnimationFrame(() => svg.classList.remove("no-anim")); }
  }
  function fitToContent(width, height, animate) {
    if (!width || !height) { const box = viewport.getBBox(); width = box.width; height = box.height; if (!width) return; }
    const rect = svg.getBoundingClientRect();
    const padding = 60;
    const k = Math.min(1.1, Math.max(0.35, Math.min((rect.width - padding * 2) / width, (rect.height - padding * 2) / height)));
    state.k = k; state.tx = (rect.width - width * k) / 2; state.ty = (rect.height - height * k) / 2;
    applyTransform(animate);
  }
  svg.addEventListener("wheel", (event) => {
    event.preventDefault();
    const rect = svg.getBoundingClientRect();
    const px = event.clientX - rect.left, py = event.clientY - rect.top;
    const factor = event.deltaY < 0 ? 1.12 : 1 / 1.12;
    const next = Math.min(4, Math.max(0.2, state.k * factor));
    state.tx = px - (px - state.tx) * (next / state.k); state.ty = py - (py - state.ty) * (next / state.k); state.k = next;
    applyTransform(false);
  }, { passive: false });
  let drag = null;
  svg.addEventListener("pointerdown", (event) => { if (event.target.closest(".node, .edge")) return; drag = { x: event.clientX, y: event.clientY, tx: state.tx, ty: state.ty }; svg.classList.add("dragging"); svg.setPointerCapture(event.pointerId); });
  svg.addEventListener("pointermove", (event) => { if (!drag) return; state.tx = drag.tx + (event.clientX - drag.x); state.ty = drag.ty + (event.clientY - drag.y); applyTransform(false); });
  svg.addEventListener("pointerup", () => { drag = null; svg.classList.remove("dragging"); });
  svg.addEventListener("click", (event) => { if (event.target === svg || event.target.closest("#canvas-wrap")) { state.selected = null; render(); resetPanel(); } });
  document.getElementById("reset-view").addEventListener("click", () => { const box = viewport.getBBox(); fitToContent(box.width, box.height, true); });
  document.getElementById("theme").addEventListener("click", (event) => {
    const next = document.documentElement.dataset.theme === "dark" ? "light" : "dark";
    document.documentElement.dataset.theme = next;
    event.currentTarget.textContent = next === "dark" ? "◑ 浅色" : "◐ 深色";
  });
  document.querySelectorAll("#filters button").forEach((button) => button.addEventListener("click", () => {
    state.filter = button.dataset.filter; state.selected = null; state.needsFit = true; syncFilterButtons(); render(); resetPanel();
  }));
  function syncFilterButtons() { document.querySelectorAll("#filters button").forEach((button) => button.classList.toggle("active", button.dataset.filter === state.filter)); }
  window.addEventListener("resize", () => { const box = viewport.getBBox(); fitToContent(box.width, box.height, false); });

  renderSummary();
  render();
})();
