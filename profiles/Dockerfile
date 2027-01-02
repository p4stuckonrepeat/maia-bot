FROM node:22-bookworm-slim AS toby
RUN apt-get update && apt-get install -y --no-install-recommends curl ca-certificates
WORKDIR /toby
COPY players/toby/install.sh players/toby/worker.mjs ./
RUN sh install.sh

FROM python:3.12-slim-trixie AS toby_cpu
RUN pip install --no-cache-dir onnx==1.19.1 numpy==2.2.6 protobuf==6.33.0 ml_dtypes==0.5.3
COPY players/toby/optimize.py /optimize.py
COPY --from=toby /toby /toby
RUN python /optimize.py /toby/toby2_b.body.b8lot.onnx /toby/toby2_b.body.b8lot.onnx

FROM python:3.12-slim-trixie AS build
RUN apt-get update && apt-get install -y --no-install-recommends git curl ca-certificates
WORKDIR /app
COPY profiles/requirements-dsc.txt ./
RUN pip install --no-cache-dir -r requirements-dsc.txt
RUN mkdir /models \
    && for file in dsc-23m-v1.json dsc-23m-v1.safetensors LICENSE; do \
      curl -fsSL --retry 3 \
        "https://huggingface.co/ChessDS/DSC-23M/resolve/62450a46b497bca3d09630290faec05b4dec3dbf/$file" \
        -o "/models/$file" || exit 1; \
    done \
    && cd /models \
    && printf '%s\n' \
        '26d70ab23179cc3ec5f46d6511166015287161c7802d0ad686ab67678ac73328  dsc-23m-v1.json' \
        '740d9393d041508b872643b0393569fdbb1662bb8a19e24159d980343d9f3189  dsc-23m-v1.safetensors' | sha256sum -c -
# Optional archive priors: the default image remains a one-model DSC build.
ARG DSC_INCLUDE_MAIA_PRIOR=0
COPY profiles/pack.py profiles/pack.py
COPY profiles/requirements.txt ./requirements-maia-prior.txt
RUN if [ "$DSC_INCLUDE_MAIA_PRIOR" = "1" ]; then \
      pip install --no-cache-dir -r requirements-maia-prior.txt && \
      for name in tal hikaru; do \
        curl -fsSL --retry 3 "https://github.com/p4stuckonrepeat/maia-bot/releases/download/$name-model/$name-79m.pt" \
          -o "/tmp/$name-79m.pt" || exit 1; \
      done && \
      HF_HUB_OFFLINE=1 python -m profiles.pack /tmp && \
      mv /tmp/tal.half.pt /tmp/hikaru.half.pt /models/ && \
      rm /tmp/tal-79m.pt /tmp/hikaru-79m.pt; \
    fi

FROM python:3.12-slim-trixie
COPY players/src/board.html /players/src/board.html
RUN apt-get update && apt-get install -y --no-install-recommends libgomp1 \
    && rm -rf /var/lib/apt/lists/*
COPY --from=build /usr/local /usr/local
COPY --from=build /models /models
COPY --from=toby /usr/local/bin/node /usr/local/bin/node
COPY --from=toby_cpu /toby /toby
COPY profiles/toby.py profiles/test_toby.py /app/profiles/
WORKDIR /app
COPY calibration/human-stats.json calibration/
COPY calibration/pilot/settings.json calibration/pilot/
COPY bot/__init__.py bot/timing.py bot/session.py bot/quality.py bot/blunder.py bot/memory.py bot/style_memory.py bot/
COPY profiles/toby_style.py profiles/toby_style.json profiles/prepared.py profiles/test_toby_style.py profiles/
COPY profiles/extension_intent.py profiles/tal_rapid.py profiles/extension_plans.py profiles/extension_tactics.py profiles/extension_play.py profiles/test_extension_play.py profiles/
COPY profiles/server_plans.py profiles/test_server_plans.py profiles/players.py profiles/alter_egos.json profiles/test_alter_egos.py profiles/test_chrome_preview_policy.py profiles/
COPY profiles/chrome_openings.py profiles/chrome_hikaru_opening.py profiles/chrome_hikaru_overlap.py profiles/chrome-tal-book.json profiles/hikaru-overlap-book.json profiles/test_chrome_opening_books.py profiles/
COPY profiles/dsc_behavior.py profiles/test_dsc_behavior.py profiles/
COPY profiles/dsc_budget.py profiles/test_dsc_budget.py profiles/
COPY profiles/__init__.py profiles/history.py profiles/practice_http.py profiles/dsc_native.py profiles/dsc_policy.py profiles/dsc_personality.py profiles/dsc_session.py profiles/dsc_middlegame.py profiles/tal_style.py profiles/dsc_maia_prior.py profiles/policy.py profiles/test_dsc_native.py profiles/test_dsc_policy.py profiles/test_dsc_personality.py profiles/test_dsc_middlegame.py profiles/
COPY profiles/isolated_board.py profiles/isolated_board.html profiles/isolated_hikaru.py profiles/isolated_hikaru_residual.py profiles/isolated_hikaru_weights.json profiles/test_isolated_board.py profiles/
COPY profiles/opening-fallback.json profiles/
COPY book-tal.json book-hikaru.json config-tal.yml config-hikaru.yml DSC-NOTICES.md ./
ARG DSC_INCLUDE_MAIA_PRIOR=0
ENV PYTHONDONTWRITEBYTECODE=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 HF_HUB_OFFLINE=1 DSC_MODEL_DIR=/models DSC_MAIA_PRIOR=${DSC_INCLUDE_MAIA_PRIOR}
USER 65534:65534
RUN DSC_HUMAN_TIMING=0 DSC_MAIA_PRIOR=0 REAL_DSC=1 python -m unittest profiles.test_dsc_behavior profiles.test_dsc_budget profiles.test_dsc_native profiles.test_dsc_policy profiles.test_dsc_personality profiles.test_dsc_middlegame profiles.test_isolated_board
RUN if [ "$DSC_INCLUDE_MAIA_PRIOR" = "1" ]; then \
      python -c 'import chess; from profiles.dsc_maia_prior import optional_maia_prior; p=optional_maia_prior(); assert p is not None; b=chess.Board(); assert all(len(p.predict(b,profile=s,time_control="bullet"))==20 for s in ("tal","hiraku"))'; \
    fi
ENV PRACTICE_PLAYERS=1 TOBY_DIR=/toby
RUN test ! -e /usr/games/stockfish && REAL_DSC=1 python -m unittest profiles.test_isolated_board profiles.test_alter_egos profiles.test_server_plans profiles.test_toby_style profiles.test_extension_play profiles.test_chrome_preview_policy profiles.test_chrome_opening_books
RUN python -m unittest profiles.test_toby && python -c "from profiles.toby import Toby; Toby('/toby').close()"
ARG APP_REVISION=local
ENV APP_REVISION=$APP_REVISION
EXPOSE 8080
CMD ["python", "-m", "uvicorn", "profiles.dsc_native:app", "--host", "0.0.0.0", "--port", "8080", "--workers", "1"]
