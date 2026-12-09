# ----------------------------------------------------------------------------
#  FILE     scout.py
#  PURPOSE  Breadth research: plan angles, scout them in parallel, merge,
#           verify and render one sourced table.
#  PART OF  retinue
#  CREATED  2026-12-04
# ----------------------------------------------------------------------------
#  WHY      Research questions arrive with no files ("find all robot
#           providers"). A naive fan-out sends every scout the same prompt and
#           they return the same rows, so a planner splits the question first.
#  READ     openspec change scout-swarm (design D1-D8). Pipeline: plan,
#           approve, preview, scout, merge, verify, render. Every step is a
#           file in the run folder, so a stopped run resumes.
#  GOTCHA   Counting, dedupe and the caps are code, never a model. The model
#           calls (planner, scout, repo description) and the page fetch are
#           arguments, so tests run with fakes and no network.
#  GOTCHA   A scout's prompt holds the question and one angle, nothing else.
# ----------------------------------------------------------------------------
"""Run a breadth-research pipeline.

Usage:
    scout.py plan <question> [--org ORG] [--count N]
    scout.py show <run>
    scout.py edit <run> (--drop ID | --add "ID: brief" | --count N)
    scout.py approve <run>
    scout.py preview <run>
    scout.py run <run> --yes
    scout.py render <run> [--format md|csv|xlsx]
"""

import argparse
import csv
import io
import json
import logging
import random
import re
import sys
import threading
import time
import zipfile
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlparse
from xml.sax.saxutils import escape

logger = logging.getLogger("scout")

SCOUT_AGENT = "scout@agents"
# The swarm's credit ledger: Copilot's monthly pool is shared with it.
SWARM_LEDGER = Path.home() / "repo/agents/swarm/ledger.jsonl"
FINDING_KEYS = ("name", "url", "claim", "evidence_url", "angle")
PLAN_FILE = "plan.json"
STATUS_FILE = "status.json"
FINDINGS_DIR = "findings"
TABLE_COLUMNS = ("name", "url", "claim", "evidence", "seen_by", "angles", "status")
SAMPLE_RATIO = 0.2
CREDIT_PROVIDERS = ("copilot",)  # providers that bill credits per scout
RAW_DIR = "raw"
MIN_CLAIM_WORD = 4


class ScoutError(Exception):
    """A run step the operator must fix or confirm."""


class FindingsError(ScoutError):
    """A scout's answer is not valid findings."""


class Throttled(Exception):
    """A provider refused or is rate limited; the scout moves to the next."""


# --[ 1. plan ]---------------------------------------------------------------


def planner_prompt(question: str, cap: int, description: str | None = None) -> str:
    """The prompt that splits a question into disjoint angles."""
    about = description or question
    return (
        "Split this research question into disjoint search angles for "
        f"parallel scouts. Propose at most {cap} angles.\n"
        f"QUESTION: {about}\n"
        "Answer with JSON only: "
        '{"count": N, "angles": [{"id": "short-slug", "brief": "one line", '
        '"not_covered": ["id of each neighbouring angle it must not cover"]}]}'
        "\nEvery angle must name at least one neighbour in not_covered, "
        "and the angles must not overlap."
    )


def _json_object(text: str) -> object:
    """The first JSON array or object in a model's answer.

    Fences, prose and delegate's attribution header (which also starts with
    a bracket) are skipped: each bracket is tried until one decodes.
    """
    decoder = json.JSONDecoder()
    for match in re.finditer(r"[\[{]", text):
        try:
            value, _ = decoder.raw_decode(text[match.start() :])
        except ValueError:
            continue
        if isinstance(value, (dict, list)) and value != []:
            return value
        if value == [] and text[match.start() :].lstrip("[").lstrip().startswith("]"):
            return value
    raise ValueError("no JSON in the answer")


def parse_plan(text: str, question: str, cap: int, org: str | None = None) -> dict:
    """Turn the planner's answer into a stored plan, or raise ScoutError.

    Raises:
        ScoutError: the answer is not JSON, has no angles, repeats an id or
            a brief, leaves an angle with no neighbour named, or names an
            id that is not in the plan.
    """
    try:
        data = _json_object(text)
    except ValueError as exc:
        raise ScoutError(f"planner answer is not JSON ({exc})") from exc
    angles = data.get("angles") if isinstance(data, dict) else None
    if not isinstance(angles, list) or not angles:
        raise ScoutError("planner gave no angles")
    clean = []
    for raw in angles:
        if not isinstance(raw, dict) or not raw.get("id") or not raw.get("brief"):
            raise ScoutError("every angle needs an id and a brief")
        clean.append(
            {
                "id": str(raw["id"]),
                "brief": str(raw["brief"]),
                "not_covered": [str(x) for x in raw.get("not_covered") or []],
            }
        )
    check_disjoint(clean)
    count = int(data.get("count") or len(clean))
    return {
        "question": question,
        "org": org,
        "cap": cap,
        "count": min(count, cap, len(clean)),
        "angles": clean,
        "approved": False,
    }


