#!/bin/bash
# Local Play only. Resolve the Compose alias before the image blocks DNS.
set -euo pipefail
gateway=$(getent ahostsv4 manager | awk '$2 == "STREAM" && !ip {ip=$1} END {print ip}')
[[ "$gateway" =~ ^[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+$ ]]
/usr/local/bin/network-isolation.sh
iptables -S OUTPUT | grep -q '^-P OUTPUT DROP$'
iptables -I OUTPUT 1 -p tcp -d "$gateway" --dport 51124 -j ACCEPT
export NAIJ_COLAB_GATEWAY_IP="$gateway"

# Bind mounts on the same filesystem need not have different device IDs.
# Some rootless engines set the nested volume's owner when attaching it.
account=/home/jovyan/.config/jupyterlab-colab
mountpoint -q /home/jovyan
mountpoint -q "$account"
chown -h 1000:100 "$account"
chmod 0700 "$account"
export UNZIP_DISABLE_ZIPBOMB_DETECTION=TRUE
exec runuser -u "$NB_USER" -- jupyter lab --ip=0.0.0.0 --port=8888 --no-browser \
    --ServerApp.base_url="$1" --ServerApp.allow_origin="$NAIJ_COLAB_ORIGIN" \
    --ServerApp.disable_check_xsrf=False
