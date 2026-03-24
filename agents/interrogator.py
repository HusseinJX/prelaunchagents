"""
Generates targeted interview questions and runs batch interviews
against MiroShark simulated personas.
"""

import json
import logging
from pathlib import Path

from openai import AsyncOpenAI

from agents.icp_generator import ICPDocument
from agents.miroshark_client import MiroSharkClient

log = logging.getLogger(__name__)

_PROMPTS_DIR = Path(__file__).parent.parent / "prompts"

CORE_QUESTION_TEMPLATES = [
    "What specific problem would {product_name} solve for you in your daily workflow?",
    "What would you pay for {product_name}, and would you prefer one-time, subscription, or per-use pricing?",
    "How urgently do you need a solution like {product_name}? What happens if you don't have it?",
    "How would you describe {product_name} to a colleague in one sentence?",
    "Where would you expect to discover or buy something like {product_name}?",
    "What single feature would {product_name} need before you'd consider buying or using it?",
    "What do you use today instead of {product_name}?",
    "What would stop you from buying {product_name} even if you liked it?",
]


class Interrogator:
    def __init__(
        self,
        claude_client: AsyncOpenAI,
        miroshark_client: MiroSharkClient,
        model: str,
    ):
        self._claude = claude_client
        self._miroshark = miroshark_client
        self._model = model
        self._question_prompt = (_PROMPTS_DIR / "interrogation_questions.md").read_text()

    async def generate_questions(
        self,
        app_description: str,
        product_name: str,
        icp_docs: list[ICPDocument],
    ) -> list[str]:
        segment_summaries = "\n".join(
            f"- {doc.segment_name}: {', '.join(doc.pain_points[:2]) or 'see ICP doc'}"
            for doc in icp_docs
        )
        core_templates_str = "\n".join(
            f"{i+1}. {q}" for i, q in enumerate(CORE_QUESTION_TEMPLATES)
        )

        prompt = (
            self._question_prompt
            .replace("{product_name}", product_name)
            .replace("{app_description}", app_description)
            .replace("{segment_summaries}", segment_summaries)
            .replace("{core_question_templates}", core_templates_str)
        )

        resp = await self._claude.chat.completions.create(
            model=self._model,
            max_tokens=1024,
            messages=[{"role": "user", "content": prompt}],
        )

        text = resp.choices[0].message.content.strip()

        # Extract JSON array from response
        try:
            # Handle code blocks
            if "```" in text:
                text = text.split("```")[1]
                if text.startswith("json"):
                    text = text[4:]
            questions = json.loads(text.strip())
            if isinstance(questions, list):
                return [str(q) for q in questions]
        except (json.JSONDecodeError, IndexError):
            pass

        # Fallback: return core templates filled in
        log.warning("Question generation JSON parse failed — using core templates")
        return [q.replace("{product_name}", product_name) for q in CORE_QUESTION_TEMPLATES]

    async def run_interviews(
        self,
        sim_id: str,
        agent_ids: list[str],
        questions: list[str],
        batch_size: int = 5,
    ) -> list[dict]:
        if not agent_ids:
            log.warning("[interviews] No agent IDs available — skipping")
            return []

        log.info("[interviews] Running %d questions across %d agents", len(questions), len(agent_ids))
        all_results: list[dict] = []

        for i in range(0, len(agent_ids), batch_size):
            batch = agent_ids[i : i + batch_size]
            log.info("[interviews] Batch %d/%d (%d agents)", i // batch_size + 1, -(-len(agent_ids) // batch_size), len(batch))
            try:
                results = await self._miroshark.interview_batch(
                    sim_id=sim_id,
                    agent_ids=batch,
                    questions=questions,
                )
                all_results.extend(results)
            except Exception as exc:
                log.error("[interviews] Batch failed: %s", exc)

        log.info("[interviews] Collected %d responses", len(all_results))
        return all_results
