FROM python:3.11-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

# 后端使用 musicdl 的私有方法 _constructsearchurls/_search，升级前先确认签名未变
RUN pip install "musicdl==2.14.2" "flask>=3.0" "requests>=2.31"

COPY app.py /app/app.py
COPY backend/ /app/backend/
COPY static/ /app/static/

# app.py 把文件下载到同级的 downloads/ 目录
VOLUME ["/app/downloads"]
EXPOSE 5000

CMD ["python", "-m", "flask", "--app", "app", "run", "--host", "0.0.0.0", "--port", "5000"]
