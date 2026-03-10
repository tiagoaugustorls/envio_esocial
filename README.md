# envio_esocial

Aplicação desktop em Python para tratamento de XMLs do eSocial, validação operacional e envio de lotes com certificado A1.

## Funcionalidades

- Cadastro de empresas com seleção de empresa ativa
- Tratamento de XML e processamento em lote por XML ou ZIP
- Geração de ZIP tratado
- Suporte a validação por XSD oficial do eSocial
- Configuração de certificado A1 (`.pfx` / `.p12`)
- Envio de lotes ao eSocial
- Consulta de protocolo
- Pre-check e validação de S-1000
- Histórico local de envios

## Requisitos

- Python 3.11+ recomendado
- Tkinter disponível no Python instalado
- Certificado A1 válido para operações de envio

## Instalação

```bash
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```

## Execução

```bash
python esocial_tool/app.py
```

## Fluxo de uso

1. Cadastre uma empresa na aba `Empresas` e defina-a como ativa.
2. Na aba `Certificado`, informe o arquivo `.pfx` ou `.p12` e a senha.
3. Na aba `Tratamento XML`, selecione um XML ou ZIP e processe os arquivos.
4. Se necessário, baixe/atualize os XSDs oficiais.
5. Na aba `Envios Esocial`, selecione o ZIP tratado e envie o lote.
6. Consulte o protocolo e acompanhe o resultado no histórico.

## Estrutura do projeto

```text
esocial_tool/
  app.py                # ponto de entrada da aplicação
  gui/                  # interface Tkinter
  core/                 # processamento e assistência de correção
  rules/                # regras de negócio para eventos
  infra/                # banco local, resolução de XSD e apoio
  send/                 # assinatura, envio, consulta e parsing de retorno
  utils/                # utilitários gerais
requirements.txt
```

## Dados locais

O projeto gera e utiliza dados locais durante a operação, como logs de envio e bancos SQLite. Esses artefatos estão ignorados no Git por segurança.

Itens ignorados relevantes:

- `send_logs/`
- `data/`
- `*.db`
- `schemas_esocial/`
- `esocial_tool/schemas_esocial/`
- arquivos de certificado e chave

## Observações

- Os XSDs do eSocial são baixados sob demanda pela aplicação.
- O envio depende de conectividade com os serviços do eSocial.
- O histórico operacional é persistido localmente e não deve ser publicado em repositórios públicos.
