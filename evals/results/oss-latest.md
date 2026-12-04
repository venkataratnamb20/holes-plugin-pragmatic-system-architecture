# OSS smoke eval results

Gates: no crash, runtime < 60 s per review. Recall and stages are reported only.

| Repo | Crash-free | Max runtime | Findings | Recall static | Recall all defects | TN hits | Stage (scope: obs/exp) |
|---|---|---|---|---|---|---|---|
| Vulnerable-Flask-App | yes | 0.6 s | 26 | [9, 9] | [9, 12] | 0 | repo: 1/1 |
| eShop | yes | 3.4 s | 74 | [3, 7] | [4, 12] | 0 | repo: 4/3 |
| evolutionary-architecture-by-example | yes | 1.9 s | 43 | [4, 5] | [5, 15] | 0 | Chapter-1-initial-architecture: 1/1; Chapter-2-modules-separation: 2/2; Chapter-3-microservice-extraction: 2/3; Chapter-4-applying-tactical-domain-driven-design: 1/4 |
| full-stack-fastapi-template | yes | 1.7 s | 56 | [3, 5] | [3, 8] | 0 | repo: 1/1 |
| modular-monolith-with-ddd | yes | 3.3 s | 64 | [4, 9] | [5, 13] | 0 | repo: 2/2 |
