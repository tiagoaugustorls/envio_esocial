from __future__ import annotations

import inspect
import os
import re
import time
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Callable, Dict, Optional

import requests

from send.certs import pfx_to_temp_pem
from send.client import (
    SOAP_ACTION_CONSULTA_IDS,
    SOAP_ACTION_CONSULTA_IDS_EMPREGADOR,
    SOAP_ACTION_CONSULTA_IDS_TABELA,
    SOAP_ACTION_CONSULTAR,
    SOAP_ACTION_ENVIAR,
    build_body_consultar_identificadores_eventos_empregador,
    build_body_consultar_lote,
    build_body_enviar_lote,
    soap_call,
)
from send.endpoints import get_consulta_identificadores_endpoint, get_endpoints


@dataclass
class SendResult:
    protocolo: Optional[str]
    raw_enviar_response: bytes
    raw_consulta_response: Optional[bytes]


def _call_build_body_enviar_lote(zip_bytes: bytes, **kwargs) -> str:
    """
    Calls build_body_enviar_lote respecting its runtime signature.
    If the builder accepts **kwargs, forward all metadata.
    """
    sig = inspect.signature(build_body_enviar_lote)
    has_var_kwargs = any(
        p.kind == inspect.Parameter.VAR_KEYWORD
        for p in sig.parameters.values()
    )
    if has_var_kwargs:
        return build_body_enviar_lote(zip_bytes, **kwargs)

    accepted = set(sig.parameters.keys())
    filtered: Dict[str, Any] = {k: v for k, v in kwargs.items() if k in accepted}
    return build_body_enviar_lote(zip_bytes, **filtered)


def send_zip_to_esocial(
    zip_path: str,
    ambiente: str,
    pfx_path: str,
    pfx_password: str,
    tp_insc_empregador: str,
    nr_insc_empregador: str,
    grupo: int = 2,
    poll_attempts: int = 30,
    poll_seconds: int = 5,
    timeout: int = 120,
    on_status: Optional[Callable[[str], None]] = None,
) -> SendResult:
    """Send a lote (ZIP) to eSocial and optionally poll until finished."""
    enviar_url, consultar_url = get_endpoints(ambiente)
    creds = pfx_to_temp_pem(pfx_path, pfx_password)

    try:
        zip_bytes = Path(zip_path).read_bytes()

        body_envio = _call_build_body_enviar_lote(
            zip_bytes,
            tp_insc_empregador=tp_insc_empregador,
            nr_insc_empregador=nr_insc_empregador,
            grupo=grupo,
            tpInsc=tp_insc_empregador,
            nrInsc=nr_insc_empregador,
            tp_insc_transmissor=creds.tp_insc_cert,
            nr_insc_transmissor=creds.nr_insc_cert,
            cert_pem_path=creds.cert_pem,
            key_pem_path=creds.key_pem,
        )

        if on_status:
            on_status("Transmitindo lote...")

        raw_envio = soap_call(
            url=enviar_url,
            action=SOAP_ACTION_ENVIAR,
            body_xml=body_envio,
            cert=(creds.cert_pem, creds.key_pem),
            timeout=timeout,
        )

        protocolo = _extract_protocolo(raw_envio)
        if on_status:
            if protocolo:
                on_status(f"Protocolo recebido: {protocolo}")
            else:
                on_status("Envio concluido sem protocolo no retorno.")
        raw_consulta = None

        if protocolo and poll_attempts > 0:
            for i in range(1, poll_attempts + 1):
                if on_status:
                    on_status(f"Consultando processamento ({i}/{poll_attempts})...")
                time.sleep(poll_seconds)

                body_cons = build_body_consultar_lote(protocolo)
                raw_consulta = soap_call(
                    url=consultar_url,
                    action=SOAP_ACTION_CONSULTAR,
                    body_xml=body_cons,
                    cert=(creds.cert_pem, creds.key_pem),
                    timeout=timeout,
                )

                if _is_lote_finalizado(raw_consulta):
                    if on_status:
                        on_status("Processamento finalizado no eSocial.")
                    break

        return SendResult(
            protocolo=protocolo,
            raw_enviar_response=raw_envio,
            raw_consulta_response=raw_consulta,
        )

    finally:
        creds.temp_dir.cleanup()


