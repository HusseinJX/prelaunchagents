"""
Manages the full MiroShark simulation lifecycle with persistent session state.

SessionState is written to disk after every phase, making the pipeline
resumable if interrupted. Each phase method is idempotent.
"""

import json
import logging
import re
from dataclasses import dataclass, field, asdict
from datetime import datetime, timezone
from pathlib import Path

from agents.icp_generator import ICPDocument, SimulationBrief
from agents.miroshark_client import MiroSharkClient

log = logging.getLogger(__name__)

PHASES = ["init", "graph", "simulation", "report", "interview", "synthesis", "done"]


def _phase_index(phase: str) -> int:
    try:
        return PHASES.index(phase)
    except ValueError:
        return 0


@dataclass
class SessionState:
    session_id: str
    app_description: str
    product_name: str
    phase: str = "init"
    project_id: str | None = None
    graph_id: str | None = None
    sim_id: str | None = None
    report_id: str | None = None
    raw_report: str | None = None
    agent_ids: list[str] = field(default_factory=list)
    interview_results: list[dict] = field(default_factory=list)
    icp_filenames: list[str] = field(default_factory=list)
    created_at: str = field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )

    def past(self, phase: str) -> bool:
        """Returns True if this phase has already been completed."""
        return _phase_index(self.phase) > _phase_index(phase)

    def at_or_past(self, phase: str) -> bool:
        return _phase_index(self.phase) >= _phase_index(phase)


