#!/bin/bash
# One-time setup of a fresh Ubuntu 24.04 server for step 1.7 (a Hetzner CAX11, SPEC 2.3).
# Run it as root, once, right after the server is created with my SSH key:
#
#   scp deploy/server-setup.sh root@<server ip>:  &&  ssh root@<server ip> bash server-setup.sh
#
# It installs Docker (from Docker's own repository, for a current Compose), sqlite3 and
# the AWS CLI (for the backups), and turns on automatic security updates. The user with
# uid 1000 ("ubuntu", or "diary" if there is none) owns the data folder and gets my SSH
# key. Then password logins and root logins are turned off (SPEC 10.2: SSH with a key
# only).
set -euo pipefail
[ "$(id -u)" = 0 ] || { echo "Run this as root."; exit 1; }
. /etc/os-release
[ "$ID" = ubuntu ] || { echo "This script is for Ubuntu."; exit 1; }
export DEBIAN_FRONTEND=noninteractive

echo "== packages"
apt-get update -q
apt-get upgrade -y -q
apt-get install -y -q ca-certificates curl git openssh-server sqlite3 unattended-upgrades
install -m 0755 -d /etc/apt/keyrings
curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
chmod a+r /etc/apt/keyrings/docker.asc
echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] \
https://download.docker.com/linux/ubuntu ${UBUNTU_CODENAME:-$VERSION_CODENAME} stable" \
  > /etc/apt/sources.list.d/docker.list
apt-get update -q
apt-get install -y -q docker-ce docker-ce-cli containerd.io docker-buildx-plugin \
  docker-compose-plugin
snap list aws-cli > /dev/null 2>&1 || snap install aws-cli --classic
dpkg-reconfigure -f noninteractive unattended-upgrades

echo "== the user with uid 1000"
# The containers write as uid 1000. Ubuntu images often have "ubuntu" with that uid
# already; then that user is used. Otherwise "diary" is created.
OWNER="$(getent passwd 1000 | cut -d: -f1 || true)"
if [ -z "$OWNER" ]; then
  useradd --uid 1000 --create-home --shell /bin/bash diary
  OWNER=diary
fi
HOME_DIR="$(getent passwd "$OWNER" | cut -d: -f6)"
usermod -aG docker "$OWNER"
# With root logins off, this user does the admin work. The docker group already gives
# root-level power, so sudo without a password adds no new risk, and the user has none.
echo "$OWNER ALL=(ALL) NOPASSWD:ALL" > /etc/sudoers.d/90-voice-diary
chmod 440 /etc/sudoers.d/90-voice-diary
visudo -cq
install -d -m 700 -o "$OWNER" -g "$(id -gn "$OWNER")" "$HOME_DIR/.ssh"
# Every key root has is added to the user's own keys, even if the user had others.
USER_KEYS="$HOME_DIR/.ssh/authorized_keys"
touch "$USER_KEYS"
if [ -f /root/.ssh/authorized_keys ]; then
  while IFS= read -r key || [ -n "$key" ]; do
    if [ -n "$key" ] && ! grep -qxF -- "$key" "$USER_KEYS"; then
      printf '%s\n' "$key" >> "$USER_KEYS"
    fi
  done < /root/.ssh/authorized_keys
fi
chown "$OWNER:$(id -gn "$OWNER")" "$USER_KEYS"
chmod 600 "$USER_KEYS"

# Root logins go off only when every key that can log in as root now also works for
# the user, so the key I logged in with keeps working.
all_copied=yes
if [ -f /root/.ssh/authorized_keys ]; then
  while IFS= read -r key || [ -n "$key" ]; do
    if [ -n "$key" ] && ! grep -qxF -- "$key" "$USER_KEYS"; then
      all_copied=no
    fi
  done < /root/.ssh/authorized_keys
fi

echo "== SSH: keys only, no root"
if [ -s "$USER_KEYS" ] && [ -s /root/.ssh/authorized_keys ] && [ "$all_copied" = yes ]; then
  # sshd keeps the first value it reads for each setting, and reads these files in
  # name order. "00-" comes before cloud-init's "50-cloud-init.conf", so it wins.
  rm -f /etc/ssh/sshd_config.d/99-voice-diary.conf
  cat > /etc/ssh/sshd_config.d/00-voice-diary.conf <<'EOF'
PasswordAuthentication no
KbdInteractiveAuthentication no
PermitRootLogin no
EOF
  sshd -t
  effective="$(sshd -T 2>/dev/null | grep -E '^(passwordauthentication|permitrootlogin) ' | sort | tr '\n' ' ')"
  if [ "$effective" != "passwordauthentication no permitrootlogin no " ]; then
    echo "sshd still says: $effective. Check /etc/ssh/sshd_config and its .d folder."
    exit 1
  fi
  systemctl reload ssh
  echo "Root and password logins are off. Log in as: ssh $OWNER@<server ip>"
else
  echo "Root has no SSH key, or not every key could be given to $OWNER, so logins were"
  echo "left as they are. Check $USER_KEYS, then run this script again."
fi

cat <<'EOF'

== done. Next, as that user (ssh <user>@<server ip>):
  git clone <this repository> voice-journel && cd voice-journel/deploy
  then follow deploy/README.md, "Set up the server".
EOF
