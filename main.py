"""
PreLaunchAgents — simulate your launch before it happens.

Usage:
  python main.py run --description "My app does X" --name "MyApp"
  python main.py run --description @brief.txt --name "MyApp" --segments 5
  python main.py run --description "..." --name "MyApp" --resume output/session_20260323_120000.json
  python main.py chat output/session_20260323_120000.json "Which segment pays most?"
"""

import asyncio
import logging
import sys
from pathlib import Path

import openai
import typer
from rich.console import Console
from rich.panel import Panel
from rich.rule import Rule

from agents.icp_generator import ICPGenerator
from agents.interrogator import Interrogator
from agents.miroshark_client import MiroSharkClient, SimulationError
from agents.simulation_manager import SimulationManager
from agents.synthesizer import Synthesizer
from config import settings

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
log = logging.getLogger(__name__)

app = typer.Typer(name="prelaunch", help="PreLaunchAgents — simulate your launch before it happens.")
console = Console()


def _read_description(description: str) -> str:
    """Expand @file.txt shorthand."""
    if description.startswith("@"):
        path = Path(description[1:])
        if not path.exists():
            console.print(f"[red]File not found: {path}[/red]")
            raise typer.Exit(1)
        return path.read_text().strip()
    return description


@app.command()
def run(
    description: str = typer.Option(..., "--description", "-d", help="App description (or @file.txt)"),
    product_name: str = typer.Option(..., "--name", "-n", help="Product name, e.g. ClorSyn"),
    segments: int = typer.Option(4, "--segments", "-s", help="Number of ICP segments to generate"),
    resume: Path = typer.Option(None, "--resume", "-r", help="Path to session JSON to resume from"),
    output_dir: Path = typer.Option(Path("output"), "--output", "-o", help="Output directory"),
    batch_size: int = typer.Option(5, "--batch-size", help="Agents per interview batch"),
    skip_interviews: bool = typer.Option(False, "--skip-interviews", help="Skip agent interview phase"),
):
    """Run the full pre-launch simulation pipeline."""
    description = _read_description(description)
    output_dir.mkdir(parents=True, exist_ok=True)
    asyncio.run(_run_pipeline(description, product_name, segments, resume, output_dir, batch_size, skip_interviews))


@app.command()
def chat(
    session: Path = typer.Argument(..., help="Session JSON file from a completed run"),
    message: str = typer.Argument(..., help="Question to ask the report agent"),
):
    """Chat with a completed simulation's report agent."""
    asyncio.run(_run_chat(session, message))


# ------------------------------------------------------------------ #
# Pipeline                                                             #
# ------------------------------------------------------------------ #

