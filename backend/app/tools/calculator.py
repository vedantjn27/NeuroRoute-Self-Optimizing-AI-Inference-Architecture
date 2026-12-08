"""Bounded arithmetic evaluator without Python eval or arbitrary names."""

import ast
import math
import operator
from collections.abc import Callable
from typing import cast

from app.tools.settings import ToolSettings

OPS: dict[type[ast.operator], Callable[[float, float], float]] = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.Pow: operator.pow,
}


def calculate(expression: str, settings: ToolSettings) -> float:
    if not expression or len(expression) > settings.calculator_max_characters:
        raise ValueError("invalid_expression_size")
    root = ast.parse(expression, mode="eval")

    def visit(node: ast.AST, depth: int = 0) -> float:
        if depth > 20:
            raise ValueError("expression_too_deep")
        if isinstance(node, ast.Constant) and type(node.value) in {int, float}:
            result = float(cast(int | float, node.value))
        elif isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
            value = visit(node.operand, depth + 1)
            result = value if isinstance(node.op, ast.UAdd) else -value
        elif isinstance(node, ast.BinOp) and type(node.op) in OPS:
            left, right = visit(node.left, depth + 1), visit(node.right, depth + 1)
            if isinstance(node.op, ast.Pow) and (abs(right) > 20 or abs(left) > 1e9):
                raise ValueError("exponent_out_of_bounds")
            result = OPS[type(node.op)](left, right)
        else:
            raise ValueError("unsupported_expression")
        if not math.isfinite(result) or abs(result) > 1e15:
            raise ValueError("result_out_of_bounds")
        return result

    try:
        return visit(root.body)
    except (ZeroDivisionError, OverflowError) as exc:
        raise ValueError("arithmetic_error") from exc
