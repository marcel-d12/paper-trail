-- criterion: Cash went out to a named payee that is neither in the supplier list nor in the staff record.
-- exoneration: The payee is named in one of the company's own records (lease, loan, insurance, tax, board paper), or the register of disclosed interests names it as a related party (for example a company owned by an employee's relative that provides services).
-- kind: cash_out
-- needs: role:cash_out, anyparty:cash_out, record:suppliers
-- uses: record:staff, record:disclosures
-- expect: the agreement behind the payment, who requested it and whose bank account received it
-- standard: ISA 240 (fictitious vendors), ISA 550 (related parties), ISA 500
with payees as (
    select e.* from entries e
    where e.role = 'cash_out' and e.party != ''
      and e.party not in (select name from std_suppliers)
      and e.party not in (select name from std_staff)
),
known as (
    select p.party as party, any(t.file) as file
    from (select distinct party from payees) p
    join free_text t on positionCaseInsensitive(t.text, p.party) > 0
    group by p.party
),
disclosed as (
    -- the register row that names the payee, in its supplier column or in its free text; the first such row is cited
    select p.party as party, argMin(d._file, d._line) as file, min(d._line) as line, argMin(d.employee, d._line) as declared_by
    from (select distinct party from payees where length(party) >= 5) p
    join std_disclosures d on positionCaseInsensitive(concat(d.supplier, ' ', d.nature), p.party) > 0
    group by p.party
)
select p.entry_number as entry_number, p.prep_id as user_id, p.amt as amount,
       p.party as subject, 'payee' as subject_type,
       concat(p.memo, ' | booked to ', arrayStringConcat(p.dr, '+'), ' | prepared by ', p.prep, ', approved by ', p.appr) as detail,
       toUInt8(k.file != '' or r.file != '') as exonerated,
       multiIf(r.file != '', concat('disclosed related party: the register of disclosed interests names the payee, declared by ',
                                    r.declared_by, ' (', r.file, ' line ', toString(r.line), ')'),
               k.file != '', concat('payee named in ', k.file),
               'payee appears in no company record') as exoneration
from payees p left join known k on k.party = p.party left join disclosed r on r.party = p.party
