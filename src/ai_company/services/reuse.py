"""社内資産の再利用（似た依頼なら、過去の成果物を土台にして始める）.

会社は一度作ったものを使い回す。新しい依頼が、リリース候補になった過去の案件と
似ていれば、秘書が「前に作った ○○ を土台にしますか？」と聞く。社長が選ぶと、
過去の案件の ``work/`` を新しい案件の ``work/`` に複製してから git の最初の版を
作る（以後の変更だけが証跡になる）。依頼文には土台の説明を書き足し、担当者は
既存の部分を生かして違う点だけを作る。

複製するのはファイルだけで、``.git``・仮想環境・依存のキャッシュは持ち込まない。
大きすぎる土台（合計 ``MAX_TOTAL_BYTES`` 超）は複製しない。
"""

from __future__ import annotations

import shutil
import threading
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from ai_company.db.models import Project
from ai_company.enums import ProjectStatus

SIMILAR_ENOUGH = 0.3
MAX_TOTAL_BYTES = 200 * 1024 * 1024
MAX_FILE_BYTES = 20 * 1024 * 1024
_SKIP_DIRS = frozenset(
    {".git", ".venv", "venv", "node_modules", "__pycache__", ".mypy_cache", ".pytest_cache"}
)

_pending_lock = threading.Lock()
_pending: str | None = None


@dataclass
class BaseCandidate:
    project_id: str
    name: str
    score: float
    state: str
    rating: int | None
    files: int


def set_pending_base(project_id: str | None) -> None:
    """次に作る案件の土台（対話の秘書が依頼を出す直前に決める）."""
    global _pending
    with _pending_lock:
        _pending = project_id


def take_pending_base() -> str | None:
    global _pending
    with _pending_lock:
        pid, _pending = _pending, None
    return pid


def _files(work: Path | None) -> list[Path]:
    if work is None or not work.is_dir():
        return []
    out = []
    for p in work.rglob("*"):
        rel = p.relative_to(work)
        if any(part in _SKIP_DIRS for part in rel.parts):
            continue
        if p.is_file() and not p.is_symlink() and p.name != ".gitkeep":
            out.append(p)
    return out


def suggest_base(session: Session, goal: str) -> BaseCandidate | None:
    """新しい依頼に似た、土台にできる過去の案件（無ければ None）.

    対象: リリース候補になった案件（DONE）。社長の評価が 2 以下のものは勧めない。
    """
    from ai_company.services.acceptance import accepted_at, accepted_rating
    from ai_company.services.archive import deleted_project_ids
    from ai_company.services.org_learning import similarity
    from ai_company.services.project_dirs import work_dir

    best: BaseCandidate | None = None
    gone = deleted_project_ids(session)
    for p in session.scalars(select(Project).where(Project.status == ProjectStatus.DONE)).all():
        if p.id in gone:
            continue
        score = similarity(goal, f"{p.name} {p.goal or ''}")
        if score < SIMILAR_ENOUGH or (best is not None and score <= best.score):
            continue
        rating = accepted_rating(session, p.id)
        if rating is not None and rating <= 2:
            continue
        files = _files(work_dir(p.id))
        if not files:
            continue
        state = "検収済み" if accepted_at(session, p.id) else "検収待ち"
        best = BaseCandidate(p.id, p.name, score, state, rating, len(files))
    return best


def base_note(candidate: BaseCandidate) -> str:
    from ai_company.services.redact import single_line

    return (
        "\n\n土台（社長の指定）: 過去の案件「"
        + single_line(candidate.name)[:60]
        + "」の成果物を作業場所（work/）に複製してあります。既存の部分を生かし、"
        "この依頼と違う点だけを追加・修正すること。不要になった部分は理由を書いて削除してよい。"
    )


def copy_base(base_project_id: str, dest_work: Path) -> int:
    """土台の work/ を dest_work に複製する。複製したファイル数（大きすぎれば 0）."""
    from ai_company.services.project_dirs import work_dir

    src = work_dir(base_project_id)
    files = _files(src)
    if src is None or not files:
        return 0
    sizes = [f.stat().st_size for f in files]
    if sum(sizes) > MAX_TOTAL_BYTES:
        return 0
    copied = 0
    for f, size in zip(files, sizes, strict=True):
        if size > MAX_FILE_BYTES:
            continue
        target = dest_work / f.relative_to(src)
        if target.exists():
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(f, target)
        copied += 1
    return copied
