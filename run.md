# Runbook (MADHACK x Orca)

This file contains the exact terminal steps to run the **Provider** (port 8000) and **Consumer** (port 8001) locally, and what needs to be configured in Orca.

## Prereqs

- Python 3 installed
- Node/npm installed (for Orca CLI, optional for runtime)

## 1) Create/activate venv (once per machine)

```bash
cd ~/Desktop/claudecode/OrcaHackathon
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
```

## 2) Install dependencies

```bash
cd ~/Desktop/claudecode/OrcaHackathon
source .venv/bin/activate

pip install -r hackathon-18march-boilerplate/provider/requirements.txt
pip install -r hackathon-18march-boilerplate/consumer/requirements.txt
```

## 3) Run Provider (Terminal A)

```bash
cd ~/Desktop/claudecode/OrcaHackathon
source .venv/bin/activate
cd hackathon-18march-boilerplate/provider
python main.py
```

Provider runs on `http://localhost:8000`.

## 4) Run Consumer (Terminal B)

```bash
cd ~/Desktop/claudecode/OrcaHackathon
source .venv/bin/activate
cd hackathon-18march-boilerplate/consumer
python main.py
```

Consumer runs on `http://localhost:8001`.

## 5) Local health checks

Run these from any terminal:

```bash
curl -sS http://localhost:8000/api/v1/health
curl -sS http://localhost:8001/api/v1/health
```

## 6) Expose endpoints publicly (for Orca)

Orca must reach your agents via **public HTTPS URLs**. Use one tunnel per agent.

### Provider tunnel (Terminal C)

```bash
ngrok http 8000
```

Copy the `Forwarding` URL and set your Provider agent URL in Orca to:

```text
https://<ngrok-host>/api/v1/send_message
```

### Consumer tunnel (Terminal D)

Use **either** another ngrok account/device for port 8001:

```bash
ngrok http 8001
```

And set your Consumer agent URL in Orca to:

```text
https://<ngrok-host>/api/v1/send_message
```

## 7) Orca variables that MUST be set

### Provider agent (port 8000)

- `ANTHROPIC_API_KEY`: your MADHACK Anthropic secret (e.g. `MADHACK-ANTHROPIC-KEY`)
- `RESTAURANT_API_KEY`: e.g. `restaurant-1-key-ghi789`
- `RESTAURANT_BASE_URL`: e.g. `https://hacketon-18march-api.orcaplatform.ai/restaurant-1/api`

### Consumer agent (port 8001)

- `ANTHROPIC_API_KEY`: your MADHACK Anthropic secret (e.g. `MADHACK-ANTHROPIC-KEY`)

## 8) Quick Orca test messages

In Orca “Connect and Test” for the **Provider** agent:

- `Use tool list_tables with no arguments. Return raw JSON only.`
- `Use tool check_availability with date=2026-03-19, time_slot=19:30, party_size=2. Return raw JSON only.`

In Orca “Connect and Test” for the **Consumer** agent:

- `Find a table for 2 people on 2026-03-19 at 19:30.`

