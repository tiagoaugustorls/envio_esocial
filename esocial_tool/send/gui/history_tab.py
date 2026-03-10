# send/gui/history_tab.py
from __future__ import annotations

import json
import sqlite3
from dataclasses import asdict
from pathlib import Path
from typing import Optional, List, Tuple

import tkinter as tk
from tkinter import ttk, messagebox, filedialog

from infra.db import get_active_company, Company
from infra.send_history import list_jobs, SendJobRow


def _fetch_job_details(db_path: str, job_id: int):
    """
    Busca:
    - send_jobs (linha)
    - ocorrências (envio/consulta/evento)
    - eventos (recibos/status)
    """
    with sqlite3.connect(db_path) as con:
        job = con.execute("""
            SELECT id, company_id, created_at, ambiente, zip_path, protocolo,
                   envio_cd, envio_desc, consulta_cd, consulta_desc,
                   envio_xml_path, consulta_xml_path
            FROM send_jobs
            WHERE id=?
        """, (job_id,)).fetchone()

        occs = con.execute("""
            SELECT scope, event_id, codigo, descricao, tipo, localizacao
            FROM send_job_occurrences
            WHERE job_id=?
            ORDER BY scope, event_id
        """, (job_id,)).fetchall()

        events = con.execute("""
            SELECT event_id, cd, desc, recibo
            FROM send_job_events
            WHERE job_id=?
            ORDER BY event_id
        """, (job_id,)).fetchall()

    return job, occs, events


