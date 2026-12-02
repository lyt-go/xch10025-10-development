"""取件凭据领域服务：合作方按授权实际领取原片后留下的可回查凭证。

一次领取 = 一次真实交付。凭据只记录实际收到的片号；未被授权或撤销后
发起的领取不会取得原片，也不会记成已领取。请求丢失后重试时按原领取记录
核对幂等键，同一笔交付只保留一个凭据。

凭据落库时冻结当时的授权快照（授权编号、用途、领取人），之后授权撤销
也不会改变这份历史记录，方便回查“当时依据哪份许可、由谁领取”。
"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.services.pickup_policy import (
    grants_for_photo,
    now_iso,
    resolve_grant,
    resolve_photo,
)
from app.store import store


def _existing_pickup(photo_key: str, request_key: str) -> dict[str, Any] | None:
    if not request_key:
        return None
    for row in store.rows("photo_pickup"):
        if (
            str(row.get("片号")) == photo_key
            and str(row.get("幂等键", "")) == request_key
        ):
            return row
    return None


def _grant_is_currently_valid(grant: dict[str, Any]) -> bool:
    return grant.get("status") == "有效"


def existing_credential_error(
    existing: dict[str, Any],
    grant_no: Any,
    first: Any,
) -> tuple[dict[str, Any] | None, list[str]]:
    """已交付片号的重复领取回执，指向原凭据而不是再记一笔。"""
    return None, [
        f"片号「{existing.get('片号')}」已实际交付，原取件号「{first}」"
        f"（授权「{grant_no}」，领取人「{existing.get('领取人')}」），"
        "同一笔交付不重复生成凭据"
    ]


class PhotoPickupService(BaseModuleService):
    MODULE = "photo_pickup"
    ENTITY = "取件凭据"
    LIST_FIELDS = [
        "取件号", "片号", "授权编号", "领取人", "合作方",
        "授权用途", "领取时间", "交付状态", "备注说明",
    ]
    REQUIRED_FIELDS = ["片号", "授权编号"]
    STATUS_ORDER = ["已领取"]
    ACTION_RULES = {"确认领取": "已领取"}
    OWNS_ACTION_TRANSACTION = True
    OWNS_CREATE_TRANSACTION = True

    def _create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        return self.claim(values)

    def missing_message(self, missing: list[str]) -> str:
        return "；".join(missing)

    def claim(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        """在单个写事务里完成“校验授权→校验片号→落凭据”。

        grant 与 photo 的元数据解析放在事务内，读取的是同一快照；
        sqlite BEGIN IMMEDIATE 让撤销与领取两笔请求串行。
        """
        photo_input = values.get("片号") or values.get("影像编号") or values.get("photo")
        grant_input = values.get("授权编号") or values.get("grant")
        # 从研究成果侧领取时，同一稿件下的原片授权可直接定位，调用方不必再传授权编号。
        output_input = values.get("关联稿件") or values.get("稿件编号") or values.get("output")
        request_key = str(
            values.get("幂等键") or values.get("request_key") or values.get("idempotency_key") or ""
        ).strip()

        with store.edit_many("photo_pickup", "photo_pickup_grant"):
            photo = resolve_photo(photo_input)
            if photo is not None and not grant_input and output_input:
                for candidate in grants_for_photo(str(photo["id"])):
                    if str(candidate.get("关联稿件")) == str(output_input):
                        grant_input = candidate.get("授权编号")
                        break
            grant = resolve_grant(grant_input)
            if grant is None:
                return None, [
                    f"授权编号「{grant_input or ''}」不存在，合作方不能凭无效授权领取原片"
                ]
            if photo is None:
                return None, [f"片号「{photo_input or ''}」未在影像档案中找到对应原片"]

            photo_key = str(photo["id"])

            # 请求丢失后重试：命中原领取记录就原样返回，不再生成第二份凭据。
            existing = _existing_pickup(photo_key, request_key)
            if existing is not None:
                return existing, []

            # 同一片已经实际交付过，再来一笔不同请求不能再记成第二次领取，
            # 否则一次交付会被算成两次。
            already = next(
                (row for row in store.rows("photo_pickup") if str(row.get("片号")) == photo_key),
                None,
            )
            if already is not None:
                first = already.get("取件号")
                grant_no = already.get("授权编号")
                return existing_credential_error(already, grant_no, first)

            if str(grant.get("片号")) != photo_key:
                return None, [
                    f"授权「{grant.get('授权编号')}」只覆盖片号「{grant.get('片号')}」，"
                    f"不能用于领取片号「{photo_key}」"
                ]
            if not _grant_is_currently_valid(grant):
                return None, [
                    f"授权「{grant.get('授权编号')}」已于撤销后失效，本次领取不能取得片号「{photo_key}」"
                ]

            grant_owner = str(grant.get("合作方", "")).strip()
            claimant = str(values.get("领取人") or values.get("合作方") or "").strip()
            if not claimant:
                return None, ["请填写领取人（合作方）"]
            if grant_owner and claimant != grant_owner:
                return None, [
                    f"领取人「{claimant}」与授权合作方「{grant_owner}」不一致，不能领取"
                ]

            picked_at = str(values.get("领取时间", "")).strip() or now_iso()
            pickup = {
                "id": max((int(r.get("id", 0)) for r in store.rows("photo_pickup")), default=0) + 1,
                "取件号": self._next_no(store.rows("photo_pickup"), "取件号", "QJ"),
                "片号": photo_key,
                "影像编号": photo_key,
                "授权编号": str(grant.get("授权编号")),
                "领取人": claimant,
                "合作方": claimant,
                "授权用途": str(grant.get("授权用途", "")),
                "关联稿件": str(grant.get("关联稿件", "")),
                "授权状态快照": str(grant.get("status", "")),
                "领取时间": picked_at,
                "交付状态": "已领取",
                "幂等键": request_key,
                "备注说明": str(values.get("备注说明", "")).strip(),
                "status": "已领取",
                "pending": False,
                "abnormal": False,
            }
            store.rows("photo_pickup").append(pickup)
            return pickup, []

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
            if action != "确认领取":
                return None, f"动作「{action}」不属于{self.MODULE}可执行范围"
            return entry, f"{self.ENTITY}已确认领取，凭据可回查"
