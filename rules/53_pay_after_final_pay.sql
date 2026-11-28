-- note: reads the marker "final pay" in the payroll memo; a ledger whose payroll memos carry no such marker gives no candidates here (rules 51 and 52 do not need it). The payroll run is posted by the system, so no user is named.
-- criterion: An employee is paid again after a payroll entry marked as the final pay.
-- exoneration: The later payment is itself marked as severance or final pay (a documented last payment).
-- kind: cash_out
-- needs: role:payroll, employee:payroll
-- expect: the personnel file with the leave date, the payroll status history (who put the employee back on the payroll) and the account that is paid
-- standard: ISA 240 (fictitious or terminated employees on the payroll), ISA 315
with p as (select employee_no, entry_number, assumeNotNull(d) as d, amt, memo,
                  toUInt8(match(memo, '(?i)final pay')) as is_final, toUInt8(match(memo, '(?i)severance|final pay')) as is_last
           from entries where role = 'payroll' and employee_no != '' and d is not null),
     f as (select employee_no, min(d) as final_d, argMin(entry_number, d) as final_entry from p where is_final = 1 group by employee_no),
     later as (select p.employee_no as employee_no, p.entry_number as entry_number, p.d as d, p.amt as amt, p.memo as memo, p.is_last as is_last,
                      f.final_d as final_d, f.final_entry as final_entry
               from p join f on f.employee_no = p.employee_no where p.d > f.final_d),
     per as (select employee_no, count() as n from later group by employee_no)
select l.entry_number as entry_number, '' as user_id, l.amt as amount,
       concat('employee ', l.employee_no) as subject, 'employee' as subject_type,
       concat('Payroll of employee ', l.employee_no, ' on ', toString(l.d), ' (', l.memo, '): paid after the entry marked as final pay on ', toString(l.final_d),
              ' (', l.final_entry, '); ', toString(per.n), ' payment(s) after it') as detail,
       toUInt8(l.is_last = 1) as exonerated,
       if(l.is_last = 1, 'the later payment is itself marked as severance or final pay', 'an ordinary payroll entry after the final pay') as exoneration
from later l join per on per.employee_no = l.employee_no
