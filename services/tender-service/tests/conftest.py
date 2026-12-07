"""测试统一准备的环境变量：导入应用模块前 Settings 就需要它们。值只用于单测，不连真实服务。"""

import os

os.environ.setdefault("TENDER_DATABASE_URL", "postgresql+asyncpg://tender_app:test@localhost:5432/tender_db")
