FROM python:3.11.14-slim-bookworm
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PYTHONNOUSERSITE=1 \
    MALLOC_ARENA_MAX=2 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 \
    TAL_HOST=0.0.0.0 TAL_THREADS=1 TAL_ASSETS=/opt/tal/assets TAL_DB=/data/tal.sqlite3 PORT=8080
WORKDIR /opt/tal
COPY requirements.txt .
RUN pip install --no-cache-dir 'torch==2.8.0+cpu' --index-url https://download.pytorch.org/whl/cpu \
    && pip install --no-cache-dir -r requirements.txt
COPY assets.py server.py container_start.py ./
RUN python assets.py --fetch /opt/tal/assets \
    && groupadd --system --gid 10001 tal \
    && useradd --system --uid 10001 --gid 10001 --home-dir /opt/tal tal \
    && install -d -o 10001 -g 10001 /data
EXPOSE 8080
VOLUME ["/data"]
HEALTHCHECK --interval=30s --timeout=4s --start-period=60s CMD ["python","-c","from urllib.request import urlopen; from os import environ; urlopen('http://127.0.0.1:'+environ['PORT']+'/readyz', timeout=3).close()"]
CMD ["python", "container_start.py"]
