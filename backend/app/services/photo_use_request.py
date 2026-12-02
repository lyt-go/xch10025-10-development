"""成果素材使用申请领域服务：合作方在研究成果草稿上申请使用某片原片。

申请本身只是“提出使用”，不代表已经收到文件。能否进入发表佐证，
最终取决于该片是否实际交付、以及交付凭据背后的授权是否属于本稿。
"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.services.pickup_policy import (
    delivery_state,
    now_iso,
    resolve_output,
    resolve_photo,
)
from app.store import store


class PhotoUseRequestService(BaseModuleService):
    MODULE = "photo_use_request"
    ENTITY = "素材使用申请"
    LIST_FIELDS = [
        "申请编号", "关联稿件", "片号", "申请人", "合作方",
        "申请用途", "申请时间", "状态", "备注说明",
    ]
    REQUIRED_FIELDS = ["关联稿件", "片号", "申请人"]
    STATUS_ORDER = ["待核验", "可核验", "未交付"]
    ACTION_RULES = {"重新核验": "可核验", "标记未交付": "未交付"}
    OWNS_ACTION_TRANSACTION = True

    def missing_message(self, missing: list[str]) -> str:
        return "；".join(missing)

    def _create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        output = resolve_output(values.get("关联稿件"))
        if output is None:
            return None, [f"关联稿件「{values.get('关联稿件', '')}」未在研究成果中找到"]
        photo = resolve_photo(values.get("片号"))
        if photo is None:
            return None, [f"片号「{values.get('片号', '')}」未在影像档案中找到对应原片"]
        applicant = str(values.get("申请人", "")).strip()
        if not applicant:
            return None, ["请填写申请人"]

        rows = store.rows(self.MODULE)
        entry = {
            "id": max((int(r.get("id", 0)) for r in rows), default=0) + 1,
            "申请编号": str(values.get("申请编号") or self._next_no(rows, "申请编号", "SQ")),
            "关联稿件": str(output["id"]),
            "片号": str(photo["id"]),
            "申请人": applicant,
            "合作方": str(values.get("合作方", "")).strip() or applicant,
            "申请用途": str(values.get("申请用途", "")).strip() or "本稿发表佐证",
            "申请时间": str(values.get("申请时间", "")).strip() or now_iso(),
            "状态": "待核验",
            "status": "待核验",
            "备注说明": str(values.get("备注说明", "")).strip(),
            "pending": True,
            "abnormal": False,
        }
        rows.append(entry)
        return entry, []

    @staticmethod
    def _next_no(rows: list[dict[str, Any]], field: str, prefix: str) -> str:
        largest = 0
        for row in rows:
            digits = "".join(ch for ch in str(row.get(field, "")) if ch.isdigit())
            if digits:
                largest = max(largest, int(digits[-6:]))
        return f"{prefix}-{largest + 1:04d}"

    def _run_action(self, entry_id: int, action: str):
        with store.edit(self.MODULE):
            entry = store.find(self.MODULE, entry_id)
            if entry is None:
                return None, f"{self.ENTITY} {entry_id} 不存在"
            if action not in self.ACTION_RULES:
                return None, f"动作「{action}」不属于{self.MODULE}可执行范围"

            state = delivery_state(entry.get("片号"))
            if not state["实际交付"]:
                entry["status"] = "未交付"
                entry["pending"] = True
                entry["abnormal"] = True
                return entry, (
                    f"片号「{entry.get('片号')}」尚未实际送出，申请保持未交付，"
                    "不能计入本稿发表佐证"
                )

            entry["status"] = "可核验"
            entry["pending"] = False
            entry["abnormal"] = False
            return entry, (
                f"片号「{entry.get('片号')}」已实际交付，取件号"
                f"「{'、'.join(state['取件号'])}」可进入本稿素材核验"
            )
