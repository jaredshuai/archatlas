"""单文件 HTML 的离线外链审计。

除了 ``<script src``、``href="http`` 和 ``src="http``，还要抓 CSS ``url(http``，
以及内联脚本里的动态 ``import("https://...")`` / ``import(`https://...`)``。
LikeC4 / ReactLikeC4 默认注入的 IBM Plex 字体会带 7 个 jsDelivr 地址，只查标签属性会漏掉。
官方单文件包还会懒加载 mermaid：``import(https://cdn.jsdelivr.net/npm/mermaid@...)``。
这一处先改写成 ``data:`` stub，其它未知的动态 ``import(http...)`` 仍然硬拦截。
``xmlns="http://www.w3.org/2000/svg"`` 不是网络请求，不在这些规则里。
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import quote

_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("script-src", re.compile(r"<script\b[^>]*\bsrc\s*=", re.IGNORECASE)),
    ("href-http", re.compile(r"""\bhref\s*=\s*['"]https?://""", re.IGNORECASE)),
    ("src-http", re.compile(r"""\bsrc\s*=\s*['"]https?://""", re.IGNORECASE)),
    ("css-url-http", re.compile(r"""url\(\s*['"]?https?://""", re.IGNORECASE)),
    # 只认动态 import( 后面立刻是 http(s) 字符串。相对路径和变量名不算外链。
    (
        "dynamic-import-http",
        re.compile(r"""(?<![\w.])import\s*\(\s*(['"`])https?://""", re.IGNORECASE),
    ),
)
# 内联脚本的正文里常有「拼一个 <script src>」的模板字符串。那不是浏览器会去拉的标签。
_INLINE_SCRIPT = re.compile(
    r"<script\b(?![^>]*\bsrc\s*=)[^>]*>.*?</script>",
    re.IGNORECASE | re.DOTALL,
)
_CSS_URL_HTTP = re.compile(r"""url\(\s*(['"]?)https?://[^)'"]*\1\s*\)""", re.IGNORECASE)
# LikeC4 1.61.1 单文件构建无条件带上的 mermaid 懒加载。只改写这一处 CDN，其它 http import 留给审计。
_MERMAID_DYNAMIC_IMPORT = re.compile(
    r"""(?<![\w.])import\s*\(\s*(['"`])https?://cdn\.jsdelivr\.net/npm/mermaid@[^'"`]*\1\s*\)""",
    re.IGNORECASE,
)
_MERMAID_STUB = (
    'import("data:text/javascript;charset=utf-8,'
    + quote("throw new Error('离线未打包 mermaid')", safe="")
    + '")'
)


@dataclass(frozen=True)
class OfflineHit:
    """一处外链。``excerpt`` 只保留命中点附近的一小段。"""

    kind: str
    excerpt: str

    def to_dict(self) -> dict[str, str]:
        """序列化成门禁报告里的一条 hit。"""
        return {"kind": self.kind, "excerpt": self.excerpt}


def audit_offline_html(html: str) -> tuple[OfflineHit, ...]:
    """返回全部外链命中。空元组表示这份 HTML 可以通过离线门禁。

    ``<script src`` 只认真正的标签。内联脚本里用来拼 DOM 的模板字符串不算外链。
    ``src="http``、``href="http``、CSS ``url(http`` 和动态 ``import(`` 外链仍然全文扫描，
    字体地址和 CDN 模块常写在脚本常量里。
    """
    inline_scripts = _inline_script_spans(html)
    hits: list[OfflineHit] = []
    for kind, pattern in _PATTERNS:
        for match in pattern.finditer(html):
            if kind == "script-src" and _inside(inline_scripts, match.start()):
                continue
            start = max(0, match.start() - 24)
            excerpt = html[start : match.end() + 48].replace("\n", " ")[:180]
            hits.append(OfflineHit(kind, excerpt))
            if len(hits) >= 50:
                return tuple(hits)
    return tuple(hits)


def _inline_script_spans(html: str) -> tuple[tuple[int, int], ...]:
    """内联 ``<script>``（没有 src）从开头到结束标签的区间。"""
    return tuple((match.start(), match.end()) for match in _INLINE_SCRIPT.finditer(html))


def _inside(spans: tuple[tuple[int, int], ...], index: int) -> bool:
    """``index`` 是否落在某个区间里。"""
    return any(start <= index < end for start, end in spans)


def neutralize_external_css_urls(html: str) -> str:
    """把 CSS ``url(http...)`` 换成空的 ``url()``。

    官方单文件构建会注入 jsDelivr 字体。交付文件必须先去掉这些地址，再跑
    ``audit_offline_html``；脚本或其它 http 资源换不掉，门禁仍然失败。
    """
    return _CSS_URL_HTTP.sub("url()", html)


def neutralize_external_dynamic_imports(html: str) -> str:
    """把已知的 LikeC4 mermaid CDN 动态 import 改写成本地 ``data:`` stub。

    用到 mermaid 视图时，浏览器执行这段 stub，抛出「离线未打包 mermaid」。
    其它 ``import(https://...)`` 原样留下，交给 ``audit_offline_html`` 硬拦截。
    调用方要在审计之前调用本函数。
    """
    return _MERMAID_DYNAMIC_IMPORT.sub(_MERMAID_STUB, html)
