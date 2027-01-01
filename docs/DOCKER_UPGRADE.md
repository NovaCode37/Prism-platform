# PRISM 2.15.0 on Docker

The [release Compose file](https://github.com/NovaCode37/Prism-platform/releases/download/v2.15.0/docker-compose.release.yml) uses `ghcr.io/novacode37/prism-platform:2.15.0` for Linux AMD64 or ARM64. It serves the dashboard and API on `127.0.0.1:8080`. Use a recent Docker Compose v2 with `--wait`. Run the following commands in a Linux shell.

## Choose the installation path

- **Upgrading from the 2.14 release Compose file** — back up your volumes and keep your existing directory, Compose project name and `.env`. Set `PRISM_IMAGE_TAG=2.15.0` in that file and go to [Start and verify](#start-and-verify). The volume layout is unchanged.
- **Older or custom container** — read the migration section before replacing it. Keep your original `.env`, network, routing, ports and Compose project name. If your deployment already manages volumes, you can change only the image reference in your own stack.
- **New installation** — save the release Compose file and [prism.env.example](https://github.com/NovaCode37/Prism-platform/releases/download/v2.15.0/prism.env.example) in a new directory. Copy the example to `.env` and review [access settings](https://github.com/NovaCode37/Prism-platform/blob/v2.15.0/docs/CONFIGURATION.md#api-keys-and-anonymous-mode). The example allows anonymous access. Keep it local until access controls are in place. Continue with “Start and verify”.
- **Existing demo or custom frontend path** — keep the demo file for read-only sample data. A frontend mounted below a path such as `/prism` still needs the source build with its matching `NEXT_PUBLIC_BASE_PATH`.

The default listener works with a reverse proxy on the same host. For another port set `PRISM_PORT` in `.env`. To change the host interface set `PRISM_BIND_IP`. For a containerized proxy keep the shared Docker network and route to `osint:8080`. Keep any optional services such as Ollama in your existing stack.

## Migrate an older container once

Keep the old image, Compose files and configuration until verification succeeds. Do not remove the container or run `down -v` before backing up. The example uses the original Compose service `osint`. For a standalone container set `old` to its actual name instead. Adjust the commands for any custom mounts.

Save the new file beside your current configuration. Check for an existing `PRISM_IMAGE_TAG` override in `.env` and update it if needed. Pull before stopping the old service.

```sh
set -eu
old=$(docker compose -f docker-compose.yml ps -q osint)
test -n "$old"
docker inspect --format '{{.Config.Image}} {{.Image}} {{range .Mounts}}{{.Destination}} {{end}}' "$old"
docker compose -f docker-compose.release.yml config --quiet
docker compose -f docker-compose.release.yml pull osint
umask 077
backup=$(mktemp -d "$HOME/prism-backup.XXXXXXXX")
printf 'Keep this backup at %s\n' "$backup"
docker inspect --format '{{.Image}}' "$old" > "$backup/image-id"
docker stop "$old"
for dir in scan_data watchlist_data module_cache results; do
  mkdir "$backup/$dir"
  docker cp "$old:/app/$dir/." "$backup/$dir/"
done
```

If a copy fails, leave the old container in place and use `docker start "$old"` to resume service while you check its paths. Keep the backup private. Store your original configuration separately.

The following step is for **new, empty volumes**. If the three named data volumes are already in use, keep them and copy only `results` from the old host bind mount if needed. Adjust the directory list below accordingly. Check the backup first. This command refuses to overwrite a populated directory and uses a temporary container to set ownership for UID 1000.

```sh
docker compose -f docker-compose.release.yml run --rm --no-deps --user 0:0 \
  -v "$backup:/backup:ro" osint sh -eu -c '
    set -- scan_data watchlist_data module_cache results
    for dir do
      test -d "/backup/$dir"
      test -z "$(ls -A "/app/$dir")" || { echo "Already populated: $dir" >&2; exit 1; }
    done
    for dir do
      cp -a "/backup/$dir/." "/app/$dir/"
      chown -R 1000:1000 "/app/$dir"
    done'
```

## Start and verify

```sh
docker compose -f docker-compose.release.yml pull osint
docker compose -f docker-compose.release.yml up -d --wait --wait-timeout 120 osint
curl -fsS http://127.0.0.1:8080/healthz
curl -fsS http://127.0.0.1:8080/api/health
```

Use the configured host and port if you changed the listener or restrict allowed hosts. Confirm the API reports `2.15.0`, then open the dashboard and check history, schedules and exports with the original user credentials.

## Subsequent upgrades and rollback

Back up the volumes before each update. Set `PRISM_IMAGE_TAG` in `.env` to the exact release number without a leading `v`, then repeat “Start and verify” from the same directory. The project name determines the named volumes. Keep it unchanged.

To roll back on the same volumes, restore the previous image tag and run the same commands. If data has changed incompatibly, stop PRISM and restore the backup into fresh volumes using the original image and configuration. Keep the current volumes intact until you confirm recovery. A stopped standalone container can be restarted after stopping the new service.
