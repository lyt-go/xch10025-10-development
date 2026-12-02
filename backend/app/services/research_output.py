"""研究成果领域服务：L7链终点+L8链中间节点(影像→研究成果→年度总结)。"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.services.pickup_policy import validate_pickup_evidence
from app.store import store


class ResearchOutputService(BaseModuleService):
    MODULE = "research_output"
    ENTITY = "研究产出"
    LIST_FIELDS = ["成果标题", "研究主题", "作者团队", "发表渠道", "发表年份", "引用次数", "登记人", "备注说明"]
    REQUIRED_FIELDS = ["成果标题", "研究主题", "作者团队"]
    STATUS_ORDER = ["待登记", "已登记", "已发表", "已引用"]
    ACTION_RULES = {"确认登记": "已登记", "标记发表": "已发表", "记录引用": "已引用"}
    NEGATIVE_ACTIONS = []
    # 标记发表要同时写研究成果与发表佐证，事务由本服务自己开。
    OWNS_ACTION_TRANSACTION = True
    ACCEPTS_ACTION_VALUES = True

    def missing_message(self, missing: list[str]) -> str:
        return "；".join(missing)

    def _run_action(self, entry_id: int, action: str, evidence_values: dict[str, Any] | None = None) -> tuple[dict[str, Any] | None, str]:
        if action not in self.ACTION_RULES:
            return None, f"动作「{action}」不属于{self.MODULE}可执行范围"

        # 标记发表要跨 research_output 与 research_evidence 两表原子落盘；
        # 其余动作仍走单模块事务。这里统一在锁内重读条目，避免锁外快照过期。
        with store.edit_many(self.MODULE, "research_evidence"):
            entry = store.find(self.MODULE, entry_id)
            if entry is None:
                return None, f"{self.ENTITY} {entry_id} 不存在"

            if action == "标记发表":
                if not entry.get("发表年份"):
                    return None, "请先填写发表年份"
                if not str(entry.get("发表渠道", "")).strip():
                    return None, "请先填写发表渠道"
                ok, evidence, message = self._register_evidence(entry, evidence_values)
                if not ok:
                    return None, message
                evidence_rows = store.rows("research_evidence")
                for item in evidence:
                    if any(
                        row.get("稿件编号") == item["稿件编号"]
                        and row.get("取件号") == item["取件号"]
                        for row in evidence_rows
                    ):
                        continue
                    next_id = max((int(r.get("id", 0)) for r in evidence_rows), default=0) + 1
                    evidence_rows.append({
                        "id": next_id,
                        "佐证编号": f"ZZ-{next_id:04d}",
                        **item,
                        "status": "已核验",
                        "pending": False,
                        "abnormal": False,
                    })
                entry["发表佐证取件号"] = "、".join(e["取件号"] for e in evidence)
                entry["发表佐证片号"] = "、".join(e["片号"] for e in evidence)
                entry["发表佐证授权用途"] = "、".join(sorted({e["授权用途"] for e in evidence if e["授权用途"]}))
                entry["影像佐证"] = evidence
                year = str(entry.get("发表年份", ""))
                if year.isdigit() and int(year) > 2026:
                    entry["备注说明"] = str(entry.get("备注说明", "")) + "（预发表）"

            if action == "记录引用":
                if not str(entry.get("引用次数", "")):
                    return None, "请填写引用次数"

            entry["status"] = self.ACTION_RULES[action]
            entry["pending"] = entry["status"] not in ("已发表", "已引用")
            entry["abnormal"] = False
            return entry, f"{self.ENTITY}已{action}"

    def _register_evidence(
        self,
        entry: dict[str, Any],
        evidence_values: dict[str, Any] | None,
    ) -> tuple[bool, list[dict[str, Any]], str]:
        """发表前只收本稿、且实际收到的影像作为佐证。

        - 显式传入取件号/片号时逐个校验（属于本稿、真实交付、片号一致）。
        - 未传入时，自动采用本稿已受理的取件；若本稿申请过影像但一片都
          未实际交付，则拒绝发表，不把未送出的片号算作佐证。
        """
        from app.services.research_evidence import evidence_for_output
        from app.services.pickup_policy import grants_for_photo, pickups_for_grant

        output_id = int(entry["id"])
        output_key = str(output_id)
        selected: list[dict[str, Any]] = []
        seen: set[str] = set()

        if evidence_values:
            picks = evidence_values.get("取件号") or evidence_values.get("取件") or []
            if isinstance(picks, str):
                picks = [part.strip() for part in picks.replace("，", "、").split("、") if part.strip()]
            for pick in picks:
                evidence, error = validate_pickup_evidence(output_id, None, pick)
                if error:
                    return False, [], error
                if evidence["取件号"] not in seen:
                    seen.add(evidence["取件号"])
                    selected.append(evidence)
        else:
            # 未显式指定时，自动采用本稿授权下所有实际交付的取件；
            # 未送达的片号不会出现在取件表里，因此不会被计入。
            for grant in store.rows("photo_pickup_grant"):
                if str(grant.get("关联稿件")) != output_key:
                    continue
                for pickup in pickups_for_grant(grant):
                    evidence, error = validate_pickup_evidence(
                        output_id, pickup.get("片号"), pickup.get("取件号"))
                    if not error and evidence["取件号"] not in seen:
                        seen.add(evidence["取件号"])
                        selected.append(evidence)

        for existing in evidence_for_output(output_id):
            if existing.get("取件号") in seen:
                continue
            evidence, error = validate_pickup_evidence(
                output_id, existing.get("片号"), existing.get("取件号"))
            if not error:
                seen.add(evidence["取件号"])
                selected.append(evidence)

        if not selected:
            requested = [
                row for row in store.rows("photo_use_request")
                if str(row.get("关联稿件")) == output_key
            ] + [
                row for row in store.rows("photo_pickup_grant")
                if str(row.get("关联稿件")) == output_key
            ]
            if requested:
                return False, [], (
                    "本稿申请的影像尚未实际交付，不能把未送达的片号计入发表佐证；"
                    "请等待合作方实际领取后再标记发表"
                )
        return True, selected, ""

    def _create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        missing = [f for f in self.REQUIRED_FIELDS if not str(values.get(f, "")).strip()]
        if missing:
            return None, missing
        rows = store.rows(self.MODULE)
        entry = {"id": max((int(row.get("id", 0)) for row in rows), default=0) + 1}
        entry.update({field: values.get(field) for field in self.LIST_FIELDS})
        entry["status"] = self.STATUS_ORDER[0]
        entry["pending"] = True
        entry["abnormal"] = False
        rows.append(entry)
        return entry, []