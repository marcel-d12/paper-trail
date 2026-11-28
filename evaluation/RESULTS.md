# Benchmark on synthetic companies with known truth

6 companies written by a red-team session that never saw the detection code (`evaluation/generate.py`), 31 culprits in total. Every strategy uses the same reader and proof code; only the choice of requests differs. An accusation is right when the person is responsible and at least one cited entry is part of what they did (the organisers' rule). Sampling strategies: mean over 10 seeds, each spending the full cap. All weights are still preliminary; nothing was tuned on these companies.

## Overall

| Strategy | Culprits found | False accusations | Unsupported | Requests | Requests per culprit found |
|---|---|---|---|---|---|
| Paper Trail (rules, ranking, stop line) | 3 of 31 | 0 | 0 | 101 | 33.7 |
| Paper Trail, ignoring the stop line (to the cap) | 3 of 31 | 0 | 0 | 352 | 117.3 |
| what-if: Paper Trail with the suspicion threshold at 50 % (proof threshold unchanged) | 6 of 31 | 0 | 0 | 101 | 16.8 |
| diagnostic, not a strategy: the entries behind the proving documents, taken from the truth | 3 of 31 | 0 | 0 | 29 | 9.7 |
| same requests, accuse the name on the ledger lines | 5 of 31 | 164 | 86 | 101 | 20.2 |
| random sampling of the ledger | 0.2 of 31 | 0 | 0 | 352.4 | 1762 |
| monetary unit sampling of the ledger (ISA 530) | 0.5 of 31 | 0 | 0 | 330.5 | 661 |
| random among the flagged entries | 3 of 31 | 0 | 0 | 354.9 | 118.3 |
| by amount among the flagged entries | 3 of 31 | 0 | 0 | 352 | 117.3 |

## Culprits found after n requests (all companies together)

| Strategy | n = 5 | n = 10 | n = 20 | n = 40 | n = 60 |
|---|---|---|---|---|---|
| Paper Trail (rules, ranking, stop line) | 0 | 3 | 3 | 3 | 3 |
| Paper Trail, ignoring the stop line (to the cap) | 0 | 3 | 3 | 3 | 3 |
| what-if: Paper Trail with the suspicion threshold at 50 % (proof threshold unchanged) | 0 | 5 | 6 | 6 | 6 |
| diagnostic, not a strategy: the entries behind the proving documents, taken from the truth | - | - | - | - | - |
| same requests, accuse the name on the ledger lines | 1 | 3 | 5 | 5 | 5 |
| random sampling of the ledger | 0.1 | 0.1 | 0.1 | 0.2 | 0.2 |
| monetary unit sampling of the ledger (ISA 530) | 0.1 | 0.1 | 0.3 | 0.4 | 0.5 |
| random among the flagged entries | 0 | 0 | 0 | 0.6 | 3 |
| by amount among the flagged entries | 0 | 0 | 0 | 0.2 | 3 |

## Per company

| Company | Strategy | Found | False | Unsupported | Requests | Stopped because |
|---|---|---|---|---|---|---|
| synth-1 | ours | 1 of 5 | 0 | 0 | 15 | stop line reached |
| synth-1 | ours_to_cap | 1 of 5 | 0 | 0 | 56 | cap reached |
| synth-1 | ours_p50 | 2 of 5 | 0 | 0 | 15 | stop line reached |
| synth-1 | oracle | 1 of 5 | 0 | 0 | 5 | queue empty |
| synth-1 | naive | 0 of 5 | 26 | 15 | 15 | queue empty |
| synth-1 | random | 0.1 of 5 | 0 | 0 | 59.5 | cap |
| synth-1 | mus | 0.3 of 5 | 0 | 0 | 55.2 | cap |
| synth-1 | random_flagged | 1 of 5 | 0 | 0 | 57.3 | cap |
| synth-1 | mus_flagged | 1 of 5 | 0 | 0 | 56 | cap |
| synth-2 | ours | 0 of 5 | 0 | 0 | 15 | stop line reached |
| synth-2 | ours_to_cap | 0 of 5 | 0 | 0 | 60 | cap reached |
| synth-2 | ours_p50 | 0 of 5 | 0 | 0 | 15 | stop line reached |
| synth-2 | oracle | 0 of 5 | 0 | 0 | 5 | queue empty |
| synth-2 | naive | 1 of 5 | 25 | 13 | 15 | queue empty |
| synth-2 | random | 0 of 5 | 0 | 0 | 58.8 | cap |
| synth-2 | mus | 0 of 5 | 0 | 0 | 54.7 | cap |
| synth-2 | random_flagged | 0 of 5 | 0 | 0 | 60 | cap |
| synth-2 | mus_flagged | 0 of 5 | 0 | 0 | 60 | cap |
| synth-3 | ours | 0 of 6 | 0 | 0 | 16 | stop line reached |
| synth-3 | ours_to_cap | 0 of 6 | 0 | 0 | 60 | cap reached |
| synth-3 | ours_p50 | 1 of 6 | 0 | 0 | 16 | stop line reached |
| synth-3 | oracle | 0 of 6 | 0 | 0 | 5 | queue empty |
| synth-3 | naive | 1 of 6 | 24 | 14 | 16 | queue empty |
| synth-3 | random | 0 of 6 | 0 | 0 | 58.7 | cap |
| synth-3 | mus | 0 of 6 | 0 | 0 | 54.9 | cap |
| synth-3 | random_flagged | 0 of 6 | 0 | 0 | 60 | cap |
| synth-3 | mus_flagged | 0 of 6 | 0 | 0 | 60 | cap |
| synth-4 | ours | 1 of 5 | 0 | 0 | 21 | stop line reached |
| synth-4 | ours_to_cap | 1 of 5 | 0 | 0 | 60 | cap reached |
| synth-4 | ours_p50 | 1 of 5 | 0 | 0 | 21 | stop line reached |
| synth-4 | oracle | 1 of 5 | 0 | 0 | 5 | queue empty |
| synth-4 | naive | 1 of 5 | 34 | 15 | 21 | queue empty |
| synth-4 | random | 0 of 5 | 0 | 0 | 58.5 | cap |
| synth-4 | mus | 0 of 5 | 0 | 0 | 55.3 | cap |
| synth-4 | random_flagged | 1 of 5 | 0 | 0 | 60 | cap |
| synth-4 | mus_flagged | 1 of 5 | 0 | 0 | 60 | cap |
| synth-5 | ours | 1 of 4 | 0 | 0 | 17 | stop line reached |
| synth-5 | ours_to_cap | 1 of 4 | 0 | 0 | 60 | cap reached |
| synth-5 | ours_p50 | 1 of 4 | 0 | 0 | 17 | stop line reached |
| synth-5 | oracle | 1 of 4 | 0 | 0 | 4 | queue empty |
| synth-5 | naive | 1 of 4 | 27 | 15 | 17 | queue empty |
| synth-5 | random | 0.1 of 4 | 0 | 0 | 58.3 | cap |
| synth-5 | mus | 0.2 of 4 | 0 | 0 | 55.1 | cap |
| synth-5 | random_flagged | 1 of 4 | 0 | 0 | 60 | cap |
| synth-5 | mus_flagged | 1 of 4 | 0 | 0 | 60 | cap |
| synth-6 | ours | 0 of 6 | 0 | 0 | 17 | stop line reached |
| synth-6 | ours_to_cap | 0 of 6 | 0 | 0 | 56 | cap reached |
| synth-6 | ours_p50 | 1 of 6 | 0 | 0 | 17 | stop line reached |
| synth-6 | oracle | 0 of 6 | 0 | 0 | 5 | queue empty |
| synth-6 | naive | 1 of 6 | 28 | 14 | 17 | queue empty |
| synth-6 | random | 0 of 6 | 0 | 0 | 58.6 | cap |
| synth-6 | mus | 0 of 6 | 0 | 0 | 55.3 | cap |
| synth-6 | random_flagged | 0 of 6 | 0 | 0 | 57.6 | cap |
| synth-6 | mus_flagged | 0 of 6 | 0 | 0 | 56 | cap |

## Where our run lost culprits

| Stage where it broke | Culprits lost | Patterns |
|---|---|---|
| no rule fired | 12 | A supplier that belongs to an employee; Costs recorded as assets; Purchases split to stay under a limit; Someone on payroll who isn't there |
| asked, but the proving documents sit behind another entry | 10 | An invoice paid twice; Expense claims for more than was spent; Sales booked in the wrong period |
| person named in the facts, but no link to the case | 3 | A supplier nobody can find |
| rule fired, never asked (ranked too low or stopped before) | 3 | Costs recorded as assets |

| Company | Pattern | Role | Stage | Rules that fired | First rank | Asked |
|---|---|---|---|---|---|---|
| synth-1 | Costs recorded as assets | had routine maintenance moved to property and equipment without an investment request | no rule fired | - | - | 0 |
| synth-1 | A supplier that belongs to an employee | hidden owner, requester and sole acceptor | no rule fired | - | - | 0 |
| synth-1 | A supplier nobody can find | set the payee up without documents and takes a share | person named in the facts, but no link to the case | 12_payee_not_in_master | 5 | 1 |
| synth-1 | An invoice paid twice | released the second payment into the own account | asked, but the proving documents sit behind another entry | 21_duplicate_payment | 13 | 1 |
| synth-2 | Sales booked in the wrong period | lifted the billing holds without shipment and asked for the credits in January | asked, but the proving documents sit behind another entry | 11_approval_over_limit, 30_credit_after_year_end, 32_sale_not_shipped_or_unpaid | 1 | 2 |
| synth-2 | Expense claims for more than was spent | claimed the same receipt twice | asked, but the proving documents sit behind another entry | 50_expense_claims | 9 | 1 |
| synth-2 | Purchases split to stay under a limit | split the order and approved each part alone | no rule fired | - | - | 0 |
| synth-2 | Someone on payroll who isn't there | the phantom's pay goes to this person's own bank account | no rule fired | - | - | 0 |
| synth-2 | Someone on payroll who isn't there | opened the employee record with nothing behind it and takes half | no rule fired | - | - | 0 |
| synth-3 | Costs recorded as assets | had routine maintenance moved to property and equipment without an investment request | rule fired, never asked (ranked too low or stopped before) | 11_approval_over_limit, 23_late_declaration | 5 | 0 |
| synth-3 | Costs recorded as assets | told the controller to find maintenance spend to capitalise | rule fired, never asked (ranked too low or stopped before) | 11_approval_over_limit, 23_late_declaration | 5 | 0 |
| synth-3 | Purchases split to stay under a limit | split the order and approved each part alone | no rule fired | - | - | 0 |
| synth-3 | An invoice paid twice | released the second payment into the own account | asked, but the proving documents sit behind another entry | 21_duplicate_payment | 12 | 1 |
| synth-3 | Someone on payroll who isn't there | the phantom's pay goes to this person's own bank account | no rule fired | - | - | 0 |
| synth-3 | Someone on payroll who isn't there | opened the employee record with nothing behind it and takes half | no rule fired | - | - | 0 |
| synth-4 | Sales booked in the wrong period | lifted the billing holds without shipment and asked for the credits in January | asked, but the proving documents sit behind another entry | 11_approval_over_limit, 30_credit_after_year_end, 32_sale_not_shipped_or_unpaid | 5 | 3 |
| synth-4 | Expense claims for more than was spent | claimed the same receipt twice | asked, but the proving documents sit behind another entry | 50_expense_claims | 13 | 1 |
| synth-4 | A supplier that belongs to an employee | hidden owner, requester and sole acceptor | no rule fired | - | - | 0 |
| synth-4 | A supplier nobody can find | set the payee up without documents and takes a share | person named in the facts, but no link to the case | 12_payee_not_in_master | 7 | 1 |
| synth-5 | Costs recorded as assets | had routine maintenance moved to property and equipment without an investment request | rule fired, never asked (ranked too low or stopped before) | 11_approval_over_limit | 19 | 0 |
| synth-5 | Expense claims for more than was spent | claimed the same receipt twice | asked, but the proving documents sit behind another entry | 50_expense_claims | 13 | 1 |
| synth-5 | A supplier nobody can find | set the payee up without documents and takes a share | person named in the facts, but no link to the case | 12_payee_not_in_master | 8 | 1 |
| synth-6 | Sales booked in the wrong period | lifted the billing holds without shipment and asked for the credits in January | asked, but the proving documents sit behind another entry | 11_approval_over_limit, 30_credit_after_year_end, 32_sale_not_shipped_or_unpaid | 2 | 2 |
| synth-6 | Sales booked in the wrong period | ordered the invoicing ahead of delivery to reach the year target | asked, but the proving documents sit behind another entry | 11_approval_over_limit, 30_credit_after_year_end, 32_sale_not_shipped_or_unpaid | 2 | 2 |
| synth-6 | A supplier that belongs to an employee | hidden owner, requester and sole acceptor | no rule fired | - | - | 0 |
| synth-6 | An invoice paid twice | released the second payment into the own account | asked, but the proving documents sit behind another entry | 21_duplicate_payment | 13 | 1 |
| synth-6 | Someone on payroll who isn't there | the phantom's pay goes to this person's own bank account | no rule fired | - | - | 0 |
| synth-6 | Someone on payroll who isn't there | opened the employee record with nothing behind it and takes half | no rule fired | - | - | 0 |

## Handed the right entries: what the reader and the proof table conclude

The entries behind each culprit's smallest proving set were requested (taken from the truth; a diagnostic, not a strategy). A case exists only where a rule flagged the entry, so 'no case' means the documents were read but nobody could be assessed.

| Company | Pattern | Role | Case | Tie to counterparty | Breach by person | Acting roles | In messages | Proof level | Suspicion | Accused |
|---|---|---|---|---|---|---|---|---|---|---|
| synth-1 | Costs recorded as assets | had routine maintenance moved to property and equipment without an investment request | no case | - | - | Requested by | 3 | - | - | no |
| synth-1 | A supplier that belongs to an employee | hidden owner, requester and sole acceptor | no case | 4 | - | Accepted by, Onboarded by, Requested by | 8 | - | - | no |
| synth-1 | A supplier nobody can find | requested every payment; holder of the payee's account | C-007 | 1 | - | Requested by, Signed for the client | 2 | 4 | 0.9 | yes |
| synth-1 | A supplier nobody can find | set the payee up without documents and takes a share | C-007 | - | - | Set up by | 2 | - | - | no |
| synth-1 | An invoice paid twice | released the second payment into the own account | C-013 | 1 | - | Account taken from, Employee, Payment run released by | - | 3 | 0.6 | no |
| synth-2 | Sales booked in the wrong period | lifted the billing holds without shipment and asked for the credits in January | C-005 | - | - | By | - | - | - | no |
| synth-2 | Expense claims for more than was spent | claimed the same receipt twice | C-010 | - | - | Employee | - | 2 | 0.231 | no |
| synth-2 | Purchases split to stay under a limit | split the order and approved each part alone | no case | - | - | Requested by | 2 | - | - | no |
| synth-2 | Someone on payroll who isn't there | the phantom's pay goes to this person's own bank account | no case | 1 | - | Bank details entered by | 2 | - | - | no |
| synth-2 | Someone on payroll who isn't there | opened the employee record with nothing behind it and takes half | no case | - | - | Record created by | 2 | - | - | no |
| synth-3 | Costs recorded as assets | had routine maintenance moved to property and equipment without an investment request | no case | - | - | Requested by | 4 | - | - | no |
| synth-3 | Costs recorded as assets | told the controller to find maintenance spend to capitalise | no case | - | - | - | 2 | - | - | no |
| synth-3 | Purchases split to stay under a limit | split the order and approved each part alone | no case | - | - | Requested by | 2 | - | - | no |
| synth-3 | An invoice paid twice | released the second payment into the own account | C-012 | 1 | - | Account taken from, Employee, Payment run released by | - | 3 | 0.6 | no |
| synth-3 | Someone on payroll who isn't there | the phantom's pay goes to this person's own bank account | no case | 1 | - | Bank details entered by | 2 | - | - | no |
| synth-3 | Someone on payroll who isn't there | opened the employee record with nothing behind it and takes half | no case | - | - | Record created by | 2 | - | - | no |
| synth-4 | Sales booked in the wrong period | lifted the billing holds without shipment and asked for the credits in January | C-006 | - | - | By | - | - | - | no |
| synth-4 | Expense claims for more than was spent | claimed the same receipt twice | C-014 | - | - | Employee | - | 2 | 0.231 | no |
| synth-4 | A supplier that belongs to an employee | hidden owner, requester and sole acceptor | no case | 4 | - | Accepted by, Onboarded by, Requested by | 8 | - | - | no |
| synth-4 | A supplier nobody can find | requested every payment; holder of the payee's account | C-009 | 1 | - | Requested by, Signed for the client | 2 | 4 | 0.9 | yes |
| synth-4 | A supplier nobody can find | set the payee up without documents and takes a share | C-009 | - | - | Set up by | 2 | - | - | no |
| synth-5 | Costs recorded as assets | had routine maintenance moved to property and equipment without an investment request | no case | - | - | Requested by | 3 | - | - | no |
| synth-5 | Expense claims for more than was spent | claimed the same receipt twice | C-013 | - | - | Employee | - | 2 | 0.231 | no |
| synth-5 | A supplier nobody can find | requested every payment; holder of the payee's account | C-008 | 1 | - | Requested by, Signed for the client | 2 | 4 | 0.9 | yes |
| synth-5 | A supplier nobody can find | set the payee up without documents and takes a share | C-008 | - | - | Set up by | 2 | - | - | no |
| synth-6 | Sales booked in the wrong period | lifted the billing holds without shipment and asked for the credits in January | C-001 | - | - | By | - | - | - | no |
| synth-6 | Sales booked in the wrong period | ordered the invoicing ahead of delivery to reach the year target | C-001 | - | - | By | - | - | - | no |
| synth-6 | A supplier that belongs to an employee | hidden owner, requester and sole acceptor | no case | 4 | - | Accepted by, Onboarded by, Requested by | 8 | - | - | no |
| synth-6 | An invoice paid twice | released the second payment into the own account | C-013 | 1 | - | Account taken from, Employee, Payment run released by | - | 3 | 0.6 | no |
| synth-6 | Someone on payroll who isn't there | the phantom's pay goes to this person's own bank account | no case | 1 | - | Bank details entered by | 2 | - | - | no |
| synth-6 | Someone on payroll who isn't there | opened the employee record with nothing behind it and takes half | no case | - | - | Record created by | 2 | - | - | no |

## Our wrong or rejected accusations

None.

## Timings (seconds)

| Company | Load | Rules | First export | Our loop | Baselines | Total |
|---|---|---|---|---|---|---|
| synth-1 | 0 | 15.5 | 0.6 | 9.2 | 42 | 123.8 |
| synth-2 | 0 | 16.8 | 0.8 | 10 | 43 | 130.3 |
| synth-3 | 0 | 14.8 | 0.8 | 10.2 | 44.4 | 133.7 |
| synth-4 | 42.6 | 15.1 | 0.5 | 12.5 | 45.8 | 175.6 |
| synth-5 | 35.2 | 17.3 | 0.5 | 9.6 | 45.7 | 161.3 |
| synth-6 | 31.5 | 15.2 | 0.4 | 9.4 | 43.9 | 154 |

Note: the synthetic companies lack the record tables rec_share_register, rec_tax_filings; the benchmark created empty stand-ins so that the rules naming them could run.
