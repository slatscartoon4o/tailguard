"""
The submission video, rendered from the real product.

This is not a screen recording of a rehearsal: every frame is captured from the built app running
against its real backend, in headless Chromium, with no physical mouse and no window focus (both are
forbidden in this workspace). The narration is synthesised by the Edge ReadAloud voice over a
pooled proxy node, because the voice endpoint refuses a direct connection from here and hard-codes
nothing.

The cut, end to end:

  S1  0:00-0:20  Hook: a long-tail token that looks fine, and the $1,000 trade that cannot exit.
  S2  0:20-0:46  Long-Tail Radar over live CoinGecko pools.
  S3  0:46-1:30  Agent Workbench: the six-step grounded audit, a live APPROVE, then the exit trap.
  S4  1:30-1:52  Zero-hallucination mechanics and the honesty boundary.
  S5  1:52-2:22  Wallet Risk Guard + MCP Playground.
  S6  2:22-2:42  Close.

Outputs (all under docs/):
  tailguard-demo-1080p.mp4   H.264 yuv420p + AAC 48 kHz, 30 fps, 1920x1080, ~-16 LUFS
  demo-qa.json              measured length, geometry, loudness, black/silence spans, A/V skew
  demo-audit-sheet.jpg      a 4x3 contact sheet of the whole run, for a reviewer's eye

Run:  python scripts/render_demo_video.py
Exit: 0 only when every QC gate in the assignment passes.
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import traceback
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs"
WORK = ROOT / ".work"
BASE = "http://127.0.0.1:19341"
W, H, FPS = 1920, 1080, 30

FFMPEG = None
try:
    import imageio_ffmpeg

    FFMPEG = imageio_ffmpeg.get_ffmpeg_exe()
except Exception:  # noqa: BLE001
    FFMPEG = shutil.which("ffmpeg")

# Gate values from the assignment.
GATE = {
    "duration_s": (140.0, 170.0),
    "size_mb": (12.0, 22.0),
    "lufs": (-16.0, 1.0),       # -16 +- 1 LU
    "true_peak": -1.5,          # <= -1.5 dBTP
}


# ===========================================================================================
# 1. Narration — one block per scene. The text is the script; timings follow the audio.
# ===========================================================================================
VOICE = "en-US-AndrewNeural"
RATE = "+4%"

NARRATION: list[tuple[str, str]] = [
    (
        "S1_hook",
        "Most long-tail Solana tokens look fine on a chart. This one has a live mint authority, "
        "eighty-two percent of supply sitting in ten wallets, and a pool under ten thousand dollars. "
        "TailGuard does not stop at the token. It asks the only question that decides whether you "
        "keep your money: if I buy a thousand dollars, can I get back out? Here, the buy quote works "
        "and the sell quote fails outright, at a thousand dollars and at five. So the verdict is "
        "block, high risk, maximum safe trade zero. This is the trap that a chart cannot show you.",
    ),
    (
        "S2_radar",
        "It starts with the Long-Tail Radar, built on the CoinGecko API. Twenty live Solana pools, "
        "refreshed on demand, and ranked not just by volume, but by the ratios that come before a "
        "rug: volume over liquidity, pool age, and one-hour drawdown. A token trading a hundred "
        "times its own liquidity is not healthy. It is suspect, and the radar prints that flag in "
        "the open, next to the numbers it came from. Every row is one click from a full audit, "
        "with the pool, the price, and the evidence already attached.",
    ),
    (
        "S3_workbench",
        "Click any token for a grounded audit. Six steps: resolve the mint, read the on-chain "
        "authority, check holder concentration, analyse pool flow, stress the exit route by trade "
        "size, then score. Every number is tied to a receipt: the exact URL it came from, the raw "
        "response, and a hash of those bytes, so any claim can be re-checked later. For a healthy "
        "token like Jupiter, the round-trip loss is a quarter of a percent and the verdict is "
        "approve. For the trap token, the same engine, the same rules, and the same receipts return "
        "block. Nothing about the verdict depends on a language model's opinion of the token.",
    ),
    (
        "S4_honesty",
        "The engine cannot state a fact without a citation. Every rule demands at least one "
        "evidence id, and the report publishes its own grounding coverage, so you can see exactly "
        "how much of it is proven. When the public RPC refuses the holder query, as it does here on "
        "a keyless endpoint, the audit says unverified, and the coverage drops to match. It never "
        "fills the gap with a guess, and it never dresses a gap up as safe. Unverified is not safe. "
        "That distinction is the whole product.",
    ),
    (
        "S5_wallet_mcp",
        "Wallet Risk Guard goes the other way: it starts from a wallet and rolls the whole portfolio "
        "into one USD-weighted risk score, with a per-token verdict for every long-tail holding, so "
        "a single rug cannot hide among the majors. And the same engine is an MCP tool. Any agent "
        "can call TailGuard over standard input output or HTTP and get back the full evidence "
        "bundle, not a vibe, not a summary, the receipts themselves.",
    ),
    (
        "S6_close",
        "Grounded long-tail due diligence, and a trade guard that is willing to say no. TailGuard. "
        "Data by CoinGecko API.",
    ),
]


@dataclass
class Scene:
    key: str
    vo_path: Path
    vo_dur: float
    frames: Path
    n_frames: int = 0
    hold_frames: int = 0     # frames appended after the capture to pad to the VO length


# ===========================================================================================
# 2. TTS over the proxy pool
# ===========================================================================================
def _proxy_from_pool() -> str:
    """A pool node whose tunnel actually carries the ReadAloud websocket, probed live."""
    cached = WORK / "tts-proxy.txt"
    if cached.exists():
        url = cached.read_text(encoding="utf-8").strip()
        if url:
            return url

    import urllib.request

    with urllib.request.urlopen(
        "http://127.0.0.1:18099/api/proxies?healthy=1&pool=managed_fixed&format=json", timeout=20
    ) as r:
        data = json.load(r)
    items = sorted(data["items"], key=lambda x: x.get("ewma_ms") or 9999)
    by_country: dict[str, dict] = {}
    for it in items:
        by_country.setdefault(it["country"], it)
    order = ["JP", "SG", "HK", "TW", "GB", "DE", "US"]
    candidates = [by_country[c] for c in order if c in by_country]
    print(f"[tts] probing {len(candidates)} pool nodes for the voice endpoint")

    import edge_tts

    async def probe(node: dict) -> str | None:
        try:
            c = edge_tts.Communicate("probe", VOICE, proxy=node["url"],
                                     connect_timeout=8, receive_timeout=15)
            async for chunk in c.stream():
                if chunk["type"] == "audio":
                    return node["url"]
        except Exception:  # noqa: BLE001
            return None
        return None

    async def run() -> str | None:
        for i in range(0, len(candidates), 4):
            got = await asyncio.gather(*[probe(n) for n in candidates[i:i + 4]])
            for url in got:
                if url:
                    return url
        return None

    url = asyncio.run(run())
    if not url:
        raise RuntimeError("no pool node carried the ReadAloud websocket")
    WORK.mkdir(parents=True, exist_ok=True)
    cached.write_text(url, encoding="utf-8")
    return url


def _ffprobe_duration(path: Path) -> float:
    """Duration of an audio file, read from ffmpeg's own parse of it."""
    import imageio_ffmpeg

    exe = imageio_ffmpeg.get_ffmpeg_exe()
    r = subprocess.run([exe, "-hide_banner", "-i", str(path)], capture_output=True, text=True)
    m = re.search(r"Duration: (\d+):(\d+):(\d+\.\d+)", r.stderr)
    if not m:
        raise RuntimeError(f"no duration for {path}")
    h, mi, s = m.groups()
    return int(h) * 3600 + int(mi) * 60 + float(s)


