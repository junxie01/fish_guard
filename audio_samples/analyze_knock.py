#!/usr/bin/env python3
"""
敲门声音频特征分析脚本
分析敲门声在时域、频域、时频域的独特特征
并与非敲门声（说话、键盘、音乐）进行对比
"""

import os
import sys
import tempfile
import numpy as np
import soundfile as sf

os.environ.setdefault("MPLCONFIGDIR", os.path.join(tempfile.gettempdir(), "fish_guard_matplotlib"))

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from scipy import signal, fft
from scipy.fftpack import dct

SAMPLE_DIR = os.path.dirname(os.path.abspath(__file__))
OUT_DIR = os.path.join(SAMPLE_DIR, 'analysis_output')
os.makedirs(OUT_DIR, exist_ok=True)

def load_audio(path, target_sr=44100):
    """加载音频并重采样到目标采样率。"""
    data, sr = sf.read(path, dtype='float32')
    # 转为单声道
    if data.ndim > 1:
        data = np.mean(data, axis=1)
    # 重采样
    if sr != target_sr:
        num_samples = int(len(data) * target_sr / sr)
        data = signal.resample(data, num_samples)
    return data, target_sr

def compute_envelope(data, sr, window_ms=10):
    """计算音频包络（滑动窗口 RMS）。"""
    window_size = int(sr * window_ms / 1000)
    envelope = []
    for i in range(0, len(data), window_size):
        chunk = data[i:i+window_size]
        if len(chunk) > 0:
            envelope.append(np.sqrt(np.mean(chunk**2)))
    return np.array(envelope)

def compute_stft(data, sr, n_fft=2048, hop_length=512):
    """计算 STFT 频谱图。"""
    f, t, Zxx = signal.stft(data, sr, nperseg=n_fft, noverlap=n_fft-hop_length)
    return f, t, np.abs(Zxx)

def compute_mfcc(data, sr, n_mfcc=13, n_fft=2048, hop_length=512, n_mels=40):
    """手动计算 MFCC 特征。"""
    # 1. 预加重
    pre_emphasis = 0.97
    emphasized = np.append(data[0], data[1:] - pre_emphasis * data[:-1])

    # 2. 分帧
    frame_length = n_fft
    num_frames = 1 + (len(emphasized) - frame_length) // hop_length
    frames = np.zeros((num_frames, frame_length))
    for i in range(num_frames):
        frames[i] = emphasized[i*hop_length : i*hop_length+frame_length]

    # 3. 加汉明窗
    window = np.hamming(frame_length)
    frames *= window

    # 4. FFT -> 功率谱
    mag_frames = np.abs(np.fft.rfft(frames, n_fft))
    pow_frames = (mag_frames ** 2) / n_fft

    # 5. Mel 滤波器组
    def hz_to_mel(hz):
        return 2595 * np.log10(1 + hz / 700)
    def mel_to_hz(mel):
        return 700 * (10 ** (mel / 2595) - 1)

    low_freq = 0
    high_freq = sr / 2
    low_mel = hz_to_mel(low_freq)
    high_mel = hz_to_mel(high_freq)
    mel_points = np.linspace(low_mel, high_mel, n_mels + 2)
    hz_points = mel_to_hz(mel_points)
    bin_points = np.floor((n_fft + 1) * hz_points / sr).astype(int)

    filter_bank = np.zeros((n_mels, int(np.floor(n_fft/2 + 1))))
    for m in range(1, n_mels + 1):
        f_m_minus = bin_points[m - 1]
        f_m = bin_points[m]
        f_m_plus = bin_points[m + 1]
        for k in range(f_m_minus, f_m):
            filter_bank[m-1, k] = (k - bin_points[m-1]) / (bin_points[m] - bin_points[m-1])
        for k in range(f_m, f_m_plus):
            filter_bank[m-1, k] = (bin_points[m+1] - k) / (bin_points[m+1] - bin_points[m])

    filter_bank = np.where(filter_bank == 0, np.finfo(float).eps, filter_bank)
    mel_spec = np.dot(pow_frames, filter_bank.T)
    mel_spec = np.where(mel_spec == 0, np.finfo(float).eps, mel_spec)
    log_mel_spec = np.log(mel_spec)

    # 6. DCT -> MFCC
    mfcc = dct(log_mel_spec, type=2, axis=1, norm='ortho')[:, :n_mfcc]
    return mfcc

