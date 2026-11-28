-- criterion: An employee's claims fall just under the second-approval threshold far more often than the company-wide base rate (binomial test), in whole amounts or made of several lines; the pattern of single odd amounts (the expense-claims rule) is absent.
-- exoneration: none in the free data. Whole amounts under the threshold are typically allowances that the policy pays without a receipt; the claim form says which lines are allowances.
-- kind: cash_out
-- needs: role:expense_claim, table:policy_values
-- uses: record:staff
-- expect: the claim form (which lines are allowances without receipt, which carry a receipt) and whether any line exceeds its receipt
-- standard: ISA 240 (misappropriation through expense reimbursement)
with lim as (select assumeNotNull(max(value)) as second_approval, throwIf(count() = 0, 'no second-approval threshold found in the policy records') as _ok
             from policy_values where label ilike 'second approval%'),
     claimant as (select person_id, any(employee_no) as employee_no from std_staff where person_id != '' group by person_id),
     c as (select e.*, if(e.employee_no != '', e.employee_no, if(cl.employee_no != '', cl.employee_no, e.prep_id)) as claimant_no,
                  toUInt8(ifNull(e.amt >= 0.9 * (select second_approval from lim) and e.amt < (select second_approval from lim), 0)) as near,
                  toUInt8(ifNull(e.amt != round(e.amt), 0)) as odd,
                  toUInt8(e.n_lines <= 2) as single
           from entries e left join claimant cl on cl.person_id = e.prep_id
           where e.role = 'expense_claim' and (e.employee_no != '' or e.prep_id != '')),
     tot as (select count() as n_all, sum(near) as k_all, sum(near * odd * single) as s_all from c),
     emp as (select claimant_no, toFloat64(count()) as n, toFloat64(sum(near)) as k, toFloat64(sum(near * odd * single)) as s, toFloat64(sum(near * (1 - odd))) as k_whole,
                    greatest(ifNull(((select k_all from tot) - sum(near)) / ((select n_all from tot) - count()), 0), 1e-9) as p0,
                    greatest(ifNull(((select s_all from tot) - sum(near * odd * single)) / ((select n_all from tot) - count()), 0), 1e-9) as q0
             from c group by claimant_no),
     flagged as (select claimant_no, n, k, s, k_whole, p0,
                        arraySum(i -> exp(lgamma(n + 1) - lgamma(i + 1) - lgamma(n - i + 1) + i * log(p0) + (n - i) * log(1 - p0)),
                                 range(toUInt32(k), toUInt32(n) + 1)) as tail,
                        -- the same test as the expense-claims rule: who passes it there is left out here
                        if(s >= {expense_min_near:UInt32},
                           arraySum(i -> exp(lgamma(n + 1) - lgamma(i + 1) - lgamma(n - i + 1) + i * log(q0) + (n - i) * log(1 - q0)),
                                    range(toUInt32(s), toUInt32(n) + 1)), 1.0) as single_tail
                 from emp where k >= {expense_min_near:UInt32}),
     who as (select employee_no, any(person_id) as person_id from std_staff where employee_no != '' group by employee_no)
select c.entry_number as entry_number, ifNull(nullIf(s.person_id, ''), c.prep_id) as user_id, c.amt as amount,
       concat('employee ', c.claimant_no) as subject, 'employee' as subject_type,
       concat('Claim ', c.doc, ' of ', toString(c.amt), ' by employee ', c.claimant_no, ': just under the second-approval threshold of ',
              toString((select second_approval from lim)), if(c.odd = 1, ' in an odd amount of several lines; ', ' in a whole amount; '),
              toString(toUInt32(f.k)), ' of ', toString(toUInt32(f.n)), ' claims of this employee fall in that band (', toString(toUInt32(f.k_whole)),
              ' of them whole amounts), against a company base rate of ', toString(round(f.p0 * 100, 1)), ' percent (binomial tail ', toString(f.tail),
              '); approved by ', c.appr) as detail,
       toUInt8(0) as exonerated, 'not testable from free data' as exoneration
from c
join (select * from flagged where tail < {expense_tail:Float64} and single_tail >= {expense_tail:Float64}) f on f.claimant_no = c.claimant_no
left join who s on s.employee_no = c.claimant_no
where c.near = 1
