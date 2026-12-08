import ctypes
import re
import subprocess
import sys
import time
from datetime import datetime
import unicodedata
from pathlib import Path

import gspread
import pyautogui

from google.oauth2.service_account import Credentials
from pywinauto import Desktop

import telas


# ============================================================
# CONFIGURACOES
# ============================================================

PLANILHA_ID = "1pe2ATHztAhnAnJBSx3qUbCWNaFtMvhK8n_pySKHfeWk"
NOME_ABA = "Boletos"

ARQUIVO_CREDENCIAIS = (
    Path(__file__).resolve().parent / "credenciais-google.json"
)

TITULO_PROBUS = ".*Probus.*"
TITULO_TELA_BOLETOS = ".*Alteração de Parcelas em Lote.*"

LIMITE_NOTAS = 10
TIPO_COBRANCA = "BS"
TEMPO_CARREGAMENTO = 2

# Posicoes relativas usadas somente como alternativa quando o UIA
# nao disponibilizar os controles. Foram calculadas pela estrutura
# visual da janela, nao por coordenadas absolutas do monitor.
PROPORCAO_X_CAMPO_BS = 0.32
PROPORCAO_X_BOTAO_PESQUISAR = 0.918
PROPORCAO_Y_BOTAO_PESQUISAR = 0.582

# Botoes da base da tela Alteracao de Parcelas em Lote. Usados somente
# se o UIA nao reconhecer o botao (proporcao da largura/altura da janela).
CLICAR_SELECIONAR_TODOS = True
CLICAR_OK_PARCELAS = True

# Clique automatico no OK da tela Novos Dados (depois de preencher).
# False = o script so posiciona o mouse e voce clica.
CLICAR_OK_NOVOS_DADOS = True
ESPERA_ANTES_OK_NOVOS_DADOS = 1.5   # segundos para o Probus assentar os campos
PROPORCAO_X_BOTAO_SELECIONAR_TODOS = 0.095
PROPORCAO_X_BOTAO_OK = 0.824
PROPORCAO_Y_BOTOES_BASE = 0.972

# Tela "Novos Dados" (abre depois que o usuario confirma o OK na tela
# Alteracao de Parcelas em Lote).
TITULO_NOVOS_DADOS = ".*Novos Dados.*"
TIPO_COBRANCA_NOVOS_DADOS = "EB"   # "" = nao preencher este campo
DIGITAR_VENCIMENTO_SO_NUMEROS = True  # True: 29122026 | False: 29/12/2026
TEMPO_ESPERA_NOVOS_DADOS = 300     # segundos; se nao abrir, cancela tudo
TEMPO_SUMIU_TELA_LOTE = 5          # segundos sem a tela do lote = cancela
TEMPO_ESPERA_FECHAR_NOVOS_DADOS = 900

# Emissao de Boletos (script da pasta Emissão_Bol). DESLIGADO: a emissao
# e iniciada a mao (python Emissão_Bol/emissao_boletos.py). Para voltar
# a abrir sozinha depois que a tela Novos Dados e confirmada com OK,
# mude para True.
EMITIR_APOS_NOVOS_DADOS = False
# True: pergunta antes de abrir a emissao (evita emitir se voce clicou
# em Cancelar na tela Novos Dados). False: abre sozinho.
CONFIRMAR_ANTES_DE_EMITIR = True
SCRIPT_EMISSAO = (
    Path(__file__).resolve().parent / "Emissão_Bol" / "emissao_boletos.py"
)

# Posicao relativa dos campos dentro da janela "Novos Dados". Usada
# somente se o UIA nao expuser os campos. Estimada pela captura de tela:
# CALIBRAR no Probus se o clique errar o campo.
PROPORCAO_X_CAMPOS_NOVOS_DADOS = 0.26

# Botao OK da tela Novos Dados (usado so se o UIA nao reconhecer o botao).
PROPORCAO_X_OK_NOVOS_DADOS = 0.754
PROPORCAO_Y_OK_NOVOS_DADOS = 0.909
PROPORCOES_Y_NOVOS_DADOS = {
    "conta_interna": 0.257,
    "tipo_cobranca": 0.406,
    "portador": 0.554,
    "vencimento": 0.703,
}

pyautogui.PAUSE = 0.3
pyautogui.FAILSAFE = True


# ============================================================
# AJUSTE DE DPI DO WINDOWS
# ============================================================

try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    try:
        ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass


# ============================================================
# FUNCOES AUXILIARES
# ============================================================

def normalizar(texto):
    texto = str(texto or "").strip().lower()
    texto = unicodedata.normalize("NFD", texto)
    texto = "".join(
        caractere
        for caractere in texto
        if unicodedata.category(caractere) != "Mn"
    )
    return " ".join(texto.split())


def obter_nome_controle(controle):
    nomes = []

    try:
        nomes.append(controle.window_text())
    except Exception:
        pass

    try:
        nomes.append(controle.element_info.name)
    except Exception:
        pass

    nomes = [str(nome).strip() for nome in nomes if nome]
    return " ".join(dict.fromkeys(nomes))


def obter_tipo_controle(controle):
    try:
        return controle.friendly_class_name()
    except Exception:
        return "Desconhecido"


def controle_visivel_habilitado(controle):
    try:
        return controle.is_visible() and controle.is_enabled()
    except Exception:
        return False


def obter_control_type(controle):
    try:
        return normalizar(controle.element_info.control_type)
    except Exception:
        return ""


def obter_centro(retangulo):
    return (
        (retangulo.left + retangulo.right) / 2,
        (retangulo.top + retangulo.bottom) / 2
    )


def restaurar_e_focar(janela):
    try:
        if janela.is_minimized():
            janela.restore()
            time.sleep(1)
    except Exception:
        pass

    try:
        janela.set_focus()
        time.sleep(0.8)
    except Exception as erro:
        print(f"Não foi possível focar a janela: {erro}")


def escala_dpi(janela):
    """
    Escala fisica do Windows no monitor onde a janela esta
    (1.0 = 100%, 1.25 = 125%, 1.5 = 150% ...). Todas as medidas em
    pixels do codigo sao multiplicadas por este valor.
    """
    try:
        from ctypes import wintypes

        user32 = ctypes.windll.user32
        shcore = ctypes.windll.shcore

        user32.MonitorFromWindow.argtypes = [wintypes.HWND, wintypes.DWORD]
        user32.MonitorFromWindow.restype = wintypes.HANDLE
        shcore.GetDpiForMonitor.argtypes = [
            wintypes.HANDLE,
            ctypes.c_int,
            ctypes.POINTER(ctypes.c_uint),
            ctypes.POINTER(ctypes.c_uint),
        ]

        monitor = user32.MonitorFromWindow(janela.handle, 2)
        dpi_x = ctypes.c_uint()
        dpi_y = ctypes.c_uint()
        shcore.GetDpiForMonitor(
            monitor, 0, ctypes.byref(dpi_x), ctypes.byref(dpi_y)
        )

        escala = dpi_x.value / 96

        if 0.5 <= escala <= 4:
            return escala
    except Exception:
        pass

    try:
        escala = ctypes.windll.user32.GetDpiForSystem() / 96

        if 0.5 <= escala <= 4:
            return escala
    except Exception:
        pass

    return 1.0


def garantir_tamanho_normal(janela):
    """
    As posicoes proporcionais foram medidas com a tela em tamanho
    normal. Se estiver maximizada, volta ao tamanho normal.
    """
    try:
        if janela.is_maximized():
            print("Tela maximizada: voltando ao tamanho normal...")
            janela.restore()
            time.sleep(1)
    except Exception:
        pass


# ============================================================
# DIAGNOSTICO DOS CONTROLES
# ============================================================

