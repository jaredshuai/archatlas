"""TS/JS 源码的依赖语句提取：词法级扫描，不是解析器。

先把注释、字符串字面量、模板文本与正则字面量抹成空白（保留换行与位置），
再在剩下的代码上识别五种依赖语句。因此注释或普通字符串里的 ``import`` 文字不会误报：

- ``import ... from '...'``（含 ``import type ... from`` 与多行写法）
- ``import '...'``（副作用导入）
- ``export ... from '...'``（含 ``export type ... from``）
- ``import('...')``（动态导入）
- ``require('...')``（含 ``require.resolve('...')`` 与 TS 的 ``import x = require('...')``）

扫描中发现字符串、注释或模板字面量未闭合时直接报错：此时扫描已经失步，
继续下去的结果不可信。
"""
from __future__ import annotations

import posixpath
import re
from bisect import bisect_left
from collections.abc import Collection
from dataclasses import dataclass

JS_SOURCE_SUFFIXES = (".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs")


class SourceError(Exception):
    """源码无法可靠扫描（如字符串、注释或模板字面量未闭合）。"""


@dataclass(frozen=True)
class JsImport:
    """一条 TS/JS 依赖语句。"""

    line: int  # 语句关键字所在行（1-based）
    statement: str  # 语句原文切片（到说明符为止），连续空白折叠为单个空格
    specifier: str  # 模块说明符原文，不解码转义


# 这些关键字之后出现的 / 一定开始一个正则字面量，而不是除号
_REGEX_KEYWORDS = frozenset(
    [
        "return", "typeof", "instanceof", "in", "of", "new", "delete", "void",
        "throw", "case", "do", "else", "yield", "await",
    ]
)
_IDENTIFIER_CHAR = re.compile(r"[\w$]")
_IDENTIFIER = re.compile(r"(?:[^\W\d]|[$])[\w$]*")
_KEYWORD = re.compile(r"(?<![A-Za-z0-9_$.])(import|export)\b")
_REQUIRE = re.compile(r"(?<![A-Za-z0-9_$.])require\s*(?:\.\s*resolve\s*)?\(")


def extract_js_imports(text: str, where: str = "<source>") -> list[JsImport]:
    """提取一段 TS/JS 源码里的全部依赖语句，按出现顺序返回。"""
    blanked, strings = _blank(text, where)
    starts = [start for start, _ in strings]
    found: dict[int, JsImport] = {}

    def record(begin: int, literal: tuple[int, int]) -> None:
        statement = re.sub(r"\s+", " ", text[begin : literal[1]])
        found[begin] = JsImport(_line(text, begin), statement, text[literal[0] + 1 : literal[1] - 1])

    for match in _REQUIRE.finditer(blanked):
        literal = _literal_after(blanked, strings, starts, match.end())
        if literal:
            record(match.start(), literal)

    for match in _KEYWORD.finditer(blanked):
        keyword, begin, end = match.group(1), match.start(), match.end()
        after = _skip_space(blanked, end)
        if after < len(blanked) and blanked[after] == "(":
            literal = _literal_after(blanked, strings, starts, after + 1) if keyword == "import" else None
        else:
            literal = _literal_after(blanked, strings, starts, end) if keyword == "import" else None  # import '...'
            if literal is None:
                literal = _specifier_of_clause(blanked, strings, starts, end)
        if literal:
            record(begin, literal)
    return [found[begin] for begin in sorted(found)]


def resolve_js_specifier(specifier: str, importer: str, top_level_dirs: Collection[str]) -> str | None:
    """把模块说明符映射为仓库内的规范化路径；指向外部包或仓库之外时返回 None。

    - 相对说明符（``./``、``../``）按路径规范化，不检查目标**文件**是否存在：
      语句写在哪里就记在哪条边上，模块内改名不影响结论；但目标一级目录下必须当前有源码，
      目录被整个删掉时这条 import 不再构成对它的依赖，交给对账报 missing_in_code；
    - 裸说明符只有首段与 ``--repo`` 下某个一级源码目录同名时才算内部依赖
      （等价于 baseUrl 解析）；``@scope/...``、``node:...`` 等一律视为外部包。
    """
    if specifier.startswith(("./", "../")):
        path = specifier.split("?", 1)[0].split("#", 1)[0]
        target = posixpath.normpath(posixpath.join(posixpath.dirname(importer), path))
        if target.startswith("..") or "/" not in target:
            return None  # 指向仓库之外，或指向仓库根目录下的散文件（不属于任何模块）
        return target if target.split("/", 1)[0] in top_level_dirs else None
    if specifier.startswith(("/", "#")) or "/" not in specifier:
        return None
    return specifier if specifier.split("/", 1)[0] in top_level_dirs else None


# ---- 词法：抹掉非代码内容 ----