class HistoryTab(ttk.Frame):
    """
    Aba de Histórico (opção B).
    Mesmo padrão visual: LabelFrames + botões + progress/status + log/tabela.
    """

    def __init__(self, parent, cfg):
        super().__init__(parent, padding=12)
        self.cfg = cfg

        self._selected_job_id: Optional[int] = None
        self._jobs: List[SendJobRow] = []

        self._build()
        self.refresh()

    def _build(self):
        frm = ttk.Frame(self)
        frm.pack(fill="both", expand=True)

        # Empresa ativa
        emp = ttk.LabelFrame(frm, text="Empresa ativa", padding=10)
        emp.pack(fill="x")

        self.lbl_company = ttk.Label(emp, text="Ativa: (nenhuma)")
        self.lbl_company.pack(side="left", anchor="w")
        ttk.Button(emp, text="Atualizar", command=self.refresh).pack(side="right")

        # Lista de jobs
        top = ttk.LabelFrame(frm, text="Histórico de envios", padding=10)
        top.pack(fill="both", expand=False, pady=(10, 0))

        cols = ("created_at", "ambiente", "protocolo", "envio", "consulta", "zip_path")
        self.tree = ttk.Treeview(top, columns=cols, show="headings", height=10)
        self.tree.heading("created_at", text="Data/Hora")
        self.tree.heading("ambiente", text="Amb")
        self.tree.heading("protocolo", text="Protocolo")
        self.tree.heading("envio", text="Envio")
        self.tree.heading("consulta", text="Consulta")
        self.tree.heading("zip_path", text="ZIP")

        self.tree.column("created_at", width=150)
        self.tree.column("ambiente", width=70, anchor="center")
        self.tree.column("protocolo", width=220)
        self.tree.column("envio", width=120)
        self.tree.column("consulta", width=120)
        self.tree.column("zip_path", width=260)

        self.tree.pack(fill="both", expand=True)
        self.tree.bind("<<TreeviewSelect>>", lambda _e: self.on_select())

        btns = ttk.Frame(top)
        btns.pack(fill="x", pady=(10, 0))

        ttk.Button(btns, text="Recarregar", command=self.refresh).pack(side="left")
        ttk.Button(btns, text="Ver detalhes", command=self.show_selected_details).pack(side="left", padx=8)
        ttk.Button(btns, text="Copiar protocolo", command=self.copy_protocol).pack(side="left", padx=8)
        ttk.Button(btns, text="Exportar JSON", command=self.export_json).pack(side="left", padx=8)

        # Detalhes: tabela de eventos + log
        mid = ttk.Frame(frm)
        mid.pack(fill="both", expand=True, pady=(12, 0))

        # Eventos
        evf = ttk.LabelFrame(mid, text="Eventos do lote", padding=10)
        evf.pack(side="left", fill="both", expand=True)

        ev_cols = ("event_id", "cd", "desc", "recibo")
        self.ev_tree = ttk.Treeview(evf, columns=ev_cols, show="headings", height=14)
        self.ev_tree.heading("event_id", text="Id")
        self.ev_tree.heading("cd", text="Cd")
        self.ev_tree.heading("desc", text="Descrição")
        self.ev_tree.heading("recibo", text="Recibo")

        self.ev_tree.column("event_id", width=260)
        self.ev_tree.column("cd", width=60, anchor="center")
        self.ev_tree.column("desc", width=240)
        self.ev_tree.column("recibo", width=140)

        self.ev_tree.pack(fill="both", expand=True)

        # Log
        logf = ttk.LabelFrame(mid, text="Detalhes / Ocorrências", padding=10)
        logf.pack(side="left", fill="both", expand=True, padx=(10, 0))

        self.txt = tk.Text(logf, wrap="word", height=14)
        self.txt.pack(fill="both", expand=True)

    def log(self, s: str):
        self.txt.insert("end", s)
        self.txt.see("end")

    def clear_log(self):
        self.txt.delete("1.0", "end")

    def _require_company(self) -> Company:
        c = get_active_company(self.cfg.db_path)
        if not c:
            raise RuntimeError("Selecione uma empresa ativa na aba Tratamento XML.")
        return c

    def refresh(self):
        # Atualiza empresa ativa e lista de jobs
        c = get_active_company(self.cfg.db_path)
        if c:
            self.lbl_company.configure(text=f"Ativa: {c.name} | CNPJ: {c.cnpj_digits}")
        else:
            self.lbl_company.configure(text="Ativa: (nenhuma)")

        for iid in self.tree.get_children():
            self.tree.delete(iid)
        for iid in self.ev_tree.get_children():
            self.ev_tree.delete(iid)
        self.clear_log()
        self._selected_job_id = None
        self._jobs = []

        if not c:
            self.log("Selecione uma empresa ativa para visualizar o histórico.\n")
            return

        self._jobs = list_jobs(self.cfg.db_path, c.id, limit=100)
        for row in self._jobs:
            envio = f"{row.envio_cd or ''}"
            consulta = f"{row.consulta_cd or ''}"
            self.tree.insert(
                "", "end",
                iid=str(row.id),
                values=(
                    row.created_at,
                    row.ambiente,
                    row.protocolo or "",
                    envio,
                    consulta,
                    (row.zip_path or ""),
                )
            )

        self.log(f"✔ {len(self._jobs)} registro(s) carregado(s).\n")

    def on_select(self):
        sel = self.tree.selection()
        if not sel:
            return
        self._selected_job_id = int(sel[0])

    def copy_protocol(self):
        if not self._selected_job_id:
            messagebox.showinfo("Histórico", "Selecione um item.", parent=self.winfo_toplevel())
            return
        # pega da linha do tree
        vals = self.tree.item(str(self._selected_job_id), "values")
        protocolo = vals[2] if len(vals) > 2 else ""
        protocolo = (protocolo or "").strip()
        if not protocolo:
            messagebox.showinfo("Histórico", "Este item não tem protocolo.", parent=self.winfo_toplevel())
            return
        self.clipboard_clear()
        self.clipboard_append(protocolo)
        messagebox.showinfo("Histórico", "Protocolo copiado.", parent=self.winfo_toplevel())

    def show_selected_details(self):
        if not self._selected_job_id:
            messagebox.showinfo("Histórico", "Selecione um item.", parent=self.winfo_toplevel())
            return
        self._load_details(self._selected_job_id)

    def _load_details(self, job_id: int):
        self.clear_log()
        for iid in self.ev_tree.get_children():
            self.ev_tree.delete(iid)

        job, occs, events = _fetch_job_details(self.cfg.db_path, job_id)
        if not job:
            self.log("Não foi possível carregar detalhes.\n")
            return

        (
            _id, _company_id, created_at, ambiente, zip_path, protocolo,
            envio_cd, envio_desc, consulta_cd, consulta_desc,
            envio_xml_path, consulta_xml_path
        ) = job

        self.log(f"🧾 Job #{_id}\n")
        self.log(f"📅 Data/Hora: {created_at}\n")
        self.log(f"🌐 Ambiente: {ambiente}\n")
        self.log(f"📦 ZIP: {zip_path or '-'}\n")
        self.log(f"📌 Protocolo: {protocolo or '-'}\n")
        self.log(f"\n📨 Envio: {envio_cd or '-'} - {envio_desc or '-'}\n")
        self.log(f"🔎 Consulta: {consulta_cd or '-'} - {consulta_desc or '-'}\n")

        if envio_xml_path:
            self.log(f"\n📄 XML envio salvo em: {envio_xml_path}\n")
        if consulta_xml_path:
            self.log(f"📄 XML consulta salvo em: {consulta_xml_path}\n")

        # eventos
        if events:
            self.log("\n📄 Eventos:\n")
            for (event_id, cd, desc, recibo) in events:
                self.ev_tree.insert("", "end", values=(event_id, cd or "", desc or "", recibo or ""))
        else:
            self.log("\n📄 Eventos: (nenhum armazenado)\n")

        # ocorrências
        if occs:
            self.log("\n⚠ Ocorrências:\n")
            for scope, event_id, codigo, descricao, tipo, localizacao in occs:
                prefix = f"[{scope}]"
                if event_id:
                    prefix += f" ({event_id})"
                self.log(f"  - {prefix} [{codigo}] {descricao} | tipo={tipo} | {localizacao or '-'}\n")
        else:
            self.log("\n⚠ Ocorrências: (nenhuma)\n")

    def export_json(self):
        if not self._selected_job_id:
            messagebox.showinfo("Exportar", "Selecione um item.", parent=self.winfo_toplevel())
            return

        job_id = self._selected_job_id
        job, occs, events = _fetch_job_details(self.cfg.db_path, job_id)
        if not job:
            messagebox.showerror("Exportar", "Não foi possível carregar o item.", parent=self.winfo_toplevel())
            return

        data = {
            "job": {
                "id": job[0],
                "company_id": job[1],
                "created_at": job[2],
                "ambiente": job[3],
                "zip_path": job[4],
                "protocolo": job[5],
                "envio_cd": job[6],
                "envio_desc": job[7],
                "consulta_cd": job[8],
                "consulta_desc": job[9],
                "envio_xml_path": job[10],
                "consulta_xml_path": job[11],
            },
            "events": [
                {"event_id": e[0], "cd": e[1], "desc": e[2], "recibo": e[3]}
                for e in events
            ],
            "occurrences": [
                {
                    "scope": o[0],
                    "event_id": o[1],
                    "codigo": o[2],
                    "descricao": o[3],
                    "tipo": o[4],
                    "localizacao": o[5],
                }
                for o in occs
            ]
        }

        path = filedialog.asksaveasfilename(
            parent=self.winfo_toplevel(),
            title="Salvar JSON",
            defaultextension=".json",
            filetypes=[("JSON", "*.json")],
            initialfile=f"send_job_{job_id}.json",
        )
        if not path:
            return

        Path(path).write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        messagebox.showinfo("Exportar", "JSON exportado com sucesso.", parent=self.winfo_toplevel())