def check_disjoint(angles: list) -> None:
    """Refuse a split whose angles collide.

    Raises:
        ScoutError: see parse_plan.
    """
    ids = [angle["id"] for angle in angles]
    if len(set(ids)) != len(ids):
        raise ScoutError("two angles share an id")
    briefs = [angle["brief"].strip().casefold() for angle in angles]
    if len(set(briefs)) != len(briefs):
        raise ScoutError("two angles have the same brief")
    for angle in angles:
        others = set(ids) - {angle["id"]}
        if others and not angle["not_covered"]:
            raise ScoutError(
                f"angle {angle['id']} names no neighbour it does not cover"
            )
        unknown = set(angle["not_covered"]) - others
        if unknown:
            raise ScoutError(
                f"angle {angle['id']} excludes unknown angles: {sorted(unknown)}"
            )


def save_plan(run: Path, plan: dict) -> None:
    run.mkdir(parents=True, exist_ok=True)
    (run / PLAN_FILE).write_text(json.dumps(plan, indent=2) + "\n")


def load_plan(run: Path) -> dict:
    try:
        return json.loads((run / PLAN_FILE).read_text())
    except (OSError, ValueError) as exc:
        raise ScoutError(f"no readable plan in {run}") from exc


def require_approved(plan: dict) -> None:
    """Stop a run whose plan the operator has not approved."""
    if not plan.get("approved"):
        raise ScoutError("the plan is not approved; no scout was started")


def approve(run: Path) -> dict:
    plan = load_plan(run)
    plan["approved"] = True
    save_plan(run, plan)
    return plan


def _edited(run: Path, change: Callable[[dict], None]) -> dict:
    """Apply an edit; any edit withdraws the approval, so the plan is re-shown."""
    plan = load_plan(run)
    change(plan)
    check_disjoint(plan["angles"])
    plan["count"] = min(plan["count"], plan["cap"], len(plan["angles"]))
    plan["approved"] = False
    save_plan(run, plan)
    return plan


def drop_angle(run: Path, angle_id: str) -> dict:
    def change(plan: dict) -> None:
        if angle_id not in {a["id"] for a in plan["angles"]}:
            raise ScoutError(f"no angle {angle_id}")
        plan["angles"] = [a for a in plan["angles"] if a["id"] != angle_id]
        for angle in plan["angles"]:
            angle["not_covered"] = [x for x in angle["not_covered"] if x != angle_id]

    return _edited(run, change)


def add_angle(run: Path, angle_id: str, brief: str, not_covered: list) -> dict:
    def change(plan: dict) -> None:
        # No neighbours named: the new angle sits beside every other one.
        skip = list(not_covered) or [a["id"] for a in plan["angles"]]
        plan["angles"].append({"id": angle_id, "brief": brief, "not_covered": skip})
        for other in plan["angles"][:-1]:
            if other["id"] in skip and angle_id not in other["not_covered"]:
                other["not_covered"].append(angle_id)

    return _edited(run, change)


def set_brief(run: Path, angle_id: str, brief: str) -> dict:
    def change(plan: dict) -> None:
        for angle in plan["angles"]:
            if angle["id"] == angle_id:
                angle["brief"] = brief
                return
        raise ScoutError(f"no angle {angle_id}")

    return _edited(run, change)


def set_count(run: Path, count: int) -> dict:
    def change(plan: dict) -> None:
        if count < 1 or count > plan["cap"]:
            raise ScoutError(f"count must be 1 to {plan['cap']}")
        plan["count"] = count

    return _edited(run, change)


def selected_angles(plan: dict) -> list:
    """The angles a run scouts: the first `count` of the plan."""
    return plan["angles"][: plan["count"]]