def _blank(text: str, where: str) -> tuple[str, list[tuple[int, int]]]:
    """返回（抹掉非代码内容后的等长文本，字符串字面量的 (起, 止) 列表）。"""
    size = len(text)
    out = ["\n" if char == "\n" else " " for char in text]
    strings: list[tuple[int, int]] = []
    # 栈帧：[状态, 所属模板帧或 None, ${} 内的花括号深度]；状态为 code / tpl / expr
    stack: list[list] = [["code", None, 0]]
    prev_kind: str | None = None  # 上一个有意义的记号：id / punct / str
    prev_text = ""
    prev_end = -1
    index = _end_of_line(text, 0) if text.startswith("#!") else 0  # hashbang 行
    while index < size:
        state, frame, _ = stack[-1]
        char = text[index]
        if state == "tpl":
            if char == "\\":
                index += 2
            elif char == "`":
                stack.pop()
                if not frame[1]:
                    strings.append((frame[0], index + 1))  # 不含 ${} 的模板字面量可以当字符串用
                prev_kind, prev_text = "str", ""
                index += 1
            elif char == "$" and text.startswith("${", index):
                frame[1] = True
                stack.append(["expr", frame, 0])
                prev_kind, prev_text = None, ""
                index += 2
            else:
                index += 1
            continue
        if char == "/" and text.startswith("//", index):
            index = _end_of_line(text, index)
            continue
        if char == "/" and text.startswith("/*", index):
            end = text.find("*/", index + 2)
            if end < 0:
                raise SourceError(f"{where}:{_line(text, index)}: 块注释没有闭合")
            index = end + 2
            continue
        if char in "'\"":
            end = _end_of_string(text, index, where)
            strings.append((index, end))
            index = end
            prev_kind, prev_text = "str", ""
            continue
        if char == "`":
            stack.append(["tpl", [index, False], 0])
            index += 1
            continue
        if state == "expr" and char == "}":
            if stack[-1][2] == 0:
                stack.pop()
                index += 1
                continue
            stack[-1][2] -= 1
        elif state == "expr" and char == "{":
            stack[-1][2] += 1
        if char == "/" and _starts_regex(prev_kind, prev_text):
            end = _end_of_regex(text, index)
            if end is not None:
                index = end
                prev_kind, prev_text = "str", ""  # 正则字面量之后的 / 一定是除号
                continue
        out[index] = char
        if char.isspace():
            index += 1
            continue
        if _IDENTIFIER_CHAR.match(char):
            contiguous = prev_kind == "id" and prev_end == index
            prev_kind, prev_text = "id", (prev_text if contiguous else "") + char
        else:
            prev_kind, prev_text = "punct", char
        prev_end = index + 1
        index += 1
    if len(stack) > 1:
        unclosed = next(frame for _, frame, _ in reversed(stack) if frame is not None)
        raise SourceError(f"{where}:{_line(text, unclosed[0])}: 模板字面量没有闭合")
    return "".join(out), strings


def _starts_regex(prev_kind: str | None, prev_text: str) -> bool:
    """/ 的前面是表达式起点（文件开头、运算符、左括号）或 return 等关键字时，它开始一个正则字面量。"""
    if prev_kind is None:
        return True
    if prev_kind == "id":
        return prev_text in _REGEX_KEYWORDS
    if prev_kind == "str":
        return False
    return prev_text not in ")]}"  # ) ] } 之后按除号处理；`if (x) /re/.test(y)` 是已知盲点


def _end_of_regex(text: str, index: int) -> int | None:
    """正则字面量的结束位置（不含）；遇到换行或文件末尾仍未闭合时返回 None，表示其实是除号。"""
    limit = len(text)
    position = index + 1
    in_class = False
    while position < limit:
        char = text[position]
        if char == "\\":
            position += 2
            continue
        if char == "\n":
            return None
        if char == "[":
            in_class = True
        elif char == "]":
            in_class = False
        elif char == "/" and not in_class:
            position += 1
            while position < limit and text[position].isalpha():  # flags
                position += 1
            return position
        position += 1
    return None


def _end_of_string(text: str, index: int, where: str) -> int:
    """字符串字面量的结束位置（不含）；单双引号字符串不能跨行。"""
    quote = text[index]
    position = index + 1
    while position < len(text):
        char = text[position]
        if char == "\\":
            position += 3 if text.startswith("\r\n", position + 1) else 2
            continue
        if char == quote:
            return position + 1
        if char == "\n":
            break
        position += 1
    raise SourceError(f"{where}:{_line(text, index)}: 字符串字面量没有闭合")


def _end_of_line(text: str, index: int) -> int:
    end = text.find("\n", index)
    return len(text) if end < 0 else end


def _line(text: str, index: int) -> int:
    return text.count("\n", 0, index) + 1


# ---- 语法：在抹掉非代码内容后的文本上识别依赖语句 ----


def _literal_after(
    blanked: str, strings: list[tuple[int, int]], starts: list[int], position: int
) -> tuple[int, int] | None:
    """position 之后紧邻的第一个字符串字面量（中间只能有空白）；没有则返回 None。"""
    index = bisect_left(starts, position)
    if index >= len(starts):
        return None
    start = starts[index]
    return strings[index] if not blanked[position:start].strip() else None


def _specifier_of_clause(
    blanked: str, strings: list[tuple[int, int]], starts: list[int], position: int
) -> tuple[int, int] | None:
    """解析 import / export 的子句部分，返回 from 之后的字符串字面量；不是合法子句时返回 None。"""
    depth = 0
    index = position
    while index < len(blanked):
        char = blanked[index]
        if char.isspace():
            index += 1
            continue
        match = _IDENTIFIER.match(blanked, index)
        if match:
            if match.group() in {"import", "export"} and depth == 0:
                return None
            if match.group() == "from" and depth == 0:
                return _literal_after(blanked, strings, starts, match.end())
            index = match.end()
            continue
        if char in "*,":
            index += 1
            continue
        if char == "{":
            depth += 1
        elif char == "}" and depth > 0:
            depth -= 1
        else:
            return None  # 出现子句之外的记号（= ( ; . 等）：这不是一条 import / export from 语句
        index += 1
    return None


def _skip_space(text: str, position: int) -> int:
    while position < len(text) and text[position].isspace():
        position += 1
    return position
