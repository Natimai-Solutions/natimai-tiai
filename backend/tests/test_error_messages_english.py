"""The ``message`` of an API error is a technical English fallback (DEPLOYMENT.md,
« Erreurs de l'API »): the console words the ``code`` in its reader's
language, and a script decides on the code and the details. A French
sentence slipping back into a ``message`` is refused here, as the console's
``noHardcodedFrench.spec.ts`` refuses one outside its catalogues.

Static: the literal parts of every ``message=`` given to ``AppError`` (and of
the first argument of the packages' ``_invalid``). A message built from a
variable is not read; the API tests pin those.
"""

import ast
import pathlib
import re

APP = pathlib.Path(__file__).resolve().parent.parent / "app"

# Letters English does not use, French quotation marks, and words that only
# French prose carries.
FRENCH = re.compile(
    r"[éèêàâçùûôîïÉÈ«»]"
    r"|\b(le|la|les|des|du|une|est|pas|aucun|aucune|refusé|paquet|fichier|"
    r"trop|déjà|avec|sans|pour|dans|ce|cette|ces|il|elle|n'|d'|l'|qu'|"
    r"invalide|introuvable|indiquer)\b",
    re.IGNORECASE,
)


def _literal_text(node: ast.expr) -> str:
    """The constant text of a message: a string, the fixed parts of an
    f-string, both sides of a concatenation. Empty for anything else."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.JoinedStr):
        return " ".join(_literal_text(v) for v in node.values)
    if isinstance(node, ast.BinOp):
        return _literal_text(node.left) + " " + _literal_text(node.right)
    return ""


def _messages() -> list[tuple[str, int, str]]:
    found = []
    for path in sorted(APP.rglob("*.py")):
        if "alembic" in path.parts:
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            name = getattr(node.func, "id", getattr(node.func, "attr", None))
            values = []
            if name in ("AppError", "_invalid"):
                values += [k.value for k in node.keywords if k.arg == "message"]
            if name == "_invalid" and node.args:
                values.append(node.args[0])
            for value in values:
                text = _literal_text(value)
                if text:
                    found.append((str(path.relative_to(APP)), node.lineno, text))
    return found


def test_the_scan_sees_the_messages():
    # A refactoring that hid every message from the scan would pass below.
    assert len(_messages()) > 100


def test_no_error_message_is_written_in_french():
    french = [
        f"{path}:{line}: {text!r}"
        for path, line, text in _messages()
        if FRENCH.search(text)
    ]
    assert french == []


def test_the_heuristic_catches_french():
    assert FRENCH.search("Le paquet n'est pas complet")
    assert FRENCH.search("Fichier trop volumineux")
    assert FRENCH.search("« x » refusé")
    assert not FRENCH.search("The package is not complete")
    assert not FRENCH.search("File name 'nul.txt' refused (reserved_name)")
