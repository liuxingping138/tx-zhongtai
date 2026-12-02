"""部门管理（系统管理，资源 system.departments）：公司组织架构。部门只表示人在哪，不参与权限判定。"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query
from fastapi.responses import JSONResponse
from pydantic import Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.schemas import StrictModel
from app.api.security import CurrentPrincipal, classified, require_permission
from app.application import department_leaders
from app.application import departments as service
from app.core.database import get_db_session
from app.core.http_utils import success_json
from app.domain.enums import SecurityClass

router = APIRouter()
RESOURCE = "system.departments"


class DepartmentBody(StrictModel):
    name: str = Field(min_length=1, max_length=service.NAME_MAX_LENGTH, description="部门名称")
    parent_id: uuid.UUID | None = Field(default=None, description="上级部门；不填为顶层部门")
    sort_order: int = Field(default=0, ge=0, le=99999, description="同一上级下按它从小到大排")
    status: str = Field(default="active", pattern="^(active|disabled)$", description="停用后不能再把人放进去")
    leader_id: uuid.UUID | None = Field(default=None, description="部门负责人；不填为未设置")

    def to_input(self) -> service.DepartmentInput:
        return service.DepartmentInput(
            name=self.name,
            parent_id=self.parent_id,
            sort_order=self.sort_order,
            status=self.status,
            leader_id=self.leader_id,
        )


class DepartmentUpdateBody(DepartmentBody):
    version: int = Field(ge=1)


@router.get("/departments")
@classified(SecurityClass.RESOURCE_AUTHORIZED)
async def list_departments(
    _: CurrentPrincipal = Depends(require_permission(RESOURCE, "list")),
    session: AsyncSession = Depends(get_db_session, scope="function"),
) -> JSONResponse:
    return success_json(await service.list_departments(session))


@router.get("/departments/leader-options")
@classified(SecurityClass.RESOURCE_AUTHORIZED)
async def department_leader_options(
    keyword: str = Query(default="", max_length=64),
    _: CurrentPrincipal = Depends(require_permission(RESOURCE, "list")),
    session: AsyncSession = Depends(get_db_session, scope="function"),
) -> JSONResponse:
    return success_json({"items": await department_leaders.leader_options(session, keyword)})


@router.post("/departments")
@classified(SecurityClass.RESOURCE_AUTHORIZED)
async def create_department(
    body: DepartmentBody,
    principal: CurrentPrincipal = Depends(require_permission(RESOURCE, "create")),
    session: AsyncSession = Depends(get_db_session, scope="function"),
) -> JSONResponse:
    return success_json(
        await service.create_department(session, actor=principal.user, data=body.to_input()), status_code=201
    )


@router.put("/departments/{department_id}")
@classified(SecurityClass.RESOURCE_AUTHORIZED)
async def update_department(
    department_id: uuid.UUID,
    body: DepartmentUpdateBody,
    principal: CurrentPrincipal = Depends(require_permission(RESOURCE, "update")),
    session: AsyncSession = Depends(get_db_session, scope="function"),
) -> JSONResponse:
    return success_json(
        await service.update_department(
            session, actor=principal.user, department_id=department_id, data=body.to_input(), version=body.version
        )
    )


@router.delete("/departments/{department_id}")
@classified(SecurityClass.RESOURCE_AUTHORIZED)
async def delete_department(
    department_id: uuid.UUID,
    principal: CurrentPrincipal = Depends(require_permission(RESOURCE, "delete")),
    session: AsyncSession = Depends(get_db_session, scope="function"),
) -> JSONResponse:
    await service.delete_department(session, actor=principal.user, department_id=department_id)
    return success_json({"id": str(department_id)})
