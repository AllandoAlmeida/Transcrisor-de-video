# Transcritor de Vídeos, Áudios e Reuniões Online

Transforma fala em texto. Cada situação tem o seu jeito de capturar o áudio, e o programa configura tudo para você:

| Sua situação | Comando | O que é capturado | Sistema |
|---|---|---|---|
| **Estou em uma reunião** (Meet, Zoom, Teams, Discord...) | `python transcrever.py reuniao` | Seu microfone **e** o áudio do computador, identificados ("Você" / "Participantes") | Windows |
| **Estou assistindo uma aula ou vídeo** (online ou no PC) | `python transcrever.py aula` | **Só** o áudio do computador, sem microfone e sem rótulos | Windows |
| **Tenho um arquivo** de áudio/vídeo, uma **pasta de aulas** ou um **link** | `python transcrever.py arquivo CAMINHO_OU_LINK` | O arquivo é lido (ou baixado, no caso de link) | Windows, macOS, Linux |
| **Quero testar meu áudio** | `python transcrever.py testar` | Mede o volume do microfone e do áudio do computador | Windows |

**Não lembra dos comandos?** Rode só `python transcrever.py` e escolha no menu:

```
==============================================================
 TRANSCRITOR - o que você quer transcrever?
==============================================================
 1) REUNIÃO: online (Meet, Zoom, Teams...)
 2) VÍDEO: que estou assistindo agora (online ou no PC)
 3) ARQUIVO de áudio/vídeo, PASTA de aulas ou LINK para baixar
 4) Testar meu áudio (diagnóstico)
 0) Sair
```

Exemplos do resultado:

```
# Reunião: sua voz e a dos outros separadas
[14:02:11] Você: Bom dia pessoal, vamos começar?
[14:02:15] Participantes: Bom dia! Pode começar, estamos todos aqui.

# Aula ou vídeo: texto limpo, só com o horário
[19:30:02] Hoje vamos falar sobre agentes de IA no desenvolvimento de software.
[19:30:15] O primeiro conceito importante é o de contexto.
```

> **Por que dois modos ao vivo?** Numa aula você não fala, então ligar o microfone só faz ele captar a aula pelas caixas de som e repetir o texto. No modo `aula` o microfone nem é aberto.

## Instalação

Requer **Python 3.10 ou superior**.

```bash
# 1. Crie o ambiente virtual
python -m venv venv

# 2. Ative-o
venv\Scripts\activate            # Windows (cmd / PowerShell)
source venv/bin/activate         # macOS / Linux

# 3. Instale as dependências
pip install -r requirements.txt
```

O `ffmpeg` já vem embutido no pacote `imageio-ffmpeg`, então não precisa instalá-lo à parte.

## Transcrevendo ao vivo: reuniões e aulas (Windows)

```bash
python transcrever.py reuniao     # reunião: microfone + áudio do computador
python transcrever.py aula        # aula/vídeo: só o áudio do computador
```

(Equivalente a `python transcricao_reunioes.py --modo reuniao` e `--modo aula`.)

Deixe rodando durante a reunião ou a aula e pressione **Ctrl+C** para encerrar. A fala que estiver em andamento é salva antes de sair. O texto vai para `transcrição/Transcricao_AAAA-MM-DD_HH-MM-SS.txt`.

**Não é preciso configurar nenhum ID de dispositivo.** O programa usa o microfone e a saída de som que estão marcados como *padrão* no Windows no momento em que você o executa.

### Antes da primeira reunião: faça o teste de som

```bash
python listar_dispositivos.py --testar
```

Ele mostra o que será usado e mede o volume real de cada fonte durante 5 segundos (fale e toque algum vídeo enquanto isso). Se o resultado for **OK** nas duas linhas, está tudo pronto.

### Opções

| Opção | O que faz |
|---|---|
| `--escolher` | Mostra um menu para escolher microfone e saída de som |
| `--mic "nome ou ID"` | Força um microfone (pode ser parte do nome, ex.: `--mic Logitech`) |
| `--loopback "nome ou ID"` | Força a saída de som a capturar (ex.: `--loopback Realtek`) |
| `--modo aula` | Só o áudio do computador, sem rótulos (o mesmo que `transcrever.py aula`) |
| `--sem-microfone` | Captura só o áudio do computador, mantendo os rótulos |
| `--sem-sistema` | Captura só o microfone |
| `--motor whisper` | Usa o Whisper local (offline e mais preciso). Requer `pip install faster-whisper` |
| `--modelo-whisper small` | `tiny`, `base`, `small`, `medium` ou `large-v3` (maior = melhor e mais lento) |
| `--idioma en-US` | Idioma da fala (padrão `pt-BR`) |
| `--nome-voce "Ana"` / `--nome-outros "Equipe"` | Troca os rótulos que aparecem no texto |
| `--limiar-db -40` | Volume mínimo para considerar fala. **Suba** (-40) se estiver captando ruído; **desça** (-55) se estiver perdendo falas baixas. Padrão: -48 |
| `--sem-filtro-eco` | Desliga o filtro de eco (veja abaixo) |
| `--saida arquivo.txt` | Define onde salvar a transcrição |

