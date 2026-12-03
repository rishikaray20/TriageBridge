# Sources verified for the LLM strategies (package D)

Verified 2026-12-03.

## Papers (arXiv abstract pages and HTML full text)

| Strategy | Paper | Verified facts |
|---|---|---|
| `self_consistency` | Wang, Wei, Schuurmans, Le, Chi, Narang, Chowdhery, Zhou. *Self-Consistency Improves Chain of Thought Reasoning in Language Models.* arXiv:2203.11171 (v1 21 Mar 2022; ICLR 2023). | Replaces greedy decoding with sampling a diverse set of reasoning paths, then "aggregate the answers by marginalizing out the sampled reasoning paths", i.e. a majority vote over final answers (HTML v4). Sampling: T = 0.5 (UL2, LaMDA, top-k 40) or T = 0.7 (PaLM top-k 40, GPT-3 no top-k); 40 samples per run in the main experiments. |
| `react` | Yao, Zhao, Yu, Du, Shafran, Narasimhan, Cao. *ReAct: Synergizing Reasoning and Acting in Language Models.* arXiv:2210.03629 (v1 6 Oct 2022; ICLR 2023 camera-ready v3). | LLMs generate reasoning traces and task-specific actions in an interleaved manner; actions query external sources (knowledge bases, environments) and their results inform further reasoning. |
| `self_refine` | Madaan, Tandon, Gupta, Hallinan, Gao, Wiegreffe, Alon, Dziri, Prabhumoye, Yang, Gupta, Majumder, Hermann, Welleck, Yazdanbakhsh, Clark. *Self-Refine: Iterative Refinement with Self-Feedback.* arXiv:2303.17651 (v1 30 Mar 2023). | One LLM generates an output, gives feedback on its own output and refines it using the feedback, iteratively; no training or extra data. |
| `cove` | Dhuliawala, Komeili, Xu, Raileanu, Li, Celikyilmaz, Weston. *Chain-of-Verification Reduces Hallucination in Large Language Models.* arXiv:2309.11495 (v1 20 Sep 2023). | Steps: draft a baseline response; plan verification questions; answer them; generate the final verified response. Section 3 variants (HTML v2): **joint** (planning and execution in one prompt, answers condition on the baseline), **2-step** (planning and execution as separate prompts), **factored** (each question answered in a separate prompt), **factor+revise** (an extra prompt cross-checks answers against the draft). |

Not verified beyond the pages above: the exact Self-Refine stopping rule and iteration cap
(we use a fixed number of rounds, default 1, which is the minimal faithful instance).

## Library APIs (installed sources in `.venv/Lib/site-packages`)

- Jinja2 3.1.6: `Environment(loader=..., undefined=..., autoescape=False, trim_blocks,
  lstrip_blocks, keep_trailing_newline)` (`jinja2/environment.py` lines ~304-313);
  `FileSystemLoader(searchpath)` (`loaders.py` line 152); `StrictUndefined`
  (`runtime.py` line 1039) raises `UndefinedError` on use; `TemplateNotFound`,
  `TemplateSyntaxError` and `UndefinedError` all derive from `TemplateError`
  (`exceptions.py`), which the renderer translates to `ConfigurationError`. `{% include %}`
  resolves names relative to the loader root.
- pydantic 2.14.4: `BaseModel.model_validate_json`, `model_json_schema`, `ValidationError.errors()`
  (`loc`, `msg`), `ConfigDict(extra="ignore" | "forbid", frozen=True)`, `model_validator(mode="after")`.
- PyYAML 6.0.4: `yaml.safe_load`, `yaml.YAMLError`.

## Data facts used by the prompts and the denylist test

- Attack phase names: column `attack` of `data/raw/ait_ads/labels.csv` (AIT-ADS), distinct
  values: cracking, dirb, dnsteal, network_scans, privilege_escalation, reverse_shell,
  service_scans, service_stop, webshell, wpscan. Only the distinct phase names were read
  (for the denylist), not per-alert labels.
- Rule groups, raw fields and host names: see `rule_groups.md`.
