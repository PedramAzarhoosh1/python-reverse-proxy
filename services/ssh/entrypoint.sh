#!/bin/sh
set -eu
umask 077

mkdir -p /run/sshd /lab-ssh
ssh-keygen -A

client_key=/lab-ssh/id_ed25519
if [ ! -s "$client_key" ]; then
    ssh-keygen -q -t ed25519 -N '' -f "$client_key"
fi

install -d -m 700 -o lab -g lab /home/lab/.ssh
ssh-keygen -y -f "$client_key" > /home/lab/.ssh/authorized_keys
chown lab:lab /home/lab/.ssh/authorized_keys

exec /usr/sbin/sshd -D -e \
    -o PasswordAuthentication=no \
    -o KbdInteractiveAuthentication=no \
    -o PermitRootLogin=no \
    -o AllowUsers=lab