def show_plan(plan: dict) -> str:
    lines = [
        f"QUESTION: {plan['question']}",
        (
            f"scouts: {plan['count']} of {len(plan['angles'])} angles "
            f"(cap {plan['cap']}); approved: {plan['approved']}"
        ),
    ]
    for number, angle in enumerate(plan["angles"], 1):
        mark = "*" if number <= plan["count"] else " "
        skip = ", ".join(angle["not_covered"]) or "-"
        lines.append(f"{mark} {angle['id']}: {angle['brief']} | not: {skip}")
    return "\n".join(lines)


# --[ 2. scouts: prompt, findings ]-------------------------------------------


def scout_prompt(question: str, angle: dict) -> str:
    """The whole prompt of one scout: the question and its angle."""
    skip = ", ".join(angle["not_covered"]) or "none"
    return (
        f"QUESTION: {question}\n"
        f"YOUR ANGLE ({angle['id']}): {angle['brief']}\n"
        f"Do not cover: {skip}\n"
        "Search and fetch only. Answer with a JSON array and no prose; each "
        'item has "name", "url", "claim", "evidence_url" and "angle" '
        f'(always "{angle["id"]}"). If you find nothing, answer [].'
    )


def refuse_org_content(text: str, org_terms: list) -> None:
    """Refuse a public question that carries an org's own names.

    Raises:
        ScoutError: the text holds one of the terms.
    """
    low = text.casefold()
    for term in org_terms:
        if term and term.casefold() in low:
            raise ScoutError(f"the question holds org content ({term!r}); not sent")


def parse_findings(text: str, angle_id: str) -> list:
    """Validate a scout's answer against the findings schema.

    Raises:
        FindingsError: not a JSON array of objects with the five keys.
    """
    try:
        data = _json_object(text)
    except ValueError as exc:
        raise FindingsError(f"{angle_id}: not JSON ({exc})") from exc
    if isinstance(data, dict) and isinstance(data.get("findings"), list):
        data = data["findings"]
    if not isinstance(data, list):
        raise FindingsError(f"{angle_id}: not a list")
    rows = []
    for item in data:
        if not isinstance(item, dict):
            raise FindingsError(f"{angle_id}: an item is not an object")
        missing = [k for k in FINDING_KEYS if not str(item.get(k) or "").strip()]
        if missing:
            raise FindingsError(f"{angle_id}: item lacks {', '.join(missing)}")
        rows.append({k: str(item[k]).strip() for k in FINDING_KEYS})
    return rows


# --[ 3. routing and parallel run ]-------------------------------------------


@dataclass
class Slot:
    """One provider a scout may run on: its cap and what a scout costs."""

    name: str
    cap: int
    credits: float = 0.0
    priced: bool = True
    available: bool = True
    running: int = field(default=0, compare=False)


@dataclass
class Caps:
    """Hard limits of one run; reaching one stops it and reports."""

    scouts: int = 100
    credits: float = float("inf")


def slots_from_roster(roster: dict, org: str, config: dict, public: bool) -> list:
    """The providers a scout may use, in the org's order, from the roster.

    A provider with a recorded approval for the org must list `public` (or the
    scout's class) among its classes. The subscription is always last.
    """
    listed = (roster.get("org_providers") or {}).get(org) or []
    ordered = [p for p in listed if p != "subscription"]
    if "subscription" in listed:
        ordered.append("subscription")
    slots = []
    for name in ordered:
        approvals = ((roster.get("providers") or {}).get(name) or {}).get("approvals")
        approved = (approvals or {}).get(org)
        if approved and public and "public" not in (approved.get("classes") or []):
            continue
        own = (config.get("providers") or {}).get(name)
        if own is None and config.get("providers"):
            continue  # the scout config lists the providers scouts may use
        own = own or {}
        slots.append(
            Slot(
                name,
                int(own.get("cap", 1)),
                float(own.get("credits", 0)),
                priced="credits" in own,
            )
        )
    if not slots:
        raise ScoutError(f"no provider may serve scouts for {org}")
    return slots


def preview(plan: dict, slots: list, caps: Caps) -> dict:
    """What a run would do: scouts per provider and the estimated credits.

    An estimate: scouts take the first provider with room, so with similar
    speeds each provider's share follows its concurrency cap. The subscription
    share shows when the other providers cannot carry the run alone.
    """
    wanted = min(len(selected_angles(plan)), caps.scouts)
    live = [s for s in slots if s.available]
    split = {slot.name: 0 for slot in slots}
    total_cap = sum(max(s.cap, 1) for s in live)
    shares = []
    for slot in live:
        exact = wanted * max(slot.cap, 1) / total_cap if total_cap else 0
        shares.append([slot.name, int(exact), exact - int(exact)])
    left = wanted - sum(share[1] for share in shares)
    for share in sorted(shares, key=lambda x: -x[2])[:left]:
        share[1] += 1
    for name, count, _ in shares:
        split[name] = count
    credits = sum(split[s.name] * s.credits for s in slots)
    unpriced = [
        s.name
        for s in slots
        if s.name in CREDIT_PROVIDERS and not s.priced and split[s.name]
    ]
    return {
        "scouts": wanted,
        "split": split,
        "credits": credits,
        "unpriced": unpriced,
        "subscription": split.get("subscription", 0),
        "cut": len(selected_angles(plan)) - wanted,
    }


