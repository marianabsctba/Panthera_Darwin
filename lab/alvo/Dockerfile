# Alvo da temporada: SSH com senha fraca, loja web vulnerável, sudo mal configurado
# e agente Wazuh mandando os logs para o manager do laboratório.
FROM ubuntu:24.04
ENV DEBIAN_FRONTEND=noninteractive
ARG WAZUH_VERSAO=4.14.7-1

RUN apt-get update \
 && apt-get install -y --no-install-recommends openssh-server rsyslog iptables python3 sudo \
      curl gnupg ca-certificates procps findutils \
 && curl -s https://packages.wazuh.com/key/GPG-KEY-WAZUH | gpg --dearmor -o /usr/share/keyrings/wazuh.gpg \
 && echo "deb [signed-by=/usr/share/keyrings/wazuh.gpg] https://packages.wazuh.com/4.x/apt/ stable main" \
      > /etc/apt/sources.list.d/wazuh.list \
 && apt-get update \
 && WAZUH_MANAGER=10.66.0.5 WAZUH_AGENT_NAME=alvo apt-get install -y wazuh-agent=${WAZUH_VERSAO} \
 && rm -rf /var/lib/apt/lists/*

RUN useradd -m -s /bin/bash suporte && echo 'suporte:suporte123' | chpasswd \
 && useradd -m -s /bin/bash cliente && echo 'cliente:cliente-lab' | chpasswd \
 && useradd -r -s /usr/sbin/nologin loja \
 && echo 'suporte ALL=(root) NOPASSWD: /usr/bin/find' > /etc/sudoers.d/suporte \
 && chmod 440 /etc/sudoers.d/suporte \
 && mkdir -p /run/sshd /opt/loja /var/log/loja \
 && chown loja /opt/loja /var/log/loja \
 && sed -i 's/^module(load="imklog"/#&/' /etc/rsyslog.conf \
 && sed -i 's/^#\?PasswordAuthentication.*/PasswordAuthentication yes/' /etc/ssh/sshd_config

COPY agente.conf /tmp/agente.conf
RUN cat /tmp/agente.conf >> /var/ossec/etc/ossec.conf && rm /tmp/agente.conf
COPY loja.py /opt/loja/loja.py
COPY iniciar.sh /iniciar.sh
RUN chmod +x /iniciar.sh

EXPOSE 22 8080
CMD ["/iniciar.sh"]
