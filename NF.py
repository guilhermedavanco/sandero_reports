
import os
import logging
from pathlib import Path

import gspread

# ------------------------------------------------------------------
# Limite da API do Google Sheets (429: "Read requests per minute per
# user"): em vez de falhar, espera e tenta de novo. Vale para todo o
# processo (todas as planilhas abertas por este programa).
# ------------------------------------------------------------------
def _ativar_retry_429(tentativas=6, espera=20):
    import time as _t
    try:
        from gspread.http_client import HTTPClient as _Cliente
    except Exception:
        from gspread.client import Client as _Cliente

    if getattr(_Cliente, "_retry_429_ativo", False):
        return

    _original = _Cliente.request

    def _request(self, *args, **kwargs):
        for n in range(tentativas):
            try:
                return _original(self, *args, **kwargs)
            except gspread.exceptions.APIError as erro:
                codigo = getattr(erro, "code", None)
                if codigo is None:
                    codigo = getattr(
                        getattr(erro, "response", None), "status_code", None
                    )
                if codigo != 429 or n == tentativas - 1:
                    raise
                _t.sleep(espera * (n + 1))

    _Cliente.request = _request
    _Cliente._retry_429_ativo = True


_ativar_retry_429()
import oracledb

from google.oauth2.service_account import Credentials


# ============================================================
# CONFIGURAÇÕES GERAIS
# ============================================================

PASTA_PROJETO = Path(__file__).resolve().parent

ARQUIVO_CREDENCIAL = (
    PASTA_PROJETO / "credenciais-google.json"
)

ARQUIVO_LOG = PASTA_PROJETO / "erros_internos.log"


# ============================================================
# LOG PRIVADO
# ============================================================

logging.basicConfig(
    filename=str(ARQUIVO_LOG),
    level=logging.ERROR,
    format="%(asctime)s | %(levelname)s | %(message)s",
    encoding="utf-8"
)

logger = logging.getLogger(__name__)


# ============================================================
# CONFIGURAÇÕES GOOGLE SHEETS
# ============================================================

PLANILHA_ID = "1pe2ATHztAhnAnJBSx3qUbCWNaFtMvhK8n_pySKHfeWk"

ABA = "Boletos"

# Pedidos com estes status ficam so como registro: nao buscam NF.
STATUS_SEM_BOLETO = ("bonificacao", "troca", "amostra", "cancelada", "erro")


# Tipo de documento da NF (CML_TIPOSDOC.CODIGO 91 = Troca de mercadoria,
# 33 = Remessa Amostra Gratis; operacao de estoque BO = Bonificacao).
STATUS_POR_CATEGORIA = {
    "BONIFICACAO": "Bonificação",
    "TROCA": "Troca",
    "AMOSTRA": "Amostra",
}


def status_sem_boleto(texto):
    import unicodedata
    t = unicodedata.normalize("NFD", str(texto or ""))
    t = "".join(ch for ch in t if unicodedata.category(ch) != "Mn")
    return t.strip().lower() in STATUS_SEM_BOLETO


# ============================================================
# CONFIGURAÇÕES ORACLE
# ============================================================

ORACLE_HOST = "192.168.10.200"
ORACLE_PORT = 1521
ORACLE_SID = "ORCL"
ORACLE_PASSWORD = os.getenv("ORACLE_PASSWORD", "")
ORACLE_USER = "CONSULTA"

# Senha configurada por variável de ambiente.
ORACLE_PASSWORD = os.getenv("ORACLE_PASSWORD", "")


# ============================================================
# CONEXÃO GOOGLE SHEETS
# ============================================================

def conectar_planilha():

    scopes = [
        "https://www.googleapis.com/auth/spreadsheets",
        "https://www.googleapis.com/auth/drive"
    ]

    credentials = Credentials.from_service_account_file(
        str(ARQUIVO_CREDENCIAL),
        scopes=scopes
    )

    cliente = gspread.authorize(credentials)

    planilha = cliente.open_by_key(PLANILHA_ID)

    return planilha.worksheet(ABA)


# ============================================================
# CONEXÃO ORACLE
# ============================================================

