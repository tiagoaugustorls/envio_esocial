from dataclasses import dataclass

@dataclass
class Settings:
    require_company: bool = True
    auto_fix_short_cnpj: bool = True
    block_if_cnpj_mismatch: bool = True

    enable_xsd_validation: bool = False
    xsd_cache_dir: str = "schemas_esocial"

    enable_assistant: bool = True
    assistant_review_skipped: bool = True

    # quando a Tabela 24 é embutida, isso só liga/desliga validação
    validate_tabela24: bool = True

SETTINGS = Settings()
