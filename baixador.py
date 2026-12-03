"""
Baixa apenas o ÁUDIO de aulas/vídeos online a partir de um link, para transcrever.

Usa o yt-dlp, que suporta YouTube, Vimeo, Google Drive, Dailymotion, links diretos
para arquivos e centenas de outras plataformas. Só o áudio é baixado (rápido e leve).

O que NÃO funciona: conteúdo protegido por DRM (ex.: Netflix, e muitos cursos pagos).
Para esses casos, use a captura ao vivo:
    python transcricao_reunioes.py --sem-microfone
"""

from __future__ import annotations

from pathlib import Path


class _LogMudo:
    """Silencia o log interno do yt-dlp (nós mostramos mensagens próprias, mais claras)."""

    def debug(self, msg): pass
    def info(self, msg): pass
    def warning(self, msg): pass
    def error(self, msg): pass


def _progresso(d: dict) -> None:
    if d.get("status") == "downloading":
        pct = (d.get("_percent_str") or "").strip()
        print(f"\r    baixando áudio... {pct}   ", end="", flush=True)
    elif d.get("status") == "finished":
        print("\r    download concluído.            ")


def eh_url(texto: str) -> bool:
    return str(texto).strip().lower().startswith(("http://", "https://"))


def _coletar_arquivos(info: dict | None) -> list[Path]:
    """Percorre o resultado do yt-dlp (vídeo único ou playlist, inclusive aninhada)."""
    if not info:
        return []
    if info.get("entries"):
        achados: list[Path] = []
        for entrada in info["entries"]:
            achados += _coletar_arquivos(entrada)
        return achados
    return [Path(d["filepath"]) for d in (info.get("requested_downloads") or []) if d.get("filepath")]


def baixar_audio(
    url: str,
    pasta: Path,
    ffmpeg: str | None = None,
    playlist: bool = False,
    cookies_navegador: str | None = None,
    arquivo_cookies: str | None = None,
) -> list[Path]:
    """
    Baixa o áudio de `url` para `pasta` e devolve os arquivos baixados.
    Levanta RuntimeError com mensagem amigável se não for possível.
    """
    try:
        import yt_dlp
        from yt_dlp.utils import DownloadError
    except ImportError as e:
        raise RuntimeError(
            "Para baixar de links instale o yt-dlp:\n    pip install yt-dlp"
        ) from e

    pasta.mkdir(parents=True, exist_ok=True)
    opcoes: dict = {
        "format": "bestaudio/best",
        "outtmpl": str(pasta / "%(title).80B [%(id)s].%(ext)s"),
        "noplaylist": not playlist,
        "windowsfilenames": True,  # nomes válidos no Windows
        "ignoreerrors": playlist,  # numa playlist, um vídeo ruim não derruba os outros
        "logger": _LogMudo(),
        "progress_hooks": [_progresso],
    }
    if ffmpeg:
        opcoes["ffmpeg_location"] = ffmpeg
    if cookies_navegador:
        opcoes["cookiesfrombrowser"] = (cookies_navegador,)
    if arquivo_cookies:
        opcoes["cookiefile"] = str(arquivo_cookies)

    try:
        with yt_dlp.YoutubeDL(opcoes) as ydl:
            info = ydl.extract_info(url, download=True)
    except DownloadError as e:
        raise RuntimeError(_mensagem_amigavel(str(e))) from e

    arquivos = [a for a in _coletar_arquivos(info) if a.exists()]
    if not arquivos:
        raise RuntimeError("nada foi baixado (link sem áudio, privado ou indisponível)")
    return arquivos


def _mensagem_amigavel(erro: str) -> str:
    e = erro.lower()
    if "drm" in e:
        return (
            "este conteúdo tem proteção DRM e não pode ser baixado. "
            "Toque o vídeo no navegador e use: python transcricao_reunioes.py --sem-microfone"
        )
    if any(t in e for t in ("sign in", "log in", "login", "private", "members", "cookies")):
        return (
            "o vídeo exige login. Entre na plataforma no navegador e tente de novo com "
            "--cookies-navegador chrome (ou firefox, edge...)"
        )
    if "unsupported url" in e:
        return (
            "link não suportado. Se for uma página de curso, abra o vídeo e copie o link "
            "do player. Como alternativa, use --sem-microfone no modo ao vivo"
        )
    if "http error 404" in e or "not found" in e:
        return "link não encontrado (404). Confira o endereço"
    if any(t in e for t in ("failed to resolve", "name or service not known", "getaddrinfo",
                            "connection refused", "timed out", "unable to download webpage")):
        return "não consegui acessar o endereço. Confira a internet e se o link está correto"
    ultima = erro.strip().splitlines()[-1] if erro.strip() else "erro desconhecido"
    ultima = ultima.removeprefix("ERROR: ")[:200]
    return (
        f"{ultima}\n    Se o erro persistir, atualize o yt-dlp: pip install -U yt-dlp "
        "(as plataformas mudam com frequência)"
    )
