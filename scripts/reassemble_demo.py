"""
Re-encode the demo film from an existing capture.

The capture is the expensive, network-dependent part; the encode is seconds. When only an encoder
setting changed — bitrate, CRF, subtitle style — this rebuilds the same film from the frames and
the narration already on disk, and re-runs every QC gate.

Run:  python scripts/reassemble_demo.py [capture-dir]
Exit: 0 only when every gate passes.
"""
from __future__ import annotations

import json
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import render_demo_video as R


def main() -> int:
    root = pathlib.Path(__file__).resolve().parents[1]
    if len(sys.argv) > 1:
        src = pathlib.Path(sys.argv[1]).resolve()
    else:
        dirs = sorted((root / ".work").glob("tg-video-*"), key=lambda p: p.stat().st_mtime)
        if not dirs:
            print("no capture under .work/; run scripts/render_demo_video.py first")
            return 2
        src = dirs[-1].resolve()
    print(f"reusing {src}")

    scenes = []
    for key, _ in R.NARRATION:
        vo = src / f"{key}.mp3"
        frames = src / f"frames_{key}"
        if not vo.exists() or not frames.exists():
            print(f"missing {vo} or {frames}")
            return 2
        scenes.append(R.Scene(key=key, vo_path=vo, vo_dur=R._ffprobe_duration(vo), frames=frames))

    final, _srt, _audio, qa = R.assemble(scenes, src)
    qa.update(R.black_and_silence(final))
    R.contact_sheet(sorted((src / "keyframes").glob("*.jpg")))

    vo_track = sum((s.n_frames + s.hold_frames) / R.FPS for s in scenes)
    qa["av_skew_ms"] = round((vo_track - qa["duration_s"]) * 1000, 1)
    qa["scene_lengths"] = {s.key: round((s.n_frames + s.hold_frames) / R.FPS, 2) for s in scenes}
    qa["narration_total_s"] = round(sum(s.vo_dur for s in scenes), 2)
    (R.DOCS / "demo-qa.json").write_text(json.dumps(qa, indent=2), encoding="utf-8")
    print(json.dumps(qa, indent=2))

    ok = True
    gates = [
        ("duration", R.GATE["duration_s"][0] <= qa["duration_s"] <= R.GATE["duration_s"][1], qa["duration_s"]),
        ("size", R.GATE["size_mb"][0] <= qa["size_mb"] <= R.GATE["size_mb"][1], qa["size_mb"]),
        ("geometry", (qa["width"], qa["height"]) == (R.W, R.H), f'{qa["width"]}x{qa["height"]}'),
        ("fps", abs(qa["fps"] - R.FPS) <= 0.5, qa["fps"]),
        ("loudness", qa["lufs"] is not None and abs(qa["lufs"] + 16) <= R.GATE["lufs"][1], qa["lufs"]),
        ("true_peak", qa["true_peak_dbfs"] is not None and qa["true_peak_dbfs"] <= R.GATE["true_peak"],
         qa["true_peak_dbfs"]),
    ]
    for name, passed, value in gates:
        print(f"  {'PASS' if passed else 'FAIL'}  {name:10s} {value}")
        ok = ok and passed
    print("gates PASS" if ok else "gates FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
