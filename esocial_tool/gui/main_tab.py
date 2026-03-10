# gui/main_tab.py
from __future__ import annotations

import io
import json
import zipfile
import unicodedata
import re
from datetime import datetime
from pathlib import Path
from typing import Optional, Dict, List, Tuple

import tkinter as tk
from tkinter import ttk, filedialog, messagebox

from utils.xml_utils import parse_xml_bytes, detect_event
from core.processor import process_one
from core.assistant import FixAssistant
from infra.xsd_resolver import resolve_current_xsds, build_xsd_paths

from infra.db import (
    init_db,
    list_companies,
    add_company,
    update_company,
    delete_company,
    get_active_company,
    get_active_company_id,
    set_active_company_id,
    get_company_by_id,
    Company,
)


def sanitize_name(s: str) -> str:
    s = (s or "").strip()
    s = unicodedata.normalize("NFKD", s)
    s = s.encode("ascii", "ignore").decode("ascii")
    s = re.sub(r"[^A-Za-z0-9]+", "_", s)
    s = s.strip("_")
    return s.upper() if s else "EMPRESA"


def build_output_filename(company_name: str, event_type: str, now: datetime) -> str:
    nome = sanitize_name(company_name)
    mes = now.strftime("%m")
    ano = now.strftime("%Y")
    hhmm = now.strftime("%H%M")
    return f"{nome}_{event_type}_{mes}_{ano}_{hhmm}.zip"


class CompanyEditorDialog(tk.Toplevel):
    def __init__(self, parent: tk.Misc, title: str, initial_name: str = "", initial_cnpj: str = ""):
        super().__init__(parent)
        self.title(title)
        self.resizable(False, False)
        self.grab_set()

        self._action = None
        self._name = None
        self._cnpj = None

        frm = ttk.Frame(self, padding=12)
        frm.pack(fill="both", expand=True)

        ttk.Label(frm, text="Nome da empresa:").grid(row=0, column=0, sticky="w")
        self.ent_name = ttk.Entry(frm, width=46)
        self.ent_name.grid(row=1, column=0, sticky="ew", pady=(2, 8))
        self.ent_name.insert(0, initial_name)

        ttk.Label(frm, text="CNPJ (14 dígitos):").grid(row=2, column=0, sticky="w")
        self.ent_cnpj = ttk.Entry(frm, width=46)
        self.ent_cnpj.grid(row=3, column=0, sticky="ew", pady=(2, 10))
        self.ent_cnpj.insert(0, initial_cnpj)

        btns = ttk.Frame(frm)
        btns.grid(row=4, column=0, sticky="e")

        ttk.Button(btns, text="Cancelar", command=self._cancel).pack(side="right", padx=(6, 0))
        ttk.Button(btns, text="Salvar", command=self._save).pack(side="right")

        self.protocol("WM_DELETE_WINDOW", self._cancel)
        self.bind("<Escape>", lambda _e: self._cancel())
        self.bind("<Return>", lambda _e: self._save())

        self.ent_name.focus_set()

    def _save(self):
        name = (self.ent_name.get() or "").strip()
        cnpj = (self.ent_cnpj.get() or "").strip()
        if not name:
            messagebox.showerror("Empresa", "Nome da empresa é obrigatório.", parent=self)
            return
        if len(re.sub(r"\D+", "", cnpj)) != 14:
            messagebox.showerror("Empresa", "CNPJ deve ter 14 dígitos (apenas números).", parent=self)
            return
        self._action = "save"
        self._name = name
        self._cnpj = cnpj
        self.destroy()

    def _cancel(self):
        self._action = "cancel"
        self.destroy()

    def show(self) -> Tuple[str, Optional[str], Optional[str]]:
        self.wait_window()
        return self._action or "cancel", self._name, self._cnpj


