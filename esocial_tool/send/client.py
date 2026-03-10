from __future__ import annotations

import io
import html
import os
import re
import zipfile
from calendar import monthrange
from datetime import datetime, timedelta
from pathlib import Path
from xml.etree import ElementTree as ET

import certifi
import requests
from lxml import etree as LET
from send.signer import sign_event_xml, sign_xml_document

ESOCIAL_WS_NS_ENVIAR = "http://www.esocial.gov.br/servicos/empregador/lote/eventos/envio/v1_1_0"
ESOCIAL_WS_NS_CONSULTAR = "http://www.esocial.gov.br/servicos/empregador/lote/eventos/envio/consulta/retornoProcessamento/v1_1_0"
ESOCIAL_WS_NS_CONSULTA_IDS = "http://www.esocial.gov.br/servicos/empregador/consulta/identificadores-eventos/v1_0_0"
ESOCIAL_SCHEMA_NS_CONSULTA_IDS_EMPREGADOR = "http://www.esocial.gov.br/schema/consulta/identificadores-eventos/empregador/v1_0_0"
ESOCIAL_SCHEMA_NS_CONSULTA_IDS_TABELA = "http://www.esocial.gov.br/schema/consulta/identificadores-eventos/tabela/v1_0_0"
ESOCIAL_SCHEMA_NS_CONSULTA_IDS_SOLICITACAO = "http://www.esocial.gov.br/schema/consulta/identificadores-eventos/solicitacao/v1_0_0"

SOAP_ACTION_ENVIAR = f"{ESOCIAL_WS_NS_ENVIAR}/ServicoEnviarLoteEventos/EnviarLoteEventos"
SOAP_ACTION_CONSULTAR = f"{ESOCIAL_WS_NS_CONSULTAR}/ServicoConsultarLoteEventos/ConsultarLoteEventos"
SOAP_ACTION_CONSULTA_IDS_EMPREGADOR = (
    f"{ESOCIAL_WS_NS_CONSULTA_IDS}/ServicoConsultarIdentificadoresEventos/ConsultarIdentificadoresEventosEmpregador"
)
SOAP_ACTION_CONSULTA_IDS = f"{ESOCIAL_WS_NS_CONSULTA_IDS}/ServicoConsultarIdentificadoresEventos/ConsultarIdentificadoresEventos"
SOAP_ACTION_CONSULTA_IDS_TABELA = (
    f"{ESOCIAL_WS_NS_CONSULTA_IDS}/ServicoConsultarIdentificadoresEventos/ConsultarIdentificadoresEventosTabela"
)

_ACTION_FALLBACKS: dict[str, list[str]] = {
    SOAP_ACTION_ENVIAR: [
        SOAP_ACTION_ENVIAR,
        f"{ESOCIAL_WS_NS_ENVIAR}/EnviarLoteEventos",
        "EnviarLoteEventos",
    ],
    SOAP_ACTION_CONSULTAR: [
        SOAP_ACTION_CONSULTAR,
        f"{ESOCIAL_WS_NS_CONSULTAR}/ConsultarLoteEventos",
        "ConsultarLoteEventos",
    ],
    SOAP_ACTION_CONSULTA_IDS_EMPREGADOR: [
        SOAP_ACTION_CONSULTA_IDS_EMPREGADOR,
        f"{ESOCIAL_WS_NS_CONSULTA_IDS}/ConsultarIdentificadoresEventosEmpregador",
        "ConsultarIdentificadoresEventosEmpregador",
    ],
    SOAP_ACTION_CONSULTA_IDS: [
        SOAP_ACTION_CONSULTA_IDS,
        f"{ESOCIAL_WS_NS_CONSULTA_IDS}/ConsultarIdentificadoresEventos",
        "ConsultarIdentificadoresEventos",
    ],
    SOAP_ACTION_CONSULTA_IDS_TABELA: [
        SOAP_ACTION_CONSULTA_IDS_TABELA,
        f"{ESOCIAL_WS_NS_CONSULTA_IDS}/ConsultarIdentificadoresEventosTabela",
        "ConsultarIdentificadoresEventosTabela",
    ],
}


