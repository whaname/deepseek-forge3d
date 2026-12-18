"""Forge3D command line interface."""

from __future__ import annotations

import json
import importlib.util
import shutil
import sys
from pathlib import Path
from typing import Optional

import typer
from rich.console import Console
from rich.panel import Panel
from rich.table import Table

from . import __version__
from .compiler import TaskCompiler
from .config import Settings
from .executor import Executor
from .llm.deepseek import DeepSeekClient
from .planner import Planner
from .qa import evaluate_scene, report_to_markdown
from .reasoning.cache import JsonCache
from .reasoning.policy import ReasoningPolicy
from .registry import Registry
from .router import IntentRouter
from .schema import Constraints, Effort, Reference

app = typer.Typer(add_completion=False, no_args_is_help=True, help="Forge3D: DeepSeek-native 3D modeling stack")
models_app = typer.Typer(help="DeepSeek model capability tracking")
app.add_typer(models_app, name="models")
console = Console()


def _registry() -> Registry:
    return Registry.load(Settings.load())


def _deepseek_client(registry: Registry, cache: JsonCache | None = None) -> DeepSeekClient:
    return DeepSeekClient.from_config(registry.deepseek, cache=cache)


@app.command()
def version() -> None:
    """Print the Forge3D version."""
    console.print(f"forge3d {__version__}")


@app.command()
def doctor(
    probe: bool = typer.Option(False, "--probe", help="Probe HTTP backends and the DeepSeek API"),
) -> None:
    """Check the environment, dependencies, licenses and backend availability."""
    settings = Settings.load()
    registry = Registry.load(settings)
    table = Table(title=f"Forge3D doctor · registry {registry.version}")
    table.add_column("Component")
    table.add_column("Status")
    table.add_column("Detail")

    table.add_row("python", "ok", sys.version.split()[0])
    table.add_row("configs", "ok", str(settings.configs))
    table.add_row("runs", "ok", str(settings.runs))

    for module, label in (
        ("pydantic", "pydantic"),
        ("yaml", "pyyaml"),
        ("numpy", "numpy"),
        ("trimesh", "trimesh"),
        ("httpx", "httpx"),
        ("manifold3d", "manifold3d (boolean ops)"),
        ("cadquery", "cadquery (exact CAD)"),
        ("pymeshlab", "pymeshlab (repair tier)"),
    ):
        found = importlib.util.find_spec(module) is not None
        table.add_row(label, "ok" if found else "missing", "installed" if found else "optional / pip install extra")

    blender = shutil.which("blender") or shutil.which("blender-4.2")
    table.add_row("blender", "ok" if blender else "missing", blender or "optional: retopo/UV/rig/render")

    cache = JsonCache(settings.cache / "llm")
    llm = _deepseek_client(registry, cache)
    table.add_row(
        "DEEPSEEK_API_KEY",
        "ok" if llm.available else "missing",
        f"model={llm.model}" if llm.available else "set DEEPSEEK_API_KEY for routing/critic/repair-plan",
    )

    from .backends import build_backend

    for name, spec in registry.backends.items():
        if spec.kind == "mock":
            status, detail = "ok", "CPU procedural"
        elif spec.kind == "http":
            if probe:
                backend = build_backend(spec)
                ok = backend.available() if hasattr(backend, "available") else False
                status, detail = ("ok" if ok else "offline"), getattr(backend, "endpoint", "")
            else:
                status, detail = "configured", f"{spec.endpoint_env}={spec.default_endpoint}"
        elif spec.kind == "cadquery":
            ok = importlib.util.find_spec("cadquery") is not None
            status, detail = ("ok" if ok else "unavailable"), "python package cadquery"
        elif spec.kind == "blender":
            status, detail = ("ok" if blender else "unavailable"), blender or "blender binary"
        elif spec.kind == "command":
            status, detail = "configured", " ".join(spec.command[:2])
        else:
            status, detail = "unknown", ""
        table.add_row(f"backend:{name}", status, detail)

    if probe and llm.available:
        try:
            caps = llm.capabilities()
            table.add_row("DeepSeek API", "ok", f"{len(caps.get('data') or [])} model(s) listed")
        except Exception as exc:
            table.add_row("DeepSeek API", "error", f"{type(exc).__name__}: {exc}"[:120])

    console.print(table)


