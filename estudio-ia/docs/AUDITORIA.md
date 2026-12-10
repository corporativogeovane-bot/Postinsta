# Auditoria e resultados de testes

Data: 10/12/2026. Ambiente de teste: Linux (contêiner), Python 3.11, FFmpeg do sistema, sem GPU.

## 1. MoneyPrinterTurbo (base de referência)

Repositório: https://github.com/harry0703/MoneyPrinterTurbo — licença MIT.

| Item | Resultado |
|---|---|
| Suíte de testes própria | **3947 passaram, 88 ignorados, 0 falhas** (~12 min) |
| Chatterbox | Já tem suporte, mas espera um servidor HTTP ligado o tempo todo — não serve para lote no Kaggle. Por isso o Estúdio IA usa um notebook em lote. |
| Imagens SDXL | Tem servidor local de SDXL; inviável na RX 580 com 4 GB. Aqui as imagens de IA vão para o Kaggle. |
| Legenda palavra por palavra, formato 1:1, AMD AMF com reserva | Já existem; o Estúdio IA reimplementa no próprio motor para poder misturar cenas em código. |
| Registro da origem das mídias | Existe de forma básica; aqui virou registro de licença por arquivo + controle de repetição. |
| **Músicas em `resource/songs` (29 arquivos)** | **Vêm de vídeos do YouTube, com aviso de direitos autorais. NÃO use em vídeos publicados.** O Estúdio IA gera a própria trilha. |

Conclusão: o MPT é bom para aprender o fluxo, mas o núcleo do Estúdio IA é próprio (cenas em código +
fila do Kaggle + controle de custos/qualidade). O MPT não foi modificado nem copiado para cá.

## 2. Kaggle (API oficial)

- Biblioteca `kaggle` 2.2.5: `kernels_push`, `kernels_status`, `kernels_output`, datasets privados e
  consulta oficial da cota semanal de GPU.
- A GPU P100 foi aposentada; o padrão é **T4** (`NvidiaTeslaT4`).
- Sem credenciais, o programa para com mensagem clara (testado) em vez de tentar outro caminho.

## 3. Testes automáticos do Estúdio IA

`python -m pytest -q` → **33 passaram, 0 falhas**.

| Arquivo | O que cobre |
|---|---|
| `tests/test_motor.py` (11) | todos os tipos de cena nos 3 formatos, eixos de gráfico, divisão de cenas, alinhamento estimado, legendas SRT, áudio (música, efeitos, mixagem, -14 LUFS) |
| `tests/test_roteiro.py` (11) | esquemas JSON, validação de gatilhos, custos, limite diário, histórico de temas, tradução |
| `tests/test_kaggle.py` (8) | fila, cota insuficiente, envio, retomada, reenvio de itens que falharam, notebook em lote com modelo simulado |
| `tests/test_projeto.py` (3) | projeto completo de ponta a ponta com render real (1:1), aprovação, exportação, versão em outro idioma |

## 4. Testes manuais

- Vídeo de demonstração 9:16 (27,6 s, 1080×1920, H.264 + AAC) com voz real e legendas sincronizadas.
- `python -m estudio demo --previa --formato 16:9`: prévia em 16 s (960×540).
- Conferência visual quadro a quadro de todas as cenas nos 3 formatos (sobreposições corrigidas).

## 5. Ainda NÃO testado (depende das suas chaves ou do seu PC)

| Item | Por quê |
|---|---|
| OpenAI real (aceitação dos esquemas, pesquisa na web) | precisa da sua chave |
| Execução real no Kaggle com Chatterbox | precisa do seu token |
| Pexels/Pixabay ao vivo | precisa das chaves |
| Edge TTS | a rede deste ambiente bloqueia o serviço |
| faster-whisper | não instalado aqui |
| Codificação AMD AMF na RX 580 e o instalador `.bat` | só no seu Windows |

Nenhuma dessas partes está marcada como concluída até ser testada de verdade.
