# 直播工具合集

公司内部用的直播小工具，源码和文档集中在这一个仓库里。装好的程序（exe / zip）在 **Releases** 页下载，不进仓库。

## 都有什么

| 工具 | 干什么用 | 平台 |
|---|---|---|
| [幸子贴贴礼物单](tietie-giftlist/) | 主播礼物清单生成器，选礼物、排顺序、导出一张卡片图 | Windows 桌面 |
| [幸子 LiveMonitor](live-monitor/) | 直播电脑性能监控：本地版出报告，云端版多机实时看板 | Windows + 云端 |
| [幸子 alpha2webm](alpha2webm/) | 把透明底 Alpha 视频批量转 WebM，给 OBS 用 | Windows |
| [幸子 OBS 虚拟摄像头修复](obs-virtualcam-fix/) | OBS 虚拟摄像头没注册时的修复脚本，一键搞定 | Windows |
| [幸子调音包](audio-setup/) | 直播间人声调音教程 + 安装包：装什么、怎么接、调哪里、调到多少 | Windows + 文档 |
| [幸子 LUT 调色](luts/) | 四个 .cube 调色预设：冷白、提亮、浓郁、清透，OBS 加个滤镜就能用 | OBS / 剪映 / PR / 达芬奇 |

## 下载

去 **[Releases](https://github.com/Chesed-eng/streamer-tools/releases)** 页下载。大文件都放 Release 附件里，仓库本身只有源码。

最新版本 [v1.1.0](https://github.com/Chesed-eng/streamer-tools/releases/tag/v1.1.0)：

- [幸子调音包 v1.1.0](https://github.com/Chesed-eng/streamer-tools/releases/download/v1.1.0/xingzi-audio-setup-v1.1.0.zip) · 321 MB · KOOK + 声核 + 虚拟跳线 + 4 个预设，解压先看「先看这个.txt」

历史版本 [v1.0.0](https://github.com/Chesed-eng/streamer-tools/releases/tag/v1.0.0)：

- [幸子贴贴礼物单 v1.0.0](https://github.com/Chesed-eng/streamer-tools/releases/download/v1.0.0/tietie-giftlist-v1.0.0.zip) · 136 MB · 免安装，解压双击
- [幸子 LiveMonitor 采集端 v1.0.0](https://github.com/Chesed-eng/streamer-tools/releases/download/v1.0.0/live-monitor-v1.0.0.zip) · 30 MB · 解压后先填 config.json 再启动
- [幸子 OBS 虚拟摄像头修复](obs-virtualcam-fix/OBS-VirtualCam-Fix.bat) · 5 KB · 单文件，双击运行，不用 Release

## 注意

- 仓库里**不含任何密钥、token 或本机配置**。需要配置的地方都给了 `*.example.json` 模板，下载后自己填。
- 调音包里声核、虚拟跳线、FlexASIO 是厂商官方安装包，来源见 [audio-setup/安装顺序.txt](audio-setup/安装顺序.txt)。本仓库只放使用文档。
