# Running on Proxmox

Use a small Debian 13 VM. Proxmox recommends a VM over an LXC container for
Docker, because updates now and then break Docker inside LXC.

1 core, 2 GB of memory and 16 GB of disk are plenty. Use the bridge your car
charger is on, turn on "Start at boot", and reserve the VM's address in your
router. The community "Docker VM" script gives you all this with Docker already
installed.

## Set up the VM once

From your own computer, with your user and the VM's address:

```bash
ssh-copy-id USER@VM
ssh -t USER@VM 'sudo sh -c "usermod -aG docker USER && install -d -o USER -g USER /opt/base-power-dashboard && apt-get update && apt-get install -y rsync"'
```

If the user may not use sudo, run `qm guest exec VMID -- usermod -aG sudo USER`
on the Proxmox host first. Membership of `docker` amounts to full control of the VM.

## Move a running dashboard there

Never run two copies with one login: both would renew it, and both would try to
control the charger. Stop the old one, copy everything, start the new one:

```bash
./scripts/stop.sh
rsync -a --exclude .venv ./ USER@VM:/opt/base-power-dashboard/
ssh USER@VM /opt/base-power-dashboard/scripts/start.sh
```

Then set `provider = "mock"` in the old copy's config, so that starting it by
accident only shows demo data.

## Send updates

On your own computer. The first line gets the newest version, if you cloned it with git:

```bash
git pull
./scripts/deploy.sh USER@VM
```

This sends the code and restarts the dashboard. Settings and history on the VM
are left alone. Then reload the page on any device that has it open.

## Backups

A scheduled Proxmox backup of the VM covers everything. It contains your Base
login, so treat it as private.

## During an outage

The dashboard gets its data over the internet. To log an outage, pause the car
and tell IFTTT as it happens, the Proxmox host, network switch, router and modem all need to be on
power the battery backs up, and your provider has to stay up. A small UPS helps if
any of them restart during the switchover. If the internet is down for the whole
outage, the dashboard logs "Base unreachable" and cannot tell that the house was on
battery, so it does not pause the car or tell IFTTT either.

## More than one dashboard on the VM

Give each its own folder in `/opt` and its own port. This one uses 8080; `PORT` in
`.env` changes it.
