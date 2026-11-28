"""兼容 shim：模块对象直接指向 legacy.screen.timeline_service（冻结代码）。"""
import sys as _sys, importlib as _importlib
_sys.modules[__name__] = _importlib.import_module('legacy.screen.timeline_service')
