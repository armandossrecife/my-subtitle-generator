# Documento de Especificação Técnica: Pipeline de Legendagem de Vídeo

**Versão do Documento:** 1.0  
**Data:** 07 de Junho de 2026  
**Status:** Especificação Técnica e Plano de Refatoração  
**Tecnologia Principal:** FastAPI, OpenAI Whisper, FFmpeg, SQLite  
**Autor:** Armando Soares Sousa

**Documento de Especificação Técnica e Arquitetura de Software (TDD/SAD)** elaborado, estruturado e profissionalizado com base no projet. Este documento serve como referência para desenvolvedores, arquitetos de software e gestores de projeto, preparando o sistema para uma transição de protótipo para um ambiente de produção robusto.

## 1. Introdução

### 1.1. Propósito
Este documento descreve a arquitetura, o fluxo de dados, os componentes e as diretrizes de evolução do sistema **Pipeline de Legendagem de Vídeo**. O sistema é uma aplicação web full-stack projetada para automatizar a transcrição de arquivos de áudio e vídeo, a geração de legendas sincronizadas e a queima (hardcode) dessas legendas no arquivo de mídia final.

### 1.2. Escopo
O escopo atual abrange o upload de mídias, processamento assíncrono local, geração de artefatos intermediários (`.txt`, `.srt`) e o arquivo final (`.mp4` legendado). O documento também detalha as lacunas atuais do protótipo e o roadmap técnico para endurecimento (hardening) em produção.


## 2. Arquitetura do Sistema

### 2.1. Visão Geral da Arquitetura
O sistema adota uma arquitetura monolítica modular, separando claramente a camada de apresentação (Frontend Estático), a camada de aplicação (API REST FastAPI), a camada de persistência (SQLite) e a camada de processamento pesado (Pipeline Background com FFmpeg/Whisper).

```text
[Cliente Web (HTML/JS/CSS)] 
        │ (HTTP REST + SSE)
        ▼
[API FastAPI (Uvicorn)] ───► [SQLite (Metadados e Logs)]
        │
        ▼ (ThreadPoolExecutor)
[Motor de Pipeline (Background)]
        ├──► [FFprobe] (Inspeção de Mídia)
        ├──► [OpenAI Whisper] (ASR / Transcrição)
        └──► [FFmpeg] (Renderização e Queima de Legenda)
```

### 2.2. Stack Tecnológico
| Camada | Tecnologias |
| :--- | :--- |
| **Backend API** | Python 3.10+, FastAPI, Uvicorn, Pydantic, `python-multipart` |
| **Processamento de Mídia** | FFmpeg, FFprobe |
| **Inteligência Artificial** | OpenAI Whisper (via biblioteca `whisper`) |
| **Persistência** | SQLAlchemy (ORM), SQLite (Banco de dados local) |
| **Frontend** | HTML5, CSS3, JavaScript (Vanilla), Fetch API, Server-Sent Events (SSE) |
| **Gerenciamento de Ambiente** | `uv` (recomendado), `pip`, `pyproject.toml` |

### 2.3. Estrutura de Diretórios (Padrão de Distribuição)
*Nota: Artefatos de build, caches e bancos de dados locais devem ser excluídos do controle de versão e do pacote de distribuição.*

```text
pipeline_legenda_video/
├── app/
│   ├── main.py            # Ponto de entrada, rotas da API e configuração do app
│   ├── pipeline.py        # Núcleo da lógica de processamento de mídia
│   ├── models.py          # Definição dos modelos SQLAlchemy (ORM)
│   ├── schemas.py         # Modelos de validação e serialização Pydantic
│   ├── database.py        # Configuração e sessão do banco de dados
│   ├── config.py          # Variáveis de ambiente e configurações globais
 is ├── logging_utils.py   # Configuração de logging (arquivo e console)
├── static/                # Frontend estático
│   ├── index.html
│   ├── app.js
│   └── styles.css
├── scripts/
│   └── start_app.sh       # Script de inicialização e verificação de dependências
├── tests/                 # Suite de testes (pytest)
│   ├── test_api.py
│   └── test_pipeline.py
├── .gitignore             # Regras para excluir __MACOSX, .db, logs, caches, uploads
├── pyproject.toml         # Dependências e metadados do projeto
└── run.sh                 # Atalho para execução do servidor de desenvolvimento
```
*(Diretórios `uploads/`, `work/`, `videos_com_legenda/` e `logs/` são gerados dinamicamente em runtime e não devem ser versionados).*


## 3. Fluxo de Dados e Pipeline de Processamento

O núcleo do sistema (`app/pipeline.py`) executa uma máquina de estados determinística para cada job.

