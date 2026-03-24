"""
Async HTTP client wrapping the MiroShark API (http://localhost:5001/api).

Three distinct polling patterns exist in the API:
  1. Graph tasks:     GET  /api/graph/task/{task_id}
  2. Sim preparation: POST /api/simulation/prepare/status  {task_id or sim_id}
  3. Report gen:      POST /api/report/generate/status     {task_id or sim_id}
"""

import asyncio
import logging
from dataclasses import dataclass
from typing import Any

import httpx
from tenacity import retry, stop_after_attempt, wait_exponential

log = logging.getLogger(__name__)

DONE_STATUSES = {"complete", "completed", "done", "finished", "success"}
FAIL_STATUSES = {"failed", "error", "cancelled"}


class SimulationError(Exception):
    def __init__(self, phase: str, raw: dict):
        super().__init__(f"MiroShark error in phase '{phase}': {raw}")
        self.phase = phase
        self.raw = raw


@dataclass
class UploadResult:
    project_id: str
    task_id: str
    raw: dict[str, Any]


class MiroSharkClient:
    def __init__(self, base_url: str, poll_interval: float = 5.0, poll_max: int = 120):
        self.base_url = base_url.rstrip("/")
        self.poll_interval = poll_interval
        self.poll_max = poll_max
        self._client: httpx.AsyncClient | None = None

    async def __aenter__(self) -> "MiroSharkClient":
        self._client = httpx.AsyncClient(timeout=120.0)
        return self

    async def __aexit__(self, *_) -> None:
        if self._client:
            await self._client.aclose()

    @property
    def _http(self) -> httpx.AsyncClient:
        if self._client is None:
            raise RuntimeError("Use MiroSharkClient as an async context manager")
        return self._client

    # ------------------------------------------------------------------ #
    # Internal helpers                                                     #
    # ------------------------------------------------------------------ #

    @retry(wait=wait_exponential(multiplier=1, min=2, max=30), stop=stop_after_attempt(5))
    async def _get(self, path: str, **kwargs) -> dict:
        r = await self._http.get(f"{self.base_url}{path}", **kwargs)
        r.raise_for_status()
        return r.json()

    @retry(wait=wait_exponential(multiplier=1, min=2, max=30), stop=stop_after_attempt(5))
    async def _post(self, path: str, **kwargs) -> dict:
        r = await self._http.post(f"{self.base_url}{path}", **kwargs)
        r.raise_for_status()
        return r.json()

    def _extract(self, resp: dict, *keys: str, default=None):
        """Walk nested dict by trying multiple key names."""
        data = resp.get("data", resp)
        for k in keys:
            if k in data:
                return data[k]
        return default

    async def _poll_loop(
        self,
        check_fn,
        label: str,
        progress_cb=None,
    ) -> dict:
        """Generic poll loop. check_fn() must return a dict with a 'status' field."""
        for attempt in range(self.poll_max):
            result = await check_fn()
            status = (
                result.get("status")
                or result.get("data", {}).get("status")
                or ""
            ).lower()

            if progress_cb:
                progress = result.get("progress") or result.get("data", {}).get("progress", 0)
                progress_cb(label, status, progress)
            else:
                log.info("[%s] attempt=%d status=%s", label, attempt, status)

            if status in DONE_STATUSES:
                return result
            if status in FAIL_STATUSES:
                raise SimulationError(label, result)

            await asyncio.sleep(self.poll_interval)

        raise TimeoutError(f"Timed out waiting for '{label}' after {self.poll_max} attempts")

    # ------------------------------------------------------------------ #
    # Health                                                               #
    # ------------------------------------------------------------------ #

    async def health(self) -> bool:
        try:
            # /health lives at the root host, not under /api
            host = self.base_url.split("/api")[0]
            r = await self._http.get(f"{host}/health")
            r.raise_for_status()
            return r.json().get("status") == "ok"
        except Exception:
            return False

    # ------------------------------------------------------------------ #
    # Graph phase                                                          #
    # ------------------------------------------------------------------ #

    async def upload_documents(
        self,
        documents: list[tuple[str, bytes]],
        simulation_requirement: str = "Simulate customer reactions to this product launch",
        project_name: str | None = None,
    ) -> UploadResult:
        """POST /api/graph/ontology/generate — multipart upload."""
        files = [
            ("files", (filename, content, "text/markdown"))
            for filename, content in documents
        ]
        data: dict[str, Any] = {"simulation_requirement": simulation_requirement}
        if project_name:
            data["project_name"] = project_name

        resp = await self._post(
            "/graph/ontology/generate",
            files=files,
            data=data,
        )
        project_id = self._extract(resp, "project_id")
        task_id = self._extract(resp, "task_id")
        if not project_id or not task_id:
            raise SimulationError("upload", resp)
        return UploadResult(project_id=project_id, task_id=task_id, raw=resp)

    async def poll_graph_task(self, task_id: str) -> dict:
        """GET /api/graph/task/{task_id}  — polling pattern 1."""
        return await self._get(f"/graph/task/{task_id}")

    async def wait_for_graph_task(self, task_id: str, label: str = "graph_task", progress_cb=None) -> dict:
        return await self._poll_loop(
            lambda: self.poll_graph_task(task_id),
            label=label,
            progress_cb=progress_cb,
        )

    async def build_graph(self, project_id: str) -> str:
        """POST /api/graph/build — returns task_id."""
        resp = await self._post("/graph/build", json={"project_id": project_id})
        task_id = self._extract(resp, "task_id")
        if not task_id:
            raise SimulationError("build_graph", resp)
        return task_id

    async def get_graph_id(self, project_id: str) -> str | None:
        """GET /api/graph/project/{project_id} — extract graph_id."""
        resp = await self._get(f"/graph/project/{project_id}")
        return self._extract(resp, "graph_id")

    # ------------------------------------------------------------------ #
    # Simulation phase                                                     #
    # ------------------------------------------------------------------ #

    async def create_simulation(self, project_id: str) -> str:
        """POST /api/simulation/create — returns sim_id."""
        resp = await self._post(
            "/simulation/create",
            json={"project_id": project_id, "enable_twitter": True, "enable_reddit": True},
        )
        sim_id = self._extract(resp, "simulation_id", "sim_id", "id")
        if not sim_id:
            raise SimulationError("create_simulation", resp)
        return sim_id

    async def prepare_simulation(self, sim_id: str) -> str:
        """POST /api/simulation/prepare — returns task_id."""
        resp = await self._post(
            "/simulation/prepare",
            json={
                "simulation_id": sim_id,
                "use_llm_for_profiles": True,
                "parallel_profile_count": 4,
            },
        )
        task_id = self._extract(resp, "task_id")
        if not task_id:
            raise SimulationError("prepare_simulation", resp)
        return task_id

    async def poll_prepare_status(self, sim_id: str, task_id: str) -> dict:
        """POST /api/simulation/prepare/status — polling pattern 2."""
        return await self._post(
            "/simulation/prepare/status",
            json={"simulation_id": sim_id, "task_id": task_id},
        )

    async def wait_for_prepare(self, sim_id: str, task_id: str, progress_cb=None) -> None:
        await self._poll_loop(
            lambda: self.poll_prepare_status(sim_id, task_id),
            label="simulation_prepare",
            progress_cb=progress_cb,
        )

    async def start_simulation(self, sim_id: str, max_rounds: int = 10) -> None:
        """POST /api/simulation/start."""
        await self._post(
            "/simulation/start",
            json={
                "simulation_id": sim_id,
                "platform": "parallel",
                "max_rounds": max_rounds,
                "enable_graph_memory_update": True,
            },
        )

    async def poll_run_status(self, sim_id: str) -> dict:
        """GET /api/simulation/{sim_id}/run-status."""
        return await self._get(f"/simulation/{sim_id}/run-status")

    async def wait_for_run(self, sim_id: str, progress_cb=None) -> None:
        await self._poll_loop(
            lambda: self.poll_run_status(sim_id),
            label="simulation_run",
            progress_cb=progress_cb,
        )

    async def get_agent_ids(self, sim_id: str) -> list[str]:
        """
        Attempt to retrieve agent IDs from the simulation.
        Tries agent-stats first (has per-agent data), falls back to profiles.
        """
        try:
            resp = await self._get(f"/simulation/{sim_id}/agent-stats")
            data = resp.get("data", resp)
            if isinstance(data, list):
                return [a.get("agent_id") or a.get("id") for a in data if a.get("agent_id") or a.get("id")]
            if isinstance(data, dict):
                return list(data.keys())
        except Exception:
            pass

        try:
            resp = await self._get(f"/simulation/{sim_id}/profiles")
            data = resp.get("data", resp)
            profiles = data if isinstance(data, list) else data.get("profiles", [])
            return [p.get("agent_id") or p.get("username") or p.get("name") for p in profiles if p]
        except Exception:
            return []

    # ------------------------------------------------------------------ #
    # Report phase                                                         #
    # ------------------------------------------------------------------ #

    async def generate_report(self, sim_id: str) -> str:
        """POST /api/report/generate — returns task_id."""
        resp = await self._post("/report/generate", json={"simulation_id": sim_id})
        task_id = self._extract(resp, "task_id")
        if not task_id:
            raise SimulationError("generate_report", resp)
        return task_id

    async def poll_report_status(self, sim_id: str, task_id: str) -> dict:
        """POST /api/report/generate/status — polling pattern 3."""
        return await self._post(
            "/report/generate/status",
            json={"simulation_id": sim_id, "task_id": task_id},
        )

    async def wait_for_report(self, sim_id: str, task_id: str, progress_cb=None) -> str:
        """Poll until report is ready, return report_id."""
        result = await self._poll_loop(
            lambda: self.poll_report_status(sim_id, task_id),
            label="report_generation",
            progress_cb=progress_cb,
        )
        report_id = self._extract(result, "report_id")
        if not report_id:
            # Try fetching by simulation
            check = await self._get(f"/report/check/{sim_id}")
            report_id = check.get("report_id") or self._extract(check, "report_id")
        if not report_id:
            raise SimulationError("wait_for_report", result)
        return report_id

    async def get_report(self, report_id: str) -> str:
        """GET /api/report/{report_id} — returns markdown content."""
        resp = await self._get(f"/report/{report_id}")
        data = resp.get("data", resp)
        content = data.get("content") or data.get("markdown") or data.get("report") or ""
        return content

    async def get_report_by_simulation(self, sim_id: str) -> tuple[str, str]:
        """GET /api/report/by-simulation/{sim_id} — returns (report_id, markdown)."""
        resp = await self._get(f"/report/by-simulation/{sim_id}")
        data = resp.get("data", resp)
        report_id = data.get("report_id") or data.get("id") or ""
        content = data.get("content") or data.get("markdown") or data.get("report") or ""
        return report_id, content

    # ------------------------------------------------------------------ #
    # Interview phase                                                      #
    # ------------------------------------------------------------------ #

    async def interview_batch(
        self,
        sim_id: str,
        agent_ids: list[str],
        questions: list[str],
        timeout: int = 60,
    ) -> list[dict]:
        """POST /api/simulation/interview/batch."""
        payload = {
            "simulation_id": sim_id,
            "interviews": [
                {"agent_id": agent_id, "prompt": q, "timeout": timeout}
                for agent_id in agent_ids
                for q in questions
            ],
        }
        resp = await self._http.post(
            f"{self.base_url}/simulation/interview/batch",
            json=payload,
            timeout=300.0,
        )
        resp.raise_for_status()
        data = resp.json()
        results = data.get("data", data)
        if isinstance(results, dict):
            return [
                {"agent_id": k, "response": v}
                for k, v in results.items()
            ]
        return results if isinstance(results, list) else []

    async def chat_report(self, sim_id: str, message: str, chat_history: list | None = None) -> str:
        """POST /api/report/chat — conversational Q&A with report agent."""
        resp = await self._post(
            "/report/chat",
            json={
                "simulation_id": sim_id,
                "message": message,
                "chat_history": chat_history or [],
            },
        )
        data = resp.get("data", resp)
        return data.get("response") or data.get("answer") or str(data)
