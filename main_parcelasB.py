# -*- coding: utf-8 -*-
"""
main_parcelasB.py - NFs com MAIS DE UMA data de vencimento (varias parcelas).

O main_B.py ignora essas NFs (a tela Novos Dados recebe uma data so). Este
script trata SOMENTE elas, UMA NF POR EXECUCAO, uma PARCELA por vez.

Uso:
    python main_parcelasB.py             -> mostra as NFs e processa a 1a da fila
    python main_parcelasB.py --nf 562008 -> processa uma NF especifica
    python main_parcelasB.py --listar    -> so lista, nao processa nenhuma

Fluxo (igual ao main_B.py ate o Pesquisar):
  1. Alteracao de Parcelas em Lote: Documento de/a = a NF, Tipo de
     Cobranca Selecionar > B, Pesquisar.
  2. O Probus ja lista as parcelas ordenadas pelo Vencimento (o script
     NAO clica no cabecalho; so confere a ordem quando o UIA permite).
  3. Para cada parcela, na ordem da lista:
       Limpar Selecao -> duplo clique na parcela -> OK (SEM
       "Selecionar Todos") -> Novos Dados: Conta Interna, Tipo
       Cobranca (EB), Portador e Vencimento = a data da parcela, vinda da
       coluna "Data Final" da planilha (datas separadas por ";", a 1a
       data vai para a 1a parcela).
  4. O script clica no OK da Novos Dados (CLICAR_OK_NOVOS_DADOS), confirma
     a mensagem "Processamento concluido!", clica em Pesquisar de novo
     (o Probus esvazia a lista) e repete com a parcela seguinte e a
     proxima data, ate acabar.

Ao terminar todas as parcelas da NF, o Status da linha passa de
"Adiar Prazo" para "Em Espera".
"""

import argparse
import ctypes
import re
from pathlib import Path
from datetime import datetime

import telas

import main_B as base


# ============================================================
# CONFIGURACOES DA GRADE DE PARCELAS
# (proporcoes da janela Alteracao de Parcelas em Lote em tamanho normal;
# usadas quando o UIA nao expoe a grade)
# ============================================================

PROPORCAO_Y_CABECALHO_GRADE = 0.640
PROPORCAO_X_CHECK_GRADE = 0.018
# Duplo clique na PARCELA: em cima do texto da linha (coluna Numero), nunca
# no checkbox (2 cliques no checkbox marcariam e desmarcariam).
PROPORCAO_X_TEXTO_LINHA = 0.123
INTERVALO_DUPLO_CLIQUE = 0.15
PROPORCAO_Y_PRIMEIRA_LINHA = 0.669
PROPORCAO_PASSO_LINHA = 0.030
PROPORCAO_X_BOTAO_LIMPAR_SELECAO = 0.240
MAXIMO_LINHAS_VISIVEIS = 7

# A lista deve estar em ordem CRESCENTE de vencimento (a data mais proxima
# primeiro). Se o Probus expuser os valores da grade, o script confere e
# cancela se a ordem estiver outra (nao clica em nada para ordenar).
CONFERIR_ORDEM_DA_GRADE = True

# True = para logo depois de preencher a Novos Dados da PRIMEIRA parcela
# (nao confirma e nao segue para as outras). False = processa todas.
PARAR_APOS_PREENCHER_DATA = False

# True = o script clica no OK da tela Novos Dados (finaliza a parcela) e
# segue sozinho para a proxima. False = voce confirma o OK na mao.
CLICAR_OK_NOVOS_DADOS = True

# True = pergunta "Enter = proxima parcela" entre as parcelas.
PERGUNTAR_ENTRE_PARCELAS = False

# Mensagem "Processamento concluído!" que o Probus mostra depois do OK da
# Novos Dados. O script clica no OK dela e pesquisa de novo (a lista de
# parcelas e esvaziada pelo Probus depois de cada alteracao).
TEXTO_MENSAGEM_PROCESSAMENTO = "processamento concluido"
TEMPO_ESPERA_MENSAGEM = 120   # segundos esperando a mensagem aparecer
TEMPO_DIAGNOSTICO_MENSAGEM = 15  # segundos ate gravar o diagnostico
ARQUIVO_DIAGNOSTICO = Path(__file__).resolve().parent / "diagnostico_parcelasB.txt"

