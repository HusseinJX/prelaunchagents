"""
Synthesizes all simulation outputs into a final launch strategy report via Claude.
"""

import logging
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

from openai import AsyncOpenAI

from agents.icp_generator import ICPDocument

log = logging.getLogger(__name__)

_PROMPTS_DIR = Path(__file__).parent.parent / "prompts"


class Synthesizer:
    def __init__(self, client: AsyncOpenAI, model: str):
        self._client = client
        self._model = model
        self._synthesis_template = (_PROMPTS_DIR / "strategy_synthesis.md").read_text()

    async def synthesize(
        self,
        app_description: str,
        product_name: str,
        icp_docs: list[ICPDocument],
        raw_report: str,
        interview_results: list[dict],
    ) -> str:
        icp_documents_str = "\n\n---\n\n".join(
            f"### ICP: {doc.segment_name}\n{doc.content}" for doc in icp_docs
        )

        interview_str = self._format_interviews(interview_results) if interview_results else "(No interview data — simulation completed without agent ID extraction)"

        now = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        num_segments = len(icp_docs)
        num_agents = len({r.get("agent_id") for r in interview_results if r.get("agent_id")}) or "unknown"

        prompt = (
            self._synthesis_template
            .replace("{app_description}", app_description)
            .replace("{product_name}", product_name)
            .replace("{icp_documents}", icp_documents_str)
            .replace("{raw_report}", raw_report or "(Report not available)")
            .replace("{interview_results}", interview_str)
            .replace("{date}", now)
            .replace("{num_segments}", str(num_segments))
            .replace("{num_agents}", str(num_agents))
        )

        log.info("[synthesis] Sending synthesis prompt (~%d chars) to Claude...", len(prompt))

        full_response = ""
        stream = await self._client.chat.completions.create(
            model=self._model,
            max_tokens=4096,
            messages=[{"role": "user", "content": prompt}],
            stream=True,
        )
        async for chunk in stream:
            delta = chunk.choices[0].delta.content
            if delta:
                full_response += delta

        return full_response

    def _format_interviews(self, interview_results: list[dict]) -> str:
        """
        Pivot interview results by question, showing up to 5 answers per question.
        Keeps context manageable for large agent sets.
        """
        if not interview_results:
            return "(No interviews conducted)"

        # Group by question/prompt
        by_question: defaultdict[str, list[str]] = defaultdict(list)

        for r in interview_results:
            question = r.get("prompt") or r.get("question") or "unknown"
            answer = r.get("response") or r.get("answer") or r.get("content") or ""
            agent_id = r.get("agent_id") or "unknown"
            if answer:
                by_question[question].append(f"**{agent_id}**: {answer.strip()}")

        lines = []
        for question, answers in by_question.items():
            lines.append(f"\n### Q: {question}")
            for answer in answers[:5]:  # cap at 5 per question
                lines.append(answer)
            if len(answers) > 5:
                lines.append(f"*...and {len(answers) - 5} more responses*")

        return "\n".join(lines)
