FROM python:3.15-slim
WORKDIR /app
ENV PYTHONUNBUFFERED=1 DATA_FILE=/data/data.json
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt && mkdir -p /data
COPY . .
CMD ["python", "tagger_bot.py"]
