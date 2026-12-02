#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
口播转字幕 —— 成片 1080p 出来后顺带跑一遍

用法（分三步，因为整片一次跑不完）：

    python3 tools/subtitle.py prepare 1106
    python3 tools/subtitle.py run 1106 --start 0 --end 112
    python3 tools/subtitle.py run 1106 --start 112 --end 224
    python3 tools/subtitle.py run 1106 --start 224 --end 334
    python3 tools/subtitle.py build 1106

产物：
    <期号>/out/GeoNews-<期号>-字幕.srt     ← 剪映：文本 → 智能字幕 → 导入字幕
    <期号>/out/GeoNews-<期号>-字幕.txt     ← 同内容纯文本，方便扫读

要点：
- **本地推理，音频不上传**。模型 medium 缓存在 ~/.cache/huggingface，加载约 3s。
- HuggingFace 直连被墙，脚本里已设 HF_ENDPOINT=https://hf-mirror.com。
- medium 约 0.5× 实时：334s 音频 ≈ 180s，**超过单次调用上限**，所以要按 110–120s 切片。
  每片单独起进程，时间戳靠 --start 偏移回全片时间轴。
- 时间轴取自**成片音轨**，天然和成片对齐；片头片尾无口播，字幕自然从正片开始。
- **不把英文词组拆到两条**：whisper 常按停顿把 "dempster | highway" 切成两段，
  这里会在「上段以英文词结尾 + 下段以英文词开头」时自动接回去；4 字以下的小尾巴也并回上一条。