def show_preview(info: dict) -> str:
    split = ", ".join(f"{k} {v}" for k, v in info["split"].items() if v)
    lines = [
        f"scouts: {info['scouts']}",
        f"provider split: {split or 'none'}",
        f"estimated credits: {info['credits']:.1f}",
    ]
    for name in info.get("unpriced", []):
        lines.append(
            f"warning: {name} bills credits but the roster scout block has no "
            f"providers.{name}.credits, so the estimate above leaves it out"
        )
    if info["subscription"]:
        lines.append(
            f"{info['subscription']} scouts would run on the Claude subscription"
        )
    if info["cut"]:
        lines.append(f"{info['cut']} angles are over the scout cap and will not run")
    return "\n".join(lines)


Runner = Callable[[str, str], tuple]  # (provider, prompt) -> (text, credits)


class Scheduler:
    """Hands each scout the first provider with room; waits if all are full."""

    def __init__(self, slots: list):
        self.slots = slots
        self.cond = threading.Condition()

    def acquire(self, skip: set) -> Slot | None:
        with self.cond:
            while True:
                live = [s for s in self.slots if s.available and s.name not in skip]
                if not live:
                    return None
                for slot in live:
                    if slot.running < slot.cap:
                        slot.running += 1
                        return slot
                self.cond.wait()

    def release(self, slot: Slot, down: bool = False) -> None:
        with self.cond:
            slot.running -= 1
            if down:
                slot.available = False
            self.cond.notify_all()


def run_scouts(
    run: Path, plan: dict, slots: list, runner: Runner, caps: Caps | None = None
) -> dict:
    """Scout every selected angle in parallel; return the run's status.

    Each angle's findings (or its failure) go to the run folder as soon as it
    ends, and an angle already done is not run again. A cap stops the run and
    reports what it has.

    Raises:
        ScoutError: the plan is not approved (nothing ran, nothing spent).
    """
    require_approved(plan)
    caps = caps or Caps()
    (run / FINDINGS_DIR).mkdir(parents=True, exist_ok=True)
    status = read_status(run)
    scheduler = Scheduler(slots)
    lock = threading.RLock()
    state = {"credits": status.get("credits", 0.0), "started": 0, "stop": None}

    def one(angle: dict, slot: Slot | None) -> None:
        prompt = scout_prompt(plan["question"], angle)
        skip: set = set()
        while True:
            slot = slot or scheduler.acquire(skip)
            if slot is None:
                record(angle["id"], "failed", None, "no provider available")
                return
            try:
                text, credits = runner(slot.name, prompt)
            except Throttled as exc:
                scheduler.release(slot, down=True)
                skip.add(slot.name)
                logger.info("%s: %s skipped (%s)", angle["id"], slot.name, exc)
                slot = None
                continue
            except Exception as exc:  # noqa: BLE001  # a failed scout is recorded, not fatal
                scheduler.release(slot)
                record(angle["id"], "failed", slot.name, str(exc))
                return
            scheduler.release(slot)
            with lock:
                state["credits"] += credits
            try:
                rows = parse_findings(text, angle["id"])
            except FindingsError as exc:
                kept = keep_raw(run, angle["id"], text)
                record(angle["id"], "failed", slot.name, f"{exc} (raw: {kept})")
                return
            (run / FINDINGS_DIR / f"{angle['id']}.json").write_text(
                json.dumps(rows, indent=2) + "\n"
            )
            record(angle["id"], "done", slot.name, f"{len(rows)} findings")
            return

    def record(angle_id: str, outcome: str, provider, note: str) -> None:
        with lock:
            status.setdefault("angles", {})[angle_id] = {
                "state": outcome,
                "provider": provider,
                "note": note,
            }
            status["credits"] = state["credits"]
            write_status(run, status)

    pool_size = max(1, sum(slot.cap for slot in slots))
    with ThreadPoolExecutor(max_workers=pool_size) as pool:
        futures = []
        for angle in selected_angles(plan):
            done = (status.get("angles") or {}).get(angle["id"], {})
            if done.get("state") == "done":
                continue
            with lock:
                if state["started"] >= caps.scouts:
                    state["stop"] = f"scout cap {caps.scouts} reached"
                elif state["credits"] >= caps.credits:
                    state["stop"] = f"credit cap {caps.credits} reached"
                if state["stop"]:
                    record(angle["id"], "skipped", None, state["stop"])
                    continue
                state["started"] += 1
            # Take the provider here, before the next cap check: a cap that
            # is reached mid-run then stops the rest instead of racing past.
            futures.append(pool.submit(one, angle, scheduler.acquire(set())))
        for future in futures:
            future.result()
    status["stopped"] = state["stop"]
    status["credits"] = state["credits"]
    write_status(run, status)
    return status


