# Updating

Updating keeps your login, settings and history, including your charger and IFTTT. It takes a few minutes, and the
dashboard records nothing while it restarts.

## Is there a new version?

1. Your version is under the logo at the top left, such as v0.9.0. On a phone it is at the
   top right.
2. Compare it with the newest number on the
   [versions page](https://github.com/Dicion/base-power-dashboard/pkgs/container/base-power-dashboard).

It never updates itself.

To be safe, [make a backup](OPERATIONS.md#backup) first. Then go to the part that matches
how you installed it:

| You have | Go to |
|---|---|
| Windows | [Windows](#windows) |
| A Mac, Linux or a Raspberry Pi | [Mac, Linux and Raspberry Pi](#mac-linux-and-raspberry-pi) |
| Unraid | [Unraid](#unraid) |
| TrueNAS, from its app catalog | [TrueNAS](#truenas) |
| Synology, QNAP, Portainer or another Docker app | [NAS and Docker apps](#nas-and-docker-apps) |
| The image, started from a command line | [Only the image](#only-the-image) |
| Proxmox, or another machine you send the code to | [Proxmox and other servers](#proxmox-and-other-servers) |

Finish with [After updating](#after-updating), whichever it was.

---

## Windows

**If you downloaded the ZIP:**

1. In the dashboard's folder, open `scripts` and double-click `stop.cmd`.
2. Rename the dashboard's folder, for example to `base-power-old`.
3. Open the [project page](https://github.com/Dicion/base-power-dashboard), click the green
   **Code** button, then **Download ZIP**. Right-click the file and choose **Extract All**.
   Put the new folder where the old one was.
4. Copy the `config` and `data` folders from the old folder into the new one. If Windows
   asks, choose **Replace the files in the destination**.
5. In the new folder, open `scripts` and double-click `start.cmd`.
6. Once everything looks right, delete the old folder. It holds your login.

**If you used git:** open a terminal in the dashboard's folder, type `git pull` and press
Enter. Then double-click `scripts\start.cmd`.

---

## Mac, Linux and Raspberry Pi

**If you used git**, as the install guide does. In the dashboard's folder:

```bash
git pull
./scripts/start.sh
```

If git says your changes would be overwritten, you edited one of the program's own files.
`git stash` puts your edits aside; then run the two lines again. Your settings are not
affected by this.

**If you downloaded the ZIP:**

1. In the dashboard's folder, run `./scripts/stop.sh`.
2. Rename that folder, for example to `base-power-old`.
3. Download and unzip the new version next to it.
4. Copy your login, settings and history over, then start it:

   ```bash
   cp -r base-power-old/config/. base-power-dashboard-main/config/
   cp -r base-power-old/data/. base-power-dashboard-main/data/
   cd base-power-dashboard-main
   sh scripts/start.sh
   ```

5. Once everything looks right, delete the old folder. It holds your login.

---

## NAS and Docker apps

> **If your file says `latest`, starting it again is not enough.** Your NAS already has an
> image called `latest`, so it keeps using that one and says nothing. Either put a number
> in, as below, or use a button that says it pulls the image again.

### The way that works everywhere

1. Find the newest number on the
   [versions page](https://github.com/Dicion/base-power-dashboard/pkgs/container/base-power-dashboard).
2. In your Docker app, open the project and edit its YAML. This is the text you pasted in
   when you installed it.
3. Change the end of the `image` line to that number. For version 0.9.0:

   ```yaml
       image: ghcr.io/dicion/base-power-dashboard:0.9.0
   ```

   Change nothing else.
4. Save, and redeploy the project. The new number makes your NAS download it.

### Where that is

| On | Do this |
|---|---|
| Synology | Container Manager, **Project**, open the project. Stop it, edit the YAML, save, and build it again |
| QNAP | Container Station, **Applications**. Stop it, choose to recreate it, edit the YAML, and apply |
| TrueNAS, if you pasted the YAML | **Apps**, select it, **Edit**, change the YAML, **Save** |
| Portainer | **Stacks**, the stack, **Editor**. Change the number and click **Update the stack**. To stay on `latest`, turn on **Re-pull image and redeploy** when it asks |

Menu names change between versions.

**Do not delete the `config` and `data` folders.** If Docker keeps the files for you, do
not delete the volumes, and do not rename the project: a new name gets new, empty ones.

---

## TrueNAS

Open **Apps** and select the dashboard. When there is a new version, it says **Update available**:
press **Update**. TrueNAS adds new versions by itself, usually within a few days of their release.

If you installed it by pasting YAML, see [NAS and Docker apps](#nas-and-docker-apps).

---

## Unraid

**If you installed it from the Apps tab:** open **Docker** and press **Check for Updates**. When
the dashboard says an update is ready, click **apply update** beside it.

**If you installed it as a stack**, with the Compose Manager plugin: open **Docker** and the
stack's menu, and choose **Update Stack**.

---

## Only the image

**With Docker Compose**, in the folder with your `compose.yaml`:

```bash
docker compose pull
docker compose up -d
```

Both lines are needed. The second alone keeps the old version.

**With plain Docker**, in the folder that has `config` and `data` in it:

```bash
docker pull ghcr.io/dicion/base-power-dashboard:latest
docker rm -f base-power-dashboard
docker run -d --name base-power-dashboard --restart unless-stopped -p 8080:8080 -v "${PWD}/config:/app/config" -v "${PWD}/data:/app/data" ghcr.io/dicion/base-power-dashboard:latest
```

Use the same `docker run` line as when you installed it, with any port or `-e` settings
you added. In the older Windows Command Prompt, write `%cd%` in place of `${PWD}`.

---

## Proxmox and other servers

**If you send the code from your own computer**, as [PROXMOX.md](PROXMOX.md) describes, run
this in the folder on your computer:

```bash
git pull
./scripts/deploy.sh USER@HOST
```

**If you cloned it on the server itself**, log in to the server and follow
[Mac, Linux and Raspberry Pi](#mac-linux-and-raspberry-pi).

---

## After updating

1. **Reload the page on every device** that had it open, wall tablets included. An open
   page keeps running the old version until then.
2. Check that the number under the logo is the new one.
3. Open **System** and look at **Where the data comes from**. Each source should have a green
   dot within a minute or two.

If the number did not change, the old image was used again. See the note under
[NAS and Docker apps](#nas-and-docker-apps).

If it does not start, look at the container's log. It says what to fix, and
[If something goes wrong](INSTALL.md#if-something-goes-wrong) explains the messages.

## Going back

If a new version gives you trouble, go back to the one you had.

- **NAS, or anything using the image:** put the old number in the `image` line and
  redeploy. All numbers are on the versions page, from 0.4.0 on.
- **ZIP:** stop the new one and run the start script in the old folder. Anything recorded
  since the update stays in the new folder.

Then please [open an issue](https://github.com/Dicion/base-power-dashboard/issues) and say
what went wrong. Never post `config.toml`. It holds your login.