- 转写错字里专有名词占大头，用下面的 GLOSSARY 批量替换；**听不懂的不要猜**，原样留着。
"""

import argparse
import json
import os
import re
import subprocess
import sys

os.environ.setdefault("HF_ENDPOINT", "https://hf-mirror.com")

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)

MODEL = os.environ.get("ASR_MODEL", "medium")   # 可指向本地模型目录（ModelScope 下的 faster-whisper-medium）
CHUNK = 112                     # 建议单次切片秒数
MAX_CHARS = 22                  # 中文单条上限（约两行）
MAX_CHARS_LATIN = 34            # 含英文的词组放宽，别切断单词

# 领域提示词：塞进初期提示能明显减少专有名词错字
PROMPT = ("以下是 GeoGuessr 社区新闻的中文口播。涉及街景、小相机、trekker、皮卡、四代街景，"
          "乌拉圭、蒙得维的亚、爱沙尼亚、塔林、日本、美国、保加利亚、蒙古、亚齐、印度尼西亚、"
          "孟加拉国、西澳、巴西、亚马逊、BR-319、育空、Top of the World 公路、阿拉斯加、"
          "Prudhoe Bay、阿尔伯塔、geoladder、RMRG、GeoGuide 等专有名词。")

# 同音误识的批量校正（**只放有把握的**；语气词、玩笑词一律不猜）
GLOSSARY = [
    # 1120 期专用（地名/术语，只放有把握的）
    ("说的巫镇", "说的钨镇"),
    ("不是浙江的那个巫镇", "不是浙江的那个乌镇"),
    ("通往巫镇", "通往钨镇"),
    ("金属元素巫", "金属元素钨"),
    ("就是乌镇", "就是钨镇"),
    ("金属元素乌", "金属元素钨"),
    ("Dampster", "Dempster"),
    ("Torsten", "Tungsten"), ("Tolston", "Tungsten"),
    ("预控地区", "育空地区"), ("预空", "育空"),
    ("偶有侧边栏", "好友侧边栏"), ("側边栏", "侧边栏"),
    ("台园", "苔原"),
    ("黑色小巷", "黑色小相机"),
    ("飞机动车", "非机动车"),
    ("每一个线", "每一个县"),
    ("Carameta", "carmeta"), ("Karma", "carmeta"),
    ("驼飞轮", "陀飞轮"), ("本旧", "本就"), ("Geoguess进行", "GeoGuessr 进行"),

    ("乌拉规", "乌拉圭"), ("乌拉轨", "乌拉圭"), ("蒙德维的奥", "蒙得维的亚"),
    ("捷径", "街景"), ("截景", "街景"), ("接景", "街景"), ("接近图片", "街景图片"),
    ("Tracker", "trekker"), ("tracker", "trekker"),
    ("三叉级", "三叉戟"), ("小相机tracker", "小相机 trekker"), ("NNPs", "NMPZ"),
    ("副盘", "复盘"), ("铺着小象棋", "拖着小相机"), ("铺着一个设备", "拖着一个设备"),
    ("亚奇", "亚齐"), ("亚其", "亚齐"), ("玉空", "育空"), ("阿尔博塔", "阿尔伯塔"),
    ("普拉德霍万", "普拉德霍湾"), ("呼含", "包含"), ("衡川", "横穿"),
    ("77年后", "七年后"), ("错宽", "拓宽"), ("浓雾点起", "浓雾腾起"),
    ("在加利福尔州", ""), ("在亚尼亚州的圣巴巴拉海滩", "在加利福尼亚州的圣巴巴拉海滩"),
    ("于他的首都", "于它的首都"), ("辅助学习Geo的网站", "辅助学习 GeoGuessr 的网站"),
    ("TrainLikePro Use GeoLadder", "Train Like a Pro， Use GeoLadder"),
]


def ep_dir(ep):
    d = os.path.join(ROOT, ep)
    if not os.path.isdir(d):
        raise SystemExit(f"没有这一期：{d}")
    return d


def find_video(ep):
    d = os.path.join(ep_dir(ep), "out")
    cand = [f for f in os.listdir(d) if f.endswith("1080p-full.mp4")]
    if not cand:
        raise SystemExit(f"{d} 里没有 1080p 成片，先出成片再转字幕")
    return os.path.join(d, sorted(cand)[-1])


def wav_path(ep):
    return os.path.join(ep_dir(ep), "_build", "asr16k.wav")


def json_path(ep):
    return os.path.join(ep_dir(ep), "_build", "asr.json")


def cmd_prepare(ep):
    src, dst = find_video(ep), wav_path(ep)
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", src,
                    "-map", "0:a", "-ac", "1", "-ar", "16000",
                    "-c:a", "pcm_s16le", dst], check=True)
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                          "-of", "default=nw=1:nk=1", dst],
                         capture_output=True, text=True).stdout.strip()
    dur = float(out or 0)
    n = max(1, round(dur / CHUNK))
    print(f"音频 → {dst}（{dur:.1f}s）")
    print(f"建议分 {n} 片：", "  ".join(
        f"--start {int(i*dur/n)} --end {int((i+1)*dur/n)}" for i in range(n)))


def cmd_run(ep, start, end):
    from faster_whisper import WhisperModel
    src = wav_path(ep)
    if not os.path.exists(src):
        cmd_prepare(ep)
    clip = os.path.join(ep_dir(ep), "_build", f"asr_{int(start)}_{int(end)}.wav")
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
                    "-ss", str(start), "-t", str(end - start), "-i", src,
                    "-c:a", "pcm_s16le", clip], check=True)
    m = WhisperModel(MODEL, device="cpu", compute_type="int8")
    segs, _ = m.transcribe(clip, language="zh", beam_size=5, vad_filter=True,
                           condition_on_previous_text=False, initial_prompt=PROMPT)
    new = [dict(start=round(s.start + start, 3), end=round(s.end + start, 3),
                text=s.text.strip()) for s in segs]
    dst = json_path(ep)
    old = json.load(open(dst, encoding="utf-8")) if os.path.exists(dst) else []
    merged = [r for r in old if not (start - 1 <= r["start"] <= end + 1)] + new
    merged.sort(key=lambda r: r["start"])
    json.dump(merged, open(dst, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(f"{start:g}–{end:g}s：本片 {len(new)} 段，累计 {len(merged)} 段")
    for r in new[:3]:
        print(f"  {r['start']:7.2f} {r['text'][:36]}")


def _norm(t):
    t = re.sub(r"\s+", " ", t.strip())
    for a, b in [(",", "，"), ("?", "？"), ("!", "！"), (";", "；"), (":", "：")]:
        t = t.replace(a, b)
    return t.strip("， ")


def _split(t):
    parts = [p.strip() for p in re.split(r"(?<=[，。；！？、])", t) if p.strip()]
    out = []
    for p in parts:
        limit = MAX_CHARS_LATIN if re.search(r"[A-Za-z]", p) else MAX_CHARS
        while len(p) > limit:
            k = limit
            if p[k - 1].isascii() and p[k].isascii():
                sp = p.rfind(" ", 0, k)
                if sp > 8:
                    k = sp                      # 不切断英文单词
            out.append(p[:k].strip("，、； "))
            p = p[k:].strip("，、； ")
        if p:
            out.append(p)
    # 句尾标点一律不显示（用户 2026-11-20 定）：切分仍按标点，出条目时剥掉
    clean = [c.strip("，。；！？、： ") for c in out]
    return [c for c in clean if c]


def _merge_sentences(segs, max_chars=45):
    """
    把 whisper 里**被停顿切开、但其实是同一个英文词组**的片段接回去：
    上一段以英文单词结尾（dempster），下一段又以英文单词开头（highway），就合并。
    只按这个信号合并——中文那边 whisper 经常整段不带句号，不能拿"没有句号"当依据，
    否则会把好几句话粘成一大条。
    """
    out = []
    for s in segs:
        t = s["text"].strip()
        if not t:
            continue
        if out:
            p = out[-1]["text"].rstrip()
            latin_cut = (p and len(p) < max_chars and LAT_END.search(p)
                         and LAT_START.match(t))          # dempster | highway
            orphan = len(t) <= 4 and p and len(p) < 40     # 被切成孤零零的「皮卡」「的JSON」
            if latin_cut or orphan:
                out[-1]["text"] = p + (" " if p[-1].isascii() and t[0].isascii() else "") + t
                out[-1]["end"] = s["end"]
                continue
        out.append(dict(start=s["start"], end=s["end"], text=t))
    return out


LAT_END = re.compile(r"[A-Za-z][A-Za-z0-9'’\-]*$")
LAT_START = re.compile(r"^[A-Za-z]")


def _join_split_latin(rows):
    """兜底：两条字幕的接缝正好落在两个英文词中间时，把它们并成一条。"""
    out = []
    for a, b, t in rows:
        if out and LAT_END.search(out[-1][2]) and LAT_START.match(t):
            out[-1] = [out[-1][0], b, out[-1][2] + " " + t]
        else:
            out.append([a, b, t])
    return out


def _join_orphans(rows, max_len=30):
    """4 字以下的小尾巴（「皮卡」「景了」「的JSON」）并回上一条，别让它自己闪一下。"""
    out = []
    for a, b, t in rows:
        if out and len(t) <= 4 and len(out[-1][2]) + len(t) <= max_len:
            out[-1] = [out[-1][0], b, out[-1][2] + t]
        else:
            out.append([a, b, t])
    return out


def cmd_build(ep):
    src = json_path(ep)
    if not os.path.exists(src):
        raise SystemExit("还没有转写结果，先跑 run")
    segs = json.load(open(src, encoding="utf-8"))
    for s in segs:
        for a, b in GLOSSARY:
            s["text"] = s["text"].replace(a, b)
    segs = [s for s in segs if s["text"].strip()]
    segs = _merge_sentences(segs)

    rows, src_chars = [], 0
    for s in segs:
        t = _norm(s["text"])
        src_chars += len(re.sub(r"[\s，。；！？、]", "", t))
        cues = _split(t)
        if not cues:
            continue
        total = sum(len(c) for c in cues)
        dur = s["end"] - s["start"]
        cur = s["start"]
        for c in cues:
            share = dur * len(c) / total
            rows.append([cur, min(s["end"], cur + share), c])
            cur += share

    final = []
    for a, b, t in rows:
        if final and a < final[-1][1] + 0.04:
            a, b = final[-1][1] + 0.04, max(a + 0.6, b)
        if b - a < 0.6:
            b = a + 0.6
        final.append([a, b, t])
    final = _join_split_latin(final)
    final = _join_orphans(final)
    out_chars = sum(len(re.sub(r"[\s，。；！？、]", "", t)) for _, _, t in final)
    assert out_chars == src_chars, f"切分丢字：{src_chars} vs {out_chars}"

    def ts(x):
        h, m, s = int(x // 3600), int(x % 3600 // 60), int(x % 60)
        ms = int(round((x - int(x)) * 1000))
        if ms == 1000:
            s, ms = s + 1, 0
        return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"

    outdir = os.path.join(ep_dir(ep), "out")
    srt = os.path.join(outdir, f"GeoNews-{ep}-字幕.srt")
    txt = os.path.join(outdir, f"GeoNews-{ep}-字幕.txt")
    with open(srt, "w", encoding="utf-8") as f:
        for i, (a, b, t) in enumerate(final, 1):
            f.write(f"{i}\n{ts(a)} --> {ts(b)}\n{t}\n\n")
    with open(txt, "w", encoding="utf-8") as f:
        for a, b, t in final:
            f.write(f"{ts(a)[:8]}  {t}\n")
    print(f"✓ {len(final)} 条 · {src_chars} 字校验一致 · "
          f"{final[0][0]:.1f}s–{final[-1][1]:.1f}s")
    print(f"  → {srt}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("mode", choices=["prepare", "run", "build"])
    ap.add_argument("ep")
    ap.add_argument("--start", type=float, default=0.0)
    ap.add_argument("--end", type=float, default=1e9)
    a = ap.parse_args()
    if a.mode == "prepare":
        cmd_prepare(a.ep)
    elif a.mode == "run":
        end = a.end if a.end < 1e8 else 1e9
        cmd_run(a.ep, a.start, end)
    else:
        cmd_build(a.ep)
