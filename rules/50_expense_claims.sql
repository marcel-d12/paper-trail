-- criterion: An employee has several claims in an odd amount just under the second-approval threshold that consist of one single expense line, far more than the company-wide base rate (binomial test); every odd-amount claim of that employee in the band is listed. Or the same odd amount was claimed twice.
-- exoneration: The overclaimed amount of that claim was repaid.
-- kind: cash_out
-- needs: role:expense_claim, table:policy_values
-- uses: record:staff
-- expect: the receipts behind the claim, what was actually spent (claim line against receipt total), and who approved it
-- standard: ISA 240 (misappropriation through expense reimbursement)
with lim as (select assumeNotNull(max(value)) as second_approval, assumeNotNull(min(value)) as receipt_from, throwIf(count() = 0, 'no second-approval threshold found in the policy records') as _ok
             from policy_values where label ilike 'second approval%' or label ilike 'receipt required%'),
     claimant as (select person_id, any(employee_no) as employee_no from std_staff where person_id != '' group by person_id),
     c as (select e.*, if(e.employee_no != '', e.employee_no, if(cl.employee_no != '', cl.employee_no, e.prep_id)) as claimant_no,
                  toUInt8(ifNull(e.amt >= 0.9 * (select second_approval from lim) and e.amt < (select second_approval from lim), 0)) as near,
                  toUInt8(ifNull(e.amt != round(e.amt), 0)) as odd,
                  toUInt8(e.n_lines <= 2) as single
           from entries e left join claimant cl on cl.person_id = e.prep_id
           where e.role = 'expense_claim' and (e.employee_no != '' or e.prep_id != '')),
     tot as (select count() as n_all, sum(near * odd * single) as k_all from c),
     emp as (select claimant_no, toFloat64(count()) as n, toFloat64(sum(near * odd * single)) as k, toFloat64(sum(near * odd)) as k_odd,
                    greatest(ifNull(((select k_all from tot) - sum(near * odd * single)) / ((select n_all from tot) - count()), 0), 1e-9) as p0
             from c group by claimant_no),
     flagged as (select claimant_no, n, k, k_odd, p0,
                        arraySum(i -> exp(lgamma(n + 1) - lgamma(i + 1) - lgamma(n - i + 1) + i * log(p0) + (n - i) * log(1 - p0)),
                                 range(toUInt32(k), toUInt32(n) + 1)) as tail
                 from emp where k >= {expense_min_near:UInt32}),
     twice as (select a.entry_number as entry_number, any(b.entry_number) as other
               from c a join c b on b.claimant_no = a.claimant_no and b.amt = a.amt
               where b.entry_number < a.entry_number and ifNull(a.amt >= (select receipt_from from lim), 0) and a.amt != round(a.amt)
               group by a.entry_number),
     repaid as (select doc, any(entry_number) as fix from entries where role = 'expense_repayment' and doc != '' group by doc),
     who as (select employee_no, any(person_id) as person_id from std_staff where employee_no != '' group by employee_no)
select c.entry_number as entry_number, ifNull(nullIf(s.person_id, ''), c.prep_id) as user_id, c.amt as amount,
       concat('employee ', c.claimant_no) as subject, 'employee' as subject_type,
       concat('Claim ', c.doc, ' of ', toString(c.amt), ' by employee ', c.claimant_no,
              if(t.other != '', concat(': same amount as ', t.other, '; '), ': '),
              if(f.claimant_no != '' and c.near = 1 and c.odd = 1,
                 concat('an odd amount just under the second-approval threshold of ', toString((select second_approval from lim)),
                        if(c.single = 1, ', one single expense line; ', ', several expense lines; '),
                        toString(toUInt32(f.k)), ' of ', toString(toUInt32(f.n)), ' claims of this employee are single odd amounts in that band (',
                        toString(toUInt32(f.k_odd)), ' odd amounts in the band in all), against a company base rate of ', toString(round(f.p0 * 100, 2)),
                        ' percent (binomial tail ', toString(f.tail), '); '), ''),
              'approved by ', c.appr) as detail,
       toUInt8(r.fix != '') as exonerated,
       if(r.fix != '', concat('repayment recorded: ', r.fix), 'no repayment recorded') as exoneration
from c
left join (select * from flagged where tail < {expense_tail:Float64}) f on f.claimant_no = c.claimant_no
left join twice t on t.entry_number = c.entry_number
left join repaid r on r.doc = c.doc
left join who s on s.employee_no = c.claimant_no
where (f.claimant_no != '' and c.near = 1 and c.odd = 1) or t.other != ''
