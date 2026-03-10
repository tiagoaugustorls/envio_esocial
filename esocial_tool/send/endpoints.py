# esocial_send/endpoints.py

PROD_ENVIAR = "https://webservices.envio.esocial.gov.br/servicos/empregador/enviarloteeventos/WsEnviarLoteEventos.svc"
PROD_CONSULTAR = "https://webservices.consulta.esocial.gov.br/servicos/empregador/consultarloteeventos/WsConsultarLoteEventos.svc"
PROD_CONSULTAR_IDS = "https://webservices.download.esocial.gov.br/servicos/empregador/dwlcirurgico/WsConsultarIdentificadoresEventos.svc"

RESTRITA_ENVIAR = "https://webservices.producaorestrita.esocial.gov.br/servicos/empregador/enviarloteeventos/WsEnviarLoteEventos.svc"
RESTRITA_CONSULTAR = "https://webservices.producaorestrita.esocial.gov.br/servicos/empregador/consultarloteeventos/WsConsultarLoteEventos.svc"
RESTRITA_CONSULTAR_IDS = "https://webservices.producaorestrita.esocial.gov.br/servicos/empregador/dwlcirurgico/WsConsultarIdentificadoresEventos.svc"


def get_endpoints(ambiente: str) -> tuple[str, str]:
    ambiente = (ambiente or "").lower()
    if ambiente in ("prod", "producao", "producao"):
        return PROD_ENVIAR, PROD_CONSULTAR
    if ambiente in ("restrita", "producao_restrita", "producao restrita", "teste", "testes"):
        return RESTRITA_ENVIAR, RESTRITA_CONSULTAR
    raise ValueError("Ambiente invalido. Use 'prod' ou 'restrita'.")


def get_consulta_identificadores_endpoint(ambiente: str) -> str:
    ambiente = (ambiente or "").lower()
    if ambiente in ("prod", "producao", "producao"):
        return PROD_CONSULTAR_IDS
    if ambiente in ("restrita", "producao_restrita", "producao restrita", "teste", "testes"):
        return RESTRITA_CONSULTAR_IDS
    raise ValueError("Ambiente invalido. Use 'prod' ou 'restrita'.")
