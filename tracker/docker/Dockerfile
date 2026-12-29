FROM python:3.13-slim
WORKDIR /app
ENV PYTHONUNBUFFERED=1
RUN pip install --no-cache-dir "boto3>=1.35,<2"
COPY *.py config.json ./
COPY docker/feeder.py docker/index.html ./
