"""取件授权领域服务：按原片关闭/开启对合作方的取件许可。

授权是“领取”的前提。授权撤销会立即让该授权失去领取资格，但已经发生的
实际交付与它对应的取件凭据不会被追溯删除；凭据本身记录领取当时的授权快照，
所以撤销后仍可回查当时的许可范围、用途与领取人。
"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.services.pickup_policy import pickups_for_grant, resolve_output, resolve_photo
from app.store import store


class PhotoPickupGrantService(BaseModuleService):
    MODULE = "photo_pickup_grant"
    ENTITY = "取件授权"
    LIST_FIELDS = [
        "授权编号", "片号", "关联稿件", "合作方", "授权用途",
        "授权人", "授权时间", "状态", "备注说明",
    ]
    REQUIRED_FIELDS = ["片号", "关联稿件", "合作方", "授权用途"]
    STATUS_ORDER = ["有效", "已撤销"]
    ACTION_RULES = {"关闭授权": "已撤销", "重新开启": "有效"}
    NEGATIVE_ACTIONS = ["关闭授权"]
    # 撤销与领取共用数据库写锁，必须在本服务内开启事务后再读状态。
    OWNS_ACTION_TRANSACTION = True

    def missing_message(self, missing: list[str]) -> str:
        return "；".join(missing)

    @staticmethod
    def _grant_id() -> int:
        rows = store.rows("photo_pickup_grant")
        return max((int(r.get("id", 0)) for r in rows), default=0) + 1

    def _create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        photo = resolve_photo(values.get("片号"))
        if photo is None:
            return None, [f"片号「{values.get('片号', '')}」未在影像档案中找到对应原片"]
        output = resolve_output(values.get("关联稿件"))
        if output is None:
            return None, [f"关联稿件「{values.get('关联稿件', '')}」未在研究成果中找到对应稿件"]
        if not str(values.get("合作方", "")).strip():
            return None, ["请填写领取该原片的合作方"]
        if not str(values.get("授权用途", "")).strip():
            return None, ["请填写该授权的用途（本稿发表佐证等）"]

        rows = store.rows(self.MODULE)
        existing = [
            r for r in rows
            if str(r.get("片号")) == str(photo["id"])
            and str(r.get("关联稿件")) == str(output["id"])
            and r.get("status") == "有效"
        ]
        if existing:
            return None, [
                f"片号「{photo['id']}」对稿件「{output['id']}」已有有效授权"
                f"（{existing[0].get('授权编号')}），请先关闭后再重新授权"
            ]

        grant_no = str(values.get("授权编号") or self._next_no(rows, "授权编号", "SQ"))
        entry = {
            "id": self._grant_id(),
            "授权编号": grant_no,
            "片号": str(photo["id"]),
            "关联稿件": str(output["id"]),
            "合作方": str(values.get("合作方", "")).strip(),
            "授权用途": str(values.get("授权用途", "")).strip(),
            "授权人": str(values.get("授权人", "")).strip() or "档案管理员",
            "授权时间": str(values.get("授权时间", "")).strip(),
            "状态": "有效",
            "status": "有效",
            "备注说明": str(values.get("备注说明", "")).strip(),
            "pending": False,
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
        target = self.ACTION_RULES.get(action)
        if target is None:
            return None, f"动作「{action}」不属于{self.MODULE}可执行范围"

        # 撤销必须与领取共用同一把写锁：事务先锁库再读，保证两笔并发请求串行，
        # 不会出现“领取先读到有效授权、撤销随后落盘”的越权交付。
        with store.edit(self.MODULE):
            entry = store.find(self.MODULE, entry_id)
            if entry is None:
                return None, f"{self.ENTITY} {entry_id} 不存在"

            if action == "关闭授权":
                if entry.get("status") == "已撤销":
                    return None, f"授权「{entry.get('授权编号')}」已经关闭，不能重复撤销"
                entry["status"] = "已撤销"
                entry["撤销时间"] = entry.get("撤销时间") or ""
                entry["pending"] = False
                entry["abnormal"] = False
                # 撤销与领取并发时，撤销落库前若已有一笔真实领取先提交，
                # 那笔交付仍然成立；这里如实说明该片是否已被实际交付。
                delivered = [
                    p.get("取件号") for p in pickups_for_grant(entry)
                ]
                if delivered:
                    return entry, (
                        f"{self.ENTITY}已{action}；片号「{entry.get('片号')}」已有一笔先完成的实际领取"
                        f"（{'、'.join(delivered)}），该凭据保留可回查，撤销只拦截此后发起的领取"
                    )
                return entry, f"{self.ENTITY}已{action}，该授权不再接受新的领取"

            if action == "重新开启":
                if entry.get("status") != "已撤销":
                    return None, f"授权「{entry.get('授权编号')}」当前有效，无需重新开启"
                photo = str(entry.get("片号", ""))
                output = str(entry.get("关联稿件", ""))
                for other in store.rows(self.MODULE):
                    if (
                        other.get("id") != entry.get("id")
                        and str(other.get("片号")) == photo
                        and str(other.get("关联稿件")) == output
                        and other.get("status") == "有效"
                    ):
                        return None, (
                            f"同一片号对稿件「{output}」另有有效授权"
                            f"（{other.get('授权编号')}），请先关闭后再开启本授权"
                        )
                entry["status"] = "有效"
                entry["pending"] = False
                entry["abnormal"] = False
                return entry, f"{self.ENTITY}已{action}"

            return None, f"动作「{action}」不属于{self.MODULE}可执行范围"
