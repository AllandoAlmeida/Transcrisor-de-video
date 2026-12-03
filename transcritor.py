"""
Núcleo compartilhado entre transcricao_reunioes.py e transcricao_videos.py.

Contém:
  - utilitários de áudio (mono, reamostragem, conversão);
  - Segmentador: corta o áudio em trechos de fala usando as pausas naturais,
    em vez de pedaços de tamanho fixo que cortam palavras ao meio;
  - motores de transcrição (Google gratuito e, opcionalmente, Whisper local).

Este módulo NÃO depende de hardware de áudio, então funciona em qualquer SO.
"""

from __future__ import annotations

import difflib
import threading
import time
import wave
from collections import deque
from dataclasses import dataclass

import numpy as np

TAXA_ALVO = 16000  # Hz - ideal para reconhecimento de fala


# --------------------------------------------------------------------------
# Utilitários de áudio
# --------------------------------------------------------------------------
def para_mono_float(pcm_bytes: bytes, canais: int) -> np.ndarray:
    """int16 intercalado (bytes) -> float32 mono em [-1, 1]."""
    audio = np.frombuffer(pcm_bytes, dtype=np.int16)
    if canais > 1:
        resto = len(audio) % canais
        if resto:
            audio = audio[:-resto]
        audio = audio.reshape(-1, canais).mean(axis=1)
    return (audio.astype(np.float32) / 32768.0)


def float_para_pcm16(audio: np.ndarray) -> bytes:
    return (np.clip(audio, -1.0, 1.0) * 32767.0).astype(np.int16).tobytes()


def nivel_db(audio: np.ndarray) -> float:
    """Nível RMS em dBFS (0 dB = fundo de escala; silêncio ~ -100)."""
    if len(audio) == 0:
        return -100.0
    rms = float(np.sqrt(np.mean(np.square(audio, dtype=np.float64))))
    return 20.0 * np.log10(rms + 1e-10)


