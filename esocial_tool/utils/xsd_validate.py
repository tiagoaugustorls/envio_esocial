# utils/xsd_validate.py
from __future__ import annotations

from typing import Tuple, List
from lxml import etree


def validate_with_xsd(root: etree._Element, xsd_path: str) -> Tuple[bool, List[str]]:
    errors: List[str] = []
    try:
        xsd_doc = etree.parse(xsd_path)
        schema = etree.XMLSchema(xsd_doc)
        ok = schema.validate(root)
        if not ok:
            for e in schema.error_log:
                errors.append(f"XSD: linha {e.line}, col {e.column}: {e.message}")
        return ok, errors
    except FileNotFoundError:
        return False, [f"XSD não encontrado: {xsd_path}"]
    except Exception as ex:
        return False, [f"Falha validando XSD: {ex!r}"]
