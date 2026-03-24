# PreLaunchAgents

Simulate your product launch before it happens. Uses MiroShark to run a persona swarm simulation that reveals ICP segments, reaction patterns, pricing signals, and unexpected use cases — before you ship.

---

## Prerequisites

- [Docker Desktop](https://www.docker.com/products/docker-desktop/) (running)
- [Ollama](https://ollama.com) with a model pulled (e.g. `gpt-oss:20b`)
- [Node.js](https://nodejs.org) 18+
- Python 3.11+

---

## Setup

### 1. Clone and start MiroShark

```bash
git clone https://github.com/aaronjmars/MiroShark ~/Desktop/MiroShark
cd ~/Desktop/MiroShark
```

Create `~/Desktop/MiroShark/.env`:

```env
LLM_PROVIDER=claude-code
LLM_API_KEY=ollama
LLM_BASE_URL=http://localhost:11434/v1
LLM_MODEL_NAME=gpt-oss:20b

SMART_PROVIDER=claude-code

NEO4J_URI=bolt://localhost:7687
NEO4J_USER=neo4j
NEO4J_PASSWORD=miroshark

EMBEDDING_PROVIDER=ollama
EMBEDDING_MODEL=nomic-embed-text
EMBEDDING_BASE_URL=http://localhost:11434
EMBEDDING_DIMENSIONS=768
```

Start Neo4j and pull the embedding model:

```bash
docker run -d --name miroshark-neo4j \
  -p 7474:7474 -p 7687:7687 \
  -e NEO4J_AUTH=neo4j/miroshark \
  neo4j:5.15-community

ollama pull nomic-embed-text
```

Install MiroShark dependencies and start it:

```bash
npm run setup:all
npm run dev
```

MiroShark will be running at **http://localhost:3000** (UI) and **http://localhost:5001** (API).

---

### 2. Set up PreLaunchAgents

```bash
cd /path/to/prelaunchagents
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
```

The `.env` is already configured to use local Ollama — no API key needed:

```env
LLM_BASE_URL=http://localhost:11434/v1
LLM_API_KEY=ollama
LLM_MODEL=gpt-oss:20b
MIROSHARK_URL=http://localhost:5001/api
```

---

## Running a simulation

### Option A — Web UI (recommended for watching the simulation live)

1. Open **http://localhost:3000** in your browser
2. Create a new project and upload a product brief as a text or markdown file. Example for LocalTherapist:

```markdown
# LocalTherapist — Product Brief

LocalTherapist is a private, local AI therapist that runs entirely on your machine.

## What it does
- Takes your mental health input and acts as a personal therapist
- Learns about you over time through conversation history
- Draws from the best psychotherapists and psychology research
- Delivers highly accurate, therapeutic psychotherapy-quality conversations

## Key differentiator
Runs 100% locally — private, secure, no cloud, no data leaves your device.
No subscription to a service that could be breached or subpoenaed.
Your thoughts stay yours.

## Target users
People seeking affordable, private, always-available mental health support
without the cost, stigma, or privacy concerns of traditional therapy.
```

3. MiroShark builds the knowledge graph from your document
4. Start the simulation — a persona swarm runs a simulated social media reaction (Twitter + Reddit style), hour by hour
5. Once complete, the ReportAgent synthesizes findings into a structured report you can read and chat with

All agent inference runs locally via Ollama.

---

### Option B — CLI pipeline (Claude-powered ICP generation + simulation)

The CLI adds a Stage 1 where Claude generates ICP segment documents from your description before uploading to MiroShark. The simulation still runs in MiroShark and is visible in the web UI.

```bash
.venv/bin/python main.py run \
  --description "Your app description here" \
  --name "YourAppName"
```

Options:
- `--segments 4` — number of ICP segments to generate (default: 4)
- `--skip-interviews` — skip the agent interview phase
- `--resume output/session_XYZ.json` — resume an interrupted run
- `--batch-size 5` — agents per interview batch

Follow-up Q&A with the report agent after a completed run:

```bash
.venv/bin/python main.py chat output/session_XYZ.json "Which segment has the highest willingness to pay?"
```

---

## Architecture

```
CLI (main.py)
  │
  ├── Stage 1: ICP Generation     — Ollama generates 4 customer segment docs
  ├── Stage 2: Graph Build        — Uploads docs to MiroShark → Neo4j knowledge graph
  ├── Stage 3: Persona Simulation — MiroShark runs agent swarm (visible in web UI)
  ├── Stage 4: Report Generation  — MiroShark ReportAgent synthesizes findings
  ├── Stage 5: Agent Interviews   — Ollama generates questions; MiroShark interviews agents
  └── Stage 6: Strategy Synthesis — Ollama produces final 9-section launch strategy report
```

Output is saved to `output/` as a markdown strategy report + resumable session JSON.
