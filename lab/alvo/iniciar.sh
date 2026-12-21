#!/bin/sh
set -e
touch /var/log/auth.log /var/log/loja/access.log
chown syslog:adm /var/log/auth.log  # o rsyslog do Ubuntu escreve como syslog, não como root
chmod 640 /var/log/auth.log
chown loja /var/log/loja/access.log
rsyslogd
/usr/sbin/sshd
/var/ossec/bin/wazuh-control start
exec runuser -u loja -- python3 /opt/loja/loja.py