def _tls_verify_value() -> bool | str:
    """
    - Se ESOCIAL_CA_BUNDLE estiver setado: usa esse arquivo PEM.
    - Padrao: usa cadeia do sistema operacional (verify=True).
    - ESOCIAL_TLS_VERIFY=certifi: usa certifi.where().
    - Diagnostico: ESOCIAL_TLS_VERIFY=0 desabilita verificacao.
    """
    ca_bundle = (os.getenv("ESOCIAL_CA_BUNDLE", "") or "").strip()
    if ca_bundle:
        return ca_bundle

    v = (os.getenv("ESOCIAL_TLS_VERIFY", "1") or "1").strip().lower()
    if v in ("0", "false", "no", "off"):
        return False
    if v in ("certifi",):
        return certifi.where()
    return True


def _ensure_log_dir() -> Path:
    p = Path(os.getenv("ESOCIAL_SEND_LOGDIR", "send_logs"))
    p.mkdir(parents=True, exist_ok=True)
    return p


def _dump_debug(prefix: str, request_xml: str, response_bytes: bytes) -> tuple[str, str]:
    """Salva request/response para inspecao e retorna os caminhos."""
    logdir = _ensure_log_dir()
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    req_path = logdir / f"{prefix}_request_{stamp}.xml"
    resp_path = logdir / f"{prefix}_response_{stamp}.xml"

    req_path.write_text(request_xml, encoding="utf-8")
    resp_path.write_bytes(response_bytes)
    return str(req_path), str(resp_path)


def build_body_enviar_lote(zip_bytes: bytes, **_kwargs) -> str:
    """
    Monta o BODY do envio.
    O WS espera um XML de lote (<eSocial ...envio/v1_1_1>) dentro de loteEventos.
    Se a entrada vier em ZIP, monta o lote com os XMLs internos.
    """
    tp_insc = str(
        _kwargs.get("tp_insc_empregador")
        or _kwargs.get("tpInsc")
        or "1"
    )
    nr_insc = str(
        _kwargs.get("nr_insc_empregador")
        or _kwargs.get("nrInsc")
        or ""
    ).strip()
    grupo = int(_kwargs.get("grupo") or 2)
    tp_insc_trans = str(
        _kwargs.get("tp_insc_transmissor")
        or _kwargs.get("tpInscTransmissor")
        or tp_insc
    )
    nr_insc_trans = str(
        _kwargs.get("nr_insc_transmissor")
        or _kwargs.get("nrInscTransmissor")
        or nr_insc
    ).strip()
    cert_pem_path = (_kwargs.get("cert_pem_path") or "").strip()
    key_pem_path = (_kwargs.get("key_pem_path") or "").strip()

    lote_xml = _build_lote_xml_from_zip(
        zip_bytes=zip_bytes,
        grupo=grupo,
        tp_insc=tp_insc,
        nr_insc=nr_insc,
        tp_insc_trans=tp_insc_trans,
        nr_insc_trans=nr_insc_trans,
        cert_pem_path=cert_pem_path,
        key_pem_path=key_pem_path,
    )

    return f"""
<soapenv:Envelope xmlns:soapenv="http://schemas.xmlsoap.org/soap/envelope/" xmlns:v1="{ESOCIAL_WS_NS_ENVIAR}">
  <soapenv:Header/>
  <soapenv:Body>
    <v1:EnviarLoteEventos>
      <v1:loteEventos>{lote_xml}</v1:loteEventos>
    </v1:EnviarLoteEventos>
  </soapenv:Body>
</soapenv:Envelope>
""".strip()


