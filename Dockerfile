# JinanFlow container: the full pipeline environment (ingest -> clean -> align -> qc -> features
# -> train -> evaluate -> report). Build with the pinned lock file so the image matches the
# reported results; see docs/容器镜像说明.md for build/run examples.
#
#   docker build -t jinanflow:1.0 .
#   docker run --rm jinanflow:1.0 --stage all --dry-run
FROM python:3.11-slim-bookworm

# p7zip-full: streaming the portal's RAR archives without extracting them to disk
# libgomp1:   OpenMP runtime required by LightGBM
# fonts-noto-cjk: matplotlib renders Chinese labels (station/street names) without tofu
RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        ca-certificates \
        p7zip-full \
        libgomp1 \
        fonts-noto-cjk \
    && rm -rf /var/lib/apt/lists/*

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    MPLBACKEND=Agg

WORKDIR /app

# Dependencies first: the lock file is what the reported metrics were produced with.
COPY requirements-lock.txt pyproject.toml README.md ./
RUN pip install --no-cache-dir -r requirements-lock.txt

COPY src ./src
COPY configs ./configs
COPY provenance ./provenance
COPY tests ./tests
COPY scripts ./scripts

# --no-deps: the locked versions above are authoritative, not the ranges in pyproject.toml
RUN pip install --no-cache-dir --no-deps -e .

# data/, release/ and reports/ are bind-mounted at run time (never baked in: they hold
# trip-derived and git-ignored content).
VOLUME ["/app/data", "/app/release", "/app/reports", "/app/docs/generated"]

ENTRYPOINT ["python", "-m", "jinanflow.pipeline"]
CMD ["--stage", "all", "--dry-run"]
