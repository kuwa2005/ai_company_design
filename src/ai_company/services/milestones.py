"""長い実行の途中経過を、秘書のことばで知らせる（節目だけ）.

サイクルごとの技術的な進捗（``progress.emit``）とは別に、社長に意味のある変化だけを
「秘書: …」の 1 行で出す: 組織が立ち上がった・作業が検証を通った・差し戻しがあった・
仕上げの点検に入った・社長への確認事項が出た・リリース候補になった。
DB の状態を前回と比べるだけ（LLM は使わない）。
"""

from __future__ import annotations

from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.orm import Session

from ai_company.db.models import Project, Task
from ai_company.enums import TaskKind, TaskStatus


@dataclass
class _Snap:
    org: str = ""
    work_total: int = 0
    work_done: int = 0
    repairs: int = 0
    closures: tuple[tuple[str, str], ...] = ()  # (id, title) of every closure check so far
    questions: tuple[int, ...] = ()
    status: str = ""


@dataclass
class MilestoneTracker:
    project_id: str
    _last: _Snap | None = None
    _said: set[str] = field(default_factory=set)

    def _snap(self, session: Session) -> _Snap:
        from ai_company.services.closure_loops import CLOSURE_KINDS
        from ai_company.services.meeting_questions import numbered_meeting_questions
        from ai_company.services.org_design import org_brief_lines

        tasks = list(
            session.scalars(select(Task).where(Task.project_id == self.project_id)).all()
        )
        work = [t for t in tasks if t.kind == TaskKind.IMPLEMENTATION]
        closures = tuple((t.id, t.title) for t in tasks if t.kind in CLOSURE_KINDS)
        org = org_brief_lines(session, self.project_id)
        project = session.get(Project, self.project_id)
        return _Snap(
            org=org[0] if org else "",
            work_total=len(work),
            work_done=sum(1 for t in work if t.status == TaskStatus.DONE),
            repairs=sum(1 for t in tasks if t.kind == TaskKind.REPAIR),
            closures=closures,
            questions=tuple(n for n, _ in numbered_meeting_questions(session, self.project_id)),
            status=str(project.status) if project else "",
        )

    def update(self, session: Session) -> list[str]:
        """前回からの節目（秘書のことば）。初回は基準を取るだけで何も言わない."""
        now = self._snap(session)
        prev, self._last = self._last, now
        if prev is None:
            return []
        out: list[str] = []
        if now.org and now.org != prev.org and now.org.startswith("組織:"):
            if "設計中" not in now.org:
                out.append(f"{now.org.replace('組織:', '組織が決まりました:', 1)}")
        if now.repairs > prev.repairs:
            n = now.repairs - prev.repairs
            out.append(f"品質保証部が {n} 件を差し戻しました。担当者が直しています")
        if now.work_done > prev.work_done and now.work_total:
            out.append(
                f"作業 {now.work_done}/{now.work_total} 件が品質保証部の検証を通りました"
            )
        seen = {cid for cid, _ in prev.closures}
        started = [title for cid, title in now.closures if cid not in seen]
        if started:
            names = "」「".join(started[:3]) + ("」ほか" if len(started) > 3 else "」")
            out.append(f"仕上げの点検「{names}に入りました")
        new_q = [n for n in now.questions if n not in prev.questions]
        if new_q:
            nums = "・".join(f"#{n}" for n in new_q)
            out.append(f"社長に確認したいことが出ました（{nums}）。あとでお聞きします")
        if now.status == "DONE" and prev.status != "DONE":
            out.append("すべての点検が終わり、リリース候補になりました")
            from ai_company.services.completion_report import report_path

            report = report_path(self.project_id)
            if report is not None and report.exists():
                out.append(f"完了報告書をまとめました: {report}")
                out.append("ご確認のうえ「検収」で受け取るか、「指示 …」で手直しをお知らせください")
        return out


def announce_lines(lines: list[str]) -> None:
    from ai_company.services.progress import announce

    for line in lines:
        announce(f"秘書: {line}")