# Status que este script processa (somente estes). Ao terminar, a linha
# passa para "Em Espera".
STATUS_BUSCADO = "Adiar Prazo"

# False: processa qualquer NF "Adiar Prazo" (inclusive de uma parcela so).
# True: so as que tem 2 ou mais datas diferentes na coluna H.
EXIGIR_VARIAS_DATAS = False

COLUNA_VENCIMENTO_PADRAO = 7   # H  - Data de Vencimento
COLUNA_DATA_FINAL_PADRAO = 9   # J  - Data Final


# ============================================================
# ETAPA 1 - ACHAR AS NFs COM VARIAS DATAS
# ============================================================

def separar_datas(texto):
    return [p.strip() for p in re.split(r"[;\n]+", str(texto or "")) if p.strip()]


def indice_coluna(cabecalho, nome, padrao):
    nome = base.normalizar(nome)
    normalizados = [base.normalizar(c) for c in cabecalho]
    return normalizados.index(nome) if nome in normalizados else padrao


def montar_fila(dados):
    """
    Uma entrada por NF com status "Adiar Prazo". As datas a aplicar nas
    parcelas vem da coluna Data Final (J), na ordem em que estao escritas
    (a 1a data vai para a 1a parcela); a coluna H deve ter o mesmo numero
    de datas.
    """
    fila = []

    if not dados:
        return fila

    i_venc = indice_coluna(dados[0], "Data de Vencimento", COLUNA_VENCIMENTO_PADRAO)
    i_final = indice_coluna(dados[0], "Data Final", COLUNA_DATA_FINAL_PADRAO)
    largura = max(8, i_venc + 1, i_final + 1)

    for numero_linha, linha in enumerate(dados[1:], start=2):
        linha = list(linha) + [""] * max(0, largura - len(linha))

        if base.normalizar(linha[3]) != base.normalizar(STATUS_BUSCADO):
            continue

        notas = re.findall(r"\d+", str(linha[1]))
        if not notas:
            continue

        partes_venc = separar_datas(linha[i_venc])

        if not partes_venc:
            print(
                f"Linha {numero_linha}: NF {', '.join(notas)} sem Data de "
                "Vencimento (coluna H) — ignorada."
            )
            continue

        datas_venc = [base.normalizar_data(p) for p in partes_venc]

        if None in datas_venc:
            print(
                f"Linha {numero_linha}: Data de Vencimento inválida "
                f"'{linha[i_venc]}' (coluna H) — ignorada."
            )
            continue

        if EXIGIR_VARIAS_DATAS and len(set(datas_venc)) < 2:
            continue

        partes_final = separar_datas(linha[i_final])
        datas_final = [base.normalizar_data(p) for p in partes_final]

        if not partes_final:
            print(
                f"Linha {numero_linha}: NF {', '.join(notas)} sem Data "
                "Final (coluna J) — ignorada."
            )
            continue

        if None in datas_final:
            print(
                f"Linha {numero_linha}: Data Final inválida "
                f"'{linha[i_final]}' (coluna J) — ignorada."
            )
            continue

        if len(datas_final) != len(datas_venc):
            print(
                f"Linha {numero_linha}: NF {', '.join(notas)} tem "
                f"{len(datas_venc)} vencimentos (coluna H) mas "
                f"{len(datas_final)} datas em Data Final (coluna J) — "
                "ignorada. Confira a planilha."
            )
            continue

        conta = base.somente_digitos(linha[5])
        portador = base.somente_digitos(linha[6])
        banco = str(linha[4]).strip()

        if not banco:
            print(
                f"Linha {numero_linha}: NF {', '.join(notas)} sem Banco "
                "(coluna E) — ignorada. Preencha o banco na aba "
                "Bancos Financeiro."
            )
            continue

        if not conta or not portador:
            print(
                f"Linha {numero_linha}: NF {', '.join(notas)} sem Conta "
                "Interna e/ou Portador — ignorada. Selecione o banco na "
                "coluna E."
            )
            continue

        for nota in notas:
            fila.append({
                "nota": nota,
                "linha": numero_linha,
                "pedido": str(linha[0]).strip(),
                "banco": banco,
                "conta_interna": conta,
                "portador": portador,
                "datas": datas_final,
                "notas_na_linha": len(notas),
            })

    fila.sort(key=lambda item: int(item["nota"]))
    return fila


