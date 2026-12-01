"""随代码发布的资源 / 动作 / 菜单清单。

未交付业务资源 published=false。码表与政策三个子模块已按用户提供的 Excel 发布。
清单同步必须幂等。
"""

from __future__ import annotations

from app.domain.catalog_types import ActionSpec, MenuSpec, ResourceSpec
from app.domain.enums import GrantLevel, NodeType
from app.domain.thinktank_catalog import (
    RETIRED_THINKTANK_ACTIONS,
    THINKTANK_ACTION_SPECS,
    THINKTANK_MENU_SPECS,
    THINKTANK_RESOURCE_SPECS,
)

# 已下线的资源：同步清单时连同它的菜单、授权和动作一起清掉，否则角色权限页还会列出已不存在的模块。
# 只放真正下线的编码；改名用迁移原地改，不能写在这里，否则授权会被删掉。
RETIRED_RESOURCE_CODES: tuple[str, ...] = (
    # 多轮对话：上线以来只被调过两次，和模板、打标主线无关（2026-11-03 删）
    "ai.chat",
    # 访问白名单先放在智库下，同日改到系统管理（system.ip_whitelist），按用户 + IP 开通（2026-11-27）
    "thinktank.ip_whitelist",
)
# 已下线的动作（资源还在）：同步清单时删掉，角色权限页不再列出。
RETIRED_ACTIONS: tuple[tuple[str, str], ...] = (
    # 新增场景改成在「新增场景审核」里按场景决定，解读列表不再有「同步新增场景」
    ("policy.interpretations", "sync_scenarios"),
    # 基础标签、政策解读都是 AI 打标从源库读来的，没有手工新增，只留导入
    ("policy.base_tags", "create"),
    ("policy.interpretations", "create"),
    *RETIRED_THINKTANK_ACTIONS,
)

_THINKTANK_CODEBOOK_RESOURCES: tuple[tuple[str, str, int, str, int], ...] = (
    ("codebook.thinktank_file_types", "文件类别码表", 54, "codebook-thinktank-file-types", 521),
    ("codebook.thinktank_departments", "客户部门归属码表", 55, "codebook-thinktank-departments", 522),
    ("codebook.thinktank_industries", "行业类别码表", 56, "codebook-thinktank-industries", 523),
    ("codebook.thinktank_product_types", "产品类别码表", 57, "codebook-thinktank-product-types", 524),
    ("codebook.thinktank_provinces", "省份码表", 58, "codebook-thinktank-provinces", 525),
    ("codebook.thinktank_market_categories", "市场类别码表", 59, "codebook-thinktank-market-categories", 526),
)


def _thinktank_codebook_actions(resource_code: str) -> tuple[ActionSpec, ...]:
    return (
        ActionSpec(resource_code, "list", GrantLevel.READ),
        ActionSpec(resource_code, "export", GrantLevel.EXPORT),
        ActionSpec(resource_code, "create", GrantLevel.MANAGE),
        ActionSpec(resource_code, "update", GrantLevel.MANAGE),
        ActionSpec(resource_code, "delete", GrantLevel.MANAGE),
        ActionSpec(resource_code, "import", GrantLevel.MANAGE),
    )


