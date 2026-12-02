"""影像取件专用接口：从影像档案侧与研究成果侧核对同一片是否实际交付。

两个入口读的是同一份授权/取件数据：
- 影像档案口径 GET /api/photo-pickup/photo/{photo_id}/delivery
- 研究成果口径 GET /api/photo-pickup/output/{output_id}/delivery
这样无论从哪边发起，都能判定某片“已实际交付 / 尚未送出”。
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException

from app.schemas import ActionResult, EntryPayload
from app.services import service_for
from app.services.pickup_policy import (
    delivery_state,
    grants_for_photo,
    pickups_for_grant,
    resolve_output,
    resolve_photo,
)
from app.services.photo_pickup import PhotoPickupService
from app.services.research_evidence import summarize_evidence
from app.store import store

router = APIRouter(prefix="/api/photo-pickup", tags=["影像取件"])


def _photo_state(photo_id: Any) -> tuple[dict[str, Any], dict[str, Any]]:
    photo = resolve_photo(photo_id)
    if photo is None:
        raise HTTPException(status_code=404, detail=f"影像档案中未找到片号 {photo_id}")
    return photo, delivery_state(str(photo["id"]))


def _grant_summary(grants: list[dict[str, Any]], output_id: str | None = None) -> list[dict[str, Any]]:
    result = []
    for grant in grants:
        if output_id is not None and str(grant.get("关联稿件")) != output_id:
            continue
        result.append({
            "授权编号": grant.get("授权编号"),
            "状态": grant.get("status"),
            "合作方": grant.get("合作方"),
            "授权用途": grant.get("授权用途"),
            "关联稿件": grant.get("关联稿件"),
            "取件": [
                {
                    "取件号": pickup.get("取件号"),
                    "领取人": pickup.get("领取人"),
                    "领取时间": pickup.get("领取时间"),
                }
                for pickup in pickups_for_grant(grant)
            ],
        })
    return result


def _photo_view(key: str, output_id: str | None = None) -> dict[str, Any]:
    photo, state = _photo_state(key)
    return {
        "片号": str(photo["id"]),
        "拍摄对象": photo.get("拍摄对象", ""),
        "实际交付": state["实际交付"],
        "交付状态": state["交付状态"],
        "取件号": state["取件号"],
        "授权": _grant_summary(grants_for_photo(str(photo["id"])), output_id),
        "取件": state["取件"],
    }


@router.get("/photo/{photo_id}/delivery")
def photo_delivery(photo_id: str, output_id: str | None = None) -> dict[str, Any]:
    """影像档案入口：核对某片是否实际交付，并给出可回查的取件号。"""
    view = _photo_view(photo_id, output_id)
    return {"入口": "photo_archive", **view}


@router.get("/output/{output_id}/delivery")
def output_delivery(output_id: str) -> dict[str, Any]:
    """研究成果入口：列出本稿涉及每片是否实际交付，未送出的片不会记已领取。"""
    output = resolve_output(output_id)
    if output is None:
        raise HTTPException(status_code=404, detail=f"研究成果中未找到稿件 {output_id}")
    oid = str(output["id"])

    photo_keys: set[str] = set()
    for grant in store.rows("photo_pickup_grant"):
        if str(grant.get("关联稿件")) == oid:
            photo_keys.add(str(grant.get("片号")))
    for request in store.rows("photo_use_request"):
        if str(request.get("关联稿件")) == oid:
            photo_keys.add(str(request.get("片号")))
    for evidence in store.rows("research_evidence"):
        if str(evidence.get("稿件编号")) == oid:
            photo_keys.add(str(evidence.get("片号")))

    items = [_photo_view(key, oid) for key in sorted(photo_keys, key=lambda k: int(k) if k.isdigit() else k)]
    return {
        "入口": "research_output",
        "稿件编号": oid,
        "成果标题": output.get("成果标题", ""),
        "片": items,
        "已交付片号": [item["片号"] for item in items if item["实际交付"]],
    }


@router.get("/output/{output_id}/evidence")
def output_evidence(output_id: str) -> dict[str, Any]:
    """发表后回查：实际受理的取件号、片号与授权用途。"""
    output = resolve_output(output_id)
    if output is None:
        raise HTTPException(status_code=404, detail=f"研究成果中未找到稿件 {output_id}")
    summary = summarize_evidence(output)
    summary["已发表"] = output.get("status") in ("已发表", "已引用") or output.get("发表状态") == "已发表"
    if output.get("发表佐证取件号"):
        summary["发表登记"] = {
            "取件号": output.get("发表佐证取件号", "").split("、"),
            "片号": output.get("发表佐证片号", "").split("、"),
            "授权用途": output.get("发表佐证授权用途", ""),
        }
    return summary


@router.post("/photo/{photo_id}/claim")
def claim_by_photo(photo_id: str, payload: EntryPayload) -> ActionResult:
    """按原片发起领取；撤销生效后这里不会生成凭据。"""
    service: PhotoPickupService = service_for("photo_pickup")  # type: ignore[assignment]
    values = dict(payload.values)
    values.setdefault("片号", photo_id)
    values.setdefault("领取人", values.get("合作方", ""))
    entry, errors = service.claim(values)
    if errors:
        return ActionResult(ok=False, message="；".join(errors))
    return ActionResult(
        ok=True,
        message=(
            f"片号「{entry.get('片号')}」已交付，取件号「{entry.get('取件号')}」，"
            f"授权「{entry.get('授权编号')}」用途「{entry.get('授权用途')}」"
        ),
        entry=entry,
    )


@router.post("/output/{output_id}/claim")
def claim_by_output(output_id: str, payload: EntryPayload) -> ActionResult:
    """合作方从研究成果草稿发起领取；片号须在授权范围内且授权有效。"""
    output = resolve_output(output_id)
    if output is None:
        return ActionResult(ok=False, message=f"研究成果中未找到稿件 {output_id}")
    service: PhotoPickupService = service_for("photo_pickup")  # type: ignore[assignment]
    values = dict(payload.values)
    values["关联稿件"] = str(output["id"])
    values.setdefault("领取人", values.get("合作方", ""))
    entry, errors = service.claim(values)
    if errors:
        return ActionResult(ok=False, message="；".join(errors))
    return ActionResult(
        ok=True,
        message=(
            f"片号「{entry.get('片号')}」已交付，取件号「{entry.get('取件号')}」，"
            f"可回查授权「{entry.get('授权编号')}」与领取人「{entry.get('领取人')}」"
        ),
        entry=entry,
    )
