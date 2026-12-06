"""模型路径解析：URL 与 Windows 盘符的区分、绝对本地路径 link 的模块绑定。"""
from __future__ import annotations

from pathlib import Path

import pytest

from spikes.drift_checker.model import is_url, load_declared


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("https://example.com/architecture", True),
        ("http://example.com", True),
        ("mailto:architect@example.com", True),
        ("file:///tmp/model.c4", True),
        ("D:/work/orders", False),  # Windows 盘符（正斜杠）
        ("C:\\work\\orders", False),  # Windows 盘符（反斜杠）
        ("../orders", False),
        ("orders/api.py", False),
        ("", False),
    ],
)
def test_url_detection_does_not_treat_windows_drives_as_schemes(value, expected):
    assert is_url(value) is expected


def test_absolute_local_link_binds_modules(tmp_path):
    """link 写成规范化的本地绝对路径（Windows 下是盘符路径）也必须能绑定模块。"""
    repo = tmp_path / "repo"
    for module in ("orders", "payments"):
        (repo / module).mkdir(parents=True)
        (repo / module / "api.py").write_text("VALUE = 1\n", encoding="utf-8")
    model = tmp_path / "model.c4"
    model.write_text(
        "\n".join(
            [
                "specification {}",
                "model {",
                f"  module orders {{ link {(repo / 'orders').resolve().as_posix()} }}",
                f"  module payments {{ link {(repo / 'payments').resolve().as_posix()} }}",
                "  orders -> payments 'pays'",
                "}",
                "",
            ]
        ),
        encoding="utf-8",
    )

    declared = load_declared(model, repo)

    assert declared.modules == ("orders", "payments")
    assert set(declared.edges) == {("orders", "payments")}


def test_file_uri_link_binds_modules(tmp_path):
    """file URI 是给 LikeC4 的跨盘写法，对账仍要把它当成本地目录。"""
    repo = tmp_path / "repo"
    for module in ("orders", "payments"):
        (repo / module).mkdir(parents=True)
        (repo / module / "api.py").write_text("VALUE = 1\n", encoding="utf-8")
    orders = (repo / "orders").resolve().as_uri()
    payments = (repo / "payments").resolve().as_uri()
    model = tmp_path / "model.c4"
    model.write_text(
        "\n".join(
            [
                "specification {}",
                "model {",
                f"  module orders {{ link {orders} }}",
                f"  module payments {{ link {payments} }}",
                "  orders -> payments 'pays'",
                "}",
                "",
            ]
        ),
        encoding="utf-8",
    )

    declared = load_declared(model, repo)

    assert declared.modules == ("orders", "payments")


def test_https_link_is_still_ignored_for_module_binding(tmp_path):
    repo = tmp_path / "repo"
    (repo / "orders").mkdir(parents=True)
    (repo / "orders" / "api.py").write_text("VALUE = 1\n", encoding="utf-8")
    model = tmp_path / "model.c4"
    model.write_text(
        "\n".join(
            [
                "specification {}",
                "model {",
                "  module orders {",
                "    link https://example.com/orders",
                "  }",
                "}",
                "",
            ]
        ),
        encoding="utf-8",
    )

    with pytest.raises(Exception, match="一级目录"):
        load_declared(model, repo)
