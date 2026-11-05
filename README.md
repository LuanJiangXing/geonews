# GeoNews · 街闻

English | [简体中文](README.zh.md)

A workflow for turning GeoGuessr community news and curiosities into 3–5 minute landscape videos.

**Hard rule: only the materials provided for the episode are used — no video or images are generated.** Narration is recorded by the creator.

---

## How it works

One episode = one folder + one fixed sequence of steps.

| Stage | What happens | Output |
|---|---|---|
| 1 Research and narrative | Read `00-素材.md`; group the stories, plan the order, track what is still missing | `01` narrative, `02` open questions, `03` material progress |
| 2 Assembly | Fill in the segment table, render a 720p preview, then the final 1080p cut | The cut in `out/` |
| 3 Refinement | Revise from feedback; re-render only the segments that changed | Iterations |

Footage and grouping run **in parallel**: screen recording happens on its own and does not gate the narrative order. Each new batch of footage triggers a material check.

Stage 1 stops at the **segment** level — what is said, how long, in what tone, in what order. Shot-level detail is out of scope.

---

## Per-episode steps

0. **Create `build.py`** — copy from the previous episode, change `EPISODE` and `SEGMENTS`
1. **Rotate the palette** — edit `DARK` / `LIGHT` in `tools/palette.py`, regenerate both transition sequences
2. **Intro** — `intro/build.py --render A --title <name> --range <start-end>`
3. **Outro** — `outro/build.py --links <episode>/05-片尾链接.md`
4. **Final cut** — `build.py --full --only pass1`, then `--only pass2`
5. **Ticker overlay** — `build.py --full --bar-only`
6. **Subtitles** — `tools/subtitle.py`, produces an SRT that imports straight into CapCut/JianYing

---

## Data flow

`00-素材.md` is the single input: story list, links, and ticker items.

- Narrative, open questions and material progress are derived from it
- Outro links live separately in `05-片尾链接.md`
- Ticker items are **read straight from `00-素材.md`** — no separate item file, which would drift out of sync
- The segment table `SEGMENTS` lives in the episode's `build.py`, so the script is self-contained

Everything renders with ffmpeg + PIL only. Audio always goes through one chain: denoise → voice shaping → loudness normalisation to -14 LUFS.

---

## Layout

```
<episode>/             one folder per episode, named by date, never overwritten
├── 00-素材.md ~ 05-片尾链接.md
├── build.py           assembly script for this episode
├── assets/{video,image,audio}
├── 投递区/            drop zone for material that cannot be read directly
└── out/              deliverables

intro/ outro/          intro and outro generators (shared)
transition/            transparent transition sequences
logo/ fonts/           brand assets, ticker font
tools/                 material checks, palette, ticker, subtitles
templates/_project/    template for a new episode
```

---

## Deliverables

| File | Description |
|---|---|
| `GeoNews-<episode>-1080p-full.mp4` | Final cut, 1920×1080, clean (no watermark, no baked-in ticker) |
| `片头.mp4` / `片尾.mp4` | 7s / 15s |
| `GeoNews-<episode>-底栏叠加层.mov` | 1920×84, alpha channel, drop at the bottom of the timeline |
| `GeoNews-<episode>-封面-4x3.png` | 1440×1080 |
| `GeoNews-<episode>-字幕.srt` | Imports directly as subtitles |

---

## Ground rules

- **Get explicit confirmation before rendering** that the material is complete and nothing more will be added — including for the small pieces (intro, outro, ticker).
- **Preview before the final cut**: a 720p preview always comes before the 1080p master.
- **Trim trailing silence to the last audible moment**; leave a clip untouched if it has no narration at all.
- **Transitions take no time**: frame 32 of the sweep covers the frame, and is aligned to the cut.
- **Rotate the palette every episode**; never repeat the previous one.
- **Subtitles are handed over as a file**, without a list of lines that might be wrong.

---

## Where to read

- Process, ground rules, wrap-up: **[WORKFLOW.md](WORKFLOW.md)**
- Assembly, rendering details, recurring pitfalls: `templates/README.md`
- Material checks, ticker, subtitles: `tools/README.md`
- Transitions, brand, outro: each directory's own README
- Community submissions: **[投稿指南.md](投稿指南.md)**