def consult_protocol_to_esocial(
    protocolo: str,
    ambiente: str,
    pfx_path: str,
    pfx_password: str,
    timeout: int = 120,
) -> bytes:
    """Consult one protocolo de lote at eSocial."""
    protocolo = (protocolo or "").strip()
    if not protocolo:
        raise ValueError("Protocolo vazio.")

    _enviar_url, consultar_url = get_endpoints(ambiente)
    creds = pfx_to_temp_pem(pfx_path, pfx_password)

    try:
        body = build_body_consultar_lote(protocolo)
        resp = soap_call(
            url=consultar_url,
            action=SOAP_ACTION_CONSULTAR,
            body_xml=body,
            cert=(creds.cert_pem, creds.key_pem),
            timeout=timeout,
        )
        return resp
    finally:
        creds.temp_dir.cleanup()


def consult_s1000_identificadores_empregador(
    ambiente: str,
    pfx_path: str,
    pfx_password: str,
    tp_insc_empregador: str,
    nr_insc_empregador: str,
    per_apur: str | None = None,
    timeout: int = 120,
) -> bytes:
    """
    Consulta no WS de identificadores do empregador filtrando tpEvt=S-1000.
    Retorna XML bruto para parser em camada superior.
    """
    url = get_consulta_identificadores_endpoint(ambiente)
    creds = pfx_to_temp_pem(pfx_path, pfx_password)
    try:
        # O WS permite no maximo 10 solicitacoes/dia. O default anterior (8) podia
        # encerrar os fallbacks antes de chegar aos formatos "tabela", que sao
        # os mais estaveis para S-1000 em alguns ambientes.
        max_requests = max(1, int((os.getenv("ESOCIAL_CONSULTA_IDS_MAX_REQUESTS", "24") or "24").strip()))
        request_count = 0
        modes = (
            # prioriza formatos assinados e escopo de tabela cedo para S-1000
            ("ConsultarIdentificadoresEventosEmpregador", "consulta_eventos_empregador", SOAP_ACTION_CONSULTA_IDS_EMPREGADOR, True, "empregador"),
            ("ConsultarIdentificadoresEventosTabela", "consulta_eventos_tabela", SOAP_ACTION_CONSULTA_IDS_TABELA, True, "tabela"),
            ("ConsultarIdentificadoresEventosEmpregador", "consulta_eventos_empregador_unqualified", SOAP_ACTION_CONSULTA_IDS_EMPREGADOR, True, "empregador"),
            ("ConsultarIdentificadoresEventosTabela", "consulta_eventos_tabela_unqualified", SOAP_ACTION_CONSULTA_IDS_TABELA, True, "tabela"),
            # fallback sem assinatura
            ("ConsultarIdentificadoresEventosEmpregador", "consulta_eventos_empregador", SOAP_ACTION_CONSULTA_IDS_EMPREGADOR, False, "empregador"),
            ("ConsultarIdentificadoresEventosTabela", "consulta_eventos_tabela", SOAP_ACTION_CONSULTA_IDS_TABELA, False, "tabela"),
            ("ConsultarIdentificadoresEventosEmpregador", "consulta_eventos_empregador_unqualified", SOAP_ACTION_CONSULTA_IDS_EMPREGADOR, False, "empregador"),
            ("ConsultarIdentificadoresEventosTabela", "consulta_eventos_tabela_unqualified", SOAP_ACTION_CONSULTA_IDS_TABELA, False, "tabela"),
            # fallback alternativo que alguns ambientes aceitam com namespace de solicitacao
            ("ConsultarIdentificadoresEventosEmpregador", "consulta_eventos_empregador", SOAP_ACTION_CONSULTA_IDS_EMPREGADOR, True, "solicitacao"),
            # formatos legacy
            ("ConsultarIdentificadoresEventosEmpregador", "consulta_tag", SOAP_ACTION_CONSULTA_IDS_EMPREGADOR, False, "empregador"),
            ("ConsultarIdentificadoresEventosEmpregador", "consulta_unqualified", SOAP_ACTION_CONSULTA_IDS_EMPREGADOR, False, "empregador"),
            ("ConsultarIdentificadoresEventosEmpregador", "consulta_cdata_unqualified", SOAP_ACTION_CONSULTA_IDS_EMPREGADOR, False, "empregador"),
            ("ConsultarIdentificadoresEventosTabela", "consulta_unqualified", SOAP_ACTION_CONSULTA_IDS_TABELA, False, "tabela"),
            ("ConsultarIdentificadoresEventosTabela", "consulta_tag", SOAP_ACTION_CONSULTA_IDS_TABELA, False, "tabela"),
        )
        last_resp = b""
        best_resp = b""
        best_score = -1
        last_exc: Exception | None = None
        code_score = {
            "406": 4,  # filtros validos, sem registros
            "410": 3,  # regra de janela invalida
            "402": 2,  # solicitacao invalida
            "417": 1,  # estrutura invalida
        }
        use_cnpj_base_opts = (False, True)
        nr_insc_digits = re.sub(r"\D+", "", nr_insc_empregador or "")
        cnpj_base = nr_insc_digits[:8] if len(nr_insc_digits) >= 8 else nr_insc_digits
        for operation_name, mode, soap_action, sign_query, query_scope in modes:
            for use_cnpj_base in use_cnpj_base_opts:
                tp_evt_opts = ("S-1000",)
                if query_scope in ("solicitacao", "empregador", "tabela"):
                    per_apur_opts = (True, False)
                else:
                    per_apur_opts = (True,)
                for tp_evt in tp_evt_opts:
                    for include_per_apur in per_apur_opts:
                        # Para consulta de empregador com S-1000, o schema exige perApur.
                        if query_scope == "empregador" and not include_per_apur:
                            continue
                        per_apur_value = per_apur if include_per_apur else None
                        tabela_ch_evt_opts: tuple[str | None, ...] = (None,)
                        if query_scope == "tabela" and tp_evt != "S-1000":
                            # Para eventos de tabela em geral, a chave pode ser informada em chEvt.
                            # Excecao: S-1000 possui chave "vazio" no MOS (nao enviar chEvt).
                            tabela_ch_evt_opts = tuple(
                                v for v in (cnpj_base, nr_insc_digits, None) if v
                            )

                        for tabela_ch_evt in tabela_ch_evt_opts:
                            tabela_windows: list[tuple[str | None, str | None, str]] = [(None, None, "")]
                            use_backfill = (
                                query_scope == "tabela"
                                and not tabela_ch_evt
                                and not include_per_apur
                                and sign_query
                                and mode in ("consulta_eventos_tabela", "consulta_eventos_tabela_unqualified")
                            )
                            if use_backfill:
                                tabela_windows = list(_iter_tabela_backfill_windows(max_windows=24))

                            for tabela_dt_ini, tabela_dt_fim, win_label in tabela_windows:
                                if request_count >= max_requests:
                                    if best_resp:
                                        return best_resp
                                    if last_resp:
                                        return last_resp
                                    return b""
                                body = build_body_consultar_identificadores_eventos_empregador(
                                    tp_insc=tp_insc_empregador,
                                    nr_insc=nr_insc_empregador,
                                    tp_evt=tp_evt,
                                    per_apur=per_apur_value,
                                    cert_pem_path=creds.cert_pem,
                                    key_pem_path=creds.key_pem,
                                    payload_mode=mode,
                                    sign_query=sign_query,
                                    operation_name=operation_name,
                                    query_scope=query_scope,
                                    use_cnpj_base=use_cnpj_base,
                                    include_per_apur=include_per_apur,
                                    tabela_ch_evt=tabela_ch_evt,
                                    tabela_dt_ini=tabela_dt_ini,
                                    tabela_dt_fim=tabela_dt_fim,
                                )
                                try:
                                    request_count += 1
                                    resp = soap_call(
                                        url=url,
                                        action=soap_action,
                                        body_xml=body,
                                        cert=(creds.cert_pem, creds.key_pem),
                                        timeout=timeout,
                                    )
                                except requests.HTTPError as ex:
                                    msg = str(ex)
                                    if ("ActionNotSupported" in msg) or ("ContractFilter mismatch" in msg):
                                        last_exc = ex
                                        continue
                                    raise
                                last_resp = resp
                                txt = resp.decode("utf-8", errors="ignore")
                                m_cd = re.search(r"<cdResposta>(\d+)</cdResposta>", txt)
                                cd_resposta = m_cd.group(1) if m_cd else ""
                                mode_label = (
                                    f"{operation_name}_{mode}_{'sign' if sign_query else 'nosign'}_"
                                    f"{'cnpj8' if use_cnpj_base else 'cnpj14'}_{tp_evt}_"
                                    f"{'per' if include_per_apur else 'noper'}"
                                    f"{'_chevt' if tabela_ch_evt else ''}"
                                    f"{win_label}"
                                )
                                if cd_resposta == "405":
                                    _dump_consulta_ids_attempt(
                                        mode=f"{mode_label}_limit",
                                        request_xml=body,
                                        response_xml=txt,
                                    )
                                    return resp
                                if cd_resposta == "407":
                                    _dump_consulta_ids_attempt(
                                        mode=mode_label,
                                        request_xml=body,
                                        response_xml=txt,
                                    )
                                    return resp
                                if cd_resposta in code_score:
                                    _dump_consulta_ids_attempt(
                                        mode=mode_label,
                                        request_xml=body,
                                        response_xml=txt,
                                    )
                                    score = code_score.get(cd_resposta, 0)
                                    if score > best_score:
                                        best_score = score
                                        best_resp = resp
                                    continue
                                return resp
        if best_resp:
            return best_resp
        if last_resp:
            return last_resp
        if last_exc:
            raise last_exc
        return b""
    finally:
        creds.temp_dir.cleanup()


