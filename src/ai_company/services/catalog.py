"""成果物の台帳（会社がこれまでに作ったもの。社内の資産として探せるようにする）.

「前に作った勤怠のツール、どこだっけ？」に答えるための一覧。案件ごとに、受けた日・
案件名・行き先（進行中・検収待ち・検収済み・中止）・社長の評価・成果物の種類・
案件フォルダと主なファイルを出す。キーワードで絞り込める（一致が無ければ依頼文の
似ている順）。記録と案件フォルダから作る（LLM は使わない）。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from ai_company.db.models import Project
from ai_company.enums import ProjectStatus

_TYPE_JA = {"software": "ソフトウェア", "document": "資料", "research": "調査"}
_MAX_FILES = 3
SIMILAR_ENOUGH = 0.15


@dataclass
class CatalogEntry:
    project_id: str
    name: str
    received: str  # 受けた日（現地の暦日 YYYY-MM-DD）
    state: str
    rating: int | None = None
    kind: str = ""
    folder: Path | None = None
    files: list[str] = field(default_factory=list)

    def lines(self) -> list[str]:
        from ai_company.secretary_console import _short

        bits = [self.state]
        if self.rating:
            bits.append(f"評価 {self.rating}/5")
        if self.kind:
            bits.append(self.kind)
        out = [f"{self.received} 「{_short(self.name, 40)}」（{'・'.join(bits)}）"]
        if self.folder is not None:
            out.append(f"    場所: {self.folder}")
        if self.files:
            out.append("    主なファイル: " + "、".join(self.files))
        return out


def _state(session: Session, project: Project) -> str:
    from ai_company.services.acceptance import accepted_at

    if project.status == ProjectStatus.CANCELLED:
        return "中止"
    if project.status == ProjectStatus.ACTIVE:
        return "進行中"
    if project.status == ProjectStatus.DONE:
        return "検収済み" if accepted_at(session, project.id) else "検収待ち"
    return str(project.status)


def _files(session: Session, project_id: str) -> list[str]:
    from ai_company.services.completion_report import _deliverable_files
    from ai_company.services.org_design import project_deliverables
    from ai_company.services.project_dirs import work_dir

    planned = project_deliverables(session, project_id)
    present = _deliverable_files(work_dir(project_id))
    picked = [f for f in planned if f in present] or present
    readme_first = sorted(picked, key=lambda f: (not f.lower().startswith("readme"), f))
    return readme_first[:_MAX_FILES]


def entry_for(session: Session, project: Project) -> CatalogEntry:
    from ai_company.services.acceptance import accepted_rating
    from ai_company.services.org_design import project_deliverable_type
    from ai_company.services.project_dirs import project_dir

    received = (
        project.created_at.replace(tzinfo=UTC).astimezone().date().isoformat()
        if project.created_at
        else "-"
    )
    return CatalogEntry(
        project_id=project.id,
        name=project.name,
        received=received,
        state=_state(session, project),
        rating=accepted_rating(session, project.id),
        kind=_TYPE_JA.get(project_deliverable_type(session, project.id), ""),
        folder=project_dir(project.id),
        files=_files(session, project.id),
    )


def search_catalog(
    session: Session,
    keyword: str = "",
    *,
    limit: int = 10,
    include_cancelled: bool = True,
    include_archived: bool = False,
) -> list[CatalogEntry]:
    """台帳（新しい順）。キーワードがあれば案件名・依頼文で絞り、無ければ似ている順.

    アーカイブした案件は ``include_archived`` のときだけ（削除した案件は出さない）。
    """
    from ai_company.services.archive import _states
    from ai_company.services.org_learning import similarity

    archived, deleted = _states(session)
    hidden = deleted if include_archived else archived | deleted
    projects = [
        p
        for p in session.scalars(select(Project).order_by(Project.created_at.desc())).all()
        if p.id not in hidden
    ]
    if not include_cancelled:
        projects = [p for p in projects if p.status != ProjectStatus.CANCELLED]
    key = " ".join(keyword.split())
    if key:
        words = key.lower().split()
        hits = [
            p
            for p in projects
            if all(w in f"{p.name}\n{p.goal or ''}".lower() for w in words)
        ]
        if not hits:
            scored = [(similarity(key, f"{p.name} {p.goal or ''}"), p) for p in projects]
            hits = [
                p for s, p in sorted(scored, key=lambda t: -t[0]) if s >= SIMILAR_ENOUGH
            ]
        projects = hits
    return [entry_for(session, p) for p in projects[: max(1, limit)]]


def catalog_lines(
    session: Session, keyword: str = "", *, limit: int = 10, include_archived: bool = False
) -> list[str]:
    entries = search_catalog(session, keyword, limit=limit, include_archived=include_archived)
    if not entries:
        if keyword:
            return [f"「{keyword}」に当たる成果物は見つかりませんでした"]
        return ["まだ案件がありません"]
    out: list[str] = []
    for e in entries:
        out += e.lines()
    return out