RESOURCE_SPECS: tuple[ResourceSpec, ...] = (
    ResourceSpec("overview", "概览", "audit-service", NodeType.DIRECTORY, True, 5),
    ResourceSpec("overview.dashboard", "平台概览", "audit-service", NodeType.RESOURCE, True, 6, "overview"),
    ResourceSpec("system", "系统管理", "iam-service", NodeType.DIRECTORY, True, 10),
    ResourceSpec("system.users", "用户管理", "iam-service", NodeType.RESOURCE, True, 11, "system"),
    ResourceSpec("system.departments", "部门管理", "iam-service", NodeType.RESOURCE, True, 19, "system"),
    ResourceSpec("system.roles", "角色与权限", "iam-service", NodeType.RESOURCE, True, 12, "system"),
    ResourceSpec("system.permissions", "权限分配", "iam-service", NodeType.RESOURCE, True, 13, "system"),
    ResourceSpec("system.scheduler", "任务调度", "policy-service", NodeType.RESOURCE, True, 15, "system"),
    ResourceSpec("system.audit", "操作日志", "iam-service", NodeType.RESOURCE, True, 14, "system"),
    # 访问白名单：限定公司网络的模块（目前是智库），别处要管理员给这个人按 IP 开有时效的白名单。
    ResourceSpec("system.ip_whitelist", "访问白名单", "iam-service", NodeType.RESOURCE, True, 16, "system"),
    ResourceSpec("policy", "政策", "policy-service", NodeType.DIRECTORY, True, 20),
    ResourceSpec("policy.sources", "信源管理", "policy-service", NodeType.RESOURCE, True, 21, "policy"),
    ResourceSpec("policy.crawler_monitoring", "爬虫监测", "policy-service", NodeType.RESOURCE, True, 22, "policy"),
    ResourceSpec("policy.interpretations", "政策解读列表", "policy-service", NodeType.RESOURCE, True, 23, "policy"),
    # AI 解读出的新场景按场景归成候选，在这里采纳、合并或驳回；采纳、合并还要码表可管理。
    ResourceSpec("policy.scenario_candidates", "新增场景审核", "policy-service", NodeType.RESOURCE, True, 24, "policy"),
    ResourceSpec("policy.base_tags", "政策基础标签表", "policy-service", NodeType.RESOURCE, True, 25, "policy"),
    # 给领导看的按周、按省配置栏目数；有管理能力才能手动同步规则表。
    ResourceSpec("policy.crawler_config", "爬虫配置统计", "policy-service", NodeType.RESOURCE, True, 26, "policy"),
    # 政策 AI 打标会花钱：改任务设置和每日费用上限、启用或改时间、立即执行，在任务调度之外单独授权。没有菜单。
    ResourceSpec("policy.ai_tagging", "政策AI打标", "policy-service", NodeType.RESOURCE, True, 27, "policy"),
    ResourceSpec("customer", "客户", "customer-service", NodeType.RESOURCE, False, 30),
    ResourceSpec("tender", "招中标", "tender-service", NodeType.DIRECTORY, True, 40),
    ResourceSpec("tender.statistics", "招标统计分析", "tender-service", NodeType.RESOURCE, True, 41, "tender"),
    ResourceSpec("tender.purchaser", "招标基础数据", "tender-service", NodeType.RESOURCE, True, 42, "tender"),
    ResourceSpec("tender.winbid", "中标基础数据", "tender-service", NodeType.RESOURCE, True, 43, "tender"),
    ResourceSpec("codebook", "码表管理", "codebook-service", NodeType.DIRECTORY, True, 50),
    # 码表按业务归属分两组，和左侧菜单「数据字典」「智库码表」一致；叶子编码不变，同步清单只改 parent_id，已有授权不丢。
    ResourceSpec("codebook.dictionary", "数据字典", "codebook-service", NodeType.DIRECTORY, True, 510, "codebook"),
    ResourceSpec("codebook.thinktank", "智库码表", "codebook-service", NodeType.DIRECTORY, True, 520, "codebook"),
    ResourceSpec(
        "codebook.policy_types", "政策类型码表", "codebook-service", NodeType.RESOURCE, True, 51, "codebook.dictionary"
    ),
    ResourceSpec(
        "codebook.scenarios", "行业场景码表", "codebook-service", NodeType.RESOURCE, True, 52, "codebook.dictionary"
    ),
    ResourceSpec(
        "codebook.area_codes", "省市区码表", "codebook-service", NodeType.RESOURCE, True, 53, "codebook.dictionary"
    ),
    *(
        ResourceSpec(code, name, "codebook-service", NodeType.RESOURCE, True, sort_order, "codebook.thinktank")
        for code, name, sort_order, _, _ in _THINKTANK_CODEBOOK_RESOURCES
    ),
    *THINKTANK_RESOURCE_SPECS,
    ResourceSpec("ai", "AI提问", "ai-service", NodeType.DIRECTORY, True, 60),
    ResourceSpec("ai.prompts", "提示词模板", "ai-service", NodeType.RESOURCE, True, 61, "ai"),
    ResourceSpec("ai.batch_runs", "批量任务", "ai-service", NodeType.RESOURCE, True, 62, "ai"),
    ResourceSpec("ai.models", "模型配置", "ai-service", NodeType.RESOURCE, True, 64, "ai"),
    # 模板类型：不是菜单，是数据范围。查看档能看到这类模板和批量历史，有管理能力才能新建、修改、试发、运行。
    ResourceSpec("ai.category.policy", "政策类模板", "ai-service", NodeType.RESOURCE, True, 65, "ai"),
    ResourceSpec("ai.category.customer", "客户类模板", "ai-service", NodeType.RESOURCE, True, 66, "ai"),
    ResourceSpec("ai.category.tender", "招投标类模板", "ai-service", NodeType.RESOURCE, True, 67, "ai"),
    # 上线后模板进定时任务、按真实数据花钱，只给管理员；业务人员能改模板但不能上线。不是菜单，按钮在提问配置页。
    ResourceSpec("ai.releases", "模板上线", "ai-service", NodeType.RESOURCE, True, 68, "ai"),
    # 所有模型调用的花费（批量提问、定时打标、试发、多轮对话），只读。
    ResourceSpec("ai.billing", "费用账单", "ai-service", NodeType.RESOURCE, True, 69, "ai"),
)

