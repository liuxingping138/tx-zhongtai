"""资料库记录、操作日志的接口输出格式（列表、详情、预览、编辑共用）。"""

from __future__ import annotations

from typing import Any

from platform_common.clock import format_beijing

from app.common.upload_utils import format_size
from app.knowledge.domain.models import KnowledgeFile, KnowledgeOpLog
from app.knowledge.domain.scopes import KnowledgeAccess


def to_out(row: KnowledgeFile, *, is_favorited: bool, access: KnowledgeAccess) -> dict[str, Any]:
    return {
        "id": str(row.id),
        "file_name": row.file_name,
        "file_type": row.file_type,
        "operator_type": row.operator_type,
        "depart_affiliation": row.depart_affiliation,
        "industry_type": row.industry_type,
        "app_scenario": row.app_scenario,
        "market_category": row.market_category,
        "product_type": row.product_type,
        "product_sub_type": row.product_sub_type,
        "prov_name": row.prov_name,
        "data_time": row.data_time,
        "uploaded_at": format_beijing(row.uploaded_at),
        "file_suffix": row.file_suffix,
        "file_size_bytes": row.file_size_bytes,
        "file_size_display": format_size(row.file_size_bytes),
        "remark": row.remark,
        "is_defined": row.is_defined,
        "is_favorited": is_favorited,
        "can_download": access.can_download_record(row.file_type, row.industry_type),
        "can_export": access.can_export_record(row.file_type, row.industry_type),
        "can_edit": access.can_edit_record(row.file_type, row.industry_type),
        "version": row.version,
        "created_at": format_beijing(row.created_at),
        "created_by_name": row.created_by_name,
        "updated_at": format_beijing(row.updated_at),
        "updated_by_name": row.updated_by_name,
    }


def log_out(row: KnowledgeOpLog) -> dict[str, Any]:
    return {
        "id": str(row.id),
        "file_id": str(row.file_id),
        "actor_id": row.actor_id,
        "actor_name": row.actor_name,
        "op_type": row.op_type,
        "detail": row.detail,
        "created_at": format_beijing(row.created_at),
    }
