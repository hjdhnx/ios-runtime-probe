# 文档地图

本目录记录 `ios-runtime-probe` 的来龙去脉与 iOS 原生运行时集成的方法论。后续要再集成
PHP / Ruby / 其它原生二进制运行时（C/C++ 库、解释器、JS 引擎等）时，先读这里。

| 文档 | 内容 | 什么时候看 |
|---|---|---|
| [PROJECT-HISTORY.md](PROJECT-HISTORY.md) | 需求、关键决策、CI 演进时间线、踩过的坑、版本发布记录 | 想知道「为什么是现在这个样子」 |
| [IOS-RUNTIME-INTEGRATION.md](IOS-RUNTIME-INTEGRATION.md) | 技术原理与构建管线逐步骤说明（XCFramework、`.fwork` 框架化、交叉 venv、静态库、strip、体积优化） | 要改构建脚本 / 排查 CI 失败 |
| [ADD-NEW-RUNTIME.md](ADD-NEW-RUNTIME.md) | 新增一个原生运行时的检查清单与 PHP 实测落地要点（NativePHP 静态库、ZTS 专用 pthread、宿主空桩） | 要接 PHP / 其它下一个运行时 |

仓库根目录 `README.md` 只讲「这个探针是什么、怎么出包」，细节都在本目录。
