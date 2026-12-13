# 帝国乐章 · Imperial Opus

> 《帝国时代 IV》原生动态音乐播放器与局域网无损音频串流器  
> *An interactive native dynamic music player & LAN lossless streamer for Age of Empires IV*

[中文介绍](#中文介绍) · [English](#english)

---

## 中文介绍

### 什么是《帝国时代 IV》的动态音乐架构？

与传统游戏直接播放单条 MP3 不同，《帝国时代 IV》的配乐是一套**高度动态的互动音乐系统**：

- **15 个文明**：每个文明都拥有独立的民族乐器音色与主题旋律。
- **4 个时代递进**：从**黑暗时代（时代 I）**、**封建时代（时代 II）**、**城堡时代（时代 III）**到**帝王时代（时代 IV）**，随着时代演进，编曲会变得愈发宏大、配器更加丰富。
- **时代升级过渡乐章**：在游戏内点击升级时代时，音乐不会生硬切断，而是先播放一段专属的“时代升级过渡音乐”，随后无缝衔接至下一时代的配乐。
- **4 轨同步分层（9 种局势模式）**：每个时代内部都由多条严格同步的音轨组成（如环境铺底、紧张氛围、近战节奏、高潮主奏）。游戏会根据战场局势在 **9 种模式**（如和平探索、局势紧张、进入战斗、激烈战斗等）之间实时交叉淡入淡出，而不会打断节拍。
- **多曲目循环播放列表**：同一时代与局势下包含多首变奏曲目，按规则连续轮换播放。

### 这个项目做了什么？

**帝国乐章（Imperial Opus）** 将这套原生动态音乐系统从游戏中完整独立出来，让你在游戏之外也能像“音乐指挥家”一样自由操控《帝国时代 IV》的原声配乐：

- **15 个文明完整收录**：随时切换任意文明，聆听各自独特的时代主题配乐。
- **时代进程控制**：
  - 点击 **“升至下一时代”**（触发过渡音乐），完整体验游戏内的时代升级过渡乐章并平滑进入下一时代；
  - 也可直接点击任意时代按钮，立即切换至该时代的配乐。
- **9 种音乐分层实时切换**：自由选择和平、紧张、战斗等 9 种局势分层，并附带对应的战斗强度指示。
- **0% – 150% 独立响度增益**：支持超过 100% 的软件音量增益，无需改动 Windows 系统音量。
- **应用内音频输出设备切换**：无需在 Windows 声音设置中来回切换，直接在界面下方即可选择输出设备。
- **零依赖局域网无损串流**：内置局域网音频转发模块（24-bit / 48 kHz 无损 FLAC），无需安装任何虚拟声卡，开启后界面直接显示本机局域网地址与端口，同一局域网下的手机、平板或其他电脑打开浏览器即可收听。
- **中 / 英双语界面**：左上角一键切换中文与英文界面。

### 快速开始

> ⚠️ **版权说明**：本程序不包含任何《帝国时代 IV》的原始音频文件，您需要先在本地拥有正版游戏。

1. 前往 [GitHub Releases](https://github.com/yulisukida/AoE4Music/releases) 下载最新的 `ImperialOpus.exe`（单文件绿色版，无需安装 Python，也无需手动提取音频）。
2. 双击运行程序：程序会自动探测您电脑上的 Steam / Xbox 版《帝国时代 IV》安装目录；如果未能自动找到，点击界面右侧 **“05 游戏音频目录 → 选择目录…”**，直接选中 `Age of Empires IV`、`cardinal` 或本地 `assets` 文件夹即可立即播放。
3. 在桌面端控制音乐，或开启“虚拟声卡（局域网转发）”在其他设备的浏览器中收听无损音频。

---

## English

### How Age of Empires IV's Dynamic Music Works

Unlike traditional games that simply loop static audio tracks, *Age of Empires IV* uses a **reactive, multi-layered dynamic music engine**:

- **15 Civilizations**: Each civilization has its own signature instruments, scales, and musical themes.
- **4 Ages**: Music evolves across **Dark Age (I)**, **Feudal Age (II)**, **Castle Age (III)**, and **Imperial Age (IV)**, growing richer in orchestration as your empire advances.
- **Age-Up Transitions**: Advancing to the next age never cuts the music abruptly—it plays a dedicated age-up transition cue and seamlessly flows into the new age's score.
- **4 Synchronized Stems (9 Tension Modes)**: Within each age, multiple synchronized audio stems run in lockstep and crossfade in real time across **9 gameplay states** (from peaceful exploration to tension, skirmish, and intense combat) without losing the beat.
- **Continuous Playlists**: Multiple variations rotate smoothly within each age and state.

### What This Project Does

**Imperial Opus** brings this native dynamic music system out of the game as a standalone interactive player:

- **All 15 Civilizations**: Switch freely between all 15 civilizations and hear their authentic evolving scores.
- **Age Progression Control**:
  - Click **Advance to Next Age** *(triggers transition music)* to hear the authentic age-up transition cue before entering the next age;
  - Or click any specific age directly to jump straight to that age's score.
- **9 Live Music Layers**: Switch between all 9 tension/combat modes in real time, complete with an intensity indicator.
- **0% – 150% Independent Gain**: Boost playback loudness up to 150% without touching your Windows system volume.
- **In-App Audio Output Device Selector**: Switch playback devices directly inside the app—no need to dig into Windows Sound Settings.
- **Built-in Zero-Dependency LAN Lossless Streaming**: Stream 24-bit / 48 kHz lossless FLAC over your local network with no virtual audio cables required. The app displays your local IP address and port so any phone, tablet, or PC on the same Wi-Fi can listen right from a web browser.
- **Live Bilingual UI**: Toggle between **中文** and **English** at any time from the top-left corner.

### Quick Start

> ⚠️ **Copyright Notice**: This application does **not** include any *Age of Empires IV* audio files. You must own a legitimate copy of the game locally.

1. Download `ImperialOpus.exe` from [GitHub Releases](https://github.com/yulisukida/AoE4Music/releases) (standalone portable executable — no Python installation or manual audio extraction required).
2. Double-click to launch: the app automatically detects your Steam / Xbox *Age of Empires IV* installation, or you can click **Browse…** under **05 AUDIO SOURCE** to select your `Age of Empires IV`, `cardinal`, or local `assets` folder directly.
3. Control playback locally or switch to **Virtual Audio (LAN Stream)** to listen losslessly from any browser on your LAN.

---

## License & Legal

- **Code**: Licensed under the [MIT License](LICENSE).
- **Audio Assets**: *Age of Empires IV* music and audio assets are the property of Microsoft Corporation / World's Edge / Relic Entertainment and are **not** distributed in this repository.
