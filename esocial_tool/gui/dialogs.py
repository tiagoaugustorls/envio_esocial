# gui/dialogs.py
from __future__ import annotations

import re
import tkinter as tk
from tkinter import ttk, messagebox
from typing import Tuple, Optional, Dict, Any


def only_digits(s: str) -> str:
    return re.sub(r"\D+", "", s or "")


class FixIssueDialog:
    """
    Modal para corrigir 1 problema por vez.

    Espera um dict 'issue' no formato:
      {
        "label": str,
        "hint": str,
        "input_type": "text" | "digits" | "cpf" | "uf" | "date",
        "validator": callable(str) -> bool
      }

    Retorna: (action, value)
      action: "save" | "skip" | "back" | "cancel"
      value: str (normalizado) quando action=="save", senão None
    """

    def __init__(
        self,
        parent: tk.Misc,
        worker_name: str,
        worker_cpf_show: str,
        worker_matricula_show: str,
        issue: Dict[str, Any],
        idx: int,
        total: int,
        can_back: bool,
        review_mode: bool = False,
    ):
        self.parent = parent
        self.worker_name = worker_name
        self.worker_cpf_show = worker_cpf_show
        self.worker_matricula_show = worker_matricula_show
        self.issue = issue
        self.idx = idx
        self.total = total
        self.can_back = can_back
        self.review_mode = review_mode

        self._action: Optional[str] = None
        self._value: Optional[str] = None

        self._build()

    def _build(self) -> None:
        title = "Corrigir dado faltante (Revisão)" if self.review_mode else "Corrigir dado faltante"
        self.win = tk.Toplevel(self.parent)
        self.win.title(title)
        self.win.grab_set()
        self.win.resizable(False, False)

        frm = ttk.Frame(self.win, padding=12)
        frm.pack(fill="both", expand=True)

        # Header trabalhador
        ttk.Label(frm, text=f"Trabalhador: {self.worker_name}").grid(row=0, column=0, sticky="w")
        ttk.Label(frm, text=f"CPF: {self.worker_cpf_show}").grid(row=1, column=0, sticky="w", pady=(2, 0))
        ttk.Label(frm, text=f"Matrícula: {self.worker_matricula_show}").grid(row=2, column=0, sticky="w", pady=(2, 10))

        # Problema
        ttk.Label(frm, text=f"Problema {self.idx} de {self.total}").grid(row=3, column=0, sticky="w")
        ttk.Label(frm, text=str(self.issue.get("label", ""))).grid(row=4, column=0, sticky="w", pady=(0, 10))

        ttk.Label(frm, text="Digite o valor:").grid(row=5, column=0, sticky="w")

        self.var = tk.StringVar()
        self.ent = ttk.Entry(frm, textvariable=self.var, width=46)
        self.ent.grid(row=6, column=0, sticky="ew", pady=(2, 6))
        self.ent.focus_set()

        self.input_type = self.issue.get("input_type", "text")
        self.validator = self.issue.get("validator", lambda s: True)
        hint = str(self.issue.get("hint", ""))

        ttk.Label(frm, text=f"Dica: {hint}").grid(row=7, column=0, sticky="w")

        # Filtragem por tipo
        self.var.trace_add("write", self._on_write)

        # Botões
        btns = ttk.Frame(frm)
        btns.grid(row=8, column=0, sticky="e", pady=(12, 0))

        ttk.Button(btns, text="Cancelar", command=self._on_cancel).pack(side="right", padx=(6, 0))
        ttk.Button(btns, text="Salvar", command=self._on_save).pack(side="right", padx=(6, 0))
        ttk.Button(btns, text="Pular", command=self._on_skip).pack(side="right", padx=(6, 0))

        self.btn_back = ttk.Button(btns, text="Voltar", command=self._on_back)
        self.btn_back.pack(side="right")
        if not self.can_back:
            self.btn_back.state(["disabled"])

        # fechar janela (X)
        self.win.protocol("WM_DELETE_WINDOW", self._on_cancel)

        # enter = salvar
        self.win.bind("<Return>", lambda _e: self._on_save())
        self.win.bind("<Escape>", lambda _e: self._on_cancel())

    def _on_write(self, *_):
        v = self.var.get()

        if self.input_type in ("digits", "cpf"):
            d = only_digits(v)
            if self.input_type == "cpf":
                d = d[:11]
                # formatação progressiva ###.###.###-##
                pretty = d
                if len(d) > 3:
                    pretty = d[:3] + "." + d[3:]
                if len(d) > 6:
                    pretty = pretty[:7] + "." + pretty[7:]
                if len(d) > 9:
                    pretty = pretty[:11] + "-" + pretty[11:]
                if pretty != v:
                    self.var.set(pretty)
            else:
                if d != v:
                    self.var.set(d)

        elif self.input_type == "uf":
            up = (v or "").upper()
            up = re.sub(r"[^A-Z]", "", up)[:2]
            if up != v:
                self.var.set(up)

        elif self.input_type == "date":
            filt = re.sub(r"[^0-9-]", "", v)[:10]
            if filt != v:
                self.var.set(filt)

    def _normalized_value(self) -> str:
        val = (self.var.get() or "").strip()
        if self.input_type in ("digits", "cpf"):
            return only_digits(val)
        if self.input_type == "uf":
            return val.strip().upper()
        return val

    def _on_save(self) -> None:
        norm = self._normalized_value()
        try:
            ok = bool(self.validator(norm))
        except Exception as ex:
            messagebox.showerror("Erro", f"Validador falhou: {ex!r}")
            return

        if not ok:
            messagebox.showerror("Valor inválido", f"Valor inválido.\n{self.issue.get('hint','')}")
            return

        self._action = "save"
        self._value = norm
        self.win.destroy()

    def _on_skip(self) -> None:
        self._action = "skip"
        self._value = None
        self.win.destroy()

    def _on_back(self) -> None:
        self._action = "back"
        self._value = None
        self.win.destroy()

    def _on_cancel(self) -> None:
        self._action = "cancel"
        self._value = None
        self.win.destroy()

    def show(self) -> Tuple[str, Optional[str]]:
        """
        Bloqueia até fechar e retorna (action, value).
        """
        self.win.wait_window()
        return (self._action or "cancel", self._value)


def prompt_issue(
    parent: tk.Misc,
    worker_name: str,
    worker_cpf_show: str,
    worker_matricula_show: str,
    issue: Dict[str, Any],
    idx: int,
    total: int,
    can_back: bool,
    review_mode: bool = False,
) -> Tuple[str, Optional[str]]:
    """
    Função helper: cria e mostra o dialog.
    """
    dlg = FixIssueDialog(
        parent=parent,
        worker_name=worker_name,
        worker_cpf_show=worker_cpf_show,
        worker_matricula_show=worker_matricula_show,
        issue=issue,
        idx=idx,
        total=total,
        can_back=can_back,
        review_mode=review_mode,
    )
    return dlg.show()
