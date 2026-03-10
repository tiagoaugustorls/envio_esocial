# rules/s2240.py
from infra.tabela_24 import TABELA_24

def check_s2240(root, fixes, issues):
    cods = root.xpath("//*[local-name()='agNoc']/*[local-name()='codAgNoc']")
    if not cods:
        issues.append("S-2240: faltando <codAgNoc> (Tabela 24).")
        return
    fixes.append(f"S-2240: {len(cods)} codAgNoc encontrado(s).")
    for el in cods:
        code = (el.text or "").strip()
        if code and code not in TABELA_24:
            issues.append(f"S-2240: codAgNoc não existe na Tabela 24 embutida: {code}")
