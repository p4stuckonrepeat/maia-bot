FROM python:3.12-slim-trixie AS build
RUN apt-get update && apt-get install -y --no-install-recommends git curl ca-certificates
WORKDIR /app

# Change this when source on the branch must be re-cloned (layer cache bust).
ARG SRC_REV=0550ed6283bb9f1559327160899e73bac9ff4b6e
RUN git clone --depth 1 --branch two-profile-calibration \
      https://github.com/p4stuckonrepeat/maia-bot.git /src \
    && cp /src/profiles/requirements.txt /src/profiles/pack.py ./

RUN pip install --no-cache-dir -r requirements.txt

RUN mkdir /models && for name in tal hikaru; do \
      curl -fsSL --retry 3 \
        "https://github.com/p4stuckonrepeat/maia-bot/releases/download/$name-model/$name-79m.pt" \
        -o "/models/$name-79m.pt" || exit 1; \
    done \
    && python pack.py /models && rm /models/*-79m.pt

# Enable CORS so the chess.com userscript can talk to the server
RUN python - <<'EOF'
from pathlib import Path
import re

p = Path("/src/profiles/server.py")
text = p.read_text()

if "from fastapi.middleware.cors import CORSMiddleware" not in text:
    text, import_count = re.subn(
        r"(?m)^(from fastapi import [^\n]*\bFastAPI\b[^\n]*)$",
        lambda match: match.group(1) + "\nfrom fastapi.middleware.cors import CORSMiddleware",
        text,
        count=1,
    )
    if import_count != 1:
        raise SystemExit("Could not find the FastAPI import in profiles/server.py")

if "app.add_middleware(CORSMiddleware" not in text:
    cors_block = '''
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)
'''
    text = re.sub(
        r'(app\s*=\s*FastAPI\([^)]*\))',
        r'\1\n' + cors_block,
        text,
        count=1
    )

p.write_text(text)
print("CORS middleware added")
EOF

FROM python:3.12-slim-trixie
RUN apt-get update && apt-get install -y --no-install-recommends stockfish libgomp1 \
    && rm -rf /var/lib/apt/lists/*

COPY --from=build /usr/local /usr/local
COPY --from=build /models /models

WORKDIR /app
COPY --from=build /src/config-tal.yml /src/config-hikaru.yml ./
COPY --from=build /src/bot/*.py bot/
COPY --from=build /src/tal/*.py /src/tal/tal-motifs.json tal/
COPY --from=build /src/profiles/*.py profiles/

ENV PYTHONDONTWRITEBYTECODE=1 \
    OMP_NUM_THREADS=1 \
    MKL_NUM_THREADS=1

USER 65534:65534
RUN REAL_MODELS=1 python -m unittest profiles.test_service

EXPOSE 8080
CMD ["python", "-m", "uvicorn", "profiles.server:app", "--host", "0.0.0.0", "--port", "8080", "--workers", "1"]