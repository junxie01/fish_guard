#!/bin/bash
# 摸鱼保镖启动脚本（macOS / Linux）

cd "$(dirname "$0")" || exit 1

echo "======================================"
echo "     摸鱼保镖 (Fish Guard)"
echo "======================================"
echo ""

# 检查 Python
if command -v python3 &> /dev/null; then
    PYTHON=python3
elif command -v python &> /dev/null; then
    PYTHON=python
else
    echo "错误: 未找到 python3/python，请先安装 Python 3。"
    echo "  macOS:  brew install python3"
    echo "  Linux:  sudo apt install python3"
    exit 1
fi

# 检查基础依赖
$PYTHON -c "import cv2, numpy, PIL" 2>/dev/null
if [ $? -ne 0 ]; then
    echo "正在安装基础依赖 (opencv-python, numpy, pillow)..."
    $PYTHON -m pip install opencv-python numpy pillow
fi

# 检查 pyaudio
$PYTHON -c "import pyaudio" 2>/dev/null
if [ $? -ne 0 ]; then
    echo ""
    echo "音频监控需要 pyaudio。"
    case "$(uname -s)" in
        Darwin*)
            echo "macOS 请执行: brew install portaudio && pip3 install pyaudio"
            ;;
        Linux*)
            echo "Linux 请执行: sudo apt install python3-pyaudio portaudio19-dev"
            ;;
    esac
    echo ""
    echo "尝试自动安装 pyaudio..."
    $PYTHON -m pip install pyaudio 2>/dev/null || echo "⚠️ pyaudio 安装失败，将仅使用视频监控"
fi

# 检查 Linux 额外工具
if [ "$(uname -s)" = "Linux" ]; then
    if ! command -v xdotool &> /dev/null && ! command -v wmctrl &> /dev/null; then
        echo ""
        echo "警告: 未检测到 xdotool 或 wmctrl。"
        echo "桌面切换功能可能失效，请执行: sudo apt install xdotool wmctrl"
        echo ""
    fi
fi

echo ""
echo "正在启动摸鱼保镖..."
echo "提示: 首次运行会弹出摄像头和麦克风权限请求，请点击'允许'。"
echo ""

$PYTHON fish_guard.py
