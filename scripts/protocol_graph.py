#!/usr/bin/env python3
"""
scripts/protocol_graph.py - Deterministic State Graph Engine for Quant System Protocols
Enforces: Bug Remediation, Feature Development, and Pre-Commit Invariants
"""
import sys
import os
import json
import argparse
import subprocess
from datetime import datetime, timezone
from pathlib import Path

# Ensure UTF-8 output on Windows consoles
if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

WORKSPACE_ROOT = Path(__file__).resolve().parent.parent
FLEET_ROOT = WORKSPACE_ROOT.parent if (WORKSPACE_ROOT.parent / ".agents").exists() else WORKSPACE_ROOT
STATE_FILE = WORKSPACE_ROOT / ".protocol_state.json"
STATES_DIR = WORKSPACE_ROOT / ".protocol_states"

ACTIVE_TASK_ID = None
ACTIVE_WORKTREE = None


def _detect_worktree_context():
    """Detect (task_id, worktree_path) from CLI flags, env var, or CWD git branch."""
    task_id = ACTIVE_TASK_ID or os.environ.get("QUANT_PROTOCOL_TASK")
    wt_path = Path(ACTIVE_WORKTREE).resolve() if ACTIVE_WORKTREE else None

    if not wt_path:
        cwd = Path.cwd().resolve()
        # Check if CWD is inside a .worktrees/<repo>/<task-id> directory
        parts = cwd.parts
        if ".worktrees" in parts:
            idx = parts.index(".worktrees")
            if idx + 2 < len(parts):
                wt_path = Path(*parts[:idx + 3])
                if not task_id:
                    task_id = parts[idx + 2]

    if not task_id and wt_path and wt_path.exists():
        try:
            res = subprocess.run(
                ["git", "rev-parse", "--abbrev-ref", "HEAD"],
                cwd=str(wt_path),
                capture_output=True,
                text=True,
                check=False,
            )
            br = (res.stdout or "").strip()
            for prefix in ("fix/", "feat/"):
                if br.startswith(prefix):
                    task_id = br[len(prefix):]
                    break
        except Exception:
            pass

    if not task_id and not wt_path:
        # Fallback: check if CWD itself is on a fix/* or feat/* branch inside a linked worktree
        cwd = Path.cwd().resolve()
        git_file = cwd / ".git"
        if git_file.is_file():
            try:
                res = subprocess.run(
                    ["git", "rev-parse", "--abbrev-ref", "HEAD"],
                    cwd=str(cwd),
                    capture_output=True,
                    text=True,
                    check=False,
                )
                br = (res.stdout or "").strip()
                for prefix in ("fix/", "feat/"):
                    if br.startswith(prefix):
                        task_id = br[len(prefix):]
                        wt_path = cwd
                        break
            except Exception:
                pass

    # If task_id was provided explicitly without --worktree, locate matching worktree if it exists
    if task_id and not wt_path:
        candidate = FLEET_ROOT / ".worktrees" / WORKSPACE_ROOT.name / task_id
        if candidate.is_dir():
            wt_path = candidate

    return task_id, wt_path


def get_effective_workdir():
    """Return the active worktree directory when operating on a worktree, else WORKSPACE_ROOT."""
    _, wt_path = _detect_worktree_context()
    if wt_path and wt_path.is_dir():
        return wt_path
    return WORKSPACE_ROOT


def _sanitize_task_id(task_id: str) -> str:
    return "".join(ch if (ch.isalnum() or ch in "-_.") else "-" for ch in str(task_id).strip())


def get_state_file(task_id=None):
    """Resolve state file path: .protocol_states/<task_id>.json when task_id is active, else legacy .protocol_state.json."""
    resolved_task = task_id
    if resolved_task is None:
        resolved_task, _ = _detect_worktree_context()
    if resolved_task:
        safe_id = _sanitize_task_id(resolved_task)
        return STATES_DIR / f"{safe_id}.json"
    return STATE_FILE