def mostrar_fila(fila):
    print(f"\nNFs com status '{STATUS_BUSCADO}': {len(fila)}")

    for posicao, item in enumerate(fila, start=1):
        print(
            f"  {posicao}. NF {item['nota']} | pedido {item['pedido']} | "
            f"{item['banco'] or 'sem banco'} | Conta {item['conta_interna']} "
            f"| Portador {item['portador']} | "
            f"{len(item['datas'])} data(s) (Data Final): "
            f"{'; '.join(item['datas'])}"
        )


# ============================================================
# ETAPA 2 - GRADE DE PARCELAS (ordenar, limpar, marcar uma linha)
# ============================================================

def ponto_na_janela(janela, proporcao_x, proporcao_y):
    ret = janela.rectangle()
    largura = ret.right - ret.left
    altura = ret.bottom - ret.top

    if largura <= 0 or altura <= 0:
        raise RuntimeError("Não foi possível calcular a posição na janela.")

    x = int(ret.left + largura * proporcao_x)
    y = int(ret.top + altura * proporcao_y)

    if not (ret.left < x < ret.right and ret.top < y < ret.bottom):
        raise RuntimeError(
            "Posição calculada fora da janela. Deixe a tela Alteração de "
            "Parcelas em Lote em tamanho normal (não maximizada)."
        )

    return x, y


def ler_vencimentos_da_grade(janela):
    """
    Datas da coluna Vencimento da grade, de cima para baixo. Retorna None
    se o Probus nao expuser os valores da grade pelo UIA.
    """
    ret = janela.rectangle()
    y_cabecalho = ret.top + (ret.bottom - ret.top) * PROPORCAO_Y_CABECALHO_GRADE
    achados = []

    try:
        for controle in janela.descendants():
            try:
                nome = base.obter_nome_controle(controle).strip()

                if not re.fullmatch(r"\d{2}/\d{2}/\d{4}", nome):
                    continue

                r = controle.rectangle()

                if r.top > y_cabecalho:
                    achados.append((r.left, r.top, nome))
            except Exception:
                continue
    except Exception:
        return None

    if not achados:
        return None

    colunas = {}
    for esquerda, topo, nome in achados:
        colunas.setdefault(round(esquerda / 8), []).append((topo, nome))

    # Emissao e Vencimento: Vencimento e a coluna mais a direita.
    if len(colunas) < 2:
        return None

    ultima = colunas[max(colunas)]
    return [nome for _, nome in sorted(ultima)]


def conferir_ordem_crescente(janela):
    if not CONFERIR_ORDEM_DA_GRADE:
        return

    datas = ler_vencimentos_da_grade(janela)

    if not datas:
        print(
            "Não foi possível conferir a ordem da lista pelo UIA. "
            "Confira na tela: datas de vencimento crescentes."
        )
        return

    convertidas = [datetime.strptime(d, "%d/%m/%Y") for d in datas]

    if convertidas != sorted(convertidas):
        raise base.AutomacaoCancelada(
            "A lista de parcelas não ficou em ordem crescente de "
            f"vencimento ({'; '.join(datas)}). Nada foi selecionado."
        )

    print(f"Ordem conferida: {'; '.join(datas)}")


def limpar_selecao(janela):
    base.clicar_botao_base(
        janela,
        "Limpar Seleção",
        PROPORCAO_X_BOTAO_LIMPAR_SELECAO,
        "Limpar Seleção",
    )
    base.time.sleep(0.5)


