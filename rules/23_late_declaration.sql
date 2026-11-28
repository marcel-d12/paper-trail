-- criterion: An employee declared an ownership, family or signing interest in a supplier only after the company had already posted entries with that supplier.
-- exoneration: none in the free data (the policy asks for the declaration before a related supplier is taken on; the supplier file shows who brought it in).
-- kind: control_breach
-- needs: record:disclosures, role:supplier_invoice, party:supplier_invoice
-- expect: who requested the supplier, who ordered from it before the declaration, and what the declaration says
-- standard: ISA 550 (related parties), ISA 240
with first_post as (select party, min(d) as first_d from entries where party != '' group by party),
     late as (select x.party as party, x.employee as employee, x.person_id as person_id, x.filed as filed, x.file as file, x.line as line, fp.first_d as first_d
              from declared_interests x join first_post fp on fp.party = x.party where x.filed is not null and x.filed > fp.first_d)
select e.entry_number as entry_number, l.person_id as user_id, e.amt as amount,
       e.party as subject, 'supplier' as subject_type,
       concat(e.party, ': ', e.memo, ' posted ', toString(e.d), ', before ', l.employee, ' declared an interest in this supplier on ', toString(l.filed),
              ' (', l.file, ' line ', toString(l.line), '); first posting with this supplier ', toString(l.first_d)) as detail,
       toUInt8(0) as exonerated, 'declared after the first posting; the reason needs the supplier file' as exoneration
from entries e join late l on l.party = e.party
where e.role = 'supplier_invoice' and e.d < l.filed
