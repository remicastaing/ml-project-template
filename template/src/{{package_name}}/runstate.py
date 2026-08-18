"""État d'avancement des traitements longs (spec 021).

**Pourquoi ce module existe.** Le 2026-08-16, une extraction de 138 083 signaux lancée en détaché
n'avait laissé après une heure qu'un fichier de 327 octets écrit au démarrage. Impossible de
distinguer 10 % de 90 %, ni d'annoncer une heure de fin. Le coût n'est pas l'attente : c'est la
décision qu'on ne peut pas prendre — attendre, relancer, réduire le lot, ou couper.

**Pourquoi le producteur écrit son propre état.** Même principe que le manifeste de rapatriement
(ADR 0030) : c'est celui qui travaille qui sait où il en est. Un observateur extérieur ne peut que
constater qu'un processus existe, ce qui ne répond à aucune des questions ci-dessus.

**Pourquoi persistant, et pas seulement une barre.** `ConsoleProgress` émet déjà de bonnes lignes
horodatées, mais elles n'existent que si l'appelant a pensé à rediriger stderr, et rien ne se relit
à la demande. Pire, `extract.py` conditionnait sa progression à `sys.stderr.isatty()` : en mode
détaché la progression se désactivait d'elle-même, c'est-à-dire exactement là où elle sert le plus.
L'état écrit ici ne dépend d'aucun terminal.

**Pourquoi l'écriture n'échoue jamais.** L'observabilité ne doit pas coûter le calcul qu'elle
observe. Un disque plein dégrade la visibilité ; il ne détruit pas quatre heures de passe avant.
"""

from __future__ import annotations

import json
import os
import socket
import tempfile
import time
import warnings
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

FICHIER = "state.json"
_RACINE = "runs"
# Cadence à DOUBLE borne : une borne en unités seule laisserait un producteur lent muet
# arbitrairement longtemps (une époque peut durer dix minutes) ; une borne en temps seule ferait
# écrire un producteur rapide pour rien. Les deux rendent la fraîcheur prévisible quel que soit le
# débit — ce dont la détection de péremption dépend entièrement.
INTERVALLE_S = 10.0
INTERVALLE_N = 200
# Tolérance avant de déclarer un état périmé. Large exprès : une fausse alerte de mort ferait tuer
# un run vivant, ce qui coûte bien plus cher qu'un diagnostic tardif.
_FACTEUR_PEREMPTION = 6.0
_GRACE_S = 120.0
STATUTS_TERMINAUX = ("done", "interrupted")


def _utc() -> str:
    return datetime.now(timezone.utc).isoformat()


def etat_path(data_root: Path, kind: str, id: str) -> Path:
    """Emplacement de l'état. Indépendant du répertoire de SORTIE du traitement, qui peut n'exister
    qu'à la toute fin — c'est le cas limite qui a motivé la spec."""
    return Path(data_root) / _RACINE / kind / id / FICHIER


