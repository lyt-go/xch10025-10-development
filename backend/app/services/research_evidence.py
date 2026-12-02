"""发表佐证领域服务：把本稿实际受理、实际收到的取件登记为发表佐证。

一条佐证必须同时满足：
- 取件凭据真实存在（一次真实交付对应一个取件号）；
- 片号与取件凭据一致；
- 取件背后的授权明确关联本稿（不能借用另一篇稿的有效取件）；
- 未交付的片号（如尚未送出的甲片）不能计入。
"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.services.pickup_policy import (
    delivery_state,
    grants_for_photo,
    pickups_for_grant,
    resolve_output,
    resolve_pickup,
    resolve_photo,
    validate_pickup_evidence,
)
from app.store import store


class ResearchEvidenceService(BaseModuleService):
    MODULE = "research_evidence"
    ENTITY = "发表佐证"
    LIST_FIELDS = [
        "佐证编号", "稿件编号", "片号", "取件号", "授权用途",
        "领取人", "核验时间", "状态", "备注说明",
    ]
    REQUIRED_FIELDS = ["稿件编号", "片号", "取件号"]
    STATUS_ORDER = ["已核验"]
    ACTION_RULES = {"核验确认": "已核验"}
    OWNS_ACTION_TRANSACTION = True
    OWNS_CREATE_TRANSACTION = True

    def missing_message(self, missing: list[str]) -> str:
        return "；".join(missing)

    def _create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        with store.edit_many(self.MODULE):
            output = resolve_output(values.get("稿件编号"))
            if output is None:
                return None, [f"稿件编号「{values.get('稿件编号', '')}」未在研究成果中找到"]

            evidence, error = validate_pickup_evidence(
                int(output["id"]),
                values.get("片号"),
                values.get("取件号"),
            )
            if error:
                return None, [error]

            rows = store.rows(self.MODULE)
            entry = {
                "id": max((int(r.get("id", 0)) for r in rows), default=0) + 1,
                "佐证编号": str(values.get("佐证编号") or self._next_no(rows, "佐证编号", "ZZ")),
            }
            entry.update(evidence)
            entry.update({
                "status": "已核验",
                "pending": False,
                "abnormal": False,
            })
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
            if action != "核验确认":
                return None, f"动作「{action}」不属于{self.MODULE}可执行范围"
            # 重新核验时校验原凭据仍然存在且片号一致。
            pickup = resolve_pickup(entry.get("取件号"))
            if pickup is None:
                return None, f"取件号「{entry.get('取件号')}」已不存在，佐证不能成立"
            if str(pickup.get("片号")) != str(entry.get("片号")):
                return None, "佐证记录的片号与取件凭据不一致"
            return entry, f"{self.ENTITY}已核验，可直接回查取件号与片号"


def evidence_for_output(output_id: int) -> list[dict[str, Any]]:
    return [
        row for row in store.rows("research_evidence")
        if str(row.get("稿件编号")) == str(output_id)
    ]


def summarize_evidence(output: dict[str, Any]) -> dict[str, Any]:
    """给研究成果的发表流程提供可核验的材料清单。

    候选 = 本稿申请过的片号 + 本稿授权下的已交付取件。
    每片都单独给出是否实际交付、可用哪个取件号、授权用途。
    """
    output_id = int(output["id"])
    evidences = evidence_for_output(output_id)
    accepted = [
        {
            "取件号": row.get("取件号"),
            "片号": row.get("片号"),
            "授权用途": row.get("授权用途"),
            "领取人": row.get("领取人"),
        }
        for row in evidences
    ]
    request_keys = {str(row.get("片号")) for row in store.rows("photo_use_request")
                    if str(row.get("关联稿件")) == str(output_id)}
    grant_keys = {str(row.get("片号")) for row in store.rows("photo_pickup_grant")
                  if str(row.get("关联稿件")) == str(output_id)}
    evidence_keys = {str(row.get("片号")) for row in evidences}
    keys = request_keys | grant_keys | evidence_keys

    candidates: dict[str, dict[str, Any]] = {}
    for key in sorted(keys, key=lambda k: int(k) if k.isdigit() else k):
        photo = resolve_photo(key)
        state = delivery_state(key)
        # 已完成的领取即使之后授权被撤销，凭据仍属于本稿、仍可作佐证；
        # 撤销只阻止新的领取，不追溯抹掉历史交付。
        usable = next(
            (
                pickup
                for grant in grants_for_photo(key)
                if str(grant.get("关联稿件")) == str(output_id)
                for pickup in pickups_for_grant(grant)
            ),
            None,
        )
        candidates[key] = {
            "片号": key,
            "拍摄对象": (photo or {}).get("拍摄对象", ""),
            "实际交付": state["实际交付"],
            "交付状态": state["交付状态"],
            "取件号": usable.get("取件号") if usable else "",
            "授权用途": usable.get("授权用途") if usable else "",
            "可计入佐证": bool(usable),
        }
    for row in evidences:
        candidate = candidates.setdefault(str(row.get("片号")), {
            "片号": row.get("片号"),
        })
        candidate.update({
            "实际交付": True,
            "交付状态": "已实际交付",
            "取件号": row.get("取件号"),
            "授权用途": row.get("授权用途"),
            "可计入佐证": True,
        })

    return {
        "稿件编号": str(output_id),
        "成果标题": output.get("成果标题", ""),
        "佐证": accepted,
        "候选": list(candidates.values()),
        "可发表": bool(accepted) or any(item["可计入佐证"] for item in candidates.values()),
    }
