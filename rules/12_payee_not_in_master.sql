-- criterion: Cash went out by wire to a payee that is neither in the supplier list nor in the staff directory.
-- exoneration: The payee is named in one of the company's own records (lease, loan, insurance, tax, board paper).
-- kind: cash_out
-- expect: the agreement behind the payment, who requested it and whose bank account received it
-- standard: ISA 240 (fictitious vendors), ISA 500
with payees as (
    select e.* from entries e
    where match(e.memo, '^Wire payment - ') and has(e.cr, 'CASH 001')
      and e.party not in (select name from rec_company_supplier_list)
      and e.party not in (select name from rec_company_staff_directory)
),
known as (
    select p.party as party, any(t.file) as file
    from (select distinct party from payees) p
    join (select file, text from doc_text
          union all select file, concat(key, ' ', value) as text from rec_meta
          union all select _file as file, tax_authority as text from rec_tax_filings
          union all select _file as file, holder as text from rec_share_register) t
      on positionCaseInsensitive(t.text, p.party) > 0
    group by p.party
)
select p.entry_number as entry_number, p.prep_id as user_id, p.amt as amount,
       p.party as subject, 'payee' as subject_type,
       concat(p.memo, ' | booked to ', arrayStringConcat(p.dr, '+'), ' | prepared by ', p.prep, ', approved by ', p.appr) as detail,
       toUInt8(k.file != '') as exonerated,
       if(k.file != '', concat('payee named in ', k.file), 'payee appears in no company record') as exoneration
from payees p left join known k on k.party = p.party
