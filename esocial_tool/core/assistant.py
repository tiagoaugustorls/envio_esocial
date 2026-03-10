# core/assistant.py
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional, Tuple, List, Dict, Any

from lxml import etree

from rules.fixables import find_fixables
from utils.xml_utils import set_xpath_text
from gui.dialogs import prompt_issue


def _get_worker_identification(root: etree._Element) -> Tuple[str, str, str]:
    """
    Retorna (name, cpf_show, matricula_show).
    Nome pode não existir em S-2220/S-2240, então mostra "(não disponível)".
    """
    def _text(xpath: str) -> str:
        return root.xpath(f"string({xpath})").strip()

    cpf = _text("//*[local-name()='ideVinculo']/*[local-name()='cpfTrab']")
    matricula = _text("//*[local-name()='ideVinculo']/*[local-name()='matricula']")

    name = _text("//*[local-name()='nmTrab']")
    if not name:
        name = _text("//*[local-name()='trabalhador']/*[local-name()='nmTrab']")
    if not name:
        name = "(não disponível)"

    # cpf_show vem do dialogs como string, mas aqui só exibimos cru mesmo
    cpf_show = cpf if cpf else "(não encontrado)"
    matricula_show = matricula if matricula else "(não informada)"

    return name, cpf_show, matricula_show


@dataclass
class FixAssistantResult:
    cancelled: bool
    skipped_count: int


class FixAssistant:
    """
    Implementa o fluxo:
    - encontra campos "corrigíveis" (rules.fixables.find_fixables)
    - pede um por vez via modal (gui.dialogs.prompt_issue)
    - suporta: salvar / pular / voltar / cancelar
    - no fim pergunta se quer revisar pulados
    """

    def __init__(self, gui_parent):
        """
        gui_parent: root/janela do Tkinter (ex.: self na janela principal).
        """
        self.gui_parent = gui_parent

    def run(self, root: etree._Element, event: str, fixes: List[str], issues: List[str]) -> FixAssistantResult:
        history: List[Tuple[str, Optional[str], str]] = []  # (xpath, old_value, label)
        skipped_set = set()
        skipped_queue: List[Dict[str, Any]] = []
        review_mode = False

        worker_name, worker_cpf_show, worker_matricula_show = _get_worker_identification(root)

        while True:
            fixables = find_fixables(root, event)

            # filtra pulados quando não estamos em revisão
            filtered = []
            for it in fixables:
                key = it["xpath"] + "|" + it["label"]
                if (not review_mode) and (key in skipped_set):
                    continue
                filtered.append(it)

            # acabou a fase atual
            if not filtered:
                if (not review_mode) and skipped_queue:
                    # pergunta se revisa agora
                    import tkinter.messagebox as mb
                    do_review = mb.askyesno(
                        "Revisar campos pulados?",
                        f"Você pulou {len(skipped_queue)} campo(s).\n\nQuer revisar agora?"
                    )
                    if do_review:
                        review_mode = True
                        continue
                    else:
                        fixes.append(f"Revisão ignorada: {len(skipped_queue)} campo(s) ficaram sem preenchimento.")
                        return FixAssistantResult(cancelled=False, skipped_count=len(skipped_queue))
                return FixAssistantResult(cancelled=False, skipped_count=len(skipped_queue))

            # um problema por vez (sempre o primeiro pendente)
            issue = filtered[0]
            idx = 1
            total = len(filtered)
            can_back = len(history) > 0

            action, value = prompt_issue(
                parent=self.gui_parent,
                worker_name=worker_name,
                worker_cpf_show=worker_cpf_show,
                worker_matricula_show=worker_matricula_show,
                issue=issue,
                idx=idx,
                total=total,
                can_back=can_back,
                review_mode=review_mode,
            )

            if action == "cancel":
                issues.append("Correção cancelada pelo usuário.")
                return FixAssistantResult(cancelled=True, skipped_count=len(skipped_queue))

            if action == "skip":
                key = issue["xpath"] + "|" + issue["label"]
                if key not in skipped_set:
                    skipped_set.add(key)
                    skipped_queue.append(issue)
                fixes.append(f"Pulado: {issue['label']}")
                continue

            if action == "back":
                if not history:
                    continue
                xpath, old_value, label = history.pop()
                nodes = root.xpath(xpath)
                if nodes:
                    nodes[0].text = old_value
                    fixes.append(f"Voltou alteração: {label} (restaurado valor anterior).")
                    # se voltou matrícula, atualizar a label da próxima janela
                    if "ideVinculo" in xpath and "matricula" in xpath:
                        worker_matricula_show = old_value if old_value else "(não informada)"
                else:
                    issues.append(f"Falha ao voltar: nó não encontrado para {label}.")
                continue

            if action == "save":
                # salvar value no xpath
                nodes = root.xpath(issue["xpath"])
                if not nodes:
                    issues.append(f"Não consegui localizar o nó para preencher: {issue['label']}")
                    return FixAssistantResult(cancelled=False, skipped_count=len(skipped_queue))

                node = nodes[0]
                old = node.text
                history.append((issue["xpath"], old, issue["label"]))
                node.text = value  # value já vem normalizado pelo dialog
                fixes.append(f"Preenchido: {issue['label']} = {value}")

                # se esse campo estava na lista de pulados, remover da fila
                key = issue["xpath"] + "|" + issue["label"]
                if key in skipped_set:
                    skipped_queue = [x for x in skipped_queue if (x["xpath"] + "|" + x["label"]) != key]

                # atualizar matrícula em tela se foi matrícula
                if "ideVinculo" in issue["xpath"] and "matricula" in issue["xpath"]:
                    worker_matricula_show = value if value else "(não informada)"

                continue

            # fallback
            issues.append("Ação desconhecida no assistente.")
            return FixAssistantResult(cancelled=False, skipped_count=len(skipped_queue))