ACTION_SPECS: tuple[ActionSpec, ...] = (
    ActionSpec("overview.dashboard", "list", GrantLevel.READ),
    ActionSpec("overview.dashboard", "read", GrantLevel.READ),
    ActionSpec("overview.dashboard", "export", GrantLevel.EXPORT),
    ActionSpec("tender.statistics", "list", GrantLevel.READ),
    ActionSpec("tender.purchaser", "list", GrantLevel.READ),
    ActionSpec("tender.purchaser", "read", GrantLevel.READ),
    ActionSpec("tender.purchaser", "export", GrantLevel.EXPORT),
    ActionSpec("tender.winbid", "list", GrantLevel.READ),
    ActionSpec("tender.winbid", "read", GrantLevel.READ),
    ActionSpec("tender.winbid", "export", GrantLevel.EXPORT),
    ActionSpec("system.scheduler", "list", GrantLevel.READ),
    ActionSpec("system.scheduler", "update", GrantLevel.MANAGE),
    ActionSpec("system.scheduler", "execute", GrantLevel.MANAGE),
    ActionSpec("system.users", "list", GrantLevel.READ),
    ActionSpec("system.users", "read", GrantLevel.READ),
    ActionSpec("system.users", "create", GrantLevel.MANAGE),
    ActionSpec("system.users", "update", GrantLevel.MANAGE),
    ActionSpec("system.users", "reset_password", GrantLevel.MANAGE),
    ActionSpec("system.users", "revoke_sessions", GrantLevel.MANAGE),
    ActionSpec("system.users", "delete", GrantLevel.MANAGE),
    ActionSpec("system.users", "export", GrantLevel.EXPORT),
    ActionSpec("system.users", "import", GrantLevel.MANAGE),
    ActionSpec("system.departments", "list", GrantLevel.READ),
    ActionSpec("system.departments", "create", GrantLevel.MANAGE),
    ActionSpec("system.departments", "update", GrantLevel.MANAGE),
    ActionSpec("system.departments", "delete", GrantLevel.MANAGE),
    ActionSpec("system.ip_whitelist", "list", GrantLevel.READ),
    ActionSpec("system.ip_whitelist", "create", GrantLevel.MANAGE),
    ActionSpec("system.ip_whitelist", "update", GrantLevel.MANAGE),
    ActionSpec("system.ip_whitelist", "delete", GrantLevel.MANAGE),
    ActionSpec("system.roles", "list", GrantLevel.READ),
    ActionSpec("system.roles", "read", GrantLevel.READ),
    ActionSpec("system.roles", "create", GrantLevel.MANAGE),
    ActionSpec("system.roles", "update", GrantLevel.MANAGE),
    ActionSpec("system.permissions", "read", GrantLevel.READ),
    ActionSpec("system.permissions", "grant", GrantLevel.MANAGE),
    ActionSpec("system.audit", "list", GrantLevel.READ),
    ActionSpec("system.audit", "read", GrantLevel.READ),
    ActionSpec("codebook.policy_types", "list", GrantLevel.READ),
    ActionSpec("codebook.policy_types", "read", GrantLevel.READ),
    ActionSpec("codebook.policy_types", "export", GrantLevel.EXPORT),
    ActionSpec("codebook.policy_types", "create", GrantLevel.MANAGE),
    ActionSpec("codebook.policy_types", "update", GrantLevel.MANAGE),
    ActionSpec("codebook.policy_types", "import", GrantLevel.MANAGE),
    ActionSpec("codebook.scenarios", "list", GrantLevel.READ),
    ActionSpec("codebook.scenarios", "read", GrantLevel.READ),
    ActionSpec("codebook.scenarios", "export", GrantLevel.EXPORT),
    ActionSpec("codebook.scenarios", "create", GrantLevel.MANAGE),
    ActionSpec("codebook.scenarios", "update", GrantLevel.MANAGE),
    ActionSpec("codebook.scenarios", "import", GrantLevel.MANAGE),
    ActionSpec("codebook.area_codes", "list", GrantLevel.READ),
    ActionSpec("codebook.area_codes", "read", GrantLevel.READ),
    ActionSpec("codebook.area_codes", "export", GrantLevel.EXPORT),
    ActionSpec("codebook.area_codes", "resolve", GrantLevel.READ),
    ActionSpec("codebook.area_codes", "create", GrantLevel.MANAGE),
    ActionSpec("codebook.area_codes", "update", GrantLevel.MANAGE),
    ActionSpec("codebook.area_codes", "import", GrantLevel.MANAGE),
    *(action for code, _, _, _, _ in _THINKTANK_CODEBOOK_RESOURCES for action in _thinktank_codebook_actions(code)),
    ActionSpec("policy.sources", "list", GrantLevel.READ),
    ActionSpec("policy.sources", "read", GrantLevel.READ),
    ActionSpec("policy.sources", "export", GrantLevel.EXPORT),
    ActionSpec("policy.sources", "create", GrantLevel.MANAGE),
    ActionSpec("policy.sources", "update", GrantLevel.MANAGE),
    ActionSpec("policy.sources", "import", GrantLevel.MANAGE),
    ActionSpec("policy.sources", "purge", GrantLevel.MANAGE),
    ActionSpec("policy.crawler_monitoring", "list", GrantLevel.READ),
    ActionSpec("policy.crawler_monitoring", "export", GrantLevel.EXPORT),
    ActionSpec("policy.crawler_config", "list", GrantLevel.READ),
    ActionSpec("policy.crawler_config", "export", GrantLevel.EXPORT),
    ActionSpec("policy.crawler_config", "sync", GrantLevel.MANAGE),
    ActionSpec("policy.base_tags", "list", GrantLevel.READ),
    ActionSpec("policy.base_tags", "read", GrantLevel.READ),
    ActionSpec("policy.base_tags", "export", GrantLevel.EXPORT),
    ActionSpec("policy.base_tags", "update", GrantLevel.MANAGE),
    ActionSpec("policy.base_tags", "import", GrantLevel.MANAGE),
    ActionSpec("policy.interpretations", "list", GrantLevel.READ),
    ActionSpec("policy.interpretations", "read", GrantLevel.READ),
    ActionSpec("policy.interpretations", "export", GrantLevel.EXPORT),
    ActionSpec("policy.interpretations", "update", GrantLevel.MANAGE),
    ActionSpec("policy.interpretations", "import", GrantLevel.MANAGE),
    ActionSpec("policy.scenario_candidates", "list", GrantLevel.READ),
    ActionSpec("policy.scenario_candidates", "read", GrantLevel.READ),
    # 采纳、合并、驳回、改判：采纳和合并写的是码表，接口另外要码表的「更新」
    ActionSpec("policy.scenario_candidates", "decide", GrantLevel.MANAGE),
    ActionSpec("policy.ai_tagging", "update", GrantLevel.MANAGE),
    ActionSpec("policy.ai_tagging", "execute", GrantLevel.MANAGE),
    # 试发、批量运行会调用大模型产生费用，要「管理」能力。
    ActionSpec("ai.prompts", "list", GrantLevel.READ),
    ActionSpec("ai.prompts", "export", GrantLevel.EXPORT),
    ActionSpec("ai.prompts", "create", GrantLevel.MANAGE),
    ActionSpec("ai.prompts", "update", GrantLevel.MANAGE),
    ActionSpec("ai.prompts", "delete", GrantLevel.MANAGE),
    ActionSpec("ai.prompts", "ask", GrantLevel.MANAGE),
    ActionSpec("ai.batch_runs", "list", GrantLevel.READ),
    ActionSpec("ai.batch_runs", "export", GrantLevel.EXPORT),
    ActionSpec("ai.batch_runs", "run", GrantLevel.MANAGE),
    ActionSpec("ai.batch_runs", "stop", GrantLevel.MANAGE),
    ActionSpec("ai.batch_runs", "delete", GrantLevel.MANAGE),
    ActionSpec("ai.models", "list", GrantLevel.READ),
    ActionSpec("ai.models", "create", GrantLevel.MANAGE),
    ActionSpec("ai.models", "update", GrantLevel.MANAGE),
    ActionSpec("ai.category.policy", "list", GrantLevel.READ),
    ActionSpec("ai.category.policy", "update", GrantLevel.MANAGE),
    ActionSpec("ai.category.customer", "list", GrantLevel.READ),
    ActionSpec("ai.category.customer", "update", GrantLevel.MANAGE),
    ActionSpec("ai.category.tender", "list", GrantLevel.READ),
    ActionSpec("ai.category.tender", "update", GrantLevel.MANAGE),
    ActionSpec("ai.releases", "publish", GrantLevel.MANAGE),
    ActionSpec("ai.billing", "list", GrantLevel.READ),
    *THINKTANK_ACTION_SPECS,
)

