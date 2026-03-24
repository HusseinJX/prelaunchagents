"""
Generates ICP segment documents and a simulation brief using Claude.

Each ICP document is an announcement-style markdown file targeting a specific
customer segment. These documents are uploaded to MiroShark to create the
knowledge graph that drives persona generation.
"""

import asyncio
import json
import logging
import re
from dataclasses import dataclass, field
from pathlib import Path

from openai import AsyncOpenAI

log = logging.getLogger(__name__)

_PROMPTS_DIR = Path(__file__).parent.parent / "prompts"


def _load_prompt(name: str) -> str:
    return (_PROMPTS_DIR / name).read_text()


@dataclass
class ICPDocument:
    segment_name: str
    filename: str
    content: str
    pain_points: list[str] = field(default_factory=list)

    def as_upload_tuple(self) -> tuple[str, bytes]:
        return (self.filename, self.content.encode())


@dataclass
class SimulationBrief:
    filename: str = "simulation_brief.md"
    content: str = ""

    def as_upload_tuple(self) -> tuple[str, bytes]:
        return (self.filename, self.content.encode())


class ICPGenerator:
    def __init__(self, client: AsyncOpenAI, model: str):
        self._client = client
        self._model = model
        self._system = _load_prompt("icp_system.md")
        self._segment_template = _load_prompt("icp_segment.md")
        self._brief_template = _load_prompt("simulation_brief.md")

    async def generate(
        self,
        app_description: str,
        product_name: str,
        num_segments: int = 4,
    ) -> tuple[list[ICPDocument], SimulationBrief]:
        """Full pipeline: identify segments → generate docs concurrently → generate brief."""
        log.info("Identifying %d ICP segments...", num_segments)
        segments = await self._identify_segments(app_description, product_name, num_segments)

        log.info("Generating ICP documents for %d segments...", len(segments))
        docs = await asyncio.gather(
            *[self._generate_segment_doc(app_description, product_name, seg) for seg in segments]
        )

        log.info("Generating simulation brief...")
        brief = await self._generate_simulation_brief(app_description, product_name, list(docs))

        return list(docs), brief

    async def _identify_segments(
        self, app_description: str, product_name: str, num_segments: int
    ) -> list[dict]:
        """Returns list of {name, label, rationale} dicts via JSON output."""
        prompt = (
            f"Identify the {num_segments} most distinct and promising ICP segments for this product.\n\n"
            f"Product name: {product_name}\n\nDescription:\n{app_description}\n\n"
            f"Reply with ONLY a JSON array of exactly {num_segments} objects, each with:\n"
            f'  "name": snake_case identifier\n'
            f'  "label": human-readable name (e.g. "Indie Hackers")\n'
            f'  "rationale": one sentence on why this is a strong ICP\n\n'
            f"Example format:\n"
            f'[{{"name": "indie_hackers", "label": "Indie Hackers", "rationale": "..."}}]\n\n'
            f"Output ONLY the JSON array, no markdown fences, no extra text."
        )

        resp = await self._client.chat.completions.create(
            model=self._model,
            max_tokens=1024,
            messages=[
                {"role": "system", "content": self._system},
                {"role": "user", "content": prompt},
            ],
        )

        text = resp.choices[0].message.content.strip()

        # Strip markdown fences if model adds them anyway
        text = re.sub(r"^```[a-z]*\n?", "", text)
        text = re.sub(r"\n?```$", "", text)

        try:
            segments = json.loads(text.strip())
            if isinstance(segments, list) and len(segments) >= num_segments:
                return segments[:num_segments]
        except json.JSONDecodeError:
            pass

        raise ValueError(f"ICP segment identification failed — could not parse JSON from: {text[:300]}")

    async def _generate_segment_doc(
        self, app_description: str, product_name: str, segment: dict
    ) -> ICPDocument:
        prompt = (
            self._segment_template
            .replace("{app_description}", app_description)
            .replace("{product_name}", product_name)
            .replace("{segment_name}", segment["name"])
            .replace("{segment_label}", segment["label"])
            .replace("{segment_rationale}", segment["rationale"])
        )

        resp = await self._client.chat.completions.create(
            model=self._model,
            max_tokens=2048,
            messages=[
                {"role": "system", "content": self._system},
                {"role": "user", "content": prompt},
            ],
        )

        content = resp.choices[0].message.content

        # Extract pain points as a simple heuristic (lines under "## The Problem We Solve")
        pain_points: list[str] = []
        in_problems = False
        for line in content.splitlines():
            if "The Problem We Solve" in line:
                in_problems = True
                continue
            if in_problems and line.startswith("##"):
                break
            if in_problems and line.strip().startswith(("- ", "* ", "• ")):
                pain_points.append(line.strip().lstrip("-*• ").strip())

        return ICPDocument(
            segment_name=segment["name"],
            filename=f"icp_{segment['name']}.md",
            content=content,
            pain_points=pain_points,
        )

    async def _generate_simulation_brief(
        self,
        app_description: str,
        product_name: str,
        docs: list[ICPDocument],
    ) -> SimulationBrief:
        segment_summaries = "\n".join(
            f"- **{doc.segment_name}**: {', '.join(doc.pain_points[:3]) or 'see document'}"
            for doc in docs
        )

        prompt = (
            self._brief_template
            .replace("{app_description}", app_description)
            .replace("{product_name}", product_name)
            .replace("{segment_summaries}", segment_summaries)
        )

        resp = await self._client.chat.completions.create(
            model=self._model,
            max_tokens=1536,
            messages=[
                {"role": "system", "content": self._system},
                {"role": "user", "content": prompt},
            ],
        )

        return SimulationBrief(content=resp.choices[0].message.content)