class RunState:
    """État d'un traitement en cours, réécrit en place. Utilisable comme gestionnaire de contexte."""

    def __init__(self, path: Path, payload: dict, interval_s: float, interval_n: int) -> None:
        self.path = path
        self._p = payload
        self._interval_s = interval_s
        self._interval_n = interval_n
        self._t0 = time.monotonic()
        self._done_initial = payload["done"]
        self._derniere_ecriture = 0.0
        self._derniere_unite = payload["done"]

    # -- ouverture ---------------------------------------------------------------------------
    @classmethod
    def open(
        cls, kind: str, id: str, total: int | None, unite: str, data_root: Path,
        done_initial: int = 0, device: str | None = None,
        interval_s: float = INTERVALLE_S, interval_n: int = INTERVALLE_N,
    ) -> "RunState":
        """Ouvre un état AVANT de travailler, y compris avant de savoir si le travail aboutira."""
        path = etat_path(data_root, kind, id)
        _avertir_si_doublon(path, kind, id)
        payload = {
            "kind": kind, "id": id, "unite": unite,
            "started_utc": _utc(), "updated_utc": _utc(), "interval_s": interval_s,
            "done": done_initial, "total": total, "rate_per_s": None, "eta_utc": None,
            "status": "starting", "pid": os.getpid(), "host": socket.gethostname(),
            "device": device, "note": None,
        }
        st = cls(path, payload, interval_s, interval_n)
        st._ecrire()
        return st

    # -- avancement --------------------------------------------------------------------------
    @property
    def done(self) -> int:
        return self._p["done"]

    def tick(self, n: int = 1, note: str | None = None) -> None:
        """Signale `n` unités traitées. Le module décide seul s'il est temps d'écrire."""
        self._p["done"] += n
        if note is not None:
            self._p["note"] = note
        if self._p["status"] == "starting" and self._p["done"] > self._done_initial:
            self._p["status"] = "running"
        if self._doit_ecrire():
            self._ecrire()

    def _doit_ecrire(self) -> bool:
        ecoule = time.monotonic() - self._t0 - self._derniere_ecriture
        return ecoule >= self._interval_s or (self._p["done"] - self._derniere_unite) >= self._interval_n

    # -- fermeture ---------------------------------------------------------------------------
    def close(self, note: str | None = None) -> None:
        self._terminer("done", note)

    def interrupt(self, note: str | None = None) -> None:
        self._terminer("interrupted", note)

    def _terminer(self, statut: str, note: str | None) -> None:
        self._p["status"] = statut
        if note is not None:
            self._p["note"] = note
        self._p["eta_utc"] = None
        self._ecrire(force=True)

    def __enter__(self) -> "RunState":
        return self

    def __exit__(self, exc_type, exc, tb) -> bool:
        # Une sortie par exception est une interruption, pas une fin : la distinguer est ce qui
        # permet à un lecteur de savoir si le travail a abouti.
        if exc_type is None:
            self.close()
        else:
            self.interrupt(f"{exc_type.__name__}: {exc}")
        return False

    # -- écriture ----------------------------------------------------------------------------
    def _ecrire(self, force: bool = False) -> None:
        """Écrit l'état. **Ne lève jamais** : l'observation ne doit pas coûter ce qu'elle observe."""
        ecoule = time.monotonic() - self._t0
        faites = self._p["done"] - self._done_initial
        # Débit et estimation calculés sur les unités faites PAR CE PROCESSUS, jamais sur le
        # compteur absolu : après une reprise, diviser par celui-ci sous-estimerait massivement le
        # temps restant. `ConsoleProgress.on_epoch` a déjà rencontré ce piège et le documente.
        if faites > 0 and ecoule > 0:
            debit = faites / ecoule
            self._p["rate_per_s"] = round(debit, 4)
            total = self._p["total"]
            if total is not None and total > self._p["done"] and self._p["status"] not in STATUTS_TERMINAUX:
                reste = (total - self._p["done"]) / debit
                self._p["eta_utc"] = (datetime.now(timezone.utc) + timedelta(seconds=reste)).isoformat()
        self._p["updated_utc"] = _utc()
        self._derniere_ecriture = ecoule
        self._derniere_unite = self._p["done"]
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            # Temporaire dans le MÊME répertoire puis renommage : atomique sur un même système de
            # fichiers, donc un lecteur voit l'ancien état complet ou le nouveau, jamais un JSON coupé.
            fd, tmp = tempfile.mkstemp(dir=self.path.parent, suffix=".tmp")
            with os.fdopen(fd, "w") as f:
                json.dump(self._p, f, indent=2)
            os.replace(tmp, self.path)
        except Exception:
            try:
                os.unlink(tmp)  # noqa: F821 — best effort, `tmp` peut ne pas exister
            except Exception:
                pass


def _avertir_si_doublon(path: Path, kind: str, id: str) -> None:
    """Un état FRAIS pour la même cible signale un doublon probable.

    On avertit sans refuser : une reprise légitime après interruption laisse justement un état
    derrière elle, et refuser casserait la reprise. C'est la distinction frais/périmé qui rend
    l'avertissement fiable — sans elle il crierait à chaque reprise.
    """
    if not path.exists():
        return
    try:
        precedent = json.loads(path.read_text())
    except Exception:
        return
    if verdict(precedent).perime or precedent.get("status") in STATUTS_TERMINAUX:
        return
    warnings.warn(
        f"un traitement {kind}/{id} semble déjà en cours (pid {precedent.get('pid')}, "
        f"{precedent.get('done')}/{precedent.get('total')} — mis à jour "
        f"{precedent.get('updated_utc')}). Deux exécutions du même travail se disputeraient la "
        f"machine et la même sortie.",
        UserWarning, stacklevel=3,
    )


# --- Lecture -------------------------------------------------------------------------------------


@dataclass
class Verdict:
    """Ce que la lecture rend. `perime` est le seul champ qui sépare « travaille » de « mort »."""

    age_s: float
    perime: bool
    avancement: float | None
    reste_s: float | None


