# Official issue letters

The first three fixtures were downloaded on 2026-12-04 from the public Obligacje Skarbowe API,
after the old offer URLs stopped returning emission terms. Four historical fixtures were added
on 2026-12-07. The JSON files preserve the corresponding responses from
`https://www.obligacjeskarbowe.pl/api/modules/treasury-bond-issue-search?issue_id=<lowercase-code>`.
Each PDF is the unmodified document at `https://www.obligacjeskarbowe.pl` + `file_url`.

| Series | Official PDF | First-period rate | Subsequent-period margin |
|---|---|---|---|
| EDO0127 | [Issue 71/2016](https://www.obligacjeskarbowe.pl/api/public/4455d201-4af0-4cd1-a670-b6a77d912e7b.pdf) | 2.70% | 1.50% |
| EDO1136 | [Issue 108/2026](https://www.obligacjeskarbowe.pl/api/public/25f35d9b-0ea3-4cb9-b3c2-cd9200473a57.pdf) | 5.35% | 2.00% |
| EDO1236 | [Issue 120/2026](https://www.obligacjeskarbowe.pl/api/public/284eb758-8651-4a1c-81f8-a1d45ad526ad.pdf) | 5.35% | 2.00% |
| EDO0728 | [Issue 47/2018](https://www.obligacjeskarbowe.pl/api/public/b3b255d2-3d45-43c4-9ebd-d28fc4eb29cb.pdf) | 2.70% | 1.50% |
| EDO0230 | [Issue 7/2020](https://www.obligacjeskarbowe.pl/api/public/55974d98-b31a-4223-b2c7-cfc7923a6dbc.pdf) | 2.70% | 1.50% |
| EDO0234 | [Issue 8/2024](https://www.obligacjeskarbowe.pl/api/public/97c09b6c-23b3-4bbc-9d25-d5d680b7a945.pdf) | 6.80% | 1.50% |
| EDO0134 | [Issue 198/2023](https://www.obligacjeskarbowe.pl/api/public/7b85cc3f-c585-4b76-8491-636f8fa0475d.pdf) | 6.90% | 1.50% |

The first three series were checked by the failed daily CI run. Tests exercise actual PDF
extraction, both generations of the margin clause, and references to other bonds redeemed
in exchange (which must never be treated as the identity of the issued bond).

Historical regression cases:

- EDO0230 and EDO0234 explicitly end sales on February 28, despite 2020 and 2024 being leap
  years. The parser reads the stated sale range and validates its dates; it does not extend it
  to the last calendar day of the month.
- EDO0728, clause 3, contains the literal text `od 1 do 30 31 lipca 2018 r.` (also visible in
  the PDF, not an extraction artifact). The Ministry of Finance's
  [2018 annual report annex, page 10, table 11](https://www.gov.pl/attachment/a4ecaec7-1bdd-4ac7-a25d-442b90976ec7#page=10)
  independently confirms sales from July 1 through July 31. Only this full clause in this
  series and official document URL is corrected. Other ambiguous ranges remain errors.
- EDO0134, clause 15, says `stopa procentowa wynos 6,90% w skali roku.` The missing `i` is
  corrected only in this exact clause, series and official document URL; the rate is read
  from the document. An already corrected document is parsed normally.

SHA-256 of the unmodified historical PDFs:

| Fixture | SHA-256 |
|---|---|
| `edo0728.pdf` | `ada85f9dcfaa538f2b53f2ee2a4597dd8d3d8a055eba6e93264c31a4c0b04b1e` |
| `edo0230.pdf` | `cbc050e0e7360c82d15dd3b9685210eb14d84d86325bd6b5fde4088a11b511b3` |
| `edo0234.pdf` | `0697d61e503b95a9536f43a23a594403c8745f224e29c4779ec7570a14577c32` |
| `edo0134.pdf` | `22293a1e6d13d620d9beb8fecf1d55d02308dea18255c30258425406b1662360` |