def build_body_consultar_lote(protocolo: str) -> str:
    protocolo = (protocolo or "").strip()
    return f"""
<soapenv:Envelope xmlns:soapenv="http://schemas.xmlsoap.org/soap/envelope/" xmlns:v1="{ESOCIAL_WS_NS_CONSULTAR}">
  <soapenv:Header/>
  <soapenv:Body>
    <v1:ConsultarLoteEventos>
      <v1:consulta>
        <eSocial xmlns="http://www.esocial.gov.br/schema/lote/eventos/envio/consulta/retornoProcessamento/v1_0_0">
          <consultaLoteEventos>
            <protocoloEnvio>{protocolo}</protocoloEnvio>
          </consultaLoteEventos>
        </eSocial>
      </v1:consulta>
    </v1:ConsultarLoteEventos>
  </soapenv:Body>
</soapenv:Envelope>
""".strip()


def build_body_consultar_identificadores_eventos_empregador(
    tp_insc: str,
    nr_insc: str,
    tp_evt: str = "S-1000",
    per_apur: str | None = None,
    cert_pem_path: str = "",
    key_pem_path: str = "",
    payload_mode: str = "consulta_tag",
    sign_query: bool = True,
    operation_name: str = "ConsultarIdentificadoresEventosEmpregador",
    query_scope: str = "empregador",
    use_cnpj_base: bool = True,
    include_per_apur: bool = True,
    tabela_ch_evt: str | None = None,
    tabela_dt_ini: str | None = None,
    tabela_dt_fim: str | None = None,
) -> str:
    """
    Monta o BODY para ConsultarIdentificadoresEventosEmpregador.
    A consulta enviada em <v1:consulta> deve estar assinada.
    """
    query_scope = (query_scope or "empregador").strip().lower()
    if query_scope == "solicitacao":
        schema_ns = ESOCIAL_SCHEMA_NS_CONSULTA_IDS_SOLICITACAO
    elif query_scope == "tabela":
        schema_ns = ESOCIAL_SCHEMA_NS_CONSULTA_IDS_TABELA
    else:
        schema_ns = ESOCIAL_SCHEMA_NS_CONSULTA_IDS_EMPREGADOR

    query_root = LET.Element(f"{{{schema_ns}}}eSocial", nsmap={None: schema_ns})
    consulta = LET.SubElement(query_root, f"{{{schema_ns}}}consultaIdentificadoresEvts")
    ide = LET.SubElement(consulta, f"{{{schema_ns}}}ideEmpregador")
    tp_insc = (tp_insc or "1").strip()
    nr_digits = re.sub(r"\D+", "", nr_insc or "")
    if use_cnpj_base and tp_insc == "1" and len(nr_digits) >= 8:
        nr_digits = nr_digits[:8]
    LET.SubElement(ide, f"{{{schema_ns}}}tpInsc").text = tp_insc
    LET.SubElement(ide, f"{{{schema_ns}}}nrInsc").text = nr_digits

    if query_scope == "solicitacao":
        cons = LET.SubElement(consulta, f"{{{schema_ns}}}consultaEvts")
        LET.SubElement(cons, f"{{{schema_ns}}}tpEvt").text = (tp_evt or "S-1000").strip()
        if include_per_apur:
            per_apur = (per_apur or "").strip() or datetime.now().strftime("%Y-%m")
            LET.SubElement(cons, f"{{{schema_ns}}}perApur").text = per_apur
    elif query_scope == "tabela":
        cons = LET.SubElement(consulta, f"{{{schema_ns}}}consultaEvtsTabela")
        LET.SubElement(cons, f"{{{schema_ns}}}tpEvt").text = (tp_evt or "S-1000").strip()
        # Em eventos com chave, pode-se enviar chEvt. Quando chEvt nao e
        # informado, usamos dtIni/dtFim para filtrar pela janela de recepcao.
        ch_evt = (tabela_ch_evt or "").strip()
        if ch_evt:
            LET.SubElement(cons, f"{{{schema_ns}}}chEvt").text = ch_evt
        elif tabela_dt_ini and tabela_dt_fim:
            dt_ini, dt_fim = tabela_dt_ini, tabela_dt_fim
            LET.SubElement(cons, f"{{{schema_ns}}}dtIni").text = dt_ini
            LET.SubElement(cons, f"{{{schema_ns}}}dtFim").text = dt_fim
        else:
            dt_ini, dt_fim = _resolve_tabela_date_window(per_apur)
            LET.SubElement(cons, f"{{{schema_ns}}}dtIni").text = dt_ini
            LET.SubElement(cons, f"{{{schema_ns}}}dtFim").text = dt_fim
    else:
        cons = LET.SubElement(consulta, f"{{{schema_ns}}}consultaEvtsEmpregador")
        LET.SubElement(cons, f"{{{schema_ns}}}tpEvt").text = (tp_evt or "S-1000").strip()
        if include_per_apur:
            per_apur = (per_apur or "").strip() or datetime.now().strftime("%Y-%m")
            LET.SubElement(cons, f"{{{schema_ns}}}perApur").text = per_apur

    query_xml = LET.tostring(query_root, encoding="utf-8", xml_declaration=False)
    if sign_query and cert_pem_path and key_pem_path:
        lroot = LET.fromstring(query_xml)
        key_pem = Path(key_pem_path).read_bytes()
        cert_pem = Path(cert_pem_path).read_bytes()
        signed = sign_xml_document(lroot, key_pem=key_pem, cert_pem=cert_pem)
        query_xml = LET.tostring(signed, encoding="utf-8", xml_declaration=False)

    query_xml_text = query_xml.decode("utf-8")
    if payload_mode == "direct_esocial":
        payload = query_xml_text
    elif payload_mode == "consulta_eventos_empregador":
        payload = f"<v1:consultaEventosEmpregador>{query_xml_text}</v1:consultaEventosEmpregador>"
    elif payload_mode == "consulta_eventos_empregador_unqualified":
        payload = f"<consultaEventosEmpregador>{query_xml_text}</consultaEventosEmpregador>"
    elif payload_mode == "consulta_eventos_tabela":
        payload = f"<v1:consultaEventosTabela>{query_xml_text}</v1:consultaEventosTabela>"
    elif payload_mode == "consulta_eventos_tabela_unqualified":
        payload = f"<consultaEventosTabela>{query_xml_text}</consultaEventosTabela>"
    elif payload_mode == "consulta_unqualified":
        payload = f"<consulta>{query_xml_text}</consulta>"
    elif payload_mode == "consulta_cdata_unqualified":
        payload = f"<consulta><![CDATA[{query_xml_text}]]></consulta>"
    elif payload_mode == "consulta_text":
        payload = f"<v1:consulta>{html.escape(query_xml_text)}</v1:consulta>"
    else:
        payload = f"<v1:consulta>{query_xml_text}</v1:consulta>"

    return f"""
<soapenv:Envelope xmlns:soapenv="http://schemas.xmlsoap.org/soap/envelope/" xmlns:v1="{ESOCIAL_WS_NS_CONSULTA_IDS}">
  <soapenv:Header/>
  <soapenv:Body>
    <v1:{operation_name}>
      {payload}
    </v1:{operation_name}>
  </soapenv:Body>
</soapenv:Envelope>
""".strip()