### Dicas para um bom resultado

- **Use fones de ouvido nas reuniões.** Com caixas de som, o microfone capta o áudio dos participantes. O programa detecta isso comparando o *formato do volume* do microfone com o do áudio do computador (se forem praticamente iguais, é eco) e descarta o trecho antes de transcrever. Funciona bem, mas se você falar **ao mesmo tempo** que o áudio toca, o eco misturado com a sua voz pode passar. Fones evitam o problema por completo.
- **Em aulas e vídeos use `aula`**, não `reuniao`: assim não há microfone para gerar eco.
- **Para aulas técnicas, prefira `--motor whisper`.** O motor `google` costuma errar termos técnicos e estrangeirismos (ex.: "agentes" virar "Argentina", "LLMs" virar "nlms"). Com o `faster-whisper` instalado, o menu já pergunta qual motor usar. Em computadores mais lentos, use `--modelo-whisper base` para o texto não atrasar em relação ao áudio.
- O programa transcreve em trechos de até 15 s e, se a pessoa fala sem parar (como numa aula), corta no ponto de menor volume, entre duas palavras.
- Mantenha o **volume da reunião** em nível confortável: se estiver quase mudo, a fala não é detectada.
- Você não precisa tocar nada especial: o programa captura o que sair na saída de som **padrão** do Windows. Se a reunião estiver tocando em outra saída (ex.: um fone Bluetooth), torne-a a saída padrão ou use `--loopback`.

## Transcrevendo vídeos, áudios e aulas online

```bash
python transcricao_videos.py                          # tudo que estiver em video_transcrição/
python transcricao_videos.py reuniao.mp4 entrevista.mp3   # arquivos específicos
python transcricao_videos.py "D:\Cursos\Python"        # uma PASTA inteira, com subpastas
python transcricao_videos.py https://youtu.be/XXXXXXXX   # um link
python transcricao_videos.py --lista links.txt        # vários links
```

Para cada item, o programa:

1. (se for link) baixa **só o áudio**, para `video_transcrição/`;
2. extrai o áudio para `audio_extraído/<nome>.wav` (mono, 16 kHz);
3. divide o áudio **nas pausas naturais da fala** (sem cortar palavras ao meio);
4. transcreve e salva `transcrição/<nome>.txt`, com o horário de cada fala:

```
[00:00:07] Bom dia a todos, vamos começar a aula.
[00:00:32] O primeiro conceito é o de variável.
```

### Aulas que você assiste online

Há quatro situações, da mais simples à mais trabalhosa:

| Situação | O que fazer |
|---|---|
| **Vídeo já baixado no PC** | Passe o arquivo ou a pasta: `python transcricao_videos.py "D:\Cursos\Python"`. Subpastas são percorridas e aulas com o mesmo nome em módulos diferentes não se sobrescrevem (`Modulo 1 - aula1.txt`, `Modulo 2 - aula1.txt`). |
| **Aula online com link** (YouTube, Vimeo, Google Drive, link direto...) | Passe o link. Para várias aulas, crie um `links.txt` com um link por linha (linhas começadas por `#` são ignoradas) e use `--lista links.txt`. Para uma playlist/curso inteiro, acrescente `--playlist`. |
| **Aula que exige login** (plataforma de curso com sua conta) | Entre na plataforma no navegador e acrescente `--cookies-navegador chrome` (ou `firefox`, `edge`, `brave`). O programa usa o seu login para baixar. |
| **Aula protegida (DRM) ou que não baixa** | Não há como baixar. Dê o play no navegador e use a captura ao vivo, só do áudio do computador: `python transcrever.py aula`. Precisa assistir em velocidade normal (1x). |

Dicas para aulas longas:

- **Prefira `--motor whisper`** (`pip install faster-whisper`). Uma aula de 1 a 2 horas gera centenas de pedidos ao serviço gratuito do Google, que pode falhar ou limitar. O Whisper roda na sua máquina, sem internet e sem limites.
- Se algumas falas falharem, rode de novo com `--refazer`. Itens já concluídos são pulados por padrão, então um lote interrompido pode ser retomado.
- Cada aula ocupa espaço em `audio_extraído/` (cerca de 2 MB por minuto). Pode apagar essa pasta depois, as transcrições ficam em `transcrição/`.

### Opções

