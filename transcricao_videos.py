"""
Transcrição de arquivos de vídeo e áudio (mp4, mkv, avi, mov, mp3, wav, m4a...).

Fluxo para cada arquivo:
  1. extrai o áudio (mono, 16 kHz) para `audio_extraído/<nome>.wav`  (via ffmpeg)
  2. corta o áudio nas pausas naturais da fala (sem cortar palavras ao meio)
  3. transcreve cada trecho e salva `transcrição/<nome>.txt`

Aceita arquivos, PASTAS (inclusive com subpastas) e LINKS de aulas online
(YouTube, Vimeo, Google Drive...), caso em que só o áudio é baixado.

Uso:
    python transcricao_videos.py                         # tudo em video_transcrição/
    python transcricao_videos.py reuniao.mp4 aula.mp3    # arquivos específicos
    python transcricao_videos.py cursos/python          # uma pasta inteira (recursivo)
    python transcricao_videos.py https://youtu.be/XXXX   # um link
    python transcricao_videos.py --lista links.txt       # vários links (um por linha)
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from pathlib import Path

from baixador import baixar_audio, eh_url
from transcritor import (
    TAXA_ALVO,
    ErroTranscricao,
    Segmentador,
    criar_motor,
    formatar_tempo,
    ler_wav_mono,
    reamostrar,
)

BASE = Path(__file__).resolve().parent
PASTA_VIDEO = BASE / "video_transcrição"
PASTA_AUDIO = BASE / "audio_extraído"
PASTA_TRANSCRICAO = BASE / "transcrição"

EXT_VIDEO = {".mp4", ".mkv", ".avi", ".mov", ".webm", ".m4v", ".flv", ".wmv"}
EXT_AUDIO = {".mp3", ".wav", ".m4a", ".aac", ".ogg", ".opus", ".flac", ".wma"}
EXTENSOES = EXT_VIDEO | EXT_AUDIO


def localizar_ffmpeg() -> str:
    """Usa o ffmpeg embutido no pacote imageio-ffmpeg; se faltar, o ffmpeg do sistema."""
    try:
        import imageio_ffmpeg

        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        pass
    achado = shutil.which("ffmpeg")
    if achado:
        return achado
    raise RuntimeError(
        "ffmpeg não encontrado. Instale as dependências com `pip install -r requirements.txt` "
        "(o pacote imageio-ffmpeg já traz o ffmpeg) ou instale o ffmpeg no sistema."
    )


def extrair_audio(caminho_midia: Path, caminho_wav: Path) -> None:
    """Converte qualquer vídeo/áudio em WAV mono 16 kHz. Levanta RuntimeError se falhar."""
    caminho_wav.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        localizar_ffmpeg(), "-y", "-v", "error",
        "-i", str(caminho_midia),
        "-vn", "-ac", "1", "-ar", str(TAXA_ALVO), "-c:a", "pcm_s16le",
        str(caminho_wav),
    ]
    resultado = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if resultado.returncode != 0 or not caminho_wav.exists():
        caminho_wav.unlink(missing_ok=True)  # não deixa WAV parcial/corrompido
        erro = resultado.stderr or ""
        if "does not contain any stream" in erro or "Stream map" in erro:
            raise RuntimeError("o arquivo não tem faixa de áudio (é um vídeo mudo?)")
        linhas = erro.strip().splitlines()
        raise RuntimeError(f"ffmpeg não conseguiu extrair o áudio ({linhas[-1] if linhas else 'sem detalhes'})")


def processar_arquivo(caminho: Path, motor, args, nome_base: str | None = None) -> bool:
    nome_base = nome_base or caminho.stem
    caminho_wav = PASTA_AUDIO / f"{nome_base}.wav"
    caminho_txt = PASTA_TRANSCRICAO / f"{nome_base}.txt"

    if caminho_txt.exists() and not args.refazer:
        print(f"Já transcrito, pulando: {nome_base} (use --refazer para refazer)")
        return True

    print(f"\n=== {nome_base} ===")
    print("1/3 Extraindo áudio...")
    try:
        extrair_audio(caminho, caminho_wav)
    except RuntimeError as e:
        print(f"    ERRO: {e}")
        return False

    print("2/3 Detectando trechos de fala...")
    audio, taxa = ler_wav_mono(caminho_wav)
    if len(audio) == 0:
        print("    ERRO: o arquivo não tem áudio.")
        return False
    seg = Segmentador(taxa, limiar_min_db=args.limiar_db)
    trechos = seg.alimentar(audio) + seg.finalizar()
    duracao = len(audio) / taxa
    print(f"    {len(trechos)} trecho(s) em {formatar_tempo(duracao)} de áudio")
    if not trechos:
        print("    Nenhuma fala detectada. Se o áudio é baixo, tente --limiar-db -58.")

    print("3/3 Transcrevendo...")
    linhas, falhas = [], 0
    for i, trecho in enumerate(trechos, 1):
        marca = formatar_tempo(trecho.t_inicio)
        try:
            texto = motor.transcrever(reamostrar(trecho.audio, trecho.taxa))
        except ErroTranscricao as e:
            falhas += 1
            texto = f"[trecho não transcrito - falha de rede/serviço: {e}]"
        print(f"    [{i}/{len(trechos)}] {marca} {texto[:70]}")
        if texto:
            linhas.append((marca, texto))

    PASTA_TRANSCRICAO.mkdir(parents=True, exist_ok=True)
    with open(caminho_txt, "w", encoding="utf-8") as f:
        if args.sem_timestamps:
            f.write(" ".join(t for _, t in linhas) + "\n")
        else:
            f.writelines(f"[{m}] {t}\n" for m, t in linhas)

    aviso = f" ({falhas} trecho(s) com falha de rede, rode de novo com --refazer)" if falhas else ""
    print(f"Transcrição salva em: {caminho_txt}{aviso}")
    return falhas == 0


def _nome_unico(raiz: Path, arquivo: Path) -> str:
    """'Curso/Modulo 1/aula.mp4' -> 'Modulo 1 - aula' (evita sobrescrever aulas de mesmo nome)."""
    partes = arquivo.relative_to(raiz).with_suffix("").parts
    return " - ".join(partes)


def _varrer_pasta(pasta: Path) -> tuple[list[tuple[Path, str]], int]:
    itens, ignorados = [], 0
    for arq in sorted(pasta.rglob("*")):
        if not arq.is_file():
            continue
        if arq.suffix.lower() in EXTENSOES:
            itens.append((arq, _nome_unico(pasta, arq)))
        else:
            ignorados += 1
    return itens, ignorados


def montar_lista(args) -> tuple[list[tuple[Path, str]], int]:
    """
    Resolve o que foi pedido (arquivos, pastas, links) em uma lista de (arquivo, nome_base).
    Devolve também quantas fontes falharam antes mesmo de transcrever (link ruim, arquivo ausente).
    """
    fontes = list(args.arquivos)
    if args.lista:
        try:
            with open(args.lista, encoding="utf-8-sig") as f:
                fontes += [l.strip() for l in f if l.strip() and not l.lstrip().startswith("#")]
        except OSError as e:
            print(f"Não consegui ler a lista '{args.lista}': {e}")
            return [], 1
    if not fontes:
        PASTA_VIDEO.mkdir(parents=True, exist_ok=True)
        fontes = [str(PASTA_VIDEO)]

    itens: list[tuple[Path, str]] = []
    falhas = ignorados = 0
    for fonte in fontes:
        if eh_url(fonte):
            print(f"\nBaixando áudio: {fonte}")
            try:
                for arq in baixar_audio(
                    fonte, PASTA_VIDEO, ffmpeg=_ffmpeg_ou_none(), playlist=args.playlist,
                    cookies_navegador=args.cookies_navegador, arquivo_cookies=args.cookies,
                ):
                    itens.append((arq, arq.stem))
            except RuntimeError as e:
                print(f"    ERRO ao baixar: {e}")
                falhas += 1
            continue

        caminho = Path(fonte)
        if caminho.is_dir():
            achados, ign = _varrer_pasta(caminho)
            itens += achados
            ignorados += ign
        elif caminho.is_file():
            itens.append((caminho, caminho.stem))
        else:
            print(f"Arquivo ou pasta não encontrado: {fonte}")
            falhas += 1

    if ignorados:
        print(f"({ignorados} arquivo(s) de outros tipos ignorados: legendas, PDFs, etc.)")
    return itens, falhas


def _ffmpeg_ou_none():
    try:
        return localizar_ffmpeg()
    except RuntimeError:
        return None


def main(argv=None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    p = argparse.ArgumentParser(description="Transcreve vídeos e áudios para texto.")
    p.add_argument("arquivos", nargs="*",
                   help="Arquivos, pastas ou links (padrão: pasta video_transcrição)")
    p.add_argument("--lista", help="Arquivo .txt com um link ou caminho por linha")
    p.add_argument("--playlist", action="store_true",
                   help="Se o link for de uma playlist/curso, baixar TODOS os vídeos dela")
    p.add_argument("--cookies-navegador", metavar="NAVEGADOR",
                   help="Usa o login do navegador (chrome, firefox, edge, brave...) para aulas que exigem conta")
    p.add_argument("--cookies", metavar="ARQUIVO", help="Arquivo cookies.txt (alternativa ao anterior)")
    p.add_argument("--idioma", default="pt-BR")
    p.add_argument("--motor", choices=["google", "whisper"], default="google",
                   help="google = online e gratuito; whisper = local/offline, mais preciso")
    p.add_argument("--modelo-whisper", default="small")
    p.add_argument("--limiar-db", type=float, default=-48.0,
                   help="Volume mínimo (dBFS) para considerar fala (padrão -48)")
    p.add_argument("--sem-timestamps", action="store_true", help="Salvar como texto corrido")
    p.add_argument("--refazer", action="store_true", help="Refazer mesmo se o .txt já existir")
    args = p.parse_args(argv)

    PASTA_AUDIO.mkdir(parents=True, exist_ok=True)
    PASTA_TRANSCRICAO.mkdir(parents=True, exist_ok=True)

    itens, falhas_previas = montar_lista(args)
    if not itens:
        if not falhas_previas:
            print(f"Nenhum vídeo/áudio encontrado. Coloque arquivos em: {PASTA_VIDEO}")
        return 1 if falhas_previas else 0

    try:
        motor = criar_motor(args.motor, args.idioma, args.modelo_whisper)
    except RuntimeError as e:
        print(f"Erro: {e}")
        return 1

    resultados = [False] * falhas_previas
    for arq, nome_base in itens:
        resultados.append(processar_arquivo(arq, motor, args, nome_base))

    ok = sum(resultados)
    print(f"\nResumo: {ok} de {len(resultados)} item(ns) concluído(s) sem erros.")
    return 0 if ok == len(resultados) else 1


if __name__ == "__main__":
    sys.exit(main())
