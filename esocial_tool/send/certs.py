# esocial_send/certs.py
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory

from cryptography.hazmat.primitives.serialization import Encoding, NoEncryption, PrivateFormat, pkcs12
from cryptography.x509.oid import NameOID


@dataclass
class TempPEMCreds:
    temp_dir: TemporaryDirectory
    cert_pem: str
    key_pem: str
    tp_insc_cert: str | None = None
    nr_insc_cert: str | None = None


def pfx_to_temp_pem(pfx_path: str, password: str) -> TempPEMCreds:
    pfx_bytes = Path(pfx_path).read_bytes()
    key, cert, _add = _load_pkcs12_with_password_fallbacks(pfx_bytes, password or "")
    if not key or not cert:
        raise RuntimeError("Certificado PFX invalido (sem chave privada ou certificado).")

    tmp = TemporaryDirectory()
    cert_path = Path(tmp.name) / "cert.pem"
    key_path = Path(tmp.name) / "key.pem"

    cert_path.write_bytes(cert.public_bytes(Encoding.PEM))
    key_path.write_bytes(key.private_bytes(Encoding.PEM, PrivateFormat.TraditionalOpenSSL, NoEncryption()))

    tp_insc_cert, nr_insc_cert = _extract_doc_from_cert(cert)

    return TempPEMCreds(
        temp_dir=tmp,
        cert_pem=str(cert_path),
        key_pem=str(key_path),
        tp_insc_cert=tp_insc_cert,
        nr_insc_cert=nr_insc_cert,
    )


def _load_pkcs12_with_password_fallbacks(pfx_bytes: bytes, password: str):
    """
    Alguns PFX no Windows falham com um unico encoding.
    Tenta variacoes comuns da senha e encoding.
    """
    last_err: Exception | None = None
    variants: list[str] = []
    for s in (password, password.strip()):
        if s not in variants:
            variants.append(s)

    tried: set[bytes] = set()
    for s in variants:
        for enc in ("utf-8", "latin-1", "cp1252"):
            try:
                pwd_bytes = s.encode(enc)
            except Exception:
                continue
            if pwd_bytes in tried:
                continue
            tried.add(pwd_bytes)
            try:
                return pkcs12.load_key_and_certificates(pfx_bytes, pwd_bytes)
            except ValueError as ex:
                last_err = ex
                continue

    # ultima tentativa: sem senha
    try:
        return pkcs12.load_key_and_certificates(pfx_bytes, None)
    except ValueError as ex:
        last_err = ex

    if last_err:
        raise RuntimeError(
            "Nao foi possivel abrir o PFX. Verifique senha (maiusculas/minusculas), "
            "espacos no inicio/fim e se o arquivo corresponde ao certificado correto."
        ) from last_err
    raise RuntimeError("Falha ao ler PKCS12.")


def _extract_doc_from_cert(cert) -> tuple[str | None, str | None]:
    """
    Extrai CPF/CNPJ do certificado A1.
    Prioriza SERIALNUMBER do subject.
    """
    try:
        attrs = cert.subject.get_attributes_for_oid(NameOID.SERIAL_NUMBER)
    except Exception:
        attrs = []

    for a in attrs:
        digits = re.sub(r"\D", "", a.value or "")
        if len(digits) == 14:
            return "1", digits
        if len(digits) == 11:
            return "2", digits

    # fallback: varre subject inteiro por grupos de 11/14 digitos.
    try:
        subject_txt = cert.subject.rfc4514_string()
    except Exception:
        subject_txt = ""

    cands = re.findall(r"\d{14}|\d{11}", subject_txt)
    for c in cands:
        if len(c) == 14:
            return "1", c
    for c in cands:
        if len(c) == 11:
            return "2", c

    return None, None
