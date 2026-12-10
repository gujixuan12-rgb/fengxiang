FROM python:3.12-slim
WORKDIR /app
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 \
    FENGXIANG_WEB_HOST=0.0.0.0 FENGXIANG_DATA_DIR=/data
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY fengxiang ./fengxiang
VOLUME /data
EXPOSE 8765
# Mount your config.yaml at /app/config.yaml and pass secrets with --env-file .env
CMD ["python", "-m", "fengxiang", "run"]
