# Running on a Remote Computer

If you want to offload the simulation to another machine and access it from your Mac, here's how.

---

## 1. Check what's installed on the remote machine

SSH in and verify:

```bash
docker --version
ollama --version
node --version
python3 --version
```

Install anything missing (Docker, Ollama, Node, Python).

---

## 2. Pull your Ollama model

```bash
ollama pull gpt-oss:20b   # or a smaller model if the remote machine has less RAM
```

---

## 3. Copy the project files over

From your Mac (not the SSH session), run:

```bash
scp -r ~/Desktop/MiroShark user@other-computer-ip:~/MiroShark
scp -r ~/Desktop/prelaunchagents user@other-computer-ip:~/prelaunchagents
```

---

## 4. Start everything on the remote machine

```bash
# Start Neo4j
docker run -d --name miroshark-neo4j \
  -p 7474:7474 -p 7687:7687 \
  -e NEO4J_AUTH=neo4j/miroshark \
  neo4j:5.15-community

# Start MiroShark
cd ~/MiroShark && npm run dev
```

---

## 5. Access the web UI from your Mac

MiroShark runs on port 3000 on the remote machine. Forward the port over SSH so you can open it in your local browser:

```bash
ssh -L 3000:localhost:3000 -L 5001:localhost:5001 user@other-computer-ip
```

Then open **http://localhost:3000** on your Mac — the browser tunnels through to the remote machine. All heavy inference runs over there while your computer just shows the UI.

---

## Notes

- Keep the SSH session open while using the UI — closing it breaks the tunnel
- If the remote machine has less RAM than your M5 Pro, use a smaller model (e.g. `qwen2.5:7b`) to avoid memory pressure
- To run the CLI pipeline remotely instead of the web UI, SSH in and run `python main.py run ...` from `~/prelaunchagents`

---

## 6. Trigger a simulation via API (no UI, no SSH required)

MiroShark exposes a REST API on port 5001. Once the remote machine is running, you can trigger a full simulation from any app or script on your Mac — no UI, no SSH tunnel needed.

### Make port 5001 reachable

On the remote machine, make sure port 5001 is not blocked by a firewall. On most home/office networks it's accessible on the local network automatically. To confirm, from your Mac:

```bash
curl http://remote-computer-ip:5001/health
# should return: {"service": "MiroShark Backend", "status": "ok"}
```

### Trigger a run from your Mac using the CLI

The prelaunchagents CLI is just an API client. Point it at the remote machine and run it locally — all the heavy work happens over there:

```bash
cd ~/Desktop/prelaunchagents

MIROSHARK_URL=http://remote-computer-ip:5001/api \
  .venv/bin/python main.py run \
  --description "Your app description here" \
  --name "YourAppName"
```

Your Mac runs the ICP generation (via local Ollama) and orchestrates the API calls. The remote machine runs the simulation, stores the graph in Neo4j, and generates the report.

### Trigger via raw HTTP from any app

If you want to call MiroShark directly from another app (e.g. Deployer, a script, a webhook), the full sequence of API calls is:

```
# 1. Upload documents (multipart form — one or more markdown files)
POST http://remote-ip:5001/api/graph/upload
→ returns { project_id, task_id }

# 2. Poll until graph is built
GET  http://remote-ip:5001/api/graph/task/{task_id}
→ poll until status == "completed"

# 3. Build the graph index
POST http://remote-ip:5001/api/graph/build   { "project_id": "..." }
→ returns { task_id }  — poll same endpoint until completed

# 4. Create a simulation
POST http://remote-ip:5001/api/simulation/create   { "project_id": "..." }
→ returns { sim_id }

# 5. Prepare the simulation (generates agent personas)
POST http://remote-ip:5001/api/simulation/prepare   { "sim_id": "..." }
→ returns { task_id }

# 6. Poll prepare status
POST http://remote-ip:5001/api/simulation/prepare/status   { "sim_id": "...", "task_id": "..." }
→ poll until status == "completed"

# 7. Start the simulation
POST http://remote-ip:5001/api/simulation/start   { "sim_id": "...", "max_rounds": 15 }

# 8. Poll run status
POST http://remote-ip:5001/api/simulation/status   { "sim_id": "..." }
→ poll until status == "completed"

# 9. Generate report
POST http://remote-ip:5001/api/report/generate   { "sim_id": "..." }
→ returns { task_id }

# 10. Poll report status
POST http://remote-ip:5001/api/report/generate/status   { "sim_id": "...", "task_id": "..." }
→ poll until status == "completed", returns { report_id }

# 11. Fetch the report
GET  http://remote-ip:5001/api/report/{report_id}
→ returns the full report text
```

All of this is already implemented in `agents/miroshark_client.py` — you can import and reuse it directly, or call the endpoints from any HTTP client in any language.