async def _run_pipeline(
    description: str,
    product_name: str,
    num_segments: int,
    resume: Path | None,
    output_dir: Path,
    batch_size: int,
    skip_interviews: bool,
) -> None:
    console.print(Panel.fit(
        f"[bold cyan]PreLaunchAgents[/bold cyan]\n"
        f"Product: [bold]{product_name}[/bold]\n"
        f"Segments: {num_segments}",
        title="Pre-Launch Simulation",
    ))

    claude = openai.AsyncOpenAI(
        base_url=settings.llm_base_url,
        api_key=settings.llm_api_key,
    )

    async with MiroSharkClient(
        base_url=settings.miroshark_url,
        poll_interval=settings.poll_interval_seconds,
        poll_max=settings.poll_max_attempts,
    ) as miroshark:

        # Verify MiroShark is running
        console.print("[dim]Checking MiroShark connection...[/dim]")
        if not await miroshark.health():
            console.print(
                "[red]MiroShark is not reachable at "
                f"{settings.miroshark_url}[/red]\n"
                "Make sure MiroShark is running before starting the pipeline."
            )
            raise typer.Exit(1)
        console.print("[green]MiroShark connected.[/green]")

        manager = SimulationManager.load_or_create(
            session_file=resume,
            app_description=description,
            product_name=product_name,
            output_dir=output_dir,
            client=miroshark,
            console=console,
        )

        # ── Stage 1: ICP Generation ─────────────────────────────────────
        console.print(Rule("[bold]Stage 1 — ICP Document Generation[/bold]"))

        icp_gen = ICPGenerator(client=claude, model=settings.llm_model)
        icp_docs, sim_brief = await icp_gen.generate(
            app_description=description,
            product_name=product_name,
            num_segments=num_segments,
        )

        console.print(Panel(
            "\n".join(f"  • [cyan]{doc.segment_name}[/cyan] — {doc.filename}" for doc in icp_docs),
            title=f"Generated {len(icp_docs)} ICP Segments",
        ))

        # ── Stage 2: Graph Build ─────────────────────────────────────────
        console.print(Rule("[bold]Stage 2 — Knowledge Graph Build[/bold]"))
        await manager.run_graph_phase(icp_docs, sim_brief)
        console.print(f"[green]Graph built. project_id={manager.state.project_id}[/green]")

        # ── Stage 3: Simulation ──────────────────────────────────────────
        console.print(Rule("[bold]Stage 3 — Persona Simulation[/bold]"))
        await manager.run_simulation_phase()
        console.print(f"[green]Simulation complete. sim_id={manager.state.sim_id}[/green]")

        # ── Stage 4: Report ──────────────────────────────────────────────
        console.print(Rule("[bold]Stage 4 — Report Generation[/bold]"))
        raw_report = await manager.run_report_phase()
        console.print(f"[green]Report ready. {len(raw_report)} chars.[/green]")

        # ── Stage 5: Agent Interviews ────────────────────────────────────
        interview_results: list[dict] = []
        if not skip_interviews:
            console.print(Rule("[bold]Stage 5 — Agent Interviews[/bold]"))
            agent_ids = await manager.extract_agent_ids()

            if agent_ids:
                interrogator = Interrogator(
                    claude_client=claude,
                    miroshark_client=miroshark,
                    model=settings.llm_model,
                )
                questions = await interrogator.generate_questions(
                    app_description=description,
                    product_name=product_name,
                    icp_docs=icp_docs,
                )
                console.print(f"[dim]{len(questions)} questions across {len(agent_ids)} agents[/dim]")

                interview_results = await interrogator.run_interviews(
                    sim_id=manager.state.sim_id,
                    agent_ids=agent_ids,
                    questions=questions,
                    batch_size=batch_size,
                )
                manager.state.interview_results = interview_results
                manager.state.phase = "interview"
                manager.save_state()
                console.print(f"[green]{len(interview_results)} interview responses collected.[/green]")
            else:
                console.print("[yellow]No agent IDs found — skipping interviews.[/yellow]")
        else:
            console.print("[dim]Interview phase skipped (--skip-interviews).[/dim]")

        # ── Stage 6: Strategy Synthesis ──────────────────────────────────
        console.print(Rule("[bold]Stage 6 — Strategy Synthesis[/bold]"))
        synthesizer = Synthesizer(client=claude, model=settings.llm_model)
        strategy = await synthesizer.synthesize(
            app_description=description,
            product_name=product_name,
            icp_docs=icp_docs,
            raw_report=raw_report,
            interview_results=interview_results or manager.state.interview_results,
        )

        manager.state.phase = "done"
        manager.save_state()

        # ── Write output ─────────────────────────────────────────────────
        strategy_path = manager.output_path("strategy")
        strategy_path.write_text(strategy)

        console.print(Panel.fit(
            f"[bold green]Pipeline complete![/bold green]\n\n"
            f"Strategy report: [cyan]{strategy_path}[/cyan]\n"
            f"Session state:   [cyan]{output_dir}/session_{manager.state.session_id}.json[/cyan]",
            title="Done",
        ))

        # Print executive summary preview
        for line in strategy.splitlines():
            if line.startswith("## 1. Executive Summary"):
                console.print(Rule("[bold]Executive Summary Preview[/bold]"))
            elif line.startswith("## 2."):
                break
            else:
                console.print(line)


# ------------------------------------------------------------------ #
# Chat                                                                 #
# ------------------------------------------------------------------ #

async def _run_chat(session: Path, message: str) -> None:
    if not session.exists():
        console.print(f"[red]Session file not found: {session}[/red]")
        raise typer.Exit(1)

    import json
    from agents.simulation_manager import SessionState
    data = json.loads(session.read_text())
    state = SessionState(**data)

    if not state.sim_id:
        console.print("[red]Session has no sim_id — simulation may not have completed.[/red]")
        raise typer.Exit(1)

    async with MiroSharkClient(base_url=settings.miroshark_url) as miroshark:
        console.print(f"[dim]Sending to report agent: {message}[/dim]")
        response = await miroshark.chat_report(sim_id=state.sim_id, message=message)
        console.print(Panel(response, title="Report Agent Response"))


if __name__ == "__main__":
    app()