1. **Recebimento:** O arquivo é recebido via `POST /api/upload` e salvo em `uploads/`. Um registro `VideoJob` é criado no SQLite com status `PENDENTE`.
2. **Inspeção Prévia:** O `ffprobe` analisa o arquivo para determinar a presença de streams de vídeo e áudio, além da duração total.
3. **Tratamento de Edge Case (Áudio Puro):** Se o arquivo for identificado como contendo *apenas áudio*, o pipeline executa um passo intermediário: gera um vídeo de fundo preto (1920x1080) e multiplexa o áudio original a ele, criando um arquivo de trabalho em `work/`.
4. **Transcrição (ASR):** O modelo Whisper é carregado e processa o stream de áudio, gerando segmentos com timestamps e texto.
5. **Formatação:** Os dados brutos do Whisper são convertidos em:
   - Arquivo de texto simples (`.txt`).
   - Arquivo de texto com marcação de tempo.
   - Arquivo de legenda no padrão SubRip (`.srt`).
6. **Renderização (Queima):** O `FFmpeg` utiliza o filtro `subtitles` (ou `ass` com estilo forçado) para renderizar a legenda diretamente no quadro de vídeo. O resultado é salvo em `videos_com_legenda/`.
7. **Finalização:** O status do `VideoJob` é atualizado para `CONCLUÍDO`. Os logs são persistidos.



## 4. Especificação dos Componentes

### 4.1. API REST (`app/main.py`)
| Método | Endpoint | Descrição |
| :--- | :--- | :--- |
| `GET` | `/` | Serve o arquivo `static/index.html`. |
| `POST` | `/api/upload` | Recebe o arquivo de mídia, valida a extensão e cria o job. |
| `POST` | `/api/videos/{job_id}/process` | Enfileira o job para processamento em background. |
| `GET` | `/api/videos` | Lista todos os jobs registrados no sistema. |
| `GET` | `/api/videos/{job_id}` | Obtém o status e metadados de um job específico. |
| `GET` | `/api/videos/{job_id}/logs` | Obtém o histórico de logs de um job. |
| `GET` | `/api/videos/{job_id}/logs/stream` | **SSE:** Stream de logs em tempo real para o frontend. |
| `GET` | `/api/videos/{job_id}/download` | Download do arquivo `.mp4` final processado. |
| `GET` | `/api/videos/{job_id}/subtitle/download`| Download do arquivo `.srt` gerado. |
| `GET` | `/api/videos/{job_id}/transcript-timed/download` | Download da transcrição com timestamps. |

### 4.2. Modelagem de Dados (`app/models.py`)
- **`VideoJob`**: `id` (UUID), `original_filename`, `status` (ENUM: pendente, processando, concluido, falha), `created_at`, `updated_at`, `file_path`, `output_path`.
- **`ProcessingLog`**: `id`, `job_id` (FK), `timestamp`, `level` (INFO, ERROR, DEBUG), `message`.
- **`DownloadRecord`**: `id`, `job_id` (FK), `file_type` (video, srt, txt), `downloaded_at`.

### 4.3. Frontend (`static/app.js`)
Utiliza a API `Fetch` para interações CRUD e a API `EventSource` para estabelecer uma conexão persistente com o endpoint de logs, atualizando a interface do usuário (UI) em tempo real sem a necessidade de *polling*.


## 5. Análise de Riscos e Estratégias de Mitigação

| ID | Risco Identificado | Impacto | Prob. | Estratégia de Mitigação (Ação Requerida) |
| :--- | :--- | :--- | :--- | :--- |
| **R1** | **Carga repetitiva do modelo Whisper:** O modelo é recarregado da RAM/Disco a cada job, causando *overhead* de memória e tempo. | Alto | Alta | Implementar um padrão **Singleton/Cache** (`_MODEL_CACHE`) para manter o modelo carregado na memória entre as requisições. |
| **R2** | **Fila de processamento em memória:** `ThreadPoolExecutor` perde jobs em caso de reinício do servidor e não escala entre múltiplos workers do Uvicorn. | Alto | Média | Migrar para um broker de mensagens persistente (ex: **Celery + Redis** ou **RQ**) para garantir durabilidade e *retry* de jobs falhos. |
| **R3** | **Ausência de limite de upload:** Risco de esgotamento de disco (DoS) por upload de arquivos excessivamente grandes. | Alto | Média | Implementar validação de tamanho no middleware do FastAPI (ex: limite de 1GB) e configurar limites no servidor web (Nginx/Uvicorn). |
| **R4** | **Poluição do repositório:** Arquivos como `__MACOSX`, `.db`, `logs/` e caches estão sendo empacotados. | Médio | Alta | Refinar o `.gitignore` e criar um script `scripts/clean_dist.sh` para sanitizar o diretório antes do empacotamento. |
| **R5** | **Legenda (.srt) com blocos ilegíveis:** Segmentos muito longos do Whisper geram legendas que excedem o tempo de leitura ou o número de caracteres por linha. | Médio | Média | Implementar um algoritmo de pós-processamento no `.srt` que divida blocos respeitando: máx. 2 linhas, 42 caracteres/linha e 7 segundos de duração. |
| **R6** | **Estilo de legenda hardcoded:** A formatação visual (fonte, cor, posição) está fixa no código Python. | Baixo | Baixa | Expor parâmetros de estilo (fonte, tamanho, cor, margem) via `schemas.py` e permitir configuração na interface web. |



