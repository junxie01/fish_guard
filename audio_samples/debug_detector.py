#!/usr/bin/env python3
"""调试 AudioDetector，查看每个 chunk 的特征值。"""

import os
import numpy as np
import soundfile as sf
from scipy import signal as sig

AUDIO_SAMPLE_RATE = 44100
AUDIO_CHUNK_SIZE = 1024

def load_audio(path):
    data, sr = sf.read(path, dtype='float32')
    if data.ndim > 1:
        data = np.mean(data, axis=1)
    if sr != AUDIO_SAMPLE_RATE:
        num_samples = int(len(data) * AUDIO_SAMPLE_RATE / sr)
        data = sig.resample(data, num_samples)
    return data

def analyze_chunks(path, label):
    print(f"\n{'='*60}")
    print(f"调试: {label}")
    print(f"{'='*60}")

    data = load_audio(path)
    chunk_size = AUDIO_CHUNK_SIZE

    print(f"  总样本数: {len(data)}, 总 chunk: {len(data)//chunk_size}")

    rms_values = []
    centroid_values = []
    low_ratio_values = []
    energy_values = []

    for i in range(0, len(data) - chunk_size, chunk_size):
        chunk = (data[i:i+chunk_size] * 32767).astype(np.int16).astype(np.float64)
        rms = np.sqrt(np.mean(chunk ** 2))
        rms_values.append(rms)

        fft_vals = np.fft.rfft(chunk)
        freqs = np.fft.rfftfreq(len(chunk), 1.0 / AUDIO_SAMPLE_RATE)
        mags = np.abs(fft_vals)
        power = mags ** 2
        total_power = np.sum(power) + 1e-10

        if np.sum(mags) > 0:
            centroid = np.sum(freqs * mags) / np.sum(mags)
        else:
            centroid = 0
        centroid_values.append(centroid)

        low_mask = (freqs >= 20) & (freqs <= 1000)
        low_ratio = np.sum(power[low_mask]) / total_power
        low_ratio_values.append(low_ratio)

        total_energy = float(np.sum(power))
        energy_values.append(total_energy)

    rms_arr = np.array(rms_values)
    cent_arr = np.array(centroid_values)
    low_arr = np.array(low_ratio_values)
    energy_arr = np.array(energy_values)

    print(f"  RMS: min={rms_arr.min():.0f}, max={rms_arr.max():.0f}, mean={rms_arr.mean():.0f}, median={np.median(rms_arr):.0f}")
    print(f"  频谱质心: min={cent_arr.min():.0f}, max={cent_arr.max():.0f}, mean={cent_arr.mean():.0f}")
    print(f"  低频占比: min={low_arr.min():.1%}, max={low_arr.max():.1%}, mean={low_arr.mean():.1%}")
    print(f"  总能量: min={energy_arr.min():.2e}, max={energy_arr.max():.2e}, mean={energy_arr.mean():.2e}")

    # 检查哪些 chunk 通过了各个过滤条件
    # 条件1: 频谱质心 < 2000
    pass_centroid = cent_arr < 2000
    print(f"  通过质心过滤(<2000): {np.sum(pass_centroid)}/{len(cent_arr)}")

    # 条件2: 低频占比 > 40%
    pass_low = low_arr > 0.40
    print(f"  通过低频过滤(>40%): {np.sum(pass_low)}/{len(low_arr)}")

    # 条件3: RMS > 阈值（假设基线100，阈值=3倍=300）
    threshold = 300
    pass_rms = rms_arr > threshold
    print(f"  通过RMS过滤(>{threshold}): {np.sum(pass_rms)}/{len(rms_arr)}")

    # 同时通过所有条件的
    pass_all = pass_centroid & pass_low & pass_rms
    print(f"  同时通过所有条件: {np.sum(pass_all)}/{len(pass_all)}")

    # Onset 检测：能量突增 3 倍
    if len(energy_arr) > 1:
        ratios = energy_arr[1:] / (energy_arr[:-1] + 1e-10)
        pass_onset = ratios > 3.0
        print(f"  能量突增>3倍: {np.sum(pass_onset)}/{len(pass_onset)}")

    # 找出 RMS 最高的 5 个 chunk
    top_indices = np.argsort(rms_arr)[-5:]
    print(f"  RMS 最高的 5 个 chunk:")
    for idx in reversed(top_indices):
        print(f"    chunk {idx}: RMS={rms_arr[idx]:.0f}, 质心={cent_arr[idx]:.0f}Hz, 低频={low_arr[idx]:.1%}")


def main():
    sample_dir = os.path.dirname(os.path.abspath(__file__))

    files = [
        ('creatorshome-knock-on-a-door-327172.mp3', '敲门声1'),
        ('tanweraman-door-knock-505136.mp3', '敲门声2'),
        ('speech_sim.wav', '模拟说话声'),
        ('keyboard_sim.wav', '模拟键盘声'),
        ('music_sim.wav', '模拟音乐声'),
    ]

    for filename, label in files:
        path = os.path.join(sample_dir, filename)
        if os.path.exists(path):
            analyze_chunks(path, label)
        else:
            print(f"  跳过: {filename}")


if __name__ == '__main__':
    main()
