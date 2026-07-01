"""兼容性补丁 — 集中管理第三方库的 API 迁移/废弃问题。

所有模块只需要:
    import knowflow._compat  # noqa: F401
即可确保补丁在 ragas / langchain 导入之前生效。
"""

import sys as _sys

# -- ragas 0.4.x 从 langchain_community.chat_models.vertexai 导入 ChatVertexAI，
#    但 langchain-community >=0.3 已将该类移至 langchain-google-vertexai。
#    通过 sys.modules 桥接旧路径，避免版本降级。
if "langchain_community.chat_models.vertexai" not in _sys.modules:
    try:
        import langchain_google_vertexai.chat_models as _vertexai_m  # type: ignore[import-not-found]
        _shim = type(_sys)("langchain_community.chat_models.vertexai")
        _shim.ChatVertexAI = _vertexai_m.ChatVertexAI
        _sys.modules["langchain_community.chat_models.vertexai"] = _shim
    except ImportError:
        pass