def conectar_oracle():

    if not ORACLE_PASSWORD:
        raise RuntimeError("Configuração de acesso indisponível.")

    dsn = oracledb.makedsn(
        ORACLE_HOST,
        ORACLE_PORT,
        sid=ORACLE_SID
    )

    return oracledb.connect(
        user=ORACLE_USER,
        password=ORACLE_PASSWORD,
        dsn=dsn
    )


# ============================================================
# CONSULTA ORACLE POR NR_DOCTO
# ============================================================

SQL = """
SELECT
    TO_CHAR(cm.W_DT_TRANSACAO, 'DD/MM/YYYY') AS DATA_EMISS,
    cm.NR_DOCTO,
    faturamento.NOTA_FISCAL,
    vendedor.NOME AS VENDEDOR,
    cm.NOME AS CLIENTE,
    cm.CPF_CNPJ,
    cm.CEP,
    cm.CIDADE,
    cm.UF,
    cm.VL_DOCTO,
    SUM(item.QUANTIDADE * ep.PESO_BRUTO) AS PESO_BRUTO,
    SUM(item.QUANTIDADE) AS VOLUMES,
    faturamento.CAT_MIN,
    faturamento.CAT_MAX
FROM WONDER.CML_MOVIMENTO cm
JOIN WONDER.CML_MOVITENS item
    ON item.ID_TRANSACAO = cm.ID_TRANSACAO
JOIN WONDER.EST_PRODUTOS ep
    ON ep.CODIGO = item.COD_ITEM
LEFT JOIN WONDER.PESSOAS vendedor
    ON vendedor.CODIGO = cm.COD_VENDEDOR
LEFT JOIN (
    SELECT
        item_pedido.ID_TRANSACAO AS ID_PEDIDO,
        LISTAGG(DISTINCT TO_CHAR(nfe.NR_DOCTO), ', ')
            WITHIN GROUP (ORDER BY TO_CHAR(nfe.NR_DOCTO)) AS NOTA_FISCAL,
        MIN(CASE
            WHEN tipo.CODIGO = 91 THEN 'TROCA'
            WHEN tipo.CODIGO = 33 THEN 'AMOSTRA'
            WHEN nfe.OPER_ESTOQUE = 'BO' THEN 'BONIFICACAO'
            ELSE 'VENDA'
        END) AS CAT_MIN,
        MAX(CASE
            WHEN tipo.CODIGO = 91 THEN 'TROCA'
            WHEN tipo.CODIGO = 33 THEN 'AMOSTRA'
            WHEN nfe.OPER_ESTOQUE = 'BO' THEN 'BONIFICACAO'
            ELSE 'VENDA'
        END) AS CAT_MAX
    FROM WONDER.CML_MOVITENS_ORIGENS origem
    JOIN WONDER.CML_MOVITENS item_pedido
        ON item_pedido.W_ID = origem.ID_ORIGEM
    JOIN WONDER.CML_MOVIMENTO nfe
        ON nfe.ID_TRANSACAO = origem.ID_TRANSACAO
       AND nfe.ESPECIE_DOCTO = 'NFE'
       AND NVL(nfe.CANCELADO, 'N') <> 'S'
    LEFT JOIN WONDER.CML_TIPOSDOC tipo
        ON tipo.W_ID = nfe.W_ID_TIPO_DOCTO
    WHERE origem.TABELA_ORIGEM = 'CML_MOVITENS'
      AND origem.TP_ORIGEM = 'CML_PV_MOVTO'
      AND (nfe.OPER_ESTOQUE IN ('VE', 'BO') OR tipo.CODIGO = 33)
    GROUP BY item_pedido.ID_TRANSACAO
) faturamento
    ON faturamento.ID_PEDIDO = cm.ID_TRANSACAO
WHERE cm.ESPECIE_DOCTO = 'PV'
  AND cm.NR_DOCTO = :nr_docto
GROUP BY
    cm.W_DT_TRANSACAO,
    cm.NR_DOCTO,
    faturamento.NOTA_FISCAL,
    faturamento.CAT_MIN,
    faturamento.CAT_MAX,
    vendedor.NOME,
    cm.NOME,
    cm.CPF_CNPJ,
    cm.CEP,
    cm.CIDADE,
    cm.UF,
    cm.VL_DOCTO
ORDER BY cm.W_DT_TRANSACAO, cm.NR_DOCTO
"""