def get_current_state(task_id=None):
    target_file = get_state_file(task_id)
    if not target_file.exists():
        return None
    try:
        with open(target_file, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception as e:
        print(f"[WARN] Error reading {target_file.name}: {e}", file=sys.stderr)
        return None


def save_state(state, task_id=None):
    target_file = get_state_file(task_id)
    target_file.parent.mkdir(parents=True, exist_ok=True)
    with open(target_file, "w", encoding="utf-8") as f:
        json.dump(state, f, indent=2)


def append_audit(state, event, details=""):
    now = datetime.now(timezone.utc).isoformat()
    state.setdefault("audit_trail", []).append({
        "timestamp": now,
        "event": event,
        "node": state.get("active_node"),
        "details": details
    })


TIER_RANK = {"S": 0, "M": 1, "L": 2}

HARD_ESCALATION_RULES = [
    {
        "min_tier": "L",
        "category": "database",
        "prefixes": ("common_lib/database/",),
        "exact": ("common_lib/connectors/postgres.py", "common_lib/connectors/oracle.py"),
        "checks": (
            "Connection-pool leak probe (no engine.dispose() per query; @lru_cache singleton reused)",
            "Synology NAS <350MB RAM watchdog verification",
        ),
    },
    {
        "min_tier": "M",
        "category": "auth",
        "prefixes": (),
        "exact": ("gateway/app/core/auth.py", "gateway/app/core/security.py"),
        "checks": (
            "Fail-closed API key & constant-time secrets.compare_digest review",
        ),
    },
    {
        "min_tier": "M",
        "category": "infra",
        "prefixes": (),
        "exact": (".github/workflows/deploy.yml",),
        "filenames": ("Dockerfile", "docker-compose.yml"),
        "patterns": ("Dockerfile.", "docker-compose."),
        "checks": (
            "Synology NAS <350MB RAM watchdog & container resource limit check",
        ),
    },
]


def _normalize_repo_path(path_str):
    return str(path_str).replace("\\", "/").lstrip("./").strip()


def evaluate_blast_radius_escalation(modified_files, requested_tier="S"):
    """Evaluate hard escalation rules for database, auth, and infra paths.

    Returns (effective_tier, triggers, required_checks).
    triggers is a list of dicts: {path, category, min_tier}.
    """
    req = str(requested_tier or "S").upper()
    if req not in TIER_RANK:
        req = "S"

    effective_tier = req
    triggers = []
    checks = []
    seen_checks = set()
    seen_triggers = set()

    for raw in modified_files or []:
        norm = _normalize_repo_path(raw)
        if not norm:
            continue
        fname = norm.rsplit("/", 1)[-1]
        for rule in HARD_ESCALATION_RULES:
            matched = (
                any(norm.startswith(p) or f"/{p}" in norm for p in rule.get("prefixes", ()))
                or any(norm == e or norm.endswith(f"/{e}") for e in rule.get("exact", ()))
                or fname in rule.get("filenames", ())
                or any(fname.startswith(pat) for pat in rule.get("patterns", ()))
            )
            if not matched:
                continue
            trig_key = (norm, rule["category"])
            if trig_key not in seen_triggers:
                seen_triggers.add(trig_key)
                triggers.append({
                    "path": norm,
                    "category": rule["category"],
                    "min_tier": rule["min_tier"],
                })
            if TIER_RANK[rule["min_tier"]] > TIER_RANK[effective_tier]:
                effective_tier = rule["min_tier"]
            for chk in rule.get("checks", ()):
                if chk not in seen_checks:
                    seen_checks.add(chk)
                    checks.append(chk)

    return effective_tier, triggers, checks


def _collect_modified_files(workdir=None):
    """Collect unstaged + staged modified file paths from git."""
    target = workdir or get_effective_workdir()
    try:
        res = subprocess.run(["git", "diff", "--name-only"], cwd=str(target), capture_output=True, text=True, check=False)
        res_staged = subprocess.run(["git", "diff", "--cached", "--name-only"], cwd=str(target), capture_output=True, text=True, check=False)
        combined = (res.stdout or "") + "\n" + (res_staged.stdout or "")
        return list(dict.fromkeys(f.strip() for f in combined.splitlines() if f.strip()))
    except Exception:
        return []


def _print_escalation_notice(requested_tier, effective_tier, triggers, required_checks):
    print(f"\n[ESCALATED] Blast-Radius Hard Escalation: Tier {requested_tier} -> Tier {effective_tier}")
    for trig in triggers:
        print(f"   - [{trig['category'].upper()} -> min Tier {trig['min_tier']}] {trig['path']}")
    if required_checks:
        print("   Mandatory Safety Checks:")
        for chk in required_checks:
            print(f"     * {chk}")


NODE_SKILL_MAP = {
    "PHASE_0_INTAKE": {
        "skill": "captain-orchestrator",
        "path": ".agents/skills/captain-orchestrator/SKILL.md",
        "hint": "Align on user intent, clarify requirements via Grill-Me, triage bug vs feature."
    },
    "PHASE_0_POLISH": {
        "skill": "captain-orchestrator",
        "path": ".agents/skills/captain-orchestrator/SKILL.md",
        "hint": "Review polish items and prepare lightweight plan."
    },
    "PHASE_1_RED_GATE": {
        "skill": "repro-scaffolder",
        "path": ".agents/skills/repro-scaffolder/SKILL.md",
        "hint": "Write failing reproduction test using mocks/fixtures before any source edit."
    },
    "PHASE_2_SEQUENCING": {
        "skill": "captain-orchestrator",
        "path": ".agents/skills/captain-orchestrator/SKILL.md",
        "hint": "Sequence module dependencies and establish contract tests."
    },
    "PHASE_2_SURGICAL_FIX": {
        "skill": "domain-router",
        "hint": "Apply minimal surgical fix following domain skill runbooks (UI: bloomberg-terminal-components, DB: timescale-options-analytics, API: fastapi-sse-streaming)."
    },
    "PHASE_3_EXECUTION": {
        "skill": "domain-router",
        "hint": "Implement feature components conforming to domain skill standards (UI: bloomberg-terminal-components, DB: timescale-options-analytics, API: fastapi-sse-streaming)."
    },
    "PHASE_4_AUDIT": {
        "skill": "no-mistakes-reviewer",
        "path": ".agents/skills/no-mistakes-reviewer/SKILL.md",
        "hint": "Review diff against invariants: security, precision, concurrency, repro test."
    },
    "PHASE_5_STAGING": {
        "skill": "synology-nas-guardian (docker)",
        "path": ".agents/skills/docker/SKILL.md",
        "hint": "Verify Docker multi-stage build, container memory <350MB RAM, and staging health on port 8096."
    },
    "PHASE_6_PRODUCTION_GATE": {
        "skill": "architecture-review-agent",
        "path": ".agents/skills/architecture-review-agent/SKILL.md",
        "hint": "Verify enterprise scalability (1,000 DAU) and obtain explicit human authorization."
    }
}


def get_node_bound_skill(node_name, workflow_type=None, task_name=None):
    """Resolve active domain skill, canonical absolute runbook path, and guidance hint for a protocol node."""
    def _abs(rel_path):
        canonical = (FLEET_ROOT / rel_path).resolve()
        return str(canonical).replace("\\", "/")

    if not node_name:
        return "general-engineer", _abs(".agents/skills/"), "Follow workspace invariants."

    if node_name in ["PHASE_2_SURGICAL_FIX", "PHASE_3_EXECUTION"]:
        task_str = str(task_name or "").lower()
        if any(k in task_str for k in ["ui", "front", "css", "html", "style", "table", "card", "view", "component", "screen", "pwa", "dark"]):
            return (
                "bloomberg-terminal-components",
                _abs(".agents/skills/bloomberg-terminal-components/SKILL.md"),
                "Apply dark-theme tokens (#0b0f19), 44px touch targets, zero layout overflow."
            )
        elif any(k in task_str for k in ["db", "sql", "timescale", "hypertable", "query", "oracle", "database", "analytics", "snapshot"]):
            return (
                "timescale-options-analytics",
                _abs(".agents/skills/timescale-options-analytics/SKILL.md"),
                "Single-scan CTEs, hypertable chunk constraints, explicit date casting."
            )
        elif any(k in task_str for k in ["sse", "stream", "fastapi", "api", "endpoint", "route", "gateway", "backend"]):
            return (
                "fastapi-sse-streaming",
                _abs(".agents/skills/fastapi-sse-streaming/SKILL.md"),
                "FastAPI StreamingResponse, getReader() SSE client loop, keep-alive ping."
            )
        else:
            return (
                "domain-router (bloomberg-ui | timescale-opt | fastapi-sse)",
                _abs(".agents/skills/"),
                "Follow domain runbook: UI (bloomberg-terminal-components), DB (timescale-options-analytics), or Streaming (fastapi-sse-streaming)."
            )

    meta = NODE_SKILL_MAP.get(node_name)
    if meta:
        rel = meta.get("path", ".agents/skills/")
        return meta.get("skill", "general-engineer"), _abs(rel), meta.get("hint", "")
    return "general-engineer", _abs(".agents/skills/"), "Adhere to repository invariants."


def cmd_list(args):
    """List all active parallel protocol states (plus legacy .protocol_state.json if present)."""
    entries = []
    if STATE_FILE.exists():
        try:
            data = json.loads(STATE_FILE.read_text(encoding="utf-8"))
            entries.append(("legacy", str(STATE_FILE), data))
        except Exception as e:
            print(f"[WARN] Could not parse legacy state file: {e}", file=sys.stderr)

    if STATES_DIR.exists():
        for p in sorted(STATES_DIR.glob("*.json")):
            try:
                data = json.loads(p.read_text(encoding="utf-8"))
                entries.append((p.stem, str(p), data))
            except Exception as e:
                print(f"[WARN] Could not parse {p.name}: {e}", file=sys.stderr)

    if not entries:
        print("[INFO] No active protocol workflows.")
        return

    print("==================================================================")
    print(f"  ACTIVE PROTOCOL WORKFLOWS ({len(entries)})")
    print("==================================================================")
    for label, path, data in entries:
        guards = data.get("guards", {})
        passed = sum(1 for v in guards.values() if v)
        total = len(guards)
        print(f"  [{label}] {data.get('workflow_id', '?')} | {data.get('workflow_type', '?').upper()} | {data.get('active_node', '?')} | guards {passed}/{total} | {data.get('task_name', '')}")
    print("==================================================================")


def _invoke_task_manager(tm_args):
    """Best-effort/guarded call into scripts/task_manager.py when a ticket ID is active."""
    if os.environ.get("PROTOCOL_TEST_MODE") or os.environ.get("PROTOCOL_SKIP_TASK_MANAGER"):
        return 0, "", ""
    tm_script = FLEET_ROOT / "scripts" / "task_manager.py"
    if not tm_script.exists():
        return 0, "", ""
    res = subprocess.run(
        [sys.executable, str(tm_script), *tm_args],
        cwd=str(FLEET_ROOT),
        capture_output=True,
        text=True,
        check=False,
    )
    return res.returncode, res.stdout or "", res.stderr or ""


def _is_ticket_id(task_id):
    import re
    return bool(task_id and re.match(r"^(FEAT|ENH|BUG)-[A-Z0-9-]+$", str(task_id).strip(), re.IGNORECASE))


def cmd_start(args):
    workflow_type = args.type
    name = args.name or "unnamed-task"
    task_id, wt_path = _detect_worktree_context()

    current = get_current_state()
    # Auto-intercept if active feature workflow is sitting at Staging or Prod Gate
    if current and current.get("active_node") in ["PHASE_5_STAGING", "PHASE_6_PRODUCTION_GATE"] and not current.get("parent_workflow") and workflow_type == "bug":
        print(f"[INFO] Active workflow '{current.get('task_name')}' detected at {current.get('active_node')}.")
        print("       Automatically intercepting as a Nested Staging Defect sub-workflow...")
        cmd_staging_bug(args)
        return

    # Auto-claim ticket in task_manager.py when --task matches a ticket ID
    if _is_ticket_id(task_id):
        claim_cmd = ["claim", "--id", task_id, "--branch", f"{'fix' if workflow_type == 'bug' else 'feat'}/{task_id}"]
        if getattr(args, "force", False):
            claim_cmd.append("--force")
        rc, out, err = _invoke_task_manager(claim_cmd)
        if rc != 0:
            # Allow re-running start on an already claimed task only if explicitly forced
            print(f"[STOP] [TASK CLAIM BLOCKED] {out.strip() or err.strip()}", file=sys.stderr)
            sys.exit(1)

    if workflow_type == "bug":
        active_node = "PHASE_0_INTAKE"
    elif workflow_type == "feature":
        active_node = "PHASE_0_INTAKE"
    else:
        active_node = "PHASE_0_POLISH"

    state = {
        "schema_version": "1.2.0",
        "workflow_id": f"WF-{datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S')}",
        "task_id": task_id,
        "worktree_path": str(wt_path) if wt_path else None,
        "workflow_type": workflow_type,
        "task_name": name,
        "active_node": active_node,
        "reproduction_test": None,
        "parent_workflow": None,
        "guards": {
            "plan_approved": False,
            "red_state_verified": False,
            "green_state_verified": False,
            "adversarial_audit_passed": False,
            "staging_verified": False,
            "production_authorized": False
        },
        "audit_trail": []
    }
    append_audit(state, "WORKFLOW_INITIALIZED", f"Started {workflow_type} workflow: {name}")
    save_state(state)
    print(f"[OK] Protocol State Graph Initialized:")
    print(f"   ID:     {state['workflow_id']}")
    if task_id:
        print(f"   TaskID: {task_id}")
    print(f"   State:  {get_state_file()}")
    print(f"   Type:   {state['workflow_type'].upper()}")
    print(f"   Task:   {state['task_name']}")
    print(f"   Node:   {state['active_node']}")
    skill_name, skill_path, skill_hint = get_node_bound_skill(state['active_node'], state['workflow_type'], state['task_name'])
    print(f"   [ACTIVE SKILL] {skill_name} ({skill_path}): {skill_hint}")


def cmd_staging_bug(args):
    name = args.name or "staging-defect"
    current = get_current_state()
    if not current:
        print("[ERROR] No active workflow. 'staging-bug' requires an active workflow deployed to staging.", file=sys.stderr)
        sys.exit(1)

    if current.get("parent_workflow"):
        print(f"[ERROR] Already in a nested staging defect workflow: '{current.get('task_name')}'. Resolve it first.", file=sys.stderr)
        sys.exit(1)

    valid_nodes = ["PHASE_5_STAGING", "PHASE_6_PRODUCTION_GATE"]
    if current.get("active_node") not in valid_nodes:
        print(f"[ERROR] 'staging-bug' can only be initialized from Staging/Production Gate ({', '.join(valid_nodes)}). Current node: {current.get('active_node')}", file=sys.stderr)
        sys.exit(1)

    # Snapshot parent workflow
    parent_snapshot = dict(current)

    defect_state = {
        "schema_version": "1.1.0",
        "workflow_id": f"DEFECT-{datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S')}",
        "workflow_type": "bug",
        "task_name": name,
        "active_node": "PHASE_1_RED_GATE",
        "reproduction_test": None,
        "parent_workflow": parent_snapshot,
        "guards": {
            "plan_approved": True,
            "red_state_verified": False,
            "green_state_verified": False,
            "adversarial_audit_passed": False,
            "staging_verified": False,
            "production_authorized": False
        },
        "audit_trail": [
            {
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "event": "STAGING_DEFECT_SPAWNED",
                "node": "PHASE_1_RED_GATE",
                "details": f"Spawned staging defect '{name}' intercepting parent workflow '{parent_snapshot.get('task_name')}' ({parent_snapshot.get('workflow_id')})"
            }
        ]
    }
    save_state(defect_state)
    print("==================================================================")
    print("  [INTERCEPT] STAGING DEFECT SUB-WORKFLOW INITIALIZED")
    print("==================================================================")
    print(f"   Defect ID:       {defect_state['workflow_id']}")
    print(f"   Defect Task:     {defect_state['task_name']}")
    print("   Active Node:     PHASE_1_RED_GATE (TDD Invariant Active)")
    skill_name, skill_path, skill_hint = get_node_bound_skill(defect_state['active_node'], defect_state['workflow_type'], defect_state['task_name'])
    print(f"   [ACTIVE SKILL]   {skill_name} ({skill_path}): {skill_hint}")
    print(f"   Parent Workflow: {parent_snapshot.get('task_name')} (SUSPENDED at {parent_snapshot.get('active_node')})")
    print("   Next Action:     Write reproduction test and run: python scripts/protocol_graph.py red --test <path>")
    print("==================================================================")


def cmd_reviewer_dealbreaker(args):
    name = args.name or "reviewer-dealbreaker"
    reviewer = getattr(args, "reviewer", "architect") or "architect"
    current = get_current_state()
    if not current:
        print("[ERROR] No active workflow. 'reviewer-dealbreaker' requires an active workflow.", file=sys.stderr)
        sys.exit(1)

    if current.get("parent_workflow"):
        print(f"[ERROR] Already in a nested defect workflow: '{current.get('task_name')}'. Resolve it first.", file=sys.stderr)
        sys.exit(1)

    parent_snapshot = dict(current)

    defect_state = {
        "schema_version": "1.1.0",
        "workflow_id": f"DEALBREAKER-{datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S')}",
        "workflow_type": "bug",
        "task_name": f"[{reviewer.upper()}] {name}",
        "active_node": "PHASE_1_RED_GATE",
        "reproduction_test": None,
        "parent_workflow": parent_snapshot,
        "guards": {
            "plan_approved": True,
            "red_state_verified": False,
            "green_state_verified": False,
            "adversarial_audit_passed": False,
            "staging_verified": False,
            "production_authorized": False
        },
        "audit_trail": [
            {
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "event": "REVIEWER_DEALBREAKER_INTERCEPT",
                "node": "PHASE_1_RED_GATE",
                "details": f"Reviewer '{reviewer}' raised dealbreaker '{name}' intercepting parent workflow '{parent_snapshot.get('task_name')}' ({parent_snapshot.get('workflow_id')})"
            }
        ]
    }
    save_state(defect_state)
    print("==================================================================")
    print("  [INTERCEPT] REVIEWER DEALBREAKER SUB-WORKFLOW INITIALIZED")
    print("==================================================================")
    print(f"   Dealbreaker ID:  {defect_state['workflow_id']}")
    print(f"   Reviewer:        {reviewer.upper()}")
    print(f"   Task:            {defect_state['task_name']}")
    print("   Active Node:     PHASE_1_RED_GATE (Bug Remediation Protocol Active)")
    skill_name, skill_path, skill_hint = get_node_bound_skill(defect_state['active_node'], defect_state['workflow_type'], defect_state['task_name'])
    print(f"   [ACTIVE SKILL]   {skill_name} ({skill_path}): {skill_hint}")
    print(f"   Parent Workflow: {parent_snapshot.get('task_name')} (SUSPENDED at {parent_snapshot.get('active_node')})")
    print("   Next Action:     Write reproduction test and run: python scripts/protocol_graph.py red --test <path>")
    print("==================================================================")


def cmd_resolve_defect(args):
    state = get_current_state()
    if not state or not state.get("parent_workflow"):
        print("[ERROR] No active nested defect to resolve.", file=sys.stderr)
        sys.exit(1)

    parent = state["parent_workflow"]
    defect_name = state.get("task_name")
    defect_id = state.get("workflow_id")

    if not state["guards"].get("red_state_verified") or not state["guards"].get("green_state_verified"):
        print("[ERROR] Cannot resolve defect without verified RED and GREEN gates.", file=sys.stderr)
        sys.exit(1)
    if not state["guards"].get("adversarial_audit_passed"):
        print("[ERROR] Cannot resolve defect without passing adversarial audit.", file=sys.stderr)
        sys.exit(1)

    parent_state = dict(parent)
    if parent_state.get("active_node") in ["PHASE_5_STAGING", "PHASE_6_PRODUCTION_GATE"]:
        parent_state["active_node"] = "PHASE_5_STAGING"
        parent_state["guards"]["staging_verified"] = False
    append_audit(parent_state, "DEFECT_RESOLVED", f"Defect '{defect_name}' ({defect_id}) verified and resolved. Parent workflow resumed.")
    save_state(parent_state)

    print("==================================================================")
    print("  [RESOLVED] DEFECT COMPLETED & VERIFIED")
    print("==================================================================")
    print(f"   Defect '{defect_name}' has been successfully verified.")
    print(f"   Parent workflow '{parent_state.get('task_name')}' resumed at: {parent_state.get('active_node')}.")
    skill_name, skill_path, skill_hint = get_node_bound_skill(parent_state['active_node'], parent_state['workflow_type'], parent_state['task_name'])
    print(f"   [ACTIVE SKILL]   {skill_name} ({skill_path}): {skill_hint}")
    print("==================================================================")


def cmd_cancel_bug(args):
    state = get_current_state()
    if not state or not state.get("parent_workflow"):
        print("[ERROR] No active nested staging defect to cancel.", file=sys.stderr)
        sys.exit(1)
    parent = state["parent_workflow"]
    append_audit(parent, "STAGING_DEFECT_CANCELLED", f"Child defect '{state.get('task_name')}' was cancelled.")
    save_state(parent)
    print(f"[OK] Staging defect cancelled. Parent workflow '{parent.get('task_name')}' restored.")


def cmd_status(args):
    state = get_current_state()
    if not state:
        print("[INFO] No active protocol workflow. Run 'python scripts/protocol_graph.py start --help'.")
        return

    parent = state.get("parent_workflow")
    skill_name, skill_path, skill_hint = get_node_bound_skill(state.get("active_node"), state.get("workflow_type"), state.get("task_name"))
    print("==================================================================")
    if parent:
        print("  QUANT PROTOCOL STATE GRAPH: NESTED STAGING DEFECT")
        print(f"  Defect ID:       {state['workflow_id']}")
        print(f"  Defect Task:     {state.get('task_name', '')}")
        print(f"  Active Node:     {state.get('active_node', '')}")
        print(f"  Bound Skill:     {skill_name} ({skill_path})")
        print(f"  Skill Directive: {skill_hint}")
        print(f"  Reproduction:    {state.get('reproduction_test') or '[None Registered]'}")
        print(f"  Parent Workflow: {parent.get('task_name')} ({parent.get('workflow_id')})")
        print(f"  Parent Status:   SUSPENDED at {parent.get('active_node')}")
    else:
        print(f"  QUANT PROTOCOL STATE GRAPH DASHBOARD ({state['workflow_id']})")
        print(f"Workflow Type:    {state.get('workflow_type', '').upper()}")
        print(f"Execution Tier:   {state.get('execution_tier', 'S')}")
        print(f"Task Name:        {state.get('task_name', '')}")
        print(f"Active Node:      {state.get('active_node', '')}")
        print(f"Bound Skill:      {skill_name} ({skill_path})")
        print(f"Skill Directive:  {skill_hint}")
        print(f"Reproduction Test:{state.get('reproduction_test') or '[None Registered]'}")
    print("------------------------------------------------------------------")
    print("Guards & Checkpoints:")
    for k, v in state.get("guards", {}).items():
        status_icon = "[PASS]" if v else "[WAIT]"
        print(f"  {status_icon} {k:<40}: {v}")

    print("\nAudit Trail:")
    for entry in state.get("audit_trail", [])[-5:]:
        print(f"  • [{entry['timestamp'][:19]}] {entry['event']:<25} ({entry.get('node', '')}) - {entry.get('details', '')}")
    print("==================================================================")


def cmd_plan_approve(args):
    state = get_current_state()
    if not state:
        print("[ERROR] No active workflow to approve.", file=sys.stderr)
        sys.exit(1)

    task_id = state.get("task_id")
    override_purpose = getattr(args, "override_purpose", False)
    if state.get("workflow_type") == "feature" and _is_ticket_id(task_id):
        if override_purpose:
            append_audit(state, "PURPOSE_GATE_OVERRIDDEN", f"Director explicitly bypassed Purpose Gate for {task_id}")
        else:
            rc, out, err = _invoke_task_manager(["check-purpose", "--id", task_id])
            if rc != 0:
                print(f"[STOP] [PURPOSE GATE BLOCKED] {out.strip() or err.strip()}", file=sys.stderr)
                print("   Pass --override-purpose to explicitly bypass if you disagree with the verdict.", file=sys.stderr)
                sys.exit(1)

    tier = getattr(args, "tier", None) or "S"
    tier = tier.upper()
    candidate_files = list(getattr(args, "files", None) or [])
    env_diff = os.environ.get("PROTOCOL_TEST_AUDIT_DIFF")
    if env_diff is not None:
        candidate_files.extend(f.strip() for f in env_diff.splitlines() if f.strip())
    elif not candidate_files:
        candidate_files.extend(_collect_modified_files())

    effective_tier, triggers, required_checks = evaluate_blast_radius_escalation(candidate_files, tier)
    state["execution_tier"] = effective_tier
    if required_checks:
        state["required_safety_checks"] = required_checks
    state["guards"]["plan_approved"] = True
    if state["workflow_type"] == "bug":
        state["active_node"] = "PHASE_1_RED_GATE"
    elif state["workflow_type"] == "feature":
        state["active_node"] = "PHASE_2_SEQUENCING"

    if effective_tier != tier:
        append_audit(
            state,
            "BLAST_RADIUS_ESCALATED",
            f"Auto-escalated Tier {tier} -> {effective_tier} ({', '.join(t['path'] for t in triggers)})",
        )
        _print_escalation_notice(tier, effective_tier, triggers, required_checks)

    append_audit(state, "PLAN_APPROVED", f"User approved plan under Execution Tier {effective_tier}")
    save_state(state)
    print(f"[OK] Plan Approved (Execution Tier: {effective_tier}). Graph advanced to node: {state['active_node']}.")
    skill_name, skill_path, skill_hint = get_node_bound_skill(state['active_node'], state['workflow_type'], state['task_name'])
    print(f"   [ACTIVE SKILL] {skill_name} ({skill_path}): {skill_hint}")


def _run_test_file(test_path):
    workdir = get_effective_workdir()
    resolved = workdir / test_path if not os.path.isabs(test_path) else Path(test_path)
    if not resolved.exists():
        print(f"[ERROR] Test file not found: {resolved}", file=sys.stderr)
        sys.exit(1)

    # Choose runner (prefer worktree venv if present, fallback to main WORKSPACE_ROOT venv, then sys.executable)
    if str(test_path).endswith(".py"):
        venv_candidates = [
            workdir / "gateway" / ".venv" / "Scripts" / "python.exe",
            workdir / "gateway" / ".venv" / "bin" / "python",
            WORKSPACE_ROOT / "gateway" / ".venv" / "Scripts" / "python.exe",
            WORKSPACE_ROOT / "gateway" / ".venv" / "bin" / "python",
        ]
        py_bin = next((str(p) for p in venv_candidates if p.exists()), sys.executable)
        cmd = [py_bin, "-m", "pytest", str(resolved), "-v"]
    elif str(test_path).endswith(".js"):
        cmd = ["node", str(resolved)]
    else:
        print(f"[ERROR] Unsupported test file format: {test_path}", file=sys.stderr)
        sys.exit(1)

    print(f"[RUN] (cwd={workdir}) Executing: {' '.join(cmd)}")
    res = subprocess.run(cmd, cwd=str(workdir), capture_output=True, text=True)
    return res.returncode, res.stdout, res.stderr


def cmd_red(args):
    state = get_current_state()
    if not state:
        print("[ERROR] No active workflow. Run 'start' first.", file=sys.stderr)
        sys.exit(1)

    test_path = args.test
    rc, stdout, stderr = _run_test_file(test_path)

    if rc != 0:
        print(f"\n[OK] RED GATE PASSED: Reproduction test failed as expected (exit code {rc}).")
        print(f"   Failure verified & captured.")
        state["reproduction_test"] = str(test_path)
        state["guards"]["red_state_verified"] = True
        state["guards"]["green_state_verified"] = False
        state["active_node"] = "PHASE_2_SURGICAL_FIX"
        append_audit(state, "RED_STATE_VERIFIED", f"Test {test_path} failed with exit code {rc}")
        save_state(state)
        print(f"   Graph advanced to node: PHASE_2_SURGICAL_FIX.")
        print(f"   Source code modification is now UNLOCKED under strict YAGNI.")
        skill_name, skill_path, skill_hint = get_node_bound_skill(state['active_node'], state['workflow_type'], state['task_name'])
        print(f"   [ACTIVE SKILL] {skill_name} ({skill_path}): {skill_hint}")
    else:
        print(f"\n[FAIL] RED GATE FAILED: Reproduction test unexpectedly PASSED with exit code 0.", file=sys.stderr)
        print("   A valid RED gate requires a verified failure reproducing the bug.", file=sys.stderr)
        sys.exit(1)


def cmd_green(args):
    state = get_current_state()
    if not state:
        print("[ERROR] No active workflow.", file=sys.stderr)
        sys.exit(1)

    test_path = state.get("reproduction_test")
    if not test_path or not state["guards"].get("red_state_verified"):
        print("[ERROR] Cannot verify GREEN: RED state was never proven or no test registered.", file=sys.stderr)
        sys.exit(1)

    rc, stdout, stderr = _run_test_file(test_path)

    if rc == 0:
        print(f"\n[OK] GREEN GATE PASSED: Reproduction test now passes (exit code 0).")
        print(f"   Bug resolution verified symmetrically.")
        state["guards"]["green_state_verified"] = True
        state["active_node"] = "PHASE_4_AUDIT"
        append_audit(state, "GREEN_STATE_VERIFIED", f"Test {test_path} passed with exit code 0")
        save_state(state)
        print(f"   Graph advanced to node: PHASE_4_AUDIT.")
        skill_name, skill_path, skill_hint = get_node_bound_skill(state['active_node'], state['workflow_type'], state['task_name'])
        print(f"   [ACTIVE SKILL] {skill_name} ({skill_path}): {skill_hint}")
    else:
        print(f"\n[FAIL] GREEN GATE FAILED: Reproduction test is still failing (exit code {rc}).", file=sys.stderr)
        sys.exit(1)


def cmd_audit(args):
    state = get_current_state()
    if not state:
        print("[ERROR] No active workflow.", file=sys.stderr)
        sys.exit(1)

    if os.environ.get("PROTOCOL_TEST_AUDIT_DIFF") is not None:
        all_diff = os.environ.get("PROTOCOL_TEST_AUDIT_DIFF")
        modified_files = [f.strip() for f in all_diff.splitlines() if f.strip()]
    else:
        try:
            workdir = get_effective_workdir()
            res = subprocess.run(["git", "diff", "--name-only"], cwd=str(workdir), capture_output=True, text=True)
            res_staged = subprocess.run(["git", "diff", "--cached", "--name-only"], cwd=str(workdir), capture_output=True, text=True)
            all_diff = (res.stdout or "") + "\n" + (res_staged.stdout or "")
            modified_files = [f.strip() for f in (res.stdout or "").splitlines() if f.strip()]

            # Also check diff in the repo containing the reproduction test if outside workdir
            repro_test = state.get("reproduction_test")
            if repro_test:
                repro_path = Path(repro_test)
                # Find enclosing git repo for repro_test
                curr = repro_path.parent
                repro_repo = None
                while curr != curr.parent:
                    if (curr / ".git").exists():
                        repro_repo = curr
                        break
                    curr = curr.parent
                if repro_repo and repro_repo != workdir:
                    r_diff = subprocess.run(["git", "diff", "--name-only"], cwd=str(repro_repo), capture_output=True, text=True)
                    r_staged = subprocess.run(["git", "diff", "--cached", "--name-only"], cwd=str(repro_repo), capture_output=True, text=True)
                    r_all = (r_diff.stdout or "") + "\n" + (r_staged.stdout or "")
                    all_diff += "\n" + r_all
                    modified_files.extend([f.strip() for f in (r_diff.stdout or "").splitlines() if f.strip()])
        except Exception:
            all_diff = ""
            modified_files = []

    print(f"[AUDIT] Checking {len(modified_files)} modified files...")
    if state["workflow_type"] == "bug":
        repro_test = state.get("reproduction_test")
        if repro_test:
            repro_name = Path(repro_test).name
            if repro_name not in all_diff:
                print(f"[ERROR] AUDIT FAILED: Reproduction test ({repro_test}) is not present in diff.", file=sys.stderr)
                sys.exit(1)

    # Non-blocking system-map drift reminder during develop2 audit (hard gate enforced at promote-prod)
    if os.environ.get("PROTOCOL_TEST_AUDIT_DIFF") is None:
        smap_script = FLEET_ROOT / "scripts" / "system_map.py"
        if smap_script.exists():
            subprocess.run([sys.executable, str(smap_script), "check", "--warn-only"], cwd=str(smap_script.parent.parent))

    # Re-evaluate Blast-Radius Hard Escalation Triggers on actual diff
    current_tier = state.get("execution_tier", "S").upper()
    effective_tier, triggers, required_checks = evaluate_blast_radius_escalation(modified_files, current_tier)
    if required_checks:
        state["required_safety_checks"] = required_checks
    if effective_tier != current_tier:
        state["execution_tier"] = effective_tier
        append_audit(
            state,
            "BLAST_RADIUS_ESCALATED",
            f"Audit auto-escalated Tier {current_tier} -> {effective_tier} ({', '.join(t['path'] for t in triggers)})",
        )
        _print_escalation_notice(current_tier, effective_tier, triggers, required_checks)

    state["guards"]["adversarial_audit_passed"] = True
    state["active_node"] = "PHASE_5_STAGING"
    append_audit(state, "AUDIT_APPROVED", f"Diff approved: {len(modified_files)} files modified")
    save_state(state)
    print("[OK] Adversarial Audit Passed. Ready for Staging deployment.")
    skill_name, skill_path, skill_hint = get_node_bound_skill(state['active_node'], state['workflow_type'], state['task_name'])
    print(f"   [ACTIVE SKILL] {skill_name} ({skill_path}): {skill_hint}")


def cmd_staging_verify(args):
    state = get_current_state()
    if not state:
        print("[ERROR] No active workflow.", file=sys.stderr)
        sys.exit(1)

    # Check if this is a nested staging defect workflow
    if state.get("parent_workflow"):
        parent = state["parent_workflow"]
        defect_name = state.get("task_name")
        defect_id = state.get("workflow_id")

        if not state["guards"].get("red_state_verified") or not state["guards"].get("green_state_verified"):
            print("[ERROR] Cannot verify defect on staging without verified RED and GREEN gates.", file=sys.stderr)
            sys.exit(1)
        if not state["guards"].get("adversarial_audit_passed"):
            print("[ERROR] Cannot verify defect on staging without passing adversarial audit.", file=sys.stderr)
            sys.exit(1)

        parent_state = dict(parent)
        parent_state["active_node"] = "PHASE_5_STAGING"
        parent_state["guards"]["staging_verified"] = False  # Must re-verify staging for parent feature
        append_audit(parent_state, "STAGING_DEFECT_RESOLVED", f"Defect '{defect_name}' ({defect_id}) verified on staging. Parent workflow resumed.")
        save_state(parent_state)

        print("==================================================================")
        print("  [RESOLVED] STAGING DEFECT COMPLETED & VERIFIED")
        print("==================================================================")
        print(f"   Defect '{defect_name}' has been successfully verified on staging.")
        print(f"   Parent workflow '{parent_state.get('task_name')}' resumed at: PHASE_5_STAGING.")
        parent_skill, parent_path, parent_hint = get_node_bound_skill(parent_state['active_node'], parent_state['workflow_type'], parent_state['task_name'])
        print(f"   [ACTIVE SKILL]   {parent_skill} ({parent_path}): {parent_hint}")
        print("   Run 'python scripts/protocol_graph.py staging-verify' when full parent staging acceptance is confirmed.")
        print("==================================================================")
        return

    # Multi-Repo Fleet CI Verification Gate (skipped during automated pytest unit tests)
    if not os.environ.get("PYTEST_CURRENT_TEST") and not os.environ.get("PROTOCOL_TEST_MODE"):
        print("\n🔍 [Protocol Gate] Auditing Multi-Repo Fleet CI on 'develop2'...")
        verify_script = WORKSPACE_ROOT / "scripts" / "verify_fleet.py"
        if verify_script.exists():
            cmd = [sys.executable, str(verify_script), "--branch", "develop2"]
            env = os.environ.copy()
            env["PYTHONIOENCODING"] = "utf-8"
            res = subprocess.run(cmd, cwd=str(WORKSPACE_ROOT), env=env)
            if res.returncode != 0:
                print("\n[STOP] [STAGING BLOCKED BY FLEET CI GATE]", file=sys.stderr)
                print("   One or more repositories failed or are incomplete in GitHub Actions.", file=sys.stderr)
                print("   All CI builds must be 100% green before staging can be verified.", file=sys.stderr)
                sys.exit(1)

    state["guards"]["staging_verified"] = True
    state["active_node"] = "PHASE_6_PRODUCTION_GATE"
    append_audit(state, "STAGING_VERIFIED", "Staging in-situ health and Fleet CI confirmed on develop2")
    save_state(state)
    print("[OK] Staging & Fleet CI Verified. Graph advanced to: PHASE_6_PRODUCTION_GATE.")
    skill_name, skill_path, skill_hint = get_node_bound_skill(state['active_node'], state['workflow_type'], state['task_name'])
    print(f"   [ACTIVE SKILL] {skill_name} ({skill_path}): {skill_hint}")
    print("[LOCK] Production push to master is locked awaiting explicit human command.")


def cmd_fleet_verify(args):
    """Executes multi-repo fleet verification via CLI."""
    verify_script = WORKSPACE_ROOT / "scripts" / "verify_fleet.py"
    if not verify_script.exists():
        print(f"[ERROR] verify_fleet.py not found at {verify_script}", file=sys.stderr)
        sys.exit(1)
    cmd = [sys.executable, str(verify_script), "--branch", args.branch]
    if getattr(args, "wait", False):
        cmd.append("--wait")
    if getattr(args, "timeout", None):
        cmd.extend(["--timeout", str(args.timeout)])
    res = subprocess.run(cmd, cwd=str(WORKSPACE_ROOT))
    sys.exit(res.returncode)


def cmd_prod_authorize(args):
    state = get_current_state()
    if not state:
        print("[ERROR] No active workflow.", file=sys.stderr)
        sys.exit(1)

    if state.get("parent_workflow"):
        print(f"\n[STOP] [PROD BLOCKED] Cannot authorize production while nested staging defect '{state.get('task_name')}' is active.", file=sys.stderr)
        print("   The defect must be resolved and verified on staging before parent feature can be promoted.", file=sys.stderr)
        sys.exit(1)

    if not state["guards"].get("staging_verified"):
        print("\n[STOP] [PROD BLOCKED] Staging verification not completed.", file=sys.stderr)
        print("   Run: python scripts/protocol_graph.py staging-verify", file=sys.stderr)
        sys.exit(1)

    state["guards"]["production_authorized"] = True
    append_audit(state, "PROD_AUTHORIZED", "Human authorized promotion to production")
    save_state(state)
    print("[OK] Production Promotion Authorized by Engineering Director.")
    print("   To execute automated topological promotion, run:")
    print("     python scripts/protocol_graph.py promote-prod")


def cmd_promote_prod(args):
    state = get_current_state()
    if not state:
        print("[ERROR] No active workflow.", file=sys.stderr)
        sys.exit(1)

    if not state["guards"].get("production_authorized"):
        print("\n[STOP] [PROMOTION BLOCKED BY RULE 3]", file=sys.stderr)
        print("   Production promotion requires explicit human authorization.", file=sys.stderr)
        print("   Run: python scripts/protocol_graph.py prod-authorize", file=sys.stderr)
        sys.exit(1)

    # Hard drift gate: guarantee quant-architecture/system-map.yaml & generated docs match code before master push
    smap_script = FLEET_ROOT / "scripts" / "system_map.py"
    if smap_script.exists() and not os.environ.get("PROTOCOL_SKIP_SYSTEM_MAP"):
        print("🗺️  [SYSTEM-MAP GATE] Verifying living architecture map against codebase...")
        smap_res = subprocess.run([sys.executable, str(smap_script), "check"], cwd=str(smap_script.parent.parent))
        if smap_res.returncode != 0:
            print("\n[STOP] [PROMOTION BLOCKED BY SYSTEM-MAP DRIFT GATE]", file=sys.stderr)
            print("   Update quant-architecture/system-map.yaml and run: python scripts/system_map.py generate", file=sys.stderr)
            sys.exit(1)

    # 0. Automate version & build bump on quant-pwa prior to production merge
    quant_pwa_root = WORKSPACE_ROOT
    bump_script = quant_pwa_root / "scripts" / "bump_version.py"
    if bump_script.exists():
        print("🏷️  [AUTO-BUMP] Executing version & daily build incrementation for quant-pwa...")
        bump_res = subprocess.run([sys.executable, str(bump_script)], cwd=str(quant_pwa_root), capture_output=True, text=True)
        if bump_res.returncode == 0:
            print(f"   {bump_res.stdout.strip()}")
            subprocess.run(["git", "add", "version.json", "gateway/app/config.py", "frontend/src/components/settings_modal.js", "frontend/sw.js", "frontend/index.html"], cwd=str(quant_pwa_root))
            subprocess.run(["git", "commit", "-m", "chore(release): auto-increment version and build number"], cwd=str(quant_pwa_root))
            # Suppress redundant staging push during production promotion (push_fleet deploys directly to master)
            # subprocess.run(["git", "push", "origin", "develop2"], cwd=str(quant_pwa_root))
        else:
            print(f"   [WARN] Auto-bump failed: {bump_res.stderr}", file=sys.stderr)

    # Merge develop2 into master across active repos (loaded from system-map.yaml SSOT + quant-architecture)
    repos_to_sync = [
        "common-lib",
        "market-confluence-pipeline",
        "gexdex-snapshot-pipeline",
        "quant-level-pipeline",
        "unusual-option-flow-pipeline",
        "ibkr-historical-data-pipeline",
        "economic-events-pipeline",
        "quant-pwa",
    ]
    try:
        smap_dir = str(FLEET_ROOT / "scripts")
        if smap_dir not in sys.path:
            sys.path.insert(0, smap_dir)
        from system_map import load_fleet_config
        cfg = load_fleet_config(FLEET_ROOT)
        ssot_repos = list(cfg.get("tier_1", [])) + list(cfg.get("tier_2", [])) + list(cfg.get("tier_3", []))
        if ssot_repos:
            repos_to_sync = ssot_repos
    except Exception:
        pass
    if "quant-architecture" not in repos_to_sync:
        repos_to_sync.append("quant-architecture")
    for r in repos_to_sync:
        if (WORKSPACE_ROOT / r).is_dir():
            rpaths = [WORKSPACE_ROOT / r]
        elif (FLEET_ROOT / r).is_dir():
            rpaths = [FLEET_ROOT / r]
            if WORKSPACE_ROOT.name == r and WORKSPACE_ROOT != rpaths[0]:
                rpaths.append(WORKSPACE_ROOT)
        elif WORKSPACE_ROOT.name == r:
            rpaths = [WORKSPACE_ROOT]
        else:
            continue
        for rpath in rpaths:
            print(f"🔀 Merging develop2 into master for [{r}] at {rpath}...")
            res_cur = subprocess.run(["git", "rev-parse", "--abbrev-ref", "HEAD"], cwd=rpath, capture_output=True, text=True)
            cur_br = res_cur.stdout.strip()
            
            cmds = [
                ["git", "checkout", "master"],
                ["git", "pull", "origin", "master"],
                ["git", "merge", "develop2", "--no-edit"],
                ["git", "checkout", cur_br]
            ]
            for c in cmds:
                res = subprocess.run(c, cwd=rpath, capture_output=True, text=True)
                if res.returncode != 0:
                    print(f"❌ Git step failed for {r} ({' '.join(c)}):\n{res.stderr}", file=sys.stderr)
                    sys.exit(1)
            print(f"✅ [{r}] master merged cleanly with develop2 at {rpath}.")

    push_script = WORKSPACE_ROOT / "scripts" / "push_fleet.py"
    if not push_script.exists():
        print(f"[ERROR] push_fleet.py not found at {push_script}", file=sys.stderr)
        sys.exit(1)

    print("\n🚀 Executing Automated Fleet Promotion to Production (master)...")
    env = os.environ.copy()
    env["QUANT_FLEET_ORCHESTRATED"] = "1"
    cmd = [sys.executable, str(push_script), "--branch", "master", "--timeout", "1800"]
    res = subprocess.run(cmd, cwd=str(WORKSPACE_ROOT), env=env)
    if res.returncode != 0:
        print("\n🛑 [PROD PROMOTION FAILED] Fleet push or CI verification failed on master.", file=sys.stderr)
        sys.exit(res.returncode)

    append_audit(state, "PROD_PROMOTED", "Fleet successfully deployed and verified green on production (master)")
    save_state(state)
    task_id = state.get("task_id")
    if _is_ticket_id(task_id):
        _invoke_task_manager(["complete", "--id", task_id])
    _run_workspace_sync_push("chore(sync): post-prod workspace sync")
    print("\n🎉 PRODUCTION DEPLOYMENT & CI VALIDATION 100% GREEN ACROSS FLEET!")
    print("   To conclude this workflow, run: python scripts/protocol_graph.py reset")


def cmd_check_commit(args):
    """Invoked by .git/hooks/pre-commit to enforce protocol invariants physically."""
    if os.environ.get("PROTOCOL_TEST_STAGED_FILES") is not None:
        staged = [f.strip() for f in os.environ["PROTOCOL_TEST_STAGED_FILES"].splitlines() if f.strip()]
    else:
        try:
            workdir = get_effective_workdir()
            res = subprocess.run(["git", "diff", "--cached", "--name-only"], cwd=str(workdir), capture_output=True, text=True)
            staged = [f.strip() for f in (res.stdout or "").splitlines() if f.strip()]
        except Exception:
            staged = []

    if not staged:
        sys.exit(0)

    # Check if app code is modified
    app_files = [f for f in staged if f.startswith("gateway/app/") or f.startswith("frontend/src/")]
    if not app_files:
        sys.exit(0)

    state = get_current_state()
    if not state:
        print("\n[STOP] ==================================================================", file=sys.stderr)
        print("   [GIT PRE-COMMIT BLOCKED BY PROTOCOL GRAPH]", file=sys.stderr)
        print("   Application source code was modified without an active protocol state.", file=sys.stderr)
        print("   Run: python scripts/protocol_graph.py start --type [bug|feature] --name <task>", file=sys.stderr)
        print("==================================================================\n", file=sys.stderr)
        sys.exit(1)

    wtype = state.get("workflow_type")
    guards = state.get("guards", {})

    if wtype == "bug":
        if not guards.get("red_state_verified"):
            print("\n[STOP] [PRE-COMMIT BLOCKED] RED reproduction gate not verified.", file=sys.stderr)
            print("   Protocol requires a proven failing test before code can be committed.", file=sys.stderr)
            print("   Run: python scripts/protocol_graph.py red --test <test_path>", file=sys.stderr)
            sys.exit(1)
        if not guards.get("green_state_verified"):
            print("\n[STOP] [PRE-COMMIT BLOCKED] GREEN resolution gate not verified.", file=sys.stderr)
            print("   Protocol requires proving that the reproduction test passes.", file=sys.stderr)
            print("   Run: python scripts/protocol_graph.py green", file=sys.stderr)
            sys.exit(1)
        repro_test = state.get("reproduction_test")
        if repro_test:
            repro_name = Path(repro_test).name
            if not any(repro_name in s for s in staged):
                print(f"\n[STOP] [PRE-COMMIT BLOCKED] Reproduction test ({repro_test}) is NOT staged with the fix.", file=sys.stderr)
                print(f"   Stage the reproduction test: git add {repro_test}", file=sys.stderr)
                sys.exit(1)

    elif wtype == "feature":
        if not guards.get("plan_approved"):
            print("\n[STOP] [PRE-COMMIT BLOCKED] Feature implementation plan was not approved.", file=sys.stderr)
            print("   Run: python scripts/protocol_graph.py plan-approve", file=sys.stderr)
            sys.exit(1)

    print("[OK] [Protocol Gate] Pre-commit invariants strictly verified. Commit allowed.")
    sys.exit(0)


def _run_workspace_sync_push(message: str) -> None:
    """Invokes scripts/sync_workspace.py push unless explicitly disabled or in test mode."""
    if os.environ.get("PROTOCOL_SKIP_WORKSPACE_SYNC") or os.environ.get("PROTOCOL_TEST_MODE"):
        return
    sync_script = FLEET_ROOT / "scripts" / "sync_workspace.py"
    if not sync_script.exists():
        return
    print("🔄 [WORKSPACE SYNC] Mirroring root assets & pushing quant-architecture (develop2)...")
    res = subprocess.run(
        [sys.executable, str(sync_script), "push", "--message", message],
        cwd=str(FLEET_ROOT),
    )
    if res.returncode != 0:
        print("[WARN] Workspace sync push returned non-zero status; check sync_workspace.py status.", file=sys.stderr)


def cmd_reset(args):
    target_file = get_state_file()
    if target_file.exists():
        target_file.unlink()
    print(f"[OK] Protocol state graph reset cleanly ({target_file}).")
    if not getattr(args, "no_sync", False):
        _run_workspace_sync_push("chore(sync): post-feature workspace sync")


def main():
    global ACTIVE_TASK_ID, ACTIVE_WORKTREE

    parser = argparse.ArgumentParser(description="Quant System Protocol State Graph Engine")
    parser.add_argument("--task", default=None, help="Isolated task ID (stores state in .protocol_states/<task>.json)")
    parser.add_argument("--worktree", default=None, help="Explicit worktree directory for tests and git checks")
    subparsers = parser.add_subparsers(dest="command")

    p_start = subparsers.add_parser("start")
    p_start.add_argument("--type", choices=["bug", "feature", "polish"], default="bug", help="Workflow type")
    p_start.add_argument("--name", default="unnamed", help="Task name / issue description")
    p_start.add_argument("--force", action="store_true", help="Override active task claim lock when starting")

    p_sbug = subparsers.add_parser("staging-bug", help="Spawn a nested bug remediation workflow from staging")
    p_sbug.add_argument("--name", required=True, help="Defect description / bug name")

    p_rdeal = subparsers.add_parser("reviewer-dealbreaker", help="Spawn a nested bug remediation workflow from reviewer dealbreaker")
    p_rdeal.add_argument("--name", required=True, help="Dealbreaker description / bug name")
    p_rdeal.add_argument("--reviewer", default="architect", help="Reviewer role (e.g. architect, quality, security)")

    subparsers.add_parser("resolve-defect", help="Resolve active nested defect / dealbreaker and resume parent workflow")
    subparsers.add_parser("cancel-bug", help="Cancel active staging defect and resume parent workflow")
    subparsers.add_parser("status")
    subparsers.add_parser("list", help="List all active parallel protocol workflows")
    p_app = subparsers.add_parser("plan-approve")
    p_app.add_argument("--tier", choices=["S", "M", "L", "s", "m", "l"], default="S", help="Execution Tier (S: Solo, M: Domain Crew, L: Full Fleet)")
    p_app.add_argument("--files", nargs="*", default=None, help="Planned modified file paths for blast-radius escalation checks")
    p_app.add_argument("--override-purpose", action="store_true", help="Explicitly bypass Purpose Gate verdict for a feature ticket")

    p_red = subparsers.add_parser("red")
    p_red.add_argument("--test", required=True, help="Path to reproduction test file")

    subparsers.add_parser("green")
    subparsers.add_parser("audit")
    subparsers.add_parser("staging-verify")
    subparsers.add_parser("prod-authorize")
    subparsers.add_parser("promote-prod", help="Topologically merge and deploy fleet to production (master)")

    p_fver = subparsers.add_parser("fleet-verify", help="Verify all multi-repo fleet CI runs")
    p_fver.add_argument("--branch", default="develop2", help="Branch to verify (default: develop2)")
    p_fver.add_argument("--wait", action="store_true", help="Wait and poll until runs finish")
    p_fver.add_argument("--timeout", type=int, default=600, help="Wait timeout in seconds")

    subparsers.add_parser("check-commit")
    p_reset = subparsers.add_parser("reset")
    p_reset.add_argument("--no-sync", action="store_true", help="Skip automatic workspace sync push on reset")

    args = parser.parse_args()
    ACTIVE_TASK_ID = args.task
    ACTIVE_WORKTREE = args.worktree

    if not args.command:
        parser.print_help()
        sys.exit(1)

    dispatch = {
        "start": cmd_start,
        "staging-bug": cmd_staging_bug,
        "reviewer-dealbreaker": cmd_reviewer_dealbreaker,
        "resolve-defect": cmd_resolve_defect,
        "cancel-bug": cmd_cancel_bug,
        "status": cmd_status,
        "list": cmd_list,
        "plan-approve": cmd_plan_approve,
        "red": cmd_red,
        "green": cmd_green,
        "audit": cmd_audit,
        "staging-verify": cmd_staging_verify,
        "prod-authorize": cmd_prod_authorize,
        "promote-prod": cmd_promote_prod,
        "fleet-verify": cmd_fleet_verify,
        "check-commit": cmd_check_commit,
        "reset": cmd_reset
    }
    dispatch[args.command](args)


if __name__ == "__main__":
    main()
