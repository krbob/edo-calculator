# Official issue letters

Downloaded on 2026-12-04 from the public Obligacje Skarbowe API, after the old offer URLs
stopped returning emission terms. The JSON files preserve the corresponding responses from
`https://www.obligacjeskarbowe.pl/api/modules/treasury-bond-issue-search?issue_id=<lowercase-code>`.
Each PDF is the unmodified document at `https://www.obligacjeskarbowe.pl` + `file_url`.

| Series | Official PDF | First-period rate | Subsequent-period margin |
|---|---|---|---|
| EDO0127 | [Issue 71/2016](https://www.obligacjeskarbowe.pl/api/public/4455d201-4af0-4cd1-a670-b6a77d912e7b.pdf) | 2.70% | 1.50% |
| EDO1136 | [Issue 108/2026](https://www.obligacjeskarbowe.pl/api/public/25f35d9b-0ea3-4cb9-b3c2-cd9200473a57.pdf) | 5.35% | 2.00% |
| EDO1236 | [Issue 120/2026](https://www.obligacjeskarbowe.pl/api/public/284eb758-8651-4a1c-81f8-a1d45ad526ad.pdf) | 5.35% | 2.00% |

These are the three series checked by the failed daily CI run. Tests exercise actual PDF
extraction, both generations of the margin clause, and references to other bonds redeemed
in exchange (which must never be treated as the identity of the issued bond).
