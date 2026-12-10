# End-to-end demo

[Watch the narrated 90-second screen recording](demo.mp4).

The video records the actual ChipStudio dashboard being operated: task and
budget setup, clicking Run, live agent and hardware-tool progress, completed
metrics, all candidate attempts, the activity view, and selected Verilog RTL.
It replaces the earlier slide-style replay. The final video uses the first
90 seconds of one continuous screen capture at normal playback speed. Browser
chrome and the recorder's black border are cropped; no run states are recreated.

The recorded GPT-4o run completed in about 30 seconds and selected an 8-lane
pipelined design: **3 cycles versus the 16-cycle baseline**, with **6,509 generic
cells below the 8,880-cell cap**. The 16-lane candidate took 2 cycles but exceeded
the cap at 11,841 cells, so the controller rejected it. Development simulation
checks passed. This demonstration is separate from the frozen held-out study
and does not contribute to its pass@k results.

The recorded run used 21,071 tokens and $0.065675 in configured-rate API estimates.
A preceding take whose screen recording was discarded used another $0.064565;
both runs and their costs are retained in [accounting.json](accounting.json).
The combined additional cost is $0.130240. Cycle counts and generic cells do not
establish physical chip speed or silicon area.

## Narration and timing

Narration was generated locally with the author's authorized voice reference,
using the installed MLX-Audio Qwen3-TTS 1.7B Base 8-bit model. The original Voice
Memo and extracted voice reference remain private and are not included in this
repository. [narration.json](narration.json) contains the spoken script and segment
timing. Offline speech recognition checked the generated wording. Audio was
normalized and aligned to the screen recording; only the last narration segment
was accelerated (about 1.14×) to fit. The picture remains at normal speed.

- 0–24 seconds: choose the workflow, task constraints and budget; launch the run.
- 24–49 seconds: observe live agent activity and simulation/synthesis results.
- 49–63 seconds: inspect the selected architecture and measured metrics.
- 63–78 seconds: compare attempts and inspect the decision trail.
- 78–90 seconds: inspect actual selected Verilog.

## Evidence

[Execution evidence](execution-evidence.zip) contains both dashboard-run records,
model request/response transcripts, candidate RTL, testbenches, hardware-tool logs,
mapped netlists and usage journals. `sha256.json` lists every included file digest.
The published take is `run-3ee7bf605263`; the preceding take is `run-295bc2fcc468`.
The runs used source commit `2d4bb039bfc59e28b7714056f9921b723540b313`.
[media-manifest.json](media-manifest.json) records media hashes and rendering details.

To reproduce the workflow, run `uv run python dashboard/server.py`, choose
**4-Agent AI**, model **gpt-4o**, N=16, six maximum attempts, three minimum distinct
candidates, patience three, cycle ceiling eight, cell ceiling 8,880, and a $0.50 /
100,000-token session limit. Set input/output estimates to $2.50/$10.00 per million
tokens. Model requests require credentials and a spending budget. The older
`scripts/final_demo.py` remains a development CLI capture/replay utility; it is not
the source of the current screen recording.
