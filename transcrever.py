"""
PONTO DE ENTRADA ÚNICO: escolha a situação e o programa configura o resto.

    python transcrever.py                 # menu
    python transcrever.py reuniao         # reunião online: microfone + áudio do computador
    python transcrever.py aula            # aula/vídeo que está tocando agora: só o áudio do PC
    python transcrever.py arquivo X       # arquivo, pasta ou link (X pode ser vários)
    python transcrever.py testar          # diagnóstico do áudio

Qualquer opção extra é repassada ao programa escolhido, por exemplo:
    python transcrever.py aula --motor whisper
    python transcrever.py arquivo "D:\\Cursos" --motor whisper --refazer
"""

from __future__ import annotations

import importlib.util
import sys

COMANDOS = ("reuniao", "aula", "arquivo", "testar")


def _whisper_instalado() -> bool:
    return importlib.util.find_spec("faster_whisper") is not None


def _perguntar(texto: str, validas: tuple[str, ...], padrao: str | None = None) -> str:
    while True:
        resposta = input(texto).strip()
        if not resposta and padrao is not None:
            return padrao
        if resposta in validas:
            return resposta
        print(f"  Digite uma das opções: {', '.join(validas)}")


def _escolher_motor(argv_extra: list[str]) -> list[str]:
    """Pergunta o motor só se o Whisper estiver instalado e o usuário não tiver indicado um."""
    if "--motor" in argv_extra:
        return []
    if not _whisper_instalado():
        print("\n(Dica: para transcrição mais precisa e offline, instale: pip install faster-whisper)")
        return []
    print("\nMotor de transcrição:")
    print("  1) Whisper  - roda no seu PC, mais preciso com termos técnicos (recomendado)")
    print("  2) Google   - online e gratuito, mais rápido mas erra mais")
    return ["--motor", "whisper"] if _perguntar("Escolha [1]: ", ("1", "2"), "1") == "1" else []


def _menu() -> tuple[str, list[str]] | None:
    print("=" * 62)
    print(" TRANSCRITOR - o que você quer transcrever?")
    print("=" * 62)
    print(" 1) REUNIÃO: online (Meet, Zoom, Teams...)")
    print("      -> grava seu microfone + o áudio do computador, identificados")
    print(" 2) Vídeo/Áudio que estou assistindo agora (online ou no PC)")
    print("      -> grava só o áudio do computador, sem microfone")
    print(" 3) ARQUIVO de áudio/vídeo: PASTA de aulas ou LINK para baixar")
    print(" 4) Testar áudio: (diagnóstico)")
    print(" 0) Sair")
    opcao = _perguntar("\nEscolha: ", ("0", "1", "2", "3", "4"))
    if opcao == "0":
        return None
    if opcao == "4":
        return "testar", ["--testar"]
    if opcao == "3":
        alvo = input(
            "\nCole o caminho do arquivo/pasta ou o link\n"
            "(Enter = arquivos da pasta video_transcrição; arquivo .txt = lista de links): "
        ).strip().strip('"').strip("'")
        extra: list[str] = []
        if alvo.lower().endswith(".txt"):
            extra = ["--lista", alvo]
        elif alvo:
            extra = [alvo]
        return "arquivo", extra
    return ("reuniao" if opcao == "1" else "aula"), []


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    argv = list(sys.argv[1:] if argv is None else argv)

    if argv and argv[0] in COMANDOS:
        comando, resto, interativo = argv[0], argv[1:], False
    elif argv and argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0
    elif argv:
        print(f"Comando desconhecido: {argv[0]}\nUse: {', '.join(COMANDOS)} (ou rode sem argumentos para o menu)")
        return 2
    else:
        escolha = _menu()
        if escolha is None:
            return 0
        comando, resto = escolha
        interativo = True

    if comando in ("reuniao", "aula") and interativo:
        resto = resto + _escolher_motor(resto)
    if comando == "arquivo" and interativo:
        resto = resto + _escolher_motor(resto)

    # Importa só o necessário (o modo arquivo funciona em qualquer SO, sem o pyaudiowpatch).
    if comando == "arquivo":
        import transcricao_videos

        return transcricao_videos.main(resto)
    if comando == "testar":
        import listar_dispositivos

        return listar_dispositivos.main(resto)

    import transcricao_reunioes

    return transcricao_reunioes.main(["--modo", comando] + resto)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print("\nEncerrado.")
        sys.exit(130)