MENU_SPECS: tuple[MenuSpec, ...] = (
    MenuSpec("menu.overview", "概览", 5, icon="data-analysis", enabled=True),
    MenuSpec(
        "menu.overview.dashboard",
        "平台概览",
        6,
        "overview-dashboard",
        "overview.dashboard",
        "menu.overview",
        enabled=True,
    ),
    MenuSpec("menu.system", "系统管理", 10, icon="setting"),
    MenuSpec("menu.system.users", "用户管理", 11, "system-users", "system.users", "menu.system"),
    # 部门管理紧跟用户管理：先建好部门，再把人放进去。
    MenuSpec("menu.system.departments", "部门管理", 12, "system-departments", "system.departments", "menu.system"),
    MenuSpec("menu.system.roles", "角色与权限", 13, "system-roles", "system.roles", "menu.system"),
    # 权限配置已并入「角色与权限」页；菜单停用，资源 system.permissions 仍用于授权判定。
    MenuSpec(
        "menu.system.permissions",
        "权限分配",
        14,
        "system-permissions",
        "system.permissions",
        "menu.system",
        enabled=False,
    ),
    # 在线用户、登录日志不另设权限：看在线用户跟着用户管理，看登录日志跟着操作日志。
    MenuSpec("menu.system.sessions", "在线用户", 15, "system-sessions", "system.users", "menu.system"),
    MenuSpec("menu.system.login_logs", "登录日志", 16, "system-login-logs", "system.audit", "menu.system"),
    MenuSpec("menu.system.audit", "操作日志", 17, "system-audit", "system.audit", "menu.system"),
    MenuSpec("menu.system.scheduler", "任务调度", 18, "system-scheduler", "system.scheduler", "menu.system"),
    MenuSpec("menu.system.ip_whitelist", "访问白名单", 19, "system-ip-whitelist", "system.ip_whitelist", "menu.system"),
    MenuSpec("menu.policy", "政策", 20, enabled=True),
    MenuSpec("menu.policy.sources", "信源管理", 21, "policy-sources", "policy.sources", "menu.policy", enabled=True),
    MenuSpec(
        "menu.policy.crawler_monitoring",
        "爬虫监测",
        22,
        "policy-crawler-monitoring",
        "policy.crawler_monitoring",
        "menu.policy",
        enabled=True,
    ),
    MenuSpec(
        "menu.policy.crawler_config",
        "爬虫配置统计",
        26,
        "policy-crawler-config",
        "policy.crawler_config",
        "menu.policy",
        enabled=True,
    ),
    MenuSpec(
        "menu.policy.interpretations",
        "政策解读列表",
        23,
        "policy-interpretations",
        "policy.interpretations",
        "menu.policy",
        enabled=True,
    ),
    MenuSpec(
        "menu.policy.scenario_candidates",
        "新增场景审核",
        24,
        "policy-scenario-candidates",
        "policy.scenario_candidates",
        "menu.policy",
        enabled=True,
    ),
    MenuSpec(
        "menu.policy.base_tags",
        "政策基础标签表",
        25,
        "policy-base-tags",
        "policy.base_tags",
        "menu.policy",
        enabled=True,
    ),
    MenuSpec("menu.customer", "客户", 30, "customer", "customer", enabled=False),
    MenuSpec("menu.tender", "招中标", 40),
    MenuSpec("menu.tender.statistics", "招标统计分析", 41, "tender-statistics", "tender.statistics", "menu.tender"),
    MenuSpec("menu.tender.purchaser", "招标基础数据", 42, "tender-purchaser", "tender.purchaser", "menu.tender"),
    MenuSpec("menu.tender.winbid", "中标基础数据", 43, "tender-winbid", "tender.winbid", "menu.tender"),
    *THINKTANK_MENU_SPECS,
    MenuSpec("menu.codebook", "码表管理", 50, enabled=True),
    MenuSpec("menu.codebook.dictionary", "数据字典", 51, parent_code="menu.codebook", enabled=True),
    MenuSpec(
        "menu.codebook.policy_types",
        "政策类型码表",
        511,
        "codebook-policy-types",
        "codebook.policy_types",
        "menu.codebook.dictionary",
        enabled=True,
    ),
    MenuSpec(
        "menu.codebook.scenarios",
        "行业场景码表",
        512,
        "codebook-scenarios",
        "codebook.scenarios",
        "menu.codebook.dictionary",
        enabled=True,
    ),
    MenuSpec(
        "menu.codebook.area_codes",
        "省市区码表",
        513,
        "codebook-area-codes",
        "codebook.area_codes",
        "menu.codebook.dictionary",
        enabled=True,
    ),
    MenuSpec("menu.codebook.thinktank", "智库码表", 52, parent_code="menu.codebook", enabled=True),
    *(
        MenuSpec(
            f"menu.{code}",
            name,
            menu_sort,
            route_name,
            code,
            "menu.codebook.thinktank",
            enabled=True,
        )
        for code, name, _, route_name, menu_sort in _THINKTANK_CODEBOOK_RESOURCES
    ),
    MenuSpec("menu.ai", "AI提问", 60, enabled=True),
    MenuSpec("menu.ai.prompts", "提示词模板", 61, "ai-prompts", "ai.prompts", "menu.ai", enabled=True),
    MenuSpec("menu.ai.batch_runs", "批量任务", 62, "ai-batch-runs", "ai.batch_runs", "menu.ai", enabled=True),
    MenuSpec("menu.ai.models", "模型配置", 64, "ai-models", "ai.models", "menu.ai", enabled=True),
    MenuSpec("menu.ai.billing", "费用账单", 65, "ai-billing", "ai.billing", "menu.ai", enabled=True),
)

SUPERADMIN_ROLE_CODE = "superadmin"
SUPERADMIN_ROLE_NAME = "超级管理员"
