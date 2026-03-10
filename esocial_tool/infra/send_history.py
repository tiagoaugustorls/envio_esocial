# infra/send_history.py
from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import datetime
from typing import Optional, List, Dict, Any

from send.return_parser import EnvioLoteRet, ConsultaLoteRet


@dataclass(frozen=True)
class SendJobRow:
    id: int
    company_id: int
    created_at: str
    ambiente: str
    zip_path: Optional[str]
    protocolo: Optional[str]
    envio_cd: Optional[str]
    envio_desc: Optional[str]
    consulta_cd: Optional[str]
    consulta_desc: Optional[str]


def create_send_job(db_path: str, company_id: int, ambiente: str, zip_path: Optional[str]) -> int:
    now = datetime.now().isoformat(timespec="seconds")
    with sqlite3.connect(db_path) as con:
        cur = con.execute("""
            INSERT INTO send_jobs (company_id, created_at, ambiente, zip_path)
            VALUES (?, ?, ?, ?)
        """, (company_id, now, ambiente, zip_path))
        con.commit()
        return int(cur.lastrowid)


def update_send_job_envio(
    db_path: str,
    job_id: int,
    envio: EnvioLoteRet,
    envio_xml_path: Optional[str] = None,
) -> None:
    with sqlite3.connect(db_path) as con:
        con.execute("""
            UPDATE send_jobs
            SET protocolo=?, envio_cd=?, envio_desc=?, envio_xml_path=COALESCE(?, envio_xml_path)
            WHERE id=?
        """, (
            envio.protocoloEnvio,
            envio.status.cdResposta,
            envio.status.descResposta,
            envio_xml_path,
            job_id
        ))

        # limpa e regrava ocorrências de envio
        con.execute("DELETE FROM send_job_occurrences WHERE job_id=? AND scope='envio'", (job_id,))
        for o in envio.status.ocorrencias or []:
            con.execute("""
                INSERT INTO send_job_occurrences (job_id, scope, event_id, codigo, descricao, tipo, localizacao)
                VALUES (?, 'envio', NULL, ?, ?, ?, ?)
            """, (job_id, o.codigo, o.descricao, o.tipo, o.localizacao))
        con.commit()


def update_send_job_consulta(
    db_path: str,
    job_id: int,
    consulta: ConsultaLoteRet,
    consulta_xml_path: Optional[str] = None,
) -> None:
    with sqlite3.connect(db_path) as con:
        con.execute("""
            UPDATE send_jobs
            SET consulta_cd=?, consulta_desc=?, consulta_xml_path=COALESCE(?, consulta_xml_path)
            WHERE id=?
        """, (
            consulta.status.cdResposta,
            consulta.status.descResposta,
            consulta_xml_path,
            job_id
        ))

        # limpa e regrava ocorrências de consulta
        con.execute("DELETE FROM send_job_occurrences WHERE job_id=? AND scope='consulta'", (job_id,))
        for o in consulta.status.ocorrencias or []:
            con.execute("""
                INSERT INTO send_job_occurrences (job_id, scope, event_id, codigo, descricao, tipo, localizacao)
                VALUES (?, 'consulta', NULL, ?, ?, ?, ?)
            """, (job_id, o.codigo, o.descricao, o.tipo, o.localizacao))

        # limpa e regrava eventos (e suas ocorrências)
        con.execute("DELETE FROM send_job_events WHERE job_id=?", (job_id,))
        con.execute("DELETE FROM send_job_occurrences WHERE job_id=? AND scope='evento'", (job_id,))

        for ev in consulta.eventos or []:
            con.execute("""
                INSERT INTO send_job_events (job_id, event_id, cd, desc, recibo)
                VALUES (?, ?, ?, ?, ?)
            """, (job_id, ev.event_id, ev.cdResposta, ev.descResposta, ev.recibo))

            for o in ev.ocorrencias or []:
                con.execute("""
                    INSERT INTO send_job_occurrences (job_id, scope, event_id, codigo, descricao, tipo, localizacao)
                    VALUES (?, 'evento', ?, ?, ?, ?, ?)
                """, (job_id, ev.event_id, o.codigo, o.descricao, o.tipo, o.localizacao))

        con.commit()


def find_job_by_protocolo(db_path: str, company_id: int, protocolo: str) -> Optional[int]:
    protocolo = (protocolo or "").strip()
    if not protocolo:
        return None
    with sqlite3.connect(db_path) as con:
        row = con.execute("""
            SELECT id FROM send_jobs
            WHERE company_id=? AND protocolo=?
            ORDER BY id DESC
            LIMIT 1
        """, (company_id, protocolo)).fetchone()
    return int(row[0]) if row else None


def list_jobs(db_path: str, company_id: int, limit: int = 50) -> List[SendJobRow]:
    with sqlite3.connect(db_path) as con:
        rows = con.execute("""
            SELECT id, company_id, created_at, ambiente, zip_path, protocolo,
                   envio_cd, envio_desc, consulta_cd, consulta_desc
            FROM send_jobs
            WHERE company_id=?
            ORDER BY id DESC
            LIMIT ?
        """, (company_id, limit)).fetchall()

    return [SendJobRow(*r) for r in rows]
