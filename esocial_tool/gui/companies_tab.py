from __future__ import annotations

import tkinter as tk
from tkinter import messagebox, ttk

from gui.main_tab import CompanyEditorDialog
from infra.db import (
    Company,
    add_company,
    delete_company,
    get_active_company,
    get_company_by_id,
    list_companies,
    set_active_company_id,
    update_company,
)


class CompaniesTab(ttk.Frame):
    def __init__(self, parent, cfg):
        super().__init__(parent, padding=12)
        self.cfg = cfg
        self._companies: list[Company] = []
        self._company_combo_map: dict[str, int] = {}
        self._build()
        self.refresh_companies()

    def _build(self):
        frm = ttk.Frame(self)
        frm.pack(fill="both", expand=True)

        emp = ttk.LabelFrame(frm, text="Empresas (multiempresa)", padding=10)
        emp.pack(fill="x")

        ttk.Label(emp, text="Empresa ativa:").grid(row=0, column=0, sticky="w")
        self.cmb_company = ttk.Combobox(emp, state="readonly", width=65)
        self.cmb_company.grid(row=0, column=1, sticky="ew", padx=8)
        self.cmb_company.bind("<<ComboboxSelected>>", lambda _e: self.on_select_company())

        btns = ttk.Frame(emp)
        btns.grid(row=0, column=2, sticky="e")

        ttk.Button(btns, text="Nova", command=self.on_new_company).pack(side="left", padx=(0, 6))
        ttk.Button(btns, text="Editar", command=self.on_edit_company).pack(side="left", padx=(0, 6))
        ttk.Button(btns, text="Excluir", command=self.on_delete_company).pack(side="left", padx=(0, 6))
        ttk.Button(btns, text="Definir ativa", command=self.on_set_active_company).pack(side="left")
        ttk.Button(btns, text="Copiar CNPJ", command=self.on_copy_cnpj).pack(side="left", padx=(6, 0))
        ttk.Button(btns, text="Atualizar", command=self.refresh_companies).pack(side="left", padx=(6, 0))

        self.lbl_emp = ttk.Label(emp, text="Ativa: (nenhuma)")
        self.lbl_emp.grid(row=1, column=0, columnspan=3, sticky="w", pady=(8, 0))
        emp.grid_columnconfigure(1, weight=1)

        gridf = ttk.LabelFrame(frm, text="Empresas cadastradas", padding=10)
        gridf.pack(fill="both", expand=True, pady=(10, 0))

        self.tree = ttk.Treeview(gridf, columns=("nome", "cnpj"), show="headings", height=10)
        self.tree.heading("nome", text="Nome")
        self.tree.heading("cnpj", text="CNPJ")
        self.tree.column("nome", width=420, anchor="w")
        self.tree.column("cnpj", width=180, anchor="center")
        self.tree.pack(fill="both", expand=True)
        self.tree.bind("<<TreeviewSelect>>", lambda _e: self._sync_combo_from_tree())

        tip = ttk.LabelFrame(frm, text="Observacao", padding=10)
        tip.pack(fill="x", pady=(10, 0))
        ttk.Label(
            tip,
            text="A empresa ativa e usada nas abas de Tratamento XML, Envios e Historico.",
        ).pack(anchor="w")

    def refresh_companies(self):
        self._companies = list_companies(self.cfg.db_path)
        self._company_combo_map.clear()
        for iid in self.tree.get_children():
            self.tree.delete(iid)

        display_items = []
        for c in self._companies:
            disp = f"{c.name} | CNPJ: {c.cnpj_digits}"
            display_items.append(disp)
            self._company_combo_map[disp] = c.id
            self.tree.insert("", "end", iid=str(c.id), values=(c.name, c.cnpj_digits))

        self.cmb_company["values"] = display_items

        active = get_active_company(self.cfg.db_path)
        if active and display_items:
            active_disp = f"{active.name} | CNPJ: {active.cnpj_digits}"
            if active_disp in display_items:
                self.cmb_company.set(active_disp)
            self.lbl_emp.configure(text=f"Ativa: {active.name} | CNPJ: {active.cnpj_digits}")
        else:
            self.cmb_company.set("")
            self.lbl_emp.configure(text="Ativa: (nenhuma)")

    def get_selected_company_id(self):
        sel = self.tree.selection()
        if sel:
            try:
                return int(sel[0])
            except Exception:
                pass
        disp = (self.cmb_company.get() or "").strip()
        return self._company_combo_map.get(disp)

    def _sync_combo_from_tree(self):
        sel = self.tree.selection()
        if not sel:
            return
        cid = int(sel[0])
        c = get_company_by_id(self.cfg.db_path, cid)
        if c:
            self.cmb_company.set(f"{c.name} | CNPJ: {c.cnpj_digits}")

    def on_select_company(self):
        return

    def on_set_active_company(self):
        cid = self.get_selected_company_id()
        if not cid:
            messagebox.showwarning("Empresa", "Selecione uma empresa no combo.", parent=self.winfo_toplevel())
            return
        set_active_company_id(self.cfg.db_path, cid)
        self.refresh_companies()
        messagebox.showinfo("Empresa", "Empresa definida como ativa.", parent=self.winfo_toplevel())

    def on_new_company(self):
        dlg = CompanyEditorDialog(self.winfo_toplevel(), "Nova empresa")
        action, name, cnpj = dlg.show()
        if action != "save":
            return
        try:
            c = add_company(self.cfg.db_path, name, cnpj)
            set_active_company_id(self.cfg.db_path, c.id)
            self.refresh_companies()
            messagebox.showinfo("Empresa", "Empresa criada e definida como ativa.", parent=self.winfo_toplevel())
        except Exception as ex:
            messagebox.showerror("Empresa", f"Falha ao criar:\n{ex}", parent=self.winfo_toplevel())

    def on_edit_company(self):
        cid = self.get_selected_company_id()
        if not cid:
            messagebox.showwarning("Empresa", "Selecione uma empresa no combo.", parent=self.winfo_toplevel())
            return
        c = get_company_by_id(self.cfg.db_path, cid)
        if not c:
            messagebox.showerror("Empresa", "Empresa nao encontrada.", parent=self.winfo_toplevel())
            return

        dlg = CompanyEditorDialog(self.winfo_toplevel(), "Editar empresa", initial_name=c.name, initial_cnpj=c.cnpj_digits)
        action, name, cnpj = dlg.show()
        if action != "save":
            return
        try:
            update_company(self.cfg.db_path, cid, name, cnpj)
            self.refresh_companies()
            messagebox.showinfo("Empresa", "Empresa atualizada.", parent=self.winfo_toplevel())
        except Exception as ex:
            messagebox.showerror("Empresa", f"Falha ao editar:\n{ex}", parent=self.winfo_toplevel())

    def on_delete_company(self):
        cid = self.get_selected_company_id()
        if not cid:
            messagebox.showwarning("Empresa", "Selecione uma empresa no combo.", parent=self.winfo_toplevel())
            return
        c = get_company_by_id(self.cfg.db_path, cid)
        if not c:
            messagebox.showerror("Empresa", "Empresa nao encontrada.", parent=self.winfo_toplevel())
            return

        ok = messagebox.askyesno(
            "Excluir empresa",
            f"Excluir '{c.name}' (CNPJ {c.cnpj_digits})?\n\nIsso nao pode ser desfeito.",
            parent=self.winfo_toplevel(),
        )
        if not ok:
            return
        try:
            delete_company(self.cfg.db_path, cid)
            self.refresh_companies()
            messagebox.showinfo("Empresa", "Empresa excluida.", parent=self.winfo_toplevel())
        except Exception as ex:
            messagebox.showerror("Empresa", f"Falha ao excluir:\n{ex}", parent=self.winfo_toplevel())

    def on_copy_cnpj(self):
        cid = self.get_selected_company_id()
        if not cid:
            messagebox.showwarning("Empresa", "Selecione uma empresa na tabela.", parent=self.winfo_toplevel())
            return
        c = get_company_by_id(self.cfg.db_path, cid)
        if not c:
            messagebox.showerror("Empresa", "Empresa nao encontrada.", parent=self.winfo_toplevel())
            return
        self.clipboard_clear()
        self.clipboard_append(c.cnpj_digits)
        messagebox.showinfo("Empresa", f"CNPJ copiado: {c.cnpj_digits}", parent=self.winfo_toplevel())
