# -*- coding: utf-8 -*-
"""
telas.py - janelas de aviso dos mains (processo finalizado / erro).

Uso nos mains:
    import telas
    telas.registrar_problema("texto")        # ocorrencia que NAO parou o processo
    telas.processo_finalizado("Alteração de Boletos")
    telas.erro_no_processo("Alteração de Boletos", erro)

- processo_finalizado: mostra "Processo finalizado: <nome>". Se houve
  ocorrencias registradas durante o processo (coisas que seguiram em frente
  mas merecem conferencia), elas aparecem listadas na mesma tela.
- erro_no_processo: mostra uma tela identificando o erro quando o processo
  PARA (erro, cancelamento), junto com as ocorrencias ja registradas.

A janela usa tkinter (ja vem com o Python). Se nao der para abrir, usa a
caixa de mensagem do Windows e, em ultimo caso, so imprime no terminal.
Nenhuma funcao daqui levanta erro: um problema na janela nunca derruba o robo.
"""

import ctypes
import traceback

_problemas = []


# ============================================================
# OCORRENCIAS QUE NAO PARAM O PROCESSO
# ============================================================

def registrar_problema(texto):
    """Guarda uma ocorrencia para ser mostrada na tela final."""
    texto = " ".join(str(texto).split())

    if texto and texto not in _problemas:
        _problemas.append(texto)


def problemas_registrados():
    return list(_problemas)


# ============================================================
# JANELA
# ============================================================

def _janela_tk(titulo, cabecalho, corpo, tipo):
    import tkinter as tk
    from tkinter import ttk

    cores = {
        "ok": "#1b7f3b",
        "aviso": "#b26a00",
        "erro": "#b3261e",
    }

    raiz = tk.Tk()
    raiz.title(titulo)
    raiz.resizable(False, False)
    raiz.attributes("-topmost", True)

    quadro = ttk.Frame(raiz, padding=18)
    quadro.pack(fill="both", expand=True)

    tk.Label(
        quadro,
        text=cabecalho,
        font=("Segoe UI", 14, "bold"),
        fg=cores.get(tipo, "#000000"),
        wraplength=520,
        justify="left",
    ).pack(anchor="w")

    if corpo:
        linhas = corpo.count("\n") + 1
        caixa = tk.Text(
            quadro,
            width=70,
            height=min(max(linhas, 4), 16),
            wrap="word",
            font=("Consolas", 10),
            relief="solid",
            borderwidth=1,
        )
        caixa.insert("1.0", corpo)
        caixa.configure(state="disabled")
        caixa.pack(pady=(12, 0), fill="both", expand=True)

    botao = ttk.Button(quadro, text="OK", command=raiz.destroy)
    botao.pack(pady=(14, 0))
    botao.focus_set()
    raiz.bind("<Return>", lambda _e: raiz.destroy())
    raiz.bind("<Escape>", lambda _e: raiz.destroy())

    raiz.update_idletasks()
    largura = raiz.winfo_reqwidth()
    altura = raiz.winfo_reqheight()
    x = (raiz.winfo_screenwidth() - largura) // 2
    y = (raiz.winfo_screenheight() - altura) // 3
    raiz.geometry(f"+{x}+{y}")

    try:
        import winsound
        winsound.MessageBeep(
            winsound.MB_ICONHAND if tipo == "erro" else winsound.MB_ICONASTERISK
        )
    except Exception:
        pass

    raiz.lift()
    raiz.focus_force()
    raiz.mainloop()


def _caixa_windows(titulo, cabecalho, corpo, tipo):
    icone = {"ok": 0x40, "aviso": 0x30, "erro": 0x10}.get(tipo, 0x40)
    # MB_SETFOREGROUND (0x10000) | MB_TOPMOST (0x40000)
    texto = cabecalho + (("\n\n" + corpo) if corpo else "")
    ctypes.windll.user32.MessageBoxW(
        0, texto, titulo, icone | 0x10000 | 0x40000
    )


def _exibir(titulo, cabecalho, corpo="", tipo="ok"):
    # Sempre deixa registrado no terminal tambem.
    print("\n" + "=" * 60)
    print(cabecalho)
    if corpo:
        print(corpo)
    print("=" * 60)

    for tentativa in (_janela_tk, _caixa_windows):
        try:
            tentativa(titulo, cabecalho, corpo, tipo)
            return
        except Exception:
            continue


# ============================================================
# TELAS PUBLICAS
# ============================================================

def _texto_ocorrencias():
    if not _problemas:
        return ""

    itens = "\n".join(f"• {p}" for p in _problemas)
    return f"Ocorrências durante o processo ({len(_problemas)}):\n{itens}"


def processo_finalizado(nome, observacao=None):
    """Tela de fim normal. Lista as ocorrencias registradas, se houver."""
    partes = []

    if observacao:
        partes.append(str(observacao))

    ocorrencias = _texto_ocorrencias()
    tem_ocorrencias = bool(ocorrencias)

    if ocorrencias:
        partes.append(ocorrencias)

    try:
        _exibir(
            "Processo finalizado",
            f"Processo finalizado: {nome}",
            "\n\n".join(partes),
            "aviso" if tem_ocorrencias else "ok",
        )
    finally:
        _problemas.clear()


def erro_no_processo(nome, erro, cancelado=False):
    """
    Tela quando o processo PARA. `erro` pode ser uma excecao ou um texto.
    cancelado=True para cancelamentos (usuario / mensagem nao reconhecida).
    """
    partes = []

    if isinstance(erro, BaseException):
        descricao = f"{type(erro).__name__}: {erro}".strip().rstrip(":")
        partes.append(f"Erro: {descricao}")

        try:
            quadros = traceback.extract_tb(erro.__traceback__)
            if quadros:
                ultimo = quadros[-1]
                nome_arquivo = str(ultimo.filename).replace("\\", "/").split("/")[-1]
                partes.append(
                    f"Onde: {nome_arquivo}, linha {ultimo.lineno}, "
                    f"função {ultimo.name}()"
                )
        except Exception:
            pass
    else:
        partes.append(f"Motivo: {erro or 'cancelado pelo usuário'}")

    ocorrencias = _texto_ocorrencias()

    if ocorrencias:
        partes.append(ocorrencias)

    partes.append(
        "Confira o Probus e a planilha antes de rodar novamente."
    )

    cabecalho = (
        f"Processo cancelado: {nome}"
        if cancelado
        else f"Processo interrompido por erro: {nome}"
    )

    try:
        _exibir(
            "Erro - " + nome,
            cabecalho,
            "\n\n".join(partes),
            "aviso" if cancelado else "erro",
        )
    finally:
        _problemas.clear()
