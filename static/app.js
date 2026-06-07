const state = {
  currentJob: null,
  eventSource: null,
};

const els = {
  uploadForm: document.querySelector("#uploadForm"),
  uploadButton: document.querySelector("#uploadButton"),
  videoFile: document.querySelector("#videoFile"),
  uploadProgress: document.querySelector("#uploadProgress"),
  infoName: document.querySelector("#infoName"),
  infoSize: document.querySelector("#infoSize"),
  infoType: document.querySelector("#infoType"),
  infoId: document.querySelector("#infoId"),
  selectedVideoText: document.querySelector("#selectedVideoText"),
  processButton: document.querySelector("#processButton"),
  modelInput: document.querySelector("#modelInput"),
  languageInput: document.querySelector("#languageInput"),
  statusBadge: document.querySelector("#statusBadge"),
  downloadLink: document.querySelector("#downloadLink"),
  logOutput: document.querySelector("#logOutput"),
  clearLogsButton: document.querySelector("#clearLogsButton"),
  refreshHistoryButton: document.querySelector("#refreshHistoryButton"),
  videoTableBody: document.querySelector("#videoTableBody"),
  downloadTableBody: document.querySelector("#downloadTableBody"),
};

function formatBytes(bytes) {
  const units = ["B", "KB", "MB", "GB"];
  let value = bytes;
  let index = 0;
  while (value >= 1024 && index < units.length - 1) {
    value /= 1024;
    index += 1;
  }
  return `${value.toFixed(index === 0 ? 0 : 2)} ${units[index]}`;
}

function setSection(sectionId) {
  document.querySelectorAll(".content-section").forEach((section) => {
    section.classList.toggle("active", section.id === sectionId);
  });
  document.querySelectorAll(".menu-link").forEach((button) => {
    button.classList.toggle("active", button.dataset.section === sectionId);
  });
}

function appendLog(line) {
  els.logOutput.textContent += `${line}\n`;
  els.logOutput.scrollTop = els.logOutput.scrollHeight;
}

async function frontendLog(message, level = "INFO", jobId = state.currentJob?.id ?? null) {
  try {
    await fetch("/api/frontend/log", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ job_id: jobId, level, message }),
    });
  } catch {
    // UI logging must never interrupt the user workflow.
  }
}

function setUploadProgress(percent) {
  const value = Math.max(0, Math.min(100, Math.round(percent)));
  els.uploadProgress.style.width = `${value}%`;
  els.uploadProgress.textContent = `${value}%`;
}

function setStatus(status) {
  els.statusBadge.textContent = status;
  els.statusBadge.classList.remove("completed", "failed");
  if (status === "completed") els.statusBadge.classList.add("completed");
  if (status === "failed") els.statusBadge.classList.add("failed");
}

function bindMenu() {
  document.querySelectorAll(".menu-link").forEach((button) => {
    button.addEventListener("click", () => setSection(button.dataset.section));
  });
}

function uploadVideo(file) {
  const formData = new FormData();
  formData.append("file", file);

  return new Promise((resolve, reject) => {
    const request = new XMLHttpRequest();
    request.open("POST", "/api/upload");
    request.upload.addEventListener("progress", (event) => {
      if (event.lengthComputable) setUploadProgress((event.loaded / event.total) * 100);
    });
    request.addEventListener("load", () => {
      if (request.status >= 200 && request.status < 300) {
        resolve(JSON.parse(request.responseText));
      } else {
        reject(new Error(request.responseText || "Falha no upload."));
      }
    });
    request.addEventListener("error", () => reject(new Error("Falha de rede durante o upload.")));
    request.send(formData);
  });
}

async function handleUpload(event) {
  event.preventDefault();
  const file = els.videoFile.files[0];
  if (!file) return;

  els.uploadButton.disabled = true;
  setUploadProgress(0);
  appendLog(`UI | Iniciando upload: ${file.name}`);
  await frontendLog(`Iniciando upload: ${file.name}`);

  try {
    const job = await uploadVideo(file);
    state.currentJob = job;
    els.infoName.textContent = job.original_filename;
    els.infoSize.textContent = formatBytes(job.file_size);
    els.infoType.textContent = job.mime_type;
    els.infoId.textContent = job.id;
    els.selectedVideoText.textContent = `${job.original_filename} · ${formatBytes(job.file_size)} · ${job.id}`;
    els.processButton.disabled = false;
    setStatus(job.status);
    setUploadProgress(100);
    appendLog(`UI | Upload concluido. ID: ${job.id}`);
    await frontendLog("Upload concluido.", "INFO", job.id);
    setSection("processSection");
    await refreshHistory();
  } catch (error) {
    appendLog(`UI | Erro no upload: ${error.message}`);
    await frontendLog(`Erro no upload: ${error.message}`, "ERROR");
  } finally {
    els.uploadButton.disabled = false;
  }
}