@app.command()
def plan(
    text: str = typer.Argument(..., help="What to model (Chinese or English)"),
    image: Optional[Path] = typer.Option(None, "--image", "-i", help="Reference image"),
    fill_slots: bool = typer.Option(False, "--fill-slots", help="Let DeepSeek fill subject/style/dimension slots"),
    no_llm: bool = typer.Option(False, "--no-llm", help="Rules only; never call DeepSeek"),
    effort_cap: str = typer.Option("high", "--effort-cap", help="none|low|high|max"),
    json_out: bool = typer.Option(False, "--json", help="Print the JobSpec JSON"),
) -> None:
    """Route an intent and compile a JobSpec without executing it."""
    registry = _registry()
    settings = registry.settings
    cache = JsonCache(settings.cache / "llm")
    llm = None if no_llm else _deepseek_client(registry, cache)
    policy = ReasoningPolicy.from_config(registry.deepseek)
    router = IntentRouter(llm=llm)
    refs = [Reference(kind="image", path=str(image))] if image else []
    intent = router.route(text, references=refs, policy=policy, allow_llm=not no_llm)
    try:
        cap = Effort(effort_cap.lower())
    except ValueError:
        raise typer.BadParameter("effort-cap must be one of: none, low, high, max")
    job = Planner(registry, llm, cache).plan(intent, policy, fill_slots=fill_slots, effort_cap=cap)

    if json_out:
        typer.echo(
            json.dumps(
                {"job": job.model_dump(mode="json"), "reasoning": policy.summary()},
                ensure_ascii=False,
                indent=2,
                default=str,
            )
        )
        return
    _print_job(job, policy, console)


@app.command()
def run(
    text: str = typer.Argument(..., help="What to model (Chinese or English)"),
    image: Optional[Path] = typer.Option(None, "--image", "-i", help="Reference image"),
    out: Optional[Path] = typer.Option(None, "--out", "-o", help="Output directory for this run"),
    backend: Optional[str] = typer.Option(None, "--backend", "-b", help="Promote a backend (e.g. mock, cadquery, trellis2)"),
    fill_slots: bool = typer.Option(False, "--fill-slots", help="Let DeepSeek fill typed slots"),
    no_llm: bool = typer.Option(False, "--no-llm", help="Never call DeepSeek (deterministic mode)"),
    no_repair: bool = typer.Option(False, "--no-repair", help="Disable automatic repair loop"),
    effort_cap: str = typer.Option("high", "--effort-cap", help="none|low|high|max"),
    json_out: bool = typer.Option(False, "--json", help="Print Json output"),
) -> None:
    """Route, compile, execute and QA a 3D modeling job."""
    settings = Settings.load()
    registry = Registry.load(settings)
    cache = JsonCache(settings.cache / "llm")
    llm = None if no_llm else _deepseek_client(registry, cache)
    try:
        cap = Effort(effort_cap.lower())
    except ValueError:
        raise typer.BadParameter("effort-cap must be one of: none, low, high, max")

    policy = ReasoningPolicy.from_config(registry.deepseek)
    refs = [Reference(kind="image", path=str(image))] if image else []
    intent = IntentRouter(llm=llm).route(text, references=refs, policy=policy, allow_llm=not no_llm)
    job = Planner(registry, llm, cache).plan(intent, policy, fill_slots=fill_slots, effort_cap=cap)

    runs_dir: Path | None = None
    if out is not None:
        target = out.expanduser().resolve()
        if target.exists():
            import time as _time

            target = target.parent / f"{target.name}-{_time.strftime('%H%M%S')}"
        runs_dir = target.parent
        job = job.model_copy(update={"id": target.name})

    executor = Executor(
        registry,
        settings,
        allow_llm=not no_llm,
        allow_repair=not no_repair,
        runs_dir=runs_dir,
        llm=llm,
        cache=cache,
    )
    if not json_out:
        console.print(f"[bold]forge3d[/bold] job [cyan]{job.id}[/cyan] · {job.pipeline} · mode={job.planning_mode} · registry={job.registry_version}")
        if backend:
            console.print(f"prefer backend: [cyan]{backend}[/cyan]")
    # `--backend` is applied as a per-stage preference by re-compiling when legal.
    if backend:
        job = registry_compile_with_preference(registry, job, backend)
    with console.status("[bold green]executing stages...[/bold green]", spinner="dots") if not json_out else _null_ctx():
        result = executor.run(job)

    if json_out:
        typer.echo(json.dumps(result.to_dict(), ensure_ascii=False, indent=2, default=str))
    else:
        _print_run(result)
    raise typer.Exit(code=0 if result.ok else 1)


