# Image bot Discord RP (tanpa GUI monitor Tkinter).
# GUI monitor tetap dijalankan di host Windows; di container perannya diganti
# restart policy + healthcheck pada docker-compose.yml.
FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

# Hanya kode runtime bot; file sensitif (.env, karakter, history, log, prompt
# aktif) tidak di-bake ke image dan disediakan lewat volume/env_file.
COPY core ./core
COPY commands ./commands
COPY ui ./ui
COPY behaviour ./behaviour
COPY main.py ./

# Folder runtime (di-mount volume di compose).
RUN mkdir -p characters history logs

CMD ["python", "-u", "main.py"]