def _resolve_tabela_date_window(per_apur: str | None) -> tuple[str, str]:
    now_minus_1h = datetime.now().replace(microsecond=0)
    # limite de consulta: ate uma hora atras
    now_minus_1h = now_minus_1h.replace(minute=now_minus_1h.minute, second=now_minus_1h.second)
    now_minus_1h = now_minus_1h.fromtimestamp(now_minus_1h.timestamp() - 3600)

    per = (per_apur or "").strip()
    if re.fullmatch(r"\d{4}-\d{2}", per):
        year = int(per[:4])
        month = int(per[5:7])
        start = datetime(year, month, 1, 0, 0, 0)
        last_day = monthrange(year, month)[1]
        end = datetime(year, month, last_day, 23, 59, 59)
        if end > now_minus_1h:
            end = now_minus_1h
    else:
        # sem perApur, respeita limite do WS (intervalo maximo de 31 dias)
        end = now_minus_1h
        start = end - timedelta(days=30)

    # Regra de servico: intervalo maximo de 31 dias.
    max_start = end - timedelta(days=30)
    if start < max_start:
        start = max_start

    return start.strftime("%Y-%m-%dT%H:%M:%S"), end.strftime("%Y-%m-%dT%H:%M:%S")


def soap_call(url: str, action: str, body_xml: str, cert: tuple[str, str], timeout: int = 120) -> bytes:
    """
    Executa POST SOAP com mTLS (cert = (cert_pem, key_pem)).

    Ajustes:
    - SOAPAction com URI completa do contrato eSocial
    - suporte a ESOCIAL_CA_BUNDLE para cadeia custom
    - dump request/response em caso de erro HTTP
    """
    action_map = {
        "EnviarLoteEventos": SOAP_ACTION_ENVIAR,
        "ConsultarLoteEventos": SOAP_ACTION_CONSULTAR,
        "ConsultarIdentificadoresEventosEmpregador": SOAP_ACTION_CONSULTA_IDS_EMPREGADOR,
        "ConsultarIdentificadoresEventos": SOAP_ACTION_CONSULTA_IDS,
        "ConsultarIdentificadoresEventosTabela": SOAP_ACTION_CONSULTA_IDS_TABELA,
    }
    soap_action = action_map.get(action, action)
    soap_actions = _ACTION_FALLBACKS.get(soap_action, [soap_action])

    base_headers = {
        "Content-Type": "text/xml; charset=utf-8",
        "User-Agent": "esocial-tool/1.0",
    }

    verify = _tls_verify_value()

    last_response = None
    for idx, candidate_action in enumerate(soap_actions):
        headers = dict(base_headers)
        headers["SOAPAction"] = f"\"{candidate_action}\""
        try:
            r = _post_with_tls_fallback(
                url=url,
                body_xml=body_xml,
                headers=headers,
                cert=cert,
                timeout=timeout,
                verify=verify,
            )
        except requests.exceptions.SSLError as e:
            raise requests.exceptions.SSLError(
                f"{e}\n\n"
                "Dica: isso geralmente e CA/cadeia do servidor.\n"
                "1) Em Windows, prefira cadeia do SO (padrao atual do app).\n"
                "2) Instale patch do Windows trust store: pip install python-certifi-win32\n"
                "3) Se quiser certifi: ESOCIAL_TLS_VERIFY=certifi e pip install -U certifi\n"
                "4) Se tiver cadeia custom, use ESOCIAL_CA_BUNDLE=C:\\caminho\\ca_bundle.pem\n"
                "5) Para diagnostico: ESOCIAL_TLS_VERIFY=0 (nao recomendado em producao)\n"
            ) from e

        last_response = r
        if r.status_code < 400:
            return r.content

        txt = ""
        try:
            txt = r.text or ""
        except Exception:
            txt = ""

        is_action_fault = "ActionNotSupported" in txt
        if not (is_action_fault and idx < len(soap_actions) - 1):
            break

    if last_response is not None and last_response.status_code >= 400:
        req_path, resp_path = _dump_debug("soap_error", body_xml, last_response.content)

        snippet = ""
        try:
            snippet = last_response.text[:1200]
        except Exception:
            pass

        raise requests.HTTPError(
            f"{last_response.status_code} {last_response.reason} for url: {last_response.url}\n"
            f"Request salvo em: {req_path}\n"
            f"Response salvo em: {resp_path}\n"
            f"Trecho da resposta:\n{snippet}"
        )
    raise requests.HTTPError("Falha SOAP sem resposta HTTP valida.")


