# End-to-end demo

[Watch the 90-second demonstration](demo.mp4).

The video visualizes checkpoints from an actual recorded GPT-4o four-agent CLI
execution. It is a replay of saved execution events, not a browser screen capture
or a live response. The search took 31.77 seconds; elapsed time is rescaled in the
video to allow the viewer to read each step. The final scenes show measured
results and actual lines from the selected RTL.

The run selected an 8-lane design completing in 3 cycles versus the 16-cycle
baseline, using 6,509 generic cells under an 8,880-cell cap. Its development
arithmetic/protocol checks passed. Accounted usage was 20,298 tokens and
$0.063105 estimated API cost. This is one demonstration run; it is not included
in final pass@k or held-out comparison results.

[Execution evidence](execution-evidence.zip) contains the original command,
checkpoint events, finalized run, model request/response transcript, candidate
RTL, testbenches, compiler/simulator/synthesis logs, mapped netlists and usage
journal. `sha256.json` lists the SHA-256 of every included file. Compiled simulator
executables are omitted. The demo used the initial development-study source snapshot, retained in
`../eval/results/development-evidence.zip`. The later correction adds the
ablation method to controller policy checks; it does not change this full
four-agent demonstration’s policy.

To capture a new paid demonstration, explicitly configure credentials and budget,
then run `uv run python scripts/final_demo.py capture` in a new output location.
The script refuses to overwrite an existing capture. Offline rendering uses
`uv run --with pillow --with imageio-ffmpeg python scripts/final_demo.py render`.
