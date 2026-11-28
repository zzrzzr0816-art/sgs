"""兼容 shim：模块对象直接指向 sgs_core.common.template_backend（后续删除本文件）。"""
import sys as _sys, importlib as _importlib
_sys.modules[__name__] = _importlib.import_module('sgs_core.common.template_backend')
