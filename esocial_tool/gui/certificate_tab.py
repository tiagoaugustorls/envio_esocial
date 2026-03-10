from __future__ import annotations

from pathlib import Path

import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from infra.db import get_active_company


class CertificateTab(ttk.Frame):
    def __init__(self, parent, cfg):
        super().__init__(parent, padding=12)
        self.cfg = cfg
        self.var_show_pwd = tk.BooleanVar(value=False)
        self._build()

    def _build(self):
        frm = ttk.Frame(self)
        frm.pack(fill="both", expand=True)

        emp = ttk.LabelFrame(frm, text="Empresa ativa", padding=10)
        emp.pack(fill="x")
        self.lbl_company = ttk.Label(emp, text="Ativa: (nenhuma)")
        self.lbl_company.pack(side="left", anchor="w")
        ttk.Button(emp, text="Atualizar", command=self.refresh_active_company).pack(side="right")

        box = ttk.LabelFrame(frm, text="Certificado A1", padding=10)
        box.pack(fill="x", pady=(10, 0))

        ttk.Label(box, text="Arquivo (PFX/P12):").grid(row=0, column=0, sticky="w")
        self.ent_pfx = ttk.Entry(box)
        self.ent_pfx.grid(row=0, column=1, sticky="ew", padx=8)
        ttk.Button(box, text="Selecionar...", command=self.on_pick_pfx).grid(row=0, column=2, sticky="e")

        ttk.Label(box, text="Senha:").grid(row=1, column=0, sticky="w", pady=(10, 0))
        self.ent_pwd = ttk.Entry(box, show="*")
        self.ent_pwd.grid(row=1, column=1, sticky="ew", padx=8, pady=(10, 0))
        ttk.Checkbutton(
            box,
            text="Mostrar senha",
            variable=self.var_show_pwd,
            command=self.on_toggle_password_visibility,
        ).grid(row=1, column=2, sticky="w", pady=(10, 0))

        box.grid_columnconfigure(1, weight=1)

        tip = ttk.LabelFrame(frm, text="Observacao", padding=10)
        tip.pack(fill="x", pady=(10, 0))
        ttk.Label(
            tip,
            text="O certificado informado aqui e usado nas abas S-1000 e Envios Esocial.",
        ).pack(anchor="w")
        self.refresh_active_company()

    def on_pick_pfx(self):
        path = filedialog.askopenfilename(
            parent=self.winfo_toplevel(),
            title="Selecione o certificado A1 (PFX/P12)",
            filetypes=[("Certificado", "*.pfx *.p12"), ("Todos", "*.*")],
        )
        if not path:
            return
        self.ent_pfx.delete(0, "end")
        self.ent_pfx.insert(0, path)

    def on_toggle_password_visibility(self):
        self.ent_pwd.configure(show="" if self.var_show_pwd.get() else "*")

    def get_certificate_inputs(self) -> tuple[str, str]:
        pfx = (self.ent_pfx.get() or "").strip()
        pwd = self.ent_pwd.get() or ""
        return pfx, pwd

    def validate_certificate_inputs(self, parent=None) -> tuple[str, str]:
        pfx, pwd = self.get_certificate_inputs()
        if not pfx or not Path(pfx).exists():
            raise RuntimeError("Selecione um certificado PFX/P12 valido na aba Certificado.")
        if not pwd:
            raise RuntimeError("Informe a senha do certificado na aba Certificado.")
        return pfx, pwd

    def refresh_active_company(self):
        c = get_active_company(self.cfg.db_path)
        if c:
            self.lbl_company.configure(text=f"Ativa: {c.name} | CNPJ: {c.cnpj_digits}")
        else:
            self.lbl_company.configure(text="Ativa: (nenhuma)")