def marcar_linha(janela, numero_linha, total_linhas):
    """
    Seleciona a parcela da linha (1 = primeira da lista) com DOIS CLIQUES
    (duplo clique) em cima do texto da linha.
    """
    if numero_linha > MAXIMO_LINHAS_VISIVEIS:
        raise base.AutomacaoCancelada(
            f"A parcela {numero_linha} fica abaixo das "
            f"{MAXIMO_LINHAS_VISIVEIS} linhas visíveis da grade."
        )

    base.restaurar_e_focar(janela)
    ret = janela.rectangle()
    y_cabecalho = ret.top + (ret.bottom - ret.top) * PROPORCAO_Y_CABECALHO_GRADE

    # Altura (y) da linha: pelos checkboxes do UIA (se expostos) ou pela
    # proporcao da janela.
    caixas = []

    try:
        for controle in janela.descendants():
            try:
                tipo = base.normalizar(base.obter_tipo_controle(controle))
                control_type = base.obter_control_type(controle)

                if "checkbox" not in (tipo, control_type):
                    continue

                if not base.controle_visivel_habilitado(controle):
                    continue

                if controle.rectangle().top > y_cabecalho:
                    caixas.append(controle)
            except Exception:
                continue
    except Exception:
        caixas = []

    caixas.sort(key=lambda c: c.rectangle().top)

    x, y_proporcao = ponto_na_janela(
        janela,
        PROPORCAO_X_TEXTO_LINHA,
        PROPORCAO_Y_PRIMEIRA_LINHA
        + PROPORCAO_PASSO_LINHA * (numero_linha - 1),
    )

    if len(caixas) == total_linhas and len(caixas) >= numero_linha:
        y = int(base.obter_centro(caixas[numero_linha - 1].rectangle())[1])
        origem = "UIA"
    else:
        y = y_proporcao
        origem = "proporção"

    base.pyautogui.moveTo(x, y, duration=0.3)
    base.pyautogui.doubleClick(x=x, y=y, interval=INTERVALO_DUPLO_CLIQUE)
    print(
        f"Parcela da linha {numero_linha}: duplo clique em ({x}, {y}) "
        f"({origem})."
    )
    base.time.sleep(0.8)


def novos_dados_ja_aberto():
    return bool(
        base.Desktop(backend="uia").windows(
            title_re=base.TITULO_NOVOS_DADOS
        )
    )


def confirmar_ok_novos_dados(janela_novos_dados):
    """Clica no OK da tela Novos Dados (finaliza a parcela)."""
    x, y = base.posicionar_mouse_ok_novos_dados(janela_novos_dados)
    base.time.sleep(0.4)
    print("Clicando em OK (Novos Dados)...")
    base.pyautogui.click(x, y)
    base.time.sleep(1)


def e_janela_pequena(janela):
    """Mensagem/dialogo (nao a janela principal do Probus)."""
    ret = janela.rectangle()
    escala = base.escala_dpi(janela)
    largura = ret.right - ret.left
    altura = ret.bottom - ret.top

    return 0 < largura <= 700 * escala and 0 < altura <= 400 * escala


def candidatas_mensagem():
    """Janelas pequenas de titulo 'Probus' (a caixa de mensagem)."""
    candidatas = []

    try:
        janelas = base.Desktop(backend="uia").windows()
    except Exception:
        return candidatas

    for janela in janelas:
        try:
            if base.normalizar(janela.window_text()) != "probus":
                continue

            if e_janela_pequena(janela):
                candidatas.append(janela)
        except Exception:
            continue

    return candidatas


def textos_da_janela(janela):
    textos = []

    try:
        for controle in janela.descendants():
            try:
                nome = base.obter_nome_controle(controle).strip()

                if nome:
                    textos.append(nome)
            except Exception:
                continue
    except Exception:
        pass

    return textos


def localizar_mensagem_processamento():
    """
    Retorna (janela, achou_pelo_texto) ou None. Se o Probus nao expuser o
    texto da mensagem pelo UIA, retorna a caixa 'Probus' pequena mesmo
    assim (achou_pelo_texto=False).
    """
    candidatas = candidatas_mensagem()

    for janela in candidatas:
        for texto in textos_da_janela(janela):
            if TEXTO_MENSAGEM_PROCESSAMENTO in base.normalizar(texto):
                return janela, True

    if candidatas:
        return candidatas[0], False

    return None


