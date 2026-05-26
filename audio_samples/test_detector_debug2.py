#!/usr/bin/env python3
"""详细跟踪每个 chunk 的检测过程（修复后）。"""

import os
import numpy as np
import soundfile as sf
from scipy import signal as sig
from collections import deque

AUDIO_SAMPLE_RATE = 44100
AUDIO_CHUNK_SIZE = 1024

class AudioDetector:
    SPECTRAL_CENTROID_MAX = 4000
    LOW_FREQ_MIN_RATIO = 0.35
    PULSE_MIN_INTERVAL = 0.08
    PULSE_MAX_INTERVAL = 0.35
    PULSE_MIN_COUNT = 2
    PULSE_MAX_COUNT = 5
    PULSE_WINDOW = 3.0
    INTERVAL_REGULARITY_MAX = 0.60

    def __init__(self, sensitivity=25):
        self.sensitivity = sensitivity
        self.pulse_times = deque()
        self.baseline_rms = None
        self.calibrated = False
        self.last_rms = None
        self.in_pulse = False
        self.pulse_peak_rms = 0
        self.pulse_start_time = 0
        self.last_onset_time = -10.0
        self.pulse_count = 0

    def _compute_spectral_features(self, chunk):
        fft_vals = np.fft.rfft(chunk)
        freqs = np.fft.rfftfreq(len(chunk), 1.0 / AUDIO_SAMPLE_RATE)
        mags = np.abs(fft_vals)
        power = mags ** 2
        total_power = np.sum(power) + 1e-10
        if np.sum(mags) > 0:
            centroid = np.sum(freqs * mags) / np.sum(mags)
        else:
            centroid = 0
        low_mask = (freqs >= 20) & (freqs <= 1000)
        low_ratio = np.sum(power[low_mask]) / total_power
        return centroid, low_ratio

    def detect(self, audio_chunk, fake_time):
        chunk = audio_chunk.astype(np.float64)
        centroid, low_ratio = self._compute_spectral_features(chunk)
        rms = np.sqrt(np.mean(chunk ** 2))
        energy_threshold = 300

        reasons = []
        if centroid > self.SPECTRAL_CENTROID_MAX:
            reasons.append(f"centroid={centroid:.0f}>{self.SPECTRAL_CENTROID_MAX}")
        if low_ratio < self.LOW_FREQ_MIN_RATIO:
            reasons.append(f"low_ratio={low_ratio:.2f}<{self.LOW_FREQ_MIN_RATIO}")

        # 脉冲跟踪
        if self.in_pulse:
            if rms > self.pulse_peak_rms:
                self.pulse_peak_rms = rms
            if rms < self.pulse_peak_rms * 0.20:
                self.in_pulse = False
                self.pulse_peak_rms = 0

        if rms < energy_threshold:
            self.last_rms = rms
            reasons.append(f"rms={rms:.0f}<{energy_threshold}")
            return False, reasons

        is_onset = False
        if self.last_rms is not None and self.last_rms >= 0:
            prev_below = self.last_rms < energy_threshold
            sig_rise = self.last_rms > 0 and rms > self.last_rms * 3.0
            if (prev_below or sig_rise) and not self.in_pulse:
                is_onset = True
                self.in_pulse = True
                self.pulse_peak_rms = rms
                self.pulse_start_time = fake_time
            elif self.in_pulse:
                reasons.append("in_pulse")
            elif not prev_below and not sig_rise:
                reasons.append(f"prev_rms={self.last_rms:.0f}>=th, rise={rms/self.last_rms:.1f}x")
        else:
            reasons.append("no_last_rms")

        self.last_rms = rms

        if not is_onset:
            return False, reasons

        if fake_time - self.last_onset_time < self.PULSE_MIN_INTERVAL:
            reasons.append(f"interval_short({fake_time-self.last_onset_time:.3f}s)")
            return False, reasons

        self.last_onset_time = fake_time
        self.pulse_times.append(fake_time)
        cutoff = fake_time - self.PULSE_WINDOW
        while self.pulse_times and self.pulse_times[0] < cutoff:
            self.pulse_times.popleft()
        self.pulse_count = len(self.pulse_times)

        if self.pulse_count > self.PULSE_MAX_COUNT:
            self.pulse_times.clear()
            reasons.append("too_many")
            return False, reasons

        if self.pulse_count >= self.PULSE_MIN_COUNT:
            return True, reasons
        else:
            reasons.append(f"count={self.pulse_count}<{self.PULSE_MIN_COUNT}")
            return False, reasons


def test_file(path, label):
    print(f"\n{'='*60}")
    print(f"调试: {label}")
    print(f"{'='*60}")

    data, sr = sf.read(path, dtype='float32')
    if data.ndim > 1:
        data = np.mean(data, axis=1)
    if sr != AUDIO_SAMPLE_RATE:
        num_samples = int(len(data) * AUDIO_SAMPLE_RATE / sr)
        data = sig.resample(data, num_samples)

    chunk_time = 0.0
    chunk_duration = AUDIO_CHUNK_SIZE / AUDIO_SAMPLE_RATE

    detector = AudioDetector(sensitivity=25)
    detector.calibrated = True
    detector.baseline_rms = 100

    onset_chunks = []

    for idx in range(len(data) // AUDIO_CHUNK_SIZE):
        i = idx * AUDIO_CHUNK_SIZE
        chunk = (data[i:i+AUDIO_CHUNK_SIZE] * 32767).astype(np.int16)
        result, reasons = detector.detect(chunk, chunk_time)
        chunk_time += chunk_duration
        if result:
            onset_chunks.append((idx, chunk_time, reasons))

    print(f"  总 chunk: {len(data)//AUDIO_CHUNK_SIZE}, onset 数: {len(onset_chunks)}")
    for idx, t, reasons in onset_chunks:
        print(f"    onset @ chunk {idx}, t={t:.3f}s")

    # 打印所有 chunk 的详细信息
    print("\n  所有 chunk 详细：")
    detector2 = AudioDetector(sensitivity=25)
    detector2.calibrated = True
    detector2.baseline_rms = 100
    chunk_time = 0.0

    for idx in range(min(25, len(data)//AUDIO_CHUNK_SIZE)):
        i = idx * AUDIO_CHUNK_SIZE
        chunk = (data[i:i+AUDIO_CHUNK_SIZE] * 32767).astype(np.int16)
        centroid, low_ratio = detector2._compute_spectral_features(chunk.astype(np.float64))
        rms = np.sqrt(np.mean(chunk.astype(np.float64) ** 2))
        result, reasons = detector2.detect(chunk, chunk_time)
        chunk_time += chunk_duration
        mark = "***ONSET" if result else "        "
        in_pulse = "in_pulse" if detector2.in_pulse else "        "
        print(f"  {mark} {in_pulse} chunk {idx:2d}: rms={rms:6.0f}, cent={centroid:5.0f}, low={low_ratio:.2f}, peak={detector2.pulse_peak_rms:6.0f}, pulse_count={detector2.pulse_count}, reasons={reasons}")


def main():
    sample_dir = os.path.dirname(os.path.abspath(__file__))
    files = [
        ('creatorshome-knock-on-a-door-327172.mp3', '敲门声1'),
        ('tanweraman-door-knock-505136.mp3', '敲门声2'),
    ]
    for filename, label in files:
        path = os.path.join(sample_dir, filename)
        if os.path.exists(path):
            test_file(path, label)


if __name__ == '__main__':
    main()
