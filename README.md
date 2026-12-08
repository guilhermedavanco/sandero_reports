# Boletos — automação de faturamento (Probus)

Automação em Python que prepara e emite boletos no **Probus** (ERP), usando a planilha Google **"IDs Faturamento"** como controle e o Oracle/WONDER como fonte das notas fiscais, vencimentos e valores.

Pasta do projeto: `C:\Vs_Code\Fat_Bolet\Boletos`

---

## Visão geral do fluxo

```
Planilha (aba Boletos)
   │  Pedido  ──NF.py──►  Nota Fiscal (col. B)
   │  NF      ──data_emiss.py──►  Data de Vencimento (col. H)
   ▼
 À Emitir ──main.py / main_B.py──► Em Espera ──emissao_boletos.py──► Emitido
 Adiar Prazo ──main_parcelas.py / main_parcelasB.py──► Em Espera
```

| Status | Significado | Quem muda |
|---|---|---|
| **À Emitir** | Pedido novo, ainda sem alteração de parcelas no Probus | (manual / planilha) |
| **Adiar Prazo** | NF com várias parcelas/datas a serem alteradas uma a uma | (manual) |
| **Em Espera** | Parcelas já alteradas, aguardando emissão do boleto | `main*`, `main_parcelas*` |
| **Emitido** | Boleto emitido | `emissao_boletos.py` |

---

## Arquivos

| Arquivo | Função |
|---|---|
| `NF.py` | Busca a Nota Fiscal de cada pedido e preenche a coluna B. |
| `data_emiss.py` | Busca os vencimentos da NF no Oracle e preenche a coluna H (várias datas separadas por `; `). Roda no início de qualquer main. |
| `main.py` | Alteração de Parcelas em Lote, tipo de cobrança **BS**. |
| `main_B.py` | Igual ao `main.py`, tipo de cobrança **B**. |
| `main_parcelas.py` | Só linhas **Adiar Prazo** (cobrança BS): uma NF por execução, uma parcela por vez. |
| `main_parcelasB.py` | Igual ao `main_parcelas.py`, cobrança **B**. |
| `Emissão_Bol\emissao_boletos.py` | Emissão de Boletos no Probus, nota por nota. |
| `Valor\Valor_NF_Planilhas.py` | Copia pedido/NF da aba Boletos e preenche o valor das NFs na aba Bancos Financeiro. |
| `telas.py` | Janelas de aviso: "Processo finalizado" e de erro. |
| `diagnostico_venc.py` | Diagnóstico somente leitura da consulta de vencimentos. |

Arquivos de apoio: `credenciais-google.json` (conta de serviço), `erros_internos.log`, `diagnostico_*.txt` (gerados quando algo não é reconhecido na tela).

---

## Requisitos

- Windows, Python 3.14, Probus aberto e logado.
- Pacotes: `pywinauto`, `pyautogui`, `gspread`, `google-auth`, `oracledb`.
- `credenciais-google.json` na pasta do projeto, com a conta de serviço compartilhada na planilha.
- Variável de ambiente **`ORACLE_PASSWORD`** (usuário `CONSULTA`). Depois de criá-la, feche e reabra o VS Code/terminal.
- Acesso ao Oracle (`192.168.10.200:1521`, SID `ORCL`).

---

## A planilha

Planilha **IDs Faturamento** (`1pe2ATHztAhnAnJBSx3qUbCWNaFtMvhK8n_pySKHfeWk`).

### Aba `Boletos`

| Col. | Campo |
|---|---|
| A | ID do pedido |
| B | Nota Fiscal (várias separadas por vírgula) |
| C | Data |
| D | Status |
| E | Banco |
| F | Conta Interna |
| G | Portador |
| H | Data de Vencimento (`dd/mm/aaaa`; várias separadas por `; `) |
| I | Dias de Prorrogação |
| J | Data Final (fórmula; datas já prorrogadas, separadas por `; `) |
| K | Observações |

Para cada linha é preciso escolher o **Banco** (coluna E); Conta Interna e Portador acompanham o banco.

### Aba `Bancos Financeiro`

A (pedido), B (NF), C Data, D Razão, **E Valor**, F Bancos, G Conta Interna, H Portador. As colunas A, B e E são preenchidas pelo `Valor_NF_Planilhas.py`.

---

## Como usar

Abra o Probus antes de rodar qualquer script que mexa na tela e **não mexa no mouse/teclado** enquanto o robô trabalha. Rode a partir da pasta do projeto.

