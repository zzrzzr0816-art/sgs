"""运行时：时间控制、回退、决策记录与最小闭环引擎。

阶段管线放在 `runtime.phases`，由使用方直接导入；包级导入会与 `tactical`
形成循环依赖（`tactical.core` 依赖 `runtime.execution`）。
"""
