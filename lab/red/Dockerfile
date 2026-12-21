# Estação do Red. Roda sob gVisor (runsc) e só enxerga a rede interna do laboratório.
# O agente não entra aqui: o harness executa cada comando por fora e registra o gabarito.
FROM debian:12-slim
ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update \
 && apt-get install -y --no-install-recommends nmap hydra sshpass openssh-client curl \
      netcat-openbsd python3 ca-certificates \
 && rm -rf /var/lib/apt/lists/*
COPY listas/ /listas/
WORKDIR /root
CMD ["sleep", "infinity"]