def read_status(run: Path) -> dict:
    try:
        return json.loads((run / STATUS_FILE).read_text())
    except (OSError, ValueError):
        return {}


def write_status(run: Path, status: dict) -> None:
    (run / STATUS_FILE).write_text(json.dumps(status, indent=2) + "\n")


def status_report(status: dict) -> str:
    angles = status.get("angles") or {}
    counts: dict = {}
    for entry in angles.values():
        counts[entry["state"]] = counts.get(entry["state"], 0) + 1
    parts = ", ".join(f"{n} {k}" for k, n in sorted(counts.items())) or "nothing ran"
    line = f"{parts}; credits {status.get('credits', 0.0):.1f}"
    if status.get("stopped"):
        line += f"; stopped: {status['stopped']}"
    return line


def record_ledger(path: Path, entry: dict) -> None:
    """Append one scout run to the swarm's credit ledger (copilot only)."""
    with path.open("a") as ledger:
        ledger.write(json.dumps(entry) + "\n")


def ledger_entry(org: str, run_id: str, credits: float, now=time.time) -> dict:
    at = now()
    return {
        "at": at,
        "month": time.strftime("%Y-%m", time.localtime(at)),
        "org": org,
        "task_class": "scout",
        "data_class": "public",
        "credits": credits,
        "run": run_id,
    }


# --[ 4. merge ]--------------------------------------------------------------

_WWW = re.compile(r"^www\d*\.")
_SUFFIX = re.compile(
    r"[\s,.]+(inc|llc|ltd|gmbh|sa|spa|s\.a\.|corp|co|limitada)\.?$", re.IGNORECASE
)


def normalize_domain(url: str) -> str:
    host = urlparse(url if "//" in url else "//" + url).netloc.casefold()
    return _WWW.sub("", host.split(":")[0])


def normalize_name(name: str) -> str:
    base = _SUFFIX.sub("", name.strip().casefold())
    return re.sub(r"[^a-z0-9]+", "", base)


def load_findings(run: Path) -> list:
    rows = []
    for path in sorted((run / FINDINGS_DIR).glob("*.json")):
        rows.extend(json.loads(path.read_text()))
    return rows


def merge(findings: list) -> list:
    """Dedupe by domain, then by name; count the scouts that found each row.

    Code only: two scouts reporting one domain give one row with seen_by 2.
    """
    by_domain: dict = {}
    by_name: dict = {}
    rows: list = []
    for item in findings:
        domain = normalize_domain(item["url"])
        name = normalize_name(item["name"])
        row = by_domain.get(domain) if domain else None
        row = row or by_name.get(name)
        if row is None:
            row = {
                "name": item["name"],
                "url": item["url"],
                "claims": [],
                "evidence": [],
                "angles": [],
                "status": "unchecked",
            }
            rows.append(row)
        if domain:
            by_domain.setdefault(domain, row)
        by_name.setdefault(name, row)
        if item["claim"] not in row["claims"]:
            row["claims"].append(item["claim"])
        if item["evidence_url"] not in row["evidence"]:
            row["evidence"].append(item["evidence_url"])
        if item["angle"] not in row["angles"]:
            row["angles"].append(item["angle"])
    for row in rows:
        row["seen_by"] = len(row["angles"])
    return rows


# --[ 5. verify ]-------------------------------------------------------------

Fetch = Callable[[str], "str | None"]


_TAGS = re.compile(r"<(script|style)\b.*?</\1>|<[^>]+>", re.DOTALL | re.IGNORECASE)
_NAME_TAIL = re.compile(r"\s*(\(.*|[\u2013\u2014]\s.*|\s-\s.*)$")
# Two claim words on the page is what a paraphrase shares with its source. A
# share of the claim's words does not work: a long, detailed claim about a
# real company scores lower than a short vague one, so it punishes the scouts'
# best finds.
MIN_CLAIM_HITS = 2


