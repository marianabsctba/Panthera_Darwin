# Usuários legítimos e checagem de SLA. Contexto de build: raiz do repositório.
FROM python:3.12-slim
ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update \
 && apt-get install -y --no-install-recommends sshpass openssh-client \
 && rm -rf /var/lib/apt/lists/*
COPY darwin /app/darwin
WORKDIR /app
ENTRYPOINT ["python", "-m", "darwin.benigno"]