def compute_zcr(data, sr, frame_length=1024, hop_length=512):
    """计算每帧零交叉率。"""
    num_frames = 1 + (len(data) - frame_length) // hop_length
    zcr = []
    for i in range(num_frames):
        frame = data[i*hop_length : i*hop_length+frame_length]
        zcr.append(np.sum(np.diff(np.sign(frame)) != 0) / len(frame))
    return np.array(zcr)

def compute_spectral_centroid(data, sr, n_fft=2048, hop_length=512):
    """计算频谱质心。"""
    num_frames = 1 + (len(data) - n_fft) // hop_length
    centroids = []
    freqs = np.fft.rfftfreq(n_fft, 1/sr)
    for i in range(num_frames):
        frame = data[i*hop_length : i*hop_length+n_fft] * np.hanning(n_fft)
        mag = np.abs(np.fft.rfft(frame))
        if np.sum(mag) > 0:
            centroids.append(np.sum(freqs * mag) / np.sum(mag))
        else:
            centroids.append(0)
    return np.array(centroids)

def compute_band_energy(data, sr, n_fft=2048, hop_length=512):
    """计算各频带的能量占比。"""
    num_frames = 1 + (len(data) - n_fft) // hop_length
    bands = {
        'very_low': (20, 100),
        'low': (100, 400),
        'mid': (400, 1000),
        'high': (1000, 4000),
        'very_high': (4000, sr//2),
    }
    freqs = np.fft.rfftfreq(n_fft, 1/sr)
    results = {k: [] for k in bands}
    for i in range(num_frames):
        frame = data[i*hop_length : i*hop_length+n_fft] * np.hanning(n_fft)
        mag = np.abs(np.fft.rfft(frame))
        power = mag ** 2
        total = np.sum(power) + 1e-10
        for name, (lo, hi) in bands.items():
            mask = (freqs >= lo) & (freqs < hi)
            results[name].append(np.sum(power[mask]) / total)
    return {k: np.array(v) for k, v in results.items()}

def compute_onset_strength(data, sr, hop_length=512):
    """计算 onset strength（帧间频谱差分的能量）。"""
    num_frames = 1 + (len(data) - 2048) // hop_length
    onset = []
    prev_mag = None
    freqs = np.fft.rfftfreq(2048, 1/sr)
    for i in range(num_frames):
        frame = data[i*hop_length : i*hop_length+2048] * np.hanning(2048)
        mag = np.abs(np.fft.rfft(frame))
        if prev_mag is not None:
            diff = np.maximum(mag - prev_mag, 0)
            onset.append(np.sum(diff))
        else:
            onset.append(0)
        prev_mag = mag
    return np.array(onset)

def find_knock_events(data, sr, threshold_ratio=0.3, min_gap_ms=100):
    """基于包络峰值检测敲门事件（一次敲门包含多声敲击）。"""
    envelope = compute_envelope(data, sr, window_ms=5)
    threshold = np.max(envelope) * threshold_ratio
    peaks = []
    in_event = False
    gap_frames = int(min_gap_ms / 5)  # 5ms per envelope sample
    for i, val in enumerate(envelope):
        if val > threshold and not in_event:
            peaks.append(i)
            in_event = True
        elif val < threshold and in_event:
            # 检查是否过了足够的静默期
            if i > 0 and (not peaks or i - peaks[-1] > gap_frames):
                in_event = False
    return peaks, envelope

def analyze_file(path, label, color='blue'):
    """对单个音频文件进行全面分析。"""
    print(f"\n{'='*60}")
    print(f"分析: {label}")
    print(f"文件: {os.path.basename(path)}")
    print(f"{'='*60}")

    data, sr = load_audio(path)
    duration = len(data) / sr
    print(f"  时长: {duration:.3f}s, 采样率: {sr}Hz, 样本数: {len(data)}")

    # 1. 时域特征
    peak = np.max(np.abs(data))
    rms = np.sqrt(np.mean(data**2))
    print(f"  峰值: {peak:.4f}, RMS: {rms:.4f}")

    # 2. 包络和事件检测
    peaks_idx, envelope = find_knock_events(data, sr, threshold_ratio=0.15, min_gap_ms=80)
    print(f"  检测到 {len(peaks_idx)} 个敲击事件")
    if len(peaks_idx) >= 2:
        intervals = np.diff(peaks_idx) * 5  # ms
        print(f"  敲击间隔: mean={np.mean(intervals):.0f}ms, std={np.std(intervals):.0f}ms")

    # 3. 频域特征（全段平均频谱）
    n_fft = 2048
    hop = 512
    num_frames = 1 + (len(data) - n_fft) // hop
    spec_accum = np.zeros(n_fft // 2 + 1)
    for i in range(num_frames):
        frame = data[i*hop : i*hop+n_fft] * np.hanning(n_fft)
        spec_accum += np.abs(np.fft.rfft(frame))
    avg_spec = spec_accum / num_frames
    freqs = np.fft.rfftfreq(n_fft, 1/sr)

    # 频谱质心
    centroid = np.sum(freqs * avg_spec) / np.sum(avg_spec)
    print(f"  频谱质心: {centroid:.1f}Hz")

    # 频带能量
    total_energy = np.sum(avg_spec**2) + 1e-10
    band_ratios = {}
    for lo, hi, name in [(20,100,'very_low'), (100,400,'low'), (400,1000,'mid'),
                         (1000,4000,'high'), (4000,22050,'very_high')]:
        mask = (freqs >= lo) & (freqs < hi)
        band_ratios[name] = np.sum(avg_spec[mask]**2) / total_energy
    print(f"  频带能量占比:")
    for name, val in band_ratios.items():
        print(f"    {name}: {val:.1%}")

    # 4. 每帧特征
    zcr = compute_zcr(data, sr)
    spec_cent = compute_spectral_centroid(data, sr)
    band_energy = compute_band_energy(data, sr)
    onset = compute_onset_strength(data, sr)
    mfcc = compute_mfcc(data, sr)

    print(f"  ZCR (均值±std): {np.mean(zcr):.4f} ± {np.std(zcr):.4f}")
    print(f"  频谱质心 (均值±std): {np.mean(spec_cent):.1f} ± {np.std(spec_cent):.1f} Hz")
    print(f"  Onset strength (均值±std): {np.mean(onset):.2e} ± {np.std(onset):.2e}")
    print(f"  MFCC 均值 (前6维): {' '.join([f'{v:.2f}' for v in np.mean(mfcc, axis=0)[:6]])}")

    return {
        'label': label,
        'data': data,
        'sr': sr,
        'duration': duration,
        'peak': peak,
        'rms': rms,
        'envelope': envelope,
        'peaks_idx': peaks_idx,
        'avg_spec': avg_spec,
        'freqs': freqs,
        'centroid': centroid,
        'band_ratios': band_ratios,
        'zcr': zcr,
        'spec_cent': spec_cent,
        'onset': onset,
        'mfcc': mfcc,
        'band_energy': band_energy,
        'color': color,
    }

def generate_comparison_sounds(sr=44100, duration=2.0):
    """生成对比音频：说话声模拟、键盘声模拟、音乐模拟。"""
    t = np.linspace(0, duration, int(sr * duration))
    samples = {}

    # 1. 模拟说话声（基频 120-250Hz，丰富的谐波，缓慢变化）
    f0 = 180  # 基频
    speech = np.zeros_like(t)
    for h in range(1, 8):
        amp = 1.0 / h
        # 添加频率抖动模拟自然语音
        freq_var = f0 * h * (1 + 0.02 * np.sin(2*np.pi*5*t))
        phase = np.cumsum(2*np.pi*freq_var/sr)
        speech += amp * np.sin(phase)
    # 添加噪声模拟呼吸/摩擦音
    speech += 0.3 * np.random.randn(len(t))
    # 添加包络变化
    env = 0.5 + 0.5 * np.sin(2*np.pi*3*t)
    speech *= env
    samples['speech_sim'] = ('模拟说话声', speech * 0.5)

    # 2. 模拟键盘敲击声（高频脉冲，窄带）
    keyboard = np.zeros_like(t)
    for _ in range(15):  # 15次随机敲击
        start = np.random.uniform(0.1, duration - 0.2)
        idx = int(start * sr)
        # 高频衰减脉冲
        click_len = int(0.02 * sr)
        if idx + click_len < len(t):
            click = np.random.randn(click_len) * np.exp(-np.linspace(0, 15, click_len))
            keyboard[idx:idx+click_len] += click
    samples['keyboard_sim'] = ('模拟键盘声', keyboard * 0.8)

    # 3. 模拟音乐（多个稳定频率，持续能量）
    music = np.zeros_like(t)
    notes = [262, 330, 392, 523]  # C大调和弦
    for freq in notes:
        music += 0.25 * np.sin(2*np.pi*freq*t)
    # 添加缓慢变化的包络
    music *= (0.3 + 0.7 * np.abs(np.sin(2*np.pi*0.5*t)))
    samples['music_sim'] = ('模拟音乐声', music * 0.6)

    return samples

def save_comparison_wavs(samples, sr=44100):
    """保存对比音频为 WAV 文件供后续验证。"""
    for key, (label, data) in samples.items():
        path = os.path.join(SAMPLE_DIR, f'{key}.wav')
        sf.write(path, data, sr)
        print(f"  已保存对比音频: {path}")

def plot_comparison(results, out_path):
    """绘制所有样本的对比图。"""
    n = len(results)
    fig, axes = plt.subplots(n, 5, figsize=(24, 4*n))
    if n == 1:
        axes = axes.reshape(1, -1)

    for row, r in enumerate(results):
        data = r['data']
        sr = r['sr']
        color = r['color']
        label = r['label']

        # 1. 时域波形 + 包络
        ax = axes[row, 0]
        t = np.arange(len(data)) / sr
        ax.plot(t, data, color=color, alpha=0.6, linewidth=0.5)
        env_t = np.arange(len(r['envelope'])) * 0.005
        ax.plot(env_t, r['envelope'], color='red', linewidth=1.5, label='envelope')
        for pk in r['peaks_idx']:
            ax.axvline(pk * 0.005, color='green', linestyle='--', alpha=0.5)
        ax.set_title(f'{label}\nWaveform & Envelope')
        ax.set_xlabel('Time (s)')
        ax.set_ylabel('Amplitude')
        ax.set_xlim(0, r['duration'])
        ax.legend(fontsize=7)

        # 2. 平均频谱
        ax = axes[row, 1]
        freqs = r['freqs']
        spec = r['avg_spec']
        ax.semilogy(freqs, spec, color=color, linewidth=1)
        ax.axvline(r['centroid'], color='red', linestyle='--', label=f'centroid={r["centroid"]:.0f}Hz')
        ax.set_title('Average Spectrum')
        ax.set_xlabel('Frequency (Hz)')
        ax.set_ylabel('Magnitude')
        ax.set_xlim(20, 8000)
        ax.legend(fontsize=7)

        # 3. 频谱图
        ax = axes[row, 2]
        f, t_stft, Z = compute_stft(data, sr)
        ax.pcolormesh(t_stft, f, 20*np.log10(Z + 1e-10), shading='gouraud', cmap='viridis')
        ax.set_title('Spectrogram')
        ax.set_xlabel('Time (s)')
        ax.set_ylabel('Frequency (Hz)')
        ax.set_ylim(20, 4000)

        # 4. 频带能量随时间变化
        ax = axes[row, 3]
        be = r['band_energy']
        time_frames = np.arange(len(be['low'])) * 512 / sr
        ax.plot(time_frames, be['very_low'], label='20-100Hz', linewidth=1)
        ax.plot(time_frames, be['low'], label='100-400Hz', linewidth=1)
        ax.plot(time_frames, be['mid'], label='400-1000Hz', linewidth=1)
        ax.plot(time_frames, be['high'], label='1-4kHz', linewidth=1)
        ax.set_title('Band Energy Over Time')
        ax.set_xlabel('Time (s)')
        ax.set_ylabel('Energy Ratio')
        ax.legend(fontsize=7)
        ax.set_ylim(0, 1)

        # 5. ZCR + 频谱质心 + Onset
        ax = axes[row, 4]
        min_len = min(len(r['zcr']), len(r['spec_cent']), len(r['onset']))
        time_frames = np.arange(min_len) * 512 / sr
        zcr_plot = r['zcr'][:min_len]
        spec_plot = r['spec_cent'][:min_len]
        onset_plot = r['onset'][:min_len]
        ax_twin = ax.twinx()
        ax.plot(time_frames, zcr_plot, color='blue', label='ZCR', linewidth=1)
        ax_twin.plot(time_frames, spec_plot/1000, color='red', label='Centroid(kHz)', linewidth=1, alpha=0.7)
        ax_twin.plot(time_frames, onset_plot/(np.max(onset_plot)+1e-10), color='green', label='Onset(norm)', linewidth=1, alpha=0.7)
        ax.set_title('ZCR / Centroid / Onset')
        ax.set_xlabel('Time (s)')
        ax.set_ylabel('ZCR', color='blue')
        ax_twin.set_ylabel('Centroid(kHz) / Onset', color='red')
        ax.legend(loc='upper left', fontsize=7)
        ax_twin.legend(loc='upper right', fontsize=7)

    plt.tight_layout()
    plt.savefig(out_path, dpi=150, bbox_inches='tight')
    plt.close()
    print(f"\n对比图已保存: {out_path}")

def plot_feature_summary(results, out_path):
    """绘制特征汇总对比图。"""
    fig, axes = plt.subplots(2, 3, figsize=(15, 8))

    labels = [r['label'] for r in results]
    colors = [r['color'] for r in results]

    # 1. 频谱质心对比
    ax = axes[0, 0]
    centroids = [r['centroid'] for r in results]
    bars = ax.bar(labels, centroids, color=colors, alpha=0.7)
    ax.set_title('Spectral Centroid (Hz)')
    ax.set_ylabel('Hz')
    for bar, val in zip(bars, centroids):
        ax.text(bar.get_x() + bar.get_width()/2, bar.get_height() + 50, f'{val:.0f}',
                ha='center', va='bottom', fontsize=9)

    # 2. ZCR 对比
    ax = axes[0, 1]
    zcr_means = [np.mean(r['zcr']) for r in results]
    bars = ax.bar(labels, zcr_means, color=colors, alpha=0.7)
    ax.set_title('Mean ZCR')
    for bar, val in zip(bars, zcr_means):
        ax.text(bar.get_x() + bar.get_width()/2, bar.get_height() + 0.001, f'{val:.4f}',
                ha='center', va='bottom', fontsize=9)

    # 3. Onset strength 对比
    ax = axes[0, 2]
    onset_means = [np.mean(r['onset']) for r in results]
    bars = ax.bar(labels, onset_means, color=colors, alpha=0.7)
    ax.set_title('Mean Onset Strength')
    for bar, val in zip(bars, onset_means):
        ax.text(bar.get_x() + bar.get_width()/2, bar.get_height() + max(onset_means)*0.02, f'{val:.2e}',
                ha='center', va='bottom', fontsize=9)

    # 4. 低频占比 (20-400Hz)
    ax = axes[1, 0]
    low_ratios = [r['band_ratios']['very_low'] + r['band_ratios']['low'] for r in results]
    bars = ax.bar(labels, low_ratios, color=colors, alpha=0.7)
    ax.set_title('Low Freq Ratio (20-400Hz)')
    ax.set_ylabel('Ratio')
    for bar, val in zip(bars, low_ratios):
        ax.text(bar.get_x() + bar.get_width()/2, bar.get_height() + 0.01, f'{val:.1%}',
                ha='center', va='bottom', fontsize=9)

    # 5. 中频占比 (400-1000Hz)
    ax = axes[1, 1]
    mid_ratios = [r['band_ratios']['mid'] for r in results]
    bars = ax.bar(labels, mid_ratios, color=colors, alpha=0.7)
    ax.set_title('Mid Freq Ratio (400-1000Hz)')
    for bar, val in zip(bars, mid_ratios):
        ax.text(bar.get_x() + bar.get_width()/2, bar.get_height() + 0.01, f'{val:.1%}',
                ha='center', va='bottom', fontsize=9)

    # 6. 事件数量 + 间隔
    ax = axes[1, 2]
    n_events = [len(r['peaks_idx']) for r in results]
    bars = ax.bar(labels, n_events, color=colors, alpha=0.7)
    ax.set_title('Detected Event Count')
    ax.set_ylabel('Count')
    for bar, val in zip(bars, n_events):
        ax.text(bar.get_x() + bar.get_width()/2, bar.get_height() + 0.1, f'{val}',
                ha='center', va='bottom', fontsize=9)

    plt.tight_layout()
    plt.savefig(out_path, dpi=150, bbox_inches='tight')
    plt.close()
    print(f"特征汇总图已保存: {out_path}")

def main():
    # 1. 分析真实的敲门声音频
    knock_files = [
        ('creatorshome-knock-on-a-door-327172.mp3', '敲门声1', 'blue'),
        ('tanweraman-door-knock-505136.mp3', '敲门声2', 'navy'),
    ]

    results = []
    for filename, label, color in knock_files:
        path = os.path.join(SAMPLE_DIR, filename)
        if os.path.exists(path):
            results.append(analyze_file(path, label, color))

    # 2. 生成并分析对比音频
    print(f"\n{'='*60}")
    print("生成对比音频样本...")
    print(f"{'='*60}")
    comparison_samples = generate_comparison_sounds()
    save_comparison_wavs(comparison_samples)

    for key, (label, data) in comparison_samples.items():
        path = os.path.join(SAMPLE_DIR, f'{key}.wav')
        # 写入临时文件以便 analyze_file 读取
        sf.write(path, data, 44100)
        color_map = {'speech_sim': 'orange', 'keyboard_sim': 'green', 'music_sim': 'purple'}
        results.append(analyze_file(path, label, color_map.get(key, 'gray')))

    # 3. 绘制对比图
    plot_comparison(results, os.path.join(OUT_DIR, 'comparison_analysis.png'))
    plot_feature_summary(results, os.path.join(OUT_DIR, 'feature_summary.png'))

    # 4. 输出关键发现
    print(f"\n{'='*60}")
    print("关键发现总结")
    print(f"{'='*60}")

    knock_results = [r for r in results if '敲门' in r['label']]
    non_knock = [r for r in results if '敲门' not in r['label']]

    if knock_results:
        avg_centroid = np.mean([r['centroid'] for r in knock_results])
        avg_zcr = np.mean([np.mean(r['zcr']) for r in knock_results])
        avg_low_ratio = np.mean([r['band_ratios']['very_low'] + r['band_ratios']['low'] for r in knock_results])
        avg_mid_ratio = np.mean([r['band_ratios']['mid'] for r in knock_results])

        print(f"\n敲门声平均特征:")
        print(f"  频谱质心: {avg_centroid:.0f} Hz")
        print(f"  ZCR: {avg_zcr:.4f}")
        print(f"  低频占比(20-400Hz): {avg_low_ratio:.1%}")
        print(f"  中频占比(400-1000Hz): {avg_mid_ratio:.1%}")

    if non_knock:
        print(f"\n非敲门声平均特征:")
        for r in non_knock:
            print(f"  {r['label']}:")
            print(f"    频谱质心: {r['centroid']:.0f} Hz")
            print(f"    ZCR: {np.mean(r['zcr']):.4f}")
            print(f"    低频占比: {r['band_ratios']['very_low'] + r['band_ratios']['low']:.1%}")
            print(f"    中频占比: {r['band_ratios']['mid']:.1%}")

    print(f"\n所有分析结果已保存到: {OUT_DIR}")

if __name__ == '__main__':
    main()
