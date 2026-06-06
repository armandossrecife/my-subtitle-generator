#!/usr/bin/env bash
set -Eeuo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
LOG_DIR="${ROOT_DIR}/logs"
STARTUP_LOG="${LOG_DIR}/startup.log"
HOST="${HOST:-0.0.0.0}"
PORT="${PORT:-8000}"
export UV_CACHE_DIR="${UV_CACHE_DIR:-${ROOT_DIR}/.uv-cache}"

mkdir -p "${LOG_DIR}"

log_event() {
  local level="$1"
  local message="$2"
  local timestamp
  timestamp="$(date '+%Y-%m-%d %H:%M:%S')"
  printf '%s | %-8s | %s\n' "${timestamp}" "${level}" "${message}" | tee -a "${STARTUP_LOG}"
}

on_error() {
  local exit_code="$?"
  log_event "ERROR" "Falha na inicializacao. Codigo de saida: ${exit_code}. Linha: ${BASH_LINENO[0]}."
  exit "${exit_code}"
}

trap on_error ERR

cd "${ROOT_DIR}"

log_event "INFO" "==== Inicio da inicializacao da aplicacao ===="
log_event "INFO" "Diretorio do projeto: ${ROOT_DIR}"
log_event "INFO" "Cache local do uv: ${UV_CACHE_DIR}"

if ! command -v uv >/dev/null 2>&1; then
  log_event "ERROR" "Gerenciador uv nao encontrado no PATH. Instale com: curl -LsSf https://astral.sh/uv/install.sh | sh"
  exit 1
fi

UV_BIN="$(command -v uv)"
log_event "INFO" "uv encontrado em: ${UV_BIN}"
log_event "INFO" "Versao do uv: $(uv --version)"

log_event "INFO" "Sincronizando dependencias declaradas em pyproject.toml."
uv sync --extra dev 2>&1 | while IFS= read -r line; do
  log_event "UV" "${line}"
done
log_event "INFO" "Dependencias sincronizadas com sucesso."

log_event "INFO" "Checando import do pacote whisper dentro do ambiente uv."
uv run python -c "import whisper; print('openai-whisper importado com sucesso:', getattr(whisper, '__file__', 'sem caminho'))" 2>&1 | while IFS= read -r line; do
  log_event "CHECK" "${line}"
done

log_event "INFO" "Checando binarios externos ffmpeg e ffprobe."
uv run python -c "import shutil; missing=[x for x in ('ffmpeg','ffprobe') if not shutil.which(x)]; print('ffmpeg:', shutil.which('ffmpeg')); print('ffprobe:', shutil.which('ffprobe')); raise SystemExit(1 if missing else 0)" 2>&1 | while IFS= read -r line; do
  log_event "CHECK" "${line}"
done

export PYTHONPATH="${PYTHONPATH:-}:${ROOT_DIR}"
export PIPELINE_STRICT_STARTUP=1

log_event "INFO" "Iniciando Uvicorn em http://${HOST}:${PORT}."
exec uv run uvicorn app.main:app --host "${HOST}" --port "${PORT}"