def verdict(etat: dict, maintenant: datetime | None = None) -> Verdict:
    maintenant = maintenant or datetime.now(timezone.utc)
    try:
        age = (maintenant - datetime.fromisoformat(etat["updated_utc"])).total_seconds()
    except Exception:
        age = float("inf")
    terminal = etat.get("status") in STATUTS_TERMINAUX
    tolerance = max(_FACTEUR_PEREMPTION * float(etat.get("interval_s") or INTERVALLE_S), _GRACE_S)
    total = etat.get("total")
    avancement = (etat.get("done", 0) / total) if total else None
    reste = None
    if etat.get("eta_utc") and not terminal:
        try:
            reste = (datetime.fromisoformat(etat["eta_utc"]) - maintenant).total_seconds()
        except Exception:
            reste = None
    # Un état terminal n'est jamais périmé : il n'est pas en retard, il est fini.
    return Verdict(age_s=age, perime=(not terminal and age > tolerance),
                   avancement=avancement, reste_s=reste)


def lire_etats(data_root: Path, kind: str | None = None) -> list[dict]:
    racine = Path(data_root) / _RACINE / (kind or "")
    if not racine.exists():
        return []
    etats = []
    for chemin in sorted(racine.rglob(FICHIER)):
        try:
            etats.append(json.loads(chemin.read_text()))
        except Exception:
            continue
    return etats


def _ligne(etat: dict) -> str:
    v = verdict(etat)
    total = etat.get("total")
    avance = f"{etat.get('done', 0)}/{total}" if total else f"{etat.get('done', 0)}/?"
    pct = f"({v.avancement:.1%})" if v.avancement is not None else "     "
    debit = f"{etat['rate_per_s']:.2f}/s" if etat.get("rate_per_s") else "—"
    if v.perime:
        fin = f"⚠ PÉRIMÉ ({v.age_s / 60:.0f} min)"
    elif v.reste_s and v.reste_s > 0:
        fin = f"fin ~{(datetime.now(timezone.utc) + timedelta(seconds=v.reste_s)).astimezone():%H:%M}"
    else:
        fin = "—"
    return (f"{etat.get('kind', '?'):11s} {etat.get('id', '?'):46s} {avance:>17s} {pct:>8s} "
            f"{debit:>9s}  {fin:22s} {etat.get('status', '?')}")


def _data_root_depuis_env() -> Path:
    """`DATA_ROOT` : variable d'environnement, sinon la ligne `DATA_ROOT=` du `.env` courant, sinon `./data`."""
    if os.environ.get("DATA_ROOT"):
        return Path(os.environ["DATA_ROOT"])
    dotenv = Path.cwd() / ".env"
    if dotenv.exists():
        for line in dotenv.read_text(encoding="utf-8").splitlines():
            if line.strip().startswith("DATA_ROOT="):
                value = line.split("=", 1)[1].strip().strip('"').strip("'")
                if value:
                    return Path(value)
    warnings.warn("DATA_ROOT non défini — utilisation du défaut ./data")
    return Path("./data")


def main(argv=None) -> int:
    """`pixi run progress [kind]` — code de sortie non nul si un état non terminal est périmé."""
    import argparse
    import sys

    p = argparse.ArgumentParser(prog="runstate", description="Avancement des traitements longs.")
    p.add_argument("kind", nargs="?", default=None, help="famille de producteur (défaut : toutes)")
    p.add_argument("--data-root", default=None, help="surcharge DATA_ROOT")
    args = p.parse_args(argv)

    if args.data_root:
        data_root = Path(args.data_root)
    else:
        # Import PARESSEUX, et c'est ce qui rend la lecture distante possible sans environnement.
        # Tout le reste de ce module est de la bibliothèque standard ; `resolve_data_root` est la
        # seule dépendance au paquet, et elle en tire polars. Avec `--data-root` explicite, un
        # `PYTHONPATH=src python3 -m <paquet>.runstate` suffit — donc `infra/logs.sh --progress` n'a pas
        # besoin des 13 Go d'environnement pixi que chaque commit déployé coûte au volume distant.
        data_root = _data_root_depuis_env()
    etats = lire_etats(data_root, args.kind)
    if not etats:
        print("aucun traitement suivi.", file=sys.stdout)
        return 0
    for e in etats:
        print(_ligne(e), file=sys.stdout)
    return 1 if any(verdict(e).perime for e in etats) else 0


if __name__ == "__main__":
    raise SystemExit(main())
