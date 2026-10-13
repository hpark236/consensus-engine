"""Turn open binary markets on Polymarket/Kalshi into candidate forward-test question YAMLs.

Respects the leakage rule: a market whose close date is before a configured model's knowledge
cutoff would be contaminated for that model. If every model is contaminated the market is
skipped; if only some are, the YAML says which models the engine will exclude.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path

import yaml

from consensus_engine.config import ModelConfig
from consensus_engine.leakage import is_contaminated
from consensus_engine.marketdata.base import SKIPPED, MarketDataSource
from consensus_engine.marketdata.models import ExternalMarket


@dataclass
class ImportReport:
    written: list[Path] = field(default_factory=list)
    existing: int = 0
    too_soon: int = 0
    contaminated: int = 0
    partially_contaminated: int = 0
    errors: dict[str, str] = field(default_factory=dict)
    skipped_non_binary: dict[str, int] = field(default_factory=dict)  # "source: reason" -> n


def question_id(m: ExternalMarket) -> str:
    slug = re.sub(r"[^a-z0-9_-]+", "-", f"{m.source}-{m.id}".lower()).strip("-")
    return slug[:80]


def candidate(m: ExternalMarket, models: list[ModelConfig]) -> tuple[dict, list[str]]:
    resolves_at = m.close_date.date()
    leaky = [x.id for x in models if is_contaminated(resolves_at, x.knowledge_cutoff)]
    context = [f"Imported from {m.source} market {m.id}."]
    if m.url:
        context.append(f"Source page: {m.url}")
    if m.event_title and m.event_title != m.title:
        context.append(f"Part of the event: {m.event_title}.")
    if m.multi_outcome:
        context.append("This is one binary market within a multi-outcome event.")
    doc = {
        "id": question_id(m),
        "text": m.title,
        "resolution_criteria": m.resolution_criteria,
        "resolves_at": resolves_at,
        "context": "\n".join(context),
        "external_refs": [
            {"source": m.source, "market_id": m.id, "note": "imported: same market, same criteria"}
        ],
    }
    return doc, leaky


def write_candidate(doc: dict, leaky: list[str], out_dir: Path) -> Path | None:
    path = out_dir / f"{doc['id']}.yaml"
    if path.exists():
        return None
    header = [
        "# Candidate forward-test question imported from a public market (read-only data).",
        "# Review the wording and criteria before running it. Delete the file to discard.",
    ]
    if leaky:
        header.append("# Leakage rule: these models resolve after their cutoff and will be")
        header.append("# excluded from this question: " + ", ".join(leaky))
    body = yaml.safe_dump(doc, sort_keys=False, allow_unicode=True, width=96)
    out_dir.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(header) + "\n" + body)
    return path


async def import_markets(
    sources: list[MarketDataSource],
    models: list[ModelConfig],
    out_dir: Path,
    *,
    today: date,
    limit_per_source: int = 25,
    min_days: int = 2,
    max_pages: int = 2,
) -> ImportReport:
    report = ImportReport()
    before = SKIPPED.copy()
    for src in sources:
        try:
            markets = await src.list_open_binary(max_pages=max_pages)
        except Exception as e:  # one venue failing should not stop the other
            report.errors[src.name] = f"{type(e).__name__}: {e}"
            continue
        taken = 0
        for m in markets:
            if taken >= limit_per_source:
                break
            if m.close_date is None or m.close_date.date() < today + timedelta(days=min_days):
                report.too_soon += 1
                continue
            doc, leaky = candidate(m, models)
            if models and len(leaky) == len(models):
                report.contaminated += 1
                continue
            path = write_candidate(doc, leaky, out_dir)
            if path is None:
                report.existing += 1
                continue
            report.partially_contaminated += bool(leaky)
            report.written.append(path)
            taken += 1
    for (source, reason), n in (SKIPPED - before).items():
        report.skipped_non_binary[f"{source}: {reason}"] = n
    return report
