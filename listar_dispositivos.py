"""
Diagnóstico de áudio: mostra o que o transcritor vai usar e testa se há sinal.

    python listar_dispositivos.py            # lista dispositivos e mostra os padrões
    python listar_dispositivos.py --testar   # grava 5 s de cada fonte e mede o volume
    python listar_dispositivos.py --todos    # inclui MME/DirectSound/WDM-KS (só informativo)

Para o --testar ser útil: fale perto do microfone E deixe algum áudio tocando
no computador (um vídeo do YouTube, por exemplo) durante os 5 segundos.
"""

from __future__ import annotations

import argparse
import sys
import time

import dispositivos as disp
from transcritor import nivel_db, para_mono_float


def mostrar(info, padrao=None):
    marca = "  <== PADRÃO (será usado)" if padrao and info["index"] == padrao["index"] else ""
    print(f"  ID {info['index']:3d} | {int(info['defaultSampleRate'])} Hz | {info['name']}{marca}")


def listar(pa, todos: bool):
    grupos = disp.listar_wasapi(pa)
    mic = disp.padrao_microfone(pa)
    loop = disp.padrao_loopback(pa)

    print("=" * 78)
    print("MICROFONES (entradas)")
    print("=" * 78)
    for info in grupos["entradas"]:
        mostrar(info, mic)
    if not grupos["entradas"]:
        print("  (nenhum)")

    print("\n" + "=" * 78)
    print("ÁUDIO DO COMPUTADOR (loopback das saídas de som)")
    print("=" * 78)
    for info in grupos["loopbacks"]:
        mostrar(info, loop)
    if not grupos["loopbacks"]:
        print("  (nenhum) - confirme que existe uma saída de som ativa no Windows")

    if todos:
        print("\n" + "=" * 78)
        print("TODOS OS DISPOSITIVOS (todas as APIs de áudio)")
        print("=" * 78)
        for i in range(pa.get_device_count()):
            info = pa.get_device_info_by_index(i)
            api = pa.get_host_api_info_by_index(info["hostApi"])["name"]
            print(
                f"  ID {i:3d} | in {info['maxInputChannels']} out {info['maxOutputChannels']} "
                f"| {api:22s} | {info['name']}"
            )

    print("\nOs IDs mudam quando você pluga/desplaga fones ou troca a saída de som.")
    print("Por isso o transcritor detecta tudo sozinho a cada execução.")
    return mic, loop


def medir(pa, info, rotulo, segundos=5):
    cap = disp.Captura(pa, info, rotulo)
    cap.iniciar()
    pico_db = -100.0
    fim = time.monotonic() + segundos
    try:
        while time.monotonic() < fim:
            time.sleep(0.1)
            while not cap.fila.empty():
                bloco = para_mono_float(cap.fila.get(), cap.canais)
                pico_db = max(pico_db, nivel_db(bloco))
    finally:
        cap.parar()
    return pico_db, cap.blocos


def testar(pa, mic, loop):
    print("\n" + "=" * 78)
    print("TESTE DE SINAL (5 s por fonte) - fale e/ou toque algum áudio agora")
    print("=" * 78)
    for info, rotulo, dica_zero in (
        (mic, "microfone", "verifique se está mudo, a permissão do Windows e o dispositivo padrão"),
        (loop, "áudio do computador", "nada estava tocando (normal) ou a saída padrão não é a que toca o som"),
    ):
        if info is None:
            print(f"- {rotulo}: nenhum dispositivo encontrado")
            continue
        try:
            pico, blocos = medir(pa, info, rotulo)
        except RuntimeError as e:
            print(f"- {rotulo}: FALHOU ao abrir -> {e}")
            continue
        if blocos == 0:
            status = f"SEM DADOS ({dica_zero})"
        elif pico < -55:
            status = "praticamente mudo"
        elif pico < -40:
            status = "volume muito baixo (pode perder falas)"
        else:
            status = "OK"
        print(f"- {rotulo:20s} | {info['name'][:40]:40s} | pico {pico:6.1f} dBFS | {status}")


def main(argv=None):
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    p = argparse.ArgumentParser(description="Lista e testa os dispositivos de áudio.")
    p.add_argument("--testar", action="store_true", help="Mede o volume de cada fonte")
    p.add_argument("--todos", action="store_true", help="Mostra também as outras APIs de áudio")
    args = p.parse_args(argv)

    try:
        disp.exigir_pyaudio()
    except RuntimeError as e:
        print(e)
        return 1

    pa = disp.pyaudio.PyAudio()
    try:
        mic, loop = listar(pa, args.todos)
        if args.testar:
            testar(pa, mic, loop)
    except RuntimeError as e:
        print(f"Erro: {e}")
        return 1
    finally:
        pa.terminate()
    return 0


if __name__ == "__main__":
    sys.exit(main())
