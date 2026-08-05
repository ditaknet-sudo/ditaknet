#!/usr/bin/env bash
# Detect the Linux host LAN and write DITAKNET_HOST_SUBNETS into config/runtime.env.
# Prefer host networking for discovery on Linux/TrueNAS:
#   docker compose -f docker-compose.yml -f docker-compose.host-network.yml up -d
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
ENV_FILE="${ROOT}/config/runtime.env"

is_skip() {
  case "$1" in
    127.*|169.254.*|172.17.*|172.18.*|172.19.*|172.20.*|172.21.*|192.168.65.*|192.168.99.*) return 0 ;;
    *) return 1 ;;
  esac
}

cidrs=()
while read -r iface cidr; do
  [ -z "${cidr:-}" ] && continue
  ip="${cidr%/*}"
  is_skip "$ip" && continue
  case "$ip" in
    10.*|192.168.*|172.1[6-9].*|172.2[0-9].*|172.3[0-1].*) ;;
    *) continue ;;
  esac
  # Skip docker/cni style interface names.
  case "$iface" in
    docker*|br-*|veth*|cni*|flannel*|virbr*|podman*|nerdctl*) continue ;;
  esac
  cidrs+=("$cidr")
done < <(ip -o -4 addr show scope global 2>/dev/null | awk '{print $2, $4}')

if [ "${#cidrs[@]}" -eq 0 ]; then
  echo "No host LAN subnet detected. Enter the network manually in setup." >&2
  exit 0
}

# Prefer 192.168/24 then 10.x.
IFS=$'\n' ranked=($(printf '%s\n' "${cidrs[@]}" | awk '
{
  split($0, a, "/")
  p=a[2]+0
  score=20
  if ($0 ~ /^192\.168\./) score=0
  else if ($0 ~ /^10\./) score=10
  diff=p-24; if (diff<0) diff=-diff
  printf "%03d.%03d %s\n", score, diff, $0
}' | sort | awk '{print $2}'))
value="$(IFS=,; echo "${ranked[*]}")"

mkdir -p "$(dirname "$ENV_FILE")"
touch "$ENV_FILE"
if grep -q '^[[:space:]]*DITAKNET_HOST_SUBNETS=' "$ENV_FILE" 2>/dev/null; then
  tmp="$(mktemp)"
  sed "s|^[[:space:]]*DITAKNET_HOST_SUBNETS=.*|DITAKNET_HOST_SUBNETS=${value}|" "$ENV_FILE" >"$tmp"
  mv "$tmp" "$ENV_FILE"
else
  printf '\nDITAKNET_HOST_SUBNETS=%s\n' "$value" >>"$ENV_FILE"
fi
echo "Wrote DITAKNET_HOST_SUBNETS=${value} to ${ENV_FILE}"
