# Filling ESA templates B_05.01 and B_05.02

DORA (Regulation (EU) 2022/2554) applies from 17 January 2025. Article 28(3) requires every financial entity to keep a Register of Information on all its contractual arrangements for ICT services from third party providers. The templates for that register are set by Commission Implementing Regulation (EU) 2024/2956. Two of them carry the supply chain:

| Template | What it holds | One row per |
|---|---|---|
| B_05.01 | Identification of each ICT third party service provider, including subcontractors that appear in your chains | provider |
| B_05.02 | The ICT service supply chain: who subcontracts which ICT service to whom, and at which rank | link in the chain |

Check the exact column codes against the annex of 2024/2956 and the reporting framework your national competent authority publishes before you submit. The mapping below is the one this skill uses.

## B_05.01: the provider

| This skill's column (`b05_01_providers.csv`) | Template field |
|---|---|
| provider_lei | Identification code of the ICT third party service provider (code type LEI) |
| provider_legal_name | Legal name of the ICT third party service provider |
| provider_country | Country of the provider's headquarters |
| ultimate_parent_lei | Identification code of the provider's ultimate parent undertaking |
| provider_lei_status | Not a template field. Your control: fix anything other than `ok` before submission |

Subcontractors that appear in B_05.02 also need their own B_05.01 row, so every code in your chain resolves to an identified entity. Build those rows from `b05_02_subcontractors.csv`: one row per distinct `subprocessor_lei`.

## B_05.02: the chain

| This skill's column (`b05_02_subcontractors.csv`) | Template field |
|---|---|
| provider_lei | Identification code of the ICT third party service provider that subcontracts |
| subcontracting_rank | Rank: 1 is your direct provider, 2 is its subcontractor, and so on |
| subprocessor_lei | Identification code of the recipient of the subcontracted ICT service |
| service_scope | Helps you pick the type of ICT service from the ESA taxonomy (S01 to S19) |
| source_url, last_verified_utc | Not template fields. Your evidence trail for the auditor |

You still add the contractual arrangement reference number from your own B_02.01 for each link.

## Identification codes

1. Use the LEI where the entity has one. It is the code supervisors expect and the one they can resolve.
2. Where the entity has no LEI, use the EUID for EU companies, or the code your authority accepts for third country entities, and set the code type to match.
3. Never invent or reuse a parent's LEI for a subsidiary. Two entities of one group have two codes; the group link goes in the ultimate parent field.

## Rank and scope

DORA asks for the subcontractors that effectively underpin ICT services supporting critical or important functions, as far down the chain as that applies. In practice:

1. Rank 2 (the subprocessors your providers publish) is the minimum evidence base, and this skill fills it.
2. Go to rank 3 for a provider whose service supports a critical or important function and whose own subcontractor is a concentration point.
3. Keep the source URL and date for each row. A published subprocessor list is the provider's own statement, which is the strongest evidence you can cite.

## Before you submit

1. Every LEI in B_05.01 and B_05.02 passes the ISO 17442 check digits (this skill checks it).
2. Every LEI resolves in GLEIF with status ISSUED (this skill checks it when online).
3. Every code in B_05.02 also appears in B_05.01.
4. Every provider in your contracts has a B_05.02 entry, or a written note that it uses no subcontractor for that service.
