# Self-assessment: Minh Le

I learned a lot about connecting current agents to existing deterministic checks; it was very cool to see how LLM proposals interact with real simulation and synthesis tools (`iverilog` and `yosys`). I also helped set up the development foundation early on, getting the environment and toolchain (`uv`, `yosys`, etc.) ready so the team could iterate smoothly.

Designing the dashboard was quite an interesting task. We built a great underlying product, but it was really hard to understand at first, and the agent didn't always bring in great UI ideas, so I always had to review its output and make sure it was actually understandable for another human. So I focused on making the dashboard clearer and easier to follow, adding the live agent phase banner, Pareto chart tooltips, IC visualization, and a consistent light-mode theme. I also worked on expanding the hardware knobs (`storage_mode` and `adder_type`) and building the Reveal.js presentation slides.

Through this project, I learned about accelerator design and the vast world of it, and it's nice. Looking at the 90-run comparison, it was also interesting to see that the four-agent setup can actually be slightly cheaper in API cost than the single-agent baseline (`$1.064` vs. `$1.226` on `gpt-4.1`, and `$1.083` vs. `$1.236` on `gpt-4o`), since splitting into separate bounded contexts avoids carrying one long shared history, though the free deterministic sweep (`$0.000`) is still very competitive on this small search space.

The limitation right now is that we designed a loop that only tackles a small part of the design parameters. Maybe in the future we can make more comprehensive solutions.
