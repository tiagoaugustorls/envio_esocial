from __future__ import annotations

from lxml import etree
from signxml import XMLSigner, methods


def sign_event_xml(root: etree._Element, key_pem: bytes, cert_pem: bytes) -> etree._Element:
    """
    Assina o XML do evento (<eSocial>...</eSocial>) referenciando o Id do evento.
    O resultado esperado: <eSocial><evtXxx .../><Signature .../></eSocial>.
    """
    children = [c for c in root if isinstance(c.tag, str)]
    if not children:
        raise RuntimeError("XML invalido: sem evento filho de <eSocial>.")
    evt = children[0]

    evt_id = (evt.get("Id") or "").strip()
    if not evt_id:
        raise RuntimeError("Evento sem atributo Id (necessario para assinatura).")

    signer = XMLSigner(
        method=methods.enveloped,
        signature_algorithm="rsa-sha256",
        digest_algorithm="sha256",
        c14n_algorithm="http://www.w3.org/TR/2001/REC-xml-c14n-20010315",
    )

    # Assina o documento inteiro (<eSocial>). Não alterar o XML depois da assinatura.
    return signer.sign(root, key=key_pem, cert=cert_pem)


def sign_xml_document(root: etree._Element, key_pem: bytes, cert_pem: bytes) -> etree._Element:
    """
    Assina um documento XML completo sem depender de atributo Id em evento.
    Usa URI vazia para referenciar o documento inteiro.
    """
    signer = XMLSigner(
        method=methods.enveloped,
        signature_algorithm="rsa-sha256",
        digest_algorithm="sha256",
        c14n_algorithm="http://www.w3.org/TR/2001/REC-xml-c14n-20010315",
    )
    # Para documentos sem Id, deixar o signxml escolher a referencia evita URI "#".
    return signer.sign(root, key=key_pem, cert=cert_pem)
