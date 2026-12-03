# Fourth party concentration checklist

Article 28(4) of DORA (Regulation (EU) 2022/2554) asks you to assess ICT concentration risk before you sign, and Article 29 sets out what that assessment covers, including long or complex chains of subcontracting. Your direct providers are diverse on paper. Underneath, many of them run on the same few clouds, payment rails and monitoring tools. That shared layer is the fourth party concentration this checklist finds.

## 1. Map the layer

1. List every ICT third party provider in your B_01 and B_02 templates.
2. Pull each provider's published subprocessor list (the audit script does this for up to 25 providers per free call).
3. Group subprocessors by legal entity and then by GLEIF ultimate parent. Two entities of one group are one dependency.

## 2. Find the concentration points

A fourth party is a concentration point when either is true:

1. Three or more of your providers depend on it.
2. Half or more of your providers depend on it.

The audit marks these `critical`; two providers is `elevated`. Rank the list by provider count, then by whether the fourth party is itself a large ICT provider (cloud, payments, identity, monitoring).

## 3. Test each concentration point

For each one, answer in writing:

1. Which of our critical or important functions stop if it fails for 24 hours?
2. Do the affected providers run in different regions or zones of it, or the same one?
3. Does any affected provider offer a second supplier for the same service?
4. Is it designated as a critical ICT third party provider by the ESAs under Article 31? If so, it is under direct EU oversight, and you still own your exposure.
5. Where does it process data (processing countries), and does that change your data transfer assessment?

## 4. Act

1. Record every link in B_05.02 with its rank.
2. For a critical point under a critical or important function, write an exit or substitution plan, and test it.
3. Spread new contracts: when two candidate providers are equal, prefer the one that does not add to an existing concentration point.
4. Set a review cadence. Subprocessor lists change without notice to you; most providers only post the change on their page.

## 5. Evidence for the auditor

Keep for each provider: the subprocessor list URL, the date you read it, the rows you took from it, and the GLEIF status of each LEI on that date. The audit writes all four to `dora-audit/`.

## Reference points

In SpecStream's sample of 10,000 subprocessor rows across 4,724 vendors, Google LLC was listed by 22.8% of vendors and Stripe Payments Europe by 14%, and the top 5 ultimate parents held 35.7% of all relationships.
