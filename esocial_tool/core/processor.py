# core/processor.py
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional, Dict, List, Any

from lxml import etree

from utils.xml_utils import strip_text_nodes, detect_event, pretty_xml
from rules.common import enforce_company_cnpj
from rules.s2220 import check_s2220
from rules.s2240 import check_s2240
from utils.xsd_validate import validate_with_xsd


@dataclass
class ProcessResult:
    """
    Resultado do processamento de um único XML.
    """
    output_xml: bytes
    event: str
    fixes: List[str]
    issues: List[str]


def process_one(
    root: etree._Element,
    filename: str,
    company: Any,
    cfg: Any,
    xsd_paths: Optional[Dict[str, str]],
    assistant: Any,
) -> ProcessResult:
    """
    Processa um XML (já parseado) e retorna o resultado.

    - Não remove campos obrigatórios
    - Corrige/valida CNPJ do empregador conforme cfg e empresa ativa
    - Aplica checks específicos do evento
    - Executa Assistente (preenchimento interativo)
    - (Opcional) valida contra XSD oficial (xsd_paths)
    """
    fixes: List[str] = []
    issues: List[str] = []

    # 1) Tratamento geral seguro (sem remover elementos)
    changed = strip_text_nodes(root)
    if changed:
        fixes.append(f"Trim aplicado em {changed} nós de texto.")
    fixes.append("Remoção de elementos vazios: DESATIVADA (preservando campos obrigatórios).")

    # 2) Empresa ativa / CNPJ do empregador
    # (pode lançar RuntimeError se houver mismatch e cfg bloquear)
    try:
        enforce_company_cnpj(root, company, cfg, fixes)
    except Exception as ex:
        issues.append(f"Empresa/CNPJ: {ex}")
        # se não puder continuar, retorna sem alterar mais
        return ProcessResult(
            output_xml=pretty_xml(root),
            event=detect_event(root),
            fixes=fixes,
            issues=issues,
        )

    # 3) Detecta evento
    event = detect_event(root)
    if event == "S2220":
        check_s2220(root, fixes, issues)
    elif event == "S2240":
        check_s2240(root, fixes, issues)
    else:
        issues.append("Evento não identificado (não é S-2220 evtMonit nem S-2240 evtExpRisco).")
        return ProcessResult(
            output_xml=pretty_xml(root),
            event=event,
            fixes=fixes,
            issues=issues,
        )

    # 4) Assistente de correção (um problema por vez)
    # Ele edita o root diretamente.
    try:
        assistant.run(root, event, fixes, issues)
    except Exception as ex:
        issues.append(f"Assistente: falha inesperada: {ex!r}")

    # 5) Validação XSD (opcional)
    if xsd_paths and event in xsd_paths:
        ok, errs = validate_with_xsd(root, xsd_paths[event])
        if ok:
            fixes.append("Validação XSD: OK.")
        else:
            issues.extend(errs)

    # 6) Saída final
    out_bytes = pretty_xml(root)
    return ProcessResult(
        output_xml=out_bytes,
        event=event,
        fixes=fixes,
        issues=issues,
    )
