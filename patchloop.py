"""An issue in, a reviewable patch or a failure record out."""

import argparse
import json
import shutil
import tempfile
import time
from itertools import chain
from pathlib import Path
from typing import TypedDict

import httpx
from langgraph.graph import END, START, StateGraph

import planner
import reflection
import probe as static_probe
import team as panel
import validation_gate as gate
from context_map import locate as locate_functions
from engine import Span, candidates, patch
from model import ask
from report import markdown
from runner import run_tests
from strategy import (
    SYSTEM,
    VERSION,
    assemble,
    encode_size,
    feedback,
    preferences,
    task_id,
    verify_results,
)
from structural import additional, expanded


class State(TypedDict, total=False):
    baseline: dict
    history: list
    verdict: str
    diff: str
    locations: list
    links: list
    pending: dict
    context_report: dict


def snapshot(src, dest):
    # A code-only snapshot for small pytest projects. Never copy .env, caches or .git.
    dest.mkdir()
    for file in src.rglob("*.py"):
        rel = file.relative_to(src)
        if any(
            t.startswith(".")
            or t in {"venv", "build", "dist", "node_modules", "__pycache__"}
            for t in rel.parts
        ):
            continue
        if file.is_symlink() or not file.resolve().is_relative_to(src.resolve()):
            raise ValueError("Only regular project files are supported")
        target = dest / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(file, target)


def edit_key(spans, proposal):
    span = spans[proposal["id"]]
    return panel.action_key(span, proposal)


def ordered(spans, hint, expand=False):
    generate = expanded if expand else candidates
    # Prefer one previously successful mutation, without loading all edits into memory.
    if hint:
        for proposal in generate(spans):
            if edit_key(spans, proposal) == hint:
                yield proposal
                break
    for proposal in generate(spans):
        if not hint or edit_key(spans, proposal) != hint:
            yield proposal