def _dump_consulta_ids_attempt(mode: str, request_xml: str, response_xml: str) -> None:
    try:
        logdir = Path("send_logs")
        logdir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        m = "".join(ch if ch.isalnum() or ch in ("_", "-") else "_" for ch in mode)
        (logdir / f"consulta_ids_attempt_{m}_{stamp}_request.xml").write_text(request_xml, encoding="utf-8")
        (logdir / f"consulta_ids_attempt_{m}_{stamp}_response.xml").write_text(response_xml, encoding="utf-8")
    except Exception:
        pass


def _iter_tabela_backfill_windows(max_windows: int = 24) -> list[tuple[str, str, str]]:
    end = datetime.now().replace(microsecond=0) - timedelta(hours=1)
    windows: list[tuple[str, str, str]] = []
    for i in range(max_windows):
        start = end - timedelta(days=30)
        windows.append(
            (
                start.strftime("%Y-%m-%dT%H:%M:%S"),
                end.strftime("%Y-%m-%dT%H:%M:%S"),
                f"_w{i + 1:02d}",
            )
        )
        end = start - timedelta(seconds=1)
    return windows


def _extract_protocolo(raw_xml: bytes) -> Optional[str]:
    try:
        txt = raw_xml.decode("utf-8", errors="ignore")
        open_tag = "<protocoloEnvio>"
        close_tag = "</protocoloEnvio>"
        start = txt.find(open_tag)
        if start == -1:
            return None
        start += len(open_tag)
        end = txt.find(close_tag, start)
        if end == -1:
            return None
        return txt[start:end].strip() or None
    except Exception:
        pass
    return None


def _is_lote_finalizado(raw_xml: bytes) -> bool:
    try:
        txt = raw_xml.decode("utf-8", errors="ignore")
        return "<indProcessamento>1</indProcessamento>" in txt
    except Exception:
        return False
