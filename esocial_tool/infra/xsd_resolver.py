# infra/xsd_resolver.py
from __future__ import annotations

import io
import re
import zipfile
from dataclasses import dataclass
from datetime import datetime, date
from pathlib import Path
from typing import Optional, Tuple, Dict

import requests
from lxml import html


DOC_URL = "https://www.gov.br/esocial/pt-br/documentacao-tecnica"

# captura data no texto "produção em 27/04/2026"
PROD_DATE_RE = re.compile(r"produção\s+em\s+(\d{2}/\d{2}/\d{4})", re.IGNORECASE)
ZIP_URL_RE = re.compile(r"\.zip($|\?)", re.IGNORECASE)


@dataclass(frozen=True)
class ResolvedXSD:
    chosen_zip_url: str
    chosen_prod_date: date
    extracted_dir: Path
    xsd_s2220_evtMonit: Path
    xsd_s2240_evtExpRisco: Path


def _abs_url(href: str) -> str:
    if href.startswith("http"):
        return href
    if href.startswith("/"):
        return "https://www.gov.br" + href
    # fallback
    return DOC_URL.rstrip("/") + "/" + href.lstrip("/")


def _fetch_doc() -> html.HtmlElement:
    r = requests.get(DOC_URL, timeout=60)
    r.raise_for_status()
    return html.fromstring(r.content)


def pick_latest_production_xsd_zip(today: Optional[date] = None) -> Tuple[str, date]:
    """
    Escolhe o ZIP 'Esquemas XSD ... produção em DD/MM/AAAA' mais recente
    com data <= today (default: hoje).
    """
    today = today or date.today()
    tree = _fetch_doc()

    # pegamos anchors e tentamos achar:
    # - um link para .zip
    # - e o texto ao redor contendo "produção em dd/mm/aaaa"
    anchors = tree.xpath("//a")
    candidates = []

    for a in anchors:
        href = (a.get("href") or "").strip()
        text = " ".join((a.text_content() or "").split())
        if not href:
            continue
        url = _abs_url(href)
        if not ZIP_URL_RE.search(url):
            continue

        # tenta achar "produção em" no texto do link, ou no bloco pai
        prod_date = None

        m = PROD_DATE_RE.search(text)
        if not m:
            parent_text = " ".join((a.getparent().text_content() or "").split()) if a.getparent() is not None else ""
            m = PROD_DATE_RE.search(parent_text)

        if m:
            prod_date = datetime.strptime(m.group(1), "%d/%m/%Y").date()

        # só aceitamos se encontrou data de produção
        if prod_date and prod_date <= today:
            candidates.append((prod_date, url, text))

    if not candidates:
        raise RuntimeError("Não encontrei ZIP de XSD com 'produção em DD/MM/AAAA' na página oficial.")

    candidates.sort(key=lambda x: x[0], reverse=True)
    best_date, best_url, _ = candidates[0]
    return best_url, best_date


def download_and_extract(zip_url: str, cache_dir: Path) -> Path:
    """
    Baixa ZIP e extrai em cache_dir/extracted_<yyyymmdd>/
    Retorna o diretório extraído.
    """
    cache_dir.mkdir(parents=True, exist_ok=True)

    r = requests.get(zip_url, timeout=180)
    r.raise_for_status()

    zbytes = io.BytesIO(r.content)

    # pasta de extração "extraída" (limpa e determinística pelo hash do nome)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    extracted = cache_dir / f"extracted_{stamp}"
    extracted.mkdir(parents=True, exist_ok=True)

    with zipfile.ZipFile(zbytes, "r") as z:
        z.extractall(extracted)

    return extracted


def _find_best_xsd(extracted_dir: Path, hint: str) -> Path:
    """
    Procura .xsd que contenha hint no nome/caminho e prioriza diretórios típicos (/evt/).
    """
    xsds = list(extracted_dir.rglob("*.xsd"))
    if not xsds:
        raise RuntimeError("Nenhum .xsd encontrado após extração.")

    hint_low = hint.lower()
    strong = [p for p in xsds if hint_low in p.name.lower()]
    weak = [p for p in xsds if hint_low in str(p).lower()]
    cands = strong if strong else weak
    if not cands:
        raise RuntimeError(f"Não encontrei XSD relacionado a '{hint}'.")

    def score(p: Path):
        s = str(p).replace("\\", "/").lower()
        evt_penalty = 0 if "/evt/" in s else 1
        depth = len(p.parts)
        return (evt_penalty, depth)

    cands.sort(key=score)
    return cands[0]


def resolve_current_xsds(cache_dir: str, today: Optional[date] = None) -> ResolvedXSD:
    """
    Resolve e baixa o XSD vigente (produção mais recente <= today).
    Retorna paths para os XSDs principais:
      - S-2220: evtMonit
      - S-2240: evtExpRisco
    """
    cache = Path(cache_dir)
    zip_url, prod_date = pick_latest_production_xsd_zip(today=today)
    extracted = download_and_extract(zip_url, cache)

    xsd_evtMonit = _find_best_xsd(extracted, "evtMonit")
    xsd_evtExpRisco = _find_best_xsd(extracted, "evtExpRisco")

    return ResolvedXSD(
        chosen_zip_url=zip_url,
        chosen_prod_date=prod_date,
        extracted_dir=extracted,
        xsd_s2220_evtMonit=xsd_evtMonit,
        xsd_s2240_evtExpRisco=xsd_evtExpRisco,
    )


def build_xsd_paths(resolved: ResolvedXSD) -> Dict[str, str]:
    return {
        "S2220": str(resolved.xsd_s2220_evtMonit),
        "S2240": str(resolved.xsd_s2240_evtExpRisco),
    }
