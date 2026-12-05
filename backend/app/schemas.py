"""通用接口契约；模块字段由领域服务持有，不再为每个模块复制一份模型类。"""
from __future__ import annotations

from typing import Any, Generic, TypeVar

from pydantic import BaseModel, Field

T = TypeVar("T")


class PageResult(BaseModel, Generic[T]):
    items: list[T]
    total: int
    page: int = 1
    size: int = 20


class ActionResult(BaseModel):
    ok: bool
    message: str
    entry: dict[str, Any] | None = None


class EntryPayload(BaseModel):
    values: dict[str, Any] = Field(default_factory=dict)
    remark: str | None = None


class ActionPayload(BaseModel):
    action: str
    remark: str | None = None


class ScreenPayload(BaseModel):
    forest: str = ""
    period: str
    required: int = 0
    team_id: int | None = None


class RequestCreatePayload(BaseModel):
    关联火情: str = ""
    所属林区: str = ""
    可出勤时段: str = ""
    需求人数: int = 0
    申请席位: str = ""
    候选队伍ID: int | None = None
    候选队员: list[str] = Field(default_factory=list)
    申请内容: dict[str, Any] = Field(default_factory=dict)
    搜索条件: dict[str, Any] = Field(default_factory=dict)
    备注说明: str = ""


class HoldPayload(BaseModel):
    候选队伍ID: int
    候选队员: list[str]
    可出勤时段: str | None = None
    所属林区: str | None = None
    需求人数: int | None = None


class ReselectPayload(BaseModel):
    候选队伍ID: int
    候选队员: list[str]
    可出勤时段: str | None = None
    申请席位: str | None = None


class ReturnPayload(BaseModel):
    remark: str = ""
