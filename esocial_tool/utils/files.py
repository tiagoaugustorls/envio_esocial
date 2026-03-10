import unicodedata
import re
from datetime import datetime

def sanitize_name(s: str) -> str:
    # remove acentos
    s = unicodedata.normalize("NFKD", s)
    s = s.encode("ascii", "ignore").decode("ascii")
    # remove caracteres inválidos
    s = re.sub(r"[^A-Za-z0-9]+", "_", s)
    s = s.strip("_")
    return s.upper()

def build_output_filename(company_name: str, event_type: str) -> str:
    now = datetime.now()
    mes = now.strftime("%m")
    ano = now.strftime("%Y")
    hora = now.strftime("%H%M")

    nome_empresa = sanitize_name(company_name)

    return f"{nome_empresa}_{event_type}_{mes}_{ano}_{hora}.zip"