def _post_with_tls_fallback(
    url: str,
    body_xml: str,
    headers: dict[str, str],
    cert: tuple[str, str],
    timeout: int,
    verify: bool | str,
):
    try:
        return requests.post(
            url,
            data=body_xml.encode("utf-8"),
            headers=headers,
            cert=cert,
            timeout=timeout,
            verify=verify,
        )
    except requests.exceptions.SSLError as e:
        msg = str(e)
        # Fallback para Windows: python-certifi-win32 injeta CAs do sistema no certifi.
        if "CERTIFICATE_VERIFY_FAILED" in msg and os.name == "nt":
            if _try_enable_certifi_win32():
                return requests.post(
                    url,
                    data=body_xml.encode("utf-8"),
                    headers=headers,
                    cert=cert,
                    timeout=timeout,
                    verify=verify,
                )
        raise


def _try_enable_certifi_win32() -> bool:
    try:
        import certifi_win32  # noqa: F401
        return True
    except Exception:
        return False


def _build_lote_xml_from_zip(
    zip_bytes: bytes,
    grupo: int,
    tp_insc: str,
    nr_insc: str,
    tp_insc_trans: str,
    nr_insc_trans: str,
    cert_pem_path: str,
    key_pem_path: str,
) -> str:
    lote_ns = "http://www.esocial.gov.br/schema/lote/eventos/envio/v1_1_1"
    root = LET.Element(f"{{{lote_ns}}}eSocial", nsmap={None: lote_ns})
    envio = LET.SubElement(
        root,
        f"{{{lote_ns}}}envioLoteEventos",
        grupo=str(grupo),
    )

    ide = LET.SubElement(envio, f"{{{lote_ns}}}ideEmpregador")
    LET.SubElement(ide, f"{{{lote_ns}}}tpInsc").text = tp_insc
    LET.SubElement(ide, f"{{{lote_ns}}}nrInsc").text = nr_insc

    ide_trans = LET.SubElement(envio, f"{{{lote_ns}}}ideTransmissor")
    LET.SubElement(ide_trans, f"{{{lote_ns}}}tpInsc").text = tp_insc_trans
    LET.SubElement(ide_trans, f"{{{lote_ns}}}nrInsc").text = nr_insc_trans

    eventos = LET.SubElement(envio, f"{{{lote_ns}}}eventos")

    with zipfile.ZipFile(io.BytesIO(zip_bytes), "r") as zf:
        xml_names = sorted(
            n for n in zf.namelist()
            if not n.endswith("/") and n.lower().endswith(".xml")
        )
        if not xml_names:
            raise ValueError("ZIP sem XMLs para envio ao eSocial.")

        for idx, name in enumerate(xml_names, start=1):
            raw = zf.read(name)
            evt_root_et = ET.fromstring(raw)
            evt_id, evt_node = _extract_event_id_and_node(evt_root_et)
            tp_evt, nr_evt = _extract_event_ide_empregador(evt_root_et)
            dt_aso = _extract_event_dt_aso(evt_root_et)
            tp_evt = tp_evt or tp_insc
            nr_evt = nr_evt or nr_insc

            if not _is_valid_esocial_id(evt_id, tp_evt, nr_evt):
                evt_id = _build_esocial_event_id(tp_evt, nr_evt, idx, dt_ref=dt_aso)
                if evt_node is not None:
                    evt_node.set("Id", evt_id)

            raw_xml = ET.tostring(evt_root_et, encoding="utf-8", xml_declaration=False)
            raw_signed = _serialize_and_sign_event(
                raw_event_xml=raw_xml,
                cert_pem_path=cert_pem_path,
                key_pem_path=key_pem_path,
            )
            evt_root_lxml = LET.fromstring(raw_signed)

            evento = LET.SubElement(eventos, f"{{{lote_ns}}}evento")
            if evt_id:
                evento.set("Id", evt_id)
            evento.append(evt_root_lxml)

    return LET.tostring(root, encoding="utf-8", xml_declaration=False).decode("utf-8")


