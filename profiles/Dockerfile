FROM python:3.12-slim-trixie AS build
RUN apt-get update && apt-get install -y --no-install-recommends git curl ca-certificates
WORKDIR /app

COPY profiles/requirements.txt profiles/pack.py ./

RUN pip install --no-cache-dir -r requirements.txt

RUN mkdir /models && for name in tal hikaru; do \
      curl -fsSL --retry 3 \
        "https://github.com/p4stuckonrepeat/maia-bot/releases/download/$name-model/$name-79m.pt" \
        -o "/models/$name-79m.pt" || exit 1; \
    done \
    && python pack.py /models && rm /models/*-79m.pt

FROM python:3.12-slim-trixie
RUN apt-get update && apt-get install -y --no-install-recommends stockfish libgomp1 \
    && rm -rf /var/lib/apt/lists/*

COPY --from=build /usr/local /usr/local
COPY --from=build /models /models

WORKDIR /app
COPY config-tal.yml config-hikaru.yml ./
COPY bot/*.py bot/
COPY tal/*.py tal/tal-motifs.json tal/
COPY profiles/*.py profiles/

ENV PYTHONDONTWRITEBYTECODE=1 \
    OMP_NUM_THREADS=1 \
    MKL_NUM_THREADS=1

COPY book-hikaru.json ./
RUN python -m profiles.openings && rm book-hikaru.json

USER 65534:65534
RUN REAL_MODELS=1 python -m unittest profiles.test_service

ARG APP_REVISION=local
ENV APP_REVISION=$APP_REVISION
EXPOSE 8080
CMD ["python", "-m", "uvicorn", "profiles.server:app", "--host", "0.0.0.0", "--port", "8080", "--workers", "1"]