def repair(
    source,
    issue,
    *,
    attempts=5,
    docker=True,
    llm=False,
    budget=4096,
    context_bytes=16000,
    max_seconds=180,
    memory=None,
    validation_dir=None,
    team=False,
    probe=False,
    expand=False,
    plan=False,
    encoder=None,
    code_tokens=2048,
    hybrid=True,
    reflexion=True,
    single_vote=False,
):
    if single_vote and (not plan or llm):
        raise ValueError("single-vote control requires offline team planning")
    if code_tokens < 1:
        raise ValueError("invalid code token budget")
    if plan and (not team or expand or probe):
        raise ValueError("Use --plan with --team and without fixed --expand or --probe")
    if llm and expand and not team:
        raise ValueError("Expanded LLM selection requires --team")
    if probe and not team:
        raise ValueError("Static probing requires --team")
    if not docker and (
        llm
        or source.resolve()
        not in {
            (Path(__file__).parent / "examples" / k).resolve()
            for k in ("shop", "cart", "inventory", "billing", "batches", "duration")
        }
    ):
        raise ValueError("Local execution is limited to bundled offline examples")
    if (
        not 1 <= attempts <= 12
        or budget < 1
        or context_bytes < 1024
        or max_seconds <= 0
    ):
        raise ValueError("Invalid limits")
    if llm and memory:
        raise ValueError("Experience ranking only applies to offline mutations")
    gate.check_paths(source, validation_dir, docker)
    started = time.perf_counter()
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        base = root / "base"
        snapshot(source, base)
        examples = static_probe.public_examples(base) if probe or plan else {}
        key = task_id(base, issue) if memory else None
        validation = None
        reference = None
        if validation_dir is not None:
            validation = root / "acceptance"
            snapshot(validation_dir, validation)
            if memory:
                key = task_id(validation, key)
        hint = preferences(memory, key)
        rejected = reflection.recalled(memory, key) if reflexion and plan else set()
        code_index = None
        if encoder:
            from code_index import Index

            code_index = Index(base, encoder)

        def baseline(state):
            nonlocal reference
            result = run_tests(base, docker)
            if result["passed"] != len(result["passed_ids"]):
                result["status"] = "error"
            verdict = {"pass": "already_green", "fail": "search"}.get(
                result["status"], "environment_error"
            )
            if validation and verdict != "environment_error":
                reference = gate.run_suite(root, base, validation, docker)
                if not gate.complete(reference):
                    verdict = "validation_error"
                elif reference["status"] == "fail":
                    verdict = "search"
            return {"baseline": result, "verdict": verdict, "history": [], "diff": ""}

        def locate(state):
            signal = issue + "\n" + state["baseline"]["log"]
            if reflexion and state["history"]:
                signal += "\n" + state["history"][-1].get("log", "")
            symbol = state["history"][-1].get("symbol") if state["history"] else None
            if code_index:
                return code_index.select(signal, code_tokens, symbol, hybrid)
            return locate_functions(base, signal, symbol)

        def attempt(state):
            tick = time.perf_counter()
            if tick - started >= max_seconds:
                return {"verdict": "deadline"}
            spans = [Span(**s) for s in state["locations"]]
            history = state["history"]
            if not spans:
                return {"verdict": "no_target"}
            used = {h.get("diff") for h in history}
            trial = root / str(len(history))
            entry = {"round": len(history) + 1, "targets": [s.name for s in spans]}
            if state.get("context_report"):
                entry["context"] = state["context_report"]
            if plan:
                entry["roles"] = ["Planner"]
                entry["observation"] = (
                    planner.observe(history) if reflexion else "initial"
                )

            def finish(status, verdict="retry", **details):
                entry.update(status=status, **details)
                entry["seconds"] = round(time.perf_counter() - tick, 3)
                return {"pending": entry, "verdict": verdict}

            if team:
                left = budget - sum(
                    h.get("usage", {}).get("completion_tokens", 0) for h in history
                )
                if llm and left < 3:
                    return {"verdict": "budget_exhausted"}

                def shortlist(wide, blocked=()):
                    stream = ordered(spans, hint, wide)
                    if plan and wide:
                        # Reserve room for new operators even when 24 standard edits exist.
                        stream = chain(additional(spans), ordered(spans, hint))
                    return panel.shortlist(
                        spans,
                        stream,
                        {h.get("edit") for h in history}.union(blocked, rejected),
                    )

                actions, menu = shortlist(expand)
                strategy = None
                if plan:
                    if not menu:
                        wide = shortlist(True)
                        if not wide[1]:
                            return {"verdict": "exhausted"}
                    available_probes = static_probe.prioritize(
                        spans, actions, menu, examples
                    )
                    decision = planner.choose(
                        spans,
                        issue,
                        history if reflexion else [],
                        bool(menu),
                        bool(available_probes[1]),
                        llm,
                        left,
                        context_bytes,
                    )
                    entry["plan"] = decision
                    entry["usage"] = {"completion_tokens": decision["tokens"]}
                    entry["input_bytes"] = decision["bytes"]
                    left -= decision["tokens"]
                    strategy = decision["action"]
                    if strategy == "expand":
                        actions, menu = shortlist(True) if menu else wide
                    elif strategy.startswith("focus:"):
                        target = int(strategy.split(":")[1])
                        spans.insert(0, spans.pop(target))
                        actions, menu = shortlist(False)
                    elif strategy not in ("probe", "operators"):
                        verdict = "abstained" if strategy == "stop" else strategy
                        return finish(verdict, verdict)
                    if time.perf_counter() - started >= max_seconds:
                        return finish("deadline", "deadline")
                if not menu:
                    return {"verdict": "exhausted"}
                if probe or plan:
                    ranked, evidence = (
                        available_probes
                        if strategy == "probe"
                        else static_probe.prioritize(spans, actions, menu, examples)
                    )
                    # If every narrow edit contradicts a public example, widen
                    # immediately and recompute the evidence on the larger menu.
                    if (
                        strategy == "probe"
                        and sum(record["examined"] for record in evidence) == len(menu)
                        and not any(record["compatible"] for record in evidence)
                    ):
                        decision["recovery"] = "expand"
                        decision["ruled_out"] = len(menu)
                        blocked = {edit_key(spans, a) for a in actions}
                        actions, menu = shortlist(True, blocked)
                        if not menu:
                            return finish("exhausted", "exhausted")
                        ranked, evidence = static_probe.prioritize(
                            spans, actions, menu, examples
                        )
                    if probe or strategy == "probe":
                        menu = ranked
                    entry["probe"] = evidence
                cached = edit_key(spans, actions[menu[0]["pick"]]) == hint
                # Neither coders nor the reviewer receive the filesystem or acceptance results.
                view = {
                    "baseline": {"log": state["baseline"]["log"][-700:]},
                    "history": [{"feedback": history[-1].get("feedback", "")}]
                    if history and reflexion
                    else [],
                }
                if single_vote:
                    pick = menu[0]["pick"]
                    details = {
                        "usage": {"completion_tokens": 0},
                        "input_bytes": 0,
                        "menu_size": len(menu),
                    }
                else:
                    pick, details = panel.decide(
                        menu, issue, view, context_bytes, left, llm, cached
                    )
                if plan:
                    entry["roles"].extend(
                        ["Coder"] if single_vote else ["Coder", "Reviewer"]
                    )
                if plan:
                    details["usage"]["completion_tokens"] += decision["tokens"]
                    details["input_bytes"] += decision["bytes"]
                entry.update(details)
                if pick < 0:
                    status = details["panel"]["review"]["status"]
                    if status == "abstain":
                        status = "abstained"
                    return finish(status, status)
                proposal = actions[pick]
                entry.update(
                    target=spans[proposal["id"]].name, operation=proposal["operation"]
                )
                entry["edit"] = edit_key(spans, proposal)
                entry["from_memory"] = entry["edit"] == hint
                shutil.copytree(base, trial)
                try:
                    diff = patch(trial, spans, proposal)
                except (SyntaxError, ValueError, IndexError, TypeError, KeyError):
                    return finish("invalid")
                if diff in used:
                    return finish("duplicate")
            elif llm:
                left = budget - sum(
                    h.get("usage", {}).get("completion_tokens", 0) for h in history
                )
                if left <= 0:
                    return {"verdict": "budget_exhausted"}
                payload = assemble(issue, state, context_bytes)
                if payload is None:
                    return {"verdict": "context_exhausted"}
                entry["input_bytes"] = encode_size(payload)
                entry["call_edges"] = payload.get("caller_to_callee", [])
                entry["prompt_version"] = VERSION
                try:
                    proposal, usage = ask(SYSTEM, payload, min(1200, left))
                except (
                    httpx.HTTPError,
                    ValueError,
                    TypeError,
                    KeyError,
                    IndexError,
                    AttributeError,
                ) as e:
                    return finish("model_error", "model_error", log=type(e).__name__)
                if (
                    not isinstance(usage, dict)
                    or type(usage.get("completion_tokens")) is not int
                ):
                    return finish("usage_unavailable", "usage_unavailable")
                entry["usage"] = {
                    k: usage[k]
                    for k in ("prompt_tokens", "completion_tokens")
                    if type(usage.get(k)) is int
                }
                if not 0 <= usage["completion_tokens"] <= min(1200, left):
                    return finish("budget_exhausted", "budget_exhausted")
                action = proposal.get("action", "patch")
                if action == "stop":
                    return finish(
                        "abstained",
                        "abstained",
                        reason=str(proposal.get("reason", ""))[:300],
                    )
                if action == "lookup":
                    symbol = proposal.get("symbol")
                    if (
                        not isinstance(symbol, str)
                        or not symbol.isidentifier()
                        or len(symbol) > 100
                    ):
                        return finish(
                            "invalid", log="Expected a single Python identifier"
                        )
                    if any(h.get("symbol") == symbol for h in history):
                        return finish("duplicate", log="Symbol already requested")
                    return finish("lookup", symbol=symbol, log=symbol)
                if action != "patch":
                    return finish("invalid", log="Unsupported action")
                shutil.copytree(base, trial)
                try:
                    if (
                        type(proposal["id"]) is not int
                        or proposal["id"] not in payload["functions"]
                    ):
                        raise ValueError("Unknown target")
                    diff = patch(trial, spans, proposal)
                except (SyntaxError, KeyError, ValueError, TypeError, IndexError) as e:
                    return finish("invalid", log=str(e)[:200])
                if diff in used:
                    return finish("duplicate", diff=diff)
            else:
                shutil.copytree(base, trial)
                for proposal in ordered(spans, hint, expand):
                    try:
                        diff = patch(trial, spans, proposal)
                    except (SyntaxError, ValueError):
                        continue
                    if diff not in used:
                        break
                    file = spans[proposal["id"]].path
                    shutil.copyfile(base / file, trial / file)
                else:
                    return {"verdict": "exhausted"}
                entry["edit"] = edit_key(spans, proposal)
                entry["from_memory"] = entry["edit"] == hint
            if time.perf_counter() - started >= max_seconds:
                return finish("deadline", "deadline")
            if plan:
                entry["roles"].append("Tester")
            result = run_tests(trial, docker)
            ok = verify_results(state["baseline"], result)
            entry.update(
                result, diff=diff, reason=str(proposal.get("reason", ""))[:300]
            )
            if ok and (probe or plan) and not validation:
                # One visible example may be consistent with multiple formulas.
                for record in entry["probe"]:
                    if pick in record["compatible"] and record["witness"]:
                        return finish("ambiguous", "needs_clarification")
            if ok and validation:
                if time.perf_counter() - started >= max_seconds:
                    return finish("deadline", "deadline")
                checked = gate.run_suite(root, trial, validation, docker)
                summary = gate.assess(reference, checked)
                entry["validation"] = summary
                if not summary["accepted"]:
                    return finish("validation_failed")
            return finish(result["status"], "solved" if ok else "retry")

        def reflect(state):
            entry = state["pending"]
            if not entry:
                return {}
            note = (
                feedback(entry)
                if state["verdict"] in {"retry", "solved"}
                else state["verdict"]
            )
            entry = {**entry, "feedback": note}
            if plan:
                if reflexion:
                    lesson = reflection.learn(entry)
                    entry["reflection"] = lesson
                    if memory and lesson["avoid"]:
                        reflection.recalled(memory, key, lesson)
                if state["verdict"] != "solved" and entry.get("diff"):
                    trial = root / str(entry["round"] - 1)
                    # Restore the disposable trial from the immutable baseline.
                    for file in base.rglob("*.py"):
                        dest = trial / file.relative_to(base)
                        if not dest.is_file() or dest.is_symlink():
                            raise ValueError("trial lost a tracked source")
                        if dest.read_bytes() != file.read_bytes():
                            shutil.copyfile(file, dest)
                    entry["rolled_back"] = all(
                        (trial / file.relative_to(base)).read_bytes()
                        == file.read_bytes()
                        for file in base.rglob("*.py")
                    )
                    if not entry["rolled_back"]:
                        raise RuntimeError("snapshot restore failed")
            return {
                "history": state["history"] + [entry],
                "pending": {},
                "diff": entry["diff"] if state["verdict"] == "solved" else "",
            }

        g = StateGraph(State)
        for node in (baseline, locate, attempt, reflect):
            g.add_node(node.__name__, node)
        g.add_edge(START, "baseline")
        g.add_conditional_edges(
            "baseline", lambda s: "locate" if s["verdict"] == "search" else END
        )
        g.add_edge("locate", "attempt")
        g.add_conditional_edges(
            "attempt", lambda s: "reflect" if s.get("pending") else END
        )
        g.add_conditional_edges(
            "reflect",
            lambda s: (
                "locate"
                if s["verdict"] == "retry" and len(s["history"]) < attempts
                else END
            ),
        )
        result = g.compile().invoke({}, {"recursion_limit": 50})
        if result["verdict"] == "retry":
            result["verdict"] = "exhausted"
        if memory and result["verdict"] == "solved":
            preferences(memory, key, result["history"][-1]["edit"])
        if reference:
            result["validation_baseline"] = {
                "status": reference["status"],
                "passed": reference["passed"],
                "failed": len(reference["failed"]),
            }
        result.pop("locations", None)
        result.pop("links", None)
        result.pop("pending", None)
        result.update(
            seconds=round(time.perf_counter() - started, 3),
            backend="llm" if llm else "mutation",
            orchestration="team" if team else "single",
            probe_enabled=probe or plan,
            planning=plan,
            expanded=expand
            or any(
                "expand"
                in (h.get("plan", {}).get("action"), h.get("plan", {}).get("recovery"))
                for h in result["history"]
            ),
            executor="docker" if docker else "trusted-examples",
            issue=issue,
            memory_hit=bool(hint),
            avoided_edits=len(rejected),
            code_tokens=sum(
                e.get("context", {}).get("tokens", 0) for e in result["history"]
            ),
            completion_tokens=sum(
                e.get("usage", {}).get("completion_tokens", 0)
                for e in result["history"]
            ),
            limits={
                "attempts": attempts,
                "completion_tokens": budget,
                "context_bytes": context_bytes,
                "max_seconds": max_seconds,
            },
        )
        return result


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("project", type=Path, nargs="?", default=Path("examples/shop"))
    p.add_argument("--issue", help="Default: read issue.txt in project")
    p.add_argument("--attempts", type=int, default=5)
    p.add_argument("--budget", type=int, default=4096, help="Maximum generated tokens")
    p.add_argument(
        "--validation-dir",
        type=Path,
        help="Run an independent pytest suite before exporting any patch",
    )
    p.add_argument(
        "--team",
        action="store_true",
        help="Parallel proposals and constrained review of operator edits",
    )
    p.add_argument(
        "--probe",
        action="store_true",
        help="With --team, rank arithmetic edits using public integer assertions and report ambiguity",
    )
    p.add_argument(
        "--expand",
        action="store_true",
        help="Add division, boundary, argument and parameter edits",
    )
    p.add_argument(
        "--plan",
        action="store_true",
        help="Choose a search strategy per round with --team",
    )
    p.add_argument("--llm", action="store_true")
    p.add_argument("--local-demo", action="store_true")
    p.add_argument("--instance", help="Optional SWE-bench instance id for predictions")
    p.add_argument(
        "--memory",
        type=Path,
        help="Optional SQLite file for ranking previously successful mutations",
    )
    p.add_argument("--context-bytes", type=int, default=16000)
    p.add_argument("--index-dir", type=Path, help="Tree-sitter and BGE context index")
    p.add_argument("--code-tokens", type=int, default=2048)
    p.add_argument("--lexical", action="store_true")
    p.add_argument("--no-reflexion", action="store_true")
    p.add_argument(
        "--max-seconds",
        type=float,
        default=180,
        help="Soft deadline checked between actions",
    )
    args = p.parse_args()
    if args.plan and (not args.team or args.probe or args.expand):
        p.error("--plan requires --team and replaces --probe and --expand")
    if args.expand and args.llm and not args.team:
        p.error("--expand with --llm requires --team")
    if args.probe and not args.team:
        p.error("--probe requires --team")
    issue = args.issue or (args.project / "issue.txt").read_text(encoding="utf-8")
    encoder = None
    if args.index_dir:
        from code_index import Encoder

        encoder = Encoder(args.index_dir)
    result = repair(
        args.project,
        encoder=encoder,
        hybrid=not args.lexical,
        code_tokens=args.code_tokens,
        reflexion=not args.no_reflexion,
        issue=issue,
        attempts=args.attempts,
        docker=not args.local_demo,
        llm=args.llm,
        team=args.team,
        probe=args.probe,
        expand=args.expand,
        plan=args.plan,
        budget=args.budget,
        memory=args.memory,
        validation_dir=args.validation_dir,
        context_bytes=args.context_bytes,
        max_seconds=args.max_seconds,
    )
    out = Path("runs") / str(time.time_ns())
    out.mkdir(parents=True)
    (out / "trace.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (out / "review.md").write_text(markdown(result), encoding="utf-8")
    if result["diff"]:
        (out / "candidate.patch").write_text(
            result["diff"], encoding="utf-8", newline="\n"
        )
        if args.instance:
            record = {
                "instance_id": args.instance,
                "model_name_or_path": "patchloop-" + result["backend"],
                "model_patch": result["diff"],
            }
            (out / "prediction.jsonl").write_text(
                json.dumps(record) + "\n", encoding="utf-8"
            )
    for i, trial in enumerate(result["history"], 1):
        print(i, trial["status"], trial.get("reason", ""), trial.get("regressions", []))
    print(result["verdict"], out, result["seconds"], "s")
    if result["verdict"] == "needs_clarification":
        print(
            "Conflicting formulas. Inspect review.md and supply independent checks with --validation-dir."
        )
    else:
        print(result["diff"] or result["baseline"]["log"])
    return 0 if result["verdict"] in ("solved", "already_green") else 1


if __name__ == "__main__":
    raise SystemExit(main())
