# -*- coding: utf-8 -*-
"""
diagnostico_venc.py - descobre onde a cadeia NF -> parcelas quebra.

Uso:  python diagnostico_venc.py                 (usa NF 562008 / pedido 562460)
      python diagnostico_venc.py 562008 562460   (NF e pedido)

Grava o resultado em diagnostico_venc.txt (na mesma pasta). Somente leitura.
"""
import os
import sys
from datetime import date, datetime
from pathlib import Path

import oracledb

NF = sys.argv[1] if len(sys.argv) > 1 else "562008"
PEDIDO = sys.argv[2] if len(sys.argv) > 2 else "562460"

try:
    oracledb.defaults.fetch_lobs = False
except Exception:
    pass

saida = []


def p(t=""):
    print(t)
    saida.append(str(t))


def fmt(v):
    if v is None:
        return "NULL"
    if isinstance(v, datetime):
        return v.strftime("%d/%m/%Y %H:%M:%S")
    if isinstance(v, date):
        return v.strftime("%d/%m/%Y")
    if isinstance(v, (bytes, bytearray)):
        return f"<{len(v)} bytes>"
    return str(v).replace("\n", " ")[:120]


def rodar(cur, titulo, sql, params=None, vertical=False):
    p("")
    p("=" * 70)
    p(titulo)
    p("=" * 70)
    try:
        cur.execute(sql, params or {})
        cols = [c[0] for c in cur.description]
        linhas = cur.fetchmany(10)
    except Exception as e:
        p(f"ERRO: {e}")
        return []
    if not linhas:
        p("(nenhuma linha)")
        return []
    for i, l in enumerate(linhas, 1):
        if vertical:
            p(f"--- registro {i} ---")
            for c, v in zip(cols, l):
                p(f"{c:<30} = {fmt(v)}")
        else:
            p(" | ".join(f"{c}={fmt(v)}" for c, v in zip(cols, l)))
    p(f"({len(linhas)} linha(s) mostradas, max 10)")
    return linhas


senha = os.getenv("ORACLE_PASSWORD", "")
if not senha:
    p("ORACLE_PASSWORD nao encontrada.")
    sys.exit(1)

con = oracledb.connect(
    user="CONSULTA",
    password=senha,
    dsn=oracledb.makedsn("192.168.10.200", 1521, sid="ORCL"),
)
cur = con.cursor()

p(f"NF = {NF} | PEDIDO = {PEDIDO}")

rodar(cur, "1) CML_MOVIMENTO com NR_DOCTO = NF (qualquer especie)",
      "SELECT ID_TRANSACAO, NR_DOCTO, ESPECIE_DOCTO, OPER_ESTOQUE, W_DT_TRANSACAO "
      "FROM WONDER.CML_MOVIMENTO WHERE NR_DOCTO = :n", {"n": NF})

rodar(cur, "2) CML_MOVIMENTO com NR_DOCTO = PEDIDO (qualquer especie)",
      "SELECT ID_TRANSACAO, NR_DOCTO, ESPECIE_DOCTO, OPER_ESTOQUE, W_DT_TRANSACAO "
      "FROM WONDER.CML_MOVIMENTO WHERE NR_DOCTO = :n", {"n": PEDIDO})

rodar(cur, "3) FIN_ORIGEMFAR ligada a ID_TRANSACAO da NF (todas as colunas)",
      "SELECT F.* FROM WONDER.FIN_ORIGEMFAR F WHERE F.ID_TRANSACAO IN "
      "(SELECT ID_TRANSACAO FROM WONDER.CML_MOVIMENTO WHERE NR_DOCTO = :n)",
      {"n": NF}, vertical=True)

rodar(cur, "4) FIN_PARCELAREC pelo ID_DOCUMENTO da FIN_ORIGEMFAR da NF",
      "SELECT P.* FROM WONDER.FIN_PARCELAREC P WHERE P.ID_DOCUMENTO IN "
      "(SELECT F.ID_DOCUMENTO FROM WONDER.FIN_ORIGEMFAR F WHERE F.ID_TRANSACAO IN "
      "(SELECT ID_TRANSACAO FROM WONDER.CML_MOVIMENTO WHERE NR_DOCTO = :n))",
      {"n": NF}, vertical=True)

rodar(cur, "5) CML_MOVITENS_ORIGENS da NF (para ver o que ID_ORIGEM aponta)",
      "SELECT O.* FROM WONDER.CML_MOVITENS_ORIGENS O WHERE O.ID_TRANSACAO IN "
      "(SELECT ID_TRANSACAO FROM WONDER.CML_MOVIMENTO WHERE NR_DOCTO = :n "
      "AND ESPECIE_DOCTO = 'NFE')",
      {"n": NF}, vertical=True)

p("")
p("Envie o conteudo de diagnostico_venc.txt.")

cur.close()
con.close()

try:
    Path(__file__).resolve().parent.joinpath("diagnostico_venc.txt").write_text(
        "\n".join(saida), encoding="utf-8")
    print("\nGravado em diagnostico_venc.txt")
except Exception as e:
    print(f"Nao foi possivel gravar: {e}")
