# Lapsed and retired LEIs in a DORA register

A Legal Entity Identifier is renewed every year. GLEIF marks it LAPSED when the entity misses its renewal date, and RETIRED, MERGED or ANNULLED when the entity stops existing as registered. The code still looks valid. It passes the check digits. It is simply no longer backed by current reference data.

## What we measured

In a sample of 10,000 subprocessor rows across 4,724 vendors that publish their lists, mapped to GLEIF by SpecStream:

| Finding | Value |
|---|---|
| Rows pointing to a lapsed or retired LEI | 7.7% |
| Vendors listing Google LLC as a subprocessor | 1,075 (22.8%) |
| Vendors listing Stripe Payments Europe | 660 (14%) |
| Share of relationships held by the top 5 ultimate parents | 35.7% |
| Vendors sharing two or more of AWS, Cloudflare, Datadog and Stripe | 173 |

At that rate, a register of 200 subcontractor links carries about 15 stale codes on the day you file.

## Why it matters

1. Your register is the supervisor's map of your ICT exposure. A stale LEI points the map at a legal entity whose name, address and parent may have changed.
2. A RETIRED or MERGED code often means the contracting entity changed. Your contract may now sit with a successor you never assessed.
3. Ultimate parent grouping breaks. Concentration analysis by group (Article 29 of DORA) undercounts when a subsidiary's parent link is stale.
4. It signals the provider's own data hygiene, which belongs in your due diligence.

## What each status means and what to do

| GLEIF status | Meaning | Action |
|---|---|---|
| ISSUED | Current | None. Watch the next renewal date |
| ISSUED, renewal within 60 days | Due soon | Note it; check again before filing |
| LAPSED | Renewal missed | Ask the provider to renew; record the LEI with a remediation note |
| RETIRED | Entity ceased or deregistered | Find out who now delivers the service and re assess |
| MERGED | Entity absorbed | Use the successor's LEI; update B_05.01 and B_05.02 |
| ANNULLED or DUPLICATE | Code issued in error | Use the correct LEI that GLEIF points to |

## How this skill checks it

`scripts/dora_audit.py` collects every LEI it finds (providers, subprocessors, parents), validates the ISO 17442 check digits offline, then reads each record from the GLEIF public API (`api.gleif.org/api/v1/lei-records`, free, no key) in batches of 200. A code with a next renewal date already past is reported as lapsed even before GLEIF flips its status.

## Request to send a provider

> Your LEI {LEI} shows status {STATUS} in GLEIF as of {DATE}. We report it in our DORA Register of Information. Please renew it, or tell us the LEI of the entity that now provides the service, by {DATE + 30 days}.