class MainTab(ttk.Frame):
    """
    Aba (Frame) com toda a UI de tratamento.
    """

    def __init__(self, parent, cfg):
        super().__init__(parent, padding=12)
        self.cfg = cfg

        self.input_path: Optional[str] = None

        # XSD
        self.xsd_paths: Optional[Dict[str, str]] = None
        self.xsd_info_text: str = "XSD: não baixado"
        self.use_xsd_var = tk.BooleanVar(value=self.cfg.enable_xsd_validation)

        # IMPORTANTÍSSIMO: FixAssistant precisa do toplevel como parent
        self.assistant = FixAssistant(gui_parent=self.winfo_toplevel())

        # Multiempresa
        self._companies: List[Company] = []
        self._company_combo_map: Dict[str, int] = {}

        init_db(self.cfg.db_path)
        self._build()
        self.refresh_companies()

    # ---------------- UI ----------------

    def _build(self):
        frm = ttk.Frame(self)
        frm.pack(fill="both", expand=True)

        # Empresa ativa
        emp = ttk.LabelFrame(frm, text="Empresa ativa", padding=10)
        emp.pack(fill="x")

        self.lbl_emp = ttk.Label(emp, text="Ativa: (nenhuma)")
        self.lbl_emp.pack(side="left", anchor="w")
        ttk.Button(emp, text="Atualizar", command=self.refresh_companies).pack(side="right")

        # Entrada/Saída
        io_box = ttk.LabelFrame(frm, text="Entrada / Saída (automática)", padding=10)
        io_box.pack(fill="x", pady=(10, 0))

        self.lbl_in = ttk.Label(io_box, text="Entrada: (nenhuma)")
        self.lbl_in.grid(row=0, column=0, sticky="w")
        ttk.Button(io_box, text="Selecionar XML/ZIP...", command=self.on_pick_input).grid(row=0, column=1, padx=8, sticky="e")

        self.lbl_out = ttk.Label(io_box, text="Saída: será gerada automaticamente na pasta da entrada.")
        self.lbl_out.grid(row=1, column=0, sticky="w", pady=(8, 0))

        io_box.grid_columnconfigure(0, weight=1)

        # XSD
        xsd = ttk.LabelFrame(frm, text="Validação XSD (oficial eSocial — produção vigente)", padding=10)
        xsd.pack(fill="x", pady=(10, 0))

        ttk.Checkbutton(
            xsd,
            text="Validar XML tratado contra XSD oficial (requer baixar XSD)",
            variable=self.use_xsd_var
        ).grid(row=0, column=0, sticky="w")

        self.lbl_xsd = ttk.Label(xsd, text=self.xsd_info_text)
        self.lbl_xsd.grid(row=1, column=0, sticky="w", pady=(6, 0))

        self.btn_fetch_xsd = ttk.Button(xsd, text="Baixar/Atualizar XSD agora", command=self.on_fetch_xsd)
        self.btn_fetch_xsd.grid(row=0, column=1, padx=8, sticky="e")

        xsd.grid_columnconfigure(0, weight=1)

        # Ações
        act = ttk.Frame(frm)
        act.pack(fill="x", pady=(12, 0))

        self.btn_run = ttk.Button(act, text="Processar", command=self.on_run)
        self.btn_run.pack(side="left")

        self.pb = ttk.Progressbar(act, mode="indeterminate")
        self.pb.pack(side="left", fill="x", expand=True, padx=10)

        self.status = ttk.Label(act, text="Pronto.")
        self.status.pack(side="left")

        # Log
        logf = ttk.LabelFrame(frm, text="Log / Relatório", padding=10)
        logf.pack(fill="both", expand=True, pady=(12, 0))

        self.txt = tk.Text(logf, wrap="word", height=18)
        self.txt.pack(fill="both", expand=True)

        self.log("✔ UI pronta (aba Tratamento XML).\n")

    def log(self, s: str):
        self.txt.insert("end", s)
        self.txt.see("end")

    def set_busy(self, busy: bool, status: str):
        self.status.configure(text=status)
        if busy:
            self.pb.start(12)
            self.btn_run.configure(state="disabled")
            self.btn_fetch_xsd.configure(state="disabled")
        else:
            self.pb.stop()
            self.btn_run.configure(state="normal")
            self.btn_fetch_xsd.configure(state="normal")

    # ---------------- Multiempresa ----------------

    def refresh_companies(self):
        self._companies = list_companies(self.cfg.db_path)

        active = get_active_company(self.cfg.db_path)
        if active:
            self.lbl_emp.configure(text=f"Ativa: {active.name} | CNPJ: {active.cnpj_digits}")
        else:
            self.lbl_emp.configure(text="Ativa: (nenhuma)")

        self._preview_output_names()

    def get_selected_company_id(self) -> Optional[int]:
        disp = (self.cmb_company.get() or "").strip()
        return self._company_combo_map.get(disp)

    def on_select_company(self):
        cid = self.get_selected_company_id()
        if not cid:
            return
        c = get_company_by_id(self.cfg.db_path, cid)
        if c:
            self.log(f"🏢 Selecionada: {c.name} ({c.cnpj_digits})\n")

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
            messagebox.showerror("Empresa", "Empresa não encontrada.", parent=self.winfo_toplevel())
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
            messagebox.showerror("Empresa", "Empresa não encontrada.", parent=self.winfo_toplevel())
            return

        ok = messagebox.askyesno(
            "Excluir empresa",
            f"Excluir '{c.name}' (CNPJ {c.cnpj_digits})?\n\nIsso não pode ser desfeito.",
            parent=self.winfo_toplevel()
        )
        if not ok:
            return
        try:
            delete_company(self.cfg.db_path, cid)
            self.refresh_companies()
            messagebox.showinfo("Empresa", "Empresa excluída.", parent=self.winfo_toplevel())
        except Exception as ex:
            messagebox.showerror("Empresa", f"Falha ao excluir:\n{ex}", parent=self.winfo_toplevel())

    def _require_company(self) -> Company:
        company = get_active_company(self.cfg.db_path)
        if self.cfg.require_company_active and not company:
            raise RuntimeError("Selecione uma empresa ativa antes de processar.")
        return company

    # ---------------- XSD ----------------

    def on_fetch_xsd(self):
        self.set_busy(True, "Baixando XSD oficial...")
        self.log("\n⬇️ Baixando XSD oficial vigente (gov.br)...\n")

        def worker():
            try:
                res = resolve_current_xsds(cache_dir=self.cfg.xsd_cache_dir)
                self.xsd_paths = build_xsd_paths(res)
                self.xsd_info_text = f"XSD: OK — produção em {res.chosen_prod_date.strftime('%d/%m/%Y')}"
                self.after(0, lambda: self.lbl_xsd.configure(text=self.xsd_info_text))
                self.after(0, lambda: self.log(f"✅ XSD baixado: produção em {res.chosen_prod_date.strftime('%d/%m/%Y')}\n"))
                self.after(0, lambda: messagebox.showinfo("XSD", self.xsd_info_text, parent=self.winfo_toplevel()))
            except Exception as ex:
                self.after(0, lambda: messagebox.showerror("XSD", f"Falha ao baixar/identificar XSD:\n{ex!r}", parent=self.winfo_toplevel()))
                self.after(0, lambda: self.log(f"❌ Falha XSD: {ex!r}\n"))
            finally:
                self.after(0, lambda: self.set_busy(False, "Pronto."))

        import threading
        threading.Thread(target=worker, daemon=True).start()

    def _ensure_xsd_if_needed(self):
        if not self.use_xsd_var.get():
            return
        if self.xsd_paths:
            return
        res = resolve_current_xsds(cache_dir=self.cfg.xsd_cache_dir)
        self.xsd_paths = build_xsd_paths(res)
        self.xsd_info_text = f"XSD: OK — produção em {res.chosen_prod_date.strftime('%d/%m/%Y')}"
        self.lbl_xsd.configure(text=self.xsd_info_text)
        self.log(f"✅ XSD baixado automaticamente: produção em {res.chosen_prod_date.strftime('%d/%m/%Y')}\n")

    # ---------------- Entrada ----------------

    def on_pick_input(self):
        path = filedialog.askopenfilename(
            parent=self.winfo_toplevel(),
            title="Selecione um XML ou ZIP",
            filetypes=[("XML ou ZIP", "*.xml *.zip"), ("XML", "*.xml"), ("ZIP", "*.zip"), ("Todos", "*.*")]
        )
        if not path:
            return
        self.input_path = path
        self.lbl_in.configure(text=f"Entrada: {path}")
        self.log(f"\n📥 Entrada: {path}\n")
        self._preview_output_names()

    def _preview_output_names(self):
        if not self.input_path:
            return
        try:
            company = get_active_company(self.cfg.db_path)
            if not company:
                self.lbl_out.configure(text="Saída: (selecione uma empresa ativa para gerar o nome automático).")
                return

            now = datetime.now()
            types = self.detect_event_types(self.input_path)
            base_dir = Path(self.input_path).parent

            if types == {"S2220"}:
                out = base_dir / build_output_filename(company.name, "S2220", now)
                self.lbl_out.configure(text=f"Saída: {out}")
            elif types == {"S2240"}:
                out = base_dir / build_output_filename(company.name, "S2240", now)
                self.lbl_out.configure(text=f"Saída: {out}")
            else:
                out1 = base_dir / build_output_filename(company.name, "S2220", now)
                out2 = base_dir / build_output_filename(company.name, "S2240", now)
                self.lbl_out.configure(text=f"Saída: (MIXTO) {out1.name}  e  {out2.name}")
        except Exception as ex:
            self.lbl_out.configure(text=f"Saída: (não foi possível prever) {ex!r}")

    def detect_event_types(self, input_path: str) -> set[str]:
        raw = Path(input_path).read_bytes()
        types = set()

        if input_path.lower().endswith(".zip"):
            with zipfile.ZipFile(io.BytesIO(raw), "r") as zin:
                for name in zin.namelist():
                    if name.lower().endswith(".xml"):
                        root = parse_xml_bytes(zin.read(name))
                        types.add(detect_event(root))
        else:
            if not input_path.lower().endswith(".xml"):
                return {"UNKNOWN"}
            root = parse_xml_bytes(raw)
            types.add(detect_event(root))

        if "UNKNOWN" in types and (("S2220" in types) or ("S2240" in types)):
            types.remove("UNKNOWN")
        return types or {"UNKNOWN"}

    # ---------------- Processamento ----------------

    def on_run(self):
        if not self.input_path:
            messagebox.showwarning("Entrada", "Selecione um XML ou ZIP.", parent=self.winfo_toplevel())
            return

        try:
            company = self._require_company()
        except Exception as ex:
            messagebox.showerror("Empresa", str(ex), parent=self.winfo_toplevel())
            return

        types = self.detect_event_types(self.input_path)
        if types == {"UNKNOWN"}:
            messagebox.showerror("Erro", "Não foi possível identificar o tipo do evento (S-2220 / S-2240).", parent=self.winfo_toplevel())
            return

        if self.use_xsd_var.get():
            try:
                self._ensure_xsd_if_needed()
            except Exception as ex:
                messagebox.showerror("XSD", f"Não foi possível preparar o XSD:\n{ex!r}", parent=self.winfo_toplevel())
                return

        now = datetime.now()
        base_dir = Path(self.input_path).parent

        out_paths: Dict[str, Path] = {}
        if types == {"S2220"}:
            out_paths["S2220"] = base_dir / build_output_filename(company.name, "S2220", now)
        elif types == {"S2240"}:
            out_paths["S2240"] = base_dir / build_output_filename(company.name, "S2240", now)
        else:
            out_paths["S2220"] = base_dir / build_output_filename(company.name, "S2220", now)
            out_paths["S2240"] = base_dir / build_output_filename(company.name, "S2240", now)

        self.set_busy(True, "Processando...")
        self.log(f"\n⚙️ Iniciando processamento.\n📌 Empresa ativa: {company.name} ({company.cnpj_digits})\n")

        def worker():
            try:
                results_by_type = self._process_file_split_by_type(self.input_path, out_paths, company)

                for ev_type, (zip_path, results) in results_by_type.items():
                    report_path = str(Path(zip_path).with_suffix(self.cfg.report_suffix))
                    with open(report_path, "w", encoding="utf-8") as f:
                        json.dump(results, f, ensure_ascii=False, indent=2)

                    self.after(0, lambda ev=ev_type, z=zip_path, r=report_path: self.log(
                        f"\n✅ {ev} finalizado.\n📦 ZIP: {z}\n🧾 Relatório: {r}\n"
                    ))

                msg = "\n".join([f"{k}: {v[0]}" for k, v in results_by_type.items()])
                self.after(0, lambda: messagebox.showinfo("Concluído", f"Processamento concluído!\n\n{msg}", parent=self.winfo_toplevel()))

            except Exception as ex:
                self.after(0, lambda: messagebox.showerror("Erro", f"Falha no processamento:\n{ex!r}", parent=self.winfo_toplevel()))
                self.after(0, lambda: self.log(f"❌ Erro: {ex!r}\n"))
            finally:
                self.after(0, lambda: self.set_busy(False, "Pronto."))

        import threading
        threading.Thread(target=worker, daemon=True).start()

    def _process_file_split_by_type(self, input_path: str, out_paths: Dict[str, Path], company: Company):
        raw = Path(input_path).read_bytes()

        zout_map: Dict[str, zipfile.ZipFile] = {}
        results_map: Dict[str, List[dict]] = {}

        try:
            for ev_type, outp in out_paths.items():
                zout_map[ev_type] = zipfile.ZipFile(str(outp), "w", compression=zipfile.ZIP_DEFLATED)
                results_map[ev_type] = []

            def write_result(ev_type: str, input_name: str, out_name: str, pr):
                results_map[ev_type].append({
                    "input_name": input_name,
                    "event": pr.event,
                    "treated": True,
                    "output_name": out_name,
                    "fixes": pr.fixes,
                    "issues": pr.issues,
                })

            def add_untreated(first_key: str, input_name: str, ev: str, reason: str):
                results_map[first_key].append({
                    "input_name": input_name,
                    "event": ev,
                    "treated": False,
                    "output_name": None,
                    "fixes": [],
                    "issues": [reason],
                })

            def process_one_xml_bytes(xml_bytes: bytes, input_name: str):
                root = parse_xml_bytes(xml_bytes)
                ev = detect_event(root)

                if ev not in ("S2220", "S2240"):
                    first_key = next(iter(results_map.keys()))
                    add_untreated(first_key, input_name, ev, "Evento não identificado (não tratado).")
                    return

                pr = process_one(
                    root=root,
                    filename=input_name,
                    company=company,
                    cfg=self.cfg,
                    xsd_paths=self.xsd_paths if self.use_xsd_var.get() else None,
                    assistant=self.assistant,
                )

                out_name = f"{self.cfg.output_folder_in_zip}/{Path(input_name).name}"
                zout_map[ev].writestr(out_name, pr.output_xml)
                write_result(ev, input_name, out_name, pr)

            if input_path.lower().endswith(".zip"):
                with zipfile.ZipFile(io.BytesIO(raw), "r") as zin:
                    names = [n for n in zin.namelist() if n.lower().endswith(".xml") and not n.endswith("/")]
                    if not names:
                        raise RuntimeError("ZIP não contém XMLs.")
                    for name in names:
                        process_one_xml_bytes(zin.read(name), name)
            else:
                if not input_path.lower().endswith(".xml"):
                    raise RuntimeError("Entrada não é .xml nem .zip.")
                process_one_xml_bytes(raw, Path(input_path).name)

        finally:
            for z in zout_map.values():
                try:
                    z.close()
                except Exception:
                    pass

        out = {}
        for ev_type, outp in out_paths.items():
            if ev_type in results_map:
                out[ev_type] = (str(outp), results_map[ev_type])
        return out