def primeiro_plano_e_mensagem_probus():
    """
    Alternativa sem UIA: a janela em primeiro plano e uma caixa pequena
    de titulo 'Probus' (a mensagem abre com o foco no botao OK).
    """
    try:
        from ctypes import wintypes

        user32 = ctypes.windll.user32
        user32.GetForegroundWindow.restype = wintypes.HWND
        hwnd = user32.GetForegroundWindow()

        titulo = ctypes.create_unicode_buffer(256)
        user32.GetWindowTextW(hwnd, titulo, 256)

        retangulo = wintypes.RECT()
        user32.GetWindowRect(hwnd, ctypes.byref(retangulo))

        largura = retangulo.right - retangulo.left
        altura = retangulo.bottom - retangulo.top
        escala = base.escala_dpi(JanelaPorHandle(hwnd))

        return (
            base.normalizar(titulo.value) == "probus"
            and 0 < largura <= 700 * escala
            and 0 < altura <= 400 * escala
        )
    except Exception:
        return False


class JanelaPorHandle:
    """Objeto minimo com .handle para base.escala_dpi."""

    def __init__(self, handle):
        self.handle = handle


def gravar_diagnostico_janelas():
    """Lista as janelas abertas (para descobrir como achar a mensagem)."""
    linhas = ["Janelas de nivel superior visiveis:"]

    try:
        for janela in base.Desktop(backend="uia").windows():
            try:
                ret = janela.rectangle()
                linhas.append(
                    f"- titulo={janela.window_text()!r} "
                    f"classe={janela.class_name()!r} "
                    f"tamanho={ret.right - ret.left}x{ret.bottom - ret.top}"
                )

                if e_janela_pequena(janela):
                    for texto in textos_da_janela(janela)[:20]:
                        linhas.append(f"      texto: {texto!r}")
            except Exception as erro:
                linhas.append(f"- (erro ao ler janela: {erro})")
    except Exception as erro:
        linhas.append(f"Erro ao listar janelas: {erro}")

    try:
        ARQUIVO_DIAGNOSTICO.write_text("\n".join(linhas), encoding="utf-8")
        print(f"Diagnóstico das janelas gravado em: {ARQUIVO_DIAGNOSTICO}")
    except Exception as erro:
        print(f"Não foi possível gravar o diagnóstico: {erro}")


def confirmar_mensagem(janela_mensagem):
    """Clica no OK da mensagem (ou Enter, que e o botao padrao)."""
    base.restaurar_e_focar(janela_mensagem)
    botoes = []

    try:
        for controle in janela_mensagem.descendants():
            try:
                nome = base.normalizar(
                    base.obter_nome_controle(controle).replace("&", "")
                )
                tipo = base.normalizar(base.obter_tipo_controle(controle))

                if nome == "ok" and (
                    tipo == "button"
                    or base.obter_control_type(controle) == "button"
                ):
                    botoes.append(controle)
            except Exception:
                continue
    except Exception:
        pass

    if len(botoes) == 1:
        botoes[0].click_input()
        print("Mensagem 'Processamento concluído!': OK clicado (UIA).")
    else:
        base.pyautogui.press("enter")
        print("Mensagem 'Processamento concluído!': Enter enviado.")

    base.time.sleep(0.8)


def aguardar_mensagem_processamento():
    """
    Espera a mensagem 'Processamento concluído!' (aparece depois do OK da
    Novos Dados) e confirma. Retorna True se confirmou.
    """
    print("\nAguardando a mensagem 'Processamento concluído!'...")
    inicio = base.time.time()
    limite = inicio + TEMPO_ESPERA_MENSAGEM
    vistas_sem_texto = 0
    vistas_primeiro_plano = 0
    diagnostico_gravado = False

    while base.time.time() < limite:
        achado = localizar_mensagem_processamento()

        if achado is not None:
            janela, pelo_texto = achado

            # Sem o texto, so confirma se a caixa ficar na tela por
            # alguns instantes (evita agir numa janela passageira).
            if pelo_texto:
                confirmar_mensagem(janela)
                return True

            vistas_sem_texto += 1

            if vistas_sem_texto >= 3:
                print("Caixa 'Probus' encontrada (texto não exposto pelo UIA).")
                confirmar_mensagem(janela)
                return True
        else:
            vistas_sem_texto = 0

            if primeiro_plano_e_mensagem_probus():
                vistas_primeiro_plano += 1

                if vistas_primeiro_plano >= 3:
                    print("Caixa 'Probus' em primeiro plano: enviando Enter.")
                    base.pyautogui.press("enter")
                    base.time.sleep(0.8)
                    return True
            else:
                vistas_primeiro_plano = 0

        # Novos Dados fechou e a mensagem nao apareceu: segue.
        if not novos_dados_ja_aberto():
            print("Novos Dados fechou sem a mensagem de processamento.")
            return False

        if (
            not diagnostico_gravado
            and base.time.time() - inicio >= TEMPO_DIAGNOSTICO_MENSAGEM
        ):
            print(
                "A mensagem ainda não foi reconhecida. "
                "Gravando diagnóstico das janelas..."
            )
            gravar_diagnostico_janelas()
            diagnostico_gravado = True

        base.time.sleep(0.5)

    raise base.AutomacaoCancelada(
        "A mensagem 'Processamento concluído!' não apareceu em "
        f"{TEMPO_ESPERA_MENSAGEM} segundos. Parcelas seguintes NÃO "
        "foram processadas."
    )


