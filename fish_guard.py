#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
摸鱼保镖 (Fish Guard) — 跨平台通用版
支持 macOS / Windows / Linux

功能：
  - 摄像头监测门区域运动
  - 麦克风监听敲门声
  - 触发后自动隐藏窗口 + 显示桌面 + 系统静音

安装依赖：
    pip3 install -r requirements.txt

音频监控额外需要：
    macOS:  brew install portaudio && pip3 install pyaudio
    Linux:  sudo apt install python3-pyaudio portaudio19-dev  (或对应发行版包管理器)
    Windows: pip3 install pyaudio
"""

import sys
import os
import subprocess
import threading
import time
import tkinter as tk
from tkinter import ttk, messagebox
from datetime import datetime
from collections import deque
from contextlib import contextmanager

import cv2
import numpy as np


@contextmanager
def suppress_stderr():
    """临时将 stderr 重定向到 /dev/null，用于抑制 OpenCV 扫描设备时的错误输出。"""
    try:
        with open(os.devnull, 'w') as devnull:
            old_fd = os.dup(2)
            os.dup2(devnull.fileno(), 2)
            try:
                yield
            finally:
                os.dup2(old_fd, 2)
                os.close(old_fd)
    except Exception:
        yield


# 尽可能抑制 OpenCV 的冗余错误输出
try:
    cv2.setLogLevel(0)  # 0 = SILENT
except Exception:
    pass

# ===================== 依赖检查 =====================
try:
    from PIL import Image, ImageTk, ImageDraw, ImageFont
except ImportError:
    print("[错误] 缺少 pillow，请执行: pip3 install pillow")
    sys.exit(1)

try:
    import pyaudio
except ImportError:
    pyaudio = None
    print("[警告] 未安装 pyaudio，将仅启用视频监控。")
    print("       如需音频监控，请执行对应系统的安装命令。")

# ===================== 配置常量 =====================
DEFAULT_VIDEO_SENSITIVITY = 35
DEFAULT_AUDIO_SENSITIVITY = 25       # 降低默认音频灵敏度（更迟钝）
DEFAULT_COOLDOWN = 3.0
AUDIO_SAMPLE_RATE = 44100
AUDIO_CHUNK_SIZE = 1024
KNOCK_WINDOW_SECONDS = 2.0
KNOCK_MIN_PULSES = 2
KNOCK_MAX_PULSES = 4                 # 2 秒内超过 4 个脉冲 → 持续噪音，清空

# ===================== 跨平台抽象层 =====================

class PlatformBase:
    """跨平台操作抽象基类。"""

    def show_desktop(self):
        raise NotImplementedError

    def hide_current_app(self):
        raise NotImplementedError

    def mute_system(self):
        raise NotImplementedError

    def unmute_system(self):
        raise NotImplementedError

    def get_name(self):
        return "Unknown"


class MacOSPlatform(PlatformBase):
    def get_name(self):
        return "macOS"

    def _run_osascript(self, script):
        try:
            subprocess.run(
                ["osascript", "-e", script],
                capture_output=True, timeout=3
            )
        except Exception as e:
            print(f"[macOS] AppleScript 执行失败: {e}")

    def show_desktop(self):
        # Command + F3 (显示桌面)
        self._run_osascript('tell application "System Events" to key code 99 using command down')

    def hide_current_app(self):
        self._run_osascript('tell application "System Events" to keystroke "h" using command down')
        # 备选：最小化所有窗口
        self._run_osascript('tell application "System Events" to keystroke "m" using {command down, option down}')

    def mute_system(self):
        self._run_osascript('set volume with output muted')

    def unmute_system(self):
        self._run_osascript('set volume without output muted')


class WindowsPlatform(PlatformBase):
    def get_name(self):
        return "Windows"

    def _import_ctypes(self):
        import ctypes
        return ctypes

    def show_desktop(self):
        try:
            ctypes = self._import_ctypes()
            ctypes.windll.user32.keybd_event(0x5B, 0, 0, 0)   # Win down
            ctypes.windll.user32.keybd_event(0x44, 0, 0, 0)    # D down
            ctypes.windll.user32.keybd_event(0x44, 0, 2, 0)    # D up
            ctypes.windll.user32.keybd_event(0x5B, 0, 2, 0)    # Win up
        except Exception as e:
            print(f"[Windows] 显示桌面失败: {e}")

    def hide_current_app(self):
        try:
            ctypes = self._import_ctypes()
            hwnd = ctypes.windll.user32.GetForegroundWindow()
            if hwnd:
                ctypes.windll.user32.ShowWindow(hwnd, 6)  # SW_MINIMIZE
        except Exception as e:
            print(f"[Windows] 隐藏窗口失败: {e}")

    def mute_system(self):
        try:
            ctypes = self._import_ctypes()
            # WM_APPCOMMAND=0x319, APPCOMMAND_VOLUME_MUTE=8
            ctypes.windll.user32.SendMessageW(0xFFFF, 0x319, 0, 8 << 16)
        except Exception as e:
            print(f"[Windows] 静音失败: {e}")

    def unmute_system(self):
        # Windows 的 VOLUME_MUTE 是 toggle，再次发送即可取消静音
        self.mute_system()


class LinuxPlatform(PlatformBase):
    def get_name(self):
        return "Linux"

    def _try_commands(self, commands):
        for cmd in commands:
            try:
                result = subprocess.run(cmd, capture_output=True, timeout=3)
                if result.returncode == 0:
                    return True
            except Exception:
                continue
        return False

    def show_desktop(self):
        ok = self._try_commands([
            ["xdotool", "key", "super+d"],
            ["wmctrl", "-k", "on"],
            ["xdotool", "key", "ctrl+alt+d"],
        ])
        if not ok:
            print("[Linux] 无法显示桌面，请安装 xdotool 或 wmctrl")

    def hide_current_app(self):
        self._try_commands([
            ["xdotool", "getactivewindow", "windowminimize"],
            ["xdotool", "key", "Alt+F9"],
        ])

    def mute_system(self):
        ok = self._try_commands([
            # PipeWire (现代发行版)
            ["wpctl", "set-mute", "@DEFAULT_AUDIO_SINK@", "1"],
            # PulseAudio
            ["pactl", "set-sink-mute", "@DEFAULT_SINK@", "1"],
            # ALSA via PulseAudio
            ["amixer", "-D", "pulse", "set", "Master", "mute"],
            # Pure ALSA
            ["amixer", "set", "Master", "mute"],
        ])
        if not ok:
            print("[Linux] 无法静音，请确认已安装 wpctl/pactl/amixer 之一")

    def unmute_system(self):
        self._try_commands([
            ["wpctl", "set-mute", "@DEFAULT_AUDIO_SINK@", "0"],
            ["pactl", "set-sink-mute", "@DEFAULT_SINK@", "0"],
            ["amixer", "-D", "pulse", "set", "Master", "unmute"],
            ["amixer", "set", "Master", "unmute"],
        ])


def get_platform():
    """根据当前系统返回对应的平台操作实例。"""
    system = sys.platform
    if system == "darwin":
        return MacOSPlatform()
    elif system.startswith("win"):
        return WindowsPlatform()
    else:
        return LinuxPlatform()


# ===================== 设备扫描 =====================

def list_cameras(max_test=10):
    """扫描可用的摄像头设备索引。"""
    available = []
    for i in range(max_test):
        cap = cv2.VideoCapture(i)
        if cap.isOpened():
            available.append(i)
            cap.release()
    return available


def list_camera_details(max_test=5):
    """返回 [(index, width, height, fps), ...]"""
    details = []
    with suppress_stderr():
        for i in range(max_test):
            cap = cv2.VideoCapture(i)
            if cap.isOpened():
                # 必须能读到一帧才算真正可用
                ret, frame = cap.read()
                if ret and frame is not None and frame.size > 0:
                    h, w = frame.shape[:2]
                    fps = cap.get(cv2.CAP_PROP_FPS)
                    details.append((i, w, h, fps))
                cap.release()
    return details


# ===================== 核心检测器 =====================

class MotionDetector:
    """ROI 帧间差分运动检测器。"""

    def __init__(self, roi=None, sensitivity=DEFAULT_VIDEO_SENSITIVITY):
        self.roi = roi
        self.sensitivity = sensitivity
        self.prev_gray = None
        self.lock = threading.Lock()

    def set_roi(self, roi):
        with self.lock:
            self.roi = roi

    def set_sensitivity(self, val):
        with self.lock:
            self.sensitivity = val

    def detect(self, frame):
        with self.lock:
            roi = self.roi
            sensitivity = self.sensitivity

        if roi is None:
            return False, frame

        x1, y1, x2, y2 = roi
        h, w = frame.shape[:2]
        x1, y1 = max(0, x1), max(0, y1)
        x2, y2 = min(w, x2), min(h, y2)
        if x2 <= x1 or y2 <= y1:
            return False, frame

        roi_frame = frame[y1:y2, x1:x2]
        gray = cv2.cvtColor(roi_frame, cv2.COLOR_BGR2GRAY)
        gray = cv2.GaussianBlur(gray, (21, 21), 0)

        triggered = False
        if self.prev_gray is not None and self.prev_gray.shape == gray.shape:
            frame_delta = cv2.absdiff(self.prev_gray, gray)
            thresh_val = max(5, 50 - int(sensitivity * 0.45))
            thresh = cv2.threshold(frame_delta, thresh_val, 255, cv2.THRESH_BINARY)[1]
            thresh = cv2.dilate(thresh, None, iterations=2)
            contours, _ = cv2.findContours(thresh, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
            total_area = sum(cv2.contourArea(c) for c in contours if cv2.contourArea(c) > 50)
            area_thresh = max(200, 2500 - int(sensitivity * 22))
            if total_area > area_thresh:
                triggered = True

        self.prev_gray = gray

        debug = frame.copy()
        color = (0, 0, 255) if triggered else (0, 255, 0)
        cv2.rectangle(debug, (x1, y1), (x2, y2), color, 2)
        label = "ALERT!" if triggered else "Monitoring"
        cv2.putText(debug, label, (x1, y1 - 10),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.7, color, 2)
        return triggered, debug

    def reset(self):
        self.prev_gray = None


class AudioDetector:
    """基于真实敲门声样本分析的检测器。

    核心策略（基于 2 段真实敲门声 + 3 段对比音频的频谱分析）:
    1. 频谱质心 < 2000Hz（敲门声 400-900Hz，说话/键盘 > 8000Hz）
    2. 20-1000Hz 低频能量占比 > 40%（敲门声主要集中于此频段）
    3. Onset 检测：检测短促的能量脉冲（非持续音）
    4. 有效脉冲间隔 80-300ms，数量 2-5 个
    5. 排除持续噪音（脉冲太多或间隔不规律）
    """

    # 分析得出的最佳参数
    SPECTRAL_CENTROID_MAX = 4000       # Hz，敲门声 400-3000Hz，说话 > 6800Hz
    LOW_FREQ_MIN_RATIO = 0.35           # 20-1000Hz 能量占比最低 35%
    PULSE_MIN_INTERVAL = 0.08           # 80ms，最小脉冲间隔
    PULSE_MAX_INTERVAL = 0.35           # 350ms，最大脉冲间隔
    PULSE_MIN_COUNT = 2                 # 最少有效脉冲数
    PULSE_MAX_COUNT = 5                 # 最多有效脉冲数（超过认为是持续噪音）
    PULSE_WINDOW = 3.0                  # 脉冲观察窗口（秒）
    INTERVAL_REGULARITY_MAX = 0.60      # 间隔标准差 / 均值 < 60%
    ONSET_RMS_RATIO = 0.35              # onset：前一帧 RMS < 当前阈值 * 0.35

    def __init__(self, sensitivity=DEFAULT_AUDIO_SENSITIVITY):
        self.sensitivity = sensitivity
        self.lock = threading.Lock()
        self.pulse_times = deque()
        self.running = False
        self.stream = None
        self.pa = None

        # 自适应校准数据
        self.baseline_rms = None
        self.baseline_std = None
        self.calibrated = False

        # Onset 检测状态
        self.last_rms = None               # 上一帧的 RMS
        self.last_energy = None            # 上一帧的总能量
        self.last_spectrum = None          # 上一帧的频谱（用于 onset 计算）
        self.in_pulse = False              # 当前是否在脉冲中
        self.pulse_peak_rms = 0            # 当前脉冲的峰值 RMS
        self.pulse_start_time = 0          # 当前脉冲开始时间
        self.last_onset_time = -10.0       # 上次 onset 时间（初始为很早，避免第一次被过滤）

    def set_sensitivity(self, val):
        with self.lock:
            self.sensitivity = val

    def start(self):
        if pyaudio is None:
            return False
        try:
            self.pa = pyaudio.PyAudio()
            self.stream = self.pa.open(
                format=pyaudio.paInt16,
                channels=1,
                rate=AUDIO_SAMPLE_RATE,
                input=True,
                frames_per_buffer=AUDIO_CHUNK_SIZE
            )
            self.running = True
            return True
        except Exception as e:
            print(f"[音频] 无法打开麦克风: {e}")
            return False

    def stop(self):
        self.running = False
        self.calibrated = False
        self.baseline_rms = None
        self.baseline_std = None
        self.last_rms = None
        self.last_energy = None
        self.last_spectrum = None
        self.in_pulse = False
        self.pulse_peak_rms = 0
        self.last_onset_time = -10.0
        with self.lock:
            self.pulse_times.clear()
        if self.stream:
            try:
                self.stream.stop_stream()
                self.stream.close()
            except Exception:
                pass
            self.stream = None
        if self.pa:
            self.pa.terminate()
            self.pa = None

    def read_chunk(self):
        if not self.running or self.stream is None:
            return None
        try:
            data = self.stream.read(AUDIO_CHUNK_SIZE, exception_on_overflow=False)
            return np.frombuffer(data, dtype=np.int16)
        except Exception:
            return None

    def calibrate(self, duration=2.0):
        """采集环境噪音，计算基线 RMS 和频谱特征。"""
        rms_samples = []
        centroid_samples = []
        low_ratio_samples = []
        t0 = time.time()

        while time.time() - t0 < duration:
            chunk = self.read_chunk()
            if chunk is not None and len(chunk) > 0:
                rms = np.sqrt(np.mean(chunk.astype(np.float64) ** 2))
                rms_samples.append(rms)

                # 同时记录环境频谱特征
                fft_vals = np.fft.rfft(chunk)
                freqs = np.fft.rfftfreq(len(chunk), 1.0 / AUDIO_SAMPLE_RATE)
                mags = np.abs(fft_vals)
                power = mags ** 2
                total_power = np.sum(power) + 1e-10
                low_mask = (freqs >= 20) & (freqs <= 1000)
                low_ratio_samples.append(np.sum(power[low_mask]) / total_power)

                if np.sum(mags) > 0:
                    centroid_samples.append(np.sum(freqs * mags) / np.sum(mags))

            time.sleep(0.005)

        if len(rms_samples) < 10:
            print("[音频] 校准失败: 采样不足")
            self.calibrated = False
            return False

        median_rms = float(np.median(rms_samples))
        std_rms = float(np.std(rms_samples))
        median_low_ratio = float(np.median(low_ratio_samples)) if low_ratio_samples else 0.5
        median_centroid = float(np.median(centroid_samples)) if centroid_samples else 500

        with self.lock:
            self.baseline_rms = max(median_rms, 30)
            self.baseline_std = std_rms
            self.calibrated = True

        print(f"[音频] 校准完成: 基线RMS={self.baseline_rms:.1f}, 标准差={std_rms:.1f}, "
              f"环境低频占比={median_low_ratio:.1%}, 环境频谱质心={median_centroid:.0f}Hz, "
              f"样本数={len(rms_samples)}")
        return True

    def get_baseline_info(self):
        with self.lock:
            if self.calibrated and self.baseline_rms is not None:
                return f"基线RMS={self.baseline_rms:.0f}"
            return "未校准"

    def _compute_spectral_features(self, chunk):
        """计算频谱特征：频谱质心、低频占比、总能量。"""
        fft_vals = np.fft.rfft(chunk)
        freqs = np.fft.rfftfreq(len(chunk), 1.0 / AUDIO_SAMPLE_RATE)
        mags = np.abs(fft_vals)
        power = mags ** 2
        total_power = np.sum(power) + 1e-10

        # 频谱质心
        if np.sum(mags) > 0:
            centroid = np.sum(freqs * mags) / np.sum(mags)
        else:
            centroid = 0

        # 20-1000Hz 低频能量占比
        low_mask = (freqs >= 20) & (freqs <= 1000)
        low_ratio = np.sum(power[low_mask]) / total_power

        # 总能量（用于 onset 检测）
        total_energy = float(np.sum(power))

        return centroid, low_ratio, total_energy, mags

    def detect(self, audio_chunk, now=None):
        if audio_chunk is None or len(audio_chunk) == 0:
            return False

        if now is None:
            now = time.time()
        chunk = audio_chunk.astype(np.float64)

        # ===== 步骤 1：频谱特征分析 =====
        centroid, low_ratio, total_energy, mags = self._compute_spectral_features(chunk)
        rms = np.sqrt(np.mean(chunk ** 2))

        # ===== 步骤 2：动态能量阈值 =====
        with self.lock:
            baseline = self.baseline_rms
            sensitivity = self.sensitivity
            calibrated = self.calibrated

        if not calibrated or baseline is None:
            # 未校准时使用固定阈值
            energy_threshold = max(500, 3000 - sensitivity * 20)
        else:
            # 灵敏度越高阈值越低；低灵敏度用于减少办公室噪声误报。
            multiplier = max(2.5, 6.0 - sensitivity * 0.035)
            energy_threshold = baseline * multiplier

        # ===== 步骤 3：脉冲跟踪 =====
        if self.in_pulse:
            if rms > self.pulse_peak_rms:
                self.pulse_peak_rms = rms
            # 当 RMS 下降到峰值 20% 以下时，认为脉冲结束
            if rms < self.pulse_peak_rms * 0.20:
                self.in_pulse = False
                self.pulse_peak_rms = 0

        # 安静间隔必须保留为上一帧，否则“安静 -> 敲击”的 onset 会被漏掉。
        if rms < energy_threshold:
            self.last_rms = rms
            self.last_energy = total_energy
            self.last_spectrum = mags
            return False

        # ===== 步骤 4：只对高能量片段做频谱过滤 =====
        if centroid > self.SPECTRAL_CENTROID_MAX:
            self._reset_pulse_state()
            return False

        if low_ratio < self.LOW_FREQ_MIN_RATIO:
            self._reset_pulse_state()
            return False

        # ===== 步骤 5：Onset 检测：从"低能量"到"高能量"的转变 =====
        is_onset = False
        if self.last_rms is not None and self.last_rms >= 0:
            # 条件A：前一帧低于阈值，当前帧超过阈值
            prev_below_threshold = self.last_rms < energy_threshold
            # 条件B：当前帧能量是前一帧的 3 倍以上（捕获脉冲内的再次突增）
            significant_rise = self.last_rms > 0 and rms > self.last_rms * 3.0
            if (prev_below_threshold or significant_rise) and not self.in_pulse:
                is_onset = True
                self.in_pulse = True
                self.pulse_peak_rms = rms
                self.pulse_start_time = now

        # 更新历史
        self.last_rms = rms
        self.last_energy = total_energy
        self.last_spectrum = mags

        # 不是 onset → 返回
        if not is_onset:
            return False

        # ===== 步骤 6：脉冲间隔验证 =====
        # 最小间隔过滤：排除过密的脉冲（可能是持续音或颤音）
        if now - self.last_onset_time < self.PULSE_MIN_INTERVAL:
            return False

        self.last_onset_time = now

        # ===== 步骤 7：记录有效脉冲并验证模式 =====
        with self.lock:
            self.pulse_times.append(now)
            cutoff = now - self.PULSE_WINDOW
            while self.pulse_times and self.pulse_times[0] < cutoff:
                self.pulse_times.popleft()
            pulse_count = len(self.pulse_times)

        # 7a. 脉冲太多 → 持续噪音，清空
        if pulse_count > self.PULSE_MAX_COUNT:
            with self.lock:
                self.pulse_times.clear()
            return False

        # 7b. 间隔规律性检查：敲门间隔相对一致
        if pulse_count >= 3:
            with self.lock:
                intervals = [self.pulse_times[i] - self.pulse_times[i - 1]
                             for i in range(1, len(self.pulse_times))]
            if len(intervals) >= 2:
                mean_iv = np.mean(intervals)
                std_iv = np.std(intervals)
                # 检查间隔是否在合理范围 80-300ms
                if mean_iv < self.PULSE_MIN_INTERVAL or mean_iv > self.PULSE_MAX_INTERVAL:
                    with self.lock:
                        self.pulse_times.clear()
                    return False
                # 检查规律性：标准差 / 均值 < 55%
                if mean_iv > 0 and std_iv / mean_iv > self.INTERVAL_REGULARITY_MAX:
                    with self.lock:
                        self.pulse_times.clear()
                    return False

        debug_info = (f"[音频] 脉冲: RMS={rms:.0f}, 阈值={energy_threshold:.0f}, "
                      f"质心={centroid:.0f}Hz, 低频占比={low_ratio:.0%}, "
                      f"脉冲数={pulse_count}")
        if pulse_count >= self.PULSE_MIN_COUNT:
            print(debug_info)

        return pulse_count >= self.PULSE_MIN_COUNT

    def _reset_pulse_state(self):
        """重置脉冲跟踪状态。"""
        self.in_pulse = False
        self.pulse_peak_rms = 0
        self.last_rms = None
        self.last_energy = None
        self.last_spectrum = None


# ===================== GUI 主程序 =====================

class FishGuardApp:
    def __init__(self, root):
        self.root = root
        self.platform = get_platform()
        self.root.title(f"摸鱼保镖  ({self.platform.get_name()})")
        self.root.geometry("960x700")
        self.root.minsize(800, 600)

        # 状态
        self.monitoring = False
        self.last_trigger_time = 0
        self.cooldown = DEFAULT_COOLDOWN
        self.cap = None
        self.camera_index = 0

        # 检测器
        self.motion = MotionDetector()
        self.audio = AudioDetector()

        # ROI 绘制
        self.roi_start = None
        self.roi_current = None
        self.drawing_roi = False
        self.canvas_image_id = None

        self._build_ui()
        self._init_camera_preview()
        self.update_preview()

    def _build_ui(self):
        main = ttk.Frame(self.root, padding=10)
        main.pack(fill=tk.BOTH, expand=True)

        # ===== 左侧：视频预览 =====
        left = ttk.LabelFrame(main, text="摄像头预览（左键拖拽框选门的位置）", padding=5)
        left.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

        self.canvas = tk.Canvas(left, bg="black", width=640, height=480)
        self.canvas.pack(fill=tk.BOTH, expand=True)
        self.canvas.bind("<ButtonPress-1>", self.on_roi_press)
        self.canvas.bind("<B1-Motion>", self.on_roi_drag)
        self.canvas.bind("<ButtonRelease-1>", self.on_roi_release)

        # ===== 右侧：控制面板 =====
        right = ttk.Frame(main, padding=5)
        right.pack(side=tk.RIGHT, fill=tk.Y)

        # --- 平台信息 ---
        plat_frame = ttk.LabelFrame(right, text="运行环境", padding=8)
        plat_frame.pack(fill=tk.X, pady=3)
        ttk.Label(plat_frame, text=f"系统: {self.platform.get_name()}").pack(anchor=tk.W)
        ttk.Label(plat_frame, text=f"Python: {sys.version.split()[0]}").pack(anchor=tk.W)

        # --- 摄像头选择 ---
        cam_frame = ttk.LabelFrame(right, text="摄像头设备", padding=8)
        cam_frame.pack(fill=tk.X, pady=3)

        self.camera_var = tk.StringVar(value="0")
        self.camera_combo = ttk.Combobox(cam_frame, textvariable=self.camera_var, state="readonly", width=18)
        self._refresh_camera_list()
        self.camera_combo.pack(fill=tk.X, pady=2)
        ttk.Button(cam_frame, text="刷新设备列表", command=self._refresh_camera_list).pack(fill=tk.X, pady=2)

        # --- 控制按钮 ---
        ctrl_frame = ttk.LabelFrame(right, text="控制", padding=8)
        ctrl_frame.pack(fill=tk.X, pady=3)

        self.btn_toggle = ttk.Button(ctrl_frame, text="▶ 开始监控", command=self.toggle_monitoring)
        self.btn_toggle.pack(fill=tk.X, pady=3)

        self.chk_audio = tk.BooleanVar(value=True)
        ttk.Checkbutton(ctrl_frame, text="启用音频检测", variable=self.chk_audio).pack(anchor=tk.W, pady=2)

        self.btn_mute = ttk.Button(ctrl_frame, text="🔇 恢复音量", command=self.unmute_system)
        self.btn_mute.pack(fill=tk.X, pady=3)

        ttk.Button(ctrl_frame, text="🔄 重置检测区域", command=self.reset_roi).pack(fill=tk.X, pady=3)

        # --- 灵敏度 ---
        sens_frame = ttk.LabelFrame(right, text="灵敏度设置", padding=8)
        sens_frame.pack(fill=tk.X, pady=3)

        ttk.Label(sens_frame, text="视频灵敏度（门动静）").pack(anchor=tk.W)
        self.scale_video = ttk.Scale(sens_frame, from_=0, to=100, orient=tk.HORIZONTAL,
                                     value=DEFAULT_VIDEO_SENSITIVITY)
        self.scale_video.pack(fill=tk.X)
        self.scale_video.bind("<ButtonRelease-1>", lambda e: self.motion.set_sensitivity(int(self.scale_video.get())))

        ttk.Label(sens_frame, text="音频灵敏度（敲门声）").pack(anchor=tk.W, pady=(8, 0))
        self.scale_audio = ttk.Scale(sens_frame, from_=0, to=100, orient=tk.HORIZONTAL,
                                     value=DEFAULT_AUDIO_SENSITIVITY)
        self.scale_audio.pack(fill=tk.X)
        self.scale_audio.bind("<ButtonRelease-1>", lambda e: self.audio.set_sensitivity(int(self.scale_audio.get())))

        ttk.Label(sens_frame, text="触发冷却时间(秒)").pack(anchor=tk.W, pady=(8, 0))
        self.spin_cooldown = ttk.Spinbox(sens_frame, from_=1, to=30, width=10)
        self.spin_cooldown.set(str(DEFAULT_COOLDOWN))
        self.spin_cooldown.pack(anchor=tk.W)

        # --- 状态 ---
        status_frame = ttk.LabelFrame(right, text="状态", padding=8)
        status_frame.pack(fill=tk.X, pady=3)

        self.lbl_status = ttk.Label(status_frame, text="待机中", foreground="gray")
        self.lbl_status.pack(anchor=tk.W)

        self.lbl_audio_status = ttk.Label(status_frame, text="音频: 未启动", foreground="gray")
        self.lbl_audio_status.pack(anchor=tk.W, pady=(4, 0))

        self.lbl_audio_baseline = ttk.Label(status_frame, text="音频基线: --", foreground="#666")
        self.lbl_audio_baseline.pack(anchor=tk.W, pady=(4, 0))

        self.lbl_last_trigger = ttk.Label(status_frame, text="上次触发: 无", wraplength=200, justify=tk.LEFT)
        self.lbl_last_trigger.pack(anchor=tk.W, pady=(4, 0))

        # --- 提示 ---
        tip = (
            "使用提示:\n"
            "1. 左侧画面框选门的位置\n"
            "2. 首次运行需授权摄像头/麦克风\n"
            "3. 触发后自动隐藏+静音+桌面\n"
            "4. 办公室有电视/音乐? 取消音频检测\n"
            "5. 恢复音量点上方 🔇 按钮"
        )
        ttk.Label(right, text=tip, foreground="#555", wraplength=230, justify=tk.LEFT).pack(fill=tk.X, pady=8)

    def _refresh_camera_list(self):
        cameras = list_camera_details(max_test=5)
        if not cameras:
            self.camera_combo["values"] = ["未检测到摄像头"]
            self.camera_var.set("未检测到摄像头")
            return
        choices = [f"设备 {idx} ({w}x{h} @{fps:.0f}fps)" for idx, w, h, fps in cameras]
        self.camera_combo["values"] = choices
        self.camera_var.set(choices[0])
        self.camera_index = cameras[0][0]
        self.camera_combo.bind("<<ComboboxSelected>>", self._on_camera_select)

    def _on_camera_select(self, event):
        text = self.camera_var.get()
        try:
            idx = int(text.split()[1])
            self.camera_index = idx
        except (IndexError, ValueError):
            pass
        if self.monitoring:
            self.stop_monitoring()
        self._init_camera_preview()

    def _init_camera_preview(self):
        if self.cap and self.cap.isOpened():
            self.cap.release()
        self.cap = cv2.VideoCapture(self.camera_index)
        if not self.cap.isOpened():
            messagebox.showerror("错误", f"无法打开摄像头设备 {self.camera_index}")
            return
        # 尝试读一帧验证摄像头真正可用
        for _ in range(5):
            ret, test_frame = self.cap.read()
            if ret and test_frame is not None and test_frame.size > 0:
                self.cap.set(cv2.CAP_PROP_FPS, 30)
                return
            time.sleep(0.05)
        messagebox.showerror("错误", f"摄像头设备 {self.camera_index} 无法读取画面，可能正被其他程序占用。")

    # ---------- ROI 事件 ----------
    def on_roi_press(self, event):
        if self.monitoring:
            return
        self.drawing_roi = True
        fx, fy = self._canvas_to_frame_coords(event.x, event.y)
        self.roi_start = (fx, fy)
        self.roi_current = (fx, fy)

    def on_roi_drag(self, event):
        if not self.drawing_roi:
            return
        fx, fy = self._canvas_to_frame_coords(event.x, event.y)
        self.roi_current = (fx, fy)

    def on_roi_release(self, event):
        if not self.drawing_roi:
            return
        self.drawing_roi = False
        x1, y1 = self.roi_start
        x2, y2 = self.roi_current
        x1, x2 = min(x1, x2), max(x1, x2)
        y1, y2 = min(y1, y2), max(y1, y2)
        if abs(x2 - x1) > 20 and abs(y2 - y1) > 20:
            self.motion.set_roi((x1, y1, x2, y2))
            print(f"[ROI] 设置检测区域: ({x1}, {y1}, {x2}, {y2})")

    def _canvas_to_frame_coords(self, cx, cy):
        """将 Canvas 上的鼠标坐标转换为原始视频帧坐标（考虑居中缩放和 padding）。"""
        if self.cap is None or not self.cap.isOpened():
            return cx, cy
        fw = int(self.cap.get(cv2.CAP_PROP_FRAME_WIDTH))
        fh = int(self.cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
        if fw <= 0 or fh <= 0:
            return cx, cy
        cw = max(self.canvas.winfo_width(), 1)
        ch = max(self.canvas.winfo_height(), 1)
        scale = min(cw / fw, ch / fh)
        new_w = max(1, int(fw * scale))
        new_h = max(1, int(fh * scale))
        offset_x = (cw - new_w) / 2
        offset_y = (ch - new_h) / 2
        fx = int((cx - offset_x) / scale)
        fy = int((cy - offset_y) / scale)
        return max(0, min(fw - 1, fx)), max(0, min(fh - 1, fy))

    def _draw_chinese_text(self, frame, text, pos, color=(255, 255, 0), font_size=20):
        """使用 PIL 在 OpenCV 帧上绘制中文文字（解决 cv2.putText 不支持中文的问题）。"""
        img_pil = Image.fromarray(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB))
        draw = ImageDraw.Draw(img_pil)
        font = None
        for fp in ["/System/Library/Fonts/PingFang.ttc",
                   "/System/Library/Fonts/STHeiti Light.ttc",
                   "/System/Library/Fonts/STHeiti Medium.ttc",
                   "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
                   "/usr/share/fonts/truetype/wqy/wqy-microhei.ttc",
                   "C:/Windows/Fonts/simhei.ttf",
                   "C:/Windows/Fonts/simsun.ttc",
                   "C:/Windows/Fonts/msyh.ttc"]:
            try:
                font = ImageFont.truetype(fp, font_size)
                break
            except Exception:
                continue
        if font is None:
            font = ImageFont.load_default()
        r, g, b = color[2], color[1], color[0]
        draw.text(pos, text, font=font, fill=(r, g, b))
        return cv2.cvtColor(np.array(img_pil), cv2.COLOR_RGB2BGR)

    def reset_roi(self):
        self.motion.set_roi(None)
        self.roi_start = None
        self.roi_current = None
        print("[ROI] 已重置")

    # ---------- 预览循环 ----------
    def update_preview(self):
        if self.cap is None or not self.cap.isOpened():
            self.root.after(100, self.update_preview)
            return

        ret, frame = self.cap.read()
        if not ret:
            self.root.after(50, self.update_preview)
            return

        if self.monitoring:
            triggered, frame = self.motion.detect(frame)
            if triggered:
                self._do_trigger("视频: 检测到门区域变化")

        # 绘制 ROI
        if self.drawing_roi and self.roi_start and self.roi_current:
            x1, y1 = self.roi_start
            x2, y2 = self.roi_current
            cv2.rectangle(frame, (x1, y1), (x2, y2), (255, 255, 0), 2)
        elif not self.monitoring:
            roi = self.motion.roi
            if roi:
                x1, y1, x2, y2 = roi
                cv2.rectangle(frame, (x1, y1), (x2, y2), (255, 255, 0), 2)
                frame = self._draw_chinese_text(frame, "检测区域", (x1, y1 - 25), (255, 255, 0), 18)

        # 转换为 Tk 图像
        if frame is None or frame.size == 0:
            self.root.after(50, self.update_preview)
            return

        frame = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        h, w = frame.shape[:2]
        if h <= 0 or w <= 0:
            self.root.after(50, self.update_preview)
            return

        cw = max(self.canvas.winfo_width(), 1)
        ch = max(self.canvas.winfo_height(), 1)
        scale = min(cw / w, ch / h)
        new_w = max(1, int(w * scale))
        new_h = max(1, int(h * scale))
        frame = cv2.resize(frame, (new_w, new_h))

        img = Image.fromarray(frame)
        imgtk = ImageTk.PhotoImage(image=img)
        self.canvas.imgtk = imgtk
        if self.canvas_image_id is None:
            self.canvas_image_id = self.canvas.create_image(cw // 2, ch // 2, image=imgtk, anchor=tk.CENTER)
        else:
            self.canvas.coords(self.canvas_image_id, cw // 2, ch // 2)
            self.canvas.itemconfig(self.canvas_image_id, image=imgtk)

        self.root.after(30, self.update_preview)

    # ---------- 监控开关 ----------
    def toggle_monitoring(self):
        if self.monitoring:
            self.stop_monitoring()
        else:
            self.start_monitoring()

    def start_monitoring(self):
        if self.motion.roi is None:
            if not messagebox.askyesno("提示", "你还没有框选门的检测区域，是否使用全画面检测？"):
                return
            if not self._set_full_frame_roi():
                messagebox.showerror("错误", "无法获取摄像头画面尺寸，不能启用全画面检测。")
                return

        try:
            self.cooldown = float(self.spin_cooldown.get())
        except ValueError:
            self.cooldown = DEFAULT_COOLDOWN

        self.monitoring = True
        self.motion.reset()
        self.btn_toggle.config(text="⏹ 停止监控")
        self.lbl_status.config(text="监控中 🟢", foreground="green")

        if self.chk_audio.get() and pyaudio and self.audio.start():
            self.lbl_audio_status.config(text="音频: 校准中（请保持安静2秒）", foreground="orange")
            self.root.update_idletasks()

            if self.audio.calibrate(duration=2.0):
                self.lbl_audio_status.config(text="音频: 监听中 🟢", foreground="green")
                self.lbl_audio_baseline.config(text=f"音频基线: {self.audio.get_baseline_info()}")
            else:
                self.lbl_audio_status.config(text="音频: 校准失败，使用默认阈值 ⚠️", foreground="orange")
                self.lbl_audio_baseline.config(text="音频基线: 校准失败")

            self.audio_thread = threading.Thread(target=self._audio_loop, daemon=True)
            self.audio_thread.start()
        elif not self.chk_audio.get():
            self.lbl_audio_status.config(text="音频: 已禁用", foreground="gray")
            self.lbl_audio_baseline.config(text="音频基线: --")
        else:
            status = "未安装 pyaudio" if pyaudio is None else "启动失败"
            self.lbl_audio_status.config(text=f"音频: {status} ⚠️", foreground="orange")
            print(f"[音频] {status}")

        print("[系统] 监控已启动")

    def _set_full_frame_roi(self):
        if self.cap is None or not self.cap.isOpened():
            return False
        fw = int(self.cap.get(cv2.CAP_PROP_FRAME_WIDTH))
        fh = int(self.cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
        if fw <= 0 or fh <= 0:
            ret, frame = self.cap.read()
            if not ret or frame is None or frame.size == 0:
                return False
            fh, fw = frame.shape[:2]
        self.motion.set_roi((0, 0, fw, fh))
        print(f"[ROI] 使用全画面检测: (0, 0, {fw}, {fh})")
        return True

    def stop_monitoring(self):
        self.monitoring = False
        self.audio.stop()
        self.btn_toggle.config(text="▶ 开始监控")
        self.lbl_status.config(text="已停止 🔴", foreground="red")
        self.lbl_audio_status.config(text="音频: 未启动", foreground="gray")
        self.lbl_audio_baseline.config(text="音频基线: --")
        print("[系统] 监控已停止")

    def unmute_system(self):
        self.platform.unmute_system()
        print("[系统] 已尝试恢复音量")

    # ---------- 音频循环 ----------
    def _audio_loop(self):
        while self.monitoring and self.audio.running:
            chunk = self.audio.read_chunk()
            if chunk is not None:
                triggered = self.audio.detect(chunk)
                if triggered:
                    self._do_trigger("音频: 检测到敲门声")
            time.sleep(0.01)

    # ---------- 触发 ----------
    def _do_trigger(self, reason):
        now = time.time()
        if now - self.last_trigger_time < self.cooldown:
            return
        self.last_trigger_time = now

        ts = datetime.now().strftime("%H:%M:%S")
        msg = f"[{ts}] {reason} -> 执行保护"
        print(msg)
        self.lbl_last_trigger.config(text=f"上次触发: {ts}\n原因: {reason}")

        def panic():
            self.platform.mute_system()
            self.platform.hide_current_app()
            time.sleep(0.1)
            self.platform.show_desktop()

        threading.Thread(target=panic, daemon=True).start()

    def on_close(self):
        self.stop_monitoring()
        if self.cap:
            self.cap.release()
        self.root.destroy()


# ===================== 入口 =====================

def main():
    root = tk.Tk()
    app = FishGuardApp(root)
    root.protocol("WM_DELETE_WINDOW", app.on_close)
    root.mainloop()


if __name__ == "__main__":
    main()
