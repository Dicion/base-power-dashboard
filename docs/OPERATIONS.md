# Operations

## Is it working?

The System page shows each data source, when it last answered, and the error if
it did not. The same information is at `/api/health`. For the log:

```bash
docker logs --tail 50 base-power-dashboard
```

| You see | It means |
|---|---|
| The Base sign-in has ended | Sign in again, then restart the dashboard |
| Could not reach Base over the internet | Your internet or Base is down. It keeps trying, every few minutes |
| Base answered with HTTP 4xx or 5xx | A fault at Base, or they changed the service. It waits longer after each try, up to about 20 minutes |
| Lost contact with the dashboard server | The browser cannot reach the container |
| No new reading for ... | The battery has stopped reporting to Base |

## Backup

```bash
./scripts/stop.sh
tar czf ../base-power-backup.tgz config data
./scripts/start.sh
```

On other systems, stop the container, copy the `config` and `data` folders, and start it.

If Docker keeps the files and there are no folders to copy, this puts a copy in the folder
you are in:

```bash
docker stop base-power-dashboard
docker cp base-power-dashboard:/app/config ./backup-config
docker cp base-power-dashboard:/app/data ./backup-data
docker start base-power-dashboard
```

To put it back, stop the container, run these, and start it:

```bash
docker cp ./backup-config/. base-power-dashboard:/app/config
docker cp ./backup-data/. base-power-dashboard:/app/data
```

A backup contains your login. Keep it private.

## Update

With the ready-made image, pull it again and recreate the container. Otherwise
update the code, then run the start script, or `./scripts/deploy.sh USER@HOST` if
the dashboard runs on another machine. History and settings are not touched.

## Storage

Minute-by-minute detail older than `history_retention_days` is deleted. Hourly
totals, daily totals and events are kept forever. The System page shows the size
of the database.
