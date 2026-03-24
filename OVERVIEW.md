# PreLaunchAgents

## Original Prompt
> we're using miroshark https://github.com/aaronjmars/MiroShark To set up a multi-agent system for pre-launch where, before launching the app, it looks at my ICP and most common users by our customer profiles, creates a swarm of them, and they will re-enter the pre-launch. The look upon that action strategy: we are going to simulate It and, at the end of the day, have a much more refined Deployment strategy. And monetization and branding, and so we launch with much more refinement. It takes a rough idea and refines it using MiroShark as a research tool and a persona reaction simulation that also sets the tone for the marketing and branding. After refining the whole way, how do we present this to the customers to generate the most amount of money?
> Also, other ideas that users have that we haven't really thought of that come out from the MiroShark research:
> - what the possible use cases could be
> - how lucrative they are
> - how feasible they are
> - how much of a demand there is
> - where it would work best
> It might uncover some unique, interesting insights around the ClorSyn app, 100% on how to package it for the right audience and how to be a key to the brand there.

---

## Checkpoint 1 — Initial build complete

Built a full Python multi-agent pre-launch simulation system at `/Users/xen/Desktop/prelaunchagents/`.

### What was built

**6-stage pipeline** driven by a Typer CLI (`python main.py run`):

1. **ICP Generation** (`agents/icp_generator.py`) — Uses Claude to identify 4 customer segments and generate announcement-style markdown documents for each, plus a simulation brief. Documents are designed to feed MiroShark's knowledge graph engine.

2. **Knowledge Graph Build** (`agents/miroshark_client.py`) — Uploads all ICP docs to MiroShark via multipart form, polls until ontology is extracted, then builds the Neo4j knowledge graph.

3. **Persona Simulation** (`agents/simulation_manager.py`) — Creates a MiroShark simulation, prepares agent profiles from the graph, starts the simulation (parallel Twitter + Reddit), polls until complete.

4. **Report Generation** — Triggers MiroShark's ReportAgent to synthesize simulation findings into a structured report.

5. **Agent Interviews** (`agents/interrogator.py`) — Claude generates 11–13 targeted questions (pricing, use cases, objections, channels, etc.), then batch-interviews all simulated agents via MiroShark's interview API.

6. **Strategy Synthesis** (`agents/synthesizer.py`) — Claude synthesizes the MiroShark report + interview responses + ICP docs into a 9-section launch strategy report covering: ICP ranking, use case scoring, pricing strategy, brand/messaging, channels, feature matrix, unexpected insights, and a 90-day launch plan.

### Key files
- `main.py` — CLI entry point, two commands: `run` and `chat`
- `config.py` — pydantic-settings config from `.env`
- `agents/miroshark_client.py` — Async httpx wrapper; handles 3 distinct polling patterns
- `agents/simulation_manager.py` — SessionState persistence; every phase is idempotent and resumable
- `prompts/strategy_synthesis.md` — The core synthesis prompt that drives report quality
- `requirements.txt` — anthropic, httpx, typer, rich, tenacity, pydantic-settings

### Usage
```bash
pip install -r requirements.txt
cp .env.example .env  # add ANTHROPIC_API_KEY
# Start MiroShark separately (see github.com/aaronjmars/MiroShark)
python main.py run --description "ClorSyn is a..." --name "ClorSyn"
```

### Resumability
Every phase writes `output/session_{timestamp}.json`. Pass `--resume output/session_XYZ.json` to continue from where it left off if the pipeline is interrupted.

### Next steps
- Test against a live MiroShark instance with ClorSyn's actual description
- Tune `--segments` and `--batch-size` based on MiroShark's performance
- Use `python main.py chat <session.json> "question"` to do follow-up Q&A with the report agent

---

## Checkpoint 2 — OVERVIEW.md created and repo committed

Added OVERVIEW.md to document project origin and build checkpoint. Initialized git repository and made initial commit covering all 16 project files.

---

## Checkpoint 3 — Clarifications + demo app defined

### ClorSyn clarification
There is no ClorSyn app. That was a typo/misunderstanding. The actual product being built is **Deployer** (at `/Users/xen/Desktop/deployer`).

### What Deployer is
A Next.js app that automates deployment and monetization of other apps. It connects to AppShelf (a companion app) to fetch a list of local projects, then:
- Analyzes the codebase (language, framework, app type)
- Uses Claude to recommend a deployment strategy and generate a landing page
- Sets up Stripe monetization (one-time, subscription, or free)
- Deploys to Vercel (or provides Mac App Store / DMG instructions for native apps)
- Returns live URLs for the landing page, app, and payment link

### Integration vision
Deployer is the upstream source of app descriptions and ICP info. Eventually PreLaunchAgents will be fed directly from Deployer's app metadata. For now, descriptions are passed manually via CLI.

### Demo app for first simulation run
**App:** Private local AI therapist
**Description:** Takes your mental health input and acts as a personal therapist. Learns about you over time. Draws from the best psychotherapists and psychology research to deliver highly accurate, therapeutic psychotherapy-quality conversations. Runs entirely on your local machine — private, secure, no cloud.

### Status
Pipeline ready. MiroShark was not running at time of this checkpoint — needs to be started before `python main.py run` can execute.
