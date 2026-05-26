# 摸鱼保镖 (Fish Guard) — 跨平台版

支持 **macOS / Windows / Linux**，自动识别当前系统并应用对应策略。

用摄像头盯着门、用麦克风听着走廊，一有异样立刻切回桌面 + 静音，老板永远抓不到你。

## 功能

- **视频监测**：框选门的位置，门一开立刻触发。
- **音频监测**：麦克风监听敲门声，敲两下来不及反应？程序替你反应。
- **自动切桌面**：触发后自动隐藏当前窗口 + 显示桌面 + **静音系统**（防止视频声音暴露）。
- **冷却机制**：触发后默认 3 秒内不再重复触发，避免频繁闪屏。
- **跨平台**：自动识别 macOS、Windows、Linux，无需手动配置。

## 安装依赖

```bash
pip3 install -r requirements.txt
```

其中 `pyaudio` 在 macOS/Linux 上还需要系统级 PortAudio：

| 系统 | 安装命令 |
|------|----------|
| **macOS** | `brew install portaudio && pip3 install pyaudio` |
| **Linux (Debian/Ubuntu)** | `sudo apt install python3-pyaudio portaudio19-dev` |
| **Linux (Fedora)** | `sudo dnf install portaudio-devel && pip3 install pyaudio` |
| **Linux (Arch)** | `sudo pacman -S portaudio && pip3 install pyaudio` |
| **Windows** | `pip3 install pyaudio` |

## 各系统额外要求

### Linux

桌面切换和窗口控制依赖外部工具，请至少安装其中一个：

```bash
# Debian/Ubuntu
sudo apt install xdotool wmctrl

# Fedora
sudo dnf install xdotool wmctrl

# Arch
sudo pacman -S xdotool wmctrl
```

音频静音支持自动检测以下后端（按优先级）：
1. **PipeWire** (`wpctl`) — 现代发行版默认
2. **PulseAudio** (`pactl`)
3. **ALSA** (`amixer`)

### macOS

- 首次运行会弹出摄像头和麦克风权限请求，请点击**允许**。
- 如果触发后没有切桌面，去 `系统设置 -> 隐私与安全性 -> 辅助功能` 添加你的终端应用。
- 触发后系统会被全局静音，看完视频记得点程序里的「🔇 恢复音量」按钮。

### Windows

- 程序使用 Windows API (ctypes) 执行快捷键和静音，无需额外软件。
- 如果音量没有自动恢复，点「🔇 恢复音量」按钮即可（因为 Windows 的静音是 toggle）。

## 使用步骤

### 1. 运行程序

```bash
python3 fish_guard.py
```

或双击 `start.sh`（macOS/Linux）。

### 2. 选择摄像头

右侧「摄像头设备」下拉框会自动扫描可用摄像头。如果默认的 `设备 0` 不对，手动切换。Linux 上笔记本内置摄像头和 USB 摄像头会分别列出。

### 3. 框选检测区域

在左侧视频预览里，**鼠标左键拖拽**框选门的位置。如果门只在画面角落，框选该区域可以大幅减少误报。

### 4. 调整灵敏度

- **视频灵敏度**：环境光线变化剧烈（比如阳光照进来）就调低；如果门开了没反应就调高。
- **音频灵敏度**：根据办公室噪音调整。走廊经常有人说话导致误报？适当调低。

### 5. 开始监控

点击「▶ 开始监控」，然后把本程序最小化。放心去看视频吧。

### 6. 触发后恢复

被触发后系统音量会被静音，看完视频记得点「🔇 恢复音量」。

## 注意事项

1. **不要关闭本程序窗口**，最小化即可。关闭会停止监控。
2. **摄像头朝向**：如果移动了笔记本，可能需要重新框选 ROI。
3. **Linux 桌面环境**：Wayland 下 `xdotool` 可能部分失效，建议用 X11 会话运行，或确保已安装 `wmctrl`。
4. **节能模式**：笔记本睡眠会关闭摄像头，建议插电并保持屏幕常亮。

## 文件说明

| 文件 | 说明 |
|------|------|
| `fish_guard.py` | 主程序（跨平台通用） |
| `start.sh` | 一键启动脚本 |
| `requirements.txt` | Python 依赖清单 |
| `README.md` | 本文件 |

## 原理简介

- **视频**：对 ROI 区域做帧间差分，检测像素突变面积。
- **音频**：实时计算音频 RMS 能量，在短时间内检测到多次能量脉冲（符合敲门声的节奏特征）即判定为敲门。
- **跨平台**：启动时自动通过 `sys.platform` 判断系统，调用各自的原生 API 或命令行工具执行桌面切换、窗口隐藏和音量控制。
