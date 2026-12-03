"""
Transcrição ao vivo do que está tocando/sendo falado AGORA, em dois modos:

  --modo reuniao (padrão)  Reunião online (Meet, Zoom, Teams, Discord...).
        Captura DUAS fontes separadas e as identifica:
          Microfone            -> sua voz               (rótulo "Você")
          Áudio do computador  -> quem fala na reunião  (rótulo "Participantes")

  --modo aula              Aula ou vídeo que você está assistindo (online ou no PC).
        Captura SÓ o áudio do computador, sem microfone e sem rótulos.

Tudo é detectado automaticamente a partir dos dispositivos padrão do Windows.
Não é preciso descobrir IDs. Se quiser forçar algum, use --mic / --loopback.

Uso básico:
    python transcricao_reunioes.py                 # reunião
    python transcricao_reunioes.py --modo aula     # aula / vídeo
    (Ctrl+C para encerrar)

Dica: o ponto de entrada mais fácil é `python transcrever.py` (menu).
"""

from __future__ import annotations

import argparse
import datetime
import queue
import sys
import threading
import time
from collections import deque
from pathlib import Path

import dispositivos as disp
from transcritor import (
    ErroTranscricao,
    HistoricoNivel,
    Segmentador,
    criar_motor,
    eh_eco_por_nivel,
    para_mono_float,
    reamostrar,
    textos_parecidos,
)

BASE = Path(__file__).resolve().parent
PASTA_TRANSCRICAO = BASE / "transcrição"


# --------------------------------------------------------------------------
# Uma thread por fonte: transforma blocos de áudio em trechos de fala
# --------------------------------------------------------------------------
class ProcessadorFonte(threading.Thread):
    def __init__(self, captura, rotulo, fila_trechos, inicio, limiar_db, historico=None):
        super().__init__(daemon=True, name=f"fonte-{rotulo or captura.rotulo}")
        self.captura = captura
        self.rotulo = rotulo
        self.fila_trechos = fila_trechos
        self.inicio = inicio
        self.historico = historico  # volume ao longo do tempo (usado contra eco)
        # Trechos mais curtos que no modo arquivo: o texto aparece mais rápido e,
        # numa aula (fala quase sem pausas), o corte cai entre palavras.
        self.seg = Segmentador(
            captura.taxa,
            limiar_min_db=limiar_db,
            duracao_suave=8.0,
            duracao_max=15.0,
            silencio_fim_curto=0.25,
        )
        self._parar = threading.Event()

    def parar(self):
        self._parar.set()

    def _emitir(self, trechos):
        for t in trechos:
            quando = self.inicio + datetime.timedelta(seconds=t.t_inicio)
            self.fila_trechos.put((self.rotulo, quando, t))

    def run(self):
        fila = self.captura.fila
        ultimo = time.monotonic()
        while True:
            try:
                dados = fila.get(timeout=0.2)
            except queue.Empty:
                if self._parar.is_set():
                    break
                # Sem dados (ex.: loopback mudo): o tempo continua passando,
                # então uma fala em andamento precisa poder terminar.
                agora = time.monotonic()
                if self.historico is not None:
                    self.historico.silencio(agora - ultimo)
                self._emitir(self.seg.silencio(agora - ultimo))
                ultimo = agora
                continue
            ultimo = time.monotonic()
            bloco = para_mono_float(dados, self.captura.canais)
            if self.historico is not None:
                self.historico.alimentar(bloco)
            self._emitir(self.seg.alimentar(bloco))
        self._emitir(self.seg.finalizar())


# --------------------------------------------------------------------------
# Thread de transcrição: consome trechos, chama o motor e grava o arquivo
# --------------------------------------------------------------------------
class Transcritor(threading.Thread):
    def __init__(self, motor, fila_trechos, arquivo, rotulo_mic, filtrar_eco, historico_sistema=None):
        super().__init__(daemon=True, name="transcritor")
        self.motor = motor
        self.fila = fila_trechos
        self.arquivo = arquivo
        self.rotulo_mic = rotulo_mic
        self.filtrar_eco = filtrar_eco
        self.historico_sistema = historico_sistema
        self.total = 0
        self.falhas = 0
        self.ecos = 0
        self._outros_recentes: deque = deque(maxlen=20)

    def run(self):
        while True:
            item = self.fila.get()
            if item is None:
                break
            rotulo, quando, trecho = item

            # Eco: o microfone só está ouvindo as caixas de som. Detectado pelo formato
            # do volume (independe do idioma e da ordem) ANTES de gastar uma transcrição.
            if (
                self.rotulo_mic is not None
                and rotulo == self.rotulo_mic
                and self.filtrar_eco
                and self.historico_sistema is not None
                and eh_eco_por_nivel(trecho, self.historico_sistema)
            ):
                self.ecos += 1
                continue

            try:
                audio16 = reamostrar(trecho.audio, trecho.taxa)
                texto = self.motor.transcrever(audio16)
            except ErroTranscricao as e:
                self.falhas += 1
                texto = f"[trecho não transcrito - falha de rede/serviço: {e}]"
            except Exception as e:  # nunca derrubar a reunião por um trecho ruim
                self.falhas += 1
                texto = f"[trecho não transcrito - erro inesperado: {e}]"

            if not texto:
                continue  # silêncio, ruído ou fala ininteligível: não polui o arquivo

            if self.rotulo_mic is None or rotulo != self.rotulo_mic:
                self._outros_recentes.append((quando, texto))
            elif self.filtrar_eco and self._eh_eco(quando, texto):
                self.ecos += 1
                continue

            prefixo = f"{rotulo}: " if rotulo else ""
            linha = f"[{quando.strftime('%H:%M:%S')}] {prefixo}{texto}"
            print(linha, flush=True)
            try:
                self.arquivo.write(linha + "\n")
                self.arquivo.flush()
            except ValueError:  # arquivo já fechado (usuário descartou as pendências)
                break
            self.total += 1

    def _eh_eco(self, quando, texto) -> bool:
        """Microfone captando as caixas de som: repete o que os participantes disseram."""
        for t, outro in self._outros_recentes:
            if abs((quando - t).total_seconds()) < 20 and textos_parecidos(texto, outro):
                return True
        return False


