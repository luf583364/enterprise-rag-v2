# Build context MUST contain only this Dockerfile, two workers and the fixed copy core.
# Never pass the repository, .env, project files or user directories to Docker.
ARG BASE_IMAGE=python:3.12-slim-bookworm
FROM ${BASE_IMAGE}
ARG DSH_VERSION=0.2.1rc2
LABEL enterprise-rag.office.sdk="0.2.1rc2"
LABEL enterprise-rag.office.profile="enterprise-office-sdk.v1"
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PYTHONUTF8=1 \
    DSH_RESOURCE_CACHE=/opt/dsh-resources DSH_TELEMETRY_MODE=OFF \
    HOME=/task/home DSH_HOME=/task/dsh-home
RUN apt-get update && apt-get install -y --no-install-recommends \
    ca-certificates fontconfig fonts-noto-cjk libnss3 libnspr4 libdbus-1-3 \
    libx11-6 libxext6 libxrender1 libsm6 libice6 libglib2.0-0 libxinerama1 \
    libxrandr2 libxdamage1 libxfixes3 libcups2 libgomp1 \
    && rm -rf /var/lib/apt/lists/*
RUN python -m pip install --no-cache-dir \
    "deepseek-harness-sdk==${DSH_VERSION}" "deepseek-harness-runtime-bin==${DSH_VERSION}" \
    "Pillow==12.3.0" "openpyxl==3.1.5" "et-xmlfile==2.0.0"
COPY skills_v1_dsh_agent_worker.py /opt/enterprise-office/worker.py
COPY skills_v1_office_operations.py /opt/enterprise-office/skills_v1_office_operations.py
COPY office_workbook_copy_core.py /opt/enterprise-office/office_workbook_copy_core.py
RUN OFFICE_IMAGE_BUILD=1 python /opt/enterprise-office/worker.py --prepare-resources \
    && chmod -R a-w /opt/enterprise-office /opt/dsh-resources \
    && mkdir -p /task && chown 10001:10001 /task
# Downloaders create private cache directories. Normalize public image resources
# separately so their successful build cache is retained across permission fixes.
RUN chmod -R a+rX,a-w /opt/enterprise-office /opt/dsh-resources
USER 10001:10001
WORKDIR /task
ENTRYPOINT ["python", "-I", "-B", "-X", "utf8", "/opt/enterprise-office/worker.py"]
