"""Restricted symbolic expressions in a killable subprocess."""

import ast
import multiprocessing as mp
from queue import Empty
from typing import Any, cast


def _compute(action: str, expression: str, variable: str) -> dict[str, Any]:
    import sympy as sp  # type: ignore[import-untyped]

    if len(variable) != 1 or not variable.isalpha():
        raise ValueError("invalid_variable")
    symbol = sp.Symbol(variable, real=True)
    functions = {"sin": sp.sin, "cos": sp.cos, "exp": sp.exp, "log": sp.log, "sqrt": sp.sqrt}

    def visit(node: ast.AST, depth: int = 0) -> Any:
        if depth > 16:
            raise ValueError("expression_too_deep")
        if isinstance(node, ast.Name) and node.id == variable:
            return symbol
        if isinstance(node, ast.Constant) and type(node.value) is int and abs(node.value) <= 100000:
            return sp.Integer(node.value)
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
            return -visit(node.operand, depth + 1)
        if isinstance(node, ast.BinOp):
            left, right = visit(node.left, depth + 1), visit(node.right, depth + 1)
            if isinstance(node.op, ast.Add):
                return left + right
            if isinstance(node.op, ast.Sub):
                return left - right
            if isinstance(node.op, ast.Mult):
                return left * right
            if isinstance(node.op, ast.Div):
                return left / right
            if isinstance(node.op, ast.Pow) and right.is_Integer and abs(int(right)) <= 5:
                return left**right
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and not node.keywords:
            func = functions.get(node.func.id)
            if func and len(node.args) == 1:
                return func(visit(node.args[0], depth + 1))
        raise ValueError("unsupported_symbolic_expression")

    expr = visit(ast.parse(expression, mode="eval").body)
    if action == "solve":
        roots = sp.solve(sp.Eq(expr, 0), symbol)
        if len(roots) > 20:
            raise ValueError("too_many_roots")
        verified = [root for root in roots if sp.simplify(expr.subs(symbol, root)) == 0]
        return {
            "solutions": [str(root) for root in verified],
            "verified": len(verified) == len(roots),
        }
    if action == "differentiate":
        return {"result": str(sp.diff(expr, symbol))}
    if action == "integrate":
        return {"result": str(sp.integrate(expr, symbol))}
    if action == "simplify":
        return {"result": str(sp.simplify(expr))}
    raise ValueError("unsupported_symbolic_action")


def _worker(queue: Any, action: str, expression: str, variable: str) -> None:
    try:
        queue.put({"ok": True, "value": _compute(action, expression, variable)})
    except Exception:
        queue.put({"ok": False, "error": "invalid_symbolic_expression"})


def symbolic(action: str, expression: str, variable: str, timeout: float) -> dict[str, Any]:
    if (
        not expression
        or len(expression) > 200
        or action not in {"solve", "differentiate", "integrate", "simplify"}
    ):
        raise ValueError("invalid_symbolic_request")
    context = mp.get_context("spawn")
    queue = context.Queue(maxsize=1)
    process = context.Process(target=_worker, args=(queue, action, expression, variable))
    process.start()
    process.join(timeout)
    if process.is_alive():
        process.terminate()
        process.join(1)
        queue.close()
        raise ValueError("symbolic_timeout")
    try:
        result = queue.get(timeout=0.5)
    except Empty as exc:
        raise ValueError("symbolic_unavailable") from exc
    finally:
        queue.close()
    if not result["ok"]:
        raise ValueError(result["error"])
    return cast(dict[str, Any], result["value"])