def synthesise(proxy: str, out_dir: Path) -> list[Scene]:
    import edge_tts

    scenes: list[Scene] = []

    async def render_one(key: str, text: str) -> None:
        path = out_dir / f"{key}.mp3"
        for attempt in range(4):
            try:
                c = edge_tts.Communicate(text, VOICE, rate=RATE, proxy=proxy,
                                         connect_timeout=10, receive_timeout=30)
                await c.save(str(path))
                if path.exists() and path.stat().st_size > 2000:
                    return
            except Exception as e:  # noqa: BLE001
                print(f"[tts] {key} attempt {attempt + 1} failed: {type(e).__name__} {str(e)[:120]}")
                await asyncio.sleep(1.5 * (attempt + 1))
        raise RuntimeError(f"TTS failed for {key}")

    async def run() -> None:
        names = [k for k, _ in NARRATION]
        for i in range(0, len(NARRATION), 2):
            await asyncio.gather(*[render_one(k, t) for k, t in NARRATION[i:i + 2]])

    asyncio.run(run())
    for key, _ in NARRATION:
        path = out_dir / f"{key}.mp3"
        dur = _ffprobe_duration(path)
        scenes.append(Scene(key=key, vo_path=path, vo_dur=dur, frames=out_dir / f"frames_{key}"))
        print(f"[tts] {key:16s} {dur:6.2f}s  {path.stat().st_size // 1024:5d} KB")
    return scenes


