#!/usr/bin/env python3
"""
测试新的 AudioDetector 对真实敲门声样本的检测效果。
使用 fake_time 正确模拟 chunk 间隔。
"""

import os
import sys
from pathlib import Path

import numpy as np
import soundfile as sf
from scipy import signal as sig

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from fish_guard import AUDIO_CHUNK_SIZE, AUDIO_SAMPLE_RATE, AudioDetector


def test_file(path, label, detector):
    print(f"\n{'='*60}")
    print(f"测试: {label}")
    print(f"{'='*60}")

    data, sr = sf.read(path, dtype='float32')
    if data.ndim > 1:
        data = np.mean(data, axis=1)
    if sr != AUDIO_SAMPLE_RATE:
        num_samples = int(len(data) * AUDIO_SAMPLE_RATE / sr)
        data = sig.resample(data, num_samples)

    triggered = False
    total_chunks = 0
    onset_count = 0
    chunk_time = 0.0
    chunk_duration = AUDIO_CHUNK_SIZE / AUDIO_SAMPLE_RATE

    for i in range(0, len(data) - AUDIO_CHUNK_SIZE, AUDIO_CHUNK_SIZE):
        chunk = (data[i:i+AUDIO_CHUNK_SIZE] * 32767).astype(np.int16)
        total_chunks += 1
        result = detector.detect(chunk, now=chunk_time)
        chunk_time += chunk_duration
        if result:
            triggered = True
            onset_count += 1

    print(f"  总 chunk 数: {total_chunks}")
    print(f"  检测到触发: {triggered}")
    print(f"  有效 onset 数: {onset_count}")
    return triggered, onset_count


def main():
    sample_dir = os.path.dirname(os.path.abspath(__file__))

    knock_files = [
        ('creatorshome-knock-on-a-door-327172.mp3', '敲门声1（低沉）'),
        ('tanweraman-door-knock-505136.mp3', '敲门声2（清脆）'),
    ]
    compare_files = [
        ('speech_sim.wav', '模拟说话声'),
        ('keyboard_sim.wav', '模拟键盘声'),
        ('music_sim.wav', '模拟音乐声'),
    ]

    print("\n" + "="*60)
    print("新 AudioDetector 测试（fake_time 模拟）")
    print("="*60)

    results = []

    print("\n【真实敲门声】")
    for filename, label in knock_files:
        path = os.path.join(sample_dir, filename)
        if os.path.exists(path):
            detector = AudioDetector(sensitivity=25)
            detector.calibrated = True
            detector.baseline_rms = 100
            triggered, onset_count = test_file(path, label, detector)
            results.append((label, triggered, onset_count, True))
        else:
            print(f"  跳过（文件不存在）: {filename}")

    print("\n【对比音频（应不触发）】")
    for filename, label in compare_files:
        path = os.path.join(sample_dir, filename)
        if os.path.exists(path):
            detector = AudioDetector(sensitivity=25)
            detector.calibrated = True
            detector.baseline_rms = 100
            triggered, onset_count = test_file(path, label, detector)
            results.append((label, triggered, onset_count, False))
        else:
            print(f"  跳过（文件不存在）: {filename}")

    print(f"\n{'='*60}")
    print("测试结果汇总")
    print(f"{'='*60}")
    correct = 0
    for label, triggered, onset_count, expected in results:
        status = "✓" if triggered == expected else "✗"
        if triggered == expected:
            correct += 1
        expected_str = "应触发" if expected else "应不触发"
        actual_str = "已触发" if triggered else "未触发"
        print(f"  {status} {label}: {actual_str} ({expected_str}), onset={onset_count}")

    if results:
        print(f"\n准确率: {correct}/{len(results)} ({correct/len(results)*100:.0f}%)")


if __name__ == '__main__':
    main()
