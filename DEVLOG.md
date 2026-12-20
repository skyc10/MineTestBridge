# 开发与验证记录

## 2026-12-20 · M0 启动

在空目录初始化独立仓库。保留交接包副本于被忽略的 private/MTB-v1。使用 Python 3.12.10 和 JDK 17.0.19 执行以下命令。

```powershell
python -B private/MTB-v1/check_inputs.py
python -B private/MTB-v1/check_inputs.py --repo D:/BioTech-Dev --ref f9321bb279e2616a032500060c60f04a387d8107
```

19 张原卡摘要、370,102 个实体位置、联合台内 125 个位置、独立 Java 基准四向共 500 格相符。这一步只验证离线输入。GTNH 2.9.3 Java 17–26 服务端 ZIP 已比对 SHA-256 72f78c55df7fd0fb001e0125e127b5675b6400a2993f2626b7878a8de845b24f。操作者已确认接受 EULA，仅允许本项目隔离副本。