def diagnosticar_controles(janela):
    print("\n" + "=" * 70)
    print("DIAGNOSTICO DOS CONTROLES DO PROBUS")
    print("=" * 70)

    try:
        controles = janela.descendants()
    except Exception as erro:
        print(f"Erro ao obter controles: {erro}")
        return

    for indice, controle in enumerate(controles, start=1):
        try:
            nome = obter_nome_controle(controle)
            tipo = obter_tipo_controle(controle)
            retangulo = controle.rectangle()

            automation_id = ""
            try:
                automation_id = controle.element_info.automation_id
            except Exception:
                pass

            control_type = obter_control_type(controle)

            if nome or normalizar(tipo) in (
                "radiobutton", "button", "edit", "text"
            ):
                print(f"\nControle {indice}")
                print(f"Nome: {nome}")
                print(f"Tipo: {tipo}")
                print(f"Control Type: {control_type}")
                print(f"Automation ID: {automation_id}")
                print(f"Retângulo: {retangulo}")
                print(f"Visível/habilitado: {controle_visivel_habilitado(controle)}")

        except Exception:
            continue

    print("\n" + "=" * 70)


# ============================================================
# ETAPA 0 - BUSCAR AS NOTAS FISCAIS PELO ID DO PEDIDO (NF.py)
# Preenche a coluna B das linhas que ainda estao sem NF.
# ============================================================

def sincronizar_bancos_financeiro():
    """
    Copia pedido/NF da aba Boletos para as colunas A e B da aba Bancos
    Financeiro (Valor\\Valor_NF_Planilhas.py). Nao interrompe a automacao.
    """
    print("\nAtualizando pedidos/NFs na aba Bancos Financeiro...")

    try:
        import importlib.util

        caminho = (
            Path(__file__).resolve().parent
            / "Valor"
            / "Valor_NF_Planilhas.py"
        )
        especificacao = importlib.util.spec_from_file_location(
            "Valor_NF_Planilhas", str(caminho)
        )
        modulo = importlib.util.module_from_spec(especificacao)
        especificacao.loader.exec_module(modulo)
        modulo.sincronizar_planilha()
    except Exception as erro:
        print(f"Não foi possível atualizar a aba Bancos Financeiro: {erro}")
        telas.registrar_problema(
            f"Aba Bancos Financeiro (colunas A e B) não atualizada: {erro}"
        )


def buscar_notas_fiscais():
    print("\nBuscando Notas Fiscais pelo ID do pedido (NF.py)...")

    try:
        import NF
        NF.processar_planilha()
    except Exception as erro:
        print(f"Não foi possível buscar as Notas Fiscais: {erro}")
        telas.registrar_problema(
            f"Não foi possível buscar as Notas Fiscais (NF.py): {erro}"
        )
        print("Seguindo apenas com as NFs já preenchidas na planilha.")

    # As NFs recem-preenchidas tambem vao para a aba Bancos Financeiro.
    sincronizar_bancos_financeiro()


def preencher_vencimentos():
    """
    Preenche a coluna H (Data de Vencimento) pelo data_emiss.py.
    A busca e feita DUAS VEZES (a segunda repete o que a primeira nao
    achou) e, no fim, confere o que continuou sem data.
    """
    try:
        import data_emiss
    except Exception as erro:
        print(f"Não foi possível carregar o data_emiss.py: {erro}")
        telas.registrar_problema(
            f"Não foi possível buscar as datas de vencimento "
            f"(data_emiss.py): {erro}"
        )
        return

    for tentativa in (1, 2):
        print(
            f"\nBuscando datas de vencimento pela NF (data_emiss.py) "
            f"- verificação {tentativa}/2..."
        )

        try:
            data_emiss.processar_planilha()
        except Exception as erro:
            print(f"Não foi possível buscar as datas de vencimento: {erro}")
            telas.registrar_problema(
                f"Não foi possível buscar as datas de vencimento "
                f"(data_emiss.py, verificação {tentativa}/2): {erro}"
            )

        if tentativa == 1:
            time.sleep(2)

    # Conferencia final: linhas (nao "Emitido", com NF) ainda sem data na H.
    try:
        faltando = data_emiss.linhas_para_preencher(
            data_emiss.conectar_planilha().get_all_values()
        )
    except Exception as erro:
        print(f"Não foi possível conferir a coluna H: {erro}")
        return

    if faltando:
        lista = ", ".join(pedido for _, pedido, _ in faltando)
        print(
            "\nATENÇÃO: sem data de vencimento (coluna H) depois de 2 "
            f"verificações: pedido(s) {lista}."
        )
        telas.registrar_problema(
            "Sem data de vencimento (coluna H) depois de 2 verificações: "
            f"pedido(s) {lista}. Confira a NF e o vencimento no Probus."
        )
    else:
        print("\nColuna H conferida: todas as linhas têm data de vencimento.")


# ============================================================
# ETAPA 1 - LER A PLANILHA E SEPARAR OS LOTES
# A = Pedido | B = Nota Fiscal | C = Data | D = Status
# E = Bancos (preenchido manualmente - NUNCA e alterado aqui)
# F = Conta Interna | G = Portador (preenchidos pela planilha)
# ============================================================

def somente_digitos(valor):
    return "".join(c for c in str(valor or "") if c.isdigit())