def reamostrar(audio: np.ndarray, origem: int, destino: int = TAXA_ALVO) -> np.ndarray:
    """Reamostragem simples com filtro anti-aliasing por média móvel."""
    audio = np.asarray(audio, dtype=np.float32)
    if origem == destino or len(audio) == 0:
        return audio

    if origem > destino:
        fator = origem / destino
        if abs(fator - round(fator)) < 1e-9:  # ex.: 48000 -> 16000 (fator 3)
            k = int(round(fator))
            n = (len(audio) // k) * k
            return audio[:n].reshape(-1, k).mean(axis=1).astype(np.float32)
        janela = max(1, int(round(fator)))
        audio = np.convolve(audio, np.ones(janela, dtype=np.float32) / janela, mode="same")

    n_novo = int(len(audio) * destino / origem)
    posicoes = np.arange(n_novo) * (origem / destino)
    return np.interp(posicoes, np.arange(len(audio)), audio).astype(np.float32)


def ler_wav_mono(caminho) -> tuple[np.ndarray, int]:
    """Lê um WAV PCM 16-bit e devolve (float32 mono, taxa)."""
    with wave.open(str(caminho), "rb") as wf:
        if wf.getsampwidth() != 2:
            raise ValueError("Esperava WAV PCM de 16 bits.")
        canais = wf.getnchannels()
        taxa = wf.getframerate()
        dados = wf.readframes(wf.getnframes())
    return para_mono_float(dados, canais), taxa


def formatar_tempo(segundos: float) -> str:
    s = int(max(0, segundos))
    return f"{s // 3600:02d}:{(s % 3600) // 60:02d}:{s % 60:02d}"


# --------------------------------------------------------------------------
# Segmentação por voz
# --------------------------------------------------------------------------
@dataclass
class Segmento:
    audio: np.ndarray  # float32 mono
    taxa: int
    t_inicio: float  # segundos desde o início da fonte
    duracao: float


class Segmentador:
    """
    Detector de fala por energia, com piso de ruído adaptativo.

    Corta o áudio nas pausas. Se a pessoa fala sem parar (aula, palestra), o corte
    forçado acontece no ponto de MENOR energia dos últimos segundos (entre duas
    palavras), e não no meio de uma palavra.

    Uso:
        seg = Segmentador(taxa)
        for bloco in blocos:
            for trecho in seg.alimentar(bloco): ...
        # se a fonte parar de enviar dados (ex.: loopback em silêncio):
        for trecho in seg.silencio(0.2): ...
        for trecho in seg.finalizar(): ...
    """

    def __init__(
        self,
        taxa: int,
        limiar_min_db: float = -48.0,
        margem_db: float = 10.0,
        silencio_fim: float = 0.7,
        silencio_fim_curto: float = 0.3,
        duracao_suave: float = 12.0,
        duracao_max: float = 28.0,
        duracao_min_fala: float = 0.25,
        pre_roll: float = 0.3,
        janela_corte: float = 6.0,
        frame_ms: int = 30,
    ):
        self.taxa = taxa
        self.limiar_min_db = limiar_min_db
        self.margem_db = margem_db
        self.silencio_fim = silencio_fim
        self.silencio_fim_curto = silencio_fim_curto
        self.duracao_suave = duracao_suave
        self.duracao_max = duracao_max
        self.duracao_min_fala = duracao_min_fala
        self.janela_corte = janela_corte

        self._n_frame = max(1, int(taxa * frame_ms / 1000))
        self._dur_frame = self._n_frame / taxa
        self._resto = np.zeros(0, dtype=np.float32)
        self._pre = deque(maxlen=max(1, int(pre_roll / self._dur_frame)))  # (frame, db)

        self._piso_db = -60.0
        self._t = 0.0  # linha do tempo interna (áudio recebido + silêncio sintético)
        self._reiniciar()

    def _reiniciar(self):
        self._frames: list[np.ndarray] = []
        self._dbs: list[float] = []
        self._voz: list[bool] = []
        self._em_fala = False
        self._t_inicio = 0.0
        self._silencio = 0.0  # silêncio corrido (inclui o sintético)
        self._silencio_real = 0.0  # silêncio corrido que está de fato em _frames

    @property
    def tempo(self) -> float:
        return self._t

    # -- API pública ------------------------------------------------------
    def alimentar(self, bloco: np.ndarray) -> list[Segmento]:
        if len(bloco) == 0:
            return []
        self._resto = (
            np.concatenate([self._resto, bloco]) if len(self._resto) else bloco
        )
        saidas: list[Segmento] = []
        n = self._n_frame
        pos = 0
        while len(self._resto) - pos >= n:
            seg = self._processar_frame(self._resto[pos : pos + n])
            pos += n
            if seg is not None:
                saidas.append(seg)
        self._resto = self._resto[pos:].copy()
        return saidas

    def silencio(self, duracao: float) -> list[Segmento]:
        """Informa que passou tempo SEM receber dados (ex.: loopback mudo)."""
        self._t += duracao
        if not self._em_fala:
            return []
        self._silencio += duracao
        seg = self._fechar_se_preciso()
        return [seg] if seg is not None else []

    def finalizar(self) -> list[Segmento]:
        seg = self._fechar() if self._em_fala else None
        return [seg] if seg is not None else []

    # -- internos ----------------------------------------------------------
    def _limiar(self) -> float:
        return max(self.limiar_min_db, self._piso_db + self.margem_db)

    def _processar_frame(self, frame: np.ndarray) -> Segmento | None:
        db = nivel_db(frame)
        voz = db > self._limiar()
        t_frame = self._t
        self._t += self._dur_frame

        if not self._em_fala:
            if not voz:
                # só aprende o ruído de fundo com frames sem fala
                self._piso_db = min(-35.0, max(-70.0, 0.97 * self._piso_db + 0.03 * db))
                self._pre.append((frame, db))
                return None
            # início de fala: inclui um pouco do que veio antes (pre-roll)
            pre = list(self._pre)
            self._frames = [f for f, _ in pre] + [frame]
            self._dbs = [d for _, d in pre] + [db]
            self._voz = [False] * len(pre) + [True]
            self._t_inicio = t_frame - len(pre) * self._dur_frame
            self._pre.clear()
            self._em_fala = True
            self._silencio = 0.0
            self._silencio_real = 0.0
            return None

        self._frames.append(frame)
        self._dbs.append(db)
        self._voz.append(voz)
        if voz:
            self._silencio = 0.0
            self._silencio_real = 0.0
        else:
            self._silencio += self._dur_frame
            self._silencio_real += self._dur_frame
        return self._fechar_se_preciso()

    def _fechar_se_preciso(self) -> Segmento | None:
        comprimento = len(self._frames) * self._dur_frame
        if comprimento >= self.duracao_max:
            return self._cortar_forcado()
        necessario = (
            self.silencio_fim if comprimento < self.duracao_suave else self.silencio_fim_curto
        )
        if self._silencio >= necessario:
            return self._fechar()
        return None

    def _construir(self, frames, voz, t_ini) -> Segmento | None:
        if sum(voz) * self._dur_frame < self.duracao_min_fala or not frames:
            return None  # clique/estalo, não é fala
        audio = np.concatenate(frames)
        return Segmento(audio, self.taxa, t_ini, len(audio) / self.taxa)

    def _fechar(self) -> Segmento | None:
        frames, voz, t_ini = self._frames, self._voz, self._t_inicio
        excesso = self._silencio_real - 0.3  # mantém no máx. 0,3 s de silêncio final
        if excesso > 0:
            retirar = int(excesso / self._dur_frame)
            if retirar > 0:
                frames, voz = frames[:-retirar], voz[:-retirar]
        self._reiniciar()
        return self._construir(frames, voz, t_ini)

    def _cortar_forcado(self) -> Segmento | None:
        """Fala contínua: corta no ponto mais silencioso dos últimos segundos."""
        n = len(self._frames)
        janela = max(3, int(self.janela_corte / self._dur_frame))
        ini = max(2, n - janela)
        suave = np.convolve(np.array(self._dbs), np.ones(3) / 3, mode="same")
        idx = ini + int(np.argmin(suave[ini : n - 1]))

        parte_frames, parte_voz, t_ini = self._frames[:idx], self._voz[:idx], self._t_inicio
        self._frames = self._frames[idx:]
        self._dbs = self._dbs[idx:]
        self._voz = self._voz[idx:]
        self._t_inicio += idx * self._dur_frame
        corrido = 0
        for v in reversed(self._voz):
            if v:
                break
            corrido += 1
        self._silencio = self._silencio_real = corrido * self._dur_frame
        return self._construir(parte_frames, parte_voz, t_ini)


# --------------------------------------------------------------------------
# Eco: o microfone captando as caixas de som
# --------------------------------------------------------------------------
def envelope_rms(audio: np.ndarray, taxa: int, passo: float = 0.05) -> np.ndarray:
    """Nível RMS (linear) por quadros de `passo` segundos."""
    n = max(1, int(taxa * passo))
    m = len(audio) // n
    if m == 0:
        return np.zeros(0)
    x = np.asarray(audio[: m * n], dtype=np.float64).reshape(m, n)
    return np.sqrt(np.mean(x * x, axis=1))


class HistoricoNivel:
    """
    Guarda o envelope (volume ao longo do tempo) de uma fonte para compará-lo com o
    de outra. Se o microfone só está ouvindo as caixas de som, o formato do volume dele
    é praticamente o mesmo do áudio do computador, em qualquer idioma e em qualquer
    ordem de chegada.
    """

    def __init__(self, taxa: int, passo: float = 0.05, retencao: float = 180.0):
        self.passo = passo
        self._n = max(1, int(taxa * passo))
        self._taxa = taxa
        self._resto = np.zeros(0, dtype=np.float32)
        self._t = 0.0
        cap = int(retencao / passo)
        self._ts: deque = deque(maxlen=cap)
        self._rms: deque = deque(maxlen=cap)
        self._lock = threading.Lock()

    @property
    def tempo(self) -> float:
        return self._t

    def alimentar(self, bloco: np.ndarray):
        resto = np.concatenate([self._resto, bloco]) if len(self._resto) else bloco
        m = len(resto) // self._n
        if m:
            rms = envelope_rms(resto[: m * self._n], self._taxa, self.passo)
            with self._lock:
                for i, v in enumerate(rms):
                    self._ts.append(self._t + i * self.passo)
                    self._rms.append(float(v))
                self._t += m * self.passo
        self._resto = resto[m * self._n :].copy()

    def silencio(self, duracao: float):
        with self._lock:
            self._t += duracao

    def aguardar(self, ate: float, timeout: float = 1.5):
        """Espera o histórico alcançar o instante `ate` (a fonte pode estar um pouco atrasada)."""
        limite = time.monotonic() + timeout
        while self._t < ate and time.monotonic() < limite:
            time.sleep(0.05)

    def janela(self, t0: float, t1: float) -> np.ndarray:
        """Envelope na grade [t0, t1) com o passo do histórico; sem dados = 0."""
        with self._lock:
            ts = np.array(self._ts)
            rms = np.array(self._rms)
        grade = np.arange(t0, t1, self.passo)
        saida = np.zeros(len(grade))
        if len(ts) == 0 or len(grade) == 0:
            return saida
        idx = np.searchsorted(ts, grade, side="right") - 1
        ok = (idx >= 0) & (grade - ts[np.clip(idx, 0, None)] < self.passo * 1.5)
        saida[ok] = rms[idx[ok]]
        return saida


def correlacao_envelopes(mic: np.ndarray, sistema: np.ndarray, atraso_max: int) -> float:
    """
    Maior correlação (Pearson) entre o envelope do microfone e o do sistema, testando
    pequenos atrasos. `sistema` deve ter `atraso_max` quadros extras em cada ponta.
    """
    n = len(mic)
    if n < 10 or len(sistema) < n + 2 * atraso_max or np.std(mic) < 1e-9:
        return 0.0
    melhor = 0.0
    for k in range(2 * atraso_max + 1):
        trecho = sistema[k : k + n]
        if np.std(trecho) < 1e-9:
            continue
        melhor = max(melhor, float(np.corrcoef(mic, trecho)[0, 1]))
    return melhor


def eh_eco_por_nivel(
    trecho: "Segmento", historico: HistoricoNivel, limiar: float = 0.55, atraso_max_s: float = 0.4
) -> bool:
    historico.aguardar(trecho.t_inicio + trecho.duracao + 0.4)
    mic = envelope_rms(trecho.audio, trecho.taxa, historico.passo)
    folga = int(atraso_max_s / historico.passo)
    t0 = trecho.t_inicio - folga * historico.passo
    sistema = historico.janela(t0, t0 + (len(mic) + 2 * folga) * historico.passo)
    return correlacao_envelopes(mic, sistema, folga) >= limiar


# --------------------------------------------------------------------------
# Motores de transcrição
# --------------------------------------------------------------------------
class ErroTranscricao(Exception):
    """Falha de rede/serviço (diferente de 'não entendi a fala')."""


class MotorGoogle:
    """SpeechRecognition + API gratuita do Google (precisa de internet)."""

    nome = "google"

    def __init__(self, idioma: str = "pt-BR", tentativas: int = 3):
        import speech_recognition as sr

        self._sr = sr
        self._r = sr.Recognizer()
        self.idioma = idioma
        self.tentativas = tentativas

    def transcrever(self, audio16k: np.ndarray) -> str:
        dados = self._sr.AudioData(float_para_pcm16(audio16k), TAXA_ALVO, 2)
        ultimo = None
        for tentativa in range(self.tentativas):
            try:
                return self._r.recognize_google(dados, language=self.idioma).strip()
            except self._sr.UnknownValueError:
                return ""  # trecho sem fala inteligível
            except self._sr.RequestError as e:
                ultimo = e
                time.sleep(1.5 * (tentativa + 1))
        raise ErroTranscricao(str(ultimo))


class MotorWhisper:
    """faster-whisper local (offline, mais preciso; requer `pip install faster-whisper`)."""

    nome = "whisper"

    def __init__(self, idioma: str = "pt-BR", modelo: str = "small"):
        try:
            from faster_whisper import WhisperModel
        except ImportError as e:
            raise RuntimeError(
                "O motor 'whisper' precisa do pacote faster-whisper:\n"
                "    pip install faster-whisper"
            ) from e
        print(f"Carregando modelo Whisper '{modelo}' (o primeiro uso baixa o modelo)...")
        self._modelo = WhisperModel(modelo, device="cpu", compute_type="int8")
        self.idioma = idioma.split("-")[0].lower()

    def transcrever(self, audio16k: np.ndarray) -> str:
        trechos, _ = self._modelo.transcribe(
            audio16k.astype(np.float32),
            language=self.idioma,
            beam_size=5,
            condition_on_previous_text=False,
        )
        return " ".join(t.text.strip() for t in trechos if t.no_speech_prob < 0.6).strip()


def criar_motor(nome: str, idioma: str, modelo_whisper: str = "small"):
    if nome == "whisper":
        return MotorWhisper(idioma, modelo_whisper)
    return MotorGoogle(idioma)


# --------------------------------------------------------------------------
# Eco (microfone captando as caixas de som)
# --------------------------------------------------------------------------
def _normalizar(texto: str) -> str:
    return " ".join("".join(c.lower() if c.isalnum() else " " for c in texto).split())


def textos_parecidos(a: str, b: str, limiar: float = 0.75) -> bool:
    a, b = _normalizar(a), _normalizar(b)
    if not a or not b:
        return False
    curto, longo = (a, b) if len(a) <= len(b) else (b, a)
    if len(curto.split()) >= 3 and curto in longo:  # um é trecho do outro
        return True
    return difflib.SequenceMatcher(None, a, b).ratio() >= limiar