async function startProcessing() {
  if (!state.currentJob) return;
  els.processButton.disabled = true;
  els.downloadLink.classList.add("d-none");
  els.logOutput.textContent = "";
  setStatus("queued");
  await frontendLog("Usuario disparou processamento.");

  const response = await fetch(`/api/videos/${state.currentJob.id}/process`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      model: els.modelInput.value,
      language: els.languageInput.value || "Portuguese",
    }),
  });

  if (!response.ok) {
    const text = await response.text();
    appendLog(`UI | Falha ao iniciar processamento: ${text}`);
    els.processButton.disabled = false;
    return;
  }

  state.currentJob = await response.json();
  listenLogs(state.currentJob.id);
  pollStatus(state.currentJob.id);
}

function listenLogs(jobId) {
  if (state.eventSource) state.eventSource.close();
  state.eventSource = new EventSource(`/api/videos/${jobId}/logs/stream`);
  state.eventSource.onmessage = (event) => {
    const row = JSON.parse(event.data);
    appendLog(`${row.created_at} | ${row.level.padEnd(7)} | ${row.source} | ${row.message}`);
  };
  state.eventSource.onerror = () => {
    state.eventSource.close();
  };
}

async function pollStatus(jobId) {
  const response = await fetch(`/api/videos/${jobId}`);
  if (!response.ok) return;
  const job = await response.json();
  state.currentJob = job;
  setStatus(job.status);
  if (job.status === "completed") {
    els.downloadLink.href = `/api/videos/${job.id}/download`;
    els.downloadLink.classList.remove("d-none");
    els.processButton.disabled = false;
    await refreshHistory();
    return;
  }
  if (job.status === "failed") {
    appendLog(`UI | Processamento falhou: ${job.error_message || "erro nao informado"}`);
    els.processButton.disabled = false;
    await refreshHistory();
    return;
  }
  window.setTimeout(() => pollStatus(jobId), 1500);
}

async function refreshHistory() {
  const [videosResponse, downloadsResponse] = await Promise.all([fetch("/api/videos"), fetch("/api/downloads")]);
  const videos = await videosResponse.json();
  const downloads = await downloadsResponse.json();

  els.videoTableBody.innerHTML = videos
    .map((video) => {
      const output = video.status === "completed"
        ? `<a class="link-light" href="/api/videos/${video.id}/download">baixar</a>`
        : "-";
      const subtitle = video.status === "completed"
        ? `<a class="link-light" href="/api/videos/${video.id}/subtitle/download">baixar .srt</a>`
        : "-";
      const timedTranscript = video.status === "completed"
        ? `<a class="link-light" href="/api/videos/${video.id}/transcript-timed/download">baixar .txt</a>`
        : "-";
      return `
        <tr>
          <td><button class="btn btn-sm btn-outline-light" data-job="${video.id}">${video.id.slice(0, 8)}</button></td>
          <td>${video.original_filename}</td>
          <td>${formatBytes(video.file_size)}</td>
          <td>${video.status}</td>
          <td>${output}</td>
          <td>${subtitle}</td>
          <td>${timedTranscript}</td>
          <td><button class="btn btn-sm btn-light" data-logs="${video.id}">ver logs</button></td>
        </tr>
      `;
    })
    .join("");

  els.downloadTableBody.innerHTML = downloads
    .map((download) => `
      <tr>
        <td>${new Date(download.downloaded_at).toLocaleString()}</td>
        <td>${download.job_id.slice(0, 8)}</td>
        <td>${download.original_filename}</td>
        <td>${download.output_filename}</td>
      </tr>
    `)
    .join("");
}

async function showHistoricalLogs(jobId) {
  const response = await fetch(`/api/videos/${jobId}/logs`);
  const rows = await response.json();
  els.logOutput.textContent = "";
  rows.forEach((row) => appendLog(`${row.created_at} | ${row.level.padEnd(7)} | ${row.source} | ${row.message}`));
  setSection("processSection");
}

function bindTables() {
  els.videoTableBody.addEventListener("click", async (event) => {
    const button = event.target.closest("button");
    if (!button) return;
    if (button.dataset.logs) await showHistoricalLogs(button.dataset.logs);
    if (button.dataset.job) {
      const response = await fetch(`/api/videos/${button.dataset.job}`);
      state.currentJob = await response.json();
      els.selectedVideoText.textContent = `${state.currentJob.original_filename} · ${formatBytes(state.currentJob.file_size)} · ${state.currentJob.id}`;
      els.processButton.disabled = false;
      setStatus(state.currentJob.status);
      setSection("processSection");
    }
  });
}

els.uploadForm.addEventListener("submit", handleUpload);
els.processButton.addEventListener("click", startProcessing);
els.clearLogsButton.addEventListener("click", () => {
  els.logOutput.textContent = "";
});
els.refreshHistoryButton.addEventListener("click", refreshHistory);

bindMenu();
bindTables();
refreshHistory();
