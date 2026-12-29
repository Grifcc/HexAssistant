<p align="center">
  <img src="app/haidou/mark.svg" width="80" height="80" alt="海斗助手图标">
</p>

# HexAssistant · 海斗助手

面向《英雄联盟》海克斯大乱斗的 Windows 桌面助手。**选牌时看联动，买装备时看差价。** 局内浮窗在卡牌上方展示评级和推荐理由，出装建议会随你确认的强化、背包与金币更新。

**Windows 10 / 11 x64**　·　**Python 3.13**　·　**v0.4.0**　·　[使用指南](docs/0.2.0试用说明.md)　·　[0.2.7 性能实测](docs/0.2.7性能测试.md)　·　[来源与许可](NOTICE.md)

基于 [czgreat/aramhex](https://github.com/czgreat/aramhex) 的公开源码独立开发。代码采用 [MIT](LICENSE)，内置的 [AramHex 统计数据](https://github.com/czgreat/aramhex-data)采用 [CC BY-NC 4.0](licenses/AramHex-data-CC-BY-NC-4.0.txt)，仅限非商业使用。

![对局推荐页与安妮的联动演示，使用内置离线样本](docs/images/dashboard.png)

## 先试一轮选牌

无需启动游戏。在「对局推荐」中选择「全体样本」，点 **联动演示 → 安妮 · 法强联动**。取消勾选「已选『尤里卡』」时，星标在「扇巴掌」上。重新勾选后，「巫师式思考」升为首选，因为它增加的法强还能通过「尤里卡」转成技能急速。演示不会写入当前对局。

下面是同一套浮窗的两个离线示例。第一组同时命中两条联动，第二组已经封印大招，「终极刷新」因此无法生效。

![尤里卡和神射法师同时与巫师式思考联动](docs/images/synergy.png)

![回归基本功封印大招后，终极刷新被标为无法生效](docs/images/conflict.png)

| 场景 | 使用方式 |
| --- | --- |
| 选英雄 | 进入选人阶段自动对比当前英雄、备战席和队友已选英雄。离线时点「备战席对比」手动添加。点「设为当前英雄」只切换助手的推荐。 |
| 三选一或四选一 | 本地 OCR 识别候选。每张牌独立显示「夯、顶级、人上人、NPC、拉完了」五档之一，金色星标标记本轮首选。 |
| 截图分析 | 用 Win+Shift+S 截取 1～4 张卡牌，在「对局推荐」点「粘贴截图」或按 Ctrl+V。输入框内仍可粘贴文字。截图只在内存中处理，局部截图请核对卡位顺序。 |
| 记录与纠错 | 游戏里选好后，在「出装」浮窗点对应卡位。卡牌消失后可补选，点已选名称可撤回。支持 K/DA 额外强化、质变结果和第 5 个强化。 |
| 局内快捷键 | 观察期间默认注册全局快捷键。Alt+1～4 记录对应卡位，Alt+Z 撤回最近一次记录，Alt+H 折叠或展开浮窗。停止观察即注销，也可在「连接与设置」关闭。 |
| 出装与金币 | 按当前版本配方抵扣已有散件。16.24 中，一根无用大棒合成死亡之帽还需 2,300 金，两根还需 1,100 金。配方缺少数量时标明估算。静等时间只计算自然跳钱。 |
| 战绩与对手 | 连接本机客户端后查询已公开的对局。同行记录来自本地历史，无法据此确认当前组队关系。 |
| 版本统计与估分 | 按英雄或分段浏览公开样本。可导入或手动记录第三方估分，助手无法读取官方 MMR。 |

## 从源码运行

在装有 Git 和 **64 位 Python 3.13** 的 Windows 电脑上打开 PowerShell。以下命令使用项目内虚拟环境，无需激活脚本。

```powershell
git clone https://github.com/Grifcc/HexAssistant.git
cd HexAssistant
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe run.py --offline
```

首次安装依赖需要联网。安装完成后，离线模式可以使用内置统计、手动选牌和浮窗预览。要连接客户端，关闭离线窗口，登录游戏进入大厅后执行以下命令。

```powershell
.\.venv\Scripts\python.exe run.py
```

1. 在左侧确认当前玩家与区服。未自动连接时，进入「连接与设置」重试。详见[连接排查](docs/0.1.2连接修复.md)。
2. 游戏选择无边框或窗口模式，在助手中点「开启局内浮窗」。首次使用时会在后台预热识别模型。
3. 选择强化后在出装浮窗中确认。识别有误时点「识别有误？」或「全库补录」。助手只记录选择，游戏操作由玩家完成。

## 推荐依据

内置 [16.24 常规模式第 29 期快照](research/SOURCE_SNAPSHOT.json)，统计截至 2026-12-23，覆盖国服部分对局。可在赛后手动检查统计更新。不同补丁的机制可能变化，检测到版本不匹配时会停用机制规则。

- **原始胜率**反映样本中持有该强化的表现。小样本会提示不确定性，通常不足 250 局不评级。
- **备战席对比**将当前英雄置顶，其余按所选分段胜率降序排列。每名英雄列出至少 250 局的强化中胜率最高的三项。英雄评级按 95% Wilson 区间划分，覆盖 50% 为 B，整体高于或低于 50% 为 A 或 C，下界达到 53% 或上界不超过 47% 为 S 或 D。
- **本局排序**综合英雄基准、分段、样本量、强化联动、装备、阵容和拿取时机。当前规则覆盖 717 对正向联动和 52 对冲突。规则调整只影响本地排序和评级，不改写原始胜率。
- **同档可以有多张牌**。即使三张都是「顶级」，星标仍只标一张。全是弱牌时会提示保底选择和刷新建议。

<details>
<summary>评分细节与源码入口</summary>

基础分使用平滑后的英雄胜率差，分段样本较少时向全体收缩。以 95% Wilson 区间下界估计不确定性，超出 0.45 个百分点的部分按 45% 扣减，最多扣 2 分。优先从全分段至少 1,000 局的候选中选择，250 至 999 局提示样本偏少。

正负机制调整分别按绝对值从大到小逐次减半，正向最多加 2.5 分，负向最多扣 3.5 分。若已封印大招，仅依赖大招的牌会被直接排除出首选。前四档的最低排序分依次为 4.8、1.6、−0.4、−2.4，低于 −2.4 为「拉完了」。

查看[评分函数](app/haidou/offer_rating.py)、[联动规则](app/haidou/synergies.json)、[对局上下文](app/haidou/offer_context.py)和[出装推荐](app/haidou/recommendation.py)。阈值和联动权重由本项目设定，无法用于推断组合真实胜率。

</details>

## 数据与隐私

- 启动后默认尝试连接本机客户端，屏幕识别需手动开启。连接使用本机只读接口，OCR 在本机完成。助手不注入游戏进程、不读取游戏内存、不自动操作游戏。
- 源码版将历史、分数、日志和偏好保存在项目下的 `userdata/`。单文件版和文件夹版默认使用 `%LOCALAPPDATA%\HaidouAssistant\userdata`。在 EXE 旁创建 `portable.flag` 可改用同目录下的 `userdata/`。环境变量 `HAIDOU_HOME` 优先于以上设置。
- 升级不会自动迁移或删除旧版文件夹中的个人数据。分享程序前请排除 `userdata/`。常规观察不会保存选牌截图。
- 提交问题时请附版本号、复现步骤和已脱敏的界面。请勿上传客户端 `lockfile`、启动参数、完整日志或玩家身份信息。导入示例见 [JSON 格式](docs/导入格式.md)。

## 测试与打包

源码仓库不包含预编译程序。以下命令会安装构建与测试依赖，在本机生成可单独复制的 Windows EXE。

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe run.py --self-test test-artifacts/startup.json
powershell -NoProfile -File .\tools\build.ps1 -OneFile
```

当前版本输出为 `dist\HaidouAssistant-0.2.8.exe`。构建环境的完整版本记录见 [requirements-lock.txt](requirements-lock.txt)。单文件版每次启动都会临时解包。若需修改打包内容，可查看 [PyInstaller 配置](tools/haidou.spec)。

## 致谢与许可

感谢 **czgreat** 开放 [AramHex 源码](https://github.com/czgreat/aramhex)与[海克斯大乱斗统计数据](https://github.com/czgreat/aramhex-data)。本项目保留了[原始 MIT 声明](licenses/AramHex-MIT.txt)、[数据许可](licenses/AramHex-data-CC-BY-NC-4.0.txt)和[上游第三方声明](licenses/AramHex-NOTICE.md)。上游快照、改动范围、素材和证书许可详见 [NOTICE.md](NOTICE.md)。

HexAssistant 是独立的非官方项目，与 Riot Games、腾讯及 AramHex 官方团队无隶属关系。游戏名称、角色、图标及相关素材归原权利人所有。请在使用或分发前查阅 [Riot 开发者政策](https://developer.riotgames.com/policies/general)和适用的游戏规则。
