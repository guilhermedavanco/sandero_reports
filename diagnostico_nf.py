# -*- coding: utf-8 -*-
"""
Diagnostico: por que o NF.py nao acha a NF de um pedido?
Uso:  python diagnostico_nf.py 562812 562946
      (1o numero = pedido, 2o = NF que o Probus mostra)
Mostra a NF e como ela esta ligada ao pedido no Oracle.
"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import NF

pedido = sys.argv[1] if len(sys.argv) > 1 else "562812"
nf = sys.argv[2] if len(sys.argv) > 2 else "562946"

con = NF.conectar_oracle()
cur = con.cursor()

print("\n== 1) Movimentos com NR_DOCTO = pedido ou NF ==")
cur.execute("""
    SELECT ID_TRANSACAO, ESPECIE_DOCTO, NR_DOCTO, OPER_ESTOQUE,
           NVL(CANCELADO,'N'), NOME, VL_DOCTO
    FROM WONDER.CML_MOVIMENTO
    WHERE NR_DOCTO IN (:a, :b)
    ORDER BY ESPECIE_DOCTO, NR_DOCTO""", a=pedido, b=nf)
movs = cur.fetchall()
for r in movs:
    print(r)

print("\n== 2) Origens de cada movimento da NF ==")
for r in movs:
    if str(r[2]) != str(nf):
        continue
    cur.execute("""
        SELECT o.ID_TRANSACAO, o.TABELA_ORIGEM, o.TP_ORIGEM, o.ID_ORIGEM,
               ip.ID_TRANSACAO AS ID_PEDIDO
        FROM WONDER.CML_MOVITENS_ORIGENS o
        LEFT JOIN WONDER.CML_MOVITENS ip ON ip.W_ID = o.ID_ORIGEM
        WHERE o.ID_TRANSACAO = :t""", t=r[0])
    for x in cur.fetchall():
        print(x)

print("\n(Compare ID_PEDIDO acima com o ID_TRANSACAO do pedido no item 1.)")
cur.close(); con.close()
