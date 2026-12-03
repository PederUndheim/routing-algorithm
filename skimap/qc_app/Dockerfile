# The quality check API: stdlib http.server plus the Azure SDKs. Code only -
# the track tiles are mounted from the file share (see deploy/qc.sh), so the
# image can be public. backend/corridors.json (from prepare.py) holds each
# corridor's class and comes along with the code.
#
# Built from skimap/qc_app:
#   docker build -t skimap-kvalitet-api skimap/qc_app
FROM python:3.12-slim

# Links the GHCR package to the repository, so the workflow token may push to it.
LABEL org.opencontainers.image.source=https://github.com/PederUndheim/routing-algorithm

WORKDIR /app
COPY backend/requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt

COPY __init__.py qc_app/__init__.py
COPY backend qc_app/backend

# The commit, so /health says which build is live - see the deploy workflow.
ARG VERSION=dev
ENV PYTHONUNBUFFERED=1 QC_VERSION=$VERSION
EXPOSE 8000
CMD ["python", "-m", "qc_app.backend.server", "--host", "0.0.0.0", "--port", "8000"]
