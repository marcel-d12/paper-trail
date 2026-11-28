# Benchmark on synthetic companies with known truth

6 companies written by a red-team session that never saw the detection code (`evaluation/generate.py`), 31 culprits in total. Every strategy uses the same reader and proof code; only the choice of requests differs. An accusation is right when the person is responsible and at least one cited entry is part of what they did (the organisers' rule). Sampling strategies: mean over 10 seeds, each spending the full cap. All weights are still preliminary; nothing was tuned on these companies.

## Overall

| Strategy | Culprits found | False accusations | Unsupported | Requests | Requests per culprit found |
|---|---|---|---|---|---|
| Paper Trail (rules, ranking, stop line) | 6 of 31 | 0 | 0 | 102 | 17 |
| Paper Trail, ignoring the stop line (to the cap) | 9 of 31 | 0 | 0 | 354 | 39.3 |
| what-if: Paper Trail with the suspicion threshold at 50 % (proof threshold unchanged) | 9 of 31 | 0 | 0 | 102 | 11.3 |
| diagnostic, not a strategy: the entries behind the proving documents, taken from the truth | 9 of 31 | 0 | 0 | 29 | 3.2 |
| same requests, accuse the name on the ledger lines | 6 of 31 | 123 | 61 | 102 | 17 |
| random sampling of the ledger | 0.8 of 31 | 0 | 0 | 352.4 | 440.5 |
| monetary unit sampling of the ledger (ISA 530) | 0.8 of 31 | 0 | 0 | 330.5 | 413.1 |
| random among the flagged entries | 8.6 of 31 | 0 | 0 | 355.6 | 41.3 |
| by amount among the flagged entries | 7.5 of 31 | 0 | 0 | 352.1 | 46.9 |

## Culprits found after n requests (all companies together)

| Strategy | n = 5 | n = 10 | n = 20 | n = 40 | n = 60 |
|---|---|---|---|---|---|
| Paper Trail (rules, ranking, stop line) | 0 | 3 | 6 | 6 | 6 |
| Paper Trail, ignoring the stop line (to the cap) | 0 | 3 | 6 | 9 | 9 |
| what-if: Paper Trail with the suspicion threshold at 50 % (proof threshold unchanged) | 0 | 4 | 9 | 9 | 9 |
| diagnostic, not a strategy: the entries behind the proving documents, taken from the truth | - | - | - | - | - |
| same requests, accuse the name on the ledger lines | 1 | 4 | 6 | 6 | 6 |
| random sampling of the ledger | 0.2 | 0.2 | 0.3 | 0.6 | 0.8 |
| monetary unit sampling of the ledger (ISA 530) | 0.1 | 0.1 | 0.5 | 0.7 | 0.8 |
| random among the flagged entries | 1.4 | 2.5 | 3.3 | 4.8 | 8.6 |
| by amount among the flagged entries | 0.4 | 1.1 | 2 | 4.1 | 7.5 |

## Per company

| Company | Strategy | Found | False | Unsupported | Requests | Stopped because |
|---|---|---|---|---|---|---|
| synth-1 | ours | 1 of 5 | 0 | 0 | 17 | stop line reached |
| synth-1 | ours_to_cap | 2 of 5 | 0 | 0 | 57 | cap reached |
| synth-1 | ours_p50 | 2 of 5 | 0 | 0 | 17 | stop line reached |
| synth-1 | oracle | 2 of 5 | 0 | 0 | 5 | queue empty |
| synth-1 | naive | 1 of 5 | 19 | 9 | 17 | queue empty |
| synth-1 | random | 0.3 of 5 | 0 | 0 | 59.5 | cap |
| synth-1 | mus | 0.3 of 5 | 0 | 0 | 55.2 | cap |
| synth-1 | random_flagged | 1.9 of 5 | 0 | 0 | 57.7 | cap |
| synth-1 | mus_flagged | 1.8 of 5 | 0 | 0 | 56.1 | cap |
| synth-2 | ours | 1 of 5 | 0 | 0 | 15 | stop line reached |
| synth-2 | ours_to_cap | 1 of 5 | 0 | 0 | 60 | cap reached |
| synth-2 | ours_p50 | 1 of 5 | 0 | 0 | 15 | stop line reached |
| synth-2 | oracle | 1 of 5 | 0 | 0 | 5 | queue empty |
| synth-2 | naive | 1 of 5 | 18 | 7 | 15 | queue empty |
| synth-2 | random | 0 of 5 | 0 | 0 | 58.8 | cap |
| synth-2 | mus | 0 of 5 | 0 | 0 | 54.7 | cap |
| synth-2 | random_flagged | 1 of 5 | 0 | 0 | 60 | cap |
| synth-2 | mus_flagged | 1 of 5 | 0 | 0 | 60 | cap |
| synth-3 | ours | 1 of 6 | 0 | 0 | 18 | stop line reached |
| synth-3 | ours_to_cap | 1 of 6 | 0 | 0 | 60 | cap reached |
| synth-3 | ours_p50 | 2 of 6 | 0 | 0 | 18 | stop line reached |
| synth-3 | oracle | 1 of 6 | 0 | 0 | 5 | queue empty |
| synth-3 | naive | 1 of 6 | 18 | 9 | 18 | queue empty |
| synth-3 | random | 0.2 of 6 | 0 | 0 | 58.7 | cap |
| synth-3 | mus | 0 of 6 | 0 | 0 | 54.9 | cap |
| synth-3 | random_flagged | 1 of 6 | 0 | 0 | 60 | cap |
| synth-3 | mus_flagged | 0.8 of 6 | 0 | 0 | 60 | cap |
| synth-4 | ours | 1 of 5 | 0 | 0 | 16 | stop line reached |
| synth-4 | ours_to_cap | 2 of 5 | 0 | 0 | 60 | cap reached |
| synth-4 | ours_p50 | 1 of 5 | 0 | 0 | 16 | stop line reached |
| synth-4 | oracle | 2 of 5 | 0 | 0 | 5 | queue empty |
| synth-4 | naive | 1 of 5 | 23 | 12 | 16 | queue empty |
| synth-4 | random | 0.1 of 5 | 0 | 0 | 58.5 | cap |
| synth-4 | mus | 0 of 5 | 0 | 0 | 55.3 | cap |
| synth-4 | random_flagged | 2 of 5 | 0 | 0 | 60 | cap |
| synth-4 | mus_flagged | 1.5 of 5 | 0 | 0 | 60 | cap |
| synth-5 | ours | 0 of 4 | 0 | 0 | 17 | stop line reached |
| synth-5 | ours_to_cap | 1 of 4 | 0 | 0 | 60 | cap reached |
| synth-5 | ours_p50 | 0 of 4 | 0 | 0 | 17 | stop line reached |
| synth-5 | oracle | 1 of 4 | 0 | 0 | 4 | queue empty |
| synth-5 | naive | 1 of 4 | 22 | 12 | 17 | queue empty |
| synth-5 | random | 0.1 of 4 | 0 | 0 | 58.3 | cap |
| synth-5 | mus | 0.2 of 4 | 0 | 0 | 55.1 | cap |
| synth-5 | random_flagged | 1 of 4 | 0 | 0 | 60 | cap |
| synth-5 | mus_flagged | 1 of 4 | 0 | 0 | 60 | cap |
| synth-6 | ours | 2 of 6 | 0 | 0 | 19 | stop line reached |
| synth-6 | ours_to_cap | 2 of 6 | 0 | 0 | 57 | cap reached |
| synth-6 | ours_p50 | 3 of 6 | 0 | 0 | 19 | stop line reached |
| synth-6 | oracle | 2 of 6 | 0 | 0 | 5 | queue empty |
| synth-6 | naive | 1 of 6 | 23 | 12 | 19 | queue empty |
| synth-6 | random | 0.1 of 6 | 0 | 0 | 58.6 | cap |
| synth-6 | mus | 0.3 of 6 | 0 | 0 | 55.3 | cap |
| synth-6 | random_flagged | 1.7 of 6 | 0 | 0 | 57.9 | cap |
| synth-6 | mus_flagged | 1.4 of 6 | 0 | 0 | 56 | cap |

## Where our run lost culprits

| Stage where it broke | Culprits lost | Patterns |
|---|---|---|
| asked, but the proving documents sit behind another entry | 14 | An invoice paid twice; Costs recorded as assets; Expense claims for more than was spent; Sales booked in the wrong period |
| rule fired, never asked (ranked too low or stopped before) | 8 | A supplier nobody can find; Purchases split to stay under a limit |
| person named in the facts, but no link to the case | 3 | Someone on payroll who isn't there |

| Company | Pattern | Role | Stage | Rules that fired | First rank | Asked |
|---|---|---|---|---|---|---|
| synth-1 | Costs recorded as assets | had routine maintenance moved to property and equipment without an investment request | asked, but the proving documents sit behind another entry | 61_expense_moved_to_fixed_assets | 4 | 1 |
| synth-1 | A supplier nobody can find | requested every payment; holder of the payee's account | rule fired, never asked (ranked too low or stopped before) | 12_payee_not_in_master | 20 | 0 |
| synth-1 | A supplier nobody can find | set the payee up without documents and takes a share | rule fired, never asked (ranked too low or stopped before) | 12_payee_not_in_master | 20 | 0 |
| synth-1 | An invoice paid twice | released the second payment into the own account | asked, but the proving documents sit behind another entry | 21_duplicate_payment | 8 | 1 |
| synth-2 | Sales booked in the wrong period | lifted the billing holds without shipment and asked for the credits in January | asked, but the proving documents sit behind another entry | 11_approval_over_limit, 30_credit_after_year_end, 32_sale_not_shipped_or_unpaid | 5 | 2 |
| synth-2 | Expense claims for more than was spent | claimed the same receipt twice | asked, but the proving documents sit behind another entry | 50_expense_claims | 3 | 1 |
| synth-2 | Purchases split to stay under a limit | split the order and approved each part alone | rule fired, never asked (ranked too low or stopped before) | 27_split_orders_cluster | 12 | 0 |
| synth-2 | Someone on payroll who isn't there | opened the employee record with nothing behind it and takes half | person named in the facts, but no link to the case | 54_payroll_without_reporting_line | 2 | 1 |
| synth-3 | Costs recorded as assets | had routine maintenance moved to property and equipment without an investment request | asked, but the proving documents sit behind another entry | 11_approval_over_limit, 23_late_declaration, 61_expense_moved_to_fixed_assets | 1 | 1 |
| synth-3 | Costs recorded as assets | told the controller to find maintenance spend to capitalise | asked, but the proving documents sit behind another entry | 11_approval_over_limit, 23_late_declaration, 61_expense_moved_to_fixed_assets | 1 | 1 |
| synth-3 | Purchases split to stay under a limit | split the order and approved each part alone | rule fired, never asked (ranked too low or stopped before) | 27_split_orders_cluster | 8 | 0 |
| synth-3 | An invoice paid twice | released the second payment into the own account | asked, but the proving documents sit behind another entry | 21_duplicate_payment | 10 | 1 |
| synth-3 | Someone on payroll who isn't there | opened the employee record with nothing behind it and takes half | person named in the facts, but no link to the case | 54_payroll_without_reporting_line | 3 | 1 |
| synth-4 | Sales booked in the wrong period | lifted the billing holds without shipment and asked for the credits in January | asked, but the proving documents sit behind another entry | 11_approval_over_limit, 30_credit_after_year_end, 32_sale_not_shipped_or_unpaid | 13 | 1 |
| synth-4 | Expense claims for more than was spent | claimed the same receipt twice | asked, but the proving documents sit behind another entry | 50_expense_claims | 3 | 1 |
| synth-4 | A supplier nobody can find | requested every payment; holder of the payee's account | rule fired, never asked (ranked too low or stopped before) | 12_payee_not_in_master | 22 | 0 |
| synth-4 | A supplier nobody can find | set the payee up without documents and takes a share | rule fired, never asked (ranked too low or stopped before) | 12_payee_not_in_master | 22 | 0 |
| synth-5 | Costs recorded as assets | had routine maintenance moved to property and equipment without an investment request | asked, but the proving documents sit behind another entry | 11_approval_over_limit, 61_expense_moved_to_fixed_assets | 6 | 1 |
| synth-5 | Expense claims for more than was spent | claimed the same receipt twice | asked, but the proving documents sit behind another entry | 50_expense_claims | 4 | 1 |
| synth-5 | A supplier nobody can find | requested every payment; holder of the payee's account | rule fired, never asked (ranked too low or stopped before) | 12_payee_not_in_master | 20 | 0 |
| synth-5 | A supplier nobody can find | set the payee up without documents and takes a share | rule fired, never asked (ranked too low or stopped before) | 12_payee_not_in_master | 20 | 0 |
| synth-6 | Sales booked in the wrong period | lifted the billing holds without shipment and asked for the credits in January | asked, but the proving documents sit behind another entry | 11_approval_over_limit, 30_credit_after_year_end, 32_sale_not_shipped_or_unpaid | 8 | 2 |
| synth-6 | Sales booked in the wrong period | ordered the invoicing ahead of delivery to reach the year target | asked, but the proving documents sit behind another entry | 11_approval_over_limit, 30_credit_after_year_end, 32_sale_not_shipped_or_unpaid | 8 | 2 |
| synth-6 | An invoice paid twice | released the second payment into the own account | asked, but the proving documents sit behind another entry | 21_duplicate_payment | 11 | 1 |
| synth-6 | Someone on payroll who isn't there | opened the employee record with nothing behind it and takes half | person named in the facts, but no link to the case | 54_payroll_without_reporting_line | 4 | 1 |

## Handed the right entries: what the reader and the proof table conclude

The entries behind each culprit's smallest proving set were requested (taken from the truth; a diagnostic, not a strategy). A case exists only where a rule flagged the entry, so 'no case' means the documents were read but nobody could be assessed.

| Company | Pattern | Role | Case | Tie to counterparty | Breach by person | Acting roles | In messages | Proof level | Suspicion | Accused |
|---|---|---|---|---|---|---|---|---|---|---|
| synth-1 | Costs recorded as assets | had routine maintenance moved to property and equipment without an investment request | C-004 | - | - | Requested by | 3 | - | - | no |
| synth-1 | A supplier that belongs to an employee | hidden owner, requester and sole acceptor | no case | 4 | - | Accepted by, Onboarded by, Requested by | 8 | 4 | 0.99 | yes |
| synth-1 | A supplier nobody can find | requested every payment; holder of the payee's account | C-020 | 1 | - | Requested by, Signed for the client | 2 | 4 | 0.981 | yes |
| synth-1 | A supplier nobody can find | set the payee up without documents and takes a share | C-020 | - | - | Set up by | 2 | - | - | no |
| synth-1 | An invoice paid twice | released the second payment into the own account | C-008 | 1 | - | Account taken from, Employee, Payment run released by | - | 3 | 0.895 | no |
| synth-2 | Sales booked in the wrong period | lifted the billing holds without shipment and asked for the credits in January | C-013 | - | - | By | - | - | - | no |
| synth-2 | Expense claims for more than was spent | claimed the same receipt twice | C-004 | - | - | Employee | - | 2 | 0.444 | no |
| synth-2 | Purchases split to stay under a limit | split the order and approved each part alone | C-008 | - | - | Requested by | 2 | - | - | no |
| synth-2 | Someone on payroll who isn't there | the phantom's pay goes to this person's own bank account | C-003 | 1 | - | Bank details entered by | 2 | 4 | 0.999 | yes |
| synth-2 | Someone on payroll who isn't there | opened the employee record with nothing behind it and takes half | C-003 | - | - | Record created by | 2 | - | - | no |
| synth-3 | Costs recorded as assets | had routine maintenance moved to property and equipment without an investment request | C-001 | - | - | Requested by | 4 | - | - | no |
| synth-3 | Costs recorded as assets | told the controller to find maintenance spend to capitalise | C-001 | - | - | - | 2 | - | - | no |
| synth-3 | Purchases split to stay under a limit | split the order and approved each part alone | C-007 | - | - | Requested by | 2 | - | - | no |
| synth-3 | An invoice paid twice | released the second payment into the own account | C-009 | 1 | - | Account taken from, Employee, Payment run released by | - | 3 | 0.895 | no |
| synth-3 | Someone on payroll who isn't there | the phantom's pay goes to this person's own bank account | C-003 | 1 | - | Bank details entered by | 2 | 4 | 0.999 | yes |
| synth-3 | Someone on payroll who isn't there | opened the employee record with nothing behind it and takes half | C-003 | - | - | Record created by | 2 | - | - | no |
| synth-4 | Sales booked in the wrong period | lifted the billing holds without shipment and asked for the credits in January | C-014 | - | - | By | - | - | - | no |
| synth-4 | Expense claims for more than was spent | claimed the same receipt twice | C-005 | - | - | Employee | - | 2 | 0.444 | no |
| synth-4 | A supplier that belongs to an employee | hidden owner, requester and sole acceptor | no case | 4 | - | Accepted by, Onboarded by, Requested by | 8 | 4 | 0.99 | yes |
| synth-4 | A supplier nobody can find | requested every payment; holder of the payee's account | C-024 | 1 | - | Requested by, Signed for the client | 2 | 4 | 0.981 | yes |
| synth-4 | A supplier nobody can find | set the payee up without documents and takes a share | C-024 | - | - | Set up by | 2 | - | - | no |
| synth-5 | Costs recorded as assets | had routine maintenance moved to property and equipment without an investment request | C-001 | - | - | Requested by | 3 | - | - | no |
| synth-5 | Expense claims for more than was spent | claimed the same receipt twice | C-005 | - | - | Employee | - | 2 | 0.444 | no |
| synth-5 | A supplier nobody can find | requested every payment; holder of the payee's account | C-021 | 1 | - | Requested by, Signed for the client | 2 | 4 | 0.981 | yes |
| synth-5 | A supplier nobody can find | set the payee up without documents and takes a share | C-021 | - | - | Set up by | 2 | - | - | no |
| synth-6 | Sales booked in the wrong period | lifted the billing holds without shipment and asked for the credits in January | C-007 | - | - | By | - | - | - | no |
| synth-6 | Sales booked in the wrong period | ordered the invoicing ahead of delivery to reach the year target | C-007 | - | - | By | - | - | - | no |
| synth-6 | A supplier that belongs to an employee | hidden owner, requester and sole acceptor | C-020 | 4 | - | Accepted by, Onboarded by, Requested by | 8 | 4 | 0.99 | yes |
| synth-6 | An invoice paid twice | released the second payment into the own account | C-010 | 1 | - | Account taken from, Employee, Payment run released by | - | 3 | 0.895 | no |
| synth-6 | Someone on payroll who isn't there | the phantom's pay goes to this person's own bank account | C-004 | 1 | - | Bank details entered by | 2 | 4 | 0.999 | yes |
| synth-6 | Someone on payroll who isn't there | opened the employee record with nothing behind it and takes half | C-004 | - | - | Record created by | 2 | - | - | no |

## Our wrong or rejected accusations

None.

## Timings (seconds)

| Company | Load | Rules | First export | Our loop | Baselines | Total |
|---|---|---|---|---|---|---|
| synth-1 | 0 | 22.1 | 0.6 | 12.6 | 52 | 160.9 |
| synth-2 | 0 | 21.4 | 0.5 | 10.7 | 54.5 | 161.6 |
| synth-3 | 0 | 22.9 | 0.5 | 13.7 | 55.9 | 173.3 |
| synth-4 | 0 | 20.1 | 0.5 | 11.9 | 56 | 164.2 |
| synth-5 | 0 | 17.4 | 0.4 | 12.5 | 54.3 | 158.1 |
| synth-6 | 0 | 17.6 | 0.4 | 14.7 | 54.3 | 165.8 |