# ============================================================
# BUSCAR NOTA FISCAL NO ORACLE
# ============================================================

def buscar_dados_por_id(numero_pedido):

    conexao = None
    cursor = None

    try:

        conexao = conectar_oracle()
        cursor = conexao.cursor()

        cursor.execute(
            SQL,
            nr_docto=str(numero_pedido).strip()
        )

        resultado = cursor.fetchone()

        if resultado is None:

            return {
                "status": "NAO_ENCONTRADO"
            }

        return {
            "status": "OK",
            "NR_DOCTO": resultado[1],
            "nota_fiscal": resultado[2] or "",
            # Categoria quando TODAS as notas ativas do pedido sao do
            # mesmo tipo especial (None = venda normal ou tipos mistos).
            "status_especial": STATUS_POR_CATEGORIA.get(
                resultado[12]
                if resultado[12] == resultado[13] else None
            )
        }

    except Exception:

        logger.exception(
            "Falha na consulta Oracle do pedido %s",
            numero_pedido
        )

        return {
            "status": "ERRO"
        }

    finally:

        if cursor:
            try:
                cursor.close()
            except Exception:
                logger.exception("Erro ao fechar cursor.")

        if conexao:
            try:
                conexao.close()
            except Exception:
                logger.exception("Erro ao fechar conexão.")


# ============================================================
# ATUALIZAR NOTA FISCAL NA PLANILHA
# ============================================================

def atualizar_linha(aba, numero_linha, resultado):

    aba.batch_update(
        [
            {
                "range": f"B{numero_linha}",
                "values": [[resultado["nota_fiscal"]]]
            }
        ],
        value_input_option="USER_ENTERED"
    )


# ============================================================
# SEGUNDA VERIFICACAO: NF ATIVA NO ORACLE x NF REGISTRADA NA LINHA
# ============================================================

def _numeros(texto):
    import re
    return [int(n) for n in re.findall(r"\d+", str(texto))]


SQL_NOTAS_ATIVAS = """
SELECT pv.NR_DOCTO, nfe.NR_DOCTO
FROM WONDER.CML_MOVIMENTO pv
JOIN WONDER.CML_MOVITENS item_pedido
    ON item_pedido.ID_TRANSACAO = pv.ID_TRANSACAO
JOIN WONDER.CML_MOVITENS_ORIGENS origem
    ON origem.ID_ORIGEM = item_pedido.W_ID
   AND origem.TABELA_ORIGEM = 'CML_MOVITENS'
   AND origem.TP_ORIGEM = 'CML_PV_MOVTO'
JOIN WONDER.CML_MOVIMENTO nfe
    ON nfe.ID_TRANSACAO = origem.ID_TRANSACAO
   AND nfe.ESPECIE_DOCTO = 'NFE'
   AND NVL(nfe.CANCELADO, 'N') <> 'S'
LEFT JOIN WONDER.CML_TIPOSDOC tipo
    ON tipo.W_ID = nfe.W_ID_TIPO_DOCTO
WHERE pv.ESPECIE_DOCTO = 'PV'
  AND (nfe.OPER_ESTOQUE IN ('VE', 'BO') OR tipo.CODIGO = 33)
  AND pv.NR_DOCTO IN ({binds})
GROUP BY pv.NR_DOCTO, nfe.NR_DOCTO
"""


def buscar_maior_nota_ativa(pedidos):
    """{pedido: maior NF ativa (nao cancelada) no Oracle}."""
    resultado = {}
    pedidos = sorted(set(pedidos))
    if not pedidos:
        return resultado

    conexao = conectar_oracle()
    try:
        cursor = conexao.cursor()
        for i in range(0, len(pedidos), 500):
            parte = pedidos[i:i + 500]
            binds = ", ".join(f":{n + 1}" for n in range(len(parte)))
            cursor.execute(SQL_NOTAS_ATIVAS.format(binds=binds), parte)
            for pedido, nota in cursor.fetchall():
                try:
                    nota = int(nota)
                except (TypeError, ValueError):
                    continue
                chave = str(pedido).strip()
                if nota > resultado.get(chave, 0):
                    resultado[chave] = nota
        cursor.close()
    finally:
        conexao.close()

    return resultado


