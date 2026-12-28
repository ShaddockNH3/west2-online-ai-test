"""AST 架构守卫测试：强制锁死标准三层架构的依赖边界，防止后续改动写串层。"""

from __future__ import annotations

import ast
from pathlib import Path

APP_DIR = Path(__file__).resolve().parents[1] / "app"


def _imported_roots(py_file: Path) -> set[str]:
    tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
    roots: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                roots.add(alias.name)
        elif isinstance(node, ast.ImportFrom) and node.module:
            roots.add(node.module)
    return roots


def test_services_do_not_import_fastapi() -> None:
    for py_file in (APP_DIR / "services").glob("*.py"):
        imports = _imported_roots(py_file)
        bad = [m for m in imports if m == "fastapi" or m.startswith("fastapi.")]
        assert not bad, f"{py_file.name} 不得引入 FastAPI: {bad}"


def test_routes_do_not_import_sqlalchemy_or_repositories() -> None:
    for py_file in (APP_DIR / "api" / "routes").glob("*.py"):
        imports = _imported_roots(py_file)
        bad = [
            m
            for m in imports
            if m.startswith("app.repositories")
            or m.startswith("sqlalchemy.orm")
            or m == "httpx"
            or m.startswith("httpx.")
        ]
        assert not bad, f"{py_file.name} 路由层不得直连仓储/ORM/httpx: {bad}"


def test_repositories_never_call_commit() -> None:
    for py_file in (APP_DIR / "repositories").glob("*.py"):
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr == "commit"
            ):
                raise AssertionError(f"{py_file.name}:{node.lineno} 仓储层禁止私自调用 commit()")
