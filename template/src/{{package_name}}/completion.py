"""Marqueur de complétion d'une étape (idempotence — écrit en DERNIER).

Toute étape qui écrit sur disque (cohorte, features, expérience…) dépose un `done.json` **après**
avoir écrit et validé tous ses artefacts. Sa seule présence atteste que l'étape s'est terminée
entièrement : une écriture interrompue ne le laisse pas, et l'étape sera refaite. Permet le
skip-si-déjà-fait (sauf `--force`), l'identité de l'étape étant portée par son hash déterministe
(par ex. `cohort_id` / `experiment_id`) — donc par son répertoire de sortie.
"""

from __future__ import annotations

import json
import subprocess
from datetime import datetime, timezone
from pathlib import Path


def git_commit() -> str | None:
    """Commit HEAD courant (SHA complet), ou None si indisponible. Ne lève jamais."""
    try:
        result = subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True, check=True, timeout=5)
        return result.stdout.strip()
    except Exception:
        return None


def utc_now_iso() -> str:
    """Horodatage UTC ISO 8601 (métadonnée hors hash)."""
    return datetime.now(timezone.utc).isoformat()

_MARKER = "done.json"


def marker_path(out_dir: Path) -> Path:
    return Path(out_dir) / _MARKER


def is_complete(out_dir: Path) -> bool:
    """Vrai si l'étape a déposé son marqueur de complétion (écriture terminée entièrement)."""
    return marker_path(out_dir).exists()


def mark_complete(
    out_dir: Path,
    kind: str,
    identifier: str,
    extra: dict | None = None,
    duration_s: float | None = None,
) -> None:
    """Dépose `done.json` — à n'appeler qu'APRÈS écriture et validation de tous les artefacts.

    `duration_s` : durée mesurée de l'étape, en secondes (horloge monotone, démarrée après le
    skip-si-déjà-fait). Le champ n'est écrit que s'il est fourni — un marqueur sans durée reste
    valide (marqueurs antérieurs, backfill). Ne PAS déduire une durée de l'écart
    `created_at`→`completed_at` : `created_at` est posé avant l'ajustement côté CLI `ecgmodel` mais
    après côté CLI `baseline`, donc l'écart n'est pas comparable entre les deux (ADR 0018).
    """
    payload = {
        "kind": kind,
        "id": identifier,
        "git_commit": git_commit(),
        "completed_at": utc_now_iso(),
    }
    if duration_s is not None:
        payload["duration_s"] = round(duration_s, 1)
    if extra:
        payload.update(extra)
    marker_path(out_dir).write_text(json.dumps(payload, indent=2))
