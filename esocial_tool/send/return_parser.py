# esocial_send/return_parser.py
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional, List, Dict, Any, Tuple
from lxml import etree


@dataclass
class Ocorrencia:
    codigo: str
    descricao: str
    tipo: str  # "1" erro, "2" advertência, etc.
    localizacao: Optional[str] = None


@dataclass
class Status:
    cdResposta: str
    descResposta: str
    ocorrencias: List[Ocorrencia]


@dataclass
class EnvioLoteRet:
    protocoloEnvio: Optional[str]
    status: Status
    ideEmpregador: Optional[Tuple[str, str]] = None  # (tpInsc, nrInsc)
    ideTransmissor: Optional[Tuple[str, str]] = None


@dataclass
class RetornoEvento:
    """
    Resultado por evento dentro do retorno de processamento (consulta).
    """
    event_id: str
    cdResposta: Optional[str] = None
    descResposta: Optional[str] = None
    recibo: Optional[str] = None
    ocorrencias: List[Ocorrencia] = None


@dataclass
class ConsultaLoteRet:
    protocoloEnvio: Optional[str]
    status: Status
    tempoEstimadoConclusao: Optional[str] = None
    eventos: List[RetornoEvento] = None


# ---------------- XML helpers (namespace-agnostic) ----------------

def _first_text(root: etree._Element, xpath: str) -> str:
    return (root.xpath(f"string({xpath})") or "").strip()

def _nodes(root: etree._Element, xpath: str) -> List[etree._Element]:
    return root.xpath(xpath)

def _parse_ocorrencias(scope: etree._Element) -> List[Ocorrencia]:
    out: List[Ocorrencia] = []
    for occ in _nodes(scope, ".//*[local-name()='ocorrencias']/*[local-name()='ocorrencia']"):
        out.append(Ocorrencia(
            codigo=_first_text(occ, "./*[local-name()='codigo']"),
            descricao=_first_text(occ, "./*[local-name()='descricao']"),
            tipo=_first_text(occ, "./*[local-name()='tipo']"),
            localizacao=(_first_text(occ, "./*[local-name()='localizacao']") or None),
        ))
    return out

def _parse_status(scope: etree._Element) -> Status:
    st = _nodes(scope, ".//*[local-name()='status']")[0] if _nodes(scope, ".//*[local-name()='status']") else scope
    cd = _first_text(st, "./*[local-name()='cdResposta']")
    desc = _first_text(st, "./*[local-name()='descResposta']")
    ocorrs = _parse_ocorrencias(st) or _parse_ocorrencias(scope)
    return Status(cdResposta=cd, descResposta=desc, ocorrencias=ocorrs)

def _parse_ide(scope: etree._Element, tag_name: str) -> Optional[Tuple[str, str]]:
    node = _nodes(scope, f".//*[local-name()='{tag_name}']")
    if not node:
        return None
    node = node[0]
    tp = _first_text(node, "./*[local-name()='tpInsc']")
    nr = _first_text(node, "./*[local-name()='nrInsc']")
    if not tp and not nr:
        return None
    return (tp, nr)


# ---------------- Public parsers ----------------

def parse_envio_lote_response(xml_bytes: bytes) -> EnvioLoteRet:
    """
    Parse do retorno do WS EnviarLoteEventos (RetornoEnvioLoteEventos-vx_x_x.xsd).
    - protocoloEnvio vem em dadosRecepcaoLote/protocoloEnvio quando recepção ok. :contentReference[oaicite:1]{index=1}
    - status/cdResposta/descResposta + ocorrencias (se != 201). :contentReference[oaicite:2]{index=2}
    """
    root = etree.fromstring(xml_bytes)

    # Alguns WS embrulham em SOAP Envelope; então achamos o primeiro <eSocial> abaixo
    es = _nodes(root, ".//*[local-name()='eSocial']")[0] if _nodes(root, ".//*[local-name()='eSocial']") else root

    # Estrutura: <retornoEnvioLoteEventos> ... <dadosRecepcaoLote><protocoloEnvio>...</protocoloEnvio>
    protocolo = _first_text(es, ".//*[local-name()='dadosRecepcaoLote']/*[local-name()='protocoloEnvio']")
    protocolo = protocolo or None

    status = _parse_status(es)

    return EnvioLoteRet(
        protocoloEnvio=protocolo,
        status=status,
        ideEmpregador=_parse_ide(es, "ideEmpregador"),
        ideTransmissor=_parse_ide(es, "ideTransmissor"),
    )


def parse_consulta_lote_response(xml_bytes: bytes) -> ConsultaLoteRet:
    """
    Parse do retorno do WS ConsultarLoteEventos (RetornoProcessamentoLote-vx_x_x.xsd).
    - status do lote: cdResposta/descResposta e tempoEstimadoConclusao (quando aguardando). :contentReference[oaicite:3]{index=3}
    - quando processado: retorna também os recibos/erros por evento (RetornoEvento-vx_x_x.xsd). :contentReference[oaicite:4]{index=4}
    """
    root = etree.fromstring(xml_bytes)
    es = _nodes(root, ".//*[local-name()='eSocial']")[0] if _nodes(root, ".//*[local-name()='eSocial']") else root

    # protocoloEnvio pode aparecer em dadosRecepcaoLote (envio) e também em consulta dependendo do layout
    protocolo = (
        _first_text(es, ".//*[local-name()='protocoloEnvio']") or ""
    ).strip() or None

    status = _parse_status(es)

    tempo = _first_text(es, ".//*[local-name()='tempoEstimadoConclusao']") or None

    # eventos: o retorno do lote pode carregar um conjunto de retornos por evento.
    # O MOD descreve o retorno do evento em RetornoEvento-vx_x_x.xsd, com:
    # retornoEvento/@Id, processamento/cdResposta, recibo (quando aceito), ocorrencias etc. :contentReference[oaicite:5]{index=5}
    eventos: List[RetornoEvento] = []

    # Procura por qualquer nó "retornoEvento"
    for retev in _nodes(es, ".//*[local-name()='retornoEvento']"):
        event_id = retev.get("Id") or _first_text(retev, "./@Id") or ""
        event_id = event_id.strip()

        cd = _first_text(retev, ".//*[local-name()='processamento']/*[local-name()='cdResposta']") or None
        desc = _first_text(retev, ".//*[local-name()='processamento']/*[local-name()='descResposta']") or None

        # recibo: em geral fica em processamento/recibo ou algo equivalente.
        # Como o schema varia um pouco por versão, usamos alternativas.
        recibo = (
            _first_text(retev, ".//*[local-name()='recibo']") or
            _first_text(retev, ".//*[local-name()='nrRecibo']") or
            ""
        ).strip() or None

        ocorrs = _parse_ocorrencias(retev)

        eventos.append(RetornoEvento(
            event_id=event_id,
            cdResposta=cd,
            descResposta=desc,
            recibo=recibo,
            ocorrencias=ocorrs,
        ))

    return ConsultaLoteRet(
        protocoloEnvio=protocolo,
        status=status,
        tempoEstimadoConclusao=tempo,
        eventos=eventos,
    )


def is_lote_finalizado(status_cd: str) -> bool:
    """
    No MOD, na consulta:
    - 101 = aguardando processamento
    - 201/202 = processado com sucesso/advertências
    - 30x/40x/50x = erro/solicitação incorreta etc. :contentReference[oaicite:6]{index=6}
    """
    status_cd = (status_cd or "").strip()
    if status_cd == "101":
        return False
    return True
