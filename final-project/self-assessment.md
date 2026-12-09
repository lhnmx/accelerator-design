# Self-assessment — Ethan Yang

Draft for author review.

The most useful lesson from this project is that a working multi-agent loop and a
better design method are two different things. The agents can propose a design,
test it, measure it, and explain their next step, but that sequence alone does
not show that four agents are better than one. In our earlier comparison, the
four-agent method did not beat the free sweep on median cycle latency. That
result matters because it changes what the project can reasonably claim: we
built a controlled hardware-search workflow, while its advantage over simpler
search remains something to test.

My work focused on the evaluation and agent-search pipeline: trusted RTL
architectures, deterministic selection, budget accounting, separate agent
contexts, comparison runs, and evidence reporting. The difficult part was making
the results mean what they appeared to mean. A candidate that passes arithmetic
can still violate the resource or cycle limit. A failed run still consumes money.
A report that leaves out failures can look stronger without the system actually
improving. These details are part of the experiment, not just implementation work
around it.

I also see limits in the task we chose. Our agents search a small template space;
they are not designing arbitrary accelerators. Generic cell counts and cycle
counts help compare candidates, but they do not establish physical area, clock
speed, or energy savings. Separating agent contexts is an architectural choice,
not proof that the extra coordination is useful. The same caution applies to a
high pass rate on a small set of related dot-product tasks.

If I continued this project, I would focus on identifying when an agent decision
actually helps. I would use more task configurations, repeated matched
comparisons, and component ablations before increasing the number of agents.
I would also make evidence export part of the workflow from the beginning.
Keeping logs on one machine is useful during development, but it is not enough
for someone else to inspect or reproduce the result. A stronger next version
would make its successes, failures, costs, and limitations equally easy to see.