| Opção | O que faz |
|---|---|
| `--lista arquivo.txt` | Lê links ou caminhos de um arquivo, um por linha |
| `--playlist` | Se o link for de uma playlist/curso, baixa todos os vídeos |
| `--cookies-navegador NAVEGADOR` | Usa o login do navegador para aulas que exigem conta |
| `--cookies cookies.txt` | Alternativa: arquivo de cookies exportado |
| `--motor whisper` | Transcrição local/offline, mais precisa (`--modelo-whisper small`, `medium`...) |
| `--idioma en-US` | Idioma da fala (padrão `pt-BR`) |
| `--sem-timestamps` | Salva em texto corrido |
| `--refazer` | Refaz mesmo que o `.txt` já exista |
| `--limiar-db -58` | Sensibilidade à fala; desça se o áudio for muito baixo |

## Estrutura de pastas

```
Transcrisor-de-video/
├── transcrever.py            # PONTO DE ENTRADA: menu e comandos (comece por aqui)
├── transcricao_reunioes.py   # captura ao vivo: reunião e aula (Windows)
├── transcricao_videos.py     # modo arquivos
├── listar_dispositivos.py    # diagnóstico de áudio
├── transcritor.py            # núcleo: detecção de fala e motores de transcrição
├── baixador.py               # download do áudio de aulas online (yt-dlp)
├── dispositivos.py           # detecção automática de microfone/saída de som
├── requirements.txt
├── video_transcrição/        # (criada ao rodar) seus vídeos e áudios
├── audio_extraído/           # (criada ao rodar) áudios extraídos
└── transcrição/              # (criada ao rodar) textos gerados
```

## Solução de problemas

**"Não identifica de onde vem o áudio" / só transcreve minha voz ou só a reunião**
Rode `python listar_dispositivos.py --testar` e veja qual linha não está **OK**.
- *Áudio do computador sem sinal*: confirme que a reunião está tocando na saída **padrão** do Windows (Configurações > Sistema > Som). Se usa outra saída, use `--loopback`.
- *Microfone sem sinal*: verifique se não está mudo e se o Windows permite acesso (Configurações > Privacidade > Microfone). Para trocar de microfone, use `--escolher`.

**Aparecem falas repetidas (uma como "Você" e outra como "Participantes")**
É o microfone captando as caixas de som. Se você está assistindo uma aula/vídeo, use `python transcrever.py aula` (sem microfone). Se é uma reunião, use fones de ouvido.

**Está captando ruído ou perdendo falas baixas**
Ajuste `--limiar-db` (veja a tabela de opções).

**`[trecho não transcrito - falha de rede/serviço]`**
O motor `google` precisa de internet e é um serviço gratuito sujeito a limites. O programa tenta 3 vezes antes de desistir. Para nunca depender de internet, use `--motor whisper`. No modo de arquivos, rode novamente com `--refazer`.

**`Este modo ... só funciona no Windows`**
A captura do áudio do computador usa WASAPI (Windows). Em macOS/Linux use o modo de arquivos (grave a reunião e transcreva depois).

**`ERRO ao baixar: ...` ao usar um link**
Leia a mensagem: ela indica se o link está errado, se exige login (use `--cookies-navegador`) ou se tem DRM. Se o erro for genérico, atualize o downloader: `pip install -U yt-dlp` (as plataformas mudam com frequência e versões antigas deixam de funcionar).

**`ffmpeg não conseguiu extrair o áudio`**
O arquivo pode estar corrompido, ser um vídeo sem áudio ou estar sendo usado por outro programa.

## Limitações

- **Não separa os participantes entre si.** Todo o áudio que sai do computador é rotulado como "Participantes", sem distinguir quem é quem. A separação é entre *você* (microfone) e *os outros* (saída de som).
- O motor `google` usa um serviço gratuito e online; para reuniões longas ou sigilosas prefira `--motor whisper`, que roda inteiramente na sua máquina.
- A transcrição ao vivo aparece alguns segundos depois da fala, pois cada trecho só é enviado quando a pessoa faz uma pausa.
- Termos técnicos, nomes próprios e áudio ruim reduzem a precisão. Revise o texto antes de usá-lo como registro oficial.

## Privacidade e uso responsável

Baixe apenas conteúdo que você tem direito de acessar e respeite os termos de uso da plataforma e os direitos autorais: o uso previsto aqui é transcrever aulas para estudo pessoal. O programa não contorna proteções DRM.

Gravar e transcrever uma reunião envolve a voz de outras pessoas. **Avise os participantes e obtenha o consentimento** quando exigido (por exemplo, pela LGPD ou pela política da sua organização). Com `--motor google`, os trechos de áudio são enviados para um serviço do Google; com `--motor whisper`, nada sai do seu computador.