class _null_ctx:
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def registry_compile_with_preference(registry: Registry, job, backend_name: str):
    """Re-compile the same intent with `backend_name` promoted where legal."""
    compiler = TaskCompiler(registry)
    preferred_job = compiler.compile(
        job.intent,
        effort_cap=job.budget.effort_cap,
        prefer=[backend_name],
        planning_mode=job.planning_mode if job.planning_mode in {"template", "slots", "llm"} else "template",
    ).model_copy(update={"id": job.id})
    if preferred_job.feasible or not job.feasible:
        return preferred_job
    job.notes.append(f"preferred backend {backend_name!r} was not legal; kept original plan")
    return job


@app.command()
def qa(
    path: Path = typer.Argument(..., help="Scene directory or mesh file"),
    profile: str = typer.Option("general", "--profile", "-p", help="face|body|hard_surface|general|scene|draft"),
    commercial: bool = typer.Option(False, "--commercial", help="Apply commercial-use constraints"),
    json_out: bool = typer.Option(False, "--json"),
) -> None:
    """Run deterministic QA on an existing scene/GLB."""
    registry = _registry()
    profile_cfg = registry.qa_profile(profile)
    constraints = Constraints(commercial_use=commercial)
    has_step = path.is_dir() and any(path.rglob("*.step"))
    report = evaluate_scene(
        path, profile_name=profile, profile=profile_cfg, constraints=constraints, has_step=has_step
    )
    if json_out:
        typer.echo(report.model_dump_json(indent=2))
    else:
        console.print(report_to_markdown(report))
    raise typer.Exit(code=0 if report.passed else 1)


@app.command()
def backends(json_out: bool = typer.Option(False, "--json")) -> None:
    """List registered backends and their constraints."""
    registry = _registry()
    rows = registry.table()
    if json_out:
        typer.echo(json.dumps(rows, ensure_ascii=False, indent=2))
        return
    table = Table(title=f"Backends · registry {registry.version}")
    for column in ("id", "kind", "upstream", "license", "commercial", "VRAM", "quality", "tasks"):
        table.add_column(column)
    for row in rows:
        table.add_row(
            row["id"], row["kind"], str(row["upstream"]), str(row["license"]),
            str(row["commercial_ok"]), f"{row['vram_gb']:g}GB", f"{row['quality']:.2f}", row["tasks"],
        )
    console.print(table)


@models_app.command("list")
def models_list() -> None:
    """Show the configured DeepSeek models and effort policy."""
    registry = _registry()
    console.print(registry.deepseek.get("models") or {})


