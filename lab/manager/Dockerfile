# Manager exclusivo do laboratório, separado do Wazuh do SOC. Sem indexer e sem
# filebeat: o juiz lê o alerts.json direto.
FROM wazuh/wazuh-manager:4.14.7
RUN rm -rf /etc/services.d/filebeat /etc/cont-init.d/1-config-filebeat \
           /etc/s6-overlay/s6-rc.d/filebeat 2>/dev/null; true
COPY 3-darwin /etc/cont-init.d/3-darwin
RUN chmod +x /etc/cont-init.d/3-darwin
