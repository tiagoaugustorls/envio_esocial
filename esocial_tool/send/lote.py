# esocial_send/lote.py
from __future__ import annotations

from lxml import etree

NS_ENVIO = "http://www.esocial.gov.br/schema/lote/eventos/envio/v1_1_1"  # pode variar por pacote
# Na prática, você vai pegar o XSD do "Pacote de Comunicação" e setar o namespace correto.

def build_lote_envio(grupo: int, tp_insc: str, nr_insc: str, eventos_xml: list[bytes]) -> bytes:
    """
    Monta um lote com vários eventos (já assinados), todos do mesmo empregador.
    """
    # Estrutura exata depende do XSD EnvioLoteEventos-vx_x_x.xsd (pacote de comunicação).
    # Aqui vai um esqueleto; você vai ajustar o namespace/elementos conforme o XSD baixado.
    esocial = etree.Element("eSocial", nsmap={None: NS_ENVIO})

    envio = etree.SubElement(esocial, "envioLoteEventos")
    etree.SubElement(envio, "grupo").text = str(grupo)

    ide_emp = etree.SubElement(envio, "ideEmpregador")
    etree.SubElement(ide_emp, "tpInsc").text = tp_insc
    etree.SubElement(ide_emp, "nrInsc").text = nr_insc

    eventos = etree.SubElement(envio, "eventos")
    for raw in eventos_xml:
        # cada "raw" é um <eSocial xmlns="...evt...">...</eSocial> (evento assinado)
        evt_root = etree.fromstring(raw)
        evt_container = etree.SubElement(eventos, "evento")
        # normalmente o lote carrega o XML do evento dentro de <evento> (xsd:any)
        evt_container.append(evt_root)

    return etree.tostring(esocial, xml_declaration=True, encoding="utf-8", pretty_print=True)