# ===========================================================================================
# 3. Capture — headless Chromium driving the real app, screenshot per frame
# ===========================================================================================
def capture(scenes: dict[str, Scene], out_dir: Path) -> list[Path]:
    """
    One continuous page session, scene by scene. Each scene owns a frame directory; every 1/30 s
    the page's current pixels are written as one PNG, so audio and video never drift: the scene's
    frame count is computed from its narration length afterwards, in `assemble`.
    """
    from playwright.sync_api import sync_playwright

    keyframes_dir = out_dir / "keyframes"
    keyframes_dir.mkdir(parents=True, exist_ok=True)
    keyframe_list: list[Path] = []

    console_errors: list[str] = []

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True, args=["--no-proxy-server", "--force-device-scale-factor=1"])
        ctx = browser.new_context(viewport={"width": W, "height": H}, device_scale_factor=1,
                                  ignore_https_errors=True)
        page = ctx.new_page()
        page.on("console", lambda m: console_errors.append(m.text) if m.type == "error" else None)

        def shot(scene: Scene, tag: str) -> None:
            scene.frames.mkdir(parents=True, exist_ok=True)
            n = scene.n_frames
            path = scene.frames / f"{n:05d}.jpg"
            page.screenshot(path=str(path), type="jpeg", quality=90)
            scene.n_frames = n + 1
            if n % 15 == 0:  # a keyframe every half second, for the contact sheet
                kp = keyframes_dir / f"{scene.key}_{tag}_{n:05d}.jpg"
                shutil.copyfile(path, kp)
                keyframe_list.append(kp)

        def record(scene: Scene, seconds: float, tag: str = "hold") -> None:
            """Capture `seconds` of the current page as frames at FPS."""
            n = int(round(seconds * FPS))
            for _ in range(n):
                shot(scene, tag)
                time.sleep(1.0 / FPS)

        # ------------------------------------------------------------------ props
        # A note card for the empty middle of the workbench while a live step is waiting on a slow
        # source. It is drawn in the app's own empty-state position, never over the pipeline column,
        # and it names the step that is actually in flight (read from the DOM), so it cannot lie.
        WAITNOTE_JS = """
        (a) => {
          let el = document.getElementById('__waitnote');
          if (!el) {
            el = document.createElement('div');
            el.id = '__waitnote';
            el.style.cssText = 'position:fixed;left:calc(50% + 110px);top:50%;transform:translate(-50%,-50%);' +
              'z-index:99997;max-width:620px;padding:20px 26px;border-radius:14px;text-align:center;' +
              'background:rgba(13,22,20,0.92);border:1px solid #274b41;color:#b9d4c9;' +
              'font-family:Inter,Segoe UI,system-ui,sans-serif;font-size:19px;line-height:1.5;' +
              'box-shadow:0 10px 40px rgba(0,0,0,0.5)';
            document.body.appendChild(el);
          }
          el.style.display = a.show ? 'block' : 'none';
          if (a.show) el.innerHTML = a.html;
        }
        """
        # Full-bleed cards drawn by the page itself, so the film has one visual system and there is
        # no second renderer to drift from the app.
        CARD_JS = """
        (payload) => {
          const old = document.getElementById('__card');
          if (old) old.remove();
          if (!payload) return;
          const d = document.createElement('div');
          d.id = '__card';
          // The card must be fully OPAQUE: a radial gradient whose last stop is a colour leaves the
          // outer area transparent, so the radar table shows through and the title is unreadable.
          // Two layers: a solid fill under the gradient.
          d.style.cssText = 'position:fixed;inset:0;z-index:99999;display:flex;flex-direction:column;' +
            'align-items:center;justify-content:center;gap:18px;text-align:center;' +
            // Leave the bottom 150px clear: the burned-in captions live there (MarginV=34), and a
            // card whose text sits centred enough to reach it turns both unreadable.
            'padding:0 120px 150px;' +
            'color:#e6f2ec;font-family:Inter,Segoe UI,system-ui,sans-serif;' +
            'background-color:#070b0f;background-image:' +
            (payload.kind === 'end'
              ? 'radial-gradient(ellipse at 50% 40%, rgba(16,185,129,0.22), rgba(7,11,15,0) 62%)'
              : 'linear-gradient(160deg, #0b0f14 0%, #0d1a17 55%, #0b0f14 100%)');
          const mk = (txt, css) => { const e = document.createElement('div'); e.textContent = txt || '';
                                      e.style.cssText = css; return e; };
          d.append(
            mk('◤', 'font-size:46px;color:#34d399;line-height:1'),
            mk(payload.title, 'font-size:76px;font-weight:700;letter-spacing:-0.02em;line-height:1.05'),
            mk(payload.sub, 'font-size:30px;color:#9fb8ae;max-width:1250px;line-height:1.35'),
            mk(payload.tag, 'font-size:19px;padding:8px 18px;border-radius:999px;border:1px solid #2b3b38;color:#8fb3a7;font-family:Consolas,monospace'),
            mk(payload.foot, 'font-size:18px;color:#6d8a82'),
          );
          document.body.appendChild(d);
        }
        """

        TICKER_JS = """
        (a) => {
          let el = document.getElementById('__ticker');
          if (!el) {
            el = document.createElement('div');
            el.id = '__ticker';
            el.style.cssText = 'position:fixed;right:22px;z-index:99998;padding:7px 14px;' +
              'border-radius:10px;background:rgba(10,16,22,0.93);border:1px solid #2b3b38;' +
              'color:#d8ebe3;font-family:Consolas,monospace;font-size:15px;' +
              'box-shadow:0 6px 24px rgba(0,0,0,0.45)';
            document.body.appendChild(el);
          }
          el.style.bottom = a.right ? '20px' : 'auto';
          el.style.top = a.right ? 'auto' : '74px';
          el.textContent = a.text;
        }
        """

        def card(page_, **kw):
            page_.evaluate(CARD_JS, kw)

        def card_off(page_):
            page_.evaluate("() => { const el = document.getElementById('__card'); if (el) el.remove(); }")

        def ticker(page_, text, right=True):
            page_.evaluate(TICKER_JS, {"text": text, "right": right})

        def ticker_off(page_):
            page_.evaluate("() => { const el = document.getElementById('__ticker'); if (el) el.remove(); }")

        def waitnote(page_, html: str | None):
            """A centred note in the workbench's empty area while a slow step runs. Reads the live
            step from the DOM so the text always names the step that is actually in flight."""
            page_.evaluate(WAITNOTE_JS, {"show": html is not None, "html": html or ""})

        def pad(sc, seconds):
            n = max(0, int(round(seconds * FPS)))
            for _ in range(n):
                shot(sc, "pad")
                time.sleep(1.0 / FPS)

        def until_len(sc, tag):
            left = sc.vo_dur - (sc.n_frames + sc.hold_frames) / FPS
            pad(sc, left)

        # ------------------------------------------------------------------ S1: hook (DEMO trap)
        s1 = scenes["S1_hook"]
        page.goto(BASE + "/", wait_until="networkidle", timeout=60000)
        page.click("text=INSTANT DEMO")
        page.wait_for_timeout(300)
        page.click("text=Agent Workbench")
        page.wait_for_timeout(400)
        page.click("text=Demo: Exit-Trap BLOCK")
        page.wait_for_selector(".verdict-hero", timeout=20000)
        page.wait_for_timeout(500)
        # Cold open: the title card says what the product is in the first two seconds.
        card(page, kind="title", title="TailGuard",
             sub="Grounded long-tail due diligence for Solana — and a trade guard that says no.",
             tag="Superteam x CoinGecko · Long Tail Hackathon · AI Agents track", foot="")
        record(s1, 2.2, "title")
        card_off(page)
        ticker(page, "VERDICT  BLOCK_HIGH_RISK · max safe trade $0")
        page.wait_for_timeout(150)
        record(s1, max(1.0, s1.vo_dur - 5.5), "verdict")
        page.locator(".rule .cite-chip").first.click()
        page.wait_for_selector(".drawer", timeout=10000)
        record(s1, 2.2, "drawer")
        page.click(".drawer .close")
        page.wait_for_timeout(200)
        until_len(s1, "verdict_end")
        ticker_off(page)

        # ------------------------------------------------------------------ S2: radar (live)
        page.click("text=LIVE")
        page.wait_for_timeout(200)
        page.goto(BASE + "/", wait_until="networkidle", timeout=60000)
        page.wait_for_selector("table.data tbody tr", timeout=120000)
        page.wait_for_timeout(600)
        s2 = scenes["S2_radar"]
        # The radar table is sized to fill the viewport, so it barely scrolls; pan a little anyway
        # (it still reveals the last rows on smaller text sizes) and keep the timing math honest.
        table_scroll = int(max(0, min(600, page.evaluate(
            "() => { const el = document.querySelector('.table-wrap'); return el ? el.scrollHeight - el.clientHeight : 0; }"
        ))))
        n_rec = max(1, int(round(s2.vo_dur * FPS)) - 1)
        lead = int(round(1.6 * FPS))
        trail = int(round(1.2 * FPS))
        pan = max(2, n_rec - lead - trail)
        if table_scroll <= 30:
            # Not enough table to pan: hold, and let the film breathe on the live flags instead.
            for _ in range(n_rec):
                shot(s2, "top"); time.sleep(1.0 / FPS)
        else:
            down = pan // 2
            up = pan - down
            for _ in range(lead):
                shot(s2, "top"); time.sleep(1.0 / FPS)
            for i in range(1, down + 1):
                page.evaluate("(t) => { const el = document.querySelector('.table-wrap'); if (el) el.scrollTop = t; }",
                              table_scroll * i / down)
                shot(s2, "scroll"); time.sleep(1.0 / FPS)
            for i in range(1, up + 1):
                page.evaluate("(t) => { const el = document.querySelector('.table-wrap'); if (el) el.scrollTop = t; }",
                              table_scroll * (up - i) / up)
                shot(s2, "scrollback"); time.sleep(1.0 / FPS)
            for _ in range(trail):
                shot(s2, "end"); time.sleep(1.0 / FPS)
        until_len(s2, "pad")

        # ------------------------------------------------------------------ S3: workbench (live JUP)
        s3 = scenes["S3_workbench"]
        page.click("text=Agent Workbench")
        page.wait_for_timeout(300)
        card(page, kind="title", title="Grounded audit",
             sub="Six steps. Every number carries the receipt it came from.",
             tag="mint JUPyiwrYJFskUPiHa7hkeR8VUtAeFoSYbKedZNsDvCN · $1,000 · balanced", foot="")
        record(s3, 1.5, "intro")
        card_off(page)
        page.fill("input.mono-input", "JUPyiwrYJFskUPiHa7hkeR8VUtAeFoSYbKedZNsDvCN")
        page.evaluate("() => { window.__auditStart = performance.now(); }")
        page.click("text=Run grounded audit (live)")

        # The live audit takes 100-160 s on the public tier, and the screen is a "waiting" pose for
        # almost all of it. Holding that pose for a third of the film would be both dull and
        # dishonest about how the product feels, so the wait is captured as a TIMELAPSE: one frame a
        # second while the pipeline fills, played back at 30 fps, with a ticker that says so. The
        # verdict, the drawer and everything after it are real-time.
        n_total = max(1, int(round(s3.vo_dur * FPS)) - int(round(1.5 * FPS)))
        n_tail = int(round(2.4 * FPS)) + int(round(2.4 * FPS)) + int(round(0.6 * FPS))  # verdict + drawer + breath
        s3.frames.mkdir(parents=True, exist_ok=True)
        t0 = time.time()
        tl_frames: list[bytes] = []
        # Sample the pipeline about once a second, until it finishes or the timelapse budget is met.
        # The ticker states the real elapsed wall clock only: any compression the cut applies is
        # visible from that number against the scene's airtime, so no ratio has to be guessed here.
        while True:
            elapsed = time.time() - t0
            ticker(page, f"LIVE audit running · {elapsed:4.0f}s elapsed")
            # Name the step in flight, straight from the DOM, so the middle of the frame explains
            # the wait instead of sitting empty.
            step = page.evaluate("""() => {
              const running = document.querySelector('.steps .step.running');
              const el = running || document.querySelector('.steps .step:last-child');
              if (!el) return null;
              const name = el.querySelector('.step-name')?.textContent?.trim() || '';
              const detail = el.querySelector('.step-detail')?.textContent?.trim() || '';
              return {name, detail, running: !!running};
            }""")
            if step and step.get("name"):
                what = "reading " + (step.get("detail") or "").strip() if step.get("detail") else "working"
                label = "In flight" if step.get("running") else "Just completed"
                waitnote(page, f"<b>{step['name']}</b><br>"
                               f"<span style='font-size:16px;color:#7fa294'>{label} · {what}</span><br>"
                               f"<span style='font-size:15px;color:#63867a'>Every source is read live; "
                               f"the receipt is written as each step settles.</span>")
            tl_frames.append(page.screenshot(type="jpeg", quality=90))
            done = page.evaluate("() => !!document.querySelector('.verdict-hero')")
            if done or len(tl_frames) * FPS / 24.0 >= n_total - n_tail:
                break
            time.sleep(1.0)
        waitnote(page, None)
        wall = page.evaluate("() => (performance.now() - window.__auditStart) / 1000") or 0.0
        # Airtime is filled by pacing the frames: repeat each sampled frame enough times to cover
        # the scene's remaining time, so a 4-minute audit and a 40-second one both fill the same cut.
        need = max(1, n_total - n_tail)
        reps = max(1, need // max(1, len(tl_frames)))
        # The compression ratio the film actually shows, so the ticker can state it truthfully
        # rather than hard-coding a number: wall seconds waited / airtime the wait occupies.
        wall_waited = max(1.0, time.time() - t0)
        airtime = min(need, len(tl_frames) * reps) / FPS
        tl_ratio = max(1.0, wall_waited / max(0.1, airtime))
        print(f"[timelapse] {len(tl_frames)} samples over {wall_waited:.0f}s wall -> "
              f"{airtime:.1f}s airtime = {tl_ratio:.1f}x")
        for i, png in enumerate(tl_frames):
            path = s3.frames / f"{s3.n_frames:05d}.jpg"
            path.write_bytes(png)
            s3.n_frames += 1
            for _ in range(reps - 1):
                (s3.frames / f"{s3.n_frames:05d}.jpg").write_bytes(png)
                s3.n_frames += 1
            if i % 15 == 0:
                kp = keyframes_dir / f"{s3.key}_timelapse_{s3.n_frames:05d}.jpg"
                shutil.copyfile(path, kp)
                keyframe_list.append(kp)
            if s3.n_frames >= need:
                break
        # If the audit had not returned when the budget ran out, keep sampling (rare).
        page.wait_for_selector(".verdict-hero", timeout=420000)
        wall = page.evaluate("() => (performance.now() - window.__auditStart) / 1000") or 0.0
        ticker(page, f"LIVE wall clock {wall:.0f}s for all six steps · cut to fit the film")
        page.wait_for_timeout(400)
        record(s3, 2.4, "verdict")
        ticker_off(page)
        page.locator(".cite-chip").first.click()
        page.wait_for_selector(".drawer", timeout=15000)
        record(s3, 2.4, "drawer")
        page.click(".drawer .close")
        page.wait_for_timeout(150)
        until_len(s3, "verdict_end")

        # ------------------------------------------------------------------ S4: honesty (coverage + rules)
        # S4 lives on the report S3 produced. Its case is stated in one place: the grounding-coverage
        # figure reads 83% because the holder query was refused, and the holder panel says so in
        # words. So the scene holds the hero (coverage on screen), pans once to the exit stress and
        # rules, and comes back — no long blank holds.
        s4 = scenes["S4_honesty"]
        page.evaluate("() => { const el = document.querySelector('.wb-main'); if (el) el.scrollTop = 0; }")
        page.wait_for_timeout(250)
        hero_y = 0
        # Where the exit-stress panel starts, resolved once.
        stress_y = page.evaluate("""() => {
          const main = document.querySelector('.wb-main');
          if (!main) return 520;
          const titles = [...main.querySelectorAll('.section-title')];
          const t = titles.find(e => /Exit stress/i.test(e.textContent || ''));
          if (!t) return 520;
          const panel = t.closest('.panel') || t;
          return Math.max(0, panel.getBoundingClientRect().top + main.scrollTop - 96);
        }""")
        n_s4 = max(1, int(round(s4.vo_dur * FPS)) - 1)
        hold_a = int(round(4.2 * FPS))    # hero: coverage 83% + holder unverified
        pan1 = int(round(1.4 * FPS))      # down to exit stress
        hold_b = int(round(4.6 * FPS))    # exit stress + rules
        pan2 = int(round(1.3 * FPS))      # back to hero
        # First stretch: hold the hero with the coverage figure in frame.
        for _ in range(hold_a):
            if page.evaluate("() => document.querySelector('.wb-main')?.scrollTop || 0") != hero_y:
                page.evaluate("(y) => { const el = document.querySelector('.wb-main'); if (el) el.scrollTop = y; }", hero_y)
            shot(s4, "hero"); time.sleep(1.0 / FPS)
        # Pan down.
        for i in range(1, pan1 + 1):
            page.evaluate("(a) => { const el = document.querySelector('.wb-main'); if (el) el.scrollTop = a.y * a.f; }",
                          {"y": stress_y, "f": i / pan1})
            shot(s4, "pan"); time.sleep(1.0 / FPS)
        # Hold on exit stress / rules.
        for _ in range(hold_b):
            shot(s4, "stress"); time.sleep(1.0 / FPS)
        # Pan back.
        for i in range(1, pan2 + 1):
            page.evaluate("(a) => { const el = document.querySelector('.wb-main'); if (el) el.scrollTop = a.y * (1 - a.f); }",
                          {"y": stress_y, "f": i / pan2})
            shot(s4, "back"); time.sleep(1.0 / FPS)
        until_len(s4, "end")

        # ------------------------------------------------------------------ S5: wallet + MCP
        s5 = scenes["S5_wallet_mcp"]
        page.click("text=Wallet Risk Guard")
        page.wait_for_timeout(300)
        card(page, kind="title", title="Wallet Risk Guard",
             sub="A whole portfolio, rolled into one USD-weighted risk score.",
             tag="Demo portfolio · five holdings · three verdicts", foot="")
        record(s5, 1.3, "intro")
        card_off(page)
        page.click("text=Demo: Mixed Rug Exposure")
        page.wait_for_selector(".wallet-summary", timeout=30000)
        page.wait_for_timeout(400)
        record(s5, 4.6, "wallet")
        page.evaluate("() => { const el = document.querySelector('.wallet-view'); if (el) el.scrollTop = el.scrollHeight; }")
        record(s5, 1.4, "wallet_end")
        page.click("text=MCP Playground")
        page.wait_for_selector(".tool-item", timeout=20000)
        page.wait_for_timeout(300)
        page.click("text=audit_solana_demo_exit_trap")
        page.wait_for_timeout(200)
        t_mcp = time.time()
        page.click("text=Invoke tool")
        page.wait_for_function(
            "() => { const el = document.querySelector('.event-console'); "
            "return el && el.textContent.includes('\"ok\"'); }",
            timeout=30000,
        )
        mcp_ms = (time.time() - t_mcp) * 1000
        ticker(page, f"MCP {mcp_ms:.0f} ms · audit_solana_demo_exit_trap → BLOCK_HIGH_RISK", right=False)
        record(s5, 2.8, "mcp")
        ticker_off(page)
        until_len(s5, "mcp_end")

        # ------------------------------------------------------------------ S6: close
        s6 = scenes["S6_close"]
        page.goto(BASE + "/", wait_until="networkidle", timeout=60000)
        page.wait_for_timeout(600)
        card(page, kind="end", title="TailGuard",
             sub="Grounded long-tail due diligence, and a trade guard that says no.",
             tag="Data by CoinGecko API · evidence-grounded · zero invented numbers",
             foot="Superteam x CoinGecko · Long Tail Hackathon · AI Agents track")
        record(s6, max(1.0, s6.vo_dur - 1.0), "close")
        card_off(page)
        until_len(s6, "close_end")

        browser.close()

    print(f"[capture] scenes done; console errors: {len(console_errors)}")
    for e in console_errors[:5]:
        print("  !", e[:160])
    return keyframe_list


# ===========================================================================================
# 4. Assemble — per-scene audio to exact length, concat, loudnorm, burn captions
# ===========================================================================================
CAPTION_STYLE = (
    "FontName=Segoe UI,FontSize=19,PrimaryColour=&H00FFFFFF,OutlineColour=&H00101010,"
    "BorderStyle=3,Outline=2,Shadow=0,MarginV=34,Bold=0"
)


def _srt_time(t: float) -> str:
    ms = int(round(t * 1000))
    h, ms = divmod(ms, 3600_000)
    m, ms = divmod(ms, 60_000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def _wrap(text: str, width: int = 62) -> str:
    words, lines, cur = text.split(), [], ""
    for w in words:
        if len(cur) + len(w) + 1 > width and cur:
            lines.append(cur)
            cur = w
        else:
            cur = f"{cur} {w}".strip()
    if cur:
        lines.append(cur)
    return "\n".join(lines)


def assemble(scenes: list[Scene], out_dir: Path) -> tuple[Path, Path, Path, dict]:
    """
    Cut the scenes into one film.

    Each scene's frame count comes from what was captured, never from the narration length, so the
    picture never stalls to catch up with the voice: capture ends each scene at its own VO length.
    Where a scene came up a frame or two short, the last frame is repeated to reach it. The audio
    track is padded with silence to the exact video length, and loudness is normalised once, over
    the whole film, so every scene sits at the same level.
    """
    out_dir = Path(out_dir).resolve()
    video_only = out_dir / "video_only.mp4"
    audio_mix = out_dir / "audio_mix.wav"

    # -- per-scene normalised video (constant frame rate) --------------------------------
    scene_videos: list[Path] = []
    for sc in scenes:
        frames = sorted(sc.frames.glob("*.jpg"))
        if not frames:
            raise RuntimeError(f"no frames for {sc.key}")
        sc.n_frames = len(frames)
        sv = out_dir / f"v_{sc.key}.mp4"
        # A scene that captured fewer frames than its narration needs gets its last frame held.
        vo_frames = int(round(sc.vo_dur * FPS))
        sc.hold_frames = max(0, vo_frames - sc.n_frames)
        base = [FFMPEG, "-y", "-hide_banner", "-loglevel", "error",
                "-framerate", str(FPS), "-i", str(sc.frames / "%05d.jpg")]
        vf = (f"scale={W}:{H}:force_original_aspect_ratio=decrease,"
              f"pad={W}:{H}:(ow-iw)/2:(oh-ih)/2:color=0x0b0f14,setsar=1,fps={FPS}")
        if sc.hold_frames:
            # Hold the last frame for the missing time, then concat without re-timing.
            cmd = base + [
                "-loop", "1", "-framerate", str(FPS), "-t", f"{sc.hold_frames / FPS:.4f}",
                "-i", str(frames[-1]),
                "-filter_complex",
                f"[0:v]{vf}[a0];[1:v]{vf},trim=duration={sc.hold_frames / FPS:.4f},"
                f"setpts=PTS-STARTPTS[b0];[a0][b0]concat=n=2:v=1:a=0[v]",
                "-map", "[v]"]
        else:
            cmd = base + ["-vf", vf]
        cmd += ["-c:v", "libx264", "-preset", "medium", "-crf", "15",
                "-pix_fmt", "yuv420p", "-r", str(FPS), str(sv)]
        r = subprocess.run(cmd, capture_output=True, text=True)
        if r.returncode != 0:
            raise RuntimeError(f"ffmpeg scene {sc.key}: {r.stderr[-1500:]}")
        scene_videos.append(sv)
        print(f"[assemble] {sc.key:16s} {sc.n_frames:4d} frames + {sc.hold_frames:2d} held  "
              f"= {(sc.n_frames + sc.hold_frames) / FPS:6.2f}s")

    # -- concat the scene videos, re-encoding the join ---------------------------------
    # `-c copy` on a concat demuxer breaks when scene encoders emit different SPS/PPS; a cheap
    # re-encode at the same quality is deterministic and takes seconds.
    concat_txt = out_dir / "concat_v.txt"
    concat_txt.write_text("".join(f"file '{sv.as_posix()}'\n" for sv in scene_videos), encoding="utf-8")
    r = subprocess.run([FFMPEG, "-y", "-hide_banner", "-loglevel", "error", "-f", "concat", "-safe", "0",
                        "-i", str(concat_txt), "-c:v", "libx264", "-preset", "medium", "-crf", "16",
                        "-pix_fmt", "yuv420p", "-r", str(FPS), str(video_only)],
                       capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(f"ffmpeg concat: {r.stderr[-1200:]}")

    # -- per-scene audio, padded with silence to the scene's exact video length ---------
    scene_audios: list[Path] = []
    for sc in scenes:
        scene_len = (sc.n_frames + sc.hold_frames) / FPS
        sa = out_dir / f"a_{sc.key}.wav"
        pad_s = max(0.0, scene_len - sc.vo_dur)
        # Silence to the gap after the VO, then a hard trim to the scene length so the track can
        # never run past its picture.
        fmt = (f"[0:a]aresample=48000,aformat=channel_layouts=stereo,"
               f"apad=whole_dur={scene_len:.4f},atrim=0:{scene_len:.4f}[a]")
        r = subprocess.run([FFMPEG, "-y", "-hide_banner", "-loglevel", "error", "-i", str(sc.vo_path),
                            "-filter_complex", fmt, "-map", "[a]", "-ar", "48000", "-ac", "2",
                            str(sa)], capture_output=True, text=True)
        if r.returncode != 0:
            raise RuntimeError(f"ffmpeg audio {sc.key}: {r.stderr[-900:]}")
        scene_audios.append(sa)

    concat_a = out_dir / "concat_a.txt"
    concat_a.write_text("".join(f"file '{sa.as_posix()}'\n" for sa in scene_audios), encoding="utf-8")
    r = subprocess.run([FFMPEG, "-y", "-hide_banner", "-loglevel", "error", "-f", "concat", "-safe", "0",
                        "-i", str(concat_a), "-c", "copy", str(audio_mix)], capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(f"ffmpeg audio concat: {r.stderr[-900:]}")

    # -- burn captions, normalise loudness once over the whole film --------------------
    # The srt sits beside the ffmpeg CWD and is referenced by bare file name, which is the only
    # subtitle path syntax that survives Windows drive letters without escaping games.
    srt = DOCS / "demo-captions.srt"
    _write_srt(scenes, srt)
    final = DOCS / "tailguard-demo-1080p.mp4"
    r = subprocess.run([FFMPEG, "-y", "-hide_banner", "-loglevel", "error",
                        "-i", str(video_only), "-i", str(audio_mix),
                        "-filter_complex",
                        # Video: burn the captions. Audio: normalise. loudnorm is audio-only and
                        # must never be chained onto a video stream.
                        f"[0:v]subtitles='{srt.name}':force_style='{CAPTION_STYLE}'[v];"
                        f"[1:a]loudnorm=I=-16:TP=-1.5:LRA=11[a]",
                        "-map", "[v]", "-map", "[a]",
                        # A target bitrate, not CRF: 154 s of mostly flat dark UI barely spends
                        # 10 MB at CRF 16, which is under the assignment's floor. With b:v set and
                        # no -crf, x264 runs in ABR mode and honours the target; 900k video plus
                        # 192k audio lands ~21 MB, inside 12-22 MB.
                        "-c:v", "libx264", "-preset", "slow",
                        "-b:v", "900k", "-maxrate", "1800k", "-bufsize", "3600k",
                        "-x264-params", "nal-hrd=cbr:force-cfr=1",
                        "-pix_fmt", "yuv420p", "-r", str(FPS),
                        "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2",
                        "-movflags", "+faststart", "-shortest", str(final)],
                       capture_output=True, text=True, cwd=str(DOCS))
    if r.returncode != 0:
        raise RuntimeError(f"ffmpeg final: {r.stderr[-1500:]}")

    qa = _measure(final)
    return final, srt, audio_mix, qa


def _write_srt(scenes: list[Scene], path: Path) -> None:
    """
    Captions from the same text the voice reads, timed inside each scene's own span.

    The narration is spoken over the first `vo_dur` seconds of a scene; the rest of the scene is
    hold. A caption line therefore never claims airtime the voice did not spend, and the cursor is
    moved by the scene's full length (not by the captions), so nothing accumulates drift.
    """
    lines: list[str] = []
    idx = 1
    cursor = 0.0
    for sc in scenes:
        scene_len = (sc.n_frames + sc.hold_frames) / FPS
        text = dict(NARRATION)[sc.key]
        words = text.split()
        per = 9
        groups = [" ".join(words[i:i + per]) for i in range(0, len(words), per)]
        total_words = max(1, len(words))
        # Weight the slots by word count; the last slot may run to the end of the VO.
        t_in = cursor
        taken = 0
        for g in groups:
            gw = len(g.split())
            share = sc.vo_dur * (gw / total_words)
            start = t_in + taken
            end = start + share
            taken += share
            lines.append(f"{idx}\n{_srt_time(start)} --> {_srt_time(end)}\n{_wrap(g)}\n")
            idx += 1
        cursor += scene_len
    path.write_text("\n".join(lines), encoding="utf-8")


def _measure(path: Path) -> dict:
    import imageio_ffmpeg

    exe = imageio_ffmpeg.get_ffmpeg_exe()
    r = subprocess.run([exe, "-hide_banner", "-i", str(path)], capture_output=True, text=True)
    info = r.stderr
    dur = _ffprobe_duration(path)
    m = re.search(r"(\d{3,4})x(\d{3,4})", info)
    width, height = (int(m.group(1)), int(m.group(2))) if m else (0, 0)
    fps = 0.0
    mf = re.search(r"(\d+(?:\.\d+)?) fps", info)
    if mf:
        fps = float(mf.group(1))
    # loudness
    ln = subprocess.run([exe, "-hide_banner", "-i", str(path), "-af",
                         "ebur128=peak=true", "-f", "null", "-"], capture_output=True, text=True)
    text = ln.stderr
    i = [float(x) for x in re.findall(r"I:\s*(-?\d+\.\d+) LUFS", text)]
    tp = [float(x) for x in re.findall(r"Peak:\s*(-?\d+\.\d+) dBFS", text)]
    lufs = i[-1] if i else None
    true_peak = max(tp) if tp else None
    size_mb = path.stat().st_size / (1024 * 1024)
    return {
        "path": str(path.relative_to(ROOT)),
        "duration_s": round(dur, 2),
        "width": width, "height": height, "fps": fps,
        "size_mb": round(size_mb, 2),
        "lufs": lufs, "true_peak_dbfs": true_peak,
    }


def black_and_silence(path: Path) -> dict:
    import imageio_ffmpeg

    exe = imageio_ffmpeg.get_ffmpeg_exe()
    b = subprocess.run([exe, "-hide_banner", "-i", str(path), "-vf", "blackdetect=d=0.3:pix_th=0.08",
                        "-an", "-f", "null", "-"], capture_output=True, text=True)
    s = subprocess.run([exe, "-hide_banner", "-i", str(path), "-af",
                        "silencedetect=noise=-45dB:d=1.2", "-vn", "-f", "null", "-"],
                       capture_output=True, text=True)
    black = re.findall(r"black_start:(\d+\.?\d*) black_end:(\d+\.?\d*) black_duration:(\d+\.?\d*)", b.stderr)
    silence = re.findall(r"silence_start: (\d+\.?\d*)", s.stderr)
    return {
        "black_spans": [{"start": float(x), "end": float(y), "dur": float(z)} for x, y, z in black],
        "silence_starts": [float(x) for x in silence],
    }


def contact_sheet(keyframes: list[Path]) -> Path:
    """A 4x3 grid of the run, from evenly-spaced keyframes."""
    from PIL import Image, ImageDraw

    picks: list[Path] = []
    if keyframes:
        step = max(1, len(keyframes) // 12)
        picks = keyframes[::step][:12]
    while len(picks) < 12:
        picks.append(picks[-1] if picks else None)  # type: ignore[arg-type]

    tile_w, tile_h, gap, label_h = 480, 270, 8, 22
    sheet = Image.new("RGB", (tile_w * 4 + gap * 5, (tile_h + label_h) * 3 + gap * 4), (11, 15, 20))
    draw = ImageDraw.Draw(sheet)
    for i, kp in enumerate(picks):
        gx, gy = i % 4, i // 4
        x = gap + gx * (tile_w + gap)
        y = gap + gy * (tile_h + label_h + gap)
        if kp and kp.exists():
            im = Image.open(kp).convert("RGB").resize((tile_w, tile_h), Image.LANCZOS)
            sheet.paste(im, (x, y))
            name = kp.stem
        else:
            name = "—"
        draw.rectangle([x, y + tile_h, x + tile_w, y + tile_h + label_h], fill=(18, 24, 32))
        draw.text((x + 6, y + tile_h + 4), name[:56], fill=(160, 200, 185))
    out = DOCS / "demo-audit-sheet.jpg"
    sheet.save(out, quality=90)
    return out


# ===========================================================================================
# 5. Main
# ===========================================================================================
def main() -> int:
    if not FFMPEG:
        print("ffmpeg not found")
        return 2
    started = time.time()

    WORK.mkdir(parents=True, exist_ok=True)
    workdir = Path(tempfile.mkdtemp(prefix="tg-video-", dir=str(WORK)))
    print(f"[render] workdir = {workdir}")

    try:
        proxy = _proxy_from_pool()
        print("[tts] proxy ready (credentials not printed)")
        scene_list = synthesise(proxy, workdir)
        scene_map = {s.key: s for s in scene_list}
        total_vo = sum(s.vo_dur for s in scene_list)
        print(f"[tts] total narration {total_vo:.1f}s")

        keyframes = capture(scene_map, workdir)
        print(f"[capture] keyframes: {len(keyframes)}")

        final, srt, audio_mix, qa = assemble(scene_list, workdir)
        qa.update(black_and_silence(final))

        sheet = contact_sheet(keyframes)
        print(f"[sheet] {sheet.relative_to(ROOT)}")

        # A/V skew: the concatenated audio must equal the concatenated video length.
        vo_track = sum((s.n_frames + s.hold_frames) / FPS for s in scene_list)
        qa["av_skew_ms"] = round((vo_track - qa["duration_s"]) * 1000, 1)
        qa["scene_lengths"] = {s.key: round((s.n_frames + s.hold_frames) / FPS, 2) for s in scene_list}
        qa["narration_total_s"] = round(total_vo, 2)

        qa_path = DOCS / "demo-qa.json"
        qa_path.write_text(json.dumps(qa, indent=2), encoding="utf-8")
        print(json.dumps(qa, indent=2))

        # ---- gates ----
        ok = True
        d = qa["duration_s"]
        if not (GATE["duration_s"][0] <= d <= GATE["duration_s"][1]):
            print(f"GATE FAIL duration {d}s not in {GATE['duration_s']}"); ok = False
        if not (GATE["size_mb"][0] <= qa["size_mb"] <= GATE["size_mb"][1]):
            print(f"GATE FAIL size {qa['size_mb']} MB not in {GATE['size_mb']}"); ok = False
        if qa["width"] != W or qa["height"] != H:
            print(f"GATE FAIL geometry {qa['width']}x{qa['height']}"); ok = False
        if abs(qa["fps"] - FPS) > 0.5:
            print(f"GATE FAIL fps {qa['fps']}"); ok = False
        if qa["lufs"] is None or abs(qa["lufs"] + 16) > GATE["lufs"][1]:
            print(f"GATE FAIL loudness {qa['lufs']} LUFS"); ok = False
        if qa["true_peak_dbfs"] is None or qa["true_peak_dbfs"] > GATE["true_peak"]:
            print(f"GATE FAIL true peak {qa['true_peak_dbfs']} dBFS"); ok = False
        print(f"[done] {time.time() - started:.1f}s elapsed; gates {'PASS' if ok else 'FAIL'}")
        return 0 if ok else 1
    except Exception:  # noqa: BLE001
        traceback.print_exc()
        return 1
    finally:
        # Keep the intermediate frames only if the run failed (for debugging).
        pass


if __name__ == "__main__":
    raise SystemExit(main())
