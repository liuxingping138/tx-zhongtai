"""哪个服务能写哪些模块的审计。

写入接口按内部调用密钥认出来源服务，但原来不看事件的模块：拿到任一服务写入密钥的人
（比如处理上传文档的转换进程逃逸到智库服务），能以「auth」「system.users」的名义伪造登录、改权限的记录。
现在非 IAM 服务只能写自己那一类模块，另加各服务都有的任务调度。
IAM 是账号和权限的来源，它的事件会落到各模块（越权拒绝按被拒的资源记），不限制。
"""

from __future__ import annotations

IAM_SERVICE = "iam-service"
# 来源服务 -> 允许的模块编码第一段
SERVICE_MODULE_ROOTS: dict[str, frozenset[str]] = {
    "policy-service": frozenset({"policy"}),
    "codebook-service": frozenset({"codebook"}),
    "ai-service": frozenset({"ai"}),
    "thinktank-service": frozenset({"thinktank"}),
    "tender-service": frozenset({"tender"}),
}
# 每个服务都有自己的定时任务，改计划、手动执行都记在这个模块下。
SHARED_MODULES = frozenset({"system.scheduler"})


def module_allowed(source_service: str, module_code: str) -> bool:
    if source_service == IAM_SERVICE:
        return True
    if module_code in SHARED_MODULES:
        return True
    root = module_code.split(".", 1)[0]
    return root in SERVICE_MODULE_ROOTS.get(source_service, frozenset())
