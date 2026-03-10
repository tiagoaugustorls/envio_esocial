# infra/db.py
from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import datetime
from typing import Optional, List
import re


def only_digits(s: str) -> str:
    return re.sub(r"\D+", "", s or "")


@dataclass(frozen=True)
class Company:
    id: int
    name: str
    cnpj_digits: str  # 14 dígitos


def init_db(db_path: str) -> None:
    """
    Inicializa tabelas e faz migração simples a partir do modelo antigo (company id=1),
    se existir.
    """
    with sqlite3.connect(db_path) as con:
        con.execute("PRAGMA foreign_keys = ON;")

        # novo esquema
        con.execute("""
            CREATE TABLE IF NOT EXISTS companies (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                cnpj_digits TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
        """)

        con.execute("""
            CREATE UNIQUE INDEX IF NOT EXISTS idx_companies_cnpj
            ON companies (cnpj_digits);
        """)

        con.execute("""
            CREATE TABLE IF NOT EXISTS settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );
        """)


        # --- HISTÓRICO DE ENVIOS (NOVO) ---

        con.execute("""
            CREATE TABLE IF NOT EXISTS send_jobs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                company_id INTEGER NOT NULL,
                created_at TEXT NOT NULL,

                ambiente TEXT NOT NULL,            -- 'restrita' | 'prod'
                zip_path TEXT,                     -- caminho do zip enviado (se houver)
                protocolo TEXT,                    -- protocoloEnvio

                envio_cd TEXT, envio_desc TEXT,    -- status do envio
                consulta_cd TEXT, consulta_desc TEXT, -- status do processamento (consulta)

                envio_xml_path TEXT,              -- opcional: onde salvou o XML bruto retorno envio
                consulta_xml_path TEXT,           -- opcional: onde salvou o XML bruto retorno consulta

                FOREIGN KEY(company_id) REFERENCES companies(id)
            );
            """)

        con.execute("CREATE INDEX IF NOT EXISTS idx_send_jobs_company_created ON send_jobs(company_id, created_at);")
        con.execute("CREATE INDEX IF NOT EXISTS idx_send_jobs_protocolo ON send_jobs(protocolo);")

        con.execute("""
            CREATE TABLE IF NOT EXISTS send_job_occurrences (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                job_id INTEGER NOT NULL,
                scope TEXT NOT NULL,          -- 'envio' | 'consulta' | 'evento'
                event_id TEXT,                -- preenchido quando scope='evento'
                codigo TEXT,
                descricao TEXT,
                tipo TEXT,
                localizacao TEXT,
                FOREIGN KEY(job_id) REFERENCES send_jobs(id)
            );
            """)
        con.execute("CREATE INDEX IF NOT EXISTS idx_occ_job_scope ON send_job_occurrences(job_id, scope);")

        con.execute("""
            CREATE TABLE IF NOT EXISTS send_job_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                job_id INTEGER NOT NULL,
                event_id TEXT NOT NULL,
                cd TEXT,
                desc TEXT,
                recibo TEXT,
                FOREIGN KEY(job_id) REFERENCES send_jobs(id)
            );
            """)
        con.execute("CREATE INDEX IF NOT EXISTS idx_ev_job ON send_job_events(job_id);")
        con.execute("CREATE INDEX IF NOT EXISTS idx_ev_job_eventid ON send_job_events(job_id, event_id);")

        # migração do schema antigo (tabela company com id=1)
        # se existir, migramos para companies e removemos a tabela antiga (opcional)
        # Não vamos dropar automaticamente; só migrar se necessário.
        tables = {row[0] for row in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if "company" in tables:
            row = con.execute("SELECT name, cnpj_digits FROM company WHERE id=1").fetchone()
            if row:
                name, cnpj_digits = row[0], row[1]
                # insere se não existir
                now = datetime.now().isoformat(timespec="seconds")
                try:
                    con.execute("""
                        INSERT INTO companies (name, cnpj_digits, created_at, updated_at)
                        VALUES (?, ?, ?, ?)
                    """, (name, cnpj_digits, now, now))
                    new_id = con.execute("SELECT id FROM companies WHERE cnpj_digits=?", (cnpj_digits,)).fetchone()[0]
                    con.execute("""
                        INSERT INTO settings (key, value) VALUES ('active_company_id', ?)
                        ON CONFLICT(key) DO UPDATE SET value=excluded.value
                    """, (str(new_id),))
                except sqlite3.IntegrityError:
                    # já existia; só define ativa se não tiver
                    existing_id = con.execute("SELECT id FROM companies WHERE cnpj_digits=?", (cnpj_digits,)).fetchone()
                    if existing_id:
                        existing_id = existing_id[0]
                        cur = con.execute("SELECT value FROM settings WHERE key='active_company_id'").fetchone()
                        if not cur:
                            con.execute("""
                                INSERT INTO settings (key, value) VALUES ('active_company_id', ?)
                            """, (str(existing_id),))

        con.commit()


def list_companies(db_path: str) -> List[Company]:
    init_db(db_path)
    with sqlite3.connect(db_path) as con:
        rows = con.execute("""
            SELECT id, name, cnpj_digits
            FROM companies
            ORDER BY name COLLATE NOCASE ASC
        """).fetchall()
    return [Company(id=r[0], name=r[1], cnpj_digits=r[2]) for r in rows]


def add_company(db_path: str, name: str, cnpj: str) -> Company:
    init_db(db_path)
    name = (name or "").strip()
    cnpj_digits = only_digits(cnpj)

    if not name:
        raise ValueError("Nome da empresa é obrigatório.")
    if len(cnpj_digits) != 14:
        raise ValueError("CNPJ deve ter exatamente 14 dígitos (apenas números).")

    now = datetime.now().isoformat(timespec="seconds")
    with sqlite3.connect(db_path) as con:
        con.execute("PRAGMA foreign_keys = ON;")
        cur = con.execute("""
            INSERT INTO companies (name, cnpj_digits, created_at, updated_at)
            VALUES (?, ?, ?, ?)
        """, (name, cnpj_digits, now, now))
        con.commit()
        cid = cur.lastrowid

    return Company(id=cid, name=name, cnpj_digits=cnpj_digits)


def update_company(db_path: str, company_id: int, name: str, cnpj: str) -> Company:
    init_db(db_path)
    name = (name or "").strip()
    cnpj_digits = only_digits(cnpj)

    if not name:
        raise ValueError("Nome da empresa é obrigatório.")
    if len(cnpj_digits) != 14:
        raise ValueError("CNPJ deve ter exatamente 14 dígitos (apenas números).")

    now = datetime.now().isoformat(timespec="seconds")
    with sqlite3.connect(db_path) as con:
        con.execute("PRAGMA foreign_keys = ON;")
        con.execute("""
            UPDATE companies
            SET name=?, cnpj_digits=?, updated_at=?
            WHERE id=?
        """, (name, cnpj_digits, now, company_id))
        if con.total_changes == 0:
            raise RuntimeError("Empresa não encontrada para atualizar.")
        con.commit()

    return Company(id=company_id, name=name, cnpj_digits=cnpj_digits)


def delete_company(db_path: str, company_id: int) -> None:
    init_db(db_path)
    with sqlite3.connect(db_path) as con:
        con.execute("PRAGMA foreign_keys = ON;")

        # se está ativa, desativa antes
        active = get_active_company_id(db_path)
        if active == company_id:
            con.execute("""
                INSERT INTO settings (key, value) VALUES ('active_company_id', '')
                ON CONFLICT(key) DO UPDATE SET value=excluded.value
            """)

        con.execute("DELETE FROM companies WHERE id=?", (company_id,))
        con.commit()


def get_active_company_id(db_path: str) -> Optional[int]:
    init_db(db_path)
    with sqlite3.connect(db_path) as con:
        row = con.execute("SELECT value FROM settings WHERE key='active_company_id'").fetchone()
    if not row:
        return None
    v = (row[0] or "").strip()
    return int(v) if v.isdigit() else None


def set_active_company_id(db_path: str, company_id: int) -> None:
    init_db(db_path)
    with sqlite3.connect(db_path) as con:
        con.execute("""
            INSERT INTO settings (key, value) VALUES ('active_company_id', ?)
            ON CONFLICT(key) DO UPDATE SET value=excluded.value
        """, (str(company_id),))
        con.commit()


def get_company_by_id(db_path: str, company_id: int) -> Optional[Company]:
    init_db(db_path)
    with sqlite3.connect(db_path) as con:
        row = con.execute("""
            SELECT id, name, cnpj_digits
            FROM companies
            WHERE id=?
        """, (company_id,)).fetchone()
    return Company(id=row[0], name=row[1], cnpj_digits=row[2]) if row else None


def get_active_company(db_path: str) -> Optional[Company]:
    cid = get_active_company_id(db_path)
    if not cid:
        return None
    return get_company_by_id(db_path, cid)