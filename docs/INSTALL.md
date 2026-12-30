# Installing, step by step

No experience with Docker needed. Allow about 15 minutes.

**What Docker is:** a free program that runs other programs in a sealed box called a
*container*. Everything this dashboard needs is inside the box, so nothing else gets
installed on your computer.

## Before you start

You need:

- **Something that stays on.** The dashboard only records while it is running. A small
  server, a NAS or a Raspberry Pi is ideal. A desktop PC works if it does not sleep.
- **Your Base account email.** To sign in, Base emails you a code. There is no
  password. You can skip this at first and look around with made-up demo data.

Choose the part that matches what you have:

| You have | Go to |
|---|---|
| A Windows PC | [Windows](#windows) |
| A Mac | [Mac](#mac) |
| Linux or a Raspberry Pi | [Linux](#linux) |
| Unraid | [Unraid](#unraid) |
| A Synology, QNAP, TrueNAS or other NAS, or Portainer | [NAS](#nas-and-docker-apps) |
| Proxmox | [PROXMOX.md](PROXMOX.md) |
| Docker already, and you just want the image | [Only the image](#only-the-image) |

Then read [After installing](#after-installing). Already have it, and want the newest
version? See [UPDATING.md](UPDATING.md).

---

## Windows

### 1. Install Docker

1. Download [Docker Desktop](https://www.docker.com/products/docker-desktop/) and run
   the installer. Keep the choices it suggests. It may ask you to restart.
2. Open **Docker Desktop** from the Start menu. You can skip its sign-in and survey.
3. Wait until it says **Engine running** at the bottom left.
4. Open its settings (the gear), and under **General** turn on **Start Docker Desktop
   when you sign in to your computer**.

### 2. Download the dashboard

**The easy way:**

1. Open the [project page](https://github.com/Dicion/base-power-dashboard).
2. Click the green **Code** button, then **Download ZIP**.
3. Right-click the downloaded file and choose **Extract All**. Put it somewhere it can
   stay, such as `C:\base-power-dashboard`. Not in Downloads.

**Or with git**, if you have it. In a terminal:

```bat
git clone https://github.com/Dicion/base-power-dashboard.git
```

### 3. Start it

Open the folder, then the `scripts` folder inside it.

| Double-click | To |
|---|---|
| `start.cmd` | See it with demo data |
| `login.cmd` | Sign in to Base and start it with your own data |
| `stop.cmd` | Stop it |

Windows may hide the `.cmd` part of the names. The first start takes a few minutes.
At the end it shows the address to open.

- **"Windows protected your PC":** click **More info**, then **Run anyway**. Windows says
  this about any script from the internet.
- **While signing in**, the code stays invisible as you type it. That is normal. Press
  Enter after it.
- **"Docker is not running":** open Docker Desktop, wait for **Engine running**, and try
  again.
- **It works on the PC but not on your phone:** Windows Firewall is blocking it. Search
  the Start menu for **Allow an app through Windows Firewall**, and allow Docker on
  **Private** networks.
- **Stop the PC from sleeping** in Settings, System, Power. It records nothing while
  asleep.

---

## Mac

### 1. Install Docker

1. Download [Docker Desktop](https://www.docker.com/products/docker-desktop/). Choose
   Apple silicon or Intel to match your Mac (Apple menu, About This Mac).
2. Drag Docker to Applications, open it, and wait for **Engine running**.
3. In its settings, turn on **Start Docker Desktop when you sign in**.

### 2. Download and start the dashboard

Open **Terminal** (press Command and Space, type Terminal) and paste these lines one at a
time. If your Mac offers to install developer tools for `git`, accept, then try again.

```bash
git clone https://github.com/Dicion/base-power-dashboard.git
cd base-power-dashboard
./scripts/start.sh
```

Open <http://localhost:8080>. You should see demo data. To use your own:

```bash
./scripts/login.sh
./scripts/start.sh
```

The code stays invisible as you type it. That is normal. Stop the dashboard with
`./scripts/stop.sh`. Set the Mac not to sleep, or it records nothing while asleep.

---

## Linux

This includes the Raspberry Pi and small servers. Paste the lines one at a time.

### 1. Install Docker

Skip this if `docker --version` already answers. Docker's own installer works on Debian,
Ubuntu, Raspberry Pi OS, Fedora and others:

```bash
curl -fsSL https://get.docker.com | sudo sh
sudo usermod -aG docker $USER
```

**Log out and back in**, or restart. That makes the second line take effect, so you can
use Docker without `sudo`. Members of the `docker` group have full control of the machine.

### 2. Install git and download the dashboard

On Debian, Ubuntu and Raspberry Pi OS:

```bash
sudo apt update && sudo apt install -y git
git clone https://github.com/Dicion/base-power-dashboard.git
cd base-power-dashboard
```

On Fedora, use `sudo dnf install -y git` for the first line.

### 3. Start it

```bash
./scripts/start.sh
```

It prints the address to open. You should see demo data. To use your own:

```bash
./scripts/login.sh
./scripts/start.sh
```

The code stays invisible as you type it. That is normal. Stop the dashboard with
`./scripts/stop.sh`. It starts again by itself when the machine restarts.

If you prefer Docker Compose, `docker compose up -d --build` does the same as `start.sh`.

---

## NAS and Docker apps

Here you download nothing yourself. Your NAS fetches a ready-made *image*, which is the
finished box, from GitHub.

**On Unraid there is an easier way: go to [Unraid](#unraid).** The steps here are for
everything else.

### 1. Make the folders

In your NAS's file manager, make a folder for the dashboard with two empty folders
inside:

```text
base-power
├── config    your settings and login
└── data      your history
```

### 2. Create the app

Open the Docker app on your NAS and create a new project from YAML:

| On | Go to | Folder looks like |
|---|---|---|
| Synology | Container Manager, Project, Create. Choose the folder from step 1 as its path | `/volume1/docker/base-power` |
| QNAP | Container Station, Applications, Create | `/share/Container/base-power` |
| TrueNAS | Apps, Discover Apps, the three dots, Install via YAML | `/mnt/tank/apps/base-power` |
| Portainer | Stacks, Add stack, Web editor | the full path on the machine |

Menu names change between versions. Look for "project", "stack" or "custom app".

Paste this in. It is the same as [compose.nas.yaml](../compose.nas.yaml):

```yaml
services:
  dashboard:
    image: ghcr.io/dicion/base-power-dashboard:latest
    container_name: base-power-dashboard
    restart: unless-stopped
    ports:
      - "8080:8080"
    environment:
      SITE_NAME: ""
      CHARGER_ENABLED: ""
      CHARGER_ADDRESS: ""
      CHARGER_ALLOW_CONTROL: ""
    volumes:
      - ./config:/app/config
      - ./data:/app/data
```

**Change the two lines under `volumes` to your own folder**, unless you are on Synology,
where they work as they are. Change only the part before the colon:

```yaml
      - /mnt/tank/apps/base-power/config:/app/config
      - /mnt/tank/apps/base-power/data:/app/data
```

If something else uses port 8080, as QNAP's own page often does, change the **first**
number only, such as `"8090:8080"`.

The lines under `environment` are settings. Leave them blank for now; see
[Change a setting](#change-a-setting).

**No way to see or make folders on your device?** Let Docker keep the files itself. Skip
step 1, and use this for the `volumes` part. Keep the spaces as shown; the second
`volumes:` starts at the far left:

```yaml
    volumes:
      - base-power-config:/app/config
      - base-power-data:/app/data

volumes:
  base-power-config:
  base-power-data:
```

Deleting those volumes deletes your login and history, so leave them alone when you update.

### 3. Start it

Start the project and open `http://` followed by your NAS's address and `:8080`, for
example `http://192.168.1.20:8080`. You should see demo data.

### 4. Sign in

1. In the Docker app, open the container called `base-power-dashboard`.
2. Find its **Terminal**, **Console** or **Shell** and open it. If it asks for a command,
   use `sh`.
3. Type this and press Enter:

   ```bash
   python -m app.login
   ```

4. Enter your email, then the code Base sends you. The code stays invisible as you type it.
5. Restart the container.

If your app has no terminal, connect to the NAS with SSH and use
`docker exec -it base-power-dashboard python -m app.login`.

---

## Unraid

The dashboard was accepted into Unraid's own app store, Community Applications, in December
2026. It should be in your **Apps** tab.

1. Open **Apps** and search for `Base Power`. If the Apps tab is new to you, it first offers to
   install itself.
2. Choose **base-power-dashboard**, then **Install**. The port and the two folders are filled in.
   If something else uses port 8080, change it. Press **Apply**.
3. On the **Docker** tab, click the dashboard's icon and choose **WebUI**. You should see demo
   data.
4. To sign in, click the icon again and choose **Console**. Type this and press Enter:

   ```bash
   python -m app.login
   ```

   Enter your email, then the code Base sends you. The code stays invisible as you type it.
5. Click the icon once more and choose **Restart**.

Everything else is on the dashboard, under **System**, then **Settings**.

**Not in the Apps tab?** It may not have reached your server yet. Open Unraid's terminal and run:

```bash
wget -O /boot/config/plugins/dockerMan/templates-user/my-base-power-dashboard.xml https://raw.githubusercontent.com/Dicion/unraid-templates/main/templates/base-power-dashboard.xml
```

Then go to **Docker**, **Add Container**, choose **base-power-dashboard** under Template, press
**Apply**, and go on from step 3.

Your login and history are in `/mnt/user/appdata/base-power-dashboard`. Back that folder up, and
keep it private.

---

## Only the image

For any machine that already has Docker, without downloading this project. Intel, AMD,
64-bit ARM and 32-bit ARM all work.

**With Docker Compose:** save [compose.nas.yaml](../compose.nas.yaml) as `compose.yaml` in
an empty folder and run `docker compose up -d` there.

**With plain Docker**, in an empty folder:

```bash
docker pull ghcr.io/dicion/base-power-dashboard:latest
docker run -d --name base-power-dashboard --restart unless-stopped -p 8080:8080 -v "${PWD}/config:/app/config" -v "${PWD}/data:/app/data" ghcr.io/dicion/base-power-dashboard:latest
```

Those lines work on Linux, on a Mac and in Windows PowerShell. In the older Windows Command
Prompt, write `%cd%` in place of `${PWD}`.

Then open <http://localhost:8080>, and sign in:

```bash
docker exec -it base-power-dashboard python -m app.login
docker restart base-power-dashboard
```

---

## After installing

### Open it on a phone or tablet

It has to be on the same network, such as your home Wi-Fi. Type the "On your network"
address the start script showed, for example `http://192.168.1.20:8080`. `localhost` only
works on the machine the dashboard runs on.

To set off lights, messages or anything else when the power goes out, see
[IFTTT](CONFIGURATION.md#ifttt).

To keep it handy, use **Add to Home Screen** in the browser's menu. For a tablet on the
wall, see [TABLET.md](TABLET.md).

Two things worth doing in your router:

- **Reserve the address** of the machine running the dashboard, so it does not change.
- **Do not forward the port to the internet.** The dashboard has no login of its own.
  See [SECURITY.md](SECURITY.md).

For a screen that stays on all day, also turn on **slow mode**: open System on that device
and use the switch under Polling rate. It asks Base for news less often.

### Is it working?

- **Demo data** is made up and includes an outage about nine hours ago. After you sign in
  and restart, your own numbers appear within a minute or two.
- History starts now. The last day and about a month of daily totals are filled in for
  you, but earlier outages cannot be recovered.

### Change a setting

The common ones are on the dashboard itself: open **System**, then **Settings**. They take
effect at once, on every kind of device. For a **car charger**, choose
its model there, fill in what it asks for, and turn it on. It is off until you do. See
[which chargers work](CHARGERS.md).

The rest are in `config/config.toml`, in the dashboard's folder. It appears after the
first start. Open it with Notepad, TextEdit or any plain text editor, change what you
want, save, and start the dashboard again (or restart the container). Each setting is
explained in the file, and in [CONFIGURATION.md](CONFIGURATION.md).

**On a NAS you can set the rest in the Docker app instead**, without touching any file. Edit
the project, fill in the lines under `environment`, and update or redeploy it. What you set
there is locked on the Settings page. For example, for a charger:

```yaml
    environment:
      CHARGER_ENABLED: "true"
      CHARGER_ADDRESS: "192.168.1.50"
      CHARGER_ALLOW_CONTROL: "true"
```

`CHARGER_ALLOW_CONTROL` adds buttons to pause the car and change its current. Leave it
blank to only watch. With it on, the Settings page also has a switch that pauses the car
during an outage.

With plain Docker, add them to the `docker run` line, such as `-e CHARGER_ENABLED=true`.
All the names are in [CONFIGURATION.md](CONFIGURATION.md#settings-without-the-file). A
restart is not enough here: the container has to be recreated, which redeploying does.

### Update to a new version

It does not update itself. [UPDATING.md](UPDATING.md) has the steps for each kind of
device. Your login, settings and history are kept.

### Remove it

Run the stop script, or delete the project in your NAS app. Then delete the folder. That
deletes your history too, so copy `data` somewhere first if you may want it. If Docker
keeps the files, delete the two volumes named `base-power-config` and `base-power-data`
instead. Your app may put the project's name in front of those.

To keep a copy of everything, see [Backup](OPERATIONS.md#backup).

## If something goes wrong

Look at the container's log first. It says what to fix in plain words. In a NAS app, open
the container and choose **Logs**. Elsewhere:

```bash
docker logs --tail 50 base-power-dashboard
```

| You see | Do this |
|---|---|
| `Cannot create` or `the data folder cannot be used` | The container may not write to your folders. Allow it to in the folder's permissions. On a NAS you can also add `user: "1000:1000"` under `restart:`, with the user and group ID of someone who may |
| The same, and `data` is on another machine | Move `data` to a disk in the machine itself. Network shares often break databases |
| `is set to something it cannot be` | Fix that line under `environment`. `true` and `false` need quotes there |
| `The car charger is turned on but its address is missing` | Fill in `CHARGER_ADDRESS`, or `address` under `[charger]` in the file |
| `There is a mistake in config.toml` | Fix the line it names. Text needs quotes, `true` and `false` do not |
| `port is already allocated` | Something else uses 8080. On a NAS change the first number in `"8080:8080"`. With the scripts, copy `.env.example` to `.env` and change the number in it |
| `permission denied` with `docker.sock`, on Linux | Log out and back in after step 1, or restart |
| `The Base sign-in has ended` | Sign in again, the same way as the first time |
| The page does not open at all | Check that the container is running with `docker ps`, and that you typed `http://`, not `https://` |

Still stuck? [Open an issue](https://github.com/Dicion/base-power-dashboard/issues) and
include the log. **Never post `config.toml`.** It holds your login.
