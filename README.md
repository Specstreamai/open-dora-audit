# Open DORA audit

A free, open source EU DORA fourth party audit for Claude Code. Give it your ICT providers; it maps the subprocessors behind them, checks every LEI against GLEIF, scores fourth party concentration, and writes the ESA Register of Information **B_05.01** and **B_05.02** rows with a report your CISO can read in five minutes.

No API key. No sign up. MIT licensed.

## Install

In Claude Code:

```
/plugin marketplace add Specstreamai/open-dora-audit
/plugin install open-dora-audit@specstream
```

Then ask: *"Run a DORA fourth party audit on stripe.com, datadoghq.com, notion.so and atlassian.com."*

Or run the script on its own (Python 3.9 or newer, standard library only):

```bash
python3 skills/open-dora-audit/scripts/dora_audit.py stripe.com datadoghq.com notion.so
python3 skills/open-dora-audit/scripts/dora_audit.py --file vendors.txt --out dora-audit
python3 skills/open-dora-audit/scripts/dora_audit.py --offline-sample   # fictional data, no network
```

## What you get

| File | Contents |
|---|---|
| `dora-audit/report.md` | Register risk score (0 to 100), fourth party concentration table, group view by GLEIF ultimate parent, LEIs to fix, next actions |
| `dora-audit/b05_01_providers.csv` | One row per ICT provider: legal name, LEI, live GLEIF status, country, ultimate parent |
| `dora-audit/b05_02_subcontractors.csv` | One row per provider and subprocessor: rank, LEI and its status, processing countries, service, source URL, date read |
| `dora-audit/results.json` | Every number, for diffing the next run |

Sample report excerpt (fictional vendors):

```
Register risk score: 43 / 100 (medium). Concentration 32.0 of 40, LEI health 9.5 of 35, LEI coverage 1.7 of 25.

| Fourth party                                  | Providers | Share | Tier     | LEI status |
| Cloudnimbus Hosting Europe Ltd (critical ICT) | 4         | 80.0% | critical | ok         |
| Paystream Payments Europe Ltd (critical ICT)  | 3         | 60.0% | critical | lapsed     |
```

## How it works

1. **Subprocessors.** SpecStream's free DORA check (`POST https://api.specstream.ai/v1/public/tools/dora-check`, up to 25 domains a call, 10 calls a day per connection) returns the subprocessors each provider publishes, with their GLEIF Level 1 LEI and Level 2 ultimate parent.
2. **LEI health.** Every LEI is validated offline (ISO 17442 check digits) and then read live from the GLEIF API. Lapsed, retired, merged, annulled and soon to renew codes are flagged.
3. **Concentration.** Fourth parties are ranked by how many of your providers depend on them, then grouped by ultimate parent so two entities of one group count once (DORA Article 29).
4. **Score.** Concentration 40 points, LEI health 35, LEI coverage 25. Every part is shown, so a reviewer can redo it.

Raw responses are cached in `dora-audit/.cache/`, so a rerun spends no free call twice. If the daily limit is reached, you get a partial report that names what was not fetched.

## Knowledge base

| Playbook | Use it for |
|---|---|
| [`knowledge/esa-b0501-b0502-guide.md`](knowledge/esa-b0501-b0502-guide.md) | Mapping the CSVs to the template fields, codes, rank and the pre submission checks |
| [`knowledge/lapsed-gleif-lei-risks.md`](knowledge/lapsed-gleif-lei-risks.md) | What each GLEIF status means, what to do, and the request to send a provider. Includes the measured 7.7% lapsed or retired rate |
| [`knowledge/fourth-party-concentration-checklist.md`](knowledge/fourth-party-concentration-checklist.md) | Finding and testing concentration points, with the evidence an auditor asks for |

## What we measured

Across 10,000 subprocessor rows from 4,724 vendors, 7.7% point to a lapsed or retired LEI, Google LLC is listed by 22.8% of vendors, Stripe Payments Europe by 14%, and the top 5 ultimate parents hold 35.7% of all relationships.

## Tests

```bash
python3 -m unittest discover -s tests -v
```

## Regulation

DORA is Regulation (EU) 2022/2554, applying from 17 January 2025. The Register of Information templates are in Commission Implementing Regulation (EU) 2024/2956. This tool helps you build and check your register; your entity decides what it files.

## Weekly, automatic

This audit is a snapshot of one day. Subprocessor lists change without notice. [SpecStream](https://specstream.ai/dora-api) runs the same mapping every week across your vendors and alerts you on each change, with the full B_05.02 rows by API.

## Related data and plans

* Vendor due diligence: [DORA Register of Information template](https://specstream.ai/dora-register-of-information-template), [EU AI Act vendor inventory](https://specstream.ai/eu-ai-act-vendor-inventory) and the [Subprocessor Monitor](https://specstream.ai/subprocessor-monitor)
* Open samples with DOIs: [SaaS AI subprocessors and trust center graph 2026](https://zenodo.org/records/24809746) and [SaaS tech churn and vendor switching signals 2026](https://zenodo.org/records/24810779)
* API reference, quickstarts and the MCP server: [specstream.ai/docs](https://specstream.ai/docs)
* Every request ready to run in Postman: [SpecStream API collection](https://www.postman.com/specstream-9463290/specstream/collection/b1o0cmn/specstream-api)
* Ready datasets searched in plain words: [dataset finder](https://specstream.ai/tools/dataset-finder)
* Current offers: [specstream.ai/deals](https://specstream.ai/deals)
* Monthly plans: Starter $49, Growth $199 and Scale $499, each fee paid back as API credit; Enterprise from $2,500 a month. Every new account starts with $2 of credit, no card: [specstream.ai/pricing](https://specstream.ai/pricing)

## License

MIT. See [LICENSE](LICENSE).
