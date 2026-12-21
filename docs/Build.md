# 构建、重建与第三方组件

## 工具与输入

构建基线为 Windows x64、Python 3.12.10、pip 26.1.2、setuptools 81.0.0、Git、Microsoft JDK 17.0.19。Java 用 `--release 8 -proc:none`，产物 class 52.0。精简 Forge 1.7.10 使用 Java 8，完整 GTNH 2.9.3 Java 17–26 发行版实测 Java 21。核心只需 JDK、Python 3.11+ 和 Gson 2.2.4。运行 SDK 和 MCP 不需要官方 MCP SDK，互操作验收另用官方 Python SDK 1.30.0。

操作者从有权使用的现有 RetroFuturaGradle 缓存只读导入 [13 项锁定输入](../tools/deps.lock.json)，或 `--from-directory` 指向含有相同文件名的平铺目录。不会运行外部项目构建。`--fetch` 只在确实需要网络拉取 GT 或 Qz 的固定依赖时使用。准备依赖和构建成品分开。

```powershell
python -B tools/deps.py --rfg D:/BioTech-Dev/build/rfg --gradle-home D:/BioTech-Dev/.work/gradle-home
python -B adapters/gt/deps.py --fetch --pack .local/gtnh.zip
python -B adapters/qz/check_deps.py --fetch --historical --lwjgl3
python -B tools/contract.py --check
python -B tools/api_catalog.py --check
python -B tools/build.py --with all
python -B tools/check.py --reuse --out build/check-01.json
```

GT 开发依赖现在还需通过 `--pack` 提供已锁定的专服 ZIP。只提取匹配摘要的 AE2 编译依赖，已缓存时无需再提供。使用 `--with time` 可单独构建主包和调度器。

只构建精简主包时使用 `python -B tools/build.py`，可按需增加 `--with sample client` 等。`tools/Reobfuscate.java` 使用 ASM 9.10.1 识别继承链，依据 stable_12 将 MCP 名转为 SRG。输出到 `dist/`，之前的开发版请先另行归档。完整离线验证的私有样本、官方 MCP、未装游戏的核心检查及云端复测见 [总测试单](tests/Gemini-复测任务.md)。

## 候选交付

0.4.0 为 `next-preview`。每次单独提交后在干净工作树中生成，保留 main 的 0.1.0 原包。修改契约片段后先运行 `tools/contract.py` 和 `tools/api_catalog.py` 刷新静态表。Java、SDK、Schema、MCP 和本版的完整场景由同一次检查覆盖。专服、客户端、wheel 和解压源代码不得混用不同构建。

```powershell
git status --short --branch
python -B tools/release.py
$rev = (git rev-parse HEAD).Substring(0,12)
$zip = "dist/MineTestBridge-0.4.0-next-$rev.zip"
python -B tools/release.py --verify $zip
Get-FileHash -Algorithm SHA256 $zip
```

发布工具要求本项目干净检出，离线重建七个 JAR、两个 wheel。只取允许目录和后缀的已提交源码，附许可证与说明。按每个 JAR 的来源、动作目录、可移植核心和 wheel 的实际 Python 字节交叉核对。`RELEASE.json` 记录来源提交、文件摘要和 `liveVerification=PENDING`。压缩包不包含实机授权或通过承诺。外层 `.zip.sha256` 独立核对传输，包内 `SHA256SUMS` 核对解压内容。已存在且不同的同名档案不可覆盖。不要用摘要清单代替可信来源。

无 Git 的解压包也可在具备上述构建输入时执行 `tools/build.py`，来源取自 `RELEASE.json`。如源文件有异，`sourceDirty=true`。正式发布需独立 Git 检出。离线状态、实机结果和正式业务验收分开归档。

## 并行检查

`tools/check.py --jobs 1..4` 默认串行。主包和适配器先构建一次，再并行跑独立的离线测试。GT 两个检查共用依赖目录，保持顺序执行。原生实机和 CT 的调度锁不受这个选项影响。并行前后比对源文件和七个成品，来源变化会判为检查失败。开发时请另建 Git 工作树，分开 `build`、`dist`、`.local` 和私有输入，固定验收包。

```powershell
$result = 'build/parallel-' + [guid]::NewGuid().ToString('N') + '.json'
python -B tools/check.py --reuse --jobs 3 --with-fixtures --mcp-python $McpPython --out $result
if ($LASTEXITCODE) { throw 'Offline regression failed' }
```

`$McpPython` 为已安装官方 Python MCP SDK 的解释器路径。`durationMs` 是本次总用时。各子项耗时在时间上可以重叠。`--reuse` 要求事先构建好同一份源码的七个 JAR。

## 依赖与分发

| 项目 | 版本和许可 | 边界 |
| --- | --- | --- |
| MTB 自有代码 | [LGPL-3.0](../LICENSE) 与 [GPL-3.0 全文](../COPYING) | 发行 ZIP 附对应源码和构建工具 |
| Minecraft、Mojang 库、MCP 映射、GTNH 整合包 | [Minecraft EULA](https://aka.ms/MinecraftEULA) 和各自条款 | 自备合法副本。禁止把游戏文件、开发映射、私有卡片或账号随包分发 |
| Minecraft Forge 10.13.4.1614 | [Forge 1.7.10](https://github.com/MinecraftForge/MinecraftForge/tree/1.7.10)，LGPL 系列，附属组件另计 | 由操作者提供运行和编译环境 |
| Java 依赖 | [Gson 2.2.4](https://github.com/google/gson)、Guava 17、Commons Lang 3、Log4j API、Netty 4 为 Apache-2.0，LWJGL 2 为 BSD，其他库遵循各自发行条款 | 由运行环境提供。旧版仅限隔离测试，未嵌入 MTB JAR |
| [ASM 9.10.1](https://asm.ow2.io/license.html) | BSD-3-Clause | 重映射及时间适配器编译。后者运行时使用 Forge 提供的 ASM 5 兼容 API，未打包 ASM |
| [Qz 三个官方工程与固定提交](Qz.md) | MIT，上游打包的字体、兼容层和扩展分别核对 | 只发布 MTB 适配器。宿主 beta3 读取 beta2 原卡，扩展组合另验 |
| [GT5U、GTNHLib、ModularUI2](GT.md) | 5.09.54.279、0.11.60、2.3.99-1.7.10，固定标签 LGPL-3.0 | 仅编译链接到公开 API，开发 JAR 不部署到游戏 |
| [Applied Energistics 2](https://github.com/GTNewHorizons/Applied-Energistics-2-Unofficial/blob/rv3-beta-1104-GTNH/LICENSE.txt) | rv3-beta-1104-GTNH，LGPL-3.0 | GT 继承链的 ICraftingIconProvider 编译依赖，使用锁定专服 ZIP 内的 JAR，校验 SHA-256，不随桥分发 |
| [官方 MCP Python SDK](https://github.com/modelcontextprotocol/python-sdk) | 1.30.0，MIT | 互操作验证专用，未打入 wheel |
| [VirtualGL](https://virtualgl.org/)、Xvfb、Mesa | 云端使用 VirtualGL 3.1.5、Mesa 25.0.7，组件许可见各自发行包 | 由运行机器提供，不重打包 |

专服 ZIP SHA-256 为 `72f78c55df7fd0fb001e0125e127b5675b6400a2993f2626b7878a8de845b24f`。GTNH MultiMC 客户端 ZIP 为 `dab0362d995f99834b8a08ab97a5de416cb28e091acab49fd4defc2ac84581a1`。上游依赖不在 MTB 的授权范围内。