def _extract_event_id_and_node(evt_root: ET.Element) -> tuple[str | None, ET.Element | None]:
    # Evento costuma vir como <eSocial><evtXxx Id="ID...">...</evtXxx></eSocial>.
    for node in evt_root.iter():
        local = _local_name(node.tag)
        if local.startswith("evt"):
            event_id = (node.attrib.get("Id") or "").strip()
            if event_id:
                return event_id, node
            return None, node
    for node in evt_root.iter():
        event_id = (node.attrib.get("Id") or "").strip()
        if event_id:
            return event_id, node
    return None, None


def _extract_event_ide_empregador(evt_root: ET.Element) -> tuple[str | None, str | None]:
    for node in evt_root.iter():
        if _local_name(node.tag) != "ideEmpregador":
            continue
        tp = None
        nr = None
        for child in list(node):
            lname = _local_name(child.tag)
            if lname == "tpInsc":
                tp = (child.text or "").strip()
            elif lname == "nrInsc":
                nr = (child.text or "").strip()
        return tp, nr
    return None, None


def _extract_event_dt_aso(evt_root: ET.Element) -> str | None:
    # Para S-2220, usa a data do ASO ao compor o Id do evento.
    for node in evt_root.iter():
        if _local_name(node.tag) == "dtAso":
            txt = (node.text or "").strip()
            if re.fullmatch(r"\d{4}-\d{2}-\d{2}", txt):
                return txt
    return None


