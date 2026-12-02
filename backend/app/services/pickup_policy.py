"""影像取件授权/凭据的共享规则。

这里集中放“片号怎么解析、某片是否实际交付、某次取件属于哪篇稿件”
这类跨模块判断，供影像档案、研究成果和专用取件路由复用。
所有函数都通过 store.rows 读取；在写事务里读取的是同一事务快照，
因此撤销与领取的并发判断和落盘是一致性的。
"""
from __future__ import annotations

from datetime import datetime
import re
from typing import Any

from app.store import store

GRANT_MODULE = "photo_pickup_grant"
PICKUP_MODULE = "photo_pickup"
USE_REQUEST_MODULE = "photo_use_request"
EVIDENCE_MODULE = "research_evidence"


def now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _first(values: dict[str, Any], *names: str) -> str:
    for name in names:
        value = values.get(name)
        if value is not None and str(value).strip():
            return str(value).strip()
    return ""


def resolve_photo(value: Any) -> dict[str, Any] | None:
    """把片号/影像编号/记录 id/存储路径解析成影像档案记录。"""
    text = str(value or "").strip()
    if not text:
        return None
    rows = store.rows("photo_archive")
    # 直接按记录 id 或存储路径匹配。
    for row in rows:
        if str(row.get("id")) == text or str(row.get("存储路径", "")) == text:
            return row
    # 允许“影像#1 / 原片#1 / photo#1 / P1”这类可读写法。
    match = re.search(r"\d+", text)
    if match:
        candidate = match.group(0)
        for row in rows:
            if str(row.get("id")) == candidate:
                return row
    return None


def photo_key(photo_row: dict[str, Any] | None) -> str:
    return str(photo_row.get("id")) if photo_row else ""


def resolve_output(value: Any) -> dict[str, Any] | None:
    text = str(value or "").strip()
    if not text:
        return None
    rows = store.rows("research_output")
    for row in rows:
        if str(row.get("id")) == text or str(row.get("成果标题", "")) == text:
            return row
    return None


def resolve_grant(value: Any) -> dict[str, Any] | None:
    text = str(value or "").strip()
    if not text:
        return None
    rows = store.rows(GRANT_MODULE)
    for row in rows:
        if str(row.get("id")) == text or str(row.get("授权编号", "")) == text:
            return row
    return None


def grants_for_photo(photo: Any, *, status: str | None = None) -> list[dict[str, Any]]:
    key = str(photo)
    rows = store.rows(GRANT_MODULE)
    return [
        row for row in rows
        if str(row.get("片号")) == key and (status is None or row.get("status") == status)
    ]


def pickups_for_grant(grant: dict[str, Any]) -> list[dict[str, Any]]:
    no = str(grant.get("授权编号", ""))
    return [row for row in store.rows(PICKUP_MODULE) if str(row.get("授权编号", "")) == no]


def pickups_for_photo(photo: Any) -> list[dict[str, Any]]:
    key = str(photo)
    return [row for row in store.rows(PICKUP_MODULE) if str(row.get("片号")) == key]


def resolve_pickup(value: Any) -> dict[str, Any] | None:
    text = str(value or "").strip()
    if not text:
        return None
    for row in store.rows(PICKUP_MODULE):
        if str(row.get("取件号", "")) == text or str(row.get("id")) == text:
            return row
    return None


def grant_of_pickup(pickup: dict[str, Any]) -> dict[str, Any] | None:
    return resolve_grant(pickup.get("授权编号"))


def delivery_state(photo: Any) -> dict[str, Any]:
    """一片原片当前是否已经实际送出。两个入口都用这份结果。"""
    key = str(photo)
    grants = grants_for_photo(key)
    pickups = pickups_for_photo(key)
    active = [g for g in grants if g.get("status") == "有效"]
    return {
        "片号": key,
        "photo_id": int(key) if key.isdigit() else key,
        "实际交付": bool(pickups),
        "delivered": bool(pickups),
        "交付状态": "已实际交付" if pickups else "尚未送出",
        "delivery_status": "delivered" if pickups else "not_delivered",
        "有效授权": len(active),
        "取件号": [p.get("取件号") for p in pickups],
        "pickup_numbers": [p.get("取件号") for p in pickups],
        "授权": grants,
        "取件": pickups,
    }


def next_serial(rows: list[dict[str, Any]], field: str, prefix: str) -> str:
    """按已有编号末尾数字生成下一个业务编号。"""
    largest = 0
    for row in rows:
        text = str(row.get(field, ""))
        digits = "".join(ch for ch in text if ch.isdigit())
        if digits:
            largest = max(largest, int(digits[-6:]))
    return f"{prefix}-{largest + 1:04d}"


def validate_pickup_evidence(
    output_id: int,
    photo_value: Any = None,
    pickup_value: Any = None,
) -> tuple[dict[str, Any] | None, str]:
    """校验一次取件能否作为指定稿件的发表佐证。

    条件：该次取件真实存在（实际交付）、片号与取件一致，
    且取件背后的授权明确属于本稿，不能借用另一篇稿的有效取件。
    """
    pickup = resolve_pickup(pickup_value) if pickup_value else None
    photo_row = resolve_photo(photo_value) if photo_value else None

    if pickup is None and photo_row is not None:
        # 未指定取件号时，只认属于本稿的已交付取件。
        for candidate in pickups_for_photo(photo_key(photo_row)):
            grant = grant_of_pickup(candidate)
            if grant and str(grant.get("关联稿件")) == str(output_id):
                pickup = candidate
                break
        if pickup is None:
            return None, f"片号「{photo_key(photo_row)}」尚未实际交付，不能作为本稿佐证"
    if pickup is None:
        return None, "未找到对应的取件凭据，不能把未送达的影像计入发表佐证"

    if photo_row is None:
        photo_row = resolve_photo(pickup.get("片号"))
    if photo_row is None:
        return None, f"取件号「{pickup.get('取件号')}」对应的片号不存在于影像档案"
    if str(pickup.get("片号")) != photo_key(photo_row):
        return None, f"取件号「{pickup.get('取件号')}」与片号「{photo_key(photo_row)}」不一致"

    grant = grant_of_pickup(pickup)
    if grant is None:
        return None, f"取件号「{pickup.get('取件号')}」缺少对应的取件授权，无法核验用途"
    # 凭据落库时冻结了当时的稿件归属，优先用这份历史快照；
    # 这样即使授权记录后来被改动，也不能把一次旧交付改挂到别的稿件。
    owner = pickup.get("关联稿件") or grant.get("关联稿件")
    if str(owner) != str(output_id):
        other = owner or "未关联稿件"
        return None, (
            f"取件号「{pickup.get('取件号')}」属于稿件「{other}」，"
            f"不能作为稿件「{output_id}」的发表佐证"
        )

    return {
        "稿件编号": str(output_id),
        "片号": photo_key(photo_row),
        "取件号": pickup.get("取件号"),
        "授权用途": pickup.get("授权用途") or grant.get("授权用途", ""),
        "领取人": pickup.get("领取人", ""),
        "核验时间": now_iso(),
        "备注说明": "发表前素材核验通过",
    }, ""
