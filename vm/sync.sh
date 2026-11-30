#!/bin/bash
# Push the overlay into the running dev VM and restart the Modus session
cd "$(dirname "$0")"
python3 vm.py sh 'mkdir -p /mnt/dev; mountpoint -q /mnt/dev || { modprobe 9pnet_virtio; mount -t 9p -o trans=virtio,ro,version=9p2000.L dev /mnt/dev; }; rsync -rlt --no-o --no-g --chmod=D755 /mnt/dev/overlay/usr/ /usr/; cp -r /mnt/dev/overlay/etc/claude-code /mnt/dev/overlay/etc/codex /etc/; chmod 755 /usr/bin/modus* /usr/lib/modus/*; cp /usr/share/modus/shell/*.py /home/modus/.modus/shell/; cp /usr/share/modus/shell/theme.css /usr/share/modus/defaults/wayfire.ini /home/modus/.modus/; chown -R modus: /home/modus/.modus; systemctl restart modusd; pkill -x wayfire; sleep 1; rm -f /run/greetd*.run; systemctl restart greetd'
