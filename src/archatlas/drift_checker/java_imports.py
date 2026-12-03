"""Java 源码的依赖语句提取：词法级扫描，不是解析器。

先把注释、字符串字面量、文本块（三个双引号包围的多行字符串）与字符字面量抹成空白（保留换行与位置），
再在剩下的代码上识别三类声明：

- ``package a.b.c;``
- ``import a.b.C;`` / ``import a.b.*;``
- ``import static a.b.C.member;`` / ``import static a.b.C.*;``

因此注释、字符串或文本块里的 ``import`` 文字不会误报。

模块映射约定：项目内部包的**首段**就是 ``--repo`` 下的一级目录名（例如 ``import billing.CalcService;``
对应 ``billing/`` 目录）。标准库（``java.*``、``javax.*``、``jakarta.*``）与三方包首段不会与任何一级
源码目录同名，自然被排除，不需要维护排除清单。

扫描中发现注释、字符串或文本块未闭合时直接报错：此时扫描已经失步，继续下去的结果不可信。
"""
from __future__ import annotations

import re
from collections.abc import Collection
from dataclasses import dataclass

from .js_imports import SourceError

JAVA_SOURCE_SUFFIXES = (".java",)

_PACKAGE = re.compile(r"(?<![\w.])package\s+([\w.]+)\s*;")
_IMPORT = re.compile(r"(?<![\w.])import\s+(static\s+)?([\w]+(?:\s*\.\s*[\w]+)*(?:\s*\.\s*\*)?)\s*;")


@dataclass(frozen=True)
class JavaImport:
    """一条 Java import 声明。"""

    line: int  # import 关键字所在行（1-based）
    statement: str  # 语句原文（连续空白折叠为单个空格）
    imported: str  # 导入的目标（点分名；通配 import 以 * 结尾）
    static: bool  # 是否为 static import


def extract_java_imports(text: str, where: str = "<source>") -> list[JavaImport]:
    """提取一段 Java 源码里的全部 import 声明，按出现顺序返回。"""
    blanked = _blank(text, where)
    found: list[JavaImport] = []
    for match in _IMPORT.finditer(blanked):
        target = re.sub(r"\s+", "", match.group(2))
        found.append(JavaImport(_line(text, match.start()), re.sub(r"\s+", " ", text[match.start() : match.end()]), target, bool(match.group(1))))
    return found


def extract_java_package(text: str, where: str = "<source>") -> str | None:
    """返回源码声明的包名；没有 package 声明（默认包）时返回 None。"""
    blanked = _blank(text, where)
    match = _PACKAGE.search(blanked)
    return match.group(1) if match else None


def resolve_java_import(imported: str, top_level_dirs: Collection[str]) -> str | None:
    """把 import 目标映射为一级模块名；指向标准库或三方包时返回 None。

    只看首段：``billing.CalcService`` → ``billing``，``billing.internal.Helper`` → ``billing``，
    ``billing.*`` → ``billing``。首段不是 ``--repo`` 下的一级源码目录时，视为外部包。
    """
    head = imported.split(".", 1)[0]
    return head if head in top_level_dirs else None


# ---- 词法：抹掉非代码内容 ----


def _blank(text: str, where: str) -> str:
    """返回抹掉注释、字符串、文本块、字符字面量后的等长文本（换行保留）。"""
    out = ["\n" if char == "\n" else " " for char in text]
    index, size = 0, len(text)
    while index < size:
        char = text[index]
        if char == "/" and text.startswith("//", index):
            index = _end_of_line(text, index)
            continue
        if char == "/" and text.startswith("/*", index):
            end = text.find("*/", index + 2)
            if end < 0:
                raise SourceError(f"{where}:{_line(text, index)}: 块注释没有闭合")
            index = end + 2
            continue
        if text.startswith('"""', index):
            end = _end_of_text_block(text, index, where)
            index = end
            continue
        if char == '"':
            index = _end_of_string(text, index, where)
            continue
        if char == "'":
            index = _end_of_char(text, index, where)
            continue
        out[index] = char
        index += 1
    return "".join(out)


def _end_of_text_block(text: str, index: int, where: str) -> int:
    '''文本块 """...""" 的结束位置（不含）。转义 \\""" 不算结束。'''
    position = index + 3
    while position < len(text):
        if text[position] == "\\":
            position += 2
            continue
        if text.startswith('"""', position):
            return position + 3
        position += 1
    raise SourceError(f"{where}:{_line(text, index)}: 文本块没有闭合")


def _end_of_string(text: str, index: int, where: str) -> int:
    """字符串字面量的结束位置（不含）；Java 字符串不能跨行。"""
    position = index + 1
    while position < len(text):
        char = text[position]
        if char == "\\":
            position += 2
            continue
        if char == '"':
            return position + 1
        if char == "\n":
            break
        position += 1
    raise SourceError(f"{where}:{_line(text, index)}: 字符串字面量没有闭合")


def _end_of_char(text: str, index: int, where: str) -> int:
    """字符字面量的结束位置（不含）。"""
    position = index + 1
    while position < len(text):
        char = text[position]
        if char == "\\":
            position += 2
            continue
        if char == "'":
            return position + 1
        if char == "\n":
            break
        position += 1
    raise SourceError(f"{where}:{_line(text, index)}: 字符字面量没有闭合")


def _end_of_line(text: str, index: int) -> int:
    end = text.find("\n", index)
    return len(text) if end < 0 else end


def _line(text: str, index: int) -> int:
    return text.count("\n", 0, index) + 1
