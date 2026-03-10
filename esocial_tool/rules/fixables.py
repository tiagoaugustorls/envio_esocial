from utils.validators import is_date, is_int, is_uf, is_valid_cpf

def find_fixables(root, event: str):
    items = []

    def add(label, xpath, hint, validator, input_type="text"):
        cur = root.xpath(f"string({xpath})").strip()
        if not cur:
            items.append({
                "label": label, "xpath": xpath, "hint": hint,
                "validator": validator, "input_type": input_type
            })

    # comum
    add("Matrícula do trabalhador", "//*[local-name()='ideVinculo']/*[local-name()='matricula']",
        "Mínimo 3 caracteres.", lambda s: len((s or "").strip()) >= 3)

    if event == "S2220":
        add("dtAso", "//*[local-name()='aso']/*[local-name()='dtAso']", "AAAA-MM-DD", is_date, "date")
        add("resAso", "//*[local-name()='aso']/*[local-name()='resAso']", "Somente números", is_int, "digits")
        add("nmMed", "//*[local-name()='aso']/*[local-name()='medico']/*[local-name()='nmMed']", "Nome completo",
            lambda s: len((s or "").strip()) >= 3, "text")
        add("nrCRM", "//*[local-name()='aso']/*[local-name()='medico']/*[local-name()='nrCRM']", "Só dígitos",
            lambda s: is_int(s), "digits")
        add("ufCRM", "//*[local-name()='aso']/*[local-name()='medico']/*[local-name()='ufCRM']", "UF 2 letras",
            is_uf, "uf")

    if event == "S2240":
        add("dtIniCondicao", "//*[local-name()='infoExpRisco']/*[local-name()='dtIniCondicao']", "AAAA-MM-DD", is_date, "date")
        add("cpfResp", "//*[local-name()='respReg']/*[local-name()='cpfResp']", "CPF válido", is_valid_cpf, "cpf")

    return items
