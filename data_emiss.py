# -*- coding: utf-8 -*-
"""
data_emiss.py - preenche a coluna H (Data de Vencimento) da aba Boletos.

Para cada linha com Pedido (coluna A) e Nota Fiscal (coluna B) e com a
coluna H VAZIA, busca no Oracle/WONDER as datas de vencimento da nota:

    CML_MOVIMENTO (NFE) -> FIN_ORIGEMFAR -> FIN_PARCELAREC (DT_VCTO)

e grava na coluna H. Se houver mais de uma data (parcelas), todas vao na
mesma celula, separadas por "; ".

Uso:
    python data_emiss.py                 -> preenche a planilha
    python data_emiss.py --simular       -> mostra o que gravaria, sem gravar
    python data_emiss.py --nf 562008     -> testa uma NF (nao mexe na planilha)

A senha do Oracle vem da variavel de ambiente ORACLE_PASSWORD (como no NF.py).
"""

import argparse
import logging
import os
import re
import unicodedata
from datetime import date, datetime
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
# CONFIGURACOES
# ============================================================

PASTA_PROJETO = Path(__file__).resolve().parent
ARQUIVO_CREDENCIAIS = PASTA_PROJETO / "credenciais-google.json"
ARQUIVO_LOG = PASTA_PROJETO / "erros_internos.log"

PLANILHA_ID = "1pe2ATHztAhnAnJBSx3qUbCWNaFtMvhK8n_pySKHfeWk"
NOME_ABA = "Boletos"

# Colunas: A Pedido | B NF | C Data | D Status | E Banco |
#          F Conta Interna | G Portador | H Data de Vencimento
COLUNA_VENCIMENTO = "H"
INDICE_VENCIMENTO = 7
STATUS_IGNORADO = "Gerado"   # linhas com este status nao sao preenchidas
SEPARADOR_DATAS = "; "

ORACLE_HOST = "192.168.10.200"
ORACLE_PORT = 1521
ORACLE_SID = "ORCL"
ORACLE_USER = "CONSULTA"
ORACLE_PASSWORD = os.getenv("ORACLE_PASSWORD", "")

logging.basicConfig(
    filename=str(ARQUIVO_LOG),
    level=logging.ERROR,
    format="%(asctime)s | %(levelname)s | %(message)s",
    encoding="utf-8",
)
logger = logging.getLogger(__name__)


# ============================================================
# AUXILIARES
# ============================================================

def normalizar(texto):
    texto = str(texto or "").strip().lower()
    texto = unicodedata.normalize("NFD", texto)
    texto = "".join(c for c in texto if unicodedata.category(c) != "Mn")
    return " ".join(texto.split())


def formatar_data(valor):
    if isinstance(valor, (datetime, date)):
        return valor.strftime("%d/%m/%Y")

    return str(valor)


# ============================================================
# CONEXOES
# ============================================================

def conectar_oracle():
    if not ORACLE_PASSWORD:
        raise RuntimeError(
            "Variável de ambiente ORACLE_PASSWORD não encontrada. "
            "Feche e abra o VS Code/terminal depois de criá-la."
        )

    dsn = oracledb.makedsn(ORACLE_HOST, ORACLE_PORT, sid=ORACLE_SID)

    return oracledb.connect(
        user=ORACLE_USER,
        password=ORACLE_PASSWORD,
        dsn=dsn,
    )


def conectar_planilha():
    if not ARQUIVO_CREDENCIAIS.exists():
        raise FileNotFoundError(
            f"Arquivo de credenciais não encontrado:\n{ARQUIVO_CREDENCIAIS}"
        )

    credenciais = Credentials.from_service_account_file(
        str(ARQUIVO_CREDENCIAIS),
        scopes=[
            "https://www.googleapis.com/auth/spreadsheets",
            "https://www.googleapis.com/auth/drive",
        ],
    )

    planilha = gspread.authorize(credenciais).open_by_key(PLANILHA_ID)

    try:
        return planilha.worksheet(NOME_ABA)
    except gspread.WorksheetNotFound:
        raise RuntimeError(f"A aba '{NOME_ABA}' não foi encontrada.")


# ============================================================
# CONSULTA DOS VENCIMENTOS
# ============================================================

def montar_sql(quantidade_notas):
    """
    Caminho direto pela NF (o pedido nao entra na consulta):
        NFE (CML_MOVIMENTO) -> FIN_ORIGEMFAR -> FIN_PARCELAREC (DT_VCTO)
    """
    marcadores = ", ".join(f":n{i}" for i in range(quantidade_notas))

    return f"""
        SELECT DISTINCT
            P.DT_VCTO AS DATA_VENCIMENTO

        FROM WONDER.CML_MOVIMENTO N

        INNER JOIN WONDER.FIN_ORIGEMFAR F
            ON F.ID_TRANSACAO = N.ID_TRANSACAO

        INNER JOIN WONDER.FIN_PARCELAREC P
            ON P.ID_DOCUMENTO = F.ID_DOCUMENTO

        WHERE N.NR_DOCTO IN ({marcadores})
          AND N.ESPECIE_DOCTO = 'NFE'
          AND N.OPER_ESTOQUE = 'VE'
          AND P.DT_VCTO IS NOT NULL

        ORDER BY P.DT_VCTO
    """


def buscar_vencimentos_por_nf(cursor, notas):
    """Retorna a lista de datas (DD/MM/AAAA), sem repeticoes, em ordem."""
    parametros = {f"n{i}": str(n) for i, n in enumerate(notas)}

    cursor.execute(montar_sql(len(notas)), parametros)

    datas = []

    for registro in cursor.fetchall():
        if registro[0] is None:
            continue

        data = formatar_data(registro[0])

        if data not in datas:
            datas.append(data)

    return datas


