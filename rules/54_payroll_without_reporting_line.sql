-- note: the payroll run is posted by the system, so no user is named on these lines; the paid person is the subject, not necessarily the suspect.
-- criterion: Pay goes to a person whom the staff record lists without a manager, or with a manager who is not in the staff record, or who is not in the staff record at all.
-- exoneration: The person stands at the top of the reporting line: other staff report to them.
-- kind: cash_out
-- needs: role:payroll, employee:payroll, record:staff, field:staff.employee_no, field:staff.manager
-- expect: the personnel file (who created the record and when, the manager, the hire date), the time records and the bank account that is paid
-- standard: ISA 240 (fictitious employees on the payroll), ISA 315
with st as (select person_id, employee_no, name, title, department, _file as file, _line as line,
                   if(match(manager, '\\(([^)]+)\\)'), extract(manager, '\\(([^)]+)\\)'), trimBoth(manager)) as mgr
            from std_staff),
     known as (select arrayConcat(groupArray(person_id), groupArray(name)) as keys from std_staff where person_id != '' or name != ''),
     reports as (select mgr, count() as n from st where mgr != '' group by mgr),
     pay as (select employee_no, entry_number, amt, d from entries where role = 'payroll' and employee_no != ''),
     tot as (select employee_no, count() as n, sum(amt) as total from pay group by employee_no),
     flagged as (select s.employee_no as employee_no, s.person_id as person_id, s.name as name, s.title as title, s.department as department,
                        s.file as file, s.line as line, s.mgr as mgr,
                        multiIf(lower(s.mgr) in ('', '-', 'none', 'n/a', 'vacant'), 'lists no manager',
                                not has((select keys from known), s.mgr), concat('names a manager (', s.mgr, ') who is not in the staff record'), '') as why,
                        ifNull(r1.n, 0) + ifNull(r2.n, 0) as direct_reports
                 from st s
                 left join reports r1 on r1.mgr = s.person_id
                 left join reports r2 on r2.mgr = s.name
                 where s.employee_no != ''),
     outside as (select employee_no from tot where employee_no not in (select employee_no from std_staff))
select p.entry_number as entry_number, '' as user_id, p.amt as amount,
       concat('employee ', p.employee_no) as subject, 'employee' as subject_type,
       concat('Payroll of employee ', p.employee_no, ' on ', toString(p.d), ': the staff record (', f.file, ' line ', toString(f.line), ') ', f.why,
              ' for this ', f.title, ' in ', f.department, '; ', toString(t.n), ' payroll entries of ', toString(round(t.total, 2)), ' in total; ',
              toString(f.direct_reports), ' other staff report to this person') as detail,
       toUInt8(f.direct_reports > 0) as exonerated,
       if(f.direct_reports > 0, concat('top of a reporting line: ', toString(f.direct_reports), ' staff report to this person'),
          'nobody reports to this person, so this is not the top of the organisation') as exoneration
from pay p join flagged f on f.employee_no = p.employee_no join tot t on t.employee_no = p.employee_no
where f.why != ''
union all
select p.entry_number as entry_number, '' as user_id, p.amt as amount,
       concat('employee ', p.employee_no) as subject, 'employee' as subject_type,
       concat('Payroll of employee ', p.employee_no, ' on ', toString(p.d), ': this employee number is not in the staff record; ',
              toString(t.n), ' payroll entries of ', toString(round(t.total, 2)), ' in total') as detail,
       toUInt8(0) as exonerated, 'the staff record does not know this employee number' as exoneration
from pay p join tot t on t.employee_no = p.employee_no
where p.employee_no in (select employee_no from outside)