def verificar_notas_registradas(aba, dados):
    """
    Segunda verificacao das linhas que JA tem Nota Fiscal: as notas sao
    geradas em ordem crescente, entao a NF correta e a MAIOR NF ativa
    (nao cancelada) do pedido no Oracle. Se a coluna B tiver mais de uma
    nota, ou uma nota diferente da maior ativa, a celula e corrigida.
    Linhas com status Gerado (boleto ja feito) so geram aviso.
    Linhas sem NF ativa no Oracle nao sao alteradas.
    """
    candidatas = {}
    for numero_linha, linha in enumerate(dados[1:], start=2):
        linha = list(linha) + [""] * max(0, 4 - len(linha))
        pedido = str(linha[0]).strip()
        if not pedido or not str(linha[1]).strip():
            continue
        if status_sem_boleto(linha[3]):
            continue
        candidatas[numero_linha] = (
            pedido, str(linha[1]).strip(), str(linha[3]).strip()
        )

    if not candidatas:
        return

    print("Segunda verificação das notas já registradas...")

    try:
        ativas = buscar_maior_nota_ativa(p for p, _, _ in candidatas.values())
    except Exception:
        logger.exception("Falha na segunda verificacao das notas.")
        print("Segunda verificação: falha na consulta; nada foi alterado.")
        return

    atualizacoes = []
    for numero_linha, (pedido, registrada, status) in candidatas.items():
        ativa = ativas.get(pedido)
        if not ativa:
            continue  # sem NF ativa no Oracle: nao mexe

        notas = _numeros(registrada)
        if notas == [ativa]:
            continue  # ja correta

        if status.casefold() == "gerado":
            print(
                f"Pedido {pedido}: ATENÇÃO - boleto já gerado com NF "
                f"{registrada}, mas a NF ativa no Oracle é {ativa}."
            )
            continue

        maior_registrada = max(notas) if notas else None
        print(
            f"Pedido {pedido}: NF da linha {numero_linha} corrigida "
            f"({registrada} -> {ativa}; maior registrada: "
            f"{maior_registrada})."
        )
        atualizacoes.append(
            {"range": f"B{numero_linha}", "values": [[str(ativa)]]}
        )

    if atualizacoes:
        aba.batch_update(atualizacoes, value_input_option="USER_ENTERED")
        print(f"Segunda verificação: {len(atualizacoes)} NF(s) corrigida(s).")
    else:
        print("Segunda verificação: nenhuma divergência.")


# ============================================================
# PROCESSAMENTO DA PLANILHA
# ============================================================