def normalizar_data(valor):
    """
    Converte a data da planilha para DD/MM/AAAA.
    "" = vazia | None = invalida.
    """
    texto = str(valor or "").strip()

    if not texto:
        return ""

    texto = texto.split()[0]

    for formato in ("%d/%m/%Y", "%d/%m/%y", "%d-%m-%Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(texto, formato).strftime("%d/%m/%Y")
        except ValueError:
            continue

    return None


def carregar_dados_planilha():
    print("\nConectando ao Google Sheets...")

    if not ARQUIVO_CREDENCIAIS.exists():
        raise FileNotFoundError(
            f"Arquivo de credenciais não encontrado:\n{ARQUIVO_CREDENCIAIS}"
        )

    escopos = [
        "https://www.googleapis.com/auth/spreadsheets",
        "https://www.googleapis.com/auth/drive",
    ]

    credenciais = Credentials.from_service_account_file(
        str(ARQUIVO_CREDENCIAIS),
        scopes=escopos,
    )

    cliente = gspread.authorize(credenciais)
    planilha = cliente.open_by_key(PLANILHA_ID)

    try:
        aba = planilha.worksheet(NOME_ABA)
    except gspread.WorksheetNotFound:
        raise RuntimeError(f"A aba '{NOME_ABA}' não foi encontrada.")

    print("Lendo os dados da aba Boletos...")
    return aba.get_all_values()


def montar_lotes(dados):
    """
    Le as linhas "Pendente" com NF e agrupa por
    Banco + Conta Interna + Portador. Cada grupo vira um ou mais
    lotes de, no maximo, LIMITE_NOTAS NFs (ordenadas numericamente).
    """
    grupos = {}
    ordem_grupos = []
    dono_da_nota = {}
    ignoradas_multiplas = {}  # NF -> datas (varias parcelas)

    for numero_linha, linha in enumerate(dados[1:], start=2):
        linha = list(linha) + [""] * max(0, 10 - len(linha))

        numero_pedido = str(linha[0]).strip()
        nota_original = str(linha[1]).strip()
        status_original = str(linha[3]).strip()
        banco = str(linha[4]).strip()
        conta_interna = somente_digitos(linha[5])
        portador = somente_digitos(linha[6])

        if normalizar(status_original) != normalizar("Pendente"):
            print(
                f"Linha {numero_linha}: status "
                f"'{status_original or 'vazio'}' — ignorada."
            )
            continue

        if not nota_original:
            print(
                f"Linha {numero_linha}: pedido "
                f"{numero_pedido or '(sem ID)'} sem Nota Fiscal — ignorado."
            )
            continue

        # Um pedido pode ter mais de uma NF (ex.: "123, 456").
        notas_linha = re.findall(r"\d+", nota_original)

        if not notas_linha:
            print(
                f"Linha {numero_linha}: NF inválida "
                f"'{nota_original}' — ignorada."
            )
            continue

        if not banco:
            print(
                f"Linha {numero_linha}: NF {', '.join(notas_linha)} sem "
                "Banco (coluna E) — ignorada. Preencha o banco na aba "
                "Bancos Financeiro."
            )
            continue

        if not conta_interna or not portador:
            print(
                f"Linha {numero_linha}: NF {', '.join(notas_linha)} sem "
                f"Conta Interna e/ou Portador (banco "
                f"'{banco or 'vazio'}') — ignorada. "
                "Selecione o banco na coluna E."
            )
            continue

        # Usa a coluna J (Data Final = H + Dias de Prorrogacao). Se a J
        # estiver vazia, cai para a coluna H (Data de Vencimento).
        vencimento_original = (
            str(linha[9]).strip() or str(linha[7]).strip()
        )
        vencimento = normalizar_data(vencimento_original)

        # Varias datas na mesma celula (NF com varias parcelas, ex.:
        # "31/12/2026; 07/01/2027"). A tela Novos Dados recebe uma unica
        # data; com datas diferentes o vencimento nao e alterado aqui.
        partes_data = [
            p.strip() for p in re.split(r"[;\n]+", vencimento_original)
            if p.strip()
        ]

        if len(partes_data) > 1:
            datas_norm = [normalizar_data(p) for p in partes_data]

            if None not in datas_norm:
                if len(set(datas_norm)) == 1:
                    # Mesma data repetida: vale como uma data so.
                    vencimento = datas_norm[0]
                else:
                    # Parcelas com datas diferentes e status Pendente: segue
                    # o procedimento normal da NF (Conta Interna, Tipo de
                    # Cobranca e Portador) SEM mexer no Vencimento, que
                    # fica em branco e cada parcela mantem a sua data.
                    # So o status "Adiar Prazo" muda as datas (main_parcelas.py).
                    vencimento = ""
                    print(
                        f"Linha {numero_linha}: NF {', '.join(notas_linha)} "
                        f"tem {len(set(datas_norm))} parcelas com datas "
                        "diferentes — processada normalmente, mantendo o "
                        "vencimento de cada parcela."
                    )

        if not vencimento_original:
            print(
                f"Linha {numero_linha}: NF {', '.join(notas_linha)} sem "
                "Data Final (coluna J) e Data de Vencimento (coluna H) vazias — ignorada."
            )
            continue

        if vencimento is None:
            print(
                f"Linha {numero_linha}: Data de Vencimento inválida "
                f"'{vencimento_original}' (coluna J/H) — ignorada."
            )
            continue

        # Cada Vencimento diferente vira um lote proprio, porque a tela
        # Novos Dados recebe uma unica data por vez.
        chave = (normalizar(banco), conta_interna, portador, vencimento)

        for nota in notas_linha:
            if nota in dono_da_nota and dono_da_nota[nota] != chave:
                print(
                    f"Linha {numero_linha}: NF {nota} aparece com outro "
                    "Banco/Conta/Portador — ignorada. Corrija a planilha."
                )
                continue

            dono_da_nota[nota] = chave

            if chave not in grupos:
                grupos[chave] = {
                    "banco": banco,
                    "conta_interna": conta_interna,
                    "portador": portador,
                    "vencimento": vencimento,
                    "notas": [],
                    "linhas_por_nota": {},
                }
                ordem_grupos.append(chave)

            if nota not in grupos[chave]["notas"]:
                grupos[chave]["notas"].append(nota)

            grupos[chave]["linhas_por_nota"].setdefault(nota, set()).add(
                numero_linha
            )

            print(
                f"Linha {numero_linha}: pedido {numero_pedido} | "
                f"NF {nota} | {banco or 'sem banco'} | "
                f"Conta {conta_interna} | Portador {portador} | "
                f"Venc. {vencimento or 'sem data'} | Pendente"
            )

    todas_pendentes = sorted(
        {int(n) for n in dono_da_nota} | {int(n) for n in ignoradas_multiplas}
    )

    lotes = []
    for chave in ordem_grupos:
        grupo = grupos[chave]
        notas = sorted(grupo["notas"], key=int)

        for inicio in range(0, len(notas), LIMITE_NOTAS):
            parte = notas[inicio:inicio + LIMITE_NOTAS]
            intrusas = [
                n for n in todas_pendentes
                if int(parte[0]) <= n <= int(parte[-1])
                and str(n) not in parte
            ]
            lotes.append({
                "banco": grupo["banco"],
                "conta_interna": grupo["conta_interna"],
                "portador": grupo["portador"],
                "vencimento": grupo["vencimento"],
                "notas": parte,
                "linhas": sorted(
                    set().union(
                        *(grupo["linhas_por_nota"][n] for n in parte)
                    )
                ),
                "intrusas": intrusas,
            })

    if ignoradas_multiplas:
        print(
            "\nNFs com VÁRIAS datas de vencimento (não processadas aqui): "
            f"{', '.join(sorted(ignoradas_multiplas, key=int))}"
        )
        print("Para elas, mude o Status para 'Adiar Prazo' e rode o main_parcelas.py.")

    return lotes


def ler_lotes():
    lotes = montar_lotes(carregar_dados_planilha())

    if not lotes:
        print("\nNenhuma Nota Fiscal com status Pendente.")
        return []

    print(f"\nLotes montados: {len(lotes)}")
    for indice, lote in enumerate(lotes, start=1):
        print(
            f"Lote {indice}: {lote['banco'] or 'sem banco'} | "
            f"Conta Interna {lote['conta_interna']} | "
            f"Portador {lote['portador']} | "
            f"Venc. {lote['vencimento'] or 'sem data'} | "
            f"{len(lote['notas'])} NF(s): {', '.join(lote['notas'])}"
        )

    return lotes


# ============================================================
# ETAPA 2 - LOCALIZAR O PROBUS
# ============================================================

def localizar_probus():
    print("\nLocalizando o Probus...")

    desktop = Desktop(backend="uia")
    janelas = desktop.windows(title_re=TITULO_PROBUS)

    if not janelas:
        raise RuntimeError(
            "Nenhuma janela do Probus foi encontrada. "
            "Verifique se o sistema está aberto."
        )

    janela_probus = None

    for janela in janelas:
        try:
            titulo = janela.window_text()
            print(f"Janela encontrada: {titulo}")
            janela_probus = janela
            break
        except Exception:
            continue

    if janela_probus is None:
        raise RuntimeError("Não foi possível identificar a janela do Probus.")

    restaurar_e_focar(janela_probus)
    print("Probus localizado e ativado.")
    return janela_probus


# ============================================================
# ETAPA 3 - ABRIR ALTERACAO DE PARCELAS EM LOTE
# ============================================================

def abrir_alteracao_boletos(janela_probus):
    print("\nVerificando a tela atual do Probus...")

    desktop = Desktop(backend="uia")
    janelas_destino = desktop.windows(title_re=TITULO_TELA_BOLETOS)

    if janelas_destino:
        janela_destino = janelas_destino[0]
        restaurar_e_focar(janela_destino)
        print("Tela Alteração de Parcelas em Lote já está aberta.")
        return janela_destino

    print("Procurando a opção Alteração de Boletos...")
    opcao_encontrada = None

    nomes_opcao = {
        normalizar("Alteração de Boletos"),
        normalizar("Alterção de Boletos"),
    }

    for controle in janela_probus.descendants():
        texto = normalizar(obter_nome_controle(controle))

        if texto in nomes_opcao and controle_visivel_habilitado(controle):
            opcao_encontrada = controle
            print(f"Opção localizada: {obter_nome_controle(controle)}")
            break

    if opcao_encontrada is None:
        diagnosticar_controles(janela_probus)
        raise RuntimeError("A opção Alteração de Boletos não foi encontrada.")

    print("\nExecutando duplo clique na opção...")
    restaurar_e_focar(janela_probus)
    opcao_encontrada.double_click_input()
    time.sleep(3)

    limite = time.time() + 20

    while time.time() < limite:
        janelas_destino = desktop.windows(title_re=TITULO_TELA_BOLETOS)

        if janelas_destino:
            janela_destino = janelas_destino[0]
            restaurar_e_focar(janela_destino)
            print("Tela Alteração de Parcelas em Lote aberta.")
            return janela_destino

        time.sleep(0.5)

    raise RuntimeError(
        "O Probus não abriu a tela Alteração de Parcelas em Lote."
    )


# ============================================================
# ETAPA 4 - LOCALIZAR OS CAMPOS DOCUMENTOS
# ============================================================

def localizar_campos_documentos(janela):
    print("\nLocalizando os campos Documentos...")

    controles = janela.descendants()
    painel = None

    for controle in controles:
        if (
            obter_tipo_controle(controle) == "Pane"
            and normalizar(obter_nome_controle(controle))
            == normalizar("Seleção de Parcelas")
        ):
            painel = controle
            break

    if painel is None:
        diagnosticar_controles(janela)
        raise RuntimeError("Painel 'Seleção de Parcelas' não encontrado.")

    ret_painel = painel.rectangle()
    escala = escala_dpi(janela)
    candidatos = []

    for controle in controles:
        try:
            if obter_tipo_controle(controle) != "Edit":
                continue

            if not controle_visivel_habilitado(controle):
                continue

            ret = controle.rectangle()
            largura = ret.right - ret.left
            altura = ret.bottom - ret.top

            deslocamento_x = ret.left - ret_painel.left
            deslocamento_y = ret.top - ret_painel.top

            if (
                180 * escala <= deslocamento_x <= 450 * escala
                and 30 * escala <= deslocamento_y <= 75 * escala
                and largura >= 50 * escala
                and altura >= 10 * escala
            ):
                candidatos.append(controle)

        except Exception:
            continue

    candidatos.sort(key=lambda campo: campo.rectangle().left)

    if len(candidatos) != 2:
        raise RuntimeError(
            "Não foram identificados exatamente dois campos Documento. "
            f"Campos encontrados: {len(candidatos)}. "
            "Nenhum campo foi alterado."
        )

    print("Dois campos Documento identificados.")
    for indice, campo in enumerate(candidatos, start=1):
        print(f"Campo {indice}: {campo.rectangle()}")

    return candidatos


# ============================================================
# ETAPA 5 - PREENCHER OS DOIS CAMPOS DOCUMENTO
# ============================================================

def posicionar_mouse_documento(janela, notas_pendentes):
    print("\nPreparando preenchimento dos documentos...")

    if not notas_pendentes:
        raise RuntimeError("Não existem Notas Fiscais pendentes.")

    primeira_nf = notas_pendentes[0]
    ultima_nf = notas_pendentes[-1]

    print(f"Documento inicial: {primeira_nf}")
    print(f"Documento final: {ultima_nf}")

    restaurar_e_focar(janela)
    campos = localizar_campos_documentos(janela)

    for descricao, campo, nota in (
        ("primeiro", campos[0], primeira_nf),
        ("segundo", campos[1], ultima_nf),
    ):
        x, y = obter_centro(campo.rectangle())

        print(f"\nPreenchendo {descricao} campo Documento...")

        pyautogui.moveTo(int(x), int(y), duration=0.4)
        pyautogui.doubleClick(
            x=int(x),
            y=int(y),
            interval=0.15
        )
        time.sleep(0.3)
        pyautogui.hotkey("ctrl", "a")
        pyautogui.write(nota, interval=0.05)

        print(f"{descricao.capitalize()} campo preenchido: {nota}")
        time.sleep(0.5)

    print("\nDocumentos preenchidos.")
    print(f"Documento inicial: {primeira_nf}")
    print(f"Documento final: {ultima_nf}")
    print(f"Total de NFs liberadas: {len(notas_pendentes)}")


# ============================================================
# ETAPA 6 - IDENTIFICAR E SELECIONAR TIPO DE COBRANCA
# MANTIDA A LOGICA ORIGINAL: 10 RADIOBUTTONS, OITAVO ITEM.
# ============================================================

def localizar_radio_selecionar_cobranca(janela):
    print(
        "\nLocalizando os RadioButtons da tela "
        "Alteração de Parcelas em Lote..."
    )

    controles = janela.descendants()
    candidatos = []
    identificadores = set()

    for controle in controles:
        try:
            tipo = normalizar(obter_tipo_controle(controle))
            control_type = obter_control_type(controle)

            if not (
                tipo in ("radiobutton", "radio button")
                or control_type == "radiobutton"
            ):
                continue

            if not controle_visivel_habilitado(controle):
                continue

            ret = controle.rectangle()
            largura = ret.right - ret.left
            altura = ret.bottom - ret.top

            if largura <= 0 or altura <= 0:
                continue

            nome = obter_nome_controle(controle)

            identificador = (
                ret.left, ret.top, ret.right, ret.bottom, nome
            )

            if identificador in identificadores:
                continue

            identificadores.add(identificador)
            centro_x, centro_y = obter_centro(ret)

            candidatos.append({
                "controle": controle,
                "x": centro_x,
                "y": centro_y,
                "retangulo": ret,
                "nome": nome,
            })

        except Exception:
            continue

    candidatos.sort(key=lambda item: (item["y"], item["x"]))

    print(f"RadioButtons visíveis e habilitados: {len(candidatos)}")

    for indice, item in enumerate(candidatos, start=1):
        print(
            f"RadioButton {indice}: Nome='{item['nome']}' | "
            f"Posição={item['retangulo']}"
        )

    if len(candidatos) != 10:
        diagnosticar_controles(janela)
        raise RuntimeError(
            "A lógica original esperava exatamente 10 RadioButtons "
            "visíveis e habilitados, mas encontrou "
            f"{len(candidatos)}. Nenhum RadioButton foi acionado."
        )

    distancias_verticais = [
        candidatos[i]["y"] - candidatos[i - 1]["y"]
        for i in range(1, len(candidatos))
    ]

    limite_vertical = 40 * escala_dpi(janela)

    if any(d <= 0 or d > limite_vertical for d in distancias_verticais):
        raise RuntimeError(
            "A disposição vertical dos 10 RadioButtons não corresponde "
            "ao padrão esperado. Nenhum clique foi executado. "
            f"Distâncias encontradas: {distancias_verticais}"
        )

    # 1 e 2 = Devedor
    # 3 e 4 = Conta Interna
    # 5 e 6 = Espécie Documento
    # 7 e 8 = Tipo de Cobrança
    # 9 e 10 = Portador
    radio_selecionar = candidatos[7]["controle"]

    print("\nRadioButton 8 identificado como Tipo de Cobrança > Selecionar.")
    print(f"Posição: {radio_selecionar.rectangle()}")

    return radio_selecionar


# ============================================================
# ETAPA 7 - LOCALIZAR CAMPO BS POR POSICAO RELATIVA
# Nao depende de o Probus expor o campo como controle Edit.
# ============================================================

def localizar_campo_tipo_cobranca(janela, radio):
    print("\nLocalizando campo Tipo de Cobrança por posição relativa...")

    ret_janela = janela.rectangle()
    ret_radio = radio.rectangle()

    largura_janela = ret_janela.right - ret_janela.left
    altura_janela = ret_janela.bottom - ret_janela.top

    if largura_janela <= 0 or altura_janela <= 0:
        raise RuntimeError("Dimensões inválidas da janela do Probus.")

    centro_x_radio, centro_y_radio = obter_centro(ret_radio)

    # Na tela do Probus, o campo de Tipo de Cobrança está na mesma
    # linha do RadioButton 8. A distancia horizontal e proporcional
    # a largura atual da janela.
    x_campo = int(
        centro_x_radio + (largura_janela * PROPORCAO_X_CAMPO_BS)
    )
    y_campo = int(centro_y_radio)

    if not (
        ret_janela.left < x_campo < ret_janela.right
        and ret_janela.top < y_campo < ret_janela.bottom
    ):
        raise RuntimeError(
            "A posição calculada para o campo BS está fora da janela."
        )

    print("Campo localizado por referência visual.")
    print(f"RadioButton 8: {ret_radio}")
    print(f"Posição calculada do campo BS: X={x_campo}, Y={y_campo}")

    return {"x": x_campo, "y": y_campo}


# ============================================================
# ETAPA 8 - PREENCHER BS
# ============================================================

def preencher_tipo_cobranca(janela, campo):
    print(f"\nPreenchendo Tipo de Cobrança com {TIPO_COBRANCA}...")

    restaurar_e_focar(janela)

    x = int(campo["x"])
    y = int(campo["y"])

    try:
        pyautogui.click(x, y)
        time.sleep(0.4)

        # Limpa o conteúdo anterior e digita BS.
        pyautogui.hotkey("ctrl", "a")
        time.sleep(0.2)
        pyautogui.write(TIPO_COBRANCA, interval=0.15)
        time.sleep(0.5)

    except Exception as erro:
        raise RuntimeError(
            f"Não foi possível digitar {TIPO_COBRANCA} no campo "
            f"Tipo de Cobrança: {erro}"
        )

    print(
        f"Comando de digitação enviado ao campo: {TIPO_COBRANCA}. "
        "A leitura do conteúdo não é disponibilizada pelo controle "
        "de acessibilidade do Probus."
    )


# ============================================================
# ETAPA 9 - LOCALIZAR E CLICAR EM PESQUISAR
# ============================================================

def localizar_botao_pesquisar(janela):
    print("\nLocalizando o botão Pesquisar...")

    candidatos = []

    for controle in janela.descendants():
        try:
            if not controle_visivel_habilitado(controle):
                continue

            tipo = normalizar(obter_tipo_controle(controle))
            control_type = obter_control_type(controle)
            nome = normalizar(obter_nome_controle(controle))

            if (
                nome == normalizar("Pesquisar")
                and (tipo == "button" or control_type == "button")
            ):
                candidatos.append(controle)

        except Exception:
            continue

    if len(candidatos) == 1:
        botao = candidatos[0]
        print(f"Botão Pesquisar localizado pelo UIA: {botao.rectangle()}")
        return {"metodo": "uia", "controle": botao}

    if len(candidatos) > 1:
        print(
            f"Foram encontrados {len(candidatos)} controles com nome "
            "Pesquisar. Será utilizada a posição relativa da janela."
        )

    # Alternativa visual proporcional à janela. Evita depender de
    # coordenadas absolutas do monitor ou da resolução.
    ret = janela.rectangle()
    largura = ret.right - ret.left
    altura = ret.bottom - ret.top

    if largura <= 0 or altura <= 0:
        diagnosticar_controles(janela)
        raise RuntimeError("Não foi possível calcular a posição do botão Pesquisar.")

    x = int(ret.left + largura * PROPORCAO_X_BOTAO_PESQUISAR)
    y = int(ret.top + altura * PROPORCAO_Y_BOTAO_PESQUISAR)

    if not (
        ret.left < x < ret.right
        and ret.top < y < ret.bottom
    ):
        raise RuntimeError("A posição calculada do botão Pesquisar está fora da janela.")

    print(
        "Botão Pesquisar não reconhecido pelo UIA. "
        f"Usando posição relativa: X={x}, Y={y}"
    )

    return {"metodo": "pyautogui", "x": x, "y": y}


def clicar_pesquisar(janela):
    print("\nPreparando pesquisa no Probus...")
    restaurar_e_focar(janela)

    botao = localizar_botao_pesquisar(janela)

    print("Executando clique em Pesquisar...")

    try:
        if botao["metodo"] == "uia":
            botao["controle"].click_input()
        else:
            pyautogui.click(botao["x"], botao["y"])

    except Exception as erro:
        raise RuntimeError(
            f"Não foi possível clicar no botão Pesquisar: {erro}"
        )

    print("\nClique em Pesquisar executado.")
    print(
        f"Aguardando {TEMPO_CARREGAMENTO} segundos "
        "para o Probus carregar os resultados..."
    )

    time.sleep(TEMPO_CARREGAMENTO)
    print("Tempo de espera concluído.")


# ============================================================
# ETAPA 9B - SELECIONAR OS TITULOS E CONFIRMAR O OK
# Depois de Pesquisar: Selecionar Todos -> OK (abre "Novos Dados").
# ============================================================

def clicar_botao_base(janela, nome, proporcao_x, descricao):
    """
    Clica em um botao da base da tela pelo UIA (nome). Se o UIA nao
    reconhecer, usa a posicao proporcional ao tamanho da janela.
    """
    restaurar_e_focar(janela)

    alvo = normalizar(nome)
    candidatos = []

    for controle in janela.descendants():
        try:
            if not controle_visivel_habilitado(controle):
                continue

            texto = normalizar(obter_nome_controle(controle).replace("&", ""))
            tipo = normalizar(obter_tipo_controle(controle))
            control_type = obter_control_type(controle)

            if texto == alvo and (tipo == "button" or control_type == "button"):
                candidatos.append(controle)
        except Exception:
            continue

    print(f"\nClicando em {descricao}...")

    if len(candidatos) == 1:
        candidatos[0].click_input()
        print(f"{descricao}: clique executado (UIA).")
        return

    ret = janela.rectangle()
    largura = ret.right - ret.left
    altura = ret.bottom - ret.top

    if largura <= 0 or altura <= 0:
        raise RuntimeError(f"Não foi possível calcular a posição de {descricao}.")

    x = int(ret.left + largura * proporcao_x)
    y = int(ret.top + altura * PROPORCAO_Y_BOTOES_BASE)

    if not (ret.left < x < ret.right and ret.top < y < ret.bottom):
        raise RuntimeError(f"Posição calculada de {descricao} fora da janela.")

    print(
        f"{descricao} não reconhecido pelo UIA. "
        f"Usando posição relativa: X={x}, Y={y}"
    )
    pyautogui.click(x, y)
    print(f"{descricao}: clique executado (posição relativa).")


def ler_titulos_encontrados(janela):
    """
    Le o rodape "N Títulos encontrados". Retorna None se o Probus
    nao expuser esse texto pelo UIA.
    """
    try:
        for controle in janela.descendants():
            texto = normalizar(obter_nome_controle(controle))
            achado = re.search(r"(\d+)\s+titulos?\s+encontrados?", texto)

            if achado:
                return int(achado.group(1))
    except Exception:
        pass

    return None


def grade_sem_dados(janela):
    """
    True se a grade de parcelas esta vazia ("<Não há dados para exibir>").
    Usada quando o rodape "N Títulos encontrados" nao pode ser lido.
    Confere o texto pelo UIA e, se nao achar, olha a primeira linha da
    grade: sem nenhum texto/checkbox ali, a grade esta vazia.
    """
    try:
        for controle in janela.descendants():
            try:
                texto = normalizar(obter_nome_controle(controle))

                if "nao ha dados para exibir" in texto:
                    return True
            except Exception:
                continue
    except Exception:
        pass

    try:
        ret = janela.rectangle()
        largura = ret.right - ret.left
        altura = ret.bottom - ret.top

        # Primeira linha da grade (janela em tamanho normal).
        centro_y = ret.top + altura * 0.669
        meia_altura = altura * 0.011
        esquerda = int(ret.left + largura * 0.02)
        direita = int(ret.left + largura * 0.95)
        topo = int(centro_y - meia_altura)
        base_y = int(centro_y + meia_altura)

        imagem = pyautogui.screenshot(
            region=(esquerda, topo, direita - esquerda, base_y - topo)
        ).convert("L")

        escuros = sum(1 for valor in imagem.getdata() if valor < 170)
        return escuros < 15
    except Exception:
        return False


# ============================================================
# ETAPA 10 - TELA "NOVOS DADOS" (CONTA INTERNA / TIPO COBRANCA / PORTADOR)
# Abre quando o usuario confirma o OK na tela Alteracao de Parcelas
# em Lote. O codigo apenas PREENCHE; o OK final e do usuario.
# ============================================================

class AutomacaoCancelada(Exception):
    """Cancela a automacao inteira (nenhum outro lote e processado)."""


def aguardar_novos_dados():
    print("\nAguardando a tela 'Novos Dados'...")
    print(
        "Se o OK não foi acionado automaticamente, confirme-o "
        "manualmente na tela Alteração de Parcelas em Lote."
    )
    print("(Para cancelar a automação a qualquer momento: Ctrl+C)")

    desktop = Desktop(backend="uia")
    limite = time.time() + TEMPO_ESPERA_NOVOS_DADOS
    sem_tela_desde = None

    while time.time() < limite:
        janelas = desktop.windows(title_re=TITULO_NOVOS_DADOS)

        if janelas:
            janela = janelas[0]
            time.sleep(1)
            restaurar_e_focar(janela)
            print("Tela Novos Dados aberta.")
            return janela

        # Se a tela do lote foi fechada sem abrir Novos Dados, o usuario
        # desistiu (ou algo deu errado): cancela sem esperar o tempo todo.
        if desktop.windows(title_re=TITULO_TELA_BOLETOS):
            sem_tela_desde = None
        elif sem_tela_desde is None:
            sem_tela_desde = time.time()
        elif time.time() - sem_tela_desde >= TEMPO_SUMIU_TELA_LOTE:
            raise AutomacaoCancelada(
                "A tela Alteração de Parcelas em Lote foi fechada e a "
                "tela 'Novos Dados' não abriu."
            )

        time.sleep(0.5)

    raise AutomacaoCancelada(
        "A tela 'Novos Dados' não abriu em "
        f"{TEMPO_ESPERA_NOVOS_DADOS} segundos."
    )


def localizar_campos_novos_dados(janela):
    """
    Retorna as coordenadas (x, y) dos campos de codigo:
    conta_interna, tipo_cobranca e portador.
    Primeiro tenta o UIA; se nao der, usa posicao relativa.
    """
    ret_janela = janela.rectangle()
    largura = ret_janela.right - ret_janela.left
    altura = ret_janela.bottom - ret_janela.top

    if largura <= 0 or altura <= 0:
        raise RuntimeError("Dimensões inválidas da tela Novos Dados.")

    escala = escala_dpi(janela)
    editores = []

    try:
        for controle in janela.descendants():
            try:
                if obter_tipo_controle(controle) != "Edit":
                    continue

                if not controle_visivel_habilitado(controle):
                    continue

                ret = controle.rectangle()

                if (
                    ret.right - ret.left < 40 * escala
                    or ret.bottom - ret.top < 10 * escala
                ):
                    continue

                editores.append(ret)
            except Exception:
                continue
    except Exception:
        editores = []

    # Uma linha = um campo de codigo (o mais a esquerda) + descricao.
    linhas = []
    for ret in sorted(editores, key=lambda r: (r.top, r.left)):
        if linhas and abs(ret.top - linhas[-1].top) <= 8 * escala:
            continue
        linhas.append(ret)

    nomes = ("conta_interna", "tipo_cobranca", "portador", "vencimento")

    if len(linhas) >= 3:
        print("Campos da tela Novos Dados localizados pelo UIA.")
        campos = {}
        for nome, ret in zip(nomes, linhas[:4]):
            x, y = obter_centro(ret)
            campos[nome] = (int(x), int(y))

        # O campo de data pode nao ser exposto: calcula pela proporcao
        # da janela, na mesma coluna do campo Conta Interna.
        if "vencimento" not in campos:
            campos["vencimento"] = (
                campos["conta_interna"][0],
                int(
                    ret_janela.top
                    + altura * PROPORCOES_Y_NOVOS_DADOS["vencimento"]
                ),
            )
            print("Campo Vencimento posicionado por proporção da janela.")

        return campos

    print(
        "Campos da tela Novos Dados não reconhecidos pelo UIA. "
        "Usando posição relativa."
    )

    x = int(ret_janela.left + largura * PROPORCAO_X_CAMPOS_NOVOS_DADOS)
    campos = {
        nome: (x, int(ret_janela.top + altura * proporcao))
        for nome, proporcao in PROPORCOES_Y_NOVOS_DADOS.items()
    }

    for nome, (cx, cy) in campos.items():
        if not (
            ret_janela.left < cx < ret_janela.right
            and ret_janela.top < cy < ret_janela.bottom
        ):
            raise RuntimeError(
                f"Posição calculada do campo {nome} está fora da janela."
            )

    return campos


def digitar_no_campo(posicao, valor, descricao):
    x, y = posicao

    print(f"Preenchendo {descricao}: {valor}")

    pyautogui.click(x, y)
    time.sleep(0.4)
    pyautogui.hotkey("ctrl", "a")
    time.sleep(0.2)
    pyautogui.write(str(valor), interval=0.1)
    time.sleep(0.3)
    # Tab confirma o codigo e faz o Probus carregar a descricao.
    pyautogui.press("tab")
    time.sleep(0.8)


def posicionar_mouse_ok_novos_dados(janela):
    """
    Deixa o mouse parado sobre o botao OK da tela Novos Dados.
    Com CLICAR_OK_NOVOS_DADOS = True, clica no OK em seguida.
    """
    candidatos = []

    for controle in janela.descendants():
        try:
            if not controle_visivel_habilitado(controle):
                continue

            texto = normalizar(obter_nome_controle(controle).replace("&", ""))
            tipo = normalizar(obter_tipo_controle(controle))
            control_type = obter_control_type(controle)

            if texto == "ok" and (tipo == "button" or control_type == "button"):
                candidatos.append(controle)
        except Exception:
            continue

    if len(candidatos) == 1:
        x, y = obter_centro(candidatos[0].rectangle())
        x, y = int(x), int(y)
        print("Botão OK localizado pelo UIA.")
    else:
        ret = janela.rectangle()
        largura = ret.right - ret.left
        altura = ret.bottom - ret.top

        if largura <= 0 or altura <= 0:
            raise RuntimeError("Dimensões inválidas da tela Novos Dados.")

        x = int(ret.left + largura * PROPORCAO_X_OK_NOVOS_DADOS)
        y = int(ret.top + altura * PROPORCAO_Y_OK_NOVOS_DADOS)

        if not (ret.left < x < ret.right and ret.top < y < ret.bottom):
            raise RuntimeError("Posição calculada do OK fora da janela.")

        print(
            "Botão OK não reconhecido pelo UIA. "
            f"Usando posição relativa: X={x}, Y={y}"
        )

    pyautogui.moveTo(x, y, duration=0.4)

    if CLICAR_OK_NOVOS_DADOS:
        print("Mouse posicionado sobre o botão OK. Clicando em OK...")
        time.sleep(ESPERA_ANTES_OK_NOVOS_DADOS)
        pyautogui.click(x, y)
    else:
        print("Mouse posicionado sobre o botão OK. Clique manualmente.")

    return (x, y)


def digitar_data(posicao, valor):
    """
    Campo de data com mascara ("  /  /    "): ao clicar no meio do campo
    o cursor vai para o fim da mascara e nada e digitado. Por isso o
    campo e limpo e o cursor volta ao INICIO antes de digitar.
    """
    x, y = posicao

    print(f"Preenchendo Vencimento: {valor}")

    pyautogui.click(x, y)
    time.sleep(0.4)

    pyautogui.press("home")
    time.sleep(0.2)
    pyautogui.hotkey("shift", "end")
    time.sleep(0.2)
    pyautogui.press("delete")
    time.sleep(0.2)
    pyautogui.press("home")
    time.sleep(0.2)

    pyautogui.write(str(valor), interval=0.15)
    time.sleep(0.4)

    # Tab confirma a data.
    pyautogui.press("tab")
    time.sleep(0.8)


def preencher_novos_dados(janela, lote):
    restaurar_e_focar(janela)
    campos = localizar_campos_novos_dados(janela)

    digitar_no_campo(
        campos["conta_interna"], lote["conta_interna"], "Conta Interna"
    )

    if TIPO_COBRANCA_NOVOS_DADOS:
        digitar_no_campo(
            campos["tipo_cobranca"],
            TIPO_COBRANCA_NOVOS_DADOS,
            "Tipo Cobrança",
        )

    digitar_no_campo(campos["portador"], lote["portador"], "Portador")

    vencimento = lote.get("vencimento", "")

    if vencimento:
        valor = (
            vencimento.replace("/", "")
            if DIGITAR_VENCIMENTO_SO_NUMEROS
            else vencimento
        )
        digitar_data(campos["vencimento"], valor)
    else:
        print("Vencimento: sem data na coluna H — campo mantido em branco.")

    print("\nNovos Dados preenchidos.")
    posicionar_mouse_ok_novos_dados(janela)

    if not CLICAR_OK_NOVOS_DADOS:
        print(
            "Confira as descrições ao lado dos campos e clique em OK "
            "manualmente."
        )


def aguardar_fechar_novos_dados():
    desktop = Desktop(backend="uia")
    limite = time.time() + TEMPO_ESPERA_FECHAR_NOVOS_DADOS

    while time.time() < limite:
        if not desktop.windows(title_re=TITULO_NOVOS_DADOS):
            print("Tela Novos Dados fechada.")
            return True

        time.sleep(1)

    print("A tela Novos Dados continua aberta. Encerrando a espera.")
    return False


# ============================================================
# ETAPA 11 - EXECUCAO PRINCIPAL (UM LOTE POR VEZ)
# ============================================================

def emitir_boletos_do_lote(lote):
    """Chama emissao_boletos.py (pasta Emissão_Bol) para este lote."""
    if not EMITIR_APOS_NOVOS_DADOS:
        return

    if not SCRIPT_EMISSAO.exists():
        print(f"Script de emissão não encontrado: {SCRIPT_EMISSAO}")
        return

    if CONFIRMAR_ANTES_DE_EMITIR:
        resposta = input(
            "\nNovos Dados confirmado com OK? "
            "Enter = abrir a Emissão de Boletos | n = pular: "
        )

        if normalizar(resposta) in ("n", "nao"):
            print("Emissão de Boletos pulada para este lote.")
            return

    comando = [
        sys.executable,
        str(SCRIPT_EMISSAO),
        "--conta", lote["conta_interna"],
        "--de", lote["notas"][0],
        "--ate", lote["notas"][-1],
        "--linhas", ",".join(str(n) for n in lote["linhas"]),
    ]

    print("\nIniciando a Emissão de Boletos...")
    resultado = subprocess.run(comando)

    if resultado.returncode != 0:
        print(
            "A Emissão de Boletos terminou com erro "
            f"(código {resultado.returncode})."
        )


# ============================================================
# MENSAGEM "PROCESSAMENTO CONCLUIDO" E STATUS "EM ESPERA"
# Depois do OK da tela Novos Dados o Probus mostra "Processamento
# concluído!". O script confirma essa mensagem e, so entao, troca o
# Status das linhas do lote de "Pendente" para "Em Espera".
# ============================================================

STATUS_PENDENTE = "Pendente"
STATUS_EM_ESPERA = "Em Espera"
COLUNA_STATUS = "D"
TEXTO_MENSAGEM_PROCESSAMENTO = "processamento concluido"
TEMPO_DIAGNOSTICO_MENSAGEM = 15  # segundos ate gravar o diagnostico
ARQUIVO_DIAGNOSTICO_MENSAGEM = (
    Path(__file__).resolve().parent / "diagnostico_mensagem.txt"
)


class JanelaPorHandle:
    """Objeto minimo com .handle para escala_dpi."""

    def __init__(self, handle):
        self.handle = handle


def novos_dados_ja_aberto():
    return bool(
        Desktop(backend="uia").windows(title_re=TITULO_NOVOS_DADOS)
    )


def e_janela_pequena(janela):
    """Mensagem/dialogo (nao a janela principal do Probus)."""
    ret = janela.rectangle()
    escala = escala_dpi(janela)
    largura = ret.right - ret.left
    altura = ret.bottom - ret.top

    return 0 < largura <= 700 * escala and 0 < altura <= 400 * escala


def candidatas_mensagem():
    """Janelas pequenas de titulo 'Probus' (a caixa de mensagem)."""
    candidatas = []

    try:
        janelas = Desktop(backend="uia").windows()
    except Exception:
        return candidatas

    for janela in janelas:
        try:
            if normalizar(janela.window_text()) != "probus":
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
                nome = obter_nome_controle(controle).strip()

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
    texto pelo UIA, retorna a caixa 'Probus' pequena mesmo assim.
    """
    candidatas = candidatas_mensagem()

    for janela in candidatas:
        for texto in textos_da_janela(janela):
            if TEXTO_MENSAGEM_PROCESSAMENTO in normalizar(texto):
                return janela, True

    if candidatas:
        return candidatas[0], False

    return None


def primeiro_plano_e_mensagem_probus():
    """Alternativa sem UIA: caixa 'Probus' pequena em primeiro plano."""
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
        escala = escala_dpi(JanelaPorHandle(hwnd))

        return (
            normalizar(titulo.value) == "probus"
            and 0 < largura <= 700 * escala
            and 0 < altura <= 400 * escala
        )
    except Exception:
        return False


def gravar_diagnostico_janelas():
    linhas = ["Janelas de nivel superior visiveis:"]

    try:
        for janela in Desktop(backend="uia").windows():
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
        ARQUIVO_DIAGNOSTICO_MENSAGEM.write_text(
            "\n".join(linhas), encoding="utf-8"
        )
        print(f"Diagnóstico das janelas gravado em: {ARQUIVO_DIAGNOSTICO_MENSAGEM}")
    except Exception as erro:
        print(f"Não foi possível gravar o diagnóstico: {erro}")


def confirmar_mensagem(janela_mensagem):
    """Clica no OK da mensagem (ou Enter, que e o botao padrao)."""
    restaurar_e_focar(janela_mensagem)
    botoes = []

    try:
        for controle in janela_mensagem.descendants():
            try:
                nome = normalizar(
                    obter_nome_controle(controle).replace("&", "")
                )
                tipo = normalizar(obter_tipo_controle(controle))

                if nome == "ok" and (
                    tipo == "button"
                    or obter_control_type(controle) == "button"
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
        pyautogui.press("enter")
        print("Mensagem 'Processamento concluído!': Enter enviado.")

    time.sleep(0.8)


def aguardar_mensagem_processamento(tempo_limite):
    """
    Espera a mensagem 'Processamento concluído!' (aparece depois do OK da
    Novos Dados) e confirma. True = a mensagem apareceu e foi confirmada.
    False = Novos Dados fechou sem a mensagem (ex.: Cancelar) ou o tempo
    acabou.
    """
    print("\nAguardando a mensagem 'Processamento concluído!'...")
    if not CLICAR_OK_NOVOS_DADOS:
        print("(Confirme o OK da tela Novos Dados.)")
    inicio = time.time()
    limite = inicio + tempo_limite
    vistas_sem_texto = 0
    vistas_primeiro_plano = 0
    diagnostico_gravado = False

    while time.time() < limite:
        achado = localizar_mensagem_processamento()

        if achado is not None:
            janela, pelo_texto = achado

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
                    pyautogui.press("enter")
                    time.sleep(0.8)
                    return True
            else:
                vistas_primeiro_plano = 0

        if not novos_dados_ja_aberto():
            print("Novos Dados fechou sem a mensagem de processamento.")
            return False

        if (
            not diagnostico_gravado
            and time.time() - inicio >= TEMPO_DIAGNOSTICO_MENSAGEM
            and tempo_limite > 60
        ):
            # Espera longa: o usuario pode estar conferindo os campos.
            # Grava o diagnostico so se a caixa 'Probus' ja existir.
            if candidatas_mensagem():
                print("A mensagem ainda não foi reconhecida. Gravando diagnóstico...")
                gravar_diagnostico_janelas()
                diagnostico_gravado = True

        time.sleep(0.5)

    print("A mensagem de processamento não apareceu a tempo.")
    return False


def conectar_aba():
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


def marcar_status(linhas, novo_status, status_esperado=None):
    """
    Troca o Status (coluna D) das linhas informadas. Antes de gravar,
    confere se a linha continua com o status esperado (padrao "Pendente")
    e com NF.
    """
    if not linhas:
        return 0

    esperado = STATUS_PENDENTE if status_esperado is None else status_esperado

    aba = conectar_aba()
    dados = aba.get_all_values()
    atualizacoes = []

    for numero_linha in linhas:
        linha = (
            list(dados[numero_linha - 1])
            if len(dados) >= numero_linha
            else []
        )
        linha += [""] * max(0, 4 - len(linha))

        if normalizar(linha[3]) != normalizar(esperado):
            print(
                f"Linha {numero_linha}: status mudou para "
                f"'{linha[3]}'. Não alterada."
            )
            continue

        if not str(linha[1]).strip():
            print(f"Linha {numero_linha}: sem NF. Não alterada.")
            continue

        atualizacoes.append({
            "range": f"{COLUNA_STATUS}{numero_linha}",
            "values": [[novo_status]],
        })

    if not atualizacoes:
        print("Nenhuma linha para atualizar.")
        return 0

    aba.batch_update(atualizacoes, value_input_option="USER_ENTERED")
    print(f"Status '{novo_status}' gravado em {len(atualizacoes)} linha(s).")
    return len(atualizacoes)


def atualizar_status_em_espera(linhas, status_esperado=None):
    try:
        marcar_status(linhas, STATUS_EM_ESPERA, status_esperado)
    except Exception as erro:
        print(f"Não foi possível atualizar o status na planilha: {erro}")
        telas.registrar_problema(
            f"Status não atualizado para '{STATUS_EM_ESPERA}' nas linhas "
            f"{', '.join(str(n) for n in linhas)} da planilha: {erro}"
        )
        print(
            f"Troque manualmente para '{STATUS_EM_ESPERA}' as linhas: "
            f"{', '.join(str(n) for n in linhas)}."
        )


def processar_lote(janela_probus, lote, linhas_a_marcar=None):
    janela_boletos = abrir_alteracao_boletos(janela_probus)
    garantir_tamanho_normal(janela_boletos)

    # 1. Documento inicial/final (menor e maior NF do lote).
    posicionar_mouse_documento(janela_boletos, lote["notas"])

    # 2. Tipo de Cobranca > Selecionar (8o RadioButton).
    radio_selecionar = localizar_radio_selecionar_cobranca(janela_boletos)

    restaurar_e_focar(janela_boletos)

    print("\nSelecionando Tipo de Cobrança > Selecionar...")

    try:
        radio_selecionar.click_input()
        time.sleep(0.8)
    except Exception as erro:
        raise RuntimeError(
            "Não foi possível selecionar o oitavo RadioButton "
            f"de Tipo de Cobrança: {erro}"
        )

    # 3. Digita BS e pesquisa.
    campo_cobranca = localizar_campo_tipo_cobranca(
        janela_boletos, radio_selecionar
    )
    preencher_tipo_cobranca(janela_boletos, campo_cobranca)
    clicar_pesquisar(janela_boletos)

    # 4. Confere os titulos encontrados.
    quantidade = ler_titulos_encontrados(janela_boletos)

    if quantidade is None and grade_sem_dados(janela_boletos):
        quantidade = 0

    if quantidade is None:
        print(
            "\nNão foi possível ler a quantidade de títulos encontrados "
            "(o Probus não expõe esse texto). Confira na tela."
        )
    else:
        print(
            f"\nTítulos encontrados: {quantidade} "
            f"(NFs do lote: {len(lote['notas'])})"
        )

        if quantidade == 0:
            print(
                "Nenhum título encontrado para este lote. "
                "Nada foi selecionado nem confirmado."
            )
            return

    # 5. Selecionar Todos -> OK (abre a tela Novos Dados).
    if CLICAR_SELECIONAR_TODOS:
        clicar_botao_base(
            janela_boletos,
            "Selecionar Todos",
            PROPORCAO_X_BOTAO_SELECIONAR_TODOS,
            "Selecionar Todos",
        )
        time.sleep(0.8)

    if CLICAR_OK_PARCELAS:
        clicar_botao_base(
            janela_boletos,
            "OK",
            PROPORCAO_X_BOTAO_OK,
            "OK (Alteração de Parcelas em Lote)",
        )
    else:
        print("\nConfirme o OK manualmente na tela do Probus.")

    # 6. Abre Novos Dados -> preenche Conta Interna / Tipo / Portador.
    janela_novos_dados = aguardar_novos_dados()
    preencher_novos_dados(janela_novos_dados, lote)

    # Voce confirma o OK; o Probus mostra "Processamento concluido!" e o
    # script confirma a mensagem. So com ela o lote vale como concluido.
    concluido = aguardar_mensagem_processamento(
        TEMPO_ESPERA_FECHAR_NOVOS_DADOS
    )
    fechou = aguardar_fechar_novos_dados()

    if concluido and fechou:
        atualizar_status_em_espera(
            lote["linhas"] if linhas_a_marcar is None else linhas_a_marcar
        )
    else:
        telas.registrar_problema(
            "Lote não confirmado (Novos Dados cancelada ou sem mensagem): "
            f"NFs {', '.join(lote['notas'])} — status da planilha NÃO alterado."
        )
        print(
            "Lote não confirmado (Novos Dados cancelada ou sem mensagem): "
            "o status da planilha NÃO foi alterado."
        )

    # 7. Novos Dados confirmado -> Emissao de Boletos.
    if fechou and concluido:
        emitir_boletos_do_lote(lote)


def main():
    print("=" * 60)
    print("AUTOMAÇÃO DE BOLETOS - PROBUS")
    print("=" * 60)

    try:
        buscar_notas_fiscais()
        preencher_vencimentos()
        lotes = ler_lotes()

        if not lotes:
            print("\nNenhuma operação necessária no Probus.")
            telas.processo_finalizado(
                "Alteração de Boletos",
                "Nenhuma operação necessária no Probus.",
            )
            return

        janela_probus = localizar_probus()

        for indice, lote in enumerate(lotes, start=1):
            print("\n" + "=" * 60)
            print(
                f"LOTE {indice}/{len(lotes)} - "
                f"{lote['banco'] or 'sem banco'} | "
                f"Conta Interna {lote['conta_interna']} | "
                f"Portador {lote['portador']}"
            )
            print(f"NFs: {', '.join(lote['notas'])}")
            print("=" * 60)

            if lote["intrusas"]:
                print(
                    "ATENÇÃO: o intervalo de documentos "
                    f"{lote['notas'][0]} a {lote['notas'][-1]} inclui "
                    "NFs pendentes de OUTRO lote (ou com várias "
                    "parcelas, ignoradas aqui): "
                    f"{', '.join(str(n) for n in lote['intrusas'])}."
                )
                print(
                    "Elas podem aparecer na pesquisa do Probus e receber "
                    "a Conta Interna/Portador deste lote."
                )
                resposta = input("Continuar com este lote? (s/N): ")

                if normalizar(resposta) not in ("s", "sim"):
                    print("Lote ignorado.")
                    telas.registrar_problema(
                        f"Lote {indice} ignorado (NFs "
                        f"{', '.join(lote['notas'])}): intervalo com NFs "
                        "de outro lote."
                    )
                    continue

            # Linhas que tambem estao em lotes seguintes (NF de uma linha
            # dividida em lotes) so viram "Em Espera" no ultimo deles.
            proximas = set()
            for outro in lotes[indice:]:
                proximas.update(outro["linhas"])

            processar_lote(
                janela_probus,
                lote,
                [n for n in lote["linhas"] if n not in proximas],
            )

            if indice < len(lotes):
                input(
                    "\nLote concluído. Pressione Enter para iniciar "
                    "o próximo lote..."
                )

        print("\n" + "=" * 60)
        print("ETAPAS CONCLUÍDAS.")
        print("=" * 60)
        print(f"Lotes processados: {len(lotes)}")
        print("A coluna E da planilha não foi alterada.")
        print(
            "O OK da tela Novos Dados é confirmado "
            + ("automaticamente." if CLICAR_OK_NOVOS_DADOS else "manualmente.")
        )
        print("=" * 60)

        telas.processo_finalizado("Alteração de Boletos")

    except (AutomacaoCancelada, KeyboardInterrupt) as motivo:
        print("\n" + "=" * 60)
        print("AUTOMAÇÃO CANCELADA")
        print("=" * 60)
        print(motivo or "Cancelada pelo usuário.")
        print("Os lotes seguintes NÃO foram processados.")
        print("Nada foi alterado na planilha. Confira o Probus antes de")
        print("rodar novamente.")
        print("=" * 60)

        telas.erro_no_processo(
            "Alteração de Boletos",
            motivo or "Cancelada pelo usuário.",
            cancelado=True,
        )

    except Exception as erro:
        print("\n" + "=" * 60)
        print("ERRO NA AUTOMAÇÃO")
        print("=" * 60)
        print(erro)
        telas.erro_no_processo("Alteração de Boletos", erro)
        raise


# ============================================================
# INICIALIZACAO
# ============================================================

if __name__ == "__main__":
    main()
