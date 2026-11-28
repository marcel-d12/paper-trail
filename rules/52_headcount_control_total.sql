-- note: a control total stated by the company itself, set against the ledger. The payroll run is posted by the system, so no user is named.
-- criterion: The company's own organisation record states a headcount per department as at a date; the payroll of that month pays more people in that department. The employees paid in that month whose pay does not continue into the next month are the candidates.
-- exoneration: none in the free data (a leaver in that very month would explain it; the personnel file shows the leave date).
-- kind: cash_out
-- needs: role:payroll, employee:payroll, record:staff, table:doc_text
-- expect: the personnel file and payroll status history of this employee: leave date, who kept or put the employee on the payroll, and which account is paid
-- standard: ISA 240 (fictitious or terminated employees on the payroll), ISA 520 (reconciling control totals)
with as_at as (select toDateOrNull(extract(text, '[Aa]s at ([0-9]{4}-[0-9]{2}-[0-9]{2})')) as d, file from free_docs
               where match(text, '[Aa]s at [0-9]{4}-[0-9]{2}-[0-9]{2}') order by file, line_no limit 1),
     dep as (select department from std_staff where department != '' group by department),
     stated as (select d.department as department, any(toUInt32OrNull(extract(substring(t.text, length(d.department) + 2), '^([0-9]+)\\b'))) as headcount,
                       any(t.file) as file, any(t.line_no) as line_no, any(t.text) as quote
                from dep d join free_docs t on startsWith(t.text, concat(d.department, ' '))
                where t.file = (select file from as_at) and match(substring(t.text, length(d.department) + 2), '^[0-9]+\\b')
                group by d.department),
     pay as (select employee_no, toStartOfMonth(assumeNotNull(d)) as m, entry_number, amt from entries where role = 'payroll' and employee_no != '' and d is not null),
     close_m as (select toStartOfMonth(assumeNotNull((select d from as_at))) as m),
     later as (select employee_no from pay where m > (select m from close_m) group by employee_no),
     part as (select employee_no from pay group by employee_no having uniqExact(m) < (select uniqExact(m) from pay)),
     paid as (select s.department as department, s.employee_no as employee_no, any(p.entry_number) as entry_number, any(p.amt) as amt
              from pay p join std_staff s on s.employee_no = p.employee_no where p.m = (select m from close_m) group by s.department, s.employee_no),
     cnt as (select department, count() as paid_n from paid group by department)
select p.entry_number as entry_number, '' as user_id, p.amt as amount,
       concat('employee ', p.employee_no) as subject, 'employee' as subject_type,
       concat('Department ', p.department, ': the organisation record states ', toString(st.headcount), ' as at ', toString((select d from as_at)),
              ' (', st.file, ' line ', toString(st.line_no), ': "', st.quote, '"), the payroll of that month pays ', toString(c.paid_n),
              '; employee ', p.employee_no, ' is paid in that month but not in the following one') as detail,
       toUInt8(0) as exonerated, 'not testable from free data' as exoneration
from paid p join cnt c on c.department = p.department join stated st on st.department = p.department
where c.paid_n > st.headcount
  and if((select count() from later) > 0, p.employee_no not in (select employee_no from later), p.employee_no in (select employee_no from part))
