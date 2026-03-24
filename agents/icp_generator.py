"""
Generates ICP segment documents and a simulation brief using Claude.

Each ICP document is an announcement-style markdown file targeting a specific
customer segment. These documents are uploaded to MiroShark to create the
knowledge graph that drives persona generation.
"""

import asyncio
import json
import logging
from dataclasses import dataclass, field
from pathlib import Path

import anthropic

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
    def __init__(self, client: anthropic.AsyncAnthropic, model: str):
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
        """Returns list of {name, label, rationale} dicts via tool_use for reliable JSON."""
        tools = [
            {
                "name": "record_segments",
                "description": "Record the identified ICP segments",
                "input_schema": {
                    "type": "object",
                    "properties": {
                        "segments": {
                            "type": "array",
                            "items": {
                                "type": "object",
                                "properties": {
                                    "name": {"type": "string", "description": "snake_case identifier"},
                                    "label": {"type": "string", "description": "Human-readable name, e.g. 'Indie Hackers'"},
                                    "rationale": {"type": "string", "description": "Why this segment is a strong ICP"},
                                },
                                "required": ["name", "label", "rationale"],
                            },
                            "minItems": num_segments,
                            "maxItems": num_segments,
                        }
                    },
                    "required": ["segments"],
                },
            }
        ]

        resp = await self._client.messages.create(
            model=self._model,
            max_tokens=1024,
            system=self._system,
            tools=tools,
            tool_choice={"type": "any"},
            messages=[
                {
                    "role": "user",
                    "content": (
                        f"Identify the {num_segments} most distinct and promising ICP segments for this product.\n\n"
                        f"Product name: {product_name}\n\nDescription:\n{app_description}"
                    ),
                }
            ],
        )

        for block in resp.content:
            if block.type == "tool_use" and block.name == "record_segments":
                return block.input["segments"]

        raise ValueError("ICP segment identification failed — no tool call returned")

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

        resp = await self._client.messages.create(
            model=self._model,
            max_tokens=2048,
            system=self._system,
            messages=[{"role": "user", "content": prompt}],
        )

        content = resp.content[0].text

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

        resp = await self._client.messages.create(
            model=self._model,
            max_tokens=1536,
            system=self._system,
            messages=[{"role": "user", "content": prompt}],
        )

        return SimulationBrief(content=resp.content[0].text)
