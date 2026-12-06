"""declared 层：解析 LikeC4 模型，提取声明的跨模块关系。

只实现对账需要的 LikeC4 语法子集：
- 元素 ``kind name 'title' { ... }``，可任意嵌套；
- 属性 ``link <uri>`` 等，相对路径以模型文件所在目录为基准；
- 关系 ``a.b -> c.d 'title' { ... }``、``a -[kind]-> c.d``，
  以及元素体内省略来源的 ``-> c.d``。

``specification``、``views`` 等其他顶层块整体跳过。遇到子集之外的写法直接报错而不是静默跳过：
漏读一条已声明的关系，会造成假的 undeclared_dependency / missing_in_code。

模块归属约定：``link`` 指向 ``--repo`` 一级目录的元素是模块元素，它的所有后代元素都归属该模块。
"""
from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlparse

# 元素体或关系体内允许出现的属性关键字；其余「词 + 词」一律按嵌套元素解析
PROPERTY_KEYWORDS = frozenset({"description", "technology", "link", "tags", "note", "notes", "sponsor", "owner"})

# LikeC4 的 link 是不带引号的 URI；带协议头的（https://、mailto: …）不是源码路径。
# 但 Windows 盘符（D:/、C:\）看起来也像 scheme，必须排除，否则绝对路径 link 会被静默跳过。
_URL_RE = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*:")
_DRIVE_RE = re.compile(r"^[A-Za-z]:[/\\]")


def is_url(value: str) -> bool:
    """判断 link 是否为真正的 URL（协议头），Windows 盘符路径不算。"""
    return bool(_URL_RE.match(value)) and not _DRIVE_RE.match(value)


def is_remote_url(value: str) -> bool:
    """http(s)、mailto 等远程 link。``file:`` URI 和盘符路径都算本地路径。"""
    return is_url(value) and not value.lower().startswith("file:")


def resolve_link_path(link: str, model_dir: Path) -> Path | None:
    """把 link 还原成本地绝对路径。远程 URL 返回 None。

    ``file:///D:/repo/orders`` 这种带 schema 的写法是为了让 LikeC4 接受跨盘路径；
    对账时仍要指回 ``--repo`` 里的目录。
    """
    if link.lower().startswith("file:"):
        return _path_from_file_uri(link)
    if is_url(link):
        return None
    return (model_dir / link).resolve()


def _path_from_file_uri(link: str) -> Path:
    """把 ``file:`` URI 转成路径。Windows 盘符在 URI 里多一个前导斜杠。"""
    path = unquote(urlparse(link).path)
    if len(path) >= 3 and path[0] == "/" and path[2] == ":":
        path = path[1:]
    return Path(path)

# 分词：注释 / 字符串 / 关系箭头 / 花括号 / 其余连续字符（含 ../a.py、#tag 这类写法）
# 分号与逗号只是分隔符，不产出词。'-' 只有在后面不是 '->' 或 '[' 时才属于词，保证 a->b 也能切开。
_TOKEN_RE = re.compile(
    r"""(?P<comment>//[^\n]*|/\*(?s:.*?)\*/)
    | (?P<string>'(?:[^'\\\n]|\\.)*'|"(?:[^"\\\n]|\\.)*")
    | (?P<arrow>-\[[^\]\n]*\]->|->)
    | (?P<brace>[{}])
    | (?P<sep>[;,])
    | (?P<word>(?:[^\s'"{};,-]|-(?!->|\[))+)
    """,
    re.VERBOSE,
)


class ModelError(Exception):
    """模型无法解析，或不符合对账约定。"""


@dataclass(frozen=True)
class Token:
    kind: str  # word | string | arrow | brace
    text: str  # string 类型为去掉引号后的内容
    line: int


@dataclass
class Element:
    kind: str
    name: str
    fqn: str  # 全限定名，如 minishop.orders.api
    line: int
    parent: Element | None = None
    links: list[str] = field(default_factory=list)
    module: str | None = None  # 所属模块（一级目录名），由自身或祖先的目录 link 决定
    children: list[Element] = field(default_factory=list)


@dataclass(frozen=True)
class DeclaredRef:
    """一条 declared 依赖在模型中的位置。"""

    source: str  # 来源元素的全限定名
    target: str  # 目标元素的全限定名
    title: str | None  # 关系标题
    line: int  # 关系所在行（1-based）


@dataclass(frozen=True)
class _RawRelation:
    scope: str  # 关系书写位置所在元素的全限定名，用于解析引用
    source: str
    target: str
    title: str | None
    line: int


@dataclass(frozen=True)
class DeclaredGraph:
    """declared 跨模块依赖：键为 (来源模块, 目标模块)。"""

    modules: tuple[str, ...]  # 模型绑定到的全部模块（已排序）
    edges: dict[tuple[str, str], tuple[DeclaredRef, ...]]
    not_reconciled: tuple[dict[str, Any], ...]  # 因模块内关系或端点未绑定模块而不参与对账的关系


