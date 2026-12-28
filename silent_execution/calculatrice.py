"""Calculatrice : évalue une expression arithmétique sans jamais appeler eval().

L'expression est transformée en arbre syntaxique, puis seuls les nœuds
arithmétiques autorisés sont calculés. Tout le reste est refusé.
"""

import ast
import operator
import re
from decimal import Decimal, localcontext

LONGUEUR_MAX = 120
EXPOSANT_MAX = 200
CHIFFRES_AFFICHES = 12

_CARACTERES_AUTORISES = re.compile(r"[0-9+\-*/^().%\s]+")
_SYMBOLES = str.maketrans({"×": "*", "÷": "/", "−": "-", ",": "."})
_OPERATIONS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
}


class ErreurCalcul(ValueError):
    """Expression invalide ou calcul impossible."""


def calculer(expression: str) -> str:
    """Retourne le résultat de l'expression, prêt à être affiché."""
    texte = expression.translate(_SYMBOLES).strip()
    if not texte:
        raise ErreurCalcul("Saisissez un calcul.")
    if len(texte) > LONGUEUR_MAX:
        raise ErreurCalcul(f"Calcul trop long ({LONGUEUR_MAX} caractères au maximum).")
    if not _CARACTERES_AUTORISES.fullmatch(texte):
        raise ErreurCalcul("Seuls les chiffres et + − × ÷ ^ % ( ) sont acceptés.")

    texte = re.sub(r"(\d+\.?\d*|\.\d+)%", r"(\1/100)", texte)
    # Python refuse « 007 », une calculatrice doit l'accepter.
    texte = re.sub(r"(?<![\d.])0+(?=\d)", "", texte)

    try:
        arbre = ast.parse(texte.replace("^", "**"), mode="eval")
        with localcontext() as contexte:
            contexte.prec = 28
            return _formater(_evaluer(arbre.body))
    except ZeroDivisionError:
        raise ErreurCalcul("Division par zéro impossible.") from None
    except SyntaxError:
        raise ErreurCalcul("Calcul incomplet ou mal écrit.") from None
    except ArithmeticError:
        raise ErreurCalcul("Résultat impossible à calculer.") from None


def _evaluer(noeud: ast.AST) -> Decimal:
    if isinstance(noeud, ast.Constant) and type(noeud.value) in (int, float):
        # Le passage par str() évite 0.1 + 0.2 = 0.30000000000000004.
        return Decimal(str(noeud.value))
    if isinstance(noeud, ast.UnaryOp) and isinstance(noeud.op, (ast.UAdd, ast.USub)):
        valeur = _evaluer(noeud.operand)
        return -valeur if isinstance(noeud.op, ast.USub) else valeur
    if isinstance(noeud, ast.BinOp):
        gauche, droite = _evaluer(noeud.left), _evaluer(noeud.right)
        if isinstance(noeud.op, ast.Pow):
            if abs(droite) > EXPOSANT_MAX:
                raise ErreurCalcul(f"Exposant limité à {EXPOSANT_MAX}.")
            return gauche**droite
        if type(noeud.op) in _OPERATIONS:
            return _OPERATIONS[type(noeud.op)](gauche, droite)
    raise ErreurCalcul("Calcul incomplet ou mal écrit.")


def _formater(valeur: Decimal) -> str:
    if not valeur.is_finite():
        raise ErreurCalcul("Résultat impossible à calculer.")
    with localcontext() as contexte:
        contexte.prec = CHIFFRES_AFFICHES
        arrondi = (+valeur).normalize()
    if arrondi == 0:
        return "0"
    if -7 <= arrondi.adjusted() < 15:
        return format(arrondi, "f")
    return format(arrondi, "E")
