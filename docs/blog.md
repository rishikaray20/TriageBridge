# Can a laptop-sized AI help triage security alerts without missing attacks?

*Draft blog post for TriageBench-Local v0.9.0, 2026-12-10. No confirmatory results yet:
the test run is waiting for the pre-registration to be approved. Every number below is from
the development split and exploratory.*

Security teams drown in alerts. Most are harmless, and an assistant that closes the
harmless ones would save hours. But the dangerous mistake is not extra work. It is closing
an alert that was a real attack. We call that a **false dismissal**.

TriageBench-Local asks a narrow question: can **small, open models that run on one laptop**
(1.7 to 3 billion parameters, through Ollama, no cloud, no cost) help with triage **without
silently dismissing attacks**? The system is built as decision support: it recommends
"escalate" or "dismiss" with its evidence, and an analyst decides.

## The idea: an empty search is not evidence unless you could have seen something

An agent investigating an alert runs searches: "any logins from this IP?", "any new
processes on this host?". An empty answer is tempting evidence that nothing happened. But
it only means that if the logs for that host, source and time window were actually there.
Logs are often missing, delayed or never collected.

So the benchmark's tools never return a bare "no results". They return either **"empty,
and coverage was verified"** or **"empty, and we cannot tell"**. In the domain model an empty
result cannot exist without a coverage report.

On top of that sits the **evidence-sufficiency gate**: plain code, not a model, that checks
every proposed DISMISS. Was coverage verified? Is there positive evidence that the activity
was benign? Were the checks for this kind of alert done? If not, the agent gets one more
round to investigate, and after that the gate forces an escalation.

The question the paper will answer is whether this gate catches more attacks than the
popular ways of making models "think twice": self-reflection, verification questions and
majority voting.

## What is built

- A local SIEM (OpenSearch) holding real research datasets of simulated attacks on
  realistic infrastructure (AIT-LDSv2 and AIT-ADS). The ground-truth labels are kept
  outside the SIEM, and automated checks prove that no agent can read them.
- Eight read-only investigation tools and seven LLM strategies, from a single prompt to
  ReAct, Self-Refine, Chain-of-Verification, self-consistency and the gated agent. There are
  also three classical baselines: escalate everything, a severity threshold and a LightGBM
  classifier.
- A tamper-evident, hash-chained ledger of every model turn and tool call.
- A resumable experiment runner, bootstrap confidence intervals, exact McNemar tests, and a
  pre-registration written before any test alert is touched.
- Reports in Markdown and LaTeX, and a read-only dashboard you can start with
  `docker compose --profile demo up`.

## What we have seen so far (dev split, exploratory)

- Classical baselines on 100 dev alerts: a LightGBM classifier misses 18 % of attacks
  (95 % CI 8 to 29 %) while escalating 41 % of alerts. A severity threshold misses 30 %.
  Escalating everything misses nothing, but that is no triage at all.
- A 4-alert pilot showed the gate escalating every alert, including benign ones. The
  diagnosis found three genuine defects. One was a gate message that told the model to use
  an argument name the tool rejects. The defects were fixed without loosening any rule
  (ADR 0023).
- The hardest problem was not intelligence but **memory**. On a 7.7 GB laptop, a model,
  the SIEM and a desktop compete for RAM. When the model's weights are pushed to disk,
  replies take minutes, investigations hit their time budget and get forced to "escalate".
  That would quietly flatter every strategy's miss rate. The benchmark now refuses to run
  until a health check passes.

## What is next

1. Free enough memory, re-time the strategies on dev, and fix the test-run size.
2. The owner approves the pre-registration; only then is the test sample drawn and run.
3. Ablations (what if the agent cannot see coverage?) and a cost comparison across models.

The code is Apache-2.0. The datasets keep their own licences and are not redistributed.
