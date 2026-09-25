"""Recompute the service catalogue of demo agents from their business notes.

A demo stores the services derived from its notes when it is created, and the runtime config only fills
keys a workflow does not already have - so a list derived before a fix stays wrong for as long as the
demo lives. On 2026-09-25 a consultancy's list was its profile evaluation's inputs ("GPA or percentage",
"graduation year", "projects"...), and an insurer's was "health", "motor", "families". This shows, for
every demo agent, the stored list next to what the notes now give; a person reads that and names the
agents to rewrite. Console-built agents are never touched: their catalogue may have been set by hand.

Usage (from apps/api, with APP_DATABASE_URL pointing at the database):
    .venv/Scripts/python.exe scripts/rederive_demo_services.py                      # dry run: show them
    .venv/Scripts/python.exe scripts/rederive_demo_services.py --apply --agent ID [--agent ID ...]
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections.abc import Callable
from dataclasses import dataclass
from itertools import zip_longest

from sqlalchemy.orm import Session

from app.agent_config import parse_version_config
from app.agent_context import knowledge_categories
from app.db import SessionLocal, set_tenant_context
from app.models import Agent, AgentVersion, Organization
from app.services.demo_service import derive_services


@dataclass(frozen=True)
class Proposal:
    """A demo agent whose notes now give a different service list than the one it stores."""

    agent_id: str
    agent_name: str
    organization_id: str
    version: AgentVersion
    workflow: dict
    old: list[str]
    new: list[str]


def _words(items: list[str]) -> list[str]:
    return re.findall(r"[^\W_]+", " ".join(items).lower())


def same_words(old: list[str], new: list[str]) -> bool:
    """Whether ``new`` only splits the same words differently.

    The notes are read back from knowledge chunks joined with spaces, so a list typed one item per line
    ("Teeth whitening\\nBraces\\nRoot canal treatment\\nDental implants") re-splits into fewer, longer
    items than the ones derived from the form: not a fix, and the stored list is the better one.
    """
    return _words(old) == _words(new)


def proposals(db: Session, agent_ids: set[str] | None = None) -> list[Proposal]:
    """Every demo agent (or only ``agent_ids``) with a stored list its notes would now change."""
    org_ids = [org_id for (org_id,) in db.query(Organization.id).filter(Organization.is_demo.is_(True)).all()]
    found: list[Proposal] = []
    for org_id in org_ids:
        # Agents, versions and chunks are tenant tables: under Postgres RLS they are only visible (and
        # writable) with the tenant set.
        set_tenant_context(db, org_id)
        rows = (
            db.query(Agent, AgentVersion)
            .join(AgentVersion, AgentVersion.id == Agent.current_version_id)
            .filter(Agent.organization_id == org_id)
            .all()
        )
        for agent, version in rows:
            if agent_ids is not None and agent.id not in agent_ids:
                continue
            config = parse_version_config(version)
            workflow = config["workflow"]
            if not isinstance(workflow, dict) or not workflow.get("services"):
                continue
            old = [str(s) for s in workflow["services"]]
            new = derive_services(knowledge_categories(db, org_id, config["knowledge_base_id"] or ""))
            if new != old and not same_words(old, new):
                found.append(Proposal(agent_id=agent.id, agent_name=agent.name, organization_id=org_id,
                                      version=version, workflow=workflow, old=old, new=new))
    return found


def side_by_side(old: list[str], new: list[str]) -> list[str]:
    width = max([len("stored"), *(len(s) for s in old)]) + 2
    lines = [f"    {'stored':<{width}}derived now"]
    lines += [f"    {was:<{width}}{now}" for was, now in zip_longest(old, new, fillvalue="")]
    return lines


def apply(db: Session, proposal: Proposal) -> None:
    set_tenant_context(db, proposal.organization_id)  # before the version is touched: it is a tenant row
    proposal.version.workflow_json = json.dumps({**proposal.workflow, "services": proposal.new})
    db.commit()


def main(argv: list[str] | None = None, session_factory: Callable[[], Session] = SessionLocal) -> int:
    ap = argparse.ArgumentParser(description="Show (and, for chosen agents, rewrite) demo service lists.")
    ap.add_argument("--agent", action="append", default=[], metavar="ID",
                    help="an agent id from the dry run; repeat for more. Limits the dry run too.")
    ap.add_argument("--apply", action="store_true", help="write the new lists of the --agent ids given")
    args = ap.parse_args(argv)
    if args.apply and not args.agent:
        ap.error("--apply needs the --agent ids to rewrite: run without --apply first and pick from its list")
    chosen = set(args.agent) or None
    db = session_factory()
    written, shown = [], 0
    try:
        for proposal in proposals(db, chosen):
            if not proposal.new:
                # An empty result may be a list the new rules no longer read, not a junk one: keep it.
                print(f"WARNING {proposal.agent_id} {proposal.agent_name}: the notes now give no services; "
                      f"left at {len(proposal.old)} stored")
                continue
            shown += 1
            print(f"{proposal.agent_id} {proposal.agent_name}: {len(proposal.old)} -> {len(proposal.new)} services")
            print("\n".join(side_by_side(proposal.old, proposal.new)))
            if args.apply:
                apply(db, proposal)
                written.append(proposal.agent_id)
    finally:
        db.close()
    if args.apply:
        for agent_id in sorted(chosen - set(written)):
            print(f"{agent_id}: nothing written (not a demo agent, or no change to make)")
        print(f"{len(written)} demo agent(s) updated")
    else:
        print(f"{shown} demo agent(s) would change (dry run; --apply --agent ID to write)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