# --------------------------------------------------------------------------
# Seleção de dispositivos
# --------------------------------------------------------------------------
def perguntar_dispositivo(titulo, opcoes, padrao):
    print(f"\n{titulo}")
    for info in opcoes:
        marca = "*" if padrao and info["index"] == padrao["index"] else " "
        print(f"  {marca} ID {info['index']:3d} | {info['name']}")
    resposta = input("  ID desejado (Enter = o marcado com *): ").strip()
    if not resposta:
        return padrao
    return disp.resolver_por_id(opcoes, resposta)


def selecionar_dispositivos(pa, args):
    mic = loop = None
    grupos = disp.listar_wasapi(pa) if args.escolher else None

    if not args.sem_microfone:
        padrao = disp.padrao_microfone(pa)
        if args.mic:
            mic = disp.resolver(pa, args.mic, "mic")
        elif args.escolher:
            mic = perguntar_dispositivo("Microfones:", grupos["entradas"], padrao)
        else:
            mic = padrao
        if mic is None:
            raise RuntimeError(
                "Nenhum microfone encontrado. Conecte um ou use --sem-microfone."
            )

    if not args.sem_sistema:
        padrao = disp.padrao_loopback(pa)
        if args.loopback:
            loop = disp.resolver(pa, args.loopback, "loopback")
        elif args.escolher:
            loop = perguntar_dispositivo("Áudio do sistema (loopback):", grupos["loopbacks"], padrao)
        else:
            loop = padrao
        if loop is None:
            raise RuntimeError(
                "Nenhum dispositivo de loopback encontrado. Confirme que há uma saída "
                "de som ativa no Windows ou use --sem-sistema."
            )

    if mic is None and loop is None:
        raise RuntimeError("Nada para capturar: --sem-microfone e --sem-sistema juntos.")
    return mic, loop


# --------------------------------------------------------------------------
# Encerramento (tolera Ctrl+C repetido: o arquivo é SEMPRE fechado)
# --------------------------------------------------------------------------
def _tentar(passo):
    try:
        passo()
    except KeyboardInterrupt:
        print("(Ctrl+C novamente: pulando a espera)")
    except Exception as e:  # um erro ao fechar não pode impedir os passos seguintes
        print(f"(aviso ao encerrar: {e})")


def encerrar(capturas, processadores, transcritor, fila, arquivo, caminho, pa):
    for cap in capturas:
        _tentar(cap.parar)
    for p in processadores:
        _tentar(p.parar)
    for p in processadores:
        _tentar(lambda p=p: p.join(timeout=5) if p.is_alive() else None)
    if transcritor is not None and transcritor.is_alive():
        pendentes = fila.qsize()
        if pendentes:
            print(f"Finalizando {pendentes} trecho(s) pendente(s)... (Ctrl+C para descartar)")
        _tentar(lambda: fila.put(None))
        _tentar(transcritor.join)
    if arquivo is not None:
        _tentar(arquivo.close)
        if transcritor is None:  # falhou antes de começar: não deixa .txt vazio
            _tentar(lambda: caminho.unlink(missing_ok=True))
    _tentar(pa.terminate)


