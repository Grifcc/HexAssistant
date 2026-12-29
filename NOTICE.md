# HexAssistant · 来源与许可

HexAssistant（海斗助手）是独立维护的 Windows 桌面项目，使用单独的名称和[图标](app/haidou/mark.svg)。请按下列范围区分源码、统计数据与第三方素材的许可。

## 源码

- 本项目代码按 [MIT](LICENSE) 发布。原作者的版权和许可声明见 [AramHex-MIT.txt](licenses/AramHex-MIT.txt)，转发源码或其重要部分时请保留这些声明。
- [czgreat/aramhex](https://github.com/czgreat/aramhex/tree/85281b203e6122e14311ce0cd6ee25181c618c3f) 1.3.3，Copyright (c) 2026 czgreat。项目复用了其中的本地识别、统计、浮层及配套模块，位于 [app/lolhex](app/lolhex)。上游[第三方声明原文](licenses/AramHex-NOTICE.md)随附，其中的路径和安装包说明对应上游版本。
- 与该快照相比，本项目调整了启动入口、配置、识别引擎、数据加载、推荐和窗口匹配，精简了 `ui/overlay.py`，拆出了 `vision/card_geometry.py`。桌面界面、联动与出装规则、本地战绩和客户端适配集中在 [app/haidou](app/haidou)。
- 本项目使用上游公开源码，不含其官方发行包的私有认证模块。AramHex 没有为本项目提供官方背书。

## 海克斯大乱斗统计数据

**海克斯大乱斗统计数据（[github.com/czgreat/aramhex-data](https://github.com/czgreat/aramhex-data)），由 czgreat 提供，采用 [CC BY-NC 4.0](https://creativecommons.org/licenses/by-nc/4.0/) 许可。**

- [内置数据](app/lolhex/data/bundled)来自[固定快照](https://github.com/czgreat/aramhex-data/tree/ef107b89301f58eeabf0082c5284adfb6ffdce31/patches/16.24/normal)，常规模式 16.24，第 29 期。随库的 26 份统计文件和清单保持原始内容。来源、时间与校验记录见 [SOURCE_SNAPSHOT.json](research/SOURCE_SNAPSHOT.json)。
- 可以按许可分享和改编上述统计数据。使用时须注明作者与来源、保留许可链接、注明改动，限非商业用途。完整条款见[随附的许可原文](licenses/AramHex-data-CC-BY-NC-4.0.txt)。
- 程序根据原始统计和本局上下文计算排序、联动提示与五档评级。评分与推荐属于 HexAssistant 的计算结果，不代表原作者观点。代码的 MIT 许可不覆盖上述数据。

## 其他材料

- [16.24 装备配方](app/haidou/item_recipes.json)取自 [Riot Data Dragon 16.24.1](https://ddragon.leagueoflegends.com/cdn/16.24.1/data/zh_CN/item.json)，与 [CommunityDragon 16.24](https://raw.communitydragon.org/16.24/plugins/rcp-be-lol-game-data/global/default/v1/items.json) 及内置装备数据核对。[生成脚本](tools/build_item_recipes.py)保留直接组件的重复数量与合成费。
- 游戏名称、角色、美术、图标与相关静态资料的权利归 Riot Games、腾讯及相应权利人所有。包括 `app/lolhex/data/` 下的英雄、装备、强化资料与图标。它们不随本项目源码重新授权。构建时仅合并字节相同的装备和技能图标，保留原始内容及编号。
- [Riot 本机接口证书](app/haidou/riotgames.pem)来自 [Riot Games](https://static.developer.riotgames.com/docs/lol/riotgames.pem)。[上游 CA 合集](app/lolhex/data/cacert.pem)沿用 AramHex 对 certifi 的调整，详见文件头和 [certifi 许可声明](licenses/certifi-MPL-2.0.txt)，适用 [MPL 2.0](https://www.mozilla.org/MPL/2.0/)。
- [Python 依赖清单](requirements-lock.txt)列出经过测试的版本。Qt for Python、RapidOCR、PaddleOCR 模型、ONNX Runtime、OpenCV 等组件各自保留其许可。若自行分发构建产物，请核对所包含组件的许可和再分发要求。

HexAssistant 与 Riot Games、腾讯及 AramHex 官方团队无隶属关系。项目没有获得这些组织的赞助或认可。另请参阅 [Riot 开发者政策](https://developer.riotgames.com/policies/general)与[素材使用说明](https://www.riotgames.com/en/legal)。
