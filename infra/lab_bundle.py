"""Explicit allowlist for the dashboard image. Never send local settings or ledgers."""
from pathlib import Path


def add_lab(archive, folder):
    root = Path(__file__).resolve().parents[1]
    archive.add(root/"monitor/lab.py", folder+"/lab.py")
    for name in ("studio.js", "charts.js", "favicon.svg"):
        archive.add(root/"monitor"/name, folder+"/"+name)
    for pattern in ("config/settings.py", "data_platform/storage/models.py",
                    "data_platform/storage/context_store.py",
                    "data_platform/sentiment_client.py", "research/context.py",
                    "data_platform/features/technical.py", "data_platform/features/pipeline.py",
                    "research/indicators.py", "research/signal_model.py", "research/replay.py", "research/quotes.py",
                    "research/explorer.py", "paper/broker.py", "paper/fees.py", "paper/decision.py",
                    "paper/readiness.py", "paper/replay.py"):
        archive.add(root/pattern, folder+"/runtime/"+pattern)