def _is_valid_esocial_id(event_id: str | None, tp_insc: str, nr_insc: str) -> bool:
    if not event_id:
        return False
    m = re.fullmatch(r"ID(\d)(\d{14})(\d{14})(\d{5})", event_id.strip())
    if not m:
        return False
    tp = m.group(1)
    nr = m.group(2)
    return tp == str(tp_insc).strip() and nr == _normalize_nr_insc_for_id(tp_insc, nr_insc)


def _build_esocial_event_id(tp_insc: str, nr_insc: str, seq: int, dt_ref: str | None = None) -> str:
    tp = str(tp_insc).strip()[:1] or "1"
    nr14 = _normalize_nr_insc_for_id(tp, nr_insc)
    if dt_ref and re.fullmatch(r"\d{4}-\d{2}-\d{2}", dt_ref):
        # Mantém a data do ASO e usa hora atual para completar AAAAMMDDHHMMSS.
        dt = dt_ref.replace("-", "") + datetime.utcnow().strftime("%H%M%S")
    else:
        dt = datetime.utcnow().strftime("%Y%m%d%H%M%S")
    return f"ID{tp}{nr14}{dt}{int(seq):05d}"


def _normalize_nr_insc_for_id(tp_insc: str, nr_insc: str) -> str:
    digits = re.sub(r"\D", "", nr_insc or "")
    if str(tp_insc).strip() == "2":
        # CPF no Id ocupa 14 posições: completa com zeros à esquerda.
        return digits.zfill(14)[-14:]
    return digits.zfill(14)[-14:]


def _local_name(tag: str) -> str:
    if not isinstance(tag, str):
        return ""
    if "}" in tag:
        return tag.rsplit("}", 1)[1]
    return tag


def _serialize_and_sign_event(raw_event_xml: bytes, cert_pem_path: str, key_pem_path: str) -> bytes:
    lroot = LET.fromstring(raw_event_xml)
    lroot = _normalize_esocial_root_ns(lroot)

    if not (cert_pem_path and key_pem_path):
        return LET.tostring(lroot, encoding="utf-8", xml_declaration=False)

    key_pem = Path(key_pem_path).read_bytes()
    cert_pem = Path(cert_pem_path).read_bytes()
    signed = sign_event_xml(lroot, key_pem=key_pem, cert_pem=cert_pem)
    return LET.tostring(signed, encoding="utf-8", xml_declaration=False)


def _normalize_esocial_root_ns(root: LET._Element) -> LET._Element:
    q = LET.QName(root.tag)
    ns = q.namespace
    local = q.localname
    if local != "eSocial" or not ns:
        return root
    if root.prefix is None and root.nsmap.get(None) == ns:
        return root

    normalized = LET.Element(f"{{{ns}}}eSocial", nsmap={None: ns})
    for k, v in root.attrib.items():
        normalized.set(k, v)
    for child in list(root):
        root.remove(child)
        normalized.append(child)
    return normalized