def tokenize(text: str) -> list[Token]:
    """把 LikeC4 源码切成带行号的词；注释与分隔符被丢弃。"""
    tokens: list[Token] = []
    pos = 0
    line = 1
    while pos < len(text):
        char = text[pos]
        if char == "\n":
            line += 1
            pos += 1
            continue
        if char.isspace():
            pos += 1
            continue
        match = _TOKEN_RE.match(text, pos)
        if match is None:
            raise ModelError(f"第 {line} 行：无法识别的字符 {char!r}")
        kind = match.lastgroup
        if kind == "string":
            tokens.append(Token(kind, match.group()[1:-1].replace("\\'", "'").replace('\\"', '"'), line))
        elif kind != "comment" and kind != "sep":
            tokens.append(Token(kind, match.group(), line))
        line += match.group().count("\n")
        pos = match.end()
    return tokens


class _Parser:
    """递归下降解析 model 块；其余顶层块跳过。"""

    def __init__(self, tokens: list[Token]) -> None:
        self._tokens = tokens
        self._pos = 0
        self.elements: dict[str, Element] = {}
        self.relations: list[_RawRelation] = []

    def parse(self) -> None:
        while True:
            token = self._peek()
            if token is None:
                return
            if token.kind != "word":
                raise self._fail(f"无法识别的顶层写法 {token.text!r}")
            if token.text == "model":
                self._next()
                self._expect_brace("{")
                self._parse_scope(scope="", owner=None, opened_at=token)
                self._expect_brace("}")
            elif self._at("brace", "{", offset=1):
                self._skip_block()
            else:
                self._skip_rest_of_line(token.line)  # import / global import 等单行语句

    # ---- 语法 ----

    def _parse_scope(self, scope: str, owner: Element | None, opened_at: Token) -> None:
        """解析元素体内的条目，直到配对的 '}'。"""
        while True:
            token = self._peek()
            if token is None:
                raise ModelError(f"第 {opened_at.line} 行开始的块没有闭合")
            if self._at("brace", "}"):
                return
            if token.kind == "arrow":
                if owner is None:
                    raise self._fail("model 顶层的关系必须写明来源元素")
                self._parse_relation(scope=owner.fqn, source=owner.fqn)
            elif token.kind == "word" and self._at("arrow", offset=1):
                source = self._next().text
                self._parse_relation(scope=scope, source=source)
            elif token.kind == "word" and token.text.startswith("#"):
                self._next()  # 标签，如 #deprecated
            elif token.kind == "word" and owner is not None and token.text in PROPERTY_KEYWORDS:
                owner.links.extend(self._parse_property())
            elif token.kind == "word":
                self._parse_element(scope, owner)
            else:
                raise self._fail(f"无法识别的写法 {token.text!r}")

    def _parse_element(self, scope: str, parent: Element | None) -> None:
        kind = self._next()
        if not self._at("word") or self._peek().text in PROPERTY_KEYWORDS:
            raise self._fail(f"元素 {kind.text!r} 后面缺少名称", kind)
        name = self._next()
        fqn = f"{scope}.{name.text}" if scope else name.text
        if fqn in self.elements:
            raise self._fail(f"元素 {fqn!r} 重复定义", name)
        element = Element(kind=kind.text, name=name.text, fqn=fqn, line=name.line, parent=parent)
        self.elements[fqn] = element
        if parent is not None:
            parent.children.append(element)
        if self._at("string"):
            self._next()  # 标题：对账用不到
        if self._at("brace", "{"):
            self._next()
            self._parse_scope(fqn, element, opened_at=name)
            self._expect_brace("}")

    def _parse_property(self) -> list[str]:
        """解析一个属性（如 description '...'、link ../x、tags a b），返回其中的 link 值。"""
        key = self._next().text
        if key == "link":
            value = self._next()
            if value.kind not in {"word", "string"}:
                raise self._fail("link 后面缺少路径或 URL", value)
            return [value.text]
        if self._at("string"):
            self._next()
        else:
            while self._at("word") and self._peek().line == key.line and self._peek().text not in PROPERTY_KEYWORDS:
                self._next()
        return []

    def _parse_relation(self, scope: str, source: str) -> None:
        start = self._peek()
        self._next()  # 箭头，由调用方确认过
        if not self._at("word"):
            raise self._fail("关系箭头后面缺少目标元素")
        target = self._next().text
        if "*" in source or "*" in target:
            raise self._fail("模型里的关系不能用通配符 *", start)
        title = self._next().text if self._at("string") else None
        if self._at("brace", "{"):
            self._next()
            while not self._at("brace", "}"):
                if not (self._at("word") and self._peek().text in PROPERTY_KEYWORDS):
                    raise self._fail("关系体内只允许属性")
                self._parse_property()
            self._next()
        self.relations.append(_RawRelation(scope, source, target, title, start.line))

    # ---- 词法游标 ----

    def _peek(self, offset: int = 0) -> Token | None:
        index = self._pos + offset
        return self._tokens[index] if index < len(self._tokens) else None

    def _next(self) -> Token:
        token = self._peek()
        if token is None:
            raise ModelError("模型意外结束：有块没有闭合")
        self._pos += 1
        return token

    def _at(self, kind: str, text: str | None = None, offset: int = 0) -> bool:
        token = self._peek(offset)
        return token is not None and token.kind == kind and (text is None or token.text == text)

    def _expect_brace(self, text: str) -> Token:
        if not self._at("brace", text):
            raise self._fail(f"期望 {text!r}")
        return self._next()

    def _skip_block(self) -> None:
        """整体跳过一个顶层块（specification / views 等）。"""
        self._next()
        self._expect_brace("{")
        depth = 1
        while depth:
            token = self._next()
            if token.kind == "brace":
                depth += 1 if token.text == "{" else -1

    def _skip_rest_of_line(self, line: int) -> None:
        while self._peek() is not None and self._peek().line == line:
            self._next()

    def _fail(self, message: str, token: Token | None = None) -> ModelError:
        token = token or self._peek()
        where = f"第 {token.line} 行" if token else "文件末尾"
        return ModelError(f"{where}：{message}；本对账器只支持 README 列出的 LikeC4 语法子集")


