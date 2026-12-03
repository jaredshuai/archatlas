"""Java 源码的依赖语句提取：词法级扫描，不是解析器。

先把注释、字符串字面量、文本块（三个双引号包围的多行字符串）与字符字面量抹成空白（保留换行与位置），
再在剩下的代码上识别三类声明：

- ``package a.b.c;``
- ``import a.b.C;`` / ``import a.b.*;``
- ``import static a.b.C.member;`` / ``import static a.b.C.*;``

因此注释、字符串或文本块里的 ``import`` 文字不会误报。

模块映射约定：``--repo`` 下的一级目录就是模块。若各模块的 ``package`` 声明带有公共前缀
（例如 ``com.example.shop.orders``），则先由 :func:`infer_java_package_prefixes` 自动推断
公共包前缀 ``com.example.shop``，再把 ``import com.example.shop.orders.OrderService;`` 映射到
``orders`` 模块；没有公共前缀的单段包名（如 ``billing``）保持原有行为。标准库
（``java.*``、``javax.*``、``jakarta.*``）与三方包不会落在推断出的前缀之下，自然被排除。

除 ``import`` 外，还识别**代码中的内联全限定名引用**（如
``com.example.shop.billing.InvoiceHelper.create(...)``）：注释、Javadoc、字符串字面量与
文本块在词法层已被抹空，因此不会误报；``package`` 与 ``import`` 语句本身也会被跳过，
避免与 import 证据重复计数。

扫描中发现注释、字符串或文本块未闭合时直接报错：此时扫描已经失步，继续下去的结果不可信。
"""
from __future__ import annotations

import re
from collections import Counter
from collections.abc import Collection, Iterable
from dataclasses import dataclass
from pathlib import Path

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


def infer_java_package_prefixes(files: Iterable[Path], repo: Path) -> tuple[str, ...]:
    """从 ``package`` 声明推断公共包前缀（按长度降序，不含空前缀）。

    对每个 Java 文件，先看它的包名是否以「相对目录的点分形式」结尾：
    ``orders/OrderService.java`` 声明 ``package com.example.shop.orders;`` 时，前缀就是
    ``com.example.shop``；单段包名 ``billing/BillingApi.java`` 声明 ``package billing;`` 时
    前缀为空字符串（不参与匹配，回落到「首段即模块」的旧行为）。

    目录结构与包名不一致的文件不投票，避免把无关前缀混进来。返回多个前缀时按长度降序，
    调用方可以用最长前缀优先匹配。
    """
    votes: Counter[str] = Counter()
    for path in files:
        if path.suffix not in JAVA_SOURCE_SUFFIXES:
            continue
        relative = path.relative_to(repo)
        parts = relative.parts
        if len(parts) < 2:
            continue
        try:
            text = path.read_bytes().decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            raise SourceError(f"{relative.as_posix()}: 不是合法的 UTF-8 文本") from exc
        package = extract_java_package(text, relative.as_posix())
        if package is None:
            continue
        suffix = ".".join(parts[:-1])
        if package == suffix:
            votes[""] += 1
        elif package.endswith("." + suffix):
            votes[package[: -(len(suffix) + 1)]] += 1
    ordered = sorted(votes, key=lambda prefix: (-len(prefix), prefix))
    return tuple(prefix for prefix in ordered if prefix)


def resolve_java_import(
    imported: str,
    top_level_dirs: Collection[str],
    package_prefixes: Collection[str] = (),
) -> str | None:
    """把 import 目标映射为一级模块名；指向标准库或三方包时返回 None。

    先尝试已知的公共包前缀：``com.example.shop.orders.OrderService`` 在前缀
    ``com.example.shop`` 下解析为 ``orders``。前缀命中但下一段不是已知模块时直接返回 None
    （它是该命名空间里的非模块类），不再回落到首段判断。没有前缀命中时保持旧行为：
    ``billing.CalcService`` → ``billing``，``billing.internal.Helper`` → ``billing``，
    ``billing.*`` → ``billing``；首段不是 ``--repo`` 下的一级源码目录时视为外部包。
    """
    for prefix in package_prefixes:
        if not prefix:
            continue
        if imported == prefix or imported.startswith(prefix + "."):
            rest = imported[len(prefix) + 1 :] if imported.startswith(prefix + ".") else ""
            head = rest.split(".", 1)[0]
            return head if head in top_level_dirs else None
    head = imported.split(".", 1)[0]
    return head if head in top_level_dirs else None


def extract_java_dependencies(
    text: str,
    top_level_dirs: Collection[str],
    package_prefixes: Collection[str] = (),
    where: str = "<source>",
) -> list[tuple[int, str, str]]:
    """产出一条 Java 源码里的全部内部依赖：(行号, 语句原文, 目标模块)。

    同时覆盖 ``import``（普通 / static / 通配）与代码中的内联全限定名引用。
    注释、字符串、文本块里的内容由词法层排除。
    """
    dependencies: list[tuple[int, str, str]] = []
    for statement in extract_java_imports(text, where):
        target = resolve_java_import(statement.imported, top_level_dirs, package_prefixes)
        if target is not None:
            dependencies.append((statement.line, statement.statement, target))
    dependencies.extend(_inline_fqn_dependencies(text, top_level_dirs, package_prefixes, where))
    return dependencies


# ---- 内联全限定名引用 ----


_FQN_CHAIN = r"(?:\.[A-Za-z_$][\w$]*)*"


def _inline_fqn_dependencies(
    text: str,
    top_level_dirs: Collection[str],
    package_prefixes: Collection[str],
    where: str,
) -> list[tuple[int, str, str]]:
    """扫描代码里的 ``<prefix>.<module>...`` 内联引用，跳过 package / import 语句。"""
    prefixes = [prefix for prefix in package_prefixes if prefix]
    if not prefixes or not top_level_dirs:
        return []
    blanked = _blank(text, where)
    covered = [match.span() for match in _PACKAGE.finditer(blanked)]
    covered.extend(match.span() for match in _IMPORT.finditer(blanked))

    found: list[tuple[int, str, str]] = []
    seen: set[tuple[int, int]] = set()
    for prefix in prefixes:
        pattern = re.compile(r"(?<![\w$.])" + re.escape(prefix) + r"\.([A-Za-z_$][\w$]*)" + _FQN_CHAIN)
        for match in pattern.finditer(blanked):
            module = match.group(1)
            if module not in top_level_dirs or match.span() in seen:
                continue
            if any(start <= match.start() < end for start, end in covered):
                continue
            seen.add(match.span())
            found.append((_line(text, match.start()), text[match.start() : match.end()], module))
    return found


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
