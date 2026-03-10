# rules/s2220.py
def check_s2220(root, fixes, issues):
    aso = root.xpath("//*[local-name()='exMedOcup']/*[local-name()='aso']")
    exames = root.xpath("//*[local-name()='exMedOcup']/*[local-name()='aso']/*[local-name()='exame']")
    if not aso:
        issues.append("S-2220: faltando <aso> em <exMedOcup>.")
    if aso and not exames:
        issues.append("S-2220: faltando <exame> dentro de <aso>.")
    if exames:
        fixes.append(f"S-2220: {len(exames)} exame(s) encontrados.")
