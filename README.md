# Pipeline Legenda Video

Aplicacao FastAPI para receber um video `.mp4`, transcrever o audio com OpenAI Whisper, gerar transcricao e legenda `.srt`, e produzir um novo MP4 com a legenda queimada sobre o video original.

## Requisitos

- Python 3.10+
- FFmpeg e FFprobe no PATH
- `uv` instalado no PATH

## Como executar

```bash
chmod +x run.sh
./run.sh
```

O script usa `uv sync --extra dev` para criar/sincronizar o ambiente virtual, checa `openai-whisper`, `ffmpeg` e `ffprobe`, e só depois inicia a API. Acesse `http://localhost:8000`.

Os logs da inicializacao ficam em:

- `logs/startup.log`: eventos do script de bootstrap e instalacao/checagem via `uv`.
- `logs/application.log`: eventos de startup do FastAPI, requests e falhas capturadas pela aplicacao.

## Pastas principais

- `uploads`: videos enviados pelo usuario.
- `videos_com_legenda`: videos finais gerados.
- `work`: transcricoes e legendas intermediarias.
- `logs`: logs globais e logs por video.
- `pipeline_legenda_video.db`: banco SQLite da aplicacao.

## Paralelismo

O pipeline processa cada video em um executor de background. Dentro de cada job, a validacao, transcricao e renderizacao final continuam sequenciais porque dependem dos resultados anteriores. Apos o Whisper retornar os segmentos, a geracao dos arquivos TXT e SRT roda em paralelo com `ThreadPoolExecutor`, pois essas escritas usam os mesmos dados e nao dependem uma da outra.
