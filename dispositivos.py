"""
Descoberta automática de dispositivos de áudio (Windows / WASAPI) e captura.

Por que isto existe:
  Os IDs dos dispositivos (1, 14, 19...) MUDAM quando você pluga um fone,
  troca a saída de som, reinicia o PC ou usa outro computador. Por isso o
  script nunca deve ter IDs fixos: ele pergunta ao Windows qual é o
  microfone e a saída de som padrão naquele momento.
"""

from __future__ import annotations

import queue

try:
    import pyaudiowpatch as pyaudio
except ImportError:  # outro SO ou pacote não instalado
    pyaudio = None


MENSAGEM_SEM_PYAUDIO = (
    "Este modo captura o áudio do computador via WASAPI loopback e só funciona no Windows.\n"
    "Instale a dependência com:\n"
    "    pip install PyAudioWPatch\n"
    "Para transcrever arquivos de vídeo/áudio (qualquer SO) use transcricao_videos.py."
)


def exigir_pyaudio():
    if pyaudio is None:
        raise RuntimeError(MENSAGEM_SEM_PYAUDIO)


# --------------------------------------------------------------------------
# Listagem
# --------------------------------------------------------------------------
def listar_wasapi(pa) -> dict:
    """Agrupa os dispositivos WASAPI em entradas (microfones), saídas e loopbacks."""
    exigir_pyaudio()
    entradas, saidas, loopbacks = [], [], []
    try:
        gerador = pa.get_device_info_generator_by_host_api(host_api_type=pyaudio.paWASAPI)
        for info in gerador:
            if info.get("isLoopbackDevice"):
                loopbacks.append(info)
            elif info["maxInputChannels"] > 0:
                entradas.append(info)
            elif info["maxOutputChannels"] > 0:
                saidas.append(info)
    except OSError as e:
        raise RuntimeError(
            "WASAPI indisponível neste sistema. Este modo exige Windows 10/11."
        ) from e
    return {"entradas": entradas, "saidas": saidas, "loopbacks": loopbacks}


def padrao_microfone(pa):
    """Microfone padrão do Windows (ou None)."""
    exigir_pyaudio()
    try:
        wasapi = pa.get_host_api_info_by_type(pyaudio.paWASAPI)
        idx = wasapi.get("defaultInputDevice", -1)
        if idx is not None and idx >= 0:
            info = pa.get_device_info_by_index(idx)
            if info["maxInputChannels"] > 0 and not info.get("isLoopbackDevice"):
                return info
    except OSError:
        pass
    try:
        return pa.get_default_input_device_info()
    except OSError:
        return None


def padrao_loopback(pa):
    """Loopback da saída de som padrão do Windows (ou None)."""
    exigir_pyaudio()
    try:
        return pa.get_default_wasapi_loopback()
    except (OSError, LookupError):
        pass
    # Plano B: qualquer loopback disponível
    try:
        for info in pa.get_loopback_device_info_generator():
            return info
    except OSError:
        pass
    return None


# --------------------------------------------------------------------------
# Resolução de uma escolha manual (--mic / --loopback)
# --------------------------------------------------------------------------
def resolver(pa, escolha: str, tipo: str):
    """
    escolha: ID numérico ou parte do nome do dispositivo.
    tipo: 'mic' ou 'loopback'.
    """
    grupos = listar_wasapi(pa)
    candidatos = grupos["entradas"] if tipo == "mic" else grupos["loopbacks"]
    rotulo = "microfone" if tipo == "mic" else "loopback"

    if str(escolha).strip().isdigit():
        idx = int(escolha)
        for info in candidatos:
            if info["index"] == idx:
                return info
        raise RuntimeError(
            f"O ID {idx} não é um {rotulo} WASAPI válido. "
            "Rode `python listar_dispositivos.py` para ver os IDs atuais."
        )

    termo = str(escolha).lower()
    achados = [i for i in candidatos if termo in i["name"].lower()]
    if not achados:
        raise RuntimeError(
            f"Nenhum {rotulo} contém '{escolha}' no nome. "
            "Rode `python listar_dispositivos.py` para ver as opções."
        )
    return achados[0]


def resolver_por_id(opcoes: list, escolha: str):
    """Escolhe, dentre uma lista já filtrada, o dispositivo com o ID digitado."""
    if not str(escolha).strip().isdigit():
        raise RuntimeError(f"'{escolha}' não é um ID numérico.")
    for info in opcoes:
        if info["index"] == int(escolha):
            return info
    raise RuntimeError(f"O ID {escolha} não está na lista mostrada.")


# --------------------------------------------------------------------------
# Captura
# --------------------------------------------------------------------------
class Captura:
    """
    Lê um dispositivo em modo CALLBACK: o PortAudio empurra os blocos para uma
    fila, então nenhuma fonte trava a outra (o loopback, por exemplo, não
    entrega dados enquanto nada está tocando, e uma leitura bloqueante
    congelaria também o microfone).
    """

    def __init__(self, pa, info: dict, rotulo: str):
        self.pa = pa
        self.info = info
        self.rotulo = rotulo
        self.fila: "queue.Queue[bytes]" = queue.Queue()
        self.taxa = int(info["defaultSampleRate"])
        self.canais = 0
        self.stream = None
        self.blocos = 0  # quantos blocos de áudio já chegaram (diagnóstico)

    @property
    def nome(self) -> str:
        return self.info["name"]

    def iniciar(self):
        exigir_pyaudio()

        def callback(in_data, frame_count, time_info, status):
            self.blocos += 1
            self.fila.put(in_data)
            return (None, pyaudio.paContinue)

        maximo = int(self.info["maxInputChannels"])
        tentativas = [c for c in dict.fromkeys([maximo, 2, 1]) if 0 < c <= maximo]
        ultimo_erro = None
        for canais in tentativas:
            try:
                self.stream = self.pa.open(
                    format=pyaudio.paInt16,
                    channels=canais,
                    rate=self.taxa,
                    input=True,
                    input_device_index=self.info["index"],
                    frames_per_buffer=max(256, self.taxa // 50),  # ~20 ms
                    stream_callback=callback,
                )
                self.canais = canais
                return
            except OSError as e:
                ultimo_erro = e
        raise RuntimeError(
            f"Não consegui abrir '{self.nome}' ({self.rotulo}): {ultimo_erro}\n"
            "Dicas: feche programas que usem o dispositivo em modo exclusivo, "
            "confira as permissões de microfone do Windows "
            "(Configurações > Privacidade > Microfone) e rode "
            "`python listar_dispositivos.py --testar`."
        )

    def parar(self):
        if self.stream is not None:
            try:
                self.stream.stop_stream()
                self.stream.close()
            except OSError:
                pass
            self.stream = None
