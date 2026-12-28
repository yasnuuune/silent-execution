"""Calculator: evaluates an arithmetic expression without ever calling eval().

The expression is turned into a syntax tree, then only the allowed arithmetic
nodes are computed. Everything else is rejected.
"""

import ast
import operator
import re
from decimal import Decimal, localcontext

MAX_LENGTH = 120
MAX_EXPONENT = 200
DISPLAYED_DIGITS = 12

_ALLOWED_CHARACTERS = re.compile(r"[0-9+\-*/^().%\s]+")
_SYMBOLS = str.maketrans({"×": "*", "÷": "/", "−": "-"})
_OPERATIONS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
}


class CalculationError(ValueError):
    """Invalid expression or impossible calculation."""


def calculate(expression: str) -> str:
    """Returns the result of the expression, ready to display."""
    text = expression.translate(_SYMBOLS).strip()
    if not text:
        raise CalculationError("Enter a calculation.")
    if len(text) > MAX_LENGTH:
        raise CalculationError(f"Calculation too long ({MAX_LENGTH} characters at most).")
    if not _ALLOWED_CHARACTERS.fullmatch(text):
        raise CalculationError("Only digits, the decimal point and + − × ÷ ^ % ( ) are accepted.")

    text = re.sub(r"(\d+\.?\d*|\.\d+)%", r"(\1/100)", text)
    # Python rejects "007", but a calculator should accept it.
    text = re.sub(r"(?<![\d.])0+(?=\d)", "", text)

    try:
        tree = ast.parse(text.replace("^", "**"), mode="eval")
        with localcontext() as context:
            context.prec = 28
            return _format(_evaluate(tree.body))
    except ZeroDivisionError:
        raise CalculationError("Cannot divide by zero.") from None
    except SyntaxError:
        raise CalculationError("Incomplete or badly written calculation.") from None
    except ArithmeticError:
        raise CalculationError("This result cannot be computed.") from None


def _evaluate(node: ast.AST) -> Decimal:
    if isinstance(node, ast.Constant) and type(node.value) in (int, float):
        # Going through str() avoids 0.1 + 0.2 = 0.30000000000000004.
        return Decimal(str(node.value))
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
        value = _evaluate(node.operand)
        return -value if isinstance(node.op, ast.USub) else value
    if isinstance(node, ast.BinOp):
        left, right = _evaluate(node.left), _evaluate(node.right)
        if isinstance(node.op, ast.Pow):
            if abs(right) > MAX_EXPONENT:
                raise CalculationError(f"The exponent is limited to {MAX_EXPONENT}.")
            return left**right
        if type(node.op) in _OPERATIONS:
            return _OPERATIONS[type(node.op)](left, right)
    raise CalculationError("Incomplete or badly written calculation.")


def _format(value: Decimal) -> str:
    if not value.is_finite():
        raise CalculationError("This result cannot be computed.")
    with localcontext() as context:
        context.prec = DISPLAYED_DIGITS
        rounded = (+value).normalize()
    if rounded == 0:
        return "0"
    if -7 <= rounded.adjusted() < 15:
        return format(rounded, "f")
    return format(rounded, "E")
