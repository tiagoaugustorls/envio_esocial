from dataclasses import dataclass

@dataclass(frozen=True)
class AppConfig:
    require_company_active: bool = True
    fix_short_cnpj: bool = True
    block_if_cnpj_mismatch: bool = True

    enable_xsd_validation: bool = False   # GUI controla, mas default aqui
    xsd_cache_dir: str = "schemas_esocial"

    output_folder_in_zip: str = "treated"
    report_suffix: str = ".report.json"
    db_path: str = "config.db"

CFG = AppConfig()