# --------------------------------------------------------------------------
# Programa principal
# --------------------------------------------------------------------------
def criar_parser():
    p = argparse.ArgumentParser(description="Transcrição de reuniões online em tempo real.")
    p.add_argument("--modo", choices=["reuniao", "aula"], default="reuniao",
                   help="reuniao = microfone + áudio do computador (rotulados); "
                        "aula = só o áudio do computador, sem rótulos (vídeos e aulas)")
    p.add_argument("--idioma", default="pt-BR", help="Idioma da fala (padrão: pt-BR)")
    p.add_argument("--motor", choices=["google", "whisper"], default="google",
                   help="google = online e gratuito; whisper = local/offline, mais preciso")
    p.add_argument("--modelo-whisper", default="small",
                   help="tiny, base, small, medium, large-v3 (padrão: small)")
    p.add_argument("--mic", help="ID ou parte do nome do microfone (padrão: o do Windows)")
    p.add_argument("--loopback", help="ID ou parte do nome da saída de som a capturar")
    p.add_argument("--escolher", action="store_true", help="Escolher os dispositivos num menu")
    p.add_argument("--sem-microfone", action="store_true", help="Capturar só o áudio do computador")
    p.add_argument("--sem-sistema", action="store_true", help="Capturar só o microfone")
    p.add_argument("--nome-voce", default="Você", help="Rótulo para o microfone")
    p.add_argument("--nome-outros", default="Participantes", help="Rótulo para o áudio do computador")
    p.add_argument("--limiar-db", type=float, default=-48.0,
                   help="Volume mínimo (dBFS) para considerar fala. Suba (ex.: -40) se pegar "
                        "ruído; desça (ex.: -55) se perder falas baixas")
    p.add_argument("--sem-filtro-eco", action="store_true",
                   help="Não descartar falas do microfone que repetem o áudio do computador")
    p.add_argument("--saida", help="Caminho do .txt de saída (padrão: transcrição/Transcricao_<data>.txt)")
    return p


def main(argv=None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    args = criar_parser().parse_args(argv)
    if args.modo == "aula":
        args.sem_microfone = True  # em aula/vídeo você não fala: o microfone só atrapalharia
        args.nome_outros = ""

    try:
        disp.exigir_pyaudio()
        motor = criar_motor(args.motor, args.idioma, args.modelo_whisper)
    except RuntimeError as e:
        print(f"Erro: {e}")
        return 1

    PASTA_TRANSCRICAO.mkdir(parents=True, exist_ok=True)
    caminho = (
        Path(args.saida)
        if args.saida
        else PASTA_TRANSCRICAO / f"Transcricao_{datetime.datetime.now():%Y-%m-%d_%H-%M-%S}.txt"
    )

    pa = disp.pyaudio.PyAudio()
    capturas, processadores = [], []
    transcritor = None
    arquivo = None
    fila_trechos: queue.Queue = queue.Queue()
    try:
        mic, loop = selecionar_dispositivos(pa, args)

        inicio = datetime.datetime.now()
        arquivo = open(caminho, "w", encoding="utf-8")

        fontes = []
        if mic is not None:
            fontes.append((mic, args.nome_voce, "microfone"))
        if loop is not None:
            fontes.append((loop, args.nome_outros, "áudio do computador"))

        historico_sistema = None
        for info, rotulo, tipo in fontes:
            cap = disp.Captura(pa, info, tipo)
            cap.iniciar()
            capturas.append(cap)
            historico = None
            if tipo == "áudio do computador" and mic is not None and not args.sem_filtro_eco:
                historico = historico_sistema = HistoricoNivel(cap.taxa)
            processadores.append(
                ProcessadorFonte(cap, rotulo, fila_trechos, inicio, args.limiar_db, historico)
            )
            nome_fonte = rotulo or "Áudio do PC"
            print(f"  {nome_fonte:15s} <- {cap.nome} ({cap.taxa} Hz, {cap.canais} canal(is))")

        arquivo.write(
            f"# Transcrição iniciada em {inicio:%d/%m/%Y %H:%M:%S} | motor: {motor.nome} | "
            f"idioma: {args.idioma}\n"
        )
        transcritor = Transcritor(
            motor, fila_trechos, arquivo,
            args.nome_voce if mic is not None else None,
            not args.sem_filtro_eco, historico_sistema,
        )
        transcritor.start()
        for p in processadores:
            p.start()

        print(f"\nTranscrevendo... salvando em: {caminho}")
        if args.modo == "aula":
            print("Modo aula: só o áudio do computador. Dê o play no vídeo/aula.")
        elif mic is not None and loop is not None:
            print("Dica: use fones de ouvido para o microfone não captar as caixas de som.")
        print("Pressione Ctrl+C para encerrar.\n")

        avisou = False
        while True:
            time.sleep(0.5)
            if not all(p.is_alive() for p in processadores) or not transcritor.is_alive():
                print("Erro interno: uma das threads parou. Encerrando.")
                break
            if not avisou and (datetime.datetime.now() - inicio).total_seconds() > 10:
                avisou = True
                for cap in capturas:
                    if cap.blocos == 0 and cap.rotulo == "microfone":
                        print("AVISO: o microfone não está entregando áudio. Verifique as "
                              "permissões do Windows ou escolha outro com --escolher.")
                    elif cap.blocos == 0:
                        print("Obs.: nenhum áudio tocou no computador ainda "
                              "(normal se a reunião não começou).")

    except KeyboardInterrupt:
        print("\nEncerrando...")
    except RuntimeError as e:
        print(f"\nErro: {e}")
        return 1
    finally:
        encerrar(capturas, processadores, transcritor, fila_trechos, arquivo, caminho, pa)

    if transcritor is not None:
        extra = f", {transcritor.ecos} eco(s) descartado(s)" if transcritor.ecos else ""
        print(f"\nConcluído: {transcritor.total} fala(s) transcrita(s), "
              f"{transcritor.falhas} falha(s){extra}. Arquivo: {caminho}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