def janela_lote_aberta():
    return bool(
        base.Desktop(backend="uia").windows(
            title_re=base.TITULO_TELA_BOLETOS
        )
    )


# ============================================================
# ETAPA 3 - PROCESSAR UMA NF (UMA PARCELA POR VEZ)
# ============================================================

def ler_quantidade(janela):
    """
    Titulos encontrados (rodape). Se o rodape nao puder ser lido, mas a
    grade estiver vazia, retorna 0; senao None.
    """
    quantidade = base.ler_titulos_encontrados(janela)

    if quantidade is None and base.grade_sem_dados(janela):
        return 0

    return quantidade


def pesquisar_parcelas(janela_probus, item):
    """Mesmo processo do main_B.py ate o Pesquisar. Retorna (janela, qtd)."""
    janela_boletos = base.abrir_alteracao_boletos(janela_probus)
    base.garantir_tamanho_normal(janela_boletos)

    # Documento inicial/final = a propria NF.
    base.posicionar_mouse_documento(janela_boletos, [item["nota"]])

    # Tipo de Cobranca > Selecionar (8o RadioButton).
    radio_selecionar = base.localizar_radio_selecionar_cobranca(janela_boletos)

    base.restaurar_e_focar(janela_boletos)
    print("\nSelecionando Tipo de Cobrança > Selecionar...")

    try:
        radio_selecionar.click_input()
        base.time.sleep(0.8)
    except Exception as erro:
        raise RuntimeError(
            "Não foi possível selecionar o oitavo RadioButton "
            f"de Tipo de Cobrança: {erro}"
        )

    # Digita B e pesquisa.
    campo_cobranca = base.localizar_campo_tipo_cobranca(
        janela_boletos, radio_selecionar
    )
    base.preencher_tipo_cobranca(janela_boletos, campo_cobranca)
    base.clicar_pesquisar(janela_boletos)

    return janela_boletos, ler_quantidade(janela_boletos)


def marcar_em_espera(linhas):
    """Depois das parcelas alteradas, a linha volta de "Adiar Prazo" para "Em Espera"."""
    try:
        base.marcar_status(linhas, base.STATUS_EM_ESPERA, STATUS_BUSCADO)
    except Exception as erro:
        print(f"Não foi possível atualizar o status na planilha: {erro}")
        telas.registrar_problema(
            f"Status não atualizado para '{base.STATUS_EM_ESPERA}' nas linhas "
            f"{', '.join(str(n) for n in linhas)} da planilha: {erro}"
        )
        print(
            f"Troque manualmente para '{base.STATUS_EM_ESPERA}' as linhas: "
            f"{', '.join(str(n) for n in linhas)}."
        )