# ============================================================
# PLANILHA
# ============================================================

def linhas_para_preencher(dados):
    """Pedidos com NF, sem data na coluna H e que nao estao 'Gerado'."""
    alvos = []

    for numero_linha, linha in enumerate(dados[1:], start=2):
        linha = list(linha) + [""] * max(0, 8 - len(linha))

        pedido = str(linha[0]).strip()

        if not pedido:
            continue

        if normalizar(linha[3]) in (
            normalizar(STATUS_IGNORADO),
            normalizar("Bonificação"),
            normalizar("Troca"),
            normalizar("Amostra"),
            normalizar("Cancelada"),
            normalizar("ERRO"),
        ):
            continue

        if str(linha[INDICE_VENCIMENTO]).strip():
            continue

        notas = re.findall(r"\d+", str(linha[1]))

        if not notas:
            print(f"Pedido {pedido}: sem Nota Fiscal — ignorado.")
            continue

        alvos.append((numero_linha, pedido, notas))

    return alvos


def gravar_vencimentos(aba, resultados):
    """
    Grava so na coluna H, e so se a linha continuar a mesma e a celula
    continuar vazia (confere de novo antes de gravar).
    """
    dados = aba.get_all_values()
    atualizacoes = []

    for numero_linha, pedido, texto in resultados:
        linha = (
            list(dados[numero_linha - 1])
            if len(dados) >= numero_linha
            else []
        )
        linha += [""] * max(0, 8 - len(linha))

        if str(linha[0]).strip() != pedido:
            print(f"Pedido {pedido}: linha alterada. Não gravado.")
            continue

        if str(linha[INDICE_VENCIMENTO]).strip():
            print(f"Pedido {pedido}: coluna H já preenchida. Não gravado.")
            continue

        atualizacoes.append({
            "range": f"{COLUNA_VENCIMENTO}{numero_linha}",
            "values": [[texto]],
        })

    if not atualizacoes:
        print("Nenhuma célula para gravar.")
        return 0

    aba.batch_update(atualizacoes, value_input_option="USER_ENTERED")
    return len(atualizacoes)


def processar_planilha(simular=False):
    print("\nConectando ao Google Sheets...")
    aba = conectar_planilha()

    dados = aba.get_all_values()
    alvos = linhas_para_preencher(dados)

    if not alvos:
        print("Nenhuma linha com a coluna H vazia para preencher.")
        return

    print(f"Linhas para consultar: {len(alvos)}\n")

    conexao = conectar_oracle()
    cursor = conexao.cursor()

    resultados = []
    pendentes = 0
    erros = 0

    try:
        for numero_linha, pedido, notas in alvos:
            try:
                datas = buscar_vencimentos_por_nf(cursor, notas)
            except Exception:
                logger.exception(
                    "Falha ao buscar vencimentos do pedido %s", pedido
                )
                erros += 1
                print(f"Pedido {pedido}: falha na consulta.")
                continue

            if not datas:
                pendentes += 1
                print(
                    f"Pedido {pedido} (NF {', '.join(notas)}): "
                    "nenhum vencimento encontrado."
                )
                continue

            texto = SEPARADOR_DATAS.join(datas)
            resultados.append((numero_linha, pedido, texto))
            print(f"Pedido {pedido} (NF {', '.join(notas)}): {texto}")
    finally:
        cursor.close()
        conexao.close()

    gravadas = 0

    if resultados and not simular:
        gravadas = gravar_vencimentos(aba, resultados)
    elif simular:
        print("\nMODO SIMULAÇÃO: nada foi gravado na planilha.")

    print("\n" + "=" * 55)
    print("PROCESSAMENTO CONCLUÍDO")
    print("=" * 55)
    print(f"Vencimentos encontrados: {len(resultados)}")
    print(f"Células gravadas: {gravadas}")
    print(f"Sem vencimento: {pendentes}")
    print(f"Falhas: {erros}")

    if any(SEPARADOR_DATAS in texto for _, _, texto in resultados):
        print(
            "\nATENÇÃO: há notas com MAIS DE UMA data de vencimento na "
            "mesma célula (NF com várias parcelas). O main.py ignora essas "
            "NFs; use o main_parcelas.py para elas."
        )

    print("=" * 55)


def testar_nf(nota):
    conexao = conectar_oracle()
    cursor = conexao.cursor()

    try:
        datas = buscar_vencimentos_por_nf(cursor, [nota])
    finally:
        cursor.close()
        conexao.close()

    if datas:
        print("\nDatas de vencimento encontradas:")
        print(SEPARADOR_DATAS.join(datas))
    else:
        print("Nenhuma data de vencimento encontrada.")


# ============================================================
# EXECUCAO
# ============================================================

def main():
    analisador = argparse.ArgumentParser()
    analisador.add_argument("--simular", action="store_true")
    analisador.add_argument("--nf")
    argumentos = analisador.parse_args()

    print("=" * 55)
    print("DATA DE VENCIMENTO - COLUNA H DA PLANILHA")
    print("=" * 55)

    try:
        if argumentos.nf:
            testar_nf(argumentos.nf)
        else:
            processar_planilha(simular=argumentos.simular)

    except Exception as erro:
        logger.exception("Erro inesperado no data_emiss.py")
        print(f"\nNão foi possível concluir: {erro}")


if __name__ == "__main__":
    main()
