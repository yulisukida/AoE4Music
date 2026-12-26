# 帝国乐章 · Imperial Opus v2

Windows 桌面播放器，使用本机《帝国时代 IV》的 Wwise 音乐银行，支持 15 个文明、4 个时代、9 种分层。可以手动控制战斗与升本，也可以无人操作连续演奏多个文明。

[中文使用说明](使用说明.md) · [English](#english) · [构建与测试](#构建与测试) · [发布页](https://github.com/yulisukida/AoE4Music/releases)

## 运行

从 [最新发布页](https://github.com/yulisukida/AoE4Music/releases/latest) 下载 `ImperialOpus.exe`，双击运行。打包版包含音频引擎和索引，无需单独安装 Python。游戏音乐由本机的《帝国时代 IV》提供。若自动探测失败，点「游戏音频」旁的「选择目录…」，选游戏安装目录、`cardinal` 或包含 `audio` 和 `audiohigh` 的本地 `assets`。

- 选择起始文明、风格、长度和文明顺序，点击**自动演奏**。文明交响曲、和平发展、史诗战争和模拟对局每个文明约 6、19 或 36 分钟。全曲目巡演按不同播放列表安排乐段。四个时代的目标权重依次为 10%、20%、30%、40%。
- 按**空格**暂停音乐，按 **P** 暂停自动推进并保持音乐继续。可预览文明队列、跳转、随机选下一个文明，或切回手动接管当前曲目。模拟对局默认随机文明，开始前可以调整。开启随机换列表会在同一时代内自动轮换。
- 在**音质与录制**中查看格式或手动录制 32 位浮点 WAV，检测到 FFmpeg 后可另存 24 位 FLAC。源音乐使用有损 Vorbis 可变码率，录制和输出格式描述的是混音结果。默认系统共享输出，另可选 WASAPI 独占或局域网 FLAC 串流。独占可能绕过系统音量，请先降低耳机或功放音量。

打包版配置、日志和录音默认在 `%APPDATA%\ImperialOpus` 下，分别为 `config.json`、`player.log` 和 `Recordings`。从源码运行默认使用项目目录。切换游戏音频目录会重启服务并重写日志。

## English

Imperial Opus is a Windows player for the interactive music in a local installation of *Age of Empires IV*. Download `ImperialOpus.exe` from the [latest release](https://github.com/yulisukida/AoE4Music/releases/latest) and run it. Choose the game folder, `cardinal`, or a local `assets` copy if prompted. Game audio is required separately.

Choose a civilization and press **Autoplay**. Symphony, Peaceful, Epic Warfare and Random Game target 6, 19 or 36 minutes per civilization. Full Tour visits distinct playlists. Timing follows musical cues where available. Random Game uses simulated encounters and defaults to shuffled civilizations. Space pauses playback. **Hold age** (P) keeps the music playing while automatic changes are on hold. **Manual mode** keeps the current selection.

Shared output is the default. Lower headphone volume before trying WASAPI exclusive mode, which may bypass system volume. LAN streaming uses an unauthenticated 24-bit, 48 kHz stereo FLAC stream. Use a trusted network. **Record WAV** captures the app mix as 32-bit float under `%APPDATA%\ImperialOpus\Recordings`. Optional FFmpeg export saves 24-bit FLAC copies. The source music uses lossy Vorbis.

## 构建与测试

使用 Windows x64、Visual Studio 2022 C++ 工具链、Windows SDK、CMake、Wwise SDK 2023.1.3.8471 和 Python 3.12。打包另需 Pillow 和 PyInstaller。在项目根目录用 PowerShell 执行。

```powershell
.\build.ps1 -SDK 'C:\Audiokinetic\Wwise2023.1.3.8471\SDK'
python companion.py
```

完整构建默认输出 `build\v2\Release\wwise_wrapper.exe`。执行 `python package.py` 将该引擎、图标和两个 JSON 索引打包为 `dist\ImperialOpus.exe`。重新打包前请退出正在使用目标 EXE 的程序。桌面程序会自行启动和关闭服务，默认控制端口为 `127.0.0.1:8765`。只有选择局域网转发时才对外提供音频流，端口从 8766 起尝试，实际地址见界面。

| 命令 | 覆盖范围 |
| --- | --- |
| `python -m unittest test_conductor` | 模拟乐段、时代权重、巡演去重、随机列表、暂停和收尾 |
| `python test_availability.py` | 不连接引擎，检查 Tk 按钮、四本、NA 和双语界面 |
| `python test_autoplay.py` | 不连接引擎，使用加速时钟检查桌面自动演奏与队列 |
| `python test_transport.py` | 真实引擎静音测试，使用本地 `assets` 与端口 18767，比较两种缓冲设置 |
| `python test_desktop.py` | 真实引擎与 Tk 联调，使用端口 18768 和仅本机可访问的 FLAC 流，检查录音和可选的 FLAC 导出 |

如需单独验证 HTTP 接口，可用独立构建目录避免改变完整引擎的配置。

```powershell
.\build.ps1 -ApiOnly -BuildDir build/api
$previousBuild = $env:IMPERIAL_OPUS_BUILD
try {
    $env:IMPERIAL_OPUS_BUILD = 'build/api'
    python test_api.py
} finally {
    $env:IMPERIAL_OPUS_BUILD = $previousBuild
}
```

自动测试覆盖控制逻辑、引擎状态和部分实际音频数据，长时间听感、独占设备兼容性和网络稳定性仍需在目标设备验证。服务端状态可通过 `GET /status` 读取，包括当前播放 ID、乐段位置、欠载、缓冲和录音状态。

## License

项目代码采用 [MIT License](LICENSE)。游戏音频归相应权利人所有，不随程序分发。