def visible_text(page: str) -> str:
    """A page's text without script, style and tags."""
    return re.sub(r"\s+", " ", _TAGS.sub(" ", page))


def core_name(name: str) -> str:
    """The entity's own name: no "(Country)" or "- what it sells" tail."""
    return _NAME_TAIL.sub("", name).strip() or name


def supports(row: dict, page: str | None) -> bool:
    """Whether a fetched page backs the row.

    The entity's name must appear on the page, and some claim words with it;
    a page that never names the entity is a hallucinated source.
    """
    if not page:
        return False
    text = visible_text(page).casefold()
    squashed = re.sub(r"[^a-z0-9]+", "", text)
    if normalize_name(core_name(row["name"])) not in squashed:
        return False
    words = {
        w
        for claim in row["claims"]
        for w in re.findall(r"[a-z0-9\u00e0-\u00ff]+", claim.casefold())
        if len(w) >= MIN_CLAIM_WORD
    }
    if not words:
        return True
    hits = sum(w in text for w in words)
    return hits >= min(MIN_CLAIM_HITS, len(words))


def verify(rows: list, fetch: Fetch, rng: random.Random | None = None) -> list:
    """Check rows seen once and a random sample of the rest; keep every row.

    A row whose evidence pages loaded but do not back it is `unsupported`; one
    whose evidence could not be fetched at all (no page, a blocked or
    JavaScript-only site) is `unreachable`, which is not evidence against it;
    one that is backed is `verified`; one not looked at stays `unchecked`.
    """
    rng = rng or random.Random()
    many = [r for r in rows if r["seen_by"] > 1]
    sample = rng.sample(many, max(1, round(len(many) * SAMPLE_RATIO))) if many else []
    chosen = {id(r) for r in rows if r["seen_by"] <= 1} | {id(r) for r in sample}
    for row in rows:
        if id(row) not in chosen:
            continue
        pages = [fetch(url) for url in row["evidence"]]
        if any(supports(row, page) for page in pages):
            row["status"] = "verified"
        elif any(page for page in pages):
            row["status"] = "unsupported"
        else:
            row["status"] = "unreachable"
    return rows


STATUSES = ("verified", "unsupported", "unreachable", "unchecked")


def status_counts(rows: list) -> str:
    """One line with how many rows hold each verifier status."""
    return ", ".join(
        f"{sum(r['status'] == name for r in rows)} {name}" for name in STATUSES
    )


# --[ 6. render ]-------------------------------------------------------------


def table_rows(rows: list) -> list:
    out = []
    for row in sorted(rows, key=lambda r: (-r["seen_by"], r["name"].casefold())):
        out.append(
            [
                row["name"],
                row["url"],
                "; ".join(row["claims"]),
                " ".join(row["evidence"]),
                str(row["seen_by"]),
                ", ".join(row["angles"]),
                row["status"],
            ]
        )
    return out


def render_markdown(rows: list) -> str:
    def cell(value: str) -> str:
        return value.replace("|", "\\|").replace("\n", " ")

    lines = ["| " + " | ".join(TABLE_COLUMNS) + " |"]
    lines.append("|" + "---|" * len(TABLE_COLUMNS))
    for values in table_rows(rows):
        lines.append("| " + " | ".join(cell(v) for v in values) + " |")
    return "\n".join(lines) + "\n"


def render_csv(rows: list) -> str:
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(TABLE_COLUMNS)
    writer.writerows(table_rows(rows))
    return buffer.getvalue()


def _column(index: int) -> str:
    return chr(ord("A") + index)


