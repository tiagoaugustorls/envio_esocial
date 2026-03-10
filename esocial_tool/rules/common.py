# rules/common.py
from __future__ import annotations

from typing import Any
from lxml import etree

from utils.validators import only_digits


def enforce_company_cnpj(
    root: etree._Element,
    company: Any,
    cfg: Any,
    fixes: list[str],
) -> None:
    """
    Garante consistência do CNPJ do empregador (ideEmpregador/nrInsc).

    Regras:

    - Se cfg.require_company_active=True e não houver empresa -> erro.
    - Se tpInsc != 1 (não é CNPJ) -> não interfere.
    - Se tpInsc = 1:
        - <14 dígitos:
            - se cfg.fix_short_cnpj=True -> substitui pelo CNPJ cadastrado.
            - senão -> erro.
        - =14 dígitos:
            - se diferente da empresa ativa e cfg.block_if_cnpj_mismatch=True -> erro.
        - >14 dígitos -> erro.
    """

    # 1) Empresa obrigatória
    if cfg.require_company_active and not company:
        raise RuntimeError("Nenhuma empresa ativa cadastrada.")

    # 2) Localiza ideEmpregador
    tp = root.xpath("string(//*[local-name()='ideEmpregador']/*[local-name()='tpInsc'])").strip()
    nr_nodes = root.xpath("//*[local-name()='ideEmpregador']/*[local-name()='nrInsc']")

    if not nr_nodes:
        raise RuntimeError("ideEmpregador/nrInsc não encontrado no XML.")

    nr_el = nr_nodes[0]
    current_raw = nr_el.text or ""
    current = only_digits(current_raw)

    # 3) Só trata se for CNPJ
    if tp != "1":
        fixes.append("tpInsc diferente de 1 (não CNPJ) — nenhuma validação aplicada.")
        return

    # 4) Validações de tamanho
    if len(current) < 14:
        if not cfg.fix_short_cnpj:
            raise RuntimeError(
                f"CNPJ com menos de 14 dígitos ({current}). "
                "Correção automática desativada nas configurações."
            )

        if not company:
            raise RuntimeError("Não há empresa ativa para corrigir CNPJ curto.")

        old = current_raw
        nr_el.text = company.cnpj_digits
        fixes.append(
            f"CNPJ corrigido automaticamente: '{old}' → '{company.cnpj_digits}'."
        )
        return

    if len(current) == 14:
        if not company:
            return  # não compara se empresa não obrigatória

        if current != company.cnpj_digits:
            if cfg.block_if_cnpj_mismatch:
                raise RuntimeError(
                    f"CNPJ do XML ({current}) difere da empresa ativa ({company.cnpj_digits}). "
                    "Processamento bloqueado."
                )
            else:
                fixes.append(
                    f"CNPJ diferente da empresa ativa ({current} ≠ {company.cnpj_digits}) "
                    "mas bloqueio está desativado."
                )
        else:
            fixes.append("CNPJ do XML confere com empresa ativa.")
        return

    # > 14
    raise RuntimeError(f"nrInsc possui mais de 14 dígitos: {current}")