## 6. Roadmap de Evolução e Recomendações

Para elevar o projeto de um "protótipo funcional" a uma "aplicação pronta para produção", as seguintes tarefas devem ser priorizadas:

### 🔴 Alta Prioridade (Fundação e Estabilidade)
1. **Sanitização do Código-Fonte:** Remover imediatamente `__MACOSX`, `.DS_Store`, `.pytest_cache`, `.uv-cache`, `pipeline_legenda_video.db` e logs do repositório.
2. **Cache do Modelo Whisper:** Refatorar `transcribe_with_whisper` para utilizar um dicionário global ou `functools.lru_cache` para o carregamento do modelo.
3. **Limites de Upload:** Adicionar validação de tamanho de arquivo no endpoint `/api/upload`.
4. **Rotina de Limpeza (Cron Job):** Implementar um script ou tarefa em background que apague arquivos em `uploads/`, `work/` e `videos_com_legenda/` com mais de X dias.
5. **Execução dos Testes:** Garantir que `uv run pytest` ou `pytest` execute com sucesso em um ambiente limpo, cobrindo o fluxo do pipeline.

### 🟡 Média Prioridade (Experiência do Usuário e Robustez)
1. **Refinamento do SRT:** Implementar a lógica de quebra de linhas e duração máxima por bloco de legenda.
2. **Personalização:** Permitir que o usuário escolha o tamanho da fonte e a cor da legenda via formulário no frontend.
3. **Feedback de Progresso:** Estimar e transmitir a porcentagem de conclusão do job via SSE (ex: "Transcrevendo: 45%", "Renderizando: 80%").
4. **Gerenciamento de Jobs:** Adicionar endpoint `DELETE /api/videos/{job_id}` e botão na UI para excluir jobs e liberar espaço em disco.
5. **Validação Prévia:** Executar uma chamada rápida ao `ffprobe` imediatamente após o upload para rejeitar arquivos corrompidos antes de criar o job.

### 🟢 Baixa Prioridade (Features e DevOps)
1. **Containerização:** Criar `Dockerfile` e `docker-compose.yml` (incluindo Redis, se a fila for migrada) para garantir reprodutibilidade do ambiente (especialmente para dependências do FFmpeg e Whisper).
2. **Suporte a Formatos Adicionais:** Gerar arquivos `.vtt` (WebVTT) além do `.srt` para compatibilidade com players web HTML5 nativos.
3. **Seleção de Modelo:** Permitir que o usuário escolha o tamanho do modelo Whisper (ex: `base`, `small`, `medium`) no upload, balanceando velocidade e precisão.
4. **Autenticação:** Adicionar JWT ou autenticação básica se a aplicação for exposta em uma rede não confiável.



## 7. Guia de Implantação e Operações

### 7.1. Pré-requisitos do Sistema
- Python 3.10 ou superior.
- FFmpeg e FFprobe instalados e disponíveis no `PATH` do sistema.
- (Opcional, mas recomendado) Gerenciador de pacotes `uv`.

### 7.2. Configuração do Ambiente
```bash
# 1. Clonar e entrar no diretório
git clone <repositorio>
cd pipeline_legenda_video

# 2. Sincronizar dependências (Recomendado com uv)
uv sync --extra dev

# OU usando pip tradicional
pip install -r requirements.txt

# 3. Garantir que o FFmpeg está instalado
ffmpeg -version
ffprobe -version
```

### 7.3. Execução dos Testes
Antes de qualquer deploy, validar a integridade do código:
```bash
uv run pytest -v --cov=app
# ou
python -m pytest -v
```

### 7.4. Inicialização da Aplicação
Utilizar o script fornecido para garantir que o ambiente está correto:
```bash
chmod +x scripts/start_app.sh
./scripts/start_app.sh
```
*A aplicação estará disponível em `http://localhost:8000`.*


## 8. Veredito Técnico Final

O projeto **Pipeline de Legendagem de Vídeo** apresenta uma arquitetura de software coerente, com excelente separação de responsabilidades e um fluxo de dados bem definido. A implementação do tratamento de edge cases (arquivos de áudio puro) e o uso de Server-Sent Events para logs em tempo real demonstram um alto nível de maturidade para um protótipo.

No entanto, para operar em um ambiente de produção com múltiplos usuários e arquivos de grande porte, é **imperativo** executar as tarefas de Alta Prioridade do roadmap, com ênfase na implementação de cache do modelo Whisper, limites de upload e migração para uma fila de tarefas persistente. Com essas ajustes, o sistema se tornará uma ferramenta robusta, escalável e de fácil manutenção.