class SimulationManager:
    def __init__(
        self,
        client: MiroSharkClient,
        output_dir: Path,
        state: SessionState,
        console=None,
    ):
        self._client = client
        self._output_dir = output_dir
        self._state = state
        self._console = console
        self._session_file = output_dir / f"session_{state.session_id}.json"

    @property
    def state(self) -> SessionState:
        return self._state

    def save_state(self) -> None:
        self._session_file.write_text(json.dumps(asdict(self._state), indent=2))
        log.debug("Session state saved to %s", self._session_file)

    @classmethod
    def load_or_create(
        cls,
        session_file: Path | None,
        app_description: str,
        product_name: str,
        output_dir: Path,
        client: MiroSharkClient,
        console=None,
    ) -> "SimulationManager":
        if session_file and session_file.exists():
            data = json.loads(session_file.read_text())
            state = SessionState(**data)
            log.info("Resuming session %s at phase '%s'", state.session_id, state.phase)
        else:
            session_id = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
            state = SessionState(
                session_id=session_id,
                app_description=app_description,
                product_name=product_name,
            )
            log.info("New session %s", session_id)

        return cls(client=client, output_dir=output_dir, state=state, console=console)

    def _log(self, msg: str) -> None:
        if self._console:
            self._console.log(msg)
        else:
            log.info(msg)

    # ------------------------------------------------------------------ #
    # Phase: graph                                                         #
    # ------------------------------------------------------------------ #

    async def run_graph_phase(
        self,
        icp_docs: list[ICPDocument],
        simulation_brief: SimulationBrief,
    ) -> str:
        if self._state.at_or_past("graph") and self._state.project_id:
            self._log(f"[graph] Skipping — project_id={self._state.project_id}")
            return self._state.project_id

        self._log("[graph] Uploading ICP documents to MiroShark...")
        documents = [doc.as_upload_tuple() for doc in icp_docs]
        documents.append(simulation_brief.as_upload_tuple())

        upload = await self._client.upload_documents(
            documents=documents,
            simulation_requirement=(
                f"Simulate how different customer segments react to the launch of {self._state.product_name}. "
                "Identify adoption patterns, objections, use cases, and willingness to pay."
            ),
            project_name=f"{self._state.product_name}_prelaunch_{self._state.session_id}",
        )

        self._log(f"[graph] Uploaded. project_id={upload.project_id}, task_id={upload.task_id}")
        await self._client.wait_for_graph_task(upload.task_id, label="ontology_generation")

        self._log("[graph] Building knowledge graph...")
        build_task_id = await self._client.build_graph(upload.project_id)
        await self._client.wait_for_graph_task(build_task_id, label="graph_build")

        self._state.project_id = upload.project_id
        self._state.icp_filenames = [doc.filename for doc in icp_docs] + [simulation_brief.filename]
        self._state.phase = "graph"
        self.save_state()

        self._log(f"[graph] Done. project_id={self._state.project_id}")
        return self._state.project_id

    # ------------------------------------------------------------------ #
    # Phase: simulation                                                    #
    # ------------------------------------------------------------------ #

    async def run_simulation_phase(self) -> str:
        if self._state.at_or_past("simulation") and self._state.sim_id:
            self._log(f"[simulation] Skipping — sim_id={self._state.sim_id}")
            return self._state.sim_id

        project_id = self._state.project_id
        if not project_id:
            raise RuntimeError("Graph phase must complete before simulation")

        self._log("[simulation] Creating simulation...")
        sim_id = await self._client.create_simulation(project_id)
        self._log(f"[simulation] sim_id={sim_id}. Preparing agents...")

        prep_task_id = await self._client.prepare_simulation(sim_id)
        await self._client.wait_for_prepare(sim_id, prep_task_id)

        self._log("[simulation] Starting simulation run...")
        await self._client.start_simulation(sim_id, max_rounds=10)
        await self._client.wait_for_run(sim_id)

        self._state.sim_id = sim_id
        self._state.phase = "simulation"
        self.save_state()

        self._log(f"[simulation] Done. sim_id={self._state.sim_id}")
        return sim_id

    # ------------------------------------------------------------------ #
    # Phase: report                                                        #
    # ------------------------------------------------------------------ #

    async def run_report_phase(self) -> str:
        if self._state.at_or_past("report") and self._state.raw_report:
            self._log("[report] Skipping — report already retrieved")
            return self._state.raw_report

        sim_id = self._state.sim_id
        if not sim_id:
            raise RuntimeError("Simulation phase must complete before report")

        self._log("[report] Generating report...")
        report_task_id = await self._client.generate_report(sim_id)
        report_id = await self._client.wait_for_report(sim_id, report_task_id)

        self._log(f"[report] Retrieving report_id={report_id}...")
        raw_report = await self._client.get_report(report_id)

        if not raw_report:
            self._log("[report] Fallback: fetching report by simulation...")
            report_id, raw_report = await self._client.get_report_by_simulation(sim_id)

        self._state.report_id = report_id
        self._state.raw_report = raw_report
        self._state.phase = "report"
        self.save_state()

        self._log(f"[report] Done. {len(raw_report)} chars of report content.")
        return raw_report

    # ------------------------------------------------------------------ #
    # Helpers                                                              #
    # ------------------------------------------------------------------ #

    async def extract_agent_ids(self) -> list[str]:
        """Retrieve agent IDs from the simulation, or parse from report markdown."""
        if not self._state.sim_id:
            return []

        ids = await self._client.get_agent_ids(self._state.sim_id)
        if ids:
            self._state.agent_ids = [i for i in ids if i]
            self.save_state()
            return self._state.agent_ids

        # Fallback: parse agent IDs from report markdown
        if self._state.raw_report:
            # Look for patterns like @username or agent_xxx
            found = re.findall(r"@([\w_-]+)", self._state.raw_report)
            found += re.findall(r"\bagent[_-]([\w]+)\b", self._state.raw_report, re.IGNORECASE)
            unique = list(dict.fromkeys(found))
            if unique:
                self._state.agent_ids = unique
                self.save_state()
                return unique

        log.warning("[agent_ids] Could not extract agent IDs — interviews will be skipped")
        return []

    def output_path(self, suffix: str) -> Path:
        return self._output_dir / f"{suffix}_{self._state.session_id}.md"
