# Documentation

**Using and running it**
- [API.md](API.md): the public API (`/api/v1`, including deep runs), API keys, JUnit output, signed webhooks, the CI example.
- [DEPLOY.md](DEPLOY.md): the production stack, environment, health and metrics, backups, threat model.

**How it's built**
- [WALKTHROUGH.md](WALKTHROUGH.md): a study guide per component: what, how, why, weak spots, interview questions.
- [DATABASE.md](DATABASE.md): every table, role, function, trigger, view and policy, with an ER diagram generated from the schema.
- [DECISIONS.md](DECISIONS.md): each design decision with the alternatives and why.

**How well it works**
- [BENCHMARKS.md](BENCHMARKS.md): the method, the benchmark versions (v1–v4, and v5, planned) and every result so far, for both engines.
- [REAL_WORLD.md](REAL_WORLD.md): real bugs reported in IT-Tools and react-admin; deep mode recognised 5 of 6.
- [DEEP_REVIEW_RUN9.md](DEEP_REVIEW_RUN9.md), [DEEP_REVIEW_RUN10.md](DEEP_REVIEW_RUN10.md): deep mode's reports that matched no planted bug, each checked by hand (real bug, deliberate behaviour or false alarm).
- [MISS_ANALYSIS.md](MISS_ANALYSIS.md): per planted bug, what each model reached, reported and missed, and why.

**Where it's going**
- [ROADMAP.md](ROADMAP.md): from portfolio project to a product teams pay for, and what each phase needs.
- [PROGRESS.md](PROGRESS.md): what each run delivered, and what needs the owner.
- [OPEN_QUESTIONS.md](OPEN_QUESTIONS.md): questions that came up during the runs, and the choice made for each.
- [PRODUCT_BRIEF.md](PRODUCT_BRIEF.md): the original brief. [PLAN.md](PLAN.md) is the earlier plan it replaced.
- Run plans: [2](RUN_PLAN_2.md), [3](RUN_PLAN_3.md), [4](RUN_PLAN_4.md), [5](RUN_PLAN_5.md), [6](RUN_PLAN_6.md), [7](RUN_PLAN_7.md), [8](RUN_PLAN_8.md), [9](RUN_PLAN_9.md), [10](RUN_PLAN_10.md): the goals and acceptance checks of each build run. [11](RUN_PLAN_11.md): benchmark v5, planned, not run yet.
- [`../DEVLOG.md`](../DEVLOG.md): a short entry per session: what was built, measured and learned.
