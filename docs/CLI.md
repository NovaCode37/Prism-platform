# CLI Reference

PRISM provides a command-line interface (`cli.py`) for headlessly running scans, inspecting modules, listing stored scans, and managing scheduled watchlists.

---

## `scan`

Run security scans against targets (domains, IPs, emails, phones, or usernames).

### Usage

```bash
python cli.py scan <target> [options]
```
### Options

- `--json`: Output results as raw JSON.

- `--html`: Generate an HTML scan report.

- `--pdf`: Generate a PDF scan report.

- `--graphml`: Export target entity graph in GraphML format.

- `--gexf`: Export target entity graph in GEXF format.

- `-t, --type <target_type>`: Specify target type (auto-detected if omitted).

- `-m, --modules`: Specify comma-separated modules to execute. Modules are validated against the target type.

- `-v, --verbose`: Output detailed execution logs.

- `-q, --quiet`: Suppress output except critical errors.

- `-o, --output <base_name>`: Write output to file(s). With more than one format flag, each file gets its own proper extension from the base name (e.g., `-o out --json --html` writes `out.json` and `out.html`).

### Example
```bash
python cli.py scan example.com --json --html -o report
```
### Exit Codes
- `0`: Scan completed successfully.

- `1`: General runtime/scan error or interrupted by `Ctrl+C`.

- `2`: Unknown module name passed to `-m` (argparse also uses `2` for bad arguments).

### Skipped Modules Behavior
When a module is skipped (e.g., missing API key), results are keyed by module name containing `status`, `status_reason`, and other fields:

```json
{
  "shodan": {
    "status": "skipped",
    "status_reason": "Missing API key",
    "error": null
  }
}
```
---
## `modules`
List and query available OSINT modules.

### Usage
```bash
python cli.py modules [options]
```
### Options
- `-t, --type <target_type>`: Print modules compatible with a target type (e.g., `domain`, `ip`, `email`, `phone`, `username`).

- `--json`: Output available modules as raw JSON.

### Example
```bash
python cli.py modules --type domain --json
```
---
## `history`
List the scans stored under `scan_data/`, newest first, with their id, target, type, status and start time. It shows the 50 most recent, like the dashboard's history view, and covers every owner's scans.

Scans are stored when they run from the dashboard or the API. `cli.py scan` prints or exports its result without storing it, so those runs are not listed.

### Usage
```bash
python cli.py history [options]
```
### Options
- `--json`: Output the list as raw JSON, with `scan_id`, `target`, `scan_type`, `status` and `started_at` for each scan.

### Example
```bash
python cli.py history
python cli.py history --json
```
### Exit Codes
- `0`: The list was printed, also when no scans are stored.

---
## `show`
Print one scan stored under `scan_data/`: its id, target, type, status, start and completion time, then each module's results. Use an id from `history`. The scan is read as stored; nothing is scanned again.

### Usage
```bash
python cli.py show <scan_id> [--json]
```
### Options
- `--json`: Output the stored scan as raw JSON, in the shape `GET /api/scan/{id}` returns (without the owner, the graph and the report path).

### Example
```bash
python cli.py show 3f2b8c1e-6f1a-4c2d-9b7e-0a1b2c3d4e5f
python cli.py show 3f2b8c1e-6f1a-4c2d-9b7e-0a1b2c3d4e5f --json
```
### Exit Codes
- `0`: The scan was printed.
- `1`: No stored scan has that id.

---
## `watchlist`
Manage background targets for scheduled periodic re-scanning.

### Usage

```bash
python cli.py watchlist <subcommand> [options]
```
### Subcommands
- `list`: Display current watched targets (`--json` supported).

- `add <target>`: Add a target to the scheduled watchlist. Supports `-t/--type`, `-m`, `--interval` (hours, default 24), and `--webhook`.

- `rm <entry_id>`: Remove a target from the watchlist by its entry ID.

- `pause <entry_id>`: Temporarily pause scheduled scans by entry ID.

- `resume <entry_id>`: Resume scheduled scans by entry ID.

### Example
```bash
python cli.py watchlist add example.com --interval 12 --webhook https://example.com/hook
python cli.py watchlist list --json
```