def render_xlsx(rows: list) -> bytes:
    """A minimal workbook, stdlib only: one sheet of inline strings."""
    sheet_rows = [list(TABLE_COLUMNS), *table_rows(rows)]
    body = []
    for r, values in enumerate(sheet_rows, 1):
        cells = "".join(
            f'<c r="{_column(c)}{r}" t="inlineStr"><is><t>{escape(v)}</t></is></c>'
            for c, v in enumerate(values)
        )
        body.append(f'<row r="{r}">{cells}</row>')
    sheet = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        f"<sheetData>{''.join(body)}</sheetData></worksheet>"
    )
    parts = {
        "[Content_Types].xml": (
            '<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.'
            'openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-'
            'package.relationships+xml"/><Default Extension="xml" ContentType='
            '"application/xml"/><Override PartName="/xl/workbook.xml" ContentType='
            '"application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main'
            '+xml"/><Override PartName="/xl/worksheets/sheet1.xml" ContentType='
            '"application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet'
            '+xml"/></Types>'
        ),
        "_rels/.rels": (
            '<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://'
            'schemas.openxmlformats.org/package/2006/relationships"><Relationship '
            'Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/'
            'relationships/officeDocument" Target="xl/workbook.xml"/></Relationships>'
        ),
        "xl/workbook.xml": (
            '<?xml version="1.0" encoding="UTF-8"?><workbook xmlns="http://schemas.'
            'openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.'
            'openxmlformats.org/officeDocument/2006/relationships"><sheets>'
            '<sheet name="scout" sheetId="1" r:id="rId1"/></sheets></workbook>'
        ),
        "xl/_rels/workbook.xml.rels": (
            '<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://'
            'schemas.openxmlformats.org/package/2006/relationships"><Relationship '
            'Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/'
            'relationships/worksheet" Target="worksheets/sheet1.xml"/></Relationships>'
        ),
        "xl/worksheets/sheet1.xml": sheet,
    }
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as book:
        for name, content in parts.items():
            book.writestr(name, content)
    return out.getvalue()


def docs_handoff(rows: list, question: str, status: dict) -> str:
    """The prompt for `docs@agents`: the table and a summary, no template.

    The scout side writes no layout; `docs` owns the company templates.
    """
    verified = sum(r["status"] == "verified" for r in rows)
    unverified = sum(r["status"] in ("unsupported", "unreachable") for r in rows)
    return (
        f"Lay out a PDF draft on the company template.\nQUESTION: {question}\n"
        f"SUMMARY: {len(rows)} rows, {verified} verified, {unverified} "
        f"unverified; {status_report(status)}.\nTABLE:\n{render_markdown(rows)}"
    )


# --[ 7. repo questions ]-----------------------------------------------------


def reduction_prompt(repo_name: str) -> str:
    return (
        f"Describe what the repository {repo_name} does in 3 to 5 neutral "
        "sentences for a web search: purpose, domain and technology kinds. "
        "No code, no names of products, people or companies, no paths, no "
        "secrets."
    )


def check_description(text: str, repo_name: str, paths: list) -> None:
    """Refuse a description that leaks the repo's name or paths.

    Raises:
        ScoutError: the text holds the name, a path or a path's last part.
    """
    low = text.casefold()
    leaks = {repo_name, *paths, *(Path(p).name for p in paths)}
    for leak in leaks:
        if leak and leak.casefold() in low:
            raise ScoutError(f"the description leaks {leak!r}; not used")


def reduce_repo(describe: Callable[[str], str], repo_name: str, paths: list) -> str:
    """One neutral description of a repo, run on an org-approved provider."""
    text = describe(reduction_prompt(repo_name)).strip()
    check_description(text, repo_name, paths)
    return text


# --[ 8. command line ]-------------------------------------------------------


def keep_raw(run: Path, name: str, text: str) -> Path:
    """Save a model's raw answer in the run folder, for debugging a failure."""
    folder = run / RAW_DIR
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{name}.txt"
    path.write_text(text)
    return path


def run_dir(state: Path, run_id: str) -> Path:
    return state / "scout" / run_id


def new_run_id(now=time.time) -> str:
    return time.strftime("%Y%m%d-%H%M%S", time.localtime(now()))


def default_fetch(url: str) -> str | None:
    import urllib.request

    request = urllib.request.Request(
        url, headers={"User-Agent": "Mozilla/5.0 (compatible; research-check)"}
    )
    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            return response.read(600_000).decode("utf-8", "replace")
    except (OSError, ValueError):
        return None


def delegate_runner(roster: dict, config: dict) -> Runner:
    """The default scout runner: the scout agent, on the named provider."""
    from delegate import DelegationError, delegate
    from provider_policy import opencode_provider_of

    def run(provider: str, prompt: str) -> tuple:
        own = (config.get("providers") or {}).get(provider) or {}
        models = ((roster["providers"].get(provider) or {}).get("models") or {}).get(
            "fast"
        ) or []
        if own.get("model"):  # the operator's pick, e.g. "sonnet"
            model = own["model"]
        elif provider != "subscription" and models:
            model = f"{opencode_provider_of(provider)}/{models[0]}"
        else:
            model = "haiku"
        try:
            answer = delegate(SCOUT_AGENT, prompt, model=model, tier="fast")
        except DelegationError as exc:
            if re.search(
                r"limit|rate|quota|not available|unavailable", str(exc), re.IGNORECASE
            ):
                raise Throttled(str(exc)) from exc
            raise
        credits = float(
            ((config.get("providers") or {}).get(provider) or {}).get("credits", 0)
        )
        return answer, credits

    return run