def processar_nf(janela_probus, item):
    datas = item["datas"]

    print("\n" + "=" * 60)
    print(f"NF DA VEZ: {item['nota']}")
    print("=" * 60)
    print(f"Banco: {item['banco'] or 'sem banco'}")
    print(
        f"Conta Interna: {item['conta_interna']} | "
        f"Portador: {item['portador']}"
    )
    print(f"Datas (coluna Data Final): {len(datas)}")

    janela_boletos, quantidade = pesquisar_parcelas(janela_probus, item)

    # Confere os titulos encontrados (1 parcela = 1 titulo).
    if quantidade is None:
        print(
            "\nNão foi possível ler a quantidade de títulos encontrados. "
            "Confira na tela: devem ser "
            f"{len(datas)} parcelas."
        )
        quantidade = len(datas)
    else:
        print(
            f"\nTítulos encontrados: {quantidade} "
            f"(datas na planilha: {len(datas)})"
        )

        if quantidade == 0:
            print("Nenhum título encontrado. Nada foi selecionado.")
            return

        if quantidade != len(datas):
            print(
                "A quantidade de títulos é diferente da quantidade de "
                "datas da planilha. Nada foi selecionado nem alterado. "
                "Confira o Probus e a coluna Data Final."
            )
            return

    # O Probus ja ordena pelo Vencimento: so confere (sem clicar).
    conferir_ordem_crescente(janela_boletos)

    todas_confirmadas = True

    for indice, data in enumerate(datas):
        numero_parcela = indice + 1
        restantes = len(datas) - indice

        print("\n" + "-" * 60)
        print(
            f"PARCELA {numero_parcela}/{len(datas)} - "
            f"vencimento {data} (primeira linha da lista)"
        )
        print("-" * 60)

        if not janela_lote_aberta():
            raise base.AutomacaoCancelada(
                "A tela Alteração de Parcelas em Lote foi fechada."
            )

        # SEM "Selecionar Todos": limpa e seleciona so esta parcela
        # (duplo clique em cima dela). A lista so tem as parcelas que
        # faltam, entao a parcela da vez e sempre a linha 1.
        limpar_selecao(janela_boletos)
        marcar_linha(janela_boletos, 1, restantes)

        if novos_dados_ja_aberto():
            print("\nNovos Dados já abriu com o duplo clique; OK não necessário.")
        elif base.CLICAR_OK_PARCELAS:
            base.clicar_botao_base(
                janela_boletos,
                "OK",
                base.PROPORCAO_X_BOTAO_OK,
                "OK (Alteração de Parcelas em Lote)",
            )
        else:
            print("\nConfirme o OK manualmente na tela do Probus.")

        # Novos Dados: Conta Interna / EB / Portador / Vencimento da parcela.
        janela_novos_dados = base.aguardar_novos_dados()
        base.preencher_novos_dados(
            janela_novos_dados,
            {
                "conta_interna": item["conta_interna"],
                "portador": item["portador"],
                "vencimento": data,
            },
        )

        if PARAR_APOS_PREENCHER_DATA:
            print("\n" + "=" * 60)
            print(
                "PAREI APÓS PREENCHER A NOVOS DADOS (parcela "
                f"{numero_parcela}/{len(datas)})."
            )
            print("=" * 60)
            print("Confira os campos e confirme (ou cancele) o OK na mão.")
            print("As demais parcelas NÃO foram processadas.")
            print("A planilha não foi alterada.")
            print("=" * 60)
            return

        if CLICAR_OK_NOVOS_DADOS:
            confirmar_ok_novos_dados(janela_novos_dados)

        # O Probus mostra "Processamento concluído!": confirma o OK dela.
        if not aguardar_mensagem_processamento():
            todas_confirmadas = False

        if not base.aguardar_fechar_novos_dados():
            raise base.AutomacaoCancelada(
                "A tela Novos Dados continua aberta. Parcelas seguintes "
                "NÃO foram processadas."
            )

        if numero_parcela == len(datas):
            break

        if not janela_lote_aberta():
            raise base.AutomacaoCancelada(
                "A tela Alteração de Parcelas em Lote foi fechada. "
                "Parcelas seguintes NÃO foram processadas."
            )

        # O Probus esvazia a lista depois de cada alteracao: pesquisa de
        # novo (so voltam as parcelas que ainda sao B).
        print("\nPesquisando novamente as parcelas restantes...")
        base.clicar_pesquisar(janela_boletos)
        encontrados = ler_quantidade(janela_boletos)
        esperado = restantes - 1

        if encontrados is None:
            print(
                "Não foi possível ler a quantidade de títulos. Confira na "
                f"tela: devem ser {esperado} parcela(s)."
            )
        elif encontrados != esperado:
            raise base.AutomacaoCancelada(
                f"Depois de pesquisar de novo há {encontrados} título(s); "
                f"o esperado era {esperado}. Parcelas seguintes NÃO foram "
                "processadas. Confira o Probus."
            )

        conferir_ordem_crescente(janela_boletos)

        if PERGUNTAR_ENTRE_PARCELAS:
            resposta = input(
                "\nParcela concluída. "
                "Enter = próxima parcela | n = parar: "
            )

            if base.normalizar(resposta) in ("n", "nao"):
                print("Parcelas seguintes NÃO foram processadas.")
                return

    print("\n" + "=" * 60)
    print(f"NF {item['nota']}: PARCELAS PROCESSADAS.")
    print("=" * 60)

    if not todas_confirmadas:
        telas.registrar_problema(
            f"NF {item['nota']}: alguma parcela não mostrou a mensagem "
            "'Processamento concluído!' — status da planilha NÃO alterado."
        )
        print(
            "Alguma parcela não mostrou a mensagem 'Processamento "
            "concluído!': o status da planilha NÃO foi alterado."
        )
    elif item["notas_na_linha"] != 1:
        telas.registrar_problema(
            f"Linha {item['linha']} tem mais de uma NF: troque o status "
            f"manualmente para '{base.STATUS_EM_ESPERA}' quando todas "
            "estiverem prontas."
        )
        print(
            "A linha da planilha tem mais de uma NF: o status NÃO foi "
            f"alterado. Troque manualmente a linha {item['linha']} para "
            f"'{base.STATUS_EM_ESPERA}' quando todas estiverem prontas."
        )
    else:
        marcar_em_espera([item["linha"]])

    print("=" * 60)