### 1. Alterar parcelas — linhas "À Emitir"
```
python main.py        # cobrança BS
python main_B.py      # cobrança B
```
1. Busca as NFs (`NF.py`) e os vencimentos (`data_emiss.py`).
2. Monta lotes por **Banco + Conta Interna + Portador + Vencimento** (máx. 10 NFs).
3. No Probus: Alteração de Parcelas em Lote → preenche → *Selecionar Todos* → OK → **Novos Dados** (Conta Interna, Tipo de Cobrança, Portador, Vencimento).
4. O **OK da tela Novos Dados é confirmado manualmente**. Depois da mensagem "Processamento concluído!" o robô a confirma e muda o status para **Em Espera**.

NFs com mais de uma data são ignoradas aqui: mude o status para **Adiar Prazo** e use o `main_parcelas`.

### 2. Adiar prazo — linhas "Adiar Prazo"
```
python main_parcelas.py       # cobrança BS
python main_parcelasB.py      # cobrança B
python main_parcelas.py --nf 562008   # uma NF específica
python main_parcelas.py --listar      # só lista a fila
```
Processa **uma NF por execução**, uma parcela por vez: Pesquisar → *Limpar Seleção* → duplo clique na primeira linha → OK → Novos Dados (Conta Interna, tipo de cobrança, Portador e a próxima data da coluna **Data Final**) → OK automático → confirma "Processamento concluído!" → Pesquisar de novo → próxima parcela. Ao final o status vira **Em Espera**.

### 3. Emitir boletos — linhas "Em Espera"
```
python "Emissão_Bol\emissao_boletos.py"
python "Emissão_Bol\emissao_boletos.py" --uma     # só a primeira nota (teste)
```
Nota por nota, em looping, até não restar nenhuma **Em Espera**:
1. Pega a próxima NF "Em Espera" com Conta Interna.
2. Preenche Conta Interna (duplo clique, limpa, digita) e Número (de) = Número (a) = a NF.
3. Pesquisar → `>>` e deixa o mouse sobre **Imprimir**. O clique em Imprimir é seu (a linha do clique no código está comentada).
4. Detecta a impressão e marca **Emitido**; segue para a próxima.

Se o clique não for detectado: Enter marca "Emitido", `n` pula a nota, `p` para. Linha com várias NFs só vira "Emitido" depois da última.

### 4. Valores das NFs
```
python Valor\Valor_NF_Planilhas.py --simular   # confere sem gravar
python Valor\Valor_NF_Planilhas.py
python Valor\Valor_NF_Planilhas.py --so-valores   # pula a cópia de A e B
python Valor\Valor_NF_Planilhas.py --forcar       # recalcula a coluna E já numérica
```
1. Copia pedido/NF da aba Boletos para as colunas A e B da aba Bancos Financeiro (pedidos novos; NF atualizada se mudou).
2. Preenche a coluna E com o valor da NF (`VL_DOCTO`, só NFE não cancelada). Com mais de uma NF na linha, **não soma**: uma delas está cancelada e vale só a NF válida. Se sobrar nenhuma ou mais de uma válida, a célula não é alterada e o terminal avisa.

---

## Avisos na tela

Os mains mostram uma janela ao final:
- **Processo finalizado: Alteração de Boletos** (`main`, `main_B`) ou **Alteração de Parcelas** (`main_parcelas*`), com a lista de ocorrências que não pararam o processo (lote ignorado, status não atualizado, etc.).
- Uma janela de **erro/cancelamento** quando o processo para, com o erro e o local no código.

---

## Consultas Oracle (WONDER)

Vencimentos: `CML_MOVIMENTO` (NFE, `OPER_ESTOQUE='VE'`, `NR_DOCTO` = NF) → `FIN_ORIGEMFAR` (`ID_TRANSACAO`) → `FIN_PARCELAREC` (`ID_DOCUMENTO`, `DT_VCTO`).
Valores: `CML_MOVIMENTO.VL_DOCTO` da NFE não cancelada (`CANCELADO`).

---

## Observações importantes

- O robô se orienta por **proporções da janela do Probus** e pela escala do Windows (DPI), então funciona em resoluções diferentes, mas a janela do Probus deve estar em **tamanho normal** (o robô tenta restaurar).
- Se a mensagem "Processamento concluído!" não for reconhecida, é gravado `diagnostico_mensagem.txt` / `diagnostico_parcelas.txt` (`...B.txt`) — envie-o para ajuste.
- Se uma NF-intrusa de outro lote cair no intervalo de um lote do `main`, o robô avisa e pergunta antes de continuar.
- Linhas "Emitido" não têm o vencimento preenchido pelo `data_emiss.py`.

## Pendências / a validar na tela real
- Duplo clique nas linhas de parcela, detecção da mensagem de conclusão e limpeza dos campos na emissão ainda precisam ser validados no Probus.
- A detecção de "Emitido" é heurística (marca quando as janelas de impressão fecham, mesmo que a impressão tenha sido cancelada).
- Ligar o clique automático em **Imprimir** (hoje só posiciona o mouse).
