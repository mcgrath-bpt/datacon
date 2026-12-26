# What’s new in Datacon

## Follow an alert from the terminal to the evidence

**Development preview · 2026-12-26**

Run `./datacon pipeline first-run` with an unused instance name. One command replays the public Opharma data, checks five scenarios and saves the results locally.

![Datacon reports 51 passing checks. The S1 identity exception rate is 3.11%, above the 2% limit.](assets/first-run.gif)

**Why an alert?** All 51 structural checks passed. S1 also checks a business rule. It found 18 identity exceptions among 579 records, above the 2% limit. The pipeline keeps the alert visible and publishes the local tables.

Open `.local/instances/first-run/pipeline.json` and find `scenarios.S01.rates[0]` to inspect the counts and threshold. The animation condenses a verified local run. Build and replay time are omitted.

[Try the onboarding exercise](ONBOARDING.md) · [Read the outcome rules](LOCAL_PIPELINE.md#outcomes-and-evidence) · [Explore the catalogue](CATALOGUE.md)
