"""Asset classes: why the owner holds an asset, as opposed to the instrument it is (Categoria).

The class names and their facets are generic and public, in config/asset_classes.json. Which
ticker has which class is private and lives in the ledger's `Classe` column (issue #47).
"""

import json
import re
from functools import cache

from luiza_reports.ledger.categories import CDI_FUND, RDB
from luiza_reports.paths import REPO

CLASSES_PATH = REPO / "config" / "asset_classes.json"
FACETS = {"currency", "hedges_inflation"}
CATEGORY_CLASSES = {RDB: "Pós-fixado", CDI_FUND: "Pós-fixado",
                     "RF-NTN-B": "Inflação", "RF-LTN": "Prefixado"}
INFLATION = re.compile(r"\bIPCA\b", re.IGNORECASE)
FLOATING = re.compile(r"\b(CDI|SELIC)\b", re.IGNORECASE)
RATE = re.compile(r"\d+(?:[.,]\d+)?\s*%")


class ClassesError(ValueError):
    pass


def load_classes(path=CLASSES_PATH):
    """The class names with their facets. Raises ClassesError if the file is malformed."""
    try:
        classes = json.loads(path.read_text(encoding="utf-8"))["classes"]
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise ClassesError("config/asset_classes.json is missing or not valid JSON with 'classes'.") from error
    if not isinstance(classes, dict) or not classes:
        raise ClassesError("config/asset_classes.json needs at least one class.")
    for name, facets in classes.items():
        if not isinstance(facets, dict) or set(facets) != FACETS:
            raise ClassesError(f"Class '{name}' must have exactly the facets {sorted(FACETS)}.")
        if not isinstance(facets["currency"], str) or not isinstance(facets["hedges_inflation"], bool):
            raise ClassesError(f"Class '{name}' has a facet of the wrong type.")
    return classes


@cache
def known_classes():
    return load_classes()


def derived_class(category, ticker):
    """The class of a fixed income row, from its category and the contract text. Else None."""
    if category in CATEGORY_CLASSES:
        return CATEGORY_CLASSES[category]
    if category == "RF-CDB":
        if INFLATION.search(ticker):
            return "Inflação"
        if FLOATING.search(ticker):
            return "Pós-fixado"
        if RATE.search(ticker):
            return "Prefixado"
    return None
