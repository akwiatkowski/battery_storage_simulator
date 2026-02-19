# Home Brain — HA Addon

Intelligent heating curve controller for Panasonic heat pump, deployed as a Home Assistant addon.

## Quick Start

```bash
make test             # pytest (89 tests)
make build-web        # esbuild Preact bundles → static/dist/
make watch-web        # esbuild watch mode
make deploy HA_HOST=192.168.10.122  # build + deploy to HA
make estimate-thermal # estimate thermal params from sensor data
```

## Stack

- **Backend**: Python 3.12, aiohttp (async HTTP + WebSocket)
- **Frontend**: Preact (3kB) + esbuild, uPlot for charts
- **Deploy**: Docker addon on Home Assistant OS (HAOS)

## Project Layout

```
├── home_brain/              # Python package
│   ├── main.py              # async cycle orchestration (10-min loop)
│   ├── config.py            # dataclass config loader (deep-merges defaults + HA options)
│   ├── default_config.json  # bundled config (rooms, entities — HA options.json only has schema fields)
│   ├── thermal/             # building physics model, impact factors
│   ├── controller/          # offset decision engine, safety checks
│   ├── rooms/               # per-room state, comfort schedules
│   ├── ha/                  # Home Assistant REST API client
│   ├── weather/             # Open-Meteo forecast + cache
│   ├── diagnostics/         # structured logging, HA sensor publishing
│   ├── web/                 # aiohttp server, WebSocket, REST API, history
│   └── static/
│       ├── src/             # Preact source (JSX components, hooks, lib)
│       ├── dist/            # esbuild output (committed for HA deploy)
│       ├── css/style.css
│       ├── index.html       # landing page (navigation)
│       ├── control.html     # dashboard shell (offset, rooms, charts)
│       ├── thermal.html     # thermal model shell (cooling curves)
│       └── config.html      # config page shell
├── rootfs/                  # s6-overlay service definition
├── scripts/                 # estimate_thermal.py
├── tests/                   # pytest suite
├── config.yaml              # HA addon manifest
├── config.local.json        # local dev config (not deployed)
├── Dockerfile
└── Makefile
```

## Version Bumping

**Always bump `version` in `config.yaml` before deploying new features.**
HA caches the Docker image by version tag. Same version = no rebuild.

```bash
# In config.yaml, change: version: "0.1.0" → "0.1.1" (use patch level)
make deploy HA_HOST=192.168.10.122
# Then in HA UI: addon page → Rebuild
```

## HA Addon Deployment — Key Lessons

### HAOS is immutable
- No package manager (`apk`, `apt`), no `rsync`, no persistent installs
- Only busybox tools available: `tar`, `cp`, `mv`, `rm`
- Deploy uses `tar czf` + `scp` + `ssh tar xzf` (not rsync)

### Addon file paths
- SSH add-on sees: `/addons/local/home_brain/`
- Supervisor sees: `/data/addons/local/home_brain/` (same physical path)
- Config read from: `/data/options.json` inside the addon container

### config.yaml gotchas
- **Schema must be a dict**, not a list. This fails silently — addon won't appear:
  ```yaml
  # WRONG (old format)
  schema:
    - name: dry_run
      required: true
  # RIGHT
  schema:
    dry_run: bool
  ```
- **`init: false`** required — HA base images use s6-overlay
- **`options:`** section provides defaults for `/data/options.json`
- Only fields listed in `schema:` appear in the HA config UI
- **Complex config** (rooms, entities) lives in `default_config.json` bundled in Docker image
- `config.py` deep-merges: bundled defaults ← `/data/options.json` overrides

### Dockerfile must use s6-overlay
- No `CMD` — use `rootfs/etc/services.d/<name>/run` script instead
- The `run` script must be executable (`chmod +x`)
- Base image has no `pip`, install with: `apk add --no-cache py3-pip`
- Use `pip3 install --break-system-packages` (Alpine Python)

### Deploy → Install → Rebuild workflow
```bash
make deploy HA_HOST=<ip>                    # upload files
ssh root@<ip> 'ha supervisor restart'       # first time: force rescan
# HA UI: Settings → Apps → App Store → (local apps at top) → Install
# HA UI: addon page → Rebuild (after each deploy with version bump)
```

### HA CLI (from SSH add-on)
```bash
ha apps reload                              # rescan addon repos
ha supervisor restart                       # restart supervisor (forces full rescan)
ha apps logs local_home_brain               # addon runtime logs
ha supervisor logs                          # supervisor logs (config errors here)
ha apps restart local_home_brain            # restart without rebuild
ha apps rebuild local_home_brain            # rebuild Docker image
```

Note: `ha addons` still works but is deprecated — use `ha apps`.

### SSH add-on issues
- "Advanced SSH & Web Terminal" with dropbear exits after one session (kills container)
- Fix: `compatibility_mode: true` (switches to OpenSSH)
- Or use official "Terminal & SSH" add-on instead
- Enable **Protection mode: OFF** to access `/addons/` filesystem

## Frontend Build

Preact + esbuild. Bundles committed to `static/dist/` so no build step in Docker.

```bash
make build-web    # minified, --charset=utf8 (preserves °, —, etc.)
make watch-web    # dev mode with auto-rebuild
```

**Important**: esbuild `--charset=utf8` is required, otherwise `--minify` escapes
non-ASCII characters (°C becomes `\u00B0C` literally on page).

## API Endpoints

- `GET /` — landing page (navigation buttons)
- `GET /control` — dashboard (offset, factors, rooms, charts)
- `GET /thermal` — thermal model (cooling curves, resilience)
- `GET /config` — config page
- `GET /ws` — WebSocket (pushes cycle snapshots)
- `GET /api/state` — latest cycle snapshot
- `GET /api/history` — 144-entry ring buffer (24h @ 10min)
- `GET /api/config` — current config JSON
- `GET /api/rooms` — room configs with sensor IDs and schedules
- `GET /api/thermal` — per-room cooling simulation (48h power outage)
- `POST /api/config` — patch config (deep merge)
- `POST /api/trigger-cycle` — manually trigger a control cycle

## Tests

```bash
make test    # 89 tests, ~0.5s
```

Tests cover: thermal model physics, impact factors, offset decisions,
room schedules (overnight wrapping), weather cache TTL, config deep merge,
history ring buffer, cycle snapshot serialization.

## Thermal Parameter Estimation

`scripts/estimate_thermal.py` estimates building heat_loss and thermal_mass from
sensor data in `input/stats/`. Uses 3 strategies cross-validated:

1. **Cooling decay** — fits exponential decay when HP is off → tau (time constant)
2. **Steady-state nighttime** — Q_thermal / delta_T on stable nights → heat_loss
3. **Regression** — Q_thermal vs delta_T at quasi-steady-state → heat_loss + wind correction

Filters: heating season only (Oct–Apr), excludes cooling mode (water temp < 20°C).
Updates `default_config.json` thermal_params.

```bash
make estimate-thermal       # estimate + update config
make estimate-thermal-dry   # estimate only, don't update
```

## Ingress Support

Config.yaml has `ingress: true` for "Open Web UI" / "Show in sidebar" in HA.
All frontend URLs are **relative** (no leading `/`) so they work both via direct port
access and through HA ingress proxy (`/api/hassio_ingress/<token>/`).
