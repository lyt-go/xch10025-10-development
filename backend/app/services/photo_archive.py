"""影像档案领域服务：L7链起点(影像档案→研究成果)。拍摄对象必须关联物种登记。

新增“授权取件”相关动作：可按原片新增/关闭/重开对合作方的取件授权，
并在不改变影像整理状态的前提下，为合作方实际领取留下可回查的凭据。
"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.services.pickup_policy import grants_for_photo, resolve_grant
from app.store import store


class PhotoArchiveService(BaseModuleService):
    MODULE = "photo_archive"
    ENTITY = "影像记录"
    LIST_FIELDS = ["拍摄对象", "拍摄地点", "影像类型", "存储路径", "拍摄时间", "拍摄人", "标签信息", "备注说明"]
    REQUIRED_FIELDS = ["拍摄对象", "拍摄地点", "影像类型"]
    STATUS_ORDER = ["待整理", "已整理", "已归档", "待标注"]
    ACTION_RULES = {
        "整理归档": "已整理",
        "添加标签": "已归档",
        "标注信息": "待标注",
        "关闭取件授权": None,   # 只改授权，不改影像状态
        "确认合作方领取": None,
    }
    NEGATIVE_ACTIONS = []
    # 授权/领取会跨表写，事务由本服务开。
    OWNS_ACTION_TRANSACTION = True
    ACCEPTS_ACTION_VALUES = True

    def _run_action(self, entry_id: int, action: str, values: dict[str, Any] | None = None):
        if action not in self.ACTION_RULES:
            return None, f"动作「{action}」不属于{self.MODULE}可执行范围"

        if action in ("关闭取件授权", "确认合作方领取"):
            return self._pickup_action(entry_id, action, values or {})

        with store.edit(self.MODULE):
            return self._archive_action(entry_id, action)

    def _pickup_action(self, entry_id: int, action: str, values: dict[str, Any]):
        if action == "关闭取件授权":
            with store.edit("photo_pickup_grant"):
                entry = store.find(self.MODULE, entry_id)
                if entry is None:
                    return None, f"{self.ENTITY} {entry_id} 不存在"
                grant = resolve_grant(values.get("授权编号"))
                if grant is None:
                    # 未点名授权时，按原片关闭所有针对本片且仍有效的授权。
                    targets = [g for g in grants_for_photo(str(entry_id)) if g.get("status") == "有效"]
                else:
                    targets = [grant]
                if any(str(g.get("片号")) != str(entry_id) for g in targets):
                    return None, f"授权「{values.get('授权编号')}」不属于片号「{entry_id}」"
                closed = []
                for candidate in targets:
                    if candidate.get("status") == "有效":
                        candidate["status"] = "已撤销"
                        candidate["撤销时间"] = candidate.get("撤销时间") or ""
                        closed.append(candidate.get("授权编号"))
                if not closed:
                    return None, f"片号「{entry_id}」当前没有可关闭的有效取件授权"
                return entry, (
                    f"片号「{entry_id}」已关闭取件授权（{'、'.join(closed)}），"
                    "此后合作方发起的领取不能再取得本片"
                )

        # 确认合作方领取：原片入口代为调用取件服务，保证与成果入口同一套规则。
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在"
        from app.services.photo_pickup import PhotoPickupService

        grant = resolve_grant(values.get("授权编号"))
        grant_input = grant.get("授权编号") if grant else values.get("授权编号")
        claim_values = dict(values)
        claim_values.update({"片号": str(entry_id), "授权编号": grant_input})
        claim_values.setdefault("领取人", values.get("合作方", ""))
        pickup, errors = PhotoPickupService().claim(claim_values)
        if errors:
            return None, "；".join(errors)
        return entry, (
            f"片号「{entry_id}」已交付，取件号「{pickup.get('取件号')}」，"
            f"授权「{pickup.get('授权编号')}」用途「{pickup.get('授权用途')}」"
        )

    def _archive_action(self, entry_id: int, action: str):
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在"
        target = self.ACTION_RULES.get(action)
        if target is None:
            return None, f"动作「{action}」不属于{self.MODULE}可执行范围"

        subject = str(entry.get("拍摄对象", ""))

        if action == "整理归档":
            if not entry.get("拍摄时间"):
                return None, "请先填写拍摄时间"
            # 提取物种名以检查数据链路
            animal_name = subject.split("#")[0].strip().replace("群", "").replace("活动", "").replace("进食", "").replace("产仔", "").replace("领地标记", "").strip() if "#" in subject else subject.split("群")[0].split("活动")[0].split("进食")[0].split("产仔")[0].split("领地标记")[0].split("求偶")[0].split("饮水")[0].strip()
            species_rows = store.rows("species_register")
            if animal_name and not any(r for r in species_rows if animal_name in str(r.get("物种名称", ""))):
                entry["备注说明"] = str(entry.get("备注说明", "")) + f"（物种「{animal_name}」未在物种登记中）"

        if action == "添加标签":
            if not str(entry.get("标签信息", "")).strip():
                return None, "请先填写标签信息"

        if action == "标注信息":
            entry["pending"] = True
            entry["abnormal"] = True

        entry["status"] = target
        entry["pending"] = target not in ("已归档", "待标注")
        return entry, f"{self.ENTITY}已{action}"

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