def processar_planilha():

    print("\nConectando aos sistemas...")

    try:

        aba = conectar_planilha()

        print("Google Sheets: Conectado")

    except Exception:

        logger.exception("Erro ao conectar ao Google Sheets.")

        print("Google Sheets: Falha na conexão.")

        return

    print("Consulta de dados: Disponível")
    print("\nVerificando pedidos...\n")

    try:

        dados = aba.get("A:D")

    except Exception:

        logger.exception("Erro ao ler a planilha.")

        print("Não foi possível ler os dados da planilha.")

        return

    if not dados:

        print("Nenhum pedido encontrado.")
        return

    try:
        verificar_notas_registradas(aba, dados)
    except Exception:
        logger.exception("Erro na segunda verificacao das notas.")
        print("Segunda verificação: erro; seguindo com o processamento.")

    quantidade_processada = 0
    quantidade_pendente = 0
    quantidade_erro = 0

    for numero_linha, linha_original in enumerate(
        dados[1:],
        start=2
    ):

        linha = linha_original + [""] * max(
            0,
            4 - len(linha_original)
        )

        numero_pedido = str(linha[0]).strip()

        if not numero_pedido:
            continue

        # Bonificacao / Cancelada: so registro, sem busca de NF.
        if status_sem_boleto(linha[3]):
            continue

        nota_fiscal_atual = str(linha[1]).strip()

        # Ignora pedidos que já possuem NF.
        if nota_fiscal_atual:
            continue

        print(f"Pedido {numero_pedido}: Consultando...")

        resultado = buscar_dados_por_id(numero_pedido)

        # Falha de conexão ou execução SQL.
        if resultado["status"] == "ERRO":

            quantidade_erro += 1

            print(
                f"Pedido {numero_pedido}: "
                "Falha na consulta."
            )

            continue

        # Pedido não localizado.
        if resultado["status"] == "NAO_ENCONTRADO":

            quantidade_pendente += 1

            print(
                f"Pedido {numero_pedido}: "
                "Pedido não localizado."
            )

            continue

        # Pedido localizado, mas sem NF.
        if not resultado["nota_fiscal"]:

            quantidade_pendente += 1

            print(
                f"Pedido {numero_pedido}: "
                "Nota Fiscal pendente."
            )

            continue

        # ====================================================
        # VALIDAR LINHA ANTES DE ATUALIZAR
        # ====================================================

        try:

            linha_atual = aba.row_values(numero_linha)

            id_atual = (
                str(linha_atual[0]).strip()
                if len(linha_atual) > 0
                else ""
            )

            nota_atual = (
                str(linha_atual[1]).strip()
                if len(linha_atual) > 1
                else ""
            )

            if id_atual != numero_pedido:

                print(
                    f"Pedido {numero_pedido}: "
                    "Linha alterada. Atualização cancelada."
                )

                continue

            if nota_atual:

                print(
                    f"Pedido {numero_pedido}: "
                    "Nota Fiscal já preenchida."
                )

                continue

        except Exception:

            logger.exception(
                "Erro ao validar pedido %s na linha %s",
                numero_pedido,
                numero_linha
            )

            quantidade_erro += 1

            print(
                f"Pedido {numero_pedido}: "
                "Falha na validação."
            )

            continue

        # ====================================================
        # ATUALIZAR SOMENTE A COLUNA B
        # ====================================================

        try:

            atualizar_linha(
                aba,
                numero_linha,
                resultado
            )

            quantidade_processada += 1

            print(
                f"Pedido {numero_pedido}: "
                "Nota Fiscal localizada e atualizada."
            )

            # Bonificacao/Troca/Amostra: status automatico (so registro,
            # sem boleto). So altera se ainda estiver Pendente/em branco.
            novo_status = resultado.get("status_especial")
            if novo_status and (
                str(linha[3]).strip().lower() in ("", "pendente")
            ):
                aba.update_acell(f"D{numero_linha}", novo_status)
                print(
                    f"Pedido {numero_pedido}: nota de {novo_status} — "
                    f"status alterado para {novo_status}."
                )

        except Exception:

            logger.exception(
                "Erro ao atualizar pedido %s na linha %s",
                numero_pedido,
                numero_linha
            )

            quantidade_erro += 1

            print(
                f"Pedido {numero_pedido}: "
                "Falha ao atualizar a planilha."
            )

    # ========================================================
    # RESUMO FINAL
    # ========================================================

    print("\n" + "=" * 55)
    print("PROCESSAMENTO CONCLUÍDO")
    print("=" * 55)

    print(f"Pedidos atualizados: {quantidade_processada}")
    print(f"Pedidos pendentes: {quantidade_pendente}")
    print(f"Falhas de processamento: {quantidade_erro}")

    print("=" * 55)


# ============================================================
# EXECUÇÃO PRINCIPAL
# ============================================================

def main():

    print("=" * 55)
    print("CONSULTA AUTOMÁTICA DE NOTAS FISCAIS")
    print("=" * 55)

    print("Planilha: Controle de Boletos")
    print("Aba: Boletos")
    print("Leitura: Coluna A - IDs de Pedidos")
    print("Atualização: Coluna B - Nota Fiscal")

    print("=" * 55)

    try:

        processar_planilha()

        print("\nProcessamento encerrado.")

    except Exception:

        logger.exception("Erro inesperado na execução.")

        print("\nNão foi possível concluir o processamento.")

    print("=" * 55)


# ============================================================
# EXECUÇÃO
# ============================================================

if __name__ == "__main__":
    main()