def main(argv: list) -> int:
    logging.basicConfig(level=logging.INFO, format="%(name)s: %(message)s")
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    parser = argparse.ArgumentParser(prog="scout.py")
    sub = parser.add_subparsers(dest="action", required=True)
    plan_cmd = sub.add_parser("plan")
    plan_cmd.add_argument("question")
    plan_cmd.add_argument("--org", default="agents")
    plan_cmd.add_argument("--count", type=int, default=0)
    for name in ("show", "approve", "preview", "run", "render"):
        cmd = sub.add_parser(name)
        cmd.add_argument("run")
    sub.choices["run"].add_argument("--yes", action="store_true")
    sub.choices["render"].add_argument(
        "--format", default="md", choices=("md", "csv", "xlsx")
    )
    edit = sub.add_parser("edit")
    edit.add_argument("run")
    edit.add_argument("--drop")
    edit.add_argument("--add")
    edit.add_argument("--count", type=int)
    edit.add_argument("--brief", help="ID:new brief for an existing angle")
    args = parser.parse_args(argv)
    try:
        return dispatch(args)
    except ScoutError as exc:
        logger.error("%s", exc)
        return 1


def dispatch(args) -> int:
    import product
    from delegate import ROSTER_PATH, delegate

    roster = json.loads(ROSTER_PATH.read_text())
    config = roster.get("scout") or {}
    state = product.state_dir()
    caps = Caps(
        int(config.get("max_scouts", 40)), float(config.get("max_credits", 200))
    )

    if args.action == "plan":
        cap = args.count or int(config.get("default_count", 8))
        reply = delegate(SCOUT_AGENT, planner_prompt(args.question, cap), tier="smart")
        run_id = new_run_id()
        try:
            plan = parse_plan(reply, args.question, cap, args.org)
        except ScoutError as exc:
            kept = keep_raw(run_dir(state, run_id), "plan", reply)
            raise ScoutError(f"{exc} (raw answer kept at {kept})") from exc
        save_plan(run_dir(state, run_id), plan)
        print(f"run {run_id}\n{show_plan(plan)}")
        return 0

    run = run_dir(state, args.run)
    if args.action == "show":
        print(show_plan(load_plan(run)))
    elif args.action == "edit":
        if args.drop:
            plan = drop_angle(run, args.drop)
        elif args.add:
            ident, _, brief = args.add.partition(":")
            plan = add_angle(run, ident.strip(), brief.strip(), [])
        elif args.brief:
            ident, _, brief = args.brief.partition(":")
            if not brief.strip():
                raise ScoutError("--brief needs ID:text")
            plan = set_brief(run, ident.strip(), brief.strip())
        elif args.count:
            plan = set_count(run, args.count)
        else:
            raise ScoutError("edit needs --drop, --add, --brief or --count")
        print(show_plan(plan))
    elif args.action == "approve":
        print(show_plan(approve(run)))
    else:
        plan = load_plan(run)
        slots = slots_from_roster(roster, plan["org"] or "agents", config, True)
        if args.action == "preview":
            print(show_preview(preview(plan, slots, caps)))
        elif args.action == "run":
            require_approved(plan)
            if not args.yes:
                print(show_preview(preview(plan, slots, caps)))
                raise ScoutError("preview shown; run again with --yes to start")
            status = run_scouts(run, plan, slots, delegate_runner(roster, config), caps)
            print(status_report(status))
            if status.get("credits"):
                record_ledger(
                    SWARM_LEDGER,
                    ledger_entry(plan["org"] or "agents", args.run, status["credits"]),
                )
        else:
            rows = verify(merge(load_findings(run)), default_fetch)
            print(f"rows: {len(rows)}; {status_counts(rows)}", file=sys.stderr)
            out = {
                "md": lambda: render_markdown(rows),
                "csv": lambda: render_csv(rows),
            }
            if args.format == "xlsx":
                (run / "table.xlsx").write_bytes(render_xlsx(rows))
                print(run / "table.xlsx")
            else:
                text = out[args.format]()
                (run / f"table.{args.format}").write_text(text)
                print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
