from __future__ import annotations

import re
import shutil
import sqlite3
import threading
import zipfile
from datetime import datetime
from pathlib import Path
from typing import Callable, Optional
from xml.etree import ElementTree as ET

import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from infra.db import Company, get_active_company
from infra.send_history import (
    create_send_job,
    find_job_by_protocolo,
    update_send_job_consulta,
    update_send_job_envio,
)
from send.return_parser import parse_consulta_lote_response, parse_envio_lote_response
from send.sender import (
    consult_protocol_to_esocial,
    consult_s1000_identificadores_empregador,
    send_zip_to_esocial,
)


def _default_send_logs_dir(cfg) -> str:
    d = getattr(cfg, "send_logs_dir", None)
    if d:
        return str(Path(d))
    db_path = Path(cfg.db_path)
    return str(db_path.parent / "send_logs")


def save_ws_xml(cfg, prefix: str, xml_bytes: bytes) -> str:
    base_dir = Path(_default_send_logs_dir(cfg))
    base_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    p = base_dir / f"{prefix}_{stamp}.xml"
    p.write_bytes(xml_bytes)
    return str(p)


class SenderWindow(ttk.Frame):
    def __init__(
        self,
        parent,
        cfg,
        cert_provider: Optional[Callable[[], tuple[str, str]]] = None,
        s1000_parent: Optional[tk.Misc] = None,
    ):
        super().__init__(parent, padding=12)
        self.cfg = cfg
        self.cert_provider = cert_provider
        self.s1000_parent = s1000_parent

        self.zip_path: Optional[str] = None
        self.last_protocol: Optional[str] = None
        self.last_job_id: Optional[int] = None
        self.s1000_validated_keys: set[tuple] = set()

        self._build()
        self._refresh_company()

    def _build(self):
        frm = ttk.Frame(self)
        frm.pack(fill="both", expand=True)

        emp = ttk.LabelFrame(frm, text="Empresa ativa", padding=10)
        emp.pack(fill="x")
        ttk.Label(emp, text="Ativa:").grid(row=0, column=0, sticky="w")
        self.lbl_company = ttk.Label(emp, text="(nenhuma)")
        self.lbl_company.grid(row=0, column=1, sticky="ew", padx=(8, 8))
        ttk.Button(emp, text="Atualizar", command=self._refresh_company).grid(row=0, column=2, sticky="e")
        emp.grid_columnconfigure(1, weight=1)

        zf = ttk.LabelFrame(frm, text="ZIP tratado para envio", padding=10)
        zf.pack(fill="x", pady=(10, 0))

        self.lbl_zip = ttk.Label(zf, text="ZIP: (nenhum)")
        self.lbl_zip.grid(row=0, column=0, sticky="w")
        ttk.Button(zf, text="Selecionar ZIP...", command=self.on_pick_zip).grid(row=0, column=1, padx=8, sticky="e")
        zf.grid_columnconfigure(0, weight=1)

        cfgf = ttk.LabelFrame(frm, text="Configuracao do eSocial", padding=10)
        cfgf.pack(fill="x", pady=(10, 0))

        ttk.Label(cfgf, text="Ambiente:").grid(row=0, column=0, sticky="w")
        self.cmb_amb = ttk.Combobox(cfgf, state="readonly", values=["restrita", "prod"], width=18)
        self.cmb_amb.grid(row=0, column=1, sticky="w", padx=8)
        self.cmb_amb.set("restrita")

        ttk.Label(cfgf, text="Grupo do lote:").grid(row=0, column=2, sticky="w", padx=(16, 0))
        self.spn_grupo = ttk.Spinbox(cfgf, from_=1, to=9, width=6)
        self.spn_grupo.grid(row=0, column=3, sticky="w", padx=8)
        self.spn_grupo.set("2")

        self.var_auto_consult = tk.BooleanVar(value=True)
        ttk.Checkbutton(
            cfgf,
            text="Apos enviar, consultar automaticamente ate finalizar",
            variable=self.var_auto_consult,
        ).grid(row=1, column=0, columnspan=4, sticky="w", pady=(10, 0))

        self.var_save_ws_xml = tk.BooleanVar(value=True)
        ttk.Checkbutton(
            cfgf,
            text="Salvar XML bruto de retorno (auditoria)",
            variable=self.var_save_ws_xml,
        ).grid(row=2, column=0, columnspan=4, sticky="w", pady=(8, 0))

        cfgf.grid_columnconfigure(1, weight=1)
        cfgf.grid_columnconfigure(2, weight=1)

        self.tabs = ttk.Notebook(frm)
        self.tabs.pack(fill="both", expand=True, pady=(10, 0))

        self.tab_envio = ttk.Frame(self.tabs, padding=0)
        self.tabs.add(self.tab_envio, text="Envio")

        act = ttk.Frame(self.tab_envio)
        act.pack(fill="x", pady=(12, 0))

        self.btn_send = ttk.Button(act, text="Enviar", command=self.on_send)
        self.btn_send.pack(side="left")

        self.btn_consult = ttk.Button(act, text="Consultar Protocolo", command=self.on_consult)
        self.btn_consult.pack(side="left", padx=(8, 0))

        self.pb = ttk.Progressbar(act, mode="indeterminate")
        self.pb.pack(side="left", fill="x", expand=True, padx=10)

        self.status = ttk.Label(act, text="Pronto.")
        self.status.pack(side="left")

        prot = ttk.LabelFrame(self.tab_envio, text="Protocolo", padding=10)
        prot.pack(fill="x", pady=(10, 0))

        ttk.Label(prot, text="Protocolo do lote:").grid(row=0, column=0, sticky="w")
        self.ent_protocol = ttk.Entry(prot, width=60)
        self.ent_protocol.grid(row=0, column=1, sticky="ew", padx=8)
        ttk.Button(prot, text="Copiar do ultimo envio", command=self.on_copy_last).grid(row=0, column=2, sticky="e")
        prot.grid_columnconfigure(1, weight=1)

        self._build_s1000_section(self.s1000_parent or self.tab_envio)

        logf = ttk.LabelFrame(self.tab_envio, text="Log / Resultado", padding=10)
        logf.pack(fill="both", expand=True, pady=(12, 0))

        self.txt = tk.Text(logf, wrap="word", height=18)
        self.txt.pack(fill="both", expand=True)

        self.log("Aba Envio eSocial pronta.\n")
        self.log("Fluxo: Selecionar ZIP -> Certificado -> Enviar -> Consultar.\n")

    def focus_s1000_tab(self):
        return

    def focus_envio_tab(self):
        self.tabs.select(self.tab_envio)

    def _build_s1000_section(self, parent):
        emp = ttk.LabelFrame(parent, text="Empresa ativa", padding=10)
        emp.pack(fill="x")
        ttk.Label(emp, text="Ativa:").grid(row=0, column=0, sticky="w")
        self.lbl_company_s1000 = ttk.Label(emp, text="(nenhuma)")
        self.lbl_company_s1000.grid(row=0, column=1, sticky="ew", padx=(8, 8))
        ttk.Button(emp, text="Atualizar", command=self._refresh_company).grid(row=0, column=2, sticky="e")
        emp.grid_columnconfigure(1, weight=1)

        pre = ttk.LabelFrame(parent, text="Pre-check S-1000", padding=10)
        pre.pack(fill="x", pady=(10, 0))

        self.var_require_s1000 = tk.BooleanVar(value=True)
        ttk.Checkbutton(
            pre,
            text="Exigir validacao do S-1000 antes de enviar S-2220/S-2240",
            variable=self.var_require_s1000,
            command=self._invalidate_s1000_validation,
        ).grid(row=0, column=0, columnspan=4, sticky="w")

        ttk.Label(pre, text="Protocolo S-1000:").grid(row=1, column=0, sticky="w", pady=(8, 0))
        self.ent_s1000_protocol = ttk.Entry(pre, width=62)
        self.ent_s1000_protocol.grid(row=1, column=1, sticky="ew", padx=8, pady=(8, 0))

        ttk.Label(pre, text="Competencia (MM/AAAA):").grid(row=1, column=2, sticky="w", padx=(8, 0), pady=(8, 0))
        self.ent_s1000_comp = ttk.Entry(pre, width=12)
        self.ent_s1000_comp.grid(row=1, column=3, sticky="w", padx=(8, 0), pady=(8, 0))

        ttk.Label(pre, text="CPF trab:").grid(row=2, column=0, sticky="w", pady=(8, 0))
        self.ent_worker_cpf = ttk.Entry(pre, width=20)
        self.ent_worker_cpf.grid(row=2, column=1, sticky="w", padx=8, pady=(8, 0))

        ttk.Label(pre, text="Matricula:").grid(row=2, column=2, sticky="w", padx=(8, 0), pady=(8, 0))
        self.ent_worker_matricula = ttk.Entry(pre, width=18)
        self.ent_worker_matricula.grid(row=2, column=3, sticky="w", padx=(8, 0), pady=(8, 0))

        self.btn_autofind_s1000 = ttk.Button(pre, text="Auto localizar S-1000", command=self.on_autofind_s1000)
        self.btn_autofind_s1000.grid(row=3, column=1, sticky="w", pady=(8, 0))
        self.btn_fetch_s1000_ws = ttk.Button(
            pre,
            text="Buscar S-1000 no eSocial",
            command=self.on_fetch_s1000_ws,
        )
        self.btn_fetch_s1000_ws.grid(row=5, column=1, sticky="w", pady=(8, 0))
        self.btn_autofind_s1000_batch = ttk.Button(
            pre,
            text="Auto localizar em lote (ZIP)",
            command=self.on_autofind_s1000_batch,
        )
        self.btn_autofind_s1000_batch.grid(row=3, column=0, sticky="w", pady=(8, 0))

        self.btn_validate_s1000 = ttk.Button(pre, text="Validar S-1000", command=self.on_validate_s1000)
        self.btn_validate_s1000.grid(row=3, column=3, sticky="e", pady=(8, 0))

        self.btn_export_s1000 = ttk.Button(pre, text="Exportar S-1000", command=self.on_export_s1000)
        self.btn_export_s1000.grid(row=3, column=2, sticky="e", padx=(0, 8), pady=(8, 0))
        self.btn_import_s1000 = ttk.Button(pre, text="Importar retorno S-1000 (XML)", command=self.on_import_s1000_xml)
        self.btn_import_s1000.grid(row=4, column=2, sticky="e", padx=(0, 8), pady=(8, 0))

        self.lbl_s1000_status = ttk.Label(pre, text="Status: nao validado")
        self.lbl_s1000_status.grid(row=4, column=0, columnspan=2, sticky="w", pady=(8, 0))

        self.ent_s1000_protocol.bind("<KeyRelease>", lambda _e: self._invalidate_s1000_validation())
        self.ent_s1000_comp.bind("<KeyRelease>", lambda _e: self._invalidate_s1000_validation())
        self.cmb_amb.bind("<<ComboboxSelected>>", lambda _e: self._invalidate_s1000_validation())

        pre.grid_columnconfigure(1, weight=1)

        logf = ttk.LabelFrame(parent, text="Log / Eventos S-1000", padding=10)
        logf.pack(fill="both", expand=True, pady=(12, 0))
        self.txt_s1000 = tk.Text(logf, wrap="word", height=14)
        self.txt_s1000.pack(fill="both", expand=True)

    def log(self, s: str):
        self.txt.insert("end", s)
        self.txt.see("end")
        if hasattr(self, "txt_s1000"):
            self.txt_s1000.insert("end", s)
            self.txt_s1000.see("end")

    def set_busy(self, busy: bool, status: str):
        self.status.configure(text=status)
        if busy:
            self.pb.start(12)
            self.btn_send.configure(state="disabled")
            self.btn_consult.configure(state="disabled")
            self.btn_validate_s1000.configure(state="disabled")
            self.btn_export_s1000.configure(state="disabled")
            self.btn_autofind_s1000.configure(state="disabled")
            self.btn_autofind_s1000_batch.configure(state="disabled")
            self.btn_import_s1000.configure(state="disabled")
            self.btn_fetch_s1000_ws.configure(state="disabled")
        else:
            self.pb.stop()
            self.btn_send.configure(state="normal")
            self.btn_consult.configure(state="normal")
            self.btn_validate_s1000.configure(state="normal")
            self.btn_export_s1000.configure(state="normal")
            self.btn_autofind_s1000.configure(state="normal")
            self.btn_autofind_s1000_batch.configure(state="normal")
            self.btn_import_s1000.configure(state="normal")
            self.btn_fetch_s1000_ws.configure(state="normal")

    def _refresh_company(self):
        c = get_active_company(self.cfg.db_path)
        if c:
            self.lbl_company.configure(text=f"{c.name} | CNPJ: {c.cnpj_digits}")
            if hasattr(self, "lbl_company_s1000"):
                self.lbl_company_s1000.configure(text=f"{c.name} | CNPJ: {c.cnpj_digits}")
        else:
            self.lbl_company.configure(text="(nenhuma)")
            if hasattr(self, "lbl_company_s1000"):
                self.lbl_company_s1000.configure(text="(nenhuma)")
        self._invalidate_s1000_validation()

    def _require_company(self) -> Company:
        c = get_active_company(self.cfg.db_path)
        if not c:
            raise RuntimeError("Selecione uma empresa ativa na aba Tratamento XML.")
        return c

    def _validate_cert_inputs(self):
        if not callable(self.cert_provider):
            raise RuntimeError("Aba Certificado indisponivel.")
        pfx, pwd = self.cert_provider()
        pfx = (pfx or "").strip()
        if not pfx or not Path(pfx).exists():
            raise RuntimeError("Selecione um certificado PFX/P12 valido na aba Certificado.")
        pwd = pwd or ""
        if not pwd:
            raise RuntimeError("Informe a senha do certificado na aba Certificado.")
        amb = (self.cmb_amb.get() or "").strip()
        return pfx, pwd, amb

    def _validate_send_inputs(self):
        if not self.zip_path or not Path(self.zip_path).exists():
            raise RuntimeError("Selecione um ZIP tratado valido.")
        pfx, pwd, amb = self._validate_cert_inputs()
        grupo = int(self.spn_grupo.get())
        return pfx, pwd, amb, grupo

    def _invalidate_s1000_validation(self):
        self.s1000_validated_keys.clear()
        if hasattr(self, "lbl_s1000_status"):
            self.lbl_s1000_status.configure(text="Status: nao validado")

    def _normalize_competencia(self, txt: str) -> str:
        txt = (txt or "").strip()
        if not re.fullmatch(r"(0[1-9]|1[0-2])/[0-9]{4}", txt):
            raise RuntimeError("Competencia invalida. Use MM/AAAA.")
        return txt

    def _current_s1000_key(self, company_id: int, amb: str) -> tuple:
        proto = (self.ent_s1000_protocol.get() or "").strip()
        comp = self._normalize_competencia(self.ent_s1000_comp.get())
        return (company_id, amb.strip().lower(), proto, comp)

    def _protocol_in_history_looks_s1000(self, company_id: int, protocolo: str) -> bool:
        protocolo = (protocolo or "").strip()
        if not protocolo:
            return False
        with sqlite3.connect(self.cfg.db_path) as con:
            row = con.execute(
                """
                SELECT COALESCE(zip_path, '')
                FROM send_jobs
                WHERE company_id=? AND protocolo=?
                ORDER BY id DESC
                LIMIT 1
                """,
                (company_id, protocolo),
            ).fetchone()
        if not row:
            return False
        return "s1000" in (row[0] or "").lower()

    def _is_consulta_ok_for_s1000(self, cons) -> tuple[bool, str]:
        if (cons.status.cdResposta or "").strip() not in ("201", "202"):
            return False, f"Lote do protocolo retornou {cons.status.cdResposta}."
        for o in cons.status.ocorrencias or []:
            if (o.tipo or "").strip() == "1":
                return False, f"Ocorrencia de erro no lote: [{o.codigo}] {o.descricao}"
        for ev in cons.eventos or []:
            ev_cd = (ev.cdResposta or "").strip()
            if ev_cd and ev_cd not in ("201", "202"):
                return False, f"Evento com retorno {ev_cd}: {ev.descResposta or ''}"
            for o in ev.ocorrencias or []:
                if (o.tipo or "").strip() == "1":
                    return False, f"Erro no evento: [{o.codigo}] {o.descricao}"
        return True, "Consulta do protocolo sem erros."

    def _extract_workers_from_zip(self, zip_path: str):
        rows = []
        with zipfile.ZipFile(zip_path, "r") as zf:
            for name in sorted(zf.namelist()):
                if name.endswith("/") or not name.lower().endswith(".xml"):
                    continue
                raw = zf.read(name)
                try:
                    root = ET.fromstring(raw)
                except Exception:
                    continue
                cpf = ""
                matricula = ""
                dt_aso = ""
                for n in root.iter():
                    tag = n.tag.rsplit("}", 1)[-1] if isinstance(n.tag, str) else ""
                    txt = (n.text or "").strip()
                    if tag == "cpfTrab" and txt:
                        cpf = txt
                    elif tag == "matricula" and txt and not matricula:
                        matricula = txt
                    elif tag == "dtAso" and txt:
                        dt_aso = txt
                comp = ""
                if re.fullmatch(r"\d{4}-\d{2}-\d{2}", dt_aso):
                    comp = f"{dt_aso[5:7]}/{dt_aso[0:4]}"
                if cpf or matricula or comp:
                    rows.append((cpf, matricula, comp, name))
        return rows

    def _validate_s1000_protocol(self, company, amb, pfx, pwd, proto):
        hist_hint = self._protocol_in_history_looks_s1000(company.id, proto)

        # 1) caminho tradicional: protocolo de lote
        try:
            raw = consult_protocol_to_esocial(
                protocolo=proto,
                ambiente=amb,
                pfx_path=pfx,
                pfx_password=pwd,
                timeout=60,
            )
            cons = parse_consulta_lote_response(raw)
            ok, detail = self._is_consulta_ok_for_s1000(cons)
            if ok:
                return ok, detail, hist_hint
        except Exception:
            pass

        # 2) fallback: protocolo pode ser recibo do evento S-1000
        per_apur = self._resolve_per_apur_for_s1000_query()

        raw_ids = consult_s1000_identificadores_empregador(
            ambiente=amb,
            pfx_path=pfx,
            pfx_password=pwd,
            tp_insc_empregador="1",
            nr_insc_empregador=company.cnpj_digits,
            per_apur=per_apur,
            timeout=60,
        )
        cd, desc, recibos = self._parse_s1000_identificadores_response(raw_ids)
        if cd not in ("201", "202"):
            return False, f"Consulta de identificadores retornou {cd}: {desc}", hist_hint

        if not recibos:
            return False, "Consulta de identificadores sem recibo S-1000 para os filtros informados.", hist_hint

        if proto and proto in recibos:
            return True, "Recibo S-1000 localizado no historico do eSocial.", hist_hint
        if not proto:
            return True, "S-1000 localizado no historico do eSocial.", hist_hint
        return False, "Valor informado nao encontrado entre os recibos S-1000 retornados.", hist_hint

    def _parse_s1000_identificadores_response(self, xml_bytes: bytes) -> tuple[str, str, list[str]]:
        try:
            root = ET.fromstring(xml_bytes)
        except Exception as ex:
            raise RuntimeError(f"XML invalido na consulta de identificadores: {ex!r}") from ex

        cd = ""
        desc = ""
        recibos: list[str] = []
        tags_recibo = {"nrRecEvt", "nrRec", "nrRecibo", "recibo"}

        for n in root.iter():
            if not isinstance(n.tag, str):
                continue
            local = n.tag.rsplit("}", 1)[-1]
            txt = (n.text or "").strip()
            if not txt:
                continue
            if local == "cdResposta" and not cd:
                cd = txt
            elif local == "descResposta" and not desc:
                desc = txt
            elif local in tags_recibo:
                recibos.append(txt)

        # fallback por regex caso o layout varie
        if not recibos:
            raw_txt = xml_bytes.decode("utf-8", errors="ignore")
            for pat in (
                r"<(?:\w+:)?nrRecEvt>\s*([^<\s]+)\s*</(?:\w+:)?nrRecEvt>",
                r"<(?:\w+:)?nrRec>\s*([^<\s]+)\s*</(?:\w+:)?nrRec>",
                r"<(?:\w+:)?nrRecibo>\s*([^<\s]+)\s*</(?:\w+:)?nrRecibo>",
            ):
                recibos.extend(re.findall(pat, raw_txt))

        uniq = []
        seen = set()
        for r in recibos:
            if r not in seen:
                seen.add(r)
                uniq.append(r)
        return cd, desc, uniq

    def _resolve_per_apur_for_s1000_query(self) -> str:
        comp_txt = (self.ent_s1000_comp.get() or "").strip()
        if comp_txt:
            comp = self._normalize_competencia(comp_txt)
            return f"{comp[3:7]}-{comp[0:2]}"
        if self.zip_path and Path(self.zip_path).exists():
            rows = self._extract_workers_from_zip(self.zip_path)
            comps = sorted({r[2] for r in rows if r[2]})
            if comps:
                return f"{comps[0][3:7]}-{comps[0][0:2]}"
        return datetime.now().strftime("%Y-%m")

    def on_fetch_s1000_ws(self):
        try:
            company = self._require_company()
            pfx, pwd, amb = self._validate_cert_inputs()
            per_apur = self._resolve_per_apur_for_s1000_query()
        except Exception as ex:
            messagebox.showerror("Buscar S-1000 no eSocial", str(ex), parent=self.winfo_toplevel())
            return

        self.set_busy(True, "Buscando S-1000 no eSocial...")
        self.log(
            f"\nBuscando S-1000 no eSocial (empresa {company.cnpj_digits}, ambiente {amb}"
            f", perApur {per_apur})...\n"
        )

        def worker():
            try:
                raw = consult_s1000_identificadores_empregador(
                    ambiente=amb,
                    pfx_path=pfx,
                    pfx_password=pwd,
                    tp_insc_empregador="1",
                    nr_insc_empregador=company.cnpj_digits,
                    per_apur=per_apur,
                    timeout=60,
                )
                cd, desc, recibos = self._parse_s1000_identificadores_response(raw)
                raw_path = None
                if self.var_save_ws_xml.get():
                    raw_path = save_ws_xml(self.cfg, "ret_consulta_ids_s1000", raw)

                def ui_ok():
                    self.set_busy(False, "Pronto.")
                    self.log(f"Consulta identificadores S-1000: {cd} - {desc}\n")
                    if raw_path:
                        self.log(f"XML consulta identificadores salvo: {raw_path}\n")

                    if cd not in ("201", "202"):
                        messagebox.showwarning(
                            "Buscar S-1000 no eSocial",
                            f"Consulta retornou {cd} - {desc}.",
                            parent=self.winfo_toplevel(),
                        )
                        return
                    if not recibos:
                        messagebox.showwarning(
                            "Buscar S-1000 no eSocial",
                            "Nenhum recibo S-1000 encontrado para os filtros informados.",
                            parent=self.winfo_toplevel(),
                        )
                        return

                    escolhido = recibos[0]
                    self.ent_s1000_protocol.delete(0, "end")
                    self.ent_s1000_protocol.insert(0, escolhido)
                    self._invalidate_s1000_validation()
                    self.log(f"S-1000 encontrado no eSocial. Recibo/protocolo preenchido: {escolhido}\n")
                    if len(recibos) > 1:
                        self.log(f"Total de recibos retornados: {len(recibos)} (usando o primeiro).\n")

                self.after(0, ui_ok)
            except Exception as ex:
                def ui_err(err=ex):
                    self.set_busy(False, "Erro.")
                    messagebox.showerror("Buscar S-1000 no eSocial", f"Falha:\n{err!r}", parent=self.winfo_toplevel())
                    self.log(f"Falha busca S-1000 no eSocial: {err!r}\n")

                self.after(0, ui_err)

        threading.Thread(target=worker, daemon=True).start()

    def on_pick_zip(self):
        path = filedialog.askopenfilename(
            parent=self.winfo_toplevel(),
            title="Selecione o ZIP tratado",
            filetypes=[("ZIP", "*.zip")],
        )
        if not path:
            return
        self.zip_path = path
        self.lbl_zip.configure(text=f"ZIP: {path}")
        self.log(f"\nZIP selecionado: {path}\n")

    def on_copy_last(self):
        if not self.last_protocol:
            messagebox.showinfo("Protocolo", "Nenhum protocolo disponivel ainda.", parent=self.winfo_toplevel())
            return
        self.ent_protocol.delete(0, "end")
        self.ent_protocol.insert(0, self.last_protocol)
        self.log(f"Protocolo copiado: {self.last_protocol}\n")

    def on_validate_s1000(self):
        try:
            company = self._require_company()
            pfx, pwd, amb = self._validate_cert_inputs()
            key = self._current_s1000_key(company.id, amb)
        except Exception as ex:
            messagebox.showerror("Validar S-1000", str(ex), parent=self.winfo_toplevel())
            return

        proto = key[2]
        comp = key[3]

        self.set_busy(True, "Validando S-1000...")
        self.log(f"\nValidando S-1000 (protocolo {proto}, competencia {comp})...\n")

        def worker():
            try:
                ok, detail, hist_hint = self._validate_s1000_protocol(company, amb, pfx, pwd, proto)

                def ui_ok():
                    self.set_busy(False, "Pronto.")
                    if ok:
                        self.s1000_validated_keys.add(key)
                        self.lbl_s1000_status.configure(text=f"Status: validado para {comp}")
                        self.log(f"S-1000 validado: {detail}\n")
                        if not hist_hint:
                            self.log("Aviso: protocolo nao identificado como S-1000 no historico local.\n")
                    else:
                        self.s1000_validated_keys.discard(key)
                        self.lbl_s1000_status.configure(text="Status: invalido")
                        self.log(f"S-1000 nao validado: {detail}\n")

                self.after(0, ui_ok)
            except Exception as ex:
                def ui_err(err=ex):
                    self.set_busy(False, "Erro.")
                    self.s1000_validated_keys.discard(key)
                    self.lbl_s1000_status.configure(text="Status: erro na validacao")
                    messagebox.showerror("Validar S-1000", f"Falha:\n{err!r}", parent=self.winfo_toplevel())
                    self.log(f"Falha validacao S-1000: {err!r}\n")

                self.after(0, ui_err)

        threading.Thread(target=worker, daemon=True).start()

    def _find_latest_s1000_protocol(self, company_id: int, ambiente: str) -> Optional[str]:
        ambiente = (ambiente or "").strip().lower()
        with sqlite3.connect(self.cfg.db_path) as con:
            row = con.execute(
                """
                SELECT protocolo
                FROM send_jobs
                WHERE company_id=? AND ambiente=?
                  AND (
                        lower(COALESCE(zip_path, '')) LIKE '%s1000%'
                     OR lower(COALESCE(envio_desc, '')) LIKE '%s-1000%'
                     OR lower(COALESCE(envio_desc, '')) LIKE '%s1000%'
                  )
                  AND COALESCE(protocolo, '') <> ''
                ORDER BY id DESC
                LIMIT 1
                """,
                (company_id, ambiente),
            ).fetchone()
        proto = (row[0] or "").strip() if row else ""
        if proto:
            return proto

        company = get_active_company(self.cfg.db_path)
        if not company:
            return None
        return self._find_s1000_protocol_in_saved_xml(company, ambiente)

    def _find_s1000_protocol_in_saved_xml(self, company: Company, ambiente: str) -> Optional[str]:
        ambiente = (ambiente or "").strip().lower()
        tp_amb = "2" if ambiente == "restrita" else "1"
        nr_full = re.sub(r"\D+", "", company.cnpj_digits or "")
        nr_base = nr_full[:8] if len(nr_full) >= 8 else nr_full

        logs_dir = Path(_default_send_logs_dir(self.cfg))
        if not logs_dir.exists():
            return None

        candidates = []
        for p in logs_dir.rglob("*.xml"):
            try:
                candidates.append((p.stat().st_mtime, p))
            except Exception:
                continue
        candidates.sort(reverse=True)

        for _mtime, p in candidates:
            try:
                raw = p.read_bytes()
            except Exception:
                continue
            if not self._xml_looks_like_s1000(raw):
                continue
            if not self._xml_matches_company_and_amb(raw, tp_amb=tp_amb, nr_full=nr_full, nr_base=nr_base):
                continue
            proto = self._extract_protocol_from_xml_bytes(raw)
            if proto:
                return proto
        return None

    def _xml_matches_company_and_amb(self, xml_bytes: bytes, tp_amb: str, nr_full: str, nr_base: str) -> bool:
        found_tp_amb = False
        found_nr_insc = False
        try:
            root = ET.fromstring(xml_bytes)
        except Exception:
            return False

        for n in root.iter():
            if not isinstance(n.tag, str):
                continue
            local = n.tag.rsplit("}", 1)[-1]
            txt = (n.text or "").strip()
            if not txt:
                continue
            if local == "tpAmb" and txt == tp_amb:
                found_tp_amb = True
            elif local == "nrInsc":
                digits = re.sub(r"\D+", "", txt)
                if digits and (digits == nr_full or digits == nr_base):
                    found_nr_insc = True
            if found_tp_amb and found_nr_insc:
                return True
        return False

    def on_autofind_s1000(self):
        try:
            company = self._require_company()
            _pfx, _pwd, amb = self._validate_cert_inputs()
            cpf = re.sub(r"\D+", "", self.ent_worker_cpf.get() or "")
            matricula = (self.ent_worker_matricula.get() or "").strip()
            if len(cpf) != 11:
                raise RuntimeError("Informe CPF do trabalhador com 11 digitos.")
            if not matricula:
                raise RuntimeError("Informe a matricula do trabalhador.")
            comp = self._normalize_competencia(self.ent_s1000_comp.get())
        except Exception as ex:
            messagebox.showerror("Auto localizar S-1000", str(ex), parent=self.winfo_toplevel())
            return

        proto = self._find_latest_s1000_protocol(company.id, amb)
        if not proto:
            messagebox.showwarning(
                "Auto localizar S-1000",
                "Nao foi encontrado protocolo S-1000 no historico local para esta empresa/ambiente.",
                parent=self.winfo_toplevel(),
            )
            return

        self.ent_s1000_protocol.delete(0, "end")
        self.ent_s1000_protocol.insert(0, proto)
        self.log(
            f"Auto-localizado S-1000 para CPF {cpf} matricula {matricula} "
            f"(empresa ativa): protocolo {proto}, competencia {comp}.\n"
        )
        self.on_validate_s1000()

    def on_autofind_s1000_batch(self):
        try:
            company = self._require_company()
            if not self.zip_path or not Path(self.zip_path).exists():
                raise RuntimeError("Selecione um ZIP tratado valido antes.")
            rows = self._extract_workers_from_zip(self.zip_path)
            if not rows:
                raise RuntimeError("Nao foi possivel extrair CPF/matricula/dtAso do ZIP.")
        except Exception as ex:
            messagebox.showerror("Auto localizar em lote", str(ex), parent=self.winfo_toplevel())
            return

        competencias = sorted({r[2] for r in rows if r[2]})
        if not competencias:
            competencias = [datetime.now().strftime("%m/%Y")]

        self.ent_s1000_comp.delete(0, "end")
        self.ent_s1000_comp.insert(0, competencias[0])
        if rows[0][0]:
            self.ent_worker_cpf.delete(0, "end")
            self.ent_worker_cpf.insert(0, rows[0][0])
        if rows[0][1]:
            self.ent_worker_matricula.delete(0, "end")
            self.ent_worker_matricula.insert(0, rows[0][1])

        uniq_key_to_files = {}
        for cpf, mat, comp, name in rows:
            k = (cpf or "-", mat or "-", comp or "-")
            uniq_key_to_files.setdefault(k, []).append(name)

        competencias_detectadas = sorted({k[2] for k in uniq_key_to_files.keys() if k[2] != "-"})
        self.log("\nLote ZIP detectado:\n")
        self.log(f"  - Total de eventos XML: {len(rows)}\n")
        self.log(f"  - Trabalhadores/chaves unicas: {len(uniq_key_to_files)}\n")
        self.log(f"  - Competencias detectadas: {', '.join(competencias_detectadas) if competencias_detectadas else '-'}\n")
        self.log("  - Lista deduplicada (cpfTrab | matricula | competencia | qtd eventos):\n")
        for (cpf, mat, comp), files in uniq_key_to_files.items():
            self.log(f"    * {cpf} | {mat} | {comp} | {len(files)}\n")

        amb = (self.cmb_amb.get() or "").strip()
        proto = (self.ent_s1000_protocol.get() or "").strip() or self._find_latest_s1000_protocol(company.id, amb)
        if proto:
            self.ent_s1000_protocol.delete(0, "end")
            self.ent_s1000_protocol.insert(0, proto)
            self.log(f"Protocolo S-1000 auto-localizado: {proto}\n")
        else:
            ask = messagebox.askyesno(
                "Auto localizar em lote",
                "ZIP lido com sucesso, mas nao foi encontrado protocolo S-1000 no historico local.\n\n"
                "Deseja selecionar um XML de retorno para extrair o protocolo agora?",
                parent=self.winfo_toplevel(),
            )
            if not ask:
                return
            proto = self._ask_protocol_from_xml_file()
            if not proto:
                messagebox.showwarning(
                    "Auto localizar em lote",
                    "Nao foi possivel extrair protocolo do XML selecionado.",
                    parent=self.winfo_toplevel(),
                )
                return
            self.ent_s1000_protocol.delete(0, "end")
            self.ent_s1000_protocol.insert(0, proto)
            self.log(f"Protocolo S-1000 extraido do XML: {proto}\n")

        try:
            pfx, pwd, _amb = self._validate_cert_inputs()
        except Exception as ex:
            messagebox.showwarning(
                "Auto localizar em lote",
                f"ZIP lido e protocolo preenchido, mas nao foi possivel validar no WS:\n{ex}",
                parent=self.winfo_toplevel(),
            )
            return

        self.set_busy(True, "Validando S-1000 em lote...")

        def worker():
            try:
                ok, detail, hist_hint = self._validate_s1000_protocol(company, amb, pfx, pwd, proto)

                def ui_ok():
                    self.set_busy(False, "Pronto.")
                    if ok:
                        for comp in competencias:
                            self.s1000_validated_keys.add((company.id, amb.strip().lower(), proto, comp))
                        self.lbl_s1000_status.configure(
                            text=f"Status: validado em lote ({len(competencias)} competencia(s))"
                        )
                        self.log(f"S-1000 validado em lote: {detail}\n")
                        if not hist_hint:
                            self.log("Aviso: protocolo nao identificado como S-1000 no historico local.\n")
                    else:
                        for comp in competencias:
                            self.s1000_validated_keys.discard((company.id, amb.strip().lower(), proto, comp))
                        self.lbl_s1000_status.configure(text="Status: invalido")
                        self.log(f"S-1000 nao validado em lote: {detail}\n")

                self.after(0, ui_ok)
            except Exception as ex:
                def ui_err(err=ex):
                    self.set_busy(False, "Erro.")
                    self.lbl_s1000_status.configure(text="Status: erro na validacao")
                    messagebox.showerror("Auto localizar em lote", f"Falha:\n{err!r}", parent=self.winfo_toplevel())
                    self.log(f"Falha auto-localizacao em lote: {err!r}\n")

                self.after(0, ui_err)

        threading.Thread(target=worker, daemon=True).start()

    def _find_s1000_job(self, company_id: int, ambiente: str, protocolo: str):
        ambiente = (ambiente or "").strip().lower()
        protocolo = (protocolo or "").strip()
        with sqlite3.connect(self.cfg.db_path) as con:
            if protocolo:
                row = con.execute(
                    """
                    SELECT id, protocolo, zip_path, envio_xml_path, consulta_xml_path
                    FROM send_jobs
                    WHERE company_id=? AND ambiente=? AND protocolo=?
                    ORDER BY id DESC
                    LIMIT 1
                    """,
                    (company_id, ambiente, protocolo),
                ).fetchone()
                if row:
                    return row

            return con.execute(
                """
                SELECT id, protocolo, zip_path, envio_xml_path, consulta_xml_path
                FROM send_jobs
                WHERE company_id=? AND ambiente=?
                  AND lower(COALESCE(zip_path, '')) LIKE '%s1000%'
                ORDER BY id DESC
                LIMIT 1
                """,
                (company_id, ambiente),
            ).fetchone()

    def on_export_s1000(self):
        try:
            company = self._require_company()
            _pfx, _pwd, amb = self._validate_cert_inputs()
        except Exception as ex:
            messagebox.showerror("Exportar S-1000", str(ex), parent=self.winfo_toplevel())
            return

        proto = (self.ent_s1000_protocol.get() or "").strip()
        row = self._find_s1000_job(company.id, amb, proto)
        if not row:
            messagebox.showwarning(
                "Exportar S-1000",
                "Nenhum envio S-1000 encontrado no historico local para este ambiente.",
                parent=self.winfo_toplevel(),
            )
            return

        _job_id, protocolo, zip_path, envio_xml_path, consulta_xml_path = row
        out_dir = filedialog.askdirectory(
            parent=self.winfo_toplevel(),
            title="Selecione a pasta para exportar S-1000",
        )
        if not out_dir:
            return

        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        base = Path(out_dir) / f"s1000_export_{amb}_{company.cnpj_digits}_{stamp}"
        base.mkdir(parents=True, exist_ok=True)

        copied = 0
        for src in (zip_path, envio_xml_path, consulta_xml_path):
            p = Path(src) if src else None
            if p and p.exists():
                shutil.copy2(str(p), str(base / p.name))
                copied += 1

        meta = base / "meta.txt"
        meta.write_text(
            f"company={company.name}\n"
            f"cnpj={company.cnpj_digits}\n"
            f"ambiente={amb}\n"
            f"protocolo={protocolo or ''}\n"
            f"exported_at={datetime.now().isoformat(timespec='seconds')}\n",
            encoding="utf-8",
        )

        if copied == 0:
            messagebox.showwarning(
                "Exportar S-1000",
                "Registro encontrado, mas os arquivos locais nao existem mais no caminho salvo.",
                parent=self.winfo_toplevel(),
            )
            self.log("Exportacao S-1000: nenhum arquivo encontrado para copiar.\n")
            return

        self.log(f"S-1000 exportado para: {base}\n")
        messagebox.showinfo("Exportar S-1000", f"Arquivos exportados em:\n{base}", parent=self.winfo_toplevel())

    def _extract_protocol_from_xml_bytes(self, xml_bytes: bytes) -> Optional[str]:
        try:
            root = ET.fromstring(xml_bytes)
            for wanted in ("protocoloEnvioLote", "protocoloEnvio"):
                for n in root.iter():
                    if not isinstance(n.tag, str):
                        continue
                    local = n.tag.rsplit("}", 1)[-1]
                    if local == wanted:
                        val = (n.text or "").strip()
                        if val:
                            return val
        except Exception:
            pass

        txt = xml_bytes.decode("utf-8", errors="ignore")
        m = re.search(r"<(?:\w+:)?protocoloEnvioLote>\s*([^<\s]+)\s*</(?:\w+:)?protocoloEnvioLote>", txt)
        if m:
            return m.group(1).strip()
        m = re.search(r"<(?:\w+:)?protocoloEnvio>\s*([^<\s]+)\s*</(?:\w+:)?protocoloEnvio>", txt)
        if m:
            return m.group(1).strip()
        return None

    def _ask_protocol_from_xml_file(self) -> Optional[str]:
        path = filedialog.askopenfilename(
            parent=self.winfo_toplevel(),
            title="Selecione o XML de retorno para extrair protocolo",
            filetypes=[("XML", "*.xml"), ("Todos", "*.*")],
        )
        if not path:
            return None
        try:
            raw = Path(path).read_bytes()
        except Exception:
            return None
        return self._extract_protocol_from_xml_bytes(raw)

    def _xml_looks_like_s1000(self, xml_bytes: bytes) -> bool:
        txt = xml_bytes.decode("utf-8", errors="ignore").lower()
        return ("evtinfoempregador" in txt) or ("s-1000" in txt)

    def on_import_s1000_xml(self):
        try:
            company = self._require_company()
            amb = (self.cmb_amb.get() or "").strip().lower()
            if amb not in ("restrita", "prod"):
                raise RuntimeError("Selecione um ambiente valido.")
        except Exception as ex:
            messagebox.showerror("Importar S-1000", str(ex), parent=self.winfo_toplevel())
            return

        path = filedialog.askopenfilename(
            parent=self.winfo_toplevel(),
            title="Selecione o XML de retorno do S-1000",
            filetypes=[("XML", "*.xml"), ("Todos", "*.*")],
        )
        if not path:
            return

        p = Path(path)
        try:
            raw = p.read_bytes()
        except Exception as ex:
            messagebox.showerror("Importar S-1000", f"Falha ao ler arquivo:\n{ex!r}", parent=self.winfo_toplevel())
            return

        protocolo = self._extract_protocol_from_xml_bytes(raw)
        if not protocolo:
            messagebox.showerror(
                "Importar S-1000",
                "Nao foi possivel extrair protocolo (protocoloEnvioLote/protocoloEnvio) do XML.",
                parent=self.winfo_toplevel(),
            )
            return

        looks_s1000 = self._xml_looks_like_s1000(raw)
        if not looks_s1000:
            proceed = messagebox.askyesno(
                "Importar S-1000",
                "O XML nao parece ser de S-1000 (evtInfoEmpregador nao encontrado). Deseja importar mesmo assim?",
                parent=self.winfo_toplevel(),
            )
            if not proceed:
                return

        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        imported_dir = Path(_default_send_logs_dir(self.cfg)) / "imported"
        imported_dir.mkdir(parents=True, exist_ok=True)
        imported_xml = imported_dir / f"import_s1000_{company.cnpj_digits}_{amb}_{stamp}.xml"
        imported_xml.write_bytes(raw)

        try:
            with sqlite3.connect(self.cfg.db_path) as con:
                cur = con.execute(
                    """
                    INSERT INTO send_jobs (company_id, created_at, ambiente, zip_path, protocolo, envio_cd, envio_desc, envio_xml_path)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        company.id,
                        datetime.now().isoformat(timespec="seconds"),
                        amb,
                        "imported/s1000.xml",
                        protocolo,
                        "201",
                        "Importado manualmente (retorno S-1000)",
                        str(imported_xml),
                    ),
                )
                con.commit()
                self.last_job_id = int(cur.lastrowid)
        except Exception as ex:
            messagebox.showerror("Importar S-1000", f"Falha ao gravar historico:\n{ex!r}", parent=self.winfo_toplevel())
            return

        self.ent_s1000_protocol.delete(0, "end")
        self.ent_s1000_protocol.insert(0, protocolo)
        self._invalidate_s1000_validation()
        self.log(f"S-1000 importado do XML. Protocolo preenchido: {protocolo}\n")
        self.log(f"Arquivo importado salvo em: {imported_xml}\n")
        messagebox.showinfo(
            "Importar S-1000",
            f"Importacao concluida.\nProtocolo: {protocolo}\n\nAgora clique em 'Validar S-1000'.",
            parent=self.winfo_toplevel(),
        )

    def on_send(self):
        try:
            company = self._require_company()
            pfx, pwd, amb, grupo = self._validate_send_inputs()
            if self.var_require_s1000.get():
                proto = (self.ent_s1000_protocol.get() or "").strip()
                if not proto:
                    raise RuntimeError("Informe/auto-localize o protocolo S-1000.")
                expected_keys = []
                if self.zip_path and Path(self.zip_path).exists():
                    comps = sorted({r[2] for r in self._extract_workers_from_zip(self.zip_path) if r[2]})
                else:
                    comps = []
                if not comps:
                    comps = [self._normalize_competencia(self.ent_s1000_comp.get())]
                for comp in comps:
                    expected_keys.append((company.id, amb.strip().lower(), proto, comp))
                missing = [k for k in expected_keys if k not in self.s1000_validated_keys]
                if missing:
                    raise RuntimeError(
                        "Valide o S-1000 antes do envio para todas as competencias do ZIP "
                        "(use 'Auto localizar em lote (ZIP)')."
                    )
        except Exception as ex:
            messagebox.showerror("Enviar", str(ex), parent=self.winfo_toplevel())
            return

        try:
            self.last_job_id = create_send_job(self.cfg.db_path, company.id, amb, self.zip_path)
        except Exception as ex:
            messagebox.showerror("Historico", f"Falha ao criar registro do envio:\n{ex!r}", parent=self.winfo_toplevel())
            return

        self.set_busy(True, "Enviando...")
        self.log("\nEnviando lote ao eSocial...\n")
        self.log(f"   Empresa: {company.name} ({company.cnpj_digits})\n")
        self.log(f"   Ambiente: {amb} | Grupo: {grupo}\n")
        self.log(f"   ZIP: {self.zip_path}\n")
        self.log(f"   Job ID: {self.last_job_id}\n")

        def worker():
            try:
                def status_cb(msg: str):
                    self.after(0, lambda m=msg: self.log(f"   {m}\n"))

                res = send_zip_to_esocial(
                    zip_path=self.zip_path,
                    ambiente=amb,
                    pfx_path=pfx,
                    pfx_password=pwd,
                    tp_insc_empregador="1",
                    nr_insc_empregador=company.cnpj_digits,
                    grupo=grupo,
                    poll_attempts=20 if self.var_auto_consult.get() else 0,
                    poll_seconds=3,
                    timeout=45,
                    on_status=status_cb,
                )

                envio = parse_envio_lote_response(res.raw_enviar_response)
                self.last_protocol = envio.protocoloEnvio or res.protocolo

                envio_xml_path = None
                if self.var_save_ws_xml.get():
                    envio_xml_path = save_ws_xml(self.cfg, "ret_envio", res.raw_enviar_response)

                update_send_job_envio(self.cfg.db_path, self.last_job_id, envio, envio_xml_path=envio_xml_path)

                cons = None
                consulta_xml_path = None
                if res.raw_consulta_response:
                    cons = parse_consulta_lote_response(res.raw_consulta_response)
                    if self.var_save_ws_xml.get():
                        consulta_xml_path = save_ws_xml(self.cfg, "ret_consulta", res.raw_consulta_response)

                    update_send_job_consulta(self.cfg.db_path, self.last_job_id, cons, consulta_xml_path=consulta_xml_path)

                def ui_ok():
                    self.set_busy(False, "Pronto.")
                    if self.last_protocol:
                        self.ent_protocol.delete(0, "end")
                        self.ent_protocol.insert(0, self.last_protocol)

                    self.log(f"\nEnvio: {envio.status.cdResposta} - {envio.status.descResposta}\n")
                    if self.last_protocol:
                        self.log(f"Protocolo: {self.last_protocol}\n")

                    if envio_xml_path:
                        self.log(f"XML envio salvo: {envio_xml_path}\n")

                    for o in envio.status.ocorrencias or []:
                        self.log(f"  - [{o.codigo}] {o.descricao} ({o.localizacao or '-'})\n")

                    if cons:
                        self._render_consulta(cons, consulta_xml_path)

                self.after(0, ui_ok)

            except Exception as ex:
                def ui_err(err=ex):
                    self.set_busy(False, "Erro.")
                    messagebox.showerror("Enviar", f"Falha:\n{err!r}", parent=self.winfo_toplevel())
                    self.log(f"Falha envio: {err!r}\n")

                self.after(0, ui_err)

        threading.Thread(target=worker, daemon=True).start()

    def on_consult(self):
        proto = (self.ent_protocol.get() or "").strip()
        if not proto:
            messagebox.showwarning("Consultar", "Informe o protocolo.", parent=self.winfo_toplevel())
            return

        try:
            company = self._require_company()
            pfx, pwd, amb = self._validate_cert_inputs()
        except Exception as ex:
            messagebox.showerror("Consultar", str(ex), parent=self.winfo_toplevel())
            return

        self.set_busy(True, "Consultando...")
        self.log(f"\nConsultando protocolo: {proto}\n")

        job_id = None
        try:
            job_id = find_job_by_protocolo(self.cfg.db_path, company.id, proto)
        except Exception:
            job_id = None

        if not job_id:
            try:
                job_id = create_send_job(self.cfg.db_path, company.id, amb, zip_path=None)
            except Exception as ex:
                self.set_busy(False, "Erro.")
                messagebox.showerror("Historico", f"Falha ao criar job para consulta:\n{ex!r}", parent=self.winfo_toplevel())
                return

        self.last_job_id = job_id

        def worker():
            try:
                raw = consult_protocol_to_esocial(
                    protocolo=proto,
                    ambiente=amb,
                    pfx_path=pfx,
                    pfx_password=pwd,
                    timeout=120,
                )

                cons = parse_consulta_lote_response(raw)

                consulta_xml_path = None
                if self.var_save_ws_xml.get():
                    consulta_xml_path = save_ws_xml(self.cfg, "ret_consulta", raw)

                update_send_job_consulta(self.cfg.db_path, job_id, cons, consulta_xml_path=consulta_xml_path)

                def ui_ok():
                    self.set_busy(False, "Pronto.")
                    self._render_consulta(cons, consulta_xml_path)

                self.after(0, ui_ok)

            except Exception as ex:
                def ui_err(err=ex):
                    self.set_busy(False, "Erro.")
                    messagebox.showerror("Consultar", f"Falha:\n{err!r}", parent=self.winfo_toplevel())
                    self.log(f"Falha consulta: {err!r}\n")

                self.after(0, ui_err)

        threading.Thread(target=worker, daemon=True).start()

    def _render_consulta(self, cons, consulta_xml_path: Optional[str] = None):
        self.log(f"\nConsulta: {cons.status.cdResposta} - {cons.status.descResposta}\n")
        if consulta_xml_path:
            self.log(f"XML consulta salvo: {consulta_xml_path}\n")
        if cons.tempoEstimadoConclusao:
            self.log(f"Tempo estimado: {cons.tempoEstimadoConclusao}\n")

        if cons.eventos:
            self.log("Retorno por evento:\n")
            for ev in cons.eventos:
                self.log(f"- {ev.event_id}\n")
                if ev.cdResposta or ev.descResposta:
                    self.log(f"  - {ev.cdResposta or ''} {ev.descResposta or ''}\n")
                if ev.recibo:
                    self.log(f"  - Recibo: {ev.recibo}\n")
                for o in (ev.ocorrencias or []):
                    self.log(f"    - [{o.codigo}] {o.descricao} ({o.localizacao or '-'})\n")
        else:
            self.log("Eventos: (nenhum retorno por evento no processamento)\n")