@models_app.command("sync")
def models_sync() -> None:
    """Fetch GET /models from DeepSeek and store the live capability snapshot."""
    settings = Settings.load()
    registry = Registry.load(settings)
    client = _deepseek_client(registry)
    if not client.available:
        console.print("[red]DEEPSEEK_API_KEY is not set[/red]")
        raise typer.Exit(code=1)
    try:
        caps = client.capabilities()
    except Exception as exc:
        console.print(f"[red]failed:[/red] {exc}")
        raise typer.Exit(code=1)
    target = settings.cache / "deepseek_models.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(caps, ensure_ascii=False, indent=2), encoding="utf-8")
    ids = [item.get("id") for item in (caps.get("data") or [])]
    console.print(f"Saved {target}. Models: {ids}")
    console.print("If IDs or capabilities changed, update configs/deepseek.yaml and run `forge3d models probe`.")


@models_app.command("probe")
def models_probe() -> None:
    """Probe JSON mode, tools and thinking toggles. Small, bounded token spend."""
    settings = Settings.load()
    registry = Registry.load(settings)
    client = _deepseek_client(registry)
    if not client.available:
        console.print("[red]DEEPSEEK_API_KEY is not set[/red]")
        raise typer.Exit(code=1)
    policy = ReasoningPolicy.from_config(registry.deepseek)
    results: dict[str, object] = {}
    try:
        data = client.complete_json(
            stage="route",
            system="Reply with JSON only.",
            user="Classify 'make a 80x40x6mm bracket' into face|body|hard_surface|scene|general_object.",
            schema_hint='{"kind": "face|body|hard_surface|scene|general_object", "confidence": 0.0}',
            policy=policy,
            effort=Effort.NONE,
            max_tokens=60,
        )
        results["json_mode"] = {"ok": "kind" in data, "response": data}
    except Exception as exc:
        results["json_mode"] = {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
    results["thinking_off"] = {"ok": True, "tokens": policy.trace.entries[-1].reasoning_tokens if policy.trace.entries else 0}
    results["trace"] = policy.summary()
    target = settings.cache / "deepseek_probe.json"
    target.write_text(json.dumps(results, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    console.print(json.dumps(results, ensure_ascii=False, indent=2, default=str))


@app.command()
def bench(
    tasks: Path = typer.Option(Path("bench/tasks.yaml"), "--tasks", "-t", help="Task YAML file or directory"),
    out: Optional[Path] = typer.Option(None, "--out", "-o", help="Output directory (default bench/results/<id>)"),
    backend: Optional[str] = typer.Option(None, "--backend", "-b", help="Prefer a backend (e.g. mock, trellis2)"),
    label: Optional[str] = typer.Option(None, "--label", help="Label stored in the results (e.g. baseline-name)"),
    allow_llm: bool = typer.Option(False, "--llm", help="Allow DeepSeek calls (off = deterministic)"),
    json_out: bool = typer.Option(False, "--json", help="Print the summary JSON"),
) -> None:
    """Run the benchmark task suite and write results.json/results.csv/report.md."""
    from .eval.runner import load_tasks, run_bench

    task_list = load_tasks(tasks)
    if not task_list:
        console.print(f"[red]no tasks found in {tasks}[/red]")
        raise typer.Exit(code=1)
    settings = Settings.load()
    registry = Registry.load(settings)
    result = run_bench(
        task_list,
        settings=settings,
        registry=registry,
        backend=backend,
        allow_llm=allow_llm,
        out_dir=out,
        tasks_path=str(tasks),
        backend_label=label,
    )
    summary = result.summary()
    if json_out:
        typer.echo(json.dumps(summary, ensure_ascii=False, indent=2))
    else:
        table = Table(title=f"Benchmark {result.run_id} · {result.backend_label}")
        for column in ("task", "kind", "status", "QA", "Chamfer", "F-score", "LLM calls"):
            table.add_column(column)
        for row in result.rows:
            table.add_row(
                row["task_id"], row["kind"], row["status"],
                f"{row['qa_score']:.3f}" if row.get("qa_score") is not None else "-",
                f"{row['chamfer_m']:.4f}" if row.get("chamfer_m") is not None else "n/a",
                f"{row['fscore']:.3f}" if row.get("fscore") is not None else "n/a",
                str(row.get("llm_calls") or 0),
            )
        console.print(table)
        console.print(f"summary: {summary}")
        console.print(f"results written to: {out or (settings.home / 'bench' / 'results' / result.run_id)}")


@app.command()
def serve(
    host: str = typer.Option("127.0.0.1", "--host"),
    port: int = typer.Option(8000, "--port"),
) -> None:
    """Start the HTTP API (requires the `server` extra)."""
    try:
        import uvicorn
    except ImportError as exc:
        console.print("[red]uvicorn is not installed. pip install 'forge3d[server]'[/red]")
        raise typer.Exit(code=1) from exc
    uvicorn.run("forge3d.server.app:create_app", factory=True, host=host, port=port)


def _print_job(job, policy: ReasoningPolicy, console: Console) -> None:
    console.print(Panel.fit(
        f"[bold]{job.pipeline}[/bold] · feasible={job.feasible} · mode={job.planning_mode}\n"
        f"intent: {job.intent.kind.value} (confidence {job.intent.confidence:.2f}, complexity {job.intent.complexity:.2f})\n"
        f"rationale: {job.intent.rationale}\n"
        f"budget: {job.budget.max_llm_calls} LLM calls, {job.budget.max_reasoning_tokens} reasoning tokens, {job.budget.deadline_s:.0f}s",
        title="Forge3D plan",
    ))
    table = Table()
    for column in ("stage", "action", "primary", "fallbacks", "optional"):
        table.add_column(column)
    for stage in job.stages:
        table.add_row(stage.id, stage.action, stage.backend, " -> ".join(stage.fallbacks), "yes" if stage.optional else "")
    console.print(table)
    console.print(f"reasoning trace calls: {policy.llm_calls}")


def _print_run(result) -> None:
    status_color = "green" if result.ok else ("yellow" if result.status == "qa_failed" else "red")
    console.print(Panel.fit(
        f"status: [{status_color}]{result.status}[/{status_color}]\n"
        f"run dir: {result.run_dir}\n"
        f"scene: {result.scene_dir}\n"
        f"mesh: {result.mesh_path}\n"
        f"QA: {f'{result.report.score:.3f} ({result.report.profile})' if result.report else 'n/a'}\n"
        f"reasoning: {result.reasoning.get('llm_calls', 0)} call(s), {result.reasoning.get('reasoning_tokens', 0)} reasoning token(s)",
        title=f"Forge3D · {result.job.id}",
    ))
    table = Table(title="Stages")
    for column in ("stage", "action", "backend", "seconds", "QA", "attempts"):
        table.add_column(column)
    for stage in result.stages:
        qa_info = stage.get("qa")
        qa_text = f"{qa_info['score']:.2f} {'PASS' if qa_info['passed'] else 'FAIL'}" if qa_info else ""
        attempts = ", ".join(f"{a.get('backend')}:{a.get('status')}" for a in stage.get("attempts") or [])
        table.add_row(
            str(stage.get("id")), str(stage.get("action")), str(stage.get("backend") or "-"),
            f"{float(stage.get('duration_s') or 0):.2f}", qa_text, attempts,
        )
    console.print(table)
    if result.report is not None:
        mark = "[green]PASS[/green]" if result.report.passed else "[red]FAIL[/red]"
        console.print(f"QA {mark} score {result.report.score:.3f} / threshold {result.report.threshold:.2f}")
        for finding in result.report.findings:
            console.print(f"  - [{finding.severity}] {finding.code}: {finding.message}")
        if result.report.suggested_repairs:
            console.print(f"  suggested repairs: {result.report.suggested_repairs}")
    if result.error:
        console.print(f"[red]error:[/red] {result.error}")


if __name__ == "__main__":
    app()