def load_declared(model_path: Path, repo: Path) -> DeclaredGraph:
    """解析模型文件，返回声明的跨模块依赖；repo 用来判定哪些 link 是模块目录。"""
    parser = _Parser(tokenize(model_path.read_text(encoding="utf-8-sig")))
    parser.parse()
    elements = parser.elements
    _bind_modules(elements.values(), model_path.parent.resolve(), repo.resolve())
    _inherit_modules(element for element in elements.values() if element.parent is None)

    edges: dict[tuple[str, str], list[DeclaredRef]] = {}
    not_reconciled: list[dict[str, Any]] = []
    for raw in parser.relations:
        source = _resolve(elements, raw.source, raw.scope, raw.line)
        target = _resolve(elements, raw.target, raw.scope, raw.line)
        if source.module is None or target.module is None:
            reason = "endpoint not bound to a module"
        elif source.module == target.module:
            reason = "intra-module"
        else:
            reference = DeclaredRef(source.fqn, target.fqn, raw.title, raw.line)
            edges.setdefault((source.module, target.module), []).append(reference)
            continue
        not_reconciled.append({"source": source.fqn, "target": target.fqn, "line": raw.line, "reason": reason})

    modules = tuple(sorted({element.module for element in elements.values() if element.module}))
    if not modules:
        raise ModelError("模型里没有任何元素的 link 指向 --repo 的一级目录，无法确定模块边界")
    return DeclaredGraph(modules, {key: tuple(refs) for key, refs in sorted(edges.items())}, tuple(not_reconciled))


def _resolve(elements: dict[str, Element], ref: str, scope: str, line: int) -> Element:
    """按作用域解析引用：从关系所在元素逐级向外层找，直到全局限定名。"""
    prefix = scope.split(".") if scope else []
    while True:
        candidate = ".".join([*prefix, ref])
        if candidate in elements:
            return elements[candidate]
        if not prefix:
            raise ModelError(f"第 {line} 行：无法解析元素引用 {ref!r}，请写全限定路径")
        prefix.pop()


def _bind_modules(elements: Iterable[Element], model_dir: Path, repo: Path) -> None:
    """把 link 指向 --repo 一级目录的元素标记为模块元素。

    模块绑定是一条声明，不随目录的存亡而变：目录被整个删掉时绑定依然有效，
    它的声明边会因代码里再无对应事实而被对账报成 missing_in_code。
    如果在这里因为目录不存在就放弃绑定，那些关系会被悄悄挪进 not_reconciled，造成假绿。
    """
    for element in elements:
        for link in element.links:
            target = resolve_link_path(link, model_dir)
            if target is None:
                continue
            try:
                relative = target.relative_to(repo)
            except ValueError:
                continue  # 仓库之外：不是本仓库的模块
            if len(relative.parts) != 1:
                if target.is_dir():
                    raise ModelError(f"第 {element.line} 行：模块的 link 必须指向 --repo 的一级目录，而不是 {relative.as_posix()}")
                continue  # 指向子目录里的文件：只是普通链接
            if target.is_dir() or (not target.exists() and not target.suffix):
                element.module = relative.name  # 现存目录，或没有扩展名的不存在路径（已被删除的目录）
            # 其余情况（指向文件或不存在的带扩展名路径）只是普通链接，不是模块绑定


def _inherit_modules(roots: Iterable[Element], inherited: str | None = None) -> None:
    """把模块元素的归属向下传给全部后代。"""
    for element in roots:
        if element.module is None:
            element.module = inherited
        _inherit_modules(element.children, element.module)
