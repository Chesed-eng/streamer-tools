# OBS Virtual Camera Fix

OBS 装是装上了，但 OBS 虚拟摄像头不注册，导致直播软件（抖音直播伴侣、腾讯会议、OBS 自带相机等）的摄像头列表里看不到「OBS Virtual Camera」。

## 什么时候需要它

- 装完 OBS 或更新 OBS 之后，摄像头列表里没有「OBS Virtual Camera」
- 之前能用，系统更新或重装后消失了
- 用的是一个别人打包的 OBS（不是安装版，是解压即用）

## 怎么用

1. 双击 `OBS-VirtualCam-Fix.bat`
2. 会弹 UAC 提示要管理员权限 → 点「是」
3. 脚本自己去找 OBS 装在哪儿
   - 找到了 → 自动注册，看输出里 `[OK] SUCCESS` 就行
   - 没找到或不只一个 → 会弹文件夹选择框，**选中 OBS 的最外层文件夹**（嵌套的也认，比如 `OBS Studio-Sachineko\OBS Studio-Sachineko` 这种）
4. 看到 `[OK] SUCCESS` 就好，下面会显示注册到哪个文件

## 用完之后

1. 完全退出直播软件（连任务管理器里的后台进程也关）
2. 重新打开
3. 打开摄像头设置 → 列表里应该出现「OBS Virtual Camera」

## 如果失败了

- 杀毒软件拦截了 regsvr32：临时关杀毒或加白名单，再跑一次
- 刚装完系统还没重启：重启后再跑一次
- 还是失败：把脚本窗口的完整输出截图发过来

## 看什么验证成功

脚本最后那一行 `Registered file:` 后面应该是完整的 DLL 路径，一般是：

```
C:\Program Files\obs-studio\data\obs-plugins\win-dshow\obs-virtualcam-module64.dll
```

如果这行是空的，说明没注册上。
