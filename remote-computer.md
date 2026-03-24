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