# ============================================================
# EXECUCAO
# ============================================================

def main():
    analisador = argparse.ArgumentParser()
    analisador.add_argument("--nf", help="processa so esta NF")
    analisador.add_argument("--listar", action="store_true")
    argumentos = analisador.parse_args()

    print("=" * 60)
    print("BOLETOS - NFs COM VÁRIAS PARCELAS (uma por vez)")
    print("=" * 60)

    try:
        base.buscar_notas_fiscais()
        base.preencher_vencimentos()
        fila = montar_fila(base.carregar_dados_planilha())

        if not fila:
            print(f"\nNenhuma NF com status '{STATUS_BUSCADO}' a processar.")
            telas.processo_finalizado(
                "Alteração de Parcelas",
                f"Nenhuma NF com status '{STATUS_BUSCADO}' a processar.",
            )
            return

        mostrar_fila(fila)

        if argumentos.listar:
            return

        if argumentos.nf:
            escolhidas = [i for i in fila if i["nota"] == argumentos.nf.strip()]

            if not escolhidas:
                print(f"\nNF {argumentos.nf} não está na fila acima.")
                return

            itens = [escolhidas[0]]
        else:
            itens = list(fila)

        janela_probus = base.localizar_probus()

        # Processa todas as NFs da fila, uma parcela por vez. A tela
        # "Processo finalizado" aparece UMA vez, so depois da ultima NF
        # (ela e modal e pararia o loop se aparecesse a cada NF).
        for posicao, item in enumerate(itens, start=1):
            print(f"\n>>> NF {posicao}/{len(itens)}")
            processar_nf(janela_probus, item)

        telas.processo_finalizado("Alteração de Parcelas")

    except (base.AutomacaoCancelada, KeyboardInterrupt) as motivo:
        print("\n" + "=" * 60)
        print("AUTOMAÇÃO CANCELADA")
        print("=" * 60)
        print(motivo or "Cancelada pelo usuário.")
        print("Confira o Probus antes de rodar novamente.")
        print("=" * 60)
        telas.erro_no_processo(
            "Alteração de Parcelas",
            motivo or "Cancelada pelo usuário.",
            cancelado=True,
        )
    except Exception as erro:
        print(f"\nErro: {erro}")
        telas.erro_no_processo("Alteração de Parcelas", erro)
        raise


if __name__ == "__main__":
    main